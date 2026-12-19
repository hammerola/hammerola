"""`checklib.deviation` -- the scan of the real part against the model of it.

Two claims are worth separating, because a test of either alone can pass while
the other is false. THE SEARCH IS EXACT: the KD-tree over facet centres plus the
`bound + reach` ball returns the same nearest facet brute force does, held here
against `trimesh.proximity.closest_point_naive` over the very same triangle
soup. AND THE SOUP IS THE MODEL'S SURFACE: the bisection that makes the ball
narrow splits facets without moving the surface they cover, and the whole of it
-- tessellation, bisection, sign -- lands on the number a sphere of a known
radius must give. The first test cannot see a bisection that lost area (it
compares against the same soup) and the second cannot localise an error; both
are needed.

Everything but the one refusal needs the CAD kernel and skips without it, the
same split `test_checklib_printability.py` makes. CI's test container has the
kernel, so it all runs there.

The known case throughout is a pair of spheres: a model of radius 10 and a scan
of radius 10.5 is +0.5 mm everywhere by construction, with the tessellation's own
sag -- measured 12 um at this radius and the one angular tolerance this module
has -- as the only thing between that and the reading. Nothing about the answer
depends on where the scan sits relative to the model's centre, which is the
point: `deviation` moves nothing, so a scan is measured where the author put it.
"""

import pytest

from src.cadbuild import checklib
from src.cadbuild.palette import MOCK_COLOR
from src.cadbuild.parts import KIND_MOCK, catalogue_colors, read_catalogue

def _cq():
    return pytest.importorskip(
        "cadquery", exc_type=ImportError,
        reason="the CAD kernel does not import in this interpreter, so a model "
               "cannot be tessellated -- see this module's docstring")


def _numpy():
    return pytest.importorskip("numpy")


def _trimesh():
    return pytest.importorskip("trimesh")


class Model:
    """The one door `read_catalogue` opens."""

    def __init__(self, catalogue):
        self._catalogue = catalogue

    def parts(self):
        return self._catalogue


def _sphere_scan(radius, subdivisions=4):
    """An icosphere whose vertices sit exactly `radius` from the origin."""
    return _trimesh().creation.icosphere(subdivisions=subdivisions, radius=radius)


# --------------------------------------------------------------------------
# The refusal -- plain Python, so it runs wherever pytest does
# --------------------------------------------------------------------------

def test_deviation_refuses_a_band_of_no_width():
    """Before the scan or the model is looked at -- which is why None stands in."""
    for tolerance in (0.0, -0.1):
        with pytest.raises(ValueError, match="half-width"):
            checklib.deviation(None, None, tolerance)


def test_deviation_refuses_a_normal_limit_with_no_reach():
    """Without `search_mm` the search for a facing facet would span the part."""
    with pytest.raises(ValueError, match="needs search_mm"):
        checklib.deviation(None, None, 0.1, normal_limit_deg=80)


# --------------------------------------------------------------------------
# The measurements -- these need the kernel
# --------------------------------------------------------------------------

def test_the_bisection_splits_the_surface_without_moving_it():
    """The facets get smaller and the surface stays where it was.

    Both halves matter and neither implies the other: an area that survives says
    nothing was lost, and a reach under the limit is what makes the search ball
    narrow. A bisection that dropped a facet would leave the exactness test below
    perfectly green, because that test measures against the soup this produces.
    """
    cq, numpy = _cq(), _numpy()
    corners, faces = (cq.Workplane("XY").box(20, 14, 8).faces(">Z").hole(6)
                      .val().tessellate(0.02, checklib._TESSELLATION_ANGLE))
    coarse = numpy.array([(v.x, v.y, v.z) for v in corners],
                         dtype=float)[numpy.array(faces, dtype=numpy.int64)]
    fine = checklib._bisected(coarse, 0.5)

    def area(triangles):
        return float(numpy.linalg.norm(
            numpy.cross(triangles[:, 1] - triangles[:, 0],
                        triangles[:, 2] - triangles[:, 0]), axis=1).sum() / 2.0)

    assert checklib._reach(coarse).max() > 0.5 and len(fine) > len(coarse)
    assert checklib._reach(fine).max() <= 0.5
    assert area(fine) == pytest.approx(area(coarse), rel=1e-9)


