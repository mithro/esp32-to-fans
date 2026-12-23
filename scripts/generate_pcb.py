#!/usr/bin/env python3
"""Generate the PCB of the fan controller, hardware/esp32-to-fans/esp32-to-fans.kicad_pcb.

Run it inside the pinned KiCad release (it needs KiCad's pcbnew module):

    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py            # place, then apply the committed routing
    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py --dsn      # also write the autorouter's input

The parts, their footprints and the nets come from the schematic, through
KiCad's own netlist, so the board always matches it.  This script decides
only where each part sits (PLACE below), the board outline, the copper zones
and the design rules.  The tracks come from
hardware/esp32-to-fans/routing/esp32-to-fans.ses, the result of running the
Freerouting autorouter on the --dsn output (scripts/route_pcb.py); that file
is committed, so regenerating the board does not depend on the autorouter.

Positions are in mm from the board's top-left corner.
"""

from __future__ import annotations

import json
import math
import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import pcbnew

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import generate_schematic as gen  # noqa: E402

OUT = gen.OUT
NAME = gen.project.name
PCB = OUT / f"{NAME}.kicad_pcb"
PRO = OUT / f"{NAME}.kicad_pro"
ROUTING = OUT / "routing"
SES = ROUTING / f"{NAME}.ses"
DSN = ROUTING / f"{NAME}.dsn"
LIB = OUT / "fans.pretty"
STOCK = pathlib.Path("/usr/share/kicad/footprints")

ORIGIN = (100.0, 60.0)  # where the board's top-left corner sits on the page
W, H = 88.0, 66.0
MM = pcbnew.FromMM

# --------------------------------------------------------------------------
# Placement: reference -> (x, y, rotation in degrees, counter-clockwise).
#
# Power runs one way.  Along the top left: jack, fuse, reverse-polarity FET,
# TVS and bulk capacitor, in a line.  From there a solid +12 V copper bar
# (BUS) runs across the top of the four fan channels.  Each channel is a
# column under the bar: input capacitor and switch on the bar, then diode,
# inductor, output capacitors, and the fan header on the bottom edge; its
# gate drive, sense, tach and PWM parts are in a second column beside it.
# The CH32V203 sits above the channels, the SuperMini on the right with its
# USB-C over the right-hand edge, and the sensor headers on the top edge.
# --------------------------------------------------------------------------
CHANNEL_X0 = [6.5, 25.0, 43.5, 62.0]  # left edge of each fan channel
CHANNEL_Y0 = 27.0  # top of the channels, which is the top of the +12 V bar
BAR = 3.2  # height of the +12 V bar

PLACE: dict[str, tuple[float, float, float]] = {
    # Mounting holes.
    "H1": (4, 4, 0), "H2": (84, 4, 0), "H3": (4, 62, 0), "H4": (84, 62, 0),
    # Power input, left to right.
    "J1": (14.5, 12.8, 0), "F1": (21.3, 12.8, 90), "Q1": (28.6, 12.8, 180), "R1": (28.9, 17.4, 0),
    "D1": (35.3, 12.8, 90), "C1": (44.0, 12.8, 0), "C2": (33.4, 8.2, 0),
    # Sensor headers on the top edge, debug header below the jack.
    "J2": (22, 3.6, 90), "J3": (35, 3.6, 90), "J4": (10, 23.2, 90),
    # 5 V supply.
    "U1": (56.9, 6.2, 0), "C3": (49.4, 4.6, 90), "C4": (52.2, 11.4, 0), "D2": (58.0, 11.7, 180), "C5": (61.0, 15.2, 0),
    # CH32V203.  Each decoupling capacitor is beside the supply pin it
    # serves: C13 at VBAT (pin 1), C16 and C15 at VDDA (pin 9), C11 at
    # VDD_VIO (pin 24), C12 at VDD (pin 36), C10 at VDD (pin 48).
    "U2": (54.0, 20.8, 0),
    "C13": (47.0, 18.3, 0), "R8": (47.0, 20.0, 0), "C16": (47.0, 21.7, 0), "C15": (47.0, 23.4, 0), "FB1": (47.0, 25.1, 0),
    "C17": (43.6, 20.0, 0), "R9": (43.1, 21.8, 0), "R10": (43.6, 23.6, 0), "C18": (43.6, 25.3, 0),
    "C10": (52.4, 14.4, 0), "R7": (55.6, 14.4, 0), "C12": (61.2, 18.0, 0), "C14": (61.4, 20.2, 0), "C11": (61.2, 24.4, 0),
    # ESP32-C3 SuperMini, USB-C over the right-hand edge, and its pull-ups.
    "U3": (77.57, 16.8, 270),
    "R2": (65.2, 4.2, 0), "R3": (68.3, 4.2, 0), "R4": (71.4, 4.2, 0), "R5": (74.5, 4.2, 0), "R6": (77.6, 4.2, 0),
}
# One fan channel, relative to its left edge and to CHANNEL_Y0.
CHANNEL: dict[str, tuple[float, float, float]] = {
    # Power column: the switched loop C x05 - Q x01 - D x01 is about 4 mm across.
    "C{n}05": (2.2, 3.6, 270), "Q{n}01": (6.2, 3.9, 270), "D{n}01": (5.5, 8.0, 180), "L{n}01": (5.5, 13.4, 180),
    "C{n}01": (5.5, 20.6, 0), "C{n}02": (5.5, 26.0, 0), "R{n}06": (1.6, 27.5, 90), "J{n}01": (4.2, 33.5, 0),
    # Gate drive and bypass jumper, beside the switch.
    "R{n}01": (9.6, 3.2, 270), "R{n}02": (12.2, 5.4, 270), "JP{n}01": (16.4, 1.7, 0), "Q{n}02": (15.2, 8.2, 180), "R{n}03": (15.2, 11.2, 0),
    # Voltage and current sense, beside the output.
    "R{n}04": (13.6, 18.6, 0), "R{n}05": (13.6, 20.4, 0), "C{n}03": (13.6, 22.2, 0), "R{n}07": (13.6, 24.4, 0), "C{n}04": (13.6, 26.2, 0),
    # Tach input and PWM driver, beside the header.
    "R{n}08": (10.4, 28.6, 0), "R{n}09": (14.0, 28.6, 0), "Q{n}03": (16.0, 32.0, 0), "R{n}10": (16.0, 35.2, 0),
}
for n, x0 in enumerate(CHANNEL_X0, start=1):
    for ref, (dx, dy, rot) in CHANNEL.items():
        PLACE[ref.format(n=n)] = (x0 + dx, CHANNEL_Y0 + dy, rot)

