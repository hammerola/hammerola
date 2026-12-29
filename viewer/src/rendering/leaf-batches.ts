import * as THREE from "three";
import type { LineSegments2 } from "three/examples/jsm/lines/LineSegments2.js";
import type { LineSegmentsGeometry } from "three/examples/jsm/lines/LineSegmentsGeometry.js";
import { COMPONENT_ID_ATTRIBUTE, applyComponentIds } from "./id-picking.js";
import { GRAIN_ATTRIBUTE } from "./grain.js";
import { isObjectGroup, type ObjectGroup } from "../scene/objectgroup.js";
import type { CompoundGroup } from "../scene/nestedgroup.js";
import { disposeGeometry } from "../utils/utils.js";
import { gpuTracker } from "../utils/gpu-tracker.js";

/**
 * Draws the leaves of a model that look alike as one object.
 *
 * Every leaf has meshes and materials of its own, and a frame of depth peeling
 * renders the scene eleven times, so a frame costs a few objects per leaf in
 * every pass. Two leaves of one colour are the same draw but for their
 * triangles, so for the length of a frame {@link LeafBatches.draw} puts in the
 * place of the model's tree a flat list: a merged object for each set of equal
 * ones, and what has no equal as it is.
 *
 * The tree is not changed: outside a frame it is what it was, and the leaves'
 * own objects stay what everything else reads and writes (visibility, colour,
 * placement, bounds, measuring, the section). Nobody tells this module of a
 * change either. Each frame reads the state of every leaf again, so a leaf
 * leaves its batch on the frame its state differs and returns on the frame it
 * is equal again.
 *
 * Hover and selection keep a leaf in its batch: they live in a texture the
 * shader looks up by the component id each vertex carries (highlight.ts), and
 * the pick passes read the same id.
 */

/** What of a translucent leaf a drawn object holds; the peeling treats the two apart. */
const enum Role {
  /** Not translucent, or drawn as if it were not. */
  None,
  Face,
  Line,
}

/** The objects that draw this frame's translucent leaves. */
export interface Translucent {
  /** Their front and back faces. */
  faces: THREE.Mesh[];
  /** Their edges and vertices. */
  lines: THREE.Object3D[];
}

type Drawable = THREE.Mesh | THREE.Points | LineSegments2;

/** Where a group stood when it was first drawn: what a batch's vertices are baked in. */
interface Place {
  id: number;
  world: THREE.Matrix4;
}

/** One leaf's share of a merged geometry. */
interface Part {
  id: number;
  geometry: THREE.BufferGeometry;
  place: Place;
}

/** What is remembered of an object of the tree from frame to frame. */
interface Seen {
  object: THREE.Object3D;
  /** Its local matrix when it was first drawn. */
  rest: THREE.Matrix4;
  place: Place;
}

/** What is remembered of a drawable on top of that: the state `key` was made of. */
interface SeenDrawable extends Seen {
  object: Drawable;
  geometry: THREE.BufferGeometry | null;
  material: THREE.Material | null;
  version: number;
  layout: string | null;
  program: string;
  part: Part | null;
  role: Role;
  carrier: Seen | null;
  state: unknown[];
  /** Equal for drawables that one draw call can stand for. */
  key: string;
}

/** A merged geometry, shared by the batches of the same parts (fronts and backs). */
interface Merged {
  geometry: THREE.BufferGeometry;
  /** The last frame that drew it. */
  frame: number;
}

/** The drawables of one key. */
interface Cell {
  first: SeenDrawable;
  parts: Part[];
  /** How many of `parts` this frame has filled in so far. */
  count: number;
  changed: boolean;
  batch: Drawable | null;
  merged: Merged | null;
}

const IDENTITY = new THREE.Matrix4();
const _normalMatrix = new THREE.Matrix3();
const _box = new THREE.Box3();

/**
 * The materials the leaves' own looks are made of. Another one (a texture, the
 * zebra stripes) is set up for one leaf's geometry, which is drawn alone. A
 * physical material is a leaf's look only when it is marked as one
 * (`userData.surface`): the library's Studio tab makes others, whose looks
 * {@link STATE} does not tell apart.
 */
