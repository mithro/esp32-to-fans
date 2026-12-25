#!/usr/bin/env python3
"""Generate the two PCBs of the fan controller: the base,
hardware/esp32-to-fans/, and the voltage board that plugs into it,
hardware/voltage-board/.

Run it inside the pinned KiCad release (it needs KiCad's pcbnew module):

    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py            # place, then apply the committed routing
    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py --dsn      # also write the autorouter's input

The parts, their footprints and the nets come from the schematics, through
KiCad's own netlist, so the boards always match them.  This script decides
only where each part sits, the board outlines, the copper zones and the
silkscreen; kicadpcb.py does the work and holds the design rules.  The tracks
come from each board's routing/*.ses, the result of running the Freerouting
autorouter on the --dsn output (scripts/route_pcb.py); those files are
committed, so regenerating a board does not depend on the autorouter.

Positions are in mm from the board's top-left corner.
"""

from __future__ import annotations

import math
import pathlib
import re
import sys

import pcbnew

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import generate_schematic as gen  # noqa: E402
from kicadpcb import MM, ORIGIN, STOCK, BoardSpec, at, generate  # noqa: E402

W, H = 88.0, 66.0  # the base

# --------------------------------------------------------------------------
# The base.  Placement: reference -> (x, y, rotation in degrees,
# counter-clockwise).
#
# Power runs one way.  Along the top left: jack, fuse, reverse-polarity FET,
# TVS and bulk capacitor, in a line.  From there a solid +12 V copper bar
# (BUS) runs across the top of the four fan channels.  Each channel is a
# column under the bar: the slot for its voltage board, whose power end sits
# on the bar, and the fan header on the bottom edge, clear of the voltage
# board.  The channel's sense, tach and PWM parts are low enough to go
# underneath the voltage board.  The CH32V203 sits above the channels, the
# SuperMini on the right with its USB-C over the right-hand edge, and the
# sensor headers on the top edge.
# --------------------------------------------------------------------------
CHANNEL_X0 = [6.5, 25.0, 43.5, 62.0]  # left edge of each fan channel
CHANNEL_Y0 = 27.0  # top of the channels, just above the +12 V bar
BAR = 3.2  # bottom of the +12 V bar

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
    "C13": (47.0, 18.3, 180), "R8": (47.0, 20.0, 0), "C16": (47.0, 21.7, 180), "C15": (47.0, 23.4, 180), "FB1": (47.0, 25.1, 180),
    "C17": (43.6, 20.0, 180), "R9": (43.1, 21.8, 0), "R10": (43.6, 23.6, 0), "C18": (43.6, 25.3, 0),
    "C10": (52.4, 14.4, 0), "R7": (55.6, 14.4, 0), "C12": (61.2, 18.0, 0), "C14": (61.4, 20.2, 0), "C11": (61.2, 24.4, 0),
    # ESP32-C3 SuperMini, USB-C over the right-hand edge, and its pull-ups.
    "U3": (77.57, 16.8, 270),
    "R2": (65.2, 4.2, 0), "R3": (68.3, 4.2, 0), "R4": (71.4, 4.2, 0), "R5": (74.5, 4.2, 0), "R6": (77.6, 4.2, 0),
}
# One fan channel, relative to its left edge and to CHANNEL_Y0.
CHANNEL: dict[str, tuple[float, float, float]] = {
    # The slot: power end on the +12 V bar, control end 24 mm below.  The
    # power end has pins and the control end a socket, and the voltage board
    # the opposite, so a board turned round cannot go on at both ends:
    # check_fit().
    "J{n}02": (12.6, 1.7, 0), "J{n}03": (5.44, 26.0, 90),
    # The fan header, with the current sense resistor in its ground return.
    "J{n}01": (4.2, 33.5, 0), "R{n}06": (1.6, 27.5, 90),
    # Under the voltage board: tach input and PWM driver on the right ...
    "R{n}11": (9.3, 16.4, 180), "R{n}12": (9.3, 12.4, 180),  # in the drive and detect lines
    "R{n}08": (14.6, 8.5, 0), "R{n}09": (14.6, 10.5, 0), "Q{n}03": (14.6, 14.2, 0), "R{n}10": (14.6, 17.6, 0),
    # ... and voltage and current sense on the left.
    "R{n}04": (4.0, 8.5, 0), "R{n}05": (4.0, 10.5, 0), "C{n}03": (4.0, 12.5, 0), "R{n}07": (4.0, 15.5, 0), "C{n}04": (4.0, 17.5, 0),
}
for n, x0 in enumerate(CHANNEL_X0, start=1):
    for ref, (dx, dy, rot) in CHANNEL.items():
        PLACE[ref.format(n=n)] = (x0 + dx, CHANNEL_Y0 + dy, rot)