def test_the_distance_is_the_one_brute_force_measures():
    """The ball query against `closest_point_naive`, which looks at every facet.

    The shape is chosen to be the case an approximation fails on: a 1 mm wall
    with a hole through it, so most of the volume is within a millimetre of two
    surfaces at once. Measured, the two agree EXACTLY -- the assertion
    leaves a bit of room because the two compute the length of the same vector by
    different routes, not because the facet chosen can differ.

    A DELIBERATELY COARSE `facet`, which is both halves of what this measures.
    `closest_point_naive` is quadratic in space -- it builds one array of
    points x facets -- so 2 479 facets here against the 307 127 the default would
    bisect this shape into is 24 MB rather than 2.9 GB, and it also leaves the
    widest `reach` at 2 mm: the ball then holds a hundred-odd candidates per point
    instead of a handful, which is more of the search exercised rather than less
    -- the per-facet exclusion included, since the radii now span a decade.
    """
    cq, numpy, trimesh = _cq(), _numpy(), _trimesh()
    soup, normals, tree, reach = checklib._facets(
        cq.Workplane("XY").box(20, 14, 8).faces(">Z").shell(-1.0).faces(">X").hole(4),
        0.1, 2.0, "deviation(t)")
    brute = trimesh.Trimesh(vertices=soup.reshape(-1, 3),
                            faces=numpy.arange(3 * len(soup)).reshape(-1, 3),
                            process=False)
    points = numpy.random.default_rng(7).uniform(
        [-14, -11, -6], [14, 11, 12], size=(400, 3))

    mine, facet = checklib._signed_distance(points, soup, normals, tree, reach)
    _, theirs, _ = trimesh.proximity.closest_point_naive(brute, points)
    assert numpy.abs(numpy.abs(mine) - theirs).max() < 1e-12
    measured = numpy.linalg.norm(
        points - trimesh.triangles.closest_point(soup[facet], points), axis=1)
    assert numpy.abs(measured - theirs).max() < 1e-12


def test_the_sign_is_the_nearest_facets_and_a_reversed_face_keeps_it():
    """In the WALL of a shelled box the reading is negative; in the cavity, positive.

    Which way round this is decides where the map paints blue and where red, and
    it rests on `Shape.tessellate` reversing the winding of a reversed face --
    which the inner surface of a shell is. The magnitudes are identical either
    way, so the one other test that shells a box cannot see the sign flip: it
    compares `abs()` against brute force.

    The two points are 0.3 mm inside the outer wall of a 1 mm shell, and the
    middle of the cavity, whose nearest surface is the inner floor 3 mm below.
    Neither is near a tie, so the case `_signed_distance` leaves undecided -- a
    point exactly in the plane of the facet that won -- is not in play.
    """
    cq, numpy = _cq(), _numpy()
    walled = cq.Workplane("XY").box(20, 14, 8).faces(">Z").shell(-1.0)
    at, _ = checklib._signed_distance(
        numpy.array([[-9.7, 0.0, 0.0], [0.0, 0.0, 0.0]]),
        *checklib._facets(walled, 0.1, 2.0, "deviation(t)"))

    assert at[0] == pytest.approx(-0.3, abs=0.01)
    assert at[1] == pytest.approx(3.0, abs=0.01)


def test_the_answer_does_not_depend_on_what_meshed_the_shape_before():
    """A shape carrying somebody else's triangulation reads like a fresh one.

    `Shape.mesh` remeshes only when the shape has no triangulation at the LINEAR
    tolerance asked for, so a shape meshed once already answers with THAT mesh
    and the angular tolerance this module steers by is dropped on the floor. Two
    ordinary things reach it: a `@cache`-decorated builder handing the same
    object to a second call, and the STL export the build runs before `checks()`.

    Measured, the pre-meshed sphere read `maximum` 0.51998 against the
    0.51166 a fresh one reads -- a tenth of the band being measured, off a model
    and a scan that had not moved.
    """
    cq = _cq()
    scan = _sphere_scan(10.5)
    twice = cq.Workplane("XY").sphere(10)
    first = vars(checklib.deviation(scan, twice, 0.1)[1])
    again = vars(checklib.deviation(scan, twice, 0.1)[1])

    meshed = cq.Workplane("XY").sphere(10)
    meshed.val().mesh(0.001, 0.5)
    borrowed = vars(checklib.deviation(scan, meshed, 0.1)[1])

    fresh = vars(checklib.deviation(scan, cq.Workplane("XY").sphere(10), 0.1)[1])
    assert again == first == borrowed == fresh


def test_a_scan_larger_than_the_model_reads_as_missing_material():
    """+0.5 mm everywhere, and one band holding the whole of it."""
    bands, report = checklib.deviation(
        _sphere_scan(10.5), _cq().Workplane("XY").sphere(10), 0.1)

    assert sorted(bands) == ["deviation_outside"]
    assert report.points == len(_sphere_scan(10.5).vertices)
    # A tessellation lies INSIDE a convex surface and never outside it, so
    # nothing can read nearer than the 0.5 mm the two radii differ by, and the
    # sag -- measured 12 um at this radius -- is the whole of the spread above it.
    assert report.minimum >= 0.5
    assert 0.5 < report.maximum < 0.52
    # Everything is out the SAME way here, so the two medians coincide. The test
    # below on a scan that strays both ways is what separates them.
    assert 0.5 < report.median_signed < 0.51
    assert report.median_absolute == report.median_signed
    assert report.within[0.1] == 0.0


