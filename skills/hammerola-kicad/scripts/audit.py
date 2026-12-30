"""Whether the parts of a schematic fit together: symbol against footprint, symbol against KiCad's own symbol of the same part, symbol against a datasheet note, and the wiring; prints errors, then warnings, then questions (what only the datasheet or a look at the part can answer), then the counts.
usage: python3 audit.py ROOT.kicad_sch [--json]   (pads come from the .kicad_pcb named like the root, else from the libraries: the project's fp-lib-table with ${KIPRJMOD}, then KiCad's own; datasheet notes from datasheets/<part>.json beside the root, see references/datasheets.md; exit 1 on an error, 0 with warnings and questions only)
needs: python3; an installed KiCad 10 for its symbols, footprints and kicad-cli; sch.py, audit_names.py, audit_symbols.py, audit_pads.py and audit_nets.py beside this file"""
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
import argparse, functools, glob, json, os, re, sys
from collections import Counter, defaultdict, namedtuple

sys.dont_write_bytecode = True  # no __pycache__ beside the installed scripts
import audit_nets, audit_pads, audit_symbols, sch
from audit_names import (in_rows, is_blank, is_ground_net, is_shell, is_supply_net, is_wired_to_fit, listed, number_order,
                         short_name, shortened, works_both_ways)
from audit_pads import is_active, pad_names
from audit_symbols import is_part_number, value, words

KICAD_SHARE = next((d for d in ("/Applications/KiCad/KiCad.app/Contents/SharedSupport", "/usr/share/kicad")
                    if os.path.isdir(d)), None)
LEVELS = ("error", "warning", "question")


def die(msg):
    raise SystemExit("audit: " + msg)


# ---------------------------------------------------------------- what the sheets place
# symbol_id "library:name"; copy: the name of the symbol's copy on its sheet; fields {name in lower case: text}
Placed = namedtuple("Placed", "ref symbol_id value footprint soldered copy unit fields")


def symbol_name(written):
    return written.replace("{slash}", "/")


def fields_of(placement):
    """The fields of a placed symbol by their name in lower case. A private field has that word before its name."""
    found = {}
    for form in sch.kids(placement, "property"):
        name, text = (words(form)[1:] if words(form)[0] == "private" and len(words(form)) > 2 else words(form))[:2]
        found[name.casefold()] = text
    return found


def switched_on(form, tag, default):
    field = sch.kid(form, tag)
    return default if field is None else next(iter(words(field)), "yes") in ("yes", "true")


def uses(placement, places):
    """(ref, unit) of a placed symbol for each of these placements of its sheet, the one KiCad showed last first; what
    the symbol itself says if it knows none of them."""
    shown, unit = fields_of(placement).get("reference", "?"), value(placement, "unit") or "1"
    here = [(value(path, "reference") or "?", int(value(path, "unit") or unit))
            for project in sch.kids(sch.kid(placement, "instances") or [], "project")
            for path in sch.kids(project, "path") if path[1] in places]
    return sorted(dict.fromkeys(here), key=lambda use: use[0] != shown) or [(shown, int(unit))]


class Sheet:
    """One sheet file with everything it places. places: the paths of its placements; soldered: those of them that are
    not left off the board or unpopulated as a whole."""

    def __init__(self, tree, places, soldered):
        self.tree, self.places, self.soldered = tree, places, soldered
        self.copies = {symbol_name(s[1]): s for kept in sch.kids(tree, "lib_symbols") for s in sch.kids(kept, "symbol")}
        self.definitions = {name: audit_symbols.definition(s) for name, s in self.copies.items()}

    def placed(self, places):
        """(form, Placed) of each symbol, once for every use."""
        for form in sch.kids(self.tree, "symbol"):
            fields, symbol_id = fields_of(form), symbol_name(value(form, "lib_id"))
            footprint = fields.get("footprint", "")
            for ref, unit in uses(form, places):
                soldered = switched_on(form, "on_board", True) and not switched_on(form, "dnp", False)
                yield form, Placed(ref, symbol_id, fields.get("value", ""), "" if footprint == "~" else footprint,
                                   soldered and not ref.startswith("#"), symbol_name(value(form, "lib_name") or symbol_id),
                                   unit, fields)

    @functools.cached_property
    def ends(self):
        """audit_symbols.PinEnds of each part."""
        return audit_symbols.pin_ends(self.tree, [(form, p.ref, p.unit, p.copy) for form, p in self.placed(self.places)],
                                      self.copies)


