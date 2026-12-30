"""The wiring rules of audit.py: supply and ground mixed up, swapped data lines, a pin number on two nets, parts the wrong way round, crystal capacitors, start-up pins, USB-C resistors, plug order, bridged parts, capacitors without a ground, one voltage on two nets.
usage: import audit_nets; audit_nets.check(audit_nets.read(sch.netlist(ROOT)))   (no command line; yields (level, code, message, [refs]), level error | warning | question)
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
import re
from collections import Counter, defaultdict, namedtuple

import sch
from audit_names import (ANODE, CATHODE, farads, in_rows, is_ground, is_ground_net, is_negative_net, is_supply_net,
                         is_thermal_pad, is_unconnected, is_unnamed, listed, number_order, numbered, ohms, short_name,
                         shortened, works_both_ways)


def rx(pattern):
    return re.compile(pattern, re.I)


# ---------------------------------------------------------------- the netlist
class Pin(namedtuple("Pin", "number name kind net")):
    """kind is KiCad's electrical type, such as input; an open pin has no net."""

    @property
    def only_name(self):
        """The name, or nothing if it lists several, because then any of them may count."""
        name = self.name.replace("{slash}", "/").strip()
        return "" if re.search(r"[/,;|()\s]", name) else name


class Part(namedtuple("Part", "ref value footprint symbol fitted on_board pins description")):
    @property
    def is_resistor(self):
        return self._is_a("R")

    @property
    def is_capacitor(self):
        return self._is_a("CP?")

    def _is_a(self, letters):
        return len(self.pins) == 2 and bool(re.match(letters + r"\d", self.ref)
                                            or re.match(letters + r"(_|$)", self.symbol.partition(":")[2]))


class Nets:
    """parts {ref: Part}; nets {name: [(ref, Pin)]}; labels {name: the name as written on its sheet}, with the sheet
    path only where two nets share the short name; doubled: references several parts have, which KiCad does not keep
    apart, so the pins are those of all of them; lost: "REF.PIN" of pins KiCad leaves out of the netlist, which look
    open here and are not known to be."""

    def __init__(self, parts, nets, labels, doubled, lost):
        self.parts, self.nets, self.labels, self.doubled, self.lost = parts, nets, labels, doubled, lost

    def parts_on(self, net):
        return {ref for ref, _ in self.nets.get(net, ())}

    def others(self, net, part):
        return self.parts_on(net) - {part.ref}

    def called(self, net):
        return self.labels.get(net, net)


def _merged(pins):
    """Each pin once for every net it is on. A symbol can have several pins with one number, or without one; the
    number is connected if one of them is."""
    alike = defaultdict(dict)
    for pin in pins:
        alike[pin.number or pin.name][pin] = None
    found = [p for same in alike.values() for p in [q for q in same if q.net] or list(same)[:1]]
    return tuple(sorted(found, key=lambda p: number_order(p.number or p.name)))


def _lost(comp, connected):
    """The pins of a part that are on no net, not even on one for an open pin. A unit without any pin on a net is not
    placed, unless the part has no other one; a pin it shares with another unit says nothing about that."""
    numbers = {p.number for p in connected}
    units = [[p.get("num", "") for p in unit.iter("pin")] for unit in comp.iter("unit")]
    uses = Counter(n for unit in units for n in set(unit))
    for unit in units:
        own = [n for n in unit if uses[n] == 1]
        if len(units) == 1 or numbers.intersection(own or unit):
            yield from ("%s.%s" % (comp.get("ref"), n) for n in unit if n not in numbers)


def read(root, doubled=()):
    """Nets from the root of a kicadxml netlist. A libpart's pin list counts only for pins that are on no net: KiCad
    has one list for a symbol, also when two sheets have different versions of it."""
    known = {(p.get("lib"), p.get("part")): [Pin(n.get("num", ""), n.get("name", ""), n.get("type", ""), "")
                                             for n in p.iter("pin")] for p in root.iter("libpart")}
    plain = lambda net: net.replace("{slash}", "/")
    names, joined = {}, defaultdict(list)
    for net in root.iter("net"):
        name = net.get("name", "")
        if name.startswith("unconnected-("):
            name = ""
        else:
            name += " (%s)" % net.get("code") if name in names else ""
            names[name] = None
        for node in net.iter("node"):
            kind = node.get("pintype", "")
            kind = kind[:-len("+no_connect")] if kind.endswith("+no_connect") else kind
            joined[node.get("ref", "")].append(Pin(node.get("pin", ""), sch.pin_name(node), kind, plain(name)))
    parts, lost = {}, {}
    for comp in root.iter("comp"):
        ref, src = comp.get("ref", ""), comp.find("libsource")
        lost.update(dict.fromkeys(_lost(comp, joined[ref])))
        key = (src.get("lib"), src.get("part")) if src is not None else (None, None)
        marks = {p.get("name") for p in comp.findall("property") if p.get("value") is None}
        parts[ref] = Part(ref, comp.findtext("value") or "", comp.findtext("footprint") or "", ":".join(filter(None, key)),
                          "dnp" not in marks, "exclude_from_board" not in marks, _merged(joined[ref] + known.get(key, [])),
                          comp.findtext("description") or "")
    nets = {plain(n): [] for n in names}
    for ref, part in parts.items():
        for pin in part.pins:
            if pin.net:
                nets[pin.net].append((ref, pin))
    often = Counter(map(short_name, names))
    labels = {plain(n): plain(short_name(n) if often[short_name(n)] == 1 else n) for n in names}
    return Nets(parts, nets, labels, set(doubled) & parts.keys(), lost)


