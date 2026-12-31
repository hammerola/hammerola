// What a `.clip` file means: where each part, the camera and each label is at a
// moment of a shot. The page plays the file with this (ClipView.jsx) and
// `skills/hammerola/scripts/clip.py` renders it in Blender with the same
// functions in Python; ui/tests/fixtures/clip-cases.json, written from clip.py,
// holds both to the same numbers and the same refusals (clip.test.js here,
// tests/test_clip_cases.py there). The file as its author reads it is
// skills/hammerola/references/clip.md.
//
// Pure: no three, no DOM. Millimetres, seconds from the start of the shot,
// degrees; a placement is `[position, quaternion]`, the quaternion `[x, y, z,
// w]` as `loc` is in the view document. A refusal is an Error whose message is
// the whole sentence for the clip's author.
//
// The colours written here are the picture's, not the page's, so this file is
// excused from `test_the_build_page_spends_the_palette_and_writes_no_colour_of_its_own`.

import { aboutAxis, jointPose } from './viewport/joints.js';
import { after, cross3, dot3, turned } from './viewport/math.js';

/** The type of a clip among a build's documents (`DOCUMENT_TYPES` in
 *  src/render.py, held to this spelling by tests/test_documents.py). */
export const CLIP_TYPE = 'clip';

const CLIP_KEYS = ['background', 'fps', 'music', 'shots', 'size', 'view'];
const SHOT_KEYS = ['blur', 'camera', 'hide', 'joints', 'labels', 'move', 'seconds'];
const CAMERA_KEYS = ['angle', 'at', 'look', 'width'];
const MOVE_KEYS = ['keys', 'part'];
const LABEL_KEYS = ['at', 'color', 'part', 'text'];

const DEFAULT_VIEW = 'assembled';
const DEFAULT_SIZE = [1080, 1920];
const DEFAULT_FPS = 30;
const DEFAULT_BACKGROUND = '#dfe8ea';
const DEFAULT_LABEL_COLOR = '#4cff4c';

const RADIANS = Math.PI / 180;

/** What the longer side of the frame sees, in degrees: a 50 mm lens on a
 *  full-frame camera. */
export const FIELD_OF_VIEW = 39.6;
/** Past this elevation the camera looks straight down or up, where +Y is up in
 *  the picture: the rule of `hammerola snapshot --angle`. */
const VERTICAL = Math.asin(0.999) / RADIANS;
/** The space between a part and the rectangle of its label, and between that
 *  and the frame's edge, in widths of the frame. */
const LABEL_PAD = 0.008;
/** The label's line and the height of its letters, in widths of the frame. */
export const LABEL_LINE = 0.0028;
export const LABEL_FONT = 0.022;

const refuse = (message) => {
  throw new Error(message);
};

// ---------------------------------------------------------------------------
// Values in a refusal, as Python spells them, so that the author reads one
// sentence whether the page or the script refuses the file. What JSON.parse does
// not keep is lost (`-1.0` is shown as `-1`), and an unprintable character is
// shown as it is.
// ---------------------------------------------------------------------------

/** A value of the file: `None`, `True`, `'text'`, `[1, 2]`. */
function repr(value) {
  if (value === null) return 'None';
  if (value === true) return 'True';
  if (value === false) return 'False';
  if (typeof value === 'string') {
    const quote = value.includes("'") && !value.includes('"') ? '"' : "'";
    const escaped = value.replace(/[\\\n\r\t]/g, (c) => ({
      '\\': '\\\\', '\n': '\\n', '\r': '\\r', '\t': '\\t',
    }[c]));
    return `${quote}${quote === "'" ? escaped.replaceAll("'", "\\'") : escaped}${quote}`;
  }
  if (Array.isArray(value)) return `[${value.map(repr).join(', ')}]`;
  if (typeof value === 'object') {
    return `{${Object.entries(value).map(([key, one]) => `${repr(key)}: ${repr(one)}`).join(', ')}}`;
  }
  return String(value);
}

