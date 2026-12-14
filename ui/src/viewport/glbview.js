// A view's GLB, turned back into the document its JSON parses into.
//
// The build writes every view twice (src/cadbuild/viewglb.py): the JSON the
// hub's own readers stay on, and a GLB the page loads instead — the document
// itself in the root's `extras.view`, each leaf's four mesh buffers moved into
// a glTF node of its own (`extras.leaf` counts the leaves depth first), and
// left in the document as `[]`. Positions and normals are 16-bit integers under
// KHR_mesh_quantization, the node's transform scaling them back, and the
// buffers are compressed with EXT_meshopt_compression.
//
// Positions were written where the viewer draws them, through the leaf's
// placement (the `loc` of the root, of every group above it and its own), so
// one grid covers the view as drawn and flush faces of differently placed
// parts stay flush. They are taken back through the inverse of that placement
// to the leaf's own frame, which the document's `loc` places them from as it
// does the JSON's. Normals were left in the leaf's frame.
//
// What comes out is the document `JSON.parse` gives for the JSON, with those
// four buffers as typed arrays — `Float32Array` vertices, normals and flat
// edges, `Uint32Array` triangles — the shape the library's own binary format
// decodes to (`viewer/src/utils/decode-instances.ts`), which it renders and
// picks from as it does nested arrays.
//
// Pure: the meshopt decoder is handed in (library.js loads it by URL), so the
// suite decodes the committed fixture with the same file the page uses.

/** The root `extras` key the document travels under (`DOCUMENT_KEY` in
 *  src/cadbuild/viewglb.py). */
const DOCUMENT_KEY = "view";
const GLB_MAGIC = 0x46546c67;
const CHUNK_JSON = 0x4e4f534a;
const CHUNK_BIN = 0x004e4942;
const MODE_POINTS = 0;
const MODE_LINES = 1;
const MODE_TRIANGLES = 4;
const COMPONENTS = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4 };
// componentType -> typed array, and the divisor a normalized one is read with.
const TYPES = {
  5120: [Int8Array, 127],
  5121: [Uint8Array, 255],
  5122: [Int16Array, 32767],
  5123: [Uint16Array, 65535],
  5125: [Uint32Array, 0],
  5126: [Float32Array, 0],
};

/** The document a view's GLB carries, with its leaves' meshes put back.
 *  `bytes` is the file (ArrayBuffer or Uint8Array), `decoder` three's
 *  `MeshoptDecoder`. Throws on anything that is not such a file. */
export async function viewFromGlb(bytes, decoder) {
  const { json, bin } = chunks(bytes);
  const doc = json.extras && json.extras[DOCUMENT_KEY];
  if (!doc || typeof doc !== "object") throw new Error("the GLB carries no view document");
  await decoder.ready;
  const views = [];
  const view = (index) => views[index] || (views[index] = bufferView(json, bin, index, decoder));
  const leaves = [];
  walk(doc, leaves, IDENTITY);
  const filled = new Set();
  for (const node of json.nodes || []) {
    const index = node.extras && node.extras.leaf;
    const leaf = leaves[index];
    if (!leaf) throw new Error(`GLB node ${JSON.stringify(node.name)} names no leaf of the document`);
    fill(leaf.node.shape, node, json, view, leaf.placement);
    filled.add(index);
  }
  if (filled.size !== leaves.length) {
    throw new Error(`the GLB has meshes for ${filled.size} of its ${leaves.length} leaves`);
  }
  return doc;
}

/** The GLB's JSON, parsed, and its binary chunk. */
function chunks(bytes) {
  const all = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const data = new DataView(all.buffer, all.byteOffset, all.byteLength);
  if (all.byteLength < 20 || data.getUint32(0, true) !== GLB_MAGIC || data.getUint32(4, true) !== 2) {
    throw new Error("not a glTF 2.0 binary");
  }
  let json = null;
  let bin = new Uint8Array(0);
  for (let at = 12; at + 8 <= all.byteLength;) {
    const length = data.getUint32(at, true);
    const type = data.getUint32(at + 4, true);
    const body = all.subarray(at + 8, at + 8 + length);
    if (type === CHUNK_JSON) json = JSON.parse(new TextDecoder().decode(body));
    else if (type === CHUNK_BIN) bin = body;
    at += 8 + length;
  }
  if (!json) throw new Error("the GLB has no JSON chunk");
  return { json, bin };
}

