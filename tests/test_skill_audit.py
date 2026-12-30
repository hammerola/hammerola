"""`skills/hammerola-kicad/scripts/audit.py`: the check of parts and wiring, ported from kicad-terrarium.

Pinned here, each rule on its mistake and on the exception that keeps it silent:

  * wiring, on inline kicadxml netlists: supply and ground mixed up, one voltage on two nets, capacitors without a
    ground, a pin number on two nets, a bridged part, USB-C resistors, swapped I2C, USB, SWD, CAN and SPI lines, the order
    of a Qwiic plug, diodes, LEDs, electrolytics and transistors the wrong way round, a crystal's capacitors, the start
    pins of an ESP32 and an STM32;
  * parts, on a small project beside small KiCad libraries of its own: the symbol against KiCad's own symbol of the same
    part (by order number, through `extends`), a pin without a pad and a pad without a pin, pads numbered clockwise, the
    legs of transistors and crystals, a diode's anode on the cathode's pad, datasheet notes;
  * what gets onto the board: a part or a whole sheet that is not fitted is left out, the units of one part are one part,
    and a reference several parts have is told, because their connections are not checked;
  * parts whose pins could be compared with nothing are listed;
  * pads come from the board beside the root, before there is one from the project's fp-lib-table and KiCad's libraries;
  * the run prints errors, warnings, questions and the counts, and only an error makes it exit 1.

kicad-cli is never run: the netlist of a project is written into sch.py's cache.
"""

import importlib.util
import json
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "hammerola-kicad" / "scripts"
_SPEC = importlib.util.spec_from_file_location("skill_audit", SCRIPTS / "audit.py")
audit = importlib.util.module_from_spec(_SPEC)
# no skills/*/scripts/__pycache__: the hub packs every file under skills/ into the archive. audit.py imports its
# neighbours by their bare names; path and names are taken back, so a later test in this process finds neither.
_bytecode, _path, _had = sys.dont_write_bytecode, list(sys.path), set(sys.modules)
sys.dont_write_bytecode = True
sys.path.insert(0, str(SCRIPTS))
_SPEC.loader.exec_module(audit)
sys.dont_write_bytecode, sys.path[:] = _bytecode, _path
for _m in {"sch", "audit_names", "audit_nets", "audit_pads", "audit_symbols"} - _had:
    sys.modules.pop(_m, None)


# ---------------------------------------------------------------- circuits
def part(ref, *pins, value="", symbol="Lib:Part", footprint=""):
    """A part whose pins are written "NUMBER NAME NET [TYPE]"; the net is - for an open pin, x for one marked so. It can
    also have dnp=True and units={pin number: unit}, for the pins that are not in the first one."""
    return dict(ref=ref, pins=[(*p.split(" "), "passive")[:4] for p in pins], value=value, symbol=symbol,
                footprint=footprint)


def resistor(ref, one, other, value="10k"):
    return part(ref, "1 ~ " + one, "2 ~ " + other, value=value, symbol="Device:R")


def capacitor(ref, one, other, value="100n"):
    return part(ref, "1 ~ " + one, "2 ~ " + other, value=value, symbol="Device:C")


def netlist(parts):
    """The kicadxml netlist KiCad would export for these parts."""
    root, nets = ET.Element("export"), {}
    comps = ET.SubElement(root, "components")
    for p in parts:
        comp = ET.SubElement(comps, "comp", ref=p["ref"])
        ET.SubElement(comp, "value").text, ET.SubElement(comp, "footprint").text = p["value"], p["footprint"]
        library, _, name = p["symbol"].partition(":")
        ET.SubElement(comp, "libsource", lib=library, part=name)
        if p.get("dnp"):
            ET.SubElement(comp, "property", name="dnp")
        for number, name, net, kind in p["pins"]:
            net = "unconnected-(%s-Pad%s)" % (p["ref"], number) if net in "-x" else net
            nets.setdefault(net, []).append(dict(ref=p["ref"], pin=number, pinfunction=name, pintype=kind))
    for code, (name, nodes) in enumerate(nets.items(), 1):
        net = ET.SubElement(ET.SubElement(root, "nets"), "net", code=str(code), name=name)
        for node in nodes:
            ET.SubElement(net, "node", node)
    return root


def problems(*parts, **known):
    """[(level, code, message, references)] of the wiring rules."""
    return [*audit.audit_nets.check(audit.audit_nets.read(netlist(parts)), **known)]


def wiring(*parts, **known):
    return ["%s %s" % f[:2] for f in problems(*parts, **known)]


