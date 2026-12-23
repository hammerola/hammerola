"""pcv — Python side of the point-cloud tools: read pcl's PLY, look at it, cut sections.

    import sys; sys.path.insert(0, r"<skill>/scripts"); import pcv
    P, N, T = pcv.read_ply("merged.ply")          # points, normals (or None), tag (or None)
    V, F, VN = pcv.read_mesh("scan.stl")          # a mesh: vertices, triangles, vertex normals
    pcv.render("view.png", P, N, view=(235, 28), tag=T)      # shaded or coloured by tag
    pcv.section_png("sec.png", P, axis=0, value=10.0, width=0.15, tag=T, box=(y0,y1,z0,z1))
    pcv.annotate("ask.png", "view.png", marks=[(x,y,"A"),...])  # see references/pointcloud.md: asking the owner
    res = pcv.face_map("face.png", P, N, axis=2, side=-1)  # one face: levels, regions, holes, measured
    res = pcv.face_map(None, P, N, axis=2, side=-1, contours=True)  # no picture; each region's "shape"

Everything is numpy; Pillow for pictures; scipy for face_map; contours=True takes pcsec.py beside it.
"""
import os
import sys

import numpy as np

PALETTE = np.array([
    (31, 119, 180), (214, 39, 40), (44, 160, 44), (255, 127, 14), (148, 103, 189),
    (140, 86, 75), (227, 119, 194), (23, 190, 207), (188, 189, 34), (127, 127, 127)], np.uint8)


def read_ply(path):
    raw = open(path, "rb").read()
    end = raw.index(b"end_header\n") + 11
    head = raw[:end].decode("ascii").splitlines()
    n = 0
    props = []
    invert = False
    for l in head:
        t = l.split()
        if t[:2] == ["element", "vertex"]:
            n, invert = int(t[2]), True
        elif t[:1] == ["element"]:
            invert = False
        elif t[:1] == ["property"] and invert and t[1] != "list":
            props.append((t[2], {"float": "<f4", "double": "<f8", "int": "<i4", "uchar": "<u1",
                                 "uint": "<u4", "short": "<i2", "ushort": "<u2"}.get(t[1], "<f4")))
    a = np.frombuffer(raw, np.dtype(props), count=n, offset=end)
    names = a.dtype.names
    P = np.stack([a["x"], a["y"], a["z"]], 1).astype(np.float64)
    N = np.stack([a["nx"], a["ny"], a["nz"]], 1).astype(np.float64) if "nx" in names else None
    T = a["tag"].astype(np.int64) if "tag" in names else None
    return P, N, T


_PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "<i2", "int16": "<i2",
              "ushort": "<u2", "uint16": "<u2", "int": "<i4", "int32": "<i4", "uint": "<u4", "uint32": "<u4",
              "float": "<f4", "float32": "<f4", "double": "<f8", "float64": "<f8"}


def read_mesh(path):
    """A triangle mesh: vertices V (m×3), faces F (k×3 int) and vertex normals VN (m×3, unit, the
    faces' normals weighted by their areas). A binary STL, whose corners are welded into one vertex
    where their coordinates are equal, or a binary little-endian PLY with a vertex element followed
    by a face element of triangles."""
    raw = open(path, "rb").read()
    if raw[:4] == b"ply\n":
        end = raw.index(b"end_header\n") + 11
        elems = []
        for line in raw[:end].decode("ascii").splitlines():
            t = line.split()
            if t[:1] == ["format"] and t[1] != "binary_little_endian":
                raise ValueError("%s: %s PLY, only binary_little_endian is read" % (path, t[1]))
            if t[:1] == ["element"]:
                elems.append((t[1], int(t[2]), []))
            elif t[:1] == ["property"]:
                elems[-1][2].append(t[1:])
        if [e[0] for e in elems[:2]] != ["vertex", "face"] or len(elems[1][2]) != 1 or elems[1][2][0][0] != "list":
            raise ValueError("%s: a vertex element followed by a face list is expected" % path)
        (_, nv, vp), (_, nf, ((_, ct, it, _),)) = elems[:2]
        a = np.frombuffer(raw, np.dtype([(p[-1], _PLY_TYPES[p[0]]) for p in vp]), nv, end)
        f = np.frombuffer(raw, np.dtype([("c", _PLY_TYPES[ct]), ("i", _PLY_TYPES[it], 3)]), nf, end + a.nbytes)
        if (f["c"] != 3).any():
            raise ValueError("%s: faces are not all triangles" % path)
        V, F = np.stack([a["x"], a["y"], a["z"]], 1).astype(np.float64), f["i"].astype(np.int64)
    else:
        n = int(np.frombuffer(raw, "<u4", 1, 80)[0]) if len(raw) >= 84 else -1
        if len(raw) != 84 + 50 * n:
            raise ValueError("%s: neither a binary STL nor a PLY" % path)
        T = np.frombuffer(raw, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), n, 84)
        corners = np.ascontiguousarray(T["v"].reshape(-1, 3) + np.float32(0))   # + 0: -0.0 welds with 0.0
        _, first, inv = np.unique(corners.view(np.dtype((np.void, 12))).ravel(), return_index=True,
                                  return_inverse=True)
        V, F = corners[first].astype(np.float64), inv.reshape(-1, 3).astype(np.int64)
    FN = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])    # length = twice the face's area
    VN = np.stack([np.bincount(F.ravel(), weights=np.repeat(FN[:, j], 3), minlength=len(V)) for j in range(3)], 1)
    ln = np.linalg.norm(VN, axis=1)
    VN[ln > 0] /= ln[ln > 0, None]
    return V, F, VN


def write_ply(path, P, N=None, T=None):
    cols = [("x", "<f4"), ("y", "<f4"), ("z", "<f4")]
    if N is not None:
        cols += [("nx", "<f4"), ("ny", "<f4"), ("nz", "<f4")]
    if T is not None:
        cols += [("tag", "<i4")]
    a = np.empty(len(P), np.dtype(cols))
    a["x"], a["y"], a["z"] = P.T
    if N is not None:
        a["nx"], a["ny"], a["nz"] = N.T
    if T is not None:
        a["tag"] = T
    hdr = "ply\nformat binary_little_endian 1.0\nelement vertex %d\n" % len(P)
    hdr += "".join("property %s %s\n" % ("int" if t == "<i4" else "float", n) for n, t in cols)
    hdr += "end_header\n"
    with open(path, "wb") as f:
        f.write(hdr.encode())
        f.write(a.tobytes())


def view_basis(azim, elev):
    a, e = np.radians(azim), np.radians(elev)
    f = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
    up = np.array([0.0, 0.0, 1.0]) if abs(f[2]) < 0.95 else np.array([0.0, 1.0, 0.0])
    r = np.cross(up, f); r /= np.linalg.norm(r)
    return r, np.cross(f, r), f


