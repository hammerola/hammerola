"""Whether a symbol and its footprint describe the same part, for audit.py: pins without a pad, pads without a pin, pads numbered clockwise, transistors and crystals with the legs of another package, diodes whose anode sits on the cathode's pad, pins that differ from the datasheet note; with the footprint libraries and the pad geometry those rules need.
usage: import audit_pads; audit_pads.Matcher(footprints, stock_symbols).check(pair)   (no command line)
needs: python3; sch.py, audit_names.py and audit_symbols.py beside this file"""
# Ported from kicad-terrarium, under the MIT License:
#
# Copyright (c) 2026 Mo Hassan
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
# documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
# rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
# persons to whom the Software is furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
# Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
# WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
# COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
# OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
import functools, glob, math, os, re
from collections import namedtuple
from statistics import median_low

import sch
from audit_names import (compare_pins, fitting_symbol, is_ground, is_left_out, is_shell, is_thermal_pad, listed, numbered,
                         numbers_differ, pads_left_over, wrong_order)
from audit_symbols import numbers, point, value, walk, words

DIODE_LIBRARIES = ("Diode_SMD", "Diode_THT", "LED_SMD", "LED_THT")
_CHIP = re.compile(r"(U|IC|Q)\d")
_CONNECTOR = re.compile(r"(J|P|CN|CONN?|USB)\d")
_ACTIVE_PART = re.compile(r"(U|IC|Q|D|X|Y)\d")


def is_active(ref):
    """Whether a part is a chip, a transistor, a diode or a crystal, going by its reference."""
    return _ACTIVE_PART.match(ref) is not None


def is_chip_or_transistor(ref):
    return _CHIP.match(ref) is not None


# ---------------------------------------------------------------- one footprint, a .kicad_mod file's or the board's copy
def copper_layers(pad):
    """The layers on which a pad has copper. Without a list of layers it has some on all."""
    layers = sch.kid(pad, "layers")
    return {"*.Cu"} if layers is None else {w for w in words(layers) if w.endswith(".Cu")}


def _soldered(footprint):
    return [p for p in sch.kids(footprint, "pad") if p[2] != "np_thru_hole" and copper_layers(p)]


def is_outline(footprint):
    """Whether a footprint only shows where a part is, and nothing gets soldered there."""
    return not _soldered(footprint)


def pad_names(footprint):
    """The pads a pin can connect to, each once. KiCad takes the number away from a pad without copper, such as an
    opening in the solder paste, and from a hole without plating."""
    return list(dict.fromkeys(p[1] for p in _soldered(footprint) if p[1]))


def is_through_hole(footprint):
    """Whether every pad that a pin can connect to has a hole for it."""
    return {p[2] for p in sch.kids(footprint, "pad") if p[1]} == {"thru_hole"}


def is_mounting_pad(name):
    """Whether a pad only holds the part, going by the usual names. KiCad's own is MP."""
    return name.startswith(("MP", "MH", "MECH"))


# An upright rectangle in mm, y down; hole: the narrowest width of the pad's hole, 0 without one.
Pad = namedtuple("Pad", "name x y area hole")
_EXACT = 1e-6


def _rotated(x, y, degrees):
    a = math.radians(degrees)
    return x * math.cos(a) + y * math.sin(a), y * math.cos(a) - x * math.sin(a)


def _read_pad(node, turned):
    """One pad, placed by its hole if it has one and by its copper otherwise, as wide and as high as it is through its
    middle. The board's copy adds the angle of the footprint to that of each pad, so turned takes it off."""
    x, y, angle = numbers(sch.kid(node, "at"), 3)
    angle -= turned
    width, height = numbers(sch.kid(node, "size"), 2)
    drill = sch.kid(node, "drill") or []
    holes = [float(w) for w in words(drill) if w != "oval"]
    right, down = numbers(sch.kid(drill, "offset") if drill else None, 2)
    across, along = [right - width / 2, right + width / 2], [down - height / 2, down + height / 2]
    for shapes in sch.kids(node, "primitives"):
        for corner in walk(shapes):
            if corner[0] in ("xy", "start", "mid", "end"):
                right, down = numbers(corner, 2)
                across.append(right)
                along.append(down)
    if not holes:
        right, down = _rotated((max(across) + min(across)) / 2, (max(along) + min(along)) / 2, angle)
        x, y = x + right, y + down
    width, height = max(across) - min(across), max(along) - min(along)
    level, upright = (max(abs(part), _EXACT) for part in _rotated(1, 0, angle))
    area = min(width / level, height / upright) * min(width / upright, height / level)
    return Pad(node[1], x, y, area, min(holes, default=0.0))