def test_a_scan_smaller_than_the_model_reads_as_a_model_too_thick():
    """The same distance with the other sign -- the half of it a normal decides."""
    bands, report = checklib.deviation(
        _sphere_scan(9.5), _cq().Workplane("XY").sphere(10), 0.1)

    assert sorted(bands) == ["deviation_inside"]
    # The same 0.5 mm floor read from the other side: the tessellation stands
    # inside the true sphere, so a scan inside that is nearer to it than to the
    # surface it stands for -- never further.
    assert report.minimum >= -0.5
    assert -0.5 < report.maximum < -0.48
    assert -0.5 < report.median_signed < -0.49
    assert report.median_absolute == -report.median_signed


def test_the_two_medians_are_not_one_number():
    """A scan that strays both ways: the signed median says 0.05, the truth is 0.5.

    The failure this is here for is a reading of `median_signed` as "how far off
    the print is". Three zones of roughly a third of the surface each -- 0.6 mm
    in, 0.05 mm out, 0.5 mm out -- put the SIGNED median in the middle zone,
    because the zone that straddles the crossing is the one that is nearly right,
    while two thirds of the surface is half a millimetre out or worse. A single
    `median` printed next to `within` reads as the second of those and is the
    first, which is why neither of them is called that.
    """
    numpy, trimesh = _numpy(), _trimesh()
    base = _sphere_scan(10.0)
    corner = numpy.asarray(base.vertices)
    outward = corner / numpy.linalg.norm(corner, axis=1)[:, None]
    # A sphere's zones have area in proportion to their height (Archimedes), so
    # cutting at z = -2 and z = 4 is roughly 40/30/30 of the surface.
    strayed = numpy.where(corner[:, 2] < -2.0, -0.6,
                          numpy.where(corner[:, 2] > 4.0, 0.5, 0.05))
    scan = trimesh.Trimesh(vertices=corner + outward * strayed[:, None],
                           faces=base.faces, process=False)

    _, report = checklib.deviation(scan, _cq().Workplane("XY").sphere(10), 0.1)

    assert report.median_signed == pytest.approx(0.05, abs=0.02)
    assert report.median_absolute == pytest.approx(0.5, abs=0.02)
    assert report.within[0.1] == pytest.approx(0.31, abs=0.06)


def test_the_bands_are_the_scan_cut_by_how_far_it_strayed():
    """Three bands, each a piece of the scan, each a catalogue entry as it stands.

    The scan is pushed 0.3 mm in below one latitude and 0.3 mm out above another
    and left alone in between, so all three bands exist and every face of the
    scan lands in exactly one of them.

    IT GOES THROUGH `read_catalogue` AND `catalogue_colors` rather than being
    inspected field by field, because that is where the two things this design
    rests on are decided: that `"mock"` is a kind the build accepts for a mesh,
    and that a colour written into the entry BEATS the grey a mock is otherwise
    painted. Without the second, all three bands come out one colour.
    """
    cq, numpy, trimesh = _cq(), _numpy(), _trimesh()
    model = cq.Workplane("XY").sphere(10)
    base = _sphere_scan(10.0)
    corner = numpy.asarray(base.vertices)
    outward = corner / numpy.linalg.norm(corner, axis=1)[:, None]
    strayed = numpy.where(corner[:, 2] < -4.0, -0.3,
                          numpy.where(corner[:, 2] > 4.0, 0.3, 0.0))
    scan = trimesh.Trimesh(vertices=corner + outward * strayed[:, None],
                           faces=base.faces, process=False)

    bands, report = checklib.deviation(scan, model, 0.1, name="gap")

    assert sorted(bands) == ["gap_inside", "gap_outside", "gap_within"]
    # Every face of the scan is in exactly one band and none is invented.
    assert sum(len(record["mesh"].faces)
               for record in bands.values()) == len(scan.faces)
    assert all(record["kind"] == KIND_MOCK for record in bands.values())
    assert report.minimum == pytest.approx(-0.3, abs=0.03)
    assert report.maximum == pytest.approx(0.3, abs=0.03)

    read = read_catalogue(Model(
        dict(bands, ball={"shape": model, "kind": "printable"})))
    painted = {key: colour for key, colour in catalogue_colors(read).items()
               if key in bands}
    assert len(set(painted.values())) == 3
    assert MOCK_COLOR not in painted.values()


def _strayed_scan(base, out_beyond_z):
    """`base` with every vertex past +-`out_beyond_z` pushed 0.3 mm outwards."""
    numpy, trimesh = _numpy(), _trimesh()
    corner = numpy.asarray(base.vertices)
    outward = corner / numpy.linalg.norm(corner, axis=1)[:, None]
    strayed = numpy.where(numpy.abs(corner[:, 2]) > out_beyond_z, 0.3, 0.0)
    return trimesh.Trimesh(vertices=corner + outward * strayed[:, None],
                           faces=base.faces, process=False)


