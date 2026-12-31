"""`skills/hammerola/scripts/clip.py`: what a `.clip` file means, without the rendering.

Pinned here, on a hand-written view document (`DOC`: a board with a chip, a lid on a hinge inside
a group that comes apart):

  * a value holds before its first key and after its last, and goes by smoothstep between two;
  * joints compose down the tree as the viewer composes them, `move` adds an offset in the view's
    frame, and the two add up;
  * a camera key takes the picture `hammerola snapshot --angle` takes, looks at the centre of the
    part's box as it is at the key's time, and its `width` fills the frame; between two keys the
    camera goes along the great circle with a level horizon;
  * a label's box goes round the picture of what is shown of the part and stays inside the frame;
  * a wrong file is refused by the shot and the entry, with the near names.

The page's player of the file is held to the script by tests/test_clip_cases.py. The script imports
the standard library only at load; nothing here needs Blender.
"""

import importlib.util
import json
import math
import sys
from pathlib import Path

import pytest

from src.cadbuild.preview_png import _basis

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "skill_clip", ROOT / "skills" / "hammerola" / "scripts" / "clip.py")
clip = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive
_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
_SPEC.loader.exec_module(clip)
sys.dont_write_bytecode = _bytecode

STILL = [[0, 0, 0], [0, 0, 0, 1]]
SIZE = (1000, 2000)


def leaf(name, low, high, loc=STILL, **more):
    """A leaf whose mesh is one triangle spanning the box from `low` to `high`."""
    return {"name": name, "loc": loc, "color": "#808080", "alpha": 1.0, "material": None,
            "shape": {"vertices": [*low, *high, low[0], high[1], low[2]], "normals": [0, 0, 1] * 3,
                      "triangles": [0, 1, 2], "triangles_per_face": [1]}, **more}


PICTURE = {"image": {"data": "QUJD", "format": "png"}, "width": 4, "height": 2}
DOC = {"name": "Group", "loc": STILL, "parts": [
    {"name": "board", "loc": STILL, "parts": [
        leaf("pcb", (-10, -10, 0), (10, 10, 2)),
        leaf("U1", (-1, -1, 0), (1, 1, 1), loc=[[4, 0, 2], [0, 0, 0, 1]],
             texture=PICTURE)]},
    {"name": "case", "loc": STILL, "joint": "apart", "travel": [0, 0, 40], "parts": [
        leaf("lid", (0, 0, 0), (10, 0, 2), joint="hinge")]},
    # Not drawn by the page: alpha 0.
    {"name": "jig", "loc": STILL, "parts": [
        {**leaf("block", (-50, -50, -50), (50, 50, 50)), "alpha": 0.0}]}],
       "joints": [{"id": "apart", "type": "explode", "limits": [0, 100]},
                  {"id": "hinge", "type": "revolute", "origin": [10, 0, 0], "axis": [0, 1, 0],
                   "limits": [0, 110]}]}
SCENE = clip.read_scene(DOC)


def key(at=0, look=(0, 0, 0), angle=(30, -45), width=50):
    look = look if isinstance(look, str) else list(look)
    return {"at": at, "look": look, "angle": list(angle), "width": width}


def shot(**fields):
    """One normalised shot, read and checked as the script reads it."""
    read = clip.read_clip(json.dumps({"shots": [{"seconds": 2, "camera": [key()], **fields}]}))
    clip.check_against(read, SCENE)
    return read["shots"][0]


def refusal(**fields):
    with pytest.raises(SystemExit) as refused:
        shot(**fields)
    return str(refused.value)


def close(value):
    return pytest.approx(value, abs=1e-9)


def test_a_part_with_a_picture_on_it_brings_it_into_the_scene():
    assert {one["path"]: one["texture"] for one in SCENE["leaves"]
            if one["texture"]} == {"board/U1": PICTURE}


def test_an_empty_clip_takes_the_defaults():
    read = clip.read_clip(json.dumps({"shots": [{"seconds": 2, "camera": [key()],
                                                 "labels": [{"part": "board", "text": "PCB"}]}]}))
    assert (read["view"], read["size"], read["fps"]) == ("assembled", (1080, 1920), 30)
    assert read["music"] is None
    assert read["shots"][0]["blur"] == 0
    assert read["shots"][0]["labels"][0]["at"] == (0, 2)


@pytest.mark.parametrize("t, value", [(0, 10), (1, 10), (1.5, 10 + 20 * 0.15625), (2, 20),
                                      (3, 30), (9, 30)])
def test_a_value_holds_outside_its_keys_and_eases_between_them(t, value):
    assert clip.eased([(1, 10), (3, 30)], t) == close(value)


