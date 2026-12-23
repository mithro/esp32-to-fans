#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Generate the KiCad schematics of the fan controller, in hardware/.

Run it inside the pinned KiCad release:

    uv run scripts/in_kicad.py python3 scripts/generate_schematic.py

The design is described in
docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md.  There are two
boards.  The base, hardware/esp32-to-fans/, has three sheets:

* the root: power input, 5 V supply, the ESP32-C3 SuperMini, sensor headers;
* ``voltage_controller``: the CH32V203 and its support parts;
* ``fan_channel``: one fan's header, tach input, PWM driver, voltage and
  current sensing, and the slot for its voltage board.  It is drawn once and
  used four times.

The voltage board, hardware/voltage-board/, is one sheet: a buck converter
that plugs into a fan's slot.

Positions are in units of 2.54 mm.  Each part lists the net every pin is
meant to be on; verify_schematic.py checks that the wires drawn here give
exactly that netlist.

LCSC part numbers are JLCPCB's, checked against its parts search on
2026-12-22 (C22962 on 2026-12-24); "Basic" and "Extended" refer to its assembly library.
"""

from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from kicadsch import Part, Point, Project, Sheet, Symbol, box_symbol, require_kicad, stock  # noqa: E402

require_kicad()
HARDWARE = pathlib.Path(__file__).resolve().parent.parent / "hardware"
OUT = HARDWARE / "esp32-to-fans"  # the base board
BOARD_OUT = HARDWARE / "voltage-board"  # the plug-in, one per fan
CHANNELS = 4

# --------------------------------------------------------------------------
# Symbols
# --------------------------------------------------------------------------
R, C, CP, L = stock("Device:R"), stock("Device:C"), stock("Device:C_Polarized"), stock("Device:L")
# D_Zener is the usual way to draw a one-directional TVS diode; KiCad's
# D_TVS symbol is the two-directional kind.
SCHOTTKY, TVS, FUSE, BEAD = stock("Device:D_Schottky"), stock("Device:D_Zener"), stock("Device:Polyfuse"), stock("Device:FerriteBead")
HOLE = stock("Mechanical:MountingHole")
PMOS, NMOS = stock("Transistor_FET:Q_PMOS_GSD"), stock("Transistor_FET:Q_NMOS_GSD")
REG = stock("Regulator_Linear:L7805")
JACK = stock("Connector:Barrel_Jack_Switch")
CONN2, CONN3, CONN4 = (stock(f"Connector_Generic:Conn_01x{n:02d}") for n in (2, 3, 4))
CH32 = stock("MCU_WCH_RiscV:CH32V203CxTx")

# The SuperMini's pads are numbered 1-8 down the left header row (GPIO5 at
# the USB-C end) and 9-16 down the right row (5V at the USB-C end), seen from
# the component side.  The symbol groups the pins by function instead.
_GAP = ("", "", "")
SUPERMINI = box_symbol(
    "fans", "ESP32-C3-SuperMini", "U",
    [("9", "5V", "power_in"), _GAP, ("11", "3V3", "power_out"), *[_GAP] * 9, ("10", "GND", "power_in")],
    [(num, name, "bidirectional") for num, name in (
        ("16", "GPIO0"), ("15", "GPIO1"), ("14", "GPIO2"), ("13", "GPIO3"), ("12", "GPIO4"), ("1", "GPIO5"), ("2", "GPIO6"),
        ("3", "GPIO7"), ("4", "GPIO8"), ("5", "GPIO9"), ("6", "GPIO10"), ("7", "GPIO20"), ("8", "GPIO21"))],
    width=12 * 2.54, description="ESP32-C3 SuperMini module, two 1x8 2.54 mm pin rows 15.24 mm apart",
)
# A P-channel MOSFET in SO-8: source on pins 1-3, gate on 4, drain on 5-8.
PMOS_SO8 = box_symbol(
    "fans", "Q_PMOS_SO8", "Q",
    [("5", "D", "passive"), ("6", "D", "passive"), ("7", "D", "passive"), ("8", "D", "passive")],
    [("1", "S", "passive"), ("2", "S", "passive"), ("3", "S", "passive"), ("4", "G", "input")],
    width=6 * 2.54, description="P-channel MOSFET, SO-8",
)

# Footprints from the stock KiCad libraries.  They are to be checked against
# each part's datasheet when the board is laid out.
FP_R0603 = "Resistor_SMD:R_0603_1608Metric"
FP_R0805 = "Resistor_SMD:R_0805_2012Metric"
FP_R1206 = "Resistor_SMD:R_1206_3216Metric"
FP_C0603 = "Capacitor_SMD:C_0603_1608Metric"
FP_C0805 = "Capacitor_SMD:C_0805_2012Metric"
FP_C1206 = "Capacitor_SMD:C_1206_3216Metric"
FP_SOT23 = "Package_TO_SOT_SMD:SOT-23"
FP_SMA = "Diode_SMD:D_SMA"
FP_HDR = "Connector_PinHeader_2.54mm:PinHeader_1x{n:02d}_P2.54mm_Vertical"
FP_SOCKET = "Connector_PinSocket_2.54mm:PinSocket_1x{n:02d}_P2.54mm_Vertical"

R_10K, R_4K7, R_30K, R_100K, R_470, R_220 = "C25804", "C23162", "C22984", "C25803", "C17710", "C22962"
C_100N, C_10N, C_1N, C_1U, C_4U7, C_10U_0805, C_10U_1206 = "C14663", "C57112", "C1588", "C15849", "C1779", "C15850", "C13585"

# Manufacturer and part number behind each LCSC number, as JLCPCB lists them.
# NextPCB matches its BOM on these; scripts/export_manufacturing.py uses them.
MPN = {
    "C25804": ("UNI-ROYAL", "0603WAF1002T5E"), "C23162": ("UNI-ROYAL", "0603WAF4701T5E"), "C22984": ("UNI-ROYAL", "0603WAF3002T5E"),
    "C25803": ("UNI-ROYAL", "0603WAF1003T5E"), "C17710": ("UNI-ROYAL", "0805W8F4700T5E"), "C22962": ("UNI-ROYAL", "0603WAF2200T5E"), "C28320": ("UNI-ROYAL", "1206W4F470LT5E"),
    "C14663": ("YAGEO", "CC0603KRX7R9BB104"), "C57112": ("FH", "0603B103K500NT"), "C1588": ("Samsung Electro-Mechanics", "CL10B102KB8NNNC"),
    "C15849": ("Samsung Electro-Mechanics", "CL10A105KB8NNNC"), "C1779": ("Samsung Electro-Mechanics", "CL21A475KAQNNNE"),
    "C15850": ("Samsung Electro-Mechanics", "CL21A106KAYNNNE"), "C13585": ("Samsung Electro-Mechanics", "CL31A106KBHNNNE"),
    "C128464": ("PANASONIC", "EEEFT1V101AP"), "C178562": ("PANASONIC", "EEEFK1V221P"), "C14709": ("Murata Electronics", "BLM18PG121SN1D"),
    "C53663": ("Sunlord", "SWPA6045S680MT"), "C2982291": ("Shenzhen JDT Fuse", "ASMD2920-300-30V"), "C113988": ("MDD", "SMBJ15A"),
    "C2480": ("MDD", "SS14"), "C15127": ("Alpha & Omega Semicon", "AO3401A"), "C20917": ("Alpha & Omega Semicon", "AO3400A"),
    "C16072": ("Alpha & Omega Semicon", "AO4407A"), "C58069": ("STMicroelectronics", "L78M05ABDT-TR"), "C3001172": ("WCH", "CH32V203C8T6"),
    "C84007": ("HRO Electronics", "DC-005C-20A"), "C240840": ("MOLEX", "470531000"),
}

FET_TEXT = dict(ref_at=(5.4, -1.4, "left"), val_at=(5.4, 1.4, "left"))
HDR_TEXT = dict(ref_at=(0, -5.6, ""), val_at=(0, 8.4, ""))


def up(s: Sheet, ref: str, symbol: Symbol, value: str, at: Point, top: str, bottom: str, footprint: str, lcsc: str = "", description: str = "") -> Part:
    """A two-pin part standing upright: pin 1 (net ``top``) at the top."""
    return s.add(ref, symbol, value, at, {"1": top, "2": bottom}, footprint, lcsc, description=description)


def flat(s: Sheet, ref: str, symbol: Symbol, value: str, at: Point, left: str, right: str, footprint: str, lcsc: str = "", description: str = "") -> Part:
    """A two-pin part lying on its side: pin 1 (net ``left``) on the left."""
    return s.add(ref, symbol, value, at, {"1": left, "2": right}, footprint, lcsc, rot=90, description=description)


def to_ground(s: Sheet, part: Part, node: Point) -> None:
    """Wire an upright part's top pin up to ``node`` and ground its bottom pin."""
    s.wire(node, s.P(part, "1"))
    s.power("GND", s.P(part, "2"))