def test_the_report_counts_the_surface_under_each_threshold():
    """`within` is a fraction, it is nested, and 0.5 mm covers a 0.3 mm stray."""
    _, report = checklib.deviation(
        _strayed_scan(_sphere_scan(10.0), 4.0),
        _cq().Workplane("XY").sphere(10), 0.1, thresholds=(0.05, 0.1, 0.5))

    assert sorted(report.within) == [0.05, 0.1, 0.5]
    assert report.within[0.5] == pytest.approx(1.0)
    assert 0.3 < report.within[0.1] < 0.7
    assert report.within[0.05] <= report.within[0.1]


def test_the_figures_follow_the_area_and_not_how_many_points_fell_on_it():
    """Measuring one zone more densely must not make the report about that zone.

    The same scan twice, the second with the UNTOUCHED middle subdivided twice
    over: sixteen times the faces in that zone and six times the vertices in the
    whole scan, over exactly the same surface standing in exactly the same place.
    A fraction counted per vertex would move a
    long way -- most of the scan's points are now in the middle -- and one
    weighted by area does not move at all, which is what `_weighted_median` and
    `within` claim about themselves. Measured, a per-vertex `within`
    reads 0.42 on the first and 0.91 on the second, so both assertions below turn
    red if the weighting is ever dropped.
    """
    numpy, trimesh = _numpy(), _trimesh()
    model = _cq().Workplane("XY").sphere(10)
    base = _sphere_scan(10.0, subdivisions=3)
    thicker, refaced = numpy.asarray(base.vertices), numpy.asarray(base.faces)
    for _ in range(2):
        thicker, refaced = trimesh.remesh.subdivide(
            thicker, refaced,
            face_index=numpy.flatnonzero(numpy.abs(
                thicker[refaced][:, :, 2]).max(axis=1) <= 4.0))

    _, sparse = checklib.deviation(_strayed_scan(base, 4.0), model, 0.1)
    _, dense = checklib.deviation(
        _strayed_scan(trimesh.Trimesh(vertices=thicker, faces=refaced, process=False),
                      4.0), model, 0.1)

    assert dense.points > 3 * sparse.points
    assert dense.within[0.1] == pytest.approx(sparse.within[0.1], abs=0.02)
    assert dense.median_absolute == pytest.approx(sparse.median_absolute, abs=0.02)


# --------------------------------------------------------------------------
# Spots, the normal limit, and what lies beyond the model
# --------------------------------------------------------------------------

def _mesh(shape):
    """A CadQuery shape's surface as one welded mesh, as CAD tessellates it."""
    trimesh = _trimesh()
    corners, faces = shape.val().tessellate(0.01, checklib._TESSELLATION_ANGLE)
    return trimesh.Trimesh([(v.x, v.y, v.z) for v in corners], faces)


def _finer(mesh, picked, rounds):
    """`mesh` with the faces `picked` (by their centres) split four ways, `rounds` times."""
    numpy, trimesh = _numpy(), _trimesh()
    vertices, faces = mesh.vertices, mesh.faces
    for _ in range(rounds):
        vertices, faces = trimesh.remesh.subdivide(
            vertices, faces,
            face_index=numpy.flatnonzero(picked(vertices[faces].mean(axis=1))))
    return trimesh.Trimesh(vertices, faces)


def test_a_pad_the_model_lacks_is_one_feature_of_its_own_volume():
    """A 5 x 5 x 1 pad on a 40 x 30 x 10 box: one spot, outside, a feature.

    Its volume beyond the 0.1 mm tolerance is the top, 25 mm2 at 1 mm, and
    the four walls, 20 mm round, whose distance grows from 0 to 1 mm up them:
    (1 - 0.1) x 25 + 20 x 0.9^2 / 2 = 30.6 mm3.
    """
    cq = _cq()
    model = cq.Workplane("XY").box(40, 30, 10)
    scan = _finer(_mesh(model.union(
        cq.Workplane("XY").box(5, 5, 1).translate((0, 0, 5.5)))),
        lambda centre: centre[:, 2] > 5.0, 5)

    _, report = checklib.deviation(scan, model, 0.1)

    assert report.found == 1
    spot = report.clusters[0]
    assert (spot["sign"], spot["nature"]) == (1, "feature")
    assert spot["volume"] == pytest.approx(30.6, rel=0.02)
    assert report.feature_share == pytest.approx(1.0)


def _wall(cq, shift):
    """A 1 mm wall and its scan with the top face's points moved `shift` mm down.

    The bottom face is scanned four times as densely: most of a real scan faces
    its model, and the vote that turns a scan wound inside out counts on it.
    """
    numpy, trimesh = _numpy(), _trimesh()
    model = cq.Workplane("XY").box(20, 20, 1)
    scan = _finer(_finer(_mesh(model), lambda centre: numpy.abs(centre[:, 2]) > 0.49, 4),
                  lambda centre: centre[:, 2] < -0.49, 1)
    moved = numpy.array(scan.vertices)
    top = moved[:, 2] > 0.49
    moved[top, 2] -= shift
    return model, trimesh.Trimesh(moved, scan.faces, process=False), int(top.sum())