def test_a_supply_on_a_ground_pin_and_the_other_way_round():
    wrong = part("U1", "1 VCC GND", "2 GND +3V3", "3 OUT X")
    assert wiring(wrong) == ["error supply-mixed-up"]
    assert wiring(part("U1", "1 VCC +3V3", "2 GND GND", "3 OUT X")) == []
    # VSS is a supply on a chip that has a GND as well
    assert wiring(part("U1", "1 VDD +3V3", "2 GND GND", "3 VSS +5V")) == []
    # a module on a pin header can have its pins in another order than the symbol
    assert wiring(wrong, stand_ins={"U1"}) == ["question supply-mixed-up"]
    # a charge pump turned round takes the supply at its ground pin
    assert wiring(part("U1", "1 GND +5V", "2 CAP+ A", "3 CAP- B", "4 OUT GND")) == []


def test_three_kinds_of_parts_with_their_ground_on_a_supply_are_one_mistake():
    parts = [part("U%d" % i, "1 GND +3V3", "2 IN A", "3 OUT B", symbol="Lib:P%d" % i) for i in (1, 2, 3)]
    assert [(f[1], "so ground and this supply are one net" in f[2]) for f in problems(*parts)] == [("supply-mixed-up", True)]
    # a fourth part with a real ground: there are two nets, and each of the three is wrong for itself
    [(_, code, message, refs)] = problems(*parts, part("U4", "1 GND GND", "2 IN A", "3 OUT B"))
    assert (code, refs, "one net" in message) == ("supply-mixed-up", ["U1", "U2", "U3"], False)


def test_one_voltage_on_two_nets_of_which_nothing_feeds_one():
    source = part("U1", "1 VIN +12V", "2 GND GND", "3 VOUT +3V3 power_out")
    user = part("U2", "1 VDD +3.3V", "2 GND GND", "3 A X")
    assert wiring(source, user) == ["error split-supply"]
    assert wiring(source, user, part("L1", "1 ~ +3V3", "2 ~ +3.3V", symbol="Device:L")) == []


def test_capacitors_that_meet_where_nothing_else_is():
    lost = [capacitor("C%d" % i, "S%d" % i, "MEET") for i in (1, 2, 3)]
    assert wiring(*lost) == ["warning lost-ground"]
    assert wiring(*lost[:2], capacitor("C3", "GND", "MEET")) == []


def test_a_pin_number_on_two_nets():
    load = part("U2", "1 A X", "2 B Y", "3 C Z")
    twice = part("J1", "1 A X", "1 B Y", "3 C -", footprint="Lib:Plug")
    assert wiring(twice, load) == ["error doubled-pin"]
    assert wiring(part("J1", "1 A X", "1 B ALONE", "3 C -", footprint="Lib:Plug"), load) == ["question doubled-pin"]
    assert wiring(part("J1", "1 A X", "1 B X", "3 C -", footprint="Lib:Plug"), load) == []


def test_a_part_with_both_ends_on_one_net():
    assert wiring(resistor("R1", "X", "X")) == ["warning bridged-part"]
    assert wiring(resistor("R1", "X", "X", value="0R")) == []
    # a net KiCad named after a pin, whose name has a slash
    [(_, _, message, _)] = problems(resistor("R1", "Net-(U1-PS/SYNC)", "Net-(U1-PS/SYNC)"))
    assert "Net-(U1-PS/SYNC)" in message


@pytest.mark.parametrize("cc1, cc2, wrong", [("5.1k", "5.1k", False), ("56k", "56k", True), ("5.1k", None, True)])
def test_a_usb_c_socket_needs_two_resistors_of_its_own(cc1, cc2, wrong):
    socket = part("J1", "A4 VBUS VBUS", "A1 GND GND", "A5 CC1 CC1", "B5 CC2 " + ("CC2" if cc2 else "-"))
    pulls = [resistor("R%d" % i, "CC%d" % i, "GND", v) for i, v in ((1, cc1), (2, cc2)) if v]
    load = part("U1", "1 VBUS VBUS", "2 GND GND", "3 A X")
    assert wiring(socket, load, *pulls) == ["warning usb-c-resistors"] * wrong


SENSOR = part("U2", "1 SDA SDA", "2 SCL SCL", "3 GND GND")


@pytest.mark.parametrize("one, other, nets", [("SWDIO", "SWCLK", ("SWDIO", "SWCLK")), ("CANH", "CANL", ("CAN_H", "CAN_L")),
                                              ("CANH", "CANL", ("CANH", "CANL"))])
