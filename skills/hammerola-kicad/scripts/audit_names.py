"""What the names, numbers and values of a design say, for audit.py: whether two pin names mean the same pin, which nets are supplies and grounds, ohms and farads, the leg order of transistors and crystals per package, which pads a pin without one may be meant for.
usage: import audit_names; audit_names.compare_pins({"1": "OUT"}, {"1": "GND"})   (no command line)
needs: python3"""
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
import re
from collections import namedtuple


# ---------------------------------------------------------------- lists in words
def number_order(name):
    """Sort key that counts as people do: R2 before R10, and R10 before R10A."""
    return [(p.isdecimal(), int(p) if p.isdecimal() else 0, p) for p in re.split(r"(\d+)", name)]


def listed(items):
    *others, last = items or [""]
    return "%s and %s" % (", ".join(others), last) if others else last


def shortened(names):
    """The first three names and how many more there are."""
    return "%s and %d more" % (", ".join(names[:3]), len(names) - 3) if len(names) > 3 else listed(names)


def _next(name):
    m = re.fullmatch(r"(.*?)(\d+)", name)
    return "%s%d" % (m[1], int(m[2]) + 1) if m else None


def in_rows(names):
    """All names in order; three or more in a row are written as 1-6 or A1-A6."""
    runs = []
    for name in sorted(names, key=number_order):
        if runs and _next(runs[-1][-1]) == name:
            runs[-1].append(name)
        else:
            runs.append([name])
    return listed([p for run in runs for p in (run if len(run) < 3 else ["%s-%s" % (run[0], run[-1])])])


def numbered(noun, names):
    return "%s%s %s" % (noun, "s" if len(names) > 1 else "", in_rows(names))


# ---------------------------------------------------------------- net names
_POSITIVE = re.compile(r"\+.*|\d+V\d*(_.*)?|\d+\.\d+V(_.*)?|[AD]?V(CC|DD|BUS|BAT|IN|SYS|MOT|M)([^A-Z-].*|IO|A)?", re.I)
_GROUND_NET = re.compile(r"[ADPS]?GND[AD]?\d*([^A-Z].*)?|VSS[AD]?\d*|0V0?([^A-Z0-9].*)?|EARTH", re.I)
_NEGATIVE = re.compile(r"-(V|\d).*|V(EE|NEG|-)", re.I)
_ONLY_A_SIGNAL = re.compile(r"GND|(?<![A-Z])(ADC|DET|DIV|EN|FB|GOOD|MEAS|MON|OK|PG|SEL|SENSE?|SNS)(?![A-Z])", re.I)


def short_name(net):
    """A net's name without the sheets it is in. One that KiCad made up is in no sheet, and its slash is of a pin's name."""
    return net if is_unnamed(net) else net.rpartition("/")[2]


def is_unnamed(net):
    """Whether KiCad made the name up."""
    return net.startswith("Net-(")


def is_ground_net(net):
    return _GROUND_NET.fullmatch(short_name(net)) is not None


def is_supply_net(net):
    """Whether the name says a supply above ground; VBUS_DET and VIN_SENSE only measure one."""
    name = short_name(net)
    return (not is_unnamed(net) and _POSITIVE.fullmatch(name) is not None and _ONLY_A_SIGNAL.search(name) is None
            and not is_ground_net(net))


def is_negative_net(net):
    """Whether the name says a supply below ground."""
    return _NEGATIVE.fullmatch(short_name(net)) is not None


# ---------------------------------------------------------------- values of parts
_TIMES = {"R": 1, "K": 1_000, "M": 1_000_000}
_OF_A_FARAD = {"P": 1e-12, "N": 1e-9}
_RESISTANCE = re.compile(r"(\d+)(?:[.,](\d+))?\s*(?:([KMR])(\d*)(?:\s*(?:OHMS?|\u03a9|\u2126))?|OHMS?|\u03a9|\u2126)(?!\w)", re.I)
_CAPACITANCE = re.compile(r"(\d+)(?:[.,](\d+))?\s*([PNU\u00b5\u03bc])(\d*)\s*F?(?![A-Z0-9])", re.I)


def ohms(value):
    """The resistance in 5.1k, 5k1, 5,1 kOhm or 10R, else None. A bare number is none: 512 can be 512 ohms or the
    marking of a 5.1k resistor."""
    m = _RESISTANCE.match(value.strip())
    if m is None or (m[2] and m[4]):
        return None
    return float("%s.%s" % (m[1], m[2] or m[4] or 0)) * _TIMES[(m[3] or "R").upper()]


