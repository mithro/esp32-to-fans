#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Run a command inside the KiCad version this project is pinned to.

    uv run scripts/in_kicad.py python3 scripts/generate_schematic.py
    uv run scripts/in_kicad.py python3 scripts/verify_schematic.py
    uv run scripts/in_kicad.py kicad-cli version

The generator copies its symbols from KiCad's stock libraries and the checks
use kicad-cli, so both must come from the same KiCad release for the files to
regenerate byte-identically.  This runs the official Docker image of that
release with the repository mounted at the same path, as the current user.
"""

from __future__ import annotations

import os
import pathlib
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from kicadsch import KICAD_VERSION  # noqa: E402

IMAGE = f"kicad/kicad:{KICAD_VERSION}"
ROOT = pathlib.Path(__file__).resolve().parent.parent


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    # The image has no git, so the revision that goes on the title blocks and
    # the silkscreen is worked out here and handed in.
    # Without git or its history it is left empty: only the export needs it,
    # and it refuses to run without one.
    try:
        describe = subprocess.run(["git", "describe", "--tags", "--long", "--dirty", "--always"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except FileNotFoundError:
        describe = ""
    cmd = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "--workdir", str(ROOT), "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", f"GIT_DESCRIBE={describe}", "--volume", f"{ROOT}:{ROOT}"]
    sys.exit(subprocess.run([*cmd, IMAGE, *sys.argv[1:]]).returncode)


if __name__ == "__main__":
    main()
