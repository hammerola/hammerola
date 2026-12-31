#!/usr/bin/env python3
"""Generate the cases that hold the two readers of a `.clip` file to each other.

    make clip-cases                     # rewrite ui/tests/fixtures/clip-cases.json

A clip is played on the build page by ui/src/clip.js and rendered by
skills/hammerola/scripts/clip.py. The file this writes says, for a small view
document and a few clips over it, where the parts, the camera and the labels are
at a list of moments, the box round each shot, how large and in what ink a label
is drawn, and which words refuse a wrong file. The numbers are clip.py's;
tests/test_clip_cases.py holds clip.py to them and ui/tests/clip.test.js holds
clip.js. So a change to either alone fails, and a change of the meaning is made
in clip.py, regenerated, and followed in clip.js.

What a clip means is pinned in tests/test_skill_clip.py, by cases whose answer
can be told by hand; here the model and the clips are made to use every feature
at once. Needs no CAD kernel and no Blender: clip.py loads with the standard
library alone.
"""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_name("clip-cases.json")

_SPEC = importlib.util.spec_from_file_location(
    "clip_cases_script", ROOT / "skills" / "hammerola" / "scripts" / "clip.py")
clip = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive
_bytecode, sys.dont_write_bytecode = sys.dont_write_bytecode, True
_SPEC.loader.exec_module(clip)
sys.dont_write_bytecode = _bytecode


def turn(axis, degrees):
    return list(clip.about(axis, degrees))


X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)
FLAT = [0, 0, 0, 1]


def leaf(name, low, high, at=(0, 0, 0), facing=FLAT, alpha=1, **more):
    """A leaf whose mesh is one triangle spanning the box from `low` to `high`."""
    return {"name": name, "loc": [list(at), facing], "color": "#808080", "alpha": alpha,
            "shape": {"vertices": [*low, *high, low[0], high[1], low[2]], "triangles": [0, 1, 2]},
            **more}


def group(name, parts, at=(0, 0, 0), facing=FLAT, **more):
    return {"name": name, "loc": [list(at), facing], "parts": parts, **more}


# A frame; an arm that slides on it and carries a door on a hinge, both turned out of the axes of
# the view; a cover that comes apart with its screw. `glass` is at alpha 0: no part of a picture.
VIEW = group("Group", [
    group("frame", [leaf("base", (-40, -30, 0), (40, 30, 6)),
                    leaf("post", (-3, -3, 0), (3, 3, 50), at=(-30, 0, 6)),
                    leaf("glass", (-90, -90, -90), (90, 90, 90), alpha=0)]),
    group("arm", [
        leaf("beam", (0, -4, -3), (45, 4, 3)),
        group("door", [leaf("panel", (0, 0, 0), (20, 2, 30)),
                       leaf("latch", (0, 0, 0), (3, 4, 2), at=(16, 2, 14), facing=turn(Y, 20))],
              at=(45, 0, 0), facing=turn(X, 15), joint="swing")],
          at=(-30, 0, 40), facing=turn(Z, 30), joint="lift"),
    group("cover", [leaf("lid", (-15, -15, 0), (15, 15, 3)),
                    leaf("screw", (-2, -2, 0), (2, 2, 9), at=(10, 10, -4), joint="apart",
                         travel=[0, 0, 30])],
          at=(15, 0, 6), joint="apart", travel=[0, -10, 25])],
             joints=[{"id": "lift", "type": "slider", "axis": [0, 0, 1], "limits": [-20, 20]},
                     {"id": "swing", "type": "revolute", "origin": [45, 0, 0], "axis": [0, 0, 1],
                      "limits": [0, 120]},
                     {"id": "apart", "type": "explode", "limits": [0, 100]}])

