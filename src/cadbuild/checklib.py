"""Reusable geometry checks for the `checks()` in model.py.

Not part of the template: this module ships inside the hub's image and is
reached through the `checklib.py` shim at the repository root; `hammerola
create` unpacks `model_template/`, which contains none of it. A fix rolls out
with the image to every model at once. Authors call these and do not edit
them; a project's own `checklib.py` shadows this one (the model's directory
goes first on `sys.path`) rather than extending it.

Every function measures the solids and returns a **list of problem strings**,
empty when nothing is wrong. That is the same shape `checks()` may return, so
a model composes them:

    import checklib

    def checks(out_dir):
        problems = []
        problems += checklib.pairwise_interference([body, lid], ["body", "lid"])
        problems += checklib.mating_face_flat(body, BOX_HEIGHT, name="body rim")
        return problems

Nothing here restates a constant from the model. Each function reads the shape
that actually came out of the modelling operations, which is the only way a
check can fail when the geometry drifts away from the numbers that drove it.

Axes are the model's own coordinates, and Z is up: `material_under_head`
probes along Z, `mating_face_flat` takes the height of the joint as `plane_z`.
A part modelled lying on its side has to be rotated before these two mean
anything.

`deviation` is not a check either: it returns a picture (catalogue entries for
`parts()`, one per colour band) and the figures behind it, because the
distance between a model and a scan of the real thing is something to look at.
Nor is `volume_difference`, which returns the figures of the material a model
and a mesh do not share. Whether a number is a problem is the model's own
`assert`.

`Number` and its three constructors are not checks: a check measures the solid
that came out, a `Number` says where the figure that went in came from. They
live here because `checklib` is what a model already imports; checking them
needs the project root and lives in `cadbuild.provenance`. `Joint` and its
three constructors are not checks either: a joint says how a part moves, for
the viewer's slider and, for a hinge or a slide, through `Joint.sweep`, for
`swept_clearance`. The only function here that opens a file is
`unsupported_area`, which measures the mesh the gate exported (print
orientation is a property of that file); it is handed the path.
"""

import collections
import contextlib
import copy
# `@check` reads the decorated function's parameter names, so a `needs` naming
# something the check does not take is refused where it is written.
import inspect
import math
# `unsupported_area` measures the mesh the gate already wrote, so it must be
# able to say that nothing is at the path it was handed.
import os
import time
# `import types`, not `from types import SimpleNamespace`: a bare name
# imported here becomes a public name of this module, and the root shim then
# owes it a re-export (test_everything_a_model_calls_is_re_exported).
import types
import unicodedata

# Cubic millimetres. Volumes below this are boolean noise, not overlap.
#
# Calibrated for "did a boolean between two parts return real overlap"; also
# used by `is_empty` for a whole part. The two cannot disagree in practice: the
# smallest printable deposit (0.4 x 0.2 x 0.4 mm) is 0.032 mm3, four orders of
# magnitude above this. `is_empty` takes its own threshold if ever needed.
DEFAULT_VOLUME_TOL = 1e-6
# A face normal is "in the plane" when its Z component is under this. Pure
# geometry, not a fudge: a wall meeting the joint at a right angle gives 0.0,
# a 45 deg chamfer gives 0.707, a fillet tangent to the joint gives 1.0.
# DIMENSIONLESS -- it is a component of a unit vector, never a length.
NORMAL_TOL = 1e-3
# Millimetres. How close to `plane_z` a face or an edge has to be to count as
# reaching the joint. Separate from NORMAL_TOL: same value, different
# quantities, so widening one must not widen the other.
PLANE_TOL = 1e-3

# No wall-thickness check sweeps the whole part: ray-casting along surface
# normals gave false reds on spline geometry (lofts, sweeps, imported STEP).
# `thin_walls` measures only where the author named a plane, and errs one way:
# a wall oblique to a scan axis measures thicker, so it is missed rather than
# falsely accused (the 45-degree rib in
# tests/cadbuild/test_checklib_printability.py). What no plane names is checked
# by eye, on the preview and in the slicer.

# The nozzle a part is assumed to be printed through, in millimetres. A
# default, not a fact about the machine: a project with a different nozzle
# passes its own value and declares it with `measured()`.
NOZZLE_MM = 0.4
# Two extrusion widths. A thinner wall is printed as a single line at whatever
# width the slicer chooses, so its nominal thickness stops being a dimension.
EXTRUSION_LINES = 2


def minimum_feature(nozzle_mm=NOZZLE_MM, lines=EXTRUSION_LINES):
    """The thinnest wall this machine prints as a dimension rather than a line.

    Millimetres. Under it the slicer stops laying the wall the model asked for
    and lays whatever single bead it can, so the dimension in the model and the
    dimension on the part stop being the same number. That is why this is a
    floor under a FEATURE and not a tolerance on one.
    """
    return nozzle_mm * lines


# --------------------------------------------------------------------------
# 0. Where a number came from
# --------------------------------------------------------------------------

# The three kinds of provenance, spelled once; `cadbuild.provenance` and the
# constructor below read them from here.
MEASURED = "measured"
DERIVED = "derived"
ESTIMATED = "estimated"
KINDS = (MEASURED, DERIVED, ESTIMATED)

# How long a `source` or a `note` may be. Written out rather than imported: the
# root `checklib.py` shim loads this file by path under a name outside `src`,
# so `from .hubspec import MAX_NOTE_CHARS` would fail for every model.py.
#
# A ceiling, not a style rule: the note goes into metrics.json, which is served
# publicly at /project/<pid>/<commit>/metrics.json and never deleted.
#
# The same 200 as `hubspec.MAX_NOTE_CHARS`, `render.MAX_TEXT` and
# `hammerola.limits.MAX_TEXT_CHARS`, kept equal so there is one ceiling on
# author-visible text (`render.MAX_TEXT` never applies to metrics.json, so the
# note is bounded only here). Narrowing it would refuse builds that pass
# today. `tests/cadbuild/test_checklib.py` ties the four copies together;
# `tests/test_template.py::test_every_note_in_the_template_fits_under_the_ceiling`
# checks the template's notes against it.
MAX_NOTE_CHARS = 200

# The two Unicode line separators outside category C (U+2028 is Zl, U+2029 is
# Zp). `str.splitlines()` splits on both, so one note would read as two lines.
# Every other character splitlines() breaks on is in category C and caught by
# the scan itself.
#
# Written as escapes: the characters are invisible, and an editor normalising
# them to spaces would silently disable the check.
#
# A separate rule on top of the category scan, which must keep matching
# `buildnames.first_nonprintable` (tests/cadbuild/test_checklib.py runs both
# over one corpus). Private, so the root shim owes it no re-export.
_LINE_SEPARATORS = "\u2028\u2029"

# What to say about a string over the ceiling, by field. A `source` never
# reaches metrics.json (`provenance.report()` publishes only `notes`) and is a
# path, not a sentence, so the advice differs; only the count is shared.
#
# The note's advice names where a measurement's and a derivation's working go;
# an estimate has nowhere else to record it, so the advice is just to keep the
# one thing that settles the number.
_TOO_LONG_ADVICE = {
    "note": ("It is published in metrics.json and read by a person -- say the "
             "one thing that settles the number and leave the working out of "
             "it: a measurement's belongs in the journal it cites, a "
             "derivation's in the numbers it names"),
    "source": ("It is a path in this project with an optional #heading, not a "
               "sentence -- name the file the measurement is written down in "
               "and say the rest in the note"),
}


def _text_problem(text, field):
    """What is wrong with a `source` or a `note`, as a sentence, or None.

    The string goes into metrics.json, the build log, and is served publicly
    for as long as the revision exists, so four rules:

      * a length ceiling, since metrics.json is public and permanent. `field`
        picks the advice;
      * no category-C character: a note is printed as one log line, so `\\n`
        makes it read as two, and invisible ones (U+202E etc.) reorder a
        sentence somebody acts on;
      * no U+2028 or U+2029, which the category scan misses but
        `str.splitlines()` splits on (see _LINE_SEPARATORS);
      * it must encode: a surrogate (from `errors="surrogateescape"`) would
        reach `print()`/`json.dumps` as UnicodeEncodeError, crashing the build
        as EXIT_CRASHED instead of failing it as the model's fault.

    The scan is copied rather than imported from `hammerola/buildnames.py`:
    the root shim loads this file by path, so it makes no first-party import.
    `tests/cadbuild/test_checklib.py` runs both over one corpus.

    The encoding branch is currently unreachable (every code point that fails
    to encode is in category C); it guards against the scan ever being
    narrowed.
    """
    if len(text) > MAX_NOTE_CHARS:
        return (f"is {len(text)} characters, and the ceiling is "
                f"{MAX_NOTE_CHARS}. {_TOO_LONG_ADVICE[field]}")
    for index, char in enumerate(text):
        if unicodedata.category(char).startswith("C"):
            return (f"has {char!r} at index {index}, which is not a printable "
                    f"character. It is printed as one line of the build log and "
                    f"served in metrics.json, so a newline makes it read as two "
                    f"and an invisible one reorders a sentence somebody acts on "
                    f"-- write it as one line of plain text")
        if char in _LINE_SEPARATORS:
            return (f"has {char!r} at index {index}, which splits a line. "
                    f"Unicode files it under Z and not C, so it looks printable "
                    f"and is not: str.splitlines() breaks on it, so the note "
                    f"reads as two lines exactly as a newline would -- write "
                    f"it as one line of plain text")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError as error:
        return (f"cannot be encoded as UTF-8 ({error.reason} at index "
                f"{error.start}). It reached here from bytes decoded with "
                f"errors='surrogateescape' -- decode the source of it as UTF-8 "
                f"and the note will say what it was meant to say")
    return None


class Number(float):
    """A float that remembers where its value came from.

    A subclass of float, so it behaves exactly like the number in cadquery
    arithmetic, f-strings and json.

    Provenance does not propagate through arithmetic: `a * 2` is a plain float.
    A worked-out number must say from which numbers with `derived()`.

    Built through `measured()`, `derived()` or `estimated()`; the class is
    public so the check can recognise one.

    `__slots__` and no `__dict__`: a model may hold thousands. Hence the
    explicit `__reduce__`: a float subclass with slots and no reducer pickles as
    a bare float, losing all three fields, and the build runs the model in its
    own process.
    """

    __slots__ = ("kind", "source", "note")

    def __new__(cls, value, kind, source="", note=""):
        number = super().__new__(cls, value)
        if not math.isfinite(number):
            # Every use of one of these ends in an inequality, and nan loses
            # all of them without failing any.
            raise ValueError(
                f"{kind}({value!r}) is not a finite number. A dimension that "
                "cannot be compared is not a measurement -- find the "
                "arithmetic that produced it rather than recording it")
        if kind not in KINDS:
            raise ValueError(
                f"a Number is one of {', '.join(KINDS)}, not {kind!r}")
        for field, text in (("source", source), ("note", note)):
            if not isinstance(text, str):
                raise TypeError(
                    f"{kind}(): {field} is {type(text).__name__}, and it is a "
                    "sentence for a person to read")
            # The field goes in, because the advice for an over-long string
            # differs for a path and a sentence (see _TOO_LONG_ADVICE).
            problem = _text_problem(text, field)
            if problem is not None:
                raise ValueError(f"{kind}(): {field} {problem}")
        # Through `object`, because `__setattr__` below refuses every other
        # write to these three for the life of the number.
        object.__setattr__(number, "kind", kind)
        object.__setattr__(number, "source", source)
        object.__setattr__(number, "note", note)
        return number

    def __setattr__(self, name, value):
        """A declared number does not change after it is declared.

        Mutable fields let `n.kind = "guessed"` through, and `provenance.report`
        then died on `counts[entry.number.kind]` with a bare `KeyError` (not a
        `BuildError`). The value is already immutable; this makes the fields
        match it.
        """
        raise AttributeError(
            f"a checklib.Number is fixed at the point it is declared, so "
            f"{name!r} cannot be set on one. Write a new number -- "
            f"measured(), derived() or estimated() -- rather than editing "
            f"where an existing one came from")

    def __delattr__(self, name):
        # Deleting a field would likewise make `report()` raise AttributeError
        # instead of a BuildError.
        raise AttributeError(
            f"a checklib.Number is fixed at the point it is declared, so "
            f"{name!r} cannot be removed from one")

    def __reduce__(self):
        """Rebuild the whole thing, fields and all, on the far side of a pickle.

        Without this a float subclass with `__slots__` unpickles as its value
        alone, silently. Model-side objects are pickled across to spawned
        processes (check units).
        """
        return (self.__class__,
                (float(self), self.kind, self.source, self.note))


def measured(value, source, note=""):
    """A number somebody measured, and where the measurement is written down.

        SCREW_DIA = checklib.measured(3.0, "ref/measurements.md#screw",
                                      "caliper, 3 samples")

    `source` is `"<file>[#<heading>]"`, relative to the project root: a file in
    this project, and optionally the heading inside it. THE BUILD CHECKS THAT
    BOTH EXIST -- a source pointing at nothing refuses the build, because a
    measurement nobody can go and read is an estimate with better manners.
    """
    if not source:
        raise ValueError(
            "measured() needs the source of the measurement -- the file it is "
            "written down in, as \"ref/measurements.md#the-heading\". Use "
            "estimated(value, note) for a number nobody measured")
    return Number(value, MEASURED, source=source, note=note)


def derived(value, note):
    """A number worked out from other numbers. `note` says from which.

        TAP_DIA = checklib.derived(SCREW_DIA - 0.5, "the M3 tapping drill")

    Nothing about the derivation is verified, and nothing could be: demanding a
    formula would demand a second copy of the expression on the line above it.
    The note travels into metrics.json, where the next reader finds it.

    A figure off a published standard or datasheet is `derived`, with the note
    naming the standard -- unless this project keeps a journal entry for it,
    in which case it is `measured` and points there. README.md marks its ISO
    4762 head diameter `derived("... ISO 4762")` (no journal), while
    `model_template/` marks its DIN 912 figures `measured` against
    `ref/measurements.md#screw` (three samples recorded). What decides is
    whether somebody here can go and read the number's provenance.
    """
    if not note:
        raise ValueError(
            "derived() needs a note saying what the number follows from. "
            "Without it the declaration says only that somebody thought about "
            "it, which is what estimated() is for")
    return Number(value, DERIVED, note=note)


def estimated(value, note):
    """A number nobody measured. `note` says what would settle it.

        WALL = checklib.estimated(2.4, "four perimeters at a 0.6 mm nozzle; "
                                       "settled by printing one")

    It always builds. Most numbers in a first model are choices; the build says
    so -- one `estimate:` line per number in the log, and a count in
    metrics.json -- rather than letting a guess pass for a measurement.
    """
    if not note:
        raise ValueError(
            "estimated() needs a note saying what would settle the number. An "
            "estimate with no such sentence is the bare constant it replaced")
    return Number(value, ESTIMATED, note=note)


# Every pair pairwise_interference actually intersected, and the volume it
# measured, zeroes included: a pair going from 0.00 to 4.10 mm3 is a part that
# grew into its neighbour.
#
# A record taken as the check goes, so cadbuild.metrics can put it in
# metrics.json at no extra boolean. Pairs skipped by the bounding-box reject
# are absent: absence means "not computed", never "zero". Accumulates over the
# run, since a model may call the check once per subassembly.
_INTERFERENCE = {}


def recorded_interference():
    """`{"a|b": mm3}` for every pair pairwise_interference has measured so far."""
    return dict(_INTERFERENCE)


# What each `with section(...)` block of checks() cost, in seconds, summed by
# label. Printed by the core (cadbuild.modelchecks.run_checks), not the model,
# so it appears on a failed build too.
#
# A reused label is one line with the summed seconds. Nested sections each
# measure their own wall time, so the column does not add up to the run;
# subtracting inner time would make a label's number depend on where else it
# was used.
_SECTIONS = {}


@contextlib.contextmanager
def section(label):
    """Mark a stretch of checks() so the build log can say what it cost.

        def checks(out_dir):
            problems = []
            with checklib.section("interference"):
                problems += checklib.pairwise_interference(parts, names)
            with checklib.section("probe grid"):
                for x, y in grid:
                    assert solid(x, y, 2.0), f"no material at {x},{y}"
            return problems

    Seconds per label, longest first, printed by the build after checks() ends
    -- including when it ends by failing.

    A `with` block rather than decorated helpers: the hub counts checks by
    reading the source of `checks()` (modelchecks.count_checks), and a
    `checks()` with no check in its own body fails the build. A `with` block
    keeps every assert visible to the counter
    (`tests/cadbuild/test_modelchecks.py` counts asserts and `problems +=`
    lines inside one).

    Build phases are timed by build.py; this points at the loop inside the
    checks phase that a per-phase number cannot.

    The label is a string and is refused if it is not one -- it is a table
    heading, and a stray tuple or Path would come out as one.
    """
    if not isinstance(label, str):
        raise TypeError(
            f"section() takes a label to print, got {type(label).__name__}. "
            "Write it as `with checklib.section('the joint'):`.")
    started = time.monotonic()
    try:
        yield
    finally:
        # In `finally`, so a failing check still records its cost.
        _SECTIONS[label] = _SECTIONS.get(label, 0.0) + (time.monotonic() - started)


def recorded_sections():
    """`{label: seconds}` for every section() block that has finished so far."""
    return dict(_SECTIONS)


# --------------------------------------------------------------------------
# Shared helpers
# --------------------------------------------------------------------------

# Everything here goes through `_shapes`, never `Workplane.val()` (the first
# body): the checks take arbitrary assembly objects, and a first-body helper
# missed interference and mating faces on a part's second body.
def _shapes(obj, where):
    """Every body a Workplane holds, not just the first. A bare Shape is one.

    `val()` is the first object on the stack, so a Workplane built with
    `.add()` would be judged on its first body alone (cadquery 2.8.0: two
    boxes added into one Workplane give `vals()` of length 2).

    A local analogue of `geometry.as_shapes` rather than an import: the root
    shim loads this module by path as `src.cadbuild.checklib` without
    importing `src.cadbuild`, because a model project may own the name `src`
    (its root goes first on sys.path, see geometry.load_model). Importing
    `.geometry` would require the parent package
    (`test_the_shim_survives_a_model_project_that_has_a_src_of_its_own`), and
    an imported function would also become a public name the shim must
    re-export (`test_everything_a_model_calls_is_re_exported`).

    Errors differ too: as_shapes raises the hub's BuildError, while this file
    raises what an author's own code raises (ValueError/TypeError), which
    run_checks reports with the message and line like an assert.

    An empty stack returns an empty list; material_at gives one message for
    "no geometry" and "geometry with no solid", since they are the same
    mistake.
    """
    shapes = list(obj.vals()) if hasattr(obj, "vals") else [obj]
    for shape in shapes:
        if not hasattr(shape, "BoundingBox"):
            raise TypeError(
                f"{where}: expected CadQuery geometry, got {type(shape).__name__}")
    return shapes


