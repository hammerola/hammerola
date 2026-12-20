"""`checklib.volume_difference` -- the material a model and a mesh of it do not share.

The known case is a 40 x 30 x 10 box and things done to it whose volume is
arithmetic: a hole of 3 mm by 5 mm deep the mesh does not have (35.3 mm3), a
model 0.2 mm thicker over the 40 x 30 face (240 mm3), a mesh with a patch of
its top face cut away, two boxes overlapping as a part's bodies do. The box's
faces are flat, so its triangulation is the box itself and every difference
read is the grid's or the method's, never the tessellation's. The round
parts are there for what flat faces cannot show: a cylinder for the band its
tessellation leaves, a dome cut along a wavy rim for a hole whose fans are
not flat.

Two claims are held apart, the same way `test_checklib_deviation.py` does. THE
FILL IS EXACT on the facets it is given -- a column through an edge or a
vertex the facets share is counted once, which no shape here would show by
accident, so it is forced on a cube whose edges the columns run through. AND
THE REPORT IS THE BODIES' -- the volumes, the kinds of cell and the clusters
come out at the figures the geometry fixes.

Everything but the refusal, the cube and the dome needs the CAD kernel and
skips without it, as the deviation tests do. CI's test container has it.
"""

import pytest

from src.cadbuild import checklib


def _cq():
    return pytest.importorskip(
        "cadquery", exc_type=ImportError,
        reason="the CAD kernel does not import in this interpreter, so a model "
               "cannot be tessellated -- see this module's docstring")


def _numpy():
    return pytest.importorskip("numpy")


def _trimesh():
    return pytest.importorskip("trimesh")


def _box():
    return _cq().Workplane("XY").box(40, 30, 10)


def _mesh(shape, rounds=0):
    """A CadQuery shape's surface as one welded mesh, split four ways `rounds` times."""
    numpy, trimesh = _numpy(), _trimesh()
    corners, faces = shape.val().tessellate(0.01, checklib._TESSELLATION_ANGLE)
    vertices, faces = numpy.array([(v.x, v.y, v.z) for v in corners]), numpy.array(faces)
    for _ in range(rounds):
        vertices, faces = trimesh.remesh.subdivide(vertices, faces)
    return trimesh.Trimesh(vertices, faces)


def _holed():
    """The box with a 3 mm hole 5 mm deep in the middle of its top face."""
    return _box().faces(">Z").workplane().hole(3, 5)


# --------------------------------------------------------------------------
# The refusal -- plain Python, so it runs wherever pytest does
# --------------------------------------------------------------------------

def test_volume_difference_refuses_a_tolerance_of_no_width():
    """Before the mesh or the model is looked at -- which is why None stands in."""
    for tolerance in (0.0, -0.01):
        with pytest.raises(ValueError, match="surface's own noise"):
            checklib.volume_difference(None, None, tolerance)


# --------------------------------------------------------------------------
# The fill
# --------------------------------------------------------------------------

def _cube_soup(half):
    """A cube of side `2 * half` round the origin, each face four facets fanned
    round its centre, wound outwards."""
    numpy = _numpy()
    facets = []
    for axis in range(3):
        for sign in (1.0, -1.0):
            normal = numpy.eye(3)[axis] * sign
            u = numpy.eye(3)[(axis + 1) % 3]
            v = numpy.cross(normal, u)
            centre = normal * half
            ring = [centre + half * (a * u + b * v)
                    for a, b in ((1, 1), (-1, 1), (-1, -1), (1, -1))]
            facets += [[centre, ring[k], ring[(k + 1) % 4]] for k in range(4)]
    return numpy.array(facets)


def test_a_column_through_shared_edges_and_corners_crosses_them_once():
    """A 5 mm cube on a 1 mm grid whose cell centres are the whole millimetres.

    Every face's diagonals run through whole millimetres and its centre is one,
    so the columns meet the facets exactly on their shared edges and, at the
    face centre, on the corner four of them share. Counted by any facet that
    touches it, such a column crosses the face twice or four times and the
    parity reads it empty; counted by none, it is empty too. The fill counts
    one, and the cube holds exactly the 5 x 5 x 5 centres inside it, both as a
    parity and as a winding number.
    """
    numpy = _numpy()
    soup = _cube_soup(2.5)
    lo, shape = numpy.full(3, -3.5), (7, 7, 7)
    inside = numpy.zeros(shape, dtype=bool)
    inside[1:6, 1:6, 1:6] = True

    assert (checklib._filled(soup, lo, 1.0, shape, signed=False) == inside).all()
    assert (checklib._filled(soup, lo, 1.0, shape, signed=True) == inside).all()