# ---------------------------------------------------------------- the rules
_GROUND_PIN = rx(r"[ADPS]?GND[AD]?\d*")
_LOWEST_PIN = rx(r"VSS[AD]?\d*")
_SUPPLY_PIN = rx(r"[AD]?V(CC|DD)(A|IO|\d)*|VCCIO|VDDIO|V\+")
_NEGATIVE_PIN = rx(r"V-|VEE|-V.*|VNEG")
_PLUG = rx(r"(J|P|X|CN|CON|USB)\d")
_SHIELD = rx(r"CHASSIS|SHIELD|CASE|EARTH|(?<![A-Z])PE(?![A-Z])")
_TWO_ENDS = re.compile(r"(R|C|L|FB|F|D)\d")
_CHIP = re.compile(r"(U|IC|Q|D)\d")
_CONTROLS = re.compile(r"(U|IC|Q)\d")
_VOLTAGE = rx(r"\+?(\d+)(?:V(\d*)|\.(\d+)V)")
_FEEDS = re.compile(r"(J|P|X|CN|CON|BT|BAT|TP|H|L|FB|F|Q|T|JP|SW|S|K|M|MOD|A|NT|PS)\d")
_FEEDS_BY_SYMBOL = rx(r"Conn|Jumper|Switch|SW_|Battery|TestPoint")
_FEEDS_A_DIODE = re.compile(r"(J|P|X|CN|CON|USB|BT|BAT|L|FB|F|T|JP|SW|S|K|U)\d")
_GIVES_POWER = rx(r"OUT|VO|SW|LX|REG|\d+V")
_NOT_FITTED = rx(r"DN[PIF]|N\.?C|N/?[AF]|NO.?POP")
_SAYS_NOT_FITTED = rx(r"(?<![A-Z])DN[PIF](?![A-Z])")
_NOTHING = rx(r"0+([.,]0+)?\s*(R0*|Ω|ohms?)?(?![\w.,])")
_ALMOST_NOTHING = rx(r"0*[.,]?0*\d?\s*(R|m|Ω|ohms?)?\d*")
_AT_MOST_100_OHMS = rx(r"(100|\d{1,2}([.,]\d+)?)\s*(R|Ω|ohms?)?\d*")
_USB_C_DEVICE, _USB_C_OFF = 5_100, 0.2  # ohms to ground on each CC pin, and the share that may be off

# data lines: a pair is (first line, second line, whether no program can move the two lines to other pins)
_word = lambda names: rx(r"(?<![A-Z])(%s)(?![A-Z+-])" % names)
_I2C = (_word("SDA"), _word("SCL"), False)
_SPI = (_word("MISO|CIPO"), _word("MOSI|COPI"), False)
_PAIRS = (_I2C, (_word("SWDIO"), _word("SWCLK"), True), (_word(r"(USB|U)?(D\+|DP)"), _word("(USB|U)?(D-|DM|DN)"), True),
          (_word("CAN_?H"), _word("CAN_?L"), True))
_TO_THE_CHIP, _FROM_THE_CHIP = rx(r"MOSI|COPI"), rx(r"MISO|CIPO")
_INTO_IT, _OUT_OF_IT = rx(r"S?DI|SI|S?DIN"), rx(r"S?DO|SO|S?DOUT")
_CHOSEN = rx(r"N?S?CS\d?[NB]?|N?SS[NB]?|N?CE[NB]?|SYNC|SEL|LOAD")
_FOUR_LINES = rx(r"(QUAD|OCTO|HEXA|Q|X)SPI")
_PORT = rx(r"[PR][A-L]\d+|P\d+|GP(IO)?\d+|IO\d+")
_SPI_LINE = rx(r"(MOSI|COPI)|MISO|CIPO")
_USB_PINS = (rx(r"(USB_?|U)?D[P+]"), rx(r"(USB_?|U)?D[MN-]"))
_QWIIC = rx(r"QWIIC|STEMMA[ _-]?QT")
_LIKE_QWIIC = rx(r"[SB]M04B-SRSS|AFC10-S04|1X04_1MM")
_SMALL_PLUG = rx(r"JST|" + _LIKE_QWIIC.pattern)
_ONLY_A_PLUG = rx(r"(%s)([ _-]?(CONN|PLUG|SOCKET|SMD|RA)\w*)*" % _QWIIC.pattern)
_PROTECTS = rx(r"PROTECTION|ESD|TVS")
_OHMS_OF_A_PULL_UP, _MOST_PINS_ON_THE_WAY, _LONGEST_WAY = 1_000, 10, 3

# parts with a direction
_SURELY_A_SUPPLY = rx(r"\d+V|V(CC|DD|BUS|BAT|SYS|MOT)|\+(BAT|HV|PWR|V(DC)?$|\d)")
_DIODE = rx(r"(D|LED|CR|ZD|TVS)\d")
_LED = rx(r"(?<![A-Z])LED(?![A-Z])")
_ONLY_LEDS = rx(r"(?<![A-Z])LEDS?$")
_ZENER = rx(r"ZENER")
_ELECTROLYTIC = rx(r"C_Polarized|CP(_|$)")
_EXPLAINS_AN_LED = re.compile(r"(L|T|TR|BT|BAT|F)\d")  # a coil, a battery, a fuse
_TEST_POINT = re.compile(r"TP\d")
_UPPER_END, _LOWER_END = rx(r"(D|DRAIN|C|COLLECTOR)\d?"), rx(r"(S|SOURCE|E|EMITTER)\d?")
_N_TYPE, _P_TYPE = rx(r"NMOS|NPN|(?<![A-Z])N-?(CH|FET|MOS)"), rx(r"PMOS|PNP|(?<![A-Z])P-?(CH|FET|MOS)")
_JFET = rx(r"JFET")
_BELOW_GROUND = rx(r"GND|VSS|VEE|NEG|MINUS|^-|-$")
_OHMS_OF_A_SHUNT = 1

# processors that never start
_CRYSTAL, _NO_CRYSTAL = rx(r"CRYSTAL|XTAL|RESONATOR"), rx(r"OSC|SPEAKER|BUZZER")
_FAR_TOO_MUCH = 1e-9  # farads at a crystal: a hundred times what one needs
_ESP32 = rx(r"ESP32(-[A-Z]\d+)?-(WROOM|WROVER|MINI|SOLO|PICO)")
_BOARD, _PINS_OF_A_BOARD = rx(r"DEV|KIT|BOARD"), frozenset({"5V", "VBUS", "VUSB", "VIN"})
_LOADS_IF_LOW = {"": "0", "-S2": "0", "-S3": "0", "-C2": "9", "-C3": "9", "-C6": "9", "-H2": "9"}  # IO pin by family
_STM32 = rx(r"STM32(F[0-4]|L[01])")
_MODULE_SUPPLY = rx(r"\+?3V3|\+?3\.3V|V(CC|DD)\w*")
_BUTTON = rx(r"SW_PUSH|BUTTON|TACT")


def suits_other_way(kind, anode, cathode):
    """Whether a diode with these nets makes more sense the other way round. kind has all its names; only an LED leads
    to ground, everything else away from it."""
    if _LED.search(kind):
        return is_ground_net(anode) or is_supply_net(cathode)
    return is_ground_net(cathode)


