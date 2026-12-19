"""`skills/hammerola-scan/scripts/pcfit.py`: a plane, circle, sphere, cylinder and cone fitted to scan points, and circles
in slices along an axis.

Pinned here, on synthetic points of known shape with 0.01 mm of noise:

  * a full sphere gives its radius and centre to 0.002; a cap of 60 degrees its radius to 0.02, and
    with the diameter given its centre to 0.01, the free fit kept beside it;
  * a 30-degree arc gives its radius to 0.05 and says the arc is short; a circle fitted to x, y has
    the same residuals, and a picture, when given the points with their z;
  * a 120-degree strip of a cylinder with normals 2 degrees off gives its axis to 0.2 degrees, its
    radius to 0.01 and its arc to 2 degrees; of a cone (10 degrees, and a 45-degree chamfer), the
    half-angle to 0.2 degrees;
  * a tilted plane gives its normal to 0.02 degrees and its offset to 0.002;
  * a flat patch is no cylinder and no sphere, and a diameter far from the fitted one is refused;
  * 5 % of the points 1 mm off are dropped and leave sigma at the noise; a cylinder strip standing
    on a face that makes 40 % of the points gives its radius to 0.01 from the random start;
  * a band 1 degree wide of a sphere gives a radius standard error over 10 times a cap's; the
    standard errors of a cylinder's radius and a cone's half-angle are within 1.5 times their spread
    over 20 draws of the noise, and so are those of a cylinder's centre and a cone's radius on bands
    crowded at their foot;
  * with the diameter given, the free fit of a cylinder is reported like the fixed one: its centre
    on its axis at the middle of its points along it;
  * the same input gives the same answer to the bit, with the random start too;
  * select keeps the points in a box, with normals near a direction, in a ring about an axis and
    facing away from it or at it;
  * slices along a boss tilted 13 degrees off the guess find its axis to 0.1 degree and drop the
    slices that reach the dome it stands on; of a whole clean cylinder no slice is dropped, but one
    missing a 20-degree wedge is (a 2-degree one is kept); every point is counted once, as used,
    between slices, in a dropped slice or left out by a kept slice's circle.

The script needs numpy, scipy and, for the one picture drawn (into a temporary directory), Pillow
(requirements.txt); it is loaded from `skills/hammerola-scan/scripts/` by path together with `pcv`, which it imports.
"""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcfit", ROOT / "skills" / "hammerola-scan" / "scripts" / "pcfit.py")
pcfit = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive. pcfit puts
# skills/hammerola-scan/scripts/ in front of sys.path and imports pcv by its bare name; both are taken back (pcfit
# keeps its own reference), so a later test in this process finds neither.
_bytecode, _path, _had_pcv = sys.dont_write_bytecode, list(sys.path), "pcv" in sys.modules
sys.dont_write_bytecode = True
_SPEC.loader.exec_module(pcfit)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path
if not _had_pcv:
    sys.modules.pop("pcv", None)

CENTRE = np.array([1.0, -2.0, 3.0])
AXIS = np.array([0.2, -0.3, 1.0]) / np.linalg.norm([0.2, -0.3, 1.0])


def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def frame(a):
    u = unit(np.cross(np.eye(3)[np.argmin(np.abs(a))], a))
    return u, np.cross(a, u)


def angle(a, b):
    return np.degrees(np.arccos(min(1.0, abs(float(np.dot(a, b))))))


def sphere_points(rng, r, n, cap_deg=180.0, from_deg=0.0):
    """Points on a sphere about CENTRE, from_deg to cap_deg from +Z, 0.01 of radial noise; and their directions."""
    z = rng.uniform(np.cos(np.radians(cap_deg)), np.cos(np.radians(from_deg)), n)
    phi = rng.uniform(0, 2 * np.pi, n)
    D = np.c_[np.sqrt(1 - z * z) * np.cos(phi), np.sqrt(1 - z * z) * np.sin(phi), z]
    return CENTRE + (r + rng.normal(0, 0.01, n))[:, None] * D, D


