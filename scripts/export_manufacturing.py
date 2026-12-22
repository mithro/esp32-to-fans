"""Build the manufacturing package for the board in dist/.

Run it inside the pinned KiCad release:

    uv run scripts/in_kicad.py python3 scripts/export_manufacturing.py

It writes, for the board as committed:

    dist/esp32-to-fans-gerbers.zip           Gerbers and Excellon drill files
    dist/esp32-to-fans-full-bom-jlcpcb.csv   BOM in JLCPCB's layout (LCSC numbers)
    dist/esp32-to-fans-full-cpl-jlcpcb.csv   placement in JLCPCB's layout
    dist/esp32-to-fans-full-bom.csv          BOM with manufacturer part numbers
    dist/esp32-to-fans-full-pos.csv          placement as KiCad writes it

and the same four files with "base" in place of "full".  The bom and pos
files are what NextPCB asks for.  dist/ is not committed: the Gerbers carry
their creation time.

The full build fits everything.  The base build leaves the voltage controller
off (BASE_OMIT) and fits a link in place of each current sense resistor
(BASE_SWAP); its four bypass jumpers must then be closed, and the fans get
12 V directly.

Parts that the assembly house does not fit are listed in HAND_FITTED and left
out of the BOMs and placement files; the script prints them.

JLCPCB turns some packages differently from KiCad.  JLC_ROTATION holds the
corrections, taken from the table that the community's JLCPCB tools share.
They have NOT been checked against JLCPCB's placement preview for this board:
check the preview, part by part, before paying for an order.
"""

from __future__ import annotations

import csv
import os
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

import pcbnew

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import generate_pcb as gen  # noqa: E402
import generate_schematic as sch  # noqa: E402
from kicadsch import require_kicad  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
LAYERS = ["F.Cu", "B.Cu", "F.Paste", "B.Paste", "F.SilkS", "B.SilkS", "F.Mask", "B.Mask", "Edge.Cuts"]

# Parts fitted by hand after assembly, and why.
HAND_FITTED = {
    r"^U3$": "the SuperMini is a bought module, soldered on its own pin headers",
    r"^J[234]$": "plain 2.54 mm pin headers",
    r"^JP\d+$": "plain 2.54 mm pin headers with jumper caps",
    r"^H\d+$": "mounting holes",
}

# The base build: parts left off, and parts fitted with something else
# (value, LCSC number).
BASE_OMIT = [
    r"^U2$", r"^C1[0-8]$", r"^R([789]|10)$", r"^FB1$",  # the CH32V203 and everything around it
    r"^Q\d0[12]$", r"^R\d0[123]$", r"^L\d01$", r"^D\d01$", r"^C\d0[15]$",  # each buck converter
    r"^R\d0[457]$", r"^C\d0[34]$",  # each channel's voltage and current sensing
]
BASE_SWAP = {r"^R\d06$": ("0R link", "C17888")}

# Degrees to add to KiCad's rotation for JLCPCB, by footprint name.  First
# match wins.
JLC_ROTATION = [
    (r"^SOT-23", 180),
    (r"^SOIC-8", 270),
    (r"^LQFP-48", 270),
    (r"^TO-252", 0),
    (r"^CP_Elec_", 180),
    (r"^D_SM[AB]$", 0),
]


def kicad(*args: str) -> None:
    result = subprocess.run(["kicad-cli", *args], capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"kicad-cli {' '.join(args)}\n{result.stdout}{result.stderr}")


def hand_fitted(ref: str) -> str | None:
    return next((why for pattern, why in HAND_FITTED.items() if re.match(pattern, ref)), None)


def natural(ref: str) -> tuple[str, int]:
    m = re.match(r"([A-Za-z]+)(\d+)", ref)
    return (m.group(1), int(m.group(2))) if m else (ref, 0)


