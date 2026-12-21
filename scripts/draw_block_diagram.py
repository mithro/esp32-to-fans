#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Draw the block diagram of the fan controller as
docs/images/block-diagram.svg.

The shared parts are on the left; each of the four fan channels is drawn as
its own unit on the right, fed from five vertical buses.

Plain text output with fixed number formatting, so the drawing regenerates
byte-identically.  Coordinates are in px.
"""

from __future__ import annotations

import pathlib
from xml.sax.saxutils import escape

OUT = pathlib.Path(__file__).resolve().parent.parent / "docs" / "images"
W, H = 1330, 884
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

# Shared blocks: the right edge of the left-hand column, and the five buses.
COL_R = 460
BUS_12V, BUS_BUCK, BUS_SENSE, BUS_PWM, BUS_TACH = 500, 520, 540, 560, 580

# Fan channel cards.
CARD_X, CARD_W, CARD_H, CARD_GAP, CARD_Y0 = 600, 690, 178, 12, 84
ROW_BYPASS, ROW_SUPPLY, ROW_BUCK, ROW_SENSE, ROW_PWM, ROW_TACH = 20, 56, 80, 112, 138, 160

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


def head(x, y, dx, dy, colour):
    """A filled arrowhead with its tip at (x, y), pointing along (dx, dy)."""
    L, HW = 10, 4.5
    bx, by = x - dx * L, y - dy * L
    px, py = -dy * HW, dx * HW
    items.append(f'<path d="M {x:.1f} {y:.1f} L {bx + px:.1f} {by + py:.1f} L {bx - px:.1f} {by - py:.1f} Z" fill="{colour}"/>')


def unit(a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
    return dx / n, dy / n


def wire(pts, colour, end=True, start=False, width=2.0):
    """A polyline through the points, with arrowheads at either end."""
    pts = [tuple(map(float, p)) for p in pts]
    line = list(pts)
    if end:
        dx, dy = unit(pts[-2], pts[-1])
        line[-1] = (pts[-1][0] - dx * 7, pts[-1][1] - dy * 7)
    if start:
        dx, dy = unit(pts[1], pts[0])
        line[0] = (pts[0][0] - dx * 7, pts[0][1] - dy * 7)
    d = " ".join(f"{x:.1f},{y:.1f}" for x, y in line)
    items.append(f'<polyline points="{d}" fill="none" stroke="{colour}" stroke-width="{width:.1f}" stroke-linejoin="round" stroke-linecap="round"/>')
    if end:
        head(*pts[-1], *unit(pts[-2], pts[-1]), colour)
    if start:
        head(*pts[0], *unit(pts[1], pts[0]), colour)


def dot(x, y, colour):
    items.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.0" fill="{colour}"/>')


def card_y(i: int) -> float:
    return CARD_Y0 + i * (CARD_H + CARD_GAP)


def fan_channel(i: int) -> None:
    """One fan channel: buck converter, sensing, bypass, PWM driver, header."""
    x0, y0 = CARD_X, card_y(i)
    rect(x0, y0, CARD_W, CARD_H, FILL_CARD, stroke=MUTED, width=1.4, rx=12)
    text(x0 + 14, y0 + 18, f"Fan {i + 1}", size=15, anchor="start", weight="bold")

    ys, yb, yn, yp, yt = y0 + ROW_SUPPLY, y0 + ROW_BUCK, y0 + ROW_SENSE, y0 + ROW_PWM, y0 + ROW_TACH
    hx = x0 + 540  # left edge of the fan header

    # Fan header.
    rect(hx, y0 + 10, 136, 158, FILL_FAN)
    text(hx + 68, y0 + 27, "Fan header", size=12.5, weight="bold")
    for y, label in ((ys, "2  supply"), (y0 + 100, "1  ground"), (yp, "4  PWM"), (yt, "3  tach")):
        text(hx + 12, y, label, size=12, anchor="start")

    # Supply row: 12 V -> buck -> sense -> header pin 2, with the bypass over it.
    n_in, n_out = x0 + 130, x0 + 505
    wire([(n_in, ys), (n_in, y0 + ROW_BYPASS), (n_out, y0 + ROW_BYPASS), (n_out, ys)], POWER, end=False)
    rect(x0 + 263, y0 + ROW_BYPASS - 11, 110, 22, "#ffffff", stroke=POWER, width=1.4, rx=5)
    text(x0 + 318, y0 + ROW_BYPASS, "bypass jumper", size=11, fill=POWER, weight="bold")
    wire([(BUS_12V, ys), (x0 + 160, ys)], POWER)
    dot(BUS_12V, ys, POWER)
    dot(n_in, ys, POWER)
    box(x0 + 160, y0 + 38, 140, 54, FILL_OPT, "Buck converter", ["P-FET, 68 uH, diode"], title_size=12.5, optional=True, line_size=10.5)
    wire([(x0 + 300, ys), (x0 + 340, ys)], POWER)
    box(x0 + 340, y0 + 38, 130, 36, FILL_OPT, "V and I sense", title_size=12, optional=True)
    wire([(x0 + 470, ys), (hx, ys)], POWER)
    dot(n_out, ys, POWER)

    # Buck PWM in, sense readings out (CH32V203 buses).
    wire([(BUS_BUCK, yb), (x0 + 160, yb)], SIGNAL)
    dot(BUS_BUCK, yb, SIGNAL)
    wire([(x0 + 405, y0 + 74), (x0 + 405, yn), (BUS_SENSE, yn)], SIGNAL, end=False)
    dot(BUS_SENSE, yn, SIGNAL)

    # Pin-4 PWM out and tach in (ESP32 buses).
    wire([(BUS_PWM, yp), (x0 + 340, yp)], SIGNAL)
    dot(BUS_PWM, yp, SIGNAL)
    box(x0 + 340, yp - 12, 130, 24, FILL_BASE, "2N7002 driver", title_size=11.5)
    wire([(x0 + 470, yp), (hx, yp)], SIGNAL)
    wire([(hx, yt), (BUS_TACH, yt)], SIGNAL, end=False)
    dot(BUS_TACH, yt, SIGNAL)

    # What each line is, just inside the card's left edge.
    for y, label, colour in ((ys, "12 V", POWER), (yb, "buck PWM", SIGNAL), (yn, "V, I readings", SIGNAL), (yp, "PWM 25 kHz", SIGNAL), (yt, "tach", SIGNAL)):
        text(x0 + 12, y - 9, label, size=10.5, anchor="start", fill=colour, weight="bold")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rect(0, 0, W, H, "#ffffff", stroke="none", width=0, rx=0)

    text(40, 34, "esp32-to-fans: four-channel 12 V fan controller", size=22, anchor="start", weight="bold")
    text(40, 59, "Block diagram. The shared parts are on the left; each fan has its own channel on the right.", size=13, anchor="start", fill=MUTED)

    first, last = card_y(0), card_y(3)

    # --- Power input and the 12 V bus --------------------------------------
    RAIL_Y = 115
    box(40, 80, 150, 70, FILL_POWER, "12 V barrel jack", ["5.5 x 2.1 mm, centre +"])
    box(230, 80, 230, 70, FILL_POWER, "Input protection", ["fuse, reverse-polarity FET,", "TVS, bulk capacitor"])
    wire([(190, RAIL_Y), (230, RAIL_Y)], POWER)
    wire([(COL_R, RAIL_Y), (BUS_12V, RAIL_Y), (BUS_12V, last + ROW_SUPPLY)], POWER, end=False, width=3.0)

    # --- CH32V203 and its two buses -----------------------------------------
    CY, CH = 220, 180
    BUCK_Y, SENSE_Y = 290, 312
    rect(230, CY, 230, CH, FILL_OPT, stroke=OPT_EDGE, width=1.8, dash=OPT_DASH)
    text(345, CY + 24, "CH32V203", size=16, weight="bold")
    text(345, CY + 43, "RISC-V microcontroller", size=11.5, fill=MUTED)
    text(345, CY + 126, "closes each fan's voltage loop,", size=11.5, fill=MUTED)
    text(345, CY + 142, "trips on a short, flags a missing", size=11.5, fill=MUTED)
    text(345, CY + 158, "fan and a sagging supply", size=11.5, fill=MUTED)
    text(COL_R - 10, BUCK_Y, "buck PWM", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    text(COL_R - 10, SENSE_Y, "V, I readings", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    wire([(COL_R, BUCK_Y), (BUS_BUCK, BUCK_Y)], SIGNAL, end=False)
    wire([(BUS_BUCK, first + ROW_BUCK), (BUS_BUCK, last + ROW_BUCK)], SIGNAL, end=False, width=3.0)
    dot(BUS_BUCK, BUCK_Y, SIGNAL)
    wire([(BUS_SENSE, SENSE_Y), (COL_R, SENSE_Y)], SIGNAL)
    wire([(BUS_SENSE, first + ROW_SENSE), (BUS_SENSE, last + ROW_SENSE)], SIGNAL, end=False, width=3.0)
    dot(BUS_SENSE, SENSE_Y, SIGNAL)

    # --- ESP32-C3 SuperMini and its two buses -------------------------------
    EY, EH = 500, 260
    PWM_Y, TACH_Y = 660, 685
    REG_Y, I2C_Y, OW_Y = 560, 645, 720
    rect(230, EY, 230, EH, FILL_BASE)
    text(345, EY + 24, "ESP32-C3 SuperMini", size=16, weight="bold")
    text(345, EY + 43, "Tasmota: WiFi, MQTT", size=11.5, fill=MUTED)
    text(345, EY + 96, "sets fan speeds", size=11.5, fill=MUTED)
    text(345, EY + 112, "from temperature", size=11.5, fill=MUTED)
    text(345, EY + 243, "programs the CH32V203", size=11.5, fill=MUTED)
    text(COL_R - 10, PWM_Y, "PWM", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    text(COL_R - 10, TACH_Y, "tach", size=11.5, anchor="end", fill=SIGNAL, weight="bold")
    wire([(COL_R, PWM_Y), (BUS_PWM, PWM_Y)], SIGNAL, end=False)
    wire([(BUS_PWM, first + ROW_PWM), (BUS_PWM, last + ROW_PWM)], SIGNAL, end=False, width=3.0)
    dot(BUS_PWM, PWM_Y, SIGNAL)
    wire([(BUS_TACH, TACH_Y), (COL_R, TACH_Y)], SIGNAL)
    wire([(BUS_TACH, first + ROW_TACH), (BUS_TACH, last + ROW_TACH)], SIGNAL, end=False, width=3.0)
    dot(BUS_TACH, TACH_Y, SIGNAL)

    # ESP32 to CH32V203.
    for x, label, both, colour in ((262, "3.3 V", False, POWER), (318, "I2C", True, SIGNAL), (368, "debug port", False, SIGNAL)):
        wire([(x, EY), (x, CY + CH)], colour, start=both)
        text(x + 8, (EY + CY + CH) / 2, label, size=11.5, anchor="start", fill=colour, weight="bold")

    # --- Left of the ESP32: 5 V and the sensor headers ---------------------
    box(40, REG_Y - 30, 150, 60, FILL_POWER, "5 V regulator", ["L78M05, then a diode"])
    wire([(245, 150), (245, 180), (210, 180), (210, 505), (115, 505), (115, REG_Y - 30)], POWER)
    wire([(190, REG_Y), (230, REG_Y)], POWER)
    text(240, REG_Y, "5 V", size=11.5, anchor="start", fill=POWER, weight="bold")

    box(40, I2C_Y - 25, 150, 50, FILL_BASE, "I2C sensor header", ["3V3, GND, SDA, SCL"], title_size=12.5)
    wire([(190, I2C_Y), (230, I2C_Y)], SIGNAL, start=True)
    text(240, I2C_Y, "I2C", size=11.5, anchor="start", fill=SIGNAL, weight="bold")

    box(40, OW_Y - 25, 150, 50, FILL_BASE, "1-Wire sensor header", ["3V3, DQ, GND"], title_size=12.5)
    wire([(190, OW_Y), (230, OW_Y)], SIGNAL, start=True)
    text(240, OW_Y, "1-Wire", size=11.5, anchor="start", fill=SIGNAL, weight="bold")

    # --- The four fan channels ----------------------------------------------
    for i in range(4):
        fan_channel(i)

    # --- Key ----------------------------------------------------------------
    KX, KY = 40, 222
    text(KX, KY, "Key", size=13, anchor="start", weight="bold")
    wire([(KX, KY + 26), (KX + 46, KY + 26)], POWER)
    text(KX + 58, KY + 26, "power", size=12, anchor="start")
    wire([(KX, KY + 50), (KX + 46, KY + 50)], SIGNAL)
    text(KX + 58, KY + 50, "signal", size=12, anchor="start")
    wire([(KX + 23, KY + 66), (KX + 23, KY + 88)], SIGNAL, end=False, width=3.0)
    text(KX + 58, KY + 77, "one line per fan", size=12, anchor="start")
    rect(KX, KY + 102, 46, 22, FILL_OPT, stroke=OPT_EDGE, width=1.8, rx=5, dash=OPT_DASH)
    text(KX + 58, KY + 113, "voltage section,", size=12, anchor="start")
    text(KX + 58, KY + 128, "optional", size=12, anchor="start")
    rect(KX, KY + 146, 46, 22, FILL_BASE, rx=5)
    text(KX + 58, KY + 157, "always fitted", size=12, anchor="start")

    text(40, H - 22, "With the voltage section left off, each bypass jumper is closed: 4-pin fans are still controlled by PWM, and 3-pin fans run at full speed.", size=12.5, anchor="start", fill=MUTED)

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
        f'aria-label="Block diagram of the esp32-to-fans fan controller">\n' + "\n".join(items) + "\n</svg>\n"
    )
    path = OUT / "block-diagram.svg"
    path.write_text(svg)
    print(path)


if __name__ == "__main__":
    main()