const MATERIALS = new Set([
  "MeshStandardMaterial",
  "MeshPhysicalMaterial",
  "MeshBasicMaterial",
  "LineMaterial",
  "PointsMaterial",
]);

/**
 * Everything a leaf's look is made of, besides its shader program. A property
 * missing here is taken from one leaf of a batch for all of them.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const STATE: readonly ((object: Drawable, material: any) => unknown)[] = [
  (object) => object.renderOrder,
  (object) => object.layers.mask,
  (object) => object.castShadow,
  (object) => object.receiveShadow,
  (object) => object.onBeforeRender,
  (_, material) => material.color.r,
  (_, material) => material.color.g,
  (_, material) => material.color.b,
  (_, material) => material.opacity,
  (_, material) => material.transparent,
  (_, material) => material.side,
  (_, material) => material.depthTest,
  (_, material) => material.depthWrite,
  (_, material) => material.polygonOffset,
  (_, material) => material.polygonOffsetFactor,
  (_, material) => material.polygonOffsetUnits,
  (_, material) => material.clippingPlanes,
  (_, material) => material.clipIntersection,
  (_, material) => material.toneMapped,
  (_, material) => material.envMap,
  (_, material) => material.metalness,
  (_, material) => material.roughness,
  (_, material) => material.clearcoat,
  (_, material) => material.clearcoatRoughness,
  (_, material) => material.userData.grain?.depth.value,
  (_, material) => material.userData.grain?.period.value.x,
  (_, material) => material.userData.grain?.period.value.y,
  (_, material) => material.linewidth,
  (_, material) => material.size,
];

/** The attributes a merged geometry carries; a layout names those a leaf has. */
const ATTRIBUTES = [
  "position",
  "normal",
  COMPONENT_ID_ATTRIBUTE,
  GRAIN_ATTRIBUTE,
];

/** How a drawable's geometry merges with its equals, null when it does not. */
function layoutOf(object: Drawable): string | null {
  const { geometry } = object;
  const material = object.material as THREE.MeshBasicMaterial;
  if (!MATERIALS.has(material.type) || material.map || material.vertexColors) {
    return null;
  }
  if (material.type === "MeshPhysicalMaterial" && !material.userData.surface) {
    return null;
  }
  const names = ATTRIBUTES.filter((name) => geometry.hasAttribute(name)).join();
  if ((object as LineSegments2).isLineSegments2) return `lines ${names}`;
  if ((object as THREE.Points).isPoints) return `points ${names}`;
  return geometry.index !== null ? `faces ${names}` : null;
}

/** Whether a leaf's faces are shown and seen through. */
function isTranslucent(leaf: ObjectGroup): boolean {
  const front = leaf.front;
  return (
    front !== null &&
    front.visible &&
    front.material.visible &&
    front.material.opacity < 1
  );
}

/** Attribute `name` of every part in one array, each part in its place. */
function mergeAttribute(
  parts: readonly Part[],
  name: string,
): THREE.TypedArray {
  // A fat line keeps the two ends of a segment in one buffer under two names.
  const arrays = parts.map(({ geometry }) => {
    const attribute = geometry.getAttribute(name);
    return (attribute as THREE.InterleavedBufferAttribute)
      .isInterleavedBufferAttribute
      ? (attribute as THREE.InterleavedBufferAttribute).data.array
      : attribute.array;
  });
  const length = arrays.reduce((sum, array) => sum + array.length, 0);
  const merged = new (arrays[0].constructor as new (
    length: number,
  ) => THREE.TypedArray)(length);
  let at = 0;
  parts.forEach(({ place }, i) => {
    merged.set(arrays[i], at);
    // Ids stand nowhere, and the grain stays in its leaf's own frame.
    if (
      name !== COMPONENT_ID_ATTRIBUTE &&
      name !== GRAIN_ATTRIBUTE &&
      !place.world.equals(IDENTITY)
    ) {
      const placed = new THREE.BufferAttribute(
        merged.subarray(at, at + arrays[i].length),
        3,
      );
      if (name === "normal") {
        placed.applyNormalMatrix(_normalMatrix.getNormalMatrix(place.world));
      } else {
        placed.applyMatrix4(place.world);
      }
    }
    at += arrays[i].length;
  });
  return merged;
}

