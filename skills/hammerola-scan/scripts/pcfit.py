"""pcfit — fit a plane, circle, sphere, cylinder or cone to points of a scan; circles in slices along an axis.

    import sys; sys.path.insert(0, r"<skill>/scripts"); import pcv, pcfit
    P, N, T = pcv.read_ply("part.ply")
    idx = pcfit.select(P, N, normal=(0, 0, 1), within_deg=60, axis=((0, 0, 0), (0, 0, 1)), r=(0, 4.6))
    res = pcfit.sphere(P, idx)                  # res["text"][0]: one line; the rest: numbers
    res = pcfit.cylinder(P, N, idx, d=4.0)      # a known diameter: only the axis is fitted
    res = pcfit.rings(P, idx=idx, axis=((0, 0, 0), (0, 0, 1)), at=[4, 6, 8], band=0.1, out="rings.png")
    pcfit.picture("res.png", P, res, idx)       # the residuals, drawn

A fit works on exactly the points it is given; select() picks them (a box, a normal direction, a
ring around an axis, facing the axis or away from it). Each fit starts from an algebraic or a
normals-based solution, minimises the sum of squared orthogonal distances (scipy's
Levenberg-Marquardt), drops the points with |residual| > k·sigma and fits again until the set
stops changing (k=0: nothing dropped). The answer is a dict of numbers, lists and strings (it
goes to JSON as is); "text" is one line per element. A bad input or a degenerate problem raises
FitError, whose message says what to do instead.

numpy and scipy; Pillow only for pictures.
"""
import os
import sys

import numpy as np
from scipy.optimize import least_squares

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcv

MAX_POINTS = 200_000            # a larger fit takes every n-th point, so it stays within ~2 s
MIN_POINTS = {"plane": 3, "circle": 3, "sphere": 4, "cylinder": 5, "cone": 6}
MIN_KEPT = 10                   # a rejection round that would keep fewer points is not taken
MAX_ROUNDS = 20
ON_AXIS_MM = 1e-9               # nearer to the centre or axis the radial direction is undefined
SHORT_ARC_DEG = 60.0            # on a shorter arc, or a smaller cap, the radius is poorly determined
SMALL_CAP_DEG = 30.0
FLAT_SPREAD_DEG = 5.0           # normals spread less than this: a flat patch, no axis
FLAT_RMS_RATIO = 1.1            # a plane within this factor of the curved fit's rms: no curvature
F_ALPHA = 0.001                 # significance of the curved fit's gain over the plane
D_FAR_MM, D_FAR_SHARE = 1.0, 0.1  # a free diameter farther than max(these) from d=: another element
LMEDS_HYPOTHESES = 500
LMEDS_SCORED = 20_000           # a hypothesis is scored on at most this many evenly spaced points
LMEDS_CUT = 2.5 * 1.4826        # the best hypothesis is first refined on its points with |e| <= this * median |e|
SEED = 0
NEIGHBOURS = 12                 # points whose principal axes give a normal when N is missing
APEX_MIN_DEG = 0.5              # a flatter cone's apex is too far to report
EXAGGERATE = 20.0               # residuals in the circle pictures
RING_MIN_POINTS = 15
RING_MARGIN = 0.05              # share of the extent left out at each end by automatic levels
RING_BAND = 0.3                 # default half-width of a slice, in steps between levels
RING_Z = 3.5                    # modified z-score beyond which a slice is outlying
RING_ARC_DEG = 5.0              # a slice sees less only with this much less arc than the median slice
RING_R_SD = 4.0                 # a slice's radius is off only this many of its standard errors from the median
RING_SIGMA_RATIO = 1.5          # a slice is noisier only with a sigma this many times the median slice's
RING_TURN_DEG = 0.01            # the axis turned less than this: slicing again changes nothing


class FitError(ValueError):
    """Bad input or a degenerate problem; the message says what to do instead."""


# ------------------------------------------------------------------ helpers

