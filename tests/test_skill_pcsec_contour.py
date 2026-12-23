"""`skills/hammerola-scan/scripts/pcsec.py`: view_mask and contour, the loops of a mask of cells read as one circle or
as lines and arcs with the corners and their fillets, and `pcv.face_map(contours=True)`.

Pinned here, on masks rasterised from shapes of known size (a cell is occupied when its centre is inside; the grid is
offset so that no side runs through cell centres):

  * a rounded rectangle 46.3 x 27.1 with corners r 3.3, at 0.1 mm cells, is 4 lines, each within 0.05 of its side
    and the opposite lines 46.3 and 27.1 apart to 0.05, and 4 corners where those lines meet, each with its fillet,
    r within 0.1 of 3.3, touching the lines r from the corner; its 1468 vertices were read as 293 means of runs of
    5 or 6 and a loop of 3200 as 400 means of runs of 8, and the answer and the text say so;
  * a stadium 2.31 x 3.42 at 0.03 mm cells and tol 0.05, along u and turned 20 and 45 degrees, is 2 lines and 2 half
    circles of r 1.155 (within 0.05) bowing outward, free arcs, no corner;
  * a slot 7 x 4 with ends r 2, 220 vertices, read whole, is 2 lines and 2 half circles (as means of pairs of
    vertices, 3 arcs);
  * a hexagon turned 12 degrees is 6 lines meeting at 6 sharp corners, and so is one of apothem 3 read whole,
    whose arcs over several sides the runs test turns down;
  * a ragged strip 0.4 wide is pieces within tol, not one line through its middle, and no corner far off;
  * a sharp-cornered plate turned 2 degrees is 4 lines meeting at 4 sharp corners, its trace's own vertices within
    0.1 of them;
  * a slot whose sides are 6.9 degrees apart, its ends r 1.2 and 1.8, is 2 lines and 2 free arcs bowing out: its
    sides cross farther away than the slot is across, so no corner;
  * a disc 4 across is one circle, its diameter and centre to 0.03, and so is a disc 4.1 across ragged by two cells
    in three places, as a scan's hole is, at the default tol of 3 cells, and at 0.02 mm cells one ragged by 0.08, by
    the tol's floor of 0.1; an ellipse whose trace stays within tol of its circle but with an rms over tol/2 is no
    circle, nor is a disc with a bump 0.4 out;
  * a plate with a round hole is its outer loop with 4 sharp corners and a hole in it, a circle; two squares that
    touch at a corner are two loops, and two empty squares that touch at a corner one hole; loops under min_area are
    dropped and counted, the rest read largest first up to `loops`, the others counted too; a loop holding
    min_area of cells is kept, outer or hole, though the polygon through its sides' middles is half a cell less;
  * view_mask drops the points facing away from the viewer, keeps a steep wall facing it, keeps the points in its box
    and in its band, and counts the rest by reason; with
    view= it gives the frame; the same mask gives the same answer to the bit; a trace the pieces miss by more than
    tol is said so in the text;
  * face_map(None, ...) draws nothing, and contours=True gives each region and hole its shape and the text a line
    per loop, and draws them over the picture, a shape that misses its trace by more than tol grey and unlabelled.

The script needs numpy, scipy and, for face_map's picture (into a temporary directory), Pillow (requirements.txt); it
is loaded from `skills/hammerola-scan/scripts/` by path together with `pcv` and `pcfit`, which it imports.
"""

import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcsec_contour",
                                               ROOT / "skills" / "hammerola-scan" / "scripts" / "pcsec.py")
pcsec = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive. pcsec puts
# skills/hammerola-scan/scripts/ in front of sys.path and imports pcv and pcfit by their bare names; all are taken
# back (pcsec keeps its own references), so a later test in this process finds none of them.
SCRIPTS = ("pcv", "pcfit", "pcsec")
_bytecode, _path, _had = sys.dont_write_bytecode, list(sys.path), {m for m in SCRIPTS if m in sys.modules}
sys.dont_write_bytecode = True
_SPEC.loader.exec_module(pcsec)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path
for _m in set(SCRIPTS) - _had:
    sys.modules.pop(_m, None)
