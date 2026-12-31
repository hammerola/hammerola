#!/usr/bin/env python3
"""A finished video of a published model, rendered in Blender from a `.clip` file.

usage: python3 clip.py PROJECT CLIP OUT.mp4 [--revision REV] [--scale S] [--samples N]
       python3 clip.py PROJECT CLIP OUT.png --frame T [...]

PROJECT is the address of the project's page or its pid. The geometry is the view document the
hub serves for that revision; HUB_URL and EDIT_TOKEN come from the environment or from
~/.config/hammerola/env. The clip file is described in references/clip.md.

The file runs twice. Under python3 it fetches the document, checks the clip against it and
starts Blender on itself; inside Blender it builds the scene and renders it. Everything between
"The clip file" and "Rendering" is the meaning of the format (where each part, the camera and
each label is at a moment of a shot): plain numbers, standard library only, no bpy. The build
page plays the same file with the same functions in ui/src/clip.js, held to these by
ui/tests/fixtures/clip-cases.json.

Units of that part: millimetres, seconds from the start of the shot, degrees. A placement is
`(position, quaternion)` with the quaternion as (x, y, z, w), as `loc` is in the document.
"""

import argparse
import base64
import difflib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

CLIP_KEYS = frozenset({"view", "size", "fps", "background", "music", "shots"})
SHOT_KEYS = frozenset({"seconds", "camera", "blur", "joints", "move", "hide", "labels"})
CAMERA_KEYS = frozenset({"at", "look", "angle", "width"})
MOVE_KEYS = frozenset({"part", "keys"})
LABEL_KEYS = frozenset({"part", "text", "at", "color"})

DEFAULT_VIEW = "assembled"
DEFAULT_SIZE = [1080, 1920]
DEFAULT_FPS = 30
DEFAULT_BACKGROUND = "#dfe8ea"
DEFAULT_LABEL_COLOR = "#4cff4c"

# What the longer side of the frame sees, in degrees: a 50 mm lens on a full-frame camera.
FIELD_OF_VIEW = 39.6
# The diameter of the lens opening at `blur` 1, in widths of the frame at the looked-at point.
APERTURE = 0.35
# Past this elevation the camera looks straight down or up, where +Y is up in the picture: the
# rule of `hammerola snapshot --angle` (src/cadbuild/preview_png.py, `_basis`).
VERTICAL = math.degrees(math.asin(0.999))
# The space between a part and the rectangle of its label, and between that and the frame's
# edge, in widths of the frame.
LABEL_PAD = 0.008


def refuse(message):
    raise SystemExit(f"clip: {message}")


# --------------------------------------------------------------------------
# The clip file
# --------------------------------------------------------------------------

def _known_keys(obj, known, where):
    if not isinstance(obj, dict):
        refuse(f"{where} is {type(obj).__name__}, not a JSON object")
    unknown = sorted(set(obj) - known)
    if unknown:
        refuse(f"{where} has unknown key(s) {', '.join(map(repr, unknown))}; "
               f"known: {', '.join(sorted(known))}")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _number(value, what, where, low=None, high=None):
    if (not _is_number(value) or (low is not None and value < low)
            or (high is not None and value > high)):
        bounds = ("" if low is None else f" of at least {low:g}") + \
                 ("" if high is None else f" and at most {high:g}")
        refuse(f"{where}: {what} must be a number{bounds}, got {value!r}")
    return float(value)


def _numbers(value, count, what, where):
    if not isinstance(value, list) or len(value) != count or not all(map(_is_number, value)):
        refuse(f"{where}: {what} must be a list of {count} numbers, got {value!r}")
    return tuple(float(v) for v in value)


def _positive(value, what, where):
    if _number(value, what, where) <= 0:
        refuse(f"{where}: {what} must be more than 0, got {value!r}")
    return float(value)


def _text(value, what, where):
    if not isinstance(value, str) or not value.strip():
        refuse(f"{where}: {what} must be a non-empty string, got {value!r}")
    return value.strip()


def _color(value, what, where):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        refuse(f'{where}: {what} must be a colour "#rrggbb", got {value!r}')
    return value.lower()


def _list(value, what, where):
    if not isinstance(value, list) or not value:
        refuse(f"{where}: {what} must be a non-empty list, got {value!r}")
    return value


def _entries(shot, name, where):
    value = shot.get(name, [])
    if not isinstance(value, list):
        refuse(f'{where}: "{name}" must be a list, got {value!r}')
    return enumerate(value, 1)


def _in_order(times, where):
    for number, (before, after) in enumerate(zip(times, times[1:]), 2):
        if after <= before:
            refuse(f"{where}: key {number} is at {after:g} s and the one before it at "
                   f"{before:g} s; keys go in order of time")


def _keys(value, read, what, where):
    """`[[time, value], ...]` as `[(time, read(value, spot)), ...]`, in order of time."""
    keys = []
    for number, key in enumerate(_list(value, what, where), 1):
        spot = f"{where} key {number}"
        if not isinstance(key, list) or len(key) != 2:
            refuse(f"{spot} must be [seconds, value], got {key!r}")
        keys.append((_number(key[0], "its time", spot, low=0), read(key[1], spot)))
    _in_order([time for time, _ in keys], where)
    return keys


def _camera_key(key, where):
    _known_keys(key, CAMERA_KEYS, where)
    look = key.get("look")
    if not isinstance(look, str):
        look = _numbers(look, 3, '"look", unless it names a part,', where)
    elevation, azimuth = _numbers(key.get("angle"), 2, '"angle" [ELEV, AZIM]', where)
    if abs(elevation) > 90:
        refuse(f"{where}: the elevation runs from -90 to 90, got {elevation:g}")
    return {"at": _number(key.get("at"), '"at"', where, low=0), "look": look,
            "angle": (elevation, azimuth), "width": _positive(key.get("width"), '"width"', where)}


