// The studio the model is photographed in: a sweep of light paper it stands on,
// softboxes, and the room its metal and gloss reflect.
//
// Built in a frame of its own, X to the camera's right, Y up and Z towards the
// camera, so the light falls the same way from whatever side the model is
// looked at. Lengths are in radii of the model.

import {
  BufferGeometry, Color, DataTexture, EquirectangularReflectionMapping, Float32BufferAttribute, FloatType,
  LinearFilter, MathUtils, Matrix4, Mesh, MeshPhysicalMaterial, RectAreaLight, RGBAFormat, Vector3,
} from 'three/webgpu';

const PAPER = new Color(0.575, 0.597, 0.619);
/** The paper gets darker away from the camera, from `near` radii in front of
 *  the model to `far` behind it, where this much of its colour is `left`. Metal
 *  and gloss show the paper in front of them and stand against the paper
 *  behind: where the two are the same, so is the part, and its edge is lost. */
const FALL = { near: 0.6, far: -2.6, left: 0.6 };
/** Half the paper's width, how far it comes towards the camera and beyond it,
 *  how far behind the model it turns up, the radius of the turn, the top. */
const SWEEP = { side: 60, front: 60, back: 8, turn: 14, top: 60 };
/** The paper lies this far under the model's lowest point, so the two do not
 *  share a plane. */
const GAP = 1e-3;

/** The softboxes: where each stands from the middle of the model, which it
 *  faces, its width and height, and its power. They stand far off and are as
 *  much larger, so that the paper is lit as evenly as the model. The one behind
 *  is what a flat top shows in the default view, from corner on: metal there is
 *  as bright as the box, and any stronger it is white, without its grain. */
const LIGHTS = [
  { at: [-17, 24, 11], size: [14, 14], power: 20 },
  { at: [20, 12, 4], size: [10, 18], power: 4 },
  { at: [0.5, 11, -8], size: [9, 5], power: 1 },
];

/** The basis of the studio's frame for a camera at `quaternion` over `up`. */
function frame(up, quaternion) {
  const y = new Vector3(...up);
  const back = new Vector3(0, 0, 1).applyQuaternion(quaternion);
  // Straight down or up, the camera has no side of the model: the bottom or the
  // top of the picture is the one towards the reader.
  if (Math.abs(back.dot(y)) > 0.999) back.set(0, back.dot(y) > 0 ? -1 : 1, 0).applyQuaternion(quaternion);
  const z = back.addScaledVector(y, -back.dot(y)).normalize();
  return new Matrix4().makeBasis(new Vector3().crossVectors(y, z), y, z);
}

/**
 * Put an orthographic `camera` over the paper, and say whether it can be. Its
 * rays leave from a frame as large as the picture, and at a low angle the lower
 * part of that frame is under the ground, where there is nothing to see. Further
 * back along the view the picture is the same and the frame is higher; how far
 * back it may go is how far the paper comes.
 */
function standOver(camera, ground, axes, radius) {
  const inFrame = axes.clone().transpose();
  const back = new Vector3(), side = new Vector3(), up = new Vector3();
  camera.matrixWorld.extractBasis(side, up, back);
  const at = camera.position.clone().sub(ground).applyMatrix4(inFrame);
  const [rise, away] = back.clone().applyMatrix4(inFrame).toArray().slice(1);
  if (rise <= 0) return false;
  const y = new Vector3().setFromMatrixColumn(axes, 1);
  const dip = (Math.abs(side.dot(y)) * camera.right + Math.abs(up.dot(y)) * camera.top) / camera.zoom;
  const far = Math.max(0, (dip - at.y) / rise + camera.near);
  if (at.z + far * away > SWEEP.front * radius) return false;
  camera.position.addScaledVector(back, far);
  camera.updateMatrixWorld(true);
  return true;
}

/** The paper: a floor with its origin under the model, a quarter turn and a
 *  wall, one strip across. */