# --------------------------------------------------------------------------
# The report
# --------------------------------------------------------------------------

def test_a_box_against_its_own_mesh_differs_by_nothing():
    """At a 0.2 mm cell, which every side of the box is a whole number of.

    So the grid holds both bodies to their exact volume, and the two are the
    same facets: nothing differs, no cluster, no warning.
    """
    box = _box()
    res = checklib.volume_difference(_mesh(box), box, 0.01, cell=0.2)

    assert res.mesh_closed and res.cell == 0.2 and res.smallest == 0.4
    assert res.model_volume == pytest.approx(12000.0)
    assert res.mesh_volume == pytest.approx(12000.0)
    assert res.grid_error["model"] < 0.005 and res.grid_error["mesh"] < 0.005
    assert res.mesh_only["share"] < 0.0005 and res.model_only["share"] < 0.0005
    assert not [c for c in res.clusters if c["volume"] >= 1.0]
    assert res.warnings == []


def test_bodies_that_overlap_are_material_once():
    """Two 20 x 20 x 10 boxes sharing half of each, handed over as one Compound.

    That is how a part's bodies come, overlapping where they are fitted into
    each other (a screw in its boss). Counted by parity the 2000 mm3 they
    share would read as empty -- material the mesh of their union has and the
    model lacks -- and summed body by body the model would be 8000 mm3. Each
    body wound outwards, the cells there are inside twice, which is inside,
    and the model's volume is the union's.
    """
    cq = _cq()
    a = cq.Workplane("XY").box(20, 20, 10)
    b = cq.Workplane("XY").box(20, 20, 10).translate((10, 0, 0))
    model = cq.Compound.makeCompound([a.val(), b.val()])
    res = checklib.volume_difference(_mesh(a.union(b)), model, 0.01, cell=0.2)

    assert res.model_volume == pytest.approx(6000.0)
    assert res.mesh_only["volume"] == res.model_only["volume"] == 0.0
    assert res.clusters == [] and res.warnings == []


def test_a_grid_a_percent_off_both_bodies_is_not_warned_of():
    """At the default cell, 40 / 250 = 0.16 mm, the 10 mm side is 62.5 cells.

    The grid counts 63 rows of centres across it (and 250 and 188 across the
    others), so it reads the box 1.07 % large, as it reads a printed part 0.7
    to 2 % off at this cell. Both bodies are read on that grid and agree cell
    for cell, so none of it is a difference, and under 5 % nothing is said.
    """
    box = _box()
    res = checklib.volume_difference(_mesh(box), box, 0.01)

    read = 250 * 188 * 63 * 0.16 ** 3
    assert res.cell == pytest.approx(0.16)
    assert res.grid_error["model"] == pytest.approx((read - 12000.0) / 12000.0)
    assert res.grid_error["mesh"] == pytest.approx((read - 12000.0) / 12000.0)
    assert res.mesh_only["volume"] == res.model_only["volume"] == 0.0
    assert res.warnings == []


def test_a_fill_far_off_its_exact_volume_is_warned_of():
    """The box's mesh with a 10 x 10 x 6 box's inside it, both wound outwards.

    Every edge is run once each way, so the mesh reads as closed, yet it is no
    solid: its exact volume counts the inner box on top of the outer, 12600
    mm3, while the parity reads the inner box as a hollow, 11400 mm3 -- 9.5 %
    off, which is said. The inner box comes out as material the model has and
    the mesh lacks. A 0.2 mm cell keeps every centre off every face.
    """
    numpy, trimesh = _numpy(), _trimesh()
    box = _box()
    outer, inner = _mesh(box), _mesh(_cq().Workplane("XY").box(10, 10, 6))
    both = trimesh.Trimesh(
        numpy.vstack([outer.vertices, inner.vertices]),
        numpy.vstack([outer.faces, inner.faces + len(outer.vertices)]))
    res = checklib.volume_difference(both, box, 0.01, cell=0.2)

    assert res.mesh_closed and res.mesh_volume == pytest.approx(12600.0)
    assert res.grid_error["mesh"] == pytest.approx(1200.0 / 12600.0)
    assert res.grid_error["model"] < 1e-9
    assert len(res.warnings) == 1
    assert "mesh's volume" in res.warnings[0] and "may be wrong" in res.warnings[0]
    assert "smaller cell (now 0.2 mm)" in res.warnings[0]
    assert res.model_only["volume"] == pytest.approx(600.0)


