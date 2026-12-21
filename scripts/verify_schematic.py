#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Check the generated schematic with KiCad.

1. Regenerate it and fail if the committed files differ.
2. Run KiCad's electrical rules check; any error or warning fails.  The
   title block's revision is the GIT_DESCRIBE text variable, defined here; a
   bare `kicad-cli sch erc` reports it as unresolved.
3. Export KiCad's own netlist and compare it, pin for pin, with the netlist
   the generator intended.  This catches a label that missed its pin.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import generate_schematic as gen  # noqa: E402

SCH = gen.OUT / "esp32-to-fans.kicad_sch"


def kicad_cli() -> str:
    for c in ("kicad-cli", "/snap/bin/kicad.kicad-cli"):
        if shutil.which(c):
            return c
    raise SystemExit("kicad-cli not found")


def main() -> None:
    before = {p: p.read_bytes() for p in sorted(gen.OUT.iterdir()) if p.is_file()}
    gen.main()
    changed = [p.name for p in sorted(gen.OUT.iterdir()) if p.is_file() and before.get(p) != p.read_bytes()]
    ok = not changed
    print(f"regenerate: {'identical' if ok else 'DIFFERS: ' + ', '.join(changed)}")

    cli = kicad_cli()
    with tempfile.TemporaryDirectory(prefix="kicad-verify-", dir=ROOT) as tmp:
        rpt, net = pathlib.Path(tmp) / "erc.rpt", pathlib.Path(tmp) / "netlist.xml"
        subprocess.run([cli, "sch", "erc", "--format", "report", "--severity-all", "--define-var", "GIT_DESCRIBE=verify", "--output", str(rpt), str(SCH)], capture_output=True, text=True)
        subprocess.run([cli, "sch", "export", "netlist", "--format", "kicadxml", "--output", str(net), str(SCH)], capture_output=True, text=True)
        if not rpt.exists() or not net.exists():
            raise SystemExit("KiCad produced no report; the schematic did not load")
        report = rpt.read_text()
        m = re.search(r"ERC messages: (\d+)\s+Errors (\d+)\s+Warnings (\d+)", report)
        if not m:
            raise SystemExit("could not read the ERC report:\n" + report)
        errors, warnings = int(m.group(2)), int(m.group(3))
        print(f"ERC: {errors} errors, {warnings} warnings")
        if errors or warnings:
            ok = False
            print("".join("    " + line + "\n" for line in report.splitlines() if line.strip()))

        tree = ET.parse(net)
        kicad_parts = {c.get("ref") for c in tree.iter("comp")}
        kicad_nets = {frozenset((n.get("ref"), n.get("pin")) for n in e.iter("node")) for e in tree.iter("net")}
        kicad_nets = {s for s in kicad_nets if len(s) > 1}

    want_parts = {p.ref for p in gen.sch.parts if not p.ref.startswith("FLG")}
    want_nets = {frozenset(pins) for pins in gen.sch.netlist().values()}
    want_nets = {frozenset(pin for pin in s if not pin[0].startswith("FLG")) for s in want_nets}
    want_nets = {s for s in want_nets if len(s) > 1}
    kicad_parts = {r for r in kicad_parts if not r.startswith("#")}
    parts_ok = kicad_parts == want_parts
    nets_ok = kicad_nets == want_nets
    print(f"netlist: {len(kicad_parts)} parts, {len(kicad_nets)} nets in KiCad; {len(want_parts)} parts, {len(want_nets)} nets intended -> {'match' if parts_ok and nets_ok else 'MISMATCH'}")
    if not parts_ok:
        print("    parts only in KiCad:", sorted(kicad_parts - want_parts), "only intended:", sorted(want_parts - kicad_parts))
    for s in sorted(want_nets - kicad_nets, key=sorted)[:10]:
        print("    intended net missing in KiCad:", sorted(s))
    for s in sorted(kicad_nets - want_nets, key=sorted)[:10]:
        print("    KiCad net not intended:", sorted(s))
    sys.exit(0 if ok and parts_ok and nets_ok else 1)


if __name__ == "__main__":
    main()
