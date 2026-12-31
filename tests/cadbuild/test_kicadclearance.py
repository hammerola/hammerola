"""`kicadboard.parts_clearance`: the least distance from a board's fitted parts to
a body.

The records are boxes under the keys `Board.records` gives its parts, small
enough that the right answer is known or is measured whole by the kernel.

Every test needs the CAD kernel and skips without it; the CI image carries it.
"""

import pytest

from src.cadbuild.kicadclearance import TIE, _patches, parts_clearance


def _cq():
    pytest.importorskip("trimesh")
    return pytest.importorskip(
        "cadquery", exc_type=ImportError,
        reason="the CAD kernel does not import in this interpreter, so there "
               "is no distance to measure")


def _box(size, at=(0, 0, 0), turn=None):
    """The record of a box of `size` centred on `at`, turned by the 3 x 3 `turn`."""
    import numpy as np
    import trimesh

    place = np.eye(4)
    place[:3, :3] = np.eye(3) if turn is None else turn
    place[:3, 3] = at
    return {"mesh": trimesh.creation.box(extents=size, transform=place),
            "kind": "mock", "color": "#333333"}


def _case(cq, inner, wall=2.0):
    """A closed box in one piece round a void of `inner`, every edge rounded."""
    outer = cq.Workplane().box(*(side + 2 * wall for side in inner)).edges().fillet(3)
    return outer.cut(cq.Workplane().box(*inner).edges().fillet(1))


def test_the_gap_to_flat_panels_is_that_to_the_nearest_of_every_body():
    cq = _cq()
    gap = parts_clearance({"amp_parts_U1_333333": _box((10, 10, 2)),
                           "amp_parts_J1_cccccc": _box((4, 4, 6), at=(20, 0, 2))})
    far = cq.Workplane().box(60, 60, 2).translate((0, 0, -9))
    near = cq.Workplane().box(60, 60, 2).translate((0, 0, 7.25))
    assert gap(far) == pytest.approx(7.0)
    assert gap(near) == pytest.approx(1.25)
    # The first body on the stack is the farther one.
    assert gap(far.add(near)) == pytest.approx(1.25)
    assert gap(near.val()) == pytest.approx(1.25)


def test_a_case_round_the_board_is_measured_to_its_walls():
    cq = _cq()
    gap = parts_clearance({"amp_parts_U1_333333": _box((40, 30, 4)),
                           "amp_parts_C1_cccccc": _box((3, 3, 8), at=(10, 5, 2))})
    # The capacitor's top is at 6, the lid's inside at 9.5; the walls are 5 off.
    assert gap(_case(cq, (50, 40, 19))) == pytest.approx(3.5)


def test_a_part_inside_the_material_is_at_0_in_a_solid_and_in_a_compound():
    cq = _cq()
    gap = parts_clearance({"amp_parts_U1_333333": _box((2, 2, 2))})
    block = cq.Workplane().box(20, 20, 20).val()
    assert gap(block) == 0
    assert gap(cq.Compound.makeCompound([block])) == 0


def test_a_part_through_a_wall_is_at_0():
    """Its corners are all outside the material, on both sides of the wall."""
    cq = _cq()
    gap = parts_clearance({"amp_parts_J1_cccccc": _box((12, 4, 4), at=(25, 0, 0))})
    assert gap(_case(cq, (50, 40, 19))) == pytest.approx(0, abs=TIE)


def test_only_the_parts_records_count():
    cq = _cq()
    lid = cq.Workplane().box(60, 60, 2).translate((0, 0, 11))
    near = _box((50, 50, 1), at=(0, 0, 9))
    records = {"amp_pcb": {"shape": cq.Workplane().box(50, 50, 1.6).translate((0, 0, 9)).val(),
                           "kind": "hardware", "color": "#143324"},
               "amp_mask": near, "amp_copper": near, "amp_silk": near, "amp_solder": near,
               "amp_parts_U1_333333": _box((10, 10, 2))}
    assert parts_clearance(records)(lid) == pytest.approx(9.0)


def test_records_with_no_fitted_part_are_refused():
    _cq()
    with pytest.raises(ValueError, match="no fitted part with a 3D model"):
        parts_clearance({"amp_mask": _box((50, 50, 1))})


def test_the_patches_of_a_turned_fillet_hold_it():
    """The boxes a face is bounded by hold every point of it, for the fillets
    of a rounded cylinder turned off the axes: tori, whose own boxes the
    kernel makes too small there."""
    cq = _cq()
    import numpy as np

    body = (cq.Workplane().circle(12).extrude(9).edges().fillet(4)
            .rotate((0, 0, 0), (1, 2, 0.5), 33))
    tori = [face for face in body.val().Faces() if face.geomType() == "TORUS"]
    assert len(tori) == 2
    for face in tori:
        low, high = _patches(face, face.BoundingBox().DiagonalLength)
        points = np.array([point.toTuple() for point in face.tessellate(1e-3)[0]])
        held = ((points[:, None] >= low - 1e-6) & (points[:, None] <= high + 1e-6)).all(axis=2)
        assert held.any(axis=1).all()


@pytest.mark.parametrize("seed", range(4))
def test_scattered_parts_are_as_far_as_the_kernel_finds_all_their_triangles(seed):
    """Boxes turned at random in a round case with a post in it, so the nearest
    is as often at a curved face as at a flat one."""
    cq = _cq()
    import numpy as np

    rng = np.random.default_rng(seed)
    records = {}
    for number in range(30):
        turn, _ = np.linalg.qr(rng.normal(size=(3, 3)))
        angle, radius = rng.uniform(0, 2 * np.pi), rng.uniform(9, 21)
        records[f"amp_parts_U{number}_333333"] = _box(
            rng.uniform(0.5, 4, 3), turn=turn,
            at=(radius * np.cos(angle), radius * np.sin(angle), rng.uniform(-5, 5)))
    case = (cq.Workplane().circle(27).extrude(20).edges().fillet(1.5)
            .cut(cq.Workplane().circle(25).extrude(16).translate((0, 0, 2)))
            .union(cq.Workplane().circle(5).extrude(20)).translate((0, 0, -10)))
    triangles = np.vstack([record["mesh"].triangles for record in records.values()])
    every = cq.Compound.makeCompound([
        cq.Face.makeFromWires(cq.Wire.makePolygon([cq.Vector(*corner) for corner in triangle],
                                                  close=True))
        for triangle in triangles.tolist()])
    whole = every.distance(case.val())
    assert whole > 0
    assert parts_clearance(records)(case) == pytest.approx(whole, abs=2 * TIE)