/** Numbers already read as floats, as a list of them prints: `[30.0, 0.5]`. */
const floats = (values) => `[${values.map((v) => (Number.isInteger(v) ? `${v}.0` : `${v}`)).join(', ')}]`;

/** A number to six digits, as `format(value, "g")` writes it. */
function short(value) {
  const [digits, power] = value.toExponential(5).split('e');
  if (Number(power) >= -4 && Number(power) < 6) return String(Number(value.toPrecision(6)));
  return `${Number(digits)}e${power[0]}${power.slice(1).padStart(2, '0')}`;
}

function typeName(value) {
  if (value === null) return 'NoneType';
  if (Array.isArray(value)) return 'list';
  if (typeof value === 'string') return 'str';
  if (typeof value === 'boolean') return 'bool';
  return Number.isInteger(value) ? 'int' : 'float';
}

// ---------------------------------------------------------------------------
// The clip file
// ---------------------------------------------------------------------------

/** What the file gives for `key`, or `fallback` where it says nothing. */
const given = (obj, key, fallback = null) => (Object.hasOwn(obj, key) ? obj[key] : fallback);

function knownKeys(obj, known, where) {
  if (obj === null || typeof obj !== 'object' || Array.isArray(obj)) {
    refuse(`${where} is ${typeName(obj)}, not a JSON object`);
  }
  const unknown = Object.keys(obj).filter((key) => !known.includes(key)).sort();
  if (unknown.length) {
    refuse(`${where} has unknown key(s) ${unknown.map(repr).join(', ')}; known: ${known.join(', ')}`);
  }
}

function number(value, what, where, low = null, high = null) {
  if (typeof value !== 'number' || (low !== null && value < low) || (high !== null && value > high)) {
    const limits = (low === null ? '' : ` of at least ${short(low)}`)
      + (high === null ? '' : ` and at most ${short(high)}`);
    refuse(`${where}: ${what} must be a number${limits}, got ${repr(value)}`);
  }
  return value;
}

function numbers(value, count, what, where) {
  if (!Array.isArray(value) || value.length !== count || !value.every((v) => typeof v === 'number')) {
    refuse(`${where}: ${what} must be a list of ${count} numbers, got ${repr(value)}`);
  }
  return value;
}

function positive(value, what, where) {
  if (number(value, what, where) <= 0) refuse(`${where}: ${what} must be more than 0, got ${repr(value)}`);
  return value;
}

function textOf(value, what, where) {
  if (typeof value !== 'string' || !value.trim()) {
    refuse(`${where}: ${what} must be a non-empty string, got ${repr(value)}`);
  }
  return value.trim();
}

function color(value, what, where) {
  if (typeof value !== 'string' || !/^#[0-9a-fA-F]{6}$/.test(value)) {
    refuse(`${where}: ${what} must be a colour "#rrggbb", got ${repr(value)}`);
  }
  return value.toLowerCase();
}

function list(value, what, where) {
  if (!Array.isArray(value) || !value.length) {
    refuse(`${where}: ${what} must be a non-empty list, got ${repr(value)}`);
  }
  return value;
}

function entries(shot, name, where) {
  const value = given(shot, name, []);
  if (!Array.isArray(value)) refuse(`${where}: "${name}" must be a list, got ${repr(value)}`);
  return value;
}

function inOrder(times, where) {
  for (let i = 1; i < times.length; i += 1) {
    if (times[i] <= times[i - 1]) {
      refuse(`${where}: key ${i + 1} is at ${short(times[i])} s and the one before it at `
        + `${short(times[i - 1])} s; keys go in order of time`);
    }
  }
}

/** `[[time, value], ...]` with `read(value, spot)` for each value, in order of
 *  time. */
function readKeys(value, read, what, where) {
  const keys = list(value, what, where).map((key, i) => {
    const spot = `${where} key ${i + 1}`;
    if (!Array.isArray(key) || key.length !== 2) refuse(`${spot} must be [seconds, value], got ${repr(key)}`);
    return [number(key[0], 'its time', spot, 0), read(key[1], spot)];
  });
  inOrder(keys.map(([time]) => time), where);
  return keys;
}

