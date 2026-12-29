"""`Hub.glb`: a view of the catalogue as the GLB a page outside the hub loads.

It runs the build's own reading and tessellation, so it needs the CAD kernel and
skips where it does not import; CI's test image carries it. `Hub.compress` is
faked here; check (k) in ci/smoke.py runs it in the hub's image, under a
build's ceilings.
"""

import base64
import json
from pathlib import Path
import struct
from types import SimpleNamespace

import numpy as np
import pytest

from src.cadbuild import publish
from src.cadbuild.materials import MATERIALS
from src.cadbuild.parts import read_catalogue
from src.cadbuild.publish import Hub
from src.cadbuild.views import PICTURE_UVS, export_views, prepare_views

from fakes import picture_png


def test_compress_hands_optimize_the_simplification_error_it_is_given(monkeypatch):
    """The error a model asks for reaches `optimize`; without one it is 0.001.

    node itself is not run here (see the module's docstring): the command is
    caught, and the GLB it would write is written in its place.
    """
    commands = []

    def run(command, **_):
        commands.append(command)
        Path(command[command.index("optimize") + 2]).write_bytes(b"compressed")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(publish.subprocess, "run", run)
    assert Hub().compress(b"glb") == b"compressed"
    assert Hub().compress(b"glb", simplify_error=0.0001) == b"compressed"
    assert [c[c.index("--simplify-error") + 1] for c in commands] == ["0.001", "0.0001"]


def test_compress_keeps_the_groups_as_nodes_only_when_told(monkeypatch):
    """`optimize` flattens by default; `flatten=False` tells it not to, so the
    view's groups stay nodes a page can hide by name."""
    commands = []

    def run(command, **_):
        commands.append(command)
        Path(command[command.index("optimize") + 2]).write_bytes(b"compressed")
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(publish.subprocess, "run", run)
    Hub().compress(b"glb")
    Hub().compress(b"glb", flatten=False)
    assert "--flatten" not in commands[0]
    assert commands[1][commands[1].index("--flatten") + 1] == "false"


def test_a_part_with_a_material_is_written_with_its_surface():
    """Over a hand-made document, so no kernel is needed."""
    def leaf(name, **more):
        return {"name": name, "color": "#ff0000", "alpha": 1.0,
                "loc": [[0, 0, 0], [0, 0, 0, 1]],
                "shape": {"vertices": [0, 0, 0, 1, 0, 0, 0, 1, 0],
                          "normals": [0, 0, 1] * 3, "triangles": [0, 1, 2]},
                **more}

    materials = {name: MATERIALS[name]
                 for name in ("car-paint", "glass-clear", "rubber-black")}
    gltf = _gltf(publish.document_glb({
        "name": "Group", "loc": [[0, 0, 0], [0, 0, 0, 1]],
        "parts": [leaf("plain"), *(leaf(name, material=name)
                                   for name in materials),
                  # Painted another colour by its kind, and the same material.
                  {**leaf("car-paint", material="car-paint"),
                   "name": "door", "color": "#00ff00"}],
        "materials": materials}))

    assert gltf["meshes"][-1]["primitives"][0]["material"] == 1

    plain, paint, glass, rubber = gltf["materials"]
    assert plain["pbrMetallicRoughness"]["roughnessFactor"] == 0.6
    assert "extensions" not in plain and "extras" not in plain
    factors = paint["pbrMetallicRoughness"]
    assert (factors["metallicFactor"], factors["roughnessFactor"]) == (0.5, 0.2)
    assert factors["baseColorFactor"][0] == pytest.approx(0.807, abs=0.001)
    assert paint["extensions"] == {"KHR_materials_clearcoat": {
        "clearcoatFactor": 1.0, "clearcoatRoughnessFactor": 0.03}}
    assert glass["extensions"] == {
        "KHR_materials_transmission": {"transmissionFactor": 1.0},
        "KHR_materials_ior": {"ior": 1.52}}
    assert rubber["extras"] == {"grain": MATERIALS["rubber-black"]["grain"]}
    assert gltf["extensionsUsed"] == ["KHR_materials_clearcoat",
                                      "KHR_materials_ior",
                                      "KHR_materials_transmission"]


