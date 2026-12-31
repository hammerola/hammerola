"""`kicadboard.parts_clearance`: how far a board's fitted parts are from a body.

    gap = kicadboard.parts_clearance(AMP)      # AMP = board.records("amp", at=...)

    def checks(out_dir):
        assert gap(build_case()) >= 0.5

The parts are meshes of kind `mock`, which no gate measures, and a board has a
hundred thousand of their triangles and more. The distance is the kernel's own,
between triangles as flat faces and the faces of the body; what is done here is
to hand it only the triangles that can be the nearest:

  * A part inside the material is asked about apart from the distance, by a
    corner of each connected piece of the parts (`_seeds`): the kernel answers
    0 inside a Solid, but the way to the surface when that Solid is held in a
    Compound, as a boolean returns it. A corner outside the body's box needs
    no asking. A piece whose corner is outside and which reaches into the
    material goes through a face, so its distance to that face is 0.
  * The distance from those corners, and from the group of triangles whose box
    is nearest to a face's, is the first answer, and the rest can only lower
    it: the nearer it is, the fewer triangles are bounded one by one. A
    triangle is no nearer than its box is to a box of a patch of a face
    (`_patches`), never to the box of the body: a case's holds the whole
    board. A group of triangles is asked before each of its own (`_near`).
  * The triangles left are measured in the order of that bound, in growing
    batches, until none left could be nearer than the least distance found by
    `TIE`. The batches depend on the geometry alone, so the next build of the
    same model finds them in the hub's cache of distances (`distcache`).
"""

from . import checklib

# The triangles whose centres share a cube this size, in mm, are a group.
GROUP_CELL = 4.0
# A face's patches are about PATCH mm across, at most PATCHES of them a side.
PATCH, PATCHES = 1.0, 32
# How many triangles are measured first; each batch after is twice the last.
BATCH = 50
# A triangle that could be nearer by less than this, in mm, is not measured:
# the parts' triangles nearest to a flat wall are mostly those of one flat face,
# all as near as each other. A nanometre, KiCad's own unit.
TIE = 1e-6


def parts_clearance(records):
    """A function `gap(body) -> mm`, the least distance from the fitted parts
    in `records` (what `Board.records` gave) to `body`, a Workplane with every
    body it holds or a Shape: 0 where they touch or a part is inside the
    material. The parts are surfaces, so a body wholly inside one is not found
    to be: its answer is the way out to that part's surface. The board's
    laminate, layers and solder do not count. Built once and used for as many
    bodies as there are; a body with no solid in it is refused, as
    `checklib.material_at` refuses it."""
    import cadquery as cq
    import numpy as np

    # Not at the top: `kicadboard` imports this module.
    from .kicadboard import PART_RECORD

    fitted = [record["mesh"].triangles for key, record in records.items()
              if PART_RECORD.match(key)]
    if not fitted:
        raise ValueError("parts_clearance: no fitted part with a 3D model in these records, "
                         "so there is nothing to measure from")
    triangles = np.vstack(fitted)
    seeds = _seeds(triangles)
    corners = cq.Compound.makeCompound([cq.Vertex.makeVertex(*seed) for seed in seeds.tolist()])
    boxes = triangles.min(axis=1), triangles.max(axis=1)
    _, cell = np.unique(np.floor(triangles.mean(axis=1) / GROUP_CELL), axis=0,
                        return_inverse=True)
    order = np.argsort(cell.ravel(), kind="stable")
    groups = np.split(order, np.flatnonzero(np.diff(cell.ravel()[order])) + 1)
    group_low = np.array([boxes[0][group].min(axis=0) for group in groups])
    group_high = np.array([boxes[1][group].max(axis=0) for group in groups])

    def gap(body):
        inside = checklib.material_at(body, "parts_clearance")
        shapes = checklib._shapes(body, "parts_clearance")
        faces = [face for shape in shapes for face in shape.Faces()]
        face_boxes = [face.BoundingBox() for face in faces]
        low = np.array([(box.xmin, box.ymin, box.zmin) for box in face_boxes])
        high = np.array([(box.xmax, box.ymax, box.zmax) for box in face_boxes])
        in_box = ((seeds >= low.min(axis=0)) & (seeds <= high.max(axis=0))).all(axis=1)
        if any(inside(*seed) for seed in seeds[in_box].tolist()):
            return 0.0

        def measured(least, some, by):
            """`least`, or the distance from the triangles `some` to the faces `by`
            when that is less."""
            flat = _flat_faces(triangles[some])
            return least if not flat else min(least, cq.Compound.makeCompound(flat).distance(
                cq.Compound.makeCompound([faces[i] for i in by])))

        apart = _apart(group_low[:, None], group_high[:, None], low, high)
        group, face = np.unravel_index(apart.argmin(), apart.shape)
        least = measured(corners.distance(cq.Compound.makeCompound(shapes)), groups[group], [face])
        bounds, which, of = _near(boxes, groups, apart, faces, least)
        start, size = 0, BATCH
        while start < len(bounds) and bounds[start] < least - TIE:
            batch = slice(start, start + size)
            least = measured(least, np.unique(which[batch]), np.unique(of[batch]))
            start, size = start + size, size * 2
        return least

    return gap