def material_at(part, name="part"):
    """A fast "is there material at this point" probe for one part.

    Returns a function `probe(x, y, z) -> bool`, built once and reusable for as
    many points as you like:

        solid = checklib.material_at(body)
        if not solid(0, 0, 12.5):
            problems.append("the boss is hollow where the screw seats")

    Use this instead of intersecting with a small cube: a boolean on a complex
    solid costs milliseconds to tens of milliseconds, this costs microseconds
    on an ordinary body. Its cost grows with the body's faces: about 0.02 ms a
    point at 21 faces, 1.1 ms at 1372 (a bezel with its grille).
    A few hundred boolean probes (a scan along a channel, a grid over a seat)
    cost seconds; on one real model they were the largest line of a
    495-second check run.

    They are not the same question. A cube asks "is there material within half
    a cube of here"; this asks about the point. They agree away from surfaces,
    but a point 0.2 mm outside the part is empty here and material to a 0.6 mm
    cube. So put the point where material is required -- half a millimetre
    inside the wall, not on its surface -- and they agree again.
    `tests/cadbuild/test_material_at.py` pins both the agreement and the
    disagreement.

    On counts as material: a point exactly on a face answers about the surface,
    another reason to keep probe points off faces.

    The probe is bound to the part as it was when created; take a fresh one
    after a transform or rebuild.

    Every body is probed: one classifier per solid, answering yes as soon as
    one does. Not one classifier over a compound: that is documented for a
    solid only, and over a compound the nearest face wins regardless of solid
    (it read "no material" inside the second of two touching boxes, and over
    most of a 20 mm box holding a 2 mm cube). The comment at the code has the
    points and the cost.

    A part with no solid is refused rather than probed (see the message).

    Anything with a solid in it works -- a Workplane, a Shape, a Compound.
    `name` only improves the error message.
    """
    # The type check comes before the kernel import: `_shapes` is plain Python,
    # and with the OCP import first a wrong argument would surface as
    # `ImportError: libGL.so.1` on a machine without OpenCASCADE, and the
    # refusal test could not run there.
    shapes = _shapes(part, name)

    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_OUT

    solids = [solid for shape in shapes for solid in shape.Solids()]
    if not solids:
        # Two different empties: an empty stack has no body at all, while a
        # boolean that removed everything leaves a body that still looks like
        # geometry until its volume is asked for.
        if not shapes:
            what = (
                "there is nothing here at all -- `.vals()` is empty, so not "
                "even a body came through. An empty Workplane, or a stack that "
                "every operation dropped.")
        else:
            what = (
                f"{len(shapes)} object(s) came through, not one of them with a "
                "solid in it. A boolean that removed everything leaves exactly "
                "this, and it does not look empty: `.vals()` is still a list "
                "holding one Compound, so it is still truthy, and only the "
                "VOLUME says the material is gone (checklib.is_empty is how to "
                "ask). It is refused instead of probed because both ways of "
                "asking about such a body lie, measured on cadquery 2.8.0. "
                "Probed: BRepClass3d_SolidClassifier built on it answers IN at "
                "EVERY point -- (0, 0, 0), (1000, 1000, 1000) and "
                "(-50000, 30000, 7000) all read as material -- so every `assert "
                "solid(...)` written against it passes and the part is "
                "certified solid everywhere in the universe. Intersected: it "
                "answers as its PREVIOUS version, because Workplane.intersect "
                "resolves its operand with findSolid(searchParents=True), which "
                "walks back up the chain to the solid that was there before the "
                "boolean emptied it -- a 4 mm probe cube against an emptied "
                "10 mm box measured 64.00 mm3, the whole cube.")
        raise ValueError(
            f"material_at({name}): there is no solid here to probe -- {what} "
            "Find the operation that came back empty; the geometry is what is "
            "wrong, not the check.")

    # One classifier per solid, answers OR'd. A single classifier over
    # `Compound.makeCompound(solids)` is wrong: BRepClass3d_SolidClassifier is
    # documented for a solid, and over a compound the nearest face of any
    # solid decides. Measured on cadquery 2.8.0 against an independent check:
    #
    #   two 10 mm boxes 50 mm apart   compound right   val() wrong
    #   the same two boxes TOUCHING   compound WRONG   val() wrong
    #   20 mm box, 2 mm cube INSIDE   compound WRONG   val() right
    #
    # (touching: "no material" at (7,0,0), (10,0,0), (12,0,0) inside the second
    # box; nested: at (4,0,0) and (8,0,0) inside the 20 mm box.)
    #
    # Cost is O(solids) per point; a hit short-circuits. ~11 us per classifier
    # consulted (20000 probes). An ordinary part is 1-3 solids. No bounding-box
    # prefilter: not shown to be needed, and another thing to get wrong.
    classifiers = [BRepClass3d_SolidClassifier(solid.wrapped) for solid in solids]

    def probe(x, y, z):
        # The point is built once and handed to each classifier in turn.
        point = gp_Pnt(float(x), float(y), float(z))
        for classifier in classifiers:
            classifier.Perform(point, 1e-7)
            if classifier.State() != TopAbs_OUT:
                return True
        return False

    return probe


def volume(obj):
    """Cubic millimetres of material, over every body and every solid in it.

    The honest answer to "did anything survive that boolean". `assert
    wp.vals()` cannot fail: on cadquery 2.8.0 a 10 mm box intersected with a
    1 mm box 100 mm away gives `.vals()` of one Compound -- truthy, no solids,
    volume 0.0.

    The bounding box is no alternative: `BoundingBox()` on that body raises
    `Standard_Failure: Bnd_Box is void`.

    Solids only: a sketch, wire or loose face contributes nothing. Accepts a
    Workplane, a Shape or a Compound, counting every body of a Workplane.
    """
    shapes = _shapes(obj, "volume")
    # 0.0 start: `sum([])` is the int 0, and this promises cubic millimetres.
    return sum((solid.Volume() for shape in shapes for solid in shape.Solids()),
               0.0)


def is_empty(obj, tol=DEFAULT_VOLUME_TOL):
    """True when nothing of substance is left -- the predicate over volume().

        assert not checklib.is_empty(body), "the pocket cut the whole part away"

    Write this where `assert body.vals()` suggests itself: that one is true for
    an emptied body (see volume), so it is an assert that cannot fail.

    `tol` is in cubic millimetres; the default DEFAULT_VOLUME_TOL was chosen
    for boolean noise between two parts and is far below anything printable
    (see the constant). Pass your own where that matters.
    """
    return volume(obj) <= tol


def _boxes_apart(a, b, tol):
    """True when two bounding boxes cannot possibly share a point."""
    return (a.xmin > b.xmax + tol or b.xmin > a.xmax + tol
            or a.ymin > b.ymax + tol or b.ymin > a.ymax + tol
            or a.zmin > b.zmax + tol or b.zmin > a.zmax + tol)


def _hull(boxes):
    """One box enclosing them all -- for rejecting a PART against a part.

    A prefilter must never reject a pair that does overlap, and a multi-body
    part has no single bounding box: with bodies at X -5..5 and X 25..35,
    `val().BoundingBox()` is -5..5 and misses a neighbour at X 27..37. The hull
    covers every body, so it can only be too generous; the per-body pass makes
    it tight again.
    """
    return types.SimpleNamespace(
        xmin=min(b.xmin for b in boxes), xmax=max(b.xmax for b in boxes),
        ymin=min(b.ymin for b in boxes), ymax=max(b.ymax for b in boxes),
        zmin=min(b.zmin for b in boxes), zmax=max(b.zmax for b in boxes))


def name_pairs(pairs, argument, where=""):
    """Validate a list of name pairs and return it as a set of frozensets.

    `allowed_touching=("body", "lid")` is the mistake this exists for: a flat
    tuple of two strings looks like one pair, iterates as two strings, and
    frozenset() turns each into a set of letters, so the exemption silently
    matches nothing. Every element must be a pair of strings.

    Shared with `cadbuild.views`, which validates a view's `nested_ok` with
    it, so both lists get one behaviour and one message.

    `argument` names the option in the message ("allowed_touching",
    "nested_ok"); `where` is an optional prefix for the caller's context, e.g.
    "view 'print': ".

    Every element is consumed exactly once, so a generator of pairs -- and a
    generator *as* a pair -- is validated the same as a list.
    """
    if isinstance(pairs, str):
        raise ValueError(
            f"{where}{argument} must be a list of name PAIRS, got the string "
            f"{pairs!r}. Write it as [('a', 'b')]."
        )
    if not hasattr(pairs, "__iter__"):
        # Anything else that cannot be iterated (a number, None) would
        # otherwise raise a bare TypeError naming no option.
        raise ValueError(
            f"{where}{argument} must be a list of name pairs, got "
            f"{pairs!r}, which cannot be iterated at all. Write it as "
            "[('a', 'b')]."
        )
    out = set()
    for index, pair in enumerate(pairs):
        if isinstance(pair, str) or not hasattr(pair, "__iter__"):
            raise ValueError(
                f"{where}{argument}[{index}] is {pair!r}, not a pair of names. "
                f"A flat {argument}=('body', 'lid') is two names, not one "
                "pair -- it matches nothing. Write "
                f"{argument}=[('body', 'lid')]."
            )
        # Once. `pair` may be a generator, and a second pass over it is empty.
        items = list(pair)
        if len(items) != 2 or not all(isinstance(x, str) for x in items):
            raise ValueError(
                f"{where}{argument}[{index}] is {pair!r}: a pair is exactly two "
                "part names, both strings."
            )
        out.add(frozenset(items))
    return out


# --------------------------------------------------------------------------
# 1. Interference between parts
# --------------------------------------------------------------------------

def pairwise_interference(objects, names, allowed_touching=(), tol=DEFAULT_VOLUME_TOL):
    """Every pair of parts, checked for shared volume. No hand-written list.

    A hand-written list of pairs misses exactly the pair nobody thought of
    (a rim passing through two neighbours), so every part is checked against
    every other.

    `objects` are the parts positioned as assembled (the same objects the
    `assembled` view shows), `names` their labels, one per object. Parts meant
    to share space -- a press fit, an insert sunk into its boss -- go into
    `allowed_touching` as name pairs and are skipped:

        allowed_touching=[("body", "brass_insert")]

    A list of pairs: a flat `("body", "brass_insert")` is two names and is
    rejected rather than ignored.

    Solids that only touch face to face intersect in zero volume, so seated
    parts pass without being listed. `tol` is in cubic millimetres and only
    swallows boolean noise.

    A part may be several bodies; all are checked against all of the other
    part's. One line per part pair: the summed volume of every overlapping body
    pair and the region enclosing them. If the kernel refuses one body pair,
    the part pair is reported as untestable rather than as a partial sum that
    understates the overlap.

    Returns a list of problem strings.
    """
    # Every body of every object: a part as assembled is routinely several
    # bodies (`.add()`, a lid and its lip).
    bodies = [_shapes(obj, f"object #{i}") for i, obj in enumerate(objects)]
    names = list(names)
    if len(names) != len(bodies):
        raise ValueError(
            f"pairwise_interference got {len(bodies)} objects but {len(names)} names"
        )

    skip = name_pairs(allowed_touching, "allowed_touching")
    known = set(names)
    for pair in skip:
        unknown = sorted(pair - known)
        if unknown:
            raise ValueError(
                "allowed_touching names "
                f"{', '.join(repr(x) for x in unknown)}, which is not among "
                f"the parts handed in ({', '.join(repr(n) for n in names)}). "
                "An exemption for a part that is not there exempts nothing."
            )

    # Two levels of box: `hulls` rejects a part against a part in one
    # comparison, `boxes` rejects body pairs inside a surviving part pair.
    # Neither may reject an overlapping pair (see _hull).
    boxes = [[body.BoundingBox() for body in group] for group in bodies]
    hulls = [_hull(group) if group else None for group in boxes]
    problems = []

    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            if frozenset((names[i], names[j])) in skip:
                continue
            # Cheap reject first: most pairs in an assembly are nowhere near
            # each other, and a boolean on a complex solid is not free.
            if hulls[i] is None or hulls[j] is None:
                continue  # an object with no bodies cannot overlap anything
            if _boxes_apart(hulls[i], hulls[j], 0.0):
                continue

            volume = 0.0
            region = []
            failure = None
            for bi, left in enumerate(bodies[i]):
                for bj, right in enumerate(bodies[j]):
                    if _boxes_apart(boxes[i][bi], boxes[j][bj], 0.0):
                        continue
                    try:
                        common = left.intersect(right)
                    except Exception as exc:  # OCCT gives up on some pairs
                        failure = exc
                        break
                    shared = sum(solid.Volume() for solid in common.Solids())
                    if shared > 0.0:
                        volume += shared
                        region.append(common.BoundingBox())
                if failure is not None:
                    break

            if failure is not None:
                # One body pair the kernel could not do makes the whole part
                # pair unanswerable: a partial sum would understate the overlap
                # and read like a verdict.
                problems.append(
                    f"cannot test {names[i]!r} against {names[j]!r}: the "
                    f"intersection failed ({type(failure).__name__}: {failure}). "
                    "Check that pair by eye."
                )
                continue

            # Recorded whether it is a problem or not -- see _INTERFERENCE.
            _INTERFERENCE["|".join(sorted((names[i], names[j])))] = volume
            if volume > tol:
                box = _hull(region)
                problems.append(
                    f"{names[i]!r} and {names[j]!r} share {volume:.2f} mm3 of "
                    f"space, in the region "
                    f"X {box.xmin:.1f}..{box.xmax:.1f}, "
                    f"Y {box.ymin:.1f}..{box.ymax:.1f}, "
                    f"Z {box.zmin:.1f}..{box.zmax:.1f}. "
                    "Parts cannot occupy the same volume; if this pair is a "
                    "press fit, list it in allowed_touching."
                )
    return problems


# --------------------------------------------------------------------------
# 2. The joint between two parts has to stay flat
# --------------------------------------------------------------------------

def mating_face_flat(part, plane_z, tol=PLANE_TOL, name="part",
                     normal_tol=NORMAL_TOL):
    """The face a split part mates on must be flat all the way to its edge.

    Catches a chamfer or fillet on "all edges" biting into the parting line:
    the halves then rest on their remaining flat rings and stand apart by the
    bevel (a 0.6 mm chamfer on each half is a 1.2 mm gap).

    Purely geometric: every face that reaches the plane z == `plane_z` must
    lie in it (the mating face) or leave it at a right angle (a wall). Any
    other angle is a bevel eating the joint. The reported angle is from the
    plane: a vertical wall 90 deg (not reported), a 45 deg chamfer 45, a
    tangent fillet 0. Vertical corner fillets and hole walls are fine.

    `plane_z` is the height of the joint in the part's own coordinates, so Z
    is the axis of the split.

    Two tolerances for two quantities: `tol` is millimetres (how close to
    `plane_z` a face or edge must be to reach the joint, and how thin in Z a
    face must be to lie in it); `normal_tol` is dimensionless (the Z component
    of a unit normal below which the face is upright).

    Every edge of a face in the plane is sampled, since a face can reach the
    joint along several (a shelf round three sides of a pocket); the worst
    edge is reported.

    Known gap: a face crossing the plane without an edge in it (a sloped wall
    or cone continuing through the joint height) is not covered; finding that
    crossing needs sectioning. Split the part at the joint, or check the
    section by eye.

    The faces of all bodies of a part are examined together.

    Returns a list of problem strings.
    """
    # Every body's faces, pooled: the joint need not be on the first body.
    problems = []
    flat_area = 0.0
    seen_faces = 0

    for face in [f for shape in _shapes(part, name) for f in shape.Faces()]:
        box = face.BoundingBox()
        if box.zmin > plane_z + tol or box.zmax < plane_z - tol:
            continue  # nowhere near the joint
        seen_faces += 1

        if box.zlen <= tol:
            # Lies in the plane: this is the mating surface (or a piece of it).
            flat_area += face.Area()
            continue

        # Reaches the plane and leaves it. Sample the normal exactly where it
        # touches -- at the middle of an edge lying in the plane -- because
        # the middle of the face says nothing about the angle at the contact.
        # All such edges, worst one wins.
        worst = None
        for edge in face.Edges():
            ebox = edge.BoundingBox()
            if ebox.zlen > tol or abs(ebox.zmin - plane_z) > tol:
                continue
            point = edge.positionAt(0.5)
            try:
                normal = face.normalAt(point)
            except Exception:
                continue  # cannot sample this one; the others still count
            out_of_plane = abs(normal.z)
            if worst is None or out_of_plane > worst[0]:
                worst = (out_of_plane, point)

        if worst is None or worst[0] <= normal_tol:
            continue

        out_of_plane, point = worst
        # Angle from the plane: acos, not asin. The normal is perpendicular to
        # the face, so a normal fully out of plane (|nz| == 1) is a face lying
        # flat *along* it -- 0 deg, a tangent fillet -- and a normal lying in
        # the plane is an upright wall at 90.
        angle = math.degrees(math.acos(min(1.0, out_of_plane)))
        bite = max(box.zmax - plane_z, plane_z - box.zmin)
        problems.append(
            f"{name}: the mating face at z={plane_z:g} is cut by a "
            f"{face.geomType().lower()} face at "
            f"({point.x:.1f}, {point.y:.1f}) that leaves the plane at "
            f"{angle:.0f} deg and reaches {bite:.2f} mm past it. "
            "The joint is no longer flat: assembled, the halves stand "
            "apart by that much. Chamfer and fillet the other edges, "
            "not this one."
        )

    if seen_faces == 0 or flat_area <= 0.0:
        problems.append(
            f"{name}: nothing lies in the plane z={plane_z:g} -- there is no "
            "flat mating face there at all. Wrong height, or the joint was "
            "modelled away."
        )
    return problems


# --------------------------------------------------------------------------
# 3. Material under a screw head
# --------------------------------------------------------------------------

def material_under_head(part, centre, head_diameter, depth, name="part", angles=24):
    """A screw head (or counterbore) needs material under all of it.

    Catches a screw boss near a rounded corner where part of the head
    footprint hangs over the edge, so the head bears on half a ring.

    Probes the outer rim of the footprint, where a head loses its seat first,
    at several depths from the seating plane down. The clearance hole in the
    middle is not probed.

    **The probe runs along Z, and only along Z.** `centre` is (x, y, z) of the
    middle of the seating face in the part's own coordinates, and `depth` is
    measured down the Z axis from it: positive probes downwards (a head on an
    upward-facing seat), negative upwards (a head seating from below). A
    sideways screw must be checked on a rotated copy of the part; there is no
    axis argument, because silently measuring the wrong direction would be
    worse than no check.

    `head_diameter` is the diameter of what bears on the seat: screw head,
    washer, or counterbore.

    `depth` may not be zero: every probe would then sit on the seating plane,
    which counts as material, and the check would always pass.

    The probe comes from `material_at`, so every body is probed and a part with
    no solid is refused.

    Returns a list of problem strings.
    """
    # Validated before material_at so a bad argument is reported as such on a
    # machine without OpenCASCADE (as in material_at). Nothing is kept; the
    # probe is built from `part` itself below.
    _shapes(part, name)

    try:
        cx, cy, cz = centre
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"material_under_head({name}): centre must be (x, y, z) of the "
            f"seating face, got {centre!r}"
        ) from exc

    if abs(depth) < 1e-9:
        raise ValueError(
            f"material_under_head({name}): depth is {depth!r}. With zero depth "
            "every probe sits on the seating plane itself, which counts as "
            "material, and the check passes for anything. Pass how deep the "
            "material has to run below the seat -- the plate thickness, the "
            "boss height -- or negative for a head seating from below."
        )

    inside = material_at(part, name)
    radius = head_diameter / 2.0
    levels = max(3, int(abs(depth) / 0.5) + 1)
    misses = []

    for i in range(angles):
        theta = 2.0 * math.pi * i / angles
        px = cx + radius * math.cos(theta)
        py = cy + radius * math.sin(theta)
        for k in range(levels):
            # Mid-cell sampling: a probe exactly on the seating plane or the
            # far face would say ON regardless of the material in between.
            pz = cz - depth * (k + 0.5) / levels
            if not inside(px, py, pz):
                misses.append((px, py, pz, math.degrees(theta)))
                break

    if misses:
        px, py, pz, theta = misses[0]
        return [
            f"{name}: no material under the {head_diameter:g} mm head at "
            f"({cx:g}, {cy:g}, {cz:g}) -- {len(misses)} of {angles} points "
            f"around its rim sit over air, the first at "
            f"({px:.1f}, {py:.1f}, {pz:.1f}), {theta:.0f} deg round. "
            f"The head has no seat for the full {abs(depth):g} mm along Z: "
            "move the screw inwards, or grow the boss."
        ]
    return []


# --------------------------------------------------------------------------
# 4. Room for the tool that drives a fastener
# --------------------------------------------------------------------------