# --------------------------------------------------------------------------
# Fan channel (used four times)
# --------------------------------------------------------------------------
def fan_channel_sheet() -> Sheet:
    """One fan's half of the base board.  The fan header is on the right with
    each circuit wired to its pin, in pin order: PWM, tach, supply, ground.
    What goes to the two microcontrollers leaves on the left."""
    s = Sheet("fan_channel", "Fan channel: header, sensing, voltage board slot", ref_block="{n}", origin=(11, 0))
    ref = lambda kind, i: f"{kind}{{n}}{i:02d}"  # noqa: E731
    net = lambda name: name + "{n}"  # noqa: E731
    vfan, fgnd, buck, present, vs, cs = (net(name) for name in ("VFAN", "FANGND", "BUCK", "PRESENT", "VSENSE", "ISENSE"))
    drv, det = net("DRV"), net("DET")  # BUCK and PRESENT, past their series resistors
    tachin, tach, pwm, pwmout = net("TACHIN"), net("TACH"), net("PWM"), net("PWMOUT")
    PORT = 12  # the column of the sheet's ports
    Y_PWM, Y_TACH, Y_FAN, Y_VSENSE, Y_GND = 14, 25, 37, 51, 56  # the rows

    # Fan header, drawn with pin 4 at the top so that ground is at the bottom.
    j1 = s.add(ref("J", 1), CONN4, "Fan", (86, 31), {"1": fgnd, "2": vfan, "3": tachin, "4": pwmout}, "fans:FanPinHeader_Molex_47053-1000", "C240840",
               rot=180, mirror=True, description="Molex 47053-1000 4-pin fan header: 1 ground, 2 supply, 3 tach, 4 PWM", ref_at=(0, -7.6, ""), val_at=(0, 6.0, ""))
    outer, inner = 80, 78  # the two columns the header's wires run up and down in

    # Pin 4: PWM.
    s.text("PWM driver", (PORT, Y_PWM - 3), size=2.0, bold=True)
    s.port("PWM", (PORT, Y_PWM), "input", rot=180)
    q3 = s.add(ref("Q", 3), NMOS, "AO3400A", (66, Y_PWM), {"G": pwm, "D": pwmout, "S": "GND"}, FP_SOT23, "C20917",
               description="Open-drain PWM driver; fan pin 4 can sit at 5 V.  Not a 2N7002, whose threshold can be 2.5 V", **FET_TEXT)
    s.wire((PORT, Y_PWM), s.P(q3, "G"))
    r10 = up(s, ref("R", 10), R, "10k", (52, Y_PWM + 2.5), pwm, "GND", FP_R0603, R_10K, "Fan at full speed while the ESP32 pin floats")
    to_ground(s, r10, (52, Y_PWM))
    s.power("GND", s.P(q3, "S"))
    dx, dy = s.P(q3, "D")
    s.wire((dx, dy), (dx, Y_PWM - 4), (outer, Y_PWM - 4), (outer, s.P(j1, "4")[1]), s.P(j1, "4"))
    s.label("PWM_OUT", (dx + 2, Y_PWM - 4))

    # Pin 3: tach.
    s.text("Tach input", (PORT, Y_TACH - 3), size=2.0, bold=True)
    s.port("TACH", (PORT, Y_TACH), "output", rot=180)
    r9 = flat(s, ref("R", 9), R, "10k", (52, Y_TACH), tach, tachin, FP_R0603, R_10K, "Limits the current into the ESP32 pin if a fan pulls its tach line up to 12 V")
    s.wire((PORT, Y_TACH), s.P(r9, "1"))
    r8 = up(s, ref("R", 8), R, "10k", (60, Y_TACH - 2.5), "+3V3", tachin, FP_R0603, R_10K, "Tach pull-up")
    s.power("+3V3", s.P(r8, "1"))
    s.wire(s.P(r8, "2"), (60, Y_TACH))
    s.wire(s.P(r9, "2"), (inner, Y_TACH), (inner, s.P(j1, "3")[1]), s.P(j1, "3"))
    s.label("TACH_IN", (67, Y_TACH))

    # Pin 2: the supply, from the slot.
    s.wire(s.P(j1, "2"), (inner, s.P(j1, "2")[1]), (inner, Y_FAN))
    s.frame((26, 29.5), (41, 49))
    s.text("Slot for a voltage board, or one jumper cap", (PORT, 29), size=2.0, bold=True)
    j2 = s.add(ref("J", 2), CONN2, "Power", (32, Y_FAN - 1), {"1": "+12V", "2": vfan}, FP_HDR.format(n=2), mirror=True,
               description="Slot, power end.  With no voltage board, a jumper cap here runs the fan from 12 V", ref_at=(0, -5.8, ""), val_at=(0, -3.6, ""))
    x, y = s.P(j2, "1")
    s.wire((x, y), (38, y), (38, y - 2))
    s.power("+12V", (38, y - 2))
    s.wire(s.P(j2, "2"), (inner, Y_FAN))
    s.label("VFAN", (43, Y_FAN))
    # A socket here and pins at the power end; the voltage board has the
    # opposite.  Turned round, it brings socket to socket and pins to pins.
    j3 = s.add(ref("J", 3), CONN4, "Control", (34, Y_FAN + 5), {"1": drv, "2": det, "3": "GND", "4": "GND"}, FP_SOCKET.format(n=4),
               description="Slot, control end: a socket.  A voltage board joins pin 2 to ground, which is how the CH32V203 sees it", ref_at=(3.0, -1.2, "left"), val_at=(3.0, 1.2, "left"))
    r11 = flat(s, ref("R", 11), R, "220", (24, s.P(j3, "1")[1] - 2), buck, drv, FP_R0603, R_220, "Limits the current from the CH32V203 pin if the drive is shorted")
    r12 = flat(s, ref("R", 12), R, "4.7k", (24, s.P(j3, "2")[1] + 4), present, det, FP_R0603, R_4K7, "Limits the current into the CH32V203 pin; its internal pull-up is 30k or more")
    for part, pin, name, shape, turn, net_name in ((r11, "1", "BUCK", "input", 28, "DRV"), (r12, "2", "PRESENT", "output", 28, "DET")):
        x, y = s.P(part, "1")
        s.wire((PORT, y), (x, y))
        s.port(name, (PORT, y), shape, rot=180)
        s.wire(s.P(part, "2"), (turn, y), (turn, s.P(j3, pin)[1]), s.P(j3, pin))
        s.label(net_name, (28, s.P(j3, pin)[1]))
    x, y = s.P(j3, "3")
    s.wire((x, y), (30, y), (30, y + 3))
    s.wire(s.P(j3, "4"), (30, y + 1))
    s.power("GND", (30, y + 3))

    # Voltage sense.
    s.text("Voltage sense", (54, Y_FAN - 1.5), size=2.0, bold=True)
    r4 = up(s, ref("R", 4), R, "30k", (56, Y_FAN + 3.5), vfan, vs, FP_R0603, R_30K, "Fan voltage sense, 13.2 V full scale")
    s.wire((56, Y_FAN), s.P(r4, "1"))
    mid = Y_FAN + 6
    r5 = up(s, ref("R", 5), R, "10k", (56, mid + 2.5), vs, "GND", FP_R0603, R_10K)
    s.wire(s.P(r4, "2"), s.P(r5, "1"))
    s.power("GND", s.P(r5, "2"))
    c3 = up(s, ref("C", 3), C, "10nF", (64, mid + 2.5), vs, "GND", FP_C0603, C_10N, "75 us with the divider, well inside the 1 ms short-circuit trip")
    s.wire((56, mid), (64, mid), s.P(c3, "1"))
    s.power("GND", s.P(c3, "2"))
    s.wire((56, mid), (48, mid), (48, Y_VSENSE), (PORT, Y_VSENSE))
    s.port("VSENSE", (PORT, Y_VSENSE), "output", rot=180)

    # Pin 1: ground, through the current sense resistor.
    s.text("Current sense, in the fan's ground return", (PORT, Y_GND - 2), size=2.0, bold=True)
    s.wire(s.P(j1, "1"), (outer, s.P(j1, "1")[1]), (outer, Y_GND))
    s.port("ISENSE", (PORT, Y_GND), "output", rot=180)
    r7 = flat(s, ref("R", 7), R, "10k", (60, Y_GND), cs, fgnd, FP_R0603, R_10K, "Limits the current into the ADC pin when a short dumps the output capacitor")
    s.wire((PORT, Y_GND), s.P(r7, "1"))
    s.wire(s.P(r7, "2"), (outer, Y_GND))
    s.label("FAN_GND", (66, Y_GND))
    r6 = up(s, ref("R", 6), R, "0.47 1%", (outer, Y_GND + 3.5), fgnd, "GND", FP_R1206, "C28320", "Current sense")
    to_ground(s, r6, (outer, Y_GND))
    c4 = up(s, ref("C", 4), C, "1nF", (52, Y_GND + 3.5), cs, "GND", FP_C0603, C_1N)
    to_ground(s, c4, (52, Y_GND))
    return s


