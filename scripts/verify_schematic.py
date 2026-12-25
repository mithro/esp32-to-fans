#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Check the generated schematics of both boards with KiCad.

Run it inside the pinned KiCad release:

    uv run scripts/in_kicad.py python3 scripts/verify_schematic.py

1. Compare what the generator produces now with the committed files.
2. Run KiCad's electrical rules check at every severity; any error or warning
   fails.  That covers unconnected pins, dangling wires and labels, and
   undriven supplies.  The title block's revision is the GIT_DESCRIBE text
   variable, defined here; a bare `kicad-cli sch erc` reports it as
   unresolved.
3. Export KiCad's own netlist and compare it, pin for pin, with the netlist
   the generator intended.  This catches a wire that joins the wrong pins.
4. Check the drawing for text that overlaps other text, a symbol or a wire,
   and for wires that run through a symbol.  The check works from estimated
   text sizes, so it is a guard, not a substitute for looking at the sheets.
"""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import generate_schematic as gen  # noqa: E402


def verify(project, out: pathlib.Path) -> bool:
    sch = out / f"{project.name}.kicad_sch"
    print(f"--- {project.name}")
    ok = True
    files = project.files()
    on_disk = {p.name: p.read_text() for p in out.iterdir() if p.suffix == ".kicad_sch" or p.name == "sym-lib-table"}
    changed = sorted(n for n in set(files) | set(on_disk) if files.get(n) != on_disk.get(n))
    print(f"regenerate: {'identical' if not changed else 'DIFFERS: ' + ', '.join(changed)}")
    ok &= not changed

    with tempfile.TemporaryDirectory(prefix="kicad-verify-", dir=ROOT) as tmp:
        rpt, net = pathlib.Path(tmp) / "erc.rpt", pathlib.Path(tmp) / "netlist.xml"
        for cmd in (["sch", "erc", "--format", "report", "--severity-all", "--define-var", "GIT_DESCRIBE=verify", "--output", str(rpt)], ["sch", "export", "netlist", "--format", "kicadxml", "--output", str(net)]):
            r = subprocess.run(["kicad-cli", *cmd, str(sch)], capture_output=True, text=True)
            if not (rpt if cmd[1] == "erc" else net).exists():
                raise SystemExit(f"kicad-cli {' '.join(cmd[:3])} produced no output:\n{r.stdout}{r.stderr}")
        report = rpt.read_text()
        counts = re.findall(r"ERC messages: (\d+)\s+Errors (\d+)\s+Warnings (\d+)", report)
        if not counts:
            raise SystemExit("could not read the ERC report:\n" + report)
        errors, warnings = sum(int(c[1]) for c in counts), sum(int(c[2]) for c in counts)
        print(f"ERC: {errors} errors, {warnings} warnings over {len(re.findall(r'^\*\*\*\*\* Sheet', report, re.M))} sheets")
        if errors or warnings:
            ok = False
            print("".join("    " + line + "\n" for line in report.splitlines() if line.strip()))

        tree = ET.parse(net)
        kicad_parts = {c.get("ref") for c in tree.iter("comp")}
        kicad_nets = {frozenset((n.get("ref"), n.get("pin")) for n in e.iter("node")) for e in tree.iter("net")}

    hidden = lambda ref: ref.startswith("#")  # noqa: E731  power symbols and flags
    kicad_parts = {r for r in kicad_parts if not hidden(r)}
    kicad_nets = {frozenset(p for p in s if not hidden(p[0])) for s in kicad_nets}
    kicad_nets = {s for s in kicad_nets if len(s) > 1}
    want_parts = set(project.references())
    want_nets = {frozenset(pins) for pins in project.netlist().values()}
    want_nets = {s for s in want_nets if len(s) > 1}
    match = kicad_parts == want_parts and kicad_nets == want_nets
    ok &= match
    print(f"netlist: {len(kicad_parts)} parts, {len(kicad_nets)} nets in KiCad; {len(want_parts)} parts, {len(want_nets)} nets intended -> {'match' if match else 'MISMATCH'}")
    if kicad_parts != want_parts:
        print("    parts only in KiCad:", sorted(kicad_parts - want_parts), "only intended:", sorted(want_parts - kicad_parts))
    for s in sorted(want_nets - kicad_nets, key=sorted)[:12]:
        print("    intended net missing in KiCad:", sorted(s))
    for s in sorted(kicad_nets - want_nets, key=sorted)[:12]:
        print("    KiCad net not intended:", sorted(s))

    problems = project.overlaps()
    print(f"drawing: {len(problems)} overlaps")
    for p in problems:
        print("    " + p)
    ok &= not problems
    return ok


def main() -> None:
    results = [verify(project, out) for project, out in gen.PROJECTS.values()]
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
