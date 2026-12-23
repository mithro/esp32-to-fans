"""Draw the README's pictures of the schematics and the boards.

    uv run scripts/in_kicad.py python3 scripts/render_images.py

Writes to docs/images/:

  * schematic-root.svg                the base's root sheet
  * schematic-voltage-controller.svg  the CH32V203 sheet
  * schematic-fan-channel.svg         the fan channel sheet, as Fan 1
  * schematic-voltage-board.svg       the voltage board
  * esp32-to-fans-3d-top.png          the base from above
  * esp32-to-fans-3d-iso.png          the base from the front left corner
  * voltage-board-3d-top.png          the voltage board from above
  * voltage-board-3d-bottom.png       and from below, with its connectors

The fan channel sheet is used four times; the four differ only in their
reference numbers and net names, so one is drawn.

The KiCad Docker image has no 3D models, so the ones the board uses are
fetched from KiCad's own library, at the tag of the pinned release, into
tmp/3dmodels/.  The SuperMini has no model and is not drawn.  The renders are
raytraced and are not byte-identical from run to run, so CI does not compare
them.
"""

from __future__ import annotations

import os
import pathlib
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from kicadsch import KICAD_VERSION, require_kicad

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAME, PLUG_IN = "esp32-to-fans", "voltage-board"
HW = ROOT / "hardware"
IMAGES = ROOT / "docs" / "images"
REVISION = "rev0"  # the title block's GIT_DESCRIBE, fixed so the pictures do not change with every commit

SHEETS = {  # kicad-cli's file name -> the picture's
    f"{NAME}.svg": "schematic-root.svg",
    f"{NAME}-Voltage controller.svg": "schematic-voltage-controller.svg",
    f"{NAME}-Fan 1.svg": "schematic-fan-channel.svg",
    f"{PLUG_IN}.svg": "schematic-voltage-board.svg",
}
RENDERS = {  # picture -> (board, width, height, extra kicad-cli arguments)
    f"{NAME}-3d-top.png": (NAME, 1600, 1240, ["--side", "top", "--zoom", "0.95"]),
    f"{NAME}-3d-iso.png": (NAME, 1600, 1000, ["--rotate", "-50,0,-30", "--zoom", "1.0", "--pan", "0,1,0", "--perspective"]),
    f"{PLUG_IN}-3d-top.png": (PLUG_IN, 700, 1080, ["--side", "top", "--zoom", "0.95"]),
    f"{PLUG_IN}-3d-bottom.png": (PLUG_IN, 700, 1080, ["--side", "bottom", "--zoom", "0.95"]),
}


MODELS = ROOT / "tmp" / "3dmodels"
MODELS_URL = f"https://gitlab.com/kicad/libraries/kicad-packages3D/-/raw/{KICAD_VERSION}/"
MODEL_VAR = f"KICAD{KICAD_VERSION.split('.')[0]}_3DMODEL_DIR"


def fetch_models() -> None:
    """Download the stock 3D models the board names, unless already there."""
    for rel in sorted(set(re.findall(r'\(model "\$\{%s\}/([^"]+)"' % MODEL_VAR, "".join((HW / name / f"{name}.kicad_pcb").read_text() for name in (NAME, PLUG_IN))))):
        dst = MODELS / rel
        if dst.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        print(f"fetching {rel}")
        try:
            with urllib.request.urlopen(MODELS_URL + urllib.parse.quote(rel)) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            # Some stock footprints name a model the library does not have.
            print("  not in KiCad's library; that part is drawn without a model")
            continue
        if not data.startswith(b"ISO-10303-21"):
            raise SystemExit(f"{rel}: what came back is not a STEP file")
        dst.write_bytes(data)


def run(*args: str) -> None:
    print("+ kicad-cli", " ".join(args))
    result = subprocess.run(["kicad-cli", *args], capture_output=True, text=True, env={**os.environ, MODEL_VAR: str(MODELS)})
    if result.returncode:
        raise SystemExit(f"kicad-cli {' '.join(args)}\n{result.stdout}{result.stderr}")


def main() -> None:
    require_kicad()
    IMAGES.mkdir(parents=True, exist_ok=True)
    (ROOT / "tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as tmp:
        for name in (NAME, PLUG_IN):
            run("sch", "export", "svg", "--define-var", f"GIT_DESCRIBE={REVISION}", "--output", tmp, str(HW / name / f"{name}.kicad_sch"))
        for src, dst in SHEETS.items():
            # kicad-cli writes the time of the plot into the title.
            svg = re.sub(r"<title>.*?</title>", f"<title>{NAME}: {dst[:-4]}</title>", (pathlib.Path(tmp) / src).read_text(), count=1, flags=re.S)
            (IMAGES / dst).write_text(svg)
            print(f"wrote {(IMAGES / dst).relative_to(ROOT)}")
    fetch_models()
    for png, (name, width, height, view) in RENDERS.items():
        run("pcb", "render", "--output", str(IMAGES / png), "--width", str(width), "--height", str(height), "--quality", "high", "--background", "transparent", "--define-var", f"GIT_DESCRIBE={REVISION}", *view, str(HW / name / f"{name}.kicad_pcb"))
        print(f"wrote {(IMAGES / png).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
