"""pcqa — check a scan before modelling it, in one call: its noise, a CAD export or a scan, its open
edges and the circles of the round ones, and the skew of faces that should be parallel.

    import sys; sys.path.insert(0, r"<skill>/scripts"); import json, pcv, pcqa
    P, N, T = pcv.read_ply("part.ply")
    res = pcqa.check(P, N, planes=json.load(open("planes.json")), out="qa.png")
    V, F, VN = pcv.read_mesh("scan.stl")
    res = pcqa.check(V=V, F=F, axes=(2,))       # res["text"]: one line per element; the rest: numbers

    python pcqa.py part.ply [--planes planes.json] [--axis z] [--out qa.png]   # prints text, writes part.qa.json

The answer is a dict of numbers, lists and strings (it goes to JSON as is): scatter, source,
source_evidence, edges, parallel, warnings, text. A bad input raises pcfit.FitError. The same
input gives the same answer to the bit: the points sampled are drawn with a fixed seed.

numpy and scipy; Pillow only for the picture.
"""
import argparse
import itertools
import json
import os
import re
import sys

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, minimum_spanning_tree
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcfit
import pcv
from pcfit import FitError, _v

SAMPLE = 5000                   # points the scatter is measured at
SEED = 0
SCATTER_MIN_MM = 0.5            # the scatter radius: max(this, SCATTER_STEPS cloud steps) unless given
SCATTER_STEPS = 4
PLANE_MIN_POINTS = 4            # a plane through 3 points leaves no residual to measure
CAD_SHARE = 0.2                 # a mesh with this share of internal edges between coplanar triangles is a CAD export
CAD_ULPS = 4                    # coplanar: within this many units 2^-23 of the coordinates' size
CAD_SCATTER_MM = 1e-4           # a cloud with a median scatter under this is a CAD export
GAP_DEG = 100.0                 # a cloud point whose neighbours leave an empty angle over this is on an open edge
EDGE_NEIGHBOURS = 64            # the angle is taken over at most this many nearest points within the scatter radius
CHUNK = 100_000                 # points per block of the open-edge test, so its arrays stay small
LOOP_MIN_POINTS = 3             # fewer linked points enclose nothing: a speck, not a loop
CHAIN_MIN_EDGES = 3             # a mesh's open piece of fewer edges is a speck: counted, not listed
CIRCLE_MIN_POINTS = 4           # a circle through 3 points leaves no residual: no test of roundness
ROUND_NOISE, ROUND_SHARE = 3.0, 0.06  # round: the rms in the circle's plane within max(3·scatter, 0.06·r)
ROUND_ARC_DEG = 180.0           # and it goes round the circle's centre: no empty angle about it of 180 deg or more
LONGEST, ROUND = 5, 10          # loops listed: the longest, and the longest round ones
CELLS = 1_000_000               # cell centres per block of a mesh's height maps, so its arrays stay small
BAND_NOISE, BAND_SHARE = 3.0, 0.05    # the main thickness's cells: within ±max(3·scatter, 5 % of it)
REJECT = 2.5                    # cells beyond this many robust sigmas of a plane are dropped
MAX_ROUNDS = 20                 # a rejection that keeps changing stops here
SKEW_DEG = 0.3                  # faces this far from parallel are the scan or its alignment, or a real wedge
NOISY_MM = 0.1                  # 3·scatter over this, the injection-moulding tolerance: the scan is noisy


# ------------------------------------------------------------------ scatter