function cameraKey(key, where) {
  knownKeys(key, CAMERA_KEYS, where);
  let look = given(key, 'look');
  if (typeof look !== 'string') look = numbers(look, 3, '"look", unless it names a part,', where);
  const angle = numbers(given(key, 'angle'), 2, '"angle" [ELEV, AZIM]', where);
  if (Math.abs(angle[0]) > 90) {
    refuse(`${where}: the elevation runs from -90 to 90, got ${short(angle[0])}`);
  }
  return {
    at: number(given(key, 'at'), '"at"', where, 0), look, angle, width: positive(given(key, 'width'), '"width"', where),
  };
}

function readShot(shot, where) {
  knownKeys(shot, SHOT_KEYS, where);
  const keys = list(given(shot, 'camera'), '"camera"', where)
    .map((key, i) => cameraKey(key, `${where} camera key ${i + 1}`));
  inOrder(keys.map((key) => key.at), `${where} camera`);
  for (let i = 1; i < keys.length; i += 1) {
    checkTurn(keys[i - 1].angle, keys[i].angle, `${where} camera keys ${i} and ${i + 1}`);
  }

  const joints = given(shot, 'joints', {});
  if (joints === null || typeof joints !== 'object' || Array.isArray(joints)) {
    refuse(`${where}: "joints" must be an object of joint ids, got ${repr(joints)}`);
  }
  const values = new Map(Object.entries(joints).map(([id, one]) => [id, readKeys(one,
    (value, spot) => number(value, 'its value', spot), 'its keys', `${where} joint ${repr(id)}`)]));

  const move = entries(shot, 'move', where).map((one, i) => {
    const spot = `${where} move ${i + 1}`;
    knownKeys(one, MOVE_KEYS, spot);
    return {
      part: textOf(given(one, 'part'), '"part"', spot),
      keys: readKeys(given(one, 'keys'), (value, at) => numbers(value, 3, '[dx, dy, dz]', at), '"keys"', spot),
    };
  });

  const seconds = positive(given(shot, 'seconds'), '"seconds"', where);
  const shown = entries(shot, 'labels', where).map((label, i) => {
    const spot = `${where} label ${i + 1}`;
    knownKeys(label, LABEL_KEYS, spot);
    const at = numbers(given(label, 'at', [0, seconds]), 2, '"at" [from, to]', spot);
    if (at[1] <= at[0]) refuse(`${spot}: "at" [from, to] must end after it starts, got ${floats(at)}`);
    if (at[0] >= seconds) {
      refuse(`${spot}: "at" [from, to] starts at ${short(at[0])} s of a shot ${short(seconds)} s `
        + 'long; the time runs from the start of the shot');
    }
    return {
      part: textOf(given(label, 'part'), '"part"', spot),
      text: textOf(given(label, 'text'), '"text"', spot),
      at,
      color: color(given(label, 'color', DEFAULT_LABEL_COLOR), '"color"', spot),
    };
  });

  // The blur is checked and dropped: a draft is drawn sharp all through.
  number(given(shot, 'blur', 0), '"blur"', where, 0, 1);
  return {
    seconds,
    camera: keys,
    joints: values,
    move,
    hide: entries(shot, 'hide', where).map((part, i) => textOf(part, `hide entry ${i + 1}`, where)),
    labels: shown,
  };
}

/** The clip file, checked and normalised: every key, type and order, nothing of
 *  the model. */
