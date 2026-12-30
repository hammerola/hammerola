"""What the symbols of a design say, for audit.py: the pins of each symbol, the cathode in a diode's drawing, what is at the end of each pin on a sheet, and the pins KiCad's own symbol of the same part has elsewhere.
usage: import audit_symbols; audit_symbols.StockSymbols(FOLDER).find("LM358DR2G")   (no command line; FOLDER = the installed KiCad's symbols folder)
needs: python3; sch.py and audit_names.py beside this file"""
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
import functools, glob, itertools, math, os, re
from collections import Counter, defaultdict, namedtuple
from fnmatch import fnmatchcase

import sch
from audit_names import (ANODE, CATHODE, compare_pins, is_blank, is_ground, is_rail, is_unconnected, same_name)


# ---------------------------------------------------------------- S-expression nodes, as sch.parse gives them
def words(node):
    """The values of a form without the forms inside it."""
    return [w for w in node[1:] if not isinstance(w, list)]


def value(node, tag):
    """The first value of the first form with this tag, or None."""
    return next(iter(words(sch.kid(node, tag) or [])), None)


def numbers(form, count):
    """The first numbers in a form, with zeros for those that are not there: (drill oval 1 2), (at 0 0 unlocked)."""
    found = [float(w) for w in words(form or [])[:count + 1] if w not in ("oval", "unlocked")][:count]
    return found + [0.0] * (count - len(found))


def point(form):
    x, y = numbers(form, 2)
    return round(x, 3), round(y, 3)


def walk(node):
    """A form and everything inside it, in file order."""
    yield node
    for child in node[1:]:
        if isinstance(child, list):
            yield from walk(child)


def is_hidden(item):
    """Whether a pin, or the names of all pins, are not shown: (hide yes), and the bare word hide before KiCad 9."""
    form = sch.kid(item, "hide")
    return next(iter(words(form)), "yes") != "no" if form else "hide" in words(item)


# ---------------------------------------------------------------- what a symbol says about its pins
_STACKED = re.compile(r"\[(.+)\]")
_RANGE = re.compile(r"(\D*)(\d+)-(\D*)(\d+)")
_UNIT_AND_STYLE = re.compile(r"_(\d+)_(\d+)$")

# pins {number: name, several names joined by a slash}; unconnected: pins that lead nowhere inside the part; units
# {number: {unit}}; functions {number: what else a processor's pin can do}; footprint: the one the symbol asks for
Definition = namedtuple("Definition", "pins unconnected units functions is_power footprint")


def pin_numbers(written):
    """The pads one pin stands for. KiCad 10 writes stacked pins as [1,3-5]."""
    stacked = _STACKED.fullmatch(written)
    if stacked is None:
        return {written} if written else set()
    found = set()
    for item in map(str.strip, stacked[1].split(",")):
        span = _RANGE.fullmatch(item)
        if span is None or span[1] != (span[3] or span[1]) or not 0 <= int(span[4]) - int(span[2]) <= 1000:
            found.add(item)
        else:
            found |= {"%s%d" % (span[1], n) for n in range(int(span[2]), int(span[4]) + 1)}
    return found


def unit_and_style(part, symbol):
    """Which unit and body style a part of a symbol is for; zero means all of them."""
    m = _UNIT_AND_STYLE.search(part[1]) if part is not symbol else None
    return (int(m[1]), int(m[2])) if m else (1, 1)


def definition(symbol):
    """One copy of a symbol. A pin can be drawn in several units, with another name or type in each."""
    names, types, units, functions = {}, {}, {}, {}
    for part in (symbol, *sch.kids(symbol, "symbol")):
        unit = unit_and_style(part, symbol)[0]
        for pin in sch.kids(part, "pin"):
            name = value(pin, "name") or ""
            for number in pin_numbers(value(pin, "number") or ""):
                known = names.setdefault(number, {})
                if name not in ("", "~"):
                    known[name] = None
                types.setdefault(number, set()).add(pin[1])
                units.setdefault(number, set()).add(unit)
                others = [words(other)[0] for other in sch.kids(pin, "alternate")]
                if others:
                    functions[number] = others
    return Definition({n: "/".join(known) for n, known in names.items()},
                      frozenset(n for n, kinds in types.items() if kinds == {"no_connect"}), units, functions,
                      sch.kid(symbol, "power") is not None, asked_footprint(symbol))