def main() -> None:
    require_kicad()
    if DIST.exists():
        shutil.rmtree(DIST)
    gerbers = DIST / "gerbers"
    gerbers.mkdir(parents=True)
    name = gen.NAME
    # The silkscreen carries the revision as the GIT_DESCRIBE text variable.
    describe = os.environ.get("GIT_DESCRIBE", "")
    if not re.fullmatch(r"v\d+\.\d+-\d+-g[0-9a-f]+(-dirty)?", describe):
        raise SystemExit(f"GIT_DESCRIBE is {describe!r}, not the output of `git describe --tags --long`; run this through scripts/in_kicad.py, in a clone that has the tags")
    print(f"revision on the silkscreen: {describe}")

    kicad("pcb", "export", "gerbers", "--define-var", f"GIT_DESCRIBE={describe}", "--layers", ",".join(LAYERS), "--subtract-soldermask", "--no-x2", "--output", str(gerbers) + "/", str(gen.PCB))
    kicad("pcb", "export", "drill", "--format", "excellon", "--excellon-units", "mm", "--excellon-separate-th", "--output", str(gerbers) + "/", str(gen.PCB))
    files = sorted(gerbers.iterdir())
    if sum(f.suffix.startswith(".g") and f.suffix != ".gbrjob" for f in files) != len(LAYERS):
        raise SystemExit(f"expected {len(LAYERS)} Gerbers: {[f.name for f in files]}")
    if sum(f.suffix == ".drl" for f in files) != 2:
        raise SystemExit(f"expected a plated and a non-plated drill file: {[f.name for f in files]}")
    with zipfile.ZipFile(DIST / f"{name}-gerbers.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.write(f, f.name)
    shutil.rmtree(gerbers)

    board = pcbnew.LoadBoard(str(gen.PCB))
    parts, skipped = [], {}
    for fp in sorted(board.GetFootprints(), key=lambda f: natural(f.GetReference())):
        ref = fp.GetReference()
        why = hand_fitted(ref)
        if why:
            skipped.setdefault(why, []).append(ref)
            continue
        lcsc = fp.GetFieldText("LCSC") if fp.HasField("LCSC") else ""
        if not lcsc:
            raise SystemExit(f"{ref} ({fp.GetValue()}) has no LCSC number and is not listed as hand-fitted")
        parts.append((ref, fp.GetValue(), str(fp.GetFPID().GetLibItemName()), lcsc))

    pos = DIST / "pos.csv"
    kicad("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both", "--output", str(pos), str(gen.PCB))
    rows = {r["Ref"]: r for r in csv.DictReader(pos.open())}
    pos.unlink()
    if missing := sorted({p[0] for p in parts} - set(rows)):
        raise SystemExit(f"KiCad's placement file lacks: {missing}")

    counts = {}
    for build in ("full", "base"):
        fitted = []
        for ref, value, footprint, lcsc in parts:
            if build == "base":
                if any(re.match(pattern, ref) for pattern in BASE_OMIT):
                    continue
                value, lcsc = next((swap for pattern, swap in BASE_SWAP.items() if re.match(pattern, ref)), (value, lcsc))
            if lcsc not in sch.MPN:
                raise SystemExit(f"{ref}: no manufacturer part number is recorded for {lcsc} (MPN in generate_schematic.py)")
            fitted.append((ref, value, footprint, lcsc))
        groups: dict[tuple[str, str, str], list[str]] = {}
        for ref, value, footprint, lcsc in fitted:
            groups.setdefault((value, footprint, lcsc), []).append(ref)
        counts[build] = (len(fitted), len(groups))
        stem = f"{name}-{build}"
        with (DIST / f"{stem}-bom-jlcpcb.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
            for (value, footprint, lcsc), refs in groups.items():
                w.writerow([value, ",".join(refs), footprint, lcsc])
        with (DIST / f"{stem}-bom.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Item", "Quantity", "Designator", "Value", "Footprint", "Manufacturer", "Manufacturer Part Number", "LCSC Part #"])
            for i, ((value, footprint, lcsc), refs) in enumerate(groups.items(), start=1):
                maker, mpn = sch.MPN[lcsc]
                w.writerow([i, len(refs), ",".join(refs), value, footprint, maker, mpn, lcsc])
        keep = [dict(rows[ref], Val=value) for ref, value, _, _ in fitted]
        with (DIST / f"{stem}-pos.csv").open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(keep[0]))
            w.writeheader()
            w.writerows(keep)
        with (DIST / f"{stem}-cpl-jlcpcb.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
            for r in keep:
                extra = next((deg for pattern, deg in JLC_ROTATION if re.match(pattern, r["Package"])), 0)
                w.writerow([r["Ref"], f"{float(r['PosX']):.4f}mm", f"{float(r['PosY']):.4f}mm", r["Side"].capitalize(), f"{(float(r['Rot']) + extra) % 360:g}"])

    for build, (n, lines) in counts.items():
        print(f"{build} build: {n} parts in {lines} BOM lines")
    print(f"{len(LAYERS)} Gerber layers and 2 drill files")
    for why, refs in skipped.items():
        print(f"left out ({why}): {' '.join(refs)}")
    for f in sorted(DIST.iterdir()):
        print(f"  {f.relative_to(ROOT)}  {f.stat().st_size} bytes")


if __name__ == "__main__":
    main()