def surface_points(rng, axis, foot, r, half_deg, arc_deg, length, n):
    """A strip `arc_deg` wide of a cone (a cylinder at half_deg 0) whose radius is r at `foot` and grows along
    `axis`, `length` long from there; 0.01 of noise along the normal, normals 2 degrees off."""
    u, v = frame(axis)
    psi = np.radians(half_deg)
    phi = rng.uniform(-np.radians(arc_deg) / 2, np.radians(arc_deg) / 2, n)
    t = rng.uniform(0, length, n)
    out = np.outer(np.cos(phi), u) + np.outer(np.sin(phi), v)
    nrm = np.cos(psi) * out - np.sin(psi) * axis
    P = foot + np.outer(t, axis) + (r + t * np.tan(psi))[:, None] * out + rng.normal(0, 0.01, n)[:, None] * nrm
    return P, unit(nrm + rng.normal(0, np.radians(2) / np.sqrt(2), nrm.shape))


def test_a_full_sphere_gives_its_radius_and_centre():
    P, _ = sphere_points(np.random.default_rng(1), 12.7, 20000)
    res = pcfit.sphere(P)
    assert abs(res["r"] - 12.7) < 0.002
    assert np.linalg.norm(np.array(res["centre"]) - CENTRE) < 0.002


def test_a_tilted_plane_gives_its_normal_and_offset():
    rng = np.random.default_rng(15)
    n = unit(np.array([0.3, -0.2, 1.0]))
    u, v = frame(n)
    P = CENTRE + rng.uniform(-5, 5, (5000, 2)) @ np.stack([u, v]) + rng.normal(0, 0.01, 5000)[:, None] * n
    res = pcfit.plane(P)
    assert angle(res["normal"], n) < 0.02
    assert abs((np.array(res["centre"]) - CENTRE) @ n) < 0.002
    assert abs(res["sigma"] - 0.01) < 0.001


def test_a_thin_band_of_a_sphere_says_its_radius_is_uncertain():
    band = pcfit.sphere(sphere_points(np.random.default_rng(16), 8.0, 5000, cap_deg=51.0, from_deg=50.0)[0])
    cap = pcfit.sphere(sphere_points(np.random.default_rng(16), 8.0, 5000, cap_deg=51.0)[0])
    assert band["r_sd"] > 10 * cap["r_sd"]


def test_a_cap_gives_its_radius_and_with_the_diameter_its_centre():
    P, _ = sphere_points(np.random.default_rng(2), 10.0, 10000, cap_deg=30.0)
    assert abs(pcfit.sphere(P)["r"] - 10.0) < 0.02
    res = pcfit.sphere(P, d=20.0)
    assert res["r"] == 10.0
    assert np.linalg.norm(np.array(res["centre"]) - CENTRE) < 0.01
    assert abs(res["unfixed"]["r"] - 10.0) < 0.02


def test_a_short_arc_gives_its_radius_and_says_it_is_short():
    rng = np.random.default_rng(3)
    phi = rng.uniform(0, np.radians(30), 5000)
    X = np.c_[np.cos(phi), np.sin(phi)] * (10.0 + rng.normal(0, 0.01, 5000))[:, None] + [3.0, 4.0]
    res = pcfit.circle(X)
    assert abs(res["r"] - 10.0) < 0.05
    assert any("short arc" in w for w in res["warnings"])


def test_a_circle_fitted_to_x_y_reads_the_first_two_columns(tmp_path):
    rng = np.random.default_rng(18)
    phi = rng.uniform(0, np.radians(200), 2000)
    X = np.c_[np.cos(phi), np.sin(phi)] * (4.0 + rng.normal(0, 0.01, 2000))[:, None] + [3.0, -1.0]
    P = np.c_[X, rng.uniform(0, 5, 2000)]
    res = pcfit.circle(X)
    e = pcfit._residuals(res, X)
    assert np.allclose(e, np.linalg.norm(X - res["centre"], axis=1) - res["r"])
    assert np.array_equal(pcfit._residuals(res, P), e)
    pcfit.picture(str(tmp_path / "circle.png"), P, res)
    assert (tmp_path / "circle.png").stat().st_size > 0


def test_a_cylinder_strip_gives_its_axis_radius_and_arc():
    P, N = surface_points(np.random.default_rng(4), AXIS, CENTRE, 5.0, 0.0, 120.0, 10.0, 20000)
    res = pcfit.cylinder(P, N)
    assert angle(res["axis"], AXIS) < 0.2
    assert abs(res["r"] - 5.0) < 0.01
    assert abs(res["arc_deg"] - 120.0) < 2.0


