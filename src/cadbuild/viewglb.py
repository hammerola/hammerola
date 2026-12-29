#!/usr/bin/env python3
"""A view document as the GLB the page loads in place of its JSON.

`export_views` writes every view twice: `<view>.json`, which the hub's own
readers stay on (the gate, the pictures, the comparison, `published(hub)`),
and `<view>.glb`, which only the page fetches. The GLB carries the same
document, and `ui/src/viewport/glbview.js` turns it back into what
`JSON.parse` gives for the JSON, with the four mesh buffers as typed arrays.

  * Every leaf with a `shape` is one glTF node: `extras.leaf` is its place in
    a depth-first walk of the tree, `name` its id. Its mesh holds its triangles
    (POSITION, NORMAL, uint32 indices; vertices without triangles are a POINTS
    primitive) and its edges as a LINES primitive, the points of
    `shape.edges` in order.
  * Everything else -- the tree, names, ids, colours, `loc`, `bb`, the face
    and edge codes and counts, `obj_vertices`, joints, a picture's `uvs` and
    `texture` -- is the document itself, in the root's `extras[DOCUMENT_KEY]`,
    with each moved buffer left as `[]` so the reader knows which of them the
    leaf had.
  * Positions (vertices and edges) are written where the viewer draws them:
    through the leaf's placement, the `loc` of the root, of every group above
    it and of its own. The one 16-bit grid is then laid over the view as it is
    drawn, so faces of two parts that sit flush land on the same grid values
    however differently the parts are placed; on a grid laid over each leaf's
    own frame they would be up to half a step apart once placed, past the
    micron `ui/src/viewport/coplanar.js` pairs flush faces by. `glbview.js`
    takes them back through the inverse of the same placement, so the document
    keeps its `loc` and its leaf-frame coordinates, and the viewer places them
    as it does the JSON's. Normals stay in the leaf's frame.

numpy writes the raw GLB and `viewglb.cjs` encodes it (16-bit positions and
normals on one grid for the whole view, then meshopt), node running as it does
for `publish.Hub.compress`. A failure of either is a BuildError: a page given
a view's GLB has no other copy of its geometry to fall back to.
"""

import os
from pathlib import Path
import subprocess

from .errors import BuildError
from .publish import (ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER, FLOAT, NODE,
                      NODE_FLAGS, UNSIGNED_INT, pack_glb)

# The modules the encoder `require`s, where the Dockerfile's `gltf` stage
# puts them.
NODE_MODULES = "/opt/gltf/node_modules"
ENCODER = Path(__file__).with_name("viewglb.cjs")

# The root `extras` key the document travels under; `glbview.js` reads it.
DOCUMENT_KEY = "view"
# The buffers of a leaf's `shape` that move into glTF.
GEOMETRY = ("vertices", "normals", "triangles", "edges")

# glTF primitive modes.
POINTS = 0
LINES = 1
TRIANGLES = 4


def write_view_glb(document, target):
    """Write `document` as the encoded GLB at `target`."""
    raw = view_glb(document)
    try:
        run = subprocess.run(
            [NODE, *NODE_FLAGS, str(ENCODER), str(target)], input=raw,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**os.environ, "NODE_PATH": NODE_MODULES})
    except OSError as error:
        raise BuildError(
            f"{Path(target).name} could not be encoded: {NODE} did not start "
            f"({error})") from error
    if run.returncode != 0:
        raise BuildError(
            f"{Path(target).name} could not be encoded: {ENCODER.name} exited "
            f"{run.returncode}:\n{run.stdout.decode('utf-8', 'replace').strip()}")