pcv = pcsec.pcv


@pytest.fixture
def scripts_imported():
    """face_map(contours=True) imports pcsec from beside pcv: no bytecode, and sys.path and the scripts' modules
    taken back."""
    bytecode, path, had = sys.dont_write_bytecode, list(sys.path), {m for m in SCRIPTS if m in sys.modules}
    sys.dont_write_bytecode = True
    yield
    sys.dont_write_bytecode, sys.path[:] = bytecode, path
    for m in set(SCRIPTS) - had:
        sys.modules.pop(m, None)


def raster(sdf, half, pix=0.1, at=(0.037, 0.013)):
    """The cells of the square 2·half across about the origin (offset by `at`) whose centres sdf(u, v) <= 0, and
    their grid."""
    u0, v0 = at[0] - half, at[1] - half
    n = int(round(2 * half / pix))
    U, V = np.meshgrid(u0 + (np.arange(n) + 0.5) * pix, v0 + (np.arange(n) + 0.5) * pix)
    return sdf(U, V) <= 0, {"u0": u0, "v0": v0, "pix": pix}


def box(w, h, r=0.0, c=(0.0, 0.0), deg=0.0):
    """Signed distance to a w x h rectangle with corners r, centred at c and turned deg."""
    cs, sn = np.cos(np.radians(deg)), np.sin(np.radians(deg))

    def f(U, V):
        X, Y = cs * (U - c[0]) + sn * (V - c[1]), -sn * (U - c[0]) + cs * (V - c[1])
        qx, qy = np.abs(X) - (w / 2 - r), np.abs(Y) - (h / 2 - r)
        return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r
    return f


def disc(d, c=(0.0, 0.0)):
    return lambda U, V: np.hypot(U - c[0], V - c[1]) - d / 2


def ragged(d, pix, cells, w, half, at):
    """A disc d across at `pix` cells, its rim `cells` cells out at 0 and 200 degrees and in at 90, over w mm of it."""
    M, g = raster(disc(d), half, pix, at)
    U, V = np.meshgrid(*(x0 + (np.arange(len(M)) + 0.5) * pix for x0 in (g["u0"], g["v0"])))
    R = np.hypot(U, V)
    for deg, out in ((0, cells), (90, -cells), (200, cells)):
        rim = np.abs(np.angle(np.exp(1j * (np.arctan2(V, U) - np.radians(deg))))) * R <= w
        M = M | rim & (R <= d / 2 + out * pix) if out > 0 else M & ~(rim & (R >= d / 2 + out * pix))
    return M, g


def kinds(lp):
    return [p["kind"] for p in lp["primitives"]]


def test_a_rounded_rectangle_is_four_lines_and_four_filleted_corners():
    M, g = raster(box(46.3, 27.1, 3.3), 25.0)
    res = pcsec.contour(M, g)
    (lp,) = res["loops"]
    assert (lp["hole"], lp["circle"], sorted(kinds(lp))) == (False, None, ["arc"] * 4 + ["line"] * 4), res["text"]
    # the splitter read its 1468 vertices as means of runs of ceil(1468 / 300) = 5 or 6; one 100 x 60 across, 3200
    # vertices, as means of runs of 8, the cap
    assert (lp["n"], lp["read"], lp["run"]) == (1468, 293, 5), res["text"]
    assert "its 1468 vertices read as 293 means of runs of 5 or 6" in res["text"][1], res["text"]
    big = pcsec.contour(*raster(box(100.0, 60.0, 3.3), 52.0))["loops"][0]
    assert (big["n"], big["read"], big["run"]) == (3200, 400, 8), (big["n"], big["read"], big["run"])
    lines = [p for p in lp["primitives"] if p["kind"] == "line"]
    across = {0: [], 1: []}                              # the lines' positions across u, across v
    for p in lines:
        j = 0 if abs(p["direction"][1]) > 0.99 else 1
        across[j].append(p["centre"][j])
        assert abs(abs(p["centre"][j]) - (23.15, 13.55)[j]) <= 0.05, res["text"]
    assert all(abs(abs(np.subtract(*across[j])) - s) <= 0.05 for j, s in ((0, 46.3), (1, 27.1))), res["text"]
    assert len(lp["corners"]) == 4, res["text"]
    for c in lp["corners"]:
        f = c["fillet"]
        assert np.allclose(np.abs(c["at"]), (23.15, 13.55), atol=0.05) and abs(f["r"] - 3.3) <= 0.1, res["text"]
        # at a right angle each tangent point is r from the corner along its line
        assert all(abs(np.linalg.norm(np.subtract(f[k], c["at"])) - f["r"]) <= 0.1 for k in ("from", "to")), res["text"]