/** The fat lines of `parts` as one geometry. */
function mergeLines(parts: readonly Part[]): THREE.BufferGeometry {
  const { geometry: first } = parts[0];
  const merged = new (first.constructor as new () => LineSegmentsGeometry)();
  merged.setPositions(mergeAttribute(parts, "instanceStart") as Float32Array);
  if (first.hasAttribute(COMPONENT_ID_ATTRIBUTE)) {
    const ids = mergeAttribute(parts, COMPONENT_ID_ATTRIBUTE) as Uint32Array;
    applyComponentIds(merged, ids, true);
  }
  return merged;
}

/** The meshes or point clouds of `parts` as one geometry. */
function mergeVertices(parts: readonly Part[]): THREE.BufferGeometry {
  const { geometry: first } = parts[0];
  const merged = new THREE.BufferGeometry();
  for (const name of ATTRIBUTES) {
    if (!first.hasAttribute(name)) continue;
    const array = mergeAttribute(parts, name);
    if (name === COMPONENT_ID_ATTRIBUTE) {
      applyComponentIds(merged, array as Uint32Array);
    } else {
      merged.setAttribute(name, new THREE.BufferAttribute(array, 3));
    }
  }
  if (first.index !== null) {
    const index = new Uint32Array(
      parts.reduce((sum, { geometry }) => sum + geometry.index!.count, 0),
    );
    let at = 0;
    let base = 0;
    for (const { geometry } of parts) {
      const { array } = geometry.index!;
      for (let i = 0; i < array.length; i++) index[at + i] = array[i] + base;
      at += array.length;
      base += geometry.getAttribute("position").count;
    }
    merged.setIndex(new THREE.BufferAttribute(index, 1));
  }
  const box = new THREE.Box3();
  for (const { geometry, place } of parts) {
    if (geometry.boundingBox === null) geometry.computeBoundingBox();
    box.union(_box.copy(geometry.boundingBox!).applyMatrix4(place.world));
  }
  merged.boundingBox = box;
  merged.boundingSphere = box.getBoundingSphere(new THREE.Sphere());
  return merged;
}

export class LeafBatches {
  private _seen = new WeakMap<THREE.Object3D, Seen>();
  /** The part of a geometry last asked for, so a leaf's front and back share one. */
  private _parts = new WeakMap<THREE.BufferGeometry, Part>();
  private readonly _cells = new Map<string, Cell>();
  /** Merged geometries by the ids of their parts. */
  private readonly _merged = new Map<string, Merged>();
  /** Whether this frame has added to them. */
  private _mergedNew = false;
  private _names = new WeakMap<object, number>();
  private _lastId = 0;
  private _frame = 0;
  private _objects: THREE.Object3D[] = [];
  private _translucent: Translucent = { faces: [], lines: [] };

  /**
   * Run `passes`, which render `scene` any number of times, with the leaves
   * under `root` batched. World matrices are brought up to date once, before
   * the passes, instead of by each `renderer.render`.
   */
  draw(
    scene: THREE.Scene,
    root: THREE.Object3D,
    passes: (translucent: Translucent) => void,
  ): void {
    scene.updateMatrixWorld();
    this._gather(root);
    const { children } = root;
    const autoUpdate = scene.matrixWorldAutoUpdate;
    try {
      root.children = this._objects;
      scene.matrixWorldAutoUpdate = false;
      passes(this._translucent);
    } finally {
      root.children = children;
      scene.matrixWorldAutoUpdate = autoUpdate;
    }
  }

  /** Release the merged geometries and forget the model. */
  dispose(): void {
    for (const { geometry } of this._merged.values()) disposeGeometry(geometry);
    this._merged.clear();
    this._cells.clear();
    this._seen = new WeakMap();
    this._parts = new WeakMap();
    this._names = new WeakMap();
    this._objects = [];
    this._translucent = { faces: [], lines: [] };
  }

