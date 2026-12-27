"""`Outline.clear_of` spares the interference gate a boolean, so it may say
"clear" only where the boolean would find nothing."""

import random

import pytest

from src.cadbuild.outline import Outline


def _cq():
    return pytest.importorskip(
        "cadquery", exc_type=ImportError,
        reason="needs the CAD kernel, which CI has and a bare checkout may not")


def _clear(first, second):
    first, second = first.val(), second.val()
    answer = Outline(first).clear_of(Outline(second))
    assert Outline(second).clear_of(Outline(first)) == answer
    return answer


def _box(x, y, z, at=(0, 0, 0)):
    return _cq().Workplane("XY").box(x, y, z).translate(at)


def _hollow():
    """A closed box with an empty room in it: two shells."""
    return _box(20, 20, 20).cut(_box(16, 16, 16))


def test_a_part_standing_free_inside_anothers_box_is_clear():
    tray = _box(20, 20, 20).cut(_box(16, 16, 20, (0, 0, 2)))
    assert _clear(tray, _box(4, 4, 4))
    assert _clear(_hollow(), _box(4, 4, 4))


def test_a_part_buried_in_another_is_left_to_the_boolean():
    """No two of their faces meet, and they share the whole of the part."""
    assert not _clear(_box(20, 20, 20), _box(4, 4, 4))
    assert not _clear(_hollow(), _box(1, 1, 1, (9, 0, 0)))


def test_a_wall_buried_in_another_wall_is_left_to_the_boolean():
    """The outer box's room is inside the wall of the other: the shell that is
    held is the inner one, so one point a body would miss it."""
    thick = _box(30, 30, 30).cut(_box(10, 10, 10))
    room_in_the_wall = _box(40, 40, 40).cut(_box(20, 20, 20))
    assert not _clear(thick, room_in_the_wall)


def test_parts_that_cross_or_touch_are_left_to_the_boolean():
    assert not _clear(_box(20, 2, 2), _box(2, 20, 2))
    assert not _clear(_box(10, 10, 10), _box(10, 10, 10, (10, 0, 0)))


def test_a_block_in_the_bulge_of_half_a_turned_knob_is_left_to_the_boolean():
    """The kernel samples a revolved face to box it, and on this one stops
    0.16 mm short of the bulge the block stands in."""
    cq = _cq()
    profile = [(23.0, 0), (22.1, 10.1), (21.8, 20.2), (26.7, 30.3), (27.1, 40.4),
               (22.4, 50.5), (23.1, 60.6), (27.6, 70.7)]
    knob = (cq.Workplane("XZ").moveTo(0, 0).lineTo(*profile[0])
            .spline(profile[1:], includeCurrent=True).lineTo(0, 70.7).close()
            .revolve(180, (0, 0, 0), (0, 1, 0)))
    block = _box(6, 6, 6, (0, 27.65 + 3, 36))
    assert knob.intersect(block).solids().vals()
    assert not _clear(knob, block)


def test_a_body_with_no_solid_is_left_to_the_boolean():
    cq = _cq()
    face = cq.Workplane(obj=cq.Face.makePlane(4, 4))
    assert not _clear(_box(20, 20, 2, (0, 0, 9)), face)


def test_clear_bodies_share_nothing_wherever_they_stand():
    cq = _cq()
    place = random.Random(1)
    frame = (cq.Workplane("XY").box(30, 30, 12).edges("|Z").fillet(4)
             .faces(">Z").shell(-2).union(cq.Workplane("XY").circle(4).extrude(6)))
    clear = 0
    for _ in range(60):
        screw = (cq.Workplane("XY").circle(1.5).extrude(6).faces(">Z")
                 .workplane().circle(3).extrude(2)
                 .rotate((0, 0, 0), (1, 1, 0), place.uniform(0, 180))
                 .translate([place.uniform(-15, 15) for _ in range(3)]))
        if _clear(frame, screw):
            clear += 1
            assert not frame.intersect(screw).solids().vals()
    assert clear
