#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Draw the block diagram of the fan controller as
docs/images/block-diagram.svg.

Plain text output with fixed number formatting, so the drawing regenerates
byte-identically.  Coordinates are in px on a 1254 x 810 page.
"""

from __future__ import annotations

import pathlib
from xml.sax.saxutils import escape

OUT = pathlib.Path(__file__).resolve().parent.parent / "docs" / "images"
W, H = 1254, 810
FONT = "Helvetica, Arial, sans-serif"

INK = "#1a1a2e"
MUTED = "#555c66"
POWER = "#c0392b"
SIGNAL = "#1f6feb"
FILL_POWER = "#fdecea"
FILL_BASE = "#eaf1fd"
FILL_OPT = "#fff7e6"
FILL_OPT_BOX = "#ffe7b8"
FILL_FAN = "#e8f6ee"
OPT_EDGE = "#b7791f"

items: list[str] = []


def rect(x, y, w, h, fill, stroke=INK, width=1.6, rx=8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    items.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{width:.1f}"{d}/>')


def text(x, y, s, size=12, anchor="middle", weight="normal", fill=INK, halo=False):
    h = ' stroke="#ffffff" stroke-width="4" paint-order="stroke" stroke-linejoin="round"' if halo else ""
    items.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" font-family="{FONT}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" dy="0.36em"{h}>{escape(s)}</text>')


def box(x, y, w, h, fill, title, lines=(), title_size=15, stroke=INK):
    """A rounded box with a bold title and smaller lines, centred as a block."""
    rect(x, y, w, h, fill, stroke=stroke)
    step = 16
    block = title_size + step * len(lines)
    ty = y + h / 2 - block / 2 + title_size / 2
    text(x + w / 2, ty, title, size=title_size, weight="bold")
    for i, line in enumerate(lines):
        text(x + w / 2, ty + title_size / 2 + 10 + step * i, line, size=11.5, fill=MUTED)


def head(x, y, dx, dy, colour):
    """A filled arrowhead with its tip at (x, y), pointing along (dx, dy)."""
    L, HW = 11, 5
    bx, by = x - dx * L, y - dy * L
    px, py = -dy * HW, dx * HW
    items.append(f'<path d="M {x:.1f} {y:.1f} L {bx + px:.1f} {by + py:.1f} L {bx - px:.1f} {by - py:.1f} Z" fill="{colour}"/>')


def unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
    return dx / n, dy / n


def wire(pts, colour, end=True, start=False, width=2.4):
    """A polyline through the points, with arrowheads at either end."""
    pts = [tuple(map(float, p)) for p in pts]
    line = list(pts)
    if end:
        dx, dy = unit(pts[-2], pts[-1])
        line[-1] = (pts[-1][0] - dx * 8, pts[-1][1] - dy * 8)
    if start:
        dx, dy = unit(pts[1], pts[0])
        line[0] = (pts[0][0] - dx * 8, pts[0][1] - dy * 8)
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in line)
    items.append(f'<polyline points="{d}" fill="none" stroke="{colour}" stroke-width="{width:.1f}" stroke-linejoin="round" stroke-linecap="round"/>')
    if end:
        head(*pts[-1], *unit(pts[-2], pts[-1]), colour)
    if start:
        head(*pts[0], *unit(pts[1], pts[0]), colour)


def dot(x, y, colour):
    items.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="{colour}"/>')


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rect(0, 0, W, H, "#ffffff", stroke="none", width=0, rx=0)

    text(40, 36, "esp32-to-fans: four-channel 12 V fan controller", size=22, anchor="start", weight="bold")
    text(40, 62, "Block diagram. Every fan channel is identical; one of each is drawn.", size=13, anchor="start", fill=MUTED)

    # --- Power input -------------------------------------------------------
    RAIL_Y = 115
    box(40, 80, 150, 70, FILL_POWER, "12 V barrel jack", ["5.5 x 2.1 mm, centre +"])
    box(230, 80, 230, 70, FILL_POWER, "Input protection", ["fuse, reverse-polarity FET,", "TVS, bulk capacitor"])
    wire([(190, RAIL_Y), (230, RAIL_Y)], POWER)

    # --- Optional voltage section ------------------------------------------
    rect(490, 170, 445, 300, FILL_OPT, stroke=OPT_EDGE, width=2.0, rx=12, dash="9 6")
    text(505, 190, "Voltage section (optional)", size=13, anchor="start", weight="bold", fill=OPT_EDGE)
    box(510, 215, 150, 235, FILL_OPT_BOX, "CH32V203", ["RISC-V microcontroller", "", "closes the voltage loop", "trips on a short", "flags a missing fan", "and a sagging supply"])
    box(760, 215, 155, 90, FILL_OPT_BOX, "4 x buck converter", ["P-FET, 68 uH inductor,", "Schottky, capacitor"])
    box(760, 360, 155, 90, FILL_OPT_BOX, "Voltage and current", ["sense, per fan,", "and the 12 V input"])

    # --- Fan headers --------------------------------------------------------
    for off in (10, 5):
        rect(1024 + off, 160 + off, 190, 510, FILL_FAN, stroke=MUTED, width=1.2)
    rect(1024, 160, 190, 510, FILL_FAN)
    text(1119, 186, "4 x fan header", size=15, weight="bold")
    text(1119, 206, "3-pin or 4-pin 12 V fans", size=11.5, fill=MUTED)
    SUPPLY_Y, PWM_Y, TACH_Y = 260, 560, 610
    text(1040, SUPPLY_Y, "pin 2: supply", size=13, anchor="start", weight="bold")
    text(1040, SUPPLY_Y + 18, "4 V to 12 V, or 12 V direct", size=11.5, anchor="start", fill=MUTED)
    text(1040, 400, "pin 1: ground", size=13, anchor="start", weight="bold")
    text(1040, 418, "through the sense resistor", size=11.5, anchor="start", fill=MUTED)
    text(1040, PWM_Y, "pin 4: PWM, 25 kHz", size=13, anchor="start", weight="bold")
    text(1040, TACH_Y, "pin 3: tach", size=13, anchor="start", weight="bold")

    # --- 12 V rail, buck feed, bypass jumper -------------------------------
    BYP_X, TAP_X, BUCK_X = 975, 945, 837
    wire([(460, RAIL_Y), (BYP_X, RAIL_Y), (BYP_X, SUPPLY_Y)], POWER, end=False)
    text(640, RAIL_Y - 14, "+12 V rail", size=12, fill=POWER, weight="bold")
    wire([(BUCK_X, RAIL_Y), (BUCK_X, 215)], POWER)
    dot(BUCK_X, RAIL_Y, POWER)
    rect(BYP_X - 34, 160, 68, 40, "#ffffff", stroke=POWER, width=1.6, rx=6)
    text(BYP_X, 173, "bypass", size=11.5, fill=POWER, weight="bold")
    text(BYP_X, 188, "jumper x4", size=11.5, fill=POWER)

    # Buck output to the fan, with the sense tap.
    wire([(915, SUPPLY_Y), (1024, SUPPLY_Y)], POWER)
    dot(BYP_X, SUPPLY_Y, POWER)
    dot(TAP_X, SUPPLY_Y, POWER)
    wire([(TAP_X, SUPPLY_Y), (TAP_X, 405), (915, 405)], SIGNAL)

    # CH32V203 to the buck converters, and the sense readings back.
    wire([(660, 260), (760, 260)], SIGNAL)
    text(710, 246, "PWM x4", size=11.5, fill=SIGNAL, weight="bold")
    text(710, 274, "50 kHz", size=11.5, fill=SIGNAL)
    wire([(760, 405), (660, 405)], SIGNAL)
    text(710, 391, "ADC x9", size=11.5, fill=SIGNAL, weight="bold")

    # --- ESP32-C3 SuperMini -------------------------------------------------
    EX, EY, EW, EH = 490, 520, 300, 240
    rect(EX, EY, EW, EH, FILL_BASE)
    text(EX + EW / 2, 618, "ESP32-C3 SuperMini", size=16, weight="bold")
    text(EX + EW / 2, 640, "Tasmota: WiFi, MQTT, Home Assistant", size=11.5, fill=MUTED)
    text(EX + EW / 2, 678, "sets fan speeds from temperature", size=11.5, fill=MUTED)
    text(EX + EW / 2, 694, "programs and resets the CH32V203", size=11.5, fill=MUTED)

    # ESP32 to CH32V203.
    for x, label, both, colour in ((530, "3.3 V", False, POWER), (585, "I2C", True, SIGNAL), (640, "debug port: program, reset", False, SIGNAL)):
        wire([(x, EY), (x, 450)], colour, start=both)
        text(x + 9, 496, label, size=11.5, anchor="start", fill=colour, weight="bold", halo=True)

    # ESP32 to the fan headers.
    text(EX + EW - 10, PWM_Y, "PWM x4", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    text(EX + EW - 10, TACH_Y, "tach x4", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    wire([(EX + EW, PWM_Y), (865, PWM_Y)], SIGNAL)
    box(865, PWM_Y - 22, 105, 44, FILL_BASE, "4 x 2N7002", [], title_size=12.5)
    wire([(970, PWM_Y), (1024, PWM_Y)], SIGNAL)
    text(917, PWM_Y + 34, "open drain: 5 V safe", size=11, fill=MUTED)
    wire([(1024, TACH_Y), (EX + EW, TACH_Y)], SIGNAL)

    # --- Left of the ESP32: 5 V and the sensor headers ---------------------
    REG_Y, I2C_Y, OW_Y = 565, 650, 725
    box(230, REG_Y - 30, 230, 60, FILL_POWER, "5 V regulator", ["L78M05, then a diode"])
    wire([(345, 150), (345, REG_Y - 30)], POWER)
    text(354, 340, "+12 V", size=12, anchor="start", fill=POWER, weight="bold")
    wire([(460, REG_Y), (EX, REG_Y)], POWER)
    text(EX + 10, REG_Y, "5 V", size=11.5, anchor="start", fill=POWER, weight="bold")

    box(230, I2C_Y - 25, 230, 50, FILL_BASE, "I2C sensor header", ["3V3, GND, SDA, SCL"], title_size=13.5)
    wire([(460, I2C_Y), (EX, I2C_Y)], SIGNAL, start=True)
    text(EX + 10, I2C_Y, "I2C", size=11.5, anchor="start", fill=SIGNAL, weight="bold")

    box(230, OW_Y - 25, 230, 50, FILL_BASE, "1-Wire sensor header", ["3V3, DQ, GND"], title_size=13.5)
    wire([(460, OW_Y), (EX, OW_Y)], SIGNAL, start=True)
    text(EX + 10, OW_Y, "1-Wire", size=11.5, anchor="start", fill=SIGNAL, weight="bold")

    # --- Key ----------------------------------------------------------------
    KX, KY = 40, 200
    text(KX, KY, "Key", size=13, anchor="start", weight="bold")
    wire([(KX, KY + 28), (KX + 46, KY + 28)], POWER)
    text(KX + 58, KY + 28, "power", size=12, anchor="start")
    wire([(KX, KY + 54), (KX + 46, KY + 54)], SIGNAL)
    text(KX + 58, KY + 54, "signal", size=12, anchor="start")
    rect(KX, KY + 72, 46, 22, FILL_OPT, stroke=OPT_EDGE, width=1.8, rx=5, dash="6 4")
    text(KX + 58, KY + 83, "optional", size=12, anchor="start")
    rect(KX, KY + 106, 46, 22, FILL_BASE, rx=5)
    text(KX + 58, KY + 117, "always fitted", size=12, anchor="start")

    text(40, 788, "With the voltage section left off, the bypass jumpers are closed: 4-pin fans are still controlled by PWM, and 3-pin fans run at full speed.", size=12.5, anchor="start", fill=MUTED)

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
        f'aria-label="Block diagram of the esp32-to-fans fan controller">\n' + "\n".join(items) + "\n</svg>\n"
    )
    path = OUT / "block-diagram.svg"
    path.write_text(svg)
    print(path)


if __name__ == "__main__":
    main()