# The voltage board's outline over a channel: left, top, width, height.
# 0.7 mm is left between neighbours.
PLUG_IN = (0.35, -0.5, 17.8, 28.7)

# A box on the silkscreen around each fan channel, numbered, so that it is
# plain which parts belong to which fan.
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
# In each fan's box: its number, beside the header where a voltage board does
# not cover it, and what the slot takes.
# The arrow, in the same place on both boards, points at the fan's header.
ARROW = (16.6, 22.5)  # the middle of its base line, relative to the channel
ARROW_SIZE = (1.8, 1.6)  # width and length
SLOT_END = CHANNEL_Y0 + PLUG_IN[1] + PLUG_IN[3]  # where the voltage board stops
for n, x0 in enumerate(CHANNEL_X0, start=1):
    y0 = CHANNEL_Y0
    BOARD_TEXT += [
        ("FAN", x0 + 16.0, y0 + 31.0, (1.4, 1.2), 0, 3), (str(n), x0 + 16.0, y0 + 34.4, (3.0, 3.0), 0, 1),
        ("VOLTAGE BOARD", x0 + 9.25, y0 + 20.2, (1.0, 1.0), 0, 13), ("OR JUMPER 12V-FAN", x0 + 9.25, y0 + 21.8, (1.0, 0.9), 0, 17),
        ("12V", x0 + 9.4, y0 + 1.7, PIN_NAME_SIZE, 0, 3), ("FAN", x0 + 9.4, y0 + 4.24, PIN_NAME_SIZE, 0, 3),
        *((name, x0 + 5.44 + HEADER_PITCH * i, y0 + 23.6, PIN_NAME_SIZE, 0, 3) for i, name in enumerate(("DRV", "DET", "GND", "GND"))),
    ]

# The +12 V copper on the top layer: around the input parts and the
# regulator's input, down a neck, and along the bar over the channels.  The
# same outline is a keep-out for tracks and vias on that layer, so nothing can
# cut the copper, and the +12 V net is left out of the autorouter's job: the
# copper alone joins its pads.  The outline therefore has to contain every
# +12 V pad, and every pad of another net has to sit outside it; the notches
# are there for the FET's gate, the TVS's and the capacitors' ground pads.
Y0, Y1 = CHANNEL_Y0 + 0.6, CHANNEL_Y0 + BAR  # clear of the CH32V203, whose tracks need the room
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
# route reaches into.  check_keepouts() in kicadpcb.py makes sure no such pad touches any
# of these.
BUS_BOXES = [
    (30.3, 11.7, 32.4, 19.3), (32.4, 7.2, 33.6, 19.3), (33.6, 12.0, 36.9, 19.3), (36.9, 7.2, 44.2, 19.3),
    (44.2, 7.2, 48.8, 10.9), (44.2, 14.7, 48.8, 17.4),
    (44.5, 2.8, 48.6, 7.2), (48.6, 4.5, 50.2, 7.5), (50.2, 2.8, 53, 7.5),
    (33, 19.3, 42.3, Y0), (6, Y0, 82, Y1),
]
BAR_BOX = (6, Y0, 82, Y1)  # the whole bar, for keeping ground vias out of it

