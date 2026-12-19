"""`skills/hammerola-scan/scripts/pcv.py`: read_mesh, which reads a component card's scan.stl for the fits of pcfit.py.

Pinned here:

  * a binary STL stores every triangle's corners on their own; corners at equal coordinates are one
    vertex, -0.0 and 0.0 included, and the vertex normals are the faces' normals;
  * a binary PLY with a face list reads back the vertices and faces it was written with.

The script needs numpy only for this and is loaded from `skills/hammerola-scan/scripts/` by path.
"""

import importlib.util
import struct
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcv", ROOT / "skills" / "hammerola-scan" / "scripts" / "pcv.py")
pcv = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive
_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
_SPEC.loader.exec_module(pcv)
sys.dont_write_bytecode = _bytecode


def test_an_stl_welds_the_corners_triangles_share(tmp_path):
    # the unit square as two triangles facing +Z; the second one's first corner is written as -0.0
    corners = np.array([[[0, 0, 0], [1, 0, 0], [1, 1, 0]], [[-0.0, 0, 0], [1, 1, 0], [0, 1, 0]]], "<f4")
    rec = np.zeros(2, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["v"] = corners
    path = tmp_path / "square.stl"
    path.write_bytes(bytes(80) + struct.pack("<I", 2) + rec.tobytes())
    V, F, VN = pcv.read_mesh(str(path))
    assert len(V) == 4 and F.shape == (2, 3)
    assert np.array_equal(V[F], corners)
    assert np.allclose(VN, [0.0, 0.0, 1.0])


def test_a_ply_with_faces_reads_back_the_same_mesh(tmp_path):
    V = np.array([[0, 0, 0], [2, 0, 0], [0, 1.5, 0], [0, 0, 0.5]], float)
    F = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    faces = np.zeros(len(F), np.dtype([("c", "u1"), ("i", "<i4", 3)]))
    faces["c"], faces["i"] = 3, F
    head = ("ply\nformat binary_little_endian 1.0\nelement vertex 4\nproperty float x\nproperty float y\n"
            "property float z\nelement face 4\nproperty list uchar int vertex_indices\nend_header\n")
    path = tmp_path / "tetra.ply"
    path.write_bytes(head.encode() + V.astype("<f4").tobytes() + faces.tobytes())
    V2, F2, _ = pcv.read_mesh(str(path))
    assert np.array_equal(V2, V) and np.array_equal(F2, F)
