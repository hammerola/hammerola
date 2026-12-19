"""`skill/scripts/pcfit.py`: a plane, circle, sphere, cylinder and cone fitted to scan points, and circles
in slices along an axis.

Pinned here, on synthetic points of known shape with 0.01 mm of noise:

  * a full sphere gives its radius and centre to 0.002; a cap of 60 degrees its radius to 0.02, and
    with the diameter given its centre to 0.01, the free fit kept beside it;
  * a 30-degree arc gives its radius to 0.05 and says the arc is short;
  * a 120-degree strip of a cylinder with normals 2 degrees off gives its axis to 0.2 degrees, its
    radius to 0.01 and its arc to 2 degrees; of a cone (10 degrees, and a 45-degree chamfer), the
    half-angle to 0.2 degrees;
  * a flat patch is no cylinder, and a diameter far from the fitted one is refused;
  * 5 % of the points 1 mm off are dropped and leave sigma at the noise;
  * the same input gives the same answer to the bit, with the random start too;
  * slices along a boss tilted 13 degrees off the guess find its axis to 0.1 degree and drop the
    slices that reach the dome it stands on.

The script needs numpy and scipy (requirements.txt) and is loaded from `skill/scripts/` by path
together with `pcv`, which it imports; nothing here draws a picture.
"""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcfit", ROOT / "skill" / "scripts" / "pcfit.py")
pcfit = importlib.util.module_from_spec(_SPEC)
# no skill/scripts/__pycache__: the hub packs every file under skill/ into the archive. pcfit puts
# skill/scripts/ in front of sys.path to import pcv; that entry is taken back, so no later test
# imports one of the scripts by its bare name.
_bytecode, _path = sys.dont_write_bytecode, list(sys.path)
sys.dont_write_bytecode = True
_SPEC.loader.exec_module(pcfit)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path

CENTRE = np.array([1.0, -2.0, 3.0])
AXIS = np.array([0.2, -0.3, 1.0]) / np.linalg.norm([0.2, -0.3, 1.0])


def unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def frame(a):
    u = unit(np.cross(np.eye(3)[np.argmin(np.abs(a))], a))
    return u, np.cross(a, u)


def angle(a, b):
    return np.degrees(np.arccos(min(1.0, abs(float(np.dot(a, b))))))


def sphere_points(rng, r, n, cap_deg=180.0):
    """Points on a sphere about CENTRE, within cap_deg of +Z, 0.01 of radial noise; and their directions."""
    z = rng.uniform(np.cos(np.radians(cap_deg)), 1.0, n)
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


def test_gross_outliers_are_dropped():
    rng = np.random.default_rng(7)
    P, D = sphere_points(rng, 10.0, 20000)
    off = rng.random(20000) < 0.05
    P[off] += D[off]
    res = pcfit.sphere(P)
    assert abs(res["n_used"] / res["n_in"] - 0.95) < 0.01
    assert abs(res["sigma"] - 0.01) < 0.001
    assert res["dropped"]["outliers"] == res["n_in"] - res["n_used"]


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