def asked_footprint(symbol):
    """The footprint a symbol asks for; the last field of several counts."""
    return next((words(p)[1] for p in reversed(sch.kids(symbol, "property")) if words(p)[0] == "Footprint"), None)


def joined(units):
    """All units of a part as one symbol. A unit that somebody edited has a copy of its own."""
    pins = {n: name for d in units for n, name in d.pins.items()}
    return Definition(
        pins, frozenset(n for n in pins if all(n in d.unconnected for d in units if n in d.pins)),
        {n: {u for d in units for u in d.units.get(n, ())} for n in pins},
        {n: of for d in units for n, of in d.functions.items()},
        any(d.is_power for d in units), next((d.footprint for d in units if d.footprint), None))


# ---------------------------------------------------------------- which pin of a diode is its cathode
_NEAR, _STRAIGHT, _MOST_LINES = 0.3, 0.01, 200


def _with_longer(edges):
    """The lines, and also as one what goes straight on where two of them meet: a side of the triangle can consist of
    several lines."""
    found, latest = set(edges), set(edges)
    while latest and len(found) <= _MOST_LINES:
        longer = set()
        for line, other in itertools.product(latest, found):
            if len(line & other) == 1:
                [(x, y)], [(x0, y0)], [(x1, y1)] = line & other, line - other, other - line
                before, after = (x - x0, y - y0), (x1 - x, y1 - y)
                turn = before[0] * after[1] - before[1] * after[0]
                if abs(turn) < _STRAIGHT < before[0] * after[0] + before[1] * after[1]:
                    longer.add(frozenset({(x0, y0), (x1, y1)}))
        latest = longer - found
        found |= latest
    return found


def _edges(parts):
    """The straight lines of a symbol. KiCad closes an area that has a colour inside."""
    found = set()
    for line in (line for part in parts for line in sch.kids(part, "polyline")):
        corners = [point(xy) for pts in sch.kids(line, "pts") for xy in sch.kids(pts, "xy")]
        if value(sch.kid(line, "fill") or ["fill"], "type") not in (None, "none"):
            corners += corners[:1]
        found |= {frozenset(ends) for ends in zip(corners, corners[1:])}
    return _with_longer({edge for edge in found if len(edge) == 2})


def _triangles(edges):
    meeting = defaultdict(set)
    for first, second in edges:
        meeting[first].add(second)
        meeting[second].add(first)
    for corner, others in meeting.items():
        for second, third in itertools.combinations(sorted(others), 2):
            if corner < second and third in meeting[second]:
                yield corner, second, third


def _points_at(triangle, start, end):
    """The pin a triangle points at, if it lies across the way from one pin to the other."""
    long = math.dist(start, end)
    if not long:
        return None
    across, up = (end[0] - start[0]) / long, (end[1] - start[1]) / long
    places = [((x - start[0]) * across + (y - start[1]) * up, (y - start[1]) * across - (x - start[0]) * up)
              for x, y in triangle]
    for tip, first, second in itertools.permutations(places):
        is_level = abs(first[0] - second[0]) < _NEAR and abs(first[1] + second[1]) < _NEAR
        if (abs(tip[1]) < _NEAR < first[1] and is_level and abs(tip[0] - first[0]) >= _NEAR and 0 < tip[0] < long):
            return end if tip[0] > first[0] else start
    return None


def cathode_of(symbol):
    """The number of the pin at the cathode, or None if the symbol does not make it clear: it has other than two pins,
    two triangles that point both ways, or a drawing that contradicts pin names everybody can see. Where the names
    are hidden, whoever wires the part follows the drawing, so the drawing counts."""
    parts = [symbol, *sch.kids(symbol, "symbol")]
    ends, names = {}, {}
    for pin in (pin for part in parts for pin in sch.kids(part, "pin")):
        for number in pin_numbers(value(pin, "number") or ""):
            ends[number], names[number] = point(sch.kid(pin, "at")), (value(pin, "name") or "").strip("~").upper()
    if len(ends) != 2:
        return None
    named = next((k for k, a in itertools.permutations(names) if (names[k], names[a]) != ("", "")
                  and names[k] in {*CATHODE, ""} and names[a] in {*ANODE, ""}), None)
    (first, start), (second, end) = ends.items()
    edges = _edges(parts)
    triangles = _triangles(edges) if len(edges) <= _MOST_LINES else ()
    found = {_points_at(t, start, end) for t in triangles} - {None}
    if len(found) != 1:
        return None if found else named
    drawn, shown = first if start in found else second, sch.kid(symbol, "pin_names")
    if named not in (None, drawn) and not (shown and is_hidden(shown)):
        return None
    return drawn


