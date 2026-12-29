/**
 * HAMMEROLA'S PATCH: the grain of a part's surface — a bump of the shading
 * normal from 3D noise, computed in the shader, with no textures.
 *
 * The noise is read at the vertex's position in the leaf's own frame, carried
 * in an attribute of its own, so the grain is anchored to the part: it moves
 * with it, keeps its size in millimetres, and stays put when the leaf is merged
 * into a batch (leaf-batches.ts bakes `position` into the batch's frame and
 * leaves this attribute as it is).
 */
import * as THREE from "three";
import type { SurfaceGrain } from "../core/types.js";

/** The attribute the noise is read at; only the leaves with grain have it. */
export const GRAIN_ATTRIBUTE = "grainPosition";

/** How much longer than wide the streaks of a brushed surface are. */
const BRUSH_STRETCH = 40;

/** The uniforms of one material's grain. */
export interface GrainUniforms {
  /** The height of the relief, in millimetres; 0 draws none. */
  depth: { value: number };
  /** The period of the noise along each axis of the attribute, in millimetres. */
  period: { value: THREE.Vector3 };
}

/**
 * The attribute for a geometry of `position` within `box`. A brushed grain runs
 * along the part's longest side, so the axes are turned to put that one first.
 */
export function grainAttribute(
  position: THREE.BufferAttribute,
  box: THREE.Box3,
  type: SurfaceGrain["type"],
): THREE.BufferAttribute {
  if (type !== "brushed") return position;
  const size = box.getSize(new THREE.Vector3()).toArray();
  const first = size.indexOf(Math.max(...size));
  const from = position.array;
  const turned = new Float32Array(from.length);
  for (let i = 0; i < from.length; i += 3) {
    for (let axis = 0; axis < 3; axis++) {
      turned[i + axis] = from[i + ((first + axis) % 3)];
    }
  }
  return new THREE.BufferAttribute(turned, 3);
}

const VERTEX_HEADER = `
attribute vec3 ${GRAIN_ATTRIBUTE};
varying vec3 vGrainPosition;`;

const FRAGMENT_HEADER = `
uniform float uGrainDepth;
uniform vec3 uGrainPeriod;
varying vec3 vGrainPosition;
// Gradient noise: value noise shows its grid as rows of like dots.
vec3 grainGradient( vec3 p ) {
  p = fract( p * vec3( 0.1031, 0.1030, 0.0973 ) );
  p += dot( p, p.yxz + 33.33 );
  return fract( ( p.xxy + p.yxx ) * p.zyx ) * 2.0 - 1.0;
}
float grainCorner( vec3 i, vec3 f, vec3 corner ) {
  return dot( grainGradient( i + corner ), f - corner );
}
float grainNoise( vec3 p ) {
  vec3 i = floor( p );
  vec3 f = fract( p );
  vec3 u = f * f * f * ( f * ( f * 6.0 - 15.0 ) + 10.0 );
  return mix(
    mix( mix( grainCorner( i, f, vec3( 0, 0, 0 ) ), grainCorner( i, f, vec3( 1, 0, 0 ) ), u.x ),
         mix( grainCorner( i, f, vec3( 0, 1, 0 ) ), grainCorner( i, f, vec3( 1, 1, 0 ) ), u.x ), u.y ),
    mix( mix( grainCorner( i, f, vec3( 0, 0, 1 ) ), grainCorner( i, f, vec3( 1, 0, 1 ) ), u.x ),
         mix( grainCorner( i, f, vec3( 0, 1, 1 ) ), grainCorner( i, f, vec3( 1, 1, 1 ) ), u.x ), u.y ),
    u.z );
}`;

// The bump of a surface without a tangent frame (Mikkelsen 2010), the height
// taken from the noise at this pixel and at its two neighbours. It fades out
// between four and two pixels a period, past which it would only shimmer. The
// derivatives are taken outside the branches, where they are defined.
const NORMAL_BUMP = `
{
  vec3 grainAt = vGrainPosition / uGrainPeriod;
  vec3 grainDx = dFdx( grainAt );
  vec3 grainDy = dFdy( grainAt );
  vec3 sigmaX = dFdx( - vViewPosition );
  vec3 sigmaY = dFdy( - vViewPosition );
  float grainFade = 1.0 - smoothstep( 0.25, 0.5, max( length( grainDx ), length( grainDy ) ) );
  if ( uGrainDepth > 0.0 && grainFade > 0.0 ) {
    float height = grainNoise( grainAt );
    vec2 slope = vec2( grainNoise( grainAt + grainDx ) - height,
                       grainNoise( grainAt + grainDy ) - height ) * uGrainDepth * grainFade;
    vec3 r1 = cross( sigmaY, normal );
    vec3 r2 = cross( normal, sigmaX );
    float det = dot( sigmaX, r1 );
    normal = normalize( abs( det ) * normal - sign( det ) * ( slope.x * r1 + slope.y * r2 ) );
  }
}`;

const VERTEX_ANCHOR = "#include <begin_vertex>";
const FRAGMENT_ANCHOR = "#include <normal_fragment_maps>";

/**
 * Patch a face material for grain, flat until its depth is raised; the uniforms
 * are kept as `userData.grain`. CHAINED as the peeling patch is: the previous
 * `onBeforeCompile` still runs and the previous program key is extended.
 */
export function patchGrainMaterial(
  material: THREE.Material,
  grain: SurfaceGrain,
): void {
  const prevCompile = material.onBeforeCompile;
  const prevKey = material.customProgramCacheKey;
  const stretch = grain.type === "brushed" ? BRUSH_STRETCH : 1;
  const uniforms: GrainUniforms = {
    depth: { value: 0 },
    period: {
      value: new THREE.Vector3(grain.size * stretch, grain.size, grain.size),
    },
  };
  material.userData.grain = uniforms;

  material.onBeforeCompile = (shader, renderer) => {
    prevCompile.call(material, shader, renderer);
    shader.uniforms.uGrainDepth = uniforms.depth;
    shader.uniforms.uGrainPeriod = uniforms.period;
    // A three upgrade that renames an anchor must fail loudly: the grain would
    // otherwise be gone without a word.
    if (
      !shader.vertexShader.includes(VERTEX_ANCHOR) ||
      !shader.fragmentShader.includes(FRAGMENT_ANCHOR)
    ) {
      throw new Error("patchGrainMaterial: shader anchor not found");
    }
    shader.vertexShader =
      VERTEX_HEADER +
      "\n" +
      shader.vertexShader.replace(
        VERTEX_ANCHOR,
        `${VERTEX_ANCHOR}\nvGrainPosition = ${GRAIN_ATTRIBUTE};`,
      );
    shader.fragmentShader =
      FRAGMENT_HEADER +
      "\n" +
      shader.fragmentShader.replace(
        FRAGMENT_ANCHOR,
        `${FRAGMENT_ANCHOR}${NORMAL_BUMP}`,
      );
  };
  material.customProgramCacheKey = () => `${prevKey.call(material)}|grain`;
  material.needsUpdate = true;
}
