// What the viewer draws, as plain data: numbers, strings, typed arrays and the
// browser's own images, for the Render button's picture
// (ui/src/render/render.js). That bundle carries a three of its own, and an
// object of the page's three is not one of its classes, so none crosses.

import { PICTURE_FACTOR } from './coplanar.js';

/** The roughness and the rest of a part that has no surface of its own: plain
 *  printed plastic. The viewer's own numbers (`renderOptions`) make a drawing
 *  readable under its two lights and are no material. */
const PLASTIC = { metalness: 0, roughness: 0.55 };

/** The viewer draws every model Z up (`viewerOptions.up` in options.js). */
const UP = [0, 0, 1];

/**
 * The parts, the camera and the canvas behind `g` (`internals()`). `inset` is
 * how far the canvas's edges stand inside `box`, the viewport element's own
 * rectangle: where a picture laid over that element has to lie.
 *
 * A part is drawn when its group's `front` is, the rule of `arScene`
 * (ui/src/ar.js), and stands where the front stands in the world: moved, turned
 * by its joint or by the view. Its colour is the surface's when it has one,
 * whether Studio is showing it or not, else the part's own; `originalColor` is
 * the one without the tint of a selection or a hover. `opacity` is the model's
 * and the ghost's, never what Studio takes off a glass part to draw it
 * see-through: glass is `surface.transmission`.
 *
 * `depth` orders the parts that share a plane, the larger deeper: the offset
 * `settleCoplanar` gave them, which on the page decides who is seen. A picture's
 * lead over all of them is left out: its geometry stands off its face already.
 *
 * A part with a picture on it has `picture`, the decoded image, and the `uv` it
 * is laid by.
 *
 * The index is a copy, because a BVH reorders the triangles of the one it is
 * built over; the positions and normals are the viewer's own arrays, only read.
 */
export function drawnModel(g, box) {
  const parts = [];
  for (const group of Object.values(g.nestedGroup.groups)) {
    const front = group && group.front;
    if (!front || !front.visible || !front.material.visible) continue;
    front.updateWorldMatrix(true, false);
    const { geometry } = front;
    const surface = group.surface || PLASTIC;
    const { map, polygonOffsetFactor } = front.material;
    parts.push({
      position: geometry.getAttribute("position").array,
      normal: geometry.getAttribute("normal").array,
      index: geometry.getIndex().array.slice(),
      matrix: front.matrixWorld.toArray(),
      surface: { ...surface, color: surface.color || `#${group.originalColor.getHexString()}` },
      opacity: group.transparent ? group.opacity * group.alpha : group.alpha,
      depth: polygonOffsetFactor - (map ? PICTURE_FACTOR : 0),
      ...(map && { picture: map.image, uv: geometry.getAttribute("uv").array }),
    });
  }
  const at = g.canvas.getBoundingClientRect();
  return {
    parts, up: UP, camera: cameraData(g.cam), width: g.canvas.clientWidth, height: g.canvas.clientHeight,
    inset: { left: at.left - box.left, top: at.top - box.top, right: box.right - at.right, bottom: box.bottom - at.bottom },
  };
}

function cameraData(cam) {
  const { near, far, zoom } = cam;
  const lens = cam.isOrthographicCamera
    ? { orthographic: true, left: cam.left, right: cam.right, top: cam.top, bottom: cam.bottom }
    : { orthographic: false, fov: cam.fov, aspect: cam.aspect };
  return { ...lens, near, far, zoom, position: cam.position.toArray(), quaternion: cam.quaternion.toArray() };
}