def test_the_pins_of_a_debugger_and_of_a_bus(one, other, nets):
    chip = lambda ref, first, second: part(ref, "1 %s %s" % (one, first), "2 %s %s" % (other, second), "3 GND GND")
    right = chip("U2", *nets)
    assert wiring(chip("U1", *nets[::-1]), right) == ["error swapped-lines"]
    assert wiring(chip("U1", *nets), right) == []
    # at the other end is a plug, whose pins say nothing: only the names of the nets tell
    plug = part("J1", "1 Pin_1 " + nets[0], "2 Pin_2 " + nets[1], "3 Pin_3 GND")
    assert wiring(chip("U1", *nets[::-1]), plug) == ["question swapped-lines"]
    assert wiring(chip("U1", *nets), plug) == []


def test_data_lines_that_have_each_others_names():
    turned = part("U1", "1 SDA SCL", "2 SCL SDA", "3 GND GND")
    assert wiring(turned, SENSOR) == ["error swapped-lines"]
    assert wiring(part("U1", "1 SDA SDA", "2 SCL SCL", "3 GND GND"), SENSOR) == []
    # both ends agree, so only the labels are odd
    other_end = part("U2", "1 SDA SCL", "2 SCL SDA", "3 GND GND")
    assert wiring(turned, other_end) == []


def test_data_lines_that_lead_to_each_others_pins():
    """Through resistors, on nets whose names say nothing."""
    chip = part("U1", "1 D+ A", "2 D- B", "3 GND GND")
    way = [resistor("R1", "A", "C", "22R"), resistor("R2", "B", "D", "22R")]
    assert wiring(chip, *way, part("U2", "1 D+ D", "2 D- C", "3 GND GND")) == ["error swapped-lines"]
    assert wiring(chip, *way, part("U2", "1 D+ C", "2 D- D", "3 GND GND")) == []
    # a chip that protects the lines may have them in any order, whichever of the two is looked at first
    for ref in ("U2", "U0"):
        guard = part(ref, "1 D+ D", "2 D- C", "3 GND GND", symbol="Power_Protection:USBLC6-2SC6")
        assert wiring(chip, *way, guard) == []


def test_the_data_input_of_a_selected_chip_belongs_on_mosi():
    pins = ["3 SDO MOSI", "4 SDI MISO", "5 SCK CLK", "6 GND GND"]
    master = part("U2", "1 MOSI MOSI", "2 MISO MISO", "3 GND GND")
    assert wiring(part("U1", "1 CS SEL input", *pins), master) == ["error swapped-lines"]
    # without a pin that selects it, it can be the one that selects the others
    assert wiring(part("U1", *pins), master) == []


def test_the_order_of_a_qwiic_plug():
    plug = lambda *nets: part("J1", *("%d Pin_%d %s" % (i, i, n) for i, n in enumerate(nets, 1)), value="Qwiic",
                              footprint="Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal")
    assert wiring(plug("+3V3", "GND", "SDA", "SCL")) == ["error plug-order"]
    assert wiring(plug("GND", "+3V3", "SDA", "SCL")) == []


def diode(anode, cathode, value="", symbol="Device:D"):
    return part("D1", "1 K " + cathode, "2 A " + anode, value=value, symbol=symbol)


def test_a_diode_that_shorts_the_supply():
    assert wiring(diode("+5V", "GND")) == ["error reversed-part"]
    assert wiring(diode("GND", "+5V")) == wiring(diode("+5V", "GND", "SMBJ5.0CA")) == []
    # the drawing counts more than the names of the pins
    assert wiring(diode("+5V", "GND"), cathodes={"D1": "2"}) == []
    # a diode fitted the other way round than its symbol has it
    assert wiring(diode("+5V", "GND"), turned={"D1"}) == []


def test_an_led_that_nothing_lights():
    led = diode("X", "+5V", "RED", "Device:LED")
    chip = part("U1", "1 PA0 X", "2 VDD +5V", "3 GND GND")
    assert wiring(led, chip) == ["question reversed-part"]
    assert wiring(led, resistor("R1", "X", "GND", "1k")) == ["error reversed-part"]
    # a coil at the anode gives more than the supply
    assert wiring(led, chip, part("L1", "1 ~ X", "2 ~ +5V", symbol="Device:L")) == []


def test_an_electrolytic_the_wrong_way_round():
    can = lambda plus, minus: part("C1", "1 ~ " + plus, "2 ~ " + minus, symbol="Device:C_Polarized")
    assert (wiring(can("GND", "+5V")), wiring(can("+5V", "GND"))) == (["error reversed-part"], [])


def test_a_transistor_with_drain_and_source_exchanged():
    mos = lambda symbol: part("Q1", "1 G GATE", "2 S OUT", "3 D GND", symbol=symbol)
    load = resistor("R1", "OUT", "+5V")
    assert wiring(mos("Device:Q_NMOS_GSD"), load) == ["error reversed-part"]
    assert wiring(mos("Device:Q_PMOS_GSD"), load) == []