# A box on the silkscreen around each fan channel, numbered, so that it is
# plain which parts belong to which fan when only some channels are fitted.
# Neighbouring channels are 0.7 mm apart, so the boxes share their walls.
CHANNEL_PITCH = CHANNEL_X0[1] - CHANNEL_X0[0]
FAN_BOX_Y = (CHANNEL_Y0 - 0.5, 64.75)  # top and bottom of the boxes
FAN_BOX_X = [x0 + 0.07 for x0 in CHANNEL_X0] + [CHANNEL_X0[-1] + CHANNEL_PITCH + 0.07]  # the five walls
FAN_BOX_LINE = 0.15
# The board's name and, beside it, the revision: the GIT_DESCRIBE text
# variable, which export_manufacturing.py defines from `git describe` when it
# plots the Gerbers.  Both read upwards in the margins left and right of the
# fan boxes; the name sits between two columns of ground vias (STITCH_PITCH).
# (text, centre x, centre y, text height and width, angle, characters to keep room for)
BOARD_TEXT = [
    (text, x + dx, 44.25, (size, size), 90, room)
    for x in (3.25, 83.25)
    for text, dx, size, room in (("esp32-to-fans", 0, 1.7, 13), ("${GIT_DESCRIBE}", 2.15, 1.0, 26))
]
# What each hand-wired header is for, and the signal on each of its pins.
# Pin 1 is on the left.  (title, its centre y, centre y of the pin names, names)
HEADER_TEXT = {
    "J2": ("I2C", 6.3, 1.2, ("3V3", "GND", "SDA", "SCL")),
    "J3": ("1-WIRE", 6.3, 1.2, ("3V3", "DQ", "GND")),
    "J4": ("CH32 DEBUG", 20.6, 25.6, ("3V3", "GND", "DIO", "CLK")),
}
HEADER_PITCH = 2.54
PIN_NAME_SIZE = (1.0, 0.8)  # JLCPCB asks for a height of 1 mm; narrow, to fit the pitch
PIN_NETS = {"3V3": "+3V3", "DQ": "ONEWIRE", "DIO": "SWDIO", "CLK": "SWCLK"}  # where a pin's name is not its net's
for ref, (title, title_y, pins_y, pins) in HEADER_TEXT.items():
    x = PLACE[ref][0]
    BOARD_TEXT.append((title, x + HEADER_PITCH * (len(pins) - 1) / 2, title_y, (1.0, 1.0), 0, len(title)))
    BOARD_TEXT += [(pin, x + HEADER_PITCH * i, pins_y, PIN_NAME_SIZE, 0, len(pin)) for i, pin in enumerate(pins)]
# The supply's marking above the jack: "12V" with the direct current symbol,
# and under it the centre-positive polarity symbol.
BOARD_TEXT.append(("12V", 12.7, 2.0, (1.3, 1.3), 0, 3))
DC_SYMBOL = (15.0, 2.0)  # left end, centre y
POLARITY_SYMBOL = (13.25, 5.75)  # the middle of the centre contact's dot
SYMBOL_BOXES = [(14.8, 1.3, 17.6, 2.7), (7.8, 4.1, 18.7, 7.4)]  # room kept for the two
SYMBOL_LINE = 0.2
FAN_TITLE = (10.2, 14.7, 7.6, 2.0)  # where "FAN n" goes, in the open ground beside the inductor: left, top, width, height from the box's corner
FAN_TITLE_TEXT = (1.4, 0.2)  # its height and line width

# The +12 V copper on the top layer: around the input parts and the
# regulator's input, down a neck, and along the bar over the channels.  The
# same outline is a keep-out for tracks and vias on that layer, so nothing can
# cut the copper, and the +12 V net is left out of the autorouter's job: the
# copper alone joins its pads.  The outline therefore has to contain every
# +12 V pad, and every pad of another net has to sit outside it; the notches
# are there for the FET's gate, the TVS's and the capacitors' ground pads.
Y0, Y1 = CHANNEL_Y0, CHANNEL_Y0 + BAR
BUS = [
    (32.4, 7.2), (33.6, 7.2), (33.6, 12.0), (36.9, 12.0), (36.9, 7.2),          # notch: TVS anode, C2 ground pad
    (44.5, 7.2), (44.5, 2.8), (48.6, 2.8), (48.6, 4.5), (50.2, 4.5), (50.2, 2.8),  # notch: C3 ground pad
    (53, 2.8), (53, 7.5), (48.8, 7.5), (48.8, 10.9), (44.2, 10.9), (44.2, 14.7), (48.8, 14.7),  # notch: C1 ground pad
    (48.8, 17.4), (44.2, 17.4), (44.2, 19.3),                                    # step: clear of C13
    (42.3, 19.3), (42.3, Y0), (82, Y0), (82, Y1), (6, Y1), (6, Y0), (33, Y0), (33, 19.3),
    (30.3, 19.3), (30.3, 11.7), (32.4, 11.7),                                    # notch: Q1 gate
]
# The same area as rectangles, which is how the keep-out is given to the
# autorouter.  Two things were learnt the hard way: it ignores a notched
# outline, and it silently drops any keep-out that a pad of a net it has to
# route reaches into.  So the last rectangle stops short of the bottom of the
# bar, where the gate pads of the switches are; check_keepouts() makes sure
# no such pad touches any of them.
BUS_BOXES = [
    (30.3, 11.7, 32.4, 19.3), (32.4, 7.2, 33.6, 19.3), (33.6, 12.0, 36.9, 19.3), (36.9, 7.2, 44.2, 19.3),
    (44.2, 7.2, 48.8, 10.9), (44.2, 14.7, 48.8, 17.4),
    (44.5, 2.8, 48.6, 7.2), (48.6, 4.5, 50.2, 7.5), (50.2, 2.8, 53, 7.5),
    (33, 19.3, 42.3, Y0), (6, Y0, 82, Y0 + 2.0),
]
BAR_BOX = (6, Y0, 82, Y1)  # the whole bar, for keeping ground vias out of it
# No tracks on the bottom layer under each channel's switch node and
# inductor (relative to the channel), so no sense or signal line runs there.
SWITCH_NODE = (5.2, 4.2, 9.0, 15.8)

# Net classes: name -> (track width, clearance, regular expression, number of
# nets expected).  The expressions are matched against the net names used in
# generate_schematic.py, not KiCad's, so a relabelled net cannot slip out of
# its class unnoticed; the count is checked too.
CLASSES = {
    # 0.2 mm, the default: the autorouter does not see the +12 V net (its copper
    # is laid by this script), so it gives +12 V pads the default clearance.
    "Input": (1.2, 0.2, r"^(\+12V|VIN_JACK|VIN_FUSED)$", 3),
    "Power": (0.8, 0.25, r"^(SW|VFAN|FANGND)\d$", 12),
    "Supply": (0.4, 0.2, r"^(\+5V|\+5V_REG|\+3V3|\+3V3A)$", 4),
    # The tach lines are open-collector with a 10k pull-up; the wide clearance
    # keeps the autorouter from running them hard up against a PWM line.
    "Tach": (0.25, 0.4, r"^(TACH|TACHIN)\d$", 8),
}
DEFAULT_CLASS = (0.25, 0.2)  # track, clearance
POWER_VIA = (1.0, 0.5)  # diameter, drill, for the Input and Power classes
MIN_TRACK = 0.13  # just above the 0.127 mm (5 mil) that fabs quote; see widen_tracks() for where tracks stay narrow
VIA = (0.7, 0.3)  # diameter, drill: a 0.2 mm annular ring, for every class
# No copper under the SuperMini's ceramic antenna, between its pin rows, nor
# for 3 mm beyond the end of the module.  The antenna's place (about x 65.9 to
# 68.1) is from a third-party drawing; measure a module before ordering.
ANTENNA = (63.0, 11.3, 69.6, 22.3)
# Extra ground vias, on this finer grid, in the pour around the regulator's
# tab: (x0, y0, x1, y1, pitch).  It turns 0.8 W or more into heat.
THERMAL = (53.6, 1.4, 63.4, 10.6, 1.25)
EDGE_KEEPOUT = 0.6  # no tracks or vias this close to the board edge
STITCH_PITCH = 2.5  # ground vias joining the two pours, on this grid wherever there is room