  /** Fill in what this frame draws under `root`. */
  private _gather(root: THREE.Object3D): void {
    this._frame++;
    this._objects = [];
    this._translucent = { faces: [], lines: [] };
    for (const cell of this._cells.values()) cell.count = 0;

    this._visit(root, null, null, Role.None);

    for (const [key, cell] of this._cells) {
      if (cell.count === 0) {
        this._cells.delete(key);
        continue;
      }
      if (cell.parts.length !== cell.count) {
        cell.parts.length = cell.count;
        cell.changed = true;
      }
      const object =
        cell.count === 1 ? cell.first.object : this._batch(cell);
      this._objects.push(object);
      if (cell.first.role === Role.Face) {
        this._translucent.faces.push(object as THREE.Mesh);
      } else if (cell.first.role === Role.Line) {
        this._translucent.lines.push(object);
      }
    }
    // What this frame does not draw is kept until something new is merged:
    // showing a single leaf and then all of them again merges nothing.
    if (!this._mergedNew) return;
    this._mergedNew = false;
    for (const [parts, merged] of this._merged) {
      if (merged.frame === this._frame) continue;
      disposeGeometry(merged.geometry);
      this._merged.delete(parts);
    }
  }

  /**
   * Put `object` and what is under it where this frame draws it.
   *
   * `carrier` is the nearest ancestor that has moved since it was first drawn
   * (a joint, the exploded view), the root if none has: everything under it
   * still stands as it was baked relative to it, so it can share a batch only
   * with what is carried by the same group.
   */
  private _visit(
    object: THREE.Object3D,
    parent: Seen | null,
    carrier: Seen | null,
    role: Role,
  ): void {
    if (!object.visible) return;
    const isLeaf = isObjectGroup(object);
    const { geometry, material } = object as THREE.Mesh;
    if (!isLeaf && (object as CompoundGroup).isCompoundGroup !== true) {
      if (!geometry || !material || object.children.length > 0) {
        this._objects.push(object);
        return;
      }
      if ((material as THREE.Material).visible === false) return;
    }

    const seen = this._see(object, parent);
    if (carrier === null || !object.matrix.equals(seen.rest)) carrier = seen;
    if (geometry) {
      this._put(seen as SeenDrawable, carrier, role);
      return;
    }
    const translucent = isLeaf && isTranslucent(object);
    for (const child of object.children) {
      let childRole = Role.None;
      if (translucent) {
        const { front, back, edges, vertices } = object;
        if (child === front || child === back) childRole = Role.Face;
        else if (child === edges || child === vertices) childRole = Role.Line;
      }
      this._visit(child, seen, carrier, childRole);
    }
  }

  private _see(object: THREE.Object3D, parent: Seen | null): Seen {
    let seen = this._seen.get(object);
    if (seen === undefined) {
      const still = parent !== null && object.matrix.equals(IDENTITY);
      const world = (parent?.place.world ?? IDENTITY).clone();
      const drawable: Partial<SeenDrawable> = {
        object: object as Drawable,
        rest: still ? IDENTITY : object.matrix.clone(),
        place: still
          ? parent.place
          : { id: ++this._lastId, world: world.multiply(object.matrix) },
        geometry: null,
        material: null,
        carrier: null,
        state: [],
      };
      seen = drawable as SeenDrawable;
      this._seen.set(object, seen);
    }
    return seen;
  }

  /** Add a drawable to the cell of its equals, or to the list when it has none. */
  private _put(seen: SeenDrawable, carrier: Seen, role: Role): void {
    this._refresh(seen, carrier, role);
    const part = seen.part;
    if (part === null) {
      this._objects.push(seen.object);
      if (role === Role.Face) {
        this._translucent.faces.push(seen.object as THREE.Mesh);
      } else if (role === Role.Line) {
        this._translucent.lines.push(seen.object);
      }
      return;
    }
    let cell = this._cells.get(seen.key);
    if (cell === undefined) {
      cell = {
        first: seen,
        parts: [],
        count: 0,
        changed: true,
        batch: null,
        merged: null,
      };
      this._cells.set(seen.key, cell);
    }
    if (cell.count === 0) cell.first = seen;
    if (cell.parts[cell.count] !== part) {
      cell.parts[cell.count] = part;
      cell.changed = true;
    }
    cell.count++;
  }

