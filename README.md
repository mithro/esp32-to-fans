# esp32-to-fans

> [!CAUTION]
> **AI in use, use at own risk.**

A small board that runs four **12 V fans** from one 12 V barrel-jack supply,
with an **ESP32-C3 SuperMini** running Tasmota for WiFi. Each fan header takes
a 3-pin or a 4-pin fan and gives it a variable supply voltage, the 25 kHz PWM
signal and tach sensing. Headers for 1-Wire and I2C temperature sensors let it
set fan speeds from temperature.

This is a sibling of [esp32-to-433mhz](https://github.com/mithro/esp32-to-433mhz)
and [esp32-to-gps](https://github.com/mithro/esp32-to-gps) and follows their
layout.

![Block diagram of the fan controller](docs/images/block-diagram.svg)

## Status

**Design only. Nothing here has been built or tested.**

| Step | State |
|---|---|
| 1. Design | written, [awaiting review](docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md) |
| 2. Schematic | generated, passes KiCad's rules check, reviewed |
| 3. PCB layout | placed and autorouted, passes KiCad's design rule check; footprints and pinouts compared with the parts' datasheets (the jack's slots and handedness need a real part) |
| 3b. Fab packages | built by `scripts/export_manufacturing.py`; **JLCPCB's placement preview and NextPCB's quote not yet checked** |
| 4. CH32V203 firmware | [written](firmware-mcu/README.md): control core passes its host tests, the image builds; **not run on hardware** |
| 5. Tasmota driver | [written](firmware/README.md): builds against Tasmota v16.1.0; **not run on hardware**; programming the CH32V203 from the ESP32 is not written |
| 6. Bench confirmation on a rev0 board | not started |

## How it works

The board has two parts.

* **Base, always fitted.** The ESP32-C3 SuperMini drives each fan's PWM pin
  through a small FET and reads each fan's tach. It also carries the 1-Wire and
  I2C sensor headers.
* **Voltage section, optional.** A CH32V203 microcontroller runs one small
  buck converter per fan, measuring each fan's voltage and current and
  adjusting until the voltage matches what the ESP32 asked for. It also flags
  a missing fan, a shorted header and a sagging 12 V supply. The ESP32
  programs and resets it over its two-wire debug port.

Each fan has a bypass jumper from 12 V to its supply pin. With the voltage
section left off and the jumpers closed, 4-pin fans are still controlled by
PWM and 3-pin fans run at full speed.

The [design document](docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md)
has the circuit of one channel, the parts, the pin assignments, what was
considered and rejected, and the list of things not yet verified.

## The schematic

The KiCad 10 project is `hardware/esp32-to-fans`. It has three sheets:

* the root sheet: power input, the 5 V supply, the ESP32-C3 SuperMini with its
  pull-ups, and the sensor headers;
* `voltage_controller`: the CH32V203 and its support parts;
* `fan_channel`: one fan's buck converter, sensing, tach input, PWM driver and
  header. It is drawn once and used four times, as Fan 1 to Fan 4.

Circuits are drawn with wires and power symbols; signals that pass between
sheets use labels. Each part carries its JLCPCB part number in an `LCSC`
field.

## The board

An 88 x 66 mm two-layer board, laid out so that power runs one way:

* **Top left, in a line:** barrel jack on the left edge, fuse,
  reverse-polarity FET, TVS diode and bulk capacitor.
* **One piece of +12 V copper** on the top layer, from the input parts and
  the regulator down to a bar across the top of the four fan channels. No
  track or via of another net is allowed through it, except along the bottom
  1.2 mm of the bar, where the gate pads of the four switches are.
* **Each fan channel is a column under the bar:** input capacitor and switch
  on the bar, then the diode, inductor and output capacitors, and the fan
  header on the bottom edge. The switched current loop is about 4 mm across.
  Gate drive, sense, tach and PWM parts are in a second column beside it.
* **The CH32V203** is above the channels, with each decoupling capacitor
  beside the pin it serves.
* **The SuperMini** is on the right, its USB-C connector over the right-hand
  edge and no copper under its antenna.
* **Sensor headers** are on the top edge; the debug header is below the jack.

![3D render of the top of the board](docs/images/esp32-to-fans-3d-top.png)

`scripts/generate_pcb.py` builds the board from the schematic: it takes the
parts and nets from KiCad's netlist, places each part at a position listed in
the script, and adds the outline, the +12 V copper, a ground pour on both
layers joined by a grid of vias, and the design rules. It puts each reference label
beside its part where there is room and hides the few that have none. Tracks
are 1.2 mm for the 12 V input nets, 0.8 mm for each fan's switching, output
and ground-return nets, 0.4 mm for the 5 V and 3.3 V supplies and 0.25 mm for
signals. Where the autorouter left a track narrower than that, the script
widens it wherever other copper leaves room. They come
from the [Freerouting](https://github.com/freerouting/freerouting)
autorouter, whose result is committed in `hardware/esp32-to-fans/routing/`,
so regenerating the board does not run the autorouter. The +12 V net is not
given to the autorouter: the script lays its copper, and the autorouter is
kept out of that area and from under each channel's switch node and inductor.

## Regenerating

Everything under `hardware/` and `docs/images/` is generated by the scripts in
`scripts/`, so edit the scripts rather than the files. They need only
[uv](https://docs.astral.sh/uv/) and, for the schematic, Docker:

```
uv run scripts/draw_block_diagram.py
uv run scripts/in_kicad.py python3 scripts/generate_schematic.py
uv run scripts/in_kicad.py python3 scripts/verify_schematic.py
uv run scripts/in_kicad.py python3 scripts/generate_pcb.py
uv run scripts/in_kicad.py python3 scripts/verify_pcb.py
```

To build the manufacturing package (Gerbers, drill files, and a BOM and
placement file for each of JLCPCB and NextPCB, for the full build and for the
base build without the voltage controller) in `dist/`:

```
uv run scripts/in_kicad.py python3 scripts/export_manufacturing.py
```

The SuperMini, the pin headers and the jumpers are left out of the BOM: they
are fitted by hand. Check JLCPCB's placement preview part by part before
ordering; the rotation corrections in the script have not been checked
against it.

After moving a part or changing the netlist, route the board again and commit
the new routing with the change:

```
uv run scripts/in_kicad.py python3 scripts/generate_pcb.py --dsn
uv run scripts/route_pcb.py
uv run scripts/in_kicad.py python3 scripts/generate_pcb.py
```

`route_pcb.py` downloads a pinned release of Freerouting into `tmp/` and
checks it against the published SHA-256. The autorouter can give a different
result on each run, which is why its result is committed.

The schematic's symbols are copied from KiCad's stock libraries and checked
with `kicad-cli`, so both scripts must run under one KiCad release: 10.0.9,
the latest stable release when this was written. `in_kicad.py` runs a command
inside the official `kicad/kicad:10.0.9` Docker image with the repository
mounted; the scripts refuse to run under any other version.

`verify_schematic.py` makes four checks:

* what the generator produces now matches the committed files;
* KiCad's electrical rules check reports nothing at any severity (unconnected
  pins, dangling wires and labels, undriven supplies);
* KiCad's own netlist matches the one the generator intended, pin for pin;
* no text overlaps other text, a symbol or a wire, and no wire runs through a
  symbol. This last check works from estimated text sizes, so the sheets
  still need looking at after a change.

It defines the title block's `GIT_DESCRIBE` variable; a bare
`kicad-cli sch erc` reports that variable as unresolved.

`verify_pcb.py` checks that the board, its project file and the autorouter's
input regenerate identically, and that KiCad's design rule check, run at every
severity with schematic parity, reports no violations, no unconnected pads and
no differences from the schematic. It also checks that the +12 V copper fills
as a single piece, and that no power net has a track narrower than its class
allows (one exception, the microcontroller's analogue supply, is listed in
the script with its reason), and that no more than 150 mm of signal track is
narrower than 0.25 mm. Two checks are switched off, with the
reason, in `generate_pcb.py`: both are about footprint library tables that do
not exist in the build image.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