def test_a_picture_is_the_texture_of_its_part():
    """The PNG as the author gave it, once for however many parts show it, its
    top left pixel at the top left corner, and only the see-through one cut out."""
    def label(name, png, alpha=1.0):
        return {"name": name, "key": name, "color": "#ffffff", "alpha": alpha,
                "loc": [[0, 0, 0], [0, 0, 0, 1]],
                "texture": {"image": {"data": base64.b64encode(png).decode(),
                                      "format": "png"},
                            "width": 90, "height": 50},
                "shape": {"vertices": [-45, -25, 0, 45, -25, 0,
                                       45, 25, 0, -45, 25, 0],
                          "normals": [0, 0, 1] * 4,
                          "triangles": [0, 1, 2, 0, 2, 3],
                          "uvs": PICTURE_UVS}}

    holed, whole = picture_png(), picture_png(blank=(9, 9, 9, 255))
    glb = publish.document_glb({
        "name": "Group", "loc": [[0, 0, 0], [0, 0, 0, 1]],
        "parts": [label("front", holed), label("again", holed),
                  label("side", whole), label("ghost", whole, alpha=0.5)]})
    gltf = _gltf(glb)
    blob = glb[len(glb) - gltf["buffers"][0]["byteLength"]:]

    def read(view):
        view = gltf["bufferViews"][view]
        return blob[view["byteOffset"]:view["byteOffset"] + view["byteLength"]]

    assert [read(image["bufferView"]) for image in gltf["images"]] == [holed, whole]
    materials = [gltf["materials"][mesh["primitives"][0]["material"]]
                 for mesh in gltf["meshes"]]
    assert [material.get("alphaMode") for material in materials] == [
        "MASK", "MASK", None, "BLEND"]
    assert [gltf["textures"][material["pbrMetallicRoughness"]
                             ["baseColorTexture"]["index"]]["source"]
            for material in materials] == [0, 0, 1, 1]

    attributes = gltf["meshes"][0]["primitives"][0]["attributes"]
    places, uvs = (
        np.frombuffer(read(gltf["accessors"][attributes[name]]["bufferView"]),
                      "<f4").reshape(4, -1).tolist()
        for name in ("POSITION", "TEXCOORD_0"))
    # glTF puts (0, 0) at the top left pixel.
    at = {tuple(uv): place[:2] for uv, place in zip(uvs, places)}
    assert at[0, 0] == pytest.approx([-0.045, 0.025])
    assert at[1, 1] == pytest.approx([0.045, -0.025])


def _gltf(glb):
    """The GLB's JSON document, once the header and both chunk headers check out."""
    magic, version, length = struct.unpack_from("<III", glb)
    assert (magic, version, length) == (0x46546C67, 2, len(glb))
    size, kind = struct.unpack_from("<II", glb, 12)
    assert kind == 0x4E4F534A
    gltf = json.loads(glb[20:20 + size])
    blob, kind = struct.unpack_from("<II", glb, 20 + size)
    assert kind == 0x004E4942
    assert blob == gltf["buffers"][0]["byteLength"] == len(glb) - 28 - size
    return gltf


def test_a_view_is_its_tree_in_metres_with_the_triangles_the_viewer_gets(out_dir):
    """A group, an `at`, a mesh leaf at alpha 0.5, and a view id that is not `assembled`.

    The triangles are counted against the document a build writes for the same
    view, so nothing is dropped or doubled between the two.
    """
    cq = pytest.importorskip("cadquery", exc_type=ImportError,
                             reason="a real tessellation needs the CAD kernel")
    pytest.importorskip("ocp_tessellate", exc_type=ImportError,
                        reason="a real tessellation needs the tessellator")
    trimesh = pytest.importorskip("trimesh")

    parts = {
        "lid": {"shape": cq.Workplane("XY").box(10, 10, 2), "kind": "printable"},
        "pin": {"shape": cq.Workplane("XY").cylinder(8, 1.5),
                "kind": "printable"},
        "scan": {"mesh": trimesh.creation.box(extents=(4, 4, 4)),
                 "kind": "mock"},
    }
    view = {"id": "site", "parts": [
        {"group": "housing", "parts": [
            "lid", {"part": "pin", "at": cq.Location(cq.Vector(10, 20, 30))}]},
        {"part": "scan", "alpha": 0.5},
    ]}

    gltf = _gltf(Hub().glb(view, parts))

    nodes = gltf["nodes"]
    named = {node["name"]: node for node in nodes}
    root = gltf["scenes"][0]["nodes"]
    assert [nodes[index]["name"] for index in root] == ["root"]
    assert named["root"]["rotation"] == pytest.approx(
        [-0.5 ** 0.5, 0.0, 0.0, 0.5 ** 0.5])
    (document,) = named["root"]["children"]
    assert [nodes[index]["name"] for index in nodes[document]["children"]] == \
        ["housing", "scan"]
    assert [nodes[index]["name"] for index in named["housing"]["children"]] == \
        ["lid", "pin"]
    assert named["pin"]["translation"] == pytest.approx([0.01, 0.02, 0.03])
    assert "translation" not in named["lid"]

    def primitive(name):
        return gltf["meshes"][named[name]["mesh"]]["primitives"][0]

    # The 10 x 10 x 2 mm lid, centred on the origin: its corners, in metres.
    lid = gltf["accessors"][primitive("lid")["attributes"]["POSITION"]]
    assert lid["max"] == pytest.approx([0.005, 0.005, 0.001])
    assert lid["min"] == pytest.approx([-0.005, -0.005, -0.001])

    materials = gltf["materials"]
    assert materials[primitive("scan")["material"]]["alphaMode"] == "BLEND"
    assert materials[primitive("scan")["material"]][
        "pbrMetallicRoughness"]["baseColorFactor"][3] == 0.5
    assert "alphaMode" not in materials[primitive("lid")["material"]]
    assert all(material["doubleSided"] for material in materials)

    catalogue = read_catalogue(SimpleNamespace(parts=lambda: parts))
    (entry,) = export_views(prepare_views([{**view, "id": "assembled"}],
                                          catalogue), out_dir)
    tree = json.loads((out_dir / entry["file"]).read_text(encoding="utf-8"))

    def leaves(node):
        if "shape" in node:
            return [node]
        return [leaf for part in node["parts"] for leaf in leaves(part)]

    drawn = {leaf["name"]: len(leaf["shape"]["triangles"]) // 3
             for leaf in leaves(tree)}
    written = {name: gltf["accessors"][primitive(name)["indices"]]["count"] // 3
               for name in drawn}
    assert written == drawn
    assert drawn["scan"] == 12