  /** Bring `seen` up to date with its object; the key is made again only on a change. */
  private _refresh(seen: SeenDrawable, carrier: Seen, role: Role): void {
    const { object, state } = seen;
    const geometry = object.geometry;
    const material = object.material as THREE.Material;
    let same = seen.role === role && seen.carrier === carrier;
    seen.role = role;
    seen.carrier = carrier;
    if (seen.geometry !== geometry || seen.material !== material) {
      seen.geometry = geometry;
      seen.material = material;
      seen.version = -1;
      seen.layout = layoutOf(object);
      seen.part =
        seen.layout === null ? null : this._partOf(geometry, seen.place);
      same = false;
    }
    if (seen.layout === null) return;
    // A program changes only together with the version, which three compiles by.
    if (seen.version !== material.version) {
      seen.version = material.version;
      const program = material.customProgramCacheKey();
      if (seen.program !== program) {
        seen.program = program;
        same = false;
      }
    }
    for (let i = 0; i < STATE.length; i++) {
      const value = STATE[i](object, material);
      if (state[i] !== value) {
        state[i] = value;
        same = false;
      }
    }
    if (same) return;
    seen.key = [
      role,
      carrier.object.id,
      seen.layout,
      ...state.map((value) => this._name(value)),
      seen.program,
    ].join("|");
  }

  private _partOf(geometry: THREE.BufferGeometry, place: Place): Part {
    let part = this._parts.get(geometry);
    if (part === undefined || part.place !== place) {
      part = { id: ++this._lastId, geometry, place };
      this._parts.set(geometry, part);
    }
    return part;
  }

  /** A value of {@link STATE} as text: a list by its items, an object by its identity. */
  private _name(value: unknown): string {
    if (Array.isArray(value)) {
      return value.map((item) => this._name(item)).join();
    }
    if (
      value === null ||
      (typeof value !== "object" && typeof value !== "function")
    ) {
      return String(value);
    }
    let id = this._names.get(value);
    if (id === undefined) {
      id = ++this._lastId;
      this._names.set(value, id);
    }
    return `#${id}`;
  }

  /** The one object that draws a cell of several drawables. */
  private _batch(cell: Cell): Drawable {
    const { object, carrier, layout, material } = cell.first;
    if (cell.changed || cell.merged === null) {
      cell.changed = false;
      cell.merged = this._merge(cell.parts, layout!);
    }
    cell.merged.frame = this._frame;
    const { geometry } = cell.merged;
    // Of the same class as what it stands for: a mesh, points or fat lines.
    cell.batch ??= new (object.constructor as typeof THREE.Mesh)(
      geometry,
      material!,
    );
    const batch = cell.batch;
    batch.geometry = geometry;
    batch.material = material!;
    batch.renderOrder = object.renderOrder;
    batch.layers.mask = object.layers.mask;
    batch.castShadow = object.castShadow;
    batch.customDepthMaterial = object.customDepthMaterial;
    batch.receiveShadow = object.receiveShadow;
    batch.onBeforeRender = object.onBeforeRender;
    batch.matrixWorld
      .copy(carrier!.place.world)
      .invert()
      .premultiply(carrier!.object.matrixWorld);
    return batch;
  }

  private _merge(parts: readonly Part[], layout: string): Merged {
    const key = parts.map(({ id }) => id).join();
    let merged = this._merged.get(key);
    if (merged === undefined) {
      const geometry = gpuTracker.trackGeometry(
        layout.startsWith("lines") ? mergeLines(parts) : mergeVertices(parts),
        "BufferGeometry (leaf batch)",
      );
      merged = { geometry, frame: this._frame };
      this._merged.set(key, merged);
      this._mergedNew = true;
    }
    return merged;
  }
}
