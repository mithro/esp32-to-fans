#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Build the CH32V203 firmware into firmware-mcu/dist/.

    uv run firmware-mcu/build.py

It fetches ch32fun at a pinned commit into tmp/ and builds src/ against it
with a bare-metal RISC-V GCC (riscv64-unknown-elf-gcc and its rv32 libgcc)
and newlib's headers: on Debian and Ubuntu, the packages
gcc-riscv64-unknown-elf and libnewlib-dev.  ch32fun brings its own start-up
code and links no C library, but includes stdio.h and string.h.
"""

from __future__ import annotations

import hashlib
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "firmware-mcu" / "src"
DIST = ROOT / "firmware-mcu" / "dist"
CH32FUN_URL = "https://github.com/cnlohr/ch32fun"
CH32FUN_COMMIT = "8951854dd947515753fec831a8f89b8a0c5a68d0"  # 2026-12-22
CH32FUN = ROOT / "tmp" / f"ch32fun-{CH32FUN_COMMIT[:12]}"
PREFIXES = ["riscv64-unknown-elf", "riscv64-elf", "riscv-none-elf", "riscv32-unknown-elf"]
FLASH_BYTES = 64 * 1024


def run(*cmd: str, cwd: pathlib.Path | None = None) -> None:
    result = subprocess.run(cmd, cwd=cwd)
    if result.returncode:
        raise SystemExit(f"failed: {' '.join(cmd)}")


def fetch() -> None:
    """ch32fun at exactly the pinned commit, as an archive: no git transport."""
    if (CH32FUN / "ch32fun" / "ch32fun.mk").exists():
        return
    CH32FUN.parent.mkdir(parents=True, exist_ok=True)
    archive = CH32FUN.parent / f"ch32fun-{CH32FUN_COMMIT}.tar.gz"
    run("curl", "--fail", "--silent", "--show-error", "--location", "--output", str(archive), f"{CH32FUN_URL}/archive/{CH32FUN_COMMIT}.tar.gz")
    run("tar", "--extract", "--gzip", "--file", str(archive), "--directory", str(CH32FUN.parent))
    (CH32FUN.parent / f"ch32fun-{CH32FUN_COMMIT}").rename(CH32FUN)
    archive.unlink()


def main() -> None:
    prefix = next((p for p in PREFIXES if shutil.which(f"{p}-gcc")), None)
    if prefix is None:
        raise SystemExit(f"no RISC-V GCC found; tried {', '.join(p + '-gcc' for p in PREFIXES)}")
    fetch()
    args = ["make", f"CH32FUN={CH32FUN / 'ch32fun'}", f"PREFIX={prefix}"]
    run(*args, "clean", cwd=SRC)
    run(*args, "main.bin", cwd=SRC)
    image = (SRC / "main.bin").read_bytes()
    if not 0 < len(image) <= FLASH_BYTES:
        raise SystemExit(f"the image is {len(image)} bytes; the chip has {FLASH_BYTES}")
    DIST.mkdir(exist_ok=True)
    for suffix in ("bin", "elf", "map", "lst"):
        shutil.copy(SRC / f"main.{suffix}", DIST / f"fanctl.{suffix}")
    run(*args, "clean", cwd=SRC)
    print(f"{(DIST / 'fanctl.bin').relative_to(ROOT)}: {len(image)} bytes of {FLASH_BYTES}, sha256 {hashlib.sha256(image).hexdigest()[:16]}")


if __name__ == "__main__":
    sys.exit(main())
