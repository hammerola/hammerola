"""`skills/hammerola-scan/scripts/pcsec.py`: sections of a scan cloud or mesh as chains, their lines and arcs, and
stacks of sections with the trends of their contours.

Pinned here, on synthetic shapes of known size with 0.01 mm of noise:

  * a rounded rectangle 40 x 20 with corners r 3, as a chain, a cloud's layer and a mesh's section, is 4 lines (each
    side within 0.02 of where it is) and 4 fillets (r within 0.05; within 0.035 where the breakpoints have to move),
    and the chain's pieces do not depend on the point its loop starts at;
  * a stadium 2.31 x 3.42 is 2 lines and 2 half circles of r 1.155 (within 0.02) bowing outward, each line meeting
    each arc tangent at one point, and its fillets, between parallel lines, round no corner;
  * a 40 mm segment bowed 0.05 is one line; a 1 mm step down, across and down is 3 lines and 2 corners; a stub goes
    to the neighbour it adds least to; two tangent arcs R 2.8 and 2.2 stay two arcs; a burr within tol does not
    move a line; detail, the F-test and tol= decide between a line and an arc as documented;
  * a closed cylinder's section from its mesh and from its cloud lie within 0.01 of each other, both closed, both a
    boss; a mesh cut exactly through a ring of its vertices is one closed chain of that ring's points; a tube's layer
    with gaps of 3.2-3.5 spacings is one loop; a mesh cut drops and counts the chains under 1 mm and the points off
    its box; a figure-eight layer is no closed contour;
  * a stack of sections of a cone boss (half-angle 2 degrees, axis tilted 1 degree, a fillet at its foot) gives the
    half-angle and the tilt to 0.05 degrees, drops the level in the fillet from every trend and places the axis; a
    level off a trend by less than the chain noise stays; a knurled tube 0.0062 r out of round is round; a side a
    lug breaks in two gives its slope as one line; lines kinked 2.5 degrees keep their corner unless they turn
    back the way they came;
  * plane= with u= and xyz= give the cut in the plane's own coordinates; primitives(plane=), primitives="brief" and
    closed_only do what they say; the same input gives the same answer to the bit; a wrong input is a FitError; the
    rounded rectangle's contours in a stack are not round; the pictures are drawn.

The script needs numpy, scipy and, for its pictures (into a temporary directory), Pillow (requirements.txt); it is
loaded from `skills/hammerola-scan/scripts/` by path together with `pcv` and `pcfit`, which it imports.
"""

import importlib.util
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("skill_pcsec", ROOT / "skills" / "hammerola-scan" / "scripts" / "pcsec.py")
pcsec = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive. pcsec puts
# skills/hammerola-scan/scripts/ in front of sys.path and imports pcv and pcfit by their bare names; all are taken
# back (pcsec keeps its own references), so a later test in this process finds none of them.
_bytecode, _path, _had = sys.dont_write_bytecode, list(sys.path), {m for m in ("pcv", "pcfit") if m in sys.modules}
sys.dont_write_bytecode = True
_SPEC.loader.exec_module(pcsec)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path
for _m in {"pcv", "pcfit"} - _had:
    sys.modules.pop(_m, None)

Q = np.pi / 2


def outline(pieces, step):
    """Points every `step` along lines (start, end) and arcs (centre, r, from, to; radians) in order, counterclockwise,
    and their outward normals."""
    lens = [np.hypot(*np.subtract(p[1], p[0])) if len(p) == 2 else p[1] * abs(p[3] - p[2]) for p in pieces]
    cum = np.r_[0, np.cumsum(lens)]
    s = np.arange(0, cum[-1] - step / 2, step)
    k = np.searchsorted(cum, s, side="right") - 1
    P, N = np.zeros((len(s), 2)), np.zeros((len(s), 2))
    for i, p in enumerate(pieces):
        m, f = k == i, (s[k == i] - cum[i]) / lens[i]
        if len(p) == 2:
            a, d = np.array(p[0], float), np.subtract(p[1], p[0]) / lens[i]
            P[m], N[m] = a + f[:, None] * d * lens[i], (d[1], -d[0])
        else:
            g = p[2] + f * (p[3] - p[2])
            N[m] = np.c_[np.cos(g), np.sin(g)]
            P[m] = np.asarray(p[0]) + p[1] * N[m]
    return P, N