# `(clip, moments)`, the moments in seconds of the whole clip: cuts, ends, keys and between them.
CLIPS = [
    # The default, portrait size. A part looked at while it flies in, two labels that meet at the
    # landing, one cut by the frame's edges and one of a part out of the frame; then the joints
    # with a move on a group they carry and on a part in it.
    ({"shots": [
        {"seconds": 1.5,
         "camera": [{"at": 0, "look": "cover/screw", "angle": [20, -70], "width": 60},
                    {"at": 1.2, "look": "cover/screw", "angle": [55, 35], "width": 25}],
         "move": [{"part": "cover/screw", "keys": [[0.1, [5, 0, 40]], [0.9, [0, 0, 0]]]}],
         "labels": [{"part": "cover/screw", "text": "M3", "at": [0, 0.9], "color": "#FFFFFF"},
                    {"part": "cover/screw", "text": "M3 IN", "at": [0.9, 1.5]},
                    {"part": "frame/base", "text": "BASE"},
                    {"part": "frame/post", "text": "POST"}]},
        {"seconds": 2, "blur": 0.3,
         "camera": [{"at": 0.5, "look": [0, 0, 30], "angle": [-10, 200], "width": 150},
                    {"at": 1.5, "look": "arm/door", "angle": [15, 250], "width": 90}],
         "joints": {"lift": [[0, -12], [1.8, 16]], "swing": [[0.4, 0], [1, 95], [1.6, 30]]},
         "move": [{"part": "arm/door", "keys": [[0, [0, 20, 5]], [2, [0, 0, 0]]]},
                  {"part": "arm/door/latch", "keys": [[0.2, [0, 0, 0]], [1.4, [-6, 3, 1]]]}],
         "labels": [{"part": "arm/door/latch", "text": "LATCH", "at": [0.5, 9]}]}]},
     [0, 0.35, 0.9, 1.499, 1.5, 2.1, 2.77, 3.2, 3.5]),
    # Landscape, half a frame at the end of the shot. The cover comes apart, a part of the labelled
    # group and the lowest part of the view are hidden, and the camera leaves the view from straight
    # above.
    ({"view": "assembled", "size": [1280, 720], "fps": 25, "background": "#101418", "shots": [
        {"seconds": 2.5,
         "camera": [{"at": 0, "look": "cover", "angle": [90, 0], "width": 120},
                    {"at": 1, "look": "cover", "angle": [30, 115], "width": 100},
                    {"at": 2, "look": [10, 5, 20], "angle": [-85, 115], "width": 70}],
         "joints": {"apart": [[0.2, 0], [1.7, 100]]},
         "hide": ["cover/screw", "frame/post", "frame/base"],
         "labels": [{"part": "cover", "text": "COVER", "at": [0.2, 2.5]},
                    {"part": "frame/post", "text": "HIDDEN", "at": [0, 1]}]}]},
     [0, 0.44, 1, 1.68, 2.4, 2.5]),
]


# Tags of a light and a dark colour, of either side of the grey the ink turns at, and of a channel
# each, which weigh differently.
TAGS = ["#ffffff", "#101418", "#767676", "#757575", "#ff0000", "#00ff00", "#0000ff"]


def shot(**fields):
    return {"shots": [{"seconds": 2, "camera": [{"at": 0, "look": [0, 0, 0], "angle": [30, 40],
                                                 "width": 50}], **fields}]}


def camera(*keys):
    first = {"at": 0, "look": [0, 0, 0], "angle": [30, 40], "width": 50}
    return shot(camera=[{**first, **key} for key in keys])