# Net classes: name -> (track width, clearance, regular expression, number of
# nets expected).  The expressions are matched against the net names used in
# generate_schematic.py, not KiCad's, so a relabelled net cannot slip out of
# its class unnoticed; the count is checked too.
CLASSES = {
    # 0.2 mm, the default: the autorouter does not see the +12 V net (its copper
    # is laid by this script), so it gives +12 V pads the default clearance.
    "Input": (1.2, 0.2, r"^(\+12V|VIN_JACK|VIN_FUSED)$", 3),
    "Power": (0.8, 0.25, r"^(VFAN|FANGND)\d$", 8),
    "Supply": (0.4, 0.2, r"^(\+5V|\+5V_REG|\+3V3|\+3V3A)$", 4),
    # The tach lines are open-collector with a 10k pull-up; the wide clearance
    # keeps the autorouter from running them hard up against a PWM line.
    "Tach": (0.25, 0.4, r"^(TACH|TACHIN)\d$", 8),
}
# No copper under the SuperMini's ceramic antenna, between its pin rows, nor
# for 3 mm beyond the end of the module.  The antenna's place (about x 65.9 to
# 68.1) is from a third-party drawing; measure a module before ordering.
ANTENNA = (63.0, 11.3, 69.6, 22.3)
# Extra ground vias, on this finer grid, in the pour around the regulator's
# tab: (x0, y0, x1, y1, pitch).  It turns 0.8 W or more into heat.
THERMAL = (53.6, 1.4, 63.4, 10.6, 1.25)


# --------------------------------------------------------------------------
# Footprints that are not in KiCad's libraries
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


# --------------------------------------------------------------------------
# The base's silkscreen and checks
# --------------------------------------------------------------------------
def add_fan_boxes(board: pcbnew.BOARD) -> None:
    """The silkscreen boxes around the fan channels, and where each voltage
    board ends."""
    top, bottom = FAN_BOX_Y
    lines = [((FAN_BOX_X[0], y), (FAN_BOX_X[-1], y)) for y in (top, bottom)] + [((x, top), (x, bottom)) for x in FAN_BOX_X]
    lines += [((x0 + 3.3, SLOT_END), (x0 + PLUG_IN[0] + PLUG_IN[2], SLOT_END)) for x0 in CHANNEL_X0]
    for a, b in lines:
        line = pcbnew.PCB_SHAPE(board)
        line.SetShape(pcbnew.SHAPE_T_SEGMENT)
        line.SetStart(at(*a))
        line.SetEnd(at(*b))
        line.SetLayer(pcbnew.F_SilkS)
        line.SetWidth(MM(FAN_BOX_LINE))
        board.Add(line)


def add_supply_symbols(board: pcbnew.BOARD) -> None:
    """The supply's marking above the jack."""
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


def add_arrow(board: pcbnew.BOARD, x: float, y: float) -> None:
    """A solid arrowhead pointing down from the middle of its base line."""
    w, h = ARROW_SIZE
    arrow = pcbnew.PCB_SHAPE(board)
    arrow.SetShape(pcbnew.SHAPE_T_POLY)
    arrow.SetPolyPoints([at(x - w / 2, y), at(x + w / 2, y), at(x, y + h)])
    arrow.SetFilled(True)
    arrow.SetLayer(pcbnew.F_SilkS)
    arrow.SetWidth(0)
    board.Add(arrow)


def arrow_box(x: float, y: float) -> tuple[float, float, float, float]:
    return (x - ARROW_SIZE[0] / 2 - 0.2, y - 0.2, x + ARROW_SIZE[0] / 2 + 0.2, y + ARROW_SIZE[1] + 0.2)


def draw_base(board: pcbnew.BOARD) -> None:
    for x0 in CHANNEL_X0:
        add_arrow(board, x0 + ARROW[0], CHANNEL_Y0 + ARROW[1])
    add_fan_boxes(board)
    add_supply_symbols(board)


def may_label_base(ref: str, box: tuple[float, float, float, float]) -> bool:
    """A fan's labels stay inside its box, and every other label outside them."""
    x0, y0, x1, y1 = box
    top, bottom = FAN_BOX_Y
    room = FAN_BOX_LINE / 2 + 0.15  # between a label and a wall of a fan's box
    fan = re.fullmatch(r"[A-Z]+([1-4])\d\d", ref)
    if fan:
        n = int(fan.group(1))
        inside = x0 >= FAN_BOX_X[n - 1] + room and x1 <= FAN_BOX_X[n] - room and y0 >= top + room and y1 <= bottom - room
        return inside and not (y0 < SLOT_END + room and SLOT_END - room < y1)
    return not (x0 < FAN_BOX_X[-1] + room and FAN_BOX_X[0] - room < x1 and y0 < bottom + room and top - room < y1)