@pytest.mark.parametrize("deg", [0.0, 20.0, 45.0])
def test_a_stadium_at_fine_cells_and_tol_is_two_lines_and_two_free_half_circles_bowing_out(deg):
    # arcs carried along its 1.11 mm sides stray under 0.1 from them: within the default tol of 0.1 at 0.03 mm cells
    # they win as fewer pieces at 20 and 45 degrees (a line and 2 arcs; 3 arcs); at tol 0.05 the sides are lines
    res = pcsec.contour(*raster(box(3.42, 2.31, 1.155, deg=deg), 3.0, pix=0.03, at=(0.011, 0.004)), tol=0.05)
    (lp,) = res["loops"]
    assert sorted(kinds(lp)) == ["arc", "arc", "line", "line"] and lp["corners"] == [], res["text"]
    for p in lp["primitives"]:
        if p["kind"] == "arc":
            assert abs(p["r"] - 1.155) <= 0.05 and abs(p["angle_deg"] - 180) < 5, res["text"]
            assert np.linalg.norm(p["mid"]) > np.linalg.norm(p["centre"]) + 0.5 * p["r"], res["text"]


def test_a_slot_of_a_few_hundred_vertices_read_whole_is_two_lines_and_two_half_circles():
    # its 220 vertices go to the splitter as they are: as means of pairs of vertices it reads 3 arcs
    res = pcsec.contour(*raster(box(7.0, 4.0, 2.0), 6.0))
    (lp,) = res["loops"]
    assert lp["n"] <= pcsec.TRACE_POINTS and (lp["read"], lp["run"]) == (lp["n"], 1), res["text"]
    assert sorted(kinds(lp)) == ["arc", "arc", "line", "line"] and lp["corners"] == [], res["text"]
    for p in lp["primitives"]:
        if p["kind"] == "arc":
            assert abs(p["r"] - 2.0) <= 0.05 and abs(p["angle_deg"] - 180) < 5, res["text"]
            assert np.linalg.norm(p["mid"]) > np.linalg.norm(p["centre"]) + 0.5 * p["r"], res["text"]


def hexagon(apothem, deg):
    """The largest of a regular hexagon's sides' signed distances, its first side's normal at deg."""
    return lambda U, V: np.max([np.cos(np.radians(a)) * U + np.sin(np.radians(a)) * V - apothem
                                for a in deg + 60.0 * np.arange(6)], 0)


def test_a_hexagon_turned_12_degrees_is_six_lines_meeting_at_sharp_corners():
    res = pcsec.contour(*raster(hexagon(5.0, 12.0), 7.0))
    (lp,) = res["loops"]
    assert kinds(lp) == ["line"] * 6 and [c["fillet"] for c in lp["corners"]] == [None] * 6, res["text"]


def test_a_small_hexagon_read_whole_is_six_lines_meeting_at_sharp_corners():
    # apothem 3, 258 vertices: arcs over two or three of its sides stay within the default tol of 3 cells and are
    # fewer pieces, but leave their residuals in long runs of one sign, which the runs test turns down
    res = pcsec.contour(*raster(hexagon(3.0, 0.0), 5.0))
    (lp,) = res["loops"]
    assert lp["n"] <= pcsec.TRACE_POINTS and (lp["read"], lp["run"]) == (lp["n"], 1), res["text"]
    assert kinds(lp) == ["line"] * 6 and [c["fillet"] for c in lp["corners"]] == [None] * 6, res["text"]