@pytest.mark.parametrize("value, wrong", [("22u", True), ("22p", False)])
def test_the_capacitors_of_a_crystal(value, wrong):
    crystal = part("Y1", "1 1 XIN", "2 2 XOUT", symbol="Device:Crystal")
    caps = [capacitor("C1", "XIN", "GND", value), capacitor("C2", "XOUT", "GND", value)]
    assert wiring(crystal, *caps) == ["error crystal-capacitors"] * wrong


def test_the_start_pins_of_an_esp32():
    module = lambda en, io0: part("U1", "1 GND GND", "2 3V3 +3V3", "3 EN " + en, "27 IO0 " + io0,
                                  symbol="RF_Module:ESP32-WROOM-32E")
    supply, pull_up = part("J1", "1 A +3V3", "2 B GND", "3 C -"), resistor("R1", "EN", "+3V3")
    assert wiring(module("-", "-"), supply) == ["error start-pin"]
    assert wiring(module("EN", "-"), supply, pull_up) == []
    assert wiring(module("EN", "GND"), supply, pull_up) == ["error start-pin"]
    # nobody presses a button at the start: one to ground does not hold a pin, and one alone does not drive it
    button = lambda net, other: part("SW1", "1 1 " + net, "2 2 " + other, symbol="Switch:SW_Push")
    assert wiring(module("EN", "IO0"), supply, pull_up, button("IO0", "GND")) == []
    assert wiring(module("EN", "-"), supply, button("EN", "RST")) == ["error start-pin"]


def test_the_boot_pin_of_an_stm32():
    chip = lambda boot: part("U1", "1 VDD +3V3", "2 VSS GND", "3 BOOT0 " + boot, symbol="MCU_ST_STM32F1:STM32F103C8Tx")
    assert (wiring(chip("+3V3")), wiring(chip("GND"))) == (["error start-pin"], [])


# ---------------------------------------------------------------- a project beside KiCad libraries of its own
def pads(*names, at=None, extra=""):
    """The body of a footprint: SMD pads in one row, or at the places given."""
    places = at or [(2.0 * i, 0.0) for i in range(len(names))]
    return extra + "".join('(pad "%s" smd rect (at %s %s) (size 0.6 0.6) (layers "F.Cu" "F.Mask"))' % (n, x, y)
                           for n, (x, y) in zip(names, places))


COUNTED = [(-2, -1), (-2, 0), (-2, 1), (2, 1), (2, 0), (2, -1)]  # six leads, counter-clockwise from above
CLOCKWISE = [(-x, y) for x, y in COUNTED]