def _is_led(part):
    """Whether the symbol is an LED, or its library has nothing else."""
    library, _, name = part.symbol.rpartition(":")
    return bool(_LED.search(name) or _ONLY_LEDS.search(library))


def _grounds(part):
    """VSS is ground, except on a chip that has a GND as well: there it can be a supply."""
    return ([p for p in part.pins if _GROUND_PIN.fullmatch(p.only_name)]
            or [p for p in part.pins if _LOWEST_PIN.fullmatch(p.only_name)])


def _supply_pins(part):
    return [p for p in part.pins if _SUPPLY_PIN.fullmatch(p.only_name)]


def _has_a_ground(part):
    """Whether a part has a pin for ground, going by the names. That can be its thermal pad."""
    return any((is_ground(p.name) and not _NEGATIVE_PIN.fullmatch(p.only_name)) or is_ground_net(p.name)
               or (is_thermal_pad(p.name) and is_ground_net(p.net)) for p in part.pins)


def _below_ground(part):
    """The pins at the lower end of a chip that can have ground, or a supply, at its upper one. An op-amp or an ECL
    chip can, but not with a pin for ground, and a supply above ground does not belong at the lower end. Early chips
    such as the 4004 have VDD there and VSS above."""
    supplies = _supply_pins(part)
    if supplies and all(is_negative_net(p.net) for p in supplies):
        return supplies
    lower = [p for p in part.pins if p.net and _NEGATIVE_PIN.fullmatch(p.only_name)]
    can_be = not any(is_ground_net(p.net) or is_supply_net(p.net) for p in lower)
    return lower if can_be and not _has_a_ground(part) else []


def _lives_off_its_data(part):
    """Whether a sensor gets its power from its only wire, DQ. Then its supply pin is on ground."""
    return ("DQ" in {p.only_name.upper() for p in part.pins}) and len({p.net for p in part.pins} - {""}) == 2


def _doubles_a_voltage(part):
    """Whether a charge pump is turned round. Then its ground pin takes the supply."""
    nets = {p.only_name.upper(): p.net for p in part.pins}
    return {"CAP+", "CAP-"} <= nets.keys() and any(is_ground_net(nets.get(n, "")) for n in ("OUT", "VOUT"))


def _leads_to_ground(part):
    return any(is_ground_net(p.net) for p in part.pins)


def _spi_lines(name):
    """Which data lines of SPI a net or a pin is named for: the one to the chips or the one from them."""
    return set() if is_unnamed(name) else {"to" if m[1] else "from" for m in _SPI_LINE.finditer(short_name(name))}


def _first_name(pin):
    """DI for DI(IO0), and SDI for SDI/SDA."""
    return re.split(r"[/(]", pin.name.replace("{slash}", "/"))[0].strip("~{} ")


def _has_a_port(pin):
    return any(map(_PORT.fullmatch, re.split(r"[^A-Z0-9]+", pin.name.upper())))


def _joined(part, net):
    """The nets a part joins to one of its nets, with that one. A small resistor does, and so does a chip that has two
    pins of one name for each line. A large resistor pulls a line up: if several do, the lines meet at the supply."""
    if part.is_resistor:
        return [p.net for p in part.pins] if (ohms(part.value) or 0) < _OHMS_OF_A_PULL_UP else []
    if len(part.pins) > _MOST_PINS_ON_THE_WAY:
        return []
    often = Counter(p.name for p in part.pins)
    lines = {p.name for p in part.pins
             if p.net == net and often[p.name] == 2 and len(p.name) > 1 and not is_unconnected(p.name)}
    return [p.net for p in part.pins if p.name in lines]


def _is_button(part):
    return len(part.pins) == 2 and _BUTTON.search(part.symbol) is not None


def _module_supplies(part):
    """The nets a module gets its power from, whatever they are called."""
    return {p.net for p in part.pins if _MODULE_SUPPLY.fullmatch(p.only_name)} - {""}