def test_the_normal_limit_reads_a_thin_wall_against_its_own_face():
    """Sunk 0.6 mm into a 1 mm wall, the face is nearer the far side: -0.4.

    With the limit it is read against its own face: -0.6. Sunk 1.2 mm, right
    through, the nearest face reads +0.2, outside, which is false. With the
    limit no face facing that way is within `search_mm`, so the face is
    beyond, on the side the winding test puts it: out of the model, since it
    went through the wall into the air behind. The four bottom corners are
    beyond too: the side faces between them and the sunk face are folded over,
    and the corners' normals face away from every facet near them. They lie
    on the model's own corner, where inside meets outside, so their side is
    not asserted.
    """
    cq = _cq()
    model, scan, moved = _wall(cq, 0.6)
    _, plain = checklib.deviation(scan, model, 0.1)
    _, limited = checklib.deviation(scan, model, 0.1, normal_limit_deg=80,
                                    search_mm=1.0)
    assert plain.minimum == pytest.approx(-0.4, abs=1e-9)
    assert plain.clusters[0]["depth"] == pytest.approx(0.4, abs=1e-9)
    assert limited.minimum == pytest.approx(-0.6, abs=1e-9)
    assert limited.clusters[0]["depth"] == pytest.approx(0.6, abs=1e-9)
    assert limited.normals_flipped is False
    assert limited.beyond["in_model"]["count"] == limited.beyond["out_of_model"]["count"] == 0

    model, scan, moved = _wall(cq, 1.2)
    _, plain = checklib.deviation(scan, model, 0.1)
    _, limited = checklib.deviation(scan, model, 0.1, normal_limit_deg=80,
                                    search_mm=1.0)
    out, into = limited.beyond["out_of_model"], limited.beyond["in_model"]
    assert plain.maximum == pytest.approx(0.2, abs=1e-9)
    assert out["count"] + into["count"] == moved + 4
    assert out["count"] >= moved
    assert out["clusters"][0]["extreme"] == pytest.approx(0.2, abs=1e-9)
    assert limited.maximum < 0.1


def test_a_scan_wound_inside_out_reads_as_one_wound_right():
    """Turned whole, its normals are turned back; turned in a patch, it is wound
    alike first. Nothing else in the report moves either way.

    The patch is a square of the bottom face, one piece joined by shared
    edges, round the piece's first face, where its walk starts: wound alike
    from there the piece would come out as the patch is, and it keeps the
    winding most of its faces have instead.
    """
    cq, numpy, trimesh = _cq(), _numpy(), _trimesh()
    model, scan, _ = _wall(cq, 0.6)
    whole = trimesh.Trimesh(scan.vertices, scan.faces[:, [0, 2, 1]], process=False)
    patched = numpy.array(scan.faces)
    centre = scan.vertices[patched].mean(axis=1)
    bottom = centre[:, 2] < -0.49
    start = centre[numpy.flatnonzero(bottom)[0], :2]
    patch = bottom & (numpy.abs(centre[:, :2] - start).max(axis=1) < 5)
    patched[patch] = patched[patch][:, [0, 2, 1]]

    def read(mesh):
        return vars(checklib.deviation(mesh, model, 0.1, normal_limit_deg=80,
                                       search_mm=1.0)[1])

    right = read(scan)
    wrong = read(whole)
    assert wrong["normals_flipped"] and not right["normals_flipped"]
    assert {**wrong, "normals_flipped": False} == right
    assert read(trimesh.Trimesh(scan.vertices, patched, process=False)) == right


def test_what_the_model_lacks_altogether_is_beyond_on_its_side():
    """A 3 mm boss on top and a 3 mm deep pocket in it, at `search_mm` 2.

    The boss's top is outside the model, the pocket's floor inside its
    material; each is one spot on its side, and neither reaches the medians,
    the extremes or `within` -- whose denominator loses their area too.
    """
    cq, numpy = _cq(), _numpy()
    model = cq.Workplane("XY").box(40, 30, 10)
    shape = (model.union(cq.Workplane("XY").circle(3).extrude(3)
                         .translate((-10, 0, 5)))
             .cut(cq.Workplane("XY").box(6, 6, 3).translate((10, 0, 3.5))))
    mesh = _mesh(shape)
    scan = _trimesh().Trimesh(*_trimesh().remesh.subdivide_to_size(
        mesh.vertices, mesh.faces, 1.0))
    at = numpy.asarray(scan.vertices)
    boss_top = int((at[:, 2] > 7.0).sum())
    pocket_floor = int(((at[:, 2] < 3.0) & (at[:, 2] > -4.0)
                        & (numpy.abs(at[:, 0] - 10) < 3.001)
                        & (numpy.abs(at[:, 1]) < 3.001)).sum())

    _, plain = checklib.deviation(scan, model, 0.1)
    _, limited = checklib.deviation(scan, model, 0.1, search_mm=2.0)

    out, into = limited.beyond["out_of_model"], limited.beyond["in_model"]
    assert (out["count"], into["count"]) == (boss_top, pocket_floor)
    assert [spot["sign"] for spot in out["clusters"]] == [1]
    assert [spot["sign"] for spot in into["clusters"]] == [-1]
    assert out["clusters"][0]["centroid"][:2] == pytest.approx([-10, 0], abs=0.2)
    assert into["clusters"][0]["centroid"][:2] == pytest.approx([10, 0], abs=0.2)
    assert -2.0 <= limited.minimum and limited.maximum <= 2.0
    assert limited.within[0.1] == pytest.approx(
        plain.within[0.1] * scan.area / (scan.area - out["area"] - into["area"]))