# ---------------------------------------------------------------- what is at the end of each pin on a sheet
_TURNED = {0: (1, 0, 0, -1), 90: (0, -1, -1, 0), 180: (-1, 0, 0, 1), 270: (0, 1, 1, 0)}


def _spot(form):
    """A place in whole steps of KiCad's resolution."""
    x, y = numbers(form, 2)
    return round(x * 10_000), round(y * 10_000)


def _ends(placement, symbol, unit):
    """Where the pins of a placed symbol end on the sheet, whose y axis points down."""
    at, mirror = sch.kid(placement, "at"), value(placement, "mirror")
    left, top = _spot(at)
    across, over, along, up = _TURNED.get(round(numbers(at, 3)[2]) % 360, _TURNED[0])
    style = int(value(placement, "body_style") or value(placement, "convert") or 1)
    for part in (symbol, *sch.kids(symbol, "symbol")):
        its_unit, its_style = unit_and_style(part, symbol)
        if its_unit in (0, unit) and its_style in (0, style):
            for pin in sch.kids(part, "pin"):
                x, y = _spot(sch.kid(pin, "at"))
                right, down = across * x + over * y, along * x + up * y
                yield pin, (left + (-right if mirror == "y" else right), top + (-down if mirror == "x" else down))


def _attached(sheet):
    """Where a pin can meet something: a wire's end, a junction, a label, a pin of a child sheet."""
    spots = {_spot(xy) for tag in ("wire", "bus") for line in sch.kids(sheet, tag)
             for pts in sch.kids(line, "pts") for xy in sch.kids(pts, "xy")}
    spots |= {_spot(sch.kid(item, "at")) for tag in ("junction", "label", "global_label", "hierarchical_label")
              for item in sch.kids(sheet, tag)}
    spots |= {_spot(sch.kid(pin, "at")) for child in sch.kids(sheet, "sheet") for pin in sch.kids(child, "pin")}
    for entry in sch.kids(sheet, "bus_entry"):
        (left, top), (wide, high) = _spot(sch.kid(entry, "at")), _spot(sch.kid(entry, "size"))
        spots |= {(left, top), (left + wide, top + high)}
    return spots


class PinEnds:
    """The pin numbers one part has on one sheet. joined: something is attached to them; crossed: marked as not
    connected, unless something is attached all the same; stacked {number: the pins that end on the same spot, which
    connects them}."""

    def __init__(self):
        self.drawn, self.crossed, self.joined, self.stacked = set(), set(), set(), {}


def pin_ends(sheet, placed, symbols):
    """{ref: PinEnds} of one sheet. placed: [(form of the placed symbol, ref, unit, name of its copy)]; symbols: the
    sheet's own copies by name."""
    crosses = {_spot(sch.kid(mark, "at")) for mark in sch.kids(sheet, "no_connect")}
    parts = [(ref, i, list(_ends(form, symbols[name], unit)))
             for i, (form, ref, unit, name) in enumerate(placed) if name in symbols]
    # two placements of one sheet repeat a symbol, which does not make its pins meet
    ends = {(end, id(placed[i][0])) for _, i, pins in parts for _, end in pins}
    attached = _attached(sheet) | {end for end, n in Counter(end for end, _ in ends).items() if n > 1}
    found = defaultdict(PinEnds)
    for ref, _, pins in parts:
        same_spot, of_part = defaultdict(set), found[ref]
        for pin, end in pins:
            named = pin_numbers(value(pin, "number") or "")
            same_spot[end] |= named
            of_part.drawn |= named
            # KiCad joins a hidden supply pin with the net of its name
            if end in attached or (pin[1] == "power_in" and is_hidden(pin)):
                of_part.joined |= named
            elif end in crosses:
                of_part.crossed |= named
        for together in same_spot.values():
            for number in together if len(together) > 1 else ():
                of_part.stacked.setdefault(number, set()).update(together)
    return found