# --------------------------------------------------------------------------
# The voltage board: one buck converter, plugged into a fan's slot
# --------------------------------------------------------------------------
def voltage_board_sheet() -> Sheet:
    s = Sheet("root", "Voltage board: plug-in buck converter for one fan", ref_block="0", origin=(9, 6))
    Y, Y_BUCK = 24, 37  # the row the supply runs along, and the control signal's

    s.text("Slot", (10, 9), size=2.0, bold=True)
    s.text("On the underside: socket J1, pins J2", (10, 10.5))
    s.text("Buck converter", (40, 9), size=2.0, bold=True)
    s.text("The CH32V203 on the base board switches Q1 at 50 kHz and closes the loop.", (40, 10.5))

    # Power end of the slot: 12 V in, and the fan's supply back out.
    j1 = s.add("J1", CONN2, "Power", (12, Y), {"1": "+12V", "2": "VFAN"}, FP_SOCKET.format(n=2), rot=180, description="Socket, power end", ref_at=(0, -7.4, ""), val_at=(0, -5.2, ""))
    out = 82
    s.wire(s.P(j1, "2"), (18, s.P(j1, "2")[1]), (18, 14), (out, 14), (out, Y))
    s.label("VFAN", (20, 14))
    s.power("+12V", (28, Y - 3))
    s.wire((28, Y - 3), (28, Y))
    s.flag("+12V", (22, Y))

    # The switch, with its input capacitor and gate drive.
    q1 = s.add("Q1", PMOS, "AO3401A", (46, Y + 1), {"G": "GATE", "S": "+12V", "D": "SW"}, FP_SOT23, "C15127", rot=90, mirror=True,
               description="Buck switch, P-FET 30 V 4 A", ref_at=(0, -9.0, ""), val_at=(0, -6.9, ""))
    s.wire(s.P(j1, "1"), s.P(q1, "S"))
    c3 = up(s, "C3", C, "10uF 50V", (28, Y + 3.5), "+12V", "GND", FP_C1206, C_10U_1206, "Input capacitor: closes the switched current loop next to Q1 and D1")
    to_ground(s, c3, (28, Y))
    r1 = up(s, "R1", R, "470", (38, Y + 3.5), "+12V", "GATE", FP_R0805, R_470, "Gate turn-off")
    s.wire((38, Y), s.P(r1, "1"))
    s.wire(s.P(r1, "2"), (38, Y + 6), (46, Y + 6))
    s.label("GATE", (40, Y + 6))
    r2 = up(s, "R2", R, "470", (46, Y + 8.5), "GATE", "GDRV", FP_R0805, R_470, "Gate drive divider: holds the gate about 6 V below the source")
    s.wire(s.P(q1, "G"), s.P(r2, "1"))
    q2 = s.add("Q2", NMOS, "AO3400A", (45, Y_BUCK), {"G": "BUCK", "D": "GDRV", "S": "GND"}, FP_SOT23, "C20917", description="Gate level shifter", **FET_TEXT)
    s.wire(s.P(r2, "2"), s.P(q2, "D"))
    s.label("GDRV", s.P(q2, "D"))
    s.power("GND", s.P(q2, "S"))

    # Control end of the slot.
    j2 = s.add("J2", CONN4, "Control", (12, Y_BUCK + 1), {"1": "BUCK", "2": "GND", "3": "GND", "4": "GND"}, FP_HDR.format(n=4), mirror=True,
               description="Pins, control end.  Pin 2 is grounded to show the base that a board is fitted", ref_at=(0, -7.4, ""), val_at=(0, -5.2, ""))
    s.wire(s.P(j2, "1"), s.P(q2, "G"))
    s.label("BUCK", (18, Y_BUCK))
    r3 = up(s, "R3", R, "10k", (36, Y_BUCK + 2.5), "BUCK", "GND", FP_R0603, R_10K, "Holds the converter off while the CH32V203 pin floats")
    to_ground(s, r3, (36, Y_BUCK))
    for pin in ("2", "3", "4"):
        x, y = s.P(j2, pin)
        s.wire((x, y), (18, y))
    s.wire((18, Y_BUCK + 1), (18, Y_BUCK + 5))
    s.power("GND", (18, Y_BUCK + 5))
    s.wire((18, Y_BUCK + 4), (24, Y_BUCK + 4))
    s.flag("GND", (24, Y_BUCK + 4))
    s.text("Pin 2 tells the base a board is fitted.", (10, Y_BUCK + 8.5))

    # Freewheel diode, inductor, output capacitors.
    d1 = s.add("D1", SCHOTTKY, "SS14", (54, Y + 3.5), {"K": "SW", "A": "GND"}, FP_SMA, "C2480", rot=270, description="Freewheel diode")
    s.wire((54, Y), s.P(d1, "K"))
    s.power("GND", s.P(d1, "A"))
    l1 = flat(s, "L1", L, "68uH 1A", (61, Y), "SW", "VFAN", "Inductor_SMD:L_Changjiang_FNR6045S", "C53663", "SWPA6045S680MT, 6 x 6 mm: 1.0 A heat-rated, saturates at 1.2 A, 0.29 ohm")
    s.wire(s.P(q1, "D"), s.P(l1, "1"))
    s.label("SW", (50, Y))
    s.wire(s.P(l1, "2"), (out, Y))
    c1 = up(s, "C1", CP, "100uF 35V", (68, Y + 3.5), "VFAN", "GND", "Capacitor_SMD:CP_Elec_6.3x5.8", "C128464", "EEEFT1V101AP output capacitor: 0.26 ohm and 300 mA ripple at 100 kHz")
    to_ground(s, c1, (68, Y))
    c2 = up(s, "C2", C, "10uF 50V", (out, Y + 3.5), "VFAN", "GND", FP_C1206, C_10U_1206)
    to_ground(s, c2, (out, Y))
    return s