def farads(value):
    """The capacitance in 22p, 4n7, 0,1 uF or 100nF/50V, else None."""
    m = _CAPACITANCE.match(value.strip())
    if m is None or (m[2] and m[4]):
        return None
    return float("%s.%s" % (m[1], m[2] or m[4] or 0)) * _OF_A_FARAD.get(m[3].upper(), 1e-6)


# ---------------------------------------------------------------- pin names
# Every spelling of a name is turned into the forms it can stand for; two names agree when they share one.
_MINUS_SIGNS = str.maketrans("\u2010\u2011\u2012\u2013\u2014\u2212", "------")
_BAR = re.compile(r"~\{([^}]*)\}")
_RAISED = re.compile(r"[_^]\{([^}]*)\}")
_NO_CONNECTION = re.compile(r"(N[./]?C\.?|DNC|NIC|NOCONNECT(ION)?|NOTCONNECTED|DONOTCONNECT)\d*")
_THERMAL_PAD = re.compile(r"\d?(EXPOSED|EXP|THERMAL|TH|POWER|DIE|CENT(ER|RE)|GND|VSS|RTN|ET|E|P)*PAD(DLE)?"
                          r"|\d?EP(GND|VSS)?|DAP|TAB|TP")
_THERMAL = "EP"
_OPEN = frozenset({"NC"})
_BETWEEN_NAMES = re.compile(r"[/,;|()\[\]]")
_HYPHEN = re.compile(r"(?<=\w)-(?=\w\w)")
_TERMINAL = re.compile(r"([+-]?)([A-D1-4]?)(INPUT|VIN|IN|VI|OUTPUT|VOUT|OUT|VO)?([+-]?)([A-D1-4]?)([+-]?)")
_CHANNELS = {"A": "1", "B": "2", "C": "3", "D": "4"}
_SAME_WORD = {"A": ("ANODE",), "B": ("BASE",), "C": ("COLLECTOR", "CATHODE"), "D": ("DRAIN",), "E": ("EMITTER",),
              "ENA": ("EN",), "ENABLE": ("EN",), "FLT": ("FAULT",), "G": ("GATE",), "GROUND": ("GND",),
              "K": ("CATHODE",), "PGOOD": ("PG",), "REXT": ("RCEXT",), "RST": ("RESET",), "RXD": ("RX",),
              "S": ("SOURCE",), "SCLK": ("SCK",), "SHUTDOWN": ("SHDN",), "TXD": ("TX",)}
_LOW_N_FIRST = re.compile(r"(?<![A-Za-z0-9])n(?=[A-Z]{2})")
_LOW_N_LAST = re.compile(r"(?<![A-Za-z0-9])([A-Z][A-Z0-9_]*[A-Z0-9])(?:n|_N)(?![A-Za-z0-9])")
_LOW_WORDS = "RST|RESET|CS|SS|INT|IRQ|OE|WE|WP|HOLD|SHDN|FAULT|FLT|SLEEP|ALERT"
_ACTIVE_LOW = re.compile(r"N(%s)|(%s)[NB]" % (_LOW_WORDS, _LOW_WORDS))
_RAILS = {"V+": re.compile(r"\+?V(CC|DD|S)?\+?"), "V-": re.compile(r"-?V(CC|DD|S|EE|SS)?-|V(SS|EE)|GND")}
_GROUND = re.compile(r"\w*(GND|VSS)\w*")
_SUPPLY = re.compile(r"[ADIOP]*V(?!SS)(CC|DD|S|BAT|IN|P)?\w*\+?")


def _plain(name):
    return re.sub(r"[\s_]", "", _RAISED.sub(r"\1", name.translate(_MINUS_SIGNS))).upper()


def _words(text):
    """Everything in a name that may be a name of its own, and the whole without its separators (GPIO26_ADC0 for
    GPIO26/ADC0), but not when one part is the thermal pad: the whole of VOUT/EP is no other name."""
    found = set()
    for part in _BETWEEN_NAMES.split(text):
        whole = _HYPHEN.sub("", part)
        found |= {whole} if _THERMAL_PAD.fullmatch(whole) else {whole, *_HYPHEN.split(part)}
    if not any(_THERMAL_PAD.fullmatch(w) for w in found):
        found.add(_HYPHEN.sub("", _BETWEEN_NAMES.sub("", text)))
    return found


