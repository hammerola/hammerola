/**
 * HAMMEROLA'S PATCH: the shadows Studio's key light casts on the parts and on
 * the ground under them — a shadow map fitted to the parts as they stand, and
 * the filter it is read through, which draws a shadow as a soft box does: sharp
 * where a part touches what it stands on, softer the farther it falls.
 */
import * as THREE from "three";
import { PEEL_LAYER } from "./depth-peeling.js";
import type { NestedGroup } from "../scene/nestedgroup.js";
import { isObjectGroup } from "../scene/objectgroup.js";

/** The side of the shadow map, in texels. */
const MAP_SIZE = 1536;

/** The size of the light: how wide a shadow is blurred per unit of the distance it falls. */
const LIGHT_SPREAD = 0.28;

/** The widest blur, as a share of the map: past it a shadow is no softer. */
const WIDEST_BLUR = 0.09;

/**
 * How far before a surface its shadow starts, in texels: what rounding leaves
 * of the difference between a surface and its own depth in the map. That of a
 * face straight to the light; the filter adds as much for each unit of slope.
 */
const BIAS = 0.3;

/** How dark the shadow on the ground is. */
const GROUND_OPACITY = 0.42;

/**
 * The sine of the lowest light the ground is prepared for. A lower one comes
 * only with a camera under the ground (`StudioLook.aim`), which does not see it.
 */
const LEAST_RISE = 0.2;

/** The side of the square of texels that repeats over the map, see {@link CasterMaterial}. */
const SIEVE = 4;

/** The texels of one kind in that square, ranked. */
const RANKS = SIEVE ** 2 / 2;

const SIEVE_ANCHOR = "#include <alphahash_fragment>";

const _corner = new THREE.Vector3();
const _size = new THREE.Vector3();
const _centre = new THREE.Vector3();
const _bounds = new THREE.Box3();

/** The faces of every part of the model, hidden ones too. */
const faces = ({ groups }: NestedGroup): THREE.Mesh<THREE.BufferGeometry, THREE.Material>[] =>
  Object.values(groups).flatMap((group) =>
    isObjectGroup(group) && group.front !== null ? [group.front] : [],
  );

/** The corners of `mesh`'s bounding box in the world, one after another in one vector. */
function* corners({ geometry, matrixWorld }: THREE.Mesh): Generator<THREE.Vector3> {
  if (geometry.boundingBox === null) geometry.computeBoundingBox();
  const { min, max } = geometry.boundingBox!;
  for (let i = 0; i < 8; i++) {
    yield _corner
      .set(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z)
      .applyMatrix4(matrixWorld);
  }
}

/**
 * What draws a part into the map, whose texels are of two kinds, as the squares
 * of a chessboard. One kind holds the nearest face: a cut takes the far side of
 * a part away, and an open mesh, a scan, may have none. The other holds the
 * nearest face turned from the light: over the foot of a wall the first kind
 * shows only its top, and the shadow there would be as soft as the top's.
 *
 * The map holds no opacity, so a see-through part is drawn as a sieve that keeps
 * its opacity of the texels and drops the rest. Those of a kind are ranked, the
 * same in every square of {@link SIEVE} by {@link SIEVE}, and kept from the first
 * rank up, for the filter to weigh. A picture, whose `map` three hands over
 * here, drops its transparent areas the same way.
 */
class CasterMaterial extends THREE.MeshDepthMaterial {
  override onBeforeCompile(shader: THREE.WebGLProgramParametersWithUniforms): void {
    if (!shader.fragmentShader.includes(SIEVE_ANCHOR)) {
      throw new Error(`CasterMaterial: shader anchor not found: ${SIEVE_ANCHOR}`);
    }
    shader.fragmentShader = shader.fragmentShader.replace(
      SIEVE_ANCHOR,
      /* glsl */ `
  ivec2 hole = ivec2( gl_FragCoord.xy ) % ${SIEVE};
  if ( gl_FrontFacing && ( hole.x + hole.y ) % 2 == 1 ) discard;
  if ( diffuseColor.a * ${RANKS}.0 < float( hole.x / 2 + ${SIEVE / 2} * hole.y ) + 0.5 ) discard;`,
    );
  }
}