def test_a_ragged_narrow_strip_is_not_one_line_through_its_middle():
    # the lines along its long sides are under 3 degrees apart by |cos| but run opposite ways, so they stay apart
    # (joined they are one line through the strip's middle, 0.31 off its trace) and meet at no corner (they cross
    # 7600 mm off)
    M = np.zeros((10, 98), bool)
    M[3:7, 2:96] = True                                  # 9.4 x 0.4
    for s in range(0, 94, 10):
        M[7, 2 + s:7 + s] = True                         # a bump of 5 cells above every 10
        M[2, 7 + s:12 + s] = True                        # and below, between them
    res = pcsec.contour(M, {"u0": 0.0, "v0": 0.0, "pix": 0.1})
    (lp,) = res["loops"]
    assert len(lp["primitives"]) >= 2 and lp["max_dev"] <= res["tol"] and lp["corners"] == [], res["text"]


def test_a_sharp_cornered_plate_turned_2_degrees_keeps_within_the_cells_steps():
    # the run two lines share at their corner is measured from the nearer line (from the farther: 0.5)
    M, g = raster(box(40.0, 6.0, deg=2.0), 22.0)
    res = pcsec.contour(M, g)
    (lp,) = res["loops"]
    assert kinds(lp) == ["line"] * 4 and [c["fillet"] for c in lp["corners"]] == [None] * 4, res["text"]
    assert lp["max_dev"] < 0.1, res["text"]
    # max_dev is of the trace's own vertices, the middles of the cells' sides, not of the runs' means
    q = sorted((np.subtract(lp["max_dev_at"], (g["u0"], g["v0"])) / g["pix"]) % 1)
    assert np.allclose(q, (0, 0.5), atol=1e-6) or np.allclose(q, (0.5, 1), atol=1e-6), lp["max_dev_at"]


def test_a_tapered_slot_has_no_corner_far_beyond_it():
    # ends r 1.8 and 1.2, 10 apart: its sides are 6.9 degrees apart and cross 20 and 30 mm from the ends' centres,
    # farther than the slot is across (13.5 mm, its bounding box's diagonal), so its end arcs round no corner of it
    s = (1.8 - 1.2) / 10.0
    n = np.array([s, np.sqrt(1 - s * s)])

    def taper(U, V):
        side = np.maximum(U * n[0] + np.abs(V) * n[1] - (-5 * n[0] + 1.8),
                          np.maximum(-5 + 1.8 * s - U, U - 5 - 1.2 * s))
        return np.minimum(np.minimum(disc(3.6, (-5, 0))(U, V), disc(2.4, (5, 0))(U, V)), side)
    res = pcsec.contour(*raster(taper, 8.0))
    (lp,) = res["loops"]
    assert sorted(kinds(lp)) == ["arc", "arc", "line", "line"] and lp["corners"] == [], res["text"]
    arcs = sorted((p for p in lp["primitives"] if p["kind"] == "arc"), key=lambda p: p["r"])
    assert [round(p["r"], 1) for p in arcs] == [1.2, 1.8], res["text"]
    # free arcs, each bowing out of the slot: its middle is beyond its centre, away from the other end
    assert arcs[0]["mid"][0] > arcs[0]["centre"][0] + 1.0, res["text"]
    assert arcs[1]["mid"][0] < arcs[1]["centre"][0] - 1.5, res["text"]