def tool_access(obstacles, names, *, origin, direction, diameter, length,
                name="fastener", rings=4, around=16, ignore=()):
    """A straight cylinder from a fastener head must be empty.

    Catches a screw that is modelled and seated but unreachable: a boss in the
    driver's way, a wall 3 mm from the head, a lid that must go on first.

    `origin` is (x, y, z) of the head's seat and `direction` a vector pointing
    the way the tool comes from; it is normalised and need not be Z (unlike
    `material_under_head`). `diameter` is what must be clear (the fattest of
    driver, socket, ratchet head) and `length` how far.

    `obstacles` are the parts that might be in the way, positioned as
    assembled, and `names` their labels, one per object. Parts allowed in the
    path (the one the screw goes through, a part fitted afterwards) go into
    `ignore` by name; an unknown name there is refused, as with
    `allowed_touching`.

    The cylinder is probed, not intersected: `around` points on each of
    `rings` radii, at a level every 0.5 mm along the axis, each asked of every
    obstacle's classifier (`material_at`). That is `rings x around x levels`
    calls per obstacle -- 2624 over a 20 mm reach at the defaults, about 25 ms
    per obstacle -- set by the reach, not the diameter. One cylinder
    intersection is cheaper (~7 ms), but sampling gives how much of the path is
    blocked and where the first blocked point is, which the message reports.

    Known gap: anything thinner than the probe spacing can slip through. Across
    the path (a lid) the spacing is the fixed 0.5 mm axial step; something
    thinner may be found or missed depending on where it sits. Along the path
    (a fin edge-on inside the cylinder) the spacing is `radius / rings`
    outwards (1 mm at the defaults for an 8 mm tool) and `2 pi radius / around`
    around (~1.6 mm on the outer ring); raise those two. The axis has no ring,
    so a rod thinner than `2 x radius / rings` on it is the same gap.

    Returns a list of problem strings, one per part found in the path.
    """
    # Plain Python over every obstacle before `material_at` imports the kernel,
    # so a bad argument is reported as such on a machine without OpenCASCADE.
    # Nothing is kept; the probes are built from the objects below.
    obstacles = list(obstacles)
    for index, obstacle in enumerate(obstacles):
        _shapes(obstacle, f"obstacle #{index}")
    names = list(names)
    if len(names) != len(obstacles):
        raise ValueError(
            f"tool_access({name}) got {len(obstacles)} obstacles but "
            f"{len(names)} names")

    if diameter <= 0 or length <= 0:
        raise ValueError(
            f"tool_access({name}): diameter is {diameter!r} and length is "
            f"{length!r}, and both are sizes of the space the tool needs. With "
            "either at zero or below there is no cylinder to probe and the "
            "check passes for every assembly ever handed to it.")

    if rings <= 0 or around <= 0:
        raise ValueError(
            f"tool_access({name}): rings is {rings!r} and around is "
            f"{around!r}, and they are how densely that cylinder is sampled. "
            "With either at zero or below not one point is probed, so the "
            "check passes for every assembly ever handed to it -- the same "
            "silence a diameter of zero buys. Pass positive counts: the "
            "defaults are rings=4 and around=16.")

    unknown = sorted(set(ignore) - set(names))
    if unknown:
        raise ValueError(
            f"tool_access({name}): ignore names "
            f"{', '.join(repr(x) for x in unknown)}, which is not among the "
            f"obstacles handed in ({', '.join(repr(n) for n in names)}). "
            "A part that is not there is not in the way of anything.")

    ox, oy, oz = origin
    dx, dy, dz = direction
    span = math.sqrt(dx * dx + dy * dy + dz * dz)
    if span == 0:
        raise ValueError(
            f"tool_access({name}): direction is {tuple(direction)!r}, which "
            "names no axis -- a tool goes in ALONG something. Unguarded this "
            "divides by zero deep inside checklib and reports a line number "
            "that has nothing to do with the model.")
    ux, uy, uz = dx / span, dy / span, dz / span

    # Two unit vectors across the axis, to spread the ring points on. The
    # helper is picked away from the axis itself, so the cross product is never
    # the zero vector and the frame never collapses.
    hx, hy, hz = (0.0, 0.0, 1.0) if abs(uz) < 0.9 else (1.0, 0.0, 0.0)
    ax, ay, az = uy * hz - uz * hy, uz * hx - ux * hz, ux * hy - uy * hx
    scale = math.sqrt(ax * ax + ay * ay + az * az)
    ax, ay, az = ax / scale, ay / scale, az / scale
    bx, by, bz = uy * az - uz * ay, uz * ax - ux * az, ux * ay - uy * ax

    radius = diameter / 2.0
    # The axial step is a fixed length, not a share of the radius: an
    # obstruction across the path (a lid) is thin along the axis, and `rings`
    # and `around` do not touch this axis. Half a millimetre is under
    # `minimum_feature()`, so any printable wall is thicker than one step (the
    # two `..._axial_step_...` tests in
    # tests/cadbuild/test_checklib_printability.py).
    levels = max(3, int(length / 0.5) + 1)
    total = levels * rings * around
    problems = []

    for index, label in enumerate(names):
        if label in ignore:
            continue
        inside = material_at(obstacles[index], label)
        hits = 0
        first = None
        for k in range(levels):
            # Mid-cell sampling, as in material_under_head: a point on the seat
            # answers about the part the screw goes into.
            travel = length * (k + 0.5) / levels
            cx, cy, cz = ox + ux * travel, oy + uy * travel, oz + uz * travel
            for ring in range(rings):
                offset = radius * (ring + 1) / rings
                for step in range(around):
                    theta = 2.0 * math.pi * step / around
                    across, along = math.cos(theta), math.sin(theta)
                    px = cx + offset * (ax * across + bx * along)
                    py = cy + offset * (ay * across + by * along)
                    pz = cz + offset * (az * across + bz * along)
                    if inside(px, py, pz):
                        hits += 1
                        if first is None:
                            first = (px, py, pz, travel)
        if first is not None:
            px, py, pz, travel = first
            problems.append(
                f"{name}: {label!r} is in the way of the tool -- {hits} of "
                f"{total} points in the {diameter:g} mm cylinder running "
                f"{length:g} mm from ({ox:g}, {oy:g}, {oz:g}) sit inside it, "
                f"the first {travel:.1f} mm out at "
                f"({px:.1f}, {py:.1f}, {pz:.1f}). Nothing can reach the head "
                "past it: move the fastener, cut the obstruction back, or name "
                "the part in ignore if the tool goes in before that part does."
            )
    return problems


# --------------------------------------------------------------------------
# 5. A mating pair along its degree of freedom
# --------------------------------------------------------------------------

# Every pair swept_clearance has run: how many stops, the tightest gap and the
# stop it was at.
#
# Like _INTERFERENCE: taken as the check goes so cadbuild.metrics can put it in
# metrics.json, and a gap going from 0.40 to 0.05 mm is a pair that grew
# together. Accumulates over the run, keyed by `label`; a second sweep under
# the same label overwrites the first, so a pair swept along two degrees of
# freedom needs a `label=` for each. Across check units the survivor is
# whichever reported last (`_merge_records`). A pair whose every stop the
# kernel refused is absent: "not measured", never "touching".
_CLEARANCE = {}


def recorded_clearance():
    """`{label: {...}}` for every pair swept_clearance has measured so far."""
    # One level deeper than recorded_interference: the values are dicts, and a
    # shallow copy would hand out the build's own records.
    return {label: dict(record) for label, record in _CLEARANCE.items()}


def swept_clearance(moving_positions, fixed, *, names=("moving", "fixed"),
                    min_gap=None, tol=DEFAULT_VOLUME_TOL, label=None):
    """One mating pair, run along its degree of freedom, measured at every stop.

    Catches a lid that fits where it ends up but fouls the rim halfway down,
    or a hinge clear at both ends and not in the middle --
    `pairwise_interference` only sees the assembled position.

    `moving_positions` is the moving part already placed at each stop. For a
    part on a joint the list is `joint.sweep(part, stops=12)`, the travel the
    viewer's slider runs through; for any other motion the model builds it,
    because only it knows the kinematics. Ten to twenty stops is the useful
    range; fewer than two is refused.

    At every stop: the shared volume (an interference is a problem, as in
    pairwise_interference, with the same `tol`) and the minimum distance
    between the solids. With `min_gap`, a closer stop is a problem; without
    it, the gap is only recorded.

    Recorded under `label`: `{"positions": n, "min_gap_mm": x, "at": i}`.
    `recorded_clearance()` reads it back and `cadbuild.metrics` publishes it
    as `assembly.clearance`, so the gap is compared between builds. `label`
    defaults to `"moving|fixed"` from `names` in the given order (unsorted,
    since one of them is the part that moves).

    Cost: a bounding-box reject, then one boolean and one distance per body
    pair per stop, tens of milliseconds each, so eighteen stops is under a
    second against the build ceiling, 300 s by default
    (buildproc.limits.DEFAULT_WALL_SECONDS).

    Returns a list of problem strings.
    """
    moving_name, fixed_name = names
    # The count is checked before any geometry, so it answers on a machine
    # without the kernel.
    positions = list(moving_positions)
    if len(positions) < 2:
        raise ValueError(
            f"swept_clearance({moving_name}|{fixed_name}) got "
            f"{len(positions)} position(s). A sweep is the moving part at "
            "several stops along its travel; one position is the assembly as "
            "assembled, which is what pairwise_interference already checks. "
            "Ten to twenty stops is the useful range.")

    moving = [_shapes(obj, f"{moving_name} at position #{index}")
              for index, obj in enumerate(positions)]
    still = _shapes(fixed, fixed_name)

    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    if label is None:
        label = f"{moving_name}|{fixed_name}"
    fixed_boxes = [body.BoundingBox() for body in still]
    problems = []
    closest = None  # (gap, stop) -- the tightest approach measured so far

    for index, bodies in enumerate(moving):
        shared = 0.0
        gap = None
        failure = None
        for left in bodies:
            left_box = left.BoundingBox()
            for right, right_box in zip(still, fixed_boxes):
                # The reject skips only the boolean: the distance between them
                # is still needed.
                if not _boxes_apart(left_box, right_box, 0.0):
                    try:
                        common = left.intersect(right)
                    except Exception as exc:  # OCCT gives up on some pairs
                        failure = f"{type(exc).__name__}: {exc}"
                        break
                    shared += sum(solid.Volume() for solid in common.Solids())
                try:
                    measure = BRepExtrema_DistShapeShape(left.wrapped,
                                                         right.wrapped)
                except Exception as exc:
                    failure = f"{type(exc).__name__}: {exc}"
                    break
                if not measure.IsDone():
                    failure = "BRepExtrema_DistShapeShape came back not done"
                    break
                distance = measure.Value()
                if gap is None or distance < gap:
                    gap = distance
            if failure is not None:
                break

        if failure is not None:
            # Report the stop and continue: the neighbouring stops are still
            # worth measuring, and one degenerate pair must not end the build.
            problems.append(
                f"cannot measure {moving_name!r} against {fixed_name!r} at "
                f"position {index} of {len(moving)}: the measurement failed "
                f"({failure}). Check this pair by eye.")
            continue

        if shared > tol:
            problems.append(
                f"{moving_name!r} runs into {fixed_name!r} at position "
                f"{index} of {len(moving)}, where they share {shared:.2f} mm3. "
                "Two parts cannot occupy the same volume anywhere along the "
                "travel, not only where they end up.")
        if gap is not None and (closest is None or gap < closest[0]):
            closest = (gap, index)

    if closest is not None:
        # Recorded whether it is a problem or not -- see _CLEARANCE.
        _CLEARANCE[label] = {"positions": len(moving),
                             "min_gap_mm": closest[0], "at": closest[1]}
        if min_gap is not None and closest[0] < min_gap:
            problems.append(
                f"{moving_name!r} comes within {closest[0]:.2f} mm of "
                f"{fixed_name!r} at position {closest[1]} of {len(moving)}, "
                f"closer than the {min_gap:g} mm this pair asked for.")
    return problems


# --------------------------------------------------------------------------
# 6. Downward surface with nothing under it
# --------------------------------------------------------------------------

def unsupported_area(stl_path, max_area_mm2, *, name="part",
                     max_angle_deg=45.0, bed_tol=0.2, max_rays=512):
    """Downward-facing surface with nothing under it, in square millimetres.

    A triangle counts when its normal points below -cos(max_angle_deg), a ray
    dropped from its centroid hits nothing else in the mesh, and it is not on
    the bed (within `bed_tol` of the mesh's lowest point, which the plate
    supports).

    It measures the mesh, not the solid: `stl_path` is the file the gate
    exported, so the orientation is the one the slicer gets. `checks(out_dir)`
    is handed the directory those files are in, each named after its part in
    `parts()`.

    `max_area_mm2` has no default: some unsupported area is normal (a chamfer
    under a rim, a short bridge), and how much this design tolerates is the
    author's decision.

    The number is a floor: only the `max_rays` largest downward triangles are
    cast from. Raise `max_rays` and pay for it.

    The ray drop is plain numpy, not trimesh: every `trimesh.ray` entry point
    needs `rtree` (or `pyembree`), which is not in requirements.txt, so
    `mesh.ray.intersects_any` raises ModuleNotFoundError here (trimesh 4.12.2).
    Instead: a point-in-triangle test in XY plus the plane's height there,
    over every triangle whose XY box contains the centroid.

    Cost: `rays x triangles`, vectorised per ray with an XY box reject, bounded
    by `max_rays`; 512 rays against a 586k-triangle mesh took 1.1 s.

    Returns a list of problem strings.
    """
    # The path is checked before any import, so the refusal works on a machine
    # with neither the kernel nor trimesh (where its test runs).
    path = str(stl_path)
    if not os.path.exists(path):
        raise ValueError(
            f"unsupported_area({name}): there is no mesh at {path!r}. "
            "`checks(out_dir)` is handed the directory the build wrote its "
            "artefacts into, and the mesh of a part is named after the part "
            "in `parts()`: out_dir / (part + '.stl'). A name that is not a "
            "printable, or a path assembled from somewhere else, lands here.")

    # A negative budget can never be met (a part with no overhang measures 0.0,
    # which is not <= -1, and there would be no patch to name). Zero is allowed:
    # "this part tolerates none" is a real decision.
    if max_area_mm2 < 0:
        raise ValueError(
            f"unsupported_area({name}): max_area_mm2 is {max_area_mm2!r}. Area "
            "is never negative, so this budget cannot be met by any part, not "
            "even one with no overhang at all. Pass 0 to tolerate none.")

    import numpy
    import trimesh

    mesh = trimesh.load(path)
    # As in printables.first_layer_area, with `bed_tol` for STL_TOLERANCE: a
    # triangle whose highest vertex is within the band above the part's lowest
    # point is held up by the plate.
    lowest = float(mesh.bounds[0][2])
    on_bed = mesh.triangles[:, :, 2].max(axis=1) - lowest <= bed_tol
    down = mesh.face_normals[:, 2] < -math.cos(math.radians(max_angle_deg))
    candidates = numpy.flatnonzero(down & ~on_bed)
    if candidates.size == 0:
        # A measured zero: nothing steep and downward off the bed.
        return []

    areas = mesh.area_faces
    # Largest first, and only `max_rays` of them (the number is a floor).
    cast = candidates[numpy.argsort(-areas[candidates])][:max_rays]

    triangles = mesh.triangles
    corner = triangles[:, 0]
    edge1 = triangles[:, 1] - corner
    edge2 = triangles[:, 2] - corner
    # XY determinant of the two edges. A triangle standing on edge projects to
    # a line (zero determinant) and can never be under a point; dropping it
    # keeps the division below safe.
    det = edge1[:, 0] * edge2[:, 1] - edge2[:, 0] * edge1[:, 1]
    projects = numpy.abs(det) > 1e-12
    xmin = triangles[:, :, 0].min(axis=1)
    xmax = triangles[:, :, 0].max(axis=1)
    ymin = triangles[:, :, 1].min(axis=1)
    ymax = triangles[:, :, 1].max(axis=1)
    centres = mesh.triangles_center

    total = 0.0
    largest = None  # (area, centroid) of the biggest patch with nothing under it
    for index in cast:
        px, py, pz = (float(v) for v in centres[index])
        near = projects & (xmin <= px) & (xmax >= px) & (ymin <= py) & (ymax >= py)
        # The triangle the ray starts from is not something it can land on.
        near[index] = False
        under = numpy.flatnonzero(near)
        if under.size:
            dx = px - corner[under, 0]
            dy = py - corner[under, 1]
            # Barycentric coordinates of the centroid in each triangle's own XY
            # projection: P = A + u*E1 + v*E2, solved for u and v.
            u = (dx * edge2[under, 1] - dy * edge2[under, 0]) / det[under]
            v = (edge1[under, 0] * dy - edge1[under, 1] * dx) / det[under]
            hit = (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1.0 + 1e-9)
            # The height of each triangle's plane at that XY point. Strictly
            # below, so a coplanar triangle does not count as under it.
            height = corner[under, 2] + u * edge1[under, 2] + v * edge2[under, 2]
            if numpy.any(hit & (height < pz - 1e-6)):
                continue
        area = float(areas[index])
        total += area
        if largest is None or area > largest[0]:
            largest = (area, (px, py, pz))

    if total <= max_area_mm2:
        return []

    if max_area_mm2 > 0:
        share = (f"{total / max_area_mm2:.1f}x the {max_area_mm2:g} mm2 this "
                 "part allows")
    else:
        # A budget of nothing has no ratio to be a multiple of.
        share = "against a budget of nothing"
    patch, (px, py, pz) = largest
    return [
        f"{name}: {total:.1f} mm2 of downward surface has nothing under it, "
        f"{share}. The largest such patch is {patch:.1f} mm2 at "
        f"({px:.1f}, {py:.1f}, {pz:.1f}) -- that is where to look. Turn the "
        "part over, add support, or raise the area this design tolerates and "
        "say why."
    ]


# --------------------------------------------------------------------------
# 7. Walls thinner than the part says they are
# --------------------------------------------------------------------------

# `_material_along`, in mm: how far from a scan line its neighbours run, and how
# near a crossing a sample is probed by itself.
_BESIDE = 1e-4
_NEAR_CROSSING = 1e-3
# Where the neighbours run, sideways and up: a square round the line, turned so
# that none of them stays in a level or upright face the line lies in.
_NEIGHBOURS = ((1.0, 0.37), (-0.37, 1.0), (-1.0, -0.37), (0.37, -1.0))
# The surfaces a line's crossings are taken from: the ones the kernel meets a
# line with exactly. On a long spline it can miss crossings, the same ones on
# every line near by, so nothing about the answer shows it.
_EXACT_SURFACES = {"PLANE", "CYLINDER", "CONE", "SPHERE", "TORUS"}


def _surface(face):
    """`face.geomType()`, also of a face whose outline the kernel fails to
    bound on its surface, as on some faces `shell` leaves: there `geomType`
    raises."""
    from cadquery.occ_impl.shapes import geom_LUT_FACE
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    return geom_LUT_FACE[BRepAdaptor_Surface(face.wrapped, False).GetType()]


def _face_box(face):
    """`(low, high)`: the corners of a box no part of the face is outside of.

    `Add_s` is exact on `_EXACT_SURFACES` and goes by the control points of a
    spline surface, which hold it between them. On any other surface it only
    samples. `AddOptimal_s` boxes an extruded face by its edges, but samples
    the rest too, and half a turned knob came out 1 mm short of its bulge. So a
    revolved face is boxed as the spline surface it converts to, wide but whole,
    and one of any other kind (what `shell` leaves behind a sculpted face, and
    slow to convert) gets a box without end.
    """
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert

    box, surface = Bnd_Box(), _surface(face)
    if surface in _EXACT_SURFACES | {"BSPLINE", "BEZIER"}:
        BRepBndLib.Add_s(face.wrapped, box, False)
    elif surface == "EXTRUSION":
        BRepBndLib.AddOptimal_s(face.wrapped, box, False)
    elif surface == "REVOLUTION":
        BRepBndLib.Add_s(BRepBuilderAPI_NurbsConvert(face.wrapped, True).Shape(),
                         box, False)
    else:
        box.SetWhole()
    corners = box.Get()
    return corners[:3], corners[3:]