# Checks KiCad would otherwise report, and why each is switched off.
DRC_IGNORE = {
    "lib_footprint_issues": "the stock footprint libraries are not in a library table here",
    "lib_footprint_mismatch": "as above",
}
SILK_TEXT = (0.8, 0.15)  # height and line width of the reference labels
RULES = """(version 1)

# Surface-mount pads join the pours directly; fine-pitch pads are too narrow
# for thermal spokes.  (The zones themselves also join every pad solidly.)
(rule "smd_pads_solid_in_zones"
	(condition "A.Pad_Type == 'SMD'")
	(constraint zone_connection solid)
)
"""


def at(x: float, y: float) -> pcbnew.VECTOR2I:
    return pcbnew.VECTOR2I(MM(ORIGIN[0] + x), MM(ORIGIN[1] + y))


# --------------------------------------------------------------------------
# The SuperMini footprint (not in KiCad's libraries)
# --------------------------------------------------------------------------
def supermini_footprint() -> str:
    """Two 1x8 rows of 1.0 mm holes, 15.24 mm apart.  Pads 1-8 run down the
    left row from the USB-C end, 9-16 down the right row.  The origin is the
    centre of the pin field.  The module's USB-C end is meant to overhang the
    board edge, so the silkscreen outline leaves that end open."""
    pads = []
    for i in range(8):
        y = (i - 3.5) * 2.54
        shape = "rect" if i == 0 else "circle"
        pads.append(f'\t(pad "{i + 1}" thru_hole {shape} (at -7.62 {y:.2f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))')
        pads.append(f'\t(pad "{i + 9}" thru_hole circle (at 7.62 {y:.2f}) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask"))')
    # Module outline: 18.00 x 22.52, first pin 1.74 from the USB-C edge.
    top = -3.5 * 2.54 - 1.74
    x0, y0, x1, y1 = -9.0, top, 9.0, top + 22.52

    def line(layer, a, b, c, d, w):
        return f'\t(fp_line (start {a:.2f} {b:.2f}) (end {c:.2f} {d:.2f}) (stroke (width {w}) (type solid)) (layer "{layer}"))'

    def rect(layer, a, b, c, d, w):
        return f'\t(fp_rect (start {a:.2f} {b:.2f}) (end {c:.2f} {d:.2f}) (stroke (width {w}) (type solid)) (fill no) (layer "{layer}"))'

    def text(kind, s, x, y, layer):
        return f'\t(property "{kind}" "{s}" (at {x:.2f} {y:.2f} 0) (layer "{layer}") (effects (font (size 1 1) (thickness 0.15))))'

    s0 = y0 + 2.0  # silkscreen starts inside the board edge
    return "\n".join([
        '(footprint "ESP32-C3-SuperMini"', '\t(version 20241229)', '\t(generator "generate_pcb.py")', '\t(layer "F.Cu")',
        '\t(descr "ESP32-C3 SuperMini module on two 1x8 2.54 mm pin rows 15.24 mm apart; USB-C at the pad 1 / pad 9 end, overhanging the board edge")',
        text("Reference", "REF**", 0, 3.0, "F.SilkS"), text("Value", "ESP32-C3-SuperMini", 0, 0, "F.Fab"),
        '\t(attr through_hole)',
        rect("F.Fab", x0, y0, x1, y1, 0.1), rect("F.Fab", -4.5, y0 - 1.5, 4.5, y0 + 5.85, 0.1),
        rect("F.CrtYd", x0 - 0.25, y0 + 0.75, x1 + 0.25, y1 + 0.25, 0.05),
        line("F.SilkS", x0, s0, x0, y1, 0.12), line("F.SilkS", x1, s0, x1, y1, 0.12), line("F.SilkS", x0, y1, x1, y1, 0.12),
        '\t(fp_text user "USB" (at 0 %.2f 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))' % (y0 + 3.5),
        *pads, ")", "",
    ])


def jack_footprint() -> str:
    """The DC-005C-20A barrel jack.  KiCad's BarrelJack_Horizontal has the
    sleeve tab 6.0 mm and the switch tab 3.0 mm behind the centre pin's tab;
    this jack's datasheet has them at 6.65 mm and 2.55 mm."""
    text = (STOCK / "Connector_BarrelJack.pretty" / "BarrelJack_Horizontal.kicad_mod").read_text()
    for old, new in (('(footprint "BarrelJack_Horizontal"', '(footprint "BarrelJack_DC-005C-20A"'), ("(at -6 0)", "(at -6.65 0)"), ("(at -3 4.7)", "(at -2.55 4.7)"),
                     ("(end -1 4.6)", "(end -0.5 4.6)")):  # the last keeps the silkscreen off the moved pad
        if text.count(old) != 1:
            raise SystemExit(f"BarrelJack_Horizontal: expected {old!r} once, found {text.count(old)}")
        text = text.replace(old, new)
    return text


def fan_header_footprint() -> str:
    """The Molex 47053-1000 fan header.  KiCad's FanPinHeader footprint has a
    1.1 mm hole for the locating peg; Molex's drawing asks for 1.25 mm."""
    text = (STOCK / "Connector.pretty" / "FanPinHeader_1x04_P2.54mm_Vertical.kicad_mod").read_text()
    for old, new in (('(footprint "FanPinHeader_1x04_P2.54mm_Vertical"', '(footprint "FanPinHeader_Molex_47053-1000"'),
                     ("\t\t(size 1.1 1.1)\n\t\t(drill 1.1)\n", "\t\t(size 1.25 1.25)\n\t\t(drill 1.25)\n")):
        if text.count(old) != 1:
            raise SystemExit(f"FanPinHeader_1x04: expected {old!r} once, found {text.count(old)}")
        text = text.replace(old, new)
    return text


def load_footprint(fpid: str) -> pcbnew.FOOTPRINT:
    lib, name = fpid.split(":")
    path = LIB if lib == "fans" else STOCK / f"{lib}.pretty"
    fp = pcbnew.FootprintLoad(str(path), name)
    if fp is None:
        raise SystemExit(f"footprint {fpid} not found")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def kicad_netlist() -> ET.ElementTree:
    """KiCad's netlist of the committed schematic."""
    with tempfile.TemporaryDirectory(prefix="kicad-pcb-", dir=OUT.parent) as tmp:
        net = pathlib.Path(tmp) / "netlist.xml"
        r = subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml", "--output", str(net), str(OUT / f"{NAME}.kicad_sch")], capture_output=True, text=True)
        if not net.exists():
            raise SystemExit(f"kicad-cli produced no netlist:\n{r.stdout}{r.stderr}")
        return ET.parse(net)