/** Every leaf of the document, depth first in `parts` order — the order the
 *  build numbered the nodes in — with its placement in the view: `above`
 *  times its own `loc`, as viewglb.py's `_leaves` computes it. */
function walk(node, out, above) {
  const here = node.loc
    ? multiply(above, transform({ translation: node.loc[0], rotation: node.loc[1] }))
    : above;
  if (node.shape && typeof node.shape === "object") out.push({ node, placement: here });
  for (const child of node.parts || []) if (child && typeof child === "object") walk(child, out, here);
}

/** One buffer view's bytes, decompressed when it is meshopt's. */
function bufferView(json, bin, index, decoder) {
  const def = json.bufferViews[index];
  const meshopt = def.extensions && def.extensions.EXT_meshopt_compression;
  if (!meshopt) {
    if (def.buffer !== 0) throw new Error(`buffer view ${index} is not in the GLB's own buffer`);
    return { bytes: bin.subarray(def.byteOffset || 0, (def.byteOffset || 0) + def.byteLength),
             stride: def.byteStride || 0 };
  }
  if (meshopt.buffer !== 0) throw new Error(`buffer view ${index} is not in the GLB's own buffer`);
  const start = meshopt.byteOffset || 0;
  const target = new Uint8Array(meshopt.count * meshopt.byteStride);
  decoder.decodeGltfBuffer(target, meshopt.count, meshopt.byteStride,
                           bin.subarray(start, start + meshopt.byteLength),
                           meshopt.mode, meshopt.filter || "NONE");
  return { bytes: target, stride: def.byteStride || 0 };
}

/** An accessor's values as a flat array of `ctor`: dequantized when the
 *  accessor is normalized, the padding of a strided view dropped. */
function accessor(json, index, view, ctor) {
  const def = json.accessors[index];
  const [Type, divisor] = TYPES[def.componentType] || [];
  const size = COMPONENTS[def.type];
  if (!Type || !size) throw new Error(`accessor ${index} has an unknown type`);
  const { bytes, stride } = view(def.bufferView);
  const step = (stride || size * Type.BYTES_PER_ELEMENT) / Type.BYTES_PER_ELEMENT;
  const at = bytes.byteOffset + (def.byteOffset || 0);
  const span = def.count ? (def.count - 1) * step + size : 0;
  const source = at % Type.BYTES_PER_ELEMENT === 0
    ? new Type(bytes.buffer, at, span)
    : new Type(bytes.slice(def.byteOffset || 0, (def.byteOffset || 0) + span * Type.BYTES_PER_ELEMENT).buffer);
  const out = new ctor(def.count * size);
  const scale = def.normalized && divisor ? 1 / divisor : 1;
  for (let i = 0, o = 0; i < def.count; i++) {
    for (let c = 0; c < size; c++, o++) {
      const value = source[i * step + c] * scale;
      // A normalized signed integer reads no lower than -1 (glTF 2.0, 3.11).
      out[o] = scale !== 1 && value < -1 ? -1 : value;
    }
  }
  return out;
}

/** A node's transform as a column-major 4x4, `matrix` or its TRS. The
 *  rotation is taken as it is, unnormalised, as three's `Matrix4.compose`
 *  takes a `loc`'s quaternion. */