def _forms(word):
    """One name without its overbar, in the forms other people write it in."""
    if _THERMAL_PAD.fullmatch(word):
        return {_THERMAL, "GND", "V-"} if _GROUND.fullmatch(word) else {_THERMAL}
    t = _TERMINAL.fullmatch(word)
    signs = "".join(t[i] for i in (1, 4, 6)) if t else ""
    channel = t[2] + t[5] if t else ""
    if t and max(len(signs), len(channel)) <= 1 and (t[3] or word == signs):
        kind = "OUT" if "O" in (t[3] or "") else "IN"
        return {"%s%s%s" % (kind, _CHANNELS.get(channel, channel), signs), kind + signs}
    if len(word) > 1 and word[0] in "+-":
        word = word[1:] + word[0]
    names = {word, *_SAME_WORD.get(word, ())}
    low = _ACTIVE_LOW.fullmatch(word)
    if low:
        plain = low[1] or low[2]
        names |= {"~" + n for n in (plain, *_SAME_WORD.get(plain, ()))}
    return names | {rail for rail, spelled in _RAILS.items() if any(spelled.fullmatch(n) for n in names)}


def _spellings(name):
    """The forms in which two names of one pin meet; a name can list several with a slash. +IN A, INA+ and 1IN+ all
    give IN1+, and IN+ for symbols that do not number their channels; an overbar and the letters that stand for one
    (nRESET, RESET_N, NRST) give ~."""
    written = _LOW_N_FIRST.sub("~", name.replace("{slash}", "/"))
    found = set()
    for spelled in {written, _LOW_N_LAST.sub(r"~\1", written)}:
        text = _BAR.sub(r"~\1", _plain(spelled))
        text = re.sub(r"(^|[(,/])[/!](?=\w)", r"\1~", text)
        if _NO_CONNECTION.fullmatch(text):
            return set(_OPEN)
        for word in _words(text):
            core = word.strip("~#")
            barred = bool(core) and core != word
            found |= {"~" + f.lstrip("~") if barred else f for f in _forms(core) if core}
    return found


def _net(words):
    """What a name says about the connection. The thermal pad's own names say nothing."""
    return words - {_THERMAL, *_OPEN} if _THERMAL in words else words


def _says_ground(words):
    return any(w == "V-" or _GROUND.fullmatch(w) for w in words)


def _is_bare_pad(words):
    """Whether a name only says that the pin is the thermal pad."""
    return _THERMAL in words and not _net(words)


def _same_pad(one, other):
    """Whether two names can both stand for one thermal pad. It is often called after the ground it is soldered to;
    a name such as VOUT/EP says that it is connected to something else, and then it is no ground."""
    if _THERMAL not in one | other:
        return False
    first, second = _net(one), _net(other)
    if _THERMAL in one and _THERMAL in other and not (first and second):
        return True
    pad, net = (first, second) if _THERMAL in one else (second, first)
    return bool(first & second) or (_says_ground(net) and (not pad or _says_ground(pad)))


def _agree(own, right):
    return bool(_net(own) & _net(right)) or _same_pad(own, right)


def is_unconnected(name):
    """Whether a name says that the pin has no connection inside the part."""
    return _NO_CONNECTION.fullmatch(_plain(name)) is not None


def is_blank(name):
    """Whether a pin has no name; KiCad also writes ~ for that."""
    return not _spellings(name)


def is_thermal_pad(name):
    return _is_bare_pad(_spellings(name))


def is_ground(name):
    return _says_ground(_spellings(name))


def is_rail(name):
    """Whether a pin is a ground or a supply, going by its name."""
    return is_ground(name) or any(_SUPPLY.fullmatch(w) for w in _spellings(name))


def same_name(one, other):
    return _agree(_spellings(one), _spellings(other))


def _named(pins):
    """The spellings of every pin of a part. A bare sign is an input of an amplifier; it can also be a supply, unless
    another pin is called like that supply."""
    names = {number: _spellings(name) for number, name in pins.items()}
    for sign in "+-":
        if not any("V" + sign in spelled for spelled in names.values()):
            for number, name in pins.items():
                if _plain(name) == sign:
                    names[number].add("V" + sign)
    return names


def _with_an_inverse(names):
    """Names a part has twice, once with an overbar, such as Q and its inverse."""
    words = {w for spelled in names.values() for w in spelled}
    return {w for w in words if "~" + w in words}


def _without_bars(names, paired):
    """The names without their overbars, unless the bar tells two pins of the part apart."""
    bare = lambda w: w[1:] if w.startswith("~") else w
    return {number: {w if bare(w) in paired else bare(w) for w in spelled} for number, spelled in names.items()}


def _same_rail(one, other):
    """Whether two names are both grounds or both supplies, such as VDD and VDDIO."""
    return any(any(r.fullmatch(w) for w in one) and any(r.fullmatch(w) for w in other) for r in (_GROUND, _SUPPLY))