def _scatter(X, tree, radius):
    """The plane through the points within `radius` of each sampled point and the rms off it, the
    root of the smallest eigenvalue of their covariance [Hoppe 1992], [Pauly, Gross & Kobbelt 2002].
    The radius is in mm, not a count of neighbours: the number depends on the neighbourhood, so the
    answer names it. Returns the summary, the sampled indices with a plane and their scatter."""
    n = len(X)
    sample = np.sort(np.random.default_rng(SEED).choice(n, SAMPLE, replace=False)) if n > SAMPLE else np.arange(n)
    step = float(np.median(tree.query(X[sample], 2)[0][:, 1]))
    r = max(SCATTER_MIN_MM, SCATTER_STEPS * step) if radius is None else float(radius)
    nb = tree.query_ball_point(X[sample], r, workers=-1)
    cnt = np.array([len(x) for x in nb])
    owner = np.repeat(np.arange(len(sample)), cnt)
    D = X[np.fromiter(itertools.chain.from_iterable(nb), np.int64, cnt.sum())] - X[sample][owner]
    m = np.stack([np.bincount(owner, D[:, i], len(sample)) for i in range(3)], 1) / cnt[:, None]
    C = np.array([[np.bincount(owner, D[:, i] * D[:, j], len(sample)) for j in range(3)] for i in range(3)])
    C = C.transpose(2, 0, 1) / cnt[:, None, None] - m[:, :, None] * m[:, None, :]
    s = np.sqrt(np.maximum(np.linalg.eigvalsh(C)[:, 0], 0.0))
    use = cnt >= PLANE_MIN_POINTS
    few = int((~use).sum())
    res = {"median": float(np.median(s[use])), "p90": float(np.percentile(s[use], 90)), "radius": r,
           "neighbours": float(np.median(cnt[use])), "plane_sigma": None,
           "sampled": {"n_in": n, "n_used": int(use.sum()), "dropped_share": 1.0 - use.sum() / n,
                       "reason": ("%d points picked at random (seed %d)" % (SAMPLE, SEED) if n > SAMPLE
                                  else "all %d points" % n) + (
                           ", %d of them with under %d points within the radius" % (few, PLANE_MIN_POINTS)
                           if few else "")}}
    return res, sample[use], s[use]


# ------------------------------------------------------------------ source

def _halfedges(F, m):
    """Each triangle's three edges (corner a to b, c the corner opposite), grouped: the order that
    puts equal edges next to each other, where each group starts, and the group of each."""
    a, b, c = F.ravel(), F[:, [1, 2, 0]].ravel(), F[:, [2, 0, 1]].ravel()
    key = np.minimum(a, b) * m + np.maximum(a, b)
    o = np.argsort(key, kind="stable")
    first = np.r_[True, key[o][1:] != key[o][:-1]]
    grp = np.cumsum(first) - 1
    return a, b, c, o, first, np.bincount(grp)[grp]


def _source_mesh(V, he):
    """The share of internal edges whose two triangles lie in one plane to float32 rounding
    [IEEE 754]. With A, B the edge, C and D the far corners and h_C, h_D their distances from AB,
    6·volume = AB·(AC × AD) = |AB|·h_C·h_D·sin(the angle off flat); a rounding error e of C tilts
    the plane about AB by e/h_C and moves D off it by e·h_D/h_C, and the same the other way, so
    coplanar is |AB·(AC × AD)| ≤ k·e·(|AB × AC| + |AB × AD|): a test that holds for the long thin
    triangles of a CAD export too, where the distance of D from the plane through A, B, C would not."""
    a, b, c, o, first, cnt = he
    i = o[first & (cnt == 2)]
    j = o[np.flatnonzero(first & (cnt == 2)) + 1]
    A, B, C, D = V[a[i]], V[b[i]], V[c[i]], V[c[j]]
    AB = B - A
    vol = np.abs(np.einsum("ij,ij->i", AB, np.cross(C - A, D - A)))
    e = CAD_ULPS * 2.0 ** -23 * np.abs(np.stack([A, B, C, D])).max((0, 2))
    flat = vol <= e * (np.linalg.norm(np.cross(AB, C - A), axis=1) + np.linalg.norm(np.cross(AB, D - A), axis=1))
    share = float(flat.sum() / max(len(i), 1))
    return ("cad" if share >= CAD_SHARE else "scan"), {
        "coplanar_share": share, "internal_edges": int(len(i)), "coplanar_edges": int(flat.sum()),
        "threshold": CAD_SHARE}


# ------------------------------------------------------------------ open edges

def _groups(lab, k):
    """The indices of each label 0..k-1."""
    return np.split(np.argsort(lab, kind="stable"), np.cumsum(np.bincount(lab, minlength=k))[:-1])