/** The light's shadow and the ground it falls on. */
export class StudioShadow {
  /** Seen only where it is in shadow, and only from above. */
  readonly ground = new THREE.Mesh(
    new THREE.PlaneGeometry(1, 1),
    new THREE.ShadowMaterial({ opacity: GROUND_OPACITY, depthWrite: false }),
  );
  /** The lowest vertex of a geometry, and the up row of the matrix it was found with. */
  private readonly _lowest = new WeakMap<
    THREE.BufferGeometry,
    { row: number[]; low: number }
  >();

  constructor(private readonly _light: THREE.DirectionalLight) {
    _light.castShadow = true;
    _light.shadow.mapSize.set(MAP_SIZE, MAP_SIZE);
    // The map is drawn in the first pass of a frame, which leaves the faces of
    // see-through parts to the peeling.
    _light.shadow.camera.layers.enable(PEEL_LAYER);
    // Scenery: no ray finds it, so no tool or menu takes it for a part.
    this.ground.raycast = () => {};
    this.ground.receiveShadow = true;
    const taps = { shadowSearch: { value: 0 }, shadowBlur: { value: 0 } };
    patchShadowMaterial(this.ground.material, GROUND_TAPS, taps);
    this.ground.onBeforeRender = (renderer) => {
      // The smaller the pixels, the fewer taps each needs: the eye takes the mean
      // of its neighbours. The page's Settings change them under a drawn model.
      const share = 1 / Math.max(renderer.getPixelRatio(), 1) ** 2;
      taps.shadowSearch.value = Math.ceil(96 * share);
      taps.shadowBlur.value = RANKS * Math.ceil(8 * share);
    };
  }

  /**
   * Fit the map to the parts on screen, wherever Move and the joints have put
   * them, and to the shadow they throw on the ground; put the ground at `level`,
   * or under the lowest of them. Every blur and bias is a share of the map, so a
   * chip and a two metre frame come out alike.
   */
  fit(model: NestedGroup, upIsZ: boolean, level: number | null): void {
    model.rootGroup!.updateMatrixWorld();
    const parts = faces(model).filter((part) => part.visible && part.material.visible);
    for (const part of parts) {
      const { material } = part;
      // A picture's edge is blended, whatever the opacity of the part.
      const opaque = material.opacity === 1 && !(material as THREE.MeshStandardMaterial).map;
      part.castShadow = true;
      (part.customDepthMaterial ??= new CasterMaterial()).opacity = material.opacity;
      // Of a one-sided face three would draw the far side alone.
      material.shadowSide = THREE.DoubleSide;
      // Of faces that lie behind one another a tile-based GPU (Apple's, a
      // phone's) shades the nearest alone, but all of them if they blend, as
      // every face here does. Each would go through the filter below, several
      // times over in an assembly. Any other GPU shades them all either way, as
      // three draws these faces from the farthest on.
      if (part.receiveShadow) {
        material.blending = opaque ? THREE.NoBlending : THREE.NormalBlending;
      }
    }
    if (parts.length === 0) return;

    const { position, shadow } = this._light;
    const { camera } = shadow;
    const up = upIsZ ? 2 : 1;
    const rise = Math.max(position.getComponent(up), LEAST_RISE);
    const low = level ?? this._low(parts, up);
    // As three places it when it renders the map: at the light, facing its
    // target. Its up axis is the model's, so the map's x runs to the reader's
    // right and y up, whichever way the model is turned.
    camera.position.copy(position);
    camera.up.set(0, 0, 0).setComponent(up, 1);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();

    _bounds.makeEmpty();
    for (const part of parts) {
      for (const corner of corners(part)) {
        const fall = (corner.getComponent(up) - low) / rise;
        _bounds.expandByPoint(corner.applyMatrix4(camera.matrixWorldInverse));
        corner.z -= fall;
        _bounds.expandByPoint(corner);
      }
    }
    _bounds.getSize(_size);
    _bounds.getCenter(_centre);
    // Square, with room on every side for the widest blur.
    const side = Math.max(_size.x, _size.y) / (1 - 2 * WIDEST_BLUR);
    const texel = side / MAP_SIZE;
    camera.left = _centre.x - side / 2;
    camera.right = _centre.x + side / 2;
    camera.bottom = _centre.y - side / 2;
    camera.top = _centre.y + side / 2;
    // The light sees the ground at a slant, so a blur reads it deeper than the
    // shadow's own end.
    const slant = Math.sqrt(1 - rise * rise) / rise;
    camera.near = -_bounds.max.z - texel;
    camera.far = -_bounds.min.z + texel + WIDEST_BLUR * side * slant;
    camera.updateProjectionMatrix();
    const depth = camera.far - camera.near;
    shadow.bias = (-BIAS * texel) / depth;
    shadow.radius = (LIGHT_SPREAD * depth) / side;

    // What the map covers of the ground is `side` wide and `side / rise` long.
    // The ground lies a texel below the parts: level with their undersides it
    // would be lit up to a texel from where they touch it.
    const { ground } = this;
    ground.position.copy(_centre).applyMatrix4(camera.matrixWorld);
    const above = ground.position.getComponent(up) - low + texel;
    ground.position.addScaledVector(position, -above / rise);
    ground.scale.setScalar((side * Math.SQRT2) / rise);
    ground.rotation.x = upIsZ ? 0 : -Math.PI / 2;
  }