def test_the_side_beyond_is_the_winding_and_not_the_nearest_face():
    """Deep in a box, nearest the floor of a second body that overlaps it.

    That floor lies inside the box's material and the points are below it, so
    read by the nearest face they are outside, +3 mm; they are in the box, as
    the winding and the kernel both say.
    """
    cq, numpy, trimesh = _cq(), _numpy(), _trimesh()
    box = cq.Workplane("XY").box(40, 30, 10)
    model = cq.Compound.makeCompound(
        [box.val(), cq.Workplane("XY").box(4, 4, 4).translate((0, 0, 5)).val()])
    patch = trimesh.Trimesh([[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0]],
                            [[0, 1, 2], [0, 2, 3]], process=False)

    _, report = checklib.deviation(trimesh.util.concatenate([_mesh(box), patch]),
                                   model, 0.1, search_mm=2.0)

    assert (report.beyond["in_model"]["count"],
            report.beyond["out_of_model"]["count"]) == (4, 0)
    solid = checklib.material_at(model)
    assert all(solid(*corner) for corner in patch.vertices)


def _sheet(step, half, rise):
    """A scan of the top of a 20 x 20 x 5 box: a grid `step` apart over
    +-`half` mm, each point raised by `rise(x, y)` mm."""
    numpy, trimesh = _numpy(), _trimesh()
    grid = numpy.arange(-half, half + step / 2, step)
    x, y = (axis.reshape(-1) for axis in numpy.meshgrid(grid, grid))
    n = len(grid)
    cell = (numpy.arange(n - 1)[:, None] * n + numpy.arange(n - 1)).reshape(-1)
    faces = numpy.concatenate([numpy.stack([cell, cell + 1, cell + n], 1),
                               numpy.stack([cell + 1, cell + n + 1, cell + n], 1)])
    return trimesh.Trimesh(numpy.stack([x, y, 2.5 + rise(x, y)], 1), faces,
                           process=False)


def test_a_gap_narrower_than_the_bridge_does_not_split_a_spot():
    """A 3 x 3 mm pad 0.5 mm proud, with a 0.2 mm strip of scan missing across it.

    The default bridge, three median edges of the 0.1 mm grid, spans the strip:
    one spot. At 0.01 mm the two halves share no edge and no bridge: two.
    """
    numpy = _numpy()
    model = _cq().Workplane("XY").box(20, 20, 5)
    sheet = _sheet(0.1, 2.0, lambda x, y: numpy.where(
        (numpy.abs(x) <= 1.5) & (numpy.abs(y) <= 1.5), 0.5, 0.0))
    kept = ~(numpy.abs(sheet.vertices[sheet.faces][:, :, 0]) < 0.05).any(axis=1)
    scan = _trimesh().Trimesh(sheet.vertices, sheet.faces[kept], process=False)

    _, joined = checklib.deviation(scan, model, 0.1)
    _, apart = checklib.deviation(scan, model, 0.1, bridge_mm=0.01)

    assert (joined.found, apart.found) == (1, 2)


def test_a_wide_shallow_rise_is_texture_however_large():
    """10 x 10 mm, 0.15 mm proud at T 0.1: the area and the vertices of a
    feature, not the depth (twice the tolerance) -- and it takes all three."""
    numpy = _numpy()
    sheet = _sheet(0.25, 6.0, lambda x, y: numpy.where(
        (numpy.abs(x) <= 5) & (numpy.abs(y) <= 5), 0.15, 0.0))

    _, report = checklib.deviation(sheet, _cq().Workplane("XY").box(20, 20, 5), 0.1)

    assert report.found == 1
    spot = report.clusters[0]
    assert spot["area"] > 4 and spot["vertices"] > 25
    assert (spot["nature"], report.feature_share) == ("texture", 0.0)


