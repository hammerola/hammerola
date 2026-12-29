/**
 * HAMMEROLA'S PATCH: what Studio (`Viewer.setStudio`) puts into a scene — a
 * studio room for the parts to reflect and another for the metals, a light from
 * the sky and the ground, a key and a fill that turn with the camera, and the
 * shadows the key casts on the parts and on the ground under them.
 *
 * Not the library's own Studio mode (studio-manager.ts): that one swaps in
 * materials shared between parts, which loses a part's own transparency. Here
 * every part keeps its own materials; one with a surface of its own has it
 * written onto them (ObjectGroup.setSurface).
 *
 * The values are those of https://seguar.github.io/rfsoc-pulse-array/#mech, all
 * but the metals' room with its blur and {@link KEY_RISE}, which are ours. They
 * were written for a three before r155: the light intensities are multiplied by
 * π into today's units — exactly, not through `scaleLight`, which rounds the
 * product to a whole number (the fill would come out 9 % dimmer, the sky 16 %
 * brighter).
 */
import * as THREE from "three";
import { deepDispose } from "../utils/utils.js";
import type { NestedGroup } from "../scene/nestedgroup.js";
import { StudioShadow } from "./studio-shadow.js";

/** A light intensity of a three before r155, in today's units. */
const legacy = (k: number): number => Math.PI * k;

/** The exposure of Studio's ACES tone mapping. */
export const STUDIO_EXPOSURE = 0.95;

/**
 * The key and the fill as directions in the camera's frame (x right, y up, z
 * toward the reader): the rig turns with the camera, so whichever side the
 * reader turns the model to is lit.
 */
const KEY_DIRECTION = new THREE.Vector3(-0.35, 1, 0.75).normalize();
const FILL_DIRECTION = new THREE.Vector3(-0.8, 0.4, -0.6).normalize();

/**
 * The sine of the lowest the key stands above the ground: 50 degrees, where it
 * is for a camera level with the ground, so the shadow stays near the model.
 */
const KEY_RISE = 0.766;

/** The blur the rooms are prefiltered with (`PMREMGenerator.fromScene`). */
const ROOM_BLUR = 0.035;
const METAL_ROOM_BLUR = 0.01;

const _axis = new THREE.Vector3();
const _right = new THREE.Vector3();
const _back = new THREE.Vector3();
const _turn = new THREE.Matrix4();

/** A grey as bright as `k`, above 1 for the panels that light a room. */
const glow = (k: number): THREE.Color => new THREE.Color().setScalar(k);

/**
 * A lit rectangle in a room: its size, its place, its turns about X and Y, and
 * its colours from the left edge to the right, spread evenly between.
 */
type Panel = [
  width: number,
  height: number,
  place: [number, number, number],
  turnX: number,
  turnY: number,
  ...colors: THREE.Color[],
];

const QUARTER = Math.PI / 2;

/**
 * The room the parts reflect, Y-up: grey walls, a darker floor, and four lit
 * panels — the ceiling, a soft box on the left, a dim one on the right and one
 * in front.
 */
const WALLS = new THREE.Color(0x8a9096);
const PANELS: readonly Panel[] = [
  [6, 4, [0, 4.9, 0], QUARTER, 0, glow(2.2), glow(2.2)],
  [3, 3, [-4.9, 2.2, 1], 0, QUARTER, glow(1.4), glow(1.4)],
  [3, 3, [4.9, 2.6, -1], 0, -QUARTER, glow(0.55), glow(0.55)],
  [4, 2.5, [0, 2.2, 4.9], 0, Math.PI, glow(1.6), glow(1.6)],
  [10, 10, [0, -0.95, 0], -QUARTER, 0, new THREE.Color(0x5b6168), new THREE.Color(0x5b6168)],
];