function transform(node) {
  if (node.matrix) return node.matrix;
  const [tx, ty, tz] = node.translation || [0, 0, 0];
  const [x, y, z, w] = node.rotation || [0, 0, 0, 1];
  const [sx, sy, sz] = node.scale || [1, 1, 1];
  return [
    (1 - 2 * (y * y + z * z)) * sx, 2 * (x * y + z * w) * sx, 2 * (x * z - y * w) * sx, 0,
    2 * (x * y - z * w) * sy, (1 - 2 * (x * x + z * z)) * sy, 2 * (y * z + x * w) * sy, 0,
    2 * (x * z + y * w) * sz, 2 * (y * z - x * w) * sz, (1 - 2 * (x * x + y * y)) * sz, 0,
    tx, ty, tz, 1,
  ];
}

const IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];

/** `a` times `b`, both column-major 4x4. */
function multiply(a, b) {
  const out = new Array(16).fill(0);
  for (let c = 0; c < 4; c++) {
    for (let r = 0; r < 4; r++) {
      for (let k = 0; k < 4; k++) out[c * 4 + r] += a[k * 4 + r] * b[c * 4 + k];
    }
  }
  return out;
}

/** The inverse of an affine column-major 4x4. In full, not as a rotation's
 *  transpose: a `loc` quaternion off unit length makes its matrix no rotation. */
function inverse(m) {
  const [a, b, c, , d, e, f, , g, h, i, , x, y, z] = m;
  // The columns of the adjugate, then of the inverse.
  const adjugate = [
    [e * i - h * f, h * c - b * i, b * f - e * c],
    [g * f - d * i, a * i - g * c, d * c - a * f],
    [d * h - g * e, g * b - a * h, a * e - d * b],
  ];
  const det = a * adjugate[0][0] + d * adjugate[0][1] + g * adjugate[0][2];
  const r = adjugate.map((column) => column.map((value) => value / det));
  const t = [0, 1, 2].map((row) => -(r[0][row] * x + r[1][row] * y + r[2][row] * z));
  return [...r[0], 0, ...r[1], 0, ...r[2], 0, ...t, 1];
}

/** Points through `m`, worked in doubles and stored as float32; with
 *  `direction`, normals, renormalized — enough for the uniform scale the
 *  quantization puts on a node. */
function place(values, m, direction = false) {
  const out = new Float32Array(values.length);
  const t = direction ? 0 : 1;
  for (let i = 0; i < values.length; i += 3) {
    const x = values[i], y = values[i + 1], z = values[i + 2];
    let a = m[0] * x + m[4] * y + m[8] * z + m[12] * t;
    let b = m[1] * x + m[5] * y + m[9] * z + m[13] * t;
    let c = m[2] * x + m[6] * y + m[10] * z + m[14] * t;
    if (direction) {
      const length = Math.hypot(a, b, c);
      if (length) { a /= length; b /= length; c /= length; }
    }
    out[i] = a; out[i + 1] = b; out[i + 2] = c;
  }
  return out;
}

/** Put a node's mesh back into the leaf's `shape`, for the keys it has:
 *  positions through the node's transform into the view, then through the
 *  inverse of the leaf's `placement` into its own frame. */
function fill(shape, node, json, view, placement) {
  const primitives = node.mesh === undefined ? [] : json.meshes[node.mesh].primitives;
  // glTF's default mode is triangles.
  const mode = (p) => (p.mode === undefined ? MODE_TRIANGLES : p.mode);
  const surface = primitives.find((p) => mode(p) === MODE_TRIANGLES || mode(p) === MODE_POINTS);
  const lines = primitives.find((p) => mode(p) === MODE_LINES);
  const m = transform(node);
  const local = multiply(inverse(placement), m);
  const read = (primitive, name) => (primitive && primitive.attributes[name] !== undefined
    ? accessor(json, primitive.attributes[name], view, Float64Array) : new Float64Array(0));
  const found = {
    vertices: () => place(read(surface, "POSITION"), local),
    normals: () => place(read(surface, "NORMAL"), m, true),
    triangles: () => (surface && surface.indices !== undefined
      ? accessor(json, surface.indices, view, Uint32Array) : new Uint32Array(0)),
    edges: () => place(read(lines, "POSITION"), local),
  };
  for (const key of Object.keys(found)) {
    if (key in shape) shape[key] = found[key]();
  }
}