def test_joints_compose_down_the_tree_and_a_move_adds_to_them():
    one = shot(joints={"apart": [[0, 50]], "hinge": [[0, 0], [1, 90]]},
               move=[{"part": "case", "keys": [[0, [1, 0, 0]]]},
                     {"part": "case/lid", "keys": [[0, [0, 0, 0]], [1, [0, 5, 0]]]}])
    pcb, _, lid = clip.placements(SCENE, one, 1)
    assert pcb == ((0, 0, 0), (0, 0, 0, 1))
    # The lid's corner at the origin turns by 90 degrees about Y through (10, 0, 0) to
    # (10, 0, 10); the group carries it 20 up, and the moves take it 1 along X and 5 along Y.
    assert clip.placed(lid, ((0, 0, 0), (0, 0, 0, 1)))[0] == close((11, 5, 30))
    assert clip.placed(lid, ((10, 0, 0), (0, 0, 0, 1)))[0] == close((11, 5, 20))


@pytest.mark.parametrize("angle", [(35, -40), (0, 0), (-20, 130), (90, 0), (90, 70), (-90, 15)])
def test_a_key_takes_the_picture_of_a_snapshot(angle):
    view = clip.camera(SCENE, shot(camera=[key(angle=angle)]), 1, SIZE)
    right, up, toward = _basis(*angle)
    assert view["right"] == close(tuple(right))
    assert view["up"] == close(tuple(up))
    assert view["toward"] == close(tuple(toward))


def test_a_key_looks_at_the_part_where_it_is_at_the_time_of_the_key():
    one = shot(camera=[key(0, "board/U1"), key(2, "board/U1", width=100)],
               move=[{"part": "board/U1", "keys": [[0, [0, 0, 12]], [1, [0, 0, 0]]]}])
    targets = [clip.camera(SCENE, one, t, SIZE)["target"] for t in (0, 1, 2)]
    assert targets == [close((4, 0, 14.5)), close((4, 0, 8.5)), close((4, 0, 2.5))]
    assert clip.camera(SCENE, one, 1, SIZE)["width"] == close(75)
    assert clip.looked_at(SCENE, one, key(look="case")) == close((5, 0, 1))


def test_the_width_fills_the_frame_at_the_looked_at_point():
    view = clip.camera(SCENE, shot(camera=[key(look=(1, 2, 3), width=50)]), 0, SIZE)
    assert clip.projected(view, SIZE, (1, 2, 3)) == close((500, 1000))
    edge = [1 + view["right"][0] * 25, 2 + view["right"][1] * 25, 3 + view["right"][2] * 25]
    assert clip.projected(view, SIZE, edge) == close((1000, 1000))
    top = [c + u * 50 for c, u in zip((1, 2, 3), view["up"])]
    assert clip.projected(view, SIZE, top) == close((500, 0))
    assert clip.projected(view, SIZE, [c * 2 for c in view["eye"]]) is None


def test_the_camera_goes_along_the_great_circle_with_a_level_horizon():
    one = shot(camera=[key(0, angle=(35, -40)), key(2, angle=(20, 60))])
    start, middle, end = (clip.camera(SCENE, one, t, SIZE)["toward"] for t in (0, 1, 2))
    assert math.dist(start, middle) == close(math.dist(middle, end))
    across = clip._cross(start, end)
    assert clip._dot(middle, across) == close(0)
    for t in (0, 0.3, 1, 1.7, 2):
        assert clip.camera(SCENE, one, t, SIZE)["right"][2] == close(0)


@pytest.mark.parametrize("vertical", [90, -90])
def test_a_camera_leaving_a_vertical_key_turns_without_a_jump(vertical):
    one = shot(camera=[key(0, angle=(vertical, 0)), key(2, angle=(35, -40))])
    rights = [clip.camera(SCENE, one, step / 100, SIZE)["right"] for step in range(201)]
    assert max(math.dist(a, b) for a, b in zip(rights, rights[1:])) < 0.03


def test_a_label_goes_round_the_part_and_stays_in_the_frame():
    over = shot(camera=[key(look="board/U1", angle=(90, 0), width=20)],
                labels=[{"part": "board/U1", "text": "U1", "at": [0.5, 1]},
                        {"part": "board", "text": "PCB"}])
    assert [one["text"] for one in clip.labels(SCENE, over, 0.4, SIZE)] == ["PCB"]
    chip, board = clip.labels(SCENE, over, 0.5, SIZE)
    # The chip's top face is half a millimetre nearer than the looked-at point: 2 mm of it are a
    # little more than a tenth of the 1000 pixels, and the pad is 8 a side.
    distance = 20 * clip.focal(SIZE)
    half = 50 * distance / (distance - 0.5) + 8
    assert chip["box"] == close((500 - half, 1000 - half, 500 + half, 1000 + half))
    # The board runs out of the frame on the left alone, 14 mm from the chip.
    assert board["box"][0] == close(8)
    assert 800 < board["box"][2] < 992
    bare = shot(camera=[key(look="board", angle=(90, 0), width=20)], hide=["board/pcb"],
                labels=[{"part": "board", "text": "PCB"}])
    assert clip.labels(SCENE, bare, 0, SIZE)[0]["box"] == close(chip["box"])
    landing = shot(labels=[{"part": "board/U1", "text": "falls", "at": [0, 1]},
                           {"part": "board/U1", "text": "landed", "at": [1, 2]}])
    assert [one["text"] for one in clip.labels(SCENE, landing, 1, SIZE)] == ["landed"]
    away = shot(camera=[key(look=(500, 0, 0), angle=(90, 0), width=20)],
                labels=[{"part": "board", "text": "PCB"}])
    assert clip.labels(SCENE, away, 0, SIZE) == []