@pytest.mark.parametrize("half_deg,length", [(10.0, 10.0), (45.0, 1.0)])
def test_a_cone_strip_gives_its_half_angle(half_deg, length):
    P, N = surface_points(np.random.default_rng(5), AXIS, CENTRE, 5.0, half_deg, 120.0, length, 20000)
    res = pcfit.cone(P, N)
    assert abs(res["half_angle_deg"] - half_deg) < 0.2
    assert np.dot(res["axis"], AXIS) > 0      # towards the larger radius


def test_a_flat_patch_is_no_cylinder():
    rng = np.random.default_rng(6)
    P = np.c_[rng.uniform(-5, 5, (5000, 2)), rng.normal(0, 0.01, 5000)]
    N = unit(np.array([0.0, 0.0, 1.0]) + rng.normal(0, np.radians(2) / np.sqrt(2), (5000, 3)))
    with pytest.raises(pcfit.FitError, match="no curvature"):
        pcfit.cylinder(P, N)


def test_a_flat_patch_is_no_sphere():
    rng = np.random.default_rng(12)
    P = np.c_[rng.uniform(-5, 5, (5000, 2)), rng.normal(0, 0.01, 5000)]
    with pytest.raises(pcfit.FitError, match="no curvature: a plane fits"):
        pcfit.sphere(P)


def test_gross_outliers_are_dropped():
    rng = np.random.default_rng(7)
    P, D = sphere_points(rng, 10.0, 20000)
    off = rng.random(20000) < 0.05
    P[off] += D[off]
    res = pcfit.sphere(P)
    assert abs(res["n_used"] / res["n_in"] - 0.95) < 0.01
    assert abs(res["sigma"] - 0.01) < 0.001
    assert res["dropped"]["outliers"] == res["n_in"] - res["n_used"]


def test_a_cylinder_on_a_face_is_fitted_from_the_random_start():
    # half a boss r 5 standing on its face (an annulus to r 9 at z 0): 2000 of the 5000 points
    rng = np.random.default_rng(13)
    phi, z = rng.uniform(-np.pi / 2, np.pi / 2, 3000), rng.uniform(0, 10, 3000)
    out = np.c_[np.cos(phi), np.sin(phi), np.zeros(3000)]
    Pc = 5.0 * out + np.c_[np.zeros((3000, 2)), z] + rng.normal(0, 0.01, 3000)[:, None] * out
    Nc = unit(out + rng.normal(0, np.radians(2) / np.sqrt(2), out.shape))
    rho, phi = np.sqrt(rng.uniform(25.0, 81.0, 2000)), rng.uniform(-np.pi / 2, np.pi / 2, 2000)
    Pf = np.c_[rho * np.cos(phi), rho * np.sin(phi), rng.normal(0, 0.01, 2000)]
    Nf = unit(np.c_[np.zeros((2000, 2)), np.ones(2000)] + rng.normal(0, np.radians(2) / np.sqrt(2), (2000, 3)))
    res = pcfit.cylinder(np.r_[Pc, Pf], np.r_[Nc, Nf], start="lmeds")
    assert abs(res["r"] - 5.0) < 0.01


def test_a_cylinder_with_its_diameter_reports_the_free_fit_like_the_fixed_one():
    # a band crowded at its foot, so the middle of its extent along the axis is far from its centroid
    rng = np.random.default_rng(17)
    P1, N1 = surface_points(rng, AXIS, CENTRE, 2.0, 0.0, 300.0, 4.0, 2000)
    P2, N2 = surface_points(rng, AXIS, CENTRE, 2.0, 0.0, 300.0, 1.0, 2000)
    P, N = np.r_[P1, P2], np.r_[N1, N2]
    free = pcfit.cylinder(P, N, return_used=True)
    res = pcfit.cylinder(P, N, d=4.0)
    c, a = np.array(res["unfixed"]["centre"]), np.array(free["axis"])
    w = c - free["centre"]
    t = P[free["used"]] @ a
    assert np.linalg.norm(w - (w @ a) * a) < 1e-6
    assert abs(c @ a - (t.min() + t.max()) / 2) < 1e-6
    assert np.dot(res["unfixed"]["axis"], a) > 0.999999
    assert res["shift"] < 0.005