def _shot(shot, where):
    _known_keys(shot, SHOT_KEYS, where)
    camera = [_camera_key(key, f"{where} camera key {number}") for number, key
              in enumerate(_list(shot.get("camera"), '"camera"', where), 1)]
    _in_order([key["at"] for key in camera], f"{where} camera")
    for number, (one, other) in enumerate(zip(camera, camera[1:]), 1):
        _check_turn(one["angle"], other["angle"], f"{where} camera keys {number} and {number + 1}")

    joints = shot.get("joints", {})
    if not isinstance(joints, dict):
        refuse(f'{where}: "joints" must be an object of joint ids, got {joints!r}')
    joints = {joint: _keys(keys, lambda value, spot: _number(value, "its value", spot),
                           "its keys", f"{where} joint {joint!r}")
              for joint, keys in joints.items()}

    moves = []
    for number, move in _entries(shot, "move", where):
        spot = f"{where} move {number}"
        _known_keys(move, MOVE_KEYS, spot)
        moves.append({"part": _text(move.get("part"), '"part"', spot),
                      "keys": _keys(move.get("keys"),
                                    lambda value, at: _numbers(value, 3, "[dx, dy, dz]", at),
                                    '"keys"', spot)})

    seconds = _positive(shot.get("seconds"), '"seconds"', where)
    labels = []
    for number, label in _entries(shot, "labels", where):
        spot = f"{where} label {number}"
        _known_keys(label, LABEL_KEYS, spot)
        window = _numbers(label.get("at", [0, seconds]), 2, '"at" [from, to]', spot)
        if window[1] <= window[0]:
            refuse(f'{spot}: "at" [from, to] must end after it starts, got {list(window)}')
        if window[0] >= seconds:
            refuse(f'{spot}: "at" [from, to] starts at {window[0]:g} s of a shot {seconds:g} s '
                   "long; the time runs from the start of the shot")
        labels.append({"part": _text(label.get("part"), '"part"', spot),
                       "text": _text(label.get("text"), '"text"', spot), "at": window,
                       "color": _color(label.get("color", DEFAULT_LABEL_COLOR), '"color"', spot)})

    return {"seconds": seconds, "camera": camera, "joints": joints, "move": moves,
            "blur": _number(shot.get("blur", 0), '"blur"', where, low=0, high=1),
            "hide": [_text(part, f"hide entry {number}", where)
                     for number, part in _entries(shot, "hide", where)],
            "labels": labels}


def read_clip(text):
    """The clip file, checked and normalised: every key, type and order, nothing of the model."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        refuse(f"the file is not valid JSON: {exc}")
    where = "the clip"
    _known_keys(doc, CLIP_KEYS, where)
    size = _numbers(doc.get("size", DEFAULT_SIZE), 2, '"size" [width, height]', where)
    if any(side < 2 or side % 2 for side in size):
        refuse(f'{where}: "size" must be two even numbers of pixels, as H.264 takes them, '
               f"got {doc['size']!r}")
    fps = _number(doc.get("fps", DEFAULT_FPS), '"fps"', where, low=1)
    if fps % 1:
        refuse(f'{where}: "fps" must be a whole number, got {fps:g}')
    return {"view": _text(doc.get("view", DEFAULT_VIEW), '"view"', where),
            "size": (int(size[0]), int(size[1])), "fps": int(fps),
            "background": _color(doc.get("background", DEFAULT_BACKGROUND), '"background"', where),
            "music": _text(doc["music"], '"music"', where) if "music" in doc else None,
            "shots": [_shot(shot, f"shot {number}") for number, shot
                      in enumerate(_list(doc.get("shots"), '"shots"', where), 1)]}


# --------------------------------------------------------------------------
# Vectors and placements
# --------------------------------------------------------------------------

def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scaled(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    return _scaled(a, 1 / math.sqrt(_dot(a, a)))


def about(axis, degrees):
    """A turn of `degrees` about the unit vector `axis`, as a quaternion."""
    half = math.radians(degrees) / 2
    return (*_scaled(axis, math.sin(half)), math.cos(half))


def turned(q, v):
    """`v` turned by the unit quaternion `q`."""
    t = _scaled(_cross(q[:3], v), 2)
    return _add(_add(v, _scaled(t, q[3])), _cross(q[:3], t))


def _after(q, p):
    """The turn `p` followed by the turn `q`."""
    x, y, z = _add(_add(_scaled(p[:3], q[3]), _scaled(q[:3], p[3])), _cross(q[:3], p[:3]))
    return (x, y, z, q[3] * p[3] - _dot(q[:3], p[:3]))


def placed(outer, inner):
    """The placement `inner`, given in the frame of `outer`, in the frame `outer` is given in."""
    return _add(outer[0], turned(outer[1], inner[0])), _after(outer[1], inner[1])


def eased(keys, t):
    """`[(time, value), ...]` at `t`: held outside the keys, smoothstep between two."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (start, a), (end, b) in zip(keys, keys[1:]):
        if t < end:
            s = _smoothstep((t - start) / (end - start))
            if isinstance(a, tuple):
                return tuple(p + (q - p) * s for p, q in zip(a, b))
            return a + (b - a) * s
    return keys[-1][1]


def _smoothstep(x):
    return x * x * (3 - 2 * x)


# --------------------------------------------------------------------------
# The view document
# --------------------------------------------------------------------------

def read_scene(doc):
    """The view document as `{"nodes", "paths", "leaves", "joints"}`.

    `nodes` is the tree with every parent before its children, each node with the index of its
    parent; `paths` maps a tree path, the names below the root joined by "/", to its node; a leaf
    carries the box of its mesh in its own frame. A part at alpha 0 is no leaf: the page does not
    draw it, so it neither holds the floor down nor widens a box.
    """
    nodes, paths, leaves = [], {}, []

    def walk(entry, parent, path):
        index = len(nodes)
        position, quaternion = entry["loc"]
        nodes.append({"parent": parent, "loc": (tuple(position), tuple(quaternion)),
                      "joint": entry.get("joint"), "travel": entry.get("travel")})
        if path:
            paths[path] = index
        for child in entry.get("parts", ()):
            walk(child, index, f"{path}/{child['name']}" if path else child["name"])
        shape = entry.get("shape")
        if shape and shape["triangles"] and entry["alpha"] > 0:
            axes = [shape["vertices"][axis::3] for axis in range(3)]
            leaves.append({"node": index, "path": path, "shape": shape, "color": entry["color"],
                           "alpha": entry["alpha"], "material": entry.get("material"),
                           "texture": entry.get("texture"),
                           "box": (tuple(map(min, axes)), tuple(map(max, axes)))})

    walk(doc, None, "")
    return {"nodes": nodes, "paths": paths, "leaves": leaves,
            "joints": {joint["id"]: joint for joint in doc.get("joints", ())}}


def _near(name, known):
    """The names of `known` a wrong `name` may have meant: the same last step of the path first,
    then the ones spelled alike, and where nothing is close the top of the tree."""
    last = name.rsplit("/", 1)[-1]
    found = [other for other in known if other.rsplit("/", 1)[-1] == last][:5]
    found += [other for other in difflib.get_close_matches(name, known, n=5) if other not in found]
    if not found:
        found = [other for other in known if "/" not in other][:12]
    return ", ".join(map(repr, found)) or "it has none"