def _mesh_loops(V, he):
    """Edges with one triangle, linked at shared vertices [Botsch et al. 2010]. A linked piece is
    closed when each of its vertices ends exactly two of its edges, a rim; else it is an open chain
    (a vertex of one edge) or a branching (of three or more), which a mesh that is not manifold
    leaves where its edges have three triangles: a piece of CHAIN_MIN_EDGES edges or more is kept,
    marked open, a shorter one is a speck. A piece that does not branch, a rim or an open chain (a
    rim short of an edge that lies on three triangles, a ragged rim going round more than once), may
    get a circle; a branching may not. Returns the pieces kept, each its points (its vertices and the
    middles of its edges, so a square of four vertices is not a circle), its count of edges, its
    length (the sum of its edges), whether it is closed and whether it may get a circle; the count of
    specks and their length."""
    a, b, c, o, first, cnt = he
    h = o[cnt == 1]
    if len(h) == 0:
        return [], 0, 0.0
    ends = np.unique(np.r_[a[h], b[h]])
    ia, ib = np.searchsorted(ends, a[h]), np.searchsorted(ends, b[h])
    k, lab = connected_components(coo_matrix((np.ones(len(h)), (ia, ib)), shape=(len(ends), len(ends))),
                                  directed=False)
    deg = np.bincount(np.r_[ia, ib], minlength=len(ends))
    rim, branched = np.bincount(lab, deg != 2, k) == 0, np.bincount(lab, deg > 2, k) > 0
    el = lab[ia]
    length = np.bincount(el, np.linalg.norm(V[a[h]] - V[b[h]], axis=1), k)
    kept = np.bincount(el, minlength=k) >= CHAIN_MIN_EDGES
    mid = (V[a[h]] + V[b[h]]) / 2
    return ([(np.r_[V[ends[vq]], mid[eq]], len(eq), float(length[q]), bool(rim[q]), not branched[q])
             for q, (vq, eq) in enumerate(zip(_groups(lab, k), _groups(el, k))) if kept[q]],
            int(k - kept.sum()), float(length[~kept].sum()))


def _cloud_loops(P, N, tree, radius):
    """Points on an open edge by the angle criterion [Bendels, Schnabel & Klein 2006]: the
    neighbours within the scatter radius (at most EDGE_NEIGHBOURS nearest), projected on the
    point's tangent plane, leave an empty angle over GAP_DEG around it. N gives the plane, else the
    principal axes of the nearest points do [Hoppe 1992]. Those points are linked to their
    neighbours on the edge; a linked piece is a loop, its length the length of its minimum spanning
    tree (more than the rim's where the rim is ragged), closed or not unknown (None), each one that
    may get a circle. Returns the loops and the count of specks, pieces under LOOP_MIN_POINTS points."""
    N = pcfit._normals(P) if N is None else N
    k = min(EDGE_NEIGHBOURS, len(P) - 1)
    on = np.zeros(len(P), bool)
    for s in range(0, len(P), CHUNK):
        Q, n = P[s:s + CHUNK], N[s:s + CHUNK]
        d, j = tree.query(Q, k + 1, distance_upper_bound=radius, workers=-1)
        ok = np.isfinite(d) & (d > 0)
        D = P[np.where(ok, j, 0)] - Q[:, None]
        e1 = np.cross(n, np.eye(3)[np.argmin(np.abs(n), 1)])
        e1 /= np.linalg.norm(e1, axis=1)[:, None]
        e2 = np.cross(n, e1)
        ang = np.sort(np.where(ok, np.arctan2(np.einsum("nkj,nj->nk", D, e2), np.einsum("nkj,nj->nk", D, e1)),
                               np.inf), 1)
        cnt = ok.sum(1)
        last = ang[np.arange(len(ang)), np.maximum(cnt - 1, 0)]
        with np.errstate(invalid="ignore"):                # inf - inf past the last neighbour: no gap
            inner = np.nan_to_num(np.diff(ang, axis=1), nan=0.0, posinf=0.0).max(1)
            gap = np.maximum(inner, np.where(cnt > 0, ang[:, 0] + 2 * np.pi - last, 2 * np.pi))
        on[s:s + CHUNK] = gap > np.radians(GAP_DEG)
    idx = np.flatnonzero(on)
    if len(idx) == 0:
        return [], 0
    d, j = (x.reshape(len(idx), -1) for x in cKDTree(P[idx]).query(P[idx], min(k + 1, len(idx)),
                                                                     distance_upper_bound=radius))
    ok = np.isfinite(d) & (d > 0)
    G = coo_matrix((d[ok], (np.repeat(np.arange(len(idx)), ok.sum(1)), j[ok])), shape=(len(idx),) * 2).tocsr()
    k, lab = connected_components(G, directed=False)
    T = minimum_spanning_tree(G).tocoo()
    length = np.bincount(lab[T.row], T.data, k)
    loops = [(P[idx[g]], len(g), float(length[q]), None, True) for q, g in enumerate(_groups(lab, k))]
    return [lp for lp in loops if lp[1] >= LOOP_MIN_POINTS], sum(lp[1] < LOOP_MIN_POINTS for lp in loops)