def test_a_disc_is_one_circle_and_an_oval_or_a_bump_is_not():
    res = pcsec.contour(*raster(disc(4.0), 3.0))
    (lp,) = res["loops"]
    c = lp["circle"]
    assert abs(2 * c["r"] - 4.0) <= 0.03 and np.hypot(*c["centre"]) <= 0.03 and lp["primitives"] == [], res["text"]
    # a disc 4.1 across ragged by two cells of 0.1 in three places, as a scan's hole is, strays 0.23 from its circle,
    # within the default tol of 3 cells; at 0.02 mm cells a disc ragged by 0.08 strays 0.09, within its floor of 0.1
    for args, dev in (((4.1, 0.1, 2, 0.05, 3.0, (0.037, 0.013)), (0.2, 0.3)),
                      ((4.0, 0.02, 4, 0.03, 2.4, (0.0074, 0.0026)), (0.06, 0.1))):
        lp = pcsec.contour(*ragged(*args))["loops"][0]
        assert lp["circle"] and dev[0] < lp["max_dev"] <= dev[1] and abs(2 * lp["circle"]["r"] - args[0]) < 0.02, lp
    # 0.5 out of round: the trace keeps within tol 0.6 of its circle, but its rms is over tol/2
    oval = pcsec.contour(*raster(lambda U, V: np.hypot(U / 5.5, V / 4.5) - 1, 6.0), tol=0.6)["loops"][0]
    assert oval["circle"] is None and oval["primitives"], oval
    # a bump 0.4 out over 0.4 of a disc's rim: the rms stays low, but the bump is over tol
    M, g = raster(lambda U, V: np.minimum(disc(4.0)(U, V), box(0.8, 0.4, c=(2.0, 0.0))(U, V)), 3.0)
    bump = pcsec.contour(M, g, tol=0.3)["loops"][0]
    assert bump["circle"] is None, bump


def test_a_plate_with_a_hole_and_corners_touching_at_a_point():
    M, g = raster(lambda U, V: np.maximum(box(20.0, 12.0)(U, V), -disc(5.0, (3.0, 1.0))(U, V)), 11.0)
    res = pcsec.contour(M, g)
    out, hole = res["loops"]
    assert (out["hole"], out["parent"], hole["hole"], hole["parent"]) == (False, None, True, 0), res["text"]
    assert kinds(out).count("line") == 4 and [c["fillet"] for c in out["corners"]] == [None] * 4, res["text"]
    assert abs(2 * hole["circle"]["r"] - 5.0) <= 0.03 and np.allclose(hole["circle"]["centre"], (3, 1), atol=0.03)
    # occupied cells join across their sides only, empty ones across their corners too (the squares' sides run
    # between cells, so they meet at a corner of four cells)
    two = lambda U, V: np.minimum(box(3, 3, c=(-1.5, -1.5))(U, V), box(3, 3, c=(1.5, 1.5))(U, V))  # noqa: E731
    res = pcsec.contour(*raster(two, 4.0, at=(0.0, 0.0)))
    assert [lp["hole"] for lp in res["loops"]] == [False, False], res["text"]
    res = pcsec.contour(*raster(lambda U, V: np.maximum(box(8, 8)(U, V), -two(U, V)), 5.0, at=(0.0, 0.0)))
    assert [lp["hole"] for lp in res["loops"]] == [False, True], res["text"]


def test_small_loops_are_dropped_and_the_largest_read_and_both_counted():
    # a plate 10 x 10, five squares 2 x 2 (4 mm2) and three 1 x 1 (under 2 mm2) beside it, and three cells alone
    M, g = raster(box(10, 10, c=(-12, 0)), 20.0)
    for k in range(5):
        M |= raster(box(2, 2, c=(-3 + 4 * k, 8)), 20.0)[0]
    for k in range(3):
        M |= raster(box(1, 1, c=(-3 + 4 * k, -8)), 20.0)[0]
    M[[10, 20, 30], [390, 390, 390]] = True
    res = pcsec.contour(M, g, loops=4)
    assert [round(lp["area"]) for lp in res["loops"]] == [100, 4, 4, 4], res["text"]
    assert (res["n_in"], res["n_used"], res["dropped"]) == (12, 4, {"small": 6, "past_limit": 2}), res["text"]
    assert res["dropped_share"] == pytest.approx(8 / 12) and "dropped 6 under 2.000 mm2, 2 past the largest 4" in \
        res["text"][0]