# --------------------------------------------------------------------------
# CH32V203 (the voltage controller)
# --------------------------------------------------------------------------
def voltage_controller_sheet() -> Sheet:
    s = Sheet("voltage_controller", "Voltage controller: CH32V203", ref_block="5", origin=(4, 4))
    nets: dict[str, str | None] = {
        "VBAT": "+3V3", "VDD_VIO": "+3V3", "VDD": "+3V3", "VDDA": "+3V3A", "VSS": "GND", "VSSA": "GND",
        "~{RST}": "NRST", "BOOT0": "BOOT0", "PB0": "VIN_SENSE", "PB6": "SCL", "PB7": "SDA", "SWDIO": "SWDIO", "SWCLK": "SWCLK",
    }
    right: list[tuple[str, str, str]] = []  # pin, net, port shape
    for i in range(CHANNELS):
        nets[f"PA{i}"], nets[f"PA{i + 4}"], nets[f"PA{i + 8}"] = f"VSENSE{i + 1}", f"ISENSE{i + 1}", f"BUCK{i + 1}"
        nets[f"PB{i + 12}"] = f"PRESENT{i + 1}"
        right += [(f"PA{i}", f"VSENSE{i + 1}", "input"), (f"PA{i + 4}", f"ISENSE{i + 1}", "input"), (f"PA{i + 8}", f"BUCK{i + 1}", "output")]
    right += [("SWDIO", "SWDIO", "bidirectional"), ("SWCLK", "SWCLK", "input")]
    for unused in ("PC13", "PC14", "PC15", "OSC_IN", "OSC_OUT", "PB1", "PB2", "PB3", "PB4", "PB5", "PB8", "PB9", "PB10", "PB11", "PA12", "PA15"):
        nets[unused] = None
    u2 = s.add("U2", CH32, "CH32V203C8T6", (55, 36), nets, "Package_QFP:LQFP-48_7x7mm_P0.5mm", "C3001172", description="RISC-V microcontroller, LQFP-48",
               ref_at=(-12.7, -41.5, "left"), val_at=(6.0, 43.5, "left"))

    # Signals to the sheet above.
    for pin, name, shape in right:
        x, y = s.P(u2, pin)
        s.wire((x, y), (x + 4, y))
        s.port(name, (x + 4, y), shape)
    for pin, name, shape in (("PB6", "SCL", "input"), ("PB7", "SDA", "bidirectional"), *((f"PB{i + 12}", f"PRESENT{i + 1}", "input") for i in range(CHANNELS))):
        x, y = s.P(u2, pin)
        s.wire((x, y), (x - 4, y))
        s.port(name, (x - 4, y), shape, rot=180)

    # Digital supply and its decoupling.
    tops = sorted(s.pins(u2, "VBAT") + s.pins(u2, "VDD_VIO") + s.pins(u2, "VDD"))
    rail_y = tops[0][1] - 2
    for x, y in tops:
        s.wire((x, y), (x, rail_y))
    s.wire((tops[0][0] - 2, rail_y), (tops[-1][0], rail_y))
    s.power("+3V3", (tops[0][0] - 2, rail_y))

    s.text("Decoupling: one 100 nF at each supply pin, 4.7 uF nearby", (24, 3.5))
    s.power("+3V3", (24, 8))
    s.wire((24, 8), (46, 8))
    for i, (r, value, lcsc, fp, desc) in enumerate((("C10", "100nF", C_100N, FP_C0603, "U2 VDD"), ("C11", "100nF", C_100N, FP_C0603, "U2 VDD"), ("C12", "100nF", C_100N, FP_C0603, "U2 VDD_VIO"),
                                                     ("C13", "100nF", C_100N, FP_C0603, "U2 VBAT"), ("C14", "4.7uF", C_4U7, FP_C0805, "U2 bulk"))):
        c = up(s, r, C, value, (26 + 5 * i, 10.5), "+3V3", "GND", fp, lcsc, desc + " decoupling")
        to_ground(s, c, (26 + 5 * i, 8))

    # Analogue supply through a ferrite bead.
    ax, ay = s.P(u2, "VDDA")
    s.wire((ax, ay), (ax, 14), (74.5, 14))
    s.flag("+3V3A", (60, 14))
    s.label("+3V3A", (63, 14))
    for r, x, value, lcsc in (("C15", 62, "1uF", C_1U), ("C16", 67, "100nF", C_100N)):
        c = up(s, r, C, value, (x, 16.5), "+3V3A", "GND", FP_C0603, lcsc, "U2 VDDA")
        to_ground(s, c, (x, 14))
    fb = s.add("FB1", BEAD, "120R@100MHz", (77, 14), {"1": "+3V3A", "2": "+3V3"}, "Inductor_SMD:L_0603_1608Metric", "C14709", rot=90,
               description="BLM18PG121SN1D, analogue supply filter", ref_at=(0, -4.6, ""), val_at=(0, 4.6, ""))
    s.wire((74.5, 14), s.P(fb, "1"))
    s.wire(s.P(fb, "2"), (82, 14))
    s.power("+3V3", (82, 14))

    # Ground.
    gx, gy = s.P(u2, "VSS")
    ax, ay = s.P(u2, "VSSA")
    s.wire((gx, gy), (gx, gy + 2))
    s.wire((ax, ay), (ax, ay + 2), (gx, gy + 2))
    s.power("GND", (gx, gy + 2))

    # Reset: pull-up and filter.
    rx, ry = s.P(u2, "~{RST}")
    r8 = up(s, "R8", R, "10k", (40, ry - 2.5), "+3V3", "NRST", FP_R0603, R_10K, "Reset pull-up")
    s.power("+3V3", s.P(r8, "1"))
    s.wire(s.P(r8, "2"), (40, ry))
    c17 = up(s, "C17", C, "100nF", (35, ry + 2.5), "NRST", "GND", FP_C0603, C_100N, "Reset filter")
    s.wire((rx, ry), (35, ry), s.P(c17, "1"))
    s.label("NRST", (42, ry))
    s.power("GND", s.P(c17, "2"))

    # BOOT0 low: start from user flash.
    bx, by = s.P(u2, "BOOT0")
    r7 = up(s, "R7", R, "10k", (44, by + 2.5), "BOOT0", "GND", FP_R0603, R_10K, "Boot from user flash")
    s.wire((bx, by), (44, by), s.P(r7, "1"))
    s.label("BOOT0", (45, by))
    s.power("GND", s.P(r7, "2"))

    # 12 V input sense.
    s.text("12 V input sense", (18, 26.5))
    px, py = s.P(u2, "PB0")
    r9 = up(s, "R9", R, "30k", (28, py - 3.5), "+12V", "VIN_SENSE", FP_R0603, R_30K, "12 V input sense, 13.2 V full scale")
    s.power("+12V", s.P(r9, "1"))
    r10 = up(s, "R10", R, "10k", (28, py + 3.5), "VIN_SENSE", "GND", FP_R0603, R_10K)
    s.wire(s.P(r9, "2"), s.P(r10, "1"))
    s.power("GND", s.P(r10, "2"))
    s.wire((28, py), (px, py))
    s.label("VIN_SENSE", (32, py))
    c18 = up(s, "C18", C, "10nF", (22, py + 3.5), "VIN_SENSE", "GND", FP_C0603, C_10N)
    s.wire((28, py), (22, py), s.P(c18, "1"))
    s.power("GND", s.P(c18, "2"))

    # Debug header: a WCH-LinkE fits here; the ESP32 uses the same two lines.
    s.text("Debug header (WCH-LinkE)", (80, 41))
    j4 = s.add("J4", CONN4, "Debug", (94, 46), {"1": "+3V3", "2": "GND", "3": "SWDIO", "4": "SWCLK"}, FP_HDR.format(n=4), description="WCH-LinkE fallback", **HDR_TEXT)
    x, y = s.P(j4, "1")
    s.wire((x, y), (x - 3, y))
    s.power("+3V3", (x - 3, y))
    x, y = s.P(j4, "2")
    s.wire((x, y), (x - 10, y))
    s.power("GND", (x - 10, y))
    for pin in ("3", "4"):
        x, y = s.P(j4, pin)
        s.wire((x, y), (x - 4, y))
        s.label(j4.nets[pin], (x - 4, y), rot=180)
    return s