# --------------------------------------------------------------------------
# Building the board
# --------------------------------------------------------------------------
def build() -> pcbnew.BOARD:
    LIB.mkdir(parents=True, exist_ok=True)
    (LIB / "ESP32-C3-SuperMini.kicad_mod").write_text(supermini_footprint())
    (LIB / "BarrelJack_DC-005C-20A.kicad_mod").write_text(jack_footprint())
    (LIB / "FanPinHeader_Molex_47053-1000.kicad_mod").write_text(fan_header_footprint())
    (OUT / "fp-lib-table").write_text('(fp_lib_table\n  (version 7)\n  (lib (name "fans")(type "KiCad")(uri "${KIPRJMOD}/fans.pretty")(options "")(descr "Footprints of this project"))\n)\n')
    (OUT / f"{NAME}.kicad_dru").write_text(RULES)
    if PCB.exists():
        PCB.unlink()
    PRO.write_text(json.dumps(gen.project.project_settings(), indent=2, sort_keys=True) + "\n")

    board = pcbnew.NewBoard(str(PCB))
    board.SetCopperLayerCount(2)
    tree = kicad_netlist()

    # Design rules and net classes.
    bds = board.GetDesignSettings()
    bds.m_MinClearance = MM(0.2)
    bds.m_CopperEdgeClearance = MM(0.25)
    bds.m_TrackMinWidth = MM(MIN_TRACK)
    bds.m_HoleClearance = MM(0.25)
    bds.m_MinThroughDrill = MM(0.3)
    track, clearance = DEFAULT_CLASS
    settings = bds.m_NetSettings
    default = settings.GetDefaultNetclass()
    default.SetTrackWidth(MM(track))
    default.SetClearance(MM(clearance))
    default.SetViaDiameter(MM(VIA[0]))
    default.SetViaDrill(MM(VIA[1]))
    for cname, (width, clear, _, _) in CLASSES.items():
        nc = pcbnew.NETCLASS(cname)
        nc.SetTrackWidth(MM(width))
        nc.SetClearance(MM(clear))
        via = POWER_VIA if cname in ("Input", "Power") else VIA
        nc.SetViaDiameter(MM(via[0]))
        nc.SetViaDrill(MM(via[1]))
        settings.SetNetclass(cname, nc)
    intended = {pin: name for name, pins in gen.project.netlist().items() for pin in pins}

    # Nets, with KiCad's names for them.
    nets: dict[str, pcbnew.NETINFO_ITEM] = {}
    pad_net: dict[tuple[str, str], str] = {}
    classed: dict[str, list[str]] = {c: [] for c in CLASSES}
    for e in sorted(tree.iter("net"), key=lambda e: e.get("name")):
        name = e.get("name")
        nodes = [(n.get("ref"), n.get("pin")) for n in e.iter("node") if not n.get("ref").startswith("#")]
        if not nodes:
            continue
        nets[name] = pcbnew.NETINFO_ITEM(board, name)
        board.Add(nets[name])
        for node in nodes:
            pad_net[node] = name
        ours = {intended[node] for node in nodes if node in intended}  # empty for a pin left open
        if len(ours) > 1:
            raise SystemExit(f"KiCad's net {name} mixes the intended nets {sorted(ours)}")
        our_name = next(iter(ours), "")
        for cname, (_, _, pattern, _) in CLASSES.items():
            if re.match(pattern, our_name):
                settings.SetNetclassPatternAssignment(name, cname)
                classed[cname].append(name)
                break
    for cname, names in classed.items():
        if len(names) != CLASSES[cname][3]:
            raise SystemExit(f"net class {cname}: expected {CLASSES[cname][3]} nets, found {sorted(names)}")
        print(f"net class {cname}: {len(names)} nets")

    # Footprints.
    parts = {part.ref.format(n=n): part for sheet, paths in gen.project.sheets() for _, n in paths for part in sheet.parts if not part.power}
    comps = {c.get("ref"): c for c in tree.iter("comp") if not c.get("ref").startswith("#")}
    if set(comps) != set(PLACE):
        raise SystemExit(f"placement and schematic differ: only placed {sorted(set(PLACE) - set(comps))}, only in schematic {sorted(set(comps) - set(PLACE))}")
    for ref in sorted(comps, key=lambda r: (re.sub(r"\d+", "", r), int(re.sub(r"\D", "", r)))):
        comp, part = comps[ref], parts[ref]
        fp = load_footprint(comp.findtext("footprint"))
        fp.SetReference(ref)
        fp.SetValue(comp.findtext("value"))
        x, y, rot = PLACE[ref]
        fp.SetPosition(at(x, y))
        fp.SetOrientationDegrees(rot)
        fp.SetPath(pcbnew.KIID_PATH(comp.find("sheetpath").get("tstamps") + comp.findtext("tstamps")))
        fp.SetField("Description", part.description)
        fp.SetField("Datasheet", "~")
        if part.lcsc:
            fp.SetField("LCSC", part.lcsc)
            fp.GetField("LCSC").SetVisible(False)
        fp.SetExcludedFromBOM(not part.in_bom)
        if ref.startswith("H"):
            fp.Reference().SetVisible(False)
        for pad in fp.Pads():
            net = pad_net.get((ref, pad.GetNumber()))
            if net:
                pad.SetNet(nets[net])
        board.Add(fp)

    # Outline.
    edge = pcbnew.PCB_SHAPE(board)
    edge.SetShape(pcbnew.SHAPE_T_RECT)
    edge.SetStart(at(0, 0))
    edge.SetEnd(at(W, H))
    edge.SetLayer(pcbnew.Edge_Cuts)
    edge.SetWidth(MM(0.1))
    board.Add(edge)

    return board


