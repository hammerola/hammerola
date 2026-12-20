"""`skills/hammerola-scan/scripts/pcv.py`: face_map, one face of a cloud as a height map of levels and regions.

Pinned here, on synthetic faces with 0.005 mm of noise along h on every point:

  * two flat faces 0.05 apart are two levels, and the step between them leaves the 400 cells beside
    it flat (under 100 steep cells in all, the noise's); the cells' noise is 0.5 to 0.9 of the
    points' (a cell keeps the highest of its four or so points) and the level step is three times it
    but at least 0.02 — at 0.02 of noise exactly three times it, and the two faces are then one level;
    with tol=0.2 the level step is 0.2 and they are one level too;
  * a pad 1 × 1 at 0.1 on a field at 0 beside a block at 1.0 is a level of its own under
    min_area=0.5, though it has a fiftieth of the block's cells and empty heights on both sides,
    and under the default 2 it joins the field, the nearer by height; a pad 1.5 × 1.5 at 0.07 between
    a field at 0 and a block at 0.14 is one level and one region, all of its 16 × 16 cells;
  * a 30-degree ramp sampled sparser than the cells is still steep over 0.7 of the map (an empty cell
    takes the slope of the seen cell its height came from), and bands=[(0, 3), (3, 6)] put every cell
    of it, steep or not, in two levels, with no form;
  * a plate tilted 3 degrees is one level whose plane gives the tilt to 0.05 degrees, rising along +u,
    and no form is taken off it: a quadric is no better than a plane (F-test) and bent less than the
    level step; a saddle 0.01 high to low over 20 × 20 stays on for the bend alone;
  * a button 9.3 across, its top an R 30 dome (8.9 degrees at the rim) 0.5 above a flat field and
    falling to it over a 20-degree bevel, is one region of a level of its own, 9.3 ± 0.2 across: the
    bevel is steep, and the 200 or so of its 4600 cells the noise leaves flat, at heights all down
    it, join neither the button nor the field;
  * a plate 60 long sagging 0.4 with a pad 0.1 proud on it is one level as it is and two once "auto"
    takes the quadric off (its u² term the sag's to 1 %, the pad left out of the fit; one level
    before), the pad's level and region at the pad's own height, its points' median to 0.01, and the
    plate's level spread by the noise about the sag (sigma under 0.01) and its band holding the
    plate's own median height; form="plane" fits a plane (three coefficients, no bend); tilted 6
    degrees, its form stays on (steeper than 5 degrees) and it stays one level;
  * that plate turned 30 degrees about X and seen with view along its face has the same levels and the
    same regions to a cell, each level's plane in part coordinates (the axis view's plane turned with
    the cloud, its normal the face's to 0.01), and `frame` is the face's own u, v = normal × u and
    normal.

The script needs numpy, scipy and Pillow (requirements.txt); the pictures go to a temporary directory. It
is loaded from `skills/hammerola-scan/scripts/` by path.
"""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcv", ROOT / "skills" / "hammerola-scan" / "scripts" / "pcv.py")
pcv = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive; whatever the
# load adds to sys.path or sys.modules is taken back, so a later test in this process finds neither
_bytecode, _path, _modules = sys.dont_write_bytecode, list(sys.path), set(sys.modules)
sys.dont_write_bytecode = True
_SPEC.loader.exec_module(pcv)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path
for _name in set(sys.modules) - _modules:
    del sys.modules[_name]

NOISE = 0.005


def cloud(rng, u0, u1, v0, v1, step, height, noise=NOISE):
    """One point anywhere in each step × step square of the rectangle, at height(u, v) plus noise
    along h, all facing +h."""
    u, v = (g.ravel() for g in np.meshgrid(np.arange(u0, u1, step), np.arange(v0, v1, step)))
    u, v = u + rng.uniform(0, step, u.size), v + rng.uniform(0, step, v.size)
    return np.c_[u, v, height(u, v) + rng.normal(0, noise, u.size)], np.tile([0.0, 0.0, 1.0], (u.size, 1))


def plate(rng, tilt=0.0):
    """60 × 30 sagging 0.4 along u, a pad 20 × 10 0.1 proud off its middle in v, tilted about v."""
    return cloud(rng, -30, 30, -15, 15, 0.1,
                 lambda u, v: 0.4 * (u / 30) ** 2 + np.where((abs(u) < 10) & (v > -2) & (v < 8), 0.1, 0.0)
                 + u * np.tan(np.radians(tilt)))


