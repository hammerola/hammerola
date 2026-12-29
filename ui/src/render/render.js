// The Render button's picture: the model on screen, path traced from the same
// angle into a photorealistic one that gets cleaner while it is looked at.
//
// Built into a file of its own, `static/_v/hammerola-render.js`, which the page
// imports the first time the button is pressed: it holds three's WebGPU build
// and the tracer, and no page needs them before that. It is built apart from the
// page's bundle (ui/vite.render.config.mjs) and shares nothing with it; what it
// draws comes in as plain data (ui/src/viewport/drawn.js).

import {
  Box3, BufferAttribute, BufferGeometry, Matrix4, Mesh, MeshPhysicalNodeMaterial, NeutralToneMapping,
  OrthographicCamera, PerspectiveCamera, Scene, SRGBColorSpace, Texture, Vector3, WebGPURenderer,
} from 'three/webgpu';
import { WebGPUPathTracer } from 'three-gpu-pathtracer/webgpu';

import { grainNormal } from './grain.js';
import { addStudio } from './studio.js';

/** Pixels of the picture per CSS pixel of the canvas, on every screen. */
const SCALE = 2;
const SAMPLES = 400;
/** Samples of each pixel before the picture is shown in place of the model. */
const FIRST = 4;
const BOUNCES = 8;
/** Milliseconds of the GPU a frame may take, which leaves the page its own. */
const FRAME_MS = 30;
/** Set to the studio's light, so that a face turned to the camera comes out the
 *  colour its model says. The tone mapping that goes with it is Neutral, which
 *  leaves colours as they are and presses only highlights. */
const EXPOSURE = 0.62;

/** How far, in millimetres per unit of `depth`, a part is let in so that a
 *  smaller one flush with it is the one seen: rays know no polygon offset. */
const SINK = 0.05;

function cameraOf(data) {
  const camera = data.orthographic
    ? new OrthographicCamera(data.left, data.right, data.top, data.bottom, data.near, data.far)
    : new PerspectiveCamera(data.fov, data.aspect, data.near, data.far);
  camera.zoom = data.zoom;
  camera.position.fromArray(data.position);
  camera.quaternion.fromArray(data.quaternion);
  camera.updateProjectionMatrix();
  camera.updateMatrixWorld(true);
  return camera;
}

/** The material of a part: its surface, and its opacity as plain see-through, a
 *  picture's times that of its pixels. */
function materialOf({ surface, opacity, picture }, size) {
  const { grain, color, ...factors } = surface;
  const material = new MeshPhysicalNodeMaterial({ color, ...factors, opacity, transparent: opacity < 1 });
  // A thickness makes glass a solid that bends light; without one it is a film.
  if (surface.transmission) material.thickness = 1;
  if (grain) material.normalNode = grainNormal(grain, size);
  if (picture) {
    material.map = new Texture(picture);
    material.map.colorSpace = SRGBColorSpace;
    material.map.needsUpdate = true;
    material.transparent = true;
  }
  return material;
}

/** The geometry of a part, its faces let in by `sink` along their normals. */
function geometryOf({ position, normal, index, uv }, sink) {
  const geometry = new BufferGeometry();
  const at = sink ? position.map((x, i) => x - sink * normal[i]) : position;
  geometry.setAttribute('position', new BufferAttribute(at, 3));
  geometry.setAttribute('normal', new BufferAttribute(normal, 3));
  if (uv) geometry.setAttribute('uv', new BufferAttribute(uv, 2));
  geometry.setIndex(new BufferAttribute(index, 1));
  geometry.computeBoundingBox();
  return geometry;
}

/** The scene of `model`, its parts sharing a material where they look alike:
 *  each different grain is compiled into the tracer's kernels. */
function sceneOf(model) {
  const scene = new Scene();
  const box = new Box3();
  const materials = new Map();
  const least = Math.min(...model.parts.map((part) => part.depth));
  for (const part of model.parts) {
    const geometry = geometryOf(part, (part.depth - least) * SINK);
    const size = geometry.boundingBox.getSize(new Vector3()).toArray();
    const { grain } = part.surface;
    const key = JSON.stringify([part.surface, part.opacity, part.picture && part.picture.src,
      grain && grain.type === 'brushed' ? size.indexOf(Math.max(...size)) : null]);
    if (!materials.has(key)) materials.set(key, materialOf(part, size));
    const mesh = new Mesh(geometry, materials.get(key));
    mesh.applyMatrix4(new Matrix4().fromArray(part.matrix));
    scene.add(mesh);
    mesh.updateMatrixWorld(true);
    box.expandByObject(mesh, true);
  }
  return { scene, box };
}