def place_references(board: pcbnew.BOARD) -> tuple[int, int]:
    """Put each reference label beside its part where there is room: above,
    below, right or left of the part's courtyard, upright or turned, clear of
    every other part, label, hole and the board edge.  A label with nowhere
    to go is hidden on the silkscreen; it stays on the fabrication layer.
    Returns (shown, hidden)."""
    mm = pcbnew.ToMM
    ox, oy = ORIGIN
    height, thickness = SILK_TEXT
    gap = 0.2
    yards = {}
    for fp in board.GetFootprints():
        box = fp.GetCourtyard(pcbnew.F_CrtYd).BBox()
        yards[fp.GetReference()] = (mm(box.GetLeft()) - ox, mm(box.GetTop()) - oy, mm(box.GetRight()) - ox, mm(box.GetBottom()) - oy)
    taken: list[tuple[float, float, float, float]] = [fan_title_box(n) for n in range(1, len(CHANNEL_X0) + 1)]
    taken += SYMBOL_BOXES
    for _, x, y, (tall, wide), angle, n in BOARD_TEXT:
        w, h = (n * wide * 0.45, tall * 0.7) if angle == 0 else (tall * 0.7, n * wide * 0.45)
        taken.append((x - w, y - h, x + w, y + h))
    shown = hidden = 0
    top, bottom = FAN_BOX_Y
    room = FAN_BOX_LINE / 2 + 0.15  # between a label and a wall of a fan's box

    def free(box, own):
        x0, y0, x1, y1 = box
        if x0 < 0.6 or y0 < 0.6 or x1 > W - 0.6 or y1 > H - 0.6:
            return False
        # A fan's labels stay inside its box, and every other label outside them.
        fan = re.fullmatch(r"[A-Z]+([1-4])\d\d", own)
        if fan:
            n = int(fan.group(1))
            if x0 < FAN_BOX_X[n - 1] + room or x1 > FAN_BOX_X[n] - room or y0 < top + room or y1 > bottom - room:
                return False
        elif x0 < FAN_BOX_X[-1] + room and FAN_BOX_X[0] - room < x1 and y0 < bottom + room and top - room < y1:
            return False
        for ref, (a, b, c, d) in yards.items():
            if ref != own and x0 < c and a < x1 and y0 < d and b < y1:
                return False
        return not any(x0 < c and a < x1 and y0 < d and b < y1 for a, b, c, d in taken)

    # Large parts first: their labels have the fewest places to go.
    order = sorted(board.GetFootprints(), key=lambda fp: (-(yards[fp.GetReference()][2] - yards[fp.GetReference()][0]) * (yards[fp.GetReference()][3] - yards[fp.GetReference()][1]), fp.GetReference()))
    for fp in order:
        ref = fp.GetReference()
        text = fp.Reference()
        if ref.startswith("H"):
            continue
        a, b, c, d = yards[ref]
        w, h = len(ref) * height * 0.95 + 0.2, height + 0.3
        cx, cy = (a + c) / 2, (b + d) / 2
        options = [
            (cx, b - gap - h / 2, 0), (cx, d + gap + h / 2, 0), (c + gap + w / 2, cy, 0), (a - gap - w / 2, cy, 0),
            (c + gap + h / 2, cy, 90), (a - gap - h / 2, cy, 90), (a + w / 2, b - gap - h / 2, 0), (c - w / 2, d + gap + h / 2, 0),
        ]
        # Then the same four sides with the label slid along the side: its
        # end level with either end of the part, and half way out past it.
        for y in (b - gap - h / 2, d + gap + h / 2):
            options += [(x, y, 0) for x in (c - w / 2, a + w / 2, a, c)]
        for x, turned in ((c + gap + w / 2, 0), (a - gap - w / 2, 0), (c + gap + h / 2, 90), (a - gap - h / 2, 90)):
            half = (h if turned == 0 else w) / 2
            options += [(x, y, turned) for y in (b + half, d - half, b, d)]
        for x, y, angle in options:
            bw, bh = (w, h) if angle == 0 else (h, w)
            box = (x - bw / 2, y - bh / 2, x + bw / 2, y + bh / 2)
            if free(box, ref):
                text.SetPosition(at(x, y))
                text.SetTextAngleDegrees(angle)
                text.SetKeepUpright(True)
                text.SetVisible(True)
                taken.append(box)
                shown += 1
                break
        else:
            text.SetVisible(False)
            hidden += 1
        text.SetTextSize(pcbnew.VECTOR2I(MM(height), MM(height)))
        text.SetTextThickness(MM(thickness))
    return shown, hidden


def fan_title_box(n: int) -> tuple[float, float, float, float]:
    """The room kept for the "FAN n" title in box n."""
    dx, dy, w, h = FAN_TITLE
    x, y = FAN_BOX_X[n - 1] + dx, FAN_BOX_Y[0] + dy
    return (x, y, x + w, y + h)


def add_fan_boxes(board: pcbnew.BOARD) -> None:
    """The silkscreen boxes around the fan channels and their titles."""
    top, bottom = FAN_BOX_Y
    lines = [((FAN_BOX_X[0], y), (FAN_BOX_X[-1], y)) for y in (top, bottom)] + [((x, top), (x, bottom)) for x in FAN_BOX_X]
    for a, b in lines:
        line = pcbnew.PCB_SHAPE(board)
        line.SetShape(pcbnew.SHAPE_T_SEGMENT)
        line.SetStart(at(*a))
        line.SetEnd(at(*b))
        line.SetLayer(pcbnew.F_SilkS)
        line.SetWidth(MM(FAN_BOX_LINE))
        board.Add(line)
    for n in range(1, len(CHANNEL_X0) + 1):
        x0, y0, x1, y1 = fan_title_box(n)
        title = pcbnew.PCB_TEXT(board)
        title.SetText(f"FAN {n}")
        title.SetLayer(pcbnew.F_SilkS)
        title.SetPosition(at((x0 + x1) / 2, (y0 + y1) / 2))
        title.SetTextSize(pcbnew.VECTOR2I(MM(FAN_TITLE_TEXT[0]), MM(FAN_TITLE_TEXT[0])))
        title.SetTextThickness(MM(FAN_TITLE_TEXT[1]))
        board.Add(title)


def add_ground_pour(board: pcbnew.BOARD) -> None:
    """Ground pour on both layers.  It is added after the autorouter has run:
    the router joins every ground pad with tracks, as for any other net, so
    ground does not depend on the pour reaching every pad."""
    gnd = board.FindNet("GND")
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        zone = pcbnew.ZONE(board)
        zone.SetLayer(layer)
        zone.SetNet(gnd)
        zone.SetZoneName(f"GND {board.GetLayerName(layer)}")
        outline = zone.Outline()
        outline.NewOutline()
        for x, y in ((0, 0), (W, 0), (W, H), (0, H)):
            outline.Append(at(x, y))
        zone.SetMinThickness(MM(0.25))
        zone.SetLocalClearance(MM(0.3))
        # Pads join the pour solidly: the jack's sleeve and the regulator's
        # tab carry the whole return current.  Ground pins of the headers
        # therefore take more heat to solder by hand.
        zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
        zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
        board.Add(zone)


def rule_area(board: pcbnew.BOARD, name: str, layers, points, vias: bool = True) -> None:
    """An area where tracks (and, unless told otherwise, vias) may not go.
    Pads, footprints and zone fills are still allowed."""
    area = pcbnew.ZONE(board)
    area.SetIsRuleArea(True)
    area.SetZoneName(name)
    if isinstance(layers, int):
        area.SetLayer(layers)
    else:
        area.SetLayerSet(layers)
    area.SetDoNotAllowTracks(True)
    area.SetDoNotAllowVias(vias)
    for setter in ("SetDoNotAllowZoneFills", "SetDoNotAllowPads", "SetDoNotAllowFootprints"):
        getattr(area, setter)(False)
    outline = area.Outline()
    outline.NewOutline()
    for x, y in points:
        outline.Append(at(x, y))
    board.Add(area)