class Wiring:
    """What the connections say, over the parts that are fitted and on the board.

    cathodes: {ref: the pin at the cathode, None if the symbol does not make it clear}, for parts of two pins; for
    others the pin names decide. turned: diodes and transistors whose legs are others than the drawing says, so the
    drawing does not tell what they do. stand_ins: chips on a row of pins, each standing for a module plugged in
    there. functions: {ref: {pin number: what else a processor's pin can do}}."""

    def __init__(self, nets, cathodes, turned, stand_ins, functions):
        self.n, self.cathodes, self.turned, self.stand_ins, self.functions = nets, cathodes, turned, stand_ins, functions
        self.parts = [p for p in nets.parts.values() if p.fitted and p.on_board and p.ref not in nets.doubled
                      and not _NOT_FITTED.fullmatch(p.value.strip()) and not _SAYS_NOT_FITTED.search(p.value)]
        self.fitted = {p.ref: p for p in self.parts}
        self.ways = {}
        self.joined = self.joined_supplies()

    def check(self):
        """(level, code, message, refs) of every mistake, said once for the parts that share it."""
        found = defaultdict(list)
        for part in self.parts:
            rules = (self.bridged,) if len(part.pins) == 2 else (self.supply, self.data_lines, self.usb_c)
            for rule in (self.doubled_pin, *rules, self.polarity, self.start_up):
                for problem in rule(part):
                    found[problem].append(part)
        for (level, code, message), parts in found.items():
            values = {p.value.strip("~ ") for p in parts}
            value = values.pop() if len(values) == 1 else ""
            refs = [p.ref for p in parts]
            yield level, code, "%s%s: %s" % (in_rows(refs), " (%s)" % value if value else "", message), refs
        for net, parts in self.joined.items():
            refs = sorted((p.ref for p in parts), key=number_order)
            yield ("error", "supply-mixed-up", "%s have their pins for ground on %s, so ground and this supply are one "
                   "net" % (shortened(refs), self.n.called(net)), refs)
        yield from self.split_supplies()
        yield from self.lost_grounds()

    def pins_on(self, pins):
        """Each pin with its name and its net, in one row if they share both."""
        same = {}
        for p in pins:
            same.setdefault((p.name, p.net), []).append(p.number)
        return listed(["%s (%s) %s on %s" % (numbered("pin", numbers), name, "is" if len(numbers) == 1 else "are",
                                             self.n.called(net)) for (name, net), numbers in same.items()])

    # ------------------------------------------------------------ supplies
    def supply(self, part):
        """A pin for ground on a supply, or the other way round."""
        high = [p for p in _grounds(part) if p.net not in self.joined and is_supply_net(p.net)]
        low = [p for p in _supply_pins(part) if is_ground_net(p.net)]
        exchanged = bool(high and low)
        if not exchanged:
            high = [] if _doubles_a_voltage(part) else high
            low = [] if _lives_off_its_data(part) else low
        if high or low:
            wrong = sorted([*high, *low, *_below_ground(part)], key=part.pins.index)
            ask = self.other_reason(part, exchanged)
            yield "question" if ask else "error", "supply-mixed-up", self.pins_on(wrong) + ask

    def other_reason(self, part, exchanged):
        """What else can explain a supply on the wrong pin, as the end of a question."""
        if not any(map(is_supply_net, self.n.nets)):
            return ", and nothing here has the name of a supply. Does the part need power?"
        if part.ref in self.stand_ins:
            return (", but it stands on %s. Is it a module with its pins in another order?"
                    % part.footprint.partition(":")[2])
        if _below_ground(part):
            return ". Does it work below ground?"
        if not _has_a_ground(part) and any(is_supply_net(p.net) for p in _supply_pins(part)):
            return ", and no pin is called ground. Is that the ground, in spite of the name?"
        if (_PLUG.match(part.ref) or part.symbol.startswith("Connector")) and not exchanged:
            return ". Is this plug used for something else?"
        return ""

    def joined_supplies(self):
        """Supplies that three kinds of parts have their ground on, so that both are one net. If any part has it on a
        real ground, there are two nets, and each of these is wrong for itself."""
        users = defaultdict(list)
        for part in self.parts:
            nets = {p.net for p in _grounds(part)}
            if any(map(is_ground_net, nets)):
                return {}
            for net in filter(is_supply_net, nets):
                users[net].append(part)
        return {net: parts for net, parts in users.items() if len({p.symbol for p in parts}) >= 3}

    def split_supplies(self):
        """Two nets for one voltage, such as +3V3 and +3.3V, of which nothing feeds one."""
        nets = defaultdict(list)
        for net in self.n.nets:
            volts = _VOLTAGE.fullmatch(short_name(net))
            if volts:
                nets[float("%s.%s" % (volts[1], volts[2] or volts[3] or 0))].append(net)
        for same in nets.values():
            fed = [net for net in same if self.is_fed(net)]
            for net in same if fed else ():
                users = self.n.parts_on(net) & self.fitted.keys()
                if net not in fed and users:
                    yield ("error", "split-supply", "%s isn't connected to %s, and nothing feeds it: %s" % (
                        self.n.called(net), self.n.called(fed[0]), in_rows(users)), sorted(users, key=number_order))

    def is_fed(self, net):
        """Whether power can come from any part on a net."""
        for ref, pin in self.n.nets[net]:
            part = self.fitted.get(ref)
            if part is not None and (
                    _FEEDS.match(ref) or _FEEDS_BY_SYMBOL.search(part.symbol) or pin.kind in ("power_out", "output")
                    or _GIVES_POWER.search(pin.name) or (self.is_cathode(part, pin) and self.is_fed_by(part, net))
                    or (part.is_resistor and self.is_fed_through(part, net))):
                return True
        return False

    def is_fed_through(self, resistor, net):
        """Whether a resistor only connects a net, or filters what comes from a diode."""
        value = resistor.value.strip()
        if _ALMOST_NOTHING.fullmatch(value):
            return True
        return bool(_AT_MOST_100_OHMS.fullmatch(value)) and any(
            self.is_cathode(self.n.parts[ref], pin) and self.is_fed_by(self.n.parts[ref], end)
            for end in {p.net for p in resistor.pins} - {"", net} for ref, pin in self.n.nets[end])

    def is_fed_by(self, diode, net):
        """Whether a diode leads power to a net, and does not only protect a coil or a pin."""
        return any(is_supply_net(p.net) or any(map(_FEEDS_A_DIODE.match, self.n.others(p.net, diode)))
                   for p in diode.pins if p.net not in ("", net))

    def lost_grounds(self):
        """Capacitors that meet where nothing else is. A ground was meant there."""
        for places in self.n.nets.values():
            parts = [self.fitted.get(ref) for ref in {ref for ref, _ in places}]
            if len(parts) < 3 or not all(p and p.is_capacitor for p in parts):
                continue
            ends = {pin.net for p in parts for pin in p.pins}
            if not any(is_ground_net(e) or _SHIELD.search(short_name(e)) for e in ends):
                refs = sorted((p.ref for p in parts), key=number_order)
                yield ("warning", "lost-ground", "%s meet on a net that leads nowhere else, and none of them goes to "
                       "ground" % listed(refs), refs)

    # ------------------------------------------------------------ one part
    def doubled_pin(self, part):
        """A number that two pins of a symbol share although they lead to different nets. The mistake is in the symbol,
        so the message names no net and its parts share one. If a hidden pin is the only one on its net, KiCad may have
        given the pad the other net."""
        nets = defaultdict(dict)
        for pin in part.pins if part.footprint else ():
            if pin.number and pin.net:
                nets[pin.number].setdefault(pin.net, pin)
        for number, pins in nets.items():
            if len(pins) < 2:
                continue
            names = list(dict.fromkeys(p.name for p in pins.values() if p.name.strip("~")))
            what = "the symbol has pin %s %s%s on different nets" % (
                number, "twice" if len(pins) == 2 else "%d times" % len(pins), ", as %s," % listed(names) if len(names) > 1 else "")
            used = [net for net in pins if self.n.others(net, part)]
            if len(used) == 1:
                yield "question", "doubled-pin", what + ", and only one of them leads anywhere. Is the pad on that one?"
            elif used:
                yield "error", "doubled-pin", what + ". A pad has only one net"

    def bridged(self, part):
        """A part that does nothing. A resistor of 0 ohms has the same net on both ends often."""
        first, second = part.pins
        if part.is_resistor and _NOTHING.match(part.value.strip()):
            return
        if first.net and first.net == second.net and _TWO_ENDS.match(part.ref):
            yield "warning", "bridged-part", "both ends are on %s, which has no effect" % self.n.called(first.net)

    def usb_c(self, part):
        """A socket that takes power: its two resistors tell the charger to switch on. One whose ground is on a supply
        is for something else, such as testing cables."""
        pins = {p.name.upper(): p for p in part.pins}
        if not {"CC1", "CC2", "VBUS"} <= pins.keys() or _CHIP.match(part.ref):
            return
        is_plug = "plug" in ("%s %s %s" % (part.symbol, part.footprint, part.value)).casefold()
        power = pins["VBUS"].net
        if is_plug or any(is_supply_net(p.net) for p in _grounds(part)) or not power or not self.n.others(power, part):
            return
        if any("%s.%s" % (part.ref, pins[name].number) in self.n.lost for name in ("CC1", "CC2")):
            return
        nets = {name: pins[name].net for name in ("CC1", "CC2")}
        idle = [name for name, net in nets.items() if not net or not self.n.others(net, part)]
        if len(idle) == 2:
            what = ("CC1 and CC2 lead nowhere, so a USB-C charger gives no power. A device needs 5.1k to ground on each")
        elif nets["CC1"] == nets["CC2"]:
            if not any(map(_leads_to_ground, self.resistors_on(nets["CC1"], part))):
                return
            what = "CC1 and CC2 are on one net, so some cables give no power. Each needs 5.1k of its own to ground"
        elif idle:
            what = ("%s leads nowhere, so a USB-C charger gives no power with the plug one way round. A device needs "
                    "5.1k to ground on CC1 and on CC2" % idle[0])
        else:
            odd = {name: value for name, net in nets.items() for value in [self.odd_to_ground(net, part)] if value}
            if not odd:
                return
            what = ("%s %s to ground over %s, so many USB-C chargers give no power. A device needs 5.1k on each"
                    % (listed(list(odd)), "leads" if len(odd) == 1 else "lead", listed(sorted(set(odd.values())))))
        yield "warning", "usb-c-resistors", what

    def odd_to_ground(self, net, socket):
        """The value of the resistor that leads a net to ground, if a USB device has another one. A second resistor or a
        chip on the net can make up for it."""
        resistors = self.resistors_on(net, socket)
        if len(resistors) != 1 or any(map(_CONTROLS.match, self.n.others(net, socket))):
            return ""
        value = ohms(resistors[0].value) if resistors[0].ref in self.fitted else None
        odd = value and abs(value - _USB_C_DEVICE) > _USB_C_OFF * _USB_C_DEVICE
        return resistors[0].value.strip() if odd and _leads_to_ground(resistors[0]) else ""

    def resistors_on(self, net, part):
        return [p for p in (self.n.parts[ref] for ref in self.n.others(net, part)) if p.is_resistor]

    # ------------------------------------------------------------ data lines
    def data_lines(self, part):
        """A chip that protects the lines may have them in any order."""
        if not _PROTECTS.search(part.symbol):
            for rule in (self.crossed, self.named, self.spi, self.qwiic):
                yield from rule(part)

    def names(self, part, pin):
        """All names of a pin, and what else it can do."""
        return [*re.split(r"[/,;|()\s]+", pin.name.replace("{slash}", "/")),
                *self.functions.get(part.ref, {}).get(pin.number, ())]

    def along(self, net, part):
        """A net, and those its line runs on to behind resistors and chips that protect it."""
        key = net, part.ref
        if key not in self.ways:
            found, edge = {net}, {net}
            for _ in range(_LONGEST_WAY):
                edge = {end for here in edge for end in self.next_nets(here, part)} - found
                found |= edge
            self.ways[key] = found
        return self.ways[key]

    def next_nets(self, net, part):
        is_rail = lambda n: is_ground_net(n) or is_supply_net(n)
        if not is_rail(net):
            for ref in self.n.others(net, part) - self.n.doubled:
                yield from (end for end in _joined(self.n.parts[ref], net) if end and not is_rail(end))

    def named(self, part):
        """Two lines whose nets have each other's name. If only one of the two has, a label may just be odd; so may
        both, if the pin at the other end has the same name as this one."""
        for pair in _PAIRS:
            wrong, is_sure = [], False
            for own, other in (pair[:2], pair[1::-1]):
                for pin in part.pins:
                    net = short_name(pin.net)
                    if not (pin.net and not is_unnamed(pin.net) and own.search(pin.only_name)
                            and not other.search(pin.only_name) and other.search(net) and not own.search(net)
                            and self.n.others(pin.net, part)):
                        continue
                    differs = self.is_named_for(pin, part, other.search, pair)
                    if differs or not self.is_named_for(pin, part, own.search, pair):
                        wrong.append(pin)
                        is_sure = is_sure or differs
            if len({p.net for p in wrong}) > 1:
                yield self.swapped(wrong, is_sure)

    def swapped(self, pins, is_sure):
        if is_sure:
            return "error", "swapped-lines", self.pins_on(pins)
        return "question", "swapped-lines", self.pins_on(pins) + ". Are the pins swapped, or only the labels?"

    def is_named_for(self, pin, part, says, pair):
        """Whether a pin of another part at the other end has the function in the net's name. Many processors can have a
        function on any pin, so there the label can be what is wrong; the pins of a fixed line are always the same."""
        for net in self.along(pin.net, part):
            for ref, end in self.n.nets[net]:
                if ref == part.ref:
                    continue
                if not _has_a_port(end):
                    names = [end.only_name]
                else:
                    names = self.names(self.n.parts[ref], end) if pair[2] else []
                if any(map(says, names)):
                    return True
        return False

    def crossed(self, part):
        """Two lines that lead to each other's pins of another part, as far as the pin names tell: for nets whose names
        say nothing, for lines with something in between, and for a processor whose pins have other names."""
        for pair in (*_PAIRS, _SPI):
            own = self.ends(part, pair)
            if own is None or (pair is _SPI and _PLUG.match(part.ref)):
                continue
            nets = {net for pin in own[0] + own[1] for net in self.along(pin.net, part)}
            for ref in sorted({r for net in nets for r in self.n.others(net, part)}, key=number_order):
                other = self.n.parts[ref]
                far = self.far_ends(other, pair)
                if far is None or not far[2] or ref in self.n.doubled or _PROTECTS.search(other.symbol):
                    continue
                # both parts find the mistake when each names its pins: only the first of the two says it
                back = self.ends(other, pair), self.far_ends(part, pair)
                if (len(other.pins) != 2 and all(e and e[2] for e in back)
                        and number_order(ref) < number_order(part.ref)):
                    continue
                led = self.led_astray(part, own, far)
                if led:
                    yield self.lead_to_each_other(part, pair, led, ref, own[2])

    def led_astray(self, part, own, far):
        """Each pin with the one it leads to, if both lines are wrong and neither is right."""
        lead = lambda pins, ends: [(p, e) for p in pins for e in ends if e.net in self.along(p.net, part)][:1]
        if lead(own[0], far[0]) or lead(own[1], far[1]):
            return []
        led = lead(own[0], far[1]) + lead(own[1], far[0])
        return led if len(led) == 2 else []

    def lead_to_each_other(self, part, pair, led, ref, is_sure):
        said = []
        for (pin, end), line in zip(led, pair[:2]):
            function = next((w for w in self.names(part, pin) if line.search(w)), "")
            name = pin.only_name or _first_name(pin)
            said.append("pin %s (%s%s) leads to pin %s (%s)" % (
                pin.number, name, "" if function in (name, "") else ", " + function, end.number, end.name))
        what = "%s of %s" % (listed(said), ref)
        if is_sure or pair[2]:
            return "error", "swapped-lines", what
        return ("question", "swapped-lines", what
                + ". That only works if the program moves both lines itself. Is it meant to?")

    def ends(self, part, pair):
        """(pins of the first line, pins of the second, whether they have no other function), or None if it is not clear
        which ones they are. A switch or a hub has several and can turn the lines itself; a processor can have one
        function on several pins, but no pin with both. Pins whose net has the other line's name are left to named."""
        ends, is_named = [], True
        for own, other in (pair[:2], pair[1::-1]):
            pins = [p for p in part.pins if p.net and own.search(p.name)]
            if len({p.net for p in pins}) > 1:
                return None
            is_named = is_named and any(p.only_name and not _has_a_port(p) for p in pins)
            if any(not is_unnamed(p.net) and other.search(short_name(p.net)) for p in pins):
                return None
            names = [(p, self.names(part, p)) for p in pins or part.pins if p.net]
            ends.append([p for p, said in names if any(map(own.search, said)) and not any(map(other.search, said))
                         and not (pair is _SPI and any(map(_FOUR_LINES.search, said)))])
        first, second = ends
        if not first or not second or {p.net for p in first} & {p.net for p in second}:
            return None
        return first, second, is_named

    def far_ends(self, part, pair):
        """The pins that lines from another part can lead to. For SPI, only a chip that another one selects has some;
        its pins whose net has the name of the other line are left to spi."""
        if pair is not _SPI:
            return self.ends(part, pair)
        if self.selected(part) != "error":
            return None
        ends = [[p for p in part.pins if p.net and any(n.fullmatch(_first_name(p)) for n in names)]
                for names in ((_FROM_THE_CHIP, _OUT_OF_IT), (_TO_THE_CHIP, _INTO_IT))]
        wrong = [_spi_lines(p.net) for pins in ends for p in pins]
        if [len({p.net for p in pins}) for pins in ends] != [1, 1] or wrong[0] == {"to"} or wrong[-1] == {"from"}:
            return None
        return ends[0], ends[1], True

    def spi(self, part):
        """The two data lines of SPI, which never cross. A pin called SDI is an input: on a chip that somebody else
        selects it belongs on MOSI, on the one that selects the others it belongs on MISO."""
        level = self.selected(part)
        pins = self.swapped_spi(part, level == "error")
        if pins:
            same = lambda pin: lambda name: _spi_lines(name) == _spi_lines(pin.net)
            yield self.swapped(pins, any(self.is_named_for(p, part, same(p), _SPI) for p in pins))
        elif level == "question":
            pins = self.swapped_spi(part, True)
            if pins:
                yield ("question", "swapped-lines", self.pins_on(pins)
                       + ". That is right only for the chip that selects the others. Is it that one?")

    def swapped_spi(self, part, has_inputs):
        """The pins on the wrong data line. With has_inputs, SDI is one from MOSI."""
        into, out = ([p for p in part.pins if _spi_lines(p.net) == {line}
                      and (names.fullmatch(_first_name(p)) or (has_inputs and others.fullmatch(_first_name(p))))]
                     for names, others, line in ((_TO_THE_CHIP, _INTO_IT, "from"), (_FROM_THE_CHIP, _OUT_OF_IT, "to")))
        used = all(any(self.n.others(p.net, part) for p in pins) for pins in (into, out))
        return into + out if used else []

    def selected(self, part):
        """How sure it is that another chip selects this one: error, question or None. A symbol from the web often does
        not say that the pin is an input; then it can also be a bridge from USB, which selects others itself."""
        kinds = {p.kind for p in part.pins
                 if any(map(_CHOSEN.fullmatch, re.split(r"[^A-Z0-9]+", p.name.upper()))) and not _has_a_port(p)}
        if "input" in kinds:
            return "error"
        if all(any(line.fullmatch(_first_name(p)) for p in part.pins) for line in _USB_PINS):
            return None
        return "question" if kinds & {"passive", "unspecified"} else None

    def qwiic(self, part):
        """The order the cables of SparkFun and Adafruit have for I2C and its power. A whole module can have the same
        name, but it stands on a pin header: an error only if the name and the shape fit, a question if one does."""
        place = part.footprint.partition(":")[2]
        text = "%s %s %s" % (part.symbol, part.value, place)
        nets = {p.number: p.net for p in part.pins}
        four = [nets.get(n, "") for n in "1234"]
        is_one = _QWIIC.search(text) is not None and _SMALL_PLUG.search(place) is not None
        may_be_one = (any(map(_ONLY_A_PLUG.fullmatch, (part.value.strip(), place)))
                      or _LIKE_QWIIC.search(text) is not None)
        if not (is_one or may_be_one) or "" in four or len(nets) > 6:
            return
        ground, data, clock = (next((i for i, net in enumerate(four) if says(short_name(net))), None)
                               for says in (is_ground_net, _I2C[0].search, _I2C[1].search))
        if ground is None or (ground == 0 and data in (None, 2) and clock in (None, 3)):
            return
        what = "pins 1 to 4 are on %s" % listed([self.n.called(net) for net in four])
        order = "Qwiic and STEMMA QT cables have GND, 3.3V, SDA and SCL there"
        if is_one:
            yield "error", "plug-order", "%s, but %s" % (what, order)
        elif data is not None and clock is not None:
            yield "question", "plug-order", "%s. %s. Is it for one of them?" % (what, order)

    # ------------------------------------------------------------ parts with a direction
    def polarity(self, part):
        """What is the wrong way round, unless the drawing of the part is it as well."""
        if part.ref in self.turned:
            return
        if len(part.pins) == 2:
            yield from self.diode(part)
            yield from self.electrolytic(part)
        else:
            yield from self.transistor(part)

    def is_cathode(self, part, pin):
        if part.ref in self.cathodes:
            return pin.number == self.cathodes[part.ref]
        return pin.name.upper() in CATHODE

    def is_anode(self, part, pin):
        if part.ref in self.cathodes:
            return self.cathodes[part.ref] not in (None, pin.number)
        return pin.name.upper() in ANODE

    def diode_nets(self, part):
        """The nets of the anode and the cathode; empty where it is not clear which pin it is."""
        return tuple(next((p.net for p in part.pins if is_it(part, p)), "") for is_it in (self.is_anode, self.is_cathode))

    def diode(self, part):
        if not {p.name.upper() for p in part.pins} & (ANODE | CATHODE) and not _DIODE.match(part.ref):
            return
        anode, cathode = self.diode_nets(part)
        if not anode or not cathode:
            return
        name = part.symbol.rpartition(":")[2]
        if _is_led(part):
            yield from self.led(part, anode, cathode)
        elif not _LED.search(part.symbol) and is_supply_net(anode) and not any(map(works_both_ways, (part.value, name))):
            yield from self.shorted(part, anode, cathode)

    def led(self, part, anode, cathode):
        """An LED that nothing can light. A coil at its anode can, with more than the supply; one between the ends of a
        battery shows that somebody put it in the wrong way; two LEDs that go both ways limit a signal."""
        supply = next(filter(is_supply_net, self.leads_to(cathode, part)), None)
        if supply is None:
            return
        where = "the anode leads to ground and the cathode to the supply"
        below = self.leads_to(anode, part)
        givers = {ref for net in below for ref in self.n.others(net, part) if self.gives_power(self.n.parts[ref])}
        nets = {p.net for p in part.pins}
        if any(map(is_ground_net, below)) and self.has_a_light_the_other_way(part, supply):
            yield "question", "reversed-part", where + ". Is it a light for a reversed supply?"
        elif any(map(is_ground_net, below)):
            yield "error", "reversed-part", where + ", so nothing lights up"
        elif any(map(is_supply_net, below)) or any(
                _EXPLAINS_AN_LED.match(g) or (_DIODE.match(g) and {p.net for p in self.n.parts[g].pins} == nets)
                for g in givers):
            return
        elif any(self.switch(net, part, self.is_low) for net in below):
            yield "error", "reversed-part", where + ", so nothing lights up"
        elif givers:
            yield ("question", "reversed-part", "the cathode leads to %s, and the anode only to %s. Is it the wrong way "
                   "round?" % (self.n.called(supply), in_rows(givers)))

    def has_a_light_the_other_way(self, part, supply):
        """Whether another LED between the same rails is the right way round. That one shows a good supply then, and
        this one a supply that somebody has reversed."""
        for other in self.parts:
            if other is not part and len(other.pins) == 2 and _is_led(other):
                anode, cathode = self.diode_nets(other)
                if supply in self.leads_to(anode, other) and self.is_low(cathode, other):
                    return True
        return False

    def gives_power(self, part):
        return not part.is_resistor and not part.is_capacitor and not _TEST_POINT.match(part.ref)

    def leads_to(self, net, part):
        """A net and what its resistors lead to, or only the net if it is a supply or a ground."""
        found = [net]
        if not is_supply_net(net) and not is_ground_net(net):
            for ref in sorted(self.n.others(net, part)):
                other = self.n.parts[ref]
                if other.is_resistor:
                    found += [p.net for p in other.pins if p.net not in ("", net)]
        return found

    def switch(self, net, part, is_low):
        """The transistor that can lead a net to ground, going by the names of its pins."""
        for ref in sorted((self.n.others(net, part) & self.fitted.keys()).difference(self.turned), key=number_order):
            other = self.fitted[ref]
            lower = {p.net for p in other.pins if _LOWER_END.fullmatch(p.name)}
            if (net in {p.net for p in other.pins if _UPPER_END.fullmatch(p.name)} and lower
                    and all(is_low(end, other) for end in lower)):
                return ref
        return None

    def is_low(self, net, part):
        """Whether a net is a ground, or leads to one through a resistor."""
        return any(map(is_ground_net, self.leads_to(net, part)))

    def is_at_ground(self, net, part):
        """The same, if the resistor is only there to measure a current. Others prevent a short."""
        shunts = [p for p in self.resistors_on(net, part)
                  if ohms(p.value) is not None and ohms(p.value) <= _OHMS_OF_A_SHUNT]
        return any(map(is_ground_net, [net, *(pin.net for s in shunts for pin in s.pins)]))

    def shorted(self, part, anode, cathode):
        """A diode from a supply to ground, or to a transistor that switches to ground. One that leads to another supply
        feeds it. A Zener diode can protect the gate of a transistor whose output is the supply, and that is off when
        the other one is on."""
        what = "the anode is on %s and the cathode on " % self.n.called(anode)
        if is_ground_net(cathode):
            if _SURELY_A_SUPPLY.search(short_name(anode)) or not self.has_twin_the_other_way(part, anode, cathode):
                yield "error", "reversed-part", "%s%s, which shorts the supply" % (what, self.n.called(cathode))
        elif not is_supply_net(cathode) and not _ZENER.search("%s %s %s" % (part.symbol, part.value, part.description)):
            ref = self.switch(cathode, part, self.is_at_ground)
            if ref:
                yield "error", "reversed-part", "%s%s, which shorts the supply when it switches on" % (what, ref)

    def has_twin_the_other_way(self, part, anode, cathode):
        """Whether another diode of the same kind goes back. Two like that limit a signal, which can be called +IN or VIN
        like a supply."""
        for ref in self.n.others(anode, part) & self.n.others(cathode, part):
            twin = self.n.parts[ref]
            back = [p.net for p in twin.pins if self.is_anode(twin, p)]
            if twin.value == part.value and len(twin.pins) == 2 and back == [cathode]:
                return True
        return False

    def electrolytic(self, part):
        if not _ELECTROLYTIC.search(part.symbol.partition(":")[2]):
            return
        ends = {p.name if p.name in ("+", "-") else p.number: p.net for p in part.pins}
        plus, minus = ends.get("+") or ends.get("1", ""), ends.get("-") or ends.get("2", "")
        if is_ground_net(plus) and is_supply_net(minus):
            yield "error", "reversed-part", "the plus side is on %s and the minus side on %s" % (
                self.n.called(plus), self.n.called(minus))

    def transistor(self, part):
        """One of the N type whose ends for the load and for ground are exchanged. Something has to pull its other end
        up to a supply: without that it can also be a switch for a signal. If that end is the minus of a battery, it is
        a switch in the way back there."""
        kind = "%s %s %s" % (part.symbol, part.value, part.description)
        upper = [p for p in part.pins if _UPPER_END.fullmatch(p.name)]
        lower = [p for p in part.pins if _LOWER_END.fullmatch(p.name)]
        nets = {p.net for p in lower}
        if not _N_TYPE.search(kind) or _P_TYPE.search(kind) or _JFET.search(kind) or not upper or len(nets) != 1:
            return
        net = nets.pop()
        turned = all(is_ground_net(p.net) for p in upper) and not is_ground_net(net)
        if not turned or _BELOW_GROUND.search(short_name(net)) or not self.is_pulled_up(net, part):
            return
        what = self.pins_on([*upper, *lower])
        if any(p.name.upper().startswith("D") for p in upper):
            yield "error", "reversed-part", what + ", so it always conducts through the diode inside it"
        else:
            yield "question", "reversed-part", what + ". Is it the wrong way round?"

    def is_pulled_up(self, net, part):
        """Whether a resistor or a diode leads from a net to a supply."""
        for ref in self.n.others(net, part) & self.fitted.keys():
            other = self.fitted[ref]
            up = [p for p in other.pins if is_supply_net(p.net)]
            if up and (other.is_resistor or (len(other.pins) == 2 and any(self.is_cathode(other, p) for p in up))):
                return True
        return False

    # ------------------------------------------------------------ processors that never start
    def start_up(self, part):
        yield from self.crystal(part)
        name = "%s %s" % (part.symbol.partition(":")[2], part.value)
        pins = {word: p for p in part.pins for word in re.split(r"[^A-Z0-9_]+", p.name.upper())}
        is_board = _BOARD.search(name) is not None or not _PINS_OF_A_BOARD.isdisjoint(pins)
        module = _ESP32.search(name)
        # nobody misses a pin before somebody has begun to connect the module's supply
        if module and not is_board and any(self.n.others(net, part) and not is_ground_net(net)
                                           for net in _module_supplies(part)):
            number = _LOADS_IF_LOW.get((module[1] or "").upper())
            yield from self.enable(part, pins.get("EN") or pins.get("CHIP_PU"))
            load = pins.get("IO%s" % number) or pins.get("GPIO%s" % number)
            if load is not None and self.is_held(part, load, is_ground_net):
                yield ("error", "start-pin", "%s leads to ground, so the module waits for a new program at each start"
                       % load.name)
        elif _STM32.search(name) and self.is_held(part, pins.get("BOOT0"), is_supply_net):
            yield ("error", "start-pin", "BOOT0 leads to the supply, so the chip never starts the program in its flash")

    def crystal(self, part):
        """A crystal with a capacitor at both of its pins that is a hundred times too large."""
        name = part.symbol.partition(":")[2]
        if not _CRYSTAL.search(name) or _NO_CRYSTAL.search(name):
            return
        signals = [n for n in {p.net for p in part.pins} - {""} if not is_ground_net(n) and not is_supply_net(n)]
        large = [[self.fitted[ref] for ref in self.n.others(net, part) & self.fitted.keys()
                  if self.fitted[ref].is_capacitor and _leads_to_ground(self.fitted[ref])
                  and (farads(self.fitted[ref].value) or 0) >= _FAR_TOO_MUCH] for net in signals]
        if len(signals) == 2 and all(large):
            both = sorted((p for some in large for p in some), key=lambda p: number_order(p.ref))
            yield ("error", "crystal-capacitors", "%s are far too large. A crystal needs some picofarads there, or it "
                   "won't start" % listed(["%s (%s)" % (p.ref, p.value.strip()) for p in both]))

    def enable(self, part, pin):
        """The pin that switches the module on. Espressif says that it must not be left open."""
        if pin is None or pin.net in _module_supplies(part) or not self.leads_only_to(part, pin, is_ground_net):
            return
        if not self.is_held(part, pin, is_ground_net):
            yield ("error", "start-pin", "nothing pulls %s up, so it's left to chance whether the module starts. It needs "
                   "about 10k to 3.3V" % pin.name)
        elif not self.is_pressed_up(part, pin):
            yield "error", "start-pin", "%s leads to ground, so the module stays off" % pin.name

    def is_pressed_up(self, part, pin):
        """Whether a button leads a pin to a supply, so that a module runs while it is pressed."""
        near = () if is_ground_net(pin.net) else self.n.others(pin.net, part)
        return any(is_supply_net(end.net) for ref in near if _is_button(self.n.parts[ref])
                   for end in self.n.parts[ref].pins)

    def is_held(self, part, pin, is_there):
        """Whether a wire or a resistor keeps a pin at one level, and nothing can change that."""
        if pin is None or not pin.net or not self.leads_only_to(part, pin, is_there):
            return False
        return is_there(pin.net) or any(
            is_there(end.net) for ref in self.n.others(pin.net, part) & self.fitted.keys()
            if self.fitted[ref].is_resistor for end in self.fitted[ref].pins)

    def leads_only_to(self, part, pin, is_there):
        """Whether nothing at a pin leads anywhere else at the start. A capacitor does not hold a level, and nobody
        presses a button then."""
        if is_there(pin.net):
            return True
        if is_supply_net(pin.net) or is_ground_net(pin.net) or "%s.%s" % (part.ref, pin.number) in self.n.lost:
            return False
        for ref in self.n.others(pin.net, part) if pin.net else ():
            other = self.n.parts[ref]
            if other.is_capacitor or _TEST_POINT.match(ref) or _is_button(other) or not other.fitted:
                continue
            if _PLUG.match(ref) or other.symbol.startswith("Connector"):
                return False
            if not all(end.net in ("", pin.net) or is_there(end.net) for end in other.pins):
                return False
        return True


def check(nets, cathodes={}, turned=(), stand_ins=(), functions={}):
    """What is wrong with the connections, see Wiring."""
    return Wiring(nets, cathodes, turned, stand_ins, functions).check()