def render(path, P, N=None, view=(235.0, 28.0), px=1000, tag=None, values=None, lo=None, hi=None,
           colours=None, grid=None, title=None):
    """Splat render seen FROM direction `view` (azimuth, elevation in degrees).
    Shading from normals; tint by `tag` (categorical) or `values` (blue..red ramp).
    Returns a projector proj(xyz)->(u,v) pixel coords, so callers can annotate the image."""
    from PIL import Image, ImageDraw
    r, u, f = view_basis(*view)
    A, B, D = P @ r, P @ u, P @ f
    a0, a1, b0, b1 = A.min(), A.max(), B.min(), B.max()
    sc = (px - 60) / max(a1 - a0, b1 - b0)
    W, H = int((a1 - a0) * sc) + 60, int((b1 - b0) * sc) + 60
    xi = np.clip(((A - a0) * sc + 30).astype(int), 0, W - 1)
    yi = np.clip((H - 30 - (B - b0) * sc).astype(int), 0, H - 1)
    flat = yi * W + xi
    o = np.lexsort((-D, flat))                 # nearest to the viewer first
    fs = flat[o]
    first = np.ones(len(fs), bool); first[1:] = fs[1:] != fs[:-1]
    win = o[first]
    sh = np.full(len(win), 0.8)
    if N is not None:
        L = np.array([0.3, 0.5, 0.8]); L /= np.linalg.norm(L)
        Lw = L[0] * r + L[1] * u + L[2] * f
        nn = N[win] * np.sign(N[win] @ f + 1e-9)[:, None]
        sh = 0.35 + 0.65 * np.clip(nn @ Lw, 0, 1)
    if colours is not None:
        base = np.asarray(colours, float)[win]
    elif tag is not None:
        base = PALETTE[np.asarray(tag)[win] % len(PALETTE)].astype(float)
    elif values is not None:
        v = np.asarray(values, float)[win]
        lo = np.nanmin(v) if lo is None else lo
        hi = np.nanmax(v) if hi is None else hi
        base = ramp(np.clip((v - lo) / max(hi - lo, 1e-12), 0, 1))
    else:
        base = np.full((len(win), 3), 225.0)
    img = np.full((W * H, 3), 255, np.uint8)
    img[fs[first]] = np.clip(base * sh[:, None], 0, 255).astype(np.uint8)
    im = Image.fromarray(img.reshape(H, W, 3), "RGB")
    dr = ImageDraw.Draw(im)
    if title:
        dr.text((6, 4), title, fill=(0, 0, 0))
    if values is not None:
        dr.text((6, H - 14), f"{lo:.3f} (blue) .. {hi:.3f} (red)", fill=(0, 0, 0))
    im.save(path)

    def proj(X):
        X = np.atleast_2d(X)
        return np.stack([(X @ r - a0) * sc + 30, H - 30 - (X @ u - b0) * sc], 1)
    return proj


def ramp(t):
    t = np.asarray(t)[:, None]
    c0, c1, c2 = np.array([40, 80, 220.]), np.array([235, 235, 235.]), np.array([215, 40, 40.])
    return np.where(t < 0.5, c0 + (c1 - c0) * (t / 0.5), c1 + (c2 - c1) * ((t - 0.5) / 0.5))


def section_png(path, P, axis, value, width=0.15, tag=None, box=None, pix=0.02, grid=1.0, dot=1, title=None):
    """Points within |P[axis]-value| < width/2, drawn in the other two axes at `pix` mm/pixel,
    millimetre grid. Colour by tag: two scans that disagree show as two coloured lines."""
    from PIL import Image, ImageDraw
    a, b = [k for k in range(3) if k != axis]
    m = np.abs(P[:, axis] - value) < width / 2
    Q = P[m]
    if box is None:
        box = (Q[:, a].min() - 1, Q[:, a].max() + 1, Q[:, b].min() - 1, Q[:, b].max() + 1)
    x0, x1, y0, y1 = box
    k = (Q[:, a] >= x0) & (Q[:, a] <= x1) & (Q[:, b] >= y0) & (Q[:, b] <= y1)
    Q = Q[k]
    W, H = int((x1 - x0) / pix) + 1, int((y1 - y0) / pix) + 1
    im = Image.new("RGB", (W, H + 16), "white")
    dr = ImageDraw.Draw(im)
    g = np.ceil(x0 / grid) * grid
    while g <= x1:
        X = int((g - x0) / pix); dr.line([(X, 0), (X, H)], fill=(225, 225, 225)); g += grid
    g = np.ceil(y0 / grid) * grid
    while g <= y1:
        Y = int(H - (g - y0) / pix); dr.line([(0, Y), (W, Y)], fill=(225, 225, 225)); g += grid
    X = ((Q[:, a] - x0) / pix).astype(int)
    Y = (H - (Q[:, b] - y0) / pix).astype(int)
    cols = PALETTE[np.asarray(tag)[m][k] % len(PALETTE)] if tag is not None else np.zeros((len(Q), 3), np.uint8)
    arr = np.asarray(im)
    arr = arr.copy()
    for dx in range(-dot + 1, dot):
        for dy in range(-dot + 1, dot):
            xx, yy = np.clip(X + dx, 0, W - 1), np.clip(Y + dy, 0, H - 1)
            arr[yy, xx] = cols
    im = Image.fromarray(arr)
    dr = ImageDraw.Draw(im)
    ax = "xyz"
    dr.text((4, H + 2), (title or "") + f"  {ax[axis]}={value:.2f}±{width/2:.2f}  horiz {ax[a]} [{x0:.1f},{x1:.1f}]"
            f"  vert {ax[b]} [{y0:.1f},{y1:.1f}]  grid {grid} mm", fill=(0, 0, 0))
    im.save(path)
    return len(Q)


def _font(size):
    """A TrueType font with Cyrillic; PIL's default bitmap font draws Cyrillic as boxes."""
    from PIL import ImageFont
    for f in ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/segoeui.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


def annotate(out, image, marks=(), arrows=(), boxes=(), note=None, scale=1.0):
    """Mark places on a picture for the owner: marks [(u, v, "A")], or [(u, v, "A", (r, g, b))] in
    that colour, arrows [((u0,v0),(u1,v1),"A")] for a dimension to measure (draws a double-headed
    line), boxes [(u0,v0,u1,v1,"B")].
    Coordinates are pixels of `image` (render() returns a projector from mm to pixels)."""
    from PIL import Image, ImageDraw
    F, Fs = _font(22), _font(18)
    im = Image.open(image).convert("RGB")
    if scale != 1.0:
        im = im.resize((int(im.width * scale), int(im.height * scale)))
    dr = ImageDraw.Draw(im)
    red = (220, 20, 60)

    def lab(u, v, t, col=red):
        w = dr.textlength(t, font=F)
        dr.rectangle([u - 3, v - 3, u + w + 5, v + 26], fill=(255, 255, 200), outline=col, width=2)
        dr.text((u + 1, v), t, fill=col, font=F)
    for u, v, t, *col in marks:
        u, v, col = u * scale, v * scale, tuple(col[0]) if col else red
        dr.ellipse([u - 7, v - 7, u + 7, v + 7], outline=col, width=3)
        lab(u + 10, v - 10, t, col)
    for (p0, p1, t) in arrows:
        (u0, v0), (u1, v1) = [(x * scale, y * scale) for x, y in (p0, p1)]
        dr.line([(u0, v0), (u1, v1)], fill=red, width=3)
        d = np.array([u1 - u0, v1 - v0], float); d /= max(np.linalg.norm(d), 1e-9)
        nrm = np.array([-d[1], d[0]])
        for (uu, vv), s in (((u0, v0), 1), ((u1, v1), -1)):
            tip = np.array([uu, vv])
            for side in (1, -1):
                q = tip + s * 12 * d + side * 6 * nrm
                dr.line([tuple(tip), tuple(q)], fill=red, width=3)
        lab((u0 + u1) / 2 + 6, (v0 + v1) / 2 + 6, t)
    for (u0, v0, u1, v1, t) in boxes:
        dr.rectangle([u0 * scale, v0 * scale, u1 * scale, v1 * scale], outline=red, width=3)
        lab(u0 * scale, v0 * scale - 18, t)
    if note:
        pad = Image.new("RGB", (im.width, im.height + 30), "white")
        pad.paste(im, (0, 30)); im = pad
        ImageDraw.Draw(im).text((8, 5), note, fill=(0, 0, 0), font=Fs)
    im.save(out)


# ------------------------------------------------------------------ frames