def test_groups_under_five_vertices_are_dropped_and_their_volume_still_counts():
    """A feature pad and four lone groups of 1, 2, 3 and 4 points 0.6 mm proud.

    The groups lie a millimetre from each other and two from the pad, past
    the 0.3 mm bridge: each is a group of its own, too small to be a spot.
    Their volume off tolerance is still part of the whole the pad's
    `feature_share` is a fraction of, so the pad is under 1 of it by theirs.
    """
    numpy = _numpy()
    groups = [[(-20, -20)], [(-20, -10), (-19, -10)], [(-20, 0), (-19, 0), (-18, 0)],
              [(-20, 10), (-19, 10), (-20, 11), (-19, 11)]]
    lone = {point for group in groups for point in group}

    def rise(x, y):
        on_grid = zip(numpy.round(x * 10).astype(int).tolist(),
                      numpy.round(y * 10).astype(int).tolist())
        bumps = numpy.array([0.6 if point in lone else 0.0 for point in on_grid])
        pad = (x >= 0.25) & (x <= 2.75) & (numpy.abs(y) <= 1.25)
        return numpy.where(pad, 0.25, bumps)

    sheet = _sheet(0.1, 3.0, rise)

    _, report = checklib.deviation(sheet, _cq().Workplane("XY").box(20, 20, 5), 0.1)

    assert (report.found, report.dropped) == (1, len(groups))
    pad = report.clusters[0]
    assert pad["nature"] == "feature"
    weight = numpy.bincount(sheet.faces.reshape(-1),
                            weights=numpy.repeat(sheet.area_faces, 3) / 3.0,
                            minlength=len(sheet.vertices))
    raised = numpy.isclose(sheet.vertices[:, 2], 3.1)
    assert raised.sum() == len(lone)
    small = float(((0.6 - 0.1) * weight[raised]).sum())
    assert report.feature_share == pytest.approx(pad["volume"] / (pad["volume"] + small),
                                                 rel=1e-9)
    assert report.feature_share < 0.8


def test_bumps_under_a_fifth_of_a_millimetre_are_texture():
    """Bumps +-0.15 mm high and 0.3 mm across, a hundred of them: no feature.

    Each is its own small spot, too shallow (depth under twice the tolerance)
    and too small to be anything but the surface's texture.
    """
    numpy = _numpy()
    rng = numpy.random.default_rng(3)
    centres = numpy.stack(numpy.meshgrid(numpy.arange(-2.7, 2.8, 0.6),
                                         numpy.arange(-2.7, 2.8, 0.6)), -1).reshape(-1, 2)
    centres += rng.uniform(-0.1, 0.1, centres.shape)
    heights = rng.choice([-0.15, 0.15], len(centres))

    def bumps(x, y):
        r = numpy.linalg.norm(numpy.stack([x, y], 1)[:, None] - centres[None], axis=2)
        return (heights * numpy.where(r < 0.15, numpy.cos(numpy.pi * r / 0.3) ** 2,
                                      0.0)).sum(axis=1)

    _, report = checklib.deviation(_sheet(0.025, 3.0, bumps),
                                   _cq().Workplane("XY").box(20, 20, 5), 0.1,
                                   clusters=1000)

    assert (report.found, report.dropped) == (100, 0)
    assert {spot["nature"] for spot in report.clusters} == {"texture"}
    assert report.feature_share == 0.0


def test_the_facing_search_is_the_one_brute_force_measures(monkeypatch):
    """`_facing_distance` against every facet, compatible ones only.

    Started at two facets a round, so nearly every point is settled only after
    several rounds -- the path a scan's thin walls take and the sphere and
    box tests above never need.
    """
    cq, numpy, trimesh = _cq(), _numpy(), _trimesh()
    soup, normals, tree, reach = checklib._facets(
        cq.Workplane("XY").box(20, 14, 8).faces(">Z").shell(-1.0).faces(">X").hole(4),
        0.1, 2.0, "deviation(t)")
    rng = numpy.random.default_rng(11)
    points = rng.uniform([-12, -9, -6], [12, 9, 6], size=(300, 3))
    along = rng.normal(size=(300, 3))
    along /= numpy.linalg.norm(along, axis=1)[:, None]
    cos_limit = numpy.cos(numpy.radians(80))
    monkeypatch.setattr(checklib, "_FACING_FIRST", 2)

    mine = checklib._facing_distance(points, along, cos_limit, 3.0,
                                     soup, normals, tree, reach)

    every = numpy.repeat(numpy.arange(len(points)), len(soup))
    facet = numpy.tile(numpy.arange(len(soup)), len(points))
    span = numpy.linalg.norm(points[every] - trimesh.triangles.closest_point(
        soup[facet], points[every]), axis=1)
    span[numpy.einsum("ij,ij->i", along[every], normals[facet]) < cos_limit] = numpy.inf
    theirs = span.reshape(len(points), -1).min(axis=1)
    theirs[theirs > 3.0] = numpy.nan
    assert numpy.isnan(mine).tolist() == numpy.isnan(theirs).tolist()
    assert numpy.nanmax(numpy.abs(numpy.abs(mine) - theirs)) < 1e-12