def test_two_faces_a_step_apart_are_two_levels_and_the_step_makes_no_cell_steep(tmp_path):
    rng = np.random.default_rng(1)
    P, N = cloud(rng, -10, 10, -10, 10, 0.05, lambda u, v: np.where(u > 0, 0.05, 0.0))
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2)
    hi, lo = res["levels"]
    assert hi["height"] - lo["height"] == pytest.approx(0.05, abs=0.003)
    assert 0.5 * NOISE < res["cell_noise"] < 0.9 * NOISE and res["level_step"] == 0.02
    # 400 cells line the step; the few steep ones are the noise's
    assert res["steep"]["cells"] < 100

    P, N = cloud(rng, -10, 10, -10, 10, 0.05, lambda u, v: np.where(u > 0, 0.05, 0.0), noise=0.02)
    res = pcv.face_map(str(tmp_path / "b.png"), P, N, axis=2)
    assert 0.5 * 0.02 < res["cell_noise"] < 0.9 * 0.02
    assert res["level_step"] == pytest.approx(3 * res["cell_noise"])
    assert len(res["levels"]) == 1


def test_a_level_step_given_as_tol_holds_two_faces_finer_than_it_as_one_level(tmp_path):
    P, N = cloud(np.random.default_rng(1), -10, 10, -10, 10, 0.05, lambda u, v: np.where(u > 0, 0.05, 0.0))
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2, tol=0.2)
    assert res["level_step"] == 0.2 and len(res["levels"]) == 1


def test_a_pad_between_two_faces_is_a_level_and_under_min_area_joins_the_nearer_face(tmp_path):
    # a field at 0, a pad 1 × 1 at 0.1 on it and a block at 1.0, no heights between them: the pad has
    # a fiftieth of the block's cells, and is 0.1 from the field and 0.9 from the block
    P, N = cloud(np.random.default_rng(7), -10, 10, -5, 5, 0.05,
                 lambda u, v: np.where(u > 5, 1.0, np.where((abs(u + 5) < 0.5) & (abs(v) < 0.5), 0.1, 0.0)))
    block, pad, field = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2, min_area=0.5)["levels"]
    assert pad["area"] == pytest.approx(1.0, abs=0.15) and pad["height"] == pytest.approx(0.1, abs=0.01)
    block, field = pcv.face_map(str(tmp_path / "b.png"), P, N, axis=2)["levels"]
    assert block["range"][0] > 0.9 and field["range"][1] > 0.08


def test_a_pad_halfway_up_a_shallow_step_is_one_level_and_one_region(tmp_path):
    # a field at 0, a pad 1.5 × 1.5 at 0.07 and a block at 0.14: the density dips on both sides of the
    # pad, a little differently, and neither cut runs into it. The pad's edges run through the middle
    # of cells, and a cell keeps its highest point: the pad reads 16 × 16 cells of 0.1
    P, N = cloud(np.random.default_rng(7), -10, 10, -5, 5, 0.05,
                 lambda u, v: np.where(u > 5, 0.14, np.where((abs(u + 5) < 0.75) & (abs(v) < 0.75), 0.07, 0.0)))
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2)
    block, pad, field = res["levels"]
    assert pad["area"] == pytest.approx(2.56, abs=0.1)
    (region,) = [s for s in res["regions"] if s["level"] == 1]
    assert region["size"] == pytest.approx((1.6, 1.6), abs=0.1 + 1e-9)


def test_a_ramp_sampled_sparser_than_the_cells_is_steep_and_bands_cut_all_of_it_into_levels(tmp_path):
    # a 30-degree ramp, a point per 0.12 square at pix 0.1: many cells get no point of their own and
    # take the slope of the seen cell their height came from (0.81 of the map steep here, 0.50 with
    # them read flat); a seen cell with empty cells on both sides along u reads flat
    P, N = cloud(np.random.default_rng(8), 0, 9, -5, 5, 0.12, lambda u, v: 0.5 + u * np.tan(np.radians(30.0)))
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2, bands=[(0, 3), (3, 6)])
    assert res["steep"]["share"] > 0.7
    # the bands take every cell, the steep ones too
    assert len(res["levels"]) == 2 and sum(L["share"] for L in res["levels"]) == pytest.approx(1.0)
    assert res["form"] is None


def test_a_warp_bent_less_than_the_level_step_stays_on(tmp_path):
    # a saddle 0.01 high to low over 20 × 20: 40 000 cells see it past any doubt (F-test), but it is
    # half the level step
    P, N = cloud(np.random.default_rng(0), -10, 10, -10, 10, 0.05, lambda u, v: 0.01 * u * v / 200)
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2)
    assert res["form"]["mode"] is None
    assert res["text"][1].endswith("left on: bent less than the level step; 1 levels before")


def test_a_tilted_plate_is_one_level_and_its_plane_gives_the_tilt(tmp_path):
    P, N = cloud(np.random.default_rng(2), -10, 10, -10, 10, 0.05, lambda u, v: u * np.tan(np.radians(3.0)))
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2)
    (level,) = res["levels"]
    assert level["plane"]["slope_deg"] == pytest.approx(3.0, abs=0.05)
    assert level["plane"]["slope_dir"] == pytest.approx((1.0, 0.0), abs=1e-3)
    assert res["form"]["mode"] is None
    assert res["text"][1].endswith("left on: no better than a plane (F-test), bent less than the level step; "
                                   "1 levels before")