/**
 * The room the metals reflect, the reader standing in front of it at +Z. A metal
 * shows nothing but its room, and in the one above, evenly lit and bluish, it
 * looks like plastic. Here bright strips stand on the dark, all of them grey.
 *
 * The strips are wide apart, as a brushed surface blurs them by some twenty
 * degrees. What a flat face shows whole stays under 1: brighter, the tone
 * mapping washes the colour out of gold and copper. Seen from above, as a model
 * mostly is, its sides reflect the floor and its top the wall at the back.
 */
const METAL_WALLS = glow(0.08);
const METAL_PANELS: readonly Panel[] = [
  // The floor, with a strip for the sides turned left, right and to the reader.
  [10, 10, [0, -0.95, 0], -QUARTER, 0, glow(0.12), glow(0.12)],
  [3.6, 1.5, [-2.4, -0.94, 0.45], -QUARTER, 0, glow(0.6), glow(0.4)],
  [3, 0.35, [2.2, -0.94, -0.5], -QUARTER, 0, glow(0.9), glow(0.9)],
  [0.3, 3, [0.75, -0.94, 2.2], -QUARTER, 0, glow(0.8), glow(0.8)],
  // The back, fading to the right, and the ceiling.
  [8, 2.8, [0, 3, -4.9], 0, 0, glow(0.9), glow(0.4), glow(0.2)],
  [6, 6, [0, 4.9, -1], QUARTER, 0, glow(1.8), glow(1)],
  // Two strips on the left, one on the right, and the wall behind the reader,
  // which a face turned straight to him reflects, with a soft box on it.
  [2, 4.8, [-4.9, 1.5, 1.4], 0, QUARTER, glow(2), glow(2)],
  [0.5, 4.8, [-4.9, 1.5, -2], 0, QUARTER, glow(2), glow(2)],
  [0.8, 4.8, [4.9, 1.5, -0.5], 0, -QUARTER, glow(2.6), glow(2.6)],
  [10, 6, [0, 2, 4.95], 0, Math.PI, glow(0.6), glow(0.3)],
  [2, 3, [1.2, 2.2, 4.9], 0, Math.PI, glow(0.9), glow(0.9)],
];

function buildRoom(walls: THREE.Color, panels: readonly Panel[]): THREE.Scene {
  const room = new THREE.Scene();
  const box = new THREE.Mesh(
    new THREE.BoxGeometry(10, 6, 10),
    new THREE.MeshBasicMaterial({ color: walls, side: THREE.BackSide }),
  );
  box.position.y = 2;
  room.add(box);
  for (const [width, height, place, turnX, turnY, ...colors] of panels) {
    const plane = new THREE.PlaneGeometry(width, height, colors.length - 1, 1);
    // The upper row of corners, then the lower one.
    const corners = [...colors, ...colors].flatMap((color) => color.toArray());
    plane.setAttribute("color", new THREE.Float32BufferAttribute(corners, 3));
    const mesh = new THREE.Mesh(
      plane,
      new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide }),
    );
    mesh.position.set(...place);
    mesh.rotation.set(turnX, turnY, 0);
    room.add(mesh);
  }
  return room;
}

/** What the metals reflect: the room, prefiltered, and how it is turned. */
export interface MetalRoom {
  texture: THREE.Texture;
  /** Turned with the camera (`StudioLook.aim`), so one object for all of them. */
  rotation: THREE.Euler;
}

/**
 * The lights, the rooms and the ground, built once per Viewer and moved
 * from scene to scene: `attach` puts them into a scene, `detach` takes them out
 * before the scene is disposed, so they outlive it.
 */
class StudioLook {
  private readonly _sky = new THREE.HemisphereLight(
    0xffffff,
    0x9aa3ad,
    legacy(0.55),
  );
  private readonly _key = new THREE.DirectionalLight(0xffffff, legacy(1.1));
  private readonly _fill = new THREE.DirectionalLight(0xffffff, legacy(0.35));
  private readonly _shadow = new StudioShadow(this._key);
  /** The model the shadows are of. */
  private _parts: NestedGroup | null = null;
  private _upIsZ = true;
  /** The rooms prefiltered for the renderer, made on the first `attach`. */
  private _environment: THREE.WebGLRenderTarget | null = null;
  private _metalEnvironment: THREE.WebGLRenderTarget | null = null;
  private readonly _metalTurn = new THREE.Euler();