def check_against(clip, scene):
    """Refuse a part or a joint the view lacks, a look or a label at a part with nothing to
    see, a shot that hides everything, and a joint value outside its limits."""
    def part(name, where):
        if name not in scene["paths"]:
            refuse(f"{where}: {name!r} is no part or group of the view {clip['view']!r}; "
                   f"near it: {_near(name, scene['paths'])}")

    def visible(name, where):
        part(name, where)
        if not leaves_of(scene, name):
            refuse(f"{where}: {name!r} has nothing to see in the view {clip['view']!r}")

    for number, shot in enumerate(clip["shots"], 1):
        where = f"shot {number}"
        for index, key in enumerate(shot["camera"], 1):
            if isinstance(key["look"], str):
                visible(key["look"], f'{where} camera key {index} "look"')
        for index, move in enumerate(shot["move"], 1):
            part(move["part"], f"{where} move {index}")
        for index, name in enumerate(shot["hide"], 1):
            part(name, f"{where} hide entry {index}")
        if not shown_of(scene, shot):
            refuse(f"{where} hides every part of the view {clip['view']!r}")
        for index, label in enumerate(shot["labels"], 1):
            visible(label["part"], f"{where} label {index}")
        for joint, keys in shot["joints"].items():
            if joint not in scene["joints"]:
                refuse(f"{where}: {joint!r} is no joint of the view {clip['view']!r}; near it: "
                       f"{_near(joint, scene['joints'])}")
            low, high = scene["joints"][joint]["limits"]
            for index, (_, value) in enumerate(keys, 1):
                if not low <= value <= high:
                    refuse(f"{where} joint {joint!r} key {index}: {value:g} is outside its "
                           f"limits {low:g}..{high:g}")


# --------------------------------------------------------------------------
# A shot at a moment: parts, camera, labels
# --------------------------------------------------------------------------

def _jointed(joint, value, travel, loc):
    """Where a node stands with its joint at `value`, `loc` being value 0, in its parent's frame
    (ui/src/viewport/joints.js, `jointPose`)."""
    position, quaternion = loc
    if joint["type"] == "explode":
        return _add(position, _scaled(travel, value / 100)), quaternion
    if joint["type"] == "slider":
        return _add(position, _scaled(joint["axis"], value)), quaternion
    q, origin = about(joint["axis"], value), tuple(joint["origin"])
    return _add(origin, turned(q, _sub(position, origin))), _after(q, quaternion)


def placements(scene, shot, t):
    """Where every leaf stands at `t`, in the view's frame, in the order of `scene["leaves"]`.

    The joints compose down the tree; the offsets of `move` are in the view's frame and add up
    over a node and the groups it is in, whatever the joints do.
    """
    values = {joint: eased(keys, t) for joint, keys in shot["joints"].items()}
    offsets = {}
    for move in shot["move"]:
        index = scene["paths"][move["part"]]
        offsets[index] = _add(offsets.get(index, (0, 0, 0)), eased(move["keys"], t))
    stands, shifts = [], []
    for index, node in enumerate(scene["nodes"]):
        loc, shift = node["loc"], offsets.get(index, (0, 0, 0))
        if node["joint"] in values:
            loc = _jointed(scene["joints"][node["joint"]], values[node["joint"]],
                           node["travel"], loc)
        if node["parent"] is not None:
            loc = placed(stands[node["parent"]], loc)
            shift = _add(shifts[node["parent"]], shift)
        stands.append(loc)
        shifts.append(shift)
    return [(_add(stands[leaf["node"]][0], shifts[leaf["node"]]), stands[leaf["node"]][1])
            for leaf in scene["leaves"]]


def leaves_of(scene, path):
    """The indices of the leaves at or below a tree path."""
    prefix = path + "/"
    return [index for index, leaf in enumerate(scene["leaves"])
            if leaf["path"] == path or leaf["path"].startswith(prefix)]


def hidden_of(scene, shot):
    """The indices of the leaves the shot hides."""
    return {index for part in shot["hide"] for index in leaves_of(scene, part)}


def shown_of(scene, shot):
    """The indices of the leaves the shot shows."""
    hidden = hidden_of(scene, shot)
    return [index for index in range(len(scene["leaves"])) if index not in hidden]


def seen_of(scene, shot, path):
    """The leaves a part's box goes round: the ones the shot shows, or all of a part hidden
    whole. A hidden cable does not widen the box of the unit it belongs to."""
    hidden = hidden_of(scene, shot)
    leaves = leaves_of(scene, path)
    return [index for index in leaves if index not in hidden] or leaves


def corners(scene, leaves, stands):
    """The corners of the leaves' own boxes, in the view's frame."""
    found = []
    for index in leaves:
        position, quaternion = stands[index]
        low, high = scene["leaves"][index]["box"]
        for corner in range(8):
            point = tuple((high if corner >> axis & 1 else low)[axis] for axis in range(3))
            found.append(_add(position, turned(quaternion, point)))
    return found


def bounds(points):
    axes = list(zip(*points))
    return tuple(map(min, axes)), tuple(map(max, axes))


def looked_at(scene, shot, key):
    """The point a camera key looks at: its own, or the centre of the box the part has at the
    key's time. It does not follow the part after that, so a part drops into a still frame."""
    if not isinstance(key["look"], str):
        return key["look"]
    low, high = bounds(corners(scene, seen_of(scene, shot, key["look"]),
                               placements(scene, shot, key["at"])))
    return _scaled(_add(low, high), 0.5)


def _vertical(angle):
    return abs(angle[0]) > VERTICAL


def _toward(angle):
    """The unit vector from the looked-at point to the camera; exactly along Z past VERTICAL."""
    if _vertical(angle):
        return (0.0, 0.0, math.copysign(1.0, angle[0]))
    elevation, azimuth = map(math.radians, angle)
    return (math.cos(elevation) * math.cos(azimuth), math.cos(elevation) * math.sin(azimuth),
            math.sin(elevation))


def _between(a, b, s):
    """The unit vector `s` of the way from `a` to `b` on their great circle."""
    turn = math.atan2(math.sqrt(_dot(_cross(a, b), _cross(a, b))), _dot(a, b))
    if turn < 1e-9:
        return b
    return _unit(_add(_scaled(a, math.sin((1 - s) * turn)), _scaled(b, math.sin(s * turn))))


def _check_turn(one, other, where):
    """Refuse a turn that is no single great circle or passes straight over the model, where a
    level picture would have to spin about its centre."""
    a, b = _toward(one), _toward(other)
    if _dot(a, b) < -0.9999:
        refuse(f"{where}: the angles {list(one)} and {list(other)} are opposite, so no one way "
               "leads from one to the other; put a key between them")
    if _vertical(one) or _vertical(other):
        return
    top = max(abs(_between(a, b, step / 200)[2]) for step in range(201))
    if top > math.sin(math.radians(VERTICAL)):
        refuse(f"{where}: the shortest way from {list(one)} to {list(other)} passes straight over "
               "the model; put a key between them on the side the camera goes round")


def _level_right(toward, azimuth):
    """The picture's right for a level horizon; `azimuth` settles it for a vertical camera."""
    if abs(toward[2]) > 1 - 1e-12:
        return (-math.sin(math.radians(azimuth)), math.cos(math.radians(azimuth)), 0.0)
    return _unit((-toward[1], toward[0], 0.0))


def _roll(angle, azimuth):
    """How far, in degrees about the line of sight, the picture of a key is turned from level:
    0 but for a vertical one, where +Y is up."""
    if not _vertical(angle):
        return 0.0
    toward = _toward(angle)
    level, right = _level_right(toward, azimuth), (toward[2], 0.0, 0.0)
    return math.degrees(math.atan2(_dot(_cross(level, right), toward), _dot(level, right)))