def plane_families(planes, tol_deg=8.0):
    """Group `pcl planes --json` records by normal direction (sign-agnostic), area-weighted.
    Returns [{'n': unit normal, 'area': total, 'ids': [...], 'pos': {id: n.centroid}, 'facing': {id: ±1}}]
    sorted by area. Three families ~90° apart = a box-like part with a natural frame."""
    import json
    if isinstance(planes, str):
        planes = json.load(open(planes))
    N = np.array([p["n"] for p in planes]); A = np.array([p["area"] for p in planes])
    C = np.array([p["centroid"] for p in planes])
    fams = []
    for i in np.argsort(-A):
        for f in fams:
            if abs(N[i] @ f["n0"]) > np.cos(np.radians(tol_deg)):
                f["ids"].append(int(i)); break
        else:
            fams.append({"n0": N[i], "ids": [int(i)]})
    for f in fams:
        M = sum(A[i] * np.outer(N[i], N[i]) for i in f["ids"])
        n = np.linalg.eigh(M)[1][:, -1]
        f["n"] = n * np.sign(n @ f["n0"])
        f["area"] = float(A[f["ids"]].sum())
        f["pos"] = {i: float(C[i] @ f["n"]) for i in f["ids"]}
        f["facing"] = {i: int(np.sign(N[i] @ f["n"])) for i in f["ids"]}
    fams.sort(key=lambda f: -f["area"])
    return fams


def frame_from_axes(x_dir, z_dir, origin):
    """4x4 world->part transform. x_dir and z_dir are re-orthogonalised (z kept, x projected),
    y = z × x so the frame is right-handed (det +1 — never a mirror). `origin` is the world point
    that becomes (0,0,0); take it from fitted planes, never from a bounding box."""
    z = np.asarray(z_dir, float); z /= np.linalg.norm(z)
    x = np.asarray(x_dir, float); x = x - (x @ z) * z; x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.stack([x, y, z])
    assert np.linalg.det(R) > 0.999
    T = np.eye(4); T[:3, :3] = R; T[:3, 3] = -R @ np.asarray(origin, float)
    return T


def plane_point(n, d):
    n = np.asarray(n, float); return n * d / (n @ n)


def origin_from_planes(planes3):
    """Intersection point of three planes [(n, d), ...] with n·x = d."""
    A = np.array([p[0] for p in planes3], float); b = np.array([p[1] for p in planes3], float)
    return np.linalg.solve(A, b)


# ------------------------------------------------------------------ face maps

LEVEL_COLOURS = [(0, 0, 0), (0, 140, 0), (235, 125, 0), (150, 80, 0), (0, 130, 140), (110, 110, 0)]
EMPTY_COLOUR = (230, 0, 230)
LOOSE_SHAPE = (140, 140, 140)   # a contour's shape that misses its trace by more than tol
MIN_AREA = 2.0                  # mm²: the smallest level, region and empty place of a face map, and loop of a contour


def _view(P, N, axis, side, view):
    """A view's frame and the cloud in it: (o, R, names, zsign, S, facing). R's rows are u, v and the
    normal towards the viewer; S = (P - o) @ R.T has the columns u, v, h; `facing` marks the points
    whose normal is within 45° of the viewer's direction (all of them without N). axis (0/1/2) with
    side ±1: h = side·P[:, axis], u and v the other two axes in increasing index order; view =
    (origin, normal, u): u made square to the normal, v = normal × u."""
    if view is None:                                     # an axis: u, v and h are P's own coordinates
        a, b = [k for k in range(3) if k != axis]
        o, R = np.zeros(3), np.eye(3)[[a, b, axis]] * [[1], [1], [side]]
        names, zsign = ("xyz"[a], "xyz"[b], "xyz"[axis]), side
    else:
        o, n, u = (np.asarray(x, float) for x in view)
        n = n / np.linalg.norm(n)
        u = u - (u @ n) * n
        u = u / np.linalg.norm(u)
        R = np.stack([u, np.cross(n, u), n])
        names, zsign = ("u", "v", "h"), 1
    S = (P - o) @ R.T                                    # columns u, v, h
    facing = np.ones(len(P), bool) if N is None else N @ R[2] > np.cos(np.radians(45.0))
    return o, R, names, zsign, S, facing


def _in_box(S, box):
    u0, u1, v0, v1 = box
    return (S[:, 0] >= u0) & (S[:, 0] < u1) & (S[:, 1] >= v0) & (S[:, 1] < v1)


def _cells(Q, box, pix):
    """The grid of `pix` cells over the (u, v) of the points Q: over box = (u0, u1, v0, v1), or Q's
    extent plus 1 mm. Returns (u0, u1, v0, v1, nu, nv) and each point's column iu and row iv."""
    if box is None:
        u0, v0 = Q[:, :2].min(0) - 1.0
        u1, v1 = Q[:, :2].max(0) + 1.0
    else:
        u0, u1, v0, v1 = box
    nu, nv = int(np.ceil((u1 - u0) / pix)), int(np.ceil((v1 - v0) / pix))
    iu = np.clip(((Q[:, 0] - u0) / pix).astype(int), 0, nu - 1)
    iv = np.clip(((Q[:, 1] - v0) / pix).astype(int), 0, nv - 1)
    return (u0, u1, v0, v1, nu, nv), iu, iv