def _material_along(solids, inside):
    """`along(x, y, z, dx, dy, step, samples)`: whether each sample of a line
    has material, as a list -- the answer `inside` gives at every one of them,
    from a few probes a line.

    Between two crossings of the solids' faces nothing changes, so a stretch is
    probed at its first and last sample, and a sample near a crossing is probed
    by itself. A stretch whose two ends disagree is probed in full. The crossings
    are those with `_EXACT_SURFACES`: where the line passes the box of a face of
    any other kind, every sample is probed.

    A line that runs along a face or an edge, or grazes a rounding, can touch it
    without the kernel reporting a crossing. So the crossings are taken on four
    lines round this one: where it only touches something they differ, in number
    or in place, and the whole line is probed sample by sample.
    """
    from cadquery.occ_impl.shapes import Compound
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

    exact, sculpted = [], []
    for solid in solids:
        for face in solid.Faces():
            if _surface(face) in _EXACT_SURFACES:
                exact.append(face)
            else:
                sculpted.append(_face_box(face))
    faces = IntCurvesFace_ShapeIntersector()
    faces.Load(Compound.makeCompound(exact).wrapped, 1e-7)

    def passes(start, direction):
        """From where to where the line is inside each sculpted face's box."""
        for low, high in sculpted:
            enters, leaves = -math.inf, math.inf
            for at, along_axis, least, most in zip(start, direction, low, high):
                least, most = least - _NEAR_CROSSING, most + _NEAR_CROSSING
                if along_axis:
                    ends = (least - at) / along_axis, (most - at) / along_axis
                    enters = max(enters, min(ends))
                    leaves = min(leaves, max(ends))
                elif not least <= at <= most:
                    break
            else:
                if enters <= leaves:
                    yield enters, leaves

    def crossings(x, y, z, dx, dy, length):
        faces.Perform(gp_Lin(gp_Pnt(x, y, z), gp_Dir(dx, dy, 0.0)),
                      -1.0, length + 1.0)
        return sorted(faces.WParameter(index)
                      for index in range(1, faces.NbPnt() + 1))

    def along(x, y, z, dx, dy, step, samples):
        def probe(sample):
            t = sample * step
            return inside(x + t * dx, y + t * dy, z)

        def everywhere():
            return [probe(sample) for sample in range(samples)]

        end = samples * step
        beside = []
        for aside, up in _NEIGHBOURS:
            beside.append(crossings(x - dy * aside * _BESIDE,
                                    y + dx * aside * _BESIDE,
                                    z + up * _BESIDE, dx, dy, end))
            if len(beside[-1]) != len(beside[0]):
                return everywhere()
        walls = [(min(places) - _NEAR_CROSSING, max(places) + _NEAR_CROSSING)
                 for places in zip(*beside)]
        if any(high - low > 3.0 * _NEAR_CROSSING for low, high in walls):
            return everywhere()

        walls = sorted([*walls, *passes((x, y, z), (dx, dy, 0.0)), (end, end)])
        filled = []
        for low, high in walls:
            stretch = range(len(filled), min(samples, math.ceil(low / step)))
            if len(stretch) > 2:
                first, last = probe(stretch[0]), probe(stretch[-1])
                filled += ([first] * len(stretch) if first == last
                           else [probe(sample) for sample in stretch])
            else:
                filled += [probe(sample) for sample in stretch]
            while len(filled) < samples and len(filled) * step <= high:
                filled.append(probe(len(filled)))
        return filled

    return along


def thin_walls(part, planes, min_thickness, *, name="part", pitch=None,
               step=None, axes=("x", "y", "xy", "yx")):
    """Walls thinner than `min_thickness`, measured on named sections.

    `planes` are heights in the part's own coordinates; Z is the section
    normal. Named, not swept: the author says where the load-bearing and mating
    walls are (see the note at the top of this module on why there is no
    whole-part sweep).

    On each plane the part is scanned with lines `pitch` apart, sampled `step`
    apart, along four directions (X, Y, the two diagonals). A continuous run of
    points inside material is a wall crossing, and its length is the wall's
    thickness there. `pitch` defaults to `min_thickness`, `step` to
    `min_thickness / 4`. A hand-passed `step` must divide `min_thickness` a
    whole number of times, at least twice: runs are counted in whole steps, so
    an indivisible step shifts the threshold (a wall of exactly the minimum
    reported thin, or a threshold silently under the minimum), and a single
    division can never report anything.

    One-sided error: a wall oblique to a scan axis measures thicker than it
    is, so this misses and never falsely accuses. Four axes bound the worst
    case at ~1.08x. Narrowing `axes` voids that: on `("x", "y")` a 45-degree
    wall measures sqrt(2) times its thickness. Each axis costs a full scan;
    an unknown key raises KeyError.

    A short run counts only if there is material `min_thickness / 2` to
    either side along the wall at its midpoint: every convex corner tapers to
    nothing (the diagonals cut a 20 x 1.6 mm rib's corner into 0.2 mm runs),
    and a corner is short in both directions while a wall is long in one. A
    feature tapering to a sharp point is still reported where it really is
    thinner than the minimum (on a 20 mm gusset at a 0.8 mm minimum: a
    45-degree point is clean, 31 degrees reports 0.60 mm, 8.5 degrees 0.20 mm);
    whether that spike matters is the author's call. A feature thin in every
    direction is missed rather than named.

    One problem string per plane: the thinnest run, where it is, and how many
    runs came out under the threshold.

    `min_thickness` must be positive, or every run passes.

    Cost: `span / pitch` lines per axis per plane, each a few classifier calls
    per wall it crosses (`_material_along`); linear in the number of planes, so
    name the heights that matter.

    Returns a list of problem strings.
    """
    # Before the geometry and the kernel, so it answers on a machine without
    # OpenCASCADE (as in `material_at`).
    if min_thickness <= 0:
        raise ValueError(
            f"thin_walls({name}): min_thickness is {min_thickness!r}. Every "
            "run this can measure is longer than that, so the check would "
            "pass for every part ever handed to it -- which is worse than "
            "having no check, because it reads like one (issue #55). Pass the "
            "thinnest wall this part is allowed to have; "
            "checklib.minimum_feature() is the floor the nozzle sets, and a "
            "wall that carries anything is well above it.")

    # Runs are counted in whole steps, so `step` must divide `min_thickness`.
    # A wall of exactly the minimum is crossed by floor(min / step) samples or
    # one more, compared against `divisions` (the ratio rounded). If it rounds
    # up, a wall of exactly the minimum is named thin (min 0.8, step 0.3
    # reports 0.60 mm); if down, the threshold drops (0.15 measures against
    # 0.75 mm).
    #
    # Comparing integer sample counts against `divisions` also avoids float
    # error: `3 * 0.3 < 0.9` is true in double.
    if step is None:
        # One number, with the step derived from it, so the threshold has a
        # single definition.
        divisions = 4
        step = min_thickness / divisions
    else:
        divisions = round(min_thickness / step) if step > 0 else 0
        if divisions < 1 or abs(divisions * step - min_thickness) > 1e-9:
            raise ValueError(
                f"thin_walls({name}): step is {step!r}, which does not divide "
                f"min_thickness {min_thickness!r} a whole number of times. A "
                "run is measured in whole steps, so an indivisible step moves "
                "the threshold off the number you named, one way or the other: "
                "0.3 at a 0.8 minimum measures a wall of exactly 0.8 mm as "
                "0.60 mm and calls it thin -- the false red this check promises "
                "never to give -- while 0.15 lowers the threshold to 0.75 mm "
                f"and misses everything between. Pass a divisor of "
                f"{min_thickness!r} (the default, min_thickness / 4, is one), "
                "or leave it out.")
        # A single division divides cleanly but measures nothing: no run can be
        # shorter than one step, so every part would pass.
        if divisions == 1:
            raise ValueError(
                f"thin_walls({name}): step is {step!r}, the whole of "
                f"min_thickness {min_thickness!r}. A run is counted in whole "
                "steps, so nothing can come out under one step and this check "
                "would pass every part ever handed to it -- which is worse "
                "than having no check, because it reads like one. Pass a step "
                "that divides the minimum at least twice: min_thickness / 4 is "
                "the default, or leave step out.")

    # A string iterates by character, and both characters of "xy" are keys, so
    # `axes="xy"` would silently scan X and Y and the worst case would go from
    # 1.08x to 1.41x. Same shape as the `allowed_touching=("body", "lid")`
    # mistake `name_pairs` refuses.
    if isinstance(axes, str):
        raise ValueError(
            f"thin_walls({name}): axes is the string {axes!r}, which iterates "
            f"by character -- it asks for the axes {tuple(axes)!r}. Pass a "
            f"tuple of axis names: axes=({axes!r},).")

    shapes = _shapes(part, name)
    if pitch is None:
        pitch = min_thickness

    # One classifier for the whole call, however many planes and axes.
    inside = material_at(part, name)
    material_on_line = _material_along(
        [solid for shape in shapes for solid in shape.Solids()], inside)
    # The extent to scan, over every body (see `_hull`).
    box = _hull([shape.BoundingBox() for shape in shapes])
    diagonal = math.sqrt(0.5)
    directions = {"x": (1.0, 0.0), "y": (0.0, 1.0),
                  "xy": (diagonal, diagonal), "yx": (diagonal, -diagonal)}
    corners = [(box.xmin, box.ymin), (box.xmin, box.ymax),
               (box.xmax, box.ymin), (box.xmax, box.ymax)]
    reach = min_thickness / 2.0

    problems = []
    for plane_z in planes:
        thin = []  # (length, x, y) for every run that is a wall and too thin
        seen_material = False

        for axis in axes:
            dx, dy = directions[axis]
            # Lines run along (dx, dy) and are laid out along the
            # perpendicular, which is also "sideways along the wall" below.
            sx, sy = -dy, dx
            along = [x * dx + y * dy for x, y in corners]
            across = [x * sx + y * sy for x, y in corners]
            tmin, tmax = min(along), max(along)
            smin, smax = min(across), max(across)
            samples = int((tmax - tmin) / step) + 1

            for line in range(int((smax - smin) / pitch) + 1):
                s = smin + line * pitch
                run = 0
                filled = material_on_line(
                    tmin * dx + s * sx, tmin * dy + s * sy, plane_z,
                    dx, dy, step, samples)
                # One pass past the end: the sentinel closes a run that reaches
                # the far side of the extent.
                for sample in range(samples + 1):
                    if sample < samples and filled[sample]:
                        run += 1
                        seen_material = True
                        continue
                    if run and run < divisions:
                        # The middle of the run, which is where the wall is.
                        middle = tmin + (sample - 1 - (run - 1) / 2.0) * step
                        mx = middle * dx + s * sx
                        my = middle * dy + s * sy
                        if (inside(mx + sx * reach, my + sy * reach, plane_z)
                                and inside(mx - sx * reach, my - sy * reach,
                                           plane_z)):
                            thin.append((run * step, mx, my))
                    run = 0

        if not seen_material:
            problems.append(
                f"{name}: nothing lies in the plane z={plane_z:g} -- the scan "
                "found no material anywhere in it, so there is no wall there "
                "to measure. Wrong height, or the part is modelled somewhere "
                "else.")
            continue

        if thin:
            length, mx, my = min(thin)
            problems.append(
                f"{name}: the thinnest wall in the plane z={plane_z:g} "
                f"measures {length:.2f} mm, at ({mx:.1f}, {my:.1f}, "
                f"{plane_z:g}) -- under the {min_thickness:g} mm this part "
                f"asked for, and {len(thin)} of the scan runs there came out "
                "under it. Thicken the wall, or say the smaller number here "
                "if the part is meant to be that thin.")
    return problems


# --------------------------------------------------------------------------
# 8. How far the model is from a scan of the real thing
# --------------------------------------------------------------------------
#
# The methods behind `deviation`'s spots, normal limit and sides, by the
# short names the docstrings below cite them by:
#
#   [Zhang 1994] Z. Zhang. Iterative point matching for registration of
#     free-form curves and surfaces. IJCV 13(2), 119-152.
#   [Rusinkiewicz & Levoy 2001] S. Rusinkiewicz, M. Levoy. Efficient variants
#     of the ICP algorithm. 3DIM 2001, 145-152.
#   [Jacobson et al. 2013] A. Jacobson, L. Kavan, O. Sorkine-Hornung. Robust
#     inside-outside segmentation using generalized winding numbers. ACM TOG
#     32(4).
#   [Gower & Ross 1969] J. C. Gower, G. J. S. Ross. Minimum spanning trees and
#     single linkage cluster analysis. Applied Statistics 18(1), 54-64.
#   [Tarjan 1975] R. E. Tarjan. Efficiency of a good but not linear set union
#     algorithm. JACM 22(2), 215-225.

# The three bands of a deviation map: catalogue-key suffix, colour, meaning.
# The colours are the metrology convention: blue where the real thing has less
# material than the model, red where it has more, green within tolerance.
#
# One band per catalogue entry, because an entry is one colour (views.py writes
# `node["color"]` onto the whole leaf); a per-vertex colour has nowhere to live
# between here and the viewer.
_DEVIATION_BANDS = (
    ("inside", "#2f6fd0", "scan inside the model: the model is thicker here"),
    ("within", "#3aa65b", "scan within tolerance of the model"),
    ("outside", "#d1432f", "scan outside the model: the model is missing material"),
)

# The angular tolerance the model is tessellated at, in radians. The millimetre
# argument of `Shape.tessellate` cannot be relied on: cadquery asks OCCT for a
# relative deflection (`BRepMesh_IncrementalMesh(..., isRelative=True)`), so the
# figure only binds below a threshold that moves with the part (radius-50
# sphere at this angle: 0.2, 0.02 and 0.002 mm all gave 8 002 facets and
# 0.108 mm sag; 0.0002 mm gave 50 424 facets and 0.017 mm). The angle means
# the same on every part.
#
# Sag (0.22 * R * angle^2; see `deviation`) affects the answer; facet count,
# going as the inverse square, affects the time. Same value as
# artifacts.STL_ANGULAR_TOLERANCE.
_TESSELLATION_ANGLE = 0.1

# How far a facet may reach from its own centre, as a fraction of the model's
# bounding-box diagonal, so the facet count is size-independent.
#
# It trades time against memory only; results were identical to six decimals
# across the values tried. `_signed_distance` excludes on each facet's own
# radius, so this only changes how many candidates the ball query returns
# before exclusion. An 80 mm panel vs its 326 644-vertex scan: 169 k facets and
# 33 s at 1/100, 527 k and 16 to 24 s here, 1.15 million and 20 s at 1/300.
_FACET_PER_DIAGONAL = 200

# How many candidate rows -- (point, facet) pairs -- are held at once. The rows
# are the memory, not the meshes, and a budget in points bounds nothing (20 000
# points against a model with 70 mm facets was an OOM kill). ~70 bytes per row,
# so under 100 MB, leaving the build's 6 GiB address space (buildproc.limits)
# to the kernel's mappings. Three million rows measured no faster.
_DEVIATION_ROWS = 1_000_000

# The same for one pass of `_signed_distance`, whose rows go through many small
# steps: arrays this size are reused from one step to the next instead of being
# asked of the system each time. Its passes are too short to be worth starting
# threads for.
_NEAREST_ROWS = 200_000

# What rounding may cost a facet's bound in `_signed_distance`, in mm: far above
# the arithmetic's error at the size of a printed part, far below anything that
# would keep a facet for nothing.
_BOUND_SLACK = 1e-6

# A ceiling on the bisection below, not a target: longest-edge bisection
# terminates on its own (17 rounds at worst, measured); this stops a
# pathological facet looping. Hitting it costs speed, not correctness: the
# search radius is read off the facets that came out.
_BISECTION_ROUNDS = 64

# The first number of nearest facets `_facing_distance` asks for; a point the
# answer does not settle is asked again with four times as many.
_FACING_FIRST = 32

# The direction `_winding` casts its rays in. Its components are 1, sqrt(2),
# sqrt(5): no ratio of them is rational, so a ray from a point of an
# axis-aligned model or scan does not run along a face or through a row of
# shared edges, where one crossing could count twice or not at all.
_RAY = (1.0, 1.4142135623730951, 2.23606797749979)

# The spots of `deviation`. Fewer vertices than this is noise, dropped and
# counted; a spot is a "feature" at this area (mm2), this many vertices and
# this depth in tolerances, all three, and "texture" short of any. The bridge
# across a gap in the scan, by default, is this many median scan edges.
_SPOT_VERTICES = 5
_FEATURE_AREA = 4.0
_FEATURE_VERTICES = 25
_FEATURE_DEPTH = 2.0
_BRIDGE_EDGES = 3.0


def _reach(soup):
    """How far each facet's rim lies from its own centre.

    The radius in `_signed_distance`'s exclusion argument. Taken at the
    vertices, since a triangle's farthest point from any fixed point is a
    corner.
    """
    import numpy
    squares = soup - soup.mean(axis=1)[:, None, :]
    squares *= squares
    # Added up by column: `numpy.linalg.norm` reduces an axis of three numbers
    # at a time, which is most of what a large soup costs.
    return numpy.sqrt((squares[..., 0] + squares[..., 1] + squares[..., 2])
                      .max(axis=1))


def _bisected(soup, limit):
    """The same surface again, with no facet reaching further than `limit`.

    Split at the midpoint of the longest edge, two ways, rather than four ways
    (`trimesh.remesh.subdivide_to_size`): a tessellated fillet arrives as
    slivers (34 x 0.4 mm), and the four-way split narrows them too, producing
    3.8 M facets against 346 k here on one bracket and a five times slower
    search.

    The result is a triangle soup with T-junctions, which is fine: it covers
    the same surface, and is only asked point-to-facet distances and facet
    orientation.

    Finished facets are set aside rather than carried round the loop, which is
    what makes this fit in a build: carrying them re-measured and re-copied the
    largest array every round. On the bracket `deviation` quotes, 2 078 122
    facets come out in 0.7 s and 0.74 GiB; carrying them exceeded 4 GiB.
    """
    import numpy
    settled = []
    for _ in range(_BISECTION_ROUNDS):
        wide = _reach(soup) > limit
        if not wide.any():
            break
        settled.append(soup[~wide])
        big = soup[wide]
        sides = numpy.stack([big[:, 1] - big[:, 0], big[:, 2] - big[:, 1],
                             big[:, 0] - big[:, 2]], axis=1)
        longest = numpy.linalg.norm(sides, axis=2).argmax(axis=1)
        # Turned so that the edge to split is the one from corner 0 to corner 1,
        # whichever of the three it was.
        turned = big[numpy.arange(len(big))[:, None],
                     (numpy.arange(3) + longest[:, None]) % 3]
        middle = (turned[:, 0] + turned[:, 1]) / 2.0
        soup = numpy.concatenate([
            numpy.stack([turned[:, 0], middle, turned[:, 2]], axis=1),
            numpy.stack([middle, turned[:, 1], turned[:, 2]], axis=1)])
    settled.append(soup)
    return numpy.concatenate(settled)


def _tessellated(shape, tolerance):
    """One shape's facets, meshed here rather than taken off whatever it carries.

    `Shape.mesh` remeshes only when `BRepTools.Triangulation_s(shape, tol)` says
    there is no triangulation at that linear tolerance, so an already-meshed
    shape (by an earlier STL export, or a `@cache` builder's shared object)
    returns its old mesh and ignores the angle asked for (radius-50 sphere:
    8 002 facets instead of 201 558).

    So the triangulation is cleaned before (so the answer is this call's own)
    and after (so the next BoundingBox() is not our mesh's box, as
    `geometry.drop_mesh` does).
    """
    from OCP.BRepTools import BRepTools

    BRepTools.Clean_s(shape.wrapped)
    try:
        # The linear argument is a fraction of the face's size, not a length
        # (see _TESSELLATION_ANGLE); at the bands a printed part is judged by
        # the angle decides, and the linear one starts to bind under ~0.01 mm.
        # The angle is fixed here so every reading in a build comes off the
        # same triangulation.
        return shape.tessellate(tolerance / 5.0, _TESSELLATION_ANGLE)
    finally:
        BRepTools.Clean_s(shape.wrapped)


def _model_soup(model, tolerance, where):
    """Every body's tessellation as one (n, 3, 3) triangle soup.

    Normals point away from the material: `Shape.tessellate` reverses the
    winding of a reversed face (the mesh's signed volume matches
    `Shape.Volume()` to three decimals on a shell, a fillet and a holed part,
    cadquery 2.8.0). The facets of one body share their edges' vertices to the
    bit, so the soup is closed: welded by exact coordinates, every edge of a
    box, a holed box, a filleted box and a plate with a chamfer has its two
    facets running it opposite ways (cadquery 2.8.0; on a sphere only the
    zero-area facets at its poles leave two edges unpaired).
    """
    import numpy
    return numpy.concatenate([
        numpy.array([(v.x, v.y, v.z) for v in vertices], dtype=float)[
            numpy.array(faces, dtype=numpy.int64)]
        for vertices, faces in (_tessellated(shape, tolerance)
                                for shape in _shapes(model, where))])


def _facets(model, tolerance, facet, where):
    """The model's surface as a triangle soup, ready to be searched.

    `(soup, normals, tree, reach)`: the facets as an (n, 3, 3) array, their unit
    normals, a KD-tree over their centres and each facet's own radius. Every
    body is included, and the normals point away from the material
    (`_model_soup`).
    """
    return _searchable(_model_soup(model, tolerance, where), facet)