def test_a_loop_holding_min_area_of_cells_is_kept_as_face_map_keeps_it():
    # a block of 10 x 20 cells of 0.1 holds 2.0 mm2, face_map's count; the polygon through its sides' middles 1.995
    g = {"u0": 0.0, "v0": 0.0, "pix": 0.1}
    M = np.zeros((24, 14), bool)
    M[2:22, 2:12] = True
    res = pcsec.contour(M, g)
    assert res["n_used"] == 1 and res["loops"][0]["area"] == pytest.approx(1.995), res["text"]
    assert pcsec.contour(M, g, min_area=2.004)["n_used"] == 0
    M[2, 2] = False
    assert pcsec.contour(M, g)["n_used"] == 0                       # 199 cells
    M = np.zeros((30, 20), bool)
    M[2:28, 2:18] = True
    M[5:25, 5:15] = False                                           # a hole of 10 x 20 empty cells
    res = pcsec.contour(M, g)
    assert [lp["hole"] for lp in res["loops"]] == [False, True], res["text"]
    assert res["loops"][1]["area"] == pytest.approx(1.995), res["text"]


def test_the_same_mask_gives_the_same_answer_to_the_bit():
    M, g = raster(lambda U, V: np.maximum(box(20.0, 12.0, 2.0)(U, V), -box(6, 3, 1.5, c=(3, 1), deg=30)(U, V)), 11.0)
    assert json.dumps(pcsec.contour(M, g), sort_keys=True) == json.dumps(pcsec.contour(M, g), sort_keys=True)


def test_a_trace_its_pieces_miss_by_more_than_tol_is_said_so():
    # a tolerance under the cells' own steps: some piece cannot keep within it
    res = pcsec.contour(*raster(box(6, 4, 1.0, deg=17), 5.0), tol=0.02)
    (lp,) = res["loops"]
    assert lp["max_dev"] > 0.02 and "over tol 0.020" in res["text"][1], res["text"]


def plates(step=0.05):
    """A plate 20 x 12 at z 0 with a round hole 5 across at (3, 1), facing +Z; a plate 4 x 4 at z 2 over it, facing +Z;
    a wall at x 12 facing +X and 10 degrees up, and one at x -12 facing -X and 10 degrees down. Points every `step`."""
    g = np.arange(-12, 12, step) + step / 2
    U, V = (a.ravel() for a in np.meshgrid(g, g))
    low = (np.abs(U) <= 10) & (np.abs(V) <= 6) & (np.hypot(U - 3, V - 1) > 2.5)
    high = (np.abs(U + 5) <= 2) & (np.abs(V + 2) <= 2)
    wall = np.c_[np.full(400, 12.0), np.linspace(-5, 5, 400), np.linspace(0, 1, 400)]
    up = np.array([np.cos(np.radians(10)), 0, np.sin(np.radians(10))])
    P = np.r_[np.c_[U[low], V[low], np.zeros(low.sum())], np.c_[U[high], V[high], np.full(high.sum(), 2.0)], wall,
              wall * [-1, 1, 1]]
    N = np.r_[np.tile([0, 0, 1.0], (low.sum() + high.sum(), 1)), np.tile(up, (400, 1)), np.tile(-up, (400, 1))]
    return P, N, int(low.sum()), int(high.sum())


