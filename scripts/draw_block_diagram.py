#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Draw the block diagram of the fan controller as
docs/images/block-diagram.svg.

The shared parts are on the left.  The fan channel is drawn once, as a card
marked "4 x".  Every block sits on the row of the line it connects to, so the
only lines with corners are the bypass around the buck converter.

The arrow at each fan header pin has the colour of that pin's wire in Intel's
4-wire fan standard: black ground, yellow supply, green tach, blue PWM.

Plain text output with fixed number formatting, so the drawing regenerates
byte-identically.  Coordinates are in px.
"""

from __future__ import annotations

import pathlib
from xml.sax.saxutils import escape

OUT = pathlib.Path(__file__).resolve().parent.parent / "docs" / "images"
W, H = 1340, 806
FONT = "Helvetica, Arial, sans-serif"

INK = "#1a1a2e"
MUTED = "#555c66"
POWER = "#c0392b"
SIGNAL = "#1f6feb"
FILL_POWER = "#fdecea"
FILL_BASE = "#eaf1fd"
FILL_OPT = "#ffe7b8"
FILL_FAN = "#e8f6ee"
FILL_CARD = "#f6f7f9"
OPT_EDGE = "#b7791f"
OPT_DASH = "7 5"

# Fan wire colours, as in Intel's 4-wire fan standard.
WIRE_GND = "#111111"
WIRE_SUPPLY = "#f2c200"
WIRE_TACH = "#2e9e44"
WIRE_PWM = SIGNAL

# Two columns of shared blocks: A (power and sensor headers), B (the two
# microcontrollers).
A_X, A_W = 40, 160
B_X, B_W = 240, 230
A_R, B_R = A_X + A_W, B_X + B_W
A_MID = A_X + A_W / 2

# The rows that lines run along.  The four header pins are evenly spaced.
ROW_BYPASS, ROW_SUPPLY, ROW_BUCK, ROW_GND, ROW_TACH, ROW_PWM = 134, 170, 215, 305, 440, 575
ROW_5V, ROW_I2C, ROW_1WIRE = 470, 545, 615

# The fan channel card.
CARD_X, CARD_Y, CARD_W, CARD_H = 600, 84, 690, 545
HDR_X = CARD_X + 530

items: list[str] = []


def rect(x, y, w, h, fill, stroke=INK, width=1.6, rx=8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    items.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx:.1f}" fill="{fill}" stroke="{stroke}" stroke-width="{width:.1f}"{d}/>')


def text(x, y, s, size=12, anchor="middle", weight="normal", fill=INK):
    items.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" font-family="{FONT}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}" dy="0.36em">{escape(s)}</text>')


def box(x, y, w, h, fill, title, lines=(), title_size=15, optional=False, line_size=11.5):
    """A rounded box with a bold title and smaller lines, centred as a block."""
    if optional:
        rect(x, y, w, h, fill, stroke=OPT_EDGE, width=1.8, dash=OPT_DASH)
    else:
        rect(x, y, w, h, fill)
    step = line_size + 4.5
    block = title_size + step * len(lines)
    ty = y + h / 2 - block / 2 + title_size / 2
    text(x + w / 2, ty, title, size=title_size, weight="bold")
    for i, line in enumerate(lines):
        text(x + w / 2, ty + title_size / 2 + 9 + step * i, line, size=line_size, fill=MUTED)


def head(x, y, dx, dy, colour, outline):
    """A filled arrowhead with its tip at (x, y), pointing along (dx, dy)."""
    L, HW = 10, 4.5
    bx, by = x - dx * L, y - dy * L
    px, py = -dy * HW, dx * HW
    o = f' stroke="{INK}" stroke-width="1.0" stroke-linejoin="round"' if outline else ""
    items.append(f'<path d="M {x:.1f} {y:.1f} L {bx + px:.1f} {by + py:.1f} L {bx - px:.1f} {by - py:.1f} Z" fill="{colour}"{o}/>')


def unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
    return dx / n, dy / n


def wire(pts, colour, end=True, start=False, width=2.0, outline=False):
    """A polyline through the points, with arrowheads at either end.  With
    outline, an ink edge is drawn so that a light colour shows on white."""
    pts = [tuple(map(float, p)) for p in pts]
    line = list(pts)
    if end:
        dx, dy = unit(pts[-2], pts[-1])
        line[-1] = (pts[-1][0] - dx * 7, pts[-1][1] - dy * 7)
    if start:
        dx, dy = unit(pts[1], pts[0])
        line[0] = (pts[0][0] - dx * 7, pts[0][1] - dy * 7)
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in line)
    if outline:
        items.append(f'<polyline points="{d}" fill="none" stroke="{INK}" stroke-width="{width + 2.0:.1f}" stroke-linejoin="round" stroke-linecap="butt"/>')
        width += 0.4
    items.append(f'<polyline points="{d}" fill="none" stroke="{colour}" stroke-width="{width:.1f}" stroke-linejoin="round" stroke-linecap="{"butt" if outline else "round"}"/>')
    if end:
        head(*pts[-1], *unit(pts[-2], pts[-1]), colour, outline)
    if start:
        head(*pts[0], *unit(pts[1], pts[0]), colour, outline)


def dot(x, y, colour):
    items.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.0" fill="{colour}"/>')


def ground(x, y):
    """A ground symbol hanging from (x, y)."""
    wire([(x, y), (x, y + 12)], WIRE_GND, end=False)
    for i, half in enumerate((11, 7, 3)):
        wire([(x - half, y + 12 + i * 5), (x + half, y + 12 + i * 5)], WIRE_GND, end=False, width=1.8)


def swatch(x, y, colour):
    rect(x, y - 6, 12, 12, colour, stroke=INK, width=1.0, rx=2)


def fan_channel() -> None:
    """The fan channel, drawn once as a card on a stack of four."""
    x0, y0 = CARD_X, CARD_Y
    for off in (18, 12, 6):
        rect(x0 + off, y0 + off, CARD_W, CARD_H, FILL_CARD, stroke=MUTED, width=1.2, rx=12)
    rect(x0, y0, CARD_W, CARD_H, FILL_CARD, stroke=MUTED, width=1.4, rx=12)
    text(x0 + 16, y0 + 24, "Fan channel", size=16, anchor="start", weight="bold")
    rect(x0 + 118, y0 + 12, 46, 24, INK, rx=12)
    text(x0 + 141, y0 + 24, "4 x", size=13.5, weight="bold", fill="#ffffff")
    text(x0 + 174, y0 + 24, "one of these for each fan", size=11.5, anchor="start", fill=MUTED)

    # Fan header.
    rect(HDR_X, y0 + 44, 142, CARD_H - 62, FILL_FAN)
    text(HDR_X + 71, y0 + 62, "Fan header", size=13, weight="bold")
    for y, colour, label in ((ROW_SUPPLY, WIRE_SUPPLY, "2  supply"), (ROW_GND, WIRE_GND, "1  ground"), (ROW_TACH, WIRE_TACH, "3  tach"), (ROW_PWM, WIRE_PWM, "4  PWM")):
        swatch(HDR_X + 12, y, colour)
        text(HDR_X + 32, y, label, size=12.5, anchor="start")

    # Supply: 12 V -> buck -> header pin 2, with the bypass jumper over it.
    n_in, n_tap, n_out = x0 + 150, x0 + 410, x0 + 490
    wire([(A_R, ROW_SUPPLY), (x0 + 190, ROW_SUPPLY)], POWER)
    wire([(n_in, ROW_SUPPLY), (n_in, ROW_BYPASS), (n_out, ROW_BYPASS), (n_out, ROW_SUPPLY)], POWER, end=False)
    rect(x0 + 262, ROW_BYPASS - 11, 116, 22, "#ffffff", stroke=POWER, width=1.4, rx=5)
    text(x0 + 320, ROW_BYPASS, "bypass jumper", size=11.5, fill=POWER, weight="bold")
    dot(n_in, ROW_SUPPLY, POWER)
    box(x0 + 190, ROW_SUPPLY - 20, 150, 85, FILL_OPT, "Buck converter", ["P-FET, 68 uH inductor,", "Schottky, capacitor"], title_size=13, optional=True, line_size=10.5)
    wire([(x0 + 340, ROW_SUPPLY), (n_out, ROW_SUPPLY)], POWER, end=False)
    wire([(n_out, ROW_SUPPLY), (HDR_X, ROW_SUPPLY)], WIRE_SUPPLY, outline=True)
    dot(n_out, ROW_SUPPLY, POWER)

    # Ground returns through the sense block, which also taps the supply.
    box(x0 + 330, ROW_GND - 22, 160, 44, FILL_OPT, "V and I sense", ["0.47 ohm in the ground return"], title_size=12.5, optional=True, line_size=10.0)
    dot(n_tap, ROW_SUPPLY, POWER)
    wire([(n_tap, ROW_SUPPLY), (n_tap, ROW_GND - 22)], SIGNAL)
    wire([(HDR_X, ROW_GND), (x0 + 490, ROW_GND)], WIRE_GND)
    ground(n_tap, ROW_GND + 22)

    # CH32V203: buck PWM in, readings out.
    wire([(B_R, ROW_BUCK), (x0 + 190, ROW_BUCK)], SIGNAL)
    wire([(x0 + 330, ROW_GND), (B_R, ROW_GND)], SIGNAL)

    # ESP32: tach in, pin-4 PWM out through the driver.
    wire([(HDR_X, ROW_TACH), (B_R, ROW_TACH)], WIRE_TACH)
    wire([(B_R, ROW_PWM), (x0 + 330, ROW_PWM)], SIGNAL)
    box(x0 + 330, ROW_PWM - 14, 160, 28, FILL_BASE, "2N7002 driver", title_size=12)
    wire([(x0 + 490, ROW_PWM), (HDR_X, ROW_PWM)], WIRE_PWM)

    # What each line is, just inside the card's left edge.
    for y, label, colour in ((ROW_SUPPLY, "12 V", POWER), (ROW_BUCK, "buck PWM", SIGNAL), (ROW_GND, "V, I readings", SIGNAL), (ROW_TACH, "tach", WIRE_TACH), (ROW_PWM, "PWM 25 kHz", SIGNAL)):
        text(x0 + 14, y - 10, label, size=11, anchor="start", fill=colour, weight="bold")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rect(0, 0, W, H, "#ffffff", stroke="none", width=0, rx=0)

    text(40, 34, "esp32-to-fans: four-channel 12 V fan controller", size=22, anchor="start", weight="bold")
    text(40, 59, "Block diagram. The shared parts are on the left; the fan channel on the right is repeated for each of the four fans.", size=13, anchor="start", fill=MUTED)

    # The fan channel first, so the shared blocks' lines end on top of it.
    fan_channel()

    # --- Column A: power, straight down ---------------------------------------
    box(A_X, 76, A_W, 44, FILL_POWER, "12 V barrel jack", ["5.5 x 2.1 mm, centre +"], title_size=13, line_size=10.5)
    wire([(A_MID, 120), (A_MID, 140)], POWER)
    box(A_X, 140, A_W, 60, FILL_POWER, "Input protection", ["fuse, reverse-polarity FET,", "TVS, bulk capacitor"], title_size=13, line_size=10.5)
    text(B_X + B_W / 2, ROW_SUPPLY - 11, "+12 V", size=11.5, fill=POWER, weight="bold")
    wire([(A_MID, 200), (A_MID, ROW_5V - 30)], POWER)
    text(A_MID + 8, 320, "+12 V", size=11.5, anchor="start", fill=POWER, weight="bold")
    box(A_X, ROW_5V - 30, A_W, 60, FILL_POWER, "5 V regulator", ["L78M05, then a diode"], title_size=13)
    wire([(A_R, ROW_5V), (B_X, ROW_5V)], POWER)
    box(A_X, ROW_I2C - 25, A_W, 50, FILL_BASE, "I2C sensor header", ["3V3, GND, SDA, SCL"], title_size=12.5)
    wire([(A_R, ROW_I2C), (B_X, ROW_I2C)], SIGNAL, start=True)
    box(A_X, ROW_1WIRE - 25, A_W, 50, FILL_BASE, "1-Wire sensor header", ["3V3, DQ, GND"], title_size=12.5)
    wire([(A_R, ROW_1WIRE), (B_X, ROW_1WIRE)], SIGNAL, start=True)

    # --- Column B: CH32V203 ---------------------------------------------------
    CY, CB = 190, 360
    rect(B_X, CY, B_W, CB - CY, FILL_OPT, stroke=OPT_EDGE, width=1.8, dash=OPT_DASH)
    text(B_X + 15, 246, "CH32V203", size=16, anchor="start", weight="bold")
    text(B_X + 15, 265, "RISC-V microcontroller", size=11.5, anchor="start", fill=MUTED)
    text(B_X + B_W / 2, 331, "closes the voltage loop, trips on", size=11, fill=MUTED)
    text(B_X + B_W / 2, 346, "a short, flags a missing fan", size=11, fill=MUTED)
    text(B_R - 10, ROW_BUCK, "buck PWM", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    text(B_R - 10, ROW_GND, "V, I readings", size=11.5, anchor="end", fill=SIGNAL, weight="bold")

    # --- Column B: ESP32-C3 SuperMini ----------------------------------------
    EY, EB = 420, 650
    rect(B_X, EY, B_W, EB - EY, FILL_BASE)
    text(B_X + 15, ROW_TACH + 2, "ESP32-C3 SuperMini", size=16, anchor="start", weight="bold")
    text(B_X + B_W / 2, 500, "Tasmota: WiFi, MQTT", size=11.5, fill=MUTED)
    text(B_X + B_W / 2, 516, "sets fan speeds from temperature", size=11.5, fill=MUTED)
    text(B_X + B_W / 2, 636, "programs the CH32V203", size=11.5, fill=MUTED)
    text(B_R - 10, ROW_TACH, "tach", size=11.5, anchor="end", fill=WIRE_TACH, weight="bold")
    text(B_R - 10, ROW_PWM, "PWM", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    text(B_X + 10, ROW_5V, "5 V", size=11.5, anchor="start", fill=POWER, weight="bold")
    text(B_X + 10, ROW_I2C, "I2C", size=11.5, anchor="start", fill=SIGNAL, weight="bold")
    text(B_X + 10, ROW_1WIRE, "1-Wire", size=11.5, anchor="start", fill=SIGNAL, weight="bold")

    # ESP32 to CH32V203.
    for x, label, both, colour in ((B_X + 32, "3.3 V", False, POWER), (B_X + 88, "I2C", True, SIGNAL), (B_X + 138, "debug port", False, SIGNAL)):
        wire([(x, EY), (x, CB)], colour, start=both)
        text(x + 8, (EY + CB) / 2, label, size=11.5, anchor="start", fill=colour, weight="bold")

    # --- Key -----------------------------------------------------------------
    KX, KY = 40, 692
    text(KX, KY, "Key", size=13, anchor="start", weight="bold")
    wire([(KX, KY + 28), (KX + 46, KY + 28)], POWER)
    text(KX + 58, KY + 28, "power", size=12, anchor="start")
    wire([(KX, KY + 54), (KX + 46, KY + 54)], SIGNAL)
    text(KX + 58, KY + 54, "signal", size=12, anchor="start")
    rect(KX + 150, KY + 17, 46, 22, FILL_OPT, stroke=OPT_EDGE, width=1.8, rx=5, dash=OPT_DASH)
    text(KX + 208, KY + 28, "voltage section, optional", size=12, anchor="start")
    rect(KX + 150, KY + 43, 46, 22, FILL_BASE, rx=5)
    text(KX + 208, KY + 54, "always fitted", size=12, anchor="start")
    FX = CARD_X
    text(FX, KY, "Fan wire colours (Intel 4-wire standard)", size=13, anchor="start", weight="bold")
    for i, (colour, label) in enumerate(((WIRE_GND, "pin 1, ground: black"), (WIRE_SUPPLY, "pin 2, supply: yellow"), (WIRE_TACH, "pin 3, tach: green"), (WIRE_PWM, "pin 4, PWM: blue"))):
        cx, cy = FX + (i % 2) * 170, KY + 28 + (i // 2) * 26
        swatch(cx, cy, colour)
        text(cx + 20, cy, label, size=12, anchor="start")
    text(FX + 370, KY + 28, "With the voltage section left off, each bypass", size=12, anchor="start", fill=MUTED)
    text(FX + 370, KY + 44, "jumper is closed: 4-pin fans are still controlled", size=12, anchor="start", fill=MUTED)
    text(FX + 370, KY + 60, "by PWM, and 3-pin fans run at full speed.", size=12, anchor="start", fill=MUTED)

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
        f'aria-label="Block diagram of the esp32-to-fans fan controller">\n' + "\n".join(items) + "\n</svg>\n"
    )
    path = OUT / "block-diagram.svg"
    path.write_text(svg)
    print(path)


if __name__ == "__main__":
    main()