/** A device with all the adapter has: three asks for the least a device may
 *  have, and a large model's buffers or a wide screen's picture need more. */
async function openDevice() {
  const adapter = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
  if (!adapter) throw new Error('no WebGPU adapter');
  const requiredLimits = {};
  for (const name of ['maxBufferSize', 'maxStorageBufferBindingSize', 'maxTextureDimension2D']) {
    requiredLimits[name] = adapter.limits[name];
  }
  return adapter.requestDevice({ requiredFeatures: [...adapter.features], requiredLimits });
}

/**
 * Start the picture of `model` (`drawnModel` in ui/src/viewport/drawn.js).
 * Returns `{ canvas, save(), close() }`: the canvas it is drawn on, a promise of
 * it as a PNG blob, and the end of it, which frees the GPU.
 *
 * `onProgress(percent)` is called as it gets cleaner, the first time once there
 * is something to look at and with 100 when it is finished; `onError(error)`
 * once if it cannot go on.
 */
export function renderPicture(model, { onProgress, onError }) {
  const canvas = document.createElement('canvas');
  let device = null, renderer = null, tracer = null;
  let frame = 0;
  let closed = false;

  const close = () => {
    if (closed) return;
    closed = true;
    cancelAnimationFrame(frame);
    if (device) free();
  };
  // Once the GPU has answered what it was asked: a count the tracer was reading
  // back would be cut off, and three reports that as an error. With the device
  // goes all that was on it, the model and the picture.
  const free = async () => {
    await device.queue.onSubmittedWorkDone();
    if (tracer) tracer.dispose();
    if (renderer) renderer.dispose();
    device.destroy();
  };
  const fail = (error) => {
    if (closed) return;
    close();
    onError(error);
  };

  const start = async () => {
    device = await openDevice();
    if (closed) {
      free();
      return;
    }
    renderer = new WebGPURenderer({ canvas, device, trackTimestamp: true });
    renderer.onDeviceLost = (info) => fail(new Error(`the GPU was lost: ${info.message}`));
    renderer.onError = (info) => fail(new Error(info.message));
    renderer.toneMapping = NeutralToneMapping;
    renderer.toneMappingExposure = EXPOSURE;
    renderer.setSize(model.width * SCALE, model.height * SCALE, false);
    await renderer.init();
    if (closed) return;

    const { scene, box } = sceneOf(model);
    const camera = cameraOf(model.camera);
    addStudio(scene, box, model.up, camera);
    tracer = new WebGPUPathTracer(renderer);
    tracer.maxSamples = SAMPLES;
    tracer.maxBounces = BOUNCES;
    tracer.targetFrameTime = FRAME_MS;
    tracer.dynamicLowRes = false;
    tracer.renderDelay = 0;
    tracer.fadeDuration = 0;
    tracer.commonAttributes = [];
    tracer.addEventListener('progress', ({ stage, samples }) => {
      if (stage === 'rendering' && samples.avg >= FIRST) onProgress(Math.floor((100 * samples.avg) / SAMPLES));
    });
    await tracer.setScene(scene, camera);

    // The tracer reports a kernel that did not compile and a buffer that did not
    // fit from the sample after, not from `setScene`.
    const tick = () => {
      try {
        tracer.renderSample();
      } catch (error) {
        fail(error);
        return;
      }
      if (tracer.complete) onProgress(100);
      else frame = requestAnimationFrame(tick);
    };
    if (!closed) tick();
  };
  start().catch(fail);

  return {
    canvas,
    // A WebGPU canvas holds its picture only until the frame it was drawn in is
    // shown, so it is drawn again to be read.
    save: () => new Promise((resolve) => {
      tracer.renderSample();
      canvas.toBlob(resolve, 'image/png');
    }),
    close,
  };
}