def _verdict(number, mine, theirs):
    """What the name of one pin is worth, given all names of the symbol and of the reference. A name the reference
    has on another pin is a mistake; it is only a doubtful name if that other pin is right as well and the two are the
    same rail or one is the bare pad."""
    own, right = mine[number], theirs[number]
    if not own:
        return "fits" if _THERMAL in right else "unnamed"
    if _same_pad(own, right):
        return "fits"
    shared = len(_net(own) & _net(right))
    pad_called_ground = _THERMAL in right and _says_ground(_net(own))
    pad_left_open = _THERMAL in own and right == _OPEN
    better = [other for other, words in theirs.items() if other != number
              and (len(own & words) > shared or (pad_called_ground and _says_ground(words)))]
    if not better or own == _OPEN:
        return "fits" if shared or pad_left_open else "renamed"
    exchanged = any(not _agree(mine.get(other, right), theirs[other]) for other in better)
    related = pad_left_open or _is_bare_pad(own) or _is_bare_pad(right) or _same_rail(own, right)
    return "swapped" if exchanged or not related else "renamed"


# swapped, renamed: (number, the symbol's name, the reference's name); missing, extra, unnamed: numbers
PinDifferences = namedtuple("PinDifferences", "missing extra swapped renamed unnamed")


def compare_pins(symbol, reference):
    """Which pins of a symbol the reference (a datasheet note or KiCad's own symbol) has elsewhere or under another
    name. A name that belongs to another pin is a mistake; a name the reference does not have may be a synonym, so
    only a person can say. Pins without a name are fine when all of them are of one kind, such as the outputs of
    KiCad's op-amps: when every other pin is where it belongs, so are they."""
    drawn, listed_ = _named(symbol), _named(reference)
    paired = _with_an_inverse(drawn) | _with_an_inverse(listed_)
    mine, theirs = _without_bars(drawn, paired), _without_bars(listed_, paired)

    def lists(name, other):  # one of the names a pin has is the other name, as in RFI (GND) for RFI
        return not is_blank(other) and _plain(other) in _BETWEEN_NAMES.split(_plain(name))
    verdicts = {n: "fits" if lists(name, reference[n]) else _verdict(n, mine, theirs)
                for n, name in symbol.items() if n in theirs}
    of = lambda verdict: tuple((n, symbol[n], reference[n]) for n, v in verdicts.items() if v == verdict)
    unnamed = [n for n, v in verdicts.items() if v == "unnamed"]
    of_one_kind = unnamed and set.intersection(*(theirs[n] for n in unnamed))
    return PinDifferences(
        missing=tuple(n for n, right in theirs.items() if n not in symbol and right != _OPEN and _THERMAL not in right),
        extra=tuple(n for n in symbol if n not in reference),
        swapped=of("swapped"), renamed=of("renamed"), unnamed=() if of_one_kind else tuple(unnamed))


# ---------------------------------------------------------------- diodes
ANODE, CATHODE = frozenset({"A", "ANODE"}), frozenset({"K", "C", "CATHODE"})
_BOTH_WAYS = re.compile(r"\d(B|BA|C|CA)(?![A-Z\d])", re.I)


def works_both_ways(name):
    """Whether a diode protects against both polarities, going by the end of its order number (SMBJ5.0CA)."""
    return _BOTH_WAYS.search(name) is not None


# ---------------------------------------------------------------- numbers of pins and pads
_SHELL = re.compile(r"SH(IELD|ELL|LD)?\d*|CASE|CHASSIS|HOUSING|MP\d*|MOUNT(ING)?[ _]?(PIN|PAD|TAB)?\d*", re.I)


def _place(name):
    """A number in two parts: A and 12 for A12. Without a digit it is the first."""
    letters = name.rstrip("0123456789")
    return letters.upper(), int(name[len(letters):] or 0)


def is_shell(number, name):
    """Whether a pin is the metal around a plug or only holds it, which some plugs do not have."""
    return any(_SHELL.fullmatch(w) for w in (number, name))


def pads_left_over(pins, pads):
    """The pads a pin without one can be meant for: they have no pin and come after the last pad that has one, or are
    numbered in another way. One between the others is nearly always a contact the symbol leaves out."""
    last = {}
    for letters, count in (_place(p) for p in pads if p in pins):
        last[letters] = max(count, last.get(letters, count))
    return [p for p in pads if p not in pins and _place(p)[1] > last.get(_place(p)[0], -1)]