def _frame(one, other, s):
    """`(right, up, toward)` of the camera `s` of the way from angle `one` to angle `other`.

    The direction goes along the great circle and the horizon stays level. A vertical key has
    its own up, so a move that starts or ends at one turns the picture on the way.
    """
    toward = _between(_toward(one), _toward(other), s)
    # Next to a vertical key the way runs along the meridian of the other one.
    azimuth = other[1] if _vertical(one) else one[1]
    first, last = _roll(one, azimuth), _roll(other, azimuth)
    right = _level_right(toward, azimuth)
    turn = (last - first + 180) % 360 - 180
    right = turned(about(toward, first + turn * s), right)
    return right, _cross(toward, right), toward


def focal(size):
    """The focal length in widths of the frame: the distance at which it covers its own width."""
    return max(size) / size[0] / 2 / math.tan(math.radians(FIELD_OF_VIEW) / 2)


def camera(scene, shot, t, size):
    """The camera at `t`: `target`, `right`, `up`, `toward` (from the target to the camera),
    `width`, `distance` and `eye`."""
    keys = shot["camera"]
    after = next((i for i, key in enumerate(keys) if t < key["at"]), len(keys))
    one, other = keys[max(after - 1, 0)], keys[min(after, len(keys) - 1)]
    s = 0.0 if one is other else _smoothstep((t - one["at"]) / (other["at"] - one["at"]))
    a, b = looked_at(scene, shot, one), looked_at(scene, shot, other)
    target = _add(a, _scaled(_sub(b, a), s))
    width = one["width"] + (other["width"] - one["width"]) * s
    right, up, toward = _frame(one["angle"], other["angle"], s)
    distance = width * focal(size)
    return {"target": target, "right": right, "up": up, "toward": toward, "width": width,
            "distance": distance, "eye": _add(target, _scaled(toward, distance))}


def projected(view, size, point):
    """A point on the picture, in pixels from its top left corner, or None behind the camera."""
    ray = _sub(point, view["eye"])
    depth = -_dot(ray, view["toward"])
    if depth <= 0:
        return None
    scale = size[0] * focal(size) / depth
    return size[0] / 2 + _dot(ray, view["right"]) * scale, \
        size[1] / 2 - _dot(ray, view["up"]) * scale


def labels(scene, shot, t, size):
    """The labels on screen at `t`: `{"text", "color", "box": (left, top, right, bottom)}`. One
    that ends when another starts is gone by then.

    The box goes round the picture of the part's box and stops short of the frame's edge; a
    part out of the frame has none.
    """
    shown = []
    pad = LABEL_PAD * size[0]
    current = [label for label in shot["labels"] if label["at"][0] <= t < label["at"][1]]
    if not current:
        return shown
    view, stands = camera(scene, shot, t, size), placements(scene, shot, t)
    for label in current:
        points = [projected(view, size, point)
                  for point in corners(scene, seen_of(scene, shot, label["part"]), stands)]
        points = [point for point in points if point is not None]
        if not points:
            continue
        (left, top), (right, bottom) = bounds(points)
        left, top = max(left - pad, pad), max(top - pad, pad)
        right, bottom = min(right + pad, size[0] - pad), min(bottom + pad, size[1] - pad)
        if left < right and top < bottom:
            shown.append({"text": label["text"], "color": label["color"],
                          "box": (left, top, right, bottom)})
    return shown


def frame_count(shot, fps):
    return max(1, round(shot["seconds"] * fps))


def extent(scene, shot, fps):
    """The box round all the shot shows, wherever it goes in the shot -> (low, high). A frame more
    is taken on each side, for the blur of the first and the last."""
    shown = shown_of(scene, shot)
    return bounds([point for frame in range(-1, frame_count(shot, fps) + 1)
                   for point in bounds(corners(scene, shown, placements(scene, shot, frame / fps)))])


def shot_at(clip, seconds):
    """The shot at a time of the whole clip and the time in it, as `(shot, t)`. A cut belongs to
    the shot after it, and the end of the clip to the last one."""
    if seconds < 0:
        refuse(f"--frame {seconds:g} is before the start of the clip")
    left, last = seconds, clip["shots"][-1]
    for shot in clip["shots"][:-1]:
        # A hair less than the shot is the cut itself: decimal seconds do not subtract exactly.
        if left < shot["seconds"] - 1e-9:
            return shot, left
        left = max(left - shot["seconds"], 0)
    if left > last["seconds"] + 1e-9:
        refuse(f"--frame {seconds:g} is past the end of the clip, "
               f"{sum(shot['seconds'] for shot in clip['shots']):g} s long")
    return last, left


# --------------------------------------------------------------------------
# Rendering, inside Blender
# --------------------------------------------------------------------------

# Blender's own unit, so that its lens and aperture, which are in millimetres of a scene in
# metres, need no conversion.
METRES = 0.001
# A frame is exposed for half of its time, the shutter of a film camera.
SHUTTER = 0.5
# A corner is drawn rounded by this share of the faces it joins, and by no more than this.
ROUNDING, MAX_ROUNDING = 0.2, 0.4
# How much longer than wide the streaks of a brushed surface are (viewer/src/rendering/grain.ts).
BRUSH_STRETCH = 40
# What a part without a material is made of.
SATIN_PLASTIC = {"roughness": 0.38}
# How far off its face a picture is drawn, in millimetres: the thickness of a real sticker. In
# the plane of the face the two would share every ray.
PICTURE_LIFT = 0.1
# What the colours of a picture are multiplied by. The white of a PNG is brighter than any paper,
# and under this light it is cut off at the white of the frame together with the edges of what is
# printed on it, which thins small print.
PICTURE_WHITE = 0.65
# The darkening of the picture in its corners, a share of the light.
VIGNETTE = 0.18
# The contrast of the picture, as a power about the light that keeps its level.
CONTRAST, CONTRAST_AT = 1.25, 0.25
# How much of the light each channel is.
LUMINANCE = (0.2126, 0.7152, 0.0722)
# The label's line and the height of its letters, in widths of the frame.
LABEL_LINE, LABEL_FONT = 0.0028, 0.022


def linear(color):
    """"#rrggbb" as the light it stands for, 0..1 a channel."""
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels)


def ink_over(color):
    """The colour of the letters on a tag of `color`: black over a light one, else white."""
    return "#000000" if _dot(linear(color), LUMINANCE) > 0.18 else "#ffffff"


def face_rounding(shape):
    """Per triangle, the radius its corners are drawn rounded by, in millimetres: a share of the
    middle one of its face's three extents, which for a flat face is its narrow side. So one leaf
    of many bodies, a board's chips of one colour, gets a radius that fits each of them."""
    import numpy as np
    points = np.asarray(shape["vertices"], dtype=np.float32).reshape(-1, 3)
    triangles = np.asarray(shape["triangles"], dtype=np.int64).reshape(-1, 3)
    counts = np.asarray(shape["triangles_per_face"], dtype=np.int64)
    counts = counts[counts > 0]
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    used = points[triangles]
    low = np.minimum.reduceat(used.min(axis=1), starts)
    high = np.maximum.reduceat(used.max(axis=1), starts)
    middle = np.sort(high - low, axis=1)[:, 1]
    return np.repeat(np.minimum(middle * ROUNDING, MAX_ROUNDING), counts)