export function readClip(text) {
  let doc;
  try {
    doc = JSON.parse(text);
  } catch (error) {
    refuse(`the file is not valid JSON: ${error.message}`);
  }
  const where = 'the clip';
  knownKeys(doc, CLIP_KEYS, where);
  const size = numbers(given(doc, 'size', DEFAULT_SIZE), 2, '"size" [width, height]', where);
  if (size.some((side) => side < 2 || side % 2)) {
    refuse(`${where}: "size" must be two even numbers of pixels, as H.264 takes them, got ${repr(size)}`);
  }
  const fps = number(given(doc, 'fps', DEFAULT_FPS), '"fps"', where, 1);
  if (fps % 1) refuse(`${where}: "fps" must be a whole number, got ${short(fps)}`);
  return {
    view: textOf(given(doc, 'view', DEFAULT_VIEW), '"view"', where),
    size,
    fps,
    background: color(given(doc, 'background', DEFAULT_BACKGROUND), '"background"', where),
    music: 'music' in doc ? textOf(doc.music, '"music"', where) : null,
    shots: list(given(doc, 'shots'), '"shots"', where).map((shot, i) => readShot(shot, `shot ${i + 1}`)),
  };
}

// ---------------------------------------------------------------------------
// Vectors and placements
// ---------------------------------------------------------------------------

const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const scaled = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
const unit = (a) => scaled(a, 1 / Math.sqrt(dot3(a, a)));

/** The placement `inner`, given in the frame of `outer`, in the frame `outer`
 *  is given in. */
const placed = (outer, inner) => [add(outer[0], turned(outer[1], inner[0])), after(outer[1], inner[1])];

const smoothstep = (x) => x * x * (3 - 2 * x);

/** `[[time, value], ...]` at `t`: held outside the keys, smoothstep between two. */
function eased(keys, t) {
  if (t <= keys[0][0]) return keys[0][1];
  for (let i = 1; i < keys.length; i += 1) {
    const [start, a] = keys[i - 1];
    const [end, b] = keys[i];
    if (t < end) {
      const s = smoothstep((t - start) / (end - start));
      return Array.isArray(a) ? a.map((p, axis) => p + (b[axis] - p) * s) : a + (b - a) * s;
    }
  }
  return keys[keys.length - 1][1];
}

// ---------------------------------------------------------------------------
// The view document
// ---------------------------------------------------------------------------

/** The box of a mesh's flat vertex list. */
function boxOf(vertices) {
  const low = [Infinity, Infinity, Infinity];
  const high = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < vertices.length; i += 1) {
    const axis = i % 3;
    if (vertices[i] < low[axis]) low[axis] = vertices[i];
    if (vertices[i] > high[axis]) high[axis] = vertices[i];
  }
  return [low, high];
}

/**
 * The view document as `{ nodes, paths, leaves, joints }`.
 *
 * `nodes` is the tree with every parent before its children, each node with its
 * `id` in the viewer and the index of its parent; `paths` maps a tree path, the
 * names below the root joined by "/", to its node; a leaf carries the box of its
 * mesh in its own frame. A part at alpha 0 is no leaf: the page does not draw it,
 * so there is nothing of it to look at or to label.
 */
export function readScene(doc) {
  const nodes = [];
  const paths = new Map();
  const leaves = [];
  const joints = new Map((doc.joints || []).map((joint) => [joint.id, joint]));
  const walk = (entry, parent, path) => {
    const index = nodes.length;
    // An explode joint moves each node along the node's own `travel`.
    const joint = joints.get(entry.joint);
    nodes.push({
      id: entry.id, parent, loc: entry.loc,
      joint: joint && joint.type === 'explode' ? { ...joint, travel: entry.travel } : joint,
    });
    if (path) paths.set(path, index);
    for (const child of entry.parts || []) walk(child, index, path ? `${path}/${child.name}` : child.name);
    const { shape } = entry;
    if (shape && shape.triangles.length && entry.alpha > 0) {
      leaves.push({ node: index, path, box: boxOf(shape.vertices) });
    }
  };
  walk(doc, null, '');
  return { nodes, paths, leaves, joints };
}

/** How alike two words are, 0..1: `difflib.SequenceMatcher(None, a, b).ratio()`
 *  — twice the characters in the longest common run and, on either side of it,
 *  in the longest runs there, over the characters of both. */
