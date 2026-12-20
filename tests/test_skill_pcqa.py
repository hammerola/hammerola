"""`skills/hammerola-scan/scripts/pcqa.py`: a scan checked in one call before modelling — its scatter, a CAD
export or a scan, its open edges with the circles of the round ones, and the skew of faces that should be
parallel.

Pinned here, on synthetic clouds and meshes of known shape:

  * a plane with 0.01 mm of noise has a median scatter of 0.01 ± 10 % within 0.5 mm, its p90 the spread of an
    rms over ~185 points (given planes, the largest listed first, their scatter is that one's), is a
    scan, and a round hole ⌀4 cut in it is an open edge with a circle ⌀4 to 0.1
    (its rim lies a step out), the plane's border the other one; five stray points are specks, not loops,
    and three a loop with no circle (a circle through three points is no test of roundness); with 0.04 mm
    of noise it is noisy, its open edges the border and its hole ⌀2 alone with the normals given
    (estimated ones open false edges), the hole found either way; without noise a CAD export, and points
    in pairs above it, with no plane, count in neither the scatter nor its neighbours;
  * a loop along a narrow curved band and a mesh's square hole of four edges get no circle;
  * roundness is judged across a loop's axis: a bore's edge ragged over 2 mm along it is round, a
    square hole is not (0.106 of its radius, over 0.06), a hole ⌀0.4 in a mesh with 0.03 mm of noise
    is, within 3 x the scatter;
  * a box written to STL turned off the axes is a CAD export, three in four of its internal edges between
    coplanar triangles, its long thin ones too; with its vertices 0.01 mm off it is a scan; a disc with a
    finely split half-round rim is a CAD export over the noisy line, and not called noisy;
  * the round hole ⌀4 left open in a box's top is its one open edge, centred on its axis, 4 × 4 × 0, with a
    circle ⌀4 ± 0.05; the triangles give its thickness across each axis exactly; closed, as a scan it warns
    of no open edges, as a CAD export not; a fin on an edge of three triangles leaves an open chain of two
    edges, a speck, two triangles touching at a corner a branching of six, an open chain listed, neither a
    loop, all three in the length;
  * a closed scan mesh with a flap off an edge of three triangles has the flap's free edges for its open
    edge, an open chain in the length and the list with no circle, and is not called closed; a round
    hole's rim touching a small triangle at a vertex is a branching and gets no circle; a rim with one
    edge on three triangles is an unbranched chain and gets its circle, an arc of 169° of it none;
  * of six square holes and twelve round ones the five longest loops are listed and the ten longest round,
    their length that of all;
  * a plate whose faces are split along diagonals through cell centres, or whose quads' edges lie on rows'
    centre lines, is met from either side in each cell;
  * a plate whose faces are 0.5° apart has a skew of 0.50 ± 0.05° towards +x, its own faces 0.5° and 0°,
    and a warning; given its planes, those facing each other are 0.5° and 0° apart and the scatter of the
    largest is the planes'; its share of points left out of the scatter is of all of them; the same
    input gives the same answer to the bit;
  * a parallel plate, both faces waved alike, with a block on a third of it and a shallow dent on a tenth,
    has a skew under 0.05° and no warning, its thickness the middle of its cells and its band ±5 %; the
    block's cells are off the band and the dent's beyond the thickness's plane, out of its percentiles and
    of the faces' planes, which agree; a thin plate with 0.03 mm of noise has its band ±3 x the scatter;
  * a bad input raises FitError; the command line prints the text and writes the JSON beside the file.

The script needs numpy, scipy and, for the one picture drawn (into a temporary directory), Pillow
(requirements.txt); it is loaded from `skills/hammerola-scan/scripts/` by path, with `pcfit` and `pcv`,
which it imports.
"""

import importlib.util
import json
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcqa", ROOT / "skills" / "hammerola-scan" / "scripts" / "pcqa.py")
pcqa = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive. pcqa puts
# skills/hammerola-scan/scripts/ in front of sys.path and imports pcfit and pcv by their bare names; both are
# taken back (pcqa keeps its own references), so a later test in this process finds neither.
_bytecode, _path, _had = sys.dont_write_bytecode, list(sys.path), {m for m in ("pcv", "pcfit") if m in sys.modules}
sys.dont_write_bytecode = True
_SPEC.loader.exec_module(pcqa)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path
for _m in {"pcv", "pcfit"} - _had:
    sys.modules.pop(_m, None)