def check_pin_names(board: pcbnew.BOARD) -> None:
    """Stop if a pin name in HEADER_TEXT is not beside the pad of its net."""
    for ref, (_, _, _, names) in HEADER_TEXT.items():
        pads = {round(pcbnew.ToMM(pad.GetPosition().x) - ORIGIN[0], 2): pad.GetNetname().split("/")[-1] for pad in board.FindFootprintByReference(ref).Pads()}
        want = {round(PLACE[ref][0] + HEADER_PITCH * i, 2): PIN_NETS.get(name, name) for i, name in enumerate(names)}
        if pads != want:
            raise SystemExit(f"{ref}: the silkscreen names its pins {list(want.values())}, but its pads, left to right, are {[pads[x] for x in sorted(pads)]}, or are not where the names are")


# --------------------------------------------------------------------------
# The voltage board.  12 V comes in at the top; the switch, diode, inductor
# and output capacitor run down the left, and the output comes back up the
# right to the other pin of the power socket.  The connectors are underneath.
# --------------------------------------------------------------------------
def plug_in(ref: str) -> tuple[float, float, float]:
    """Where a voltage board's connector has to be to meet the slot's."""
    x, y, rot = CHANNEL[ref]
    return (round(x - PLUG_IN[0], 3), round(y - PLUG_IN[1], 3), rot)


VB_PLACE = {
    "J1": plug_in("J{n}02"), "J2": plug_in("J{n}03"),
    # The switched loop, C3 - Q1 - D1, is about 4 mm across.
    "C3": (1.9, 4.3, 270), "Q1": (5.9, 4.4, 270), "D1": (5.4, 8.7, 180), "L1": (5.4, 14.1, 180), "C1": (5.4, 21.3, 0), "C2": (12.2, 14.4, 90),
    "R1": (9.2, 3.9, 270), "R2": (15.5, 4.6, 270), "Q2": (15.2, 9.0, 180), "R3": (15.4, 12.4, 0),
}
VB_CLASSES = {
    "Input": (1.0, 0.2, r"^\+12V$", 1),
    "Power": (0.8, 0.2, r"^(SW|VFAN)$", 2),
}
VB_TEXT = [
    ("VOLTAGE", 14.0, 18.4, (1.0, 1.0), 0, 7), ("BOARD", 14.0, 20.0, (1.0, 1.0), 0, 5),
    ("TO FAN", 14.7, 22.2, (1.0, 0.8), 0, 6),
    ("12V", 15.0, 1.5, PIN_NAME_SIZE, 0, 3), ("FAN", 12.25, 6.6, PIN_NAME_SIZE, 0, 3),
]


VB_ARROW = (ARROW[0] - PLUG_IN[0], ARROW[1] - PLUG_IN[1])


def draw_voltage_board(board: pcbnew.BOARD) -> None:
    """The arrow, and the project's name and the revision, on the bottom, where
    there is room."""
    add_arrow(board, *VB_ARROW)
    for s, x, size in (("esp32-to-fans", 2.6, 1.2), ("${GIT_DESCRIBE}", 6.0, 1.0)):
        label = pcbnew.PCB_TEXT(board)
        label.SetText(s)
        label.SetLayer(pcbnew.B_SilkS)
        label.SetMirrored(True)
        label.SetPosition(at(x, 13.5))
        label.SetTextAngleDegrees(90)
        label.SetTextSize(pcbnew.VECTOR2I(MM(size * 0.8), MM(size)))
        label.SetTextThickness(MM(0.15))
        board.Add(label)


