"""Minimal KiCad 10 schematic generator used by generate_schematic.py.

Adapted from scripts/kicadgen.py in mithro/esp32-to-433mhz.  Everything is
emitted as S-expression / JSON text with UUIDs derived from stable names, so
re-running the generator produces byte-identical files.

Model:

* ``Symbol`` - a schematic symbol: either one embedded from the stock KiCad
  libraries (``stock``) or a plain box drawn here (``box_symbol``).
* ``Part`` - a placed symbol with a reference, value, footprint and the net
  each pin is meant to be on.  Those nets are the design's intent; the
  drawing (wires, labels, power symbols) has to realise them, and
  verify_schematic.py compares the two.
* ``Sheet`` - one schematic page: parts, wires, labels, power symbols, notes.
* ``Project`` - a root sheet plus sub-sheets, each used one or more times.  A
  sub-sheet used several times has ``{n}`` in its references and net names.

All positions given to a ``Sheet`` are in grid units of 2.54 mm.
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import textwrap
import uuid
from dataclasses import dataclass, field

NS = uuid.UUID("5d0c7c1e-6f0a-4b6e-9a53-0e6f1b7d2c41")
# The KiCad release the files are generated with and checked by.  The symbols
# are copied from its stock libraries, so another release may regenerate the
# files differently; scripts/in_kicad.py runs a command inside this release.
KICAD_VERSION = "10.0.9"
KICAD_SHARE = pathlib.Path("/usr/share/kicad")
# Title-block revision: a KiCad text variable defined from `git describe` when
# the schematic is checked or exported, so the committed files never change.
REV = "${GIT_DESCRIBE}"
G = 2.54
CHAR = 1.25  # advance of one character at the 1.27 mm text size, on the generous side
Point = tuple[float, float]
Box = tuple[float, float, float, float, str]


def require_kicad() -> None:
    """Stop unless the kicad-cli on the path is the pinned release, installed
    where its stock libraries (KICAD_SHARE) belong to it."""
    cli = shutil.which("kicad-cli")
    found = subprocess.run([cli, "version"], capture_output=True, text=True).stdout.strip() if cli else "none"
    if found != KICAD_VERSION or pathlib.Path(cli).parent != pathlib.Path("/usr/bin"):
        raise SystemExit(f"KiCad {KICAD_VERSION} is needed, found {found}.  Run this through scripts/in_kicad.py, e.g.\n    uv run scripts/in_kicad.py python3 {' '.join(sys.argv)}")


def uid(key: str) -> str:
    return str(uuid.uuid5(NS, key))


def fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def q(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


# --------------------------------------------------------------------------
# Symbols
# --------------------------------------------------------------------------
@dataclass
class Pin:
    number: str
    name: str
    x: float  # in the symbol's own frame, y up
    y: float
    angle: float  # direction from the connection point towards the body
    length: float = 2.54


@dataclass
class Symbol:
    lib: str
    name: str
    text: str  # the lib_symbols entry
    pins: list[Pin]

    @property
    def lib_id(self) -> str:
        return f"{self.lib}:{self.name}"

    def pin(self, key: str) -> list[Pin]:
        """The pins with this number or, failing that, this name."""
        by_number = [p for p in self.pins if p.number == key]
        return by_number or [p for p in self.pins if p.name == key]


_PIN_RE = re.compile(
    r'\(pin\s+\w+\s+\w+\s*\n\s*\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)\s*\n\s*\(length\s+([-\d.]+)\)'
    r'(?:\s*\(hide yes\))?\s*\(name\s+"([^"]*)"[\s\S]*?\(number\s+"([^"]+)"'
)
_stock_cache: dict[str, Symbol] = {}


def stock(lib_id: str) -> Symbol:
    """A symbol embedded from the stock KiCad libraries, e.g. "Device:R"."""
    if lib_id in _stock_cache:
        return _stock_cache[lib_id]
    lib, name = lib_id.split(":")
    txt = (KICAD_SHARE / "symbols" / f"{lib}.kicad_sym").read_text()
    i = txt.index(f'\t(symbol "{name}"\n') + 1
    depth = 0
    for j in range(i, len(txt)):
        if txt[j] == "(":
            depth += 1
        elif txt[j] == ")":
            depth -= 1
            if depth == 0:
                break
    body = txt[i : j + 1]
    if "(extends " in body:
        raise ValueError(f"{lib_id} extends another symbol; not supported")
    if f'(symbol "{name}_2_' in body:
        raise ValueError(f"{lib_id} has more than one unit; not supported")
    pins = [Pin(m.group(6), m.group(5), float(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))) for m in _PIN_RE.finditer(body)]
    body = body.replace(f'(symbol "{name}"', f'(symbol "{lib}:{name}"', 1)
    _stock_cache[lib_id] = Symbol(lib, name, textwrap.indent(textwrap.dedent(body), "\t\t"), pins)
    return _stock_cache[lib_id]


def _effects(size: float = 1.27, extra: str = "") -> str:
    return f"(effects (font (size {fmt(size)} {fmt(size)})){extra})"


def box_symbol(lib: str, name: str, ref_prefix: str, left: list[tuple[str, str, str]], right: list[tuple[str, str, str]], width: float = 25.4, description: str = "") -> Symbol:
    """A plain rectangular symbol.  ``left`` and ``right`` list the pins from
    the top down as (number, name, electrical type); a name of "" leaves a
    gap.  Pins sit on a 2.54 mm pitch."""
    rows = max(len(left), len(right))
    top = (rows // 2) * 2.54
    half_w = width / 2
    pins: list[Pin] = []
    pin_text = []
    for side, entries in (("L", left), ("R", right)):
        for i, (number, pname, etype) in enumerate(entries):
            if not pname:
                continue
            y = top - i * 2.54
            x, angle = (-half_w - 2.54, 0) if side == "L" else (half_w + 2.54, 180)
            pins.append(Pin(number, pname, x, y, angle))
            pin_text.append(
                f'(pin {etype} line (at {fmt(x)} {fmt(y)} {angle}) (length 2.54)\n'
                f'\t(name "{pname}" {_effects()})\n'
                f'\t(number "{number}" {_effects()})\n)'
            )
    y0, y1 = top + 2.54, top - (rows - 1) * 2.54 - 2.54
    props = "\n".join(
        f'(property "{k}" "{v}" (at {fmt(px)} {fmt(py)} 0) {_effects(extra=hide)})'
        for k, v, px, py, hide in (
            ("Reference", ref_prefix, -half_w, y0 + 1.27, " (justify left)"),
            ("Value", name, -half_w, y1 - 1.27, " (justify left)"),
            ("Footprint", "", 0, 0, " (hide yes)"),
            ("Datasheet", "~", 0, 0, " (hide yes)"),
            ("Description", description, 0, 0, " (hide yes)"),
        )
    )
    body = (
        f'(symbol "{lib}:{name}"\n'
        f'\t(exclude_from_sim no)\n\t(in_bom yes)\n\t(on_board yes)\n'
        + textwrap.indent(props, "\t") + "\n"
        f'\t(symbol "{name}_0_1"\n'
        f'\t\t(rectangle (start {fmt(-half_w)} {fmt(y0)}) (end {fmt(half_w)} {fmt(y1)})\n'
        f'\t\t\t(stroke (width 0.254) (type default)) (fill (type background)))\n\t)\n'
        f'\t(symbol "{name}_1_1"\n' + textwrap.indent("\n".join(pin_text), "\t\t") + "\n\t)\n"
        f'\t(embedded_fonts no)\n)'
    )
    return Symbol(lib, name, textwrap.indent(body, "\t\t"), pins)


# --------------------------------------------------------------------------
# Parts
# --------------------------------------------------------------------------
@dataclass
class Part:
    ref: str  # may contain {n} on a sheet that is used several times
    symbol: Symbol
    value: str
    at: Point  # mm
    nets: dict[str, str | None]  # pin number or name -> intended net (may contain {n}); None = left open
    footprint: str = ""
    lcsc: str = ""
    rot: int = 0  # 0, 90, 180 or 270, counter-clockwise
    mirror: bool = False  # flipped left to right, after rotating
    description: str = ""
    # Where the reference and value texts go, relative to the part, in mm:
    # (dx, dy, justify) with justify "left", "right" or "".  None lets the
    # generator choose for a two-pin part.
    ref_at: tuple[float, float, str] | None = None
    val_at: tuple[float, float, str] | None = None
    power: bool = False  # a power symbol or flag: no reference shown
    in_bom: bool = True

    def pin_xy(self, pin: Pin) -> tuple[float, float, int]:
        """Sheet position (mm) of a pin's connection point, and the angle
        from it towards the symbol body."""
        px, py, a = {
            0: (pin.x, pin.y, pin.angle),
            90: (-pin.y, pin.x, pin.angle + 90),
            180: (-pin.x, -pin.y, pin.angle + 180),
            270: (pin.y, -pin.x, pin.angle + 270),
        }[self.rot]
        if self.mirror:
            px, a = -px, 180 - a
        return round(self.at[0] + px, 4), round(self.at[1] - py, 4), int(a) % 360

    def body_box(self) -> tuple[float, float, float, float]:
        """Roughly where the symbol's body is: the box around the inner ends
        of its pins."""
        if not self.symbol.pins:
            return self.at[0] - 2.5, self.at[1] - 2.5, self.at[0] + 2.5, self.at[1] + 2.5
        pts = []
        for p in self.symbol.pins:
            x, y, a = self.pin_xy(p)
            dx, dy = {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}[a]
            pts.append((x + dx * p.length, y + dy * p.length))
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        pad = 1.0
        return min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad


POWER_SYMBOLS = {"GND": "power:GND", "+12V": "power:+12V", "+5V": "power:+5V", "+3V3": "power:+3V3", "+3V3A": "power:+3.3VA"}


def _hits(a: Point, b: Point, box: tuple[float, float, float, float], shrink: float) -> bool:
    """Whether the horizontal or vertical segment a-b enters the box."""
    x0, y0, x1, y1 = box[0] + shrink, box[1] + shrink, box[2] - shrink, box[3] - shrink
    return max(min(a[0], b[0]), x0) <= min(max(a[0], b[0]), x1) and max(min(a[1], b[1]), y0) <= min(max(a[1], b[1]), y1)


def _strictly_inside(pt: Point, a: Point, b: Point) -> bool:
    if a[0] == b[0] == pt[0]:
        return min(a[1], b[1]) < pt[1] < max(a[1], b[1])
    if a[1] == b[1] == pt[1]:
        return min(a[0], b[0]) < pt[0] < max(a[0], b[0])
    return False


# --------------------------------------------------------------------------
# A sheet
# --------------------------------------------------------------------------
@dataclass
class Sheet:
    name: str  # also the file name stem, except for the root
    title: str
    paper: str = "A4"
    ref_block: str = "0"  # used in the references of its power symbols; may contain {n}
    origin: Point = (0, 0)  # added to every position, to move the whole drawing on the page
    parts: list[Part] = field(default_factory=list)
    segments: list[tuple[Point, Point]] = field(default_factory=list)
    labels: list[tuple[str, str, float, float, int, str]] = field(default_factory=list)  # kind, name, x, y, rot, shape
    notes: list[str] = field(default_factory=list)
    boxes: list[Box] = field(default_factory=list)  # text boxes, for the overlap check
    uses: list["Use"] = field(default_factory=list)  # sub-sheets placed on this sheet

    # -- placing things (grid units in, mm stored) ---------------------------
    def _mm(self, at: Point) -> Point:
        return (round((at[0] + self.origin[0]) * G, 4), round((at[1] + self.origin[1]) * G, 4))

    def add(self, ref: str, symbol: Symbol, value: str, at: Point, nets: dict[str, str | None], footprint: str = "", lcsc: str = "", rot: int = 0, mirror: bool = False, description: str = "", ref_at=None, val_at=None, in_bom: bool = True) -> Part:
        if any(p.ref == ref for p in self.parts):
            raise ValueError(f"duplicate reference {ref}")
        part = Part(ref, symbol, value, self._mm(at), nets, footprint, lcsc, rot, mirror, description, ref_at, val_at, in_bom=in_bom)
        for key in nets:
            if not symbol.pin(key):
                raise ValueError(f"{ref}: no pin {key!r} on {symbol.lib_id}")
        missing = sorted({p.number for p in symbol.pins} - {p.number for key in nets for p in symbol.pin(key)})
        if missing:
            raise ValueError(f"{ref}: pins {missing} have no net; use None for a pin left open")
        self.parts.append(part)
        return part

    def P(self, part: Part, key: str) -> Point:
        """Grid position of a pin's connection point."""
        pins = part.symbol.pin(key)
        if not pins:
            raise ValueError(f"{part.ref}: no pin {key!r}")
        x, y, _ = part.pin_xy(pins[0])
        return (round(x / G - self.origin[0], 4), round(y / G - self.origin[1], 4))

    def pins(self, part: Part, key: str) -> list[Point]:
        """Grid positions of every pin with this number or name, sorted."""
        return sorted({(round(x / G - self.origin[0], 4), round(y / G - self.origin[1], 4)) for x, y, _ in (part.pin_xy(p) for p in part.symbol.pin(key))})

    def wire(self, *pts: Point) -> None:
        """Wire through the points; every leg must be horizontal or vertical."""
        for a, b in zip(pts, pts[1:]):
            if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
                continue
            if abs(a[0] - b[0]) > 1e-6 and abs(a[1] - b[1]) > 1e-6:
                raise ValueError(f"{self.name}: wire leg {a} -> {b} is neither horizontal nor vertical")
            self.segments.append((self._mm(a), self._mm(b)))

    def label(self, name: str, at: Point, rot: int = 0) -> None:
        """A net label; the text runs right from the point (rot 0) or left
        (rot 180)."""
        x, y = self._mm(at)
        self.labels.append(("label", name, x, y, rot, ""))
        w = len(name) * CHAR
        self.boxes.append((x, y - 1.7, x + w, y - 0.1, f"label {name}") if rot == 0 else (x - w, y - 1.7, x, y - 0.1, f"label {name}"))

    def port(self, name: str, at: Point, shape: str, rot: int = 0) -> None:
        """A hierarchical label: a connection to the sheet above."""
        x, y = self._mm(at)
        self.labels.append(("hierarchical_label", name, x, y, rot, shape))
        w = len(name) * CHAR + 2.6
        self.boxes.append((x, y - 0.9, x + w, y + 0.9, f"port {name}") if rot == 0 else (x - w, y - 0.9, x, y + 0.9, f"port {name}"))

    def _power_part(self, prefix: str, lib_id: str, value: str, net: str, at: Point) -> Part:
        n = sum(1 for p in self.parts if p.power) + 1
        part = Part(f"#{prefix}{self.ref_block}{n:02d}", stock(lib_id), value, self._mm(at), {"1": net}, power=True)
        self.parts.append(part)
        return part

    def power(self, net: str, at: Point) -> Part:
        """A power symbol.  Supply rails point up from the point, GND down."""
        part = self._power_part("PWR", POWER_SYMBOLS[net], net, net, at)
        x, y = part.at
        w = max(len(net) * CHAR, 3.0)
        self.boxes.append((x - 1.6, y + 0.1, x + 1.6, y + 4.6, f"power {net}") if net == "GND" else (x - w / 2, y - 5.0, x + w / 2, y - 0.1, f"power {net}"))
        return part

    def flag(self, net: str, at: Point) -> Part:
        """A PWR_FLAG: tells the rules check this net is a supply."""
        part = self._power_part("FLG", "power:PWR_FLAG", "PWR_FLAG", net, at)
        x, y = part.at
        self.boxes.append((x - 4.6, y - 5.2, x + 4.6, y - 0.1, "PWR_FLAG"))
        return part

    def text(self, s: str, at: Point, size: float = 1.27, bold: bool = False) -> None:
        x, y = self._mm(at)
        b = " (bold yes)" if bold else ""
        key = f"{self.name}:text:{len(self.notes)}"
        self.notes.append(
            f'\t(text "{q(s)}"\n\t\t(exclude_from_sim no)\n\t\t(at {fmt(x)} {fmt(y)} 0)\n'
            f'\t\t(effects (font (size {fmt(size)} {fmt(size)}){b}) (justify left bottom))\n'
            f'\t\t(uuid "{uid(key)}")\n\t)\n'
        )
        self.boxes.append((x, y - size * 1.4, x + len(s) * CHAR * size / 1.27, y, f"text {s[:24]!r}"))

    def frame(self, a: Point, b: Point) -> None:
        """A dashed box around a group of parts."""
        key = f"{self.name}:frame:{len(self.notes)}"
        (x0, y0), (x1, y1) = self._mm(a), self._mm(b)
        self.notes.append(
            f'\t(rectangle\n\t\t(start {fmt(x0)} {fmt(y0)})\n\t\t(end {fmt(x1)} {fmt(y1)})\n'
            f'\t\t(stroke (width 0.2) (type dash))\n\t\t(fill (type none))\n\t\t(uuid "{uid(key)}")\n\t)\n'
        )

    def use(self, sheet: "Sheet", label: str, n: int | None, at: Point, size: Point, pins: list[tuple[str, str, str, float]]) -> "Use":
        u = Use(sheet, label, n, at, size, pins)
        self.uses.append(u)
        self.boxes.append((at[0] * G, at[1] * G - 2.4, at[0] * G + len(label) * CHAR, at[1] * G - 0.6, f"sheet name {label}"))
        return u

    # -- derived geometry ----------------------------------------------------
    def junctions(self) -> list[Point]:
        """Points where three or more wire ends and pins meet, or where a
        wire end or pin lands part-way along another wire."""
        ends: dict[Point, int] = {}
        for a, b in self.segments:
            ends[a] = ends.get(a, 0) + 1
            ends[b] = ends.get(b, 0) + 1
        pins = {part.pin_xy(pin)[:2] for part in self.parts for pin in part.symbol.pins}
        out = set()
        for pt in set(ends) | pins:
            meeting = ends.get(pt, 0) + (1 if pt in pins else 0)
            inside = any(_strictly_inside(pt, a, b) for a, b in self.segments)
            if (inside and meeting) or meeting >= 3:
                out.add(pt)
        return sorted(out)

    def field_place(self, part: Part) -> tuple[tuple[float, float, str], tuple[float, float, str], int]:
        """Positions (mm, absolute) and justification of the reference and
        value texts, and the angle to store for them."""
        x, y = part.at
        ends = [part.pin_xy(p)[:2] for p in part.symbol.pins]
        ref, val = part.ref_at, part.val_at
        if ref is None or val is None:
            if part.power:
                auto_ref, auto_val = (0, 0, ""), (0, 0, "")
            elif len(ends) == 2 and ends[0][0] == ends[1][0]:  # upright
                auto_ref, auto_val = (2.8, -1.4, "left"), (2.8, 1.4, "left")
            elif len(ends) == 2 and ends[0][1] == ends[1][1]:  # on its side
                auto_ref, auto_val = (0, -2.7, ""), (0, 2.7, "")
            else:
                raise ValueError(f"{part.ref}: give ref_at and val_at")
            ref, val = ref or auto_ref, val or auto_val
        angle = 90 if part.rot in (90, 270) else 0
        return (x + ref[0], y + ref[1], ref[2]), (x + val[0], y + val[1], val[2]), angle

    # -- checks --------------------------------------------------------------
    def all_boxes(self, n: int | None) -> list[Box]:
        boxes = list(self.boxes)
        for part in self.parts:
            if part.power:
                continue
            ref, val, _ = self.field_place(part)
            for (tx, ty, just), s, what in ((ref, part.ref.format(n=n), "reference"), (val, part.value, "value")):
                w = len(s) * CHAR
                x0 = tx if just == "left" else tx - w if just == "right" else tx - w / 2
                boxes.append((x0, ty - 0.85, x0 + w, ty + 0.85, f"{what} {s}"))
        return boxes

    def overlaps(self, n: int | None = None) -> list[str]:
        """Texts that overlap each other, a symbol body or a wire; and wires
        that run through a symbol body."""
        problems = set()
        boxes = self.all_boxes(n)
        bodies = [(p.body_box(), p.ref.format(n=n)) for p in self.parts if not p.power]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1 :]:
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                    problems.add(f"{self.name}: {a[4]} overlaps {b[4]}")
            for box, ref in bodies:
                if a[0] < box[2] and box[0] < a[2] and a[1] < box[3] and box[1] < a[3]:
                    problems.add(f"{self.name}: {a[4]} overlaps the body of {ref}")
            for p, r in self.segments:
                if _hits(p, r, a[:4], 0.15):
                    problems.add(f"{self.name}: a wire crosses {a[4]}")
        for box, ref in bodies:
            for p, r in self.segments:
                if _hits(p, r, box, 0.4):
                    problems.add(f"{self.name}: a wire crosses the body of {ref}")
        return sorted(problems)


