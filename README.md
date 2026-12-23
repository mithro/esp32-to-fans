# esp32-to-fans

> [!CAUTION]
> **AI in use, use at own risk.**

A WiFi controller for four **12 V fans**, built around an **ESP32-C3
SuperMini** running Tasmota.

![The board from its front left corner, with its parts](docs/images/esp32-to-fans-3d-iso.png)

> [!WARNING]
> **Design only. No board has been built or tested yet.** See
> [Status](#status).

## At a glance

| | |
|---|---|
| Fans | 4, each a 3-pin or 4-pin 12 V PC fan |
| Speed control | PWM on pin 4 (25 kHz); supply voltage, with the voltage section |
| Speed sensing | tach on every fan |
| Fault detection | missing fan, shorted header, sagging 12 V supply, with the voltage section |
| Temperature sensors | headers for I2C and 1-Wire sensors |
| Supply | 12 V DC, 5.5 x 2.1 mm barrel jack, centre positive |
| Current | 0.7 A continuous per fan; 3 A in total at 25 °C, 2.3 A at 50 °C |
| Protection | resettable fuse, reverse polarity, over-voltage clamp |
| Size | 88 x 66 mm, two layers, four M3 mounting holes |
| Network | WiFi, through the SuperMini |

## How it works

![Block diagram of the fan controller](docs/images/block-diagram.svg)

The board has two sections.

| Section | Fitted | What it does |
|---|---|---|
| **Base** | always | The SuperMini drives each fan's PWM pin, reads each fan's tach, and reads the temperature sensors. |
| **Voltage section** | optional | A CH32V203 microcontroller runs one small buck converter per fan. It measures each fan's voltage and current and holds the voltage the SuperMini asks for. |

What each kind of fan gets:

| Fan | Base only | With the voltage section |
|---|---|---|
| 4-pin | PWM speed control, tach | PWM and voltage control, tach, fault detection |
| 3-pin | full speed, tach | voltage speed control, tach, fault detection |

## Connectors

![The board from above](docs/images/esp32-to-fans-3d-top.png)

The SuperMini plugs into the two rows of holes on the right, with its USB-C
connector over the board edge. It and the fuse (F1) are not drawn.

| Connector | Use | Pins |
|---|---|---|
| J1 | 12 V input | centre positive |
| J101, J201, J301, J401 | fans 1 to 4 | 1 ground, 2 supply, 3 tach, 4 PWM |
| J2 | I2C sensors | 1 3.3 V, 2 ground, 3 SDA, 4 SCL |
| J3 | 1-Wire sensors | 1 3.3 V, 2 data, 3 ground |
| J4 | CH32V203 debug port | 1 3.3 V, 2 ground, 3 SWDIO, 4 SWCLK |
| JP101, JP201, JP301, JP401 | bypass jumper for fans 1 to 4 | |

* A 3-pin fan plugs onto pins 1 to 3 of a fan header.
* The fan headers follow Intel's 4-wire fan specification.

### Bypass jumpers

| Jumper | Fan supply |
|---|---|
| open | set by the voltage section |
| closed | 12 V directly |

Closing a jumper is safe with the voltage section fitted.

### SuperMini pins

| GPIO | Use |
|---|---|
| 4, 5, 10, 21 | PWM for fans 1 to 4 |
| 0, 1, 3, 20 | tach from fans 1 to 4 |
| 6, 7 | I2C SDA and SCL: sensors and the CH32V203 |
| 2 | 1-Wire |
| 8, 9 | CH32V203 debug port, SWDIO and SWCLK |

## Using it

The SuperMini runs Tasmota with a driver for this board. **The firmware has
not been run on hardware.**

| Command | Does |
|---|---|
| `FanPwm<x> 0..100` | sets fan x's PWM duty in percent |
| `FanVoltage<x> <mV>` | sets fan x's supply: 0 for off, or 3000 to 12000; needs the voltage section |
| `FanClear<x>` | clears fan x's latched fault |

* Each fan's rpm, voltage, current and state are in Tasmota's sensor JSON
  (the `Fans` object) and on its web page.
* States: `ok`, `off`, `nofan`, `stalled`, `short`, `overload`; without the
  voltage section `ok`, `stopped`, `notach`.
* Nothing is stored: after a restart every fan is at 100 % and 12 V.
* Tie a fan to a temperature with Tasmota's rules.

### Firmware

| Chip | Firmware | Programmed |
|---|---|---|
| ESP32-C3 SuperMini | [Tasmota with the fan driver](firmware/README.md) | over its USB-C port, then over WiFi |
| CH32V203 | [voltage controller](firmware-mcu/README.md) | with a WCH-LinkE on J4; programming it from the SuperMini is not written yet |

## Finding parts on the board

* A white box on the silkscreen, titled **FAN 1** to **FAN 4**, encloses each
  fan's parts.
* Part numbers are `XYZZ`: `X` is the kind of part, `Y` the fan, `ZZ` the part
  within the fan. R106, R206, R306 and R406 are the same part of fans 1 to 4.
* 28 labels are left off the silkscreen for lack of room, among them Q x03,
  R x02, R x05, R x07 and R x08 of every fan. Find those in the [KiCad board](hardware/esp32-to-fans/esp32-to-fans.kicad_pcb)
  file.
* J2, J3 and J4 are titled **I2C**, **1-WIRE** and **CH32 DEBUG**, with each
  pin's signal beside it; DQ is 1-Wire data, DIO and CLK are SWDIO and SWCLK.
* The board's name is printed up both side margins, with the revision beside
  it, as `git describe` gave it when the board was made, for example
  `v0.0-63-g4dd07af`. The pictures here show `rev0`.

## Getting one made

The board is designed for assembly by **JLCPCB** or **NextPCB**. Every part
was found in both houses' stores; NextPCB's by part number only.

### Choose a build

| Build | Assembled parts | You get |
|---|---|---|
| **Full** | 116 | everything in the table above |
| **Base** | 45 | no voltage section: each current sense resistor is replaced by a 0 Ω link, and all four bypass jumpers must be closed |

### Files

Every run of the [CI workflow](.github/workflows/ci.yml) builds these files and
attaches them as `esp32-to-fans-manufacturing`. The links go to the list of
successful runs on `main`: open the newest and download it from there. The
base build's files have `base` in place of `full`.

| File | For |
|---|---|
| [`esp32-to-fans-gerbers.zip`](https://github.com/mithro/esp32-to-fans/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess) | the bare board, either house |
| [`esp32-to-fans-full-bom-jlcpcb.csv`](https://github.com/mithro/esp32-to-fans/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess) | JLCPCB: parts |
| [`esp32-to-fans-full-cpl-jlcpcb.csv`](https://github.com/mithro/esp32-to-fans/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess) | JLCPCB: placement |
| [`esp32-to-fans-full-bom.csv`](https://github.com/mithro/esp32-to-fans/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess) | NextPCB: parts, with manufacturer part numbers |
| [`esp32-to-fans-full-pos.csv`](https://github.com/mithro/esp32-to-fans/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess) | NextPCB: placement |

### Parts to fit by hand

| Part | What |
|---|---|
| U3 | ESP32-C3 SuperMini, on its own pin headers |
| J2, J3, J4 | 2.54 mm pin headers |
| JP101 to JP401 | 2-pin 2.54 mm headers with jumper caps |

### Before ordering

These have not been checked:

* **JLCPCB's placement preview.** Check every part's rotation in it; the
  corrections in the [placement file](https://github.com/mithro/esp32-to-fans/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess) come from a community table.
* **NextPCB's quote.** Its parts were found in its store by part number only.
* **The barrel jack's fit.** The [footprint](hardware/esp32-to-fans/fans.pretty/BarrelJack_DC-005C-20A.kicad_mod)'s slots are looser than the
  drawing recommends; try a real jack on a printed footprint.
* **The SuperMini's antenna position**, which comes from a third-party
  drawing.

## Status

| Step | State |
|---|---|
| Design | written, [awaiting review](docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md) |
| [Schematic](hardware/esp32-to-fans/esp32-to-fans.kicad_sch) | passes KiCad's rules check, reviewed |
| [Board](hardware/esp32-to-fans/esp32-to-fans.kicad_pcb) | placed and autorouted, passes KiCad's design rule check; footprints compared with the parts' datasheets |
| [Manufacturing files](#files) | built; not yet checked with either house |
| CH32V203 firmware | [written](firmware-mcu/README.md): its control logic passes its host tests and the image builds; **not run on hardware** |
| Tasmota driver | [written](firmware/README.md): builds against Tasmota v16.1.0; **not run on hardware** |
| A working board on the bench | not started |

## Schematic

The KiCad 10 project,
[`esp32-to-fans.kicad_pro`](hardware/esp32-to-fans/esp32-to-fans.kicad_pro), is in
[`hardware/esp32-to-fans`](hardware/esp32-to-fans). Each part carries its
JLCPCB part number.

| Sheet | Contents |
|---|---|
| [Root](hardware/esp32-to-fans/esp32-to-fans.kicad_sch) | power input, 5 V regulator, SuperMini, sensor headers |
| [Voltage controller](hardware/esp32-to-fans/voltage_controller.kicad_sch) | the CH32V203 and its support parts |
| [Fan channel](hardware/esp32-to-fans/fan_channel.kicad_sch) | buck converter, sensing, tach input, PWM driver and header; used four times |

<details>
<summary>Root sheet</summary>

![Root sheet of the schematic](docs/images/schematic-root.svg)
</details>

<details>
<summary>Voltage controller</summary>

![Voltage controller sheet of the schematic](docs/images/schematic-voltage-controller.svg)
</details>

<details open>
<summary>Fan channel (shown as Fan 1)</summary>

![Fan channel sheet of the schematic, as Fan 1](docs/images/schematic-fan-channel.svg)
</details>

## More

| | |
|---|---|
| [Design document](docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md) | the circuit, the parts and why, what was rejected, what is not yet verified |
| [Regenerating the files](docs/regenerating.md) | the hardware files are generated by [scripts](scripts); read this before changing them |
| [esp32-to-433mhz](https://github.com/mithro/esp32-to-433mhz), [esp32-to-gps](https://github.com/mithro/esp32-to-gps) | sibling boards |

## Licence

Apache 2.0. See [LICENSE](LICENSE).