# ---------------------------------------------------------------- KiCad's own symbol of the same part
FEWEST_PINS = 3
_MOST_PINS = 100
_MOST_PINS_OF_A_TRANSISTOR = 5
_NOT_ONE_PART = re.compile(r"Connector.*|Device|Diode_Bridge|Fiducial|Graphic|Jumper|Mechanical|Motor|power|Relay.*"
                           r"|Simulation_SPICE|Switch|Transformer|Valve")
_NAMED_WRONG = {("Diode", "BAV99")}  # KiCad's own mistakes: pin 1 is an anode there
_NOT_IN_A_NAME = re.compile(r"[\s_-]")
_MAKER_BEFORE_74 = re.compile(r"[A-Z]{1,4}(?=74[A-Z]{1,4}\d)")
_TWO_ROWS_OF_LEADS = re.compile(r"[a-z]*(DIP|SO|SOIC|SOJ|SOP)(?![a-z])", re.I)
_SHAPES = (re.compile(r"DIP|SOP|SOIC|SOJ|(?<![A-Z])SO(?![A-Z])", re.I), re.compile(r"DFN|SON(?![A-Z])", re.I),
           re.compile(r"QFN|QFP|LCC|LFCSP", re.I), re.compile(r"BGA|WLCSP|DSBGA", re.I))
_LEADS_AT_ITS_ENDS = re.compile(r"TSOP(?!.?II)", re.I)
_THROUGH_HOLE = re.compile(r"DIP|SIP|TO.?\d", re.I)
_ONE_OF_SEVERAL_LINES = re.compile(r"(I/?O|CH|LINE)_?\d*", re.I)
_CHANNEL = re.compile(r"\d+|[A-D]")
# modules, LEDs and transistors come with footprints whose pads have numbers of their own
_NUMBERS_OF_ITS_OWN = re.compile(r"LED|Display|RF_Module|MCU_Module|Transistor|Diode|Converter|Sensor|Audio_Module")
_A_MODULE = re.compile(r"breakout|module|board|shield|socket|adapter|adafruit", re.I)


class KnownPart(namedtuple("KnownPart", "name pins packages")):
    """A part as KiCad has it; packages are its filters for footprints that fit."""

    def is_meant_for(self, footprint):
        return any(fnmatchcase((footprint if ":" in p else footprint.partition(":")[2]).casefold(), p.casefold())
                   for p in self.packages)

    def comes_in(self, footprint):
        """Whether KiCad has these pins for this package. A chip has the same pins in every package with as many leads
        on two sides; a transistor or a small regulator does not."""
        if self.is_meant_for(footprint):
            return True
        if len(self.pins) <= _MOST_PINS_OF_A_TRANSISTOR:
            return False
        return not self.packages or (_TWO_ROWS_OF_LEADS.match(footprint.partition(":")[2]) is not None
                                     and any(map(_TWO_ROWS_OF_LEADS.match, self.packages)))


def _plain(name):
    """A part's name without what people write differently."""
    return _MAKER_BEFORE_74.sub("", _NOT_IN_A_NAME.sub("", name).upper(), count=1)


def is_part_number(name):
    """Whether a name can be that of a part to buy, unlike 10k or LED."""
    plain = _plain(name)
    return len(plain) >= 4 and re.search(r"\d", plain) is not None and re.search(r"[A-Z]", plain) is not None


