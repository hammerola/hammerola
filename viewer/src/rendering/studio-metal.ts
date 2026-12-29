/**
 * HAMMEROLA'S PATCH: how a metal takes in Studio the room it reflects, which is
 * all there is to see of it. The room itself is with the other one, in
 * studio-look.ts.
 */
import * as THREE from "three";

/**
 * How much a face is bowed over the width of the model, for what it reflects
 * only. Seen without perspective, a flat face reflects one point of the room and
 * is one flat grey; bowed, it has the room's strips running across it.
 */
const BOW = 0.85;

/**
 * How much darker a reflection is where the key's light does not reach. What
 * hides the light hides the room as well, and without this a metal, which has
 * hardly any light of its own to lose, shows no shadow at all.
 */
const SHADE = 0.45;

/** The include after the shadow map's, whose declarations the function needs. */
const PARS_ANCHOR = "#include <bumpmap_pars_fragment>";
const MAPS_ANCHOR = "#include <lights_fragment_maps>";

// The place in the model comes from the shadow map, which covers the model and
// turns with the camera. A face turning away from the key is not shaded: it is
// dark in the room already, and its shadow would end in a sharp line.
const METAL_RADIANCE = /* glsl */ `
${PARS_ANCHOR}
vec3 metalRadiance( const in vec3 viewDir, const in vec3 normal, const in float roughness ) {
  vec2 place = vDirectionalShadowCoord[ 0 ].xy - 0.5;
  float facing = saturate( 4.0 * dot( normal, directionalLights[ 0 ].direction ) );
  return getIBLRadiance( viewDir, normalize( normal + vec3( ${BOW} * place, 0.0 ) ), roughness )
    * mix( 1.0, keyLit, ${SHADE} * facing );
}`;

/**
 * Let `material`, a metal's, reflect that way the room `ObjectGroup.setSurface`
 * gives it. Without the room, which it has only in Studio, its shader and its
 * key are those it would have without this. `keyLit` is `patchShadowMaterial`'s.
 */
export function patchMetalMaterial(material: THREE.MeshStandardMaterial): void {
  const prevCompile = material.onBeforeCompile;
  const prevKey = material.customProgramCacheKey;
  material.onBeforeCompile = (shader, renderer) => {
    prevCompile.call(material, shader, renderer);
    if (material.envMap === null) return;
    for (const anchor of [PARS_ANCHOR, MAPS_ANCHOR]) {
      if (!shader.fragmentShader.includes(anchor)) {
        throw new Error(`patchMetalMaterial: shader anchor not found: ${anchor}`);
      }
    }
    shader.fragmentShader = shader.fragmentShader
      .replace(PARS_ANCHOR, METAL_RADIANCE)
      .replace(
        MAPS_ANCHOR,
        `#define getIBLRadiance metalRadiance\n${MAPS_ANCHOR}\n#undef getIBLRadiance`,
      );
  };
  material.customProgramCacheKey = () =>
    prevKey.call(material) + (material.envMap === null ? "" : "|metal");
  material.needsUpdate = true;
}
