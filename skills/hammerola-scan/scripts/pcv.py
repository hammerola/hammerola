"""pcv — Python side of the point-cloud tools: read pcl's PLY, look at it, cut sections.

    import sys; sys.path.insert(0, r"<skill>/scripts"); import pcv
    P, N, T = pcv.read_ply("merged.ply")          # points, normals (or None), tag (or None)
    V, F, VN = pcv.read_mesh("scan.stl")          # a mesh: vertices, triangles, vertex normals
    pcv.render("view.png", P, N, view=(235, 28), tag=T)      # shaded or coloured by tag
    pcv.section_png("sec.png", P, axis=0, value=10.0, width=0.15, tag=T, box=(y0,y1,z0,z1))
    pcv.annotate("ask.png", "view.png", marks=[(x,y,"A"),...])  # see references/pointcloud.md: asking the owner
    res = pcv.face_map("face.png", P, N, axis=2, side=-1)  # one face: levels, regions, holes, measured

Everything is numpy; Pillow for pictures; scipy for face_map.
"""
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


def face_map(out, P, N, axis, side=1, pix=0.1, box=None, bands=None, tol=0.2, min_area=2.0, grid=5.0):
    """2.5D height map of the face seen from side·axis (axis 0/1/2, side ±1): its flat regions
    and the empty places in it, measured, and a picture `out`. P, N in the part frame; N may be None.
    Height h = side·P[:, axis] (larger = nearer the viewer); the map's u, v are the other two axes
    in increasing index order. The picture shows the face as seen from that side: v up, u to the
    right, but to the left in the views from −X, +Y and −Z, where u to the right would mirror
    it (the title says which way u grows). With N, only points whose normal faces
    the viewer (within 45°) count, so side walls and the far face of a thin part drop out.
    box = (u0, u1, v0, v1) crops; without it the map is the face's extent plus 1 mm.
    A `pix` mm cell holds the largest h in it; gaps under the cloud's sampling are closed and take
    the height of the nearest seen cell.
    Levels: peaks of the cells' height histogram, each the highest within ±tol and covering at
    least min_area mm²; a cell goes to the nearest level within tol. bands = [(lo, hi), ...] in h
    replaces them with the caller's own thresholds.
    Regions: per band, its cells after a small opening, connected, at least min_area mm²: bbox
    (u0, u1, v0, v1), size, centre (of the bbox, u, v), centroid (mean of its cells; in the dict
    only), area, height (median h), fill = area / bbox area,
    corner_r = (u0v0, u1v0, u1v1, u0v1): at each bbox corner, d along the 45° diagonal to the
    region's first cell and r = d / (√2 − 1), the radius of a rounded rectangle's corner; it
    moves in steps of √2·pix / (√2 − 1) ≈ 3.4·pix, and values up to two steps mean a sharp corner;
    slope = median over its cells of its slope in degrees (the gradient of its height averaged
    over about 0.5 mm of its own cells); level (index into levels). A level is meant to be a flat face:
    a region of an automatic level sloping more than 10° is a band across a slope (a fillet, a
    cone) and is left out, with a text line per level that lost some. Regions of the caller's
    bands are all kept.
    Holes, the empty places (nothing seen from this side: a hole or a shadow) not touching the
    map's border, at least min_area mm²: bbox, size, centre, centroid, area, fill (0.79 for a round
    hole, low for a ring; with the size it tells a slot or a ring from a round hole), dia
    (equivalent diameter, 2·√(area / π)).
    Whatever the scanner saw through a hole (a table, parts behind the face) fills it: cut those
    points off P by height first.
    Returns {"levels", "regions", "holes", "text"}: heights in h, u/v in mm, ids L0.., r0.., h0..
    as in the picture, text one line per level, region and hole."""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    from scipy.spatial import cKDTree
    ax = "xyz"
    a, b = [k for k in range(3) if k != axis]
    keep = np.ones(len(P), bool) if N is None else side * N[:, axis] > np.cos(np.radians(45.0))
    if box is not None:
        u0, u1, v0, v1 = box
        keep &= (P[:, a] >= u0) & (P[:, a] < u1) & (P[:, b] >= v0) & (P[:, b] < v1)
    Q = P[keep]
    if len(Q) == 0:
        raise ValueError("face_map: no point faces the viewer inside the box")
    if box is None:
        u0, v0 = Q[:, [a, b]].min(0) - 1.0
        u1, v1 = Q[:, [a, b]].max(0) + 1.0
    nu, nv = int(np.ceil((u1 - u0) / pix)), int(np.ceil((v1 - v0) / pix))
    iu = np.clip(((Q[:, a] - u0) / pix).astype(int), 0, nu - 1)
    iv = np.clip(((Q[:, b] - v0) / pix).astype(int), 0, nv - 1)
    H = np.full((nv, nu), -np.inf)                       # row = v, column = u
    np.maximum.at(H, (iv, iu), side * Q[:, axis])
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

    def area_in(lo, hi):
        return (np.searchsorted(srt, hi) - np.searchsorted(srt, lo)) * cell

    if bands is None:
        bw = tol / 10
        e = np.arange(srt[0], srt[-1] + 2 * bw, bw)
        c = ndimage.gaussian_filter1d(np.histogram(srt, e)[0].astype(float), 1.0)
        pk = np.nonzero((c == ndimage.maximum_filter1d(c, 2 * int(round(tol / bw)) + 1, mode="constant"))
                        & (c > 0))[0]
        hs = []
        for i in pk[np.argsort(-c[pk])]:
            if all(abs(e[i] + bw / 2 - g) > tol for g in hs):
                hs.append(e[i] + bw / 2)
        while hs:                                        # drop the smallest level until all reach min_area
            hs.sort(reverse=True)
            bl = [(max(p - tol, (p + hs[k + 1]) / 2) if k + 1 < len(hs) else p - tol,
                   min(p + tol, (p + hs[k - 1]) / 2) if k else p + tol) for k, p in enumerate(hs)]
            ar = [area_in(lo, hi) for lo, hi in bl]
            if min(ar) >= min_area:
                break
            hs.pop(int(np.argmin(ar)))
        if not hs:
            bl = []
    else:
        bl = [(float(lo), float(hi)) for lo, hi in bands]
    levels = []
    for k, (lo, hi) in enumerate(bl):
        i0, i1 = np.searchsorted(srt, lo), np.searchsorted(srt, hi)
        levels.append({"id": "L%d" % k, "height": float(srt[(i0 + i1) // 2]) if i1 > i0 else float("nan"),
                       "band": (float(lo), float(hi)), "area": float((i1 - i0) * cell)})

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
    flat = np.tan(np.radians(10.0))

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

    regions, dropped = [], [0] * len(bl)
    for k, (lo, hi) in enumerate(bl):
        # the band's own seen cells, their sampling gaps closed: a band does not grow into an
        # unseen strip along a wall that separates it from another band
        mk = seen & (H >= lo) & (H < hi)
        mk = ndimage.binary_opening(ndimage.binary_closing(mk, disc) | mk, np.ones((3, 3), bool), iterations=1)
        lab, n = ndimage.label(mk)
        cnt = np.bincount(lab.ravel(), minlength=n + 1)
        for j, sl in enumerate(ndimage.find_objects(lab), 1):
            if cnt[j] * cell < min_area:
                continue
            rm = lab[sl] == j
            sv = slope_of(rm, sl)
            if bands is None and sv > flat:                 # a level is a flat face: this is a band
                dropped[k] += 1                              # across a slope (a fillet, a cone)
                continue
            s = stats(rm, sl)
            s.update(level=k, band=bl[k], height=float(np.median(H[sl][rm & seen[sl]])),
                     corner_r=corner_r(rm), slope=float(np.degrees(np.arctan(sv))))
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

    # text: heights as the axis coordinate, h beside it when the face looks down the axis
    def hz(h):
        return "%s %.2f" % (ax[axis], side * h) + ("" if side > 0 else " (h %.2f)" % h)

    def uv(s):
        (p0, p1, q0, q1), (du, dv), (cu, cv) = s["bbox"], s["size"], s["centre"]
        return "%s %.2f..%.2f (%.2f), %s %.2f..%.2f (%.2f), centre (%.2f, %.2f), area %.2f mm2" % (
            ax[a], p0, p1, du, ax[b], q0, q1, dv, cu, cv, s["area"])
    text = []
    for k, L in enumerate(levels):
        text.append("%s: %s, band h %.2f..%.2f, area %.2f mm2" % (L["id"], hz(L["height"]), *L["band"], L["area"]))
        if dropped[k]:
            text.append("%s: %d bands across slopes dropped" % (L["id"], dropped[k]))
    corners = "%s0%s0 %s1%s0 %s1%s1 %s0%s1" % (ax[a], ax[b], ax[a], ax[b], ax[a], ax[b], ax[a], ax[b])
    text += ["%s %s: %s, %s, slope %.1f deg, fill %.2f, corner r %.1f %.1f %.1f %.1f (%s)" % (
        s["id"], levels[s["level"]]["id"], uv(s), hz(s["height"]), s["slope"], s["fill"], *s["corner_r"], corners)
        for s in regions]
    text += ["%s empty (nothing seen from this side): %s, fill %.2f, eq. dia %.2f" % (s["id"], uv(s), s["fill"], s["dia"])
             for s in holes]

    # picture: the map, v up, `k` image pixels per cell, margins for ids, ticks and the colour bar.
    # As seen by the viewer: (u, v, axis) is right-handed for axis 0 and 2, left-handed for axis 1,
    # and seen from the side where it turns the other way, u grows to the left.
    flip = side * (-1 if axis == 1 else 1) < 0
    k = max(1, int(round(1400 / max(nu, nv))))
    F, Fs = _font(15), _font(13)
    L0, T0, W, Hm = 52, 24, nu * k, nv * k
    lo_c, hi_c = np.percentile(srt, [1, 99])
    hi_c = max(hi_c, lo_c + 1e-6)
    rgb = np.full((nv, nu, 3), 200, np.uint8)
    rgb[surf] = np.clip(ramp(np.clip((Hf[surf] - lo_c) / (hi_c - lo_c), 0, 1)), 0, 255).astype(np.uint8)
    for s in holes:
        sub = rgb[s["_sl"]]
        sub[s["_m"]] = (250, 205, 250)
    img = np.repeat(np.repeat(rgb[::-1, ::-1] if flip else rgb[::-1], k, 0), k, 1)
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
    dr.text((L0, yb + 14), "%s %.2f" % (ax[axis], side * lo_c), fill=(0, 0, 0), font=Fs)
    t = "%s %.2f" % (ax[axis], side * hi_c)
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
        marks.append((x, "%s %.2f" % (Lv["id"], side * Lv["height"]), col))
    ends = []                                            # right end of the last label in each row
    for x, t, col in sorted(marks):
        tw = dr.textlength(t, font=Fs)
        x = min(max(x - tw / 2, L0), L0 + W - tw)
        row = next((j for j, e in enumerate(ends) if x > e + 6), len(ends))
        ends[row:row + 1] = [x + tw]
        dr.text((x, yb + 30 + 15 * row), t, fill=col, font=Fs)
    title = ("Face seen from %s%s: colour = %s (red nearest the viewer); %s grows to the %s, %s up; cell %.2f mm, "
             "grid %g mm. Boxes: regions r0.. per level L0.. (box colour = level); magenta: empty h0.. (nothing seen "
             "from this side: a hole or a shadow)." % ("+-"[side < 0], ax[axis], ax[axis], ax[a],
                                                       "left" if flip else "right", ax[b], pix, grid))
    _titled(im, title, size=16).save(out)
    for s in regions + holes:
        del s["_sl"], s["_m"]
    return {"levels": levels, "regions": regions, "holes": holes, "text": text}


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