  /** The lowest point of `parts` along the axis `up`. */
  private _low(parts: readonly THREE.Mesh[], up: number): number {
    // A turned part's bounding box hangs below the part, and the ground there
    // would leave a gap, so the vertices decide; only those of the parts whose
    // box reaches lower than what is found so far.
    const reach = parts.map((part) => {
      let low = Infinity;
      for (const corner of corners(part)) low = Math.min(low, corner.getComponent(up));
      return { part, low };
    });
    reach.sort((a, b) => a.low - b.low);
    let lowest = Infinity;
    for (const { part, low } of reach) {
      if (low >= lowest) break;
      lowest = Math.min(lowest, this._lowestVertex(part, up));
    }
    return lowest;
  }

  private _lowestVertex({ geometry, matrixWorld }: THREE.Mesh, up: number): number {
    const { elements } = matrixWorld;
    const row = [elements[up], elements[4 + up], elements[8 + up]];
    let found = this._lowest.get(geometry);
    if (found === undefined || found.row.some((value, i) => value !== row[i])) {
      const { array } = geometry.getAttribute("position");
      let low = Infinity;
      for (let i = 0; i < array.length; i += 3) {
        low = Math.min(low, row[0] * array[i] + row[1] * array[i + 1] + row[2] * array[i + 2]);
      }
      found = { row, low };
      this._lowest.set(geometry, found);
    }
    return found.low + elements[12 + up];
  }

  /**
   * Leave `model` as it was before the first `fit`, and give the map's memory
   * back: the next frame with shadows makes a new one.
   */
  release(model: NestedGroup): void {
    for (const part of faces(model)) {
      part.castShadow = false;
      part.customDepthMaterial?.dispose();
      part.customDepthMaterial = undefined;
      part.material.shadowSide = null;
      part.material.blending = THREE.NormalBlending;
    }
    const { shadow } = this._light;
    shadow.dispose();
    shadow.map = null;
  }

  dispose(): void {
    this._light.shadow.dispose();
    this.ground.geometry.dispose();
    this.ground.material.dispose();
  }
}

/**
 * Turn `renderer`'s shadow map on or off. On, it is rendered when a frame asks
 * for it (`shadowMap.needsUpdate`) and not in every pass of the peeling, and is
 * left as plain depths, which the filter below reads. Off, it is as three has it
 * from the start.
 */
export function switchShadowMap({ shadowMap }: THREE.WebGLRenderer, on: boolean): void {
  shadowMap.enabled = on;
  shadowMap.autoUpdate = !on;
  shadowMap.type = on ? THREE.BasicShadowMap : THREE.PCFShadowMap;
}

const SHADOW_ANCHOR = "#include <shadowmap_pars_fragment>";

/**
 * How many depths the filter reads in a pixel, as its shader declares them: to
 * find what stands in the light; to blur its shadow by one width, a whole number
 * of times {@link RANKS}; and how many of the two widths a shadow is blurred by.
 */
const PART_TAPS = /* glsl */ `
const int shadowSearch = 14;
const int shadowBlur = 16;
const int shadowWidths = 1;`;