def test_a_domed_button_is_one_region_as_wide_as_the_button(tmp_path):
    # the dome is 8.9 degrees at its rim, 0.5 above the field, and falls to it over a 20-degree bevel;
    # the noise leaves about 200 of the bevel's 4600 cells flat, at heights all down it
    R, a, k = 30.0, 9.3 / 2, np.tan(np.radians(20.0))

    def height(u, v):
        r = np.hypot(u, v)
        return np.where(r < a, 0.5 + np.sqrt(R * R - np.minimum(r, a) ** 2) - np.sqrt(R * R - a * a),
                        np.maximum(0.5 - (r - a) * k, 0.0))
    P, N = cloud(np.random.default_rng(6), -15, 15, -15, 15, 0.05, height)
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2)
    assert len(res["levels"]) == 2
    (button,) = [s for s in res["regions"] if s["level"] == 0]
    assert button["size"] == pytest.approx((9.3, 9.3), abs=0.2)


def test_the_sag_taken_off_a_plate_shows_the_pad_on_it_as_a_level(tmp_path):
    P, N = plate(np.random.default_rng(4))
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2, pix=0.2)
    assert res["form"]["mode"] == "quadric" and res["form"]["levels_before"] == 1
    # the sag alone, the pad's cells dropped from the fit: 0.4·(u / 30)²
    assert res["form"]["coef"][3:] == pytest.approx([0.4 / 900, 0.0, 0.0], abs=0.01 * 0.4 / 900)
    # the pad's level and region read the pad's own height, not the height with the sag taken off
    # (0.23): its points' median, plus the 0.005 or so a cell gains by keeping its highest point;
    # the plate's level spreads by the noise about the sag, not by the sag's 0.4
    pad = (abs(P[:, 0]) < 10) & (P[:, 1] > -2) & (P[:, 1] < 8)
    own = np.median(P[pad, 2])
    assert res["levels"][0]["height"] == pytest.approx(own, abs=0.01)
    assert res["regions"][0]["height"] == pytest.approx(own, abs=0.01)
    assert res["levels"][1]["sigma"] < 0.01
    # the map with the sag taken off keeps the plate's median height: the plate's band holds its points'
    lo, hi = res["levels"][1]["band"]
    assert lo < np.median(P[~pad, 2]) < hi

    res = pcv.face_map(str(tmp_path / "b.png"), P, N, axis=2, pix=0.2, form=None)
    assert len(res["levels"]) == 1 and res["form"] is None
    res = pcv.face_map(str(tmp_path / "c.png"), P, N, axis=2, pix=0.2, form="plane")
    assert len(res["form"]["coef"]) == 3 and res["form"]["bend"] is None


def test_a_form_steeper_than_5_degrees_stays_on(tmp_path):
    P, N = plate(np.random.default_rng(5), tilt=6.0)
    res = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2, pix=0.2)
    assert res["form"]["mode"] is None and "steeper than 5 deg" in res["text"][1]
    assert len(res["levels"]) == 1


def test_a_view_along_a_turned_face_sees_what_the_axis_view_of_it_sees(tmp_path):
    P, N = plate(np.random.default_rng(4))
    along = pcv.face_map(str(tmp_path / "a.png"), P, N, axis=2, pix=0.2)
    c, s = np.cos(np.radians(30.0)), np.sin(np.radians(30.0))
    turn, origin = np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]), np.array([5.0, -3.0, 7.0])
    res = pcv.face_map(str(tmp_path / "b.png"), P @ turn.T + origin, N @ turn.T, view=(origin, turn[:, 2], turn[:, 0]),
                       pix=0.2)
    assert [L["height"] for L in res["levels"]] == pytest.approx([L["height"] for L in along["levels"]], abs=1e-3)
    for got, want in zip(res["levels"], along["levels"]):
        # a level's plane is in the part's own coordinates: the axis view's plane, turned with the cloud
        assert got["plane"]["normal"] == pytest.approx(turn[:, 2], abs=1e-2)
        assert got["plane"]["point"] == pytest.approx(turn @ want["plane"]["point"] + origin, abs=1e-3)
    assert len(res["regions"]) == len(along["regions"]) == 2
    for got, want in zip(res["regions"], along["regions"]):
        assert got["size"] == pytest.approx(want["size"], abs=0.2 + 1e-9)
        assert got["centre"] == pytest.approx(want["centre"], abs=0.2 + 1e-9)
    assert np.allclose([res["frame"][k] for k in ("origin", "u", "v", "normal")],
                       [origin, turn[:, 0], turn[:, 1], turn[:, 2]])