def _searchable(soup, facet):
    """`_facets` for any triangle soup: bisected to `facet`, then indexed.

    Zero-area facets (OCCT leaves some at the poles of a revolved face) are
    dropped: no normal for a sign, no surface to be nearest to.
    """
    import numpy
    from scipy.spatial import cKDTree

    if facet is None:
        corners = soup.reshape(-1, 3)
        facet = float(numpy.linalg.norm(
            corners.max(axis=0) - corners.min(axis=0))) / _FACET_PER_DIAGONAL
    soup = _bisected(soup, facet)

    cross = numpy.cross(soup[:, 1] - soup[:, 0], soup[:, 2] - soup[:, 0])
    twice_area = numpy.linalg.norm(cross, axis=1)
    real = twice_area > 0.0
    soup, cross, twice_area = soup[real], cross[real], twice_area[real]
    return (soup, cross / twice_area[:, None], cKDTree(soup.mean(axis=1)),
            _reach(soup))


def _passes(counts, budget):
    """The runs of points to measure one at a time, each at most `budget` rows.

    A point that brings more rows than the budget on its own is a run of one: the
    budget is what the passes are SIZED by, not a ceiling this could honour by
    splitting a point in half.
    """
    import numpy
    carried = numpy.concatenate(([0], numpy.cumsum(counts)))
    start = 0
    while start < len(counts):
        stop = max(start + 1, int(numpy.searchsorted(
            carried, carried[start] + budget, side="right")) - 1)
        yield start, stop
        start = stop


def _signed_distance(points, soup, normals, tree, reach):
    """Each point's distance to the nearest facet, signed by that facet's normal.

    `(distance, facet)`: the signed distances and the index of the facet each
    was measured to.

    Exact, by one inequality per facet: every point of facet `j` lies in its
    plane within `reach[j]` of its centre `c`, so nothing on it is nearer to `p`
    than the disc round `c` of that radius: `|p - q|^2 >= h^2 + max(0, s -
    reach[j])^2`, `h` being how far `p` is off the plane and `s` how far from
    `c` along it. A facet whose disc is further than `bound` has nothing closer,
    where `bound` is the exact distance to the facet with the nearest centre.
    Every kept facet is measured with `trimesh.triangles.closest_point`.

    The disc and not the ball of the same radius: over a flat stretch of the
    model a point off the surface is as near to the ball of every facet around
    as to the one under it. The ball query comes first and takes the widest
    radius for all, the one scipy offers.

    Written out because `rtree`, `pyembree` and `embreex` are absent from the
    image, so `trimesh.proximity.signed_distance` and
    `ProximityQuery.on_surface` raise ModuleNotFoundError, and
    `closest_point_naive` is brute force (36.9 s for 41 k points against
    5 120 facets). A KD-tree over surface samples was off by 40-450 um on a
    2 mm wall even at k=16, the size of the band being measured.

    Passes are sized by candidate rows, not points: one row per (point, facet)
    pair is held, and the rows per point depend on where it sits.
    `query_ball_point(..., return_length=True)` counts rows without building
    them.

    The sign is the nearest facet's. A point nearest an edge or corner can lie
    exactly in that facet's plane; the dot product is then zero and the sign
    positive, and the magnitude (what the report quotes) is unaffected.
    """
    import numpy
    import trimesh

    centres = soup.mean(axis=1)
    nearest = tree.query(points, workers=-1)[1]
    bound = numpy.linalg.norm(
        points - trimesh.triangles.closest_point(soup[nearest], points), axis=1)
    ball = bound + float(reach.max())
    counts = tree.query_ball_point(points, ball, workers=-1, return_length=True)

    out = numpy.empty(len(points))
    facet = numpy.empty(len(points), dtype=numpy.int64)
    for start, stop in _passes(counts, _NEAREST_ROWS):
        here, wide = points[start:stop], counts[start:stop]
        groups = tree.query_ball_point(here, ball[start:stop],
                                       return_sorted=False)
        candidates = numpy.fromiter((j for g in groups for j in g), numpy.int64,
                                    int(wide.sum()))
        owner = numpy.repeat(numpy.arange(len(here)), wide)
        offset = here[owner] - centres[candidates]
        height = numpy.einsum("ij,ij->i", offset, normals[candidates]) ** 2
        aside = numpy.sqrt(numpy.maximum(
            numpy.einsum("ij,ij->i", offset, offset) - height, 0.0))
        beyond = numpy.maximum(aside - reach[candidates], 0.0)
        near = height + beyond ** 2 <= (
            (bound[start:stop] + _BOUND_SLACK) ** 2)[owner]
        candidates, owner = candidates[near], owner[near]
        away = here[owner] - trimesh.triangles.closest_point(soup[candidates],
                                                             here[owner])
        span = numpy.linalg.norm(away, axis=1)
        # Ordered by point then distance, so the first row of each point's run
        # is its nearest facet. Every point has a run: the facet `bound` was
        # measured against passes the test by construction.
        order = numpy.lexsort((span, owner))
        kept = numpy.bincount(owner, minlength=len(here))
        best = order[numpy.concatenate(([0], numpy.cumsum(kept)[:-1]))]
        out[start:stop] = numpy.copysign(
            span[best],
            numpy.einsum("ij,ij->i", away[best], normals[candidates[best]]))
        facet[start:stop] = candidates[best]
    return out, facet