function sweep() {
  const { side, front, back, turn, top } = SWEEP;
  const line = [[front, 0]];
  for (let i = 0; i <= 16; i++) line.push([MathUtils.lerp(FALL.near, FALL.far, i / 16), 0]);
  line.push([-back, 0]);
  for (let i = 1; i <= 32; i++) {
    const a = (i / 32) * (Math.PI / 2);
    line.push([-back - turn * Math.sin(a), turn * (1 - Math.cos(a))]);
  }
  line.push([-back - turn, top]);
  const position = [], color = [], index = [];
  line.forEach(([z, y], i) => {
    position.push(-side, y, z, side, y, z);
    const left = MathUtils.lerp(FALL.left, 1, MathUtils.smoothstep(z, FALL.far, FALL.near));
    const shade = PAPER.clone().multiplyScalar(left).toArray();
    color.push(...shade, ...shade);
    if (i > 0) {
      const k = i * 2;
      index.push(k - 2, k - 1, k, k - 1, k + 1, k);
    }
  });
  const geometry = new BufferGeometry();
  geometry.setAttribute('position', new Float32BufferAttribute(position, 3));
  geometry.setAttribute('color', new Float32BufferAttribute(color, 3));
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  return geometry;
}

/** The room as an equirect: how bright it is in each direction, (x, y, z) of
 *  the studio's frame, and `floor` in every direction below the horizon. */
function room(floor) {
  const width = 512, height = 256;
  const data = new Float32Array(width * height * 4);
  for (let row = 0; row < height; row++) {
    const lat = ((row + 0.5) / height - 0.5) * Math.PI;
    for (let col = 0; col < width; col++) {
      const lon = ((col + 0.5) / width - 0.5) * 2 * Math.PI;
      const k = brightness(Math.cos(lat) * Math.cos(lon), Math.sin(lat), Math.cos(lat) * Math.sin(lon), floor);
      data.set([k, k, k, 1], (row * width + col) * 4);
    }
  }
  const map = new DataTexture(data, width, height, RGBAFormat, FloatType);
  map.mapping = EquirectangularReflectionMapping;
  map.magFilter = LinearFilter;
  map.minFilter = LinearFilter;
  map.needsUpdate = true;
  return map;
}

function brightness(x, y, z, floor) {
  const lon = Math.atan2(z, x), lat = Math.asin(y);
  let k = y < 0 ? floor : 0.12 + 0.2 * y;
  const strip = (at, half, from, to, value) => {
    const off = Math.abs(Math.atan2(Math.sin(lon - at), Math.cos(lon - at)));
    if (off < half && lat > from && lat < to) k = Math.max(k, value);
  };
  if (lat > 1.05) k = 2.2;
  strip(1.2, 0.35, 0.05, 1.0, 3.2);
  strip(-1.5, 0.22, -0.1, 1.0, 2.2);
  strip(2.9, 0.5, 0.2, 0.7, 1.6);
  return k;
}

/**
 * Put the studio into `scene` round a model whose box is `box`, for `camera`
 * with `up` up. From the side and from under the ground there is no paper to
 * stand over, so it is left out, and the room lights the underside instead.
 */
export function addStudio(scene, box, up, camera) {
  const axes = frame(up, camera.quaternion);
  const middle = box.getCenter(new Vector3());
  const radius = box.getSize(new Vector3()).length() / 2;
  const y = new Vector3(...up);
  // The model's extent along the up axis, off its box: `up` is an axis.
  const low = Math.min(box.min.dot(y), box.max.dot(y));
  const ground = middle.clone().addScaledVector(y, low - middle.dot(y) - radius * GAP);

  const above = camera.isOrthographicCamera
    ? standOver(camera, ground, axes, radius)
    : camera.position.clone().sub(ground).dot(y) > 0;

  scene.environment = room(above ? 0.12 : 2.4);
  scene.environmentRotation.setFromRotationMatrix(axes);
  scene.environmentIntensity = 0.75;
  scene.background = above ? PAPER : PAPER.clone().multiplyScalar(1.7);
  if (above) {
    const paper = new Mesh(sweep(), new MeshPhysicalMaterial({ vertexColors: true, specularIntensity: 0 }));
    paper.applyMatrix4(axes);
    paper.scale.setScalar(radius);
    paper.position.copy(ground);
    scene.add(paper);
  }
  for (const { at, size, power } of LIGHTS) {
    const light = new RectAreaLight(0xffffff, power, size[0] * radius, size[1] * radius);
    light.position.set(...at).multiplyScalar(radius).applyMatrix4(axes).add(middle);
    light.lookAt(middle);
    scene.add(light);
  }
}
