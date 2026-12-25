#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build the ESP32-C3 Tasmota firmware for the esp32-to-fans board.

SPDX-License-Identifier: Apache-2.0

    uv run firmware/build.py            # fetch Tasmota (first time), overlay, compile
    uv run firmware/build.py --clean    # wipe the build directory first

Tasmota is upstream arendst/Tasmota at a pinned release commit, fetched as an
archive into tmp/.  This repository adds three files to it (firmware/overlay):
the fan driver, user_config_override.h and platformio_override.ini.  It also
changes how Tasmota handles USB, with the two patches there.  The result is
firmware/dist/tasmota32c3-fans.factory.bin (to flash a blank module at 0x0)
and tasmota32c3-fans.bin (for an OTA upgrade).

PlatformIO is pioarduino, the fork upstream Tasmota builds with, run as
`uv tool run --from pioarduino==6.2.0 pio`.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess

TASMOTA_URL = "https://github.com/arendst/Tasmota"
TASMOTA_TAG = "v16.1.0"
TASMOTA_SHA = "bd5bd4dc1756d535a6bf105423d64cb9da8e1e8e"  # the commit v16.1.0 points to
ENV = "tasmota32c3-fans"
PIOARDUINO = "pioarduino==6.2.0"

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
TREE = ROOT / "tmp" / f"Tasmota-{TASMOTA_SHA}"
DIST = HERE / "dist"
OVERLAY = {
    "xdrv_97_esp32_to_fans.ino": "tasmota/tasmota_xdrv_driver/xdrv_97_esp32_to_fans.ino",
    "user_config_override.h": "tasmota/user_config_override.h",
    "platformio_override.ini": "platformio_override.ini",
}
PATCHES = ("usb-always-on.patch", "usb-no-stall.patch")


def run(*cmd: str, cwd: pathlib.Path | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    if subprocess.run(cmd, cwd=cwd).returncode:
        raise SystemExit(f"failed: {' '.join(cmd)}")


def fetch() -> None:
    if (TREE / "platformio.ini").exists():
        return
    TREE.parent.mkdir(parents=True, exist_ok=True)
    archive = TREE.parent / f"Tasmota-{TASMOTA_SHA}.tar.gz"
    run("curl", "--fail", "--silent", "--show-error", "--location", "--output", str(archive), f"{TASMOTA_URL}/archive/{TASMOTA_SHA}.tar.gz")
    run("tar", "--extract", "--gzip", "--file", str(archive), "--directory", str(TREE.parent))
    archive.unlink()


def apply_patches() -> None:
    # TREE is not a git checkout but sits inside this repository's: stop git
    # from finding that one, or it would skip every file as outside its root.
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(TREE.parent)}
    for name in PATCHES:
        cmd = ["git", "apply", str(HERE / "overlay" / name)]
        if subprocess.run(cmd + ["--reverse", "--check"], cwd=TREE, env=env, capture_output=True).returncode == 0:
            print(f"{name}: already applied")
            continue
        print("+", " ".join(cmd), flush=True)
        if subprocess.run(cmd, cwd=TREE, env=env).returncode:
            raise SystemExit(f"{name} does not apply. If it has changed since the last build, delete {TREE} and build again.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--jobs", type=int, default=0)
    args = ap.parse_args()

    fetch()
    apply_patches()
    for name, rel in OVERLAY.items():
        shutil.copy2(HERE / "overlay" / name, TREE / rel)
    if args.clean:
        shutil.rmtree(TREE / ".pio" / "build" / ENV, ignore_errors=True)
    cmd = ["uv", "tool", "run", "--from", PIOARDUINO, "pio", "run", "-e", ENV]
    if args.jobs:
        cmd += ["-j", str(args.jobs)]
    run(*cmd, cwd=TREE)

    DIST.mkdir(exist_ok=True)
    built = TREE / ".pio" / "build" / ENV
    info = {"tasmota": TASMOTA_URL, "tag": TASMOTA_TAG, "sha": TASMOTA_SHA, "patches": list(PATCHES), "env": ENV, "artefacts": {}}
    for name in ("firmware.bin", "firmware.factory.bin", "firmware.elf", "firmware.map"):
        if (built / name).exists():
            dst = DIST / name.replace("firmware", ENV)
            shutil.copy2(built / name, dst)
            info["artefacts"][dst.name] = dst.stat().st_size
    if f"{ENV}.bin" not in info["artefacts"]:
        raise SystemExit(f"the build left no firmware.bin in {built}")
    (DIST / f"build-info-{ENV}.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