def _on_each_side(footprint):
    """The named copper pads that the part meets, and those only on the other side of the board."""
    turned, other = numbers(sch.kid(footprint, "at"), 3)[2], "F.Cu" if value(footprint, "layer") == "B.Cu" else "B.Cu"
    near, far = [], []
    for node in _soldered(footprint):
        if node[1]:
            (far if copper_layers(node) == {other} else near).append(_read_pad(node, turned))
    return near, far


def read_pads(footprint):
    """The named copper pads as the part meets them. A thermal pad often has copper on the other side too, which no
    lead ever touches."""
    near, far = _on_each_side(footprint)
    names = {p.name for p in near}
    return near + [p for p in far if p.name not in names]


def is_reversible(footprint):
    """Whether a footprint has the same pads on both sides, for a part on either of them. A single one says nothing,
    because the thermal pad of a chip often has copper on the back."""
    near, far = _on_each_side(footprint)
    return len({p.name for p in near} & {p.name for p in far}) > 1


def thermal_pad(pads):
    """The name of the largest pad if it lies in the middle of all others."""
    largest = max(pads, key=lambda p: p.area, default=None)
    others = [p for p in pads if p.name != largest.name] if largest else []
    if len(others) < 4:
        return None
    inside = all(min(getattr(p, c) for p in others) < getattr(largest, c) < max(getattr(p, c) for p in others) for c in "xy")
    return largest.name if inside else None


def tab(pads):
    """The name of the pad for the tab of a package, which is at least twice as large as the others."""
    largest = max(pads, key=lambda p: p.area, default=None)
    others = [p.area for p in pads if p.name != largest.name] if largest else []
    return largest.name if others and largest.area >= 2 * max(others) else None


def _runs_clockwise(pads):
    """Whether pads 1, 2, 3 and so on go round the part clockwise, seen from above. A pad in the middle is left out, and
    so are those much larger than most, such as the tabs of a plug. Pads that are not one round trip, such as the two
    rows of a pin header, get no verdict."""
    if len(pads) < 5:
        return False
    middle = [(min(getattr(p, c) for p in pads) + max(getattr(p, c) for p in pads)) / 2 for c in "xy"]
    largest = 2 * median_low(p.area for p in pads)
    counted, outermost = set(), {}
    for p in pads:
        if not p.name.isdecimal():
            continue
        counted.add(int(p.name))
        if p.area <= largest:
            x, y = p.x - middle[0], middle[1] - p.y
            place = math.hypot(x, y), math.atan2(y, x)
            outermost[int(p.name)] = max(place, outermost.get(int(p.name), place))
    if not outermost or counted != set(range(1, len(counted) + 1)):
        return False
    edge = 0.2 * max(distance for distance, _ in outermost.values())
    angles = [angle for _, (distance, angle) in sorted(outermost.items()) if distance > edge]
    if len(angles) < 5:
        return False
    steps = [(later - earlier + math.pi) % math.tau - math.pi for earlier, later in zip(angles, angles[1:] + angles[:1])]
    return max(steps) < 0 and math.isclose(sum(steps), -math.tau, rel_tol=1e-6)


def is_flat_and_clockwise(footprint):
    """Whether a footprint for soldering on the surface has its pads numbered clockwise. One numbered contact may have
    holes, because the thermal pad of a chip often has some."""
    pads = read_pads(footprint)
    drilled = {p.name for p in pads if p.hole}
    is_flat = not drilled or (len(drilled) == 1 and min(drilled).isdecimal())
    return is_flat and _runs_clockwise([p for p in pads if not p.hole])


# ---------------------------------------------------------------- the mark of a diode on the silkscreen
def _is_printed(item):
    return (isinstance(item, list) and item[0] in ("fp_line", "fp_poly", "fp_rect", "fp_arc")
            and (value(item, "layer") or "").endswith((".SilkS", ".Silkscreen")))