class Project:
    """A project with one sheet. Each part's symbol is cached on the sheet with the part's own pins; stock_symbol and
    footprint add what the installed KiCad, the project's library and the board have."""

    def __init__(self, base):
        self.share, self.folder = base / "share", base / "board"
        for d in (self.share / "symbols", self.share / "footprints", self.folder / "datasheets"):
            d.mkdir(parents=True)
        (self.folder / "fp-lib-table").write_text('(fp_lib_table (lib (name "Own") (type "KiCad") '
                                                  '(uri "${KIPRJMOD}/Own.pretty") (options "") (descr "")))')
        self.root, self.symbols, self.fields = self.folder / "board.kicad_sch", {}, {}

    def stock_symbol(self, library, name, pins=(), extends="", filters=""):
        of = '\n\t\t(extends "%s")' % extends if extends else ""
        said = '\n\t\t(property "ki_fp_filters" "%s")' % filters if filters else ""
        body = "".join('(pin passive line (at 0 0 0) (name "%s") (number "%s"))' % (n, i) for i, n in enumerate(pins, 1))
        text = '\n\t(symbol "%s"%s%s\n\t\t(symbol "%s_1_1" %s)\n\t)' % (name, of, said, name, body)
        self.symbols[library] = self.symbols.get(library, "") + text
        (self.share / "symbols" / (library + ".kicad_sym")).write_text("(kicad_symbol_lib%s\n)\n" % self.symbols[library])

    def footprint(self, name, body):
        library, _, name = name.partition(":")
        folder = (self.folder if library == "Own" else self.share / "footprints") / (library + ".pretty")
        folder.mkdir(exist_ok=True)
        (folder / (name + ".kicad_mod")).write_text('(footprint "%s" %s)' % (name, body))

    def board(self, **bodies):
        """The board's own copies, {reference: (footprint, body)}."""
        self.folder.joinpath("board.kicad_pcb").write_text("(kicad_pcb %s)" % "".join(
            '(footprint "%s" (property "Reference" "%s") (path "/%s") %s)' % (name, ref, ref, body)
            for ref, (name, body) in bodies.items()))

    def note(self, name, pins, source="datasheet, p. 3"):
        (self.folder / "datasheets" / (name + ".json")).write_text(json.dumps(dict(source=source, pins=pins)))

    def write(self, *parts):
        """The sheet, a label at every pin that has a net and a cross at every one marked open, and its netlist."""
        cached, placed, x = {}, [], 0
        for p in parts:
            units = {}
            for pin in p["pins"]:
                units.setdefault(p.get("units", {}).get(pin[0], 1), []).append(pin)
            cached[p["symbol"]] = '(symbol "%s" %s)' % (p["symbol"], "".join(
                '(symbol "%s_%d_1" %s)' % (p["symbol"].partition(":")[2], unit, "".join(
                    '(pin %s line (at 0 %d 0) (name "%s") (number "%s"))' % (kind, -k, name, number)
                    for k, (number, name, _, kind) in enumerate(pins))) for unit, pins in units.items()))
            fields = {"Reference": p["ref"], "Value": p["value"], "Footprint": p["footprint"], **self.fields.get(p["ref"], {})}
            for unit, pins in units.items():
                x += 50
                placed.append('(symbol (lib_id "%s") (at %d 0 0) (unit %d) (dnp %s) %s)' % (
                    p["symbol"], x, unit, "yes" if p.get("dnp") else "no",
                    "".join('(property "%s" "%s")' % field for field in fields.items())))
                placed += ['(no_connect (at %d %d))' % (x, k) if net == "x" else '(label "%s" (at %d %d 0))' % (net, x, k)
                           for k, (_, _, net, _) in enumerate(pins) if net != "-"]
        self.root.write_text('(kicad_sch (uuid "0a") (lib_symbols %s) %s)' % ("".join(cached.values()), "".join(placed)))
        cache = Path(audit.sch.cache_file(str(self.root)))
        cache.parent.mkdir(exist_ok=True)
        ET.ElementTree(netlist(parts)).write(cache)
        os.utime(cache, (2e9, 2e9))  # newer than the sheet

    def move_to_a_child_sheet(self, mark):
        """Everything written so far goes from the root to a sheet that the root places with this mark."""
        self.root.rename(self.folder / "child.kicad_sch")
        self.root.write_text('(kicad_sch (uuid "0a") (sheet (uuid "0b") %s (property "Sheetname" "child") '
                             '(property "Sheetfile" "child.kicad_sch")))' % mark)

    def run(self):
        return audit.Audit(str(self.root)).run()

    def findings(self, *parts):
        self.write(*parts)
        return ["%s %s" % (f["level"], f["code"]) for f in self.run().findings]


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(audit.sch.subprocess, "run", lambda *a, **k: pytest.fail("kicad-cli called: %s" % (a,)))
    made = Project(tmp_path)
    monkeypatch.setattr(audit, "KICAD_SHARE", str(made.share))
    return made


OPAMP = ("OUT", "V-", "+IN", "-IN", "V+")
SOT5 = "Package_TO_SOT_SMD:SOT-23-5"


def chip(*pins, value="OPA320", symbol="Own:OPA320", footprint="Own:SOT"):
    """A chip with these pins in order; a name can bring its net, as in "NC=x"."""
    named = [p.partition("=")[::2] for p in pins]
    return part("U1", *("%d %s %s" % (i, n, net or "N%d" % i) for i, (n, net) in enumerate(named, 1)), value=value,
                symbol=symbol, footprint=footprint)


# ---------------------------------------------------------------- what gets onto the board
def test_a_part_that_is_not_fitted_is_left_out(project):
    project.footprint("Own:SOT", pads(*"1234"))
    wrong = chip("VCC=GND", "GND=+3V3", "IN", "FB", "OUT")
    parts = resistor("R1", "N5", "Z"), resistor("R2", "Z", "N3")
    assert sorted(project.findings(wrong, *parts)) == ["error pin-pad-mismatch", "error supply-mixed-up"]
    assert project.findings({**wrong, "dnp": True}, *parts) == []


def test_a_sheet_that_is_not_fitted_is_left_out(project):
    project.footprint("Own:SOT", pads(*"1234"))
    for mark, codes in (("(dnp no)", ["pin-pad-mismatch"]), ("(dnp yes)", []), ("(on_board no)", [])):
        project.write(chip("IN", "GND", "EN", "FB", "OUT"), resistor("R1", "N5", "Z"))
        project.move_to_a_child_sheet(mark)
        assert [f["code"] for f in project.run().findings] == codes


def test_the_units_of_a_part_are_one_part(project):
    amps = {**chip("OUT1", "IN1", "V-=GND", "IN2", "OUT2", "V+=+5V"), "units": {"4": 2, "5": 2, "3": 3, "6": 3}}
    load = resistor("R1", "N5", "Z")
    project.footprint("Own:SOT", pads(*"123456"))
    assert project.findings(amps, load) == []
    # pin 5 is of the second unit
    project.footprint("Own:SOT", pads(*"12346"))
    assert project.findings(amps, load) == ["error pin-pad-mismatch"]