# --------------------------------------------------------------------------
# Root sheet
# --------------------------------------------------------------------------
def root_sheet(mcu: Sheet, fan: Sheet) -> Sheet:
    s = Sheet("root", "esp32-to-fans: four-channel 12 V fan controller", paper="A3", ref_block="0")

    # ---- Power input -------------------------------------------------------
    s.text("Power input", (10, 12), size=2.5, bold=True)
    s.text("12 V in, 3 A resettable fuse, reverse-polarity FET, TVS clamp", (10, 13.5))
    j1 = s.add("J1", JACK, "12V 5.5x2.1mm", (16, 20), {"1": "VIN_JACK", "2": "GND", "3": "GND"}, "fans:BarrelJack_DC-005C-20A", "C84007",
               description="DC-005C-20A barrel jack, centre positive, 3 A; the switch contact is tied to the sleeve", ref_at=(-7.6, -9.8, "left"), val_at=(-7.6, -7.6, "left"))
    Y = s.P(j1, "1")[1]
    f1 = flat(s, "F1", FUSE, "3A hold", (25, Y), "VIN_JACK", "VIN_FUSED", "Fuse:Fuse_2920_7451Metric", "C2982291", "ASMD2920-300-30V resettable fuse: 3 A hold at 25 C (2.3 A at 50 C), 6 A trip, 30 V")
    s.wire(s.P(j1, "1"), s.P(f1, "1"))
    gx, gy = s.P(j1, "2")
    s.wire(s.P(j1, "3"), (gx, gy), (gx, gy + 3))
    s.power("GND", (gx, gy + 3))
    s.wire((gx, gy + 2), (gx + 4, gy + 2))
    s.flag("GND", (gx + 4, gy + 2))
    # Reverse-polarity protection: the body diode conducts from drain to
    # source at power-up, then the grounded gate turns the FET on.
    q1 = s.add("Q1", PMOS_SO8, "AO4407A", (36, Y + 1), {"D": "VIN_FUSED", "S": "+12V", "G": "RP_GATE"}, "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", "C16072",
               description="P-FET 30 V 12 A, reverse-polarity protection", ref_at=(-7.6, -9.3, "left"), val_at=(-7.6, 6.8, "left"))
    drains, sources = s.pins(q1, "D"), s.pins(q1, "S")
    s.wire(drains[0], drains[-1])
    s.wire(sources[0], sources[-1])
    s.wire(s.P(f1, "2"), (drains[0][0], Y))
    s.label("VIN_FUSED", (27, Y))
    r1 = up(s, "R1", R, "100k", (44, Y + 5.5), "RP_GATE", "GND", FP_R0603, R_100K, "Q1 gate to ground")
    gate = s.P(q1, "G")
    s.wire(gate, (44, gate[1]), s.P(r1, "1"))
    s.label("RP_GATE", (40.5, gate[1]))
    s.power("GND", s.P(r1, "2"))
    s.wire((sources[0][0], Y), (68, Y))
    s.flag("+12V", (47, Y))
    d1 = s.add("D1", TVS, "SMBJ15A", (51, Y + 3.5), {"K": "+12V", "A": "GND"}, "Diode_SMD:D_SMB", "C113988", rot=270, description="TVS, 15 V stand-off; one-directional, cathode to +12 V")
    s.wire((51, Y), s.P(d1, "K"))
    s.power("GND", s.P(d1, "A"))
    c1 = up(s, "C1", CP, "220uF 35V", (57, Y + 3.5), "+12V", "GND", "Capacitor_SMD:CP_Elec_8x10.5", "C178562", "EEEFK1V221P input bulk capacitor: 0.16 ohm and 600 mA ripple at 100 kHz")
    to_ground(s, c1, (57, Y))
    c2 = up(s, "C2", C, "100nF", (64, Y + 3.5), "+12V", "GND", FP_C0603, C_100N)
    to_ground(s, c2, (64, Y))
    s.power("+12V", (68, Y))

    # ---- 5 V supply --------------------------------------------------------
    s.text("5 V supply", (10, 44), size=2.5, bold=True)
    s.text("For the SuperMini.  D2 keeps USB power out of the regulator.", (10, 45.5))
    Y5 = 53
    u1 = s.add("U1", REG, "L78M05ABDT", (30, Y5), {"IN": "+12V", "GND": "GND", "OUT": "+5V_REG"}, "Package_TO_SOT_SMD:TO-252-2", "C58069",
               description="5 V 500 mA linear regulator, DPAK", ref_at=(-7.6, -7.6, "left"), val_at=(-7.6, -5.4, "left"))
    s.power("+12V", (16, Y5))
    s.wire((16, Y5), s.P(u1, "IN"))
    c3 = up(s, "C3", C, "1uF", (21, Y5 + 3.5), "+12V", "GND", FP_C0603, C_1U)
    to_ground(s, c3, (21, Y5))
    ux, uy = s.P(u1, "GND")
    s.wire((ux, uy), (ux, Y5 + 5))
    s.power("GND", (ux, Y5 + 5))
    c4 = up(s, "C4", C, "10uF", (38, Y5 + 3.5), "+5V_REG", "GND", FP_C0805, C_10U_0805)
    to_ground(s, c4, (38, Y5))
    d2 = s.add("D2", SCHOTTKY, "SS14", (45, Y5), {"A": "+5V_REG", "K": "+5V"}, FP_SMA, "C2480", rot=180, description="Cathode to the SuperMini's 5V pin")
    s.wire(s.P(u1, "OUT"), s.P(d2, "A"))
    s.label("+5V_REG", (34, Y5))
    s.wire(s.P(d2, "K"), (62, Y5))
    c5 = up(s, "C5", C, "100nF", (51, Y5 + 3.5), "+5V", "GND", FP_C0603, C_100N)
    to_ground(s, c5, (51, Y5))
    s.flag("+5V", (57, Y5))
    s.power("+5V", (62, Y5))

    # ---- ESP32-C3 SuperMini ------------------------------------------------
    s.text("ESP32-C3 SuperMini", (84, 12), size=2.5, bold=True)
    s.text("Always fitted.  GPIO2, GPIO8 and GPIO9 are boot straps and must read high at reset.", (84, 13.5))
    gpio = {
        "GPIO0": "TACH1", "GPIO1": "TACH2", "GPIO2": "ONEWIRE", "GPIO3": "TACH3", "GPIO4": "PWM1", "GPIO5": "PWM2", "GPIO6": "SDA",
        "GPIO7": "SCL", "GPIO8": "SWDIO", "GPIO9": "SWCLK", "GPIO10": "PWM3", "GPIO20": "TACH4", "GPIO21": "PWM4",
    }
    u3 = s.add("U3", SUPERMINI, "ESP32-C3 SuperMini", (100, 31), {"5V": "+5V", "3V3": "+3V3", "GND": "GND", **gpio}, "fans:ESP32-C3-SuperMini",
               description="Hand-fitted module", ref_at=(-15.2, -19.6, "left"), val_at=(-15.2, 19.6, "left"))
    for pin, name in gpio.items():
        x, y = s.P(u3, pin)
        s.wire((x, y), (x + 3, y))
        s.label(name, (x + 3, y))
    for pin, name, stub in (("5V", "+5V", 3), ("3V3", "+3V3", 7), ("GND", "GND", 3)):
        x, y = s.P(u3, pin)
        s.wire((x, y), (x - stub, y))
        s.power(name, (x - stub, y))

    s.text("Pull-ups", (120, 18), size=2.0, bold=True)
    s.text("R4, R5 and R6 also hold the boot straps high.", (120, 19.5))
    s.power("+3V3", (122, 26))
    s.wire((122, 26), (148, 26))
    for i, (r, value, lcsc, name, desc) in enumerate((("R2", "4.7k", R_4K7, "SDA", "I2C pull-up"), ("R3", "4.7k", R_4K7, "SCL", "I2C pull-up"),
                                                      ("R4", "4.7k", R_4K7, "ONEWIRE", "1-Wire pull-up; also holds the GPIO2 boot strap high"),
                                                      ("R5", "10k", R_10K, "SWDIO", "Holds the GPIO8 boot strap high"), ("R6", "10k", R_10K, "SWCLK", "Holds the GPIO9 boot strap high"))):
        x = 124 + 6 * i
        part = up(s, r, R, value, (x, 29.5), "+3V3", name, FP_R0603, lcsc, desc)
        s.wire((x, 26), s.P(part, "1"))
        s.wire(s.P(part, "2"), (x, 32.5))
        s.label(name, (x, 32.5))

    # ---- Sensor headers ----------------------------------------------------
    s.text("Sensor headers", (84, 44), size=2.5, bold=True)
    s.text("I2C and 1-Wire temperature sensors", (84, 45.5))
    j2 = s.add("J2", CONN4, "I2C", (100, 53), {"1": "+3V3", "2": "GND", "3": "SDA", "4": "SCL"}, FP_HDR.format(n=4), **HDR_TEXT)
    j3 = s.add("J3", CONN3, "1-Wire", (130, 53), {"1": "+3V3", "2": "ONEWIRE", "3": "GND"}, FP_HDR.format(n=3), ref_at=(0, -5.6, ""), val_at=(0, 5.8, ""))
    for j, plus, gnd, signals in ((j2, "1", "2", ("3", "4")), (j3, "1", "3", ("2",))):
        x, y = s.P(j, plus)
        s.wire((x, y), (x - 3, y))
        s.power("+3V3", (x - 3, y))
        x, y = s.P(j, gnd)
        s.wire((x, y), (x - 10, y))
        s.power("GND", (x - 10, y))
        for pin in signals:
            x, y = s.P(j, pin)
            s.wire((x, y), (x - 4, y))
            s.label(j.nets[pin], (x - 4, y), rot=180)

    # ---- Mounting holes ----------------------------------------------------
    s.text("Mounting holes", (72, 98), size=2.5, bold=True)
    for i in range(4):
        s.add(f"H{i + 1}", HOLE, "M3", (74 + 8 * i, 103), {}, "MountingHole:MountingHole_3.2mm_M3", ref_at=(0, -3.8, ""), val_at=(0, 3.8, ""), in_bom=False)

    # ---- Sub-sheets --------------------------------------------------------
    s.text("Voltage controller and the four fan channels", (10, 68), size=2.5, bold=True)
    s.text("Each fan channel is the same sheet, fan_channel.kicad_sch.", (10, 69.5))
    pins = [("SDA", "bidirectional", "L", 4), ("SCL", "input", "L", 6), ("SWDIO", "bidirectional", "L", 9), ("SWCLK", "input", "L", 11)]
    for i in range(CHANNELS):
        pins += [(f"BUCK{i + 1}", "output", "R", 3 + i), (f"VSENSE{i + 1}", "input", "R", 9 + i), (f"ISENSE{i + 1}", "input", "R", 15 + i), (f"PRESENT{i + 1}", "input", "R", 21 + i)]
    use = s.use(mcu, "Voltage controller", None, (22, 76), (24, 27), pins)
    for name, _, side, _ in pins:
        x, y = use.pin_at(name)
        dx = -3 if side == "L" else 3
        s.wire((x, y), (x + dx, y))
        s.label(name, (x + dx, y), rot=180 if side == "L" else 0)
    for n in range(1, CHANNELS + 1):
        fan_pins = [("PWM", "input", "L", 2), ("TACH", "output", "L", 4), ("BUCK", "input", "L", 7), ("PRESENT", "output", "L", 9), ("VSENSE", "output", "L", 11), ("ISENSE", "output", "L", 13)]
        use = s.use(fan, f"Fan {n}", n, (48 + 24 * n, 76), (12, 15), fan_pins)
        for name, _, _, _ in fan_pins:
            x, y = use.pin_at(name)
            s.wire((x, y), (x - 3, y))
            s.label(f"{name}{n}", (x - 3, y), rot=180)
    return s


fan = fan_channel_sheet()
mcu = voltage_controller_sheet()
COMMENT = "Generated by scripts/generate_schematic.py; edit the script, not this file."
project = Project("esp32-to-fans", root_sheet(mcu, fan), COMMENT)
voltage_board = Project("voltage-board", voltage_board_sheet(), COMMENT)
PROJECTS = {project.name: (project, OUT), voltage_board.name: (voltage_board, BOARD_OUT)}


def main() -> None:
    for name, (proj, out) in PROJECTS.items():
        nets = proj.netlist()
        single = sorted(n for n, pins in nets.items() if len(pins) < 2)
        if single:
            raise SystemExit(f"{name}: nets with a single pin: {single}")
        proj.write(out)
        print(f"{out}: {len(proj.references())} parts, {len(nets)} nets, {len(proj.sheets())} sheets")


if __name__ == "__main__":
    main()
