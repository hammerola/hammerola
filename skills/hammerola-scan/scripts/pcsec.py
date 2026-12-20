"""pcsec — sections of a scan as numbers: the chains a plane cuts from a cloud or a mesh, a profile as
lines and arcs, a stack of slices with the taper and tilt of each feature through it, and the outline
of a face or a view as one circle or as lines and arcs with the corners they round.

    import sys; sys.path.insert(0, r"<skill>/scripts"); import pcv, pcsec
    P, N, T = pcv.read_ply("part.ply")
    res = pcsec.slice_cloud(P, N, axis=2, value=8.0)            # chains of the layer |z - 8| <= 0.075
    V, F, VN = pcv.read_mesh("scan.stl")
    res = pcsec.slice_mesh(V, F, axis=2, value=8.0)             # chains where the triangles cross z = 8
    ch = max(res["chains"], key=lambda c: c["length"])          # or box= to the contour you read
    pr = pcsec.primitives(ch["uv"], closed=ch["closed"], plane=res["plane"])   # lines, arcs, corners, fillets
    st = pcsec.slices(P, N, axis=2, offsets=range(4, 13), primitives="brief")  # features and their trends
    pcsec.picture("sec.png", res, P)                            # the chains, their pieces, labelled
    mask, grid = pcsec.view_mask(P, N, axis=2, side=-1, band=(1.3, 1.9))   # the cells the view occupies
    res = pcsec.contour(mask, grid)                             # its loops: a circle, or lines, arcs, fillets

A section lives in its plane's coordinates (u, v): axis=k takes the other two axes in order, as
pcv.section_png draws them; plane=(origin, normal) takes u= projected on the plane, or a fixed one,
and v = normal x u. The answer is a dict of numbers, lists and strings (it goes to JSON as is);
"text" is one line per element. A bad input or a degenerate problem raises pcfit.FitError.

numpy and scipy; Pillow only for pictures.
"""
import os
import sys

import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra, minimum_spanning_tree
from scipy.spatial import cKDTree
from scipy.special import gammaln, ndtr
from scipy.stats import f as fdist

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcv
import pcfit
from pcfit import FitError, _py, _unit

SPACING_SLAB = 0.5              # the cloud's spacing is measured against its points this near the layer
MLS_STEPS = 3.0                 # a layer point moves onto the line through its neighbours this many spacings near
LINK_STEPS = 4.0                # neighbouring points of a chain are at most this many spacings apart
MIN_CHAIN_POINTS = 10
WALL_SHARE = 0.8                # this share of a closed chain's normals facing out: a boss; in: a hole
TOL_NOISE, TOL_MIN = 5.0, 0.02  # default tolerance: max(TOL_NOISE * chain noise, TOL_MIN)
ARC_MIN_POINTS, ARC_MIN_DEG = 5, 5.0
STUB_POINTS = 5                 # a piece of fewer points is folded into a neighbour when it fits
ARC_TURN_DEG, ARC_SAG_TOL = 15.0, 5.0   # an arc turns this much or bows this many tol (at detail 0.5)
F_ALPHA = 0.01                  # significance of an arc's gain over a line
RUNS_ALPHA = 0.01               # too few runs of residual signs at this level: the piece covers another element
RUNS_NORMAL = 20
FAR_TOL = 2.0                   # both fits this many tol off: a longer piece from the same start will not do
KASA_TOL = 1.5                  # an algebraic circle this many tol off is not refitted
MERGE_DEG = 3.0                 # neighbouring lines closer than this in direction are one line
SEAMS = 3                       # a closed chain is solved from this many seams, at its straightest points
CURVE_WINDOW = 5                # points either side over which a chain point's turn is measured
SMOOTH = 5                      # breakpoint candidates come from the chain averaged over this many points
NOISE_GROWTH, NOISE_STRIDE = 1.1, 10    # chain noise: read where it stops growing by 10 %, at most 10 points apart
HUBER_C = 1.345                 # Huber's constant, in units of the chain noise
ROUND_NOISE, ROUND_R, ROUND_PEAK = 1.5, 0.0075, 4.0  # round: rms <= max(1.5 noise, 0.0075 r), max <= 4 rms
MAX_LEVELS = 100
LINK_MM, AREA_RATIO = 1.0, 2.0  # a contour goes on a feature: centre this near (or its radius), area within x2
TREND_Z = 3.5                   # a level whose residual from a trend has a modified z-score beyond this is dropped,
TREND_NOISE = 3.0               # and is over this many chain noises (mm; times the length for an area)
SIDE_DEG = 30.0                 # a line is a side when its outward normal is within this of the side's axis
SIDE_TOLS, SIDE_DRIFT_DEG = 3.0, 0.25  # a line is on its side's longest line when its centre is off that line by at
                                      # most this many tol plus this angle over the distance along it


# ------------------------------------------------------------------ plane and chains

def _frame(axis, value, plane, u):
    """(origin, normal, u, v) of the section plane."""
    if (axis is None) == (plane is None):
        raise FitError("give axis= (with value=) or plane=(origin, normal), one of them")
    if axis is not None:
        if axis not in (0, 1, 2):
            raise FitError("axis=%r: give 0, 1 or 2 (x, y or z)" % (axis,))
        if value is None:
            raise FitError("axis=%r needs value=, the coordinate the plane is at" % (axis,))
        a, b = [k for k in range(3) if k != axis]
        n = np.eye(3)[axis]
        return value * n, n, np.eye(3)[a], np.eye(3)[b]
    o, n = np.asarray(plane[0], float), np.asarray(plane[1], float)
    if not np.linalg.norm(n) > 1e-12:
        raise FitError("plane=(origin, normal): the normal %s has no direction" % (n.tolist(),))
    n = _unit(n)
    if u is None:
        U, W = pcfit._basis(n)
        return o, n, U, W
    U = np.asarray(u, float) - (np.asarray(u, float) @ n) * n
    if np.linalg.norm(U) < 1e-9:
        raise FitError("u= is along the plane's normal: give a direction in the plane")
    U = _unit(U)
    return o, n, U, np.cross(n, U)


def _plane_out(fr):
    return {"origin": fr[0], "normal": fr[1], "u": fr[2], "v": fr[3]}


def _to3(fr, X):
    return fr[0] + np.asarray(X)[..., :1] * fr[2] + np.asarray(X)[..., 1:2] * fr[3]


def _lagged(X, closed, L):
    """X[i - 2L], X[i - L], X[i], X[i + L], X[i + 2L] for every i that has them (all of a closed chain)."""
    if closed:
        return [np.roll(X, k * L, 0) for k in (2, 1, 0, -1, -2)]
    i = np.arange(2 * L, len(X) - 2 * L)
    return [X[i + k * L] for k in (-2, -1, 0, 1, 2)]