def test_a_reference_that_several_parts_have_is_told(project):
    project.footprint("Own:SOT", pads(*"123"))
    wrong = chip("VCC=GND", "GND=+3V3", "OUT")
    assert project.findings(wrong, {**wrong, "ref": "U2"}) == ["error supply-mixed-up"]
    assert project.findings(wrong, dict(wrong)) == ["warning doubled-reference"]


# ---------------------------------------------------------------- against KiCad's own symbol of the same part
def test_parts_that_nothing_was_compared_with_are_listed(project):
    project.footprint(SOT5, pads(*"12345"))
    def uncompared(**of):
        project.write(chip(*OPAMP, footprint=SOT5, **of), resistor("R1", "N1", "Z"), diode("X", "Y"))
        return project.run().uncompared
    assert uncompared() == {"U1"}
    project.stock_symbol("Amplifier", "OPA320", OPAMP, filters="SOT*")
    assert uncompared() == set()
    assert uncompared(value="TLV9001", symbol="Own:Amp") == {"U1"}
    project.note("TLV9001", noted(*OPAMP))
    assert uncompared(value="TLV9001", symbol="Own:Amp") == set()
    # under another reference only a symbol of the project's own counts, and a test point has nothing to compare
    project.stock_symbol("Relay", "RELAY", "ABC")
    three = [part(ref, "1 A X", "2 B Y", "3 C Z", symbol=symbol) for ref, symbol in (
        ("MU1", "Own:ADC"), ("K1", "Relay:RELAY"), ("TP1", "Own:Probe"))]
    project.write(*three)
    assert project.run().uncompared == {"MU1"}


def test_pins_that_kicads_own_symbol_has_elsewhere(project):
    project.stock_symbol("Amplifier", "OPA320", OPAMP, filters="SOT*")
    project.footprint(SOT5, pads(*"12345"))
    project.footprint("Own:SOT", pads(*"12345"))
    assert project.findings(chip(*OPAMP, footprint=SOT5)) == []
    swapped = "OUT", "V-", "-IN", "+IN", "V+"
    assert project.findings(chip(*swapped, footprint=SOT5)) == ["error pins-elsewhere"]
    # the value says another part than the symbol the pins come from
    assert project.findings(chip(*swapped, value="buffer", footprint=SOT5)) == ["question pins-elsewhere"]
    # a part this small can have other pins in a package of its own
    assert project.findings(chip(*swapped)) == []


def test_a_part_is_found_by_its_order_number_and_through_extends(project):
    project.stock_symbol("Amplifier", "OPA320", OPAMP, filters="SOT*")
    project.stock_symbol("Amplifier", "TLV9001", extends="OPA320")
    project.footprint(SOT5, pads(*"12345"))
    wrong = chip("V+", "V-", "+IN", "-IN", "OUT", value="TLV9001IDBVR", symbol="Own:Amp", footprint=SOT5)
    assert project.findings(wrong) == ["error pins-elsewhere"]


def test_kicads_own_mistakes_do_not_count(project):
    """KiCad's symbol of the BAV99 has its pins elsewhere than the part does."""
    for name in ("BAV99", "BAV98"):
        project.stock_symbol("Diode", name, ("K", "A", "COM"), filters="SOT*")
    project.footprint("Package_TO_SOT_SMD:SOT-23", pads(*"123"))
    of = lambda name: part("D1", "1 A X", "2 K Y", "3 COM Z", value=name, symbol="Own:" + name,
                           footprint="Package_TO_SOT_SMD:SOT-23")
    # makers order three legs in their own ways, so the other one is a question
    assert (project.findings(of("BAV99")), project.findings(of("BAV98"))) == ([], ["question pins-elsewhere"])


# ---------------------------------------------------------------- pins and pads
def test_a_pin_without_a_pad(project):
    project.footprint("Own:SOT", pads(*"1234"))
    pins = "IN", "GND", "EN", "FB"
    assert project.findings(chip(*pins, "OUT"), resistor("R1", "N5", "Z")) == ["error pin-pad-mismatch"]
    assert project.findings(chip(*pins, "NC=x")) == []
    # nothing waits for that pin
    assert project.findings(chip(*pins, "OUT")) == ["question pin-pad-mismatch"]
    # another pin of the same name has a pad
    assert project.findings(chip(*pins, "GND")) == ["question pin-pad-mismatch"]