pcv = pcqa.pcv

UP = np.array([0.0, 0.0, 1.0])


def plane(rng, sigma, n=95000, hole=0.0, half=10.0):
    """Points on z = 0 over a square, `sigma` of noise in z, a round hole of radius `hole` about the origin."""
    P = np.c_[rng.uniform(-half, half, (n, 2)), rng.normal(0.0, sigma, n)]
    P = P[np.hypot(P[:, 0], P[:, 1]) >= hole]
    return P, np.tile(UP, (len(P), 1))


def plate(rng, deg=0.0, n=40000, t=2.0, block=False, sigma=0.01, wave=0.0):
    """A plate 20 × 20 × t, its top turned `deg` about Y, `sigma` of noise, both faces waved `wave` mm along x
    (a period of 10 mm); block: a block 3 mm high on its +x third and a dent 0.07 mm deep at its -x, +y
    corner."""
    U = rng.uniform(-10.0, 10.0, (2 * n, 2))
    z = np.r_[t + np.tan(np.radians(deg)) * U[:n, 0], np.zeros(n)] + wave * np.cos(np.pi * U[:, 0] / 5.0)
    if block:
        z[:n] += 3.0 * (U[:n, 0] > 10.0 / 3) - 0.07 * ((U[:n, 0] < 0) & (U[:n, 1] > 6.0))
    P = np.c_[U, z + rng.normal(0.0, sigma, 2 * n)]
    return P, np.r_[np.tile(UP, (n, 1)), np.tile(-UP, (n, 1))]