def _edges(loops, specks, rest, noise):
    """The loops and open chains by length; the longest LONGEST listed, and the longest ROUND round
    ones of those that may get a circle (a rim, a cloud's loop, a mesh's unbranched chain; not a
    branching): a circle in 3D (pcfit.circle on all of the loop's points)
    whose rms in its own plane, of the radial residuals of the points projected onto it, is within
    max(ROUND_NOISE·scatter, ROUND_SHARE·r), and which the loop goes round, its points leaving no
    empty angle of ROUND_ARC_DEG about its centre (the centre inside the loop: a near-straight loop
    fits a huge circle within 6 % of its radius). The spread along the circle's axis is not counted:
    a scanner that saw part of the way into a bore leaves its edge ragged along the bore, round
    across it. The length is of all: loops, chains and `rest`, the specks' edges."""
    order = sorted(range(len(loops)), key=lambda q: -loops[q][2])
    listed, rounds = {}, 0
    for rank, q in enumerate(order):
        Q, n, length, closed, ring = loops[q]
        circle = None
        if ring and rounds < ROUND and len(Q) >= CIRCLE_MIN_POINTS:
            try:
                f = pcfit.circle(Q, k=0)
                rms = float(np.sqrt(np.mean(pcfit._residuals(f, Q) ** 2)))
                if rms <= max(ROUND_NOISE * noise, ROUND_SHARE * f["r"]) and f["arc_deg"] > 360 - ROUND_ARC_DEG:
                    circle = {k: f[k] for k in ("centre", "normal", "d", "r", "arc_deg")}
                    circle["rms"] = rms
                    rounds += 1
            except FitError:
                pass
        if rank < LONGEST or circle is not None:
            listed[rank] = {"id": "e%d" % rank, "length": length, "n": n, "closed": closed, "centre": Q.mean(0),
                            "min": Q.min(0), "max": Q.max(0), "size": np.ptp(Q, 0), "circle": circle, "_points": Q}
    return {"count": sum(lp[3] is not False for lp in loops), "chains": sum(lp[3] is False for lp in loops),
            "length": float(sum(lp[2] for lp in loops) + rest), "specks": specks,
            "loops": [listed[q] for q in sorted(listed)]}


# ------------------------------------------------------------------ parallel faces

def _mesh_maps(V, F, a, b, ax, u0, v0, pix, top, bot):
    """The highest and lowest crossing of the triangles at each cell centre along axis ax. Each
    triangle is walked along the grid's rows: on a row, the centres from where its edges cross the
    row to where they leave it, one more each side for rounding, are tested by their barycentric
    coordinates. The work follows the cells a triangle covers, not its bounding box: a long thin
    triangle across the grid covers a sliver of its box. The centres go in blocks of CELLS."""
    T = V[F]
    U, W, H = T[..., a], T[..., b], T[..., ax]
    du1, dv1, du2, dv2 = U[:, 1] - U[:, 0], W[:, 1] - W[:, 0], U[:, 2] - U[:, 0], W[:, 2] - W[:, 0]
    dh1, dh2, det = H[:, 1] - H[:, 0], H[:, 2] - H[:, 0], du1 * dv2 - du2 * dv1
    j0 = np.ceil((W.min(1) - v0) / pix - 0.5).astype(np.int64)
    nj = np.maximum(np.floor((W.max(1) - v0) / pix - 0.5).astype(np.int64) - j0 + 1, 0)
    t = np.repeat(np.arange(len(F)), nj)                    # one row per (triangle, grid row it spans)
    j = j0[t] + np.arange(len(t)) - np.repeat(np.cumsum(nj) - nj, nj)
    vc = v0 + (j + 0.5) * pix
    lo, hi = np.full(len(t), np.inf), np.full(len(t), -np.inf)
    for p, q in ((0, 1), (1, 2), (2, 0)):       # an edge along the row crosses it at 0/0: skipped, its ends are the others'
        wp, wq, up, uq = W[t, p], W[t, q], U[t, p], U[t, q]
        on = (np.minimum(wp, wq) <= vc) & (vc <= np.maximum(wp, wq)) & (wp != wq)
        with np.errstate(invalid="ignore", divide="ignore"):
            x = up + (vc - wp) / (wq - wp) * (uq - up)
        lo, hi = np.where(on, np.minimum(lo, x), lo), np.where(on, np.maximum(hi, x), hi)
    cross = np.isfinite(lo)
    lo, hi = np.where(cross, lo, u0), np.where(cross, hi, u0)
    i0 = (np.ceil((lo - u0) / pix - 0.5) - 1).astype(np.int64)  # a centre past the grid's end is outside every triangle
    i1 = (np.floor((hi - u0) / pix - 0.5) + 1).astype(np.int64)
    ni = np.where(cross, np.maximum(i1 - i0 + 1, 0), 0)
    end = np.cumsum(ni)
    cut = np.r_[0, np.searchsorted(end, np.arange(CELLS, end[-1] if len(end) else 0, CELLS), "right"), len(ni)]
    for r0, r1 in zip(cut[:-1], cut[1:]):
        n = ni[r0:r1]
        r = np.repeat(np.arange(r0, r1), n)
        i = i0[r] + np.arange(len(r)) - np.repeat(np.cumsum(n) - n, n)
        f = t[r]
        cu, cv = u0 + (i + 0.5) * pix - U[f, 0], vc[r] - W[f, 0]
        with np.errstate(invalid="ignore", divide="ignore"):    # a triangle seen edge-on: det 0, never inside
            l1, l2 = (cu * dv2[f] - du2[f] * cv) / det[f], (du1[f] * cv - cu * dv1[f]) / det[f]
            m = (l1 >= 0) & (l2 >= 0) & (l1 + l2 <= 1)
        h = H[f[m], 0] + l1[m] * dh1[f[m]] + l2[m] * dh2[f[m]]
        np.maximum.at(top, (j[r[m]], i[m]), h)
        np.minimum.at(bot, (j[r[m]], i[m]), h)


