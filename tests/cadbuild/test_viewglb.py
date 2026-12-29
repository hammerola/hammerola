"""The GLB of a view (`src/cadbuild/viewglb.py`): what the page gets is the JSON.

Encoded by the real encoder and read back by the page's own reader,
`ui/src/viewport/glbview.js` with three's meshopt decoder, so the pair is held
to the document end to end. Both run where node is, `/opt/gltf/node`: the test
image and the hub's.
"""

import copy
import json
import os
from pathlib import Path
import struct
import subprocess

import numpy as np
import pytest

from src.cadbuild import viewglb
from src.cadbuild.errors import BuildError

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "ui" / "tests" / "fixtures" / "assembled.json"
NEEDS_NODE = pytest.mark.skipif(not os.path.exists(viewglb.NODE),
                                reason="the image carries no node")

# The page's reading of a GLB, the document it gives written out as JSON.
DECODE = r"""
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [glbview, decoder, file] = process.argv.slice(1);
const { viewFromGlb } = await import(pathToFileURL(glbview));
const { MeshoptDecoder } = await import(pathToFileURL(decoder));
const doc = await viewFromGlb(readFileSync(file), MeshoptDecoder);
process.stdout.write(JSON.stringify(doc, (key, value) =>
  (ArrayBuffer.isView(value) ? Array.from(value) : value)));
"""


def decode(path):
    run = subprocess.run(
        [viewglb.NODE, "--input-type=module", "-e", DECODE,
         str(ROOT / "ui" / "src" / "viewport" / "glbview.js"),
         str(ROOT / "static" / "_v" / "meshopt_decoder.module.js"), str(path)],
        capture_output=True)
    assert run.returncode == 0, run.stderr.decode()
    return json.loads(run.stdout)


def grid(path):
    """The GLB's glTF JSON and the step of its one grid: the scale the
    quantization put on every node with a mesh, over int16's 32767."""
    data = Path(path).read_bytes()
    (length,) = struct.unpack_from("<I", data, 12)
    gltf = json.loads(data[20:20 + length])
    return gltf, max(node.get("scale", [0])[0] for node in gltf["nodes"]) / 32767


def skeleton(document):
    """The document with each leaf's four mesh buffers emptied."""
    document = copy.deepcopy(document)
    for leaf in leaves(document):
        leaf["shape"].update({key: [] for key in viewglb.GEOMETRY
                              if key in leaf["shape"]})
    return document


def leaves(node):
    if isinstance(node.get("shape"), dict):
        yield node
    for child in node.get("parts") or ():
        yield from leaves(child)


def turned(triangles):
    """Each triangle turned to start at its smallest corner. meshopt's index
    codec may start a triangle at another of its corners; the order of the
    triangles and the winding of each are what it keeps, and what the viewer
    reads (a face is a run of triangles, `triangles_per_face`)."""
    out = []
    for at in range(0, len(triangles), 3):
        corners = list(triangles[at:at + 3])
        first = corners.index(min(corners))
        out.append(tuple(corners[first:] + corners[:first]))
    return out


def flat(values):
    return np.asarray(values, dtype=np.float64).reshape(-1)


@NEEDS_NODE
def test_a_view_comes_back_out_of_its_glb_within_one_step_of_the_grid(tmp_path):
    """The fixture the JS suite reads, plus a wire, a leaf with no mesh at all
    and a picture: the document as it was, the triangles in their order and winding,
    every position within one step of the one 16-bit grid laid over the whole
    view."""
    document = json.loads(FIXTURE.read_text(encoding="utf-8"))
    here = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
    document["parts"] += [
        {"id": "/Group/wire", "name": "wire", "loc": here,
         "shape": {"edges": [[0, 0, 0], [3, -4, 5]], "segments_per_edge": [1]}},
        {"id": "/Group/dot", "name": "dot", "loc": here,
         "shape": {"obj_vertices": [1.0, 2.0, 3.0]}},
        {"id": "/Group/label", "name": "label", "loc": here,
         "texture": {"image": {"data": "QUJD", "format": "png"},
                     "width": 4.0, "height": 2.0},
         "shape": {"vertices": [-2.0, -1.0, 0.0, 2.0, -1.0, 0.0,
                                2.0, 1.0, 0.0, -2.0, 1.0, 0.0],
                   "normals": [0.0, 0.0, 1.0] * 4,
                   "triangles": [0, 1, 2, 0, 2, 3],
                   "uvs": [0.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0]}},
    ]
    target = tmp_path / "assembled.glb"
    viewglb.write_view_glb(document, target)
    gltf, step = grid(target)
    back = decode(target)

    assert {"EXT_meshopt_compression", "KHR_mesh_quantization"} <= set(gltf["extensionsUsed"])
    assert skeleton(back) == skeleton(document)
    original, got = list(leaves(document)), list(leaves(back))
    for leaf, came in zip(original, got):
        shape, came = leaf["shape"], came["shape"]
        for key in ("vertices", "edges"):
            want = flat(shape.get(key, ()))
            assert len(came.get(key, ())) == len(want), (leaf["id"], key)
            assert np.abs(flat(came.get(key, ())) - want).max(initial=0) <= step, (leaf["id"], key)
        assert turned(came.get("triangles", [])) == turned(shape.get("triangles", [])), leaf["id"]
        normals = flat(came.get("normals", ())).reshape(-1, 3)
        want = flat(shape.get("normals", ())).reshape(-1, 3)
        assert normals.shape == want.shape, leaf["id"]
        assert np.abs(normals - want).max(initial=0) <= 2e-4, leaf["id"]