function likeness(a, b) {
  const matched = (aLow, aHigh, bLow, bHigh) => {
    let [at, bt, size] = [aLow, bLow, 0];
    let runs = new Map();
    for (let i = aLow; i < aHigh; i += 1) {
      const next = new Map();
      for (let j = bLow; j < bHigh; j += 1) {
        if (a[i] !== b[j]) continue;
        const run = (runs.get(j - 1) || 0) + 1;
        next.set(j, run);
        if (run > size) [at, bt, size] = [i - run + 1, j - run + 1, run];
      }
      runs = next;
    }
    return size && size + matched(aLow, at, bLow, bt) + matched(at + size, aHigh, bt + size, bHigh);
  };
  return a.length + b.length ? (2 * matched(0, a.length, 0, b.length)) / (a.length + b.length) : 1;
}

/** The names of `known` a wrong `name` may have meant: the same last step of the
 *  path first, then the ones spelled alike, and where nothing is close the top
 *  of the tree. */
function near(name, known) {
  const step = (path) => path.slice(path.lastIndexOf('/') + 1);
  let found = known.filter((other) => step(other) === step(name)).slice(0, 5);
  const alike = known.map((other) => [likeness(other, name), other]).filter(([ratio]) => ratio >= 0.6)
    .sort((a, b) => b[0] - a[0] || (a[1] < b[1] ? 1 : -1)).slice(0, 5);
  found = [...found, ...alike.map(([, other]) => other).filter((other) => !found.includes(other))];
  if (!found.length) found = known.filter((other) => !other.includes('/')).slice(0, 12);
  return found.map(repr).join(', ') || 'it has none';
}

/** The build's view the clip is of, or the refusal of one it lacks. */
export function viewOfClip(clip, views) {
  const view = views.find((one) => one.id === clip.view);
  if (!view) {
    refuse(`${repr(clip.view)} is no view of this build; near it: ${near(clip.view, views.map((one) => one.id))}`);
  }
  return view;
}

/** Refuse a part or a joint the view lacks, a look or a label at a part with
 *  nothing to see, a shot that hides everything, and a joint value outside its
 *  limits. */
export function checkAgainst(clip, scene) {
  const view = repr(clip.view);
  const part = (name, where) => {
    if (!scene.paths.has(name)) {
      refuse(`${where}: ${repr(name)} is no part or group of the view ${view}; `
        + `near it: ${near(name, [...scene.paths.keys()])}`);
    }
  };
  const visible = (name, where) => {
    part(name, where);
    if (!leavesOf(scene, name).length) refuse(`${where}: ${repr(name)} has nothing to see in the view ${view}`);
  };
  clip.shots.forEach((shot, at) => {
    const where = `shot ${at + 1}`;
    shot.camera.forEach((key, i) => {
      if (typeof key.look === 'string') visible(key.look, `${where} camera key ${i + 1} "look"`);
    });
    shot.move.forEach((move, i) => part(move.part, `${where} move ${i + 1}`));
    shot.hide.forEach((name, i) => part(name, `${where} hide entry ${i + 1}`));
    if (!shownOf(scene, shot).length) refuse(`${where} hides every part of the view ${view}`);
    shot.labels.forEach((label, i) => visible(label.part, `${where} label ${i + 1}`));
    for (const [id, keys] of shot.joints) {
      const joint = scene.joints.get(id);
      if (!joint) {
        refuse(`${where}: ${repr(id)} is no joint of the view ${view}; near it: `
          + near(id, [...scene.joints.keys()]));
      }
      const [low, high] = joint.limits;
      keys.forEach(([, value], i) => {
        if (value < low || value > high) {
          refuse(`${where} joint ${repr(id)} key ${i + 1}: ${short(value)} is outside its `
            + `limits ${short(low)}..${short(high)}`);
        }
      });
    }
  });
}

// ---------------------------------------------------------------------------
// A shot at a moment: parts, camera, labels
// ---------------------------------------------------------------------------