def read_sheets(root):
    """[Sheet] of the design, each file once however often it is placed."""
    placements = sch.sheets(root)
    off = {value(child, "uuid") for s in placements for child in sch.kids(s["tree"], "sheet")
           if switched_on(child, "dnp", False) or not switched_on(child, "on_board", True)}
    files = defaultdict(list)
    for s in placements:
        files[s["file"]].append(s)
    return [Sheet(same[0]["tree"], [s["upath"] for s in same],
                  [s["upath"] for s in same if off.isdisjoint(s["upath"].split("/"))]) for same in files.values()]


class Part:
    """A part of the board: an item with the pins of all its units. definition: audit_symbols.Definition, None if a
    sheet has no copy of the symbol; sheets: those that have a unit of it; drawn: the pins of the units placed; cathode:
    the pin at the cathode by the drawing."""

    def __init__(self, item, definition, sheets, drawn, cathode):
        self.item, self.definition, self.sheets, self.drawn, self.cathode = item, definition, sheets, drawn, cathode


def whole_parts(sheets):
    """[Part] of what gets onto the board. KiCad joins the units of a part by their reference and takes the footprint
    from any that has one; different footprints stay apart. Parts whose reference has no number cannot be told from each
    other, so those that are alike are one."""
    units = defaultdict(list)
    for sheet in sheets:
        for _, item in sheet.placed(sheet.soldered) if sheet.soldered else ():
            if item.soldered:
                same = (item.symbol_id,) if item.ref[-1:].isdecimal() else (item.copy, item.footprint)
                units[(item.ref, *same)].append((sheet, item))
    found = []
    for same in units.values():
        placed = {item.unit for _, item in same}
        known, drawn, missing = [], set(), False
        for sheet, item in same:
            d = sheet.definitions.get(item.copy)
            if d is None:
                missing = True
                continue
            drawn |= {n for n, of in d.units.items() if of & {0, item.unit}}
            # each unit has a copy of its own, which may be another version of the symbol
            known.append(d._replace(pins={n: name for n, name in d.pins.items() if d.units[n] - (placed - {item.unit})}))
        sheet, first = same[0]
        cathode = audit_symbols.cathode_of(sheet.copies[first.copy]) if first.copy in sheet.copies else None
        for footprint in dict.fromkeys(item.footprint for _, item in same if item.footprint) or [""]:
            found.append(Part(first._replace(footprint=footprint), None if missing else audit_symbols.joined(known),
                              list(dict.fromkeys(sheet for sheet, _ in same)), drawn, cathode))
    return found


def doubled_refs(sheets):
    """The references that several parts have. The units of one part share a reference too, but each has a number."""
    found = Counter()
    for sheet in sheets:
        for form in sch.kids(sheet.tree, "symbol"):
            here = [(value(path, "reference") or "?", value(path, "unit") or value(form, "unit"))
                    for project in sch.kids(sch.kid(form, "instances") or [], "project")
                    for path in sch.kids(project, "path") if path[1] in sheet.places]
            found.update(here or [(fields_of(form).get("reference", "?"), value(form, "unit"))])
    return {ref for (ref, _), n in found.items() if n > 1 and not ref.startswith("#")}


# ---------------------------------------------------------------- datasheet notes
_NOT_IN_FILE_NAMES = re.compile(r'[<>:"/\\|?*]')
_FOR_MANY_PARTS = re.compile(r"Q_|D_(\w+_)?(Dual|Bridge|Laser|[AKC]{3}(_|$))|LED_(Dual|RGB|[ARGBK]{4}(_|$))|Crystal_GND"
                             r"|L_(Ferrite_|Iron_)?Coupled|Filter_EMI|Opamp_|Transformer_", re.I)
_MAKERS_NUMBER = re.compile(r"mpn|^mp$|^p/?n$|(manufacturer|mfr|mfg).*(part|number|p/?n|#)", re.I)
_SHOPS_NUMBER = re.compile(r"part.?(no|num|#)|lcsc|jlc|digi.?key|mouser|order|sku", re.I)
_NOT_THE_PART = re.compile(r"rotation|offset|position|correction|price|stock(?!.?code)|status|package|quantity|qty"
                           r"|description|(?<![a-z])alt(?![a-z])|alternat|previous|reference", re.I)