def test_standard_errors_match_the_spread_over_noise_draws():
    cyl = [pcfit.cylinder(*surface_points(np.random.default_rng(100 + i), AXIS, CENTRE, 5.0, 0.0, 120.0, 10.0, 1000))
           for i in range(20)]
    con = [pcfit.cone(*surface_points(np.random.default_rng(200 + i), AXIS, CENTRE, 5.0, 10.0, 120.0, 10.0, 1000))
           for i in range(20)]
    for fits, value, sd in ((cyl, "r", "r_sd"), (con, "half_angle_deg", "half_angle_sd_deg")):
        ratio = np.mean([f[sd] for f in fits]) / np.std([f[value] for f in fits], ddof=1)
        assert 1 / 1.5 < ratio < 1.5, (sd, ratio)
    # bands crowded at their foot: the centre and `at`, at the middle of the extent, sit some 4 mm up
    # the axis from where the fit holds its axis point, so their errors carry the axis's tilt and the
    # cone's angle (without that the ratios fall to about 0.25)
    off, sd, err, r_sd = [], [], [], []
    for i in range(20):
        rng = np.random.default_rng(300 + i)
        parts = [surface_points(rng, AXIS, CENTRE, 5.0, 0.0, 360.0, ln, n) for ln, n in ((10.0, 100), (0.5, 1900))]
        f = pcfit.cylinder(*(np.concatenate(z) for z in zip(*parts)))
        w = np.array(f["centre"]) - CENTRE
        off.append(w - (w @ AXIS) * AXIS)
        sd.append(f["centre_sd"])
        parts = [surface_points(rng, AXIS, CENTRE, 5.0, 10.0, 120.0, ln, n) for ln, n in ((10.0, 100), (0.5, 1900))]
        f = pcfit.cone(*(np.concatenate(z) for z in zip(*parts)))
        err.append(f["r_at"] - (5.0 + (f["at"] - CENTRE @ np.array(f["axis"])) * np.tan(np.radians(10.0))))
        r_sd.append(f["r_sd"])
    ratio = np.linalg.norm(np.mean(sd, axis=0)) / np.linalg.norm(np.std(off, axis=0, ddof=1))
    assert 1 / 1.5 < ratio < 1.5, ("cylinder centre_sd", ratio)
    ratio = np.mean(r_sd) / np.sqrt(np.mean(np.square(err)))
    assert 1 / 1.5 < ratio < 1.5, ("cone r_sd", ratio)


def test_a_diameter_far_from_the_fit_is_refused():
    P, N = surface_points(np.random.default_rng(8), AXIS, CENTRE, 5.0, 0.0, 120.0, 10.0, 5000)
    with pytest.raises(pcfit.FitError, match="another element"):
        pcfit.cylinder(P, N, d=14.0)


@pytest.mark.parametrize("fit", ["plane", "sphere", "cylinder", "cone"])
@pytest.mark.parametrize("start", [None, "lmeds"])
def test_the_same_input_gives_the_same_answer(fit, start):
    rng = np.random.default_rng(9)
    if fit == "plane":
        args = (np.c_[rng.uniform(-5, 5, (5000, 2)), rng.normal(0, 0.01, 5000)],)
    elif fit == "sphere":
        args = (sphere_points(rng, 10.0, 5000, cap_deg=40.0)[0],)
    else:
        args = surface_points(rng, AXIS, CENTRE, 5.0, 10.0 if fit == "cone" else 0.0, 120.0, 10.0, 5000)
    f = getattr(pcfit, fit)
    assert json.dumps(f(*args, start=start)) == json.dumps(f(*args, start=start))


