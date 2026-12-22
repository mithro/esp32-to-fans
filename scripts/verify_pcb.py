#!/usr/bin/env python3
"""Check the generated PCB with KiCad.

Run it inside the pinned KiCad release:

    uv run scripts/in_kicad.py python3 scripts/verify_pcb.py

1. Regenerate the board, its project file and the autorouter's input, and
   compare them with the committed files.  A changed autorouter input means
   the committed routing was made for a different placement or netlist and
   scripts/route_pcb.py has to be run again.
2. Run KiCad's design rule check at every severity, with schematic parity.
   Any violation, unconnected pad or parity issue fails.  The checks that the
   project switches off, and why, are listed in generate_pcb.py (DRC_IGNORE).
3. Check that the +12 V copper on the top layer is in one piece.  KiCad's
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

# Narrowest track allowed in each net class, in mm.  The autorouter may neck
# a track down at a pad; these are the floors for those necks.
# The design rule check runs with the silkscreen's revision text at its
# longest, so that it is checked against the parts and labels around it.
LONGEST_REVISION = "v99.999-999-g0123456-dirty"
MIN_WIDTH = {"Input": 1.0, "Power": 0.6, "Supply": 0.24}
# Nets allowed a narrower neck, and why.
# Most signal track that may be narrower than the default class width, in mm.
# The autorouter leaves fine-pitch pads narrow and sometimes stays narrow;
# generate_pcb.py widens what it can.  This catches a routing where it cannot.
MAX_NARROW_SIGNAL = 150.0
NECK = {
    # The CH32V203's analogue supply carries about a milliamp.  The autorouter
    # leaves the 0.3 mm wide pin at this width, and there is room to widen
    # only part of the 4 mm to the decoupling capacitor.
    "/Voltage controller/+3V3A": 0.15,
}

FILES = [gen.PCB, gen.PRO, gen.DSN, gen.OUT / f"{gen.NAME}.kicad_dru", gen.OUT / "fp-lib-table", gen.LIB / "ESP32-C3-SuperMini.kicad_mod", gen.LIB / "BarrelJack_DC-005C-20A.kicad_mod", gen.LIB / "FanPinHeader_Molex_47053-1000.kicad_mod"]


def main() -> None:
    ok = True
    before = {p: p.read_bytes() if p.exists() else None for p in FILES}
    sys.argv = [sys.argv[0], "--dsn"]
    gen.main()
    changed = [p.name for p in FILES if before[p] != p.read_bytes()]
    print(f"regenerate: {'identical' if not changed else 'DIFFERS: ' + ', '.join(changed)}")
    ok &= not changed

    with tempfile.TemporaryDirectory(prefix="kicad-verify-", dir=ROOT) as tmp:
        rpt = pathlib.Path(tmp) / "drc.rpt"
        r = subprocess.run(["kicad-cli", "pcb", "drc", "--format", "report", "--severity-all", "--schematic-parity", "--define-var", f"GIT_DESCRIBE={LONGEST_REVISION}", "--output", str(rpt), str(gen.PCB)], capture_output=True, text=True)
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
    board = pcbnew.LoadBoard(str(gen.PCB))
    bars = [z for z in board.Zones() if not z.GetIsRuleArea() and z.GetNetname() == "+12V"]
    pieces = [z.GetFilledPolysList(z.GetLayer()).OutlineCount() for z in bars]
    areas = [round(z.GetFilledArea() / 1e12) for z in bars]
    print(f"+12V copper: {pieces} piece(s), {areas} mm2")
    ok &= pieces == [1]
    narrow = sorted({f"{t.GetNetname()} ({t.GetNetClassName()}): {pcbnew.ToMM(t.GetWidth()):.2f} mm" for t in board.GetTracks()
                     if t.GetClass() != "PCB_VIA" and pcbnew.ToMM(t.GetWidth()) < NECK.get(t.GetNetname(), MIN_WIDTH.get(t.GetNetClassName(), 0)) - 1e-6})
    classes = sorted({t.GetNetClassName() for t in board.GetTracks()})
    print(f"track widths: {len(narrow)} power tracks below their class floor; classes in use: {', '.join(classes)}")
    for line in narrow:
        print("    " + line)
    ok &= not narrow and set(MIN_WIDTH) <= set(classes)
    thin = sum(pcbnew.ToMM(t.GetLength()) for t in board.GetTracks() if t.GetClass() != "PCB_VIA"
               and t.GetNetClassName() == "Default" and pcbnew.ToMM(t.GetWidth()) < gen.DEFAULT_CLASS[0] - 1e-6)
    print(f"signal tracks: {thin:.0f} mm narrower than {gen.DEFAULT_CLASS[0]} mm (limit {MAX_NARROW_SIGNAL:.0f} mm)")
    ok &= thin <= MAX_NARROW_SIGNAL
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