def _printed_places(footprint):
    """How far to the left and right the silkscreen reaches. These places are the same on both sides of a board, because
    a part is turned over from top to bottom."""
    return {round(numbers(corner, 1)[0], 2) + 0.0 for item in footprint[1:] if _is_printed(item)
            for corner in walk(item) if corner[0] in ("xy", "start", "mid", "end")}


def _lean(footprint):
    """How far the silkscreen is off the middle, as a share of the way to a pad: below zero it is nearer to pad 1. A
    long line counts more than a short one."""
    places = [[point(sch.kid(p, "at")) for p in sch.kids(footprint, "pad") if p[1] == name] for name in "12"]
    if not all(places):
        return 0
    (ax, ay), (bx, by) = ((sum(x for x, _ in ps) / len(ps), sum(y for _, y in ps) / len(ps)) for ps in places)
    half = math.dist((ax, ay), (bx, by)) / 2
    long = off = 0.0
    for line in footprint[1:] if half else ():
        if _is_printed(line) and line[0] != "fp_rect":
            corners = [point(n) for n in walk(line) if n[0] in ("start", "mid", "end", "xy")]
            for (x0, y0), (x1, y1) in zip(corners, corners[1:]):
                size = math.dist((x0, y0), (x1, y1))
                right, down = (x0 + x1 - ax - bx) / 2, (y0 + y1 - ay - by) / 2
                long += size
                off += size * (right * (bx - ax) + down * (by - ay)) / (2 * half * half)
    return off / long if long else 0


def is_marked_alike(footprint, other):
    """Whether two versions of a diode's footprint have the mark for the cathode at the same pad. KiCad has drawn many
    of them anew over the years, but always with the mark on the same side."""
    if _printed_places(footprint) == _printed_places(other):
        return True
    one, two = _lean(footprint), _lean(other)
    return min(abs(one), abs(two)) > 0.1 and (one < 0) == (two < 0)


# ---------------------------------------------------------------- libraries
def library_rows(table):
    """{nickname: uri} of a project's fp-lib-table or sym-lib-table; {} without the file."""
    if not os.path.isfile(table):
        return {}
    with open(table, encoding="utf-8") as fh:
        return {value(row, "name"): value(row, "uri") or "" for row in sch.kids(sch.parse(fh.read()), "lib")}


class Footprints:
    """The footprint libraries of a project: its own fp-lib-table, then KiCad's. A footprint is "library:name"."""

    def __init__(self, project, stock):
        self.stock, self.folders = stock, {}
        for nickname, uri in library_rows(os.path.join(project, "fp-lib-table")).items():
            path = re.sub(r"\$\{KICAD\d*_FOOTPRINT_DIR\}", lambda _: stock, uri.replace("${KIPRJMOD}", project))
            self.folders[nickname] = os.path.normpath(os.path.join(project, path))
        self.read = functools.lru_cache(maxsize=None)(self._read)

    def _stock_file(self, footprint):
        library, _, name = footprint.partition(":")
        return os.path.join(self.stock, library + ".pretty", name + ".kicad_mod")

    def ships(self, footprint):
        """Whether the installed KiCad has a footprint of this library and name."""
        return ":" in footprint and os.path.isfile(self._stock_file(footprint))

    def is_kicads(self, footprint):
        """Whether the name means KiCad's own footprint in this project, and not one behind the same nickname."""
        library = footprint.partition(":")[0]
        own = os.path.join(self.stock, library + ".pretty")
        return self.folders.get(library, own) == own and self.ships(footprint)

    def _read(self, path):
        with open(path, encoding="utf-8") as fh:
            return sch.parse(fh.read())

    def get(self, footprint):
        """The footprint as its library has it, or None if no library here does."""
        library, _, name = footprint.partition(":")
        folder = self.folders.get(library) or os.path.join(self.stock, library + ".pretty")
        path = os.path.join(folder, name + ".kicad_mod")
        return self.read(path) if library and name and os.path.isfile(path) else None

    def kicads_diode(self, name):
        """KiCad's own footprint for a diode or an LED of this name, or None."""
        return next((self.read(self._stock_file(f)) for f in ("%s:%s" % (lib, name) for lib in DIODE_LIBRARIES)
                     if self.ships(f)), None)

    def counts_clockwise(self, name):
        """Whether KiCad has a footprint of this name that is numbered clockwise as well. A copy of it may be in any
        library."""
        return any(is_flat_and_clockwise(self.read(p))
                   for p in glob.glob(os.path.join(self.stock, "*.pretty", glob.escape(name) + ".kicad_mod")))


