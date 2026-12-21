"""Minimal KiCad 10 schematic generator used by generate_schematic.py.

Adapted from scripts/kicadgen.py in mithro/esp32-to-433mhz.  Everything is
emitted as S-expression / JSON text with UUIDs derived from stable names, so
re-running the generator produces byte-identical files.

The schematic style is the sibling projects': no wires.  Every connected pin
carries a net label, and pins meant to stay open carry a no-connect flag.
Parts are grouped into titled boxes.

Model:

* ``Symbol`` - a schematic symbol: either one embedded from the stock KiCad
  libraries (``stock``) or a plain box drawn here (``box_symbol``).
* ``Part`` - a placed symbol with a reference, value, footprint and a
  pin -> net mapping.
* ``Schematic`` - the parts plus the titled boxes and notes.
"""

from __future__ import annotations

import json
import os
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
KICAD_SHARE = pathlib.Path(os.environ.get("KICAD_SHARE") or next(
    (p for p in ("/snap/kicad/current/usr/share/kicad", "/usr/share/kicad") if pathlib.Path(p).is_dir()),
    "/usr/share/kicad",
))
# Title-block revision: a KiCad text variable defined from `git describe` when
# the schematic is checked or exported, so the committed files never change.
REV = "${GIT_DESCRIBE}"
NC = "~NC~"  # net name meaning "leave this pin open, with a no-connect flag"


def require_kicad() -> None:
    """Stop unless the kicad-cli on the path is the pinned release."""
    cli = shutil.which("kicad-cli")
    found = subprocess.run([cli, "version"], capture_output=True, text=True).stdout.strip() if cli else "none"
    if found != KICAD_VERSION:
        raise SystemExit(f"KiCad {KICAD_VERSION} is needed, found {found}.  Run this through scripts/in_kicad.py, e.g.\n    uv run scripts/in_kicad.py python3 {' '.join(sys.argv)}")


def uid(key: str) -> str:
    return str(uuid.uuid5(NS, key))


def fmt(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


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
    r'\(pin\s+\w+\s+\w+\s*\n\s*\(at\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\)\s*\n\s*\(length\s+[-\d.]+\)'
    r'(?:\s*\(hide yes\))?\s*\(name\s+"([^"]*)"[\s\S]*?\(number\s+"([^"]+)"'
)
_stock_cache: dict[str, Symbol] = {}


def stock(lib_id: str, share: pathlib.Path = KICAD_SHARE) -> Symbol:
    """A symbol embedded from the stock KiCad libraries, e.g. "Device:R"."""
    if lib_id in _stock_cache:
        return _stock_cache[lib_id]
    lib, name = lib_id.split(":")
    txt = (share / "symbols" / f"{lib}.kicad_sym").read_text()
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
    pins = [Pin(m.group(5), m.group(4), float(m.group(1)), float(m.group(2)), float(m.group(3))) for m in _PIN_RE.finditer(body)]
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
    top = (rows - 1) * 2.54 / 2
    top = round(top / 2.54) * 2.54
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
# Parts and the schematic
# --------------------------------------------------------------------------
@dataclass
class Part:
    ref: str
    symbol: Symbol
    value: str
    at: tuple[float, float]
    nets: dict[str, str]  # pin number or name -> net name, or NC
    footprint: str = ""
    lcsc: str = ""
    rot: int = 0  # 0 or 90, counter-clockwise
    description: str = ""
    fitted: bool = True  # False marks the part "do not populate"
    # Where the reference and value texts go, relative to the part, in mm.
    # None lets the generator choose from the pin positions.
    ref_at: tuple[float, float] | None = None
    val_at: tuple[float, float] | None = None