@pytest.mark.parametrize("fields, words", [
    ({"hidden": []}, ["shot 1", "'hidden'", "hide"]),
    ({"camera": []}, ["shot 1", '"camera"']),
    ({"camera": [key(1), key(1)]}, ["shot 1 camera", "key 2", "order"]),
    ({"camera": [key(angle=(35, 0)), key(1, angle=(-35, 180))]}, ["keys 1 and 2", "opposite"]),
    ({"camera": [key(angle=(35, 0)), key(1, angle=(35, 180))]}, ["keys 1 and 2", "over"]),
    ({"camera": [key(look="U1")]}, ["shot 1 camera key 1", "'U1'", "'board/U1'"]),
    ({"move": [{"part": "board/U2", "keys": [[0, [0, 0, 0]]]}]}, ["shot 1 move 1", "'board/U1'"]),
    ({"move": [{"part": "board", "keys": [[1, [0, 0, 0]], [0.5, [0, 0, 1]]]}]},
     ["shot 1 move 1", "key 2", "order"]),
    ({"hide": ["cases"]}, ["shot 1 hide entry 1", "'case'"]),
    ({"labels": [{"part": "board/U1", "text": "U1", "at": [1, 1]}]},
     ["shot 1 label 1", "[from, to]"]),
    ({"labels": [{"part": "board/U1", "text": "U1", "at": [7, 9]}]},
     ["shot 1 label 1", "7 s", "2 s long"]),
    ({"labels": [{"part": "jig", "text": "JIG"}]}, ["shot 1 label 1", "'jig'", "nothing to see"]),
    ({"camera": [key(look="jig/block")]}, ["shot 1 camera key 1", "'jig/block'", "nothing to see"]),
    ({"labels": [{"part": "board/U1", "text": "U1", "color": "green"}]},
     ["shot 1 label 1", "#rrggbb"]),
    ({"joints": {"hinges": [[0, 1]]}}, ["shot 1", "'hinges'", "'hinge'"]),
    ({"joints": {"hinge": [[0, 0], [1, 120]]}}, ["joint 'hinge' key 2", "120", "0..110"]),
    ({"blur": 2}, ["shot 1", '"blur"', "at most 1"]),
])
def test_a_wrong_clip_is_refused_by_its_shot_and_entry(fields, words):
    message = refusal(**fields)
    assert [word for word in words if word not in message] == []


def test_a_time_of_the_clip_is_found_in_its_shot():
    read = clip.read_clip(json.dumps({"shots": [{"seconds": 2, "camera": [key()]},
                                                {"seconds": 1, "camera": [key(width=9)]}]}))
    found, t = clip.shot_at(read, 2.25)
    assert (found["camera"][0]["width"], t) == (9, 0.25)
    assert [clip.shot_at(read, t)[1] for t in (0, 2, 3)] == [0, 0, 1]
    # 3.3 - 1.5 is a hair under 1.8.
    parts = clip.read_clip(json.dumps({"shots": [{"seconds": seconds, "camera": [key(width=seconds)]}
                                                 for seconds in (1.5, 1.8, 2)]}))
    found, t = clip.shot_at(parts, 3.3)
    assert (found["seconds"], t) == (2, 0)
    with pytest.raises(SystemExit, match="3 s long"):
        clip.shot_at(read, 3.1)
    with pytest.raises(SystemExit, match="before the start"):
        clip.shot_at(read, -1)


def test_a_build_is_addressed_by_a_pid_or_by_its_page():
    hub, pid = "https://hub.example", "0123456789ab"
    assert clip.build_address(pid, None, hub) == f"{hub}/project/{pid}/latest"
    assert clip.build_address(pid, "dev", hub) == f"{hub}/project/{pid}/dev"
    page = f"{hub}/project/{pid}/v/round/dev/?view=print"
    assert clip.build_address(page, None, hub) == f"{hub}/project/{pid}/v/round/dev"
    # A commit is under the project whichever variant it is of.
    assert clip.build_address(page, "abc1234", hub) == f"{hub}/project/{pid}/abc1234"
    # The token goes to this hub and to no other address.
    with pytest.raises(SystemExit, match="neither a pid"):
        clip.build_address(f"https://other.example/project/{pid}/", None, hub)