  /**
   * Put the look into `scene`: the room as its environment, the lights, and
   * the ground under `parts`.
   */
  attach(
    scene: THREE.Scene,
    renderer: THREE.WebGLRenderer,
    parts: NestedGroup,
    upIsZ: boolean,
  ): void {
    if (this._environment === null) {
      const generator = new THREE.PMREMGenerator(renderer);
      const prefiltered = (
        walls: THREE.Color,
        panels: readonly Panel[],
        blur: number,
      ): THREE.WebGLRenderTarget => {
        const room = buildRoom(walls, panels);
        const target = generator.fromScene(room, blur);
        deepDispose(room);
        return target;
      };
      this._environment = prefiltered(WALLS, PANELS, ROOM_BLUR);
      this._metalEnvironment = prefiltered(METAL_WALLS, METAL_PANELS, METAL_ROOM_BLUR);
      generator.dispose();
    }
    scene.environment = this._environment.texture;
    // The room is built Y-up; for a Z-up scene its ceiling is turned to +Z.
    scene.environmentRotation.set(upIsZ ? Math.PI / 2 : 0, 0, 0);
    // The sky's colour comes from the up axis, the ground's from below.
    this._sky.position.set(0, upIsZ ? 0 : 1, upIsZ ? 1 : 0);

    this._parts = parts;
    this._upIsZ = upIsZ;
    scene.add(this._sky, this._key, this._fill, this._shadow.ground);
  }

  /** The room for `ObjectGroup.setSurface`, there from the first `attach` on. */
  get metalRoom(): MetalRoom {
    return { texture: this._metalEnvironment!.texture, rotation: this._metalTurn };
  }

  /** Take the look out of `scene`, which is left as a fresh scene is. */
  detach(scene: THREE.Scene): void {
    scene.environment = null;
    scene.environmentRotation.set(0, 0, 0);
    scene.remove(this._sky, this._key, this._fill, this._shadow.ground);
    this._shadow.release(this._parts!);
    this._parts = null;
  }

  /**
   * Turn the key and the fill with `camera`, their targets staying at the
   * origin, and the metals' room about the up axis; fit the key's shadow to the
   * parts as they stand.
   * @param level - the height of the ground, null for under the lowest part.
   */
  aim(camera: THREE.Camera, level: number | null = null): void {
    const { position } = this._key;
    position.copy(KEY_DIRECTION).applyQuaternion(camera.quaternion);
    this._fill.position.copy(FILL_DIRECTION).applyQuaternion(camera.quaternion);

    // Under the ground there is no shadow on it to keep near, and the underside
    // is lit by the key where it stands: the limit is let down as the camera
    // turns up, over some 30 degrees so that the light does not jump.
    const up = this._upIsZ ? 2 : 1;
    const looksUp = -_axis.set(0, 0, 1).applyQuaternion(camera.quaternion).getComponent(up);
    const least = KEY_RISE * THREE.MathUtils.clamp(1 - 4 * looksUp, -1, 1);
    if (position.getComponent(up) < least) {
      position
        .setComponent(up, 0)
        .setLength(Math.sqrt(1 - least * least))
        .setComponent(up, least);
    }

    _right.set(1, 0, 0).applyQuaternion(camera.quaternion).setComponent(up, 0).normalize();
    _axis.set(0, 0, 0).setComponent(up, 1);
    _turn.makeBasis(_right, _axis, _back.crossVectors(_right, _axis));
    this._metalTurn.setFromRotationMatrix(_turn);

    this._shadow.fit(this._parts!, this._upIsZ, level);
  }

  dispose(): void {
    this._environment?.dispose();
    this._metalEnvironment?.dispose();
    this._shadow.dispose();
  }
}

export { StudioLook };
