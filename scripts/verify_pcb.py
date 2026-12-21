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
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import generate_pcb as gen  # noqa: E402

FILES = [gen.PCB, gen.PRO, gen.DSN, gen.OUT / f"{gen.NAME}.kicad_dru", gen.OUT / "fp-lib-table", gen.LIB / "ESP32-C3-SuperMini.kicad_mod"]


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
        r = subprocess.run(["kicad-cli", "pcb", "drc", "--format", "report", "--severity-all", "--schematic-parity", "--define-var", "GIT_DESCRIBE=verify", "--output", str(rpt), str(gen.PCB)], capture_output=True, text=True)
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
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
