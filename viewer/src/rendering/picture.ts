/**
 * HAMMEROLA'S PATCH: a part with a picture on it, a sticker. It is drawn as any
 * other part is, by the same materials with the picture as their `map`, so
 * light, picking, the highlight, ghosting, the section and Studio treat it as a
 * part; what is its own is how the picture is read and how its transparent
 * areas leave the part behind it in sight.
 */
import * as THREE from "three";
import { gpuTracker } from "../utils/gpu-tracker.js";
import { logger } from "../utils/logger.js";
import type { PeelUniforms } from "./depth-peeling.js";

/** A picture as a leaf of the view document carries it: base64 of the file. */
export interface PictureData {
  format: string;
  data: string;
}

/**
 * The pictures of one model, each of them on the GPU once however many parts
 * show it. They are this object's: disposing a material leaves its textures
 * alone, and `NestedGroup.dispose` disposes this.
 */
export class Pictures {
  private readonly _textures = new Map<string, THREE.Texture<HTMLImageElement>>();
  /**
   * Called when a picture is ready to be drawn, which is after the first frame:
   * the browser decodes it on its own time, and until then it is transparent.
   */
  onLoad: () => void = () => {};

  of({ format, data }: PictureData): THREE.Texture {
    const known = this._textures.get(data);
    if (known !== undefined) return known;

    const image = new Image();
    const texture = new THREE.Texture(image);
    gpuTracker.trackTexture(texture, "Picture");
    // Under a transparent pixel a PNG holds any colour, usually black, which
    // the filter would mix into the edge of the picture. Multiplied by its
    // alpha it holds none. That is done to the file's own numbers, so they are
    // read as they are and decoded from sRGB in the shader.
    texture.premultiplyAlpha = true;
    texture.colorSpace = THREE.NoColorSpace;
    // Three takes as much of it as the GPU has.
    texture.anisotropy = 16;
    image.onload = () => {
      texture.needsUpdate = true;
      this.onLoad();
    };
    image.onerror = () => logger.warn("a picture of the model cannot be read");
    image.src = `data:image/${format};base64,${data}`;
    this._textures.set(data, texture);
    return texture;
  }

  dispose(): void {
    for (const texture of this._textures.values()) {
      texture.image.onload = null;
      gpuTracker.untrack("texture", texture);
      texture.dispose();
    }
    this._textures.clear();
  }
}

/**
 * How far off its face a picture is drawn, in millimetres. An opaque one is told
 * from the face by the offset the page gives it (`ui/src/viewport/coplanar.js`);
 * this is for what draws the faces without offsets: the pass that finds the part
 * under the pointer, the peeling of two ghosted parts, and the page's own copies
 * of the model for AR and the Render button.
 */
const LIFT = 0.05;

/** The vertices of a picture, given in its plane, where they are drawn. */
export function liftPicture(
  positions: Float32Array,
  normals: Float32Array,
): Float32Array {
  return positions.map((value, i) => value + LIFT * normals[i]);
}

/**
 * The `renderOrder` of an opaque picture, from 998 to 999: after every opaque
 * part and the caps of a section, before the lines of edges. Its edge and its
 * half-transparent areas are blended over what is drawn already, so of two
 * pictures the larger goes first, the panel before the sticker on it.
 */
export function pictureRenderOrder(width: number, height: number): number {
  return 998 + 1 / (1 + Math.hypot(width, height));
}

const MAP_ANCHOR = "#include <map_fragment>";

/**
 * The pass for the depth of the opaque parts decides where the ghosted parts
 * behind them are not drawn. A half-transparent pixel has to have them drawn:
 * left out along the edge of a picture, they let the background through it.
 */
const MAP_PICTURE = /* glsl */ `
  vec4 picture = texture2D( map, vMapUv );
  if ( picture.a == 0.0 || ( uPeelDepthOnly && picture.a < 0.9 ) ) discard;
  diffuseColor *= sRGBTransferEOTF( vec4( picture.rgb / picture.a, picture.a ) );`;

/**
 * Draw `material` with `texture`, one of {@link Pictures}: its colour times the
 * material's, its alpha times the material's opacity. Chained like the other
 * patches (`patchPeelMaterial`).
 */
export function patchPictureMaterial(
  material: THREE.MeshStandardMaterial | THREE.MeshBasicMaterial,
  texture: THREE.Texture,
  { uPeelDepthOnly }: Pick<PeelUniforms, "uPeelDepthOnly">,
): void {
  const prevCompile = material.onBeforeCompile;
  const prevKey = material.customProgramCacheKey;
  material.map = texture;
  material.onBeforeCompile = (shader, renderer) => {
    prevCompile.call(material, shader, renderer);
    if (!shader.fragmentShader.includes(MAP_ANCHOR)) {
      throw new Error(`patchPictureMaterial: shader anchor not found: ${MAP_ANCHOR}`);
    }
    shader.uniforms.uPeelDepthOnly = uPeelDepthOnly;
    shader.fragmentShader =
      "uniform bool uPeelDepthOnly;\n" +
      shader.fragmentShader.replace(MAP_ANCHOR, MAP_PICTURE);
  };
  material.customProgramCacheKey = () => `${prevKey.call(material)}|picture`;
  material.needsUpdate = true;
}