def test_a_pad_without_a_pin(project):
    pins = "IN", "GND", "EN", "FB", "OUT"
    project.footprint("Package:SOT-23-6", pads(*"123456", at=COUNTED))
    regulator = chip(*pins, value="REG1234", symbol="Own:REG1234", footprint="Package:SOT-23-6")
    assert project.findings(regulator) == ["question pad-without-pin"]
    # KiCad's symbol of the part has no pin there either
    project.stock_symbol("Regulator", "REG1234", (*pins, "NC"), filters="SOT*")
    assert project.findings(regulator) == []


def test_the_boards_copy_of_a_footprint_counts_before_the_library(project):
    parts, load = [chip("IN", "GND", "EN", "FB", "OUT"), resistor("R1", "N5", "Z")], ("Own:R", pads("1", "2"))
    project.footprint("Own:SOT", pads(*"1234"))
    project.board(U1=("Own:SOT", pads(*"12345")), R1=load)
    assert project.findings(*parts) == []
    project.footprint("Own:SOT", pads(*"12345"))
    project.board(U1=("Own:SOT", pads(*"1234")), R1=load)
    assert project.findings(*parts) == ["error pin-pad-mismatch"]


def test_a_footprint_that_is_nowhere_is_told(project):
    assert project.findings(chip(*OPAMP, footprint="Gone:SOT")) == ["warning unchecked-footprints"]


def test_pads_numbered_clockwise(project):
    six = chip("A", "B", "C", "D", "E", "F")
    project.footprint("Own:SOT", pads(*"123456", at=CLOCKWISE))
    assert project.findings(six) == ["question mirrored-footprint"]
    # KiCad's own footprint of this name counts that way as well
    project.footprint("Package:SOT", pads(*"123456", at=CLOCKWISE))
    assert project.findings(six) == []
    project.footprint("Package:SOT", pads(*"123456", at=COUNTED))
    project.footprint("Own:SOT", pads(*"123456", at=CLOCKWISE, extra='(descr "pins count clockwise")'))
    assert project.findings(six) == []
    project.footprint("Own:SOT", pads(*"123456", at=COUNTED))
    assert project.findings(six) == []


def test_a_transistor_with_the_legs_of_another_package(project):
    project.footprint("Package_TO_SOT_SMD:SOT-23", pads(*"123"))
    npn = lambda order, nets: part("Q1", *("%d %s %s" % (i, leg, net) for i, (leg, net) in enumerate(zip(order, nets), 1)),
                                   value="S8050", symbol="Device:Q_NPN_" + order, footprint="Package_TO_SOT_SMD:SOT-23")
    assert project.findings(npn("EBC", ("OUT", "IN", "X"))) == ["error wrong-pin-order"]
    assert project.findings(npn("BEC", ("IN", "OUT", "X"))) == []
    # ground is on the pad where SOT-23 has its emitter
    assert project.findings(npn("EBC", ("IN", "GND", "X"))) == ["question wrong-pin-order"]


def test_a_crystal_with_two_pins_on_four_pads(project):
    name = "Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm"
    project.footprint(name, pads(*"1234", at=COUNTED[:4]))
    crystal = lambda other: part("Y1", "1 1 XIN", other + " 2 XOUT", symbol="Device:Crystal", footprint=name)
    assert project.findings(crystal("2")) == ["error wrong-pin-order"]
    assert "error wrong-pin-order" not in project.findings(crystal("3"))


def test_a_diode_whose_anode_is_on_the_cathodes_pad(project):
    project.footprint("Diode_SMD:D_SMA", pads("1", "2"))
    of = lambda first, second, one="X", two="Y", value="SS34": part(
        "D1", "1 %s %s" % (first, one), "2 %s %s" % (second, two), value=value, symbol="Own:D",
        footprint="Diode_SMD:D_SMA")
    assert project.findings(of("A", "K")) == ["error reversed-diode"]
    assert project.findings(of("K", "A")) == project.findings(of("A", "K", value="SMBJ5.0CA")) == []
    # the connections suit the footprint
    assert project.findings(of("A", "K", "+5V", "GND")) == ["question reversed-diode"]


# ---------------------------------------------------------------- datasheet notes
def noted(*names):
    return {str(i): name for i, name in enumerate(names, 1)}


def test_a_symbol_against_its_datasheet_note(project):
    project.footprint("Own:SOT", pads(*"12345"))
    project.note("OPA320", noted("VOUT", "VEE", "IN+", "IN-", "VCC"))  # other spellings of the same pins
    assert project.findings(chip(*OPAMP)) == []
    project.note("OPA320", noted("OUT", "V-", "-IN", "+IN", "V+"))
    assert project.findings(chip(*OPAMP)) == ["error swapped-pins"]
    project.note("OPA320", noted(*OPAMP, "SHDN"))
    assert project.findings(chip(*OPAMP)) == ["error datasheet-pin-mismatch"]
    project.note("OPA320", noted(*OPAMP, "NC"))
    assert project.findings(chip(*OPAMP)) == []
    project.note("OPA320", noted("OUT", "V-", "+IN", "-IN", "STROBE"))
    assert project.findings(chip(*OPAMP)) == ["warning pin-name-differs"]