def test_a_hole_the_mesh_does_not_have_is_one_lump_of_its_volume():
    """3 mm across and 5 deep in the model, absent from the mesh: 35.3 mm3.

    Read short of it by the band within the tolerance of its walls, floor and
    mouth (`near_surface`) and by the grid; a lump, since it is many cells
    thick, and flagged, being over 1 mm3.
    """
    res = checklib.volume_difference(_mesh(_box()), _holed(), 0.01)

    assert res.mesh_only["volume"] == pytest.approx(35.34, rel=0.05)
    assert res.model_only["volume"] == 0.0 and res.near_surface["volume"] > 0.0
    assert len(res.clusters) == 1
    hole = res.clusters[0]
    assert (hole["kind"], hole["shape"], hole["flagged"]) == ("mesh_only", "lump", True)
    assert hole["volume"] == res.mesh_only["volume"]
    assert hole["centroid"] == pytest.approx([0.0, 0.0, 2.5], abs=0.2)
    assert hole["depth"] == pytest.approx(1.5, abs=0.2)


def test_a_model_thicker_on_one_face_is_a_layer():
    """0.2 mm more over the 40 x 30 face: 240 mm3, as a layer two cells thick.

    A 0.1 mm cell, so the layer is two cells thick and over the line between a
    layer and a lump is the third; a box round the face keeps the grid within
    its limit, its cell centres 0.05 mm off both faces of the layer.
    """
    cq = _cq()
    thicker = cq.Workplane("XY").box(40, 30, 10.2).translate((0, 0, 0.1))
    res = checklib.volume_difference(_mesh(_box()), thicker, 0.02, cell=0.1,
                                     box=[[-21, -16, 4], [21, 16, 6]])

    assert res.model_only["volume"] == pytest.approx(240.0, rel=0.1)
    assert res.mesh_only["volume"] == 0.0
    assert [(c["kind"], c["shape"]) for c in res.clusters] == [("model_only", "layer")]
    assert res.clusters[0]["thickness"] == pytest.approx(0.2, abs=0.01)
    # The box holds neither body whole, so neither volume can be checked.
    assert res.grid_error == {"model": None, "mesh": None}