def _robust_plane(u, v, h):
    """h = c0 + c1·(u - ū) + c2·(v - v̄) by least squares, dropping points beyond REJECT robust
    sigmas (1.4826·median absolute deviation) until the set holds [Rousseeuw & Leroy 1987]."""
    A = np.c_[np.ones_like(u), u - u.mean(), v - v.mean()]
    keep = np.ones(len(h), bool)
    for _ in range(MAX_ROUNDS):
        c = np.linalg.lstsq(A[keep], h[keep], rcond=None)[0]
        e = h - A @ c
        dev = np.abs(e - np.median(e))
        new = dev <= REJECT * 1.4826 * np.median(dev)
        if (new == keep).all():
            break
        keep = new
    return c, keep, A


def _parallel(X, F, ax, pix, noise):
    """Two height maps across axis ax on a pix grid, the first surface met from +ax (the highest
    point in a cell, or the highest crossing of a triangle at its centre) and from -ax, and the
    thickness of each cell between them. The main thickness is the mode: the thickness whose band
    ±max(BAND_NOISE·scatter, BAND_SHARE·thickness) holds the most cells, a histogram whose bin is
    the band itself. Over that band's cells a robust plane t(u, v) gives the skew, arctan|∇t|, the
    way the part thickens and its thickness from end to end; the two faces get a plane each."""
    a, b = [k for k in range(3) if k != ax]
    u0, v0 = X[:, a].min(), X[:, b].min()
    nu, nv = int((X[:, a].max() - u0) / pix) + 1, int((X[:, b].max() - v0) / pix) + 1
    top, bot = np.full((nv, nu), -np.inf), np.full((nv, nu), np.inf)
    if F is None:
        iu, iv = ((X[:, a] - u0) / pix).astype(np.int64), ((X[:, b] - v0) / pix).astype(np.int64)
        np.maximum.at(top, (iv, iu), X[:, ax])
        np.minimum.at(bot, (iv, iu), X[:, ax])
    else:
        _mesh_maps(X, F, a, b, ax, u0, v0, pix, top, bot)
    jv, ju = np.nonzero(np.isfinite(top))
    if len(jv) == 0:
        raise FitError("check: no triangle crosses a line along %s: a flat mesh seen edge-on; leave %s out of axes"
                       % ("xyz"[ax], "xyz"[ax]))
    uu, vv = u0 + (ju + 0.5) * pix, v0 + (jv + 0.5) * pix
    hi, lo = top[jv, ju], bot[jv, ju]
    t = hi - lo
    ts = np.sort(t)
    tol = np.maximum(BAND_NOISE * noise, BAND_SHARE * ts)
    lo_, hi_ = np.searchsorted(ts, ts - tol, "left"), np.searchsorted(ts, ts + tol, "right")
    i = int(np.argmax(hi_ - lo_))
    mode = float(np.median(ts[lo_[i]:hi_[i]]))         # the fullest band's own middle, not the edge of a wide one
    half = max(BAND_NOISE * noise, BAND_SHARE * mode)
    band = np.abs(t - mode) <= half
    c, keep, A = _robust_plane(uu[band], vv[band], t[band])
    g = np.hypot(c[1], c[2])
    along = A[keep] @ c
    tk = t[band][keep]
    faces = {}
    for name, hh in (("+", hi), ("-", lo)):
        cf = _robust_plane(uu[band][keep], vv[band][keep], hh[band][keep])[0]
        faces[name + "xyz"[ax]] = float(np.degrees(np.arctan(np.hypot(cf[1], cf[2]))))
    p5, p50, p95 = np.percentile(tk, [5, 50, 95])
    return {"thickness": mode, "band": (mode - half, mode + half), "skew_deg": float(np.degrees(np.arctan(g))),
            "direction": (c[1] * np.eye(3)[a] + c[2] * np.eye(3)[b]) / g if g > 0 else np.zeros(3),
            "from": float(along.min()), "to": float(along.max()), "faces": faces,
            "p5": float(p5), "p50": float(p50), "p95": float(p95),
            "cells": {"n_in": len(t), "n_used": int(keep.sum()), "dropped_share": 1.0 - keep.sum() / len(t),
                      "dropped": {"off_band": int((~band).sum()), "outliers": int((~keep).sum())},
                      "reason": "off the main thickness's band, or beyond %g robust sigmas of its plane" % REJECT}}