def build_mesh(leaf):
    """The leaf's mesh in its own frame, shaded by the document's normals, a picture's with the
    UVs it is laid by."""
    import bpy
    import numpy as np
    name, shape = leaf["path"], leaf["shape"]
    points = np.asarray(shape["vertices"], dtype=np.float32) * METRES
    if leaf["texture"]:
        points += np.asarray(shape["normals"], dtype=np.float32) * PICTURE_LIFT * METRES
    triangles = np.asarray(shape["triangles"], dtype=np.int32)
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(points) // 3)
    mesh.vertices.foreach_set("co", points)
    mesh.loops.add(len(triangles))
    mesh.loops.foreach_set("vertex_index", triangles)
    mesh.polygons.add(len(triangles) // 3)
    mesh.polygons.foreach_set("loop_start", np.arange(0, len(triangles), 3, dtype=np.int32))
    rounding = mesh.attributes.new("rounding", "FLOAT", "FACE")
    rounding.data.foreach_set("value", (face_rounding(shape) * METRES).astype(np.float32))
    mesh.update(calc_edges=True)
    mesh.shade_smooth()
    mesh.normals_split_custom_set_from_vertices(
        np.asarray(shape["normals"], dtype=np.float32).reshape(-1, 3))
    if leaf["texture"]:
        uvs = np.asarray(shape["uvs"], dtype=np.float32).reshape(-1, 2)
        mesh.uv_layers.new(name="picture").data.foreach_set("uv", uvs[triangles].ravel())
    return mesh


class Materials:
    """The leaves' materials, one Blender material for all the leaves that look the same."""

    def __init__(self, declared):
        self.declared = declared
        self.made = {}

    def of(self, leaf):
        surface = SATIN_PLASTIC if leaf["material"] is None else self.declared[leaf["material"]]
        grain = surface.get("grain")
        along = None
        if grain and grain["type"] == "brushed":
            low, high = leaf["box"]
            size = _sub(high, low)
            along = size.index(max(size))
        png = leaf["texture"] and leaf["texture"]["image"]["data"]
        key = (leaf["material"], leaf["color"], leaf["alpha"], along, png)
        if key not in self.made:
            self.made[key] = self._make(surface, surface.get("color", leaf["color"]),
                                        leaf["alpha"], along)
            if png:
                self._lay_picture(self.made[key], base64.b64decode(png), leaf["alpha"])
        return self.made[key]

    def _make(self, surface, color, alpha, along):
        import bpy
        material = bpy.data.materials.new(color)
        nodes, link = material.node_tree.nodes, material.node_tree.links.new
        shader = nodes["Principled BSDF"].inputs
        shader["Base Color"].default_value = (*linear(color), 1)
        shader["Alpha"].default_value = alpha
        for socket, name, default in (("Metallic", "metalness", 0), ("Roughness", "roughness", 0.5),
                                      ("IOR", "ior", 1.5), ("Coat Weight", "clearcoat", 0),
                                      ("Coat Roughness", "clearcoatRoughness", 0),
                                      ("Transmission Weight", "transmission", 0)):
            shader[socket].default_value = surface.get(name, default)

        bevel = nodes.new("ShaderNodeBevel")
        rounding = nodes.new("ShaderNodeAttribute")
        rounding.attribute_name = "rounding"
        link(rounding.outputs["Factor"], bevel.inputs["Radius"])
        normal = bevel.outputs["Normal"]
        link(normal, shader["Coat Normal"])
        grain = surface.get("grain")
        if grain:
            place = nodes.new("ShaderNodeTexCoord")
            stretch = nodes.new("ShaderNodeMapping")
            scale = [1 / (grain["size"] * METRES)] * 3
            if along is not None:
                scale[along] /= BRUSH_STRETCH
            stretch.inputs["Scale"].default_value = scale
            noise = nodes.new("ShaderNodeTexNoise")
            noise.inputs["Scale"].default_value = 1
            noise.inputs["Detail"].default_value = 1
            bump = nodes.new("ShaderNodeBump")
            # The noise keeps to the middle half of its range, so twice the distance is the height.
            bump.inputs["Distance"].default_value = 2 * grain["depth"] * METRES
            link(place.outputs["Object"], stretch.inputs["Vector"])
            link(stretch.outputs["Vector"], noise.inputs["Vector"])
            link(noise.outputs["Factor"], bump.inputs["Height"])
            link(normal, bump.inputs["Normal"])
            normal = bump.outputs["Normal"]
        link(normal, shader["Normal"])
        if surface.get("transmission"):
            self._let_light_through(material, surface["transmission"])
        return material

    @staticmethod
    def _lay_picture(material, png, alpha):
        """Put a picture on the material by the mesh's UVs, see-through where the PNG is."""
        import bpy
        nodes, link = material.node_tree.nodes, material.node_tree.links.new
        image = bpy.data.images.new("picture", 1, 1)
        image.pack(data=png, data_len=len(png))
        image.source = "FILE"
        picture = nodes.new("ShaderNodeTexImage")
        picture.image = image
        picture.extension = "EXTEND"
        paper = nodes.new("ShaderNodeVectorMath")
        paper.operation = "SCALE"
        paper.inputs["Scale"].default_value = PICTURE_WHITE
        cover = nodes.new("ShaderNodeMath")
        cover.operation = "MULTIPLY"
        cover.inputs[1].default_value = alpha
        shader = nodes["Principled BSDF"].inputs
        link(picture.outputs["Color"], paper.inputs[0])
        link(paper.outputs["Vector"], shader["Base Color"])
        link(picture.outputs["Alpha"], cover.inputs[0])
        link(cover.outputs["Value"], shader["Alpha"])

    @staticmethod
    def _let_light_through(material, transmission):
        """Clear a see-through part out of the way of the light: refracted light is too rare a
        path to find, and without it whatever lies behind the glass stays dark."""
        nodes, link = material.node_tree.nodes, material.node_tree.links.new
        path = nodes.new("ShaderNodeLightPath")
        share = nodes.new("ShaderNodeMath")
        share.operation = "MULTIPLY"
        share.inputs[1].default_value = transmission
        clear = nodes.new("ShaderNodeBsdfTransparent")
        mix = nodes.new("ShaderNodeMixShader")
        link(path.outputs["Is Shadow Ray"], share.inputs[0])
        link(share.outputs["Value"], mix.inputs[0])
        link(nodes["Principled BSDF"].outputs["BSDF"], mix.inputs[1])
        link(clear.outputs["BSDF"], mix.inputs[2])
        link(mix.outputs["Shader"], nodes["Material Output"].inputs["Surface"])


def use_gpu():
    """Cycles on the GPU where Blender finds one, else on the processor."""
    import bpy
    cycles = bpy.context.preferences.addons["cycles"].preferences
    cycles.refresh_devices()
    for kind, *_ in cycles.get_device_types(bpy.context):
        if any(device.type == kind for device in cycles.devices):
            cycles.compute_device_type = kind
            for device in cycles.devices:
                device.use = device.type == kind
            return "GPU"
    return "CPU"


def set_up_scene(size, samples):
    """The scene's settings and its camera."""
    import bpy
    scene = bpy.context.scene
    for thing in list(bpy.data.objects):
        bpy.data.objects.remove(thing)
    scene.render.engine = "CYCLES"
    scene.cycles.device = use_gpu()
    scene.cycles.samples = samples
    # The even parts of a picture stop early and leave the time to its blurred edges, whose
    # alpha the denoiser does not clean.
    scene.cycles.adaptive_threshold = 0.04
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_use_gpu = scene.cycles.device == "GPU"
    scene.cycles.max_bounces = 8
    scene.cycles.sample_clamp_indirect = 4
    scene.cycles.caustics_reflective = scene.cycles.caustics_refractive = False
    scene.render.use_persistent_data = True
    scene.render.use_motion_blur = True
    scene.render.motion_blur_shutter = SHUTTER
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    # The picture is laid over the background afterwards, so the background is the colour asked
    # for, but for VIGNETTE, and the floor shows nothing but the shadows on it.
    scene.render.film_transparent = True
    scene.cycles.film_transparent_glass = True
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "16"
    scene.render.image_settings.exr_codec = "ZIP"
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"

    lens = bpy.data.cameras.new("camera")
    lens.sensor_width = 36
    lens.sensor_fit = "AUTO"
    lens.lens = 18 / math.tan(math.radians(FIELD_OF_VIEW) / 2)
    scene.camera = bpy.data.objects.new("camera", lens)
    scene.camera.rotation_mode = "QUATERNION"
    scene.collection.objects.link(scene.camera)
    return scene


def set_up_room(scene, background):
    """The light from everywhere: brightest at the horizon, as a seamless studio is, dim above,
    where the soft boxes make the shape, and dim below."""
    import bpy
    world = bpy.data.worlds.new("room")
    scene.world = world
    nodes, link = world.node_tree.nodes, world.node_tree.links.new
    place = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    height = nodes.new("ShaderNodeMapRange")
    height.inputs["From Min"].default_value = -1
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "EASE"
    stops = ramp.color_ramp.elements
    stops[0].position, stops[1].position = 0.35, 1.0
    stops.new(0.52)
    tint = linear(background)
    for stop, level in ((stops[0], 0.03), (stops[1], 0.20), (stops[2], 0.05)):
        stop.color = (*_scaled(tint, level), 1)
    link(place.outputs["Generated"], split.inputs["Vector"])
    link(split.outputs["Z"], height.inputs["Value"])
    link(height.outputs["Result"], ramp.inputs["Factor"])
    link(ramp.outputs["Color"], nodes["Background"].inputs["Color"])


# The soft boxes: the azimuth from the camera's own and the elevation, in degrees, the width and
# height in radii of the subject, the radiance. The big one hangs over and behind the subject, so
# its picture slides over every top face and the shadows fall towards the camera; the strip
# overhead draws the near edges and the one on the side the walls; the last is the lit paper
# behind the subject, which a face seen at a low angle mirrors.
SOFT_BOXES = ((150, 62, 1.5, 1.4, 16.0), (15, 74, 2.6, 0.4, 24.0), (-100, 25, 0.5, 2.4, 16.0),
              (180, 6, 7.0, 1.2, 1.4))
SOFT_BOX_DISTANCE = 3.2


def light_shot(scene, centre, radius, azimuth, side, background):
    """The soft boxes round a subject, standing still for the shot, their light tinted by the
    paper of the room; `side` is -1 to hang them under the subject."""
    import bpy
    from mathutils import Vector
    for thing in [thing for thing in scene.objects if thing.type == "LIGHT"]:
        bpy.data.objects.remove(thing)
    tint = linear(background)
    for index, (turn, elevation, width, height, radiance) in enumerate(SOFT_BOXES):
        light = bpy.data.lights.new(f"soft box {index}", "AREA")
        light.shape = "RECTANGLE"
        light.size, light.size_y = width * radius, height * radius
        light.color = _scaled(tint, 1 / max(tint))
        light.energy = radiance * math.pi * light.size * light.size_y
        box = bpy.data.objects.new(light.name, light)
        toward = Vector(_toward((side * elevation, azimuth + turn)))
        box.location = Vector(centre) + toward * radius * SOFT_BOX_DISTANCE
        box.rotation_euler = toward.to_track_quat("Z", "Y").to_euler()
        box.visible_camera = False
        scene.collection.objects.link(box)


def set_up_floor(scene, background):
    """A plane that shows only the shadows falling on it."""
    import bpy
    mesh = bpy.data.meshes.new("floor")
    mesh.from_pydata([(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)], [], [(0, 1, 2, 3)])
    paper = bpy.data.materials.new("floor")
    shader = paper.node_tree.nodes["Principled BSDF"].inputs
    shader["Base Color"].default_value = (*linear(background), 1)
    shader["Roughness"].default_value = 1
    mesh.materials.append(paper)
    floor = bpy.data.objects.new("floor", mesh)
    floor.is_shadow_catcher = True
    scene.collection.objects.link(floor)
    return floor


def set_shot(scene, things, floor, model, shot, clip, size):
    """Put the shot on the timeline from frame 0: what is seen, where it stands on every frame,
    the lights and the floor. -> the cameras of the frames.

    One frame more is laid on each side, for the blur of the first and the last; every shot has
    the timeline to itself, so no blur runs over a cut.
    """
    fps = clip["fps"]
    frames = range(-1, frame_count(shot, fps) + 1)
    stands = [placements(model, shot, frame / fps) for frame in frames]
    hidden = hidden_of(model, shot)
    for index, thing in things.items():
        thing.hide_render = index in hidden
        thing.animation_data_clear()
        if index in hidden:
            continue
        track = [stand[index] for stand in stands]
        still = all(stand == track[0] for stand in track)
        _lay(thing, frames[:1] if still else frames, track)

    cameras = [camera(model, shot, frame / fps, size) for frame in frames]
    scene.camera.animation_data_clear()
    _lay(scene.camera, frames, [(view["eye"], _facing(view)) for view in cameras])

    low, high = extent(model, shot, fps)
    radius = math.dist(low, high) / 2
    # The floor is under the lowest point of the shot. A camera that goes below it sees the
    # underside against the paper alone, lit from below.
    below = any(view["eye"][2] < low[2] for view in cameras)
    floor.hide_render = below
    floor.location = _scaled(((low[0] + high[0]) / 2, (low[1] + high[1]) / 2,
                              low[2] - radius * 0.001), METRES)
    floor.scale = (radius * METRES * 40,) * 3
    # The azimuth is read off the picture's right, which a vertical camera has too.
    right = cameras[len(cameras) // 2]["right"]
    light_shot(scene, _scaled(_add(low, high), METRES / 2), radius * METRES,
               math.degrees(math.atan2(-right[0], right[1])), -1 if below else 1,
               clip["background"])
    return cameras[1:-1]


def _facing(view):
    """The camera's turn, as (x, y, z, w)."""
    from mathutils import Matrix
    w, x, y, z = Matrix(tuple(zip(view["right"], view["up"], view["toward"]))).to_quaternion()
    return x, y, z, w


def _lay(thing, frames, track):
    """Put an object where `track` says: keyed on every frame, or once where it stands still."""
    before = None
    for frame, (position, (x, y, z, w)) in zip(frames, track):
        # q and -q are one turn, and between the two of them the object would spin.
        if before is not None and x * before[0] + y * before[1] + z * before[2] + w * before[3] < 0:
            x, y, z, w = -x, -y, -z, -w
        before = (x, y, z, w)
        thing.location = _scaled(position, METRES)
        thing.rotation_quaternion = (w, x, y, z)
        if len(frames) > 1:
            thing.keyframe_insert("location", frame=frame)
            thing.keyframe_insert("rotation_quaternion", frame=frame)


def render_frame(scene, frame, view, blur, folder):
    """One frame as light over nothing: float RGBA, the colour already multiplied by alpha."""
    import bpy
    import OpenImageIO
    lens = scene.camera.data
    scene.frame_set(frame)
    distance = view["distance"] * METRES
    lens.clip_start, lens.clip_end = distance / 1000, distance * 1000
    lens.dof.use_dof = blur > 0
    if blur > 0:
        lens.dof.focus_distance = distance
        lens.dof.aperture_fstop = lens.lens / (APERTURE * view["width"] * blur)
    scene.render.filepath = str(Path(folder) / "frame.exr")
    bpy.ops.render.render(write_still=True)
    return OpenImageIO.ImageBuf(scene.render.filepath).get_pixels(OpenImageIO.FLOAT)


def developed(light, background):
    """The rendered frame over the background, as 8-bit sRGB."""
    import numpy as np
    height, width = light.shape[:2]
    color, alpha = light[..., :3], light[..., 3:4]
    level = np.maximum(color @ np.array(LUMINANCE, dtype=np.float32), 1e-6)[..., None]
    color = color * (level / CONTRAST_AT) ** (CONTRAST - 1)
    # A shoulder instead of a hard cut: what is brighter than white keeps some of its shape.
    knee = 0.6
    color = np.where(color > knee, knee + (1 - knee) * (1 - np.exp((knee - color) / (1 - knee))),
                     color)
    y, x = np.ogrid[-1:1:height * 1j, -1:1:width * 1j]
    fall = 1 - VIGNETTE * (x * x + y * y) / 2
    picture = (color + np.asarray(linear(background)) * (1 - alpha)) * fall[..., None]
    picture = np.clip(picture, 0, 1)
    picture = np.where(picture <= 0.0031308, picture * 12.92, 1.055 * picture ** (1 / 2.4) - 0.055)
    # Rounded up or down at random, the same way in every frame: the slow gradient of the
    # background would otherwise show as bands.
    return (picture * 255 + np.random.default_rng(0).random((height, width, 1))).clip(
        0, 255).astype(np.uint8)


class Lettering:
    """The texts of the labels as pictures, each drawn once."""

    def __init__(self, width, folder):
        self.height = max(8, round(width * LABEL_FONT))
        self.folder = folder
        self.drawn = {}

    def of(self, text):
        if text not in self.drawn:
            self.drawn[text] = self._draw(text)
        return self.drawn[text]

    def _draw(self, text):
        """The text's coverage, 0..1 a pixel, in a box of the line's full height."""
        import blf
        import bpy
        import imbuf
        import OpenImageIO
        fonts = bpy.utils.system_resource("DATAFILES", path="fonts")
        font = blf.load(str(Path(fonts) / "DejaVuSansMono.woff2"))
        blf.size(font, self.height)
        width = math.ceil(blf.dimensions(font, text)[0])
        sheet = imbuf.new((width, round(self.height * 1.25)))
        with blf.bind_imbuf(font, sheet):
            blf.position(font, 0, round(self.height * 0.28), 0)
            blf.color(font, 1, 1, 1, 1)
            blf.draw_buffer(font, text)
        path = str(Path(self.folder) / "text.png")
        imbuf.write(sheet, filepath=path)
        return OpenImageIO.ImageBuf(path).get_pixels(OpenImageIO.FLOAT)[..., :1]


def draw_label(picture, label, lettering):
    """The rectangle and its filled tag, on whole pixels so that both stay sharp."""
    import numpy as np
    height, width = picture.shape[:2]
    color, ink = (np.array([int(one[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.uint8)
                  for one in (label["color"], ink_over(label["color"])))
    line = max(1, round(width * LABEL_LINE))
    left, top, right, bottom = map(round, label["box"])
    for rows, columns in ((slice(top, top + line), slice(left, right)),
                          (slice(bottom - line, bottom), slice(left, right)),
                          (slice(top, bottom), slice(left, left + line)),
                          (slice(top, bottom), slice(right - line, right))):
        picture[rows, columns] = color

    text = lettering.of(label["text"])
    space = round(lettering.height * 0.4)
    tall, wide = text.shape[0], text.shape[1] + 2 * space
    # On the rectangle's top left corner, and inside the frame where the rectangle leaves it.
    left, top = max(0, min(left, width - wide)), max(0, top - tall)
    tag = picture[top:top + tall, left:left + wide]
    tag[:] = color
    letters = tag[:, space:space + text.shape[1]]
    letters[:] = (letters * (1 - text[:, :letters.shape[1]])
                  + ink * text[:, :letters.shape[1]] + 0.5).astype(np.uint8)


def encoder(out, size, fps, still, music, seconds):
    """ffmpeg reading raw frames from its input and writing the picture, or the H.264 video with the
    first `seconds` of the sound file `music`, if there is one."""
    command = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
               "-s", f"{size[0]}x{size[1]}", "-r", str(fps), "-i", "-"]
    if still:
        command += ["-frames:v", "1"]
    else:
        if music:
            command += ["-t", str(seconds), "-i", music, "-map", "0:v", "-map", "1:a:0",
                        "-c:a", "aac", "-b:a", "192k"]
        command += ["-c:v", "libx264", "-preset", "slow", "-crf", "16",
                    "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-pix_fmt", "yuv420p",
                    "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                    "-movflags", "+faststart"]
    return subprocess.Popen([*command, str(out)], stdin=subprocess.PIPE)


def render_clip(job, folder):
    """The whole job inside Blender: the scene, the frames, the file."""
    import bpy
    clip = read_clip(job["clip"])
    document = json.loads(Path(job["document"]).read_text(encoding="utf-8"))
    model = read_scene(document)
    size = tuple(max(2, round(side * job["scale"] / 2) * 2) for side in clip["size"])
    if job["frame"] is None:
        takes = [(shot, range(frame_count(shot, clip["fps"]))) for shot in clip["shots"]]
    else:
        shot, t = shot_at(clip, job["frame"])
        takes = [(shot, [min(round(t * clip["fps"]), frame_count(shot, clip["fps"]) - 1)])]

    started = time.monotonic()
    scene = set_up_scene(size, job["samples"])
    set_up_room(scene, clip["background"])
    floor = set_up_floor(scene, clip["background"])
    materials = Materials(document.get("materials", {}))
    hidden = [hidden_of(model, shot) for shot, _ in takes]
    things = {}
    for index, leaf in enumerate(model["leaves"]):
        if all(index in out for out in hidden):
            continue
        mesh = build_mesh(leaf)
        mesh.materials.append(materials.of(leaf))
        thing = bpy.data.objects.new(leaf["path"], mesh)
        thing.rotation_mode = "QUATERNION"
        scene.collection.objects.link(thing)
        things[index] = thing
    print(f"clip: {len(things)} parts on the {scene.cycles.device} in "
          f"{time.monotonic() - started:.1f} s", flush=True)

    lettering = Lettering(size[0], folder)
    total = sum(len(frames) for _, frames in takes)
    writer = encoder(job["out"], size, clip["fps"], job["frame"] is not None, job["music"],
                     total / clip["fps"])
    done, started = 0, time.monotonic()
    for shot, frames in takes:
        cameras = set_shot(scene, things, floor, model, shot, clip, size)
        for frame in frames:
            light = render_frame(scene, frame, cameras[frame], shot["blur"], folder)
            picture = developed(light, clip["background"])
            for label in labels(model, shot, frame / clip["fps"], size):
                draw_label(picture, label, lettering)
            writer.stdin.write(picture.tobytes())
            done += 1
            spent = time.monotonic() - started
            print(f"clip: frame {done}/{total}, {spent / done:.1f} s a frame at "
                  f"{size[0]}x{size[1]}, {spent / done * (total - done) / 60:.0f} min left",
                  flush=True)
    writer.stdin.close()
    if writer.wait():
        raise RuntimeError("ffmpeg could not write the frames")


# --------------------------------------------------------------------------
# Fetching the model and starting Blender
# --------------------------------------------------------------------------

def setting(name):
    """HUB_URL or EDIT_TOKEN: the environment, then what `hammerola login` wrote."""
    value = os.environ.get(name, "").strip()
    if value:
        return value
    path = Path.home() / ".config" / "hammerola" / "env"
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else ():
        key, _, value = line.strip().partition("=")
        if key == name and value.strip():
            return value.strip().strip("\"'")
    refuse(f"{name} is set neither in the environment nor in {path}; run `hammerola login`")


def build_address(project, revision, hub):
    """The address of one build of `project`, a pid or the address of a page of this hub. Only
    `latest` and `dev` are a variant's own; a commit of any variant is under the project."""
    if re.fullmatch(r"[0-9a-f]{12}", project):
        project = f"{hub}/project/{project}/"
    page = re.fullmatch(re.escape(hub) + r"(/project/[0-9a-f]{12})(/v/[^/?#]+)?"
                        r"(?:/([^/?#]+))?/?(?:[?#].*)?", project)
    if page is None:
        refuse(f"{project!r} is neither a pid nor the address of a project on {hub}")
    build = revision or page[3] or "latest"
    variant = page[2] or "" if build in ("latest", "dev") else ""
    return f"{hub}{page[1]}{variant}/{build}"


def fetch(address, token):
    request = urllib.request.Request(address, headers={"X-Hammerola-Token": token})
    try:
        with urllib.request.urlopen(request, timeout=300) as answer:
            return answer.read()
    except urllib.error.URLError as exc:
        refuse(f"{address}: {exc}")


def main(argv):
    parser = argparse.ArgumentParser(prog="clip.py", description="Render a .clip file in Blender.")
    parser.add_argument("project", help="the address of the project's page, or its pid")
    parser.add_argument("clip", type=Path, help="the .clip file")
    parser.add_argument("out", type=Path, help="the video, .mp4; with --frame a picture, .png")
    parser.add_argument("--revision", help="the build to draw (default: the address's, or latest)")
    parser.add_argument("--frame", type=float, metavar="T",
                        help="one picture, T seconds from the start of the clip")
    parser.add_argument("--scale", type=float, default=1, help="of the clip's size (default: 1)")
    parser.add_argument("--samples", type=int, default=128, help="a pixel (default: 128)")
    args = parser.parse_args(argv)
    suffix = ".mp4" if args.frame is None else ".png"
    if args.out.suffix != suffix:
        refuse(f"{args.out} must end in {suffix}")
    if not args.out.parent.is_dir():
        refuse(f"there is no directory {args.out.parent}")
    for tool in ("blender", "ffmpeg"):
        if shutil.which(tool) is None:
            refuse(f"there is no `{tool}` on this machine")

    text = args.clip.read_text(encoding="utf-8")
    clip = read_clip(text)
    if args.frame is not None:
        shot_at(clip, args.frame)
    address = build_address(args.project, args.revision, setting("HUB_URL").rstrip("/"))
    document = fetch(f"{address}/{clip['view']}.json", setting("EDIT_TOKEN"))
    check_against(clip, read_scene(json.loads(document)))

    with tempfile.TemporaryDirectory(prefix="hammerola-clip-") as folder:
        path = Path(folder) / "view.json"
        path.write_bytes(document)
        music = None
        if clip["music"] and args.frame is None:
            music = Path(folder) / "music"
            music.write_bytes(fetch(f"{address}/{urllib.parse.quote(clip['music'])}",
                                    setting("EDIT_TOKEN")))
        # Moved to OUT when it is whole: a render that is stopped leaves the last one alone.
        made = Path(folder) / f"made{suffix}"
        job = Path(folder) / "job.json"
        job.write_text(json.dumps({"clip": text, "document": str(path), "frame": args.frame,
                                   "scale": args.scale, "samples": args.samples,
                                   "music": music and str(music), "out": str(made)}),
                       encoding="utf-8")
        blender = subprocess.run(
            ["blender", "--quiet", "--background", "--factory-startup", "-noaudio",
             "--python-exit-code", "1", "--python", str(Path(__file__).resolve()), "--", str(job)])
        if blender.returncode:
            refuse(f"Blender stopped with exit code {blender.returncode}")
        shutil.move(made, args.out)
    print(args.out)


if __name__ == "__main__":
    if "bpy" in sys.modules:
        job_file = Path(sys.argv[sys.argv.index("--") + 1])
        render_clip(json.loads(job_file.read_text(encoding="utf-8")), job_file.parent)
    else:
        main(sys.argv[1:])