def rounded_rect(w=40.0, h=20.0, r=3.0):
    a, b = w / 2 - r, h / 2 - r
    return [((0, -h / 2), (a, -h / 2)), ((a, -b), r, -Q, 0), ((w / 2, -b), (w / 2, b)), ((a, b), r, 0, Q),
            ((a, h / 2), (-a, h / 2)), ((-a, b), r, Q, 2 * Q), ((-w / 2, b), (-w / 2, -b)), ((-a, -b), r, 2 * Q, 3 * Q),
            ((-a, -h / 2), (0, -h / 2))]


def noisy(P, N, seed, noise=0.01):
    return P + np.random.default_rng(seed).normal(0, noise, len(P))[:, None] * N


def prism_cloud(seed, step=0.05):
    """The rounded rectangle's wall from z -1 to 1, a point near each node of a `step` grid on it."""
    rng = np.random.default_rng(seed)
    P2, N2 = outline(rounded_rect(), step)
    zs = np.arange(-1.0, 1.0, step)
    P2, N2 = np.tile(P2, (len(zs), 1)), np.tile(N2, (len(zs), 1))
    P2 = P2 + rng.uniform(-step / 2, step / 2, len(P2))[:, None] * np.c_[-N2[:, 1], N2[:, 0]]
    z = np.repeat(zs, len(P2) // len(zs)) + rng.uniform(-step / 2, step / 2, len(P2))
    return np.c_[noisy(P2, N2, seed + 1), z], np.c_[N2, np.zeros(len(N2))]


def wall_mesh(P2, zs):
    """A wall through the closed outline P2 (or a list of outlines of as many points, one per height) at the
    heights zs, two triangles a quad, facing out."""
    rings = P2 if isinstance(P2, list) else [P2] * len(zs)
    k = len(rings[0])
    V = np.concatenate([np.c_[R, np.full(k, z)] for R, z in zip(rings, zs)])
    i = np.arange(k)
    j = (i + 1) % k
    F = [np.c_[a * k + i, a * k + j, (a + 1) * k + j, a * k + i, (a + 1) * k + j, (a + 1) * k + i].reshape(-1, 3)
         for a in range(len(zs) - 1)]
    return V, np.concatenate(F)


def lines_and_fillets(pr, w=40.0, h=20.0):
    """Each line's distance off its side of the rectangle, and the fillets' radii."""
    off = [abs(abs(p["centre"][0]) - w / 2) if abs(p["direction"][1]) > 0.9 else abs(abs(p["centre"][1]) - h / 2)
           for p in pr["pieces"] if p["kind"] == "line"]
    return off, [f["r"] for f in pr["fillets"]]


def assert_rectangle(pr):
    off, fil = lines_and_fillets(pr)
    assert (pr["lines"], pr["arcs"], len(fil)) == (4, 4, 4), pr["text"]
    assert max(off) <= 0.02 and max(abs(np.array(fil) - 3.0)) <= 0.05, pr["text"]


@pytest.fixture(scope="module")
def rect_chain():
    return noisy(*outline(rounded_rect(), 0.05), 1)


def test_a_rounded_rectangle_is_four_lines_and_four_fillets_from_any_start(rect_chain):
    a = pcsec.primitives(rect_chain, closed=True)
    assert_rectangle(a)
    b = pcsec.primitives(np.roll(rect_chain, 700, 0), closed=True)

    def shape(pr):
        return sorted((p["kind"], round(p["length"] if p["kind"] == "line" else p["r"], 9)) for p in pr["pieces"])
    assert shape(a) == shape(b)


def test_a_breakpoint_moves_to_where_its_line_and_fillet_fit_best():
    # left where the shortest path put them, this outline's breakpoints leave a fillet 0.042 off its radius
    pr = pcsec.primitives(noisy(*outline(rounded_rect(), 0.05), 2023), closed=True)
    assert len(pr["fillets"]) == 4 and max(abs(f["r"] - 3.0) for f in pr["fillets"]) <= 0.035, pr["text"]


def test_a_rounded_rectangle_from_a_cloud_and_from_a_mesh():
    P, N = prism_cloud(2)
    s = pcsec.slice_cloud(P, N, axis=2, value=0.0)
    assert [c["closed"] for c in s["chains"]] == [True] and s["chains"][0]["wall"] == "boss", s["text"]
    assert_rectangle(pcsec.primitives(s["chains"][0]["uv"], closed=True))
    P2, N2 = outline(rounded_rect(), 0.25)
    m = pcsec.slice_mesh(*wall_mesh(noisy(P2, N2, 3), np.arange(-1.0, 1.01, 0.25)), axis=2, value=0.1)
    assert [c["closed"] for c in m["chains"]] == [True] and m["chains"][0]["wall"] == "boss", m["text"]
    assert_rectangle(pcsec.primitives(m["chains"][0]["uv"], closed=True))


def stadium(seed):
    r, a = 2.31 / 2, (3.42 - 2.31) / 2
    return noisy(*outline([((0, -r), (a, -r)), ((a, 0), r, -Q, Q), ((a, r), (-a, r)), ((-a, 0), r, Q, 3 * Q),
                           ((-a, -r), (0, -r))], 0.05), seed)


@pytest.mark.parametrize("seed", [4, 1, 20])
def test_a_stadium_is_two_lines_and_two_half_circles_bowing_out(seed):
    pr = pcsec.primitives(stadium(seed), closed=True)
    arcs = [p for p in pr["pieces"] if p["kind"] == "arc"]
    assert (pr["lines"], len(arcs), len(pr["fillets"])) == (2, 2, 2), pr["text"]
    for p in arcs:
        # each arc runs between the points its sides touch it at, so it turns 180 degrees less the angle between
        # the sides; the direction of a side 1.11 long, its 23 points 0.01 off, is good to 0.4 degrees
        assert abs(p["r"] - 2.31 / 2) <= 0.02 and abs(p["angle_deg"] - 180) < 3, pr["text"]
        assert np.linalg.norm(p["mid"]) > np.linalg.norm(p["centre"]) + 0.5 * p["r"]
    assert all(j["tangent"] and j["kink_deg"] < 1e-6 for j in pr["joints"]) and len(pr["joints"]) == 4, pr["text"]
    assert [f["corner"] for f in pr["fillets"]] == [None, None], pr["text"]


def bowed(length, seed, bow=0.05):
    x = np.arange(0, length + 1e-9, 0.05)
    return np.c_[x, bow * (1 - (2 * x / length - 1) ** 2) + np.random.default_rng(seed).normal(0, 0.01, len(x))]


@pytest.mark.parametrize("seed", [5, 103, 108, 1003])
def test_a_slightly_bowed_segment_is_one_line(seed):
    pr = pcsec.primitives(bowed(40.0, seed), closed=False)
    assert (pr["lines"], pr["arcs"]) == (1, 0), pr["text"]


@pytest.mark.parametrize("seed", [6, 1021, 1023, 1032])
def test_a_step_is_three_lines_and_no_arc(seed):
    X = np.concatenate([np.c_[np.zeros(100), np.linspace(5, 0, 100, endpoint=False)],
                        np.c_[np.linspace(0, 1, 20, endpoint=False), np.zeros(20)],
                        np.c_[np.ones(101), np.linspace(0, -5, 101)]])
    pr = pcsec.primitives(X + np.random.default_rng(seed).normal(0, 0.01, X.shape), closed=False)
    assert (pr["lines"], pr["arcs"]) == (3, 0), pr["text"]
    assert len(pr["corners"]) == 2 and all(abs(abs(c["turn_deg"]) - 90) < 2 for c in pr["corners"]), pr["text"]


def test_a_stub_goes_to_the_neighbour_it_adds_least_to():
    # 4 points of a straight 10 mm line just before a tangent arc r 3 fit either; joined to the shorter arc their
    # sum of squares is the smaller one, but it grows the arc's three times as much as it grows the line's
    rng = np.random.default_rng(3)
    x, t = np.arange(0, 10.0001, 0.05), np.arange(0.05, 3 * np.pi / 2, 0.05) / 3
    X = np.r_[np.c_[x, 0 * x], np.c_[10 + 3 * np.sin(t), 3 - 3 * np.cos(t)]] + rng.normal(0, 0.003, (len(x) + len(t), 2))
    noise, stride = pcsec._noise(X, False)
    sv = pcsec._Solver(X, False, max(pcsec.TOL_NOISE * noise, pcsec.TOL_MIN), 0.5, noise, stride)

    def piece(a, b, kind):
        f = sv.fit(sv.pts(a, b), kind)
        return dict(f[2], kind=kind, sse=f[0], a=a, b=b)
    out = sv.fold([piece(0, 197, "line"), piece(197, 200, "line"), piece(200, len(X) - 1, "arc")])
    assert [(p["kind"], p["a"], p["b"]) for p in out] == [("line", 0, 200), ("arc", 200, 294)]


def two_arcs(seed, R1=2.8, R2=2.2, deg=30.0, noise=0.002):
    """An arc R1 turning `deg` left, then, tangent to it, an arc R2 turning as much."""
    e = np.radians(deg)
    a1 = np.arange(0, R1 * e, 0.05) / R1
    c2 = np.array([R1 * np.sin(e), R1 - R1 * np.cos(e)]) + R2 * np.array([-np.sin(e), np.cos(e)])
    a2 = e + np.arange(0.05, R2 * e, 0.05) / R2
    X = np.r_[np.c_[R1 * np.sin(a1), R1 - R1 * np.cos(a1)], c2 + R2 * np.c_[np.sin(a2), -np.cos(a2)]]
    N = np.r_[np.c_[np.sin(a1), -np.cos(a1)], np.c_[np.sin(a2), -np.cos(a2)]]
    return noisy(X, N, seed, noise)


@pytest.mark.parametrize("seed", [1, 2])
def test_two_tangent_arcs_stay_two_where_one_would_be_within_tol(seed):
    # one arc keeps them within tol, but its residuals change sign too seldom: the runs test splits it
    pr = pcsec.primitives(two_arcs(seed), closed=False)
    assert [p["kind"] for p in pr["pieces"]] == ["arc", "arc"], pr["text"]
    assert abs(pr["pieces"][0]["r"] - 2.8) < 0.06 and abs(pr["pieces"][1]["r"] - 2.2) < 0.06, pr["text"]


@pytest.mark.parametrize("seed", [1, 2])
def test_a_burr_within_tol_does_not_move_a_line(seed):
    x = np.arange(0, 5.0001, 0.05)
    y = np.random.default_rng(seed).normal(0, 0.002, len(x))
    y[90:96] += 0.014
    pr = pcsec.primitives(np.c_[x, y], closed=False)
    assert (pr["lines"], pr["arcs"]) == (1, 0), pr["text"]
    p = pr["pieces"][0]
    ends = np.array(p["centre"])[1] + (np.array([0.0, 5.0]) - p["centre"][0]) / p["direction"][0] * p["direction"][1]
    assert np.abs(ends).max() < 0.0015, pr["text"]


def test_detail_and_the_f_test_decide_between_a_line_and_an_arc():
    # 2 mm bowed 0.02: an arc fits significantly better, but turns under 15 degrees and bows under 5 tol
    X = bowed(2.0, 200, bow=0.02)
    assert [(pr["lines"], pr["arcs"]) for pr in (pcsec.primitives(X, detail=d) for d in (0.5, 1.0))] == [(1, 0), (0, 1)]
    # at detail 1 only the F-test keeps a straight noisy millimetre a line
    x = np.arange(0, 1 + 1e-9, 0.05)
    pr = pcsec.primitives(np.c_[x, np.random.default_rng(100).normal(0, 0.01, len(x))], detail=1.0)
    assert (pr["lines"], pr["arcs"]) == (1, 0), pr["text"]
    pr = pcsec.primitives(stadium(4), closed=True, tol=0.2)
    assert pr["tol"] == 0.2 and pr["max_dev"] <= 0.2


def cylinder_mesh(k=400):
    """A closed cylinder r 5 from z -5 to 5: k facets round, a ring of vertices at z 0, a fan on each end."""
    i = np.arange(k)
    V, F = wall_mesh(5.0 * np.c_[np.cos(i * 2 * np.pi / k), np.sin(i * 2 * np.pi / k)], [-5.0, 0.0, 5.0])
    ends = [np.c_[np.full(k, 3 * k), (i + 1) % k, i], np.c_[np.full(k, 3 * k + 1), 2 * k + i, 2 * k + (i + 1) % k]]
    return np.r_[V, [[0, 0, -5.0], [0, 0, 5.0]]], np.concatenate([F] + ends)


def cylinder_cloud(seed, step=0.05, r=5.0, h=5.0, gaps=()):
    """The same cylinder's wall (or one of radius r from z -h to h), a point near each node of a `step` grid on it,
    none in a sector 1.4 steps wide from each angle (radians) in gaps."""
    rng = np.random.default_rng(seed)
    zs, k = np.arange(-h, h, step), int(2 * np.pi * r / step)
    a = (np.arange(k) + rng.uniform(-0.3, 0.3, (len(zs), k)) + rng.uniform(0, 1, (len(zs), 1))) * 2 * np.pi / k
    z = zs[:, None] + rng.uniform(-0.3, 0.3, (len(zs), k)) * step
    a, z = a.ravel(), z.ravel()
    keep = np.ones(len(a), bool)
    for g in gaps:
        keep &= (a % (2 * np.pi) <= g) | (a % (2 * np.pi) >= g + 1.4 * step / r)
    a, z = a[keep], z[keep]
    return np.c_[r * np.cos(a), r * np.sin(a), z], np.c_[np.cos(a), np.sin(a), np.zeros(len(a))]


def test_a_cylinder_cut_from_its_mesh_and_its_cloud_agree():
    (V, F), (P, N) = cylinder_mesh(), cylinder_cloud(7)
    m, c = pcsec.slice_mesh(V, F, axis=2, value=0.3), pcsec.slice_cloud(P, N, axis=2, value=0.3)
    assert [(x["closed"], x["wall"]) for x in m["chains"] + c["chains"]] == [(True, "boss")] * 2, m["text"] + c["text"]
    A, B = (np.array(x["chains"][0]["uv"]) for x in (m, c))

    def off(Q_, R):
        S0, d = R, np.roll(R, -1, 0) - R
        t = np.clip(np.einsum("qij,ij->qi", Q_[:, None] - S0[None], d) / (d ** 2).sum(1), 0, 1)
        return np.linalg.norm(Q_[:, None] - (S0[None] + t[..., None] * d[None]), axis=2).min(1).max()
    assert max(off(A, B), off(B, A)) <= 0.01
    on = pcsec.slice_mesh(V, F, axis=2, value=0.0)
    assert [(x["closed"], x["n"]) for x in on["chains"]] == [(True, 400)], on["text"]
    assert np.abs(np.linalg.norm(on["chains"][0]["uv"], axis=1) - 5.0).max() < 1e-9


def test_a_tube_layer_with_gaps_over_3_spacings_stays_one_loop():
    # as a lens tube's cloud at z 5 and 8: the largest gaps of its layer run 3.2-3.5 spacings, and link is 4
    P, N = cylinder_cloud(1, r=7.0, h=0.5, gaps=(0.3, 2.1, 4.4))
    res = pcsec.slice_cloud(P, N, axis=2, value=0.0)
    X = np.array(res["chains"][0]["uv"])
    gap = np.linalg.norm(np.diff(np.r_[X, X[:1]], axis=0), axis=1).max() / res["spacing"]
    assert [c["closed"] for c in res["chains"]] == [True] and 3.2 < gap < 3.5, (res["text"], gap)


def test_a_mesh_cut_drops_and_counts_what_is_off_its_box_or_too_short():
    V, F = cylinder_mesh()
    # a square tube 0.2 across beside it: its section is a loop of 8 crossings, 0.8 long
    Vs, Fs = wall_mesh(np.array([[7.9, -0.1], [8.1, -0.1], [8.1, 0.1], [7.9, 0.1]]), [-1.0, 1.0])
    V, F = np.r_[V, Vs], np.r_[F, Fs + len(V)]
    m = pcsec.slice_mesh(V, F, axis=2, value=0.3)
    assert [c["n"] for c in m["chains"]] == [800] and m["dropped"] == {"outside_box": 0, "short": 8}, m["text"]
    assert m["n_used"] == m["n_in"] - 8
    b = pcsec.slice_mesh(V, F, axis=2, value=0.3, box=(0, 10, -10, 10))
    assert [(c["closed"], c["n"]) for c in b["chains"]] == [(False, 400)], b["text"]
    assert b["dropped"] == {"outside_box": 400, "short": 8} and np.min(b["chains"][0]["uv"]) >= -5
    assert np.array(b["chains"][0]["uv"])[:, 0].min() > -1e-9


def cone_boss(seed, step=0.05, R0=4.0, psi=2.0, rf=0.5, H=8.5, tilt=1.0):
    """A cone boss, radius R0 at its foot and narrowing at psi degrees, on a flat base, with a fillet rf between them;
    jittered rings of points, tilted `tilt` degrees about x and moved to (0.3, -0.2)."""
    rng = np.random.default_rng(seed)
    ps, t = np.radians(psi), np.tan(np.radians(psi))
    rc = R0 - rf * t + rf / np.cos(ps)
    pts = []

    def ring(rho, z, nr, nz):
        k = max(8, int(2 * np.pi * rho / step))
        a = (np.arange(k) + rng.uniform(0, 1) + rng.uniform(-0.3, 0.3, k)) * 2 * np.pi / k
        n = np.c_[nr * np.cos(a), nr * np.sin(a), np.full(k, nz)]
        pts.append(np.c_[rho * np.cos(a), rho * np.sin(a), np.full(k, z)] + rng.normal(0, 0.01, k)[:, None] * n)
        pts.append(n)
    for z in np.arange(rf - rf * np.sin(ps), H, step):
        ring(R0 - z * t, z, np.cos(ps), np.sin(ps))
    for phi in np.arange(ps, Q, step / rf):
        ring(rc - rf * np.cos(phi), rf - rf * np.sin(phi), np.cos(phi), np.sin(phi))
    for rho in np.arange(rc, 6.0, step):
        ring(rho, 0.0, 0.0, 1.0)
    P, N = np.concatenate(pts[::2]), np.concatenate(pts[1::2])
    a = np.radians(tilt)
    R = np.array([[1, 0, 0], [0, np.cos(a), -np.sin(a)], [0, np.sin(a), np.cos(a)]])
    return P @ R.T + [0.3, -0.2, 0.0], N @ R.T


def test_a_stack_over_a_cone_boss_gives_its_taper_and_tilt_and_drops_the_fillet():
    st = pcsec.slices(*cone_boss(8), axis=2, offsets=[0.25, 1, 2, 3, 4, 5, 6, 7, 8],
                      axis_line=((0.3, -0.2, 0.0), (0, 0, 1)))
    (f,) = [f for f in st["features"] if len(f["levels"]) == 9]
    tr = f["trend"]
    assert abs(abs(tr["radius"]["half_angle_deg"]) - 2.0) <= 0.05, st["text"]
    assert abs(tr["centre"]["tilt_deg"] - 1.0) <= 0.05, st["text"]
    assert {d["what"] for d in f["dropped_levels"] if d["offset"] == 0.25} >= {"radius", "centre", "area"}, st["text"]
    # tilted 1 degree about x, the boss's axis leaves the vertical through its foot towards -y
    top = st["levels"][-1]["chains"][f["levels"][-1]["chain"]]["axis_offset"]
    assert abs(top["distance"] - 8 * np.tan(np.radians(1))) < 0.02 and abs(top["towards_deg"] + 90) < 10, top


def test_a_level_off_its_trend_by_less_than_the_chain_noise_stays():
    # a cone mesh whose rings' vertices alternate 0.1 % in and out: the chain noise reads that (0.014), the circles
    # average it away; the levels' radii are off the cone by 1-2 microns and one by 30, so their median absolute
    # deviation alone would drop that level, its noise does not
    i, zs = np.arange(360), np.arange(0, 10.01, 0.5)
    ring = np.c_[np.cos(i * 2 * np.pi / 360), np.sin(i * 2 * np.pi / 360)] * (1 + 0.001 * (-1) ** i)[:, None]
    dr = {1.0: 1e-6, 2.0: -1e-6, 3.0: 2e-6, 4.0: -2e-6, 5.0: 3e-5, 6.0: 1e-6, 7.0: -1e-6}
    V, F = wall_mesh([(5 - z * np.tan(np.radians(2)) + dr.get(z, 0.0)) * ring for z in zs], zs)
    (f,) = pcsec.slices(V=V, F=F, axis=2, offsets=range(1, 9))["features"]
    assert f["dropped_levels"] == [] and abs(f["trend"]["radius"]["half_angle_deg"] + 2) < 1e-3, f


def test_a_knurled_tube_0_043_out_of_round_at_r_7_is_round():
    # as a knurled lens tube's cloud reads: rms 0.043 off its circle, 0.0062 r; 30 teeth, 0.003 of noise
    a, zs, rng = np.arange(880) * 2 * np.pi / 880, np.arange(0, 4.01, 1.0), np.random.default_rng(1)
    V, F = wall_mesh([(7 + 0.043 * np.sqrt(2) * np.sin(30 * a) + rng.normal(0, 0.003, 880))[:, None]
                      * np.c_[np.cos(a), np.sin(a)] for _ in zs], zs)
    st = pcsec.slices(V=V, F=F, axis=2, offsets=[1, 2, 3])
    assert all(len(lv["chains"]) == 1 and lv["chains"][0]["circle"] for lv in st["levels"]), st["text"]
    assert all(abs(lv["chains"][0]["circle"]["rms"] - 0.043) < 0.001 for lv in st["levels"]), st["text"]


def lug_ring(z, c, rng, k=1280):
    """At height z, the outline of a 13 mm square boss whose sides open 1.5 degrees, its +y side broken in two halves
    0.04 apart by a lug (straight sides, a half round end r 2.1) at x = c; k points evenly along it, 0.003 off."""
    w = 6.5 + z * np.tan(np.radians(1.5))
    P, _ = outline([((0, -w), (w, -w)), ((w, -w), (w, w + 0.04)), ((w, w + 0.04), (c + 2.1, w + 0.04)),
                    ((c + 2.1, w + 0.04), (c + 2.1, 9.0)), ((c, 9.0), 2.1, 0.0, np.pi), ((c - 2.1, 9.0), (c - 2.1, w)),
                    ((c - 2.1, w), (-w, w)), ((-w, w), (-w, -w)), ((-w, -w), (0, -w))], 0.005)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u = np.linspace(0, s[-1], k, endpoint=False)
    return np.c_[np.interp(u, s, P[:, 0]), np.interp(u, s, P[:, 1])] + rng.normal(0, 0.003, (k, 2))


def test_a_side_a_lug_breaks_in_two_is_read_as_one_line():
    # the longer half changes ends between the levels, as on a scanned holder's base: read alone, a half carries the
    # halves' 0.04 offset into the side's trend
    rng, zs = np.random.default_rng(1), [0.0, 0.4, 0.98, 1.56, 2.0]
    V, F = wall_mesh([lug_ring(z, c, rng) for z, c in zip(zs, [-0.2, -0.2, 0.2, 0.2, 0.2])], zs)
    st = pcsec.slices(V=V, F=F, axis=2, offsets=[0.4, 0.98, 1.56], primitives=True)
    (f,) = st["features"]
    assert all(s["by"] == "lines" and abs(s["deg"] - 1.5) < 0.1 for s in f["trend"]["sides"].values()), st["text"]


def step_ring(z, rng, depth, k=6000):
    """An 80 x 60 block whose sides open 1.5 deg; its +x side steps `depth` in at a y that moves 2 mm per mm up."""
    w, h = 40 + z * np.tan(np.radians(1.5)), 30 + z * np.tan(np.radians(1.5))
    P, _ = outline([((0, -h), (w, -h)), ((w, -h), (w, 2.0 * z)), ((w, 2.0 * z), (w - depth, 2.0 * z)),
                    ((w - depth, 2.0 * z), (w - depth, h)), ((w - depth, h), (-w, h)), ((-w, h), (-w, -h)),
                    ((-w, -h), (0, -h))], 0.01)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(P, axis=0), axis=1))]
    u = np.linspace(0, s[-1], k, endpoint=False)
    return np.c_[np.interp(u, s, P[:, 0]), np.interp(u, s, P[:, 1])] + rng.normal(0, 0.003, (k, 2))