def is_left_out(number, pads):
    """Whether a pad is missing in the middle of others and not after the last one, or none is numbered this way."""
    letters, count = _place(number)
    same = [place for start, place in map(_place, pads) if start == letters]
    return not same or max(same) > count


def numbers_differ(pins, pads, missing):
    """Whether the footprint numbers its pads in another way than the symbol its pins. Then the pins that do have a
    pad may be on the wrong ones, too."""
    if pads and not set(pins).intersection(pads):
        return True
    kinds = {_place(p)[0] for p in missing}
    return any(_place(p)[0] in kinds for p in pads_left_over(pins, pads))


# ---------------------------------------------------------------- the order of the legs in a package
_LEGS = {"bipolar transistors": frozenset("BCE"), "MOSFETs": frozenset("DGS")}
_END = {"bipolar transistors": "E", "MOSFETs": "S"}
_LEG_WORDS = re.compile("BASE|COLLECTOR|EMITTER|GATE|DRAIN|SOURCE")
# The orders makers share; the first one is the usual one. TO-92 is left out because makers differ there.
_ORDERS = {
    "bipolar transistors": {"SOT-23": ("BEC",), "SOT-323": ("BEC",), "SOT-89": ("BCE",), "SOT-223": ("BCE",),
                            "TO-247": ("BCE",)},
    "MOSFETs": {"SOT-23": ("GSD", "DSG", "SDG"), "SOT-323": ("GSD",), "SOT-223": ("GDS",), "TO-220": ("GDS",),
                "TO-247": ("GDS",), "TO-252": ("GDS",), "TO-263": ("GDS",)},
}
_TRANSISTOR_KIND = re.compile(r"(?<![A-Z])(NPN|PNP|[NP]MOS)(_Darlington|_BRT|_Depletion)?(?![A-Z])", re.I)
_P_CHANNEL = re.compile(r"(?<![A-Z\d])P[ -]?(CH|MOS)", re.I)
_PACKAGE = re.compile(r"(SOT|TO)-(\d+)(?!-[4-9]|\d)")
_CRYSTAL = re.compile(r"Crystal_SMD_.*-4Pin", re.I)


def _legs(pins):
    """What is on pins 1, 2 and 3 of a transistor, one letter for each leg."""
    names = [pins.get(n, "").strip("~{} ").upper() for n in "123"]
    return "".join(n[0] if _LEG_WORDS.fullmatch(n) else n for n in names)


def wrong_order(pins, package):
    """What is wrong with a symbol's numbers on one of KiCad's footprints, or None."""
    if _CRYSTAL.match(package) and pins.keys() == {"1", "2"}:
        return "has pins 1 and 2, but a crystal with four pads has its other end on pad 3, not on 2"
    legs, found = _legs(pins), _PACKAGE.match(package)
    if found is None or len(legs) != 3 or not pins.keys() <= set("1234"):
        return None
    for kind, letters in _LEGS.items():
        right = _ORDERS[kind].get(found[0], ())
        if letters == set(legs) and right and legs not in right:
            return "has %s on pins 1, 2 and 3, but %s in %s have %s there" % (
                ", ".join(legs), kind, found[0], ", ".join(right[0]))
    return None


def fitting_symbol(symbol, package, has_tab):
    """The name of KiCad's general symbol of the same kind with the right order for a package. With has_tab the
    footprint has a pad 4, the same as the leg in the middle."""
    kind, found = _TRANSISTOR_KIND.search(symbol), _PACKAGE.match(package)
    if kind is None or found is None:
        return None
    orders = _ORDERS["MOSFETs" if kind[1].upper().endswith("MOS") else "bipolar transistors"].get(found[0])
    if not orders:
        return None
    return "Q_%s%s_%s" % (kind[1].upper(), kind[2] or "", orders[0] + (orders[0][1] if has_tab else ""))


def is_wired_to_fit(kind, pins, package, low, high):
    """Whether a transistor with the wrong order has wires for the right one, so that only the names in the drawing
    are wrong. The emitter or source is nearly always the end at ground, or for a PNP the end at the supply; low and
    high are the pins that are there. A P-channel transistor says nothing: its source is at the supply in a switch,
    its drain where it protects against a reversed battery."""
    legs, found, named = _legs(pins), _PACKAGE.match(package), _TRANSISTOR_KIND.search(kind)
    if found is None or _P_CHANNEL.search(kind):
        return False
    ends = high if named is not None and named[1].upper() == "PNP" else low
    return any(str(order.index(end) + 1) in ends and str(legs.index(end) + 1) not in ends
               for family, end in _END.items() if _LEGS[family] == set(legs)
               for order in _ORDERS[family].get(found[0], ())[:1])