/**
 * Every node at `t`, by its index in `scene.nodes`: `own` is where it stands in
 * its parent's frame, `stands` where that puts it in the view's.
 *
 * The joints compose down the tree. The offsets of `move` are in the view's
 * frame and add up over a node and the groups it is in, whatever the joints do,
 * so each goes into the frame of the node's parent.
 */
export function standing(scene, shot, t) {
  const offsets = new Map();
  for (const { part, keys } of shot.move) {
    const index = scene.paths.get(part);
    offsets.set(index, add(offsets.get(index) || [0, 0, 0], eased(keys, t)));
  }
  const own = [];
  const stands = [];
  scene.nodes.forEach(({ parent, loc, joint }, index) => {
    const outer = parent === null ? null : stands[parent];
    const keys = joint && shot.joints.get(joint.id);
    let here = keys ? jointPose(joint, eased(keys, t), loc) : loc;
    const offset = offsets.get(index);
    if (offset) {
      const [x, y, z, w] = outer ? outer[1] : [0, 0, 0, 1];
      here = [add(here[0], turned([-x, -y, -z, w], offset)), here[1]];
    }
    own.push(here);
    stands.push(outer ? placed(outer, here) : here);
  });
  return { own, stands };
}

/** Where every leaf stands at `t`, in the view's frame, in the order of
 *  `scene.leaves`. */
export function placements(scene, shot, t) {
  const { stands } = standing(scene, shot, t);
  return scene.leaves.map(({ node }) => stands[node]);
}

/** The indices of the leaves at or below a tree path. */
function leavesOf(scene, path) {
  return scene.leaves.flatMap((leaf, index) => (leaf.path === path || leaf.path.startsWith(`${path}/`) ? [index] : []));
}

/** The indices of the leaves the shot hides. */
const hiddenOf = (scene, shot) => new Set(shot.hide.flatMap((part) => leavesOf(scene, part)));

/** The indices of the leaves the shot shows. */
function shownOf(scene, shot) {
  const hidden = hiddenOf(scene, shot);
  return scene.leaves.flatMap((_, index) => (hidden.has(index) ? [] : [index]));
}

/** The leaves a part's box goes round: the ones the shot shows, or all of a part
 *  hidden whole. A hidden cable does not widen the box of the unit it belongs
 *  to. */
function seenOf(scene, shot, path) {
  const hidden = hiddenOf(scene, shot);
  const leaves = leavesOf(scene, path);
  const seen = leaves.filter((index) => !hidden.has(index));
  return seen.length ? seen : leaves;
}

/** The corners of the leaves' own boxes, in the view's frame. */
const corners = (scene, leaves, stands) => leaves.flatMap((index) => {
  const [position, quaternion] = stands[index];
  const { box } = scene.leaves[index];
  return [0, 1, 2, 3, 4, 5, 6, 7].map((corner) => add(position,
    turned(quaternion, [0, 1, 2].map((axis) => box[(corner >> axis) & 1][axis]))));
});

/** The lowest and the highest of each coordinate over `points`. */
function bounds(points) {
  const low = [...points[0]];
  const high = [...points[0]];
  for (const point of points) {
    point.forEach((value, axis) => {
      if (value < low[axis]) low[axis] = value;
      if (value > high[axis]) high[axis] = value;
    });
  }
  return [low, high];
}

/** The point a camera key looks at: its own, or the centre of the box the part
 *  has at the key's time. It does not follow the part after that, so a part
 *  drops into a still frame. */
function lookedAt(scene, shot, key) {
  if (typeof key.look !== 'string') return key.look;
  const [low, high] = bounds(corners(scene, seenOf(scene, shot, key.look), placements(scene, shot, key.at)));
  return scaled(add(low, high), 0.5);
}

const vertical = (angle) => Math.abs(angle[0]) > VERTICAL;

/** The unit vector from the looked-at point to the camera; exactly along Z past
 *  VERTICAL. */
function towardOf(angle) {
  if (vertical(angle)) return [0, 0, Math.sign(angle[0])];
  const [elevation, azimuth] = angle.map((degrees) => degrees * RADIANS);
  return [Math.cos(elevation) * Math.cos(azimuth), Math.cos(elevation) * Math.sin(azimuth), Math.sin(elevation)];
}