@dataclass
class Schematic:
    project: str
    title: str
    comment: str
    paper: str = "A2"
    parts: list[Part] = field(default_factory=list)
    extras: list[str] = field(default_factory=list)

    # -- geometry ------------------------------------------------------------
    @staticmethod
    def pin_xy(part: Part, pin: Pin) -> tuple[float, float, int]:
        """Sheet position of a pin's connection point, and the angle from it
        towards the symbol body."""
        x, y = part.at
        if part.rot == 0:
            return x + pin.x, y - pin.y, int(pin.angle) % 360
        if part.rot == 90:
            return x - pin.y, y - pin.x, (int(pin.angle) + 90) % 360
        raise ValueError(f"{part.ref}: rotation {part.rot} not supported")

    # -- drawing items -------------------------------------------------------
    def add(self, part: Part) -> Part:
        if any(p.ref == part.ref for p in self.parts):
            raise ValueError(f"duplicate reference {part.ref}")
        self.parts.append(part)
        return part

    def text(self, key: str, s: str, x: float, y: float, size: float = 1.27, bold: bool = False) -> None:
        b = " (bold yes)" if bold else ""
        self.extras.append(
            f'\t(text "{s}"\n\t\t(exclude_from_sim no)\n\t\t(at {fmt(x)} {fmt(y)} 0)\n'
            f'\t\t(effects (font (size {fmt(size)} {fmt(size)}){b}) (justify left bottom))\n'
            f'\t\t(uuid "{uid(f"text:{key}")}")\n\t)\n'
        )

    def frame(self, key: str, title: str, x0: float, y0: float, x1: float, y1: float, note: str = "") -> None:
        """A titled dashed box around a group of parts."""
        self.extras.append(
            f'\t(rectangle\n\t\t(start {fmt(x0)} {fmt(y0)})\n\t\t(end {fmt(x1)} {fmt(y1)})\n'
            f'\t\t(stroke (width 0.2) (type dash))\n\t\t(fill (type none))\n'
            f'\t\t(uuid "{uid(f"frame:{key}")}")\n\t)\n'
        )
        self.text(f"frame:{key}", title, x0 + 2, y0 + 5.5, size=2.5, bold=True)
        if note:
            self.text(f"frame-note:{key}", note, x0 + 2, y0 + 9.5, size=1.5)

    # -- output --------------------------------------------------------------
    def _symbol(self, part: Part, sheet_uuid: str) -> str:
        x, y = part.at
        xs = [self.pin_xy(part, p)[0] for p in part.symbol.pins]
        ys = [self.pin_xy(part, p)[1] for p in part.symbol.pins]
        if len(part.symbol.pins) == 2 and part.rot == 90:
            # A two-pin part lying on its side: reference above, value below.
            ref_at, val_at, justify = (x, y - 2.6), (x, y + 2.6), ""
        elif len(part.symbol.pins) == 2:
            ref_at, val_at, justify = (x, y - 3.4), (x, y + 3.4), ""
        else:
            ref_at, val_at, justify = (min(xs) + 2.54, min(ys) - 3.2), (min(xs) + 2.54, max(ys) + 3.2), " (justify left)"
        if part.ref_at is not None:
            ref_at, justify = (x + part.ref_at[0], y + part.ref_at[1]), " (justify left)"
        if part.val_at is not None:
            val_at = (x + part.val_at[0], y + part.val_at[1])
        props = [
            ("Reference", part.ref, ref_at, justify, 1.27),
            ("Value", part.value, val_at, justify if part.val_at is None else " (justify left)", 1.27),
            ("Footprint", part.footprint, (x, y), " (hide yes)", 1.27),
            ("Datasheet", "~", (x, y), " (hide yes)", 1.27),
            ("Description", part.description, (x, y), " (hide yes)", 1.27),
        ]
        if part.lcsc:
            props.append(("LCSC", part.lcsc, (x, y), " (hide yes)", 1.27))
        prop_text = "".join(
            f'\t\t(property "{k}" "{v}"\n\t\t\t(at {fmt(px)} {fmt(py)} {part.rot})\n\t\t\t{_effects(size, extra)}\n\t\t)\n'
            for k, v, (px, py), extra, size in props
        )
        pin_text = "".join(f'\t\t(pin "{n}"\n\t\t\t(uuid "{uid(f"{part.ref}:pin{n}:{i}")}")\n\t\t)\n' for i, n in enumerate(p.number for p in part.symbol.pins))
        dnp = "no" if part.fitted else "yes"
        return (
            f'\t(symbol\n\t\t(lib_id "{part.symbol.lib_id}")\n\t\t(at {fmt(x)} {fmt(y)} {part.rot})\n\t\t(unit 1)\n'
            f'\t\t(exclude_from_sim no)\n\t\t(in_bom yes)\n\t\t(on_board yes)\n\t\t(dnp {dnp})\n'
            f'\t\t(uuid "{uid(f"symbol:{part.ref}")}")\n'
            + prop_text + pin_text +
            f'\t\t(instances\n\t\t\t(project "{self.project}"\n\t\t\t\t(path "/{sheet_uuid}"\n'
            f'\t\t\t\t\t(reference "{part.ref}")\n\t\t\t\t\t(unit 1)\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)\n'
        )

    @staticmethod
    def _label(name: str, key: str, x: float, y: float, towards_body: int) -> str:
        rot = (towards_body + 180) % 360
        justify = "left" if rot in (0, 90) else "right"
        return (
            f'\t(label "{name}"\n\t\t(at {fmt(x)} {fmt(y)} {rot})\n'
            f'\t\t(effects (font (size 1.27 1.27)) (justify {justify} bottom))\n'
            f'\t\t(uuid "{uid(f"label:{key}")}")\n\t)\n'
        )

    @staticmethod
    def _no_connect(key: str, x: float, y: float) -> str:
        return f'\t(no_connect\n\t\t(at {fmt(x)} {fmt(y)})\n\t\t(uuid "{uid(f"nc:{key}")}")\n\t)\n'

    def netlist(self) -> dict[str, list[tuple[str, str]]]:
        """{net: [(reference, pin number), ...]}, for checks and reports."""
        nets: dict[str, list[tuple[str, str]]] = {}
        for part in self.parts:
            for key, net in part.nets.items():
                pins = part.symbol.pin(key)
                if not pins:
                    raise ValueError(f"{part.ref}: no pin {key!r} on {part.symbol.lib_id}")
                if net != NC:
                    for p in pins:
                        nets.setdefault(net, []).append((part.ref, p.number))
        return nets

    def schematic_text(self) -> str:
        sheet_uuid = uid("sheet:root")
        lib_symbols: dict[str, str] = {}
        body: list[str] = []
        for part in self.parts:
            lib_symbols.setdefault(part.symbol.lib_id, part.symbol.text)
            body.append(self._symbol(part, sheet_uuid))
            assigned: set[str] = set()
            placed: set[tuple[float, float]] = set()
            for key, net in part.nets.items():
                for p in part.symbol.pin(key):
                    assigned.add(p.number)
                    x, y, ang = self.pin_xy(part, p)
                    if (x, y) in placed:
                        continue  # stacked pins share one label
                    placed.add((x, y))
                    body.append(self._no_connect(f"{part.ref}:{p.number}", x, y) if net == NC else self._label(net, f"{part.ref}:{p.number}", x, y, ang))
            missing = sorted({p.number for p in part.symbol.pins} - assigned)
            if missing:
                raise ValueError(f"{part.ref}: pins {missing} have no net and no NC")
        self.netlist()
        return (
            f'(kicad_sch\n\t(version 20260306)\n\t(generator "kicadsch.py")\n\t(generator_version "10.0")\n'
            f'\t(uuid "{sheet_uuid}")\n\t(paper "{self.paper}")\n'
            f'\t(title_block\n\t\t(title "{self.title}")\n\t\t(rev "{REV}")\n\t\t(comment 1 "{self.comment}")\n\t)\n'
            f'\t(lib_symbols\n' + "\n".join(lib_symbols[k] for k in sorted(lib_symbols)) + "\n\t)\n"
            + "".join(body) + "".join(self.extras) +
            f'\t(sheet_instances\n\t\t(path "/"\n\t\t\t(page "1")\n\t\t)\n\t)\n\t(embedded_fonts no)\n)\n'
        )

    def project_text(self) -> str:
        pro = {
            "erc": {
                "meta": {"version": 0},
                "rule_severities": {
                    # The symbols are embedded copies; no library table is used.
                    "lib_symbol_issues": "ignore",
                    "lib_symbol_mismatch": "ignore",
                    "footprint_link_issues": "ignore",
                },
            },
            "meta": {"filename": f"{self.project}.kicad_pro", "version": 3},
            "schematic": {"legacy_lib_dir": "", "legacy_lib_list": []},
            "sheets": [[uid("sheet:root"), "Root"]],
            "text_variables": {},
        }
        return json.dumps(pro, indent=2, sort_keys=True) + "\n"

    def write(self, out: pathlib.Path) -> None:
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{self.project}.kicad_sch").write_text(self.schematic_text())
        (out / f"{self.project}.kicad_pro").write_text(self.project_text())
        (out / "sym-lib-table").write_text("(sym_lib_table\n  (version 7)\n)\n")