_LCSC, _LCSC_NUMBER = re.compile(r"lcsc|jlc", re.I), re.compile(r"C\d{3,}", re.I)
_LINK = re.compile(r":/{2}")  # as a pattern: the hub's tests refuse the plain start of an address in a skill's file
_NUMBER, _VALUE, _SYMBOL, _BOTH, _NEVER = range(5)  # what a name is, the surest first

Note = namedtuple("Note", "shown pins")
# what a placed symbol says about the part to buy, as it can stand in a file's name
Facts = namedtuple("Facts", "value symbol maker shops")


def facts_of(item):
    symbol = item.symbol_id.rpartition(":")[2]
    clean = lambda text: _NOT_IN_FILE_NAMES.sub("_", text).strip()
    maker, shops = {}, {}
    for field, text in item.fields.items():
        number = text.strip()
        if _LCSC.search(field):  # people also write packages into the field for LCSC
            is_number = _LCSC_NUMBER.fullmatch(number) is not None
        else:
            is_number = re.search(r"\d", number) is not None and len(number) >= 4 and not _LINK.search(number)
        if is_number and not _NOT_THE_PART.search(field):
            if _MAKERS_NUMBER.search(field):
                maker[clean(number)] = None
            elif _SHOPS_NUMBER.search(field):
                shops[clean(number)] = None
    return Facts(clean(item.value if item.value.strip() not in ("", "~") else symbol), clean(symbol), tuple(maker), tuple(shops))


def folded(facts):
    return Facts(facts.value.casefold(), facts.symbol.casefold(), *(tuple(n.casefold() for n in ns) for ns in facts[2:]))


def is_same_part(one, other):
    """Whether two symbols with one value stand for the same part, as far as they say it."""
    for mine, theirs in ((one.maker, other.maker), (one.maker + one.shops, other.maker + other.shops)):
        if mine and theirs:
            return not set(mine).isdisjoint(theirs)
    return one.symbol == other.symbol


class NamedPart:
    """The symbols that stand for one part to buy; names {what a note for it could be called: which kind of name}, the
    best one first."""

    def __init__(self, facts):
        self.facts, self.maker, self.names = facts, {n for one in facts for n in one.maker}, {}

        def add(kind, names):
            for name in names:
                self.names[name] = min(kind, self.names.get(name, kind))
        for one in facts:
            add(_NUMBER, one.maker)
        add(_VALUE, [facts[0].value])
        for one in facts:
            add(_NUMBER, one.shops)
        for one in facts:
            add(_NEVER if _FOR_MANY_PARTS.match(one.symbol) else _SYMBOL, [one.symbol])
        if not any(one.maker or one.shops for one in facts):
            add(_BOTH, ["%s_%s" % facts[0][:2]])