@pytest.mark.parametrize("depth", [3.0, 0.5])
def test_a_step_on_a_side_does_not_join_its_line(depth):
    # the step's face is parallel to the side `depth` in; joined to it, the side reads where the step's share puts
    # it, and the slope follows the step as it moves
    rng, zs = np.random.default_rng(1), [0.0, 1.0, 2.0, 3.0, 4.0]
    V, F = wall_mesh([step_ring(z, rng, depth) for z in zs], zs)
    st = pcsec.slices(V=V, F=F, axis=2, offsets=[1, 2, 3], primitives=True)
    s = max(st["features"], key=lambda f: len(f["levels"]))["trend"]["sides"]["u_max"]
    assert s["by"] == "lines" and abs(s["deg"] - 1.5) < 0.1, st["text"]
    assert abs(s["from"] - (40 + np.tan(np.radians(1.5)))) < 0.05, st["text"]


def test_a_figure_eight_layer_is_no_closed_contour():
    # a lemniscate without a stretch of its first pass through the waist: its ends lie either side of the second
    # pass, 0.4 apart, within link, but the chain does not go once round
    t = np.linspace(np.pi / 2, 2.5 * np.pi, 20001)
    c = np.c_[5 * np.cos(t), 5 * np.sin(t) * np.cos(t)] / (1 + np.sin(t) ** 2)[:, None]
    c = c[(np.linalg.norm(c, axis=1) > 0.2) | ((t > np.pi / 2 + 0.3) & (t < 2.5 * np.pi - 0.3))]
    rng = np.random.default_rng(1)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(c, axis=0), axis=1))]
    u = np.arange(0, s[-1], 0.05)
    zs = np.arange(-1, 1, 0.05)
    P2 = np.tile(np.c_[np.interp(u, s, c[:, 0]), np.interp(u, s, c[:, 1])], (len(zs), 1))
    P = np.c_[P2 + rng.uniform(-0.017, 0.017, P2.shape), np.repeat(zs, len(u)) + rng.uniform(-0.025, 0.025, len(P2))]
    res = pcsec.slice_cloud(P, axis=2, value=0.0, link=0.5)
    assert [c["closed"] for c in res["chains"]] == [False] and res["chains"][0]["length"] > 25, res["text"]