def add_keepouts(board: pcbnew.BOARD) -> None:
    """The areas the autorouter has to stay out of."""
    add_antenna_keepout(board)
    for i, (a, b, c, d) in enumerate(BUS_BOXES, start=1):
        rule_area(board, f"+12V copper: no tracks ({i})", pcbnew.F_Cu, ((a, b), (c, b), (c, d), (a, d)))
    for n, x0 in enumerate(CHANNEL_X0, start=1):
        a, b, c, d = (x0 + SWITCH_NODE[0], CHANNEL_Y0 + SWITCH_NODE[1], x0 + SWITCH_NODE[2], CHANNEL_Y0 + SWITCH_NODE[3])
        rule_area(board, f"Fan {n} switch node: no tracks underneath", pcbnew.B_Cu, ((a, b), (c, b), (c, d), (a, d)), vias=False)


def add_board_text(board: pcbnew.BOARD) -> None:
    """The board's name and revision, the headers' labels and the supply's marking."""
    for s, x, y, (tall, wide), angle, _ in BOARD_TEXT:
        label = pcbnew.PCB_TEXT(board)
        label.SetText(s)
        label.SetLayer(pcbnew.F_SilkS)
        label.SetPosition(at(x, y))
        label.SetTextAngleDegrees(angle)
        label.SetTextSize(pcbnew.VECTOR2I(MM(wide), MM(tall)))
        label.SetTextThickness(MM(0.25 if tall > 1.5 else 0.15))
        board.Add(label)

    def shape(kind, width=SYMBOL_LINE) -> pcbnew.PCB_SHAPE:
        item = pcbnew.PCB_SHAPE(board)
        item.SetShape(kind)
        item.SetLayer(pcbnew.F_SilkS)
        item.SetWidth(MM(width))
        board.Add(item)
        return item

    def line(x0, y0, x1, y1) -> None:
        item = shape(pcbnew.SHAPE_T_SEGMENT)
        item.SetStart(at(x0, y0))
        item.SetEnd(at(x1, y1))

    def circle(x, y, r, filled=False) -> None:
        item = shape(pcbnew.SHAPE_T_CIRCLE, 0 if filled else SYMBOL_LINE)
        item.SetCenter(at(x, y))
        item.SetEnd(at(x + r, y))
        item.SetFilled(filled)

    # Direct current: a line over three dashes.
    x, y = DC_SYMBOL
    line(x, y - 0.3, x + 2.4, y - 0.3)
    for i in range(3):
        line(x + 0.9 * i, y + 0.3, x + 0.9 * i + 0.6, y + 0.3)
    # Polarity: minus joined to the sleeve, drawn as an open ring, and plus to
    # the centre contact, drawn as a dot, through the ring's opening.
    x, y = POLARITY_SYMBOL
    ring, sign, reach = 1.4, 0.95, 4.2  # the ring's radius, the signs' and how far out those are
    circle(x, y, 0.45, filled=True)
    arc = shape(pcbnew.SHAPE_T_ARC)
    c, d = ring * math.cos(math.radians(40)), ring * math.sin(math.radians(40))
    arc.SetArcGeometry(at(x + c, y + d), at(x - ring, y), at(x + c, y - d))
    line(x, y, x + reach - sign, y)
    line(x - ring, y, x - reach + sign, y)
    for side in (-1, 1):
        cx = x + side * reach
        circle(cx, y, sign)
        line(cx - 0.5, y, cx + 0.5, y)
    line(x + reach, y - 0.5, x + reach, y + 0.5)


def check_pin_names(board: pcbnew.BOARD) -> None:
    """Stop if a pin name in HEADER_TEXT is not beside the pad of its net."""
    for ref, (_, _, _, names) in HEADER_TEXT.items():
        pads = {round(pcbnew.ToMM(pad.GetPosition().x) - ORIGIN[0], 2): pad.GetNetname().split("/")[-1] for pad in board.FindFootprintByReference(ref).Pads()}
        want = {round(PLACE[ref][0] + HEADER_PITCH * i, 2): PIN_NETS.get(name, name) for i, name in enumerate(names)}
        if pads != want:
            raise SystemExit(f"{ref}: the silkscreen names its pins {list(want.values())}, but its pads, left to right, are {[pads[x] for x in sorted(pads)]}, or are not where the names are")


def check_keepouts(board: pcbnew.BOARD) -> None:
    """Stop if a pad of a net the autorouter has to route reaches into one of
    the +12 V keep-outs (it would drop that keep-out), or if a +12 V pad is
    not on the +12 V copper."""
    mm = pcbnew.ToMM
    ox, oy = ORIGIN
    problems = []
    outline = pcbnew.SHAPE_LINE_CHAIN()
    for x, y in BUS:
        outline.Append(at(x, y))
    outline.SetClosed(True)
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if not pad.IsOnLayer(pcbnew.F_Cu):
                continue
            box = pad.GetBoundingBox()
            x0, y0, x1, y1 = mm(box.GetLeft()) - ox, mm(box.GetTop()) - oy, mm(box.GetRight()) - ox, mm(box.GetBottom()) - oy
            name = f"{fp.GetReference()} pad {pad.GetNumber()} [{pad.GetNetname()}]"
            if pad.GetNetname() == "+12V":
                if not outline.PointInside(pad.GetPosition()):
                    problems.append(f"{name} is not on the +12 V copper")
            elif any(min(x1, c) - max(x0, a) > 0 and min(y1, d) - max(y0, b) > 0 for a, b, c, d in BUS_BOXES):
                problems.append(f"{name} reaches into a +12 V keep-out")
    if problems:
        raise SystemExit("\n".join(problems))


def add_bus(board: pcbnew.BOARD) -> None:
    """The +12 V copper on the top layer."""
    zone = pcbnew.ZONE(board)
    zone.SetLayer(pcbnew.F_Cu)
    zone.SetNet(board.FindNet("+12V"))
    zone.SetZoneName("+12V bar")
    zone.SetAssignedPriority(1)
    outline = zone.Outline()
    outline.NewOutline()
    for x, y in BUS:
        outline.Append(at(x, y))
    zone.SetMinThickness(MM(0.25))
    zone.SetLocalClearance(MM(0.3))
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    zone.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
    board.Add(zone)


def strip_net(dsn: pathlib.Path, net: str) -> None:
    """Take a net out of the autorouter's input: its pads stay as obstacles,
    but the router is not asked to connect them."""
    text = dsn.read_text()
    block = re.compile(r"\n    \(net " + re.escape(net) + r"\n(?:      .*\n)*?    \)")
    text, n = block.subn("", text)
    if n != 1:
        raise SystemExit(f"{dsn}: expected one (net {net} ...) block, found {n}")
    text, n = re.subn(r"(\(class [^\n]*?) " + re.escape(net) + r"(?=[ \n])", r"\1", text)
    if n != 1:
        raise SystemExit(f"{dsn}: {net} is in {n} classes")
    # KiCad writes the file's absolute path into its first line.
    text, n = re.subn(r'\A\(pcb "[^"\n]*"', f'(pcb "{dsn.name}"', text)
    if n != 1:
        raise SystemExit(f"{dsn}: no (pcb \"...\") header")
    dsn.write_text(text)