def _unit(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def _signed(v, hint=None):
    """v pointing along `hint`, or with its largest component positive: the same direction is
    reported the same way every time."""
    if hint is not None:
        return v if v @ hint >= 0 else -v
    return v if v[np.argmax(np.abs(v))] > 0 else -v


def _basis(a):
    """u, v with (u, v, a) right-handed and orthonormal, the same for the same a."""
    u = _unit(np.cross(np.eye(3)[np.argmin(np.abs(a))], a))
    return u, np.cross(a, u)


def _pca(Q):
    """Centroid, eigenvalues (ascending) and eigenvectors (columns) of the points' covariance."""
    c = Q.mean(0)
    D = Q - c
    w, V = np.linalg.eigh(D.T @ D / len(Q))
    return c, np.maximum(w, 0.0), V


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else float("nan")


def _angle(a, b):
    return float(np.degrees(np.arccos(np.clip(abs(a @ b), -1.0, 1.0))))


def _arc(phi):
    """360 minus the largest empty angular gap between the points, degrees, and where that gap ends."""
    s = np.sort(np.mod(phi, 2 * np.pi))
    gaps = np.diff(np.r_[s, s[0] + 2 * np.pi])
    i = int(np.argmax(gaps))
    return 360.0 - float(np.degrees(gaps[i])), float(s[(i + 1) % len(s)])


def _py(o):
    """numpy values to plain Python, so the answer goes to JSON as is."""
    if isinstance(o, dict):
        return {k: _py(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_py(v) for v in o]
    if isinstance(o, np.ndarray):
        return _py(o.tolist())
    if isinstance(o, np.generic):
        return o.item()
    return o


def _v(x, f="%.3f"):
    return "(" + ", ".join(f % t for t in x) + ")"


def _hint(axis):
    """The unit direction of `axis`, given as a direction or as (point, direction)."""
    a = np.asarray(axis, float)
    return _unit(a if a.shape == (3,) else a[1])


def _prepare(kind, P, idx, N=None):
    """The points to fit (the selection, every n-th of it above MAX_POINTS), their normals and indices."""
    P = np.asarray(P, float)
    ids = np.arange(len(P)) if idx is None else np.arange(len(P))[idx]
    n_in = len(ids)
    step = max(1, -(-n_in // MAX_POINTS))
    ids = ids[::step]
    if len(ids) < MIN_POINTS[kind]:
        raise FitError("%s: %d points, at least %d needed: widen the selection" % (kind, len(ids), MIN_POINTS[kind]))
    return P[ids], None if N is None else np.asarray(N, float)[ids], ids, n_in, step


def _lsq(kind, f, J, x0, describe):
    """Levenberg-Marquardt from x0: the parameters and their covariance sigma²·(JᵀJ)⁻¹, with sigma² the
    sum of squared residuals over n - p. describe(p): the element in world terms, for the refusal."""
    r = least_squares(f, x0, jac=J, method="lm", xtol=1e-10, ftol=1e-10)
    if r.status <= 0:
        raise FitError("%s: least squares did not converge in %d evaluations; last %s, rms %.4f: "
                       "select one surface only, or start='lmeds'" % (kind, r.nfev, describe(r.x), _rms(r.fun)))
    n, p = r.jac.shape
    return r.x, r.fun @ r.fun / max(n - p, 1) * np.linalg.pinv(r.jac.T @ r.jac)


def _sd(C):
    return np.sqrt(np.maximum(np.diag(C), 0.0))


def _rounds(refine, resid, Q, x, k, keep):
    """Fit the points of `keep` (all, or the start's inliers), then take every point of Q within
    k·sigma of the fit (all of them at k=0) and fit again until the set stops changing: a point left
    out earlier comes back when a later fit is near it. refine(Qk, x) -> x; resid(x, Q) -> (signed
    residual, distance); a NaN marks a point on the centre or axis, whose radial residual is
    undefined: it is never kept."""
    x = refine(Q[keep], x)
    rounds, warnings = 1, []
    while True:
        e, dist = resid(x, Q)
        ok = np.isfinite(dist)
        if k > 0:
            new = ok & (dist <= k * _rms(dist[keep & ok]))
        else:
            new = ok
        if np.array_equal(new, keep):
            break
        if new.sum() < MIN_KEPT:
            warnings.append("rejection stopped: the next round would keep %d points, under %d" % (new.sum(), MIN_KEPT))
            break
        if rounds == MAX_ROUNDS:
            warnings.append("rejection stopped at the limit of %d rounds, the set still changing" % MAX_ROUNDS)
            break
        keep, x = new, refine(Q[new], x)
        rounds += 1
    return x, keep & ok, e, dist, rounds, warnings


def _stats(e, dist, keep, k, rounds, n_in, step):
    """The diagnostics every fit reports, and how many points were dropped and why."""
    ek = e[keep]
    n_used = int(keep.sum())
    on_axis = int((~np.isfinite(dist)).sum())
    return {"sigma": _rms(dist[keep]), "res_min": float(ek.min()), "res_max": float(ek.max()),
            "form": float(ek.max() - ek.min()), "n_in": int(n_in), "n_used": n_used,
            "dropped_share": 1.0 - n_used / n_in, "thin_step": int(step),
            "dropped": {"thinning": int(n_in - len(e)), "on_axis": on_axis, "outliers": len(e) - on_axis - n_used},
            "k": k, "rounds": rounds}


def _line(res, what):
    """The one text line: what was found, sigma, form, the points used and why the others were not."""
    dr, why = res["dropped"], []
    if dr["thinning"]:
        why.append("1 of every %d points taken" % res["thin_step"])
    if dr["on_axis"]:
        why.append("%d on the axis" % dr["on_axis"])
    if dr["outliers"]:
        why.append("%d beyond %g sigma" % (dr["outliers"], res["k"]))
    t = "%s, sigma %.3f, form %.3f, n %d/%d%s" % (what, res["sigma"], res["form"], res["n_used"], res["n_in"],
                                                 " (%s)" % ", ".join(why) if why else "")
    if res["warnings"]:
        t += " | " + "; ".join(res["warnings"])
    return t


def _start(kind, start, Q, NQ, size, hyp, resid, x0):
    """The start and the points it is first refined on: x0() and all points, or the best of
    LMEDS_HYPOTHESES minimal samples by the median of squared residuals [Rousseeuw 1984] and its
    inliers. The start only places the first fit: the rejection after it runs over all points."""
    if start is None:
        return x0(), np.ones(len(Q), bool)
    if start != "lmeds":
        raise FitError("%s: start=%r, expected None or 'lmeds'" % (kind, start))
    rng = np.random.default_rng(SEED)
    S = Q[:: max(1, len(Q) // LMEDS_SCORED)]
    best, best_med = None, np.inf
    for _ in range(LMEDS_HYPOTHESES):
        s = rng.choice(len(Q), size, replace=False)
        x = hyp(Q[s], None if NQ is None else NQ[s])
        if x is None:
            continue
        med = np.nanmedian(resid(x, S)[1] ** 2)
        if med < best_med:
            best, best_med = x, med
    if best is None:
        raise FitError("%s: no sample of %d points gave a %s (all degenerate): start=None" % (kind, size, kind))
    dist = resid(best, Q)[1]
    with np.errstate(invalid="ignore"):
        keep = dist <= LMEDS_CUT * np.nanmedian(dist)
    if keep.sum() < MIN_POINTS[kind]:
        raise FitError("%s: the lmeds start keeps %d points: start=None or a cleaner selection" % (kind, keep.sum()))
    return best, keep


def _far(kind, D, d):
    if abs(D - d) > max(D_FAR_MM, D_FAR_SHARE * d):
        raise FitError("%s: the free fit gives d %.3f, %.3f away from d=%g (more than max(%g mm, %g·d)): "
                       "another element, or a typo in d" % (kind, D, abs(D - d), d, D_FAR_MM, D_FAR_SHARE))


def _curvature(kind, Q, sigma, dof, allow_flat, warnings):
    """Refuse a curved fit a plane explains as well: the plane's rms within FLAT_RMS_RATIO of it, or the
    curved fit's gain not significant by the extra-sum-of-squares F-test [Draper & Smith 1998]."""
    from scipy.stats import f as fdist
    n = len(Q)
    rms_plane = float(np.sqrt(_pca(Q)[1][0]))
    flat = rms_plane < FLAT_RMS_RATIO * sigma
    if not flat and n > dof and sigma > 0:
        F = ((rms_plane ** 2 - sigma ** 2) * n / (dof - 3)) / (sigma ** 2 * n / (n - dof))
        flat = fdist.sf(F, dof - 3, n - dof) > F_ALPHA
    if flat:
        msg = ("no curvature: a plane fits these points at rms %.4f against %.4f, the radius is noise"
               % (rms_plane, sigma))
        if not allow_flat:
            raise FitError("%s: %s; allow_flat=True to have the fit anyway" % (kind, msg))
        warnings.append(msg)


# ------------------------------------------------------------------ selection

def select(P, N=None, box=None, normal=None, within_deg=30.0, axis=None, r=None, radial=None):
    """Indices of the points that pass every condition given:
    box = (x0, x1, y0, y1, z0, z1), bounds included; normal = a direction, N within `within_deg` of it;
    axis = (point, direction) with r = (r0, r1), the distance from the axis within that ring,
    and radial = "in" (N's component across the axis points at it) or "out" (away from it)."""
    P = np.asarray(P, float)
    m = np.ones(len(P), bool)
    if box is not None:
        for j in range(3):
            m &= (P[:, j] >= box[2 * j]) & (P[:, j] <= box[2 * j + 1])
    if (normal is not None or radial is not None) and N is None:
        raise FitError("select: normal= and radial= need the normals N")
    if normal is not None:
        m &= np.asarray(N, float) @ _unit(normal) >= np.cos(np.radians(within_deg))
    if r is not None or radial is not None:
        if axis is None:
            raise FitError("select: r= and radial= need axis=(point, direction)")
        a = _unit(axis[1])
        W = P - np.asarray(axis[0], float)
        q = W - np.outer(W @ a, a)
        if r is not None:
            rho = np.linalg.norm(q, axis=1)
            m &= (rho >= r[0]) & (rho <= r[1])
        if radial is not None:
            if radial not in ("in", "out"):
                raise FitError("select: radial=%r, expected 'in' or 'out'" % (radial,))
            s = np.einsum("ij,ij->i", np.asarray(N, float), q)
            m &= s > 0 if radial == "out" else s < 0
    return np.nonzero(m)[0]


# ------------------------------------------------------------------ plane

def _plane_resid(x, Q):
    e = (Q - x[:3]) @ x[3:6]
    return e, np.abs(e)


def _plane_refine(Qk, x):
    """Centroid and the eigenvector of the smallest eigenvalue: the exact least-squares plane [Shakarji 1998]."""
    c, w, V = _pca(Qk)
    return np.r_[c, V[:, 0]]


def _plane_hyp(S, _):
    n = np.cross(S[1] - S[0], S[2] - S[0])
    ln = np.linalg.norm(n)
    return None if ln < 1e-12 else np.r_[S[0], n / ln]


def plane(P, idx=None, N=None, k=3, start=None, return_used=False):
    """Least-squares plane. The residual is signed along the normal, which points where N points on
    average (N given) or has its largest component positive. extent: the points' length along the
    plane's two principal axes (extent_axes)."""
    Q, NQ, ids, n_in, step = _prepare("plane", P, idx, N)
    c, w, V = _pca(Q)
    if np.sqrt(w[1]) <= 1e-9 * np.sqrt(w[2]):
        raise FitError("plane: the points lie on a line: take a wider patch")
    x0, keep0 = _start("plane", start, Q, NQ, 3, _plane_hyp, _plane_resid, lambda: np.r_[c, V[:, 0]])
    x, keep, e, dist, rounds, warnings = _rounds(_plane_refine, _plane_resid, Q, x0, k, keep0)
    n = _signed(x[3:6], None if NQ is None else NQ[keep].mean(0))
    x = np.r_[x[:3], n]
    e, dist = _plane_resid(x, Q)
    _, _, Vk = _pca(Q[keep])
    axes = [Vk[:, 2], Vk[:, 1]]
    extent = [float(np.ptp((Q[keep] - x[:3]) @ ax)) for ax in axes]
    res = {"kind": "plane", "centre": x[:3], "normal": n, "extent": extent, "extent_axes": axes}
    res.update(_stats(e, dist, keep, k, rounds, n_in, step), warnings=warnings)
    res["text"] = [_line(res, "plane through %s, normal %s, extent %.3f x %.3f"
                         % (_v(x[:3]), _v(n, "%.4f"), extent[0], extent[1]))]
    return _answer(res, ids, keep, return_used)


def _answer(res, ids, keep, return_used):
    out = _py(res)
    if return_used:
        out["used"] = ids[keep]
    return out


# ------------------------------------------------------------------ circle and sphere

def _ball_start(X):
    """Algebraic circle (n×2) or sphere (n×3) [Kåsa 1976], [Coope 1993] on centred coordinates, for the
    conditioning of the normal equations: (centre, r)."""
    m = X.mean(0)
    Y = X - m
    s = np.linalg.lstsq(np.c_[2 * Y, np.ones(len(Y))], (Y ** 2).sum(1), rcond=None)[0]
    return np.r_[s[:-1] + m, np.sqrt(max(s[-1] + s[:-1] @ s[:-1], 0.0))]


def _ball_refine(kind, X, x, r=None, last=None, frame=None):
    """Orthogonal-distance circle or sphere by Levenberg-Marquardt [Gander, Golub & Strebel 1994],
    [Ahn 2001]: centre and radius, or the centre alone at a fixed radius r. last["cov"]: the covariance
    of (centre, r), or of the centre alone. frame = (origin, basis): a circle's plane in the world."""
    m = X.mean(0)
    Y = X - m
    k = X.shape[1]

    def f(p):
        return np.linalg.norm(Y - p[:k], axis=1) - (p[k] if r is None else r)

    def J(p):
        D = Y - p[:k]
        Jc = -D / np.maximum(np.linalg.norm(D, axis=1), 1e-300)[:, None]
        return Jc if r is not None else np.c_[Jc, -np.ones(len(Y))]

    def describe(p):
        c = p[:k] + m
        return "centre %s, r %.4f" % (_v(c if frame is None else frame[0] + frame[1] @ c, "%.4f"),
                                      p[k] if r is None else r)
    p, C = _lsq(kind, f, J, x[:k] - m if r is not None else np.r_[x[:k] - m, x[k]], describe)
    if last is not None:
        last["cov"] = C
    return np.r_[p[:k] + m, p[k] if r is None else r]


def _ball_hyp(S, _):
    """The circle through 3 points, the sphere through 4."""
    A = 2 * (S[1:] - S[0])
    if abs(np.linalg.det(A)) < 1e-12:
        return None
    c = np.linalg.solve(A, (S[1:] ** 2).sum(1) - S[0] @ S[0])
    return np.r_[c, np.linalg.norm(S[0] - c)]


def _ball_resid(x, X):
    """x = (centre, r); the residual radially outward."""
    rho = np.linalg.norm(X - x[:-1], axis=1)
    e = rho - x[-1]
    e[rho < ON_AXIS_MM] = np.nan
    return e, np.abs(e)


def _circle3_resid(x, Q):
    """x = (centre, normal, r). Signed residual: in the plane, radially outward; distance: with the
    point's height off the plane, so sigma includes it."""
    W = Q - x[:3]
    h = W @ x[3:6]
    rho = np.linalg.norm(W - np.outer(h, x[3:6]), axis=1)
    e = rho - x[6]
    e[rho < ON_AXIS_MM] = np.nan
    return e, np.hypot(e, h)


def _circle3_refine(flat, r, last):
    """The total-least-squares plane (z = 0 for 2D input), then the circle in it; last["cov"] is in the
    plane's basis last["B"]."""
    def refine(Qk, x):
        if flat:
            c, n = np.r_[Qk[:, :2].mean(0), 0.0], np.array([0.0, 0.0, 1.0])
        else:
            c, w, V = _pca(Qk)
            n = V[:, 0] if V[:, 0] @ x[3:6] >= 0 else -V[:, 0]
        u, v = _basis(n)
        B = np.stack([u, v], 1)
        p = _ball_refine("circle", (Qk - c) @ B, np.r_[(x[:3] - c) @ B, x[6]], r, last,
                         (c[:2], B[:2]) if flat else (c, B))
        last["B"] = B
        return np.r_[c + B @ p[:2], n, p[2]]
    return refine


def _circle_run(Q, flat, k, start, last, r=None, x_in=None, keep_in=None):
    """One circle fit with rejection on 3D points Q (z = 0 when flat), from x_in and the points keep_in
    when given: x, keep, e, dist, rounds, warnings."""
    if flat:
        c, n = np.r_[Q[:, :2].mean(0), 0.0], np.array([0.0, 0.0, 1.0])
    else:
        c, w, V = _pca(Q)
        n = _signed(V[:, 0])
    if x_in is not None:
        x, keep0 = x_in, keep_in
    else:
        B = np.stack(_basis(n), 1)
        X = (Q - c) @ B
        p, keep0 = _start("circle", start, X, None, 3, _ball_hyp, _ball_resid, lambda: _ball_start(X))
        x = np.r_[c + B @ p[:2], n, p[2]]
    return _rounds(_circle3_refine(flat, r, last), _circle3_resid, Q, x, k, keep0)


def _circle_sd(last, flat, free):
    """Standard errors of a circle's centre (world axes) and radius (0 when it was fixed)."""
    C, B = last["cov"], last["B"]
    sd = _sd(B @ C[:2, :2] @ B.T)
    return (sd[:2] if flat else sd), float(np.sqrt(max(C[2, 2], 0.0))) if free else 0.0


def circle(P, idx=None, k=3, d=None, start=None, return_used=False):
    """Least-squares circle to n×2 points, or to n×3 points in their total-least-squares plane
    (sigma then includes the distance off that plane). d: a known diameter; the free fit comes
    first and is refused when its diameter is more than max(1 mm, 0.1·d) off, then only the centre
    is fitted ("unfixed": the free fit; "shift": how far the centre moved). centre_sd, r_sd: the
    standard errors of the centre's coordinates and of the radius, sigma²·(JᵀJ)⁻¹ of the fit."""
    Q, _, ids, n_in, step = _prepare("circle", P, idx)
    flat = Q.shape[1] == 2
    if flat:
        Q = np.c_[Q, np.zeros(len(Q))]
    c, w, V = _pca(Q)
    if np.sqrt(w[1]) <= 1e-9 * np.sqrt(w[2]):
        raise FitError("circle: the points lie on a line: take a wider slice or a longer arc")
    last = {}
    x, keep, e, dist, rounds, warnings = _circle_run(Q, flat, k, start, last)
    centre_sd, r_sd = _circle_sd(last, flat, True)
    unfixed = None
    if d is not None:
        _far("circle", 2 * x[6], d)
        unfixed = {"centre": x[:2] if flat else x[:3], "r": x[6], "d": 2 * x[6], "centre_sd": centre_sd,
                   "r_sd": r_sd, "sigma": _rms(dist[keep]), "n_used": int(keep.sum())}
        xf = x
        x, keep, e, dist, rounds, warnings = _circle_run(Q, flat, k, None, last, d / 2.0, x, keep)
        centre_sd, r_sd = _circle_sd(last, flat, False)
    u, v = _basis(x[3:6])
    W = Q[keep] - x[:3]
    arc, _ = _arc(np.arctan2(W @ v, W @ u))
    if arc < SHORT_ARC_DEG:
        warnings.append("short arc: %.2f deg, under %g, the radius is poorly determined" % (arc, SHORT_ARC_DEG))
    centre = x[:2] if flat else x[:3]
    res = {"kind": "circle", "centre": centre, "r": x[6], "d": 2 * x[6], "centre_sd": centre_sd, "r_sd": r_sd,
           "arc_deg": arc}
    if not flat:
        res["normal"] = x[3:6]
    what = "circle d %.3f (r %.3f, sd %.2g), centre %s sd %s%s, arc %.2f deg" % (
        2 * x[6], x[6], r_sd, _v(centre), _v(centre_sd, "%.2g"),
        "" if flat else ", normal %s" % _v(x[3:6], "%.4f"), arc)
    if unfixed is not None:
        res.update(unfixed=unfixed, shift=float(np.linalg.norm(x[:3] - xf[:3])))
        what = "circle d %.3f fixed (free d %.3f, centre moved %.3f), centre %s sd %s, arc %.2f deg" % (
            d, unfixed["d"], res["shift"], _v(centre), _v(centre_sd, "%.2g"), arc)
    res.update(_stats(e, dist, keep, k, rounds, n_in, step), warnings=warnings)
    res["text"] = [_line(res, what)]
    return _answer(res, ids, keep, return_used)


# ------------------------------------------------------------------ sphere

def sphere(P, idx=None, k=3, d=None, start=None, allow_flat=False, return_used=False):
    """Least-squares sphere. cap_deg: the largest angle between the mean direction from the centre to
    the points and the direction to any of them (the half-angle of the cap seen); cap_top: the
    sphere's point in that mean direction. d: a known diameter, as in circle(). centre_sd, r_sd: the
    standard errors of the centre's coordinates and of the radius, sigma²·(JᵀJ)⁻¹ of the fit."""
    Q, _, ids, n_in, step = _prepare("sphere", P, idx)
    c, w, V = _pca(Q)
    if np.sqrt(w[0]) <= 1e-9 * np.sqrt(w[2]):
        raise FitError("sphere: the points lie in a plane: no curvature to fit a sphere to")
    last = {}
    x0, keep0 = _start("sphere", start, Q, None, 4, _ball_hyp, _ball_resid, lambda: _ball_start(Q))
    x, keep, e, dist, rounds, warnings = _rounds(lambda Qk, x_: _ball_refine("sphere", Qk, x_, None, last),
                                                 _ball_resid, Q, x0, k, keep0)
    _curvature("sphere", Q[keep], _rms(dist[keep]), 4, allow_flat, warnings)
    centre_sd, r_sd = _sd(last["cov"])[:3], float(_sd(last["cov"])[3])
    unfixed = None
    if d is not None:
        _far("sphere", 2 * x[3], d)
        unfixed = {"centre": x[:3], "r": x[3], "d": 2 * x[3], "centre_sd": centre_sd, "r_sd": r_sd,
                   "sigma": _rms(dist[keep]), "n_used": int(keep.sum())}
        xf = x
        x, keep, e, dist, rounds, w2 = _rounds(lambda Qk, x_: _ball_refine("sphere", Qk, x_, d / 2.0, last),
                                               _ball_resid, Q, np.r_[x[:3], d / 2.0], k, keep)
        warnings += w2
        centre_sd, r_sd = _sd(last["cov"]), 0.0
    U = Q[keep] - x[:3]
    U /= np.linalg.norm(U, axis=1)[:, None]
    m = U.mean(0)
    m = m / np.linalg.norm(m) if np.linalg.norm(m) > 0 else np.array([0.0, 0.0, 1.0])
    cap = float(np.degrees(np.arccos(np.clip(U @ m, -1.0, 1.0))).max())
    if cap < SMALL_CAP_DEG:
        warnings.append("small cap: half-angle %.2f deg, under %g, the radius is poorly determined"
                        % (cap, SMALL_CAP_DEG))
    res = {"kind": "sphere", "centre": x[:3], "r": x[3], "d": 2 * x[3], "centre_sd": centre_sd, "r_sd": r_sd,
           "cap_deg": cap, "cap_top": x[:3] + x[3] * m}
    what = "sphere d %.3f (r %.3f, sd %.2g), centre %s sd %s, cap %.2f deg, top %s" % (
        2 * x[3], x[3], r_sd, _v(x[:3]), _v(centre_sd, "%.2g"), cap, _v(res["cap_top"]))
    if unfixed is not None:
        res.update(unfixed=unfixed, shift=float(np.linalg.norm(x[:3] - xf[:3])))
        what = "sphere d %.3f fixed (free d %.3f, centre moved %.3f), centre %s sd %s, cap %.2f deg, top %s" % (
            d, unfixed["d"], res["shift"], _v(x[:3]), _v(centre_sd, "%.2g"), cap, _v(res["cap_top"]))
    res.update(_stats(e, dist, keep, k, rounds, n_in, step), warnings=warnings)
    res["text"] = [_line(res, what)]
    return _answer(res, ids, keep, return_used)


# ------------------------------------------------------------------ cylinder and cone

def _normals(Q):
    """Normals from the principal axes of each point's NEIGHBOURS nearest points [Hoppe 1992], pointing
    away from the points' centroid (outward on a convex strip or a full turn around an axis)."""
    from scipy.spatial import cKDTree
    _, nb = cKDTree(Q).query(Q, min(NEIGHBOURS, len(Q)), workers=-1)
    G = Q[nb] - Q[nb].mean(1, keepdims=True)
    n = np.linalg.eigh(np.einsum("nki,nkj->nij", G, G))[1][:, :, 0]
    s = np.sign(np.einsum("ij,ij->i", n, Q - Q.mean(0)))
    return n * np.where(s == 0, 1.0, s)[:, None]


def _spread_deg(NQ):
    """RMS angle of the normals about their principal direction, sign-blind: a flat patch's is its noise."""
    e1 = np.linalg.eigh(NQ.T @ NQ)[1][:, 2]
    return float(np.degrees(np.sqrt(np.mean(np.arccos(np.clip(np.abs(NQ @ e1), 0.0, 1.0)) ** 2))))


def _surface_resid(cone):
    """x = (axis point, axis, r) for a cylinder, (axis point, axis, r there, half-angle) for a cone."""
    def resid(x, Q):
        W = Q - x[:3]
        t = W @ x[3:6]
        rho = np.linalg.norm(W - np.outer(t, x[3:6]), axis=1)
        e = (rho - x[6] - t * np.tan(x[7])) * np.cos(x[7]) if cone else rho - x[6]
        e[rho < ON_AXIS_MM] = np.nan
        return e, np.abs(e)
    return resid


def _surface_refine(kind, cone, r=None, last=None):
    """Levenberg-Marquardt in the frame of the current axis (its point at the origin, the axis along z):
    the axis through (x0, y0, 0) along (a, b, 1)/|(a, b, 1)|, the minimal parametrisation of a
    cylinder [Lukács, Martin & Marshall 1998], [Shakarji 1998]; r is the radius at that point, and the
    cone adds its half-angle, so it turns into the cylinder as the half-angle goes to 0. last: the
    covariance of these parameters, their values and the frame they are in."""
    def refine(Qk, x):
        p0, a = x[:3], x[3:6]
        u, v = _basis(a)
        R = np.stack([u, v, a])
        L = (Qk - p0) @ R.T
        one = np.ones(len(L))

        def geom(p):
            s = np.array([p[2], p[3], 1.0])
            ns = np.linalg.norm(s)
            dd = s / ns
            W = L - np.array([p[0], p[1], 0.0])
            t = W @ dd
            q = W - np.outer(t, dd)
            return ns, dd, t, q, np.maximum(np.linalg.norm(q, axis=1), 1e-300)

        def f(p):
            ns, dd, t, q, rho = geom(p)
            if cone:
                return (rho - p[4] - t * np.tan(p[5])) * np.cos(p[5])
            return rho - (p[4] if r is None else r)

        def J(p):
            ns, dd, t, q, rho = geom(p)
            qx, qy = q[:, 0], q[:, 1]
            if not cone:
                cols = [-qx / rho, -qy / rho, -t * qx / (rho * ns), -t * qy / (rho * ns)]
                return np.stack(cols + ([] if r is not None else [-one]), 1)
            C, S, T = np.cos(p[5]), np.sin(p[5]), np.tan(p[5])
            k_ = -C * (t / rho + T) / ns
            return np.stack([C * (-qx / rho + T * dd[0]), C * (-qy / rho + T * dd[1]), k_ * qx, k_ * qy, -C * one,
                             -S * (rho - p[4] - t * T) - t / C], 1)
        def world(p):
            s = np.array([p[2], p[3], 1.0])
            rest = [p[4], p[5]] if cone else [p[4] if r is None else r]
            return np.r_[p0 + R.T @ np.array([p[0], p[1], 0.0]), R.T @ (s / np.linalg.norm(s)), rest]

        def describe(p):
            w = world(p)
            return "axis point %s, axis %s, r %.4f%s" % (_v(w[:3], "%.4f"), _v(w[3:6], "%.4f"), w[6],
                                                        ", half-angle %.2f deg" % np.degrees(w[7]) if cone else "")
        start = [0.0, 0.0, 0.0, 0.0] + ([x[6], x[7]] if cone else [] if r is not None else [x[6]])
        p, C = _lsq(kind, f, J, np.array(start), describe)
        if last is not None:
            last.update(cov=C, p=p, frame=R, origin=p0)
        return world(p)
    return refine


def _surface_sd(last, centre, cone, free):
    """Standard errors of the axis point at `centre` (world axes; it is pinned along the axis, at the
    middle of the points' extent), of the radius there (0 when it was fixed) and of a cone's
    half-angle, from the covariance of the last fit's parameters (x0, y0, a, b, r[, half-angle])."""
    C, p, R = last["cov"], last["p"], last["frame"]
    h = (centre - last["origin"]) @ R[2]               # the centre's height in that fit's frame
    G = np.zeros((2, len(p)))
    G[0, 0] = G[1, 1] = 1.0
    G[0, 2] = G[1, 3] = h                              # the axis point at height h: (x0 + a·h, y0 + b·h, h)
    centre_sd = _sd(R[:2].T @ (G @ C @ G.T) @ R[:2])
    if not cone:
        return centre_sd, float(np.sqrt(max(C[4, 4], 0.0))) if free else 0.0, None
    ns = np.sqrt(1.0 + p[2] ** 2 + p[3] ** 2)
    T = np.tan(p[5])
    g = np.array([0.0, 0.0, h * T * p[2] / ns, h * T * p[3] / ns, 1.0, h * ns / np.cos(p[5]) ** 2])
    return centre_sd, float(np.sqrt(max(g @ C @ g, 0.0))), float(np.degrees(np.sqrt(max(C[5, 5], 0.0))))


def _cylinder_hyp(S, NS):
    """Two points with normals: the axis is across both normals, its point where the normals' lines
    cross in the plane across it [Schnabel 2007]."""
    a = np.cross(NS[0], NS[1])
    la = np.linalg.norm(a)
    if la < 1e-6:
        return None
    a /= la
    B = np.stack(_basis(a), 1)
    p, n = S @ B, NS @ B
    A = np.c_[n[0], -n[1]]
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    s = np.linalg.solve(A, p[1] - p[0])
    c = p[0] + s[0] * n[0]
    r = (np.linalg.norm(p[0] - c) + np.linalg.norm(p[1] - c)) / 2
    return np.r_[B @ c + (S[0] @ a) * a, a, r]


def _cone_hyp(S, NS):
    """Three points with normals: the apex where their tangent planes meet, the axis across the plane of
    the three unit directions from it, the half-angle their mean angle to it [Schnabel 2007]."""
    if abs(np.linalg.det(NS)) < 1e-9:
        return None
    apex = np.linalg.solve(NS, (NS * S).sum(1))
    g = S - apex
    lg = np.linalg.norm(g, axis=1)
    if lg.min() < 1e-9:
        return None
    g /= lg[:, None]
    a = np.cross(g[1] - g[0], g[2] - g[0])
    la = np.linalg.norm(a)
    if la < 1e-9:
        return None
    a = a / la if a @ g.sum(0) >= 0 else -a / la
    psi = float(np.mean(np.arccos(np.clip(g @ a, -1.0, 1.0))))
    if not 0.0 < psi < np.pi / 2 - 1e-6:
        return None
    tc = (S.mean(0) - apex) @ a
    return np.r_[apex + tc * a, a, tc * np.tan(psi), psi]


def _cylinder_start(Q, a):
    """The circle across the axis a through the points projected on the plane across it."""
    B = np.stack(_basis(a), 1)
    p = _ball_start(Q @ B)
    return np.r_[B @ p[:2] + Q.mean(0) @ a * a, a, p[2]]


def _cone_start(Q, a):
    """With the axis known, the cone's algebraic equation is linear: in the plane across the axis
    u² + v² = 2·cu·u + 2·cv·v + c0 + c1·t + c2·t² for the height t; its radius at t = 0 and its slope
    c1 / (2·r) start the fit. The axis turns to where the radius grows."""
    B = np.stack(_basis(a), 1)
    m = Q.mean(0)
    X, t = (Q - m) @ B, (Q - m) @ a
    A = np.c_[2 * X, np.ones(len(X)), t, t * t]
    s = np.linalg.lstsq(A, (X ** 2).sum(1), rcond=None)[0]
    r2 = s[2] + s[:2] @ s[:2]
    if r2 <= 0:
        raise FitError("cone: no circle across the axis at the points' middle: select one cone only")
    r0 = np.sqrt(r2)
    slope = s[3] / (2 * r0)
    if slope < 0:
        a, slope = -a, -slope
    return np.r_[m + B @ s[:2], a, r0, np.arctan(slope)]


def _placed(x, Qk, cone, ha):
    """x with its axis pointed as reported (a cone's to where the radius grows, a cylinder's along the
    hint, else with its largest component positive), the axis, the points' extent along it as P·axis,
    the middle of that extent and the axis point there."""
    a = x[3:6]
    if cone and x[7] < 0:
        a = -a
        x = np.r_[x[:3], a, x[6], -x[7]]
    elif not cone:
        a = _signed(a, ha)
        x = np.r_[x[:3], a, x[6:]]
    t = Qk @ a
    along = [float(t.min()), float(t.max())]
    at = (along[0] + along[1]) / 2
    return x, a, along, at, x[:3] + (at - x[:3] @ a) * a


def _surface(kind, P, N, idx, k, d, axis, start, allow_flat, return_used):
    cone = kind == "cone"
    dof = 6 if cone else 5
    Q, NQ, ids, n_in, step = _prepare(kind, P, idx, N)
    ha = None if axis is None else _hint(axis)
    warnings = []
    if NQ is None and (ha is None or start == "lmeds"):
        NQ = _normals(Q)
        warnings.append("no N: normals estimated from the %d nearest points" % NEIGHBOURS)
    if NQ is not None:
        sp = _spread_deg(NQ)
        if sp < FLAT_SPREAD_DEG:
            raise FitError("%s: no curvature: the normals spread %.2f deg, under %g, so no axis follows from "
                           "them: this is a plane" % (kind, sp, FLAT_SPREAD_DEG))
    resid = _surface_resid(cone)

    def first():
        if NQ is not None:
            M = np.cov(NQ.T) if cone else NQ.T @ NQ
            a = _signed(np.linalg.eigh(M)[1][:, 0], ha)
        else:
            a = ha
        return _cone_start(Q, a) if cone else _cylinder_start(Q, a)
    x0, keep0 = _start(kind, start, Q, NQ, 3 if cone else 2, _cone_hyp if cone else _cylinder_hyp, resid, first)
    last = {}
    x, keep, e, dist, rounds, w2 = _rounds(_surface_refine(kind, cone, None, last), resid, Q, x0, k, keep0)
    warnings += w2
    _curvature(kind, Q[keep], _rms(dist[keep]), dof, allow_flat, warnings)
    x, a, along, at, centre = _placed(x, Q[keep], cone, ha)
    centre_sd, r_sd, psi_sd = _surface_sd(last, centre, cone, True)
    unfixed = None
    if d is not None:
        _far(kind, 2 * x[6], d)
        unfixed = {"centre": centre, "axis": a, "r": x[6], "d": 2 * x[6], "centre_sd": centre_sd, "r_sd": r_sd,
                   "sigma": _rms(dist[keep]), "n_used": int(keep.sum())}
        x, keep, e, dist, rounds, w2 = _rounds(_surface_refine(kind, False, d / 2.0, last), resid, Q,
                                               np.r_[x[:6], d / 2.0], k, keep)
        warnings += w2
        x, a, along, at, centre = _placed(x, Q[keep], False, ha)
        centre_sd, r_sd, _ = _surface_sd(last, centre, False, False)
    u, v = _basis(a)
    W = Q[keep] - centre
    arc, _ = _arc(np.arctan2(W @ v, W @ u))
    if arc < SHORT_ARC_DEG:
        warnings.append("short arc: %.2f deg, under %g, the radius is poorly determined" % (arc, SHORT_ARC_DEG))
    res = {"kind": kind, "centre": centre, "axis": a, "centre_sd": centre_sd}
    if cone:
        psi = x[7]
        r_at = x[6] + (at - x[:3] @ a) * np.tan(psi)
        res.update(half_angle_deg=float(np.degrees(psi)), half_angle_sd_deg=psi_sd, r_at=r_at, r_sd=r_sd, at=at)
        what = ("cone half-angle %.2f deg (sd %.2g), r %.3f (sd %.2g) at %.3f along the axis (r %.3f at %.3f, "
                "%.3f at %.3f)" % (np.degrees(psi), psi_sd, r_at, r_sd, at, r_at + (along[0] - at) * np.tan(psi),
                                   along[0], r_at + (along[1] - at) * np.tan(psi), along[1]))
        if np.degrees(psi) >= APEX_MIN_DEG:
            res["apex"] = centre - a * r_at / np.tan(psi)
            what += ", apex %s" % _v(res["apex"])
    else:
        res.update(r=x[6], d=2 * x[6], r_sd=r_sd)
        what = "cylinder d %.3f (r %.3f, sd %.2g)" % (2 * x[6], x[6], r_sd)
        if unfixed is not None:
            fa = unfixed["axis"]
            w_ = centre - unfixed["centre"]
            res.update(unfixed=unfixed, shift=float(np.linalg.norm(w_ - (w_ @ fa) * fa)), shift_deg=_angle(a, fa))
            what = "cylinder d %.3f fixed (free d %.3f, axis moved %.3f and %.2f deg)" % (
                d, unfixed["d"], res["shift"], res["shift_deg"])
    res.update(arc_deg=arc, along=along)
    what += ", axis %s through %s sd %s, along %.3f..%.3f, arc %.2f deg" % (
        _v(a, "%.4f"), _v(centre), _v(centre_sd, "%.2g"), along[0], along[1], arc)
    res.update(_stats(e, dist, keep, k, rounds, n_in, step), warnings=warnings)
    res["text"] = [_line(res, what)]
    return _answer(res, ids, keep, return_used)


def cylinder(P, N, idx=None, k=3, d=None, axis=None, start=None, allow_flat=False, return_used=False):
    """Least-squares cylinder. The axis starts from the normals: all of a cylinder's normals are
    across its axis, so it is the eigenvector of the smallest eigenvalue of the sum of n·nᵀ
    [Chaperon & Goulette 2001], [Rabbani & van den Heuvel 2005]. axis= (a direction, or (point,
    direction)): only its direction is used, as the start without N and to point the reported axis;
    without N and axis= the normals are estimated from neighbouring points. The axis points along
    axis= when given, else its largest component is positive. centre: the axis point in the middle
    of `along`, the points' extent as coordinates along the axis (P·axis). d: a known diameter, as
    in circle(); then only the axis is fitted (4 degrees of freedom), and "unfixed" is the free fit
    reported the same way. centre_sd, r_sd: standard errors, sigma²·(JᵀJ)⁻¹ of the fit."""
    return _surface("cylinder", P, N, idx, k, d, axis, start, allow_flat, return_used)


def cone(P, N, idx=None, k=3, axis=None, start=None, allow_flat=False, return_used=False):
    """Least-squares cone. All of a cone's normals make one angle with its axis, so their tips lie on a
    circle of the unit sphere whose plane is across the axis [do Carmo 1976]: the start axis is the
    eigenvector of the smallest eigenvalue of the normals' covariance. The axis points where the
    radius grows; axis= is used as in cylinder(). r_at: the radius at `at` (the coordinate along the
    axis of centre, the middle of `along`); apex: where the radius is 0, given for a half-angle of
    0.5 deg or more. centre_sd, r_sd (of r_at), half_angle_sd_deg: standard errors, sigma²·(JᵀJ)⁻¹."""
    return _surface("cone", P, N, idx, k, None, axis, start, allow_flat, return_used)


# ------------------------------------------------------------------ rings

def _mz(x):
    """Modified z-scores [Iglewicz & Hoaglin 1993]; all zero when the median absolute deviation is 0."""
    med = np.median(x)
    mad = np.median(np.abs(x - med))
    return np.zeros(len(x)) if mad == 0 else 0.6745 * (x - med) / mad


def _slice(Q, c, a, ga, h, band, k, d):
    """The points within ±band of the plane across a through the axis (c, a) at h along the guess ga,
    and the circle fitted to them in that plane."""
    x = c + a * (h - c @ ga) / (a @ ga)
    ii = np.nonzero(np.abs((Q - x) @ a) <= band)[0]
    # _in, _used: indices into Q of the slice's points and of those its circle used
    s = {"at": float(h), "point": x, "n_in": len(ii), "n_used": 0, "dropped_share": 1.0 if len(ii) else 0.0,
         "dropped": None, "kept": False, "why": None, "_in": ii, "_used": ii[:0]}
    if len(ii) < RING_MIN_POINTS:
        s["why"] = "%d points, under %d" % (len(ii), RING_MIN_POINTS)
        return s
    B = np.stack(_basis(a), 1)
    try:
        f = circle((Q[ii] - x) @ B, k=k, d=d, return_used=True)
    except FitError as err:
        s["why"] = str(err)
        return s
    s.update(centre=x + B @ np.array(f["centre"]), r=f["r"], r_sd=f["r_sd"], sigma=f["sigma"], arc_deg=f["arc_deg"],
             n_used=f["n_used"], dropped_share=f["dropped_share"], dropped=f["dropped"], kept=True,
             _used=ii[f["used"]])
    return s


def rings(P, idx=None, axis=None, at=None, levels=7, band=None, k=3, d=None, passes=3, out=None):
    """Circles in slices across an axis: its position, tilt and taper.
    axis = (point, direction): the guess. Slices at the heights `at` (coordinates along the guess,
    P·direction), or at `levels` evenly spaced heights over the points' extent less 5 % at each end;
    each takes the points within ±band of a plane across the axis (band: 0.3 of the step between
    levels unless given), and a circle is fitted to them with rejection (k). A slice of fewer than 15
    points is skipped. A slice whose radius, sigma (only noisier) or largest angular gap (only
    seeing less) has a modified z-score over 3.5 against the others is dropped, so one that grazes a
    fillet or a neighbouring surface does not pull the axis, and only when it also departs by more
    than the scatter of a clean surface: its radius at least RING_R_SD (4) of its own standard errors
    from the median radius, its sigma at least RING_SIGMA_RATIO (1.5) times the median sigma, its
    covered arc at least RING_ARC_DEG (5 deg) short of the median slice's. A line through the kept
    centres (total least squares) is the new axis; the slices are cut again across it, up to
    `passes` times or until it turns less than 0.01 deg. At least 3 slices must stay.
    d: a known diameter, the slices fit centres only (no radius trend). out: a picture of every slice.
    Returns the slices (at, point: where the slice plane meets the axis it was cut across, centre,
    r, r_sd, sigma, arc_deg, n_in, n_used, dropped_share, dropped: its circle's, kept, why) and centre (the
    kept centres' mean), axis, slice_axis (the axis the reported slices were cut across), centres_rms,
    tilt_deg (to the guess), turn_deg (in the last pass), taper (radius per mm along the axis),
    half_angle_deg, radii_rms (from that trend), passes, band; n_in (the points given), n_used (those
    a kept slice's circle used), dropped_share and dropped: between_slices (in no slice),
    dropped_slices (only in slices not kept), dropped_in_slices (in a kept slice, left out by its
    circle); text: one line per slice and a last one for the axis."""
    if axis is None:
        raise FitError("rings: axis=(point, direction) is needed: the guess the first slices are cut across")
    P = np.asarray(P, float)
    Q = P if idx is None else P[idx]
    g0, ga = np.asarray(axis[0], float), _unit(axis[1])
    if at is None:
        h = Q @ ga
        pad = RING_MARGIN * (h.max() - h.min())
        hs = np.linspace(h.min() + pad, h.max() - pad, levels)
    else:
        hs = np.asarray(at, float).ravel()
    if len(hs) < 3:
        raise FitError("rings: %d levels, at least 3 needed" % len(hs))
    if band is None:
        band = RING_BAND * float(np.diff(np.sort(hs)).min())
    c, a = g0, ga
    for npass in range(1, passes + 1):
        cut = a
        sl = [_slice(Q, c, a, ga, h, band, k, d) for h in hs]
        fit = [s for s in sl if s["kept"]]
        if len(fit) >= 3:
            # (why, values, both ways, the least departure from the median that counts, per slice): with
            # a few clean slices the median absolute deviation can be tiny, and a z-score alone then
            # drops a slice 3 % noisier, or seeing 358 deg where the others see 359
            sig = np.array([s["sigma"] for s in fit])
            crit = [("its radius is off the others'", np.array([s["r"] for s in fit]), 1,
                     RING_R_SD * np.array([s["r_sd"] for s in fit]))] if d is None else []
            crit += [("noisier than the others", sig, 0, np.full(len(fit), (RING_SIGMA_RATIO - 1) * np.median(sig))),
                     ("sees less of the circle than the others", np.array([360.0 - s["arc_deg"] for s in fit]), 0,
                      np.full(len(fit), RING_ARC_DEG))]
            for why, vals, both, least in crit:
                z = _mz(vals)
                off = vals - np.median(vals)
                for s, zz, o, lo in zip(fit, z, off, least):
                    if (abs(zz) if both else zz) > RING_Z and (abs(o) if both else o) >= lo:
                        s["kept"] = False
                        s["why"] = (s["why"] + "; " if s["why"] else "") + "%s (modified z %.1f)" % (why, zz)
        kept = [s for s in sl if s["kept"]]
        if len(kept) < 3:
            raise FitError("rings: %d slices kept of %d, at least 3 needed: %s" % (
                len(kept), len(sl), "; ".join("at %.3f: %s" % (s["at"], s["why"]) for s in sl if not s["kept"])))
        C = np.array([s["centre"] for s in kept])
        cc, w, V = _pca(C)
        na = _signed(V[:, 2], ga)
        turn = _angle(a, na)
        c, a = cc, na
        if turn < RING_TURN_DEG:
            break
    t = (C - c) @ a
    res = {"kind": "rings", "centre": c, "axis": a, "slice_axis": cut,
           "centres_rms": _rms(np.linalg.norm(C - c - np.outer(t, a), axis=1)), "tilt_deg": _angle(a, ga),
           "turn_deg": turn, "passes": npass, "band": band, "taper": None, "half_angle_deg": None,
           "radii_rms": None, "k": k}
    if d is None:
        R = np.array([s["r"] for s in kept])
        slope, icpt = np.polyfit(t, R, 1)
        res.update(taper=float(slope), half_angle_deg=float(np.degrees(np.arctan(slope))),
                   radii_rms=_rms(R - (slope * t + icpt)))
    used, in_kept, in_any = (np.zeros(len(Q), bool) for _ in range(3))
    for s in sl:
        in_any[s["_in"]] = True
        if s["kept"]:
            in_kept[s["_in"]] = True
            used[s["_used"]] = True
        del s["_in"], s["_used"]
    res.update(n_in=len(Q), n_used=int(used.sum()), dropped_share=1.0 - used.sum() / len(Q),
               dropped={"between_slices": int((~in_any).sum()), "dropped_slices": int((in_any & ~in_kept).sum()),
                        "dropped_in_slices": int((in_kept & ~used).sum())})
    text = []
    for s in sl:
        line = "at %.3f: " % s["at"]
        if "centre" in s:
            line += "centre %s, r %.3f, sigma %.3f, arc %.2f deg, n %d/%d" % (
                _v(s["centre"]), s["r"], s["sigma"], s["arc_deg"], s["n_used"], s["n_in"])
        else:
            line += "n %d" % s["n_in"]
        text.append(line + ("" if s["kept"] else ", dropped: " + s["why"]))
    last = "axis %s through %s, centres rms %.3f from it, %.2f deg from the guess; " % (
        _v(a, "%.4f"), _v(c), res["centres_rms"], res["tilt_deg"])
    if d is None:
        last += "radius %+.4f mm/mm along it (half-angle %+.2f deg), radii rms %.3f from that; " % (
            res["taper"], res["half_angle_deg"], res["radii_rms"])
    last += "%d of %d slices kept, %d pass%s, last turn %.3f deg; n %d/%d (%d between slices, %d in dropped " \
            "slices, %d dropped in kept ones)" % (
                len(kept), len(sl), npass, "" if npass == 1 else "es", turn, res["n_used"], res["n_in"],
                *res["dropped"].values())
    res["slices"] = sl
    res["text"] = text + [last]
    res = _py(res)
    if out is not None:
        picture(out, Q, res)
    return res


# ------------------------------------------------------------------ pictures

def _residuals(res, Q):
    """Signed residuals of points Q against a fitted plane, circle, sphere, cylinder or cone (`res`)."""
    kind = res["kind"]
    Q = np.asarray(Q, float)
    if kind == "plane":
        return (Q - res["centre"]) @ np.asarray(res["normal"])
    if kind == "sphere":
        return np.linalg.norm(Q - res["centre"], axis=1) - res["r"]
    if kind == "circle":
        if "normal" not in res:                         # a circle fitted to x, y: the first two columns
            return np.linalg.norm(Q[:, :2] - res["centre"], axis=1) - res["r"]
        return _circle3_resid(np.r_[res["centre"], res["normal"], res["r"]], Q)[0]
    a = np.asarray(res["axis"])
    W = Q - res["centre"]
    t = W @ a
    rho = np.linalg.norm(W - np.outer(t, a), axis=1)
    if kind == "cylinder":
        return rho - res["r"]
    psi = np.radians(res["half_angle_deg"])
    return (rho - res["r_at"] - t * np.tan(psi)) * np.cos(psi)


def _nice(x):
    """A 1, 2 or 5 times a power of ten near x."""
    p = 10 ** np.floor(np.log10(x))
    return float(min((1, 2, 5, 10), key=lambda m: abs(m * p - x)) * p)


def _ring_panel(X, c, r, sigma, k, title, px=460):
    """Points X (n×2) about the circle (c, r), each drawn at r + EXAGGERATE·residual in its own direction:
    within k·sigma black, beyond it red; the circle blue; a millimetre grid about the centre."""
    from PIL import Image, ImageDraw
    D = np.asarray(X, float) - c
    rho = np.hypot(D[:, 0], D[:, 1])
    e = rho - r
    R = np.maximum(r + EXAGGERATE * e, 0.0)
    ang = np.arctan2(D[:, 1], D[:, 0])
    ext = 1.08 * max(r, float(R.max()) if len(R) else r)
    sc = (px / 2 - 8) / ext
    im = Image.new("RGB", (px, px + 40), "white")
    dr = ImageDraw.Draw(im)
    g = _nice(2 * ext / 8)
    F = pcv._font(13)
    for x in np.arange(-np.floor(ext / g) * g, ext, g):
        q = px / 2 + x * sc
        dr.line([(q, 0), (q, px)], fill=(225, 225, 225))
        dr.line([(0, px - q), (px, px - q)], fill=(225, 225, 225))
    dr.ellipse([px / 2 - r * sc, px / 2 - r * sc, px / 2 + r * sc, px / 2 + r * sc], outline=(40, 80, 220), width=2)
    U = np.clip((px / 2 + R * np.cos(ang) * sc).astype(int), 1, px - 1)
    V = np.clip((px / 2 - R * np.sin(ang) * sc).astype(int), 1, px - 1)
    bad = (np.abs(e) > k * sigma) if k > 0 else np.zeros(len(e), bool)
    arr = np.asarray(im).copy()
    for m, col in ((~bad, (0, 0, 0)), (bad, (220, 20, 60))):
        for du in (0, -1):
            for dv in (0, -1):
                arr[V[m] + dv, U[m] + du] = col
    im = Image.fromarray(arr)
    dr = ImageDraw.Draw(im)
    dr.text((4, px + 2), title, fill=(0, 0, 0), font=F)
    dr.text((4, px + 20), "grid %g mm about the centre; residuals x%g" % (g, EXAGGERATE), fill=(90, 90, 90), font=F)
    return im


def _unrolled(Q, res, e, px=1100):
    """A cylinder or cone unrolled: angle around the axis across (from the end of the largest empty
    gap), position along the axis up; colour = residual, blue -3 sigma .. red +3 sigma."""
    from PIL import Image, ImageDraw
    a = np.asarray(res["axis"])
    u, v = _basis(a)
    W = Q - res["centre"]
    phi = np.arctan2(W @ v, W @ u)
    arc, seam = _arc(phi)
    deg = np.degrees(np.mod(phi - seam, 2 * np.pi))
    t = Q @ a
    r = res["r"] if res["kind"] == "cylinder" else res["r_at"]
    t0, t1 = float(t.min()), float(t.max())
    span_u, span_v = np.radians(max(arc, 1.0)) * r, max(t1 - t0, 1e-6)
    sc = (px - 80) / max(span_u, span_v)
    Wd, H = int(span_u * sc) + 80, int(span_v * sc) + 70
    img = np.full((H, Wd, 3), 255, np.uint8)
    xs = np.clip((40 + np.radians(deg) * r * sc).astype(int), 0, Wd - 2)
    ys = np.clip((H - 40 - (t - t0) * sc).astype(int), 1, H - 1)
    s = max(res["sigma"], 1e-9)
    col = np.clip(pcv.ramp(np.clip((e + 3 * s) / (6 * s), 0, 1)), 0, 255).astype(np.uint8)
    for dx in (0, 1):
        for dy in (0, -1):
            img[ys + dy, xs + dx] = col
    im = Image.fromarray(img)
    dr = ImageDraw.Draw(im)
    F = pcv._font(13)
    for g in np.arange(0, arc + 1e-9, 30.0):
        x = 40 + np.radians(g) * r * sc
        dr.line([(x, 10), (x, H - 40)], fill=(200, 200, 200))
        dr.text((x - 8, H - 36), "%g" % g, fill=(0, 0, 0), font=F)
    gs = _nice(max(span_v / 6, 18 / sc))                 # labels at least 18 pixels apart
    for g in np.arange(np.ceil(t0 / gs) * gs, t1 + 1e-9, gs):
        y = H - 40 - (g - t0) * sc
        dr.line([(40, y), (Wd - 40, y)], fill=(200, 200, 200))
        dr.text((2, y - 7), "%g" % (g + 0.0), fill=(0, 0, 0), font=F)
    dr.text((40, H - 18), "degrees around the axis from the end of the largest empty gap; up: position along "
             "the axis; blue %.3f .. red %+.3f mm" % (-3 * s, 3 * s), fill=(0, 0, 0), font=F)
    return im


def picture(out, P, res, idx=None):
    """A picture of the residuals of the points P[idx] against a fit `res`: circle and rings — the
    points in the circle's plane about it, residuals x20; cylinder and cone — unrolled, colour =
    residual; plane and sphere — pcv.render coloured by residual (-3..+3 sigma), seen along the
    normal or from the cap."""
    from PIL import Image
    Q = np.asarray(P, float) if idx is None else np.asarray(P, float)[idx]
    kind = res["kind"]
    if kind == "rings":
        a = np.asarray(res["slice_axis"])
        B = np.stack(_basis(a), 1)
        panels = []
        for s in res["slices"]:
            x = np.asarray(s["point"])
            m = np.abs((Q - x) @ a) <= res["band"]
            if "centre" in s:
                X = (Q[m] - x) @ B
                c2 = (np.asarray(s["centre"]) - x) @ B
                t = "at %.3f: r %.3f, sigma %.3f%s" % (s["at"], s["r"], s["sigma"], "" if s["kept"] else ", DROPPED")
                panels.append(_ring_panel(X, c2, s["r"], s["sigma"], res["k"], t))
        cols = min(4, max(1, len(panels)))
        rows = -(-len(panels) // cols)
        pw, ph = (panels[0].width, panels[0].height) if panels else (460, 500)
        im = Image.new("RGB", (cols * pw, max(1, rows) * ph), "white")
        for i, p in enumerate(panels):
            im.paste(p, ((i % cols) * pw, (i // cols) * ph))
        pcv._titled(im, "Slices across the axis, each about its own circle (blue), residuals x%g; red: beyond "
                    "k sigma. " % EXAGGERATE + res["text"][-1], size=16).save(out)
        return
    e = _residuals(res, Q)
    s = max(res["sigma"], 1e-9)
    title = res["text"][0]
    if kind == "circle":
        if "normal" not in res:
            X, c2 = Q[:, :2], np.asarray(res["centre"])
        else:
            B = np.stack(_basis(np.asarray(res["normal"])), 1)
            X, c2 = (Q - res["centre"]) @ B, np.zeros(2)
        im = _ring_panel(X, c2, res["r"], s, res["k"], "", px=800)
    elif kind in ("cylinder", "cone"):
        im = _unrolled(Q, res, e)
    else:
        n = np.asarray(res["normal"] if kind == "plane" else _unit(np.asarray(res["cap_top"]) - res["centre"]))
        view = (np.degrees(np.arctan2(n[1], n[0])), np.degrees(np.arcsin(np.clip(n[2], -1, 1))))
        # render draws one pixel per point: drawn at a little over the points' spacing it leaves no
        # gaps; then its 30-pixel margins and colour label are cut off and the image enlarged
        r_, u_, _ = pcv.view_basis(*view)
        ext = np.ptp(Q @ np.stack([r_, u_], 1), axis=0)
        inner = int(np.clip(0.8 * ext.max() / np.sqrt(max(ext[0] * ext[1], 1e-12) / len(Q)), 40, 940))
        pcv.render(out, Q, None, view=view, px=inner + 60, values=e, lo=-3 * s, hi=3 * s)
        im = Image.open(out).convert("RGB")
        im = im.crop((28, 28, im.width - 28, im.height - 28))
        f = max(1, 900 // inner)
        im = im.resize((im.width * f, im.height * f), Image.NEAREST)
        title += "; colour: residual, blue %.3f .. red %+.3f mm" % (-3 * s, 3 * s)
    pcv._titled(im, title, size=16).save(out)