def test_a_plane_with_its_u_gives_the_same_cut_in_its_own_coordinates():
    P, N = prism_cloud(11)
    a = pcsec.slice_cloud(P, N, axis=2, value=0.2)
    b = pcsec.slice_cloud(P, N, plane=((0, 0, 0.2), (0, 0, 1)), u=(0, 1, 0), xyz=True)
    assert np.allclose(b["plane"]["v"], (-1, 0, 0)) and len(b["chains"]) == 1, b["text"]
    U, X = np.array(b["chains"][0]["uv"]), np.array(b["chains"][0]["xyz"])
    assert np.allclose(X[:, 2], 0.2) and np.allclose(X[:, :2], np.c_[-U[:, 1], U[:, 0]])
    assert abs(a["chains"][0]["length"] - b["chains"][0]["length"]) < 1e-6
    pr = pcsec.primitives(U, closed=True, plane=b["plane"])
    for p in pr["pieces"]:
        assert np.allclose(p["start_xyz"], [-p["start"][1], p["start"][0], 0.2])
    st = pcsec.slices(P, N, axis=2, offsets=[0, 0.5], primitives="brief")
    assert set(st["levels"][0]["chains"][0]["primitives"]) == {"lines", "arcs", "line_lengths", "arc_radii"}
    assert st["levels"][0]["chains"][0]["primitives"]["arcs"] == 4
    st = pcsec.slices(P, N, axis=2, offsets=[0, 0.5], box=(-25, 0, -15, 15), closed_only=True)
    assert all(lv["chains"] == [] for lv in st["levels"]) and st["features"] == []