def _seeds(triangles):
    """A corner of each connected piece of `triangles` (n x 3 x 3), m x 3.
    KiCad gives every CAD face vertices of its own, so triangles are joined
    where their corners are the same point."""
    import numpy as np
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    points, corner = np.unique(triangles.reshape(-1, 3), axis=0, return_inverse=True)
    a, b, c = corner.reshape(-1, 3).T
    joined = coo_matrix((np.ones(2 * len(a), dtype=bool), (np.r_[a, a], np.r_[b, c])),
                        shape=(len(points), len(points)))
    _, piece = connected_components(joined, directed=False)
    return points[np.unique(piece, return_index=True)[1]]


def _near(boxes, groups, apart, faces, least):
    """The pairs of a triangle and a face whose bound is under `least`, nearest
    first: (the bounds, the triangles' indices, the faces'). `boxes` is the
    triangles' (low corners, high corners), `groups` their indices by group,
    `apart` how far each group's box is from each face's."""
    import numpy as np

    low, high = boxes
    bounds, which, of = [np.zeros(0)], [np.zeros(0, dtype=int)], [np.zeros(0, dtype=int)]
    for number, face in enumerate(faces):
        near = np.flatnonzero(apart[:, number] < least)
        if not len(near):
            continue
        patch_low, patch_high = _patches(face)
        for index in near:
            group = groups[index]
            reach = _apart(low[group].min(axis=0), high[group].max(axis=0),
                           patch_low, patch_high) < least
            if not reach.any():
                continue
            bound = _apart(low[group][:, None], high[group][:, None],
                           patch_low[reach], patch_high[reach]).min(axis=1)
            kept = bound < least
            bounds.append(bound[kept])
            which.append(group[kept])
            of.append(np.full(kept.sum(), number))
    bounds, which, of = map(np.concatenate, (bounds, which, of))
    order = np.argsort(bounds, kind="stable")
    return bounds[order], which[order], of[order]


def _apart(low, high, other_low, other_high):
    """How far apart boxes are, given the low and the high corners of each."""
    import numpy as np

    return np.linalg.norm(np.maximum(0.0, np.maximum(other_low - high, low - other_high)),
                          axis=-1)


def _patches(face):
    """The boxes of a face cut evenly along both its parameters:
    (their low corners, their high ones). The box of a whole cylinder holds
    all that is inside it, and would bound nothing there.

    The kernel's own box of a torus that stands off the axes may not hold it,
    so a torus's patch, a fillet's, gets the cube round the patch's middle that
    its longest way out reaches: half of each side's arc at its widest."""
    import numpy as np
    from OCP.Bnd import Bnd_Box
    from OCP.BndLib import BndLib_AddSurface
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Torus
    from OCP.TopAbs import TopAbs_VERTEX

    surface = BRepAdaptor_Surface(face.wrapped)
    # The widest of a face's tolerances: its edges and corners, which the
    # distance is measured to as well, lie off its surface by no more.
    off = BRep_Tool.MaxTolerance_s(face.wrapped, TopAbs_VERTEX)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    count = min(PATCHES, 1 + int(face.BoundingBox().DiagonalLength / PATCH))
    us, vs = np.linspace(u0, u1, count + 1).tolist(), np.linspace(v0, v1, count + 1).tolist()
    torus = surface.Torus() if surface.GetType() == GeomAbs_Torus else None
    found = []
    for u, u_next in zip(us, us[1:]):
        for v, v_next in zip(vs, vs[1:]):
            box = Bnd_Box()
            if torus is None:
                BndLib_AddSurface.Add_s(surface, u, u_next, v, v_next, off, box)
            else:
                ring, tube = torus.MajorRadius(), torus.MinorRadius()
                box.Add(surface.Value((u + u_next) / 2, (v + v_next) / 2))
                box.Enlarge(off + ((ring + tube) * (u_next - u) + tube * (v_next - v)) / 2)
            found.append(box.Get())
    found = np.array(found)
    return found[:, :3], found[:, 3:]


def _flat_faces(triangles):
    """`triangles` as faces of the kernel. One whose corners are on a line
    makes none; the triangles beside it have its edges."""
    import cadquery as cq
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt

    made = []
    for triangle in triangles.tolist():
        outline = BRepBuilderAPI_MakePolygon(*(gp_Pnt(*corner) for corner in triangle), True)
        if outline.IsDone():
            face = BRepBuilderAPI_MakeFace(outline.Wire(), True)
            if face.IsDone():
                made.append(cq.Face(face.Face()))
    return made