/** The unit vector `s` of the way from `a` to `b` on their great circle. */
function between(a, b, s) {
  const normal = cross3(a, b);
  const turn = Math.atan2(Math.sqrt(dot3(normal, normal)), dot3(a, b));
  if (turn < 1e-9) return b;
  return unit(add(scaled(a, Math.sin((1 - s) * turn)), scaled(b, Math.sin(s * turn))));
}

/** Refuse a turn that is no single great circle or passes straight over the
 *  model, where a level picture would have to spin about its centre. */
function checkTurn(one, other, where) {
  const [a, b] = [towardOf(one), towardOf(other)];
  if (dot3(a, b) < -0.9999) {
    refuse(`${where}: the angles ${floats(one)} and ${floats(other)} are opposite, so no one way `
      + 'leads from one to the other; put a key between them');
  }
  if (vertical(one) || vertical(other)) return;
  let top = 0;
  for (let step = 0; step <= 200; step += 1) top = Math.max(top, Math.abs(between(a, b, step / 200)[2]));
  if (top > Math.sin(VERTICAL * RADIANS)) {
    refuse(`${where}: the shortest way from ${floats(one)} to ${floats(other)} passes straight over `
      + 'the model; put a key between them on the side the camera goes round');
  }
}

/** The picture's right for a level horizon; `azimuth` settles it for a vertical
 *  camera. */
function levelRight(toward, azimuth) {
  if (Math.abs(toward[2]) > 1 - 1e-12) return [-Math.sin(azimuth * RADIANS), Math.cos(azimuth * RADIANS), 0];
  return unit([-toward[1], toward[0], 0]);
}

/** How far, in degrees about the line of sight, the picture of a key is turned
 *  from level: 0 but for a vertical one, where +Y is up. */
function rollOf(angle, azimuth) {
  if (!vertical(angle)) return 0;
  const toward = towardOf(angle);
  const level = levelRight(toward, azimuth);
  const right = [toward[2], 0, 0];
  return Math.atan2(dot3(cross3(level, right), toward), dot3(level, right)) / RADIANS;
}

/**
 * `{ right, up, toward }` of the camera `s` of the way from angle `one` to angle
 * `other`: the direction goes along the great circle and the horizon stays
 * level. A vertical key has its own up, so a move that starts or ends at one
 * turns the picture on the way.
 */
function frameOf(one, other, s) {
  const toward = between(towardOf(one), towardOf(other), s);
  // Next to a vertical key the way runs along the meridian of the other one.
  const azimuth = (vertical(one) ? other : one)[1];
  const first = rollOf(one, azimuth);
  const step = rollOf(other, azimuth) - first + 180;
  const turn = step - 360 * Math.floor(step / 360) - 180;
  const right = turned(aboutAxis(toward, first + turn * s), levelRight(toward, azimuth));
  return { right, up: cross3(toward, right), toward };
}

/** The focal length in widths of the frame: the distance at which it covers its
 *  own width. */
const focal = (size) => Math.max(...size) / size[0] / 2 / Math.tan((FIELD_OF_VIEW * RADIANS) / 2);

/** The camera at `t`: `target`, `right`, `up`, `toward` (from the target to the
 *  camera), `width`, `distance` and `eye`. */
export function camera(scene, shot, t, size) {
  const keys = shot.camera;
  const later = keys.findIndex((key) => t < key.at);
  const next = later < 0 ? keys.length : later;
  const one = keys[Math.max(next - 1, 0)];
  const other = keys[Math.min(next, keys.length - 1)];
  const s = one === other ? 0 : smoothstep((t - one.at) / (other.at - one.at));
  const [a, b] = [lookedAt(scene, shot, one), lookedAt(scene, shot, other)];
  const target = add(a, scaled(sub(b, a), s));
  const width = one.width + (other.width - one.width) * s;
  const distance = width * focal(size);
  const { right, up, toward } = frameOf(one.angle, other.angle, s);
  return { target, right, up, toward, width, distance, eye: add(target, scaled(toward, distance)) };
}