def _plane_pairs(planes):
    """The angle between the normals of each pair of planes of one family (pcv.plane_families) that
    face opposite ways; ids are positions in `planes`."""
    out = []
    for f in pcv.plane_families(planes):
        for i, j in itertools.combinations(sorted(f["ids"]), 2):
            if f["facing"][i] != f["facing"][j]:
                ni, nj = (np.asarray(planes[q]["n"], float) / np.linalg.norm(planes[q]["n"]) for q in (i, j))
                out.append({"planes": [i, j], "angle_deg": float(np.degrees(np.arccos(min(1.0, abs(ni @ nj)))))})
    return out


# ------------------------------------------------------------------ the check

def check(P=None, N=None, V=None, F=None, axes=(0, 1, 2), planes=None, pix=0.25, scatter_radius=None, out=None):
    """Check a cloud (P, n×3 mm in the part's frame, with its outward normals N or None) or a mesh
    (V, F) before modelling it. Choosing the points (a crop to the part) is the caller's.
    scatter: at SAMPLE points picked with a fixed seed (from V for a mesh), the rms off the plane
    through the points within scatter_radius mm, by default the larger of 0.5 mm and 4 spacings, a
    spacing being the median distance to the nearest point: median, p90, radius, neighbours (their
    median count), sampled (n_in, n_used, dropped_share, reason); plane_sigma, the rms of the largest
    of `planes` (`pcl planes --json` records), which measures the waviness of a face, not the fine
    scatter.
    source: "cad" or "scan"; source_evidence says by what: for a mesh the share of internal edges
    whose two triangles are coplanar to float32 rounding (CAD at CAD_SHARE or more: a CAD
    triangulation splits a flat face into exactly flat triangles), for a cloud the median scatter
    (CAD under CAD_SCATTER_MM).
    edges: open edges (a mesh's edges with one triangle; a cloud's points by the angle criterion)
    linked into pieces: count (the loops: a mesh's closed ones, a cloud's pieces of LOOP_MIN_POINTS
    points or more), chains (a mesh's open chains and branchings of CHAIN_MIN_EDGES edges or more),
    specks (shorter pieces, counted only), length (a mesh's open edges all, a cloud's loops) and the
    loops listed: the LONGEST longest loops and chains and up to ROUND round ones (loops and
    unbranched chains), each with id (e<rank by length>), length, n (its points, or a mesh piece's
    edges), closed (None for a cloud), centre, min, max, size and circle (centre, normal, d, r, rms in
    its plane, arc_deg) or None.
    parallel: per axis of `axes` ("x", "y", "z"): thickness (the mode), band, skew_deg, direction
    (the unit vector it thickens along), from and to (its plane's thickness over the cells used),
    faces (each face's own slope, degrees), p5/p50/p95 of the thickness, cells (n_in, n_used,
    dropped_share, dropped, reason); with `planes`, "planes": the angles between opposite faces.
    warnings: plain phrases; text: one line per element. out: a picture, the points coloured by
    the scatter of the nearest sampled point, the listed loops drawn over it."""
    mesh = V is not None or F is not None
    if mesh == (P is not None) or (mesh and (V is None or F is None)):
        raise FitError("check: give a cloud P (N optional) or a mesh V and F, one of the two")
    X = np.asarray(V if mesh else P, float)
    if X.ndim != 2 or X.shape[1] != 3 or len(X) < PLANE_MIN_POINTS:
        raise FitError("check: the points are %s, n×3 with n >= %d is needed" % (X.shape, PLANE_MIN_POINTS))
    if mesh:
        F = np.asarray(F, np.int64)
        if F.ndim != 2 or F.shape[1] != 3 or len(F) == 0:
            raise FitError("check: the triangles are %s, k×3 vertex indices are needed" % (F.shape,))
    tree = cKDTree(X)
    sc, sample, noise = _scatter(X, tree, scatter_radius)
    text = ["scatter: median %.3f mm, p90 %.3f mm: rms off the plane through the points within %.3f mm "
            "(median %d of them) at %d of %d points (%s)" % (
                sc["median"], sc["p90"], sc["radius"], sc["neighbours"], sc["sampled"]["n_used"], len(X),
                sc["sampled"]["reason"])]
    if planes:
        big = max(range(len(planes)), key=lambda q: planes[q]["area"])
        sc["plane_sigma"] = float(planes[big]["rms"])
        text[0] += "; the largest plane (%d, %.1f mm2): sigma %.3f mm" % (big, planes[big]["area"], sc["plane_sigma"])
    if mesh:
        he = _halfedges(F, len(X))
        source, ev = _source_mesh(X, he)
        text.append("source: %s: %.1f %% of %d internal edges join two triangles in one plane to float32 "
                    "rounding; %d %% or more is a CAD export" % (
                        source, 100 * ev["coplanar_share"], ev["internal_edges"], 100 * CAD_SHARE))
        loops, specks, rest = _mesh_loops(X, he)
    else:
        source = "cad" if sc["median"] < CAD_SCATTER_MM else "scan"
        ev = {"median_scatter": sc["median"], "threshold": CAD_SCATTER_MM}
        text.append("source: %s: median scatter %.3f mm; under %g mm is a CAD export" % (
            source, sc["median"], CAD_SCATTER_MM))
        loops, specks = _cloud_loops(X, None if N is None else np.asarray(N, float), tree, sc["radius"])
        rest = 0.0                                          # a cloud's specks are stray points, not edges
    edges = _edges(loops, specks, rest, sc["median"])
    if mesh:
        text.append("edges: %.3f mm of open edges in all: %d closed loops, %d open chains and branchings of %d "
                    "edges or more (where the mesh is not manifold), %d pieces of fewer" % (
                        edges["length"], edges["count"], edges["chains"], CHAIN_MIN_EDGES, specks))
    else:
        text.append("edges: %d open loops, %.3f mm in all%s" % (
            edges["count"], edges["length"],
            ", %d specks of under %d points left out" % (specks, LOOP_MIN_POINTS) if specks else ""))
    for lp in edges["loops"]:
        line = "%s: %.3f mm, n %d%s, centre %s, size %s" % (lp["id"], lp["length"], lp["n"],
                                                           ", not closed" if lp["closed"] is False else "",
                                                           _v(lp["centre"]), _v(lp["size"]))
        ci = lp["circle"]
        if ci is not None:
            line += ", circle d %.3f centre %s normal %s rms %.3f" % (ci["d"], _v(ci["centre"]),
                                                                    _v(ci["normal"], "%.4f"), ci["rms"])
        text.append(line)
    parallel = {}
    for ax in axes:
        p = parallel["xyz"[ax]] = _parallel(X, F if mesh else None, ax, pix, sc["median"])
        text.append("across %s: thickness %.3f mm (band %.3f..%.3f), skew %.2f deg thickening towards %s, "
                    "%.3f..%.3f mm end to end; faces' own slopes %s; thickness p5/p50/p95 %.3f/%.3f/%.3f; "
                    "%d of %d cells used (%d off the band, %d beyond %g robust sigmas)" % (
                        "xyz"[ax], p["thickness"], *p["band"], p["skew_deg"], _v(p["direction"]), p["from"], p["to"],
                        ", ".join("%s %.2f deg" % kv for kv in p["faces"].items()), p["p5"], p["p50"], p["p95"],
                        p["cells"]["n_used"], p["cells"]["n_in"], *p["cells"]["dropped"].values(), REJECT))
    if planes:
        parallel["planes"] = _plane_pairs(planes)
        text += ["planes %d and %d: normals %.2f deg apart" % (*pp["planes"], pp["angle_deg"])
                 for pp in parallel["planes"]]
    warnings = []
    if source == "scan" and 3 * sc["median"] > NOISY_MM:  # a CAD export's scatter is its fillets' curvature, not noise
        warnings.append("noisy: 3 x median scatter is %.3f mm, over %g mm (the injection-moulding tolerance): "
                        "finer detail is not to be trusted" % (3 * sc["median"], NOISY_MM))
    if edges["count"] or edges["chains"] or mesh and edges["specks"]:
        more = ", %d open chains, %d pieces of under %d edges" % (edges["chains"], specks, CHAIN_MIN_EDGES)
        warnings.append("open edges: %.3f mm in all, %d loops%s: missing data, not holes; through or blind only "
                        "where both ends are seen" % (edges["length"], edges["count"], more if mesh else ""))
    elif source == "scan":                                  # a mesh with no edge of one triangle; a cloud with no loop
        warnings.append("no open edges: the mesh was closed when stitched; whether holes go through cannot be "
                        "told from it")
    for k, p in parallel.items():
        if k != "planes" and p["skew_deg"] >= SKEW_DEG:
            warnings.append("faces across %s diverge by %.2f deg: a merge or alignment error, or a real wedge; "
                            "decide before modelling" % (k, p["skew_deg"]))
    text += ["warning: " + w for w in warnings]
    if out is not None:
        _picture(out, X, None if mesh or N is None else np.asarray(N, float), sample, noise, edges, sc["p90"])
    for lp in edges["loops"]:
        del lp["_points"]
    return pcfit._py({"scatter": sc, "source": source, "source_evidence": ev, "edges": edges,
                      "parallel": parallel, "warnings": warnings, "text": text})