def _facing_distance(points, along, cos_limit, radius, soup, normals, tree, reach):
    """Each point's signed distance to the nearest facet facing its own way.

    A facet faces a point's way when the angle between its normal and the
    point's normal `along` is within the limit (`cos_limit`, its cosine):
    compatible normals in point matching [Zhang 1994], [Rusinkiewicz & Levoy
    2001]. NaN where no such facet comes within `radius`.

    Exact, by the inequality `_signed_distance` rests on, read off the facets
    the tree returns nearest by centre: every facet not returned has its
    centre at least as far as the last one returned, so nothing beyond it can
    be nearer than that minus the widest reach. A point that bound does not
    settle is asked again with four times as many facets. A ball query of the
    whole `radius` would hold every facet within it for an answer usually a
    few facets away.
    """
    import numpy
    import trimesh

    widest = float(reach.max())
    out = numpy.full(len(points), numpy.nan)
    pending, ask = numpy.arange(len(points)), _FACING_FIRST
    while pending.size:
        ask = min(ask, len(soup))
        undecided = []
        step = max(1, _DEVIATION_ROWS // ask)
        for start in range(0, pending.size, step):
            ids = pending[start:start + step]
            gap, near = tree.query(points[ids], k=ask,
                                   distance_upper_bound=radius + widest, workers=-1)
            gap, near = gap.reshape(len(ids), -1), near.reshape(len(ids), -1)
            # The tree pads a short answer with index len(soup) and gap inf.
            seen = near < len(soup)
            near = numpy.where(seen, near, 0)
            agree = seen & (numpy.einsum("ij,ikj->ik", along[ids],
                                         normals[near]) >= cos_limit)
            # The nearest agreeing centre bounds the answer from above, so a
            # facet whose rim cannot come that close is not measured.
            bound = numpy.where(agree, gap, numpy.inf).min(axis=1)
            agree &= gap - reach[near] <= bound[:, None]
            owner, column = numpy.nonzero(agree)
            facet = near[owner, column]
            here = points[ids][owner]
            away = here - trimesh.triangles.closest_point(soup[facet], here)
            span = numpy.linalg.norm(away, axis=1)
            best = numpy.full(len(ids), numpy.inf)
            signed = numpy.full(len(ids), numpy.nan)
            if owner.size:
                order = numpy.lexsort((span, owner))
                first = order[numpy.unique(owner[order], return_index=True)[1]]
                best[owner[first]] = span[first]
                signed[owner[first]] = numpy.copysign(span[first], numpy.einsum(
                    "ij,ij->i", away[first], normals[facet[first]]))
            last = gap[:, -1]
            settled = ((~seen[:, -1]) | (ask == len(soup))
                       | (best <= last - widest) | (last - widest > radius))
            out[ids[settled & (best <= radius)]] = signed[settled & (best <= radius)]
            undecided.append(ids[~settled])
        pending = numpy.concatenate(undecided)
        ask *= 4
    return out


def _winding(points, soup, normals):
    """How many times the model's surface winds round each point.

    1 inside a body, 0 outside, 2 where two bodies overlap. Counted along one
    ray from each point: +1 for each facet it leaves the material through, -1
    for each it enters through. For a closed surface that sum is the winding
    number, which the generalized winding number of [Jacobson et al. 2013]
    equals there; the ray needs no solid angle per facet, only the facets
    along it, which a tree over the facets projected across the ray finds.
    The soup's T-junctions do not matter: its facets cover the surface once.
    """
    import numpy
    from scipy.spatial import cKDTree

    ray = numpy.array(_RAY) / numpy.linalg.norm(_RAY)
    across = numpy.cross(ray, (1.0, 0.0, 0.0))
    across /= numpy.linalg.norm(across)
    plane = numpy.stack([across, numpy.cross(ray, across)], axis=1)
    flat, height = soup @ plane, soup @ ray
    middle = flat.mean(axis=1)
    widest = float(numpy.linalg.norm(flat - middle[:, None], axis=2).max())
    tree = cKDTree(middle)
    foot, level = points @ plane, points @ ray
    counts = tree.query_ball_point(foot, widest, workers=-1, return_length=True)

    def twice_area(a, b, q):
        return ((b[:, 0] - a[:, 0]) * (q[:, 1] - a[:, 1])
                - (b[:, 1] - a[:, 1]) * (q[:, 0] - a[:, 0]))

    turns = numpy.zeros(len(points))
    for start, stop in _passes(counts, _DEVIATION_ROWS):
        groups = tree.query_ball_point(foot[start:stop], widest, workers=-1,
                                       return_sorted=False)
        facet = numpy.fromiter((j for g in groups for j in g), numpy.int64,
                               int(counts[start:stop].sum()))
        owner = numpy.repeat(numpy.arange(stop - start), counts[start:stop])
        q, corner = foot[start:stop][owner], flat[facet]
        # Each corner's weight is the area q makes with the opposite side;
        # all of one sign puts q inside the facet's shadow.
        weight = numpy.stack([twice_area(corner[:, 1], corner[:, 2], q),
                              twice_area(corner[:, 2], corner[:, 0], q),
                              twice_area(corner[:, 0], corner[:, 1], q)], axis=1)
        whole = weight.sum(axis=1)
        inside = (whole != 0) & ((weight >= 0).all(axis=1) | (weight <= 0).all(axis=1))
        with numpy.errstate(invalid="ignore", divide="ignore"):
            hit = (weight * height[facet]).sum(axis=1) / whole
        ahead = inside & (hit > level[start:stop][owner])
        turns[start:stop] = numpy.bincount(
            owner[ahead], weights=numpy.sign(normals[facet[ahead]] @ ray),
            minlength=stop - start)
    return turns


def _wound_alike(faces, count):
    """The scan's faces turned so that every two neighbours agree on winding.

    Two faces sharing an edge agree when they run it in opposite directions.
    Each connected piece is walked breadth first from one face, and a face is
    turned when it disagrees with the face it was reached from: the traversal
    of `trimesh.repair.fix_winding`, which needs networkx, absent from the
    image. A piece then keeps whichever orientation leaves more of its faces
    as the scanner wound them. An edge of three or more faces joins nothing.
    """
    import numpy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order, connected_components

    tail, head = faces.reshape(-1), faces[:, [1, 2, 0]].reshape(-1)
    key = numpy.minimum(tail, head) * count + numpy.maximum(tail, head)
    order = numpy.argsort(key, kind="stable")
    _, begin, run = numpy.unique(key[order], return_index=True, return_counts=True)
    first = order[begin[run == 2]]
    second = order[begin[run == 2] + 1]
    one, other = first // 3, second // 3
    disagree = (tail[first] < head[first]) == (tail[second] < head[second])

    n = len(faces)
    pieces, piece = connected_components(coo_matrix(
        (numpy.ones(len(one)), (one, other)), shape=(n, n)), directed=False)
    seeds = numpy.unique(piece, return_index=True)[1]
    # One extra node joined to a face of every piece, so one traversal from
    # it reaches the whole scan.
    _, up = breadth_first_order(coo_matrix(
        (numpy.ones(len(one) + pieces),
         (numpy.concatenate([one, numpy.full(pieces, n)]),
          numpy.concatenate([other, seeds]))), shape=(n + 1, n + 1)),
        n, directed=False, return_predecessors=True)
    up[n] = n
    pair = numpy.minimum(one, other) * (n + 1) + numpy.maximum(one, other)
    by_pair = numpy.argsort(pair, kind="stable")
    asked = numpy.minimum(up[:n], numpy.arange(n)) * (n + 1) + numpy.maximum(
        up[:n], numpy.arange(n))
    found = by_pair[numpy.minimum(numpy.searchsorted(pair[by_pair], asked),
                                  len(pair) - 1)] if len(pair) else None
    turned = numpy.zeros(n + 1, dtype=bool)
    if found is not None:
        turned[:n] = (up[:n] != n) & disagree[found]
    # Each face's turn is the parity of the disagreements on its way back to
    # the extra node, summed by pointer jumping: twice as far each round.
    while (up != n).any():
        turned ^= turned[up]
        up = up[up]
    turned = turned[:n]
    turned ^= (numpy.bincount(piece, weights=turned.astype(float), minlength=pieces)
               > numpy.bincount(piece, minlength=pieces) / 2.0)[piece]
    out = faces.copy()
    out[turned] = out[turned][:, ::-1]
    return out


def _vertex_normals(vertices, faces):
    """Each vertex's normal: the normals of its faces, weighted by their areas.

    NaN at a vertex no face with an area touches.
    """
    import numpy
    corners = vertices[faces]
    cross = numpy.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    summed = numpy.stack([
        numpy.bincount(faces.reshape(-1), weights=numpy.repeat(cross[:, axis], 3),
                       minlength=len(vertices))
        for axis in range(3)], axis=1)
    with numpy.errstate(invalid="ignore", divide="ignore"):
        return summed / numpy.linalg.norm(summed, axis=1)[:, None]


def _spots(members, sign, vertices, edges, at_point, weight, tolerance, bridge):
    """The spots a set of vertices off the same way (`sign`) makes, most volume first.

    `(spots, dropped)`: a dict per spot of `_SPOT_VERTICES` or more, and how
    many groups were smaller. Two vertices share a spot when a chain of scan
    edges and of gaps no longer than `bridge` joins them: single linkage cut
    at `bridge` [Gower & Ross 1969], its groups the connected components of
    those links, the partition union-find builds [Tarjan 1975]. A vertex
    beyond can sit within tolerance of a facet facing another way; it adds no
    volume rather than a negative one.
    """
    import numpy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree

    if members.size == 0:
        return [], 0
    local = numpy.full(len(vertices), -1)
    local[members] = numpy.arange(members.size)
    ends = local[edges]
    links = numpy.concatenate([
        ends[(ends >= 0).all(axis=1)],
        cKDTree(vertices[members]).query_pairs(bridge, output_type="ndarray")])
    _, label = connected_components(coo_matrix(
        (numpy.ones(len(links)), (links[:, 0], links[:, 1])),
        shape=(members.size, members.size)), directed=False)
    size = numpy.bincount(label)
    spots = []
    for group in numpy.split(numpy.argsort(label, kind="stable"),
                             numpy.cumsum(size)[:-1]):
        if group.size < _SPOT_VERTICES:
            continue
        at = members[group]
        off, area, where = at_point[at], weight[at], vertices[at]
        total = float(area.sum())
        depth = _weighted_median(numpy.abs(off), area)
        worst = int(numpy.abs(off).argmax())
        spots.append({
            "sign": sign,
            "nature": ("feature" if total >= _FEATURE_AREA
                       and at.size >= _FEATURE_VERTICES
                       and depth >= _FEATURE_DEPTH * tolerance else "texture"),
            "vertices": int(at.size),
            "area": total,
            "volume": float((numpy.maximum(numpy.abs(off) - tolerance, 0.0)
                             * area).sum()),
            "depth": depth,
            "mean": float((off * area).sum() / total),
            "extreme": float(off[worst]),
            "extreme_at": where[worst].tolist(),
            "centroid": (area @ where / total).tolist(),
            "box": [where.min(axis=0).tolist(), where.max(axis=0).tolist()],
        })
    spots.sort(key=lambda spot: -spot["volume"])
    return spots, int((size < _SPOT_VERTICES).sum())


def _weighted_median(values, weight):
    """The value half the SURFACE is under, rather than half the points.

    A scan is denser where the scanner spent longer, so a median over vertices is
    a median over the scanner's attention and not over the part.
    """
    import numpy
    order = numpy.argsort(values)
    carried = numpy.cumsum(weight[order])
    return float(values[order][
        min(int(numpy.searchsorted(carried, carried[-1] / 2.0)), len(order) - 1)])


def _bands(name, vertices, faces, area, at_point, tolerance):
    """The scan cut into the three colour bands, one catalogue entry each."""
    import numpy
    import trimesh

    corners = at_point[faces]
    worst = numpy.take_along_axis(
        corners, numpy.abs(corners).argmax(axis=1)[:, None], axis=1)[:, 0]
    bands = {}
    for (suffix, colour, phrase), belongs in zip(
            _DEVIATION_BANDS,
            (worst < -tolerance, numpy.abs(worst) <= tolerance, worst > tolerance)):
        picked = numpy.flatnonzero(belongs)
        if picked.size == 0:
            continue
        # Renumbered onto the vertices this band uses, or every band's leaf
        # would widen the scene's bounding box to the whole scan
        # (views._widen_bb).
        used, renumbered = numpy.unique(faces[picked], return_inverse=True)
        # `"mock"` spelled out: this module imports no first-party name (see
        # `_shapes`). A test ties the literal to `parts.KIND_MOCK`.
        bands[f"{name}_{suffix}"] = {
            "mesh": trimesh.Trimesh(vertices=vertices[used],
                                    faces=renumbered.reshape(-1, 3),
                                    process=False),
            "kind": "mock",
            "color": colour,
            "note": f"{phrase}, {area[picked].sum() / area.sum():.0%} of the area",
        }
    return bands


def _scan_edges(vertices, faces):
    """The scan's edges, each once, as (n, 2) vertex pairs."""
    import numpy
    pairs = numpy.sort(faces[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    keys = numpy.unique(pairs[:, 0] * len(vertices) + pairs[:, 1])
    return numpy.stack([keys // len(vertices), keys % len(vertices)], axis=1)


def deviation(scan, model, tolerance, *, name="deviation", thresholds=None,
              normal_limit_deg=None, search_mm=None, clusters=10, bridge_mm=None):
    """How far a scan of the real part is from the model, in colour and in figures.

        @cache
        def measured():
            scan = trimesh.load("ref/scan.stl", force="mesh")
            return checklib.deviation(scan, bracket(), tolerance=0.1)

        def parts():
            bands, _ = measured()
            return {"bracket": {"shape": bracket(), "kind": "printable"}, **bands}

        def views():
            return [{"id": "assembled", "parts": ["bracket"]},
                    {"id": "deviation", "parts": list(measured()[0])}]

    Behind a builder, not at module level: each check worker imports the model
    afresh (`checkunits._work`), so a module-level measurement would run in
    every one.

    One entry per colour band, keyed `<name>_inside`, `<name>_within`,
    `<name>_outside`; an empty band is absent, so iterate `bands` rather than
    spelling the keys out. Each is a `mock` carrying a piece of the scan's own
    mesh and an explicit colour, which overrides a mock's grey
    (`parts.catalogue_colors`).

    For every scan vertex: the distance to the nearest point of the model's
    surface, positive when the scan lies outside the model (material the model
    does not account for) and negative inside (the model is thicker). The side
    is decided by the nearest facet's normal. `tolerance` is the half-width of
    the green band in millimetres, with no default: how close is close enough
    is a fact about this part.

    `report` carries the numbers, because colour answers "where" and half of the
    question is "by how much":

        report.median_signed     mm, WHICH WAY the surface sits: the bias
        report.median_absolute   mm, HOW FAR off it is: the typical error
        report.minimum           mm, the most negative -- deepest into the model
        report.maximum           mm, the most positive -- furthest outside it
        report.within            {threshold: fraction of the surface inside it}
        report.points            how many scan vertices were measured
        report.clusters          the spots off tolerance, most volume first
        report.found             how many spots there are in all, beyond aside
        report.dropped           groups under five vertices, left out as noise
                                 (beyond's are not counted)
        report.feature_share     of the volume off tolerance, the part in features
        report.beyond            {"in_model": {"count", "area", "clusters"},
                                  "out_of_model": {...}} -- see `search_mm`
        report.normals_flipped   the scan was wound inside out and was turned

    `search_mm` is how far the scan may be from the model and still be the
    model's surface. A vertex further from every facet is beyond: out of the
    medians, `within` and the extremes, and reported by side -- `in_model`
    where it lies inside the model's material (a recess or a hole the model
    does not have), `out_of_model` outside it (material the model does not
    have). That far off a facet's normal no longer says which side a point is
    on, so the side is whether the point is inside the model's closed
    triangulation (`_winding`); its reading is its distance from the model's
    surface, signed by that side.

    `normal_limit_deg` (80 suits thin walls; it needs `search_mm`) measures
    each vertex to a facet facing its own way. The nearest facet to a point of
    a thin wall's outer face is often the inner face, and read against it the
    size is wrong and, past the middle of the wall, the sign too. A vertex
    whose normal (its faces' normals weighted by area) is further than the
    limit from its nearest facet's is measured to the nearest facet within the
    limit instead; with none within `search_mm` it is beyond, whatever faces
    the other way nearer. The scan's faces are first wound alike
    (`_wound_alike`) for the normals, then turned all together if most
    vertices face away from their nearest facet: a scan wound inside out.

    A spot is the vertices off tolerance one way, joined through the scan's
    edges and across gaps up to `bridge_mm` (three median scan edges by
    default); the same is done for each side of `beyond`. Each is a dict:

        sign          +1 scan outside the model, -1 inside it
        nature        "feature" at 4 mm2, 25 vertices and a depth of twice the
                      tolerance, all three; "texture" (roughness, print
                      layers, a casting's skin) short of any
        vertices      how many
        area          mm2, its vertices' share of the scan's area
        volume        mm3, the sum of (|d| - tolerance) x area, none below
                      zero: the ranking
        depth         mm, the median of |d|, weighted by area
        mean          mm, the mean of d, weighted by area
        extreme       mm, the reading furthest off, at `extreme_at`
        centroid      [x, y, z], weighted by area
        box           [[x, y, z] min, [x, y, z] max]

    `clusters` is how many are listed (most volume first), here and on each
    side of `beyond`. Take the worst place from the first of them; its
    centroid and box say where to cut a section.

    Both medians are weighted by surface, not vertex, and they are not
    interchangeable: on a part a third 0.6 mm thin, a third 0.05 mm proud and a
    third 0.5 mm proud, the signed median is 0.05 mm while the absolute median
    is 0.5 mm. The signed one answers "is the print big or small", the absolute
    one "is the print right"; the latter goes with `within`.

    `thresholds` is what `within` is keyed by and defaults to `(tolerance,)`;
    pass several -- `(0.05, 0.1, 0.2)` -- to see the shape of the distribution
    rather than one number off it.

    A face is drawn in the band of its worst corner, so the picture errs
    towards showing a deviation; the figures are measured at the points and
    are the ones to quote. A vertex beyond is drawn by its distance to the
    nearest facet, signed by its side, so one that `normal_limit_deg` sent
    there from nearer than the tolerance is drawn green.

    Nothing here moves the scan: aligning it is the author's decision. Load it
    where it belongs (`mesh.apply_transform`) and pass it in place.

    Sized for a few hundred thousand scan vertices: an 80 mm panel (527 k
    facets) against its 326 644-vertex scan takes 25 to 50 s and a process of
    1 GiB. A build has 300 s and 6 GiB for everything (`buildproc.limits`), so
    past roughly half a million vertices thin the scan
    (`scan.simplify_quadric_decimation(...)`, or a submesh of the zone); time
    grows linearly, memory only with the pass held.

    The tessellation is a floor under every reading: at the fixed angular
    tolerance (`_TESSELLATION_ANGLE`) a triangulation sits inside a convex
    surface by ~0.22 * R * angle^2 -- 22 um at R 10 mm, 110 um at 50 mm, 1.1 mm
    at half a metre -- added in one direction to every reading there. Read
    tight bands on large radii against it.
    """
    where = f"deviation({name})"
    if tolerance <= 0:
        raise ValueError(
            f"{where}: tolerance is {tolerance!r}. It is the "
            "half-width of the band that counts as agreement, in millimetres, "
            "and at zero or less there is no such band: every face lands in blue "
            "or red on the sign of arithmetic noise, and the picture says "
            "nothing about the part.")
    if normal_limit_deg is not None and not 0 < normal_limit_deg < 180:
        raise ValueError(
            f"{where}: normal_limit_deg is {normal_limit_deg!r}. It is the widest "
            "angle, in degrees, between a scan vertex's normal and a facet it "
            "may be measured to: at 0 or less no facet qualifies, at 180 or more "
            "every one does. None turns the limit off.")
    if normal_limit_deg is not None and search_mm is None:
        raise ValueError(
            f"{where}: normal_limit_deg needs search_mm. A vertex is measured to "
            "the nearest facet facing its way within search_mm and is beyond "
            "without one; with no distance given the search reaches any face of "
            "the part, and an edge of the scan is paired with a face across it.")
    if search_mm is not None and search_mm <= tolerance:
        raise ValueError(
            f"{where}: search_mm is {search_mm!r}, not above the tolerance "
            f"{tolerance!r}. Further than search_mm the scan is something the "
            "model does not have and leaves the figures; at the tolerance or "
            "under it, that takes the deviations the bands are for with it.")

    import numpy

    vertices = numpy.asarray(scan.vertices, dtype=float)
    faces = numpy.asarray(scan.faces, dtype=numpy.int64)
    area = numpy.asarray(scan.area_faces, dtype=float)
    weight = numpy.bincount(faces.reshape(-1), weights=numpy.repeat(area, 3) / 3.0,
                            minlength=len(vertices))
    soup, normals, tree, reach = _facets(model, tolerance, None, where)
    at_point, facet = _signed_distance(vertices, soup, normals, tree, reach)

    beyond = (numpy.abs(at_point) > search_mm if search_mm is not None
              else numpy.zeros(len(vertices), dtype=bool))
    flipped = False
    if normal_limit_deg is not None:
        along = _vertex_normals(vertices, _wound_alike(faces, len(vertices)))
        facing = numpy.einsum("ij,ij->i", along, normals[facet])
        flipped = bool((facing < 0).sum() > (facing > 0).sum())
        if flipped:
            along, facing = -along, -facing
        cos_limit = math.cos(math.radians(normal_limit_deg))
        # A vertex already beyond has no facet of any kind within search_mm.
        astray = numpy.flatnonzero(~beyond & (facing < cos_limit))
        again = _facing_distance(vertices[astray], along[astray], cos_limit,
                                 search_mm, soup, normals, tree, reach)
        matched = ~numpy.isnan(again)
        at_point[astray[matched]] = again[matched]
        beyond[astray[~matched]] = True
    inside = numpy.zeros(len(vertices), dtype=bool)
    if beyond.any():
        inside[beyond] = _winding(vertices[beyond], soup, normals) > 0.5
        at_point[beyond] = (numpy.where(inside[beyond], -1.0, 1.0)
                            * numpy.abs(at_point[beyond]))

    counted = ~beyond
    if not counted.any():
        raise ValueError(
            f"{where}: every one of the {len(vertices)} scan vertices is beyond "
            "search_mm, so there is nothing left to measure. A scan that is not "
            "aligned to the model reads like this, and so does a search_mm "
            "smaller than the scan's distance from it.")

    edges = _scan_edges(vertices, faces)
    if bridge_mm is None:
        bridge_mm = _BRIDGE_EDGES * float(numpy.median(numpy.linalg.norm(
            vertices[edges[:, 0]] - vertices[edges[:, 1]], axis=1)))
    # A vertex no face with an area touches carries no surface into a spot.
    off = counted & (numpy.abs(at_point) > tolerance) & (weight > 0)
    spots, dropped = [], 0
    for sign in (1, -1):
        found, small = _spots(numpy.flatnonzero(off & (sign * at_point > 0)), sign,
                              vertices, edges, at_point, weight, tolerance, bridge_mm)
        spots += found
        dropped += small
    spots.sort(key=lambda spot: -spot["volume"])
    off_volume = float(((numpy.abs(at_point[off]) - tolerance) * weight[off]).sum())
    feature_volume = sum(spot["volume"] for spot in spots
                         if spot["nature"] == "feature")

    sides = {}
    for side, sign, on_side in (("in_model", -1, beyond & inside),
                                ("out_of_model", 1, beyond & ~inside)):
        listed, _ = _spots(numpy.flatnonzero(on_side & (weight > 0)), sign, vertices,
                           edges, at_point, weight, tolerance, bridge_mm)
        sides[side] = {"count": int(on_side.sum()),
                       "area": float(weight[on_side].sum()),
                       "clusters": listed[:clusters]}

    kept, held = at_point[counted], weight[counted]
    return _bands(name, vertices, faces, area, at_point, tolerance), types.SimpleNamespace(
        median_signed=_weighted_median(kept, held),
        median_absolute=_weighted_median(numpy.abs(kept), held),
        minimum=float(kept.min()),
        maximum=float(kept.max()),
        within={float(edge): float(held[numpy.abs(kept) <= edge].sum() / held.sum())
                for edge in ((tolerance,) if thresholds is None else thresholds)},
        points=len(at_point),
        clusters=spots[:clusters],
        found=len(spots),
        dropped=dropped,
        feature_share=feature_volume / off_volume if off_volume > 0 else 0.0,
        beyond=sides,
        normals_flipped=flipped)


# --------------------------------------------------------------------------
# 9. How much material the model and a mesh of it do not share
# --------------------------------------------------------------------------
#
# The methods behind `volume_difference`, by the short names its docstrings
# cite them by ([Jacobson et al. 2013] is listed under section 8):
#
#   [Nooruddin & Turk 2003] F. S. Nooruddin, G. Turk. Simplification and
#     repair of polygonal models using volumetric techniques. IEEE TVCG 9(2),
#     191-205.
#   [Barill et al. 2018] G. Barill, N. G. Dickson, R. Schmidt, D. I. W. Levin,
#     A. Jacobson. Fast winding numbers for soups and clouds. ACM TOG 37(4).
#   [Mirtich 1996] B. Mirtich. Fast and accurate computation of polyhedral
#     mass properties. Journal of Graphics Tools 1(2), 31-50.
#   [Rosenfeld & Pfaltz 1966] A. Rosenfeld, J. L. Pfaltz. Sequential
#     operations in digital picture processing. JACM 13(4), 471-494.
#   [Maurer, Qi & Raghavan 2003] C. R. Maurer, R. Qi, V. Raghavan. A linear
#     time algorithm for computing exact Euclidean distance transforms of
#     binary images in arbitrary dimensions. IEEE TPAMI 25(2), 265-270.

# The grid round both bodies: a margin of the larger of a millimetre and ten
# tolerances, a cell by default the larger of half the tolerance and the
# model's longest side over this many, and at most this many cells, which is
# what a build's memory allows; a cell too small for it is grown, and said so.
# An open mesh's winding number costs time per cell -- 110 to 270 us on the CI
# runner for four card scans, more the coarser the cell, as each cell then
# meets more of a hole's fans -- so its grid holds at most the second many:
# the scans then take 49 to 115 s of a build's 300.
_GRID_MARGIN = 1.0
_GRID_MARGIN_TOLERANCES = 10.0
_CELLS_PER_SIDE = 250
_GRID_CELLS = 8_000_000
_OPEN_GRID_CELLS = 400_000

# A winding number of the mesh from the first to the second, both included, is
# neither inside it nor outside: the cell is "unsure".
_UNSURE = (0.3, 0.7)

# Further than this fraction between a body's volume on the grid and its exact
# volume, the fill itself may be wrong, and that is said. At the default cell
# the grid reads a printed part's volume 0.7 to 2 % off, which the difference
# does not show, both bodies being read on the same grid; a leaking
# triangulation or a wrong parity puts it off by far more.
_GRID_ERROR = 0.05

# A cluster thinner than this many cells plus the tolerance is a layer.
_LAYER_CELLS = 2.0

# Clusters smaller than the first (mm3) are counted but not listed; those
# larger than the second are flagged, the size scan.md asks to be explained.
_LISTED_VOLUME = 0.25
_FLAGGED_VOLUME = 1.0

# The fast winding number: a node of the tree is taken whole, by the first two
# terms of its expansion, from further than this many of its radii [Barill et
# al. 2018]; a leaf holds at most this many facets; a fan over a mesh's hole
# is cut into slices this many cells long (`_sliced`); the cells walk the tree
# in cubes of this many on a side. Against the exact sum over every fan, on
# cells of four card scans, the dipole alone at two radii is up to 0.22 off,
# a median 0.07 to 0.10 too high on three of them, and moves up to 18 % of the
# cells round a hole's rim across 0.3 or 0.7; both terms at 2.5 radii stay
# within 0.03. Leaves of two facets rather than eight cut the solid angles
# summed facet by facet from 37-185 a cell to 10-54, for 10-25 % more nodes.
_FAR_RADII = 2.5
_LEAF_FACETS = 2
_CAP_SLICE_CELLS = 2.0
_BLOCK_CELLS = 4


def _crossings(soup, lo, size, shape, axis):
    """Where the grid's columns along `axis` pass through a triangle soup.

    Yields, a pass at a time, `(column, cell, sign)` per crossing: the column's
    flat index over the two other axes (in their cyclic order after `axis`),
    the first cell whose centre lies past the crossing, and +1 where the facet
    faces along the axis, -1 where it faces against it.

    A column through an edge or a vertex shared by facets has to cross exactly
    one of them, or the count flips the rest of the column. Two things make it
    so. Each edge's side test is computed from the edge's lexicographically
    lower end, so the facets sharing it get one number with opposite signs and
    never two roundings that disagree. And a column exactly on an edge belongs
    to the facet it would be inside after an infinitesimal step towards +b,
    then +a -- one direction for every facet -- which puts it inside exactly
    one of the facets round it, as a rasteriser's fill rule does with a pixel.
    A facet standing along the column is crossed by none.

    Rows -- (facet, column) pairs over each facet's bounding box -- are held
    `_DEVIATION_ROWS` at a time, a large facet split across passes.
    """
    import numpy

    a, b = (axis + 1) % 3, (axis + 2) % 3
    flat, rise = soup[:, :, [a, b]], soup[:, :, axis]
    start, end = flat, flat[:, [1, 2, 0]]
    swap = (end[..., 0] < start[..., 0]) | (
        (end[..., 0] == start[..., 0]) & (end[..., 1] < start[..., 1]))
    base = numpy.where(swap[..., None], end, start)
    span = numpy.where(swap[..., None], start - end, end - start)
    turn = numpy.where(swap, -1.0, 1.0)
    # The edge as the facet runs it, and whether the step (+b, then +a) leaves
    # it on the inside of a facet wound counter-clockwise, or clockwise.
    run = turn[..., None] * span
    ahead = (run[..., 0] > 0) | ((run[..., 0] == 0) & (run[..., 1] < 0))
    behind = (run[..., 0] < 0) | ((run[..., 0] == 0) & (run[..., 1] > 0))

    across = numpy.array([shape[a], shape[b]])
    first = numpy.maximum(numpy.ceil(
        (flat.min(axis=1) - lo[[a, b]]) / size - 0.5), 0).astype(numpy.int64)
    last = numpy.minimum(numpy.floor(
        (flat.max(axis=1) - lo[[a, b]]) / size - 0.5), across - 1).astype(numpy.int64)
    width = numpy.maximum(last - first + 1, 0)
    counts = width[:, 0] * width[:, 1]
    ends = numpy.cumsum(counts)
    total = int(ends[-1]) if len(ends) else 0
    for begin in range(0, total, _DEVIATION_ROWS):
        rows = numpy.arange(begin, min(begin + _DEVIATION_ROWS, total))
        owner = numpy.searchsorted(ends, rows, side="right")
        local = rows - (ends[owner] - counts[owner])
        i = first[owner, 0] + local // width[owner, 1]
        j = first[owner, 1] + local % width[owner, 1]
        offset = numpy.stack([lo[a] + (i + 0.5) * size, lo[b] + (j + 0.5) * size],
                             axis=1)[:, None, :] - base[owner]
        side = turn[owner] * (span[owner, :, 0] * offset[..., 1]
                              - span[owner, :, 1] * offset[..., 0])
        on = side == 0
        counter = ((side > 0) | (on & ahead[owner])).all(axis=1)
        clock = ((side < 0) | (on & behind[owner])).all(axis=1)
        hit = counter | clock
        side, owner = side[hit], owner[hit]
        # Each corner weighted by the side test of the edge across from it.
        height = numpy.clip(
            (side[:, 0] * rise[owner, 2] + side[:, 1] * rise[owner, 0]
             + side[:, 2] * rise[owner, 1]) / side.sum(axis=1),
            rise[owner].min(axis=1), rise[owner].max(axis=1))
        cell = numpy.clip(numpy.ceil((height - lo[axis]) / size - 0.5), 0,
                          shape[axis]).astype(numpy.int64)
        yield i[hit] * shape[b] + j[hit], cell, numpy.where(counter[hit], 1.0, -1.0)


def _filled(soup, lo, size, shape, signed):
    """Which cells of the grid a closed soup holds, from its crossings.

    Along the grid's longest axis, so the fewest columns. Unsigned: a cell is
    inside when an odd number of crossings lies before its centre, the parity
    fill of [Nooruddin & Turk 2003], whatever way the facets are wound. Signed:
    the winding number, +1 for each facet the column enters the soup through
    and -1 for each it leaves through, which is what a soup with fans added
    over its holes needs (`_cap`).
    """
    import numpy

    axis = int(numpy.argmax(shape))
    a, b = (axis + 1) % 3, (axis + 2) % 3
    length = shape[axis] + 1
    toggles = numpy.zeros(shape[a] * shape[b] * length)
    for column, cell, sign in _crossings(soup, lo, size, shape, axis):
        toggles += numpy.bincount(column * length + cell,
                                  weights=-sign if signed else None,
                                  minlength=toggles.size)
    counted = numpy.cumsum(toggles.reshape(shape[a], shape[b], length),
                           axis=2)[..., :-1].transpose(numpy.argsort([a, b, axis]))
    return counted if signed else counted % 2 == 1


def _cap(vertices, faces):
    """Fans over a mesh's holes as a triangle soup; empty when it has none.

    Each edge counted +1 for every face that runs it one way and -1 for every
    face that runs it the other: the edges left with a count are the mesh's
    boundary, as many times as the count says. A closed mesh, wound alike, has
    none. Each connected run of the boundary is closed by a fan to the mean of
    its vertices, wound against it, so the mesh and the fans together leave no
    edge over: a closed surface, whose winding number counts crossings.
    """
    import numpy
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    count = len(vertices)
    tail, head = faces.reshape(-1), faces[:, [1, 2, 0]].reshape(-1)
    key, inverse = numpy.unique(numpy.minimum(tail, head) * count
                                + numpy.maximum(tail, head), return_inverse=True)
    net = numpy.rint(numpy.bincount(inverse, weights=numpy.where(tail < head, 1.0, -1.0))
                     ).astype(numpy.int64)
    left = numpy.flatnonzero(net)
    if left.size == 0:
        return numpy.zeros((0, 3, 3))
    low, high, times = key[left] // count, key[left] % count, numpy.abs(net[left])
    tail = numpy.repeat(numpy.where(net[left] > 0, low, high), times)
    head = numpy.repeat(numpy.where(net[left] > 0, high, low), times)
    _, run = connected_components(coo_matrix(
        (numpy.ones(len(tail)), (tail, head)), shape=(count, count)), directed=False)
    used = numpy.unique(numpy.concatenate([tail, head]))
    apex = numpy.stack([numpy.bincount(run[used], weights=vertices[used, k])
                        for k in range(3)], axis=1)
    apex /= numpy.maximum(numpy.bincount(run[used]), 1)[:, None]
    return numpy.stack([vertices[head], vertices[tail], apex[run[tail]]], axis=1)


def _sliced(fans, limit):
    """Each fan triangle of `_cap` cut across its spokes into slices no longer
    than `limit`, wound as the triangle was.

    A fan from the middle of a long hole is a ring of needles, and bisection
    along the longest edge splits a needle into needles: on a scan with two
    holes as long as the part's outline (1 671 and 1 771 edges, spokes up to
    40 mm), bisection to 0.79 mm made 1.84 M pieces and a tree whose leaves
    were still up to 3.7 mm across. A slice is as long as the limit and as
    wide as the hole's edge, so the tree over the slices is as compact as the
    cap.
    """
    import numpy

    rim, other, apex = fans[:, 0], fans[:, 1], fans[:, 2]
    count = numpy.maximum(numpy.ceil(numpy.maximum(
        numpy.linalg.norm(rim - apex, axis=1),
        numpy.linalg.norm(other - apex, axis=1)) / limit), 1).astype(numpy.int64)
    owner = numpy.repeat(numpy.arange(len(fans)), count)
    step = numpy.arange(int(count.sum())) - numpy.repeat(numpy.cumsum(count) - count, count)
    inner, outer = (((step + k) / count[owner])[:, None] for k in (0, 1))
    hub, spoke, other_spoke = apex[owner], rim[owner] - apex[owner], other[owner] - apex[owner]
    rim_out, other_out = hub + outer * spoke, hub + outer * other_spoke
    rim_in, other_in = hub + inner * spoke, hub + inner * other_spoke
    return numpy.concatenate([numpy.stack([rim_out, other_out, other_in], axis=1),
                              numpy.stack([rim_out, other_in, rim_in], axis=1)[step > 0]])


def _solid_angle(points, triangles):
    """The signed solid angle each triangle subtends at its point.

    The closed form [Jacobson et al. 2013] use for a triangle: positive where
    the triangle's normal points away from the point.
    """
    import numpy

    (ax, ay, az), (bx, by, bz), (cx, cy, cz) = (
        tuple(triangles[:, k, j] - points[:, j] for j in range(3)) for k in range(3))
    la = numpy.sqrt(ax * ax + ay * ay + az * az)
    lb = numpy.sqrt(bx * bx + by * by + bz * bz)
    lc = numpy.sqrt(cx * cx + cy * cy + cz * cz)
    # Coordinate by coordinate: numpy.cross and norm over (n, 3) arrays take
    # a quarter more on the CI runner (4 M pairs, 4.9 s against 3.9 s).
    det = ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
    return 2.0 * numpy.arctan2(det, la * lb * lc + (ax * bx + ay * by + az * bz) * lc
                               + (ax * cx + ay * cy + az * cz) * lb
                               + (bx * cx + by * cy + bz * cz) * la)


def _dipole_tree(soup):
    """A binary tree over a soup's facets, level by level, for `_fast_winding`.

    `(soup, levels)`: the facets reordered, and per level, from the root,
    `(start, centre, dipole, radius, moment)` of its nodes: node `n` holds
    facets `start[n]` to `start[n + 1]` and its children are `2n` and `2n + 1`
    one level down, its two halves. Each node's facets are sorted along the
    widest extent of their centres before it is halved, so a node is a median
    split of its parent and stays compact. The centre is area-weighted, the
    dipole the sum of the facets' vector areas a, the radius how far the
    furthest corner is from the centre. The moment is M = sum of a (x) (p - c)
    over the facets, p a facet's centroid and c the node's centre, as its six
    terms xx, yy, zz, xy + yx, xz + zx, yz + zy: zero for a flat node, since c
    is the facets' centroid, and what bends a fan over a hole that is not flat.
    A leaf holds at most `_LEAF_FACETS`.
    """
    import numpy

    depth = max(0, math.ceil(math.log2(len(soup) / _LEAF_FACETS)))
    middle = soup.mean(axis=1)
    every = numpy.arange(len(soup))
    for level in range(depth):
        start = numpy.arange(2 ** level + 1) * len(soup) // 2 ** level
        node = numpy.repeat(numpy.arange(2 ** level), numpy.diff(start))
        axis = (numpy.maximum.reduceat(middle, start[:-1])
                - numpy.minimum.reduceat(middle, start[:-1])).argmax(axis=1)
        order = numpy.lexsort((middle[every, axis[node]], node))
        soup, middle = soup[order], middle[order]
    vector = numpy.cross(soup[:, 1] - soup[:, 0], soup[:, 2] - soup[:, 0]) / 2.0
    area = numpy.linalg.norm(vector, axis=1)
    spread = vector[:, :, None] * middle[:, None, :]

    levels = []
    for level in range(depth + 1):
        start = numpy.arange(2 ** level + 1) * len(soup) // 2 ** level
        weight = numpy.add.reduceat(area, start[:-1])
        centre = numpy.add.reduceat(area[:, None] * middle, start[:-1]) / numpy.where(
            weight > 0, weight, 1.0)[:, None]
        flat = weight == 0
        centre[flat] = numpy.add.reduceat(middle, start[:-1])[flat] / numpy.diff(
            start)[flat, None]
        node = numpy.repeat(numpy.arange(2 ** level), numpy.diff(start))
        radius = numpy.maximum.reduceat(numpy.linalg.norm(
            soup - centre[node][:, None, :], axis=2).max(axis=1), start[:-1])
        dipole = numpy.add.reduceat(vector, start[:-1])
        moment = (numpy.add.reduceat(spread, start[:-1])
                  - dipole[:, :, None] * centre[:, None, :])
        levels.append((start, centre, dipole, radius, numpy.stack([
            moment[:, 0, 0], moment[:, 1, 1], moment[:, 2, 2], moment[:, 0, 1] + moment[:, 1, 0],
            moment[:, 0, 2] + moment[:, 2, 0], moment[:, 1, 2] + moment[:, 2, 1]], axis=1)))
    return soup, levels


def _fast_winding(soup, lo, size, shape):
    """The generalized winding number of a soup at the centre of every cell.

    The sum of the solid angles its facets subtend, over 4 pi [Jacobson et al.
    2013], fast by [Barill et al. 2018]: a node of `_dipole_tree` further than
    `_FAR_RADII` of its radii is taken whole, by the first two terms of the
    expansion of its solid angle round its centre -- the dipole D.r / r^3 and
    the moment's (tr M - 3 r.M.r / r^2) / r^3, r from the point to the centre
    -- and a leaf within reach facet by facet.

    The cells walk the tree together, a block of `_BLOCK_CELLS` cubed at a
    time, a node far from the whole block taken for all its cells at once, and
    split into single cells where the block meets a node no wider than itself.
    Blocks go a batch at a time, a batch's (block, node) and (cell, node) pairs
    one level at a time.
    """
    import numpy

    out = numpy.zeros(shape)
    if not len(soup):
        return out
    soup, levels = _dipole_tree(soup)
    side = _BLOCK_CELLS
    inner = side ** 3
    offset = numpy.stack(numpy.unravel_index(numpy.arange(inner), (side,) * 3), axis=1)
    count = -(-numpy.array(shape) // side)
    corners = numpy.stack(numpy.unravel_index(
        numpy.arange(int(count.prod())), tuple(count)), axis=1) * side
    reach = side * size * math.sqrt(3.0) / 2.0

    def expansion(toward, dipole, moment):
        # (D.r + tr M - 3 r.M.r / r^2) / r^3 at r, the node's centre less the
        # point, coordinate by coordinate so a node's terms broadcast over the
        # cells of a block.
        x, y, z = toward[..., 0], toward[..., 1], toward[..., 2]
        squared = x * x + y * y + z * z
        xx, yy, zz, xy, xz, yz = (moment[..., k] for k in range(6))
        bent = xx * x * x + yy * y * y + zz * z * z + xy * x * y + xz * x * z + yz * y * z
        return (dipole[..., 0] * x + dipole[..., 1] * y + dipole[..., 2] * z
                + xx + yy + zz - 3.0 * bent / squared) / (squared * numpy.sqrt(squared))

    batch = max(1, _DEVIATION_ROWS // (16 * inner))
    for first in range(0, len(corners), batch):
        corner = corners[first:first + batch]
        points = (lo + (corner[:, None, :] + offset + 0.5) * size).reshape(-1, 3)
        middle = lo + (corner + side / 2.0) * size
        within = (offset + 0.5 - side / 2.0) * size
        total = numpy.zeros(len(points))
        block = numpy.arange(len(corner))
        bnode = numpy.zeros(len(corner), dtype=numpy.int64)
        cell = cnode = numpy.zeros(0, dtype=numpy.int64)
        for level, (start, centre, dipole, radius, moment) in enumerate(levels):
            last = level + 1 == len(levels)
            far = (numpy.linalg.norm(centre[bnode] - middle[block], axis=1) - reach
                   > _FAR_RADII * radius[bnode])
            node = bnode[far]
            whole = (block[far][:, None] * inner + numpy.arange(inner)).reshape(-1)
            total += numpy.bincount(whole, weights=expansion(
                (centre[node] - middle[block[far]])[:, None, :] - within,
                dipole[node][:, None, :], moment[node][:, None, :]).reshape(-1),
                minlength=len(points))
            split = ~far & ((radius[bnode] <= reach) | last)
            cell = numpy.concatenate([cell, (block[split][:, None] * inner
                                             + numpy.arange(inner)).reshape(-1)])
            cnode = numpy.concatenate([cnode, numpy.repeat(bnode[split], inner)])
            block, bnode = block[~far & ~split], bnode[~far & ~split]

            gap = numpy.linalg.norm(centre[cnode] - points[cell], axis=1)
            far = gap > _FAR_RADII * radius[cnode]
            node = cnode[far]
            total += numpy.bincount(cell[far], weights=expansion(
                centre[node] - points[cell[far]], dipole[node], moment[node]),
                minlength=len(points))
            cell, cnode = cell[~far], cnode[~far]
            if not last:
                block, cell = numpy.repeat(block, 2), numpy.repeat(cell, 2)
                bnode = (2 * bnode[:, None] + numpy.arange(2)).reshape(-1)
                cnode = (2 * cnode[:, None] + numpy.arange(2)).reshape(-1)
                continue
            held = start[cnode + 1] - start[cnode]
            ends = numpy.cumsum(held)
            for begin in range(0, int(ends[-1]) if len(ends) else 0, _DEVIATION_ROWS):
                rows = numpy.arange(begin, min(begin + _DEVIATION_ROWS, int(ends[-1])))
                pair = numpy.searchsorted(ends, rows, side="right")
                facet = start[cnode[pair]] + rows - (ends[pair] - held[pair])
                total += numpy.bincount(cell[pair], weights=_solid_angle(
                    points[cell[pair]], soup[facet]), minlength=len(points))
        index = (corner[:, None, :] + offset).reshape(-1, 3)
        inside = (index < shape).all(axis=1)
        out[tuple(index[inside].T)] = total[inside] / (4.0 * math.pi)
    return out


def _near(points, soup, limit):
    """Whether each point lies closer than `limit` to a triangle soup.

    Only the facets that can come that close to a point are searched: one
    whose centre is further from every point than `limit` plus its own reach
    cannot. They are bisected as `_facets` bisects the whole model first,
    which is the cost: a CAD mesh's flat faces are slivers as long as the
    face, and bisecting all of them took 6.5 of the 8.1 s of one difference
    in one corner of a part. A ball query of `limit` plus the widest reach then
    finds every candidate for each point; a point with none is decided
    without measuring, so the cost is in the points near a surface, not the
    points deep in a cluster.
    """
    import numpy
    import trimesh
    from scipy.spatial import cKDTree

    out = numpy.zeros(len(points), dtype=bool)
    if not len(points):
        return out
    corners = soup.reshape(-1, 3)
    close = cKDTree(points).query_ball_point(
        soup.mean(axis=1), limit + _reach(soup), workers=-1, return_length=True) > 0
    if not close.any():
        return out
    soup, _, tree, reach = _searchable(soup[close], float(numpy.linalg.norm(
        corners.max(axis=0) - corners.min(axis=0))) / _FACET_PER_DIAGONAL)
    ball = limit + float(reach.max())
    counts = tree.query_ball_point(points, ball, workers=-1, return_length=True)
    centres = soup.mean(axis=1)
    for start, stop in _passes(counts, _DEVIATION_ROWS):
        wide = counts[start:stop]
        if not wide.any():
            continue
        here = points[start:stop]
        groups = tree.query_ball_point(here, ball, workers=-1, return_sorted=False)
        facet = numpy.fromiter((j for g in groups for j in g), numpy.int64,
                               int(wide.sum()))
        owner = numpy.repeat(numpy.arange(len(here)), wide)
        maybe = (numpy.linalg.norm(centres[facet] - here[owner], axis=1)
                 - reach[facet]) < limit
        facet, owner = facet[maybe], owner[maybe]
        span = numpy.linalg.norm(here[owner] - trimesh.triangles.closest_point(
            soup[facet], here[owner]), axis=1)
        out[start:stop] = numpy.bincount(owner[span < limit], minlength=len(here)) > 0
    return out


def _cluster(kind, labels, label, at, lo, size, tolerance):
    """One cluster of cells, measured: the dict `volume_difference` lists."""
    import numpy
    from scipy import ndimage

    own = numpy.pad(labels[at] == label, 1)
    corner = numpy.array([s.start for s in at]) - 1
    cells = numpy.argwhere(own) + corner
    volume = len(cells) * size ** 3
    # Distance from each of its cells to the nearest cell outside it
    # [Maurer, Qi & Raghavan 2003].
    inward = ndimage.distance_transform_edt(own, sampling=size)
    deepest = numpy.array(numpy.unravel_index(int(inward.argmax()), own.shape)) + corner
    # Cell faces between it and the rest; a layer meets the surfaces with two
    # faces, so half of this is the area it covers.
    faces = sum(int(numpy.count_nonzero(numpy.diff(own, axis=k))) for k in range(3))
    thickness = volume / (faces * size ** 2 / 2.0)
    return {
        "kind": kind,
        "volume": volume,
        "cells": len(cells),
        "depth": float(inward.max()),
        "thickness": thickness,
        "shape": "layer" if thickness < _LAYER_CELLS * size + tolerance else "lump",
        "centroid": (lo + (cells.mean(axis=0) + 0.5) * size).tolist(),
        "box": [(lo + cells.min(axis=0) * size).tolist(),
                (lo + (cells.max(axis=0) + 1) * size).tolist()],
        "deepest": (lo + (deepest + 0.5) * size).tolist(),
        "flagged": volume > _FLAGGED_VOLUME,
    }


def volume_difference(mesh, model, tolerance, *, cell=None, box=None, clusters=10):
    """How much material the model has that a mesh lacks, and the other way round.

        exported = trimesh.load("ref/export.stl", force="mesh")
        res = checklib.volume_difference(exported, rebuilt(), tolerance=0.01)
        print(res.mesh_only, res.model_only, res.warnings)
        for c in res.clusters:
            print(c["kind"], c["shape"], f'{c["volume"]:.2f} mm3', c["centroid"])

    The check `references/scan.md` asks of a model rebuilt from a CAD export:
    the material the two do not share as a share of the model's volume, and
    each cluster of it with its size, depth and shape. `mesh` is a trimesh
    mesh placed where the model is (nothing here moves it); `model` is what
    `deviation` takes; `tolerance` (mm, no default) is how close to a surface
    a difference is that surface's noise.

    Both bodies are filled into one grid of cubic cells, a column of cells at
    a time. The model through its closed triangulation, the one `deviation`
    measures against (`_model_soup`, every body wound outwards): a cell is
    inside when the facets before its centre along the column, +1 where the
    column enters a body and -1 where it leaves one, come to one or more, so
    bodies that overlap -- a screw in its boss -- are material once. The mesh,
    when it is closed (every edge run once each way by its faces, which says
    it has no hole and is wound alike), by parity: a cell is inside when an
    odd number of its facets lies before its centre [Nooruddin & Turk 2003],
    whatever way they are wound. An
    open mesh (a scan) is read by its generalized winding number [Jacobson et
    al. 2013]: fans over its holes make it a closed surface whose winding
    number is the crossings counted with their sign, and the fans' own winding
    number, summed fast [Barill et al. 2018], is taken off again. Inside above
    0.7, outside below 0.3, and in between "unsure" -- by the holes, where the
    mesh does not say.

    The cell is `cell`, or by default the larger of half the tolerance and the
    model's longest side over 250; the grid spans `box` (`[[x, y, z] min,
    [x, y, z] max]`), or by default both bodies with a margin of the larger of
    1 mm and ten tolerances. Past 8 000 000 cells, or 400 000 for an open
    mesh, whose winding number costs time per cell, the cell grows to fit,
    and a warning says so: give a `box` round the zone in question for a finer
    one.

    The report, a `types.SimpleNamespace`:

        cell            mm, the cell used
        smallest        mm, the thinnest difference the grid shows: two cells
        model_volume    mm3, exact, from the kernel, of the bodies fused
        mesh_volume     mm3, exact for a closed mesh, by the divergence theorem
                        over its faces [Mirtich 1996]; None for an open one
        mesh_closed     whether the mesh was read as closed (parity) or open
                        (winding number)
        grid_error      {"model": .., "mesh": ..}: |grid volume - exact| over
                        exact, the grid's own error on that body. None for a
                        body the box does not hold whole, and for an open mesh
        mesh_only       {"volume", "share"}: inside the mesh, not the model --
                        material the model lacks
        model_only      the same, inside the model and not the mesh -- material
                        the model has too much of
        unsure          the same, cells of an open mesh the winding number does
                        not decide
        near_surface    the same, cells of either difference whose centre is
                        closer than `tolerance` to either surface: the
                        surfaces' noise, kept out of the two above and out of
                        the clusters
        clusters        the clusters, largest first
        warnings        list of str; empty when there is nothing to add

    Every volume is in mm3, every share a fraction of `model_volume`; no cell
    is in two of the four kinds. A `grid_error` of a percent or two is the
    cell's and does not show in the difference, both bodies being read on the
    same grid; over 5 % the fill itself may be wrong, and a warning says so.

    A cluster is a 6-connected run of the cells of one difference [Rosenfeld &
    Pfaltz 1966]. Those of 0.25 mm3 and more are listed, `clusters` of them;
    the smaller ones are in the totals only. Each is a dict:

        kind        "mesh_only" or "model_only"
        volume      mm3
        cells       how many
        depth       mm, the furthest any of its cells is from a cell outside
                    it [Maurer, Qi & Raghavan 2003]
        thickness   mm, its volume over half its boundary: a layer's thickness
        shape       "layer" when thinner than two cells plus the tolerance --
                    a surface standing off by that much all over -- else
                    "lump", material that is there or is not
        centroid    [x, y, z]
        box         [[x, y, z] min, [x, y, z] max], the cells' extent
        deepest     [x, y, z], the centre of the cell `depth` is measured at
        flagged     over 1 mm3: the size scan.md asks to be fixed or explained

    The model's triangulation is a floor under every reading, as in
    `deviation`: it sits inside a convex surface by ~0.22 * R * angle^2 -- 22
    um at R 10 mm, 110 um at 50 mm -- and an STL meshed finer reads that far
    proud of it. A tolerance under it puts that band in the clusters.

    Measured on the CI runner: the template's printables against the STLs the
    hub wrote of them (5 000 triangles, up to 5 M cells), 0.5-1.0 s and up to
    0.13 GiB over what the process held; with a hole cut into the model, 2.8 s.
    Four scans of bought parts against their cards' bodies (380 000 to
    660 000 faces, holes of 16 000 to 48 000 edges, some running round the
    whole outline) at the 400 000 cells an open mesh is held to, a cell of
    0.46 to 0.71 mm: 49 to 115 s and up to 1.3 GiB over the process, nearly
    all of it the winding number. A build has 300 s for everything, the model
    and `deviation` included (`buildproc.limits`).
    """
    where = "volume_difference"
    if tolerance <= 0:
        raise ValueError(
            f"{where}: tolerance is {tolerance!r}. It is how close to a surface "
            "a difference is the surface's own noise, in millimetres, and the "
            "grid's margin and the line between a layer and a lump are drawn "
            "from it: at zero or less every cell a tessellation leaves on the "
            "wrong side of a face becomes a cluster.")

    import numpy
    from scipy import ndimage

    model_soup = _model_soup(model, tolerance, where)
    vertices = numpy.asarray(mesh.vertices, dtype=float)
    faces = numpy.asarray(mesh.faces, dtype=numpy.int64)
    mesh_soup = vertices[faces]
    cap = _cap(vertices, faces)
    closed = len(cap) == 0
    warnings = []

    corners = model_soup.reshape(-1, 3)
    if box is None:
        margin = max(_GRID_MARGIN, _GRID_MARGIN_TOLERANCES * tolerance)
        lo = numpy.minimum(corners.min(axis=0), vertices.min(axis=0)) - margin
        hi = numpy.maximum(corners.max(axis=0), vertices.max(axis=0)) + margin
    else:
        lo, hi = (numpy.asarray(end, dtype=float) for end in box)
    extent = hi - lo
    size = float(cell) if cell is not None else max(
        tolerance / 2.0,
        float((corners.max(axis=0) - corners.min(axis=0)).max()) / _CELLS_PER_SIDE)
    limit, reason = ((_GRID_CELLS, "a build can hold") if closed else (
        _OPEN_GRID_CELLS, "an open mesh's winding number can be summed over in "
        "its share of a build's time"))
    if numpy.ceil(extent / size).prod() > limit:
        asked = size
        size = float((extent.prod() / limit) ** (1.0 / 3.0))
        while numpy.ceil(extent / size).prod() > limit:
            size *= 1.001
        warnings.append(
            f"a {asked:.4g} mm cell would take {numpy.ceil(extent / asked).prod():.3g} "
            f"cells, over the {limit} {reason}; the cell is {size:.4g} mm "
            "instead. Give a box round the zone in question for a finer one.")
    shape = tuple(int(n) for n in numpy.ceil(extent / size))
    unit = size ** 3

    def centres(index):
        return lo + (numpy.stack(numpy.unravel_index(index, shape), axis=1) + 0.5) * size

    in_model = _filled(model_soup, lo, size, shape, signed=True) > 0.5
    if closed:
        in_mesh = _filled(mesh_soup, lo, size, shape, signed=False)
        out_mesh = ~in_mesh
        mesh_volume = abs(float(numpy.einsum(
            "ij,ij->i", mesh_soup[:, 0],
            numpy.cross(mesh_soup[:, 1], mesh_soup[:, 2])).sum()) / 6.0)
    else:
        turns = _filled(numpy.concatenate([mesh_soup, cap]), lo, size, shape,
                        signed=True)
        turns -= _fast_winding(_sliced(cap, _CAP_SLICE_CELLS * size), lo, size, shape)
        in_mesh, out_mesh = turns > _UNSURE[1], turns < _UNSURE[0]
        mesh_volume = None
    unsure = ~in_mesh & ~out_mesh

    solids = [solid for part in _shapes(model, where) for solid in part.Solids()]
    model_volume = (solids[0].fuse(*solids[1:]) if len(solids) > 1 else solids[0]).Volume()
    grid_error = {}
    for body, inside, exact, ends in (
            ("model", in_model, model_volume, corners),
            ("mesh", in_mesh, mesh_volume, vertices)):
        whole = bool((ends.min(axis=0) >= lo).all() and (ends.max(axis=0) <= hi).all())
        grid_error[body] = (abs(int(inside.sum()) * unit - exact) / exact
                            if exact is not None and whole else None)
        if grid_error[body] is not None and grid_error[body] > _GRID_ERROR:
            warnings.append(
                f"the grid reads the {body}'s volume {grid_error[body]:.2%} off its "
                f"exact volume, over {_GRID_ERROR:.0%}: a fill this far off its "
                "exact volume may be wrong, and the shares are no finer than "
                f"that. Give a smaller cell (now {size:.4g} mm), with a box round "
                "the zone in question if the grid grows past its limit.")

    extra, lacking = in_model & out_mesh, in_mesh & ~in_model
    index = numpy.flatnonzero(extra | lacking)
    near = numpy.zeros(index.size, dtype=bool)
    if index.size:
        points = centres(index)
        for soup in (model_soup, mesh_soup):
            near[~near] = _near(points[~near], soup, tolerance)
    noise = numpy.zeros(shape, dtype=bool)
    noise.flat[index[near]] = True
    extra &= ~noise
    lacking &= ~noise

    def total(mask):
        cells = int(numpy.count_nonzero(mask))
        return {"volume": cells * unit, "share": cells * unit / model_volume}

    found = []
    for kind, mask in (("mesh_only", lacking), ("model_only", extra)):
        labels, count = ndimage.label(mask)
        if not count:
            continue
        sizes = numpy.bincount(labels.reshape(-1), minlength=count + 1)[1:]
        found += [(int(n) * unit, kind, labels, k + 1, at)
                  for k, (n, at) in enumerate(zip(sizes, ndimage.find_objects(labels)))]
    found.sort(key=lambda item: -item[0])
    listed = [item for item in found if item[0] >= _LISTED_VOLUME]
    if len(listed) > clusters:
        over = sum(item[0] > _FLAGGED_VOLUME for item in listed[clusters:])
        warnings.append(
            f"{len(listed)} clusters of {_LISTED_VOLUME} mm3 or more, {clusters} "
            f"listed; {over} of the rest are over {_FLAGGED_VOLUME} mm3. Pass a "
            "larger `clusters` to see them.")

    return types.SimpleNamespace(
        cell=size,
        smallest=2.0 * size,
        model_volume=model_volume,
        mesh_volume=mesh_volume,
        mesh_closed=closed,
        grid_error=grid_error,
        mesh_only=total(lacking),
        model_only=total(extra),
        unsure=total(unsure),
        near_surface=total(noise),
        clusters=[_cluster(kind, labels, label, at, lo, size, tolerance)
                  for _, kind, labels, label, at in listed[:clusters]],
        warnings=warnings)


# --------------------------------------------------------------------------
# 10. How a part moves: a joint, and the positions along it
# --------------------------------------------------------------------------
#
# A joint is declared once in model.py and used twice: on a reference or a
# group in views(), where the viewer's slider moves the part along it without a
# rebuild, and in checks(), where `sweep` hands `swept_clearance` the part at
# stops along the same travel. Value 0 is where the view's `at` already puts
# the part, so every gate sees the joint at 0 and nothing else; the geometry
# (origin, axis) is in the view's frame with every joint at 0. A third kind,
# the explosion, is one percentage slider that moves every entry it sits on
# along that entry's own vector.

def _three_numbers(value, field, where):
    """`origin`, `axis` or `travel` -> three finite floats, or a ValueError."""
    numbers = list(value) if isinstance(value, (list, tuple)) else None
    if (numbers is None or len(numbers) != 3
            or any(isinstance(number, bool)
                   or not isinstance(number, (int, float))
                   or not math.isfinite(number) for number in numbers)):
        raise ValueError(
            f"{where}: {field} is {value!r}, which is not three finite "
            f"numbers. Write it as a tuple in the view's frame: "
            f"{field}=(0, 0, 1).")
    return tuple(float(number) for number in numbers)


class Joint:
    """One degree of freedom of a part: a hinge, a slide or an explosion.

    Made by `revolute`, `slider` or `explode`, not directly. Every attribute
    is plain floats, so the build writes it into the view file without a
    kernel:

      * `id` -- the name the view file and the poses call it by;
      * `type` -- "revolute", "slider" or "explode";
      * `origin` -- a point on the hinge's axis, None on a slider and on an
        explosion;
      * `axis` -- a unit vector, normalised here; None on an explosion;
      * `limits` -- `(lo, hi)`, degrees on a hinge and millimetres on a slide,
        with `lo <= 0 <= hi`; always (0, 100) percent on an explosion;
      * `travel` -- the entry's own vector in millimetres, set by `by()` on an
        explosion and None on every other kind.
    """

    def __init__(self, id, type, *, origin, axis, limits):
        where = f"checklib.{type}({id!r})"
        if type not in ("revolute", "slider", "explode"):
            raise ValueError(
                f"Joint({id!r}): type is {type!r}. A joint is a hinge, a "
                "slide or an explosion: make it with checklib.revolute(...), "
                "checklib.slider(...) or checklib.explode(...).")
        if not isinstance(id, str) or not id:
            raise ValueError(
                f"{where}: the id is {id!r}, and it has to be a non-empty "
                "string. The view file names the joint by it, on every part "
                "it moves and in every pose that sets it.")
        if type == "revolute":
            origin = _three_numbers(origin, "origin", where)
        if type != "explode":
            axis = _three_numbers(axis, "axis", where)
            length = math.hypot(*axis)
            if length == 0:
                raise ValueError(
                    f"{where}: axis is {axis!r}, which names no direction -- "
                    "a part turns ABOUT something and slides ALONG "
                    "something.")
        bounds = list(limits) if isinstance(limits, (list, tuple)) else None
        if (bounds is None or len(bounds) != 2
                or any(isinstance(bound, bool)
                       or not isinstance(bound, (int, float))
                       or not math.isfinite(bound) for bound in bounds)):
            raise ValueError(
                f"{where}: limits is {limits!r}, which is not two finite "
                "numbers. Write it as limits=(lo, hi), degrees on a hinge and "
                "millimetres on a slide.")
        lo, hi = float(bounds[0]), float(bounds[1])
        if not lo < hi:
            raise ValueError(
                f"{where}: limits is ({lo:g}, {hi:g}), and the low end has to "
                "be below the high one, or there is no travel to move along.")
        if not lo <= 0 <= hi:
            raise ValueError(
                f"{where}: limits is ({lo:g}, {hi:g}), which leaves out 0. "
                "Value 0 is where the view's `at` puts the part -- what the "
                "view shows and every gate checks -- so it has to be a "
                "position on the travel. Measure the limits from there.")
        self.id = id
        self.type = type
        self.origin = origin if type == "revolute" else None
        self.axis = (None if type == "explode"
                     else tuple(component / length for component in axis))
        self.limits = (lo, hi)
        self.travel = None

    def by(self, travel):
        """This explosion with `travel` as the entry's own vector.

            EXPLODE = checklib.explode("explode")
            {"group": "board", "parts": [...], "joint": EXPLODE.by((0, 0, 30))}

        `travel` is millimetres in the view's frame with every joint at 0,
        reached at 100 %. A zero vector keeps the entry in place.
        """
        where = f"checklib.{self.type}({self.id!r}).by"
        if self.type != "explode":
            raise ValueError(
                f"{where}: a hinge or a slide moves every entry it is on the "
                "same way, so it takes no travel of its own. by() belongs to "
                "checklib.explode(...), where each entry goes its own way.")
        joint = copy.copy(self)
        joint.travel = _three_numbers(travel, "travel", where)
        return joint

    def location(self, value):
        """The motion at `value` as a cq.Location, in the view's frame.

        A hinge turns `value` degrees about `axis` through `origin`; a slide
        shifts `value` millimetres along `axis`. Apply it on top of where the
        view puts the part: `shape.moved(joint.location(55))`. An explosion
        has no single motion -- each entry moves by its own `by()` vector --
        so it has no location.
        """
        if self.type == "explode":
            raise ValueError(
                f"checklib.explode({self.id!r}).location: an explosion has no "
                "single motion, because each entry moves by its own by() "
                "vector. Place the entry at value/100 of that vector yourself.")
        import cadquery as cq
        from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec

        value = float(value)
        motion = gp_Trsf()
        if self.type == "revolute":
            motion.SetRotation(gp_Ax1(gp_Pnt(*self.origin), gp_Dir(*self.axis)),
                               math.radians(value))
        else:
            motion.SetTranslation(gp_Vec(*(component * value
                                           for component in self.axis)))
        return cq.Location(motion)

    def sweep(self, obj, stops=12):
        """`obj` at `stops` evenly spaced values from lo to hi, both ends in.

            problems += checklib.swept_clearance(
                HINGE.sweep(lid_as_assembled(), stops=12), build_base(),
                names=("lid", "base"))

        `obj` is the part where the view puts it -- at 0 -- and every body of
        it moves, as `at` moves a reference in a view: a Workplane comes back a
        Workplane holding all of its bodies, a Shape a Shape. The positions are
        the ones the viewer's slider runs through, so the check and the picture
        are one travel.
        """
        # The count is checked before any geometry, so it answers on a machine
        # without the kernel.
        if stops < 2:
            raise ValueError(
                f"checklib.{self.type}({self.id!r}).sweep: stops is "
                f"{stops!r}. A sweep is the part at several positions along "
                "its travel, both ends included, so it takes at least two; "
                "ten to twenty is the useful range.")
        shapes = _shapes(obj, f"checklib.{self.type}({self.id!r}).sweep")
        lo, hi = self.limits
        positions = []
        for index in range(stops):
            share = index / (stops - 1)
            # Weighted rather than `lo + (hi - lo) * share`, so the last stop
            # is `hi` exactly and not `hi` plus a rounding error.
            location = self.location(lo * (1 - share) + hi * share)
            moved = [shape.moved(location) for shape in shapes]
            positions.append(obj.newObject(moved) if hasattr(obj, "newObject")
                             else moved[0])
        return positions


def revolute(id, *, origin, axis, limits):
    """A hinge: the part turns about `axis` through `origin`, `limits` in degrees.

        HINGE = checklib.revolute("hinge", origin=(0, -WIDTH / 2, HEIGHT),
                                  axis=(1, 0, 0), limits=(0, 110))

    `origin` and `axis` are in the view's frame with every joint at 0, and 0
    is where the view's `at` puts the part. Positive turns by the right hand
    about `axis`.
    """
    return Joint(id, "revolute", origin=origin, axis=axis, limits=limits)


def slider(id, *, axis, limits):
    """A slide: the part moves along `axis`, `limits` in millimetres.

        DRAWER = checklib.slider("drawer", axis=(0, 1, 0), limits=(0, 80))

    `axis` is in the view's frame, and 0 is where the view's `at` puts the
    part.
    """
    return Joint(id, "slider", origin=None, axis=axis, limits=limits)


def explode(id):
    """An explosion: one slider, 0..100 percent, that moves each entry its own way.

        EXPLODE = checklib.explode("explode")
        {"group": "board", "parts": [...], "joint": EXPLODE.by((0, 0, 30))}

    Put `EXPLODE.by(vector)` on every entry that comes apart. 0 is where the
    view's `at` puts each entry, 100 is each entry its full vector away, in
    millimetres in the view's frame. A pose `{"explode": 100}` is the fully
    exploded picture.
    """
    return Joint(id, "explode", origin=None, axis=None, limits=(0, 100))


# --------------------------------------------------------------------------
# Check units: one check, named, with the builders it needs
# --------------------------------------------------------------------------
#
# `checks()` is one function, so one process's work, and on the hub it is
# 47-95% of a build's wall clock. A unit is one check pulled out under its own
# name with the builders it needs, so the build can run several in parallel
# processes, each with a budget. `cadbuild.checkunits` runs them; registration
# and record keeping live here because they are this module's state.
#
# `needs` maps the check's own parameter names to top-level builders, never to
# keys of parts(): the catalogue is computed whole, so taking one part out of
# it builds all of them. The builders are the `@cache` functions a model
# already writes (`model_template/model.py`: `build_base`, `build_lid`), and a
# worker's cache makes them cheap across its units.


# One registered unit. A namedtuple so a field typo is an AttributeError, not
# a silent None; private, since a model never constructs one.
_Unit = collections.namedtuple("_Unit", "name func needs")

# Every unit `check` has registered, by name, in registration order. Cleaned,
# like the three records above, by an autouse fixture
# (tests/cadbuild/conftest.py): a unit left by one test would run in the next
# test's build against a model that never defined it.
_UNITS = {}


def check(name, needs=None):
    """Register one check as a UNIT the build may run in a process of its own.

        @checklib.check("lip joint", needs={"body": build_body, "lid": build_lid})
        def check_lip_joint(body, lid):
            assert lip_overlap(body, lid) > MIN_LIP, "lip joint too shallow"

    `name` is what the build log calls it -- in the timings table, and in the
    refusal when it fails. `needs` maps this check's OWN PARAMETER NAMES to the
    top-level builders that produce those arguments; the two lines a `checks()`
    opens with --

        base = build_base()
        lid = build_lid()

    -- are literally what becomes one `needs`. It is not a selection out of
    parts(): the catalogue is computed whole, so naming a part of it would
    build every part of the model.

    The function is returned UNCHANGED, so a model can still call it directly.

    A unit reports by RAISING -- an `assert` with a message is the intended way.
    Its budget is per unit and is enforced by killing the worker running it
    (`cadbuild.checkunits`), so a check that never returns costs minutes and one
    worker instead of the build's whole wall clock.

    Everything is validated at the `@`, not at the call, because the call
    happens in another process: a mismatched `needs` key would otherwise be a
    bare TypeError from a worker after the geometry phase.
    """
    if not isinstance(name, str) or not name.strip():
        got = "a blank string" if isinstance(name, str) else type(name).__name__
        raise TypeError(
            f"checklib.check() takes the name the build log will call this "
            f"check by, got {got}. It is a heading in the timings table and "
            f"the subject of the refusal when the check fails. Write it as "
            f"`@checklib.check('lip joint', needs={{...}})`.")
    mapping = {} if needs is None else needs
    if not isinstance(mapping, dict):
        raise TypeError(
            f"checklib.check({name!r}) takes `needs` as a dict mapping this "
            f"check's own parameter names to the builders that produce them, "
            f"got {type(needs).__name__}.")

    def register(func):
        if name in _UNITS:
            raise ValueError(
                f"checklib.check({name!r}) is registered twice. The name is "
                f"what the timings table and the refusal call this check, so "
                f"two of them would report as one -- give each its own name.")
        try:
            parameters = list(inspect.signature(func).parameters)
        except (TypeError, ValueError) as exc:
            raise TypeError(
                f"checklib.check({name!r}) cannot read the parameters of "
                f"{getattr(func, '__name__', func)!r}, so it cannot say "
                f"whether `needs` fills them: {exc}") from exc
        expected, given = set(parameters), set(mapping)
        if expected != given:
            missing = sorted(expected - given)
            extra = sorted(given - expected)
            raise ValueError(
                f"checklib.check({name!r}): `needs` and the parameters of "
                f"{getattr(func, '__name__', func)!r} do not match. "
                + (f"No builder is given for {missing}. " if missing else "")
                + (f"{extra} is in `needs` and is not a parameter of the "
                   f"check -- `needs` names the check's OWN arguments, not "
                   f"keys of parts(). " if extra else "")
                + f"The check takes {parameters or 'nothing'} and `needs` "
                  f"names {sorted(given) or 'nothing'}.")
        not_callable = sorted(key for key, value in mapping.items()
                              if not callable(value))
        if not_callable:
            raise TypeError(
                f"checklib.check({name!r}): {not_callable} in `needs` "
                f"is not callable. A value there is the BUILDER -- the "
                f"function itself, `build_lid` and not `build_lid()` -- "
                f"because the build calls it in the worker that runs this "
                f"check, once per worker rather than once per model.")
        _UNITS[name] = _Unit(name, func, dict(mapping))
        return func

    return register


def registered_units():
    """`{name: unit}` for every unit `check` has registered so far.

    A copy, for `recorded_sections()`'s reason: the caller must not be handed
    the registry the build is about to run out of.
    """
    return dict(_UNITS)


def _take_records():
    """The three records as they stand, EMPTIED -- the worker's half of a merge.

    Private: the root shim re-exports every public name, and a public one
    would let a model wipe the interference and clearance numbers from its own
    metrics.json.

    Called once per unit in a worker, so it returns that unit's own
    contribution; resending the accumulated record would make the parent add
    sections' seconds again for every later unit.
    """
    taken = (dict(_INTERFERENCE), dict(_SECTIONS),
             {label: dict(record) for label, record in _CLEARANCE.items()})
    _INTERFERENCE.clear()
    _SECTIONS.clear()
    _CLEARANCE.clear()
    return taken


def _merge_records(interference, sections, clearance):
    """Fold one worker's records into this process's, each by its OWN rule.

    Interference is keyed by pair (a pair measured twice measures the same),
    clearance by label (the last to arrive replaces earlier ones), and sections
    sum (a label in two units is one row with the total, as in a single-process
    run).

    "Last" is whichever worker reported last, which is nondeterministic: two
    sweeps under one label may leave either number. Give each sweep its own
    label.

    Without this the records stay in the worker, and metrics.json has empty
    `interference_mm3` and `clearance` with nothing going red.
    """
    _INTERFERENCE.update(interference)
    for label, seconds in sections.items():
        _SECTIONS[label] = _SECTIONS.get(label, 0.0) + seconds
    _CLEARANCE.update(clearance)