def test_a_difference_within_the_tolerance_of_a_surface_is_noise():
    """A cylinder's own triangulation, its round wall pushed out by 10 um.

    The cells between the two walls are the mesh's, and at a tolerance of
    20 um every one of them is within it of both surfaces: all
    `near_surface`, none a difference, none a cluster. How much of it there
    is, is the two meshes' exact volumes apart (the band sampled at the
    cell's centres, so near it rather than at it).
    """
    numpy, trimesh = _numpy(), _trimesh()
    model = _cq().Workplane("XY").cylinder(10, 10)
    soup = checklib._model_soup(model, 0.02, "t")
    wall = trimesh.Trimesh(soup.reshape(-1, 3), numpy.arange(soup.size // 3).reshape(-1, 3))
    out = trimesh.Trimesh(wall.vertices * [1.001, 1.001, 1.0], wall.faces)

    res = checklib.volume_difference(out, model, 0.02)

    assert res.mesh_only["volume"] == res.model_only["volume"] == 0.0
    assert res.clusters == []
    assert res.near_surface["volume"] == pytest.approx(out.volume - wall.volume, rel=0.1)


def _patched(mesh):
    """`mesh` with the facets of its top face within a 6 mm square round
    (12, 8) taken away: a hole of 36 mm2 in the face, clear of the model's."""
    numpy, trimesh = _numpy(), _trimesh()
    centre = mesh.triangles_center
    gone = (centre[:, 2] > 4.99) & (numpy.abs(centre[:, 0] - 12) < 3) & (
        numpy.abs(centre[:, 1] - 8) < 3)
    return trimesh.Trimesh(mesh.vertices, mesh.faces[~gone], process=False)


def test_an_open_mesh_reads_by_its_winding_number_and_is_unsure_at_its_hole():
    """The hole test again, with a 6 mm square cut out of the mesh's top face.

    Open, the mesh goes by its winding number, and away from the cut it reads
    as the closed one does: the totals agree within 5 %. At the cut it says
    neither in nor out, and those cells are `unsure` -- material neither the
    model's nor the mesh's for certain -- rather than a difference.

    The box is split four ways five times over, so its facets share every edge
    (the closed one is closed) and the cut leaves a hole of 64 of them. Both
    on one 0.35 mm grid, 389 620 cells, within what an open mesh is given.
    """
    model, closed = _holed(), _mesh(_box(), rounds=5)
    shut = checklib.volume_difference(closed, model, 0.01, cell=0.35)
    cut = checklib.volume_difference(_patched(closed), model, 0.01, cell=0.35)

    assert shut.mesh_closed and not cut.mesh_closed
    assert cut.mesh_volume is None and cut.grid_error["mesh"] is None
    for kind in ("mesh_only", "model_only", "near_surface"):
        assert getattr(cut, kind)["volume"] == pytest.approx(
            getattr(shut, kind)["volume"], rel=0.05, abs=1e-9)
    assert shut.unsure["volume"] == 0.0
    # Within the half ball of 6 mm round the cut that the cut's own solid
    # angle can reach to 0.3 from.
    assert 1.0 < cut.unsure["volume"] < 2.0 / 3.0 * 3.1416 * 6 ** 3


def test_an_open_mesh_has_a_grid_of_its_own_size(monkeypatch):
    """The open box of the test above on a 0.5 mm grid, 129 024 cells, with
    room for 100 000: the winding number costs time per cell, so an open mesh's
    cell grows to fit as a closed mesh's grows to the build's memory, and the
    warning says why. The closed box keeps the cell it asked for.
    """
    numpy = _numpy()
    monkeypatch.setattr(checklib, "_OPEN_GRID_CELLS", 100_000)
    model, closed = _holed(), _mesh(_box(), rounds=5)
    shut = checklib.volume_difference(closed, model, 0.01, cell=0.5)
    cut = checklib.volume_difference(_patched(closed), model, 0.01, cell=0.5)

    assert shut.cell == 0.5 and shut.warnings == []
    assert cut.cell > 0.5
    assert numpy.ceil(numpy.array([42.0, 32.0, 12.0]) / cut.cell).prod() <= 100_000
    assert [w for w in cut.warnings if "over the 100000" in w and "winding number" in w]


def test_the_fast_winding_number_is_the_one_every_facet_sums_to():
    """`_fast_winding` against the solid angles of all the fans, cell by cell.

    A dome as a scan leaves one: a 15 mm sphere with its top cut away along a
    rim that rises and falls 4 mm three times round, so the hole runs round
    the whole part and the fans over it are not flat. At a 0.1 mm cell its
    256 fans are 38 000 slices, and each level of the tree a cell takes nodes
    from adds to the error. Slabs of cells inside the dome, by its rim, in
    the hole and outside see the cap from every side, and none is further
    than 0.025 from the exact sum: the bands at 0.3 and 0.7 are eight times
    that from the 0.5 a hole's mouth reads.
    """
    numpy, trimesh = _numpy(), _trimesh()
    sphere = trimesh.creation.icosphere(subdivisions=5, radius=15.0)
    centre = sphere.triangles_center
    kept = centre[:, 2] < 4.0 * numpy.sin(3.0 * numpy.arctan2(centre[:, 1], centre[:, 0]))
    fans = checklib._cap(numpy.asarray(sphere.vertices),
                         numpy.asarray(sphere.faces[kept], dtype=numpy.int64))
    size, shape = 0.1, (24, 24, 4)
    pieces = checklib._sliced(fans, checklib._CAP_SLICE_CELLS * size)

    seen = []
    for at in ([0, 0, 0], [0, 0, -6], [8, 0, 2], [0, 10, -2], [0, 0, 10], [12, 6, 0]):
        lo = numpy.array(at, dtype=float) - [1.2, 1.2, 0.2]
        fast = checklib._fast_winding(pieces, lo, size, shape)
        centres = lo + (numpy.indices(shape).reshape(3, -1).T + 0.5) * size
        exact = checklib._solid_angle(
            numpy.repeat(centres, len(fans), axis=0), numpy.tile(fans, (len(centres), 1, 1))
        ).reshape(len(centres), -1).sum(axis=1).reshape(shape) / (4 * numpy.pi)
        assert numpy.abs(fast - exact).max() < 0.025, at
        seen += [exact.min(), exact.max()]
    # The slabs reach across the bands: from one side of the cap to the other.
    assert min(seen) < -0.45 and max(seen) > 0.45