def _picture(out, X, N, sample, noise, edges, hi):
    """pcv.render coloured by the scatter of each point's nearest sampled point (blue 0 .. red p90),
    the listed loops' points in magenta with their ids."""
    from PIL import Image, ImageDraw
    near = cKDTree(X[sample]).query(X, workers=-1)[1]
    proj = pcv.render(out, X, N, values=noise[near], lo=0.0, hi=max(hi, 1e-9))
    im = Image.open(out).convert("RGB")
    dr = ImageDraw.Draw(im)
    F = pcv._font(16)
    for lp in edges["loops"]:
        for u, v in proj(lp["_points"]):
            dr.ellipse([u - 2, v - 2, u + 2, v + 2], fill=(220, 0, 220))
        u, v = proj(lp["centre"])[0]
        dr.text((u + 6, v - 8), lp["id"], fill=(120, 0, 120), font=F)
    pcv._titled(im, "Scatter of the points, blue 0 .. red %.3f mm (p90); magenta: open edges e0.. (the longest "
                    "and the round ones)" % hi, size=16).save(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a scan before modelling it: noise, CAD export or scan, open "
                                             "edges, skew of faces that should be parallel.")
    ap.add_argument("file", help="a cloud (PLY of points) or a mesh (binary STL, PLY with faces)")
    ap.add_argument("--planes", help="the planes, `pcl planes --json` output")
    ap.add_argument("--axis", default="xyz", help="the axes across which faces should be parallel: z, xz, ...")
    ap.add_argument("--out", help="a picture of the scatter and the open edges")
    a = ap.parse_args(argv)
    head = open(a.file, "rb").read(65536)
    if not head.startswith(b"ply") or re.search(rb"\nelement face [1-9]", head):
        V, F, _ = pcv.read_mesh(a.file)
        kw = {"V": V, "F": F}
    else:
        P, N, _ = pcv.read_ply(a.file)
        kw = {"P": P, "N": N}
    res = check(**kw, axes=tuple("xyz".index(c) for c in a.axis),
                planes=json.load(open(a.planes)) if a.planes else None, out=a.out)
    path = os.path.splitext(a.file)[0] + ".qa.json"
    with open(path, "w") as f:
        json.dump(res, f, indent=1)
    print("\n".join(res["text"] + ["written: " + path]))


if __name__ == "__main__":
    main()