def test_the_same_input_gives_the_same_answer_to_the_bit():
    P, N = prism_cloud(9)
    one, two = ([cut, pcsec.primitives(cut["chains"][0]["uv"]), pcsec.slices(P, N, axis=2, offsets=[-0.5, 0, 0.5])]
                for cut in (pcsec.slice_cloud(P, N, axis=2, value=0.2) for _ in range(2)))
    assert json.dumps(one, sort_keys=True) == json.dumps(two, sort_keys=True)


@pytest.mark.parametrize("back", [False, True])
def test_lines_kinked_2_5_degrees_keep_their_corner_unless_they_turn_back(back):
    # two lines as _report gives them, each direction running along the chain: on the same way a kink under
    # 3 degrees is still a corner; turning back (a narrow loop's two long sides) it is none
    t = np.radians(2.5)
    b = np.array([np.cos(t), np.sin(t)])
    A = {"kind": "line", "centre": np.array([-10.0, 0.0]), "direction": np.array([1.0, 0.0])}
    B = {"kind": "line", "centre": np.array([-10.0, 0.4]) if back else 10 * b, "direction": -b if back else b}
    corners, _, _ = pcsec._joints([A, B], False, 0.1, 40.0)
    if back:
        assert corners == []
    else:
        (c,) = corners
        assert abs(c["turn_deg"] - 2.5) < 1e-9 and np.allclose(c["at"], 0.0, atol=1e-9)