# ---------------------------------------------------------------- a symbol on its footprint
class Pair:
    """One part: its symbol, its footprint, its datasheet note, and what the sheets and the board say about them.

    ref; symbol: the symbol's name; pins {number: name}; footprint "library:name", ":name" if the project names no
    library, "" for a part that only its note can be compared with; module: the footprint as its library has it, or
    None; copies: the part's footprints on the board, or None; note: the datasheet note or None; unconnected: the pins
    that lead nowhere or are marked so, and may have no pad; placed: the pads the part has on the board without those
    somebody connected there without a pin, or None; anode_first: pin 1 is the anode of a diode and pin 2 the cathode;
    suits_other_way: its connections make more sense the other way round; redrawn: the board has another silkscreen than
    the library, where a diode has its mark; shipped: KiCad's own symbol asks for this footprint; both_ways: a diode
    without a right way round; kicads: pins_of_known_part of the part, or None; wired_to_fit: a transistor with its legs
    in another order than its package, but wired as if it had not; borrowed: the part is another one than its symbol is
    named after.

    Of the pins without a pad: reached: another pin with a pad leads to their net; by_hand: somebody gave their net to a
    pad on the board that no pin is numbered for; unused: nothing on the board is connected to them; idle: nothing at
    all is connected to the part."""

    def __init__(self, **facts):
        self.__dict__.update(facts)

    @property
    def place(self):
        """The footprint's name without its library."""
        return self.footprint.partition(":")[2]

    @property
    def shown(self):
        """The footprint as the project writes it."""
        return self.footprint.lstrip(":")

    @functools.cached_property
    def drawn(self):
        """The pads as the library has them or, if it is not here, the board."""
        footprint = self.module or next(iter(self.copies or ()), None)
        return read_pads(footprint) if footprint else []


_ROW_OF_CONTACTS = re.compile(r"_(\d+)x(\d+)(?:_|$)")
_MODULES = ("Module", "RF_Module")
_SAYS_CLOCKWISE = re.compile(r"clockwise|reverse|mirror", re.I)
_MOST_LEFT_OVER = 8  # pads without a pin that a message still names


def pins_in_words(pins, place):
    """The first pins with both of their names, and the numbers of the others."""
    told = ["pin %s (%s) is %s" % (number, name, right or "without a name") for number, name, right in pins]
    if len(pins) <= 5:
        return "%s %s" % (listed(told), place)
    return "%s %s, and %s differ too" % (listed(told[:4]), place, numbered("pin", [p[0] for p in pins[4:]]))


def _beyond(last, leads):
    """The leads of a package that is too large for a part whose last pin is this one. KiCad's symbols for a few chips
    leave out one or two leads at the end that lead nowhere, but not in small packages."""
    more = [lead for lead in leads if int(lead) > last]
    return more if len(more) > 2 or len(leads) <= 8 else []


def _of_symbol(pins, pair):
    return "%s of %s %s" % (numbered("pin", pins), pair.symbol, "has" if len(pins) == 1 else "have")


def _left_for(pair, pads, lost):
    """The pads without a pin that these pins can be meant for. One that only holds the part is for the metal around
    it."""
    left = pads_left_over(pair.pins, pads)
    return left if all(is_shell(p, pair.pins[p]) for p in lost) else [p for p in left if not is_mounting_pad(p)]