def box(a=10.0, h=6.0, r=2.0, m=64, closed=False, bore=None):
    """Triangles of a box 2a × 2a × h with a hole in its top, its edge r from the axis along each of m rays
    (a number: a round hole), open or capped; bore: the depths (m) a wall goes down to from that edge, the
    hole's edge then at its foot. Each face is split the way a CAD export splits it: fans of long thin
    triangles, no vertex inside."""
    th = 2 * np.pi * np.arange(m) / m - np.pi / 4               # segment 0 at a corner
    ring = np.c_[r * np.cos(th), r * np.sin(th), np.full(m, h)]
    s = a / np.maximum(np.abs(np.cos(th)), np.abs(np.sin(th)))  # the square's edge along each ray
    out = np.c_[s * np.cos(th), s * np.sin(th), np.full(m, h)]
    bot = np.c_[out[::m // 4, :2], np.zeros(4)]
    tri = [t for k in range(m) for t in ((ring[k], ring[(k + 1) % m], out[(k + 1) % m]),
                                         (ring[k], out[(k + 1) % m], out[k]))]
    for side in range(4):
        q = side * m // 4
        tri += [(bot[side], out[k % m], out[(k + 1) % m]) for k in range(q, q + m // 4)]
        tri.append((bot[side], out[(q + m // 4) % m], bot[(side + 1) % 4]))
    tri += [(bot[0], bot[2], bot[1]), (bot[0], bot[3], bot[2])]
    if closed:
        tri += [(np.array([0.0, 0.0, h]), ring[(k + 1) % m], ring[k]) for k in range(m)]
    if bore is not None:
        low = ring - np.c_[np.zeros((m, 2)), bore]
        tri += [t for k in range(m) for t in ((ring[k], low[(k + 1) % m], ring[(k + 1) % m]),
                                              (ring[k], low[k], low[(k + 1) % m]))]
    return np.array(tri)


def puck(R=5.0, t=1.0, m=128, k=16):
    """Triangles of a disc of radius R and thickness t, its rim a half round, split the way a CAD export splits
    it: a fan on each flat face, the rim in k strips of m flat quads, each quad two triangles."""
    al, th = np.pi * np.arange(k + 1) / k - np.pi / 2, 2 * np.pi * np.arange(m) / m
    rho, z = R - t / 2 + t / 2 * np.cos(al), t / 2 + t / 2 * np.sin(al)
    G = np.stack([np.outer(rho, np.cos(th)), np.outer(rho, np.sin(th)), np.outer(z, np.ones(m))], -1)
    tri = [tr for p in range(k) for q in range(m) for tr in ((G[p, q], G[p, (q + 1) % m], G[p + 1, (q + 1) % m]),
                                                             (G[p, q], G[p + 1, (q + 1) % m], G[p + 1, q]))]
    tri += [(np.array([0.0, 0.0, 0.0]), G[0, (q + 1) % m], G[0, q]) for q in range(m)]
    tri += [(np.array([0.0, 0.0, t]), G[k, q], G[k, (q + 1) % m]) for q in range(m)]
    return np.array(tri)


def mesh(tmp_path, T, turn=0.0, jitter=0.0):
    """T (k×3×3) turned `turn` degrees about (1, 2, 3) and moved off the origin, its vertices `jitter` off at
    random, written to a binary STL as float32 and read back: V, F."""
    k = np.array([1.0, 2.0, 3.0]) / np.sqrt(14.0)
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    a = np.radians(turn)
    R = np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K
    T = T @ R.T + (np.array([12.3, -7.1, 40.2]) if turn else 0.0)
    if jitter:
        V, inv = np.unique(T.reshape(-1, 3).round(9), axis=0, return_inverse=True)
        T = (V + np.random.default_rng(1).normal(0.0, jitter, V.shape))[inv.ravel()].reshape(-1, 3, 3)
    rec = np.zeros(len(T), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["v"] = T
    path = tmp_path / "mesh.stl"
    path.write_bytes(bytes(80) + struct.pack("<I", len(T)) + rec.tobytes())
    return pcv.read_mesh(str(path))[:2]


def rounds(res):
    return [lp for lp in res["edges"]["loops"] if lp["circle"] is not None]


def test_a_noisy_plane_its_scatter_and_the_circle_of_a_hole_in_it():
    rng = np.random.default_rng(0)
    P, N = plane(rng, 0.01, hole=2.0)
    # 1 mm over the plane: five points one by one, nothing within the radius, and three 0.2 mm apart, whose
    # circle passes through them all
    stray = np.r_[np.c_[rng.uniform(-8, 8, (5, 2)), np.ones(5)], [[-6.0, 6.0, 1.0], [-5.8, 6.0, 1.0], [-5.9, 6.17, 1.0]]]
    planes = [{"n": [0.0, 0.0, 1.0], "area": 400.0, "rms": 0.011, "centroid": [0, 0, 0]},
              {"n": [0.0, 0.0, 1.0], "area": 9.0, "rms": 0.5, "centroid": [-6, 6, 1]}]
    res = pcqa.check(np.r_[P, stray], np.r_[N, np.tile(UP, (8, 1))], axes=(2,), planes=planes)
    sc = res["scatter"]
    assert abs(sc["median"] - 0.01) < 0.001 and sc["radius"] == 0.5 and sc["plane_sigma"] == 0.011
    assert 1.04 < sc["p90"] / sc["median"] < 1.1      # an rms over ~185 points: p90 1 + 1.28 / sqrt(2·185) of p50
    assert res["source"] == "scan"
    assert res["edges"]["count"] == 3 and res["edges"]["specks"] == 5
    (hole,) = rounds(res)
    assert abs(hole["circle"]["d"] - 4.0) < 0.1 and np.hypot(*hole["circle"]["centre"][:2]) < 0.05
    assert 4 * np.pi < hole["length"] < 5 * np.pi
    assert any(w.startswith("open edges") for w in res["warnings"])
    assert not any(w.startswith("noisy") for w in res["warnings"])
    # 0.04 mm of noise: noisy; the normals given keep it from opening false edges, which normals estimated
    # from the nearest points do; either way its hole ⌀2 is found
    P, N = plane(rng, 0.04, n=20000, hole=1.0, half=5.0)
    res = pcqa.check(P, N, axes=(2,))
    assert any(w.startswith("noisy") for w in res["warnings"])
    assert res["edges"]["count"] == 2 and res["edges"]["specks"] == 0
    assert abs(rounds(res)[0]["circle"]["d"] - 2.0) < 0.2
    assert abs(rounds(pcqa.check(P, None, axes=(2,)))[0]["circle"]["d"] - 2.0) < 0.2
    # without noise a CAD export; points in pairs 1 mm apart above it have no plane and count in neither the
    # scatter nor its neighbours, those of the plane's points: 200 per mm2 over the disc of 0.5 mm
    P, N = plane(rng, 0.0, n=20000, half=5.0)
    pairs = np.mgrid[-10:10, -10:10, 2:21].reshape(3, -1).T[:7500].astype(float)
    res = pcqa.check(np.r_[P, pairs, pairs + [0.01, 0.0, 0.0]], np.tile(UP, (35000, 1)), axes=())
    assert res["source"] == "cad" and 145 < res["scatter"]["neighbours"] < 165


def test_only_a_loop_that_goes_round_its_circle_is_round(tmp_path):
    rng = np.random.default_rng(2)
    # a band 1 mm wide along 40 degrees of a circle of radius 20: its loop fits a circle well within 5 % of
    # its radius, and does not go round it
    rho, phi = np.sqrt(rng.uniform(20.0 ** 2, 21.0 ** 2, 4000)), rng.uniform(0, np.radians(40.0), 4000)
    res = pcqa.check(np.c_[rho * np.cos(phi), rho * np.sin(phi), np.zeros(4000)], np.tile(UP, (4000, 1)), axes=(2,))
    assert res["edges"]["count"] == 1 and rounds(res) == []
    # a square of two triangles: its four corners lie on a circle, its edges do not
    V, F = mesh(tmp_path, np.array([[[0, 0, 0], [2, 0, 0], [2, 2, 0]], [[0, 0, 0], [2, 2, 0], [0, 2, 0]]], float))
    res = pcqa.check(V=V, F=F, axes=(2,))
    assert res["edges"]["count"] == 1 and rounds(res) == []


def test_roundness_is_judged_across_the_axis_of_a_loop(tmp_path):
    # a bore the scanner saw 1 to 3 mm into: its edge ragged along the bore, round across it
    V, F = mesh(tmp_path, box(bore=2.0 + np.sin(3 * (2 * np.pi * np.arange(64) / 64))))
    (edge,) = pcqa.check(V=V, F=F, axes=())["edges"]["loops"]
    assert abs(edge["circle"]["d"] - 4.0) < 0.05
    # a square hole 4 × 4: its rms across the axis is 0.106 of its circle's radius
    th = 2 * np.pi * np.arange(64) / 64 - np.pi / 4
    V, F = mesh(tmp_path, box(r=2.0 / np.maximum(np.abs(np.cos(th)), np.abs(np.sin(th)))))
    (edge,) = pcqa.check(V=V, F=F, axes=())["edges"]["loops"]
    assert edge["circle"] is None
    # a hole ⌀0.4 in a mesh whose vertices are 0.03 mm off: round within 3 x the scatter, not 6 % of its radius
    V, F = mesh(tmp_path, box(r=0.2), jitter=0.03)
    (edge,) = pcqa.check(V=V, F=F, axes=())["edges"]["loops"]
    assert abs(edge["circle"]["d"] - 0.4) < 0.05


def test_a_cad_export_by_its_flat_edges_and_a_scan(tmp_path):
    T = box(a=60.0)
    V, F = mesh(tmp_path, T, turn=37.0)
    res = pcqa.check(V=V, F=F, axes=())
    assert res["source"] == "cad" and res["source_evidence"]["coplanar_share"] > 0.7
    V, F = mesh(tmp_path, T, turn=37.0, jitter=0.01)
    res = pcqa.check(V=V, F=F, axes=())
    assert res["source"] == "scan" and res["source_evidence"]["coplanar_share"] < 0.05
    # a disc with a half-round rim split into fine strips: a CAD export whose scatter, the rim's curvature
    # within the radius, is over the noisy line, and which is not called noisy
    V, F = mesh(tmp_path, puck())
    res = pcqa.check(V=V, F=F, axes=())
    assert res["source"] == "cad" and 3 * res["scatter"]["median"] > 0.1 and res["warnings"] == []


def test_the_open_hole_of_a_box_its_circle_and_thickness(tmp_path):
    V, F = mesh(tmp_path, box())
    res = pcqa.check(V=V, F=F)
    (hole,) = res["edges"]["loops"]
    assert res["edges"]["count"] == 1 and hole["n"] == 64
    assert abs(hole["circle"]["d"] - 4.0) < 0.05 and np.allclose(hole["circle"]["centre"], [0.0, 0.0, 6.0], atol=1e-3)
    assert np.allclose([hole["centre"], hole["min"], hole["max"], hole["size"]],
                       [[0.0, 0.0, 6.0], [-2.0, -2.0, 6.0], [2.0, 2.0, 6.0], [4.0, 4.0, 0.0]], atol=1e-6)
    assert hole["length"] == pytest.approx(64 * 4.0 * np.sin(np.pi / 64), rel=1e-6)
    sampled = res["scatter"]["sampled"]
    assert sampled["n_used"] < sampled["n_in"] == len(V)          # the corners alone in the radius: no plane
    assert sampled["dropped_share"] == pytest.approx(1 - sampled["n_used"] / sampled["n_in"])
    assert sampled["reason"].startswith("all %d points, " % len(V))
    for ax, t in (("x", 20.0), ("y", 20.0), ("z", 6.0)):
        p = res["parallel"][ax]
        assert p["thickness"] == pytest.approx(t, abs=1e-5) and p["skew_deg"] < 1e-4
    no_edges = [w for w in res["warnings"] if w.startswith("no open edges")]
    assert no_edges == []
    V, F = mesh(tmp_path, box(closed=True))
    res = pcqa.check(V=V, F=F, axes=(2,))
    assert res["source"] == "cad" and res["edges"]["count"] == 0 and res["warnings"] == []
    V, F = mesh(tmp_path, box(closed=True), jitter=0.01)
    res = pcqa.check(V=V, F=F, axes=(2,))
    assert res["source"] == "scan" and any(w.startswith("no open edges") for w in res["warnings"])
    # a fin on the bottom's diagonal, that edge on three triangles, leaves its own two edges an open chain, a
    # speck; two triangles touching at a corner leave a branching of six, an open chain listed: neither a loop,
    # both in the length
    fin = [[[10.0, -10.0, 0.0], [-10.0, 10.0, 0.0], [0.0, 0.0, -3.0]]]
    bow = [[[0.0, 0.0, 20.0], [1.0, 0.0, 20.0], [0.0, 1.0, 20.0]], [[0.0, 0.0, 20.0], [-1.0, 0.0, 20.0], [0.0, -1.0, 20.0]]]
    V, F = mesh(tmp_path, np.r_[box(), fin, bow])
    edges = pcqa.check(V=V, F=F, axes=())["edges"]
    assert (edges["count"], edges["chains"], edges["specks"]) == (1, 1, 1)
    assert [(lp["n"], lp["closed"]) for lp in edges["loops"]] == [(64, True), (6, False)]
    assert edges["length"] == pytest.approx(64 * 4.0 * np.sin(np.pi / 64) + 2 * (2 + np.sqrt(2)) + 2 * np.sqrt(209.0),
                                            rel=1e-6)


def test_an_open_chain_counts_in_the_length_and_gets_a_circle_unless_it_branches(tmp_path):
    # a closed box as a scan, a flap off its bottom's diagonal, that edge on three triangles: the flap's three
    # free edges are its one open edge, an open chain, and the box is not closed
    a, b = [10.0, -10.0, 0.0], [-10.0, 10.0, 0.0]
    flap = [[a, b, [-10.0, 10.0, -3.0]], [a, [-10.0, 10.0, -3.0], [10.0, -10.0, -3.0]]]
    V, F = mesh(tmp_path, np.r_[box(closed=True), flap], jitter=0.01)
    res = pcqa.check(V=V, F=F, axes=())
    e = res["edges"]
    assert (e["count"], e["chains"], e["specks"]) == (0, 1, 0) and abs(e["length"] - (6 + 20 * np.sqrt(2))) < 0.1
    (chain,) = e["loops"]
    assert chain["n"] == 3 and chain["closed"] is False and chain["circle"] is None
    assert [w.split(":")[0] for w in res["warnings"]] == ["open edges"]
    # with a fin instead, its two free edges a speck, it is not called closed either
    V, F = mesh(tmp_path, np.r_[box(closed=True), [[a, b, [0.0, 0.0, -3.0]]]], jitter=0.01)
    res = pcqa.check(V=V, F=F, axes=())
    assert res["edges"]["specks"] == 1 and [w.split(":")[0] for w in res["warnings"]] == ["open edges"]
    # a round hole whose rim touches a small triangle at one vertex: a branching, round, and given no circle
    th = 2 * np.pi * np.arange(64) / 64 - np.pi / 4
    ring = np.c_[2 * np.cos(th), 2 * np.sin(th), np.full(64, 6.0)]                 # box()'s rim vertices
    V, F = mesh(tmp_path, np.r_[box(), [[ring[0], ring[0] + [-0.2, 0.0, 0.0], ring[0] + [0.0, 0.2, 0.0]]]])
    (rim,) = pcqa.check(V=V, F=F, axes=())["edges"]["loops"]
    assert rim["n"] == 67 and rim["closed"] is False and rim["circle"] is None
    # a fin both ways on a rim edge puts it on three triangles: the rim short of one such edge is an open
    # chain, unbranched, and gets its circle; short of 34, an arc of 169° does not go round its centre
    for gap, d in ((1, 4.0), (34, None)):
        fins = [tr for k in range(gap) for tr in ((ring[k], ring[k + 1], [0.0, 0.0, 9.0]),
                                                  (ring[k + 1], ring[k], [0.0, 0.0, 9.0]))]
        V, F = mesh(tmp_path, np.r_[box(), fins])
        (rim,) = pcqa.check(V=V, F=F, axes=())["edges"]["loops"]
        assert rim["n"] == 64 - gap and rim["closed"] is False
        assert rim["circle"] is None if d is None else abs(rim["circle"]["d"] - d) < 0.05


def test_the_longest_loops_and_the_longest_round_ones_are_listed(tmp_path):
    # six square holes, the longest loops, and twelve round ones: the five longest listed, then the ten
    # longest round ones
    th = 2 * np.pi * np.arange(64) / 64 - np.pi / 4
    square = 2.0 / np.maximum(np.abs(np.cos(th)), np.abs(np.sin(th)))
    radii = [square] * 6 + list(np.linspace(1.0, 1.5, 12))
    V, F = mesh(tmp_path, np.concatenate([box(r=r) + [30.0 * q, 0.0, 0.0] for q, r in enumerate(radii)]))
    edges = pcqa.check(V=V, F=F, axes=())["edges"]
    assert edges["count"] == 18 and [lp["circle"] is not None for lp in edges["loops"]] == [False] * 5 + [True] * 10
    assert edges["length"] == pytest.approx(6 * 16.0 + 128 * np.sin(np.pi / 64) * sum(radii[6:]), rel=1e-6)


def test_a_plate_with_faces_half_a_degree_apart():
    rng = np.random.default_rng(3)
    P, N = plate(rng, 0.5)
    planes = [{"n": [0.0, 0.0, -1.0], "area": 300.0, "rms": 0.02, "centroid": [0, 0, 0]},
              {"n": [-np.sin(np.radians(0.5)), 0.0, np.cos(np.radians(0.5))], "area": 400.0, "rms": 0.01,
               "centroid": [0, 0, 2]},
              {"n": [0.0, 0.0, 1.0], "area": 50.0, "rms": 0.03, "centroid": [5, 5, 2]}]
    res = pcqa.check(P, N, axes=(2,), planes=planes)
    p = res["parallel"]["z"]
    assert abs(p["skew_deg"] - 0.5) < 0.05 and np.allclose(p["direction"], [1.0, 0.0, 0.0], atol=0.02)
    assert abs(p["faces"]["+z"] - 0.5) < 0.05 and p["faces"]["-z"] < 0.05
    assert abs(p["to"] - p["from"] - 20 * np.tan(np.radians(0.5))) < 0.02
    assert any(w.startswith("faces across z diverge by 0.5") for w in res["warnings"])
    assert res["parallel"]["planes"] == [{"planes": [0, 1], "angle_deg": pytest.approx(0.5, abs=1e-6)},
                                         {"planes": [0, 2], "angle_deg": pytest.approx(0.0, abs=1e-6)}]
    assert res["scatter"]["plane_sigma"] == 0.01
    assert res["scatter"]["sampled"]["dropped_share"] == pytest.approx(1 - res["scatter"]["sampled"]["n_used"] / 80000)
    assert json.dumps(pcqa.check(P, N, axes=(2,), planes=planes)) == json.dumps(res)


def test_a_parallel_plate_with_a_block_and_a_dent():
    # both faces waved alike along x; the block's third of the cells off the band, the dent's tenth beyond the
    # thickness's plane: neither in its percentiles nor in the faces' planes, which the wave tilts alike
    P, N = plate(np.random.default_rng(4), block=True, wave=0.1)
    res = pcqa.check(P, N, axes=(2,))
    p = res["parallel"]["z"]
    assert p["skew_deg"] < 0.05 and abs(p["thickness"] - p["p50"]) < 0.01 and abs(p["p50"] - 2.0) < 0.05
    assert not any(w.startswith("faces across") for w in res["warnings"])
    assert p["band"] == pytest.approx((0.95 * p["thickness"], 1.05 * p["thickness"]))
    c = p["cells"]
    assert abs(c["dropped"]["off_band"] / c["n_in"] - 1 / 3) < 0.02 and abs(c["dropped"]["outliers"] / c["n_in"] - 0.1) < 0.02
    assert c["n_used"] == c["n_in"] - c["dropped"]["off_band"] - c["dropped"]["outliers"]
    assert c["dropped_share"] == pytest.approx(1 - c["n_used"] / c["n_in"])
    assert p["p5"] > p["thickness"] - 0.03 and abs(p["faces"]["+z"] - p["faces"]["-z"]) < 0.02
    # a plate 1 mm thick with 0.03 mm of noise: its band ±3 x the scatter, over 5 % of the thickness
    P, N = plate(np.random.default_rng(6), n=10000, t=1.0, sigma=0.03)
    res = pcqa.check(P, N, axes=(2,))
    p, half = res["parallel"]["z"], 3 * res["scatter"]["median"]
    assert half > 0.05 * p["thickness"] and p["band"] == pytest.approx((p["thickness"] - half, p["thickness"] + half))


def test_the_height_maps_of_a_mesh_hold_every_cell_it_covers():
    # a plate 10 × 10 × 1, each face in 8 × 8 quads split along a diagonal: 1.7 off the origin the diagonals
    # pass through cell centres, on none exactly to rounding, and its 40 × 40 cells are met from either side;
    # at the origin, a loose vertex at (-0.125, -0.125) setting the grid, its quads' edges along x lie on rows'
    # centre lines and its 41 × 41 cells are met
    q = (np.arange(8)[:, None] * 9 + np.arange(8)).ravel()        # each quad's corner in a 9 × 9 grid
    face = np.r_[np.c_[q, q + 9, q + 10], np.c_[q, q + 10, q + 1]]
    for off, loose, cells in ((1.7, [], 40 * 40), (0.0, [-0.125, -0.125, 0.5], 41 * 41)):
        g = off + 1.25 * np.arange(9)
        G = np.c_[np.repeat(g, 9), np.tile(g, 9)]
        V = np.r_[np.c_[G, np.zeros(81)], np.c_[G, np.ones(81)], np.reshape(loose, (-1, 3))]
        p = pcqa.check(V=V, F=np.r_[face, face + 81], axes=(2,))["parallel"]["z"]
        assert p["cells"]["n_in"] == p["cells"]["n_used"] == cells and p["thickness"] == 1.0


def test_a_bad_input_is_refused(tmp_path):
    P = np.zeros((10, 3))
    V, F = mesh(tmp_path, box())
    for kw in ({}, {"P": P, "V": V, "F": F}, {"V": V}, {"P": P[:, :2]}, {"V": V, "F": F[:, :2]}):
        with pytest.raises(pcqa.FitError):
            pcqa.check(**kw)
    V, F = mesh(tmp_path, np.array([[[0, 0, 0], [2, 0, 0], [2, 2, 0]], [[0, 0, 0], [2, 2, 0], [0, 2, 0]]], float))
    with pytest.raises(pcqa.FitError, match="seen edge-on"):
        pcqa.check(V=V, F=F, axes=(0,))


def test_the_command_line_prints_the_text_and_writes_the_json_beside_the_file(tmp_path, capsys):
    V, F = mesh(tmp_path, box())
    pcqa.main([str(tmp_path / "mesh.stl"), "--axis", "z", "--out", str(tmp_path / "qa.png")])
    res = json.loads((tmp_path / "mesh.qa.json").read_text())
    assert res == json.loads(json.dumps(pcqa.check(V=V, F=F, axes=(2,))))
    assert capsys.readouterr().out.splitlines()[:len(res["text"])] == res["text"]
    assert (tmp_path / "qa.png").read_bytes()[:4] == b"\x89PNG"
    P, N = plane(np.random.default_rng(5), 0.01, n=8000, half=4.0)
    pcv.write_ply(str(tmp_path / "cloud.ply"), P, N)
    pcqa.main([str(tmp_path / "cloud.ply"), "--axis", "z"])
    assert "median_scatter" in json.loads((tmp_path / "cloud.qa.json").read_text())["source_evidence"]
