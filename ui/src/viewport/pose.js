// A scene stood by a script rather than by the reader: `<hmr-viewport posed>`,
// whose owner says at every frame where the parts and the camera are. The clip's
// player (ui/src/ClipView.jsx) is that owner.
//
// The parts are moved by their nodes, a group with everything under it, and not
// leaf by leaf: the library draws the parts one group carries as one batch
// (viewer/src/rendering/leaf-batches.ts), so a frame of a moving assembly costs
// what a still one does.

import { synchronously } from "./frames.js";
import { internals } from "./internals.js";
import { displayOptions } from "./options.js";
import { beforeEveryFrame } from "./scene3d.js";
import { refit, treeWidth } from "./sizing.js";

/**
 * Have every frame of `vp` drawn with the lens of the pose standing.
 *
 * The library gives its perspective camera a field of view of its own on every
 * change of the canvas's size (`Camera.changeDimensions`), so the lens goes on at
 * the top of each frame, before the projection of that frame is made
 * (`Camera.fitPlanes`).
 */
export function holdLens(vp) {
  vp.fieldOfView = null;
  beforeEveryFrame(vp.viewer, () => {
    if (vp.fieldOfView === null) return;
    const { cam } = internals(vp.viewer);
    // The lens is given for the longer side, three takes the height's.
    const half = Math.tan((vp.fieldOfView * Math.PI) / 360) / Math.max(1, cam.aspect);
    cam.fov = (Math.atan(half) * 360) / Math.PI;
  });
}

/** Lay the canvas, and the widget whose colour shows through it, over the whole
 *  element: they are the picture here, and the library's layout stands them inside
 *  margins. */
export function fillElement(vp) {
  vp.box.querySelector(".tcv_cad_viewer").style.margin = "0";
  Object.assign(vp.box.querySelector(".tcv_cad_view").style, {
    position: "absolute", left: "0", top: "0", margin: "0",
  });
}

/**
 * Stand the scene and draw it in this task.
 *
 * `nodes` is `[id, [position, quaternion]]` for each node that is not where its
 * document puts it, or was not a frame ago, in the frame of its parent. `camera`
 * is `{ eye, target, right, up, toward }` in the view's frame, `toward` from the
 * target to the eye; `fieldOfView` is what the longer side of the canvas sees, in
 * degrees; `ground` is the height the shadows fall at.
 */
export function standPose(vp, { nodes, camera, fieldOfView, ground }) {
  const { groups } = vp.viewer.nestedGroup;
  for (const [id, [position, quaternion]] of nodes) {
    groups[id].position.set(...position);
    groups[id].quaternion.set(...quaternion);
  }
  vp.fieldOfView = fieldOfView;
  vp.viewer.setStudioGround(ground);
  const three = vp.three;
  const axes = [camera.right, camera.up, camera.toward].map((axis) => new three.Vector3(...axis));
  const facing = new three.Quaternion().setFromRotationMatrix(new three.Matrix4().makeBasis(...axes));
  // Drawn by the flush alone: under `synchronously` this call draws twice, on
  // the controls' change and then itself.
  vp.viewer.setCameraLocationSettings(camera.eye, facing.toArray(), camera.target, null, false);
  vp.frames.flush();
}

/**
 * The pose standing, drawn over the whole of `context`'s canvas pixel for pixel,
 * whatever size the screen shows it at. What nothing covers stays as it was.
 *
 * A picture of the size the screen's own drawing buffer has costs a frame, any
 * other one two changes of the buffer's size, thirty times as much.
 */
export function paintPose(vp, context) {
  const { width, height } = context.canvas;
  const { renderer } = vp.viewer;
  const { domElement } = renderer;
  if (domElement.width === width && domElement.height === height) {
    // The buffer is empty again once its frame is on screen.
    synchronously(vp, () => vp.viewer.update(true, false));
    context.drawImage(domElement, 0, 0);
    return;
  }
  const ratio = renderer.getPixelRatio();
  synchronously(vp, () => {
    renderer.setPixelRatio(1);
    vp.viewer.resizeCadView(width, treeWidth(width), height, displayOptions.glass);
    context.drawImage(domElement, 0, 0);
    renderer.setPixelRatio(ratio);
  });
  refit(vp);
}