def test_view_mask_keeps_the_points_facing_the_viewer_in_its_box_and_band():
    P, N, n_low, n_high = plates()
    M, g = pcsec.view_mask(P, N, axis=2, side=1, band=(-0.5, 0.5), box=(-11, 11, -7, 4))
    assert M.shape == (110, 220) and (g["u0"], g["v0"], g["pix"]) == (-11, -7, 0.1)
    cut = int((P[:n_low, 1] >= 4).sum())                 # the plate at z 0 beyond the box
    # the wall facing down goes as facing away; the steep wall facing up stays, and is cut by the box
    assert g["dropped"] == {"facing_away": 400, "outside_box": cut + 400, "outside_band": n_high}, g
    assert g["n_used"] == n_low - cut and g["n_in"] == len(P)
    low = np.zeros((110, 220), bool)                     # the cells of the plate at z 0 in the box, and no other
    Q = P[:n_low][P[:n_low, 1] < 4]
    low[((Q[:, 1] + 7) / 0.1).astype(int), ((Q[:, 0] + 11) / 0.1).astype(int)] = True
    assert (M == low).all()
    res = pcsec.contour(M, g)
    assert [lp["hole"] for lp in res["loops"]] == [False, True] and abs(res["loops"][0]["area"] - 200) < 1, res["text"]
    # looking down from +Z along view=, u along +x: v is +y and the frame says so; without N the wall comes in
    M2, g2 = pcsec.view_mask(P, None, view=((0, 0, 0), (0, 0, 1), (1, 0, 0)), band=(-0.5, 0.5))
    assert np.allclose(g2["frame"]["v"], (0, 1, 0)) and g2["dropped"]["facing_away"] == 0
    assert M2[:, int((12.0 - g2["u0"]) / 0.1)].any()
    with pytest.raises(pcsec.FitError, match="none of the"):
        pcsec.view_mask(P, N, axis=2, side=1, band=(5, 6))


def test_face_map_draws_nothing_without_out_and_gives_each_region_and_hole_its_shape(tmp_path, scripts_imported,
                                                                                  monkeypatch):
    P, N, _, _ = plates()
    P = P + np.random.default_rng(1).normal(0, 0.003, P.shape) * N
    monkeypatch.chdir(tmp_path)
    res = pcv.face_map(None, P, N, axis=2, side=1, contours=True)
    assert os.listdir(tmp_path) == []
    (h,) = res["holes"]
    c = h["shape"]["loops"][0]["circle"]
    assert abs(2 * c["r"] - 5.0) <= 0.1 and np.allclose(c["centre"], (3, 1), atol=0.05), h["shape"]["text"]
    assert all("shape" in s for s in res["regions"]) and len(res["regions"]) == 2, res["text"]
    assert sum(t.startswith("h0 shape: C1 outer") for t in res["text"]) == 1, res["text"]
    from PIL import Image, ImageDraw
    texts, draw_text = [], ImageDraw.ImageDraw.text

    def text(self, xy, t, *a, **kw):
        texts.append(t)
        return draw_text(self, xy, t, *a, **kw)

    def labels():
        out = [t for t in texts if re.fullmatch(r"R\d+\.\d\d", t)]
        texts.clear()
        return out

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", text)
    pcv.face_map(str(tmp_path / "face.png"), P, N, axis=2, side=1, contours=True)
    drawn = labels()
    pcv.face_map(str(tmp_path / "plain.png"), P, N, axis=2, side=1)
    # the same shapes, each missing its trace by twice its tol: grey, with no R and no corners
    real = sys.modules["pcsec"].contour

    def missed(m, g, **kw):
        res = real(m, g, **kw)
        for lp in res["loops"]:
            lp["max_dev"] = 2 * res["tol"]
        return res

    monkeypatch.setattr(sys.modules["pcsec"], "contour", missed)
    texts.clear()
    pcv.face_map(str(tmp_path / "loose.png"), P, N, axis=2, side=1, contours=True)

    def count(f, rgb):
        return int((np.asarray(Image.open(tmp_path / f).convert("RGB")) == rgb).all(-1).sum())

    # the hole's circle is drawn orange, a colour the plain picture has nowhere, and labelled; the map itself has a
    # few pixels of the shapes' grey (36 here), the grey shapes thousands; corner dots are green, as level L1's box;
    # lines are black, as the map's own text and ticks, drawn after the shapes
    orange, grey, green, black = ([count(f, rgb) for f in ("face.png", "plain.png", "loose.png")]
                                  for rgb in ((235, 125, 0), pcv.LOOSE_SHAPE, (0, 140, 0), (0, 0, 0)))
    assert orange[0] > 0 and orange[1] == orange[2] == 0 and max(grey[:2]) + 1000 < grey[2], (orange, grey)
    assert drawn and labels() == [] and green[2] == green[1] < green[0], (drawn, green)
    assert black[2] == black[1] < black[0], black
