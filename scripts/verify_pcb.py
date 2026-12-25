#!/usr/bin/env python3
"""Check the generated PCBs, the base board and the voltage board, with KiCad.

Run it inside the pinned KiCad release:

    uv run scripts/in_kicad.py python3 scripts/verify_pcb.py

1. Regenerate each board, its project file and the autorouter's input, and
   compare them with the committed files.  This also checks how the voltage
   board fits the slots on the base (check_fit() in generate_pcb.py).  A
   changed autorouter input means the committed routing was made for a
   different placement or netlist and scripts/route_pcb.py has to be run again.
For each board:

2. Run KiCad's design rule check at every severity, with schematic parity.
   Any violation, unconnected pad or parity issue fails.  The checks that the
   project switches off, and why, are listed in generate_pcb.py (DRC_IGNORE).
3. On the base, check that the +12 V copper on the top layer is in one piece.  KiCad's
   check is satisfied if every pad is connected somehow, even through one
   via; this makes sure the copper itself is continuous.
4. Check that no track of a power net is narrower than its class allows
   (MIN_WIDTH below).  KiCad's check passes any track that is wider than the
   board's minimum, so a power net routed at signal width would get through.
5. Check that little signal track is narrower than the default class width
   (MAX_NARROW_SIGNAL below), for the same reason.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import pcbnew  # noqa: E402

import generate_pcb as gen  # noqa: E402
from kicadpcb import DEFAULT_CLASS, BoardSpec  # noqa: E402

# The design rule check runs with the silkscreen's revision text at its
# longest, so that it is checked against the parts and labels around it.
LONGEST_REVISION = "v99.999-999-g0123456-dirty"
# Narrowest track allowed in each net class of each board, in mm.  The
# autorouter may neck a track down at a pad; these are the floors for those
# necks.
MIN_WIDTH = {
    "esp32-to-fans": {"Input": 1.0, "Power": 0.6, "Supply": 0.24},
    "voltage-board": {"Input": 0.6, "Power": 0.5},
}
# Most signal track that may be narrower than the default class width, in mm.
# The autorouter leaves fine-pitch pads narrow and sometimes stays narrow;
# generate_pcb.py widens what it can.  This catches a routing where it cannot.
MAX_NARROW_SIGNAL = 150.0
# Nets allowed a narrower neck, and why.
NECK = {
    # The CH32V203's analogue supply carries about a milliamp.  The autorouter
    # leaves the 0.3 mm wide pin at this width, and there is room to widen
    # only part of the 4 mm to the decoupling capacitor.
    "/Voltage controller/+3V3A": 0.15,
}


def files(spec: BoardSpec) -> list[pathlib.Path]:
    """What generate_pcb.py writes for this board."""
    out = [spec.pcb, spec.pro, spec.dsn, spec.out / f"{spec.project.name}.kicad_dru"]
    if spec.footprints:
        out += [spec.out / "fp-lib-table", *(spec.lib / f"{name}.kicad_mod" for name in spec.footprints)]
    return out


def check(spec: BoardSpec) -> bool:
    """Checks 2 to 5 on one board."""
    ok = True
    with tempfile.TemporaryDirectory(prefix="kicad-verify-", dir=ROOT) as tmp:
        rpt = pathlib.Path(tmp) / "drc.rpt"
        r = subprocess.run(["kicad-cli", "pcb", "drc", "--format", "report", "--severity-all", "--schematic-parity", "--define-var", f"GIT_DESCRIBE={LONGEST_REVISION}", "--output", str(rpt), str(spec.pcb)], capture_output=True, text=True)
        if not rpt.exists():
            raise SystemExit(f"kicad-cli pcb drc produced no report:\n{r.stdout}{r.stderr}")
        report = rpt.read_text()
    counts = [int(m) for m in re.findall(r"\*\* Found (\d+) ", report)]
    if len(counts) != 3:
        raise SystemExit("could not read the DRC report:\n" + report)
    print(f"DRC: {counts[0]} violations, {counts[1]} unconnected pads, {counts[2]} schematic parity issues")
    if any(counts):
        ok = False
        print("".join("    " + line + "\n" for line in report.splitlines() if line.strip()))
    board = pcbnew.LoadBoard(str(spec.pcb))
    floors = MIN_WIDTH[spec.project.name]
    if spec.bus:
        bars = [z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "+12V"]
        pieces = [z.GetFilledPolysList(z.GetLayer()).OutlineCount() for z in bars]
        areas = [round(z.GetFilledArea() / 1e12) for z in bars]
        print(f"+12V copper: {pieces} piece(s), {areas} mm2")
        ok &= pieces == [1]
    narrow = sorted({f"{t.GetNetname()} ({t.GetNetClassName()}): {pcbnew.ToMM(t.GetWidth()):.2f} mm" for t in board.GetTracks()
                     if t.GetClass() != "PCB_VIA" and pcbnew.ToMM(t.GetWidth()) < NECK.get(t.GetNetname(), floors.get(t.GetNetClassName(), 0)) - 1e-6})
    classes = sorted({t.GetNetClassName() for t in board.GetTracks()})
    print(f"track widths: {len(narrow)} power tracks below their class floor; classes in use: {', '.join(classes)}")
    for line in narrow:
        print("    " + line)
    ok &= not narrow and set(floors) <= set(classes)
    thin = sum(pcbnew.ToMM(t.GetLength()) for t in board.GetTracks() if t.GetClass() != "PCB_VIA"
               and t.GetNetClassName() == "Default" and pcbnew.ToMM(t.GetWidth()) < DEFAULT_CLASS[0] - 1e-6)
    print(f"signal tracks: {thin:.0f} mm narrower than {DEFAULT_CLASS[0]} mm (limit {MAX_NARROW_SIGNAL:.0f} mm)")
    ok &= thin <= MAX_NARROW_SIGNAL
    return ok


def main() -> None:
    paths = [p for spec in gen.BOARDS for p in files(spec)]
    before = {p: p.read_bytes() if p.exists() else None for p in paths}
    sys.argv = [sys.argv[0], "--dsn"]
    gen.main()
    changed = [str(p.relative_to(ROOT)) for p in paths if before[p] != p.read_bytes()]
    print(f"regenerate: {'identical' if not changed else 'DIFFERS: ' + ', '.join(changed)}")
    ok = not changed
    for spec in gen.BOARDS:
        print(f"--- {spec.project.name}")
        ok &= check(spec)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