def turn(axis, degrees, offset):
    """A `loc` turning by `degrees` about `axis` and moving by `offset`, and the
    matrix it places by -- worked by Rodrigues' formula rather than from the
    quaternion, standing in for the viewer's placement."""
    axis = np.asarray(axis, dtype=np.float64) / np.linalg.norm(axis)
    angle = np.radians(degrees)
    loc = [list(map(float, offset)),
           [*(axis * np.sin(angle / 2)).tolist(), float(np.cos(angle / 2))]]
    cross = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]],
                      [-axis[1], axis[0], 0]])
    matrix = np.eye(4)
    matrix[:3, :3] = np.eye(3) + np.sin(angle) * cross + (1 - np.cos(angle)) * cross @ cross
    matrix[:3, 3] = offset
    return loc, matrix


@NEEDS_NODE
def test_flush_faces_of_differently_placed_parts_stay_flush(tmp_path):
    """A plate whose top lies at z = 43.7567 and, in a group turned 30 degrees
    about z, a face standing in its own frame at x = 7.3, turned by its own
    `loc` to lie on the plate's top. Read back, the face is in its own frame
    again within a step of the grid, and placed as the viewer places it, it
    and the plate's top fall in one plane of `ui/src/viewport/coplanar.js`,
    which keys distances to a micron. On a grid over each leaf's own frame
    they were up to a step -- 6 um in this 400 mm view -- apart."""
    group_loc, group = turn([0, 0, 1], 30, [120.0, -80.0, 5.0])
    face_loc, face = turn([0, 1, 0], -90, [0.0, 0.0, 31.4567])
    height = 7.3 + 31.4567 + 5.0
    plate = [[x, y, z] for z in (height, -56.2)
             for x, y in ((-200, -200), (200, -200), (200, 200), (-200, 200))]
    standing = [[7.3, 3.3, -4.1], [7.3, 21.7, -4.1], [7.3, 21.7, 12.9], [7.3, 3.3, 12.9]]
    quad = [0, 1, 2, 0, 2, 3]
    document = {"id": "/Group", "parts": [
        {"id": "/Group/plate", "shape": {"vertices": flat(plate).tolist(),
                                         "triangles": quad + [4, 6, 5, 4, 7, 6]}},
        {"id": "/Group/arm", "loc": group_loc, "parts": [
            {"id": "/Group/arm/face", "loc": face_loc,
             "shape": {"vertices": flat(standing).tolist(), "triangles": quad,
                       "edges": standing}}]},
    ]}
    target = tmp_path / "placed.glb"
    viewglb.write_view_glb(document, target)
    _, step = grid(target)
    back = {leaf["id"]: leaf["shape"] for leaf in leaves(decode(target))}

    came = back["/Group/arm/face"]
    assert np.abs(flat(came["vertices"]) - flat(standing)).max() <= step
    assert np.abs(flat(came["edges"]) - flat(standing)).max() <= step
    placed = flat(came["vertices"]).reshape(-1, 3) @ (group @ face)[:3, :3].T + (group @ face)[:3, 3]
    top = flat(back["/Group/plate"]["vertices"]).reshape(-1, 3)[:4, 2]
    heights = np.concatenate([top, placed[:, 2]])
    assert np.ptp(heights) < 1e-4, heights
    assert len({round(z * 1000) for z in heights}) == 1, heights


@pytest.mark.parametrize("leaf,said", [
    ({"shape": {"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0], "normals": [0, 0, 1],
                "triangles": [0, 1, 2]}}, "1 normals for 3 vertices"),
    ({"shape": {"vertices": [0, 0, 0, 1, 0, 0], "triangles": [0, 1, 2]}},
     "index past its 2 vertices"),
    ({"shape": {"vertices": [0, 0, 0, 1], "triangles": []}}, "not a list of points"),
    ({"shape": {"vertices": [0, 0, 0], "triangles": [0, 0]}},
     "not a flat list of index triples"),
    ({"shape": {}, "loc": [[0, 0], [0, 0, 0, 1]]}, "its loc is not"),
])
def test_buffers_no_glb_can_carry_are_refused_by_name(leaf, said):
    document = {"id": "/Group", "parts": [{"id": "/Group/bad", **leaf}]}
    with pytest.raises(BuildError, match=said) as refused:
        viewglb.view_glb(document)
    assert "/Group/bad" in str(refused.value)


def test_a_missing_node_fails_the_build(monkeypatch, tmp_path):
    monkeypatch.setattr(viewglb, "NODE", str(tmp_path / "no-node"))
    with pytest.raises(BuildError, match="did not start"):
        viewglb.write_view_glb({"id": "/Group", "parts": []}, tmp_path / "v.glb")