# The short links from the CH32V203's pins to the parts that must be beside
# them.  Left to the autorouter, these came last and did not always fit.
WIRES = [
    ("+3V3", 0.25, [(47.775, 18.3), (48.4, 18.3), (48.65, 18.05), (49.8375, 18.05)]),  # C13 to VBAT
    ("/Voltage controller/NRST", 0.25, [(47.825, 20.0), (48.875, 21.05), (49.8375, 21.05)]),  # R8 to NRST
    ("/Voltage controller/+3V3A", 0.25, [(47.775, 21.7), (48.3, 21.7), (48.65, 22.05), (49.8375, 22.05)]),  # C16 to VDDA
    ("/Voltage controller/+3V3A", 0.4, [(47.775, 21.7), (47.775, 23.4), (47.775, 25.1)]),  # C16, C15 and the ferrite bead
]
BASE = BoardSpec(
    project=gen.project, out=gen.OUT, width=W, height=H, seed=20261222, place=PLACE, classes=CLASSES, text=BOARD_TEXT,
    footprints={"ESP32-C3-SuperMini": supermini_footprint(), "BarrelJack_DC-005C-20A": jack_footprint(), "FanPinHeader_Molex_47053-1000": fan_header_footprint()},
    reserved=SYMBOL_BOXES + [arrow_box(x0 + ARROW[0], CHANNEL_Y0 + ARROW[1]) for x0 in CHANNEL_X0], may_label=may_label_base, draw=draw_base, check=check_pin_names,
    bus=BUS, bus_boxes=BUS_BOXES, wires=WIRES, no_stitching=[BAR_BOX], antenna=ANTENNA, thermal=[THERMAL],
)
VOLTAGE_BOARD = BoardSpec(
    project=gen.voltage_board, out=gen.BOARD_OUT, width=PLUG_IN[2], height=PLUG_IN[3], seed=20261223, place=VB_PLACE, classes=VB_CLASSES, text=VB_TEXT,
    underside={"J1", "J2"}, draw=draw_voltage_board, reserved=[arrow_box(*VB_ARROW)],
    no_stitching=[(11.9, 18.6, 16.6, 19.8), (13.5, 21.8, 16.0, 22.6), (9.6, 13.6, 10.4, 14.4), (14.2, 1.4, 15.8, 1.6)],  # the lettering, less the 1 mm that is added
)
BOARDS = [BASE, VOLTAGE_BOARD]


# What may meet, base net and voltage board net, when a voltage board goes on
# at both ends but out of place.  None of these takes 12 V to the CH32V203 or
# shorts a supply.
ASKEW_CONTACTS = {
    ("+12V", "+12V"), ("VFAN", "VFAN"), ("GND", "GND"),
    ("DRV", "GND"),  # R{n}11 limits the current; the firmware sees a short and stops
    ("DET", "GND"),  # the board is detected, as it should be
    ("DET", "BUCK"),  # usually read as detected, but the drive reaches nothing; the pin's pull-up might turn the converter partly on
    ("GND", "BUCK"),  # holds the converter off
    ("VFAN", "+12V"),  # the converter's input is on the fan, so it has no supply
}