@dataclass
class Use:
    """A sub-sheet placed on a parent sheet."""

    sheet: Sheet
    label: str  # the name shown on the sheet symbol
    n: int | None  # fills {n} in the sub-sheet's references and nets
    at: Point  # grid
    size: Point  # grid
    pins: list[tuple[str, str, str, float]]  # name, shape, "L" or "R", offset down from the top (grid)

    def pin_at(self, name: str) -> Point:
        for pname, _, side, off in self.pins:
            if pname == name:
                return (self.at[0] + (self.size[0] if side == "R" else 0), self.at[1] + off)
        raise KeyError(name)


# --------------------------------------------------------------------------
# The project
# --------------------------------------------------------------------------
@dataclass
class Project:
    name: str
    root: Sheet
    comment: str

    def sheets(self) -> list[tuple[Sheet, list[tuple[str, int | None]]]]:
        """Every sheet with the (path, n) of each of its uses; root first."""
        root_uuid = uid("sheet:root")
        out: list[tuple[Sheet, list[tuple[str, int | None]]]] = [(self.root, [(f"/{root_uuid}", None)])]
        for use in self.root.uses:
            path = f"/{root_uuid}/{uid(f'use:{use.label}')}"
            for sheet, paths in out:
                if sheet is use.sheet:
                    paths.append((path, use.n))
                    break
            else:
                out.append((use.sheet, [(path, use.n)]))
        return out

    def netlist(self) -> dict[str, set[tuple[str, str]]]:
        """The intended netlist: {net: {(reference, pin number)}}."""
        nets: dict[str, set[tuple[str, str]]] = {}
        for sheet, paths in self.sheets():
            for _, n in paths:
                for part in sheet.parts:
                    if part.power:
                        continue
                    for key, net in part.nets.items():
                        if net is None:
                            continue
                        for p in part.symbol.pin(key):
                            nets.setdefault(net.format(n=n), set()).add((part.ref.format(n=n), p.number))
        return nets

    def references(self) -> list[str]:
        return sorted(part.ref.format(n=n) for sheet, paths in self.sheets() for _, n in paths for part in sheet.parts if not part.power)

    def overlaps(self) -> list[str]:
        return [p for sheet, paths in self.sheets() for p in sheet.overlaps(paths[0][1])]

    # -- output --------------------------------------------------------------
    def _symbol(self, sheet: Sheet, part: Part, paths: list[tuple[str, int | None]]) -> str:
        x, y = part.at
        ref, val, angle = sheet.field_place(part)
        first = part.ref.format(n=paths[0][1])

        def prop(k, v, px, py, extra):
            return f'\t\t(property "{k}" "{q(v)}"\n\t\t\t(at {fmt(px)} {fmt(py)} {angle})\n\t\t\t{_effects(1.27, extra)}\n\t\t)\n'

        hide = " (hide yes)"
        just = lambda j: f" (justify {j})" if j else ""  # noqa: E731
        text = prop("Reference", first, ref[0], ref[1], hide if part.power else just(ref[2]))
        if part.power:
            # Keep the library's own placement of a power symbol's net name.
            vp = re.search(r'\(property "Value"[^\n]*\n\s*\(at ([-\d.]+) ([-\d.]+)', part.symbol.text)
            text += prop("Value", part.value, x + float(vp.group(1)), y - float(vp.group(2)), "")
        else:
            text += prop("Value", part.value, val[0], val[1], just(val[2]))
        text += prop("Footprint", part.footprint, x, y, hide) + prop("Datasheet", "~", x, y, hide) + prop("Description", part.description, x, y, hide)
        if part.lcsc:
            text += prop("LCSC", part.lcsc, x, y, hide)
        pins = "".join(f'\t\t(pin "{p.number}"\n\t\t\t(uuid "{uid(f"{sheet.name}:{part.ref}:pin{p.number}:{i}")}")\n\t\t)\n' for i, p in enumerate(part.symbol.pins))
        inst = "".join(f'\t\t\t\t(path "{path}"\n\t\t\t\t\t(reference "{part.ref.format(n=n)}")\n\t\t\t\t\t(unit 1)\n\t\t\t\t)\n' for path, n in paths)
        mirror = "\t\t(mirror y)\n" if part.mirror else ""
        return (
            f'\t(symbol\n\t\t(lib_id "{part.symbol.lib_id}")\n\t\t(at {fmt(x)} {fmt(y)} {part.rot})\n{mirror}\t\t(unit 1)\n'
            f'\t\t(exclude_from_sim no)\n\t\t(in_bom {"yes" if part.in_bom else "no"})\n\t\t(on_board yes)\n\t\t(dnp no)\n'
            f'\t\t(uuid "{uid(f"{sheet.name}:symbol:{part.ref}")}")\n'
            + text + pins +
            f'\t\t(instances\n\t\t\t(project "{self.name}"\n{inst}\t\t\t)\n\t\t)\n\t)\n'
        )

    def _use(self, use: Use, page: int) -> str:
        x, y, w, h = use.at[0] * G, use.at[1] * G, use.size[0] * G, use.size[1] * G
        pins = ""
        for name, shape, side, _ in use.pins:
            px, py = use.pin_at(name)
            angle, just = (180, "left") if side == "L" else (0, "right")
            pins += (
                f'\t\t(pin "{name}" {shape}\n\t\t\t(at {fmt(px * G)} {fmt(py * G)} {angle})\n'
                f'\t\t\t(uuid "{uid(f"use:{use.label}:pin:{name}")}")\n\t\t\t{_effects(1.27, f" (justify {just})")}\n\t\t)\n'
            )
        return (
            f'\t(sheet\n\t\t(at {fmt(x)} {fmt(y)})\n\t\t(size {fmt(w)} {fmt(h)})\n'
            f'\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n\t\t(dnp no)\n'
            f'\t\t(stroke (width 0.1524) (type solid))\n\t\t(fill (color 255 255 194 1.0000))\n'
            f'\t\t(uuid "{uid(f"use:{use.label}")}")\n'
            f'\t\t(property "Sheetname" "{q(use.label)}"\n\t\t\t(at {fmt(x)} {fmt(y - 0.7)} 0)\n\t\t\t{_effects(1.27, " (justify left bottom)")}\n\t\t)\n'
            f'\t\t(property "Sheetfile" "{use.sheet.name}.kicad_sch"\n\t\t\t(at {fmt(x)} {fmt(y + h + 0.7)} 0)\n\t\t\t{_effects(1.27, " (justify left top)")}\n\t\t)\n'
            + pins +
            f'\t\t(instances\n\t\t\t(project "{self.name}"\n\t\t\t\t(path "/{uid("sheet:root")}"\n\t\t\t\t\t(page "{page}")\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n'
        )

    def sheet_text(self, sheet: Sheet, paths: list[tuple[str, int | None]]) -> str:
        is_root = sheet is self.root
        sheet_uuid = uid("sheet:root") if is_root else uid(f"sheet:{sheet.name}")
        lib_symbols: dict[str, str] = {}
        body: list[str] = []
        for part in sheet.parts:
            lib_symbols.setdefault(part.symbol.lib_id, part.symbol.text)
            body.append(self._symbol(sheet, part, paths))
            for key, net in part.nets.items():
                if net is None:
                    for p in part.symbol.pin(key):
                        x, y, _ = part.pin_xy(p)
                        body.append(f'\t(no_connect\n\t\t(at {fmt(x)} {fmt(y)})\n\t\t(uuid "{uid(f"{sheet.name}:nc:{part.ref}:{p.number}")}")\n\t)\n')
        for x, y in sheet.junctions():
            body.append(f'\t(junction\n\t\t(at {fmt(x)} {fmt(y)})\n\t\t(diameter 0)\n\t\t(color 0 0 0 0)\n\t\t(uuid "{uid(f"{sheet.name}:junction:{fmt(x)}:{fmt(y)}")}")\n\t)\n')
        for i, (a, b) in enumerate(sheet.segments):
            body.append(
                f'\t(wire\n\t\t(pts\n\t\t\t(xy {fmt(a[0])} {fmt(a[1])}) (xy {fmt(b[0])} {fmt(b[1])})\n\t\t)\n'
                f'\t\t(stroke (width 0) (type default))\n\t\t(uuid "{uid(f"{sheet.name}:wire:{i}")}")\n\t)\n'
            )
        for i, (kind, name, x, y, rot, shape) in enumerate(sheet.labels):
            just = "left" if rot == 0 else "right"
            if kind == "label":
                body.append(f'\t(label "{name}"\n\t\t(at {fmt(x)} {fmt(y)} {rot})\n\t\t{_effects(1.27, f" (justify {just} bottom)")}\n\t\t(uuid "{uid(f"{sheet.name}:label:{i}")}")\n\t)\n')
            else:
                body.append(f'\t(hierarchical_label "{name}"\n\t\t(shape {shape})\n\t\t(at {fmt(x)} {fmt(y)} {rot})\n\t\t{_effects(1.27, f" (justify {just})")}\n\t\t(uuid "{uid(f"{sheet.name}:port:{i}")}")\n\t)\n')
        uses = "".join(self._use(use, page) for page, use in enumerate(sheet.uses, start=2))
        instances = '\t(sheet_instances\n\t\t(path "/"\n\t\t\t(page "1")\n\t\t)\n\t)\n' if is_root else ""
        return (
            f'(kicad_sch\n\t(version 20260306)\n\t(generator "kicadsch.py")\n\t(generator_version "10.0")\n'
            f'\t(uuid "{sheet_uuid}")\n\t(paper "{sheet.paper}")\n'
            f'\t(title_block\n\t\t(title "{q(sheet.title)}")\n\t\t(rev "{REV}")\n\t\t(comment 1 "{q(self.comment)}")\n\t)\n'
            f'\t(lib_symbols\n' + "\n".join(lib_symbols[k] for k in sorted(lib_symbols)) + "\n\t)\n"
            + "".join(body) + "".join(sheet.notes) + uses + instances +
            f'\t(embedded_fonts no)\n)\n'
        )

    def project_settings(self) -> dict:
        """The schematic's part of the .kicad_pro file.  The file itself is
        written by generate_pcb.py, which adds the board's settings."""
        return {
            "erc": {
                "meta": {"version": 0},
                "rule_severities": {
                    # The symbols are embedded copies; no library table is used.
                    "lib_symbol_issues": "ignore",
                    "lib_symbol_mismatch": "ignore",
                    "footprint_link_issues": "ignore",
                },
            },
            "meta": {"filename": f"{self.name}.kicad_pro", "version": 3},
            "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
            "sheets": [[uid("sheet:root"), "Root"]] + [[uid(f"use:{u.label}"), u.label] for u in self.root.uses],
            "text_variables": {},
        }

    def files(self) -> dict[str, str]:
        """The schematic files.  The project file is not among them."""
        out = {"sym-lib-table": "(sym_lib_table\n  (version 7)\n)\n"}
        for sheet, paths in self.sheets():
            out[f"{self.name if sheet is self.root else sheet.name}.kicad_sch"] = self.sheet_text(sheet, paths)
        return out

    def write(self, out: pathlib.Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        files = self.files()
        for stale in out.glob("*.kicad_sch"):
            if stale.name not in files:
                stale.unlink()
        for name, text in files.items():
            (out / name).write_text(text)
        pro = out / f"{self.name}.kicad_pro"
        if not pro.exists():  # enough for KiCad to open the schematic before the board exists
            pro.write_text(json.dumps(self.project_settings(), indent=2, sort_keys=True) + "\n")