def add_antenna_keepout(board: pcbnew.BOARD) -> None:
    """Keep copper out from under the SuperMini's antenna."""
    keep = pcbnew.ZONE(board)
    keep.SetIsRuleArea(True)
    keep.SetZoneName("SuperMini antenna")
    keep.SetLayerSet(pcbnew.LSET.AllCuMask())
    for setter in ("SetDoNotAllowZoneFills", "SetDoNotAllowTracks", "SetDoNotAllowVias"):
        getattr(keep, setter)(True)
    keep.SetDoNotAllowPads(False)
    keep.SetDoNotAllowFootprints(False)
    outline = keep.Outline()
    outline.NewOutline()
    x0, y0, x1, y1 = ANTENNA
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        outline.Append(at(x, y))
    board.Add(keep)
    # ... and tracks and vias away from the board edge.
    k = EDGE_KEEPOUT
    for i, (x0, y0, x1, y1) in enumerate(((0, 0, W, k), (0, H - k, W, H), (0, k, k, H - k), (W - k, k, W, H - k))):
        strip = pcbnew.ZONE(board)
        strip.SetIsRuleArea(True)
        strip.SetZoneName(f"Board edge {i + 1}")
        strip.SetLayerSet(pcbnew.LSET.AllCuMask())
        strip.SetDoNotAllowTracks(True)
        strip.SetDoNotAllowVias(True)
        for setter in ("SetDoNotAllowZoneFills", "SetDoNotAllowPads", "SetDoNotAllowFootprints"):
            getattr(strip, setter)(False)
        outline = strip.Outline()
        outline.NewOutline()
        for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
            outline.Append(at(x, y))
        board.Add(strip)


def prune_stitching(board: pcbnew.BOARD, placed: set[tuple[int, int]]) -> int:
    """Remove the stitching vias that join nothing: on each layer the ground
    pour has to reach beyond the via's own pad.  (Inside the +12 V copper the
    ground zone fills only a dot round the via.)  Returns how many were
    removed."""
    pours = [z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "GND"]
    reach = MM(1.0)
    removed = 0
    for t in list(board.GetTracks()):
        pos = t.GetPosition()
        if t.GetClass() == "PCB_VIA" and (pos.x, pos.y) in placed:
            around = [pcbnew.VECTOR2I(pos.x + dx, pos.y + dy) for dx, dy in ((reach, 0), (-reach, 0), (0, reach), (0, -reach))]
            if not all(any(z.HitTestFilledArea(z.GetLayer(), p) for p in around) for z in pours):
                board.Remove(t)
                removed += 1
    return removed


def _seg_seg_dist(a, b, c, d) -> float:
    """Shortest distance between segments a-b and c-d (points as (x, y))."""
    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    def point_seg(p, u, v):
        dx, dy = v[0] - u[0], v[1] - u[1]
        n = dx * dx + dy * dy
        t = 0.0 if n == 0 else max(0.0, min(1.0, ((p[0] - u[0]) * dx + (p[1] - u[1]) * dy) / n))
        return math.hypot(p[0] - u[0] - t * dx, p[1] - u[1] - t * dy)

    if a != b and c != d and cross(a, b, c) * cross(a, b, d) < 0 and cross(c, d, a) * cross(c, d, b) < 0:
        return 0.0
    return min(point_seg(a, c, d), point_seg(b, c, d), point_seg(c, a, b), point_seg(d, a, b))