def view_glb(document):
    """The raw GLB of a view document: float32 positions and normals, uint32
    indices, nothing compressed. `write_view_glb` encodes it."""
    import numpy as np

    blob = bytearray()
    buffer_views, accessors, meshes, nodes = [], [], [], []

    def accessor(array, target, component, **bounds):
        blob.extend(bytes(-len(blob) % 4))
        buffer_views.append({"buffer": 0, "byteOffset": len(blob),
                             "byteLength": array.nbytes, "target": target})
        blob.extend(array.tobytes())
        accessors.append({"bufferView": len(buffer_views) - 1,
                          "componentType": component, "count": len(array),
                          "type": "VEC3" if array.ndim == 2 else "SCALAR",
                          **bounds})
        return len(accessors) - 1

    def points(values, name, what):
        array = np.asarray(values, dtype=np.float64)
        if array.size % 3:
            raise BuildError(f"leaf {name!r}: its {what} hold {array.size} "
                             "numbers, which is not a list of points")
        return array.reshape(-1, 3)

    def positions(array, placement):
        # In float64 up to the one rounding to float32.
        array = (array @ placement[:3, :3].T + placement[:3, 3]).astype("<f4")
        # glTF requires the bounds of a POSITION accessor.
        return accessor(array, ARRAY_BUFFER, FLOAT,
                        min=array.min(axis=0).tolist(),
                        max=array.max(axis=0).tolist())

    for index, (node, placement) in enumerate(_leaves(document)):
        shape, name = node["shape"], node.get("id")
        vertices = points(shape.get("vertices") or (), name, "vertices")
        normals = points(shape.get("normals") or (), name, "normals")
        edges = points(shape.get("edges") or (), name, "edges")
        triangles = np.asarray(shape.get("triangles") or (), dtype=np.int64)
        if triangles.ndim != 1 or triangles.size % 3:
            raise BuildError(f"leaf {name!r}: its triangles are not a flat "
                             "list of index triples")
        if triangles.size and (triangles.min() < 0
                               or triangles.max() >= len(vertices)):
            raise BuildError(f"leaf {name!r}: its triangles index past its "
                             f"{len(vertices)} vertices")
        if len(normals) and len(normals) != len(vertices):
            raise BuildError(f"leaf {name!r}: {len(normals)} normals for "
                             f"{len(vertices)} vertices")
        primitives = []
        if len(vertices):
            attributes = {"POSITION": positions(vertices, placement)}
            if len(normals):
                attributes["NORMAL"] = accessor(normals.astype("<f4"),
                                                ARRAY_BUFFER, FLOAT)
            primitive = {"attributes": attributes, "mode": POINTS}
            if triangles.size:
                primitive["indices"] = accessor(
                    triangles.astype("<u4"), ELEMENT_ARRAY_BUFFER, UNSIGNED_INT)
                primitive["mode"] = TRIANGLES
            primitives.append(primitive)
        if len(edges):
            primitives.append(
                {"attributes": {"POSITION": positions(edges, placement)},
                 "mode": LINES})
        entry = {"name": str(name), "extras": {"leaf": index}}
        if primitives:
            meshes.append({"primitives": primitives})
            entry["mesh"] = len(meshes) - 1
        nodes.append(entry)

    return pack_glb({
        "asset": {"version": "2.0", "generator": "hammerola"},
        "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes, "meshes": meshes, "accessors": accessors,
        "bufferViews": buffer_views,
        "extras": {DOCUMENT_KEY: _skeleton(document)},
    }, blob)


def _leaves(document):
    """Every node with a `shape`, depth first in `parts` order -- the order
    `glbview.js` walks the document in, and what `extras.leaf` counts -- with
    its placement in the view: the product of the `loc` of the root, of every
    group on the way down and of its own, as a 4x4 matrix."""
    import numpy as np

    stack = [(document, np.eye(4))]
    while stack:
        node, above = stack.pop()
        here = above @ _placement(node)
        if isinstance(node.get("shape"), dict):
            yield node, here
        stack.extend(reversed([(child, here) for child in node.get("parts") or ()
                               if isinstance(child, dict)]))


def _placement(node):
    """A node's `loc`, `[[x, y, z], [qx, qy, qz, qw]]`, as the 4x4 matrix the
    viewer places it by (`viewer/src/scene/nestedgroup.ts` sets position and
    quaternion; three's `Matrix4.compose` takes the quaternion as it is,
    without normalising it). A node without `loc` stays where its parent is."""
    import numpy as np

    matrix = np.eye(4)
    loc = node.get("loc")
    if loc is None:
        return matrix
    try:
        (px, py, pz), (x, y, z, w) = ([float(v) for v in loc[0]],
                                      [float(v) for v in loc[1]])
    except (TypeError, ValueError, IndexError, KeyError):
        raise BuildError(f"node {node.get('id')!r}: its loc is not "
                         "[[x, y, z], [qx, qy, qz, qw]]") from None
    matrix[:3, :3] = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    matrix[:3, 3] = (px, py, pz)
    return matrix


def _skeleton(node):
    """`node` with every moved buffer of every leaf replaced by `[]`. Copies the
    dicts on the way down and shares everything else with the document."""
    copy = dict(node)
    shape = node.get("shape")
    if isinstance(shape, dict):
        copy["shape"] = {key: [] if key in GEOMETRY else value
                         for key, value in shape.items()}
    if isinstance(node.get("parts"), list):
        copy["parts"] = [_skeleton(child) if isinstance(child, dict) else child
                         for child in node["parts"]]
    return copy