def check_fit() -> list[str]:
    """Whether a voltage board fits every slot, each pin in a hole with the
    same signal; does not go on at both ends turned round; and makes only the
    contacts in ASKEW_CONTACTS if it goes on out of place.  Returns what is wrong."""
    def pins(board, ref):
        """Pad number -> x, y, net; and whether the part has pins, not holes."""
        part = board.FindFootprintByReference(ref)
        kind = str(part.GetFPID().GetLibItemName())
        if ("PinHeader" in kind) == ("PinSocket" in kind):
            raise SystemExit(f"{ref}: cannot tell whether {kind} has pins or holes")
        return {pad.GetNumber(): (round(pcbnew.ToMM(pad.GetPosition().x) - ORIGIN[0], 3), round(pcbnew.ToMM(pad.GetPosition().y) - ORIGIN[1], 3), pad.GetNetname().split("/")[-1])
                for pad in part.Pads()}, "PinHeader" in kind

    base, plug = (pcbnew.LoadBoard(str(spec.pcb)) for spec in BOARDS)
    problems = []
    board = {socket: pins(plug, socket) for socket in ("J1", "J2")}
    slots = {}
    nets = {"DRV": "BUCK", "DET": "GND"}  # past the series resistors; on the voltage board the detect pin is simply ground
    for n, x0 in enumerate(CHANNEL_X0, start=1):
        for slot, socket in ((f"J{n}02", "J1"), (f"J{n}03", "J2")):
            slots[slot], (theirs, male) = pins(base, slot), board[socket]
            if slots[slot][1] == male:
                problems.append(f"{slot} and the voltage board's {socket} are both {'pins' if male else 'sockets'}")
            for number, (x, y, net) in slots[slot][0].items():
                px, py, pnet = theirs[number]
                dx, dy = x0 + PLUG_IN[0] + px - x, CHANNEL_Y0 + PLUG_IN[1] + py - y
                if math.hypot(dx, dy) > 0.02:
                    problems.append(f"{slot} pin {number}: the voltage board's is off by {dx:.2f}, {dy:.2f} mm")
                if nets.get(net, net) != pnet:
                    problems.append(f"{slot} pin {number}: {net} on the base meets {pnet} on the voltage board")

    # However it is held, one pin in one hole: 12 V may reach only the power
    # end of the voltage board.
    for slot, (pads, male) in slots.items():
        for number, (_, _, net) in pads.items():
            for socket, (theirs, their_male) in board.items():
                for b, (_, _, pnet) in theirs.items():
                    if net == "+12V" and male != their_male and pnet not in ("+12V", "VFAN"):
                        problems.append(f"{slot} pin {number}, 12 V, goes into the voltage board's {socket} pin {b}, {pnet}")

    # Turned round, it must not go on at both ends, over any slots and at any
    # angle past square.  Two contacts can be had together only if they are as
    # far apart on the base as on the voltage board.
    #
    # Less than square, it can go on out of place: in its own slot, turned by
    # only 6 degrees, with the control end one hole along (if no voltage board is
    # beside it on that side, which is always so at the outer edges of the
    # first and last slots), or across two slots.  The pins cannot prevent that, so every
    # contact made that way has to be in ASKEW_CONTACTS.  Other pins may be the
    # ones that fit best, so here both contacts may be out by PLAY.
    #
    # The power end alone still takes a board turned round, which then hangs
    # out over the input parts.  That is not checked here.
    PLAY = 0.5  # mm of misfit that pins and sockets might be forced to take
    seated = [(slot, number, x, y, male) for slot, (pads, male) in slots.items() for number, (x, y, _) in pads.items()]
    wrong = set()
    for a, (ax, ay, _) in board["J1"][0].items():
        for b, (bx, by, _) in board["J2"][0].items():
            for slot_a, pin_a, px, py, male_a in seated:
                for slot_b, pin_b, qx, qy, male_b in seated:
                    if male_a == board["J1"][1] or male_b == board["J2"][1] or (slot_a, pin_a) == (slot_b, pin_b):
                        continue  # pin on pin or hole on hole
                    misfit = abs(math.hypot(qx - px, qy - py) - math.hypot(bx - ax, by - ay))
                    angle = math.degrees(math.atan2(qy - py, qx - px) - math.atan2(by - ay, bx - ax))
                    angle = abs((angle + 180) % 360 - 180)
                    if misfit > (PLAY if angle > 90 else 2 * PLAY):
                        continue
                    if angle > 90:
                        wrong.add(f"the voltage board also goes on turned by {angle:.0f} degrees: J1 pin {a} on {slot_a} pin {pin_a} with J2 pin {b} on {slot_b} pin {pin_b}")
                        continue
                    for slot, pin, socket, b_pin in ((slot_a, pin_a, "J1", a), (slot_b, pin_b, "J2", b)):
                        meet = (slots[slot][0][pin][2], board[socket][0][b_pin][2])
                        if meet not in ASKEW_CONTACTS | {("DRV", "BUCK")}:
                            wrong.add(f"turned by {angle:.0f} degrees, the voltage board goes on with {meet[1]}, {socket} pin {b_pin}, on {meet[0]}, {slot} pin {pin}")
    return problems + sorted(wrong)


def main() -> None:
    for spec in BOARDS:
        print(f"--- {spec.project.name}")
        generate(spec, "--dsn" in sys.argv)
    if problems := check_fit():
        raise SystemExit("\n".join(problems))
    print("the voltage board fits every slot")


if __name__ == "__main__":
    main()