class Matcher:
    """Whether a symbol and its footprint describe the same part. An error is only what no harmless reason can explain,
    going by the files; whatever can have one is a question that names the reason."""

    def __init__(self, footprints, stock_symbols):
        self.footprints, self.symbols = footprints, stock_symbols

    def check(self, pair):
        """(level, code, message) of everything that does not match."""
        wrong = None if pair.note else self.wrong_order(pair.pins, pair.footprint)
        if wrong:
            yield self.other_order(pair, wrong)
        for problem in self.pads(pair):
            if not wrong or problem[1] != "pad-without-pin":
                yield problem
        yield from self.reversed_diode(pair)
        if pair.note:
            yield from self.noted_pins(pair, pair.note)
        if pair.module and is_chip_or_transistor(pair.ref):
            yield from self.mirrored(pair)

    # ------------------------------------------------------------ the order of the legs
    def wrong_order(self, pins, footprint):
        """What is wrong if the pins have the order of another package. Only the pads of a footprint that KiCad ships are
        sure to be numbered as usual."""
        return wrong_order(pins, footprint.partition(":")[2]) if self.footprints.ships(footprint) else None

    def other_order(self, pair, wrong):
        if pair.wired_to_fit:
            return ("question", "wrong-pin-order", "%s %s. The wires fit the package. Are only the names in the drawing "
                    "wrong?" % (pair.symbol, wrong))
        better = fitting_symbol(pair.symbol, pair.place, "4" in (pair.placed or pad_names(pair.module or [])))
        fits = ". KiCad's %s fits" % better if better in self.symbols.names else ""
        return "error", "wrong-pin-order", "%s is a symbol for another package. It %s%s" % (pair.symbol, wrong, fits)

    # ------------------------------------------------------------ pins and pads
    def pads(self, pair):
        """Pins and pads that do not meet on the board or, before the part is there, in the library. The board has its
        own copy of each footprint, and that copy is what gets made."""
        drawn = pad_names(pair.module) if pair.module else None
        pads = drawn if pair.placed is None else pair.placed
        if pads is None:
            return
        wired = [n for n in pair.pins if n not in pair.unconnected]
        missing = [n for n in wired if n not in pads]
        if not is_active(pair.ref):
            missing = [n for n in missing if not is_mounting_pad(n)]
        if _CONNECTOR.match(pair.ref) and len(set(pair.pins.values())) > 1:
            # a plug may have the same contact twice, as a USB-C socket has for GND
            reached = {pair.pins[n] for n in wired if n in pads} - {""}
            missing = [n for n in missing if pair.pins[n] not in reached]
        missing = self.needed(pair, pads, drawn or (), [n for n in missing if n not in pair.by_hand])
        if missing:
            asked = list(self.doubtful(pair, pads, missing)) or list(self.left_out(pair, pads, missing))
            yield from asked or self.without_pad(pair, pads, missing, drawn or ())
        elif not pair.shipped:
            yield from self.unused_pads(pair, pads)

    def needed(self, pair, pads, drawn, missing):
        """Those of the pins that have something to lose. While nobody has connected a part, a footprint with enough pads
        that has most of the numbers is good enough. A footprint without any pad left over has none for the metal of a
        plug, because the plug has none or somebody has taken it away on purpose. A tab for the ground is the thermal
        pad as well."""
        if pair.idle and len(missing) < len(pair.pins) <= len(pads):
            return []
        if is_ground(pair.pins.get(tab(pair.drawn), "")):
            missing = [n for n in missing if not (n in pair.reached and is_thermal_pad(pair.pins[n]))]
        if pads_left_over(pair.pins, pads):
            return missing
        return [n for n in missing if n in drawn or not (is_shell(n, pair.pins[n]) or (n == "G" and n in pair.reached))]

    def doubtful(self, pair, pads, missing):
        """Pins the part may not need, if that goes for all that have no pad. A module often has one contact for several
        pins of its chip, and the same chip can come in a package without a thermal pad. Pins that all have the same
        name say nothing, and neither does a name without a letter."""
        reached = {name for n, name in pair.pins.items() if n in pads} if len(set(pair.pins.values())) > 1 else set()
        again = [n for n in missing if pair.pins[n] in reached and re.search(r"[^\W\d_]", pair.pins[n])]
        thermal = [n for n in missing if n not in again and is_thermal_pad(pair.pins[n])]
        if len(again) + len(thermal) < len(missing):
            return
        if again:
            yield ("question", "pin-pad-mismatch", "%s no pad on %s, but %s one. Does the part need them all?" % (
                _of_symbol(again, pair), pair.shown, "another pin with the same name has" if len(again) == 1
                else "others with the same names have"))
        if thermal:
            yield ("question", "pin-pad-mismatch", "%s of %s is a thermal pad, but the footprint %s has none. Is it the "
                   "right package?" % (numbered("pin", thermal), pair.symbol, pair.place))

    def left_out(self, pair, pads, missing):
        """A question about contacts the board may not need, because no connection gets lost: nothing there is connected
        to them, or every net of theirs still reaches the part. The other contact can also be a part of its own, as on
        a key that is one spring on one pad. A row of contacts that is too short is too small, and a pad that is left
        over says that the numbers differ. And who takes a chip's symbol for another part does not need all its pins."""
        used = [n for n in missing if n not in pair.unused]
        contacts = [n for n in missing if not is_shell(n, pair.pins[n])]
        if _left_for(pair, pads, used) if used else numbers_differ(pair.pins, pads, contacts):
            return
        what = "%s no pad on %s" % (_of_symbol(missing, pair), pair.shown)
        if pair.reached.issuperset(used):
            if is_active(pair.ref):
                # KiCad's packages have every lead; its modules may lack a contact, or call it B+
                has_every_lead = pair.footprint.partition(":")[0] not in _MODULES and self.footprints.ships(pair.footprint)
                may_be = (pair.borrowed and not used) or not has_every_lead
            else:
                may_be = _ROW_OF_CONTACTS.search(pair.symbol) is None or all(is_left_out(n, pads) for n in used)
            if may_be:
                them = "it" if len(missing) == 1 else "them"
                yield ("question", "pin-pad-mismatch", "%s, but %s %s. Does the part need %s?" % (
                    what, "no connection gets lost without" if used else "nothing on the board is connected to", them, them))
        elif len(pads) == 1 and not is_active(pair.ref):
            yield "question", "pin-pad-mismatch", what + ", which has only one. Is the other contact a part of its own?"

    def without_pad(self, pair, pads, missing, drawn):
        """The pins that cannot be connected. drawn has the pads of the library's version."""
        lost, outdated = [n for n in missing if n not in drawn], [n for n in missing if n in drawn]
        if lost:
            left = _left_for(pair, pads, lost) or [p for p in pads if p not in pair.pins and not is_mounting_pad(p)]
            beside = (", where %s %s left over" % (numbered("pad", left), "is" if len(left) == 1 else "are")
                      if 0 < len(left) <= _MOST_LEFT_OVER else "")
            yield "error", "pin-pad-mismatch", "%s no pad on %s%s" % (_of_symbol(lost, pair), pair.shown, beside)
        if outdated:
            yield ("error", "pin-pad-mismatch", "%s no pad on the board's copy of %s, but the library's version has it, so "
                   "the board may be out of date" % (_of_symbol(outdated, pair), pair.shown))

    def unused_pads(self, pair, pads):
        """The pads after the last pin. A pad between the others that has no pin is nearly always one that leads nowhere
        in the chip, and the symbol leaves it out; so is one for which KiCad's symbol of the same part has no pin
        either, unless the package has more leads than the part. A pad for cooling is only worth a look if KiCad's
        symbol has a pin for it, or if nothing else is a ground. Whoever draws a footprint knows which pads the part
        has, so on one that is not KiCad's only the leads of a chip count. Plugs and switches have tabs and contacts
        that many designs leave open, so there only a symbol with fewer pins than the 1x04 in the footprint's name
        counts."""
        row = _ROW_OF_CONTACTS.search(pair.place)
        if not pair.pins or not (is_active(pair.ref) or (row and int(row[1]) * int(row[2]) > len(pair.pins))):
            return
        last = max((int(n) for n in pair.pins if n.isdecimal()), default=0)
        middle, large = thermal_pad(pair.drawn), tab(pair.drawn)
        if self.footprints.ships(pair.footprint):
            cooling = {large} - {middle} | ({middle} if any(map(is_ground, pair.pins.values())) else set())
            if pair.kicads:
                connected, last_known = pair.kicads
                wanted = connected | set(_beyond(last_known, {p for p in pads if p.isdecimal()} - {middle, large}))
            else:
                wanted = set(pads) - cooling
            unused = [p for p in pads if (p == middle or (p.isdecimal() and int(p) > last)) and p in wanted]
        elif is_chip_or_transistor(pair.ref):
            unused = _beyond(last, {p.name for p in pair.drawn if p.name.isdecimal() and not p.hole} - {middle, large})
        else:
            unused = []
        known = pair.note.pins if pair.note else {}
        unused = [p for p in unused if p in pads and p not in pair.pins and p not in known and not is_mounting_pad(p)]
        if unused == [middle]:
            yield ("question", "pad-without-pin", "%s has no pin for pad %s, the thermal pad of %s, so nothing connects "
                   "there. Does the datasheet want it connected?" % (pair.symbol, middle, pair.place))
        elif unused:
            yield ("question", "pad-without-pin", "%s has no pin for %s of %s. Does the datasheet say NC there, or is it "
                   "another package?" % (pair.symbol, numbered("pad", unused), pair.place))

    # ------------------------------------------------------------ the way round
    def may_turn_around(self, pair):
        """Whether pin 1 is the anode where KiCad's footprint of this name has the cathode on pad 1."""
        return pair.anode_first and not pair.both_ways and self.footprints.kicads_diode(pair.place) is not None

    def turns_around(self, pair):
        """Whether a diode is fitted the other way round than its symbol has it. Only KiCad's own footprint says so for
        sure, or a copy of it, which keeps its description, and only while the board has the mark on the same side."""
        if not self.may_turn_around(pair) or pair.redrawn:
            return False
        described = value(pair.module or [], "descr")
        return self.footprints.ships(pair.footprint) or bool(
            described and described == value(self.footprints.kicads_diode(pair.place), "descr"))

    def reversed_diode(self, pair):
        """A diode that would be fitted backwards. Two mistakes can also make it right again."""
        if not self.may_turn_around(pair):
            return
        anode = "pin 1 of %s is the anode, but" % pair.symbol
        if not self.turns_around(pair):
            yield ("question", "reversed-diode", "%s in KiCad's own %s pad 1 is the cathode. Which pad has the mark in "
                   "this one?" % (anode, pair.place))
        elif pair.suits_other_way:
            yield ("question", "reversed-diode", "%s pad 1 of %s is the cathode. Its connections suit the footprint, so is "
                   "only the symbol wrong?" % (anode, pair.place))
        else:
            yield ("error", "reversed-diode", "%s pad 1 of %s is the cathode, so the diode would be fitted backwards"
                   % (anode, pair.place))

    def mirrored(self, pair):
        """Pads numbered clockwise, typical of a footprint drawn from below. A few real packages count that way, and
        KiCad's own of the same name says so. A module on pins counts as its maker likes."""
        if not is_flat_and_clockwise(pair.module) or is_reversible(pair.module):
            return
        says_so = _SAYS_CLOCKWISE.search(" ".join([pair.place, *(value(pair.module, t) or "" for t in ("descr", "tags"))]))
        if not says_so and not self.footprints.counts_clockwise(pair.place):
            yield ("question", "mirrored-footprint", "the pads of %s are numbered clockwise, and nearly every chip counts the "
                   "other way. Was it drawn from below?" % pair.place)

    # ------------------------------------------------------------ the datasheet note
    def noted_pins(self, pair, note):
        found = compare_pins(pair.pins, note.pins)
        only = ["%s %s only in %s" % (numbered("pin", ns), "is" if len(ns) == 1 else "are", where)
                for ns, where in ((found.missing, note.shown), (found.extra, "the symbol %s" % pair.symbol)) if ns]
        if only:
            yield "error", "datasheet-pin-mismatch", ", ".join(only)
        if found.swapped:
            yield ("error", "swapped-pins", "the symbol %s has the wrong pins: %s"
                   % (pair.symbol, pins_in_words(found.swapped, "in " + note.shown)))
        if found.renamed:
            yield ("warning", "pin-name-differs", "the symbol %s has other names than %s: %s; check that they mean the same"
                   % (pair.symbol, note.shown, pins_in_words(found.renamed, "there")))
        if found.unnamed:
            yield ("warning", "pin-name-differs", "the symbol %s has no names for %s, so they can't be compared with %s"
                   % (pair.symbol, numbered("pin", found.unnamed), note.shown))