class StockSymbols:
    """The installed KiCad's symbol libraries. They are 220 MB, so only the names are read from all of them, by their
    place in the text, and a symbol is parsed when a part asks for it."""

    _SYMBOL = b'\n\t(symbol "'

    def __init__(self, folder):
        self.folder, self.known = folder, {}

    @functools.cached_property
    def places(self):
        """{(library, name): (file, where its form starts)}"""
        found = {}
        for path in sorted(glob.glob(os.path.join(self.folder, "*.kicad_sym"))):
            library = os.path.basename(path)[:-len(".kicad_sym")]
            with open(path, "rb") as fh:
                data = fh.read()
            for m in re.finditer(re.escape(self._SYMBOL) + rb'([^"]*)"', data):
                found[library, m[1].decode().replace("{slash}", "/")] = path, m.start()
        return found

    @functools.cached_property
    def libraries(self):
        return {library for library, _ in self.places}

    @functools.cached_property
    def names(self):
        return {name for _, name in self.places}

    @functools.cached_property
    def _by_plain_name(self):
        found = defaultdict(list)
        for library, name in sorted(self.places, key=":".join):
            if not _NOT_ONE_PART.fullmatch(library) and (library, name) not in _NAMED_WRONG:
                found[_plain(name)].append((library, name))
        return found

    @functools.cached_property
    def _open_names(self):
        """The names in which an x stands for any character, by how they begin."""
        found = defaultdict(list)
        for keys in self._by_plain_name.values():
            for key in keys:
                if "x" in key[1]:
                    pattern = _NOT_IN_A_NAME.sub("", key[1]).replace("x", "?").upper()
                    found[pattern[:4]].append((pattern, key))
        return found

    def _symbol(self, library, name):
        """The parsed form of one symbol, or None."""
        if (library, name) not in self.places:
            return None
        path, start = self.places[library, name]
        with open(path, "rb") as fh:
            fh.seek(start)
            block = b""
            while b"\n\t)" not in block:
                more = fh.read(1 << 16)
                if not more:
                    break
                block += more
        return sch.parse(block[:block.index(b"\n\t)") + 3].decode())

    def _part(self, key):
        """KnownPart of a symbol with everything it extends, or None if it does not stand for one part to buy or has
        too few or too many pins."""
        if key not in self.known:
            family, name = [], key[1]
            while name is not None:
                symbol = self._symbol(key[0], name)
                if symbol is None:
                    break
                family.insert(0, symbol)
                name = value(symbol, "extends")
            pins, asked, filters = {}, "", ""
            for symbol in family:
                pins.update(definition(symbol).pins)
                own = asked_footprint(symbol)
                asked = own if own not in (None, "", "~") else asked
                own = sch.prop(symbol, "ki_fp_filters")
                filters = filters if own is None else own
            packages = tuple(dict.fromkeys(filters.split() + ([asked.rpartition(":")[2]] if asked else [])))
            fits = FEWEST_PINS <= len(pins) <= _MOST_PINS
            self.known[key] = KnownPart(":".join(key), pins, packages) if fits else None
        return self.known[key]

    def find(self, name):
        """KiCad's symbols of a part. The end of an order number names its package or its reel: LM358DR2G is LM358."""
        if not is_part_number(name):
            return []
        plain = _plain(name)
        called = lambda keys: [p for p in map(self._part, keys) if p]
        found = called(self._by_plain_name.get(plain, ())) or called(
            key for pattern, key in self._open_names.get(plain[:4], ()) if fnmatchcase(plain, pattern))
        for end in range(len(plain) - 1, len(plain) - 8, -1):
            if found or end < 5 or not re.search(r"\d\d", plain[:end]):
                break
            if not (plain[end - 1].isdigit() and plain[end].isdigit()):
                found = called(self._by_plain_name.get(plain[:end], ()))
        return found


def _odd_word(own, other):
    """The only letter or number two names differ in: (the name without it, its word, the other's word), or None."""
    one, two = (re.findall(r"\d+|\D", name.upper()) for name in (own, other))
    odd = [i for i, (a, b) in enumerate(zip(one, two)) if a != b]
    if len(one) != len(two) or len(odd) != 1:
        return None
    [i] = odd
    return "".join([*one[:i], "?", *one[i + 1:]]), one[i], two[i]


def _counts_from_another_number(swapped):
    """Whether somebody only began to count elsewhere, with A1 to A8 instead of A0 to A7."""
    steps = set()
    for _, name, right in swapped:
        own, other = re.findall(r"\d+", name), re.findall(r"\d+", right)
        if not own or not other:
            return False
        steps.add(int(own[-1]) - int(other[-1]))
    return len(steps) == 1 and steps <= {-1, 1}


def _only_other_lines(part, swapped):
    """Whether a chip that protects several lines has them in another order. They are all alike."""
    return len(part.pins) <= 10 and all(_ONE_OF_SEVERAL_LINES.fullmatch(name.replace("{slash}", "/"))
                                        for _, own, right in swapped for name in (own, right))


def _only_other_channels(pins, swapped):
    """Whether whole channels are exchanged, such as two gates of a 7400. A channel has several pins, and each of them
    has to be exchanged. RX and TX are no channels, and neither are the two sides of a chip with a supply for each."""
    channels, kinds = {}, set()
    for _, own, right in swapped:
        found = _odd_word(own, right)
        if found is None or not _CHANNEL.fullmatch(found[1]) or is_rail(own):
            return False
        if channels.setdefault(found[1], found[2]) != found[2]:
            return False
        kinds.add(found[0])
    of_these = {number for number, name in pins.items() for other in pins.values()
                for found in [_odd_word(name, other)] if found and channels.get(found[1]) == found[2]}
    return (channels.keys() == {*channels.values()} and len(kinds) > 1
            and of_these == {number for number, _, _ in swapped})