def _noise(X, closed):
    """Chain noise and the stride at which it was read. Each point is predicted from its neighbours,
    `stride` points either side, and its distance from that prediction, scaled to the noise of one
    point, gives the noise: median x 1.4826 [Gasser, Sroka & Jennen-Steinmetz 1986]. Gasser's
    neighbours are one point either side and the prediction their chord; here they are two either
    side and the prediction the least-squares quadratic through them, in the frame of the chord, so
    the chain's own bend, on unevenly spaced points too, is not read as noise. A chain thinned from a
    layer, or cut from a scanner's smoothed mesh, has errors that follow each other over a few points,
    and its nearest neighbours then read too little: the stride is the first after which the noise
    grows by less than NOISE_GROWTH, up to NOISE_STRIDE and a sixteenth of the chain (wider, the
    window of a short chain spans its bends, and they grow the reading as noise would); with no such
    stride among them the neighbours are the next points."""
    v = []
    for L in range(1, min(NOISE_STRIDE, len(X) // 16) + 2):
        A2, A, B, C, C2 = _lagged(X, closed, L)
        if len(B) < 3:
            break
        t = C - A
        t = t / np.maximum(np.linalg.norm(t, axis=1), 1e-300)[:, None]
        Q = np.stack([A2, A, C, C2], 1) - B[:, None]
        x = np.einsum("nkj,nj->nk", Q, t)
        y = np.einsum("nkj,nj->nk", Q, np.c_[-t[:, 1], t[:, 0]])
        M = np.stack([np.ones_like(x), x, x * x], 2)
        MtM = np.einsum("nki,nkj->nij", M, M) + 1e-12 * np.eye(3)
        g = np.linalg.solve(MtM, np.broadcast_to(np.eye(3)[:, :1], (len(M), 3, 1)))[..., 0]
        a = np.einsum("nj,nkj,nk->n", g, M, y)
        v.append(1.4826 * np.median(np.abs(a) / np.sqrt(1 + g[:, 0])))
        if L > 1 and v[-1] < NOISE_GROWTH * v[-2]:
            return float(v[-2]), L - 1
    return (float(v[0]), 1) if v else (0.0, 1)


def _area(X):
    """Signed area (positive counterclockwise) and the area's centroid of a closed polygon."""
    x, y = X[:, 0], X[:, 1]
    x1, y1 = np.roll(x, -1), np.roll(y, -1)
    c = x * y1 - x1 * y
    a = c.sum() / 2
    if a == 0:
        return 0.0, X.mean(0)
    return float(a), np.array([((x + x1) * c).sum(), ((y + y1) * c).sum()]) / (6 * a)


def _turns(X):
    """Turning number of the closed polygon X."""
    D = np.diff(np.r_[X, X[:1]], axis=0)
    ang = np.arctan2(D[:, 1], D[:, 0])
    return int(round(np.sum(np.angle(np.exp(1j * np.diff(np.r_[ang, ang[:1]])))) / (2 * np.pi)))


def _chain(X, closed, N2, fr, xyz):
    """A chain's answer; closed chains run counterclockwise, open ones from the end lowest in (u, v)."""
    if closed and _area(X)[0] < 0 or not closed and tuple(X[-1]) < tuple(X[0]):
        X, N2 = X[::-1], None if N2 is None else N2[::-1]
    seg = np.linalg.norm(np.diff(np.r_[X, X[:1]] if closed else X, axis=0), axis=1)
    ch = {"closed": bool(closed), "n": len(X), "length": float(seg.sum()),
          "bbox": [float(X[:, 0].min()), float(X[:, 0].max()), float(X[:, 1].min()), float(X[:, 1].max())],
          "chain_noise": _noise(X, closed)[0], "uv": X}
    if xyz:
        ch["xyz"] = _to3(fr, X)
    if closed:
        a, c = _area(X)
        ch.update(area=a, centroid=c, wall=None)
        if N2 is not None:
            T = np.roll(X, -1, 0) - np.roll(X, 1, 0)
            out = np.c_[T[:, 1], -T[:, 0]]
            ok = np.linalg.norm(N2, axis=1) > 1e-6
            if ok.any():
                share = float(np.mean(np.einsum("ij,ij->i", N2[ok], out[ok]) > 0))
                ch["wall"] = "boss" if share >= WALL_SHARE else "hole" if share <= 1 - WALL_SHARE else "mixed"
    return ch


def _chain_text(i, c):
    t = "C%d: %s, %d points, length %.3f, u %.3f..%.3f, v %.3f..%.3f, noise %.4f" % (
        i + 1, "closed" if c["closed"] else "open", c["n"], c["length"], *c["bbox"], c["chain_noise"])
    if c["closed"]:
        t += ", area %.3f, centroid (%.3f, %.3f), wall %s" % (c["area"], *c["centroid"], c["wall"])
    return t


def _runs(m, closed):
    """(indices, closed) of the runs of 2 points or more of a chain where m holds: all of it, as it is,
    when m holds everywhere; a closed chain leaving it becomes open runs."""
    if m.all():
        return [(np.arange(len(m)), closed)]
    i = np.arange(len(m))
    if closed:
        r = int(np.argmin(m))
        i, m = np.roll(i, -r), np.roll(m, -r)
    edges = np.flatnonzero(np.diff(np.r_[0, m.astype(int), 0]))
    return [(i[a:b], False) for a, b in zip(edges[::2], edges[1::2]) if b - a >= 2]


def _boxed(chains, box):
    """Chains cut to box = (u0, u1, v0, v1)."""
    return [(X[i], c, None if N2 is None else N2[i]) for X, closed, N2 in chains
            for i, c in _runs(_inside(X, box), closed)]


def _inside(X, box):
    return (X[:, 0] >= box[0]) & (X[:, 0] <= box[1]) & (X[:, 1] >= box[2]) & (X[:, 1] <= box[3])


def _answer(fr, chains, xyz, n_in, dropped, head):
    ch = [_chain(X, c, N2, fr, xyz) for X, c, N2 in chains]
    ch.sort(key=lambda c: (not c["closed"], -c["length"]))
    n_used = n_in - sum(dropped.values())
    res = {"plane": _plane_out(fr), "chains": ch, "n_in": n_in, "n_used": n_used,
           "dropped_share": 1.0 - n_used / n_in if n_in else 0.0, "dropped": dropped}
    res["text"] = ["%s; %d chains (%d closed); n %d/%d%s" % (
        head, len(ch), sum(c["closed"] for c in ch), n_used, n_in,
        "".join(", %d %s" % (v, k.replace("_", " ")) for k, v in dropped.items() if v))]
    res["text"] += [_chain_text(i, c) for i, c in enumerate(ch)]
    return res


# ------------------------------------------------------------------ cloud

def _paths(T, C, min_pts, min_len):
    """Ordered chains out of a minimum spanning forest: the longest path of each tree, then of what is
    left of it, until the pieces left are shorter than min_pts points or min_len mm [Lee 2000].
    Returns the paths (node arrays) and each node's fate: 1 on a chain, 2 short, 3 a branch."""
    m = len(C)
    alive, split = np.ones(m, bool), np.zeros(m, bool)
    fate = np.zeros(m, int)
    paths = []
    while alive.any():
        idx = np.flatnonzero(alive)
        S = T[idx][:, idx]
        nc, lab = connected_components(S, directed=False)
        roots = np.unique(lab, return_index=True)[1]
        d1 = dijkstra(S, directed=False, indices=roots, min_only=True)
        o = np.lexsort((d1, lab))
        last = np.r_[np.flatnonzero(np.diff(lab[o])), len(o) - 1]
        d2, pred, _ = dijkstra(S, directed=False, indices=o[last], min_only=True, return_predecessors=True)
        o = np.lexsort((d2, lab))
        for b in o[last]:
            p = [b]
            while pred[p[-1]] >= 0:
                p.append(pred[p[-1]])
            g = idx[np.array(p)]
            if len(g) >= min_pts and d2[b] >= min_len:
                paths.append(g)
                fate[g], alive[g] = 1, False
                split[idx[lab == lab[b]]] = True
            else:
                comp = idx[lab == lab[b]]
                fate[comp] = np.where(split[comp], 3, 2)
                alive[comp] = False
    return paths, fate


def _cut_cloud(P, N, fr, width, link, min_len, box, xyz):
    o, n, U, W = fr
    P = np.asarray(P, float)
    d = (P - o) @ n
    lay = np.flatnonzero(np.abs(d) <= width / 2)
    B = np.stack([U, W], 1)
    X = (P[lay] - o) @ B
    n_in, outside = len(lay), 0
    if box is not None:
        ib = _inside(X, box)
        outside, lay, X = int((~ib).sum()), lay[ib], X[ib]
    dropped = {"outside_box": outside, "short": 0, "branches": 0}
    if len(lay) < MIN_CHAIN_POINTS:
        dropped["short"] = len(lay)
        return _answer(fr, [], xyz, n_in, dropped, "layer %.3f wide: too few points" % width)
    near = np.flatnonzero(np.abs(d) <= width / 2 + SPACING_SLAB)
    probe = P[lay[:: max(1, len(lay) // 5000)]]
    step = float(np.median(cKDTree(P[near]).query(probe, 2)[0][:, 1]))
    rho = max(MLS_STEPS * step, width)
    link = LINK_STEPS * step if link is None else float(link)
    # the layer thinned to a line: each point onto the weighted total-least-squares line of its
    # neighbours within rho, weights exp(-d²/rho²) [Lee 2000]
    pr = cKDTree(X).query_pairs(rho, output_type="ndarray")
    k = len(X)
    i = np.r_[pr[:, 0], pr[:, 1], np.arange(k)]
    j = np.r_[pr[:, 1], pr[:, 0], np.arange(k)]
    D = X[j] - X[i]
    w = np.exp(-(D ** 2).sum(1) / rho ** 2)
    sw = np.bincount(i, w, k)
    md = np.stack([np.bincount(i, w * D[:, c], k) for c in (0, 1)], 1) / sw[:, None]
    sxx, sxy, syy = (np.bincount(i, w * D[:, a] * D[:, b], k) / sw for a, b in ((0, 0), (0, 1), (1, 1)))
    th = 0.5 * np.arctan2(2 * (sxy - md[:, 0] * md[:, 1]), (sxx - md[:, 0] ** 2) - (syy - md[:, 1] ** 2))
    t = np.c_[np.cos(th), np.sin(th)]
    Y = X + md - np.einsum("ij,ij->i", md, t)[:, None] * t
    # one point per cell of the spacing: the mean of its points and of their normals
    q = np.floor(Y / step).astype(np.int64)
    q -= q.min(0)
    _, cell, cnt = np.unique(q[:, 0] * (q[:, 1].max() + 1) + q[:, 1], return_inverse=True, return_counts=True)
    cell = cell.ravel()
    C = np.stack([np.bincount(cell, Y[:, c]) for c in (0, 1)], 1) / cnt[:, None]
    NC = None
    if N is not None:
        N2 = np.asarray(N, float)[lay] @ B
        NC = np.stack([np.bincount(cell, N2[:, c]) for c in (0, 1)], 1) / cnt[:, None]
    pr = cKDTree(C).query_pairs(link, output_type="ndarray")
    m = len(C)
    G = coo_matrix((np.linalg.norm(C[pr[:, 0]] - C[pr[:, 1]], axis=1) + 1e-12, (pr[:, 0], pr[:, 1])), (m, m))
    T = minimum_spanning_tree(G.tocsr())
    T = (T + T.T).tocsr()
    paths, fate = _paths(T, C, MIN_CHAIN_POINTS, min_len)
    chains = []
    for p in paths:
        Xc = C[p]
        closed = len(p) >= 3 and np.linalg.norm(Xc[0] - Xc[-1]) <= link and abs(_turns(Xc)) == 1
        chains.append((Xc, closed, None if NC is None else NC[p]))
    pts = np.bincount(fate, cnt, 4)
    dropped.update(short=int(pts[2]), branches=int(pts[3]))
    if box is not None:
        chains = _boxed(chains, box)
    head = "layer %.3f wide at %s along %s: spacing %.4f, line fit within %.3f, link %.3f" % (
        width, pcfit._v(o), pcfit._v(n, "%.4f"), step, rho, link)
    res = _answer(fr, chains, xyz, n_in, dropped, head)
    res.update(width=width, spacing=step, link=link)
    return res


def slice_cloud(P, N=None, axis=None, value=None, plane=None, u=None, width=0.15, link=None, min_len=1.0,
                box=None, xyz=False):
    """The chains of a layer of the cloud: the points within width/2 of the plane (axis= with value=, or
    plane=(origin, normal) with u=), in its coordinates (u, v), box = (u0, u1, v0, v1) in them. The
    layer is thinned to a line (each point moved onto the line through its neighbours within 3
    spacings of the cloud, at least the width), taken one point per spacing and ordered by the longest
    paths of its minimum spanning tree with edges up to `link` (4 spacings); a gap longer than that
    ends a chain, and chains under min_len mm or 10 points are dropped and counted. A chain is closed
    when its ends are within `link` and it goes once round. Per chain: uv (and xyz=True: the points in
    3D), closed, n, length, bbox, chain_noise; a closed one area, centroid and wall: "hole" (the
    normals N face into it), "boss" (out of it), "mixed" or None without N. n_in: the layer's points;
    dropped: outside_box, short, branches (off the chains); spacing, link."""
    return _py(_cut_cloud(P, N, _frame(axis, value, plane, u), width, link, min_len, box, xyz))


# ------------------------------------------------------------------ mesh

def _cut_mesh(V, F, fr, box, min_len, xyz):
    o, n, U, W = fr
    V, F = np.asarray(V, float), np.asarray(F, np.int64)
    d = (V - o) @ n
    pos = d >= 0                    # a vertex on the plane counts as above it: one point, no break
    pf = pos[F]
    Fc = F[pf.any(1) & ~pf.all(1)]
    E = np.stack([Fc[:, [0, 1]], Fc[:, [1, 2]], Fc[:, [2, 0]]], 1)
    pe = pos[E]
    Ec = E[pe[..., 0] != pe[..., 1]].reshape(-1, 2, 2)
    lo, hi = Ec.min(2), Ec.max(2)
    nv = len(V)
    # a crossing's key is its edge, or the vertex it falls on: each is computed once [Minetto 2017]
    key = np.where(d[lo] == 0, lo, np.where(d[hi] == 0, hi, nv + lo * nv + hi))
    touch = key[:, 0] == key[:, 1]
    seg = key[~touch]
    FN = np.cross(V[Fc[:, 1]] - V[Fc[:, 0]], V[Fc[:, 2]] - V[Fc[:, 0]])[~touch] @ np.stack([U, W], 1)
    _, first = np.unique(np.sort(seg, 1), axis=0, return_index=True)
    first = np.sort(first)
    seg, FN = seg[first], FN[first]
    keys, inv = np.unique(seg, return_inverse=True)
    nodes = inv.reshape(-1, 2)
    e = keys >= nv
    a, b = (keys[e] - nv) // nv, (keys[e] - nv) % nv
    Pk = V[np.minimum(keys, nv - 1)].copy()
    tt = d[a] / (d[a] - d[b])
    Pk[e] = V[a] + tt[:, None] * (V[b] - V[a])
    X = (Pk - o) @ np.stack([U, W], 1)
    K, S = len(keys), len(nodes)
    NK = np.stack([np.bincount(nodes.ravel(), np.repeat(FN[:, c], 2), K) for c in (0, 1)], 1)
    lst = np.argsort(nodes.ravel(), kind="stable") // 2
    ptr = np.r_[0, np.cumsum(np.bincount(nodes.ravel(), minlength=K))]
    used = np.zeros(S, bool)
    deg = np.diff(ptr)

    def nxt(v):
        for s in lst[ptr[v]:ptr[v + 1]]:
            if not used[s]:
                return s
        return -1
    walks = []
    for v0 in np.r_[np.flatnonzero(deg % 2), np.arange(K)]:
        s = nxt(v0)
        while s >= 0:
            path, v = [v0], v0
            while s >= 0:
                used[s] = True
                v = nodes[s, 0] + nodes[s, 1] - v
                path.append(v)
                s = nxt(v)
            closed = len(path) > 3 and path[0] == path[-1]
            p = np.array(path[:-1] if closed else path)
            if len(p) >= 2:
                walks.append((p, closed))
            s = nxt(v0)
    ins = _inside(X, box) if box is not None else np.ones(K, bool)
    walks = [(p[i], c) for p, closed in walks for i, c in _runs(ins[p], closed)]
    kept = np.zeros(K, bool)
    chains = []
    for p, closed in walks:
        if len(p) >= MIN_CHAIN_POINTS and np.linalg.norm(np.diff(X[np.r_[p, p[:1]] if closed else p], axis=0),
                                                         axis=1).sum() >= min_len:
            chains.append((X[p], closed, NK[p]))
            kept[p] = True
    # a point of the section is outside the box, on a chain dropped as short, or used
    dropped = {"outside_box": int((~ins).sum()), "short": int((ins & ~kept).sum())}
    head = "mesh cut at %s along %s: %d triangles crossed, %d only touching" % (
        pcfit._v(o), pcfit._v(n, "%.4f"), len(Fc), int(touch.sum()))
    return _answer(fr, chains, xyz, K, dropped, head)


def slice_mesh(V, F, axis=None, value=None, plane=None, u=None, box=None, min_len=1.0, xyz=False):
    """The chains where the triangles V[F] cross the plane (as slice_cloud's). Each crossing is
    computed once per edge, or is the vertex that lies on the plane, and the segments are chained
    through them, so a closed surface gives loops and an open edge of the mesh ends a chain; the
    wall side comes from the triangles' normals. Chains under min_len mm or 10 points are dropped and
    counted, as slice_cloud's. n_in: the section's points; dropped: outside_box, short."""
    return _py(_cut_mesh(V, F, _frame(axis, value, plane, u), box, min_len, xyz))


# ------------------------------------------------------------------ lines and arcs

def _douglas_peucker(X, eps):
    """Indices kept by simplifying the polyline X to within eps [Ramer 1972], [Douglas & Peucker 1973]."""
    keep = np.zeros(len(X), bool)
    keep[[0, -1]] = True
    stack = [(0, len(X) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        s, Y = X[b] - X[a], X[a + 1:b] - X[a]
        L = np.linalg.norm(s)
        dist = np.abs(s[0] * Y[:, 1] - s[1] * Y[:, 0]) / L if L > 0 else np.linalg.norm(Y, axis=1)
        k = int(np.argmax(dist))
        if dist[k] > eps:
            keep[a + 1 + k] = True
            stack += [(a, a + 1 + k), (a + 1 + k, b)]
    return np.flatnonzero(keep)


def _line(Y, w=None):
    """Weighted total-least-squares line: centre, unit direction, signed residuals."""
    w = np.ones(len(Y)) if w is None else w
    c = (w[:, None] * Y).sum(0) / w.sum()
    D = Y - c
    sxx, sxy, syy = (w * D[:, 0] ** 2).sum(), (w * D[:, 0] * D[:, 1]).sum(), (w * D[:, 1] ** 2).sum()
    th = 0.5 * np.arctan2(2 * sxy, sxx - syy)
    t = np.array([np.cos(th), np.sin(th)])
    return c, t, D @ np.array([-t[1], t[0]])


def _sweep(Y, c):
    """Signed angle swept about c from the first point of Y to the last, through the others (radians)."""
    a = np.arctan2(Y[:, 1] - c[1], Y[:, 0] - c[0])
    return float(np.sum(np.angle(np.exp(1j * np.diff(a)))))


def _runs_floor(n1, n2):
    """The largest number of runs R of n1 and n2 signs with P(runs <= R) < RUNS_ALPHA (exact), or 0."""
    r = np.arange(2, n1 + n2 + 1)
    k = r // 2

    def lc(a, b):
        return np.where((b >= 0) & (b <= a), gammaln(a + 1) - gammaln(np.maximum(b, 0) + 1)
                        - gammaln(np.maximum(a - b, 0) + 1), -np.inf)
    lp = np.where(2 * k == r, np.log(2) + lc(n1 - 1, k - 1) + lc(n2 - 1, k - 1),
                  np.logaddexp(lc(n1 - 1, k) + lc(n2 - 1, k - 1), lc(n1 - 1, k - 1) + lc(n2 - 1, k)))
    cdf = np.cumsum(np.exp(lp - gammaln(n1 + n2 + 1) + gammaln(n1 + 1) + gammaln(n2 + 1)))
    below = np.flatnonzero(cdf < RUNS_ALPHA)
    return int(r[below[-1]]) if len(below) else 0


def _runs_ok(e, floors):
    """The Wald-Wolfowitz runs test [Wald & Wolfowitz 1940]: False when the residuals' signs make so
    few runs that P(R <= runs) < RUNS_ALPHA; exact, or by its normal limit with continuity correction
    once both signs count RUNS_NORMAL or more. floors: the exact critical values met so far, by
    (n1, n2), kept by the caller for one chain."""
    s = e[e != 0] > 0
    n1 = int(s.sum())
    n2 = len(s) - n1
    if n1 == 0 or n2 == 0:
        return True
    R = 1 + int(np.count_nonzero(s[1:] != s[:-1]))
    if min(n1, n2) >= RUNS_NORMAL:
        n, m2 = n1 + n2, 2.0 * n1 * n2
        mu, var = m2 / n + 1, m2 * (m2 - n) / (n * n * (n - 1))
        return float(ndtr((R + 0.5 - mu) / np.sqrt(var))) >= RUNS_ALPHA
    if (n1, n2) not in floors:
        floors[n1, n2] = _runs_floor(n1, n2)
    return R > floors[n1, n2]


def _kasa(Y):
    """The algebraic circle [Kåsa 1976] on centred coordinates: (cx, cy, r), or None for points on a line."""
    m = Y.mean(0)
    Z = Y - m
    z = (Z ** 2).sum(1)
    A = Z.T @ Z
    det = A[0, 0] * A[1, 1] - A[0, 1] ** 2
    if det <= 1e-12 * max(A[0, 0], A[1, 1]) ** 2:
        return None
    b = Z.T @ z / 2
    a = np.array([A[1, 1] * b[0] - A[0, 1] * b[1], A[0, 0] * b[1] - A[0, 1] * b[0]]) / det
    return np.array([a[0] + m[0], a[1] + m[1], np.sqrt(z.mean() + a @ a)])


def _circle(Y, x0):
    """Orthogonal-distance circle by Gauss-Newton from x0 = (cx, cy, r): the quick fit that screens a
    piece; the reported arc is refitted by pcfit's."""
    m = Y.mean(0)
    Z, x = Y - m, np.array([x0[0] - m[0], x0[1] - m[1], x0[2]])
    J = np.empty((len(Z), 3))
    J[:, 2] = -1.0
    for _ in range(8):
        D = Z - x[:2]
        rho = np.sqrt((D ** 2).sum(1))
        if rho.min() < 1e-12:
            break
        J[:, :2] = -D / rho[:, None]
        try:
            dx = np.linalg.solve(J.T @ J, J.T @ (x[2] - rho))
        except np.linalg.LinAlgError:
            break
        x += dx
        if np.abs(dx).max() <= 1e-10 * max(1.0, x[2]):
            break
    return np.array([x[0] + m[0], x[1] + m[1], x[2]])


class _Solver:
    """The pieces of one chain X at tolerance tol. A piece runs from index a to b (b > a, taken modulo
    n, so a closed chain's piece may wrap); pieces are cached by where they start and how long they are."""

    def __init__(self, X, closed, tol, detail, noise, stride):
        self.X, self.closed, self.tol, self.n, self.noise, self.stride = X, closed, tol, len(X), noise, stride
        self.scale = 2.0 * (1.0 - detail)
        self.cache, self.floors = {}, {}

    def pts(self, a, b):
        return self.X[np.arange(a, b + 1) % self.n]

    def within(self, e):
        return np.abs(e).max() <= self.tol and np.sqrt(np.mean(e ** 2)) <= self.tol / 2

    def admit(self, e):
        return self.within(e) and _runs_ok(e[::self.stride], self.floors)

    def fit(self, Y, kind):
        """(sum of squares, residuals, parameters, admissible, far) of a line or an arc through Y; an
        arc's parameters carry `bows`, the arc rule: it turns ARC_TURN_DEG or bows ARC_SAG_TOL tol, both
        scaled by detail. None when Y is no arc at all: under 5 points, or turning under 5 degrees."""
        if kind == "line":
            c, t, e = _line(Y)
            return float(e @ e), e, {"c": c, "t": t}, self.admit(e), np.abs(e).max() > FAR_TOL * self.tol
        if len(Y) < ARC_MIN_POINTS:
            return None
        x = _kasa(Y)
        if x is None or not np.isfinite(x).all() or x[2] > 1e3 * np.ptp(Y, 0).max() \
                or abs(np.degrees(_sweep(Y, x[:2]))) < ARC_MIN_DEG:
            return None
        e = np.linalg.norm(Y - x[:2], axis=1) - x[2]
        if np.abs(e).max() > KASA_TOL * self.tol:
            # the orthogonal-distance fit improves on the algebraic one only a little: one this far out
            # is no admissible arc, and is not refitted
            return float(e @ e), e, None, False, np.abs(e).max() > FAR_TOL * self.tol
        x = _circle(Y, x)
        sw = _sweep(Y, x[:2])
        turn, sag = abs(np.degrees(sw)), x[2] * (1 - np.cos(min(abs(sw), 2 * np.pi) / 2))
        if turn < ARC_MIN_DEG:
            return None
        e = np.linalg.norm(Y - x[:2], axis=1) - x[2]
        bows = turn >= ARC_TURN_DEG * self.scale or sag >= ARC_SAG_TOL * self.tol * self.scale
        return float(e @ e), e, {"c": x[:2], "r": float(x[2]), "bows": bows}, self.admit(e), \
            np.abs(e).max() > FAR_TOL * self.tol

    def piece(self, a, b):
        """The piece a..b: a line or an arc, the admissible one; when both are, the arc only when (a) its
        gain is significant by the extra-sum-of-squares F-test [Draper & Smith 1998] and (b) it passes
        the arc rule. Also whether both are so far off that a longer piece from a will not do either."""
        key = (a % self.n, b - a)
        if key not in self.cache:
            Y = self.pts(a, b)
            ln, ar = self.fit(Y, "line"), self.fit(Y, "arc")
            best = dict(ln[2], kind="line", sse=ln[0]) if ln[3] else None
            if ar is not None and ar[3]:
                k = len(Y)
                if best is None or ar[2]["bows"] and ln[0] > ar[0] and (ar[0] <= 0 or fdist.sf(
                        (ln[0] - ar[0]) / (ar[0] / (k - 3)), 1, k - 3) < F_ALPHA):
                    best = dict(ar[2], kind="arc", sse=ar[0])
            self.cache[key] = best, ln[4] and (ar is None or ar[4])
        return self.cache[key]

    def solve(self, s, cand):
        """Fewest pieces, then the least sum of squares, from s to s + the last candidate: the shortest
        path over the admissible pieces between candidate breakpoints [Imai & Iri 1986], [Perez & Vidal
        1994]. Consecutive candidates are joined by a line when nothing else joins them."""
        nodes = s + cand
        best = [(0, 0.0)] + [(np.inf, np.inf)] * (len(nodes) - 1)
        prev = [None] * len(nodes)
        for i in range(len(nodes)):
            for j in range(i + 1, len(nodes)):
                p, far = self.piece(nodes[i], nodes[j])
                if p is None and j == i + 1:
                    ln = self.fit(self.pts(nodes[i], nodes[j]), "line")
                    p = dict(ln[2], kind="line", sse=ln[0])
                if p is None:
                    if far:
                        break
                    continue
                cost = (best[i][0] + 1, best[i][1] + p["sse"])
                if cost < best[j]:
                    best[j], prev[j] = cost, (i, p)
        out, j = [], len(nodes) - 1
        while j > 0:
            i, p = prev[j]
            out.append(dict(p, a=int(nodes[i]), b=int(nodes[j])))
            j = i
        return out[::-1]

    def pairs(self, pieces):
        k = len(pieces)
        return [(i, (i + 1) % k) for i in range(k if self.closed and k > 1 else k - 1)]

    def join(self, pieces, i, j, kind):
        """Pieces i and j = i + 1 (or the last and the first of a loop) refitted as one of `kind`:
        (sum of squares, residuals, parameters, a, b), or None when it is no such piece."""
        b = pieces[j]["b"] if j > i else pieces[j]["b"] + self.n
        f = self.fit(self.pts(pieces[i]["a"], b), kind)
        return None if f is None or f[2] is None else (f[0], f[1], f[2], pieces[i]["a"], b)

    def put(self, pieces, i, j, kind, f):
        pieces[i] = dict(f[2], kind=kind, sse=f[0], a=f[3], b=f[4])
        del pieces[j]

    def stub(self, P):
        """A piece of fewer than STUB_POINTS points, or a line whose direction the noise leaves less sure
        than MERGE_DEG (its standard error, noise·sqrt(12/n)/length): it has no direction of its own to
        compare with its neighbours'."""
        Y = self.pts(P["a"], P["b"])
        return len(Y) < STUB_POINTS or P["kind"] == "line" and \
            self.noise * np.sqrt(12.0 / len(Y)) >= np.radians(MERGE_DEG) * np.linalg.norm(Y[-1] - Y[0])

    def fold(self, pieces):
        """A stub joins the neighbour it fits best with, the one whose sum of squares it grows least, as
        that neighbour's kind, when the joined piece stays within tol (max, and tol/2 rms); one that
        fits with neither stays as it is."""
        i = 0
        while i < len(pieces) and len(pieces) > 1:
            if not self.stub(pieces[i]):
                i += 1
                continue
            best = None
            for a, b, other in [(a, b, b if a == i else a) for a, b in self.pairs(pieces) if i in (a, b)]:
                f = self.join(pieces, a, b, pieces[other]["kind"])
                if f is not None and self.within(f[1]) and (best is None or f[0] - pieces[other]["sse"] < best[4]):
                    best = f, a, b, pieces[other]["kind"], f[0] - pieces[other]["sse"]
            if best is None:
                i += 1
                continue
            self.put(pieces, best[1], best[2], best[3], best[0])
            i = 0
        return pieces

    def way(self, P):
        """A line piece's direction t turned to run from its first point to its last."""
        Y = self.pts(P["a"], P["b"])
        return P["t"] if (Y[-1] - Y[0]) @ P["t"] >= 0 else -P["t"]

    def merge(self, pieces):
        """Neighbouring lines less than MERGE_DEG apart and running the same way along the chain become
        one line. pcfit._angle takes |cos|, so it also puts lines running opposite ways under MERGE_DEG
        apart: the long sides of a narrow closed loop, which joined are one line through its middle."""
        merged = True
        while merged and len(pieces) > 1:
            merged = False
            for i, j in self.pairs(pieces):
                A, B = pieces[i], pieces[j]
                if A["kind"] == B["kind"] == "line" and self.way(A) @ self.way(B) > 0 and \
                        pcfit._angle(np.r_[A["t"], 0], np.r_[B["t"], 0]) < MERGE_DEG:
                    self.put(pieces, i, j, "line", self.join(pieces, i, j, "line"))
                    merged = True
                    break
        return pieces

    def refine(self, pieces, reach):
        """Each breakpoint between a line and an arc moved, up to `reach` points either way, to where
        the two pieces' sum of squares is least, the arc still admissible and the line no further off."""
        for i, j in self.pairs(pieces):
            A, B = pieces[i], pieces[j]
            if {A["kind"], B["kind"]} != {"line", "arc"}:
                continue
            lim = {k: np.abs(self.fit(self.pts(P["a"], P["b"]), "line")[1]).max() for k, P in (("A", A), ("B", B))}
            best, at = A["sse"] + B["sse"], 0
            for d in range(-reach, reach + 1):
                ea, eb = A["b"] + d, B["a"] + d
                if d == 0 or ea - A["a"] < 1 or B["b"] - eb < 1:
                    continue
                fa, fb = self.fit(self.pts(A["a"], ea), A["kind"]), self.fit(self.pts(eb, B["b"]), B["kind"])
                if fa is None or fb is None or fa[2] is None or fb[2] is None:
                    continue
                ok = all(f[3] if P["kind"] == "arc" else np.abs(f[1]).max() <= max(self.tol, lim[k])
                         for f, P, k in ((fa, A, "A"), (fb, B, "B")))
                if ok and fa[0] + fb[0] < best:
                    best, at = fa[0] + fb[0], d
            if at:
                for P, lo, hi in ((A, A["a"], A["b"] + at), (B, B["a"] + at, B["b"])):
                    f = self.fit(self.pts(lo, hi), P["kind"])
                    P.update(f[2], sse=f[0], a=lo, b=hi)
        return pieces


def _robust_line(Y, scale, tol):
    """A Huber M-estimate of the line [Huber 1964], so the points of a transition into a neighbouring
    element do not move it; kept when every point stays within tol, or no further off than the plain
    fit's."""
    c0, t0, e0 = _line(Y)
    c, t, e = c0, t0, e0
    s = max(scale, 1e-9)
    for _ in range(50):
        c1, t1, e1 = _line(Y, np.minimum(1.0, HUBER_C * s / np.maximum(np.abs(e), 1e-300)))
        if t1 @ t < 0:
            t1, e1 = -t1, -e1
        done = np.abs(e1 - e).max() < 1e-12
        c, t, e = c1, t1, e1
        if done:
            break
    if np.abs(e).max() > max(tol, np.abs(e0).max()):
        return c0, t0, e0
    return c, t, e


def _report(X, pieces, noise, tol):
    """The pieces as answered: lines robustly, arcs by pcfit's orthogonal-distance circle."""
    n, out = len(X), []
    for p in pieces:
        idx = np.arange(p["a"], p["b"] + 1) % n
        Y = X[idx]
        if p["kind"] == "line":
            c, t, e = _robust_line(Y, noise, tol)
            t = t if (Y[-1] - Y[0]) @ t >= 0 else -t
            a, b = c + ((Y[0] - c) @ t) * t, c + ((Y[-1] - c) @ t) * t
            q = {"kind": "line", "start": a, "end": b, "length": float(np.linalg.norm(b - a)), "centre": c,
                 "direction": t}
        else:
            x = pcfit._ball_refine("arc", Y, np.r_[p["c"], p["r"]])
            c, r = x[:2], float(x[2])
            e = np.linalg.norm(Y - c, axis=1) - r
            sw = _sweep(Y, c)
            a0 = np.arctan2(Y[0, 1] - c[1], Y[0, 0] - c[0])
            on = [c + r * np.array([np.cos(a0 + f * sw), np.sin(a0 + f * sw)]) for f in (0, 1, 0.5)]
            q = {"kind": "arc", "start": on[0], "end": on[1], "mid": on[2], "centre": c, "r": r,
                 "angle_deg": float(abs(np.degrees(sw))), "sw": sw}
        q.update(rms=float(np.sqrt(np.mean(e ** 2))), max=float(np.abs(e).max()), n=len(Y),
                 range=[int(idx[0]), int(idx[-1])], idx=idx, res=e)
        out.append(q)
    return out


def _cross(p1, t1, p2, t2):
    A = np.c_[t1, -t2]
    if abs(np.linalg.det(A)) < 1e-12:
        return (p1 + p2) / 2
    return p1 + np.linalg.solve(A, p2 - p1)[0] * t1


def _wrap(a):
    return float(np.angle(np.exp(1j * a)))


def _touch(ln, ar, foot, line_end, arc_start):
    """The line's end (or start) and the arc's start (or end) moved to where the line touches the arc's
    circle, unless that would turn either piece round."""
    c, r, d = ar["centre"], ar["r"], ln["direction"]
    if ((foot - ln["start"]) @ d if line_end else (ln["end"] - foot) @ d) <= 0:
        return
    a = np.arctan2(foot[1] - c[1], foot[0] - c[0])
    old = ar["start"] if arc_start else ar["end"]
    move = _wrap(a - np.arctan2(old[1] - c[1], old[0] - c[0]))
    sw = ar["sw"] - move if arc_start else ar["sw"] + move
    if sw * ar["sw"] <= 0:
        return
    ln["end" if line_end else "start"] = foot
    ln["length"] = float(np.linalg.norm(ln["end"] - ln["start"]))
    a0 = a if arc_start else a - sw
    ar.update({"start" if arc_start else "end": c + r * np.array([np.cos(a), np.sin(a)]), "sw": sw,
               "mid": c + r * np.array([np.cos(a0 + sw / 2), np.sin(a0 + sw / 2)]),
               "angle_deg": float(abs(np.degrees(sw)))})


def _joints(pieces, closed, tol, size):
    """Corners between lines, unless they turn back the way they came within MERGE_DEG (the two long
    sides of a narrow loop): those cross far off or nowhere. Lines running on the same way keep their
    corner however small the kink: merge saw the directions before refine moved the joints. Where
    a line meets an arc: the line is tangent when its distance from the arc's centre is within tol of
    r; the breakpoint between them is known only to the noise, so a tangent joint is moved to where
    the line touches the circle, the line's and the arc's ends with it; the kink is the angle between
    the line and the arc's tangent at the joint, and `off` the line's distance from the centre less
    r. Fillets: an arc tangent to the lines either side of it, with the corner it rounds, unless the
    lines are near parallel: within MERGE_DEG, or so close to it that their crossing is farther from
    the arc's centre than `size`, the chain's own extent (a half circle, a slot's end)."""
    k = len(pieces)
    corners, fillets, joints = [], [], []
    for i, j in [(i, (i + 1) % k) for i in range(k if closed and k > 1 else k - 1)]:
        A, B = pieces[i], pieces[j]
        if A["kind"] == B["kind"] == "line":
            a, b = A["direction"], B["direction"]
            if a @ b > -np.cos(np.radians(MERGE_DEG)):          # directions run along the chain (_report)
                corners.append({"at": _cross(A["centre"], a, B["centre"], b), "pieces": [i, j],
                                "turn_deg": float(np.degrees(np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b)))})
        elif A["kind"] != B["kind"]:
            ln, ar = (A, B) if A["kind"] == "line" else (B, A)
            c, d = ar["centre"], ln["direction"]
            w = c - ln["centre"]
            off = abs(w[0] * d[1] - w[1] * d[0]) - ar["r"]
            if abs(off) <= tol:
                _touch(ln, ar, ln["centre"] + (w @ d) * d, ln is A, ar is B)
            p = ar["start"] if ar is B else ar["end"]
            q = (p - c) / np.linalg.norm(p - c)
            kink = np.arctan2(abs(q @ d), abs(q[1] * d[0] - q[0] * d[1]))  # exact near 0, unlike an arccos
            joints.append({"at": p, "kink_deg": float(np.degrees(kink)),
                           "off": float(off), "tangent": bool(abs(off) <= tol), "pieces": [i, j]})
    for i in range(k):
        A, C, B = pieces[(i - 1) % k], pieces[i], pieces[(i + 1) % k]
        if C["kind"] != "arc" or A["kind"] != "line" or B["kind"] != "line" or k < 3 or not (closed or 0 < i < k - 1):
            continue
        foot = [L["centre"] + ((C["centre"] - L["centre"]) @ L["direction"]) * L["direction"] for L in (A, B)]
        if all(abs(np.linalg.norm(C["centre"] - f) - C["r"]) <= tol for f in foot):
            at = _cross(A["centre"], A["direction"], B["centre"], B["direction"])
            par = min(pcfit._angle(np.r_[A["direction"], 0], np.r_[B["direction"], 0]),
                      pcfit._angle(np.r_[A["direction"], 0], -np.r_[B["direction"], 0])) < MERGE_DEG \
                or np.linalg.norm(at - C["centre"]) > size
            fillets.append({"r": C["r"], "centre": C["centre"], "tangent_points": foot, "pieces": [(i - 1) % k, i,
                            (i + 1) % k], "corner": None if par else at})
    return corners, fillets, joints


def _solve(X, closed, tol, detail, noise, stride):
    """A closed chain is solved from SEAMS seams at its straightest points, at least n/(2·SEAMS) apart,
    over one set of candidates (those of the loop, the seam added); the fewest pieces, then the least
    sum of squares, wins."""
    sv = _Solver(X, closed, tol, detail, noise, stride)
    n = len(X)
    reach = max(1, min(25, n // 20))
    Z = _smooth(X, closed)
    if not closed:
        return _report(X, sv.refine(sv.merge(sv.fold(sv.solve(0, _candidates(Z, tol / 2)))), reach), noise, tol)
    turn = np.abs(_sweep_each(X))
    seams = []
    for i in np.argsort(turn, kind="stable"):
        if all(min(abs(i - s), n - abs(i - s)) >= n / (2 * SEAMS) for s in seams):
            seams.append(int(i))
        if len(seams) == SEAMS:
            break
    loop = (seams[0] + _candidates(Z[(seams[0] + np.arange(n + 1)) % n], tol / 2)) % n
    best, key = None, None
    for s in seams:
        cand = np.unique(np.r_[0, (loop - s) % n, n])
        pc = sv.merge(sv.fold(sv.solve(s, cand)))
        k = (len(pc), sum(p["sse"] for p in pc))
        if key is None or k < key:
            best, key = pc, k
    return _report(X, sv.refine(best, reach), noise, tol)


def _smooth(X, closed):
    """X averaged over SMOOTH points (fewer at the ends of an open chain)."""
    k = SMOOTH // 2
    if closed:
        return sum(np.roll(X, i, 0) for i in range(-k, k + 1)) / SMOOTH
    cs = np.r_[np.zeros((1, 2)), np.cumsum(X, 0)]
    i = np.arange(len(X))
    lo, hi = np.maximum(i - k, 0), np.minimum(i + k + 1, len(X))
    return (cs[hi] - cs[lo]) / (hi - lo)[:, None]


def _candidates(Z, eps):
    """Breakpoint candidates of the polyline Z (already smoothed, so that noise near eps does not make
    every few points a vertex): its Douglas-Peucker vertices at eps and the points either side of each
    as far as the smoothing reaches, since it rounds a corner over that many points; the search is
    kept small around them [Kolesnikov & Fränti 2003]."""
    v = _douglas_peucker(Z, eps)
    return np.unique(np.clip(v[:, None] + np.arange(-(SMOOTH // 2), SMOOTH // 2 + 1), 0, len(Z) - 1))


def _sweep_each(X):
    """Each point's turn over CURVE_WINDOW points either side of it (fewer on a short chain), on a
    closed chain (radians)."""
    w = min(CURVE_WINDOW, (len(X) - 1) // 2)
    d1, d2 = X - np.roll(X, w, 0), np.roll(X, -w, 0) - X
    return np.arctan2(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0], (d1 * d2).sum(1))


def _brief(pr):
    return {"lines": pr["lines"], "arcs": pr["arcs"],
            "line_lengths": [p["length"] for p in pr["pieces"] if p["kind"] == "line"],
            "arc_radii": [p["r"] for p in pr["pieces"] if p["kind"] == "arc"]}


def primitives(chain_uv, closed=None, tol=None, detail=0.5, plane=None):
    """A chain (n x 2 points in order) as the fewest lines and arcs, each within `tol` of its points
    (max, and tol/2 rms) and with no run of residual signs too long for chance (runs test, 1 %): one
    that long covers another element. tol: max(5 x chain noise, 0.02) unless given. An arc needs 5
    points and 5 degrees; where a line would do too, it is taken only with a significant F-test (1 %)
    and when it turns 15 degrees or bows 5 tol (both thresholds times 2·(1 - detail)). closed=None:
    closed when the ends are within 3 median steps. plane: the answer's "plane" of a slice, to give
    ends and centres in 3D. A piece of under 5 points joins a neighbour it fits with; neighbouring
    lines under 3 degrees apart that run the same way are merged; a breakpoint between a line and an
    arc moves to where their sum of squares is least; lines meet at corners, but for two that turn
    back the way they came (under 3 degrees from parallel); a line whose distance
    from an arc's centre is within tol of r is tangent to it, and their joint moves to where it
    touches; an arc between two lines tangent to it is a fillet. Per piece: kind, start, end
    (projected on the piece), length, centre and direction or r, centre, angle_deg and mid (where
    the arc bows), rms, max, n, range (first and last index in the chain; on a closed chain it may
    wrap). Then corners, fillets (corner None between lines near parallel: under 3 degrees apart, or
    crossing farther from the arc's centre than the chain is across), joints (kink_deg, off,
    tangent), tol, chain_noise and the chain's largest deviation from its pieces, max_dev at max_at."""
    X = np.asarray(chain_uv, float)
    if X.ndim != 2 or X.shape[1] != 2 or len(X) < 2:
        raise FitError("primitives: an n x 2 chain of at least 2 points is needed, got shape %s" % (X.shape,))
    if closed is None:
        closed = bool(np.linalg.norm(X[-1] - X[0]) <= 3 * np.median(np.linalg.norm(np.diff(X, axis=0), axis=1)))
    if closed and len(X) < 3:
        raise FitError("primitives: a closed chain of %d points: at least 3 needed" % len(X))
    noise, stride = _noise(X, closed)
    tol = max(TOL_NOISE * noise, TOL_MIN) if tol is None else float(tol)
    pieces = _solve(X, closed, tol, detail, noise, stride)
    corners, fillets, joints = _joints(pieces, closed, tol, float(np.linalg.norm(np.ptp(X, 0))))
    dev = np.zeros(len(X))
    for p in pieces:
        dev[p["idx"]] = np.maximum(dev[p["idx"]], np.abs(p["res"]))
    for p in pieces:
        for k in ("res", "idx", "sw"):
            p.pop(k, None)
    w = int(np.argmax(dev))
    res = {"closed": bool(closed), "pieces": pieces, "corners": corners, "fillets": fillets, "joints": joints,
           "tol": tol, "chain_noise": noise, "n": len(X), "max_dev": float(dev[w]), "max_at": X[w],
           "lines": sum(p["kind"] == "line" for p in pieces), "arcs": sum(p["kind"] == "arc" for p in pieces)}
    if plane is not None:
        fr = [np.asarray(plane[k], float) for k in ("origin", "normal", "u", "v")]
        for d, keys in [(p, ("start", "end", "centre", "mid")) for p in pieces] + [(c, ("at",)) for c in corners] \
                + [(f, ("centre", "corner")) for f in fillets] + [(j, ("at",)) for j in joints] + [(res, ("max_at",))]:
            for k in keys:
                if d.get(k) is not None and not (k == "centre" and d.get("kind") == "line"):
                    d[k + "_xyz"] = _to3(fr, d[k])
    text = ["%d lines, %d arcs, %d corners, %d fillets; tol %.3f (chain noise %.4f); largest deviation %.3f at "
            "(%.3f, %.3f)" % (res["lines"], res["arcs"], len(corners), len(fillets), tol, noise, dev[w], *X[w])]
    for i, p in enumerate(pieces):
        if p["kind"] == "line":
            text.append("P%d line %.3f from (%.3f, %.3f) to (%.3f, %.3f), rms %.3f, max %.3f, n %d" % (
                i + 1, p["length"], *p["start"], *p["end"], p["rms"], p["max"], p["n"]))
        else:
            text.append("P%d arc R %.3f, %.2f deg, centre (%.3f, %.3f), from (%.3f, %.3f) to (%.3f, %.3f) via "
                        "(%.3f, %.3f), rms %.3f, max %.3f, n %d" % (
                            i + 1, p["r"], p["angle_deg"], *p["centre"], *p["start"], *p["end"], *p["mid"], p["rms"],
                            p["max"], p["n"]))
    text += ["corner P%d/P%d at (%.3f, %.3f), turn %.2f deg" % (c["pieces"][0] + 1, c["pieces"][1] + 1, *c["at"],
                                                                c["turn_deg"]) for c in corners]
    text += ["fillet P%d R %.3f, centre (%.3f, %.3f), %s" % (
        f["pieces"][1] + 1, f["r"], *f["centre"], "corner (%.3f, %.3f)" % tuple(f["corner"]) if f["corner"] is not None
        else "no corner: the lines are near parallel") for f in fillets]
    text += ["P%d/P%d meet at (%.3f, %.3f), kink %.2f deg, line %+.3f off the circle%s" % (
        j["pieces"][0] + 1, j["pieces"][1] + 1, *j["at"], j["kink_deg"], j["off"], ", tangent" if j["tangent"] else "")
        for j in joints]
    res["text"] = text
    return _py(res)


_primitives = primitives


# ------------------------------------------------------------------ slices

def _summary(ch, fr, prim, axis_line):
    """One contour of a stack: its chain's numbers, centre (the circle's when round, else the area's
    centroid, or the bbox's middle on an open chain), size, circle when round, primitives on request
    and the offset of the centre from axis_line."""
    X, b = np.asarray(ch["uv"], float), ch["bbox"]
    s = {k: ch[k] for k in ("closed", "n", "length", "bbox", "chain_noise", "uv")}
    s.update(size=[b[1] - b[0], b[3] - b[2]], circle=None)
    if ch["closed"]:
        s.update(area=ch["area"], centroid=ch["centroid"], wall=ch["wall"])
        try:
            f = pcfit.circle(X, k=0)
        except FitError:
            f = None
        if f is not None:
            peak = max(-f["res_min"], f["res_max"])
            if f["sigma"] <= max(ROUND_NOISE * ch["chain_noise"], ROUND_R * f["r"]) and peak <= ROUND_PEAK * f["sigma"]:
                s["circle"] = {"centre": np.asarray(f["centre"]), "r": f["r"], "rms": f["sigma"], "max": peak}
    s["centre"] = np.asarray(s["circle"]["centre"] if s["circle"] else ch["centroid"] if ch["closed"]
                             else [(b[0] + b[1]) / 2, (b[2] + b[3]) / 2], float)
    if prim:
        pr = _primitives(X, closed=ch["closed"], plane=_plane_out(fr))
        s["_pr"], s["primitives"] = pr, pr if prim is True else _brief(pr)
    if axis_line is not None:
        p0, a = np.asarray(axis_line[0], float), _unit(axis_line[1])
        if abs(a @ fr[1]) < 1e-9:
            raise FitError("slices: axis_line lies along the plane: give one that crosses it")
        q = p0 + a * ((fr[0] - p0) @ fr[1]) / (a @ fr[1])
        off = s["centre"] - np.array([(q - fr[0]) @ fr[2], (q - fr[0]) @ fr[3]])
        dist = float(np.linalg.norm(off))
        s["axis_offset"] = {"distance": dist, "towards_deg": float(np.degrees(np.arctan2(off[1], off[0]))),
                            "towards": _unit(off[0] * fr[2] + off[1] * fr[3]) if dist > 0 else None}
    return s


def _link(levels):
    """Contours of consecutive levels joined into features: both closed or both open, the centre moved
    no further than max(LINK_MM, the contour's equivalent radius, or half its bbox's diagonal when
    open) and the area (or that diagonal) within a factor AREA_RATIO; pairs taken nearest first."""
    feats, last = [], {}
    for li, chs in enumerate(levels):
        pairs = []
        for fi, (lj, cj) in last.items():
            A = levels[lj][cj]
            if lj != li - 1:
                continue
            for ci, B in enumerate(chs):
                if A["closed"] != B["closed"]:
                    continue
                if A["closed"]:
                    reach, ratio = np.sqrt(abs(A["area"]) / np.pi), abs(B["area"]) / max(abs(A["area"]), 1e-12)
                else:
                    reach, ratio = np.hypot(*A["size"]) / 2, np.hypot(*B["size"]) / max(np.hypot(*A["size"]), 1e-12)
                d = float(np.linalg.norm(B["centre"] - A["centre"]))
                if d <= max(LINK_MM, reach) and 1 / AREA_RATIO <= ratio <= AREA_RATIO:
                    pairs.append((d, fi, ci))
        took_f, took_c = set(), set()
        for d, fi, ci in sorted(pairs):
            if fi not in took_f and ci not in took_c:
                feats[fi]["levels"].append((li, ci))
                last[fi] = (li, ci)
                took_f.add(fi)
                took_c.add(ci)
        for ci, c in enumerate(chs):
            if ci not in took_c:
                feats.append({"closed": c["closed"], "levels": [(li, ci)]})
                last[len(feats) - 1] = (li, ci)
    return feats


def _trend(t, Y, what, drops, floor):
    """A straight trend of Y (one value, or a point, per level) over the offsets t: a Theil-Sen start
    [Theil 1950], [Sen 1968], the levels whose residual has a modified z-score over TREND_Z dropped
    [Iglewicz & Hoaglin 1993], least squares on the rest. The deviation's scale is at least the one
    that puts a residual of `floor` (per level) at TREND_Z: over a few clean levels the median absolute
    deviation can be a micron, or zero, and would drop a level for its noise. Levels are dropped only
    while 3 remain: of 3 levels none can be told the outlier."""
    Y = np.asarray(Y, float).reshape(len(t), -1)
    i, j = np.triu_indices(len(t), 1)
    ok = t[j] != t[i]
    slope = np.median((Y[j] - Y[i])[ok] / (t[j] - t[i])[ok][:, None], axis=0)
    r = Y - np.median(Y - np.outer(t, slope), axis=0) - np.outer(t, slope)
    x = np.linalg.norm(r, axis=1) if Y.shape[1] > 1 else r[:, 0]
    dev = x - np.median(x)
    z = 0.6745 * dev / np.maximum(np.maximum(np.median(np.abs(dev)), 0.6745 * np.asarray(floor) / TREND_Z), 1e-12)
    bad = (z if Y.shape[1] > 1 else np.abs(z)) > TREND_Z
    if (~bad).sum() < 3:
        bad[:] = False
    drops += [{"offset": float(t[k]), "what": what, "why": "modified z %.1f" % z[k]} for k in np.flatnonzero(bad)]
    A = np.c_[np.ones((~bad).sum()), t[~bad]]
    coef = np.linalg.lstsq(A, Y[~bad], rcond=None)[0]
    e = Y[~bad] - A @ coef
    one = Y.shape[1] == 1
    lo, hi = coef[0] + coef[1] * t.min(), coef[0] + coef[1] * t.max()
    return {"per_mm": coef[1][0] if one else coef[1], "from": lo[0] if one else lo, "to": hi[0] if one else hi,
            "rms": float(np.sqrt(np.mean((e ** 2).sum(1)))), "offsets": t, "values": Y[:, 0] if one else Y}


SIDES = (("u_min", 0, -1), ("u_max", 0, 1), ("v_min", 1, -1), ("v_max", 1, 1))


def _side(s, j, sign):
    """Where a contour's side is: one line through the points of its lines along that side (within
    SIDE_DEG) on that side of the contour's centre (or less than a quarter of its size short of it, so
    a contour that is one wall has it on both sides) that lie on the line of the longest of them
    (SIDE_TOLS, SIDE_DRIFT_DEG), so a side a lug breaks in two is read whole, and neither the lug's
    own sides nor the face of a step deeper than a few tol join it; taken where it passes the centre, so a
    wall that bows out does not move it; None without one."""
    lines = [p for p in (s["_pr"]["pieces"] if s.get("_pr") else ()) if p["kind"] == "line"
             and abs(p["direction"][1 - j]) >= np.cos(np.radians(SIDE_DEG))
             and sign * (p["centre"][j] - s["centre"][j]) >= -s["size"][j] / 4]
    if not lines:
        return None
    best = max(lines, key=lambda p: p["length"])
    nb = np.array([-best["direction"][1], best["direction"][0]])
    X, n, idx = np.asarray(s["uv"], float), len(s["uv"]), []
    for p in lines:
        w = np.asarray(p["centre"]) - best["centre"]
        if abs(w @ nb) <= SIDE_TOLS * s["_pr"]["tol"] + abs(w @ np.asarray(best["direction"])) * np.tan(
                np.radians(SIDE_DRIFT_DEG)):
            a, b = p["range"]
            idx.append(np.arange(a, b + 1 if b >= a else b + 1 + n) % n)
    c, d, _ = _line(X[np.concatenate(idx)])
    return float(c[j] + (s["centre"][1 - j] - c[1 - j]) / d[1 - j] * d[j])


def _trends(S, t, fr):
    drops, tr = [], {}
    noise = TREND_NOISE * np.array([s["chain_noise"] for s in S])
    rnd = np.array([s["circle"] is not None for s in S])
    c = _trend(t, [s["centre"] for s in S], "centre", drops, noise)
    g = c["per_mm"]
    c.update(of="circle" if rnd.all() else "contour", shift_per_mm=float(np.linalg.norm(g)),
             tilt_deg=float(np.degrees(np.arctan(np.linalg.norm(g)))),
             direction=_unit(g[0] * fr[2] + g[1] * fr[3] + fr[1]))
    tr["centre"] = c
    tr["sides"] = {}
    for name, j, sign in SIDES:
        pos = [_side(s, j, sign) for s in S]
        by = "lines" if all(p is not None for p in pos) else "extreme"
        if by == "extreme":
            pos = [s["bbox"][2 * j + (sign > 0)] for s in S]
        r = _trend(t, pos, name, drops, noise)
        r.update(by=by, deg=float(np.degrees(np.arctan(sign * r["per_mm"]))))
        tr["sides"][name] = r
    if rnd.sum() >= 3:
        drops += [{"offset": float(x), "what": "radius", "why": "not round"} for x in t[~rnd]]
        r = _trend(t[rnd], [s["circle"]["r"] for s in S if s["circle"]], "radius", drops, noise[rnd])
        tr["radius"] = dict(r, half_angle_deg=float(np.degrees(np.arctan(r["per_mm"]))))
    if S[0]["closed"]:
        tr["area"] = _trend(t, [abs(s["area"]) for s in S], "area", drops, noise * np.array([s["length"] for s in S]))
    return tr, sorted(drops, key=lambda d: (d["offset"], d["what"]))


def _feature_text(f, t):
    tr = f["trend"]
    head = "%s: %s, %d levels at %.3f..%.3f" % (f["id"], "closed" if f["closed"] else "open", len(f["levels"]),
                                                 t.min(), t.max())
    if tr is None:
        return head
    out = [head]
    if "centre" in tr:
        c = tr["centre"]
        out.append("%s centre (%.3f, %.3f) to (%.3f, %.3f), %.4f per mm, axis %.2f deg to the normal along %s, "
                   "rms %.3f" % (c["of"], *c["from"], *c["to"], c["shift_per_mm"], c["tilt_deg"],
                                 pcfit._v(c["direction"], "%.4f"), c["rms"]))
    out += ["%s %.3f to %.3f, %+.2f deg (%s), by %s, rms %.3f" % (
        k, v["from"], v["to"], v["deg"], "opens" if v["deg"] > 0 else "closes", v["by"], v["rms"])
        for k, v in tr["sides"].items()]
    if "radius" in tr:
        r = tr["radius"]
        out.append("radius %.3f to %.3f, %+.4f mm/mm (half-angle %+.2f deg), rms %.4f" % (
            r["from"], r["to"], r["per_mm"], r["half_angle_deg"], r["rms"]))
    if "area" in tr:
        out.append("area %.3f to %.3f, %+.3f mm2/mm, rms %.3f" % (tr["area"]["from"], tr["area"]["to"],
                                                                  tr["area"]["per_mm"], tr["area"]["rms"]))
    out += ["dropped at %.3f from the %s trend: %s" % (d["offset"], d["what"], d["why"]) for d in f["dropped_levels"]]
    return "; ".join(out)


def slices(P=None, N=None, V=None, F=None, axis=None, plane=None, offsets=(), width=0.15, primitives=False,
           axis_line=None, box=None, closed_only=False):
    """A stack of sections of the cloud P (with N) or the mesh V, F: one plane, axis= (its offsets
    are the coordinates on that axis) or plane=(origin, normal) (offsets along the normal from the
    origin), and up to 100 offsets. Per level and contour: closed, centre, area and centroid, bbox and
    size, circle when the closed contour is round (rms <= max(1.5 x chain noise, 0.0075 r), max <= 4
    rms); primitives=True or "brief" (counts, line lengths, arc radii); axis_line=(point, direction):
    the centre's distance from where it crosses the level, and which way. closed_only keeps the
    closed contours only. Contours of consecutive levels join into features; of one with 3 levels or
    more, straight trends over the offset, each level whose residual is an outlier dropped and named:
    the centre (per mm, the axis's tilt to the normal and direction), each side of the bbox (by one
    line through the lines facing that way where every level has one, else the extreme point; deg > 0:
    it opens as the offset grows), the radius over the round levels when 3 or more are (per mm and half-angle; the
    others dropped as not round) and the area."""
    if (P is None) == (V is None or F is None):
        raise FitError("slices: give the cloud P (with N), or the mesh V and F")
    t = np.asarray(offsets, float).ravel()
    if not 1 <= len(t) <= MAX_LEVELS:
        raise FitError("slices: %d offsets, 1 to %d expected" % (len(t), MAX_LEVELS))
    fr = _frame(axis, 0.0, plane, None)
    order = np.argsort(t, kind="stable")
    levels, raw = [], []
    for k in order:
        fk = (fr[0] + t[k] * fr[1],) + fr[1:]
        r = _cut_cloud(P, N, fk, width, None, 1.0, box, False) if P is not None else _cut_mesh(V, F, fk, box, 1.0, False)
        chs = [_summary(c, fk, primitives, axis_line) for c in r["chains"] if c["closed"] or not closed_only]
        raw.append(chs)
        levels.append({"offset": float(t[k]), "n_in": r["n_in"], "n_used": r["n_used"],
                       "dropped_share": r["dropped_share"], "chains": chs})
    feats = []
    for i, f in enumerate(_link(raw)):
        S, tf = [raw[li][ci] for li, ci in f["levels"]], np.array([levels[li]["offset"] for li, _ in f["levels"]])
        trend, drops = _trends(S, tf, fr) if len(S) >= 3 else (None, [])
        feats.append({"id": "F%d" % (i + 1), "closed": f["closed"], "trend": trend, "dropped_levels": drops,
                      "levels": [{"offset": levels[li]["offset"], "chain": ci} for li, ci in f["levels"]]})
        feats[-1]["text"] = _feature_text(feats[-1], tf)
    text = []
    for lv in levels:
        for ci, c in enumerate(lv["chains"]):
            text.append("at %.3f C%d: %s, centre (%.3f, %.3f), size %.3f x %.3f%s%s%s" % (
                lv["offset"], ci + 1, "closed" if c["closed"] else "open", *c["centre"], *c["size"],
                ", area %.3f" % c["area"] if c["closed"] else "",
                ", circle r %.3f rms %.3f" % (c["circle"]["r"], c["circle"]["rms"]) if c["circle"] else "",
                ", %d lines %d arcs" % (c["_pr"]["lines"], c["_pr"]["arcs"]) if "_pr" in c else ""))
            c.pop("_pr", None)
    res = {"plane": _plane_out(fr), "offsets": t, "levels": levels, "features": feats,
           "text": text + [f.pop("text") for f in feats]}
    return _py(res)


# ------------------------------------------------------------------ contours of a mask

TRACE_TOL_CELLS, TRACE_TOL_MIN = 3.0, 0.1   # contour's tolerance: max(3 cells, 0.1 mm) unless given
TRACE_POINTS = 300              # a loop of up to this many vertices goes to the splitter whole, a longer one as
                                # means of runs of ceil(n / TRACE_POINTS) vertices, at most TRACE_RUN
TRACE_RUN = 8                   # the cap on that k (runs are k or k + 1 long): at 10 a 3.3 mm fillet at 0.1 mm
                                # cells reads r 0.12 off
STEPS = np.array([[1, 0], [0, 1], [-1, 0], [0, -1]])   # E, N, W, S in (x, y) of the cells' corners


def view_mask(P, N=None, axis=None, side=1, view=None, pix=0.1, box=None, band=None):
    """The cells a view of the cloud P occupies: a `pix` mm cell holds True when one point or more
    falls in it. The view and the grid are face_map's: axis (0/1/2) with side ±1, or view =
    (origin, normal, u) looking against `normal`, (u, v, h) with h growing towards the viewer; with
    N, the points whose normal faces away from the viewer are dropped, and a steep wall facing it
    stays, so a hole's or a recess's opening ends at its walls; box = (u0, u1, v0, v1)
    crops, without it the grid spans the points kept plus 1 mm; band = (lo, hi) keeps the points
    with lo <= h < hi. Returns the mask (rows along v, columns along u) and the grid: u0, v0 (the
    corner of cell [0, 0]), pix, the points it had and kept (n_in, n_used, dropped_share; dropped:
    facing_away, outside_box, outside_band, each point counted once, under the first), and with
    view the frame (origin, u, v, normal) that takes (u, v, h) back to P's."""
    if view is None and axis is None:
        raise FitError("view_mask: give axis (0, 1, 2) with side, or view=(origin, normal, u)")
    P = np.asarray(P, float)
    o, R, _, _, S, keep = pcv._view(P, None, axis, side, view)
    if N is not None:
        keep = np.asarray(N, float) @ R[2] >= 0
    dropped = {"facing_away": int((~keep).sum()), "outside_box": 0, "outside_band": 0}
    if box is not None:
        inside = pcv._in_box(S, box)
        dropped["outside_box"] = int((keep & ~inside).sum())
        keep &= inside
    if band is not None:
        inside = (S[:, 2] >= band[0]) & (S[:, 2] < band[1])
        dropped["outside_band"] = int((keep & ~inside).sum())
        keep &= inside
    if not keep.any():
        raise FitError("view_mask: none of the %d points is left (%s): widen box= or band=, or check the view"
                       % (len(P), ", ".join("%d %s" % (v, k.replace("_", " ")) for k, v in dropped.items() if v)))
    (u0, _, v0, _, nu, nv), iu, iv = pcv._cells(S[keep], box, pix)
    mask = np.zeros((nv, nu), bool)
    mask[iv, iu] = True
    n_used = int(keep.sum())
    grid = {"u0": u0, "v0": v0, "pix": float(pix), "n_in": len(P), "n_used": n_used,
            "dropped_share": 1.0 - n_used / len(P), "dropped": dropped}
    if view is not None:
        grid["frame"] = {"origin": o, "u": R[0], "v": R[1], "normal": R[2]}
    return mask, _py(grid)


def _borders(M):
    """The loops between the occupied and the empty cells of the mask M, padded with empty cells all
    round. Each crack (a side shared by an occupied and an empty cell) is directed with its occupied
    cell on the left and goes in the lattice of the cells' corners (x along the columns, y along the
    rows). At the corner a crack ends at, its loop turns left when the cell ahead on the left is
    empty, goes on when the one ahead on the right is, and turns right otherwise: where two occupied
    cells meet only at a corner, the loop turns round the one it follows, so occupied cells join
    across their sides only (4-connected) and empty ones across their corners too (8-connected), the
    consistent pair of digital topology [Kong & Rosenfeld 1989]. Each loop then parts one component of
    occupied cells from one of empty cells: it is that occupied component's outer border, counter-
    clockwise, or the border of a hole in it, clockwise [Suzuki & Abe 1985]. A loop's vertices are its
    cracks' midpoints, halfway between the centres of the cells the crack parts, as marching squares
    puts them, the two-dimensional case of [Lorensen & Cline 1987]. Returns the midpoints (x, y), each
    crack's next one, its loop, the occupied component on its left, and each loop's signed area in
    cells."""
    Mp = np.pad(np.asarray(M, bool), 1)
    up, dn, rt, lf = Mp[1:], Mp[:-1], Mp[:, 1:], Mp[:, :-1]
    xy, cells, d = [], [], []
    for k, (r, c) in enumerate((np.nonzero(up & ~dn), np.nonzero(lf & ~rt), np.nonzero(dn & ~up),
                                np.nonzero(rt & ~lf))):
        # E along y = r + 1 above cell (r + 1, c); N along x = c + 1 right of cell (r, c); W along
        # y = r + 1 below cell (r, c); S along x = c + 1 left of cell (r, c + 1)
        start, cell = [(np.c_[c, r + 1], np.c_[r + 1, c]), (np.c_[c + 1, r], np.c_[r, c]),
                       (np.c_[c + 1, r + 1], np.c_[r, c]), (np.c_[c + 1, r + 1], np.c_[r, c + 1])][k]
        xy.append(start)
        cells.append(cell)
        d.append(np.full(len(r), k))
    xy, cells, d = np.concatenate(xy), np.concatenate(cells), np.concatenate(d)
    end, ahead, left = xy + STEPS[d], STEPS[d], STEPS[(d + 1) % 4]

    def cell_at(q):
        """The cell in quadrant q (±1, ±1) of each crack's end corner."""
        return Mp[end[:, 1] + (q[:, 1] - 1) // 2, end[:, 0] + (q[:, 0] - 1) // 2]
    nd = np.where(~cell_at(ahead + left), (d + 1) % 4, np.where(~cell_at(ahead - left), d, (d + 3) % 4))
    ids = np.full((4,) + tuple(np.add(Mp.shape, 1)), -1)
    ids[d, xy[:, 1], xy[:, 0]] = np.arange(len(d))
    nxt = ids[nd, end[:, 1], end[:, 0]]
    mid = xy + STEPS[d] / 2
    n = len(d)
    _, loop = connected_components(coo_matrix((np.ones(n), (np.arange(n), nxt)), (n, n)), directed=False)
    area = np.bincount(loop, mid[:, 0] * mid[nxt, 1] - mid[nxt, 0] * mid[:, 1]) / 2
    comp = ndimage.label(Mp)[0][cells[:, 0], cells[:, 1]]
    return mid, nxt, loop, comp, area


def _corners(pr):
    """A loop's corners in its order: each sharp corner between two lines, and each fillet, an arc
    tangent to the lines either side of it (within tol) that are not near parallel, at the corner it
    rounds (primitives' fillets that have a corner); and the indices of the arcs that are no fillet."""
    k = len(pr["pieces"])
    out = [(c["pieces"][0] + 0.5, {"at": c["at"], "fillet": None}) for c in pr["corners"]]
    out += [(f["pieces"][1], {"at": f["corner"], "fillet": {
        "r": f["r"], "centre": f["centre"], "from": f["tangent_points"][0], "to": f["tangent_points"][1]}})
            for f in pr["fillets"] if f["corner"] is not None]
    filleted = {f["pieces"][1] for f in pr["fillets"] if f["corner"] is not None}
    free = [i for i in range(k) if pr["pieces"][i]["kind"] == "arc" and i not in filleted]
    return [c for _, c in sorted(out, key=lambda t: t[0])], free


def _trace_dev(X, b, pieces):
    """Each vertex of the loop X's distance from the piece its run went into, the nearer one for a run
    two pieces share at their breakpoint (b: each run's first vertex; a piece holds n runs from the
    one at range[0], round the loop): from a line, across it; from an arc, off its circle."""
    dev, B = np.full(len(X), np.inf), np.r_[b, b + len(X), 2 * len(X)]
    for p in pieces:
        idx = np.arange(B[p["range"][0]], B[p["range"][0] + p["n"]]) % len(X)
        D = X[idx] - p["centre"]
        e = np.abs(D @ np.array([-p["direction"][1], p["direction"][0]])) if p["kind"] == "line" else \
            np.abs(np.linalg.norm(D, axis=1) - p["r"])
        dev[idx] = np.minimum(dev[idx], e)
    return dev


def _loop_text(i, lp, free, tol):
    head = "C%d %s, area %.3f mm2, u %.3f..%.3f, v %.3f..%.3f%s: " % (
        i + 1, "hole in C%d" % (lp["parent"] + 1) if lp["hole"] else "outer", lp["area"], *lp["bbox"],
        ", its %d vertices read as %d means of runs of %d or %d" % (lp["n"], lp["read"], lp["run"], lp["run"] + 1)
        if lp["run"] > 1 else "")
    if lp["circle"]:
        c = lp["circle"]
        body = "circle d %.3f (r %.3f), centre (%.3f, %.3f), rms %.3f" % (2 * c["r"], c["r"], *c["centre"], c["rms"])
    else:
        pc = lp["primitives"]
        body = "%d lines (%s), %d arcs; corners: %s; free arcs: %s" % (
            sum(p["kind"] == "line" for p in pc), ", ".join("%.3f" % p["length"] for p in pc if p["kind"] == "line"),
            sum(p["kind"] == "arc" for p in pc),
            ", ".join("(%.3f, %.3f) %s" % (*c["at"], "R %.3f" % c["fillet"]["r"] if c["fillet"] else "sharp")
                      for c in lp["corners"]) or "none",
            ", ".join("R %.3f %.2f deg via (%.3f, %.3f)" % (pc[j]["r"], pc[j]["angle_deg"], *pc[j]["mid"])
                      for j in free) or "none")
    return head + body + "; largest deviation %.3f at (%.3f, %.3f)%s" % (
        lp["max_dev"], *lp["max_dev_at"], ", over tol %.3f: the shape misses the trace there" % tol
        if lp["max_dev"] > tol else "")


def contour(mask, grid, tol=None, loops=4, min_area=None):
    """The loops of a mask of cells (view_mask's, or a face_map region's or hole's) read as shapes.
    grid: u0, v0 (the corner of cell [0, 0]) and pix; rows go along v, columns along u. The loops are
    the borders between occupied and empty cells (_borders: occupied cells 4-connected, empty ones
    8-connected, so two regions that touch at a corner are two loops), their vertices at the middles
    of the cells' shared sides; a loop is an outer border or a hole in the outer border around it,
    one level deep: an outer border inside a hole has no parent. Loops holding under min_area mm² of
    cells (face_map's, 2; the polygon through the sides' middles is half a cell less) are dropped,
    and of the rest the `loops` largest are read; both cuts are counted (n_in, n_used,
    dropped_share; dropped: small, past_limit). A loop is one circle when pcfit's circle through its
    vertices keeps them within tol (max) and tol/2 (rms), so a polygon whose corners stay that close
    to a circle is one (at pix 0.1, tol 0.3: a square 2 x 2 is a circle d 2.295, a hexagon 5 across
    flats one d 5.268, a square 2.2 turned 10 degrees 2 arcs; at pix 0.05 all three are lines with
    sharp corners). Otherwise it is pcsec.primitives' lines and arcs at that tol, by default
    max(3·pix, 0.1): the trace steps by about pix/2, a scan's mask adds a cell or so of ragged edge,
    and each piece is fitted to all of its points, so it is placed finer than a cell. The splitter
    reads a loop of up to TRACE_POINTS (300) vertices whole, and a longer one as means of runs of k =
    ceil(n/300) vertices, at most TRACE_RUN (8): 150 to 300 means up to 2400 vertices, n/8 past
    that; the runs are k or k + 1 long. Its time grows with the square of the points it reads on a
    ragged or rounded loop. Within tol fewer pieces win: an arc carried along a short side strays
    from it by less than tol, so a slot whose sides are a dozen cells or fewer mostly reads as arcs
    alone.
    Per loop, largest first: hole, parent (the index of the loop it is a hole in, or None), area
    (mm², the polygon's), bbox (u0, u1, v0, v1), n (vertices), read and run (the points the shape
    was fitted to and the vertices per point: n and 1 when read whole, the text says when not),
    circle (centre, r, rms, max) or None, primitives (the pieces as primitives gives them: lines
    with start, end, length, centre, direction; arcs with centre, r, angle_deg and mid, the arc's
    middle, which shows the side it bows to; their n, range, rms and max are of the points read),
    corners in the loop's order (at: where the lines meet; fillet: r, centre, and from and to, where
    it touches the lines, or None for a sharp corner), and max_dev, the largest distance of the
    trace's own vertices from its circle or from its pieces (_trace_dev), at max_dev_at; the text
    says when that is over tol. Two lines that turn back the way they came (under 3 degrees from
    parallel: a narrow strip's long sides) meet at no corner. An arc tangent to two lines is a
    fillet with the corner it rounds unless the lines are near parallel (primitives' rule: under 3
    degrees apart, or crossing farther from the arc's centre than the loop is across); any other arc
    (a slot's end, a half circle) is a free arc."""
    M = np.asarray(mask, bool)
    if M.ndim != 2:
        raise FitError("contour: a 2-D mask of cells is needed (rows along v, columns along u), got shape %s"
                       % (M.shape,))
    pix, uv0 = float(grid["pix"]), np.array([grid["u0"], grid["v0"]], float)
    tol = max(TRACE_TOL_CELLS * pix, TRACE_TOL_MIN) if tol is None else float(tol)
    min_area = pcv.MIN_AREA if min_area is None else float(min_area)
    res = {"loops": [], "tol": tol, "n_in": 0, "n_used": 0, "dropped_share": 0.0,
           "dropped": {"small": 0, "past_limit": 0}}
    frees = []                                           # per loop, the indices of its free arcs
    if M.any():
        mid, nxt, of, comp, area = _borders(M)
        # the polygon through the sides' middles cuts an eighth of a cell at each convex corner and adds
        # one at each concave one, four more convex than concave: half a cell under the cells it encloses
        cells = np.abs(area) + 0.5
        area = area * pix * pix
        order = np.lexsort((mid[:, 0], mid[:, 1]))
        start = order[np.unique(of[order], return_index=True)[1]]   # each loop's vertex lowest in v, then u
        rank = np.lexsort((mid[start, 0], mid[start, 1], -np.abs(area)))
        big = [L for L in rank if cells[L] * pix * pix >= min_area]   # face_map's cut: cells x cell area
        took = big[:loops]
        res.update(n_in=len(area), n_used=len(took), dropped_share=1.0 - len(took) / len(area),
                   dropped={"small": len(area) - len(big), "past_limit": len(big) - len(took)})
        outer = {}
        for L in took:
            seq, i = [start[L]], nxt[start[L]]
            while i != start[L]:
                seq.append(i)
                i = nxt[i]
            X = uv0 + (mid[seq] - 1) * pix
            hole = bool(area[L] < 0)
            if not hole:
                outer[comp[start[L]]] = len(res["loops"])
            lp = {"hole": hole, "parent": outer[comp[start[L]]] if hole else None, "area": float(abs(area[L])),
                  "bbox": [X[:, 0].min(), X[:, 0].max(), X[:, 1].min(), X[:, 1].max()], "n": len(X),
                  "read": len(X), "run": 1, "circle": None, "primitives": [], "corners": []}
            try:
                f = pcfit.circle(X, k=0)
            except FitError:
                f = None
            e = None if f is None else np.linalg.norm(X - f["centre"], axis=1) - f["r"]
            if f is not None and np.abs(e).max() <= tol and f["sigma"] <= tol / 2:
                w = int(np.argmax(np.abs(e)))
                lp.update(circle={"centre": f["centre"], "r": f["r"], "rms": f["sigma"], "max": float(abs(e[w]))},
                          max_dev=float(abs(e[w])), max_dev_at=X[w])
                free = []
            else:
                run = min(TRACE_RUN, -(-len(X) // TRACE_POINTS))
                b = np.round(np.linspace(0, len(X), len(X) // run + 1)[:-1]).astype(int)   # each run's first vertex
                Y = np.add.reduceat(X, b, 0) / np.diff(np.r_[b, len(X)])[:, None]
                pr = primitives(Y, closed=True, tol=tol)
                lp["corners"], free = _corners(pr)
                dev = _trace_dev(X, b, pr["pieces"])
                w = int(np.argmax(dev))
                lp.update(read=len(Y), run=int(run), primitives=pr["pieces"], max_dev=float(dev[w]), max_dev_at=X[w])
            frees.append(free)
            res["loops"].append(lp)
    res["text"] = ["contour of a %d x %d mask at pix %.3f, tol %.3f: %d loops (%d outer, %d holes) of %d; dropped %d "
                   "under %.3f mm2, %d past the largest %d" % (
                       M.shape[1], M.shape[0], pix, tol, res["n_used"], sum(not lp["hole"] for lp in res["loops"]),
                       sum(lp["hole"] for lp in res["loops"]), res["n_in"], res["dropped"]["small"], min_area,
                       res["dropped"]["past_limit"], loops)]
    res["text"] += [_loop_text(i, lp, free, tol) for i, (lp, free) in enumerate(zip(res["loops"], frees))]
    return _py(res)


# ------------------------------------------------------------------ pictures

def _canvas(X, px, grid):
    """A white image of the points X in (u, v) at px pixels across its longer side, with a margin of
    6 % of it (at least 1 mm) for the labels, a grid every `grid` mm (ten times coarser until its
    lines are 6 pixels apart), and the map from (u, v) to pixels."""
    from PIL import Image, ImageDraw
    m = max(1.0, 0.06 * float(np.ptp(X, 0).max()))
    lo, hi = X.min(0) - m, X.max(0) + m
    sc = px / max(hi[0] - lo[0], hi[1] - lo[1], 1e-6)
    W, H = int((hi[0] - lo[0]) * sc) + 1, int((hi[1] - lo[1]) * sc) + 1
    im = Image.new("RGB", (W, H), "white")
    dr = ImageDraw.Draw(im)
    g = grid
    while g * sc < 6:
        g *= 10
    for x in np.arange(np.ceil(lo[0] / g) * g, hi[0], g):
        dr.line([((x - lo[0]) * sc, 0), ((x - lo[0]) * sc, H)], fill=(225, 225, 225))
    for y in np.arange(np.ceil(lo[1] / g) * g, hi[1], g):
        dr.line([(0, H - (y - lo[1]) * sc), (W, H - (y - lo[1]) * sc)], fill=(225, 225, 225))

    def to(X):
        X = np.atleast_2d(np.asarray(X, float))
        return np.c_[(X[:, 0] - lo[0]) * sc, H - (X[:, 1] - lo[1]) * sc]
    return im, dr, to, g


def _dots(im, xy, col):
    from PIL import Image
    a = np.array(im)
    q = np.round(xy).astype(int)
    for dx in (0, 1):
        for dy in (0, 1):
            a[np.clip(q[:, 1] + dy, 0, a.shape[0] - 1), np.clip(q[:, 0] + dx, 0, a.shape[1] - 1)] = col
    im.paste(Image.fromarray(a))


def _arc_points(p, k=48):
    c, r = np.asarray(p["centre"]), p["r"]
    a0 = np.arctan2(p["start"][1] - c[1], p["start"][0] - c[0])
    half = np.angle(np.exp(1j * (np.arctan2(p["mid"][1] - c[1], p["mid"][0] - c[0]) - a0)))
    a = a0 + np.linspace(0, 2 * half, k)
    return c + r * np.c_[np.cos(a), np.sin(a)]


def _plot(title, t, y, keep, fit, w=300, h=190):
    """A small plot of y over t: kept levels black, dropped ones red, the trend blue."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), "white")
    dr = ImageDraw.Draw(im)
    F = pcv._font(12)
    L, R, T, B = 62, 8, 20, 22
    ys = np.r_[y, [fit[0], fit[1]] if fit else []]
    t0, t1 = float(t.min()), float(max(t.max(), t.min() + 1e-9))
    y0, y1 = float(ys.min()), float(ys.max())
    pad = max((y1 - y0) * 0.1, 1e-4)
    y0, y1 = y0 - pad, y1 + pad

    def X(v):
        return L + (v - t0) / (t1 - t0) * (w - L - R)

    def Y(v):
        return h - B - (v - y0) / (y1 - y0) * (h - T - B)
    dr.rectangle([L, T, w - R, h - B], outline=(150, 150, 150))
    dr.text((4, 2), title, fill=(0, 0, 0), font=F)
    dr.text((2, T - 2), "%.3f" % y1, fill=(90, 90, 90), font=F)
    dr.text((2, h - B - 12), "%.3f" % y0, fill=(90, 90, 90), font=F)
    dr.text((L, h - B + 4), "%.2f" % t0, fill=(90, 90, 90), font=F)
    dr.text((w - R - 40, h - B + 4), "%.2f" % t1, fill=(90, 90, 90), font=F)
    if fit:
        dr.line([(X(t0), Y(fit[0])), (X(t1), Y(fit[1]))], fill=(40, 80, 220), width=2)
    for tt, yy, k in zip(t, y, keep):
        dr.ellipse([X(tt) - 3, Y(yy) - 3, X(tt) + 3, Y(yy) + 3], fill=(0, 0, 0) if k else (220, 20, 60))
    return im


def _stack_picture(out, res, grid):
    from PIL import Image, ImageDraw
    lv = [l for l in res["levels"] if l["chains"]]
    if not lv:
        im = Image.new("RGB", (600, 100), "white")
        pcv._titled(im, "no contours at any level").save(out)
        return
    im, dr, to, g = _canvas(np.concatenate([np.asarray(c["uv"]) for l in lv for c in l["chains"]]), 900, grid)
    t = np.array([l["offset"] for l in res["levels"]])
    span = max(t.max() - t.min(), 1e-9)
    for l in lv:
        col = tuple(int(c) for c in pcv.ramp(np.array([(l["offset"] - t.min()) / span]))[0])
        for c in l["chains"]:
            _dots(im, to(c["uv"]), col)
    dr = ImageDraw.Draw(im)
    F = pcv._font(16)
    for f in res["features"]:
        cs = [res["levels"][[l["offset"] for l in res["levels"]].index(x["offset"])]["chains"][x["chain"]]["centre"]
              for x in f["levels"]]
        q = to(np.mean(cs, 0))[0]
        dr.text((q[0] + 4, q[1] - 8), f["id"], fill=(0, 0, 0), font=F)
    panels = []
    for f in [f for f in res["features"] if f["trend"]][:3]:
        tr = f["trend"]
        series = []
        if "centre" in tr:
            C = np.array(tr["centre"]["values"])
            series += [("%s centre %s" % (f["id"], nm), tr["centre"], C[:, j], "centre", j)
                       for j, nm in ((0, "u"), (1, "v"))]
        series += [("%s %s (%s)" % (f["id"], k, v["by"]), v, np.array(v["values"]), k, None)
                   for k, v in tr["sides"].items()]
        if "radius" in tr:
            series.append(("%s radius" % f["id"], tr["radius"], np.array(tr["radius"]["values"]), "radius", None))
        for title, v, y, what, j in series:
            gone = {d["offset"] for d in f["dropped_levels"] if d["what"] == what}
            ts = np.array(v["offsets"])
            fit = (v["from"], v["to"]) if j is None else (v["from"][j], v["to"][j])
            panels.append(_plot(title, ts, y, [x not in gone for x in ts], fit))
    cols = 3
    rows = -(-len(panels) // cols)
    side = Image.new("RGB", (cols * 300 if panels else 1, max(im.height, rows * 190)), "white")
    for i, p in enumerate(panels):
        side.paste(p, ((i % cols) * 300, (i // cols) * 190))
    full = Image.new("RGB", (im.width + side.width, max(im.height, side.height)), "white")
    full.paste(im, (0, 0))
    full.paste(side, (im.width, 0))
    ft = res["text"][len(res["text"]) - len(res["features"]):]
    pcv._titled(full, "Contours at %d offsets %.3f (blue) .. %.3f (red), grid %g mm; %d features, those over 3 levels "
                "or more: " % (len(t), t.min(), t.max(), g, len(ft))
                + " | ".join(x for f, x in zip(res["features"], ft) if f["trend"]), size=15).save(out)


def picture(out, res, P=None, grid=1.0):
    """A picture of an answer. Of slice_cloud or slice_mesh: the chains (P's layer under them in grey
    when given), each chain's lines (blue, length) and arcs (red, R) — a chain's own "primitives"
    when it has them, else primitives() with its defaults — on a `grid` mm grid. Of slices: the
    contours of every level coloured by offset with the features' ids, and beside them the trends
    of up to 3 features (centre, sides, radius over the offset; dropped levels red)."""
    from PIL import ImageDraw
    if "levels" in res:
        _stack_picture(out, res, grid)
        return
    ch = res["chains"]
    im, dr, to, g = _canvas(np.concatenate([np.asarray(c["uv"]) for c in ch]) if ch else np.zeros((1, 2)), 1400, grid)
    pl = res["plane"]
    if P is not None and "width" in res:
        o, n = np.asarray(pl["origin"]), np.asarray(pl["normal"])
        Q = np.asarray(P, float)
        Q = Q[np.abs((Q - o) @ n) <= res["width"] / 2] - o
        _dots(im, to(np.c_[Q @ np.asarray(pl["u"]), Q @ np.asarray(pl["v"])]), (190, 190, 190))
    lines = [res["text"][0]]
    for i, c in enumerate(ch):
        _dots(im, to(c["uv"]), (0, 0, 0))
        pr = c.get("primitives")
        if not (isinstance(pr, dict) and "pieces" in pr):
            try:
                pr = _primitives(c["uv"], closed=c["closed"])
            except FitError as e:
                lines.append("C%d: %s" % (i + 1, e))
                continue
        dr = ImageDraw.Draw(im)
        F = pcv._font(14)
        for p in pr["pieces"]:
            if p["kind"] == "line":
                a, b = to([p["start"], p["end"]])
                dr.line([tuple(a), tuple(b)], fill=(40, 80, 220), width=2)
                dr.text(tuple((a + b) / 2 + 4), "%.3f" % p["length"], fill=(40, 80, 220), font=F)
            else:
                dr.line([tuple(q) for q in to(_arc_points(p))], fill=(220, 20, 60), width=2)
                dr.text(tuple(to(p["mid"])[0] + 4), "R%.3f" % p["r"], fill=(220, 20, 60), font=F)
        for c_ in pr["corners"]:
            q = to(c_["at"])[0]
            dr.ellipse([q[0] - 4, q[1] - 4, q[0] + 4, q[1] + 4], outline=(0, 140, 0), width=2)
        lines.append("C%d: %s" % (i + 1, pr["text"][0]))
    pcv._titled(im, "; ".join(lines) + "; grid %g mm" % g, size=16).save(out)