def widen_tracks(board: pcbnew.BOARD) -> tuple[int, float]:
    """The autorouter leaves a fine-pitch pad at a narrow width and may keep
    that width for the rest of the track.  Widen every such segment to its
    class width, or failing that to a width in between, wherever the copper
    of other nets leaves room.  Pads are treated as their bounding boxes, so
    this errs towards leaving a segment narrow.  Narrow segments are first
    cut into pieces of about a millimetre, so that one tight spot does not
    hold a long run narrow.  Returns the number of pieces widened and the
    length, in mm, still below class width."""
    mm = pcbnew.ToMM
    widths = {name: w for name, (w, _, _, _) in CLASSES.items()}
    clears = {name: c for name, (_, c, _, _) in CLASSES.items()}
    for t in list(board.GetTracks()):
        if t.GetClass() == "PCB_VIA" or mm(t.GetWidth()) >= widths.get(t.GetNetClassName(), DEFAULT_CLASS[0]) - 1e-6:
            continue
        n = int(mm(t.GetLength()) / 1.0)
        if n < 2:
            continue
        a, b = t.GetStart(), t.GetEnd()
        points = [pcbnew.VECTOR2I(a.x + (b.x - a.x) * i // n, a.y + (b.y - a.y) * i // n) for i in range(n + 1)]
        t.SetEnd(points[1])
        for i in range(1, n):
            piece = pcbnew.PCB_TRACK(board)
            piece.SetStart(points[i])
            piece.SetEnd(points[i + 1])
            piece.SetWidth(t.GetWidth())
            piece.SetLayer(t.GetLayer())
            piece.SetNet(t.GetNet())
            board.Add(piece)
    segs, others = [], []  # (track, a, b) ; (net, layers or None, a, b, half width)
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            c = (mm(t.GetPosition().x), mm(t.GetPosition().y))
            others.append([t.GetNetCode(), None, c, c, mm(t.GetWidth(pcbnew.F_Cu)) / 2, clears.get(t.GetNetClassName(), DEFAULT_CLASS[1])])
        else:
            a, b = (mm(t.GetStart().x), mm(t.GetStart().y)), (mm(t.GetEnd().x), mm(t.GetEnd().y))
            entry = [t.GetNetCode(), {t.GetLayer()}, a, b, mm(t.GetWidth()) / 2, clears.get(t.GetNetClassName(), DEFAULT_CLASS[1])]
            others.append(entry)
            segs.append((t, entry))
    boxes = []  # pads, as rectangles
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            box = pad.GetBoundingBox()
            layers = {layer for layer in (pcbnew.F_Cu, pcbnew.B_Cu) if pad.IsOnLayer(layer)} or {pcbnew.F_Cu, pcbnew.B_Cu}
            if pad.GetDrillSize().x:
                layers = {pcbnew.F_Cu, pcbnew.B_Cu}
            boxes.append((pad.GetNetCode(), layers, mm(box.GetLeft()), mm(box.GetTop()), mm(box.GetRight()), mm(box.GetBottom()),
                          clears.get(pad.GetNetClassName(), DEFAULT_CLASS[1])))

    def fits(entry, half: float) -> bool:
        net, layers, a, b, _, clear = entry
        for o in others:
            if o is entry or o[0] == net or (o[1] is not None and not (o[1] & layers)):
                continue
            if _seg_seg_dist(a, b, o[2], o[3]) < half + o[4] + max(clear, o[5]) + 0.005:
                return False
        for onet, olayers, x0, y0, x1, y1, oclear in boxes:
            if onet == net or not (olayers & layers):
                continue
            corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
            inside = x0 <= a[0] <= x1 and y0 <= a[1] <= y1
            if inside or min(_seg_seg_dist(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4)) < half + max(clear, oclear) + 0.005:
                return False
        return True

    widened, short = 0, 0.0
    for t, entry in segs:
        target = widths.get(t.GetNetClassName(), DEFAULT_CLASS[0])
        now = mm(t.GetWidth())
        if now >= target - 1e-6:
            continue
        for w in (target, (target + now) / 2 + 0.025, 0.2):
            if now + 1e-6 < w <= target + 1e-6 and fits(entry, w / 2):
                t.SetWidth(MM(w))
                entry[4] = w / 2
                widened += 1
                break
        if mm(t.GetWidth()) < target - 1e-6:
            short += mm(t.GetLength())
    return widened, short


def add_stitching(board: pcbnew.BOARD) -> set[tuple[int, int]]:
    """Ground vias on a grid, wherever a via clears every pad, track and via
    already there, so that the two ground pours act as one."""
    gnd = board.FindNet("GND")
    radius, gap = VIA[0] / 2, 0.3
    clears = {name: c for name, (_, c, _, _) in CLASSES.items()}

    def room(item) -> float:
        """The gap to leave to this track or pad: more for a class with a wide clearance."""
        return max(gap, clears.get(item.GetNetClassName(), 0) + 0.05)

    mm = pcbnew.ToMM
    segs, pads, vias = [], [], []
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            vias.append((mm(p.x), mm(p.y), mm(t.GetWidth(pcbnew.F_Cu)) / 2))
        else:
            a, b = t.GetStart(), t.GetEnd()
            segs.append((mm(a.x), mm(a.y), mm(b.x), mm(b.y), mm(t.GetWidth()) / 2 + room(t) - gap))
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            box = pad.GetBoundingBox()
            extra = room(pad) - gap
            pads.append((mm(box.GetLeft()) - extra, mm(box.GetTop()) - extra, mm(box.GetRight()) + extra, mm(box.GetBottom()) + extra))
    ox, oy = ORIGIN
    # Not under the antenna, and not through the +12 V copper.
    keep = [(x0 - 1, y0 - 1, x1 + 1, y1 + 1) for x0, y0, x1, y1 in (ANTENNA, BAR_BOX, *BUS_BOXES)]
    placed: set[tuple[int, int]] = set()
    nx, ny = int((W - 4) / STITCH_PITCH), int((H - 4) / STITCH_PITCH)
    points = [(2 + i * STITCH_PITCH, 2 + j * STITCH_PITCH) for j in range(ny + 1) for i in range(nx + 1)]
    tx0, ty0, tx1, ty1, pitch = THERMAL
    points += [(tx0 + i * pitch, ty0 + j * pitch) for j in range(int((ty1 - ty0) / pitch) + 1) for i in range(int((tx1 - tx0) / pitch) + 1)]
    for x, y in points:
        px, py = ox + x, oy + y
        if any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in keep):
            continue
        if any(x0 - radius - gap <= px <= x1 + radius + gap and y0 - radius - gap <= py <= y1 + radius + gap for x0, y0, x1, y1 in pads):
            continue
        if any((px - vx) ** 2 + (py - vy) ** 2 < (radius + vr + gap) ** 2 for vx, vy, vr in vias):
            continue
        if any(_seg_dist(px, py, *s[:4]) < radius + s[4] + gap for s in segs):
            continue
        via = pcbnew.PCB_VIA(board)
        via.SetPosition(pcbnew.VECTOR2I(MM(px), MM(py)))
        via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
        via.SetWidth(pcbnew.F_Cu, MM(VIA[0]))
        via.SetDrill(MM(VIA[1]))
        via.SetNet(gnd)
        board.Add(via)
        vias.append((px, py, radius))
        placed.add((MM(px), MM(py)))
    return placed


def _seg_dist(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def finish_project() -> None:
    """pcbnew writes the board's settings into the project file.  Add the
    schematic's settings and the checks this project switches off, and write
    it in a fixed order."""
    pro = json.loads(PRO.read_text())
    for key, value in gen.project.project_settings().items():
        if isinstance(value, dict) and isinstance(pro.get(key), dict):
            pro[key].update(value)
        else:
            pro[key] = value
    severities = pro["board"]["design_settings"].setdefault("rule_severities", {})
    for check in DRC_IGNORE:
        severities[check] = "ignore"
    PRO.write_text(json.dumps(pro, indent=2, sort_keys=True) + "\n")


def main() -> None:
    # pcbnew gives every new item a random UUID and writes items in UUID
    # order.  Seeding its generator makes both the same on every run.
    pcbnew.KIID.SeedGenerator(20261222)
    stitched: set[tuple[int, int]] = set()
    board = build()
    shown, hidden = place_references(board)
    print(f"reference labels: {shown} on the silkscreen, {hidden} hidden for lack of room")
    add_fan_boxes(board)
    add_keepouts(board)
    add_board_text(board)
    check_keepouts(board)
    check_pin_names(board)
    # Give every net its class now.  Without this the classes are only
    # resolved as a side effect of exporting the autorouter's input, and the
    # steps below would see different classes with and without --dsn.
    board.SynchronizeNetsAndNetClasses(True)
    ROUTING.mkdir(parents=True, exist_ok=True)
    if "--dsn" in sys.argv:
        pcbnew.ExportSpecctraDSN(board, str(DSN))
        strip_net(DSN, "+12V")
        print(f"wrote {DSN}")
    if SES.exists():
        pcbnew.ImportSpecctraSES(board, str(SES))
    else:
        print(f"no routing yet: {SES} does not exist")
    if SES.exists():
        # The autorouter necks a track down to reach the 0.5 mm pitch pads;
        # hold those necks at the board's minimum width.
        for t in board.GetTracks():
            if t.GetClass() != "PCB_VIA" and t.GetWidth() < MM(MIN_TRACK):
                t.SetWidth(MM(MIN_TRACK))
        stitched = add_stitching(board)
    add_bus(board)
    add_ground_pour(board)
    pcbnew.SaveBoard(str(PCB), board)
    finish_project()
    # Fill the zones on the board as KiCad loads it, with the project's rules.
    board = pcbnew.LoadBoard(str(PCB))
    if SES.exists():
        widened, short = widen_tracks(board)
        print(f"widened {widened} track segments to their class width; {short:.1f} mm of track is still narrower")
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    while stitched and (removed := prune_stitching(board, stitched)):
        print(f"removed {removed} stitching vias that the pour does not reach")
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    if stitched:
        print(f"ground stitching vias: {sum(1 for t in board.GetTracks() if t.GetClass() == 'PCB_VIA' and (t.GetPosition().x, t.GetPosition().y) in stitched)}")
    pcbnew.SaveBoard(str(PCB), board)
    finish_project()
    print(f"{PCB}: {len(board.GetFootprints())} footprints, {len(board.GetTracks())} track segments and vias")


if __name__ == "__main__":
    main()