def test_select_keeps_the_points_each_condition_names():
    # a tube: the outer wall r 5 facing out, the inner r 3 facing in
    rng = np.random.default_rng(14)
    Z, O = np.array([0.0, 0.0, 1.0]), np.zeros(3)
    Po, No = surface_points(rng, Z, O, 5.0, 0.0, 360.0, 10.0, 3000)
    Pi, Ni = surface_points(rng, Z, O, 3.0, 0.0, 360.0, 10.0, 2000)
    P, N = np.r_[Po, Pi], np.r_[No, -Ni]
    outer, inner = np.arange(3000), np.arange(3000, 5000)
    ax = (O, Z)
    assert np.array_equal(pcfit.select(P, N, axis=ax, radial="out"), outer)
    assert np.array_equal(pcfit.select(P, N, axis=ax, radial="in"), inner)
    assert np.array_equal(pcfit.select(P, axis=ax, r=(4.0, 6.0)), outer)
    assert np.array_equal(pcfit.select(P, box=(-9, 9, -9, 9, 2, 4)), np.nonzero((P[:, 2] >= 2) & (P[:, 2] <= 4))[0])
    near = np.degrees(np.arccos(np.clip(N[:, 0], -1, 1))) <= 30.0
    assert np.array_equal(pcfit.select(P, N, normal=(1, 0, 0), within_deg=30.0), np.nonzero(near)[0])


def wedge_cylinder(wedge_deg):
    """A whole clean cylinder r 5 along Z, 10 long, whose slice at z 5 misses a wedge of wedge_deg."""
    rng = np.random.default_rng(2)
    phi, z = rng.uniform(0, 2 * np.pi, 60000), rng.uniform(0, 10, 60000)
    P = (5.0 + rng.normal(0, 0.01, 60000))[:, None] * np.c_[np.cos(phi), np.sin(phi), np.zeros(60000)]
    P[:, 2] = z
    return P[~((np.abs(z - 5.0) < 0.75) & (np.degrees(phi) < wedge_deg))]


@pytest.mark.parametrize("wedge_deg,kept", [(2.0, True), (20.0, False)])
def test_rings_drop_a_slice_by_its_gap_only_when_it_misses_5_degrees(wedge_deg, kept):
    # no slice is dropped for the scatter of its radius, noise or gaps
    res = pcfit.rings(wedge_cylinder(wedge_deg), axis=(np.zeros(3), (0.0, 0.0, 1.0)))
    s = next(s for s in res["slices"] if abs(s["at"] - 5.0) < 0.1)
    assert s["kept"] is kept
    assert kept or "sees less of the circle" in s["why"]
    assert all(o["kept"] for o in res["slices"] if o is not s)


def test_rings_account_for_every_point():
    res = pcfit.rings(wedge_cylinder(20.0), axis=(np.zeros(3), (0.0, 0.0, 1.0)))
    sl, kept = res["slices"], [s for s in res["slices"] if s["kept"]]
    assert res["n_used"] + sum(res["dropped"].values()) == res["n_in"]
    assert all(s["n_used"] <= s["n_in"] for s in sl)
    # the slices do not overlap, so the totals are their sums
    assert res["n_used"] == sum(s["n_used"] for s in kept)
    assert res["dropped"]["dropped_slices"] == sum(s["n_in"] for s in sl if not s["kept"]) > 0
    assert res["dropped"]["dropped_in_slices"] == sum(s["n_in"] - s["n_used"] for s in kept)


def test_rings_find_a_tilted_boss_and_drop_the_slices_through_its_dome():
    rng = np.random.default_rng(10)
    tilt = np.radians(13.0)
    boss = np.array([np.sin(tilt), 0.0, np.cos(tilt)])
    foot = np.array([0.5, -0.3, 0.0])
    Pb, _ = surface_points(rng, boss, foot, 3.0, 0.0, 360.0, 12.0, 20000)
    # a dome of radius 20 about the boss's axis, its top at the boss's foot, seen 3 to 8 mm out
    S, _ = sphere_points(rng, 20.0, 60000, cap_deg=25.0)
    u, v = frame(boss)
    Pd = foot - 20.0 * boss + (S - CENTRE) @ np.stack([u, v, boss])
    W = Pd - foot
    ring = np.linalg.norm(W - np.outer(W @ boss, boss), axis=1)
    Pd = Pd[(ring > 3.0) & (ring < 8.0)]
    P = np.r_[Pb, Pd]
    res = pcfit.rings(P, axis=(foot, (0.0, 0.0, 1.0)))
    assert angle(res["axis"], boss) < 0.1
    cut = np.array(res["slice_axis"])
    on_dome = [s for s in res["slices"] if (np.abs((Pd - s["point"]) @ cut) <= res["band"]).any()]
    assert on_dome and not any(s["kept"] for s in on_dome)
    assert all(abs(s["r"] - 3.0) < 0.01 for s in res["slices"] if s["kept"])