def test_a_note_takes_the_place_of_kicads_symbol(project):
    project.footprint(SOT5, pads(*"12345"))
    project.stock_symbol("Amplifier", "OPA320", ("OUT", "V-", "-IN", "+IN", "V+"), filters="SOT*")
    assert project.findings(chip(*OPAMP, footprint=SOT5)) == ["error pins-elsewhere"]
    project.note("OPA320", noted(*OPAMP))
    assert project.findings(chip(*OPAMP, footprint=SOT5)) == []


def test_a_note_is_found_by_order_number_first_and_by_no_name_two_parts_share(project):
    project.footprint("Own:SOT", pads(*"12345"))
    project.fields["U1"] = {"MPN": "OPA320AIDBVR"}
    project.note("OPA320", noted("OUT", "V-", "-IN", "+IN", "V+"))
    project.note("opa320aidbvr", noted(*OPAMP))
    assert project.findings(chip(*OPAMP)) == []
    (project.folder / "datasheets" / "opa320aidbvr.json").unlink()
    other = {**chip(*OPAMP), "ref": "U2"}
    project.fields["U2"] = {"MPN": "OPA320SAIDBVR"}
    assert project.findings(chip(*OPAMP), other) == ["warning unused-datasheet-file"]
    # the value of one part is only the symbol's name of the other, which has pins of its own
    project.fields.clear()
    borrowed = {**chip("V+", "V-", "+IN", "-IN", "OUT", value="LM321"), "ref": "U2"}
    project.note("OPA320", noted(*OPAMP))
    borrowed["symbol"] = "Else:OPA320"
    assert project.findings(chip(*OPAMP), borrowed) == []


@pytest.mark.parametrize("text", ['{"pins": {"1": "OUT"}}', '{"source": "p. 3", "pins": {}}', '{"source": "p. 3", "pins": ',
                                  '{"source": "p. 3", "pins": {"1": "~"}}', '{"source": "p. 3", "pins": {"1": "A", "1": "B"}}',
                                  '{"source": "p. 3", "pads": 5, "pins": {"1": "OUT"}}'])
def test_a_note_that_cannot_be_used(project, text):
    project.footprint("Own:SOT", pads(*"12345"))
    (project.folder / "datasheets" / "OPA320.json").write_text(text)
    assert project.findings(chip(*OPAMP)) == ["error invalid-datasheet-file"]


def test_a_note_may_name_its_package(project):
    project.footprint("Own:SOT", pads(*"12345"))
    (project.folder / "datasheets" / "OPA320.json").write_text(
        json.dumps(dict(source="p. 3", package="SOT-23-5", pins=noted(*OPAMP))))
    assert project.findings(chip(*OPAMP)) == []


# ---------------------------------------------------------------- the run
def test_the_run_prints_by_level_then_the_counts_and_fails_on_an_error_only(project, monkeypatch, capsys):
    def run(*args):
        monkeypatch.setattr(sys, "argv", ["audit.py", str(project.root), *args])
        with pytest.raises(SystemExit) as end:
            audit.main()
        return bool(end.value.code), capsys.readouterr().out
    project.footprint("Own:SOT", pads(*"123456", at=CLOCKWISE))
    project.note("OPA320", noted("A", "B", "C", "D", "E", "F"))
    parts = [resistor("R1", "X", "X"), chip("A", "B", "C", "D", "E", "F")]
    project.write(*parts)
    failed, out = run()
    assert not failed and [re.split(r"\W+", line)[0] for line in out.splitlines()[:-1]] == ["warning", "question"]
    assert out.splitlines()[-1] == ("# 0 errors, 1 warnings, 1 questions; 2 parts checked, "
                                    "1 compared with a datasheet note")
    project.write(*parts, diode("+5V", "GND"))
    failed, out = run()
    assert failed and out.startswith("error     reversed-part: D1")
    failed, out = run("--json")
    assert failed and [(f["level"], f["refs"]) for f in json.loads(out)["findings"]] == [
        ("error", ["D1"]), ("warning", ["R1"]), ("question", ["U1"])]
    (project.folder / "datasheets" / "OPA320.json").unlink()
    assert run()[1].splitlines()[-2] == "# pins compared with neither a datasheet note nor KiCad's own symbol: U1"
    assert json.loads(run("--json")[1])["uncompared"] == ["U1"]