def test_a_wrong_input_is_a_fit_error():
    for call, what in ((lambda: pcsec.slices(axis=2, offsets=[0]), "give the cloud"),
                       (lambda: pcsec.slices(np.zeros((10, 3)), axis=2, offsets=range(101)), "101 offsets"),
                       (lambda: pcsec.primitives(np.zeros((5, 3))), "n x 2 chain"),
                       (lambda: pcsec.slice_cloud(np.zeros((10, 3))), "give axis="),
                       (lambda: pcsec.slice_cloud(np.zeros((10, 3)), axis=3, value=0.0), "axis=3"),
                       (lambda: pcsec.slice_mesh(np.zeros((3, 3)), [[0, 1, 2]], plane=((0, 0, 0), (0, 0, 0))),
                        "no direction")):
        with pytest.raises(pcsec.FitError, match=what):
            call()


def test_the_pictures_are_drawn(tmp_path):
    P, N = prism_cloud(10)
    s = pcsec.slice_cloud(P, N, axis=2, value=0.0, box=(-25, 0, -15, 15))
    assert s["n_in"] - s["n_used"] >= s["dropped"]["outside_box"] > 0 and not s["chains"][0]["closed"]
    pcsec.picture(tmp_path / "cut.png", s, P)
    st = pcsec.slices(P, N, axis=2, offsets=[-0.5, 0, 0.5])
    assert [c["circle"] for lv in st["levels"] for c in lv["chains"]] == [None] * 3, st["text"]
    pcsec.picture(tmp_path / "stack.png", st)
    assert (tmp_path / "cut.png").stat().st_size > 0 and (tmp_path / "stack.png").stat().st_size > 0