def test_the_winding_says_what_the_kernel_says_about_material():
    """Inside a shelled box with a slot through its wall, against `material_at`.

    Only flat faces, so the tessellation is the shape itself and the two can
    only disagree on the surface, where no random point lands; a ray from the
    cavity crosses the inner and outer walls, one from the slot both sides of it.
    """
    cq, numpy = _cq(), _numpy()
    part = (cq.Workplane("XY").box(20, 14, 8).faces(">Z").shell(-1.0)
            .cut(cq.Workplane("XY").box(4, 30, 3)))
    soup, normals, _, _ = checklib._facets(part, 0.1, 2.0, "deviation(t)")
    points = numpy.random.default_rng(5).uniform([-11, -8, -5], [11, 8, 5],
                                                 size=(500, 3))

    turns = checklib._winding(points, soup, normals)

    solid = checklib.material_at(part)
    assert set(turns.tolist()) <= {0.0, 1.0}
    assert (turns > 0.5).tolist() == [solid(*point) for point in points]


# --------------------------------------------------------------------------
# The machinery that holds the cost down, and what it must not move
# --------------------------------------------------------------------------

def test_the_passes_cover_every_point_and_a_fat_one_stands_alone():
    """Plain arithmetic, so it runs without the kernel -- and it is the only
    place the multi-pass path is exercised at all.

    A build's scan is cut into passes by CANDIDATE ROWS rather than by points,
    because rows are what the memory is made of. Two edges decide whether that
    is safe: a point whose own row count exceeds the whole budget still has to
    be measured, alone, rather than skipped; and no point may fall between two
    passes. Both are invisible in every other test here, whose scans fit in one
    pass by three orders of magnitude.
    """
    numpy = _numpy()
    assert list(checklib._passes(numpy.array([], dtype=int), 10)) == []
    assert list(checklib._passes(numpy.array([50]), 10)) == [(0, 1)]
    assert list(checklib._passes(numpy.array([50, 1, 1]), 10)) == [(0, 1), (1, 3)]
    assert list(checklib._passes(numpy.array([4, 4, 4]), 10)) == [(0, 2), (2, 3)]


def test_the_row_budget_moves_the_memory_and_not_the_answer(monkeypatch):
    """The specification of the cut: it is a cut, not a measurement.

    Forced narrow enough that nearly every point is a pass of its own, the
    answer has to come out the same as it does in one pass -- otherwise the
    budget is quietly deciding what the scan reads.
    """
    model = _cq().Workplane("XY").sphere(10)
    scan = _sphere_scan(10.3, subdivisions=2)

    _, whole = checklib.deviation(scan, model, 0.1)
    monkeypatch.setattr(checklib, "_DEVIATION_ROWS", 31)
    _, chopped = checklib.deviation(scan, model, 0.1)

    assert vars(chopped) == vars(whole)


def test_the_facet_limit_moves_the_clock_and_not_the_answer(monkeypatch):
    """Why `_FACET_PER_DIAGONAL` may be retuned without reading the model again.

    The bisection exists to narrow the search ball, and the whole argument for
    tuning it on a stopwatch is that it cannot reach the reading: a facet split
    in two covers what it covered before, and the exclusion radius is read off
    whatever facets came out. Retune it here and the figures have to sit still.
    """
    model = _cq().Workplane("XY").sphere(10)
    scan = _sphere_scan(10.3, subdivisions=3)

    monkeypatch.setattr(checklib, "_FACET_PER_DIAGONAL", 50)
    _, coarse = checklib.deviation(scan, model, 0.1)
    monkeypatch.setattr(checklib, "_FACET_PER_DIAGONAL", 400)
    _, fine = checklib.deviation(scan, model, 0.1)

    for field, value in vars(coarse).items():
        assert list(_leaves(value)) == pytest.approx(
            list(_leaves(getattr(fine, field))), abs=1e-9)


def _leaves(value):
    """Every number and string in a report field, through its dicts and lists."""
    if isinstance(value, dict):
        for item in value.values():
            yield from _leaves(item)
    elif isinstance(value, list):
        for item in value:
            yield from _leaves(item)
    else:
        yield value


def test_the_shape_is_left_without_the_triangulation_this_call_made():
    """The half of `_tessellated` that protects everybody ELSE.

    OCCT computes a bounding box off whatever triangulation a shape carries, so
    a mesh left behind makes every later `BoundingBox()` read big -- never
    small, which is what makes it pass unnoticed. `geometry.drop_mesh` exists
    for this one reason and `tests/cadbuild/test_drop_mesh.py` for that one; the
    same claim is made here, so it is held here too.
    """
    model = _cq().Workplane("XY").sphere(5)
    before = model.val().BoundingBox().zlen

    checklib.deviation(_sphere_scan(5.2, subdivisions=2), model, 0.1)

    assert model.val().BoundingBox().zlen == pytest.approx(before, abs=1e-12)


def test_the_model_is_measured_at_the_angle_the_stls_are_written_at():
    """Two constants that have to stay equal, and nothing else says so.

    A reading taken at one angular tolerance and a printed part written at
    another disagree by the difference between the two tessellations, and
    neither number carries a note about which mesh it came from.
    """
    from src.cadbuild import artifacts

    assert checklib._TESSELLATION_ANGLE == artifacts.STL_ANGULAR_TOLERANCE