REFUSED = [
    [], "text", {}, {"shots": []}, {"shots": [7]}, {"shots": {}, "loop": True, "speed": 2},
    {**shot(), "size": [1080]}, {**shot(), "size": [1081, 1920]}, {**shot(), "fps": 0},
    {**shot(), "fps": 29.97}, {**shot(), "view": " "}, {**shot(), "background": "white"},
    {**shot(), "music": 7},
    shot(seconds=0), shot(seconds="2"), shot(blur=1.5), shot(joints=[]), shot(move={}),
    shot(camera={}), shot(camera=None), camera({"at": -1}), camera({"look": None}),
    camera({"look": [1, 2, True]}), camera({"angle": [95, 0]}), camera({"width": 0}),
    camera({"zoom": 3}), camera({}, {"at": 0.00001}, {"at": 0}),
    camera({"angle": [10, 0]}, {"at": 1, "angle": [-10, 180]}),
    camera({"angle": [60, 10.5]}, {"at": 1, "angle": [60, 190.5]}),
    camera({"look": "door"}), camera({"look": "arm/dor"}), camera({"look": "frame/glass"}),
    camera({"look": "It's \\ here"}),
    shot(move=[{"part": "cover"}]), shot(move=[{"part": "", "keys": [[0, [0, 0, 0]]]}]),
    shot(move=[{"part": "cover", "keys": [[0, [0, 0]]]}]),
    shot(move=[{"part": "cover", "keys": [[0]]}]),
    shot(move=[{"part": "zzz", "keys": [[0, [0, 0, 0]]]}]),
    shot(joints={"lift": []}), shot(joints={"lift": [["0", 1]]}), shot(joints={"lift": [[0, None]]}),
    shot(joints={"lift": [[0, 0], [1, 1234567]]}), shot(joints={"lif": [[0, 0]]}),
    shot(joints={"qq": [[0, 0]]}), shot(hide=[3]), shot(hide=["cover/scrw"]),
    shot(hide=["frame", "arm", "cover"]),
    shot(labels=[{"part": "cover"}]), shot(labels=[{"part": "cover", "text": "A", "color": "#fff"}]),
    shot(labels=[{"part": "cover", "text": "A", "at": [1, 0.5]}]),
    shot(labels=[{"part": "cover", "text": "A", "at": [2, 3]}]),
    shot(labels=[{"part": "frame/glass", "text": "A"}]),
]


def moment(read, scene, at):
    """What is on screen `at` seconds into the clip."""
    size = read["size"]
    one, t = clip.shot_at(read, at)
    view = clip.camera(scene, one, t, size)
    return {"at": at, "shot": read["shots"].index(one), "t": t,
            "placements": {leaf["path"]: place for leaf, place
                           in zip(scene["leaves"], clip.placements(scene, one, t))},
            "camera": {key: view[key] for key in ("target", "right", "up", "toward", "distance")},
            "labels": clip.labels(scene, one, t, size)}


def refusal(scene, doc):
    try:
        clip.check_against(clip.read_clip(json.dumps(doc)), scene)
    except SystemExit as refused:
        # The script signs its messages; the page has no name to sign with.
        return str(refused).removeprefix("clip: ")
    raise AssertionError(f"{doc} is not refused")


def cases():
    scene = clip.read_scene(VIEW)
    played = []
    for doc, moments in CLIPS:
        read = clip.read_clip(json.dumps(doc))
        clip.check_against(read, scene)
        played.append({"clip": doc, "frames": [clip.frame_count(one, read["fps"])
                                               for one in read["shots"]],
                       "extents": [clip.extent(scene, one, read["fps"]) for one in read["shots"]],
                       "moments": [moment(read, scene, at) for at in moments]})
    return {"drawing": {name: getattr(clip, name)
                        for name in ("FIELD_OF_VIEW", "LABEL_LINE", "LABEL_FONT")},
            "ink": {tag: clip.ink_over(tag) for tag in TAGS}, "view": VIEW, "clips": played,
            "refused": [{"clip": doc, "message": refusal(scene, doc)} for doc in REFUSED]}


if __name__ == "__main__":
    # A line per moment and per refusal, so a change reads as the lines it moved.
    made = cases()
    lines = ["{", *(f'"{key}": {json.dumps(made[key])},' for key in ("drawing", "ink", "view")),
             '"clips": [']
    for number, one in enumerate(made["clips"]):
        lines += [f'{{"clip": {json.dumps(one["clip"])},', f'"frames": {json.dumps(one["frames"])},',
                  f'"extents": {json.dumps(one["extents"])},',
                  '"moments": [', ",\n".join(map(json.dumps, one["moments"])),
                  "]}" + ("," if number < len(made["clips"]) - 1 else "")]
    lines += ["],", '"refused": [', ",\n".join(map(json.dumps, made["refused"])), "]", "}"]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {OUT.stat().st_size} bytes")