/**
 * The ground shows the widest blurs on the plainest surface, where the grain of
 * few taps is seen, and it is shaded once in a pixel however many parts there
 * are. Its counts follow the pixel ratio, see the constructor of
 * {@link StudioShadow}.
 */
const GROUND_TAPS = /* glsl */ `
uniform int shadowSearch;
uniform int shadowBlur;
const int shadowWidths = 2;`;

/**
 * How far off a caster is still found, in the widths of its own blur. Of several
 * casters one is blurred wider than its own, so its shadow reaches farther.
 */
const REACH = 1.5;

/**
 * Stands in for three's `getShadow` of a directional light: how much of the
 * light reaches a point. A search finds what stands in the light: a depth beside
 * the point only if it is far enough along for the light's size to reach it,
 * which leaves out the swell of the surface itself and, beside a wall, the side
 * of it that faces the light.
 *
 * A shadow is blurred the wider the farther its caster is, and casters at
 * several heights disagree. The nearest (a mean of inverses) draws the contact
 * under a foot, the mean the soft rim of what stands above it; the darker of the
 * two is taken.
 */
const softShadow = (taps: string): string => /* glsl */ `
#define getShadow threeGetShadow
${SHADOW_ANCHOR}
#undef getShadow
#ifdef USE_SHADOWMAP
// How much of the key's light reaches this point, for the metals (studio-metal.ts).
float keyLit = 1.0;${taps}
vec2 shadowSpiral( float i, float turn ) {
  float angle = i * 2.399963229728653 + turn;
  return vec2( cos( angle ), sin( angle ) );
}
// The closest texel of a rank among those that hold the nearest face (kind 0) or
// the nearest one turned from the light (kind 1).
vec2 shadowTexel( vec2 size, vec2 at, int rank, int kind ) {
  int row = rank / ${SIEVE / 2};
  vec2 hole = vec2( 2 * ( rank % ${SIEVE / 2} ) + ( row + kind ) % 2, row ) + 0.5;
  return ( ${SIEVE}.0 * floor( ( at * size - hole ) / ${SIEVE}.0 + 0.5 ) + hole ) / size;
}
// How wide the light blurs the shadow of what a texel holds: negative if that is
// not wide enough to reach the point, 0 if nothing there is before the surface.
// The surface is continued to the very texel that is read: a blur wide enough for
// a soft shadow would otherwise need a bias as wide, which lifts shadows off the
// parts that cast them. Only toward the light, though: what stands before a
// surface that falls away, but deeper than the point itself, takes no light from
// the point.
float shadowReach( sampler2D shadowMap, vec3 at, vec2 slope, float radius, float finest, vec2 texel ) {
  float gap = at.z + min( dot( slope, texel - at.xy ), 0.0 ) - texture2D( shadowMap, texel ).r;
  if ( gap <= 0.0 ) return 0.0;
  float reach = max( gap * radius, finest );
  return distance( texel, at.xy ) < ${REACH} * reach + ${SIEVE}.0 * finest ? reach : - reach;
}
float shadowedLight( sampler2D shadowMap, vec2 shadowMapSize, float shadowIntensity, float shadowBias, float shadowRadius, vec4 shadowCoord ) {
  vec3 at = shadowCoord.xyz;
  vec3 dx = dFdx( at );
  vec3 dy = dFdy( at );
  if ( any( lessThan( at, vec3( 0.0 ) ) ) || any( greaterThan( at, vec3( 1.0 ) ) ) ) return 1.0;
  float area = dx.x * dy.y - dx.y * dy.x;
  // A face the light sees from behind has none of it to lose.
  if ( area <= 0.0 ) return 1.0;
  // However steep: held to a gentler slope than its own, a face that the light
  // only grazes would stand in its own shadow.
  vec2 slope = vec2( dy.y * dx.z - dx.y * dy.z, dx.x * dy.z - dy.x * dx.z ) / area;
  // Another angle in every pixel, so that too few taps show as fine grain and not
  // as bands.
  float turn = PI2 * fract( 52.9829189 * fract( dot( gl_FragCoord.xy, vec2( 0.06711056, 0.00583715 ) ) ) );
  float finest = 1.0 / shadowMapSize.x;
  float widest = clamp( shadowRadius * at.z, 2.0 * finest, ${WIDEST_BLUR} );
  at.z += shadowBias * ( 1.0 + length( slope ) );

  float found = 0.0;
  float reaches = 0.0;
  float nearness = 0.0;
  // Both kinds of texel straight ahead, for every pixel at a foot to find the
  // foot, then around. In the first rank a see-through part is as whole as a
  // solid one; a wire that passes between the texels of it is looked for in the
  // very texel ahead and the one beside, which is of the other kind.
  for ( int i = 0; i < shadowSearch; i ++ ) {
    vec2 offset = widest * float( max( i - 1, 0 ) ) / float( shadowSearch - 2 ) * shadowSpiral( float( i ), turn );
    float reach = shadowReach( shadowMap, at, slope, shadowRadius, finest, shadowTexel( shadowMapSize, at.xy + offset, 0, i % 2 ) );
    if ( i < 2 && reach <= 0.0 ) {
      reach = shadowReach( shadowMap, at, slope, shadowRadius, finest, ( floor( at.xy * shadowMapSize ) + vec2( i, 0 ) + 0.5 ) / shadowMapSize );
    }
    if ( reach > 0.0 ) {
      found ++;
      reaches += reach;
      nearness += 1.0 / reach;
    }
  }
  if ( found == 0.0 ) return 1.0;

  float dark = 0.0;
  for ( int j = 0; j < shadowWidths; j ++ ) {
    float radius = min( j == 0 ? found / nearness : reaches / found, widest );
    float blocked = 0.0;
    // Every rank is read equally often, so a see-through part takes its share of
    // the light and its holes are not seen. No tap is at the centre: that one
    // would draw the caster's sharp outline over the soft one.
    for ( int i = 0; i < shadowBlur; i ++ ) {
      vec2 way = shadowSpiral( float( i ), turn );
      float off = radius * sqrt( ( float( i ) + 0.5 ) / float( shadowBlur ) );
      // Not in step with i, which the distance grows with.
      int rank = ( i * 3 ) % ${RANKS};
      float reach = shadowReach( shadowMap, at, slope, shadowRadius, finest, shadowTexel( shadowMapSize, at.xy + off * way, rank, 0 ) );
      // Light that clears a low caster there may meet it nearer the point. Without
      // this second look the shadow of an open or a cut part, whose low bottom is
      // what the map shows, would have light spots.
      if ( reach < 0.0 ) {
        reach = shadowReach( shadowMap, at, slope, shadowRadius, finest, shadowTexel( shadowMapSize, at.xy - reach * way, rank, 0 ) );
      }
      if ( reach > 0.0 ) blocked ++;
    }
    dark = max( dark, blocked / float( shadowBlur ) );
  }
  return 1.0 - dark * shadowIntensity;
}
float getShadow( sampler2D shadowMap, vec2 shadowMapSize, float shadowIntensity, float shadowBias, float shadowRadius, vec4 shadowCoord ) {
  return keyLit = shadowedLight( shadowMap, shadowMapSize, shadowIntensity, shadowBias, shadowRadius, shadowCoord );
}
#endif`;

/**
 * Let `material` read shadows through the filter above. Chained like the other
 * patches (`patchPeelMaterial`), and only in a program built while the shadow
 * map is on: without Studio the shader is the one it would be without this.
 */
export function patchShadowMaterial(
  material: THREE.Material,
  taps = PART_TAPS,
  uniforms: Record<string, THREE.IUniform> = {},
): void {
  const prevCompile = material.onBeforeCompile;
  const prevKey = material.customProgramCacheKey;
  material.onBeforeCompile = (shader, renderer) => {
    prevCompile.call(material, shader, renderer);
    if (!renderer.shadowMap.enabled) return;
    // three's own `getShadow` would read this map too, only with hard edges, so
    // an upgrade that renames the anchor must fail loudly.
    if (!shader.fragmentShader.includes(SHADOW_ANCHOR)) {
      throw new Error(`patchShadowMaterial: shader anchor not found: ${SHADOW_ANCHOR}`);
    }
    Object.assign(shader.uniforms, uniforms);
    shader.fragmentShader = shader.fragmentShader.replace(SHADOW_ANCHOR, softShadow(taps));
  };
  material.customProgramCacheKey = () => `${prevKey.call(material)}|shadow`;
  material.needsUpdate = true;
}