/** A point on the picture, in pixels from its top left corner, or null behind
 *  the camera. */
function projected(view, size, point) {
  const ray = sub(point, view.eye);
  const depth = -dot3(ray, view.toward);
  if (depth <= 0) return null;
  const scale = (size[0] * focal(size)) / depth;
  return [size[0] / 2 + dot3(ray, view.right) * scale, size[1] / 2 - dot3(ray, view.up) * scale];
}

/**
 * The labels on screen at `t`: `{ text, color, box: [left, top, right, bottom] }`.
 * One that ends when another starts is gone by then.
 *
 * The box goes round the picture of the part's box and stops short of the
 * frame's edge; a part out of the frame has none.
 */
export function labels(scene, shot, t, size) {
  const current = shot.labels.filter(({ at }) => at[0] <= t && t < at[1]);
  if (!current.length) return [];
  const pad = LABEL_PAD * size[0];
  const view = camera(scene, shot, t, size);
  const stands = placements(scene, shot, t);
  return current.flatMap((label) => {
    const points = corners(scene, seenOf(scene, shot, label.part), stands)
      .map((point) => projected(view, size, point)).filter(Boolean);
    if (!points.length) return [];
    const [low, high] = bounds(points);
    const box = [Math.max(low[0] - pad, pad), Math.max(low[1] - pad, pad),
      Math.min(high[0] + pad, size[0] - pad), Math.min(high[1] + pad, size[1] - pad)];
    return box[0] < box[2] && box[1] < box[3] ? [{ text: label.text, color: label.color, box }] : [];
  });
}

/** The colour of the letters on a tag of `tag`, "#rrggbb": black over a light
 *  one, else white. */
export function inkOver(tag) {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(tag.slice(at, at + 2), 16) / 255)
    .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 ? '#000000' : '#ffffff';
}

// ---------------------------------------------------------------------------
// The clip as a whole
// ---------------------------------------------------------------------------

/** The nearest whole number, a half going to the even one, as Python rounds. */
export function rounded(value) {
  const floor = Math.floor(value);
  if (value - floor !== 0.5) return Math.round(value);
  return floor % 2 ? floor + 1 : floor;
}

export const frameCount = (shot, fps) => Math.max(1, rounded(shot.seconds * fps));

/** The box round all the shot shows, wherever it goes in the shot, as its lowest
 *  and highest corner. A frame more is taken on each side, as the video has it
 *  for the blur of the first and the last. */
export function extent(scene, shot, fps) {
  const shown = shownOf(scene, shot);
  const points = [];
  for (let frame = -1; frame <= frameCount(shot, fps); frame += 1) {
    points.push(...bounds(corners(scene, shown, placements(scene, shot, frame / fps))));
  }
  return bounds(points);
}

/** The seconds each shot starts at, and the end of the clip after them. */
export function timesOf(clip) {
  const times = [0];
  for (const shot of clip.shots) times.push(times[times.length - 1] + shot.seconds);
  return times;
}

/** The shot at a time of the whole clip and the time in it, as `[shot, t]`. A
 *  cut belongs to the shot after it, and the end of the clip to the last one. */
export function shotAt(clip, seconds) {
  let left = seconds;
  for (const shot of clip.shots.slice(0, -1)) {
    // A hair less than the shot is the cut itself: decimal seconds do not subtract exactly.
    if (left < shot.seconds - 1e-9) return [shot, left];
    left = Math.max(left - shot.seconds, 0);
  }
  return [clip.shots[clip.shots.length - 1], left];
}

/** The frame of the video that shows `seconds` of the clip, as its shot and the
 *  time in it the frame is of. */
export function frameAt(clip, seconds) {
  const [shot, t] = shotAt(clip, seconds);
  return [shot, Math.min(rounded(t * clip.fps), frameCount(shot, clip.fps) - 1) / clip.fps];
}
