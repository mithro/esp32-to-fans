#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Route the board with the Freerouting autorouter.

    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py --dsn   # writes routing/esp32-to-fans.dsn
    uv run scripts/route_pcb.py                                        # writes routing/esp32-to-fans.ses
    uv run scripts/in_kicad.py python3 scripts/generate_pcb.py         # applies it to the board

This is the one step that is not reproducible bit for bit: the autorouter can
give a different result each run.  Its result, the .ses file, is therefore
committed, and generate_pcb.py only ever reads it.  Run this again after
moving parts or changing the netlist, look at the board, and commit the new
.ses file with the change that needed it.

Freerouting is open source (GPL-3.0).  The pinned release of its
self-contained command-line build for 64-bit Linux is downloaded once into
tmp/ and checked against the SHA-256 below, which is the one published with
the release.
"""

from __future__ import annotations

import hashlib
import pathlib
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
ROUTING = ROOT / "hardware" / "esp32-to-fans" / "routing"
DSN, SES = ROUTING / "esp32-to-fans.dsn", ROUTING / "esp32-to-fans.ses"
VERSION = "2.6.0"
URL = f"https://github.com/freerouting/freerouting/releases/download/v{VERSION}/freerouting-cli-{VERSION}-linux-x64.tar.gz"
SHA256 = "dafccebde17577c6752e755eaba40504a6b37df03842b57be8b1bc9d17132445"
TOOLS = ROOT / "tmp" / f"freerouting-{VERSION}"
PASSES = "40"


def freerouting() -> pathlib.Path:
    """The Freerouting binary, unpacked afresh from an archive whose SHA-256
    is checked on every run."""
    TOOLS.mkdir(parents=True, exist_ok=True)
    archive = TOOLS / "cli.tar.gz"
    if not archive.exists():
        print(f"downloading {URL}")
        with urllib.request.urlopen(URL, timeout=300) as r, open(archive, "wb") as f:
            shutil.copyfileobj(r, f)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != SHA256:
        raise SystemExit(f"{archive} has SHA-256 {digest}, expected {SHA256}")
    with tarfile.open(archive) as t:
        t.extract("freerouting-cli", TOOLS, filter="data")
    return TOOLS / "freerouting-cli"


def main() -> None:
    if not DSN.exists():
        raise SystemExit(f"{DSN} does not exist; run generate_pcb.py --dsn first")
    out = SES.with_suffix(".new.ses")
    cmd = [str(freerouting()), "-de", str(DSN), "-do", str(out), "-mp", PASSES]
    print(" ".join(cmd))
    r = subprocess.run(cmd, cwd=TOOLS)
    if r.returncode != 0 or not out.exists():
        raise SystemExit(f"Freerouting failed (exit {r.returncode})")
    out.replace(SES)
    print(f"wrote {SES}")
    sys.exit(0)


if __name__ == "__main__":
    main()