def _is_tied(own, right, pins, part):
    """Whether somebody named a pin after the rail it is tied to, such as an FSEL on GND: the real pins of that rail
    are right then, and no other pin has the name from KiCad."""
    return (is_rail(own) and not any(same_name(right, name) for name in pins.values())
            and all(same_name(pins.get(n, ""), own) for n, name in part.pins.items() if same_name(name, own)))


def _is_another_ground(own, right, part):
    """Whether one ground is only called after another. Two grounds of two supplies, as in a chip that keeps its sides
    apart, are not one."""
    if not is_ground(own) or not is_ground(right):
        return False
    odd = _odd_word(own, right)
    supplies = [name for name in part.pins.values() if is_rail(name) and not is_ground(name)]
    pairs = (_odd_word(one, other) for one in supplies for other in supplies)
    return odd is None or not any(pair is not None and pair[1:] == odd[1:] for pair in pairs)


def _really_swapped(swapped, pins, part):
    """The pins that are elsewhere, if at least one of them has a name here and there."""
    left = tuple(p for p in swapped if not _is_tied(p[1], p[2], pins, part) and not _is_another_ground(p[1], p[2], part))
    says = lambda name: not is_blank(name) and not is_unconnected(name)
    return left if any(says(own) and says(right) for _, own, right in left) else ()


def _can_be_compared(part, pins, footprint, is_kicads, through_hole):
    name = footprint.partition(":")[2]
    same = sum(same_name(own, part.pins.get(number, "")) for number, own in pins.items())
    is_alike = len(part.pins) >= 10 and same >= 0.8 * len(part.pins)  # nearly all agree: the others are mistakes
    if len(part.pins.keys() ^ pins.keys()) > 1 and not is_alike:
        return False
    if _LEADS_AT_ITS_ENDS.search(name):
        return part.is_meant_for(footprint)
    if is_kicads:
        return part.comes_in(footprint)
    shapes, known = ({i for n in names for i, shape in enumerate(_SHAPES) if shape.search(n)}
                     for names in ([name], part.packages))
    if shapes and known and shapes.isdisjoint(known):
        return False
    if through_hole and part.packages and not any(map(_THROUGH_HOLE.search, part.packages)):
        return False
    has_its_own_numbers = (len(part.pins) <= _MOST_PINS_OF_A_TRANSISTOR or _NUMBERS_OF_ITS_OWN.match(part.name)
                           or _A_MODULE.search(footprint))
    return is_alike or not has_its_own_numbers


def same_part(stock, names, pins, footprint, is_kicads, through_hole):
    """[KnownPart] of the first name KiCad knows that these pins can be compared with. is_kicads: the footprint is
    KiCad's own; through_hole: all its pads have holes, and a chip that only comes without leads for them sits on a
    module there, which has pins of its own."""
    found = ([p for p in stock.find(name) if _can_be_compared(p, pins, footprint, is_kicads, through_hole)]
             for name in names if len(pins) >= FEWEST_PINS)
    return next(filter(None, found), [])


def pins_elsewhere(known, pins):
    """(KnownPart, its pins that a symbol has elsewhere), or None. If several of KiCad's symbols are the same part, one
    that agrees is enough."""
    if not known:
        return None
    part, swapped = min(((p, _really_swapped(compare_pins(pins, p.pins).swapped, pins, p)) for p in known),
                        key=lambda one: len(one[1]))
    harmless = (_counts_from_another_number(swapped) or _only_other_lines(part, swapped)
                or _only_other_channels(pins, swapped))
    return (part, swapped) if swapped and not harmless else None


def pins_of_known_part(stock, names, footprint):
    """(numbers of the pins that lead somewhere, the last number) of a part in this package by KiCad's own symbol, or
    None without one."""
    for name in names:
        known = [p for p in stock.find(name) if p.is_meant_for(footprint)]
        if known:
            pins = [pin for p in known for pin in p.pins.items()]
            return ({number for number, pin in pins if not is_unconnected(pin)},
                    max((int(number) for number, _ in pins if number.isdecimal()), default=0))
    return None