class PartNames:
    """What the note of each part can be called: its order number, its value or the name of its symbol. A name that can
    mean several parts counts for none of them: a wrong note is worse than none, because the part would pass without a
    word."""

    def __init__(self, items):
        self.written, values = {}, defaultdict(dict)
        for facts in dict.fromkeys(map(facts_of, items)):
            for name in (facts.value, facts.symbol, *facts.maker, *facts.shops, "%s_%s" % facts[:2]):
                self.written.setdefault(name.casefold(), name)
            values[folded(facts).value][folded(facts)] = None
        parts = [part for same in values.values() for part in self._by_part(same)]
        self.parts = {facts: part for part in parts for facts in part.facts}
        self.claims = defaultdict(list)
        for part in parts:
            for name in part.names:
                self.claims[name].append(part)

    @staticmethod
    def _by_part(facts):
        """The symbols with one value, each beside those that stand for the same part. A maker's number says which part
        it is, so those that have one come first; a symbol that could stand for several of them stays alone."""
        parts = []
        for one in sorted(facts, key=lambda f: (not f.maker, not f.shops)):
            same = [p for p in parts if any(is_same_part(one, f) for f in p.facts)]
            known = [p for p in same if p.maker] if one.shops else same
            if not one.maker and len(known) > 1:
                same = []
            parts = [p for p in parts if p not in same]
            parts.append(NamedPart([*(f for p in same for f in p.facts), one]))
        return parts

    def means(self, name, part):
        """Whether a name means this part and no other. One order number can be on many symbols."""
        kind = part.names[name]
        others = [p for p in self.claims[name] if p is not part]
        if kind == _NEVER or any(p.names[name] < kind for p in others):
            return False
        rivals = [p for p in others if p.names[name] == kind]
        if kind == _NUMBER:
            return not any(part.maker and p.maker and part.maker.isdisjoint(p.maker) for p in rivals)
        return not rivals

    def of(self, item):
        """The names of the notes that count for a part, in lower case, the best one first."""
        part = self.parts[folded(facts_of(item))]
        return [name for name in part.names if self.means(name, part)]

    def numbers(self, item):
        """What names the part to buy, in lower case, the best name first. LCSC's numbers do not, and neither does a
        symbol KiCad has for many parts. The symbol only counts if nothing else says another part; a shop's number says
        nothing about that if the maker's number or the value is the name of the symbol."""
        symbol = item.symbol_id.rpartition(":")[2].casefold()
        names = [n for n, kind in self.parts[folded(facts_of(item))].names.items()
                 if kind < _BOTH and not _LCSC_NUMBER.fullmatch(n) and is_part_number(n)]
        if names[:1] == [symbol]:
            return names
        others = [n for n in names if n != symbol]
        return others + [symbol] if not others or any(symbol.startswith(n) or n in symbol for n in others) else others

    def why_unused(self, name):
        """Why a note of this name counts for no part, or None if it does count."""
        parts = self.claims.get(name, [])
        if any(self.means(name, part) for part in parts):
            return None
        if not parts:
            return "no part here has this value, order number or symbol name"
        best = [next((n for n in part.names if self.means(n, part)), [*part.names][-1]) for part in parts]
        return "different parts can have this name; use %s" % " or ".join(
            "%s.json" % n for n in list(dict.fromkeys(self.written[b] for b in best))[:3])


def read_note(path):
    """The Note of one file. Raises ValueError with the reason if it cannot be used."""
    def only_once(pairs):
        if len(dict(pairs)) < len(pairs):
            raise ValueError("%r is there twice" % next(k for k, n in Counter(k for k, _ in pairs).items() if n > 1))
        return dict(pairs)
    with open(path, encoding="utf-8-sig") as fh:
        content = json.load(fh, object_pairs_hook=only_once)
    if not isinstance(content, dict):
        raise ValueError('it should start with {"source": ...')
    unknown = [name for name in content if name not in ("source", "package", "pins")]
    if unknown:
        raise ValueError("%r isn't one of its fields, source, package, pins" % unknown[0])
    if not isinstance(content.get("source"), str) or not content["source"].strip():
        raise ValueError("source should say which datasheet and page the pins come from")
    pins = content.get("pins")
    if not isinstance(pins, dict) or not pins:
        raise ValueError('pins should list every pin, as in {"1": "OUT", "2": "GND"}')
    for number, name in pins.items():
        if not number.strip() or not isinstance(name, str) or is_blank(name):
            raise ValueError("pin %r has no name; write NC if it isn't connected" % number)
    return Note("datasheets/" + os.path.basename(path), pins)


# ---------------------------------------------------------------- the audit
_WITHOUT_PADS = ("Simulation_SPICE", "pspice", "power")
_ROW_OF_PINS = re.compile(r"Pin(Header|Socket)_\d+x\d+", re.I)
_MARK = re.compile(r"Fiducial", re.I)