def face_map(out, P, N, axis=None, side=1, view=None, pix=0.1, box=None, bands=None, tol=None,
             steep_deg=10.0, form="auto", min_area=MIN_AREA, grid=5.0, contours=False):
    """2.5D height map of one face: its levels, each with its plane, the flat regions of each level
    and the empty places in it, measured, and a picture `out` (none when out is None). P, N in the
    part frame; N may be None.
    The map's frame is (u, v, h), h growing towards the viewer. view = (origin, normal, u) looks
    against `normal` (the face's outward normal) along any direction: u is made square to it and
    v = normal × u, so the picture is never mirrored, and `frame` in the answer (origin, u, v,
    normal) takes (u, v, h) back to P's frame as origin + u·u + v·v + h·normal. axis (0/1/2) and
    side ±1 are the short form for an axis: h = side·P[:, axis], u and v the other two axes in
    increasing index order, and the text gives those coordinates; the picture shows u to the
    left in the views from −X, +Y and −Z, where u to the right would mirror it (the title says
    which way u grows). With N, only points whose normal faces the viewer (within 45°) count, so
    side walls and the far face of a thin part drop out.
    box = (u0, u1, v0, v1) crops; without it the map is the face's extent plus 1 mm.
    A `pix` mm cell holds the largest h in it; gaps under the cloud's sampling are closed and take
    the height of the nearest seen cell.
    Noise: cell_noise = 1.4826·median|Δh| / √2 over the pairs of seen cells next to each other
    along u and along v; the level step g (level_step) is max(3·cell_noise, 0.02 mm), or `tol`.
    Steep cells: a cell's slope along u (and v) is the smaller of its two one-sided differences,
    so a step leaves the cells on both sides of it flat while a slope marks its own cells; cells
    steeper than steep_deg take no part in the levels and the regions (`steep`: share of the
    map's cells and count; hatched grey in the picture).
    Levels: the density of the other cells' heights, with a Gaussian kernel of σ g/3, is cut
    where it falls below 10 % of the smaller of the two peaks around the dip, and a level under
    min_area mm² joins the nearer of its neighbours: a tilted or domed face is one level, faces
    a step apart are two. bands = [(lo, hi), ...] in h replaces the levels with the caller's own
    thresholds over all the cells, steep ones included, and no form is taken off.
    Form: form="auto" fits h = c0 + c1·u + c2·v + c3·u² + c4·u·v + c5·v² to the seen cells of the
    largest level, dropping cells beyond 3 robust σ until the set holds, and takes it off every
    cell (giving back its median height) when it is gentle (no steeper than 5° over the map),
    explains those cells better than a plane (F-test of the extra sum of squares, α 0.001) and
    bends (its range less the best plane's, over those cells) by at least g; the levels are then
    found again. form="quadric" or "plane" takes that surface off always, None never. `form`:
    coef (c0..c5, or c0..c2 for a plane), range (over the map), bend, mode (what was taken off,
    None if nothing), levels_before.
    Each level: id, height (the median of its cells' own h), band (its interval of h), range (its
    lowest and highest h) and sigma (1.4826·median absolute deviation), these three in h with the
    form taken off, area, share (of the map's cells); and plane, the least-squares plane through
    its seen cells' own heights: point (over the cells' centroid) and normal (towards the viewer)
    in P's frame, slope_deg (from the line of sight), slope_dir (the unit (u, v) direction it
    rises in), rms. The largest level's plane is a datum face for frame_from_axes.
    Regions: per level, its cells after a small opening, connected, at least min_area mm²: bbox
    (u0, u1, v0, v1), size, centre (of the bbox, u, v), centroid (mean of its cells; in the dict
    only), area, height (median of its cells' own h), fill = area / bbox area,
    corner_r = (u0v0, u1v0, u1v1, u0v1): at each bbox corner, d along the 45° diagonal to the
    region's first cell and r = d / (√2 − 1), the radius of a rounded rectangle's corner; it
    moves in steps of √2·pix / (√2 − 1) ≈ 3.4·pix, and values up to two steps mean a sharp corner;
    slope = median over its cells of its slope in degrees (the gradient of its height averaged
    over about 0.5 mm of its own cells); level (index into levels).
    Holes, the empty places (nothing seen from this side: a hole or a shadow) not touching the
    map's border, at least min_area mm²: bbox, size, centre, centroid, area, fill (0.79 for a round
    hole, low for a ring; with the size it tells a slot or a ring from a round hole), dia
    (equivalent diameter, 2·√(area / π)).
    Whatever the scanner saw through a hole (a table, parts behind the face) fills it: cut those
    points off P by height first.
    contours=True: each region and hole gets "shape", pcsec.contour of its cells (its loops as one
    circle, or as lines and arcs with the corners and their fillets), after its own text line the
    contour's, each headed "<id> shape:" (a heading line: the mask, tol, the loops read and dropped;
    then one per loop), and the shapes drawn over the picture.
    Returns {"levels", "regions", "holes", "cell_noise", "level_step", "steep", "form", "text"},
    and "frame" with view: heights in h, u/v in mm, ids L0.., r0.., h0.. as in the picture; text
    one line for the noise, one for the form, two per level (its heights, its plane) and one per
    region and hole, with contours=True followed by its contour's."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    from scipy.special import fdtrc                      # the F distribution's upper tail
    if view is None and axis is None:
        raise ValueError("face_map: give axis (0, 1, 2) with side, or view=(origin, normal, u)")
    o, R, names, zsign, S, keep = _view(P, N, axis, side, view)
    if box is not None:
        keep &= _in_box(S, box)
    Q = S[keep]
    if len(Q) == 0:
        raise ValueError("face_map: no point faces the viewer inside the box")
    (u0, u1, v0, v1, nu, nv), iu, iv = _cells(Q, box, pix)
    H = np.full((nv, nu), -np.inf)                       # row = v, column = u
    np.maximum.at(H, (iv, iu), Q[:, 2])
    seen = np.isfinite(H)

    # close the gaps between samples: radius from the cloud's point spacing
    gap = np.median(cKDTree(Q).query(Q[:: max(1, len(Q) // 20000)], k=2)[0][:, 1])
    r = max(1, int(np.ceil(1.5 * gap / pix)))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disc = xx * xx + yy * yy <= r * r
    surf = ndimage.binary_closing(seen, disc) | seen
    near = ndimage.distance_transform_edt(~seen, return_distances=False, return_indices=True)
    Hf = np.where(surf, H[near[0], near[1]], np.nan)
    cell = pix * pix
    srt = np.sort(Hf[surf])
    Ug, Vg = np.meshgrid(u0 + (np.arange(nu) + 0.5) * pix, v0 + (np.arange(nv) + 0.5) * pix)

    # the cells' noise from the first differences of seen neighbours [Rice 1984] on the median
    # scale [Hampel 1974], [Rousseeuw & Croux 1993], which the few large differences across
    # steps do not move
    Hs = np.where(seen, H, np.nan)
    d = np.abs(np.r_[np.diff(Hs, axis=1).ravel(), np.diff(Hs, axis=0).ravel()])
    noise = float(1.4826 * np.median(d[np.isfinite(d)]) / np.sqrt(2))
    lstep = max(3 * noise, 0.02) if tol is None else float(tol)

    # a cell's slope along u and along v is the smaller of its two one-sided differences: a step
    # leaves the cells on both sides of it flat, a slope marks its own cells [Harten et al. 1987];
    # a gap cell takes the slope of the seen cell its height came from
    def least(k):
        return np.fmin(np.abs(np.diff(Hs, axis=k, prepend=np.nan)), np.abs(np.diff(Hs, axis=k, append=np.nan)))
    st = np.hypot(np.nan_to_num(least(1)), np.nan_to_num(least(0))) > np.tan(np.radians(steep_deg)) * pix
    steep = surf & st[near[0], near[1]]
    pool = surf if bands is not None else surf & ~steep  # the cells the levels are made of

    def find_cuts(h):
        # heights between the levels: where the density of h [Silverman 1986] dips below 10 % of
        # the smaller of the peaks around the dip, in the middle of that stretch; then a level
        # under min_area joins the nearer of its neighbours by height (one-dimensional
        # clustering by density, [Ester et al. 1996]). The peaks around a dip are the highest
        # ones reached from it without passing a lower point (its prominence as a peak of −c),
        # so the small bumps of a few stray cells between two faces do not hide the gap; the
        # stretch ends at the nearest maximum on either side of the dip, so it does not run on
        # across a small level between two dips and cut it
        hs = np.sort(h)
        if not len(hs):
            return []
        bw, step = lstep / 3, lstep / 12
        e0 = hs[0] - 5 * bw
        c = ndimage.gaussian_filter1d(np.bincount(((hs - e0) / step).astype(int)).astype(float),
                                      bw / step, mode="constant")
        tops = np.flatnonzero((c[1:-1] > c[:-2]) & (c[1:-1] >= c[2:])) + 1  # the density's maxima
        cuts = set()
        for i in np.nonzero((c[1:-1] <= c[:-2]) & (c[1:-1] < c[2:]))[0] + 1:   # a flat dip by its right end
            left, right = np.flatnonzero(c[:i] < c[i]), np.flatnonzero(c[i + 1:] < c[i])
            peak = min(c[left[-1] + 1 if len(left) else 0:i].max(), c[i + 1:i + 1 + right[0] if len(right) else None].max())
            if c[i] < 0.1 * peak:
                low = c < 0.1 * peak
                lo, hi = i - np.argmin(low[i::-1]) + 1, i + np.argmin(low[i:]) - 1
                below, above = tops[tops < i], tops[tops > i]
                lo = max(lo, below[-1] + 1) if len(below) else lo
                hi = min(hi, above[0] - 1) if len(above) else hi
                cuts.add(e0 + ((lo + hi) / 2 + 0.5) * step)
        cuts = sorted(cuts)
        while cuts:
            ends = np.r_[0, np.searchsorted(hs, cuts), len(hs)]
            cnt = np.diff(ends)
            k = int(np.argmin(cnt))
            if cnt[k] * cell >= min_area:
                break
            med = hs[np.minimum((ends[:-1] + ends[1:]) // 2, len(hs) - 1)]
            if k == len(cnt) - 1 or (k and med[k] - med[k - 1] <= med[k + 1] - med[k]):
                k -= 1
            del cuts[k]
        return cuts

    def poly(uu, vv, quad):
        return np.stack([np.ones_like(uu), uu, vv] + ([uu * uu, uu * vv, vv * vv] if quad else []), 1)

    def surface(c, uu, vv):
        z = c[0] + c[1] * uu + c[2] * vv
        return z + c[3] * uu * uu + c[4] * uu * vv + c[5] * vv * vv if len(c) == 6 else z

    # the form: a quadric (or a plane) fitted to the largest level, cells beyond 3 robust σ dropped
    # until the set holds [Rousseeuw & Leroy 1987], taken off as the F-operation of [ISO 25178-2],
    # [ISO 16610-1]; "auto" takes a quadric off only where it is a gentle warp the level step can
    # see and a plane does not explain (extra sum of squares, [Draper & Smith 1998])
    Hc, fm, why = Hf, None, []
    if bands is None:
        cuts = find_cuts(Hf[pool])
        if form is not None and pool.any():
            lev = np.searchsorted(cuts, Hf, side="right")
            on = pool & seen & (lev == np.argmax(np.bincount(lev[pool])))
            A, hh = poly(Ug[on], Vg[on], form != "plane"), H[on]
            use = np.ones(len(hh), bool)
            for _ in range(50):                          # a set that keeps changing stops here
                c = np.linalg.lstsq(A[use], hh[use], rcond=None)[0]
                e = hh - A @ c
                dev = np.abs(e - np.median(e))
                new = dev <= 3 * 1.4826 * np.median(dev)
                if (new == use).all():
                    break
                use = new
            fm = {"coef": c.tolist(), "range": float(np.ptp(surface(c, Ug[surf], Vg[surf]))), "bend": None,
                  "mode": form, "levels_before": len(cuts) + 1}
            if form != "plane":
                pl = np.linalg.lstsq(A[use, :3], hh[use], rcond=None)[0]
                fm["bend"] = float(np.ptp(A[use] @ c - A[use, :3] @ pl))
            if form == "auto":
                rq, rp = hh[use] - A[use] @ c, hh[use] - A[use, :3] @ pl
                F = (rp @ rp - rq @ rq) / 3 / (rq @ rq / (use.sum() - 6))
                uu, vv = Ug[surf], Vg[surf]
                tilt = np.hypot(c[1] + 2 * c[3] * uu + c[4] * vv, c[2] + c[4] * uu + 2 * c[5] * vv)
                why = ([] if tilt.max() <= np.tan(np.radians(5.0)) else ["steeper than 5 deg over the map"]) + \
                      ([] if fdtrc(3, use.sum() - 6, F) < 0.001 else ["no better than a plane (F-test)"]) + \
                      ([] if fm["bend"] >= lstep else ["bent less than the level step"])
                fm["mode"] = None if why else "quadric"
            if fm["mode"]:
                Hc = Hf - surface(c, Ug, Vg) + np.median(A[use] @ c)
                cuts = find_cuts(Hc[pool])
        bounds = np.r_[-np.inf, cuts, np.inf]
        bl = [(bounds[k], bounds[k + 1]) for k in range(len(cuts), -1, -1)] if pool.any() else []
    else:
        bl = [(float(lo), float(hi)) for lo, hi in bands]

    def plane(m):
        # least-squares plane through the seen cells m at their own heights, about their centroid
        if m.sum() < 3:
            return None
        uu, vv, hh = Ug[m], Vg[m], H[m]
        cu, cv = uu.mean(), vv.mean()
        A = np.stack([np.ones_like(uu), uu - cu, vv - cv], 1)
        p = np.linalg.lstsq(A, hh, rcond=None)[0]
        t = float(np.hypot(p[1], p[2]))
        return {"point": (o + R.T @ [cu, cv, p[0]]).tolist(),
                "normal": (R.T @ (np.array([-p[1], -p[2], 1.0]) / np.sqrt(1 + t * t))).tolist(),
                "slope_deg": float(np.degrees(np.arctan(t))),
                "slope_dir": (float(p[1] / t), float(p[2] / t)) if t > 0 else (0.0, 0.0),
                "rms": float(np.sqrt(np.mean((hh - A @ p) ** 2)))}

    levels, masks = [], []
    for k, (lo, hi) in enumerate(bl):
        mk = pool & (Hc >= lo) & (Hc < hi)
        # the level is cut and its spread read on the map with the form taken off; its height is
        # its cells' own, so a level away from the largest one does not move with the warp
        hk = np.sort(Hc[mk])
        med = float(np.median(hk)) if len(hk) else float("nan")
        levels.append({"id": "L%d" % k, "height": float(np.median(Hf[mk])) if len(hk) else float("nan"),
                       "band": (float(lo) if np.isfinite(lo) else float(hk[0]),
                                float(hi) if np.isfinite(hi) else float(hk[-1])),
                       "range": (float(hk[0]), float(hk[-1])) if len(hk) else (float("nan"),) * 2,
                       "sigma": float(1.4826 * np.median(np.abs(hk - med))) if len(hk) else float("nan"),
                       "area": float(len(hk) * cell), "share": float(len(hk) / surf.sum()), "plane": plane(mk & seen)})
        masks.append(mk)

    def stats(rm, sl):
        jv, ju = np.nonzero(rm)
        bb = (u0 + sl[1].start * pix, u0 + sl[1].stop * pix, v0 + sl[0].start * pix, v0 + sl[0].stop * pix)
        size = (float(bb[1] - bb[0]), float(bb[3] - bb[2]))
        return {"bbox": tuple(float(x) for x in bb), "size": size,
                "centre": (float((bb[0] + bb[1]) / 2), float((bb[2] + bb[3]) / 2)),
                "centroid": (float(u0 + (sl[1].start + ju.mean() + 0.5) * pix),
                             float(v0 + (sl[0].start + jv.mean() + 0.5) * pix)),
                "area": float(len(ju) * cell), "fill": float(len(ju) * cell / (size[0] * size[1])),
                "_sl": sl, "_m": rm}

    def corner_r(rm):
        # per bbox corner (u0v0, u1v0, u1v1, u0v1; rows of rm run along v): the first region cell
        # on the 45° diagonal from that corner lies d = i·√2·pix in, and a rounded rectangle's
        # arc lies r·(√2 − 1) in from its bbox corner
        out = []
        for fv, fu in ((1, 1), (1, -1), (-1, -1), (-1, 1)):
            i = np.nonzero(np.diagonal(rm[::fv, ::fu]))[0]
            out.append(float(i[0] * np.sqrt(2) * pix / (np.sqrt(2) - 1)) if len(i) else float("nan"))
        return tuple(out)

    m = max(3, int(round(0.5 / pix)) | 1)

    def slope_of(rm, sl):
        # median slope, mm/mm, within the region: its gap-filled height averaged over about
        # 0.5 mm of its own cells only (the neighbouring steps stay out), |gradient| of that,
        # over the cells whose window is at least half the region's own (all cells if none is)
        rp = np.pad(rm, 1)
        hp = np.pad(np.where(rm, Hf[sl], 0.0), 1)
        w = ndimage.uniform_filter(rp.astype(float), m, mode="constant")
        with np.errstate(invalid="ignore", divide="ignore"):
            hs = np.where(w > 1e-6, ndimage.uniform_filter(hp, m, mode="constant") / w, np.nan)
            gv, gu = np.gradient(hs, pix)
        g = np.hypot(gu, gv)[1:-1, 1:-1]
        use = rm & (w[1:-1, 1:-1] >= 0.5)
        return float(np.nanmedian(g[use if use.any() else rm]))

    regions = []
    for k, mk in enumerate(masks):
        # the level's own seen cells, their sampling gaps closed: a level does not grow into an
        # unseen strip along a wall that separates it from another level
        mk = mk & seen
        mk = ndimage.binary_opening(ndimage.binary_closing(mk, disc) | mk, np.ones((3, 3), bool), iterations=1)
        lab, n = ndimage.label(mk)
        cnt = np.bincount(lab.ravel(), minlength=n + 1)
        for j, sl in enumerate(ndimage.find_objects(lab), 1):
            if cnt[j] * cell < min_area:
                continue
            rm = lab[sl] == j
            s = stats(rm, sl)
            s.update(level=k, band=levels[k]["band"], height=float(np.median(H[sl][rm & seen[sl]])),
                     corner_r=corner_r(rm), slope=float(np.degrees(np.arctan(slope_of(rm, sl)))))
            regions.append(s)
    regions.sort(key=lambda s: (s["level"], -s["area"]))
    lab, n = ndimage.label(~surf)
    border = set(np.unique(np.r_[lab[0], lab[-1], lab[:, 0], lab[:, -1]]).tolist())
    cnt = np.bincount(lab.ravel(), minlength=n + 1)
    holes = []
    for j, sl in enumerate(ndimage.find_objects(lab), 1):
        if j in border or cnt[j] * cell < min_area:
            continue
        s = stats(lab[sl] == j, sl)
        s["dia"] = float(2 * np.sqrt(s["area"] / np.pi))
        holes.append(s)
    holes.sort(key=lambda s: -s["area"])
    for i, s in enumerate(regions):
        s["id"] = "r%d" % i
    for i, s in enumerate(holes):
        s["id"] = "h%d" % i
    if contours:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import pcsec
        for s in regions + holes:
            sl = s["_sl"]
            s["shape"] = pcsec.contour(s["_m"], {"u0": u0 + sl[1].start * pix, "v0": v0 + sl[0].start * pix,
                                                 "pix": pix}, min_area=min_area)

    # text: heights as the axis coordinate, h beside it when the face looks down the axis
    def hz(h, f="%.2f"):
        return ("%s " + f) % (names[2], zsign * h) + ("" if zsign > 0 else (" (h " + f + ")") % h)

    def uv(s):
        (p0, p1, q0, q1), (du, dv), (cu, cv) = s["bbox"], s["size"], s["centre"]
        return "%s %.2f..%.2f (%.2f), %s %.2f..%.2f (%.2f), centre (%.2f, %.2f), area %.2f mm2" % (
            names[0], p0, p1, du, names[1], q0, q1, dv, cu, cv, s["area"])
    text = ["cell noise %.4f mm, level step %.3f mm (%s); steep (over %g deg): %d cells, %.2f %% of the map%s" % (
        noise, lstep, "tol" if tol is not None else "3 x cell noise, at least 0.02", steep_deg, steep.sum(),
        100 * steep.sum() / surf.sum(), ", left out of the levels and regions" if bands is None else "")]
    if fm is not None:
        text.append("form: the %s of the largest level, range %.3f mm over the map%s, %s; %d levels before" % (
            "quadric" if len(fm["coef"]) == 6 else "plane", fm["range"],
            ", bend %.3f mm" % fm["bend"] if fm["bend"] is not None else "",
            "taken off" if fm["mode"] else "left on: " + ", ".join(why), fm["levels_before"]))
    for L in levels:
        text.append("%s: %s, band h %.3f..%.3f, range h %.3f..%.3f, sigma %.3f, area %.2f mm2, %.1f %% of the map" % (
            L["id"], hz(L["height"], "%.3f"), *L["band"], *L["range"], L["sigma"], L["area"], 100 * L["share"]))
        p = L["plane"]
        if p is not None:
            text.append("%s plane: slope %.2f deg rising towards (%.3f, %.3f) in (%s, %s), rms %.3f; "
                        "point (%.3f, %.3f, %.3f), normal (%.4f, %.4f, %.4f)" % (
                            L["id"], p["slope_deg"], *p["slope_dir"], names[0], names[1], p["rms"], *p["point"], *p["normal"]))
    corners = "%s0%s0 %s1%s0 %s1%s1 %s0%s1" % ((names[0], names[1]) * 4)
    for s in regions + holes:
        if "level" in s:
            text.append("%s %s: %s, %s, slope %.1f deg, fill %.2f, corner r %.1f %.1f %.1f %.1f (%s)" % (
                s["id"], levels[s["level"]]["id"], uv(s), hz(s["height"]), s["slope"], s["fill"], *s["corner_r"],
                corners))
        else:
            text.append("%s empty (nothing seen from this side): %s, fill %.2f, eq. dia %.2f" % (
                s["id"], uv(s), s["fill"], s["dia"]))
        if contours:
            text += ["%s shape: %s" % (s["id"], t) for t in s["shape"]["text"]]
    res = {"levels": levels, "regions": regions, "holes": holes, "cell_noise": noise, "level_step": lstep,
           "steep": {"share": float(steep.sum() / surf.sum()), "cells": int(steep.sum())}, "form": fm, "text": text}
    if view is not None:
        res["frame"] = {"origin": o.tolist(), "u": R[0].tolist(), "v": R[1].tolist(), "normal": R[2].tolist()}

    def done():
        for s in regions + holes:
            del s["_sl"], s["_m"]
        return res
    if out is None:
        return done()

    # picture: the map, v up, `k` image pixels per cell, margins for ids, ticks and the colour bar.
    # As seen by the viewer: where (u, v, h) is left-handed (an axis view from −X, +Y or −Z), u
    # grows to the left. Steep cells are grey, hatched along the image's diagonals.
    from PIL import Image, ImageDraw
    flip = np.linalg.det(R) < 0
    k = max(1, int(round(1400 / max(nu, nv))))
    F, Fs = _font(15), _font(13)
    L0, T0, W, Hm = 52, 24, nu * k, nv * k
    lo_c, hi_c = np.percentile(srt, [1, 99])
    hi_c = max(hi_c, lo_c + 1e-6)
    rgb = np.full((nv, nu, 3), 200, np.uint8)
    rgb[surf] = np.clip(ramp(np.clip((Hf[surf] - lo_c) / (hi_c - lo_c), 0, 1)), 0, 255).astype(np.uint8)
    rgb[steep] = (165, 165, 165)
    for s in holes:
        sub = rgb[s["_sl"]]
        sub[s["_m"]] = (250, 205, 250)
    img = np.repeat(np.repeat(rgb[::-1, ::-1] if flip else rgb[::-1], k, 0), k, 1)
    hatch = np.repeat(np.repeat(steep[::-1, ::-1] if flip else steep[::-1], k, 0), k, 1)
    yy, xx = np.indices(hatch.shape)
    img[hatch & ((xx + yy) % 6 == 0)] = (95, 95, 95)
    im = Image.new("RGB", (L0 + W + 16, T0 + Hm + 70 + 15 * max(1, len(levels))), "white")
    im.paste(Image.fromarray(img), (L0, T0))
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0))
    do = ImageDraw.Draw(ov)
    dr = ImageDraw.Draw(im)

    def X(u):
        return L0 + ((u0 + nu * pix - u) if flip else (u - u0)) / pix * k

    def Y(v):
        return T0 + Hm - (v - v0) / pix * k
    for g in np.arange(np.ceil(u0 / grid) * grid, u1, grid):
        do.line([(X(g), T0), (X(g), T0 + Hm)], fill=(60, 60, 60, 90))
        t = "%g" % (g + 0.0)                              # + 0.0: no "-0"
        dr.text((X(g) - dr.textlength(t, font=Fs) / 2, T0 + Hm + 2), t, fill=(0, 0, 0), font=Fs)
    for g in np.arange(np.ceil(v0 / grid) * grid, v1, grid):
        do.line([(L0, Y(g)), (L0 + W, Y(g))], fill=(60, 60, 60, 90))
        t = "%g" % (g + 0.0)                              # + 0.0: no "-0"
        dr.text((L0 - 4 - dr.textlength(t, font=Fs), Y(g) - 7), t, fill=(0, 0, 0), font=Fs)
    im.paste(Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB"))
    dr = ImageDraw.Draw(im)

    # the shapes: lines black, arcs and circles orange with their R at the arc's middle, corners green;
    # each over a white stroke, so it shows on any colour of the map. A shape that misses its trace by
    # more than tol follows a ragged edge, not a drawn one: it is grey, with no R and no corners
    loops = [(lp, s["shape"]["tol"]) for s in regions + holes for lp in s["shape"]["loops"]] if contours else []
    for lp, shape_tol in loops:
        loose = lp["max_dev"] > shape_tol
        if lp["circle"]:
            c, r = np.asarray(lp["circle"]["centre"]), lp["circle"]["r"]
            t = np.linspace(0, 2 * np.pi, 97)
            arcs, segs = [(c + r * np.c_[np.cos(t), np.sin(t)], c + (0, r), r)], []
        else:
            arcs = [(pcsec._arc_points(p), p["mid"], p["r"]) for p in lp["primitives"] if p["kind"] == "arc"]
            segs = [(p["start"], p["end"]) for p in lp["primitives"] if p["kind"] == "line"]
        line_col, arc_col = (LOOSE_SHAPE, LOOSE_SHAPE) if loose else ((0, 0, 0), (235, 125, 0))
        for w, col in ((5, "white"), (2, None)):
            for p, q in segs:
                dr.line([(X(p[0]), Y(p[1])), (X(q[0]), Y(q[1]))], fill=col or line_col, width=w)
            for A, _, _ in arcs:
                dr.line([(X(x), Y(y)) for x, y in A], fill=col or arc_col, width=w)
        if loose:
            continue
        for cn in lp["corners"]:
            x, y = X(cn["at"][0]), Y(cn["at"][1])
            dr.ellipse([x - 4, y - 4, x + 4, y + 4], fill="white", outline=(0, 140, 0), width=2)
        for _, m, r in arcs:
            dr.text((X(m[0]) + 4, Y(m[1]) - 8), "R%.2f" % r, fill=(235, 125, 0), font=Fs, stroke_width=2,
                    stroke_fill="white")

    # outlines just outside each bbox, so the region's own edge stays visible
    items = [(s, LEVEL_COLOURS[s["level"] % len(LEVEL_COLOURS)]) for s in regions] + [(s, EMPTY_COLOUR) for s in holes]
    rects = []
    for s, col in items:
        sl = s["_sl"]
        c0, c1 = (nu - sl[1].stop, nu - sl[1].start) if flip else (sl[1].start, sl[1].stop)
        x0, x1 = L0 + c0 * k - 1, L0 + c1 * k
        y0, y1 = T0 + (nv - sl[0].stop) * k - 1, T0 + (nv - sl[0].start) * k
        dr.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], outline=col, width=2)
        rects.append((x0 - 2, y0 - 2, x1 + 2, y1 + 2))

    def over(p, q):
        return max(0, min(p[2], q[2]) - max(p[0], q[0])) * max(0, min(p[3], q[3]) - max(p[1], q[1]))

    def inside(p, q):
        return q[0] <= p[0] and q[1] <= p[1] and p[2] <= q[2] and p[3] <= q[3]
    # ids beside their bbox, above its top-left corner first; never over another item that
    # does not enclose this one, nor over an id already placed; the smallest items choose first.
    # Where every place next to a corner is taken, the id moves out in rows with a leader line.
    placed = []
    for i in sorted(range(len(items)), key=lambda i: (rects[i][2] - rects[i][0]) * (rects[i][3] - rects[i][1])):
        (s, col), (x0, y0, x1, y1) = items[i], rects[i]
        tw, th = dr.textlength(s["id"], font=F) + 4, 17
        cands = []                                       # (top-left of the id, bbox corner, row out)
        for n in range(6):
            d = n * (th + 2)
            cands += [((x0, y0 - th - 1 - d), (x0, y0), n), ((x1 - tw, y0 - th - 1 - d), (x1, y0), n),
                      ((x0, y1 + 1 + d), (x0, y1), n), ((x1 - tw, y1 + 1 + d), (x1, y1), n)]
            if n == 0:
                cands += [((x0 - tw - 1, y0), (x0, y0), 0), ((x1 + 1, y0), (x1, y0), 0)]
        best = None
        for (cx, cy), anchor, n in cands:
            q = (cx, cy, cx + tw, cy + th)
            cost = sum(over(q, rects[j]) for j in range(len(items)) if j != i and not inside(rects[i], rects[j]))
            cost += sum(over(q, p) for p in placed) + over(q, rects[i])
            cost += 1e6 * (q[0] < L0 or q[1] < 0 or q[2] > im.width or q[3] > T0 + Hm)
            if best is None or cost < best[0]:
                best = (cost, q, anchor, n)
            if cost == 0:
                break
        _, q, anchor, n = best
        placed.append(q)
        if n:
            dr.line([(q[0] if anchor[0] == x0 else q[2], q[3] if q[3] <= anchor[1] else q[1]), anchor], fill=col)
        dr.rectangle(q, fill=(255, 255, 255), outline=col)
        dr.text((q[0] + 2, q[1]), s["id"], fill=col, font=F)

    # colour bar with the bands of the levels above it and their heights below it
    yb = T0 + Hm + 22
    t = np.linspace(0, 1, W)
    bar = np.repeat(np.clip(ramp(t), 0, 255).astype(np.uint8)[None], 12, 0)
    im.paste(Image.fromarray(bar), (L0, yb))
    dr.text((L0, yb + 14), "%s %.2f" % (names[2], zsign * lo_c), fill=(0, 0, 0), font=Fs)
    t = "%s %.2f" % (names[2], zsign * hi_c)
    dr.text((L0 + W - dr.textlength(t, font=Fs), yb + 14), t, fill=(0, 0, 0), font=Fs)
    def xb(h):
        return L0 + float(np.clip((h - lo_c) / (hi_c - lo_c), 0, 1)) * (W - 1)
    marks = []
    for kk, Lv in enumerate(levels):
        col = LEVEL_COLOURS[kk % len(LEVEL_COLOURS)]
        y = yb - 3 - 4 * (kk % 2)
        dr.line([(xb(Lv["band"][0]), y), (xb(Lv["band"][1]), y)], fill=col, width=3)
        x = xb(Lv["height"] if np.isfinite(Lv["height"]) else sum(Lv["band"]) / 2)
        dr.line([(x, yb), (x, yb + 12)], fill=col, width=2)
        marks.append((x, "%s %.2f" % (Lv["id"], zsign * Lv["height"]), col))
    ends = []                                            # right end of the last label in each row
    for x, t, col in sorted(marks):
        tw = dr.textlength(t, font=Fs)
        x = min(max(x - tw / 2, L0), L0 + W - tw)
        row = next((j for j, e in enumerate(ends) if x > e + 6), len(ends))
        ends[row:row + 1] = [x + tw]
        dr.text((x, yb + 30 + 15 * row), t, fill=col, font=Fs)
    title = ("Face seen from %s: colour = %s (red nearest the viewer); %s grows to the %s, %s up; cell %.2f mm, "
             "grid %g mm. Boxes: regions r0.. per level L0.. (box colour = level); magenta: empty h0.. (nothing seen "
             "from this side: a hole or a shadow); hatched grey: steeper than %g deg." % (
                 "%s%s" % ("+-"[side < 0], names[2]) if view is None else
                 "(%.3f, %.3f, %.3f) at (%.2f, %.2f, %.2f), u (%.3f, %.3f, %.3f)" % (*R[2], *o, *R[0]),
                 names[2], names[0], "left" if flip else "right", names[1], pix, grid, steep_deg))
    if contours:
        title += (" Shapes: lines black, arcs and circles orange with R, corners green; grey, with no R and no "
                  "corners: a shape that misses its trace by more than tol (its text line says over tol).")
    _titled(im, title, size=16).save(out)
    return done()


# ------------------------------------------------------- requests to the owner

def _proj_section(axis, box, pix, H):
    a, b = [k for k in range(3) if k != axis]
    x0, x1, y0, y1 = box
    return lambda X: ((X[a] - x0) / pix, H - (X[b] - y0) / pix)


def _arrow(dr, p0, p1, t, F, red=(220, 20, 60), w=3):
    p0, p1 = np.array(p0, float), np.array(p1, float)
    dr.line([tuple(p0), tuple(p1)], fill=red, width=w)
    d = p1 - p0; d /= max(np.linalg.norm(d), 1e-9); n = np.array([-d[1], d[0]])
    for tip, s in ((p0, 1), (p1, -1)):
        for side in (1, -1):
            dr.line([tuple(tip), tuple(tip + s * 11 * d + side * 6 * n)], fill=red, width=w)
    if t:
        m = (p0 + p1) / 2 + n * 14
        tw = dr.textlength(t, font=F)
        dr.rectangle([m[0] - 3, m[1] - 3, m[0] + tw + 5, m[1] + 26], fill=(255, 255, 200), outline=red, width=2)
        dr.text((m[0] + 1, m[1]), t, fill=red, font=F)


def _titled(im, text, size=20):
    """Put `text` above the image, wrapped to its width."""
    from PIL import Image, ImageDraw
    F = _font(size)
    d = ImageDraw.Draw(im)
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=F) > im.width - 16 and cur:
            lines.append(cur); cur = w
        else:
            cur = t
    lines.append(cur)
    h = (size + 6) * len(lines) + 8
    out = Image.new("RGB", (im.width, im.height + h), "white")
    out.paste(im, (0, h))
    d = ImageDraw.Draw(out)
    for k, l in enumerate(lines):
        d.text((8, 4 + k * (size + 6)), l, fill=(0, 0, 0), font=F)
    return out


def measure_sheet(out, P, N, axis, value, box, items, views=((235, 30), (300, 15)), width=0.3,
                  pix=0.03, tag=None, sub=3, title=""):
    """One picture per caliper request: the section with the two points of each item, and the
    whole part from two angles with the section plane and the same items drawn in 3D.
    items: [(label, (x,y,z) first point, (x,y,z) second point), ...] in part-frame mm.
    A label alone (second point None) is a spot, not a distance."""
    from PIL import Image, ImageDraw
    F = _font(22)
    section_png("_sec.png", P, axis, value, width=width, tag=tag, box=box, pix=pix, dot=2)
    sec = Image.open("_sec.png").convert("RGB")
    H = sec.height - 16
    ps = _proj_section(axis, box, pix, H)
    dr = ImageDraw.Draw(sec)
    for lab, a, b in items:
        if b is None:
            u, v = ps(np.array(a)); dr.ellipse([u - 9, v - 9, u + 9, v + 9], outline=(220, 20, 60), width=3)
            dr.text((u + 12, v - 12), lab, fill=(220, 20, 60), font=F)
        else:
            _arrow(dr, ps(np.array(a)), ps(np.array(b)), lab, F)
    panels = [sec]
    # the section plane as a rectangle in 3D
    a_, b_ = [k for k in range(3) if k != axis]
    x0, x1, y0, y1 = box
    corners = []
    for u, v in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        c = np.zeros(3); c[axis] = value; c[a_] = u; c[b_] = v; corners.append(c)
    big = np.zeros((4, 3))                     # the plane across the whole part, faint
    lo, hi = P.min(0), P.max(0)
    for k, (u, v) in enumerate(((lo[a_], lo[b_]), (hi[a_], lo[b_]), (hi[a_], hi[b_]), (lo[a_], hi[b_]))):
        big[k, axis] = value; big[k, a_] = u; big[k, b_] = v
    for vw in views:
        proj = render("_v.png", P[::sub], None if N is None else N[::sub], view=vw, px=700)
        im = Image.open("_v.png").convert("RGB")
        d2 = ImageDraw.Draw(im, "RGBA")
        d2.polygon([tuple(q) for q in proj(big)], fill=(30, 120, 220, 40), outline=(30, 120, 220, 160))
        d2.polygon([tuple(q) for q in proj(np.array(corners))], outline=(30, 120, 220, 255), width=3)
        dots = np.array([proj(np.array(a) if b is None else (np.array(a) + np.array(b)) / 2)[0] for _, a, b in items])
        col_u, col_v = dots[:, 0].max() + 50, dots[:, 1].min() - 50 - 18 * len(items)
        for lab, a, b in items:
            pt = np.array(a) if b is None else (np.array(a) + np.array(b)) / 2
            u, v = proj(pt)[0]
            d2.ellipse([u - 6, v - 6, u + 6, v + 6], fill=(220, 20, 60))
            k = items.index((lab, a, b))
            # labels in one column right of all the dots, one row each: never overlap
            lu, lv = col_u, col_v + 36 * k
            d2.line([(u, v), (lu, lv + 13)], fill=(220, 20, 60), width=2)
            tw = d2.textlength(lab, font=F)
            d2.rectangle([lu, lv, lu + tw + 8, lv + 28], fill=(255, 255, 200), outline=(220, 20, 60), width=2)
            d2.text((lu + 4, lv + 1), lab, fill=(220, 20, 60), font=F)
        panels.append(im)
    W = sum(p.width for p in panels) + 10 * (len(panels) - 1)
    S = Image.new("RGB", (W, max(p.height for p in panels)), "white")
    u = 0
    for p in panels:
        S.paste(p, (u, 0)); u += p.width + 10
    _titled(S, title or "Разрез (слева) и где он на детали (синяя плоскость)").save(out)


def photo_sheet(out, P, N, view, region, label="", sub=2, title=""):
    """Ask for a photo: the part rendered from the camera direction you want, the region to
    photograph framed. region = (xmin, xmax, ymin, ymax, zmin, zmax) in part-frame mm."""
    from PIL import Image, ImageDraw
    proj = render("_p.png", P[::sub], None if N is None else N[::sub], view=view, px=800)
    im = Image.open("_p.png").convert("RGB")
    dr = ImageDraw.Draw(im)
    x0, x1, y0, y1, z0, z1 = region
    C = np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)
    q = proj(C)
    u0, v0 = q.min(0) - 8; u1, v1 = q.max(0) + 8
    dr.rectangle([u0, v0, u1, v1], outline=(220, 20, 60), width=4)
    F = _font(22)
    if label:
        tw = dr.textlength(label, font=F)
        dr.rectangle([u0, v0 - 30, u0 + tw + 8, v0 - 2], fill=(255, 255, 200), outline=(220, 20, 60), width=2)
        dr.text((u0 + 4, v0 - 29), label, fill=(220, 20, 60), font=F)
    (_titled(im, title) if title else im).save(out)