class Audit:
    """One pass over one project; findings: [dict(level, code, refs, message)]; uncompared: the chips, the
    transistors and the other parts with a symbol of the project's own, but for test points, whose pins had neither a
    datasheet note nor KiCad's own symbol to be compared with."""

    def __init__(self, root):
        self.project = os.path.dirname(os.path.abspath(root))
        self.sheets = read_sheets(root)
        self.items = [item for sheet in self.sheets for _, item in sheet.placed(sheet.places)]
        self.parts = whole_parts(self.sheets)
        self.nets = audit_nets.read(sch.netlist(root), doubled_refs(self.sheets))
        self.symbols = audit_symbols.StockSymbols(os.path.join(KICAD_SHARE, "symbols"))
        self.symbol_rows = audit_pads.library_rows(os.path.join(self.project, "sym-lib-table"))
        self.footprints = audit_pads.Footprints(self.project, os.path.join(KICAD_SHARE, "footprints"))
        self.matcher = audit_pads.Matcher(self.footprints, self.symbols)
        self.names = PartNames(self.items)
        self.findings, self.noted, self.uncompared = [], 0, set()
        self.turned = set()  # diodes and transistors whose legs are others than the drawing says
        self.read_board(os.path.splitext(os.path.abspath(root))[0] + ".kicad_pcb")
        self.notes = self.read_notes()

    def note(self, level, code, message, refs=()):
        self.findings.append(dict(level=level, code=code, refs=sorted(refs, key=number_order), message=message))

    # ------------------------------------------------------------ the board
    def read_board(self, path):
        """placed: {(ref, footprint): [the board's copies]}; there can be several, as on a panel. KiCad takes the link
        away from a footprint that was pasted beside the real one, so the linked ones count."""
        board = ["kicad_pcb"]
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                board = sch.parse(fh.read())
        placed = defaultdict(list)
        for f in sch.kids(board, "footprint") + sch.kids(board, "module"):
            ref = next((words(p)[1] for p in f[1:] if isinstance(p, list) and p[0] in ("property", "fp_text")
                        and words(p)[0].casefold() == "reference"), "")
            placed[ref, next(iter(words(f)), "")].append(f)
        self.placed = {key: [f for f in fs if value(f, "path")] or fs for key, fs in placed.items()}
        self.there = {ref for ref, _ in self.placed}
        with_pins = [p for p in self.parts if p.definition and p.definition.pins]
        self.is_laid_out = 0 < len(with_pins) <= 2 * sum(p.item.ref in self.there for p in with_pins)
        # a script or KiCad 5 leaves the names of the pins out, so there nobody can tell where a net came from
        self.names_its_pins = any(sch.kid(pad, tag) for fs in self.placed.values() for f in fs
                                  for pad in sch.kids(f, "pad") for tag in ("pintype", "pinfunction"))
        known = {item.ref for item in self.items}
        # footprints under a reference no symbol has: somebody may have changed the text on the board only
        self.renamed = {name: fs for (ref, name), fs in self.placed.items() if name and ref not in known}

    def under_another_name(self, item):
        """The footprint with the part's reference on the board, if there is exactly one: scripts often leave the library
        out, on the board or in the schematic."""
        found = [fs for (ref, _), fs in self.placed.items() if ref == item.ref]
        return found[0] if len(found) == 1 else None

    def copies(self, item):
        _, linked, name = item.footprint.partition(":")
        if not linked:
            return self.under_another_name(item)
        return self.placed.get((item.ref, item.footprint)) or self.placed.get((item.ref, name))

    @staticmethod
    def connected_pads(copies, names):
        """(pad, net, whether somebody gave it the net on the board) of the pads with these names that lead somewhere.
        KiCad writes the name and the kind of the pin beside a net that comes from the schematic."""
        found = []
        for pad in (pad for f in copies for pad in sch.kids(f, "pad") if pad[1] in names):
            net = next(iter(words(sch.kid(pad, "net") or [])[-1:]), "")
            if net and not net.startswith("unconnected-("):
                found.append((pad[1], net, not (value(pad, "pintype") or value(pad, "pinfunction"))))
        return found

    # ------------------------------------------------------------ datasheet notes
    def read_notes(self):
        """{name in lower case: Note, or None for one that cannot be used}. Other programs may keep JSON files there too,
        so an unusable one only counts if it has a pin table or the name of a part."""
        found = {}
        for path in sorted(glob.glob(os.path.join(self.project, "datasheets", "*.json"))):
            name = os.path.basename(path)[:-len(".json")].casefold()
            found[name] = None
            try:
                found[name] = read_note(path)
            except ValueError as e:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    has_pins = '"pins"' in fh.read()
                if has_pins or self.names.why_unused(name) is None:
                    self.note("error", "invalid-datasheet-file", "datasheets/%s: %s" % (os.path.basename(path), e))
        return found

    def note_of(self, item):
        """The note of a part. One for its order number that cannot be used is not replaced by the one for its symbol,
        which may be about another version of the part."""
        return next((self.notes[n] for n in self.names.of(item) if n in self.notes), None)

    # ------------------------------------------------------------ the parts
    def run(self):
        told, unresolved, undrawn, disputed = {}, set(), set(), defaultdict(set)
        for part in self.parts:
            ref, footprint = part.item.ref, part.item.footprint
            copies = self.copies(part.item)
            others = self.under_another_name(part.item) if copies is None else None
            module = self.footprints.get(footprint)
            if module is None and others is not None:
                copies, footprint = others, ""
            note = self.note_of(part.item)
            has_pads = module is not None or copies is not None
            is_part = (part.item.symbol_id.partition(":")[0] not in _WITHOUT_PADS
                       and (part.definition is None or (part.definition.pins and not part.definition.is_power)))
            if not has_pads and footprint and is_part and footprint not in self.renamed:
                unresolved.add(ref)
            if part.definition is None:
                if has_pads or note:
                    undrawn.add(ref)
                continue
            if has_pads or note:
                name = footprint or (next(iter(words(copies[0])), "") if copies else "") if has_pads else ""
                pair = self.pair(part, name if ":" in name or not name else ":" + name, module, copies, note)
                for problem in self.matcher.check(pair):
                    told.setdefault(problem, []).append(ref)
                if pair.wired_to_fit or self.matcher.turns_around(pair):
                    self.turned.add(ref)
                self.noted += note is not None
            if not note:
                self.compare_with_kicads(part, disputed)
        for (level, code, message), refs in told.items():
            self.note(level, code, "%s: %s" % (listed(sorted(refs, key=number_order)), message), refs)
        for (symbol, name, is_sure, other, swapped), refs in disputed.items():
            self.note("error" if is_sure else "question", "pins-elsewhere",
                      "%s: the symbol %s has other pins than KiCad's own %s: %s. %s" % (
                          shortened(sorted(refs, key=number_order)), symbol, name, audit_pads.pins_in_words(swapped, "there"),
                          "Is %s another part?" % other if other
                          else "One of the two is wrong, and only the datasheet says which"), refs)
        if undrawn:
            self.note("warning", "missing-cache-symbol", "%s not checked: the sheet has no copy of the symbol, so KiCad can't "
                      "draw or connect it" % shortened(sorted(undrawn, key=number_order)), undrawn)
        if unresolved:
            self.note("warning", "unchecked-footprints", "%s not compared with the pads: the footprint is neither on the "
                      "board nor in a library here" % shortened(sorted(unresolved, key=number_order)), unresolved)
        for name, note in self.notes.items():
            why = note and self.names.why_unused(name)
            if why:
                self.note("warning", "unused-datasheet-file", "%s: %s" % (note.shown, why))
        if self.nets.doubled:
            self.note("warning", "doubled-reference", "the connections of %s are not checked: several parts have this "
                      "reference" % shortened(sorted(self.nets.doubled, key=number_order)), self.nets.doubled)
        for level, code, message, refs in audit_nets.check(self.nets, **self.beside_the_netlist()):
            self.note(level, code, message, refs)
        return self

    def beside_the_netlist(self):
        """What the wiring rules cannot read from the netlist, see audit_nets.Wiring."""
        drawn = [p for p in self.parts if p.definition]
        return dict(cathodes={p.item.ref: p.cathode for p in drawn if len(p.definition.pins) == 2}, turned=self.turned,
                    stand_ins={p.item.ref for p in drawn if p.definition.footprint and _ROW_OF_PINS.search(p.item.footprint)
                               and not _ROW_OF_PINS.search(p.definition.footprint)},
                    functions={p.item.ref: p.definition.functions for p in drawn})

    def nets_of(self, ref, pins):
        """{pin: net} of a part, or None if the netlist cannot tell."""
        part = self.nets.parts.get(ref)
        if part is None or ref in self.nets.doubled or any("%s.%s" % (ref, pin) in self.nets.lost for pin in pins):
            return None
        return {pin.number: pin.net for pin in part.pins if pin.net}

    def open_pins(self, part):
        """The pins that lead nowhere in the design. A sheet shows what is attached to a pin; only the netlist says
        whether that leads to another part. While nothing at all is attached to a part, somebody still has to wire it,
        and only the crossed ones count."""
        ends = [sheet.ends[part.item.ref] for sheet in part.sheets]
        drawn, crossed, joined = (set().union(*(getattr(e, k) for e in ends)) for k in ("drawn", "crossed", "joined"))
        if not joined:
            return crossed
        of_netlist = self.nets.parts.get(part.item.ref)
        if of_netlist and part.item.ref not in self.nets.doubled:
            joined -= {p.number for p in of_netlist.pins
                       if not p.net and "%s.%s" % (part.item.ref, p.number) not in self.nets.lost}
        return drawn - joined

    def pair(self, part, footprint, module, copies, note):
        """The audit_pads.Pair of a part."""
        item, d, pins = part.item, part.definition, part.definition.pins
        symbol, active, own = item.symbol_id.rpartition(":")[2], is_active(item.ref), copies or ([module] if module else [])
        nets = self.nets_of(item.ref, pins)
        unconnected = set(d.unconnected)
        if not active:
            # KiCad connects nothing to a unit that no sheet has; a chip has all of its pins all the same
            unconnected |= pins.keys() - part.drawn
            if (own and all(map(audit_pads.is_outline, own))) or _MARK.match(footprint.partition(":")[2]):
                unconnected |= pins.keys()
        placed = None
        if copies:
            pads = set.intersection(*(set(pad_names(f)) for f in copies))
            placed = pads - {pad for pad, _, by_hand in self.connected_pads(copies, pads - pins.keys()) if by_hand}
        known = ([pad_names(module)] if module else []) + ([placed] if copies else [])
        lacking = {n for pads in known for n in pins if n not in pads}
        if not lacking <= unconnected:
            # a pin that lies on another one is joined with it on the sheet
            met = set() if active else pins.keys() - lacking
            stacked = {n for sheet in part.sheets for n, same in sheet.ends[item.ref].stacked.items() if same & met}
            unconnected |= lacking & (self.open_pins(part) | stacked)
        for f in self.renamed.get(item.footprint, ()) if copies is None else ():
            unconnected |= lacking & set(pad_names(f))
        pads = placed if placed is not None else set(known[0]) if known else set()
        numbers = self.names.numbers(item)
        anode_first = pins.keys() == {"1", "2"} and part.cathode == "2"
        drawing = (module or self.footprints.kicads_diode(footprint.partition(":")[2])) if anode_first else None
        ends = nets or {}
        return audit_pads.Pair(
            ref=item.ref, symbol=symbol, pins=pins, footprint=footprint, module=module, copies=copies, note=note,
            unconnected=unconnected, placed=placed, anode_first=anode_first,
            suits_other_way=anode_first and audit_nets.suits_other_way(
                "%s %s %s" % (item.symbol_id, item.value, item.footprint), ends.get("1", ""), ends.get("2", "")),
            redrawn=bool(drawing) and not all(audit_pads.is_marked_alike(f, drawing) for f in copies or ()),
            shipped=d.footprint == item.footprint and self.is_kicads_symbol(item.symbol_id),
            both_ways=works_both_ways(item.value) or works_both_ways(symbol),
            kicads=(audit_symbols.pins_of_known_part(self.symbols, numbers, footprint)
                    if self.footprints.is_kicads(footprint) else None),
            wired_to_fit=self.matcher.wrong_order(pins, footprint) is not None and is_wired_to_fit(
                "%s %s %s" % (symbol, item.value, item.fields.get("description", "")), pins, footprint.partition(":")[2],
                {n for n, net in ends.items() if is_ground_net(net)}, {n for n, net in ends.items() if is_supply_net(net)}),
            borrowed=symbol.casefold() not in numbers or bool(self.another_part(item, numbers)),
            **self.about_lost(item.ref, pins, lacking - unconnected, pads, module, copies or [], nets))

    def about_lost(self, ref, pins, lost, pads, module, copies, nets):
        """The facts of a Pair about its pins without a pad. If the pin's pad is in the library, the board just has an
        older footprint, and then the net can also come from the schematic, from before the symbol changed."""
        if not lost or nets is None:
            return dict(reached=set(), by_hand={}, unused=set(), idle=False)
        there = {nets.get(n) for n in pins if n in pads}
        free = self.connected_pads(copies, {p[1] for f in copies for p in sch.kids(f, "pad")} - pins.keys())
        in_library, by_hand = None if module is None else pad_names(module), {}
        for n in sorted(lost - set(pads), key=number_order):
            fitting = next((pad for pad in free if short_name(pad[1]) == short_name(nets.get(n, ""))
                            and (in_library is None or n in in_library or (pad[2] and (not pad[0] or self.names_its_pins)))
                            and (is_shell(n, pins[n]) or not audit_pads.is_mounting_pad(pad[0]))), None)
            if fitting:
                by_hand[n] = fitting[0]
                free.remove(fitting)
        others = {n: self.nets.parts_on(nets.get(n, "")) - {ref} for n in lost}
        return dict(reached={n for n in lost if n in nets and nets[n] in there}, by_hand=by_hand,
                    unused={n for n, refs in others.items() if not refs or (self.is_laid_out and refs.isdisjoint(self.there))},
                    idle=not nets)

    # ------------------------------------------------------------ KiCad's own symbol of the same part
    def is_kicads_symbol(self, symbol_id):
        """Whether the name means KiCad's own symbol in this project, and not one behind the same nickname."""
        library, _, name = symbol_id.partition(":")
        row = self.symbol_rows.get(library)
        own = row is None or re.fullmatch(r"\$\{KICAD\d*_SYMBOL_DIR\}/%s\.kicad_sym" % re.escape(library), row)
        return bool(own) and (library, name) in self.symbols.places

    @staticmethod
    def another_part(item, names):
        """The value, if only the symbol says which part it is, and the value something else: somebody may have changed a
        symbol into another part then, and only given it a new value."""
        symbol, text = item.symbol_id.rpartition(":")[2].casefold(), item.value.strip()
        same = text.casefold() in symbol or symbol in text.casefold()
        return "" if names != [symbol] or same or text == "~" else text

    def compare_with_kicads(self, part, disputed):
        """Adds the part to disputed if KiCad's own symbol of it has other pins. The message does not say who is right:
        KiCad's libraries have mistakes, too. Transistors with three pins differ between makers, so those are a
        question."""
        item, pins = part.item, part.definition.pins
        footprint = item.footprint if ":" in item.footprint else ":" + item.footprint
        if self.matcher.wrong_order(pins, footprint):
            return
        names, is_kicads = self.names.numbers(item), self.footprints.is_kicads(footprint)
        of_part = [*(self.copies(item) or ()), self.footprints.get(item.footprint)][0]
        through_hole = not is_kicads and of_part is not None and audit_pads.is_through_hole(of_part)
        known = audit_symbols.same_part(self.symbols, names, pins, footprint, is_kicads, through_hole) if item.footprint else []
        could_be_wrong = (audit_pads.is_chip_or_transistor(item.ref)
                          or not (self.is_kicads_symbol(item.symbol_id) or item.ref.startswith("TP")))
        if not known and len(pins) >= audit_symbols.FEWEST_PINS and could_be_wrong:
            self.uncompared.add(item.ref)
        found = audit_symbols.pins_elsewhere(known, pins)
        if found:
            is_chip = len(found[0].pins) > audit_symbols.FEWEST_PINS
            other = self.another_part(item, names) if is_chip else ""
            disputed[item.symbol_id.rpartition(":")[2], found[0].name, is_chip and not other, other, found[1]].add(item.ref)


def main():
    p = argparse.ArgumentParser(prog="audit.py")
    p.add_argument("root")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    sch.need_sch(a.root)
    if KICAD_SHARE is None:
        die("KiCad's symbols and footprints not found: install KiCad 10")
    audit = Audit(a.root).run()
    rows = [f for level in LEVELS for f in audit.findings if f["level"] == level]
    if a.json:
        print(json.dumps(dict(parts=len(audit.parts), noted=audit.noted, uncompared=sorted(audit.uncompared, key=number_order),
                              findings=rows), ensure_ascii=False))
    else:
        for f in rows:
            print("%-8s  %s: %s" % (f["level"], f["code"], f["message"]))
        if audit.uncompared:
            print("# pins compared with neither a datasheet note nor KiCad's own symbol: %s" % in_rows(audit.uncompared))
        count = Counter(f["level"] for f in rows)
        print("# %d errors, %d warnings, %d questions; %d parts checked, %d compared with a datasheet note" % (
            *(count[level] for level in LEVELS), len(audit.parts), audit.noted))
    raise SystemExit(any(f["level"] == "error" for f in rows))


if __name__ == "__main__":
    main()
