# esp32-to-fans

> [!CAUTION]
> **AI in use, use at own risk.**

A WiFi controller for four **12 V fans**, built around an **ESP32-C3
SuperMini** running Tasmota. Each fan can have its own plug-in **voltage
board**, which sets that fan's supply voltage.

![The base board from its front left corner, with its parts](docs/images/esp32-to-fans-3d-iso.png)

> [!WARNING]
> **Design only. Neither board has been built or tested yet.** See
> [Status](#status).

## At a glance

| | |
|---|---|
| Fans | 4, each a 3-pin or 4-pin 12 V PC fan |
| Speed control | PWM on pin 4 (25 kHz); supply voltage, with a voltage board |
| Speed sensing | tach on every fan |
| Measured on every fan | supply voltage and current, with or without a voltage board |
| Fault detection | missing fan, overload, sagging 12 V supply; with a voltage board, a shorted header is also switched off |
| Temperature sensors | headers for I2C and 1-Wire sensors |
| Supply | 12 V DC, 5.5 x 2.1 mm barrel jack, centre positive |
| Current | 0.7 A continuous per fan; 3 A in total at 25 °C, 2.3 A at 50 °C |
| Protection | resettable fuse, reverse polarity, over-voltage clamp |
| Size | base 88 x 66 mm with four M3 mounting holes; voltage board 17.8 x 28.7 mm; both two layers |
| Network | WiFi, through the SuperMini |

## How it works

![Block diagram of the fan controller](docs/images/block-diagram.svg)

There are two boards.

| Board | How many | What it does |
|---|---|---|
| **Base** | one | Runs everything: the SuperMini drives each fan's PWM pin, reads each fan's tach, and reads the temperature sensors. A CH32V203 microcontroller measures each fan's voltage and current, and controls the voltage boards. |
| **Voltage board** | none to four | A small buck converter for one fan. It holds the supply voltage the SuperMini asks for. |

The base has a slot for each fan. Each slot takes **one** of these:

| In the slot | Fan supply | 4-pin fan | 3-pin fan |
|---|---|---|---|
| a voltage board | 0, or 3 to 12 V, set by the SuperMini | PWM and voltage control | voltage control |
| a jumper cap across **12V** and **FAN** | 12 V | PWM control | full speed |
| nothing | none | off | off |

Tach, PWM, and the voltage and current readings work the same in every case.

## Connectors

![The base board from above](docs/images/esp32-to-fans-3d-top.png)

The SuperMini plugs into the two rows of holes on the right, with its USB-C
connector over the board edge. It and the fuse (F1) are not drawn.

| Connector | Use | Pins |
|---|---|---|
| J1 | 12 V input | centre positive |
| J101, J201, J301, J401 | fans 1 to 4 | 1 ground, 2 supply, 3 tach, 4 PWM |
| J2 | I2C sensors | 1 3.3 V, 2 ground, 3 SDA, 4 SCL |
| J3 | 1-Wire sensors | 1 3.3 V, 2 data, 3 ground |
| J4 | CH32V203 debug port | 1 3.3 V, 2 ground, 3 SWDIO, 4 SWCLK |
| J102, J202, J302, J402 | slots 1 to 4, power end | 1 12 V, 2 fan supply |
| J103, J203, J303, J403 | slots 1 to 4, control end | 1 drive, 2 board detect, 3 ground, 4 ground |

* A 3-pin fan plugs onto pins 1 to 3 of a fan header.
* The fan headers follow Intel's 4-wire fan specification.

### Voltage boards

| Top | Underside |
|---|---|
| ![The voltage board from above](docs/images/voltage-board-3d-top.png) | ![The voltage board from below, with its socket and its pins](docs/images/voltage-board-3d-bottom.png) |

* The board lies flat over its slot. Plug it in with the **arrow pointing at
  the fan's header**, like the arrow in the slot.
* Turned round, it cannot go on at both ends: the slot has pins at the 12 V end
  and a socket at the other, and the board has the opposite. **The 12 V end
  alone still accepts a turned board**, which then hangs out over the 12 V input
  and gives the fan nearly the full 12 V, unregulated.
* **It must lie square, with no pin left beside a hole.** A board at a
  slight angle (about 6°) can go in one hole along at the control end if there is
  no voltage board beside it on that side. Slots 1 and 4 always have a free
  side. The fan then stays off with a fault, or its voltage is not
  controlled.
* The base detects each board, so any mix of voltage boards and jumper caps
  works.
* **Switch the 12 V off** before changing what is in a slot.
* **A slot with a jumper cap has no short-circuit protection of its own**, only
  the fuse for the whole board. An overload there is reported, not switched off.
  A shorted fan or lead will probably burn out that fan's current sense
  resistor (R106, R206, R306 or R406) before the fuse opens.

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
| `FanVoltage<x> <mV>` | sets fan x's supply: 0 for off, or 3000 to 12000; needs a voltage board in slot x |
| `FanClear<x>` | clears fan x's latched fault |

* Each fan's rpm, voltage, current and state, and whether its slot has a
  voltage board, are in Tasmota's sensor JSON (the `Fans` object). Its web page
  shows all but the last.
* States: `ok`, `off`, `nopower` (nothing in the slot), `nofan`, `stalled`,
  `short`, `overload`; if the CH32V203 does not answer, `ok`, `stopped`,
  `notach`.
* Nothing is stored: after a restart every fan is at 100 % and 12 V.
* Until the CH32V203 is programmed, voltage boards keep their fans off. Fans on
  a jumper cap run.
* Tie a fan to a temperature with Tasmota's rules.

### Firmware

| Chip | Firmware | Programmed |
|---|---|---|
| ESP32-C3 SuperMini | [Tasmota with the fan driver](firmware/README.md) | over its USB-C port, then over WiFi |
| CH32V203 | [fan supply controller](firmware-mcu/README.md) | with a WCH-LinkE on J4; programming it from the SuperMini is not written yet |

## Finding parts on the board

* A white box on the silkscreen, titled **FAN 1** to **FAN 4**, encloses each
  fan's parts.
* Part numbers are `XYZZ`: `X` is the kind of part, `Y` the fan, `ZZ` the part
  within the fan. R106, R206, R306 and R406 are the same part of fans 1 to 4.
* 8 labels are left off the base's silkscreen for lack of room: C4, C10, C13,
  C15, C16, FB1, R7 and R8. Find those in the
  [KiCad board](hardware/esp32-to-fans/esp32-to-fans.kicad_pcb) file. The voltage
  board has all of its labels.
* In each slot, **DRV** is the drive to the voltage board and **DET** the pin
  that detects it.
* J2, J3 and J4 are titled **I2C**, **1-WIRE** and **CH32 DEBUG**, with each
  pin's signal beside it; DQ is 1-Wire data, DIO and CLK are SWDIO and SWCLK.
* The project's name is printed up both side margins of the base and on the
  underside of the voltage board, with the revision beside it, as `git describe` gave it when the board was made, for example
  `v0.0-63-g4dd07af`. The pictures here show `rev0`.

## Getting one made

Both boards are designed for assembly by **JLCPCB** or **NextPCB**. Every part
was found in both houses' stores; NextPCB's by part number only.

### What to order

| Board | Order | Assembled parts |
|---|---|---|
| **Base** | one | 84 |
| **Voltage board** | one for each fan whose supply voltage you want to control | 10 |

They are separate designs, so they are two orders.

### Files

They are on the [latest release](https://github.com/mithro/esp32-to-fans/releases/latest),
which the [CI workflow](.github/workflows/ci.yml) rebuilds on every push to
`main`.

| Base | For |
|---|---|
| [`esp32-to-fans-gerbers.zip`](https://github.com/mithro/esp32-to-fans/releases/latest/download/esp32-to-fans-gerbers.zip) | the bare board, either house |
| [`esp32-to-fans-bom-jlcpcb.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/esp32-to-fans-bom-jlcpcb.csv) | JLCPCB: parts |
| [`esp32-to-fans-cpl-jlcpcb.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/esp32-to-fans-cpl-jlcpcb.csv) | JLCPCB: placement |
| [`esp32-to-fans-bom.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/esp32-to-fans-bom.csv) | NextPCB: parts, with manufacturer part numbers |
| [`esp32-to-fans-pos.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/esp32-to-fans-pos.csv) | NextPCB: placement |

| Voltage board | For |
|---|---|
| [`voltage-board-gerbers.zip`](https://github.com/mithro/esp32-to-fans/releases/latest/download/voltage-board-gerbers.zip) | the bare board, either house |
| [`voltage-board-bom-jlcpcb.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/voltage-board-bom-jlcpcb.csv) | JLCPCB: parts |
| [`voltage-board-cpl-jlcpcb.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/voltage-board-cpl-jlcpcb.csv) | JLCPCB: placement |
| [`voltage-board-bom.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/voltage-board-bom.csv) | NextPCB: parts, with manufacturer part numbers |
| [`voltage-board-pos.csv`](https://github.com/mithro/esp32-to-fans/releases/latest/download/voltage-board-pos.csv) | NextPCB: placement |

### Parts to fit by hand

| Part | What |
|---|---|
| U3 | ESP32-C3 SuperMini, on its own pin headers |
| J2, J3, J4 | 2.54 mm pin headers |
| J102 to J402 | the slots' power ends: 2-pin 2.54 mm pin headers |
| J103 to J403 | the slots' control ends: 4-pin 2.54 mm **sockets**, 8.5 mm high |
| jumper caps | one for each slot without a voltage board |
| J1 of each voltage board | 2-pin 2.54 mm **socket**, 8.5 mm high, on the underside |
| J2 of each voltage board | 4-pin 2.54 mm pin header, on the underside |

### Before ordering

These have not been checked:

* **JLCPCB's placement preview.** Check every part's rotation in it; the
  corrections in the [placement files](#files) come from a community table.
* **NextPCB's quote.** Its parts were found in its store by part number only.
* **The barrel jack's fit.** The [footprint](hardware/esp32-to-fans/fans.pretty/BarrelJack_DC-005C-20A.kicad_mod)'s slots are looser than the
  drawing recommends; try a real jack on a printed footprint.
* **The voltage board's fit in its slot.** A script checks that it meets the slot
  the right way round and cannot go on at both ends turned round, but no pair
  has been plugged together.
* **The SuperMini's antenna position**, which comes from a third-party
  drawing.

## Status

| Step | State |
|---|---|
| Design | written, [awaiting review](docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md) |
| Schematics: [base](hardware/esp32-to-fans/esp32-to-fans.kicad_sch), [voltage board](hardware/voltage-board/voltage-board.kicad_sch) | pass KiCad's rules check; not reviewed since the split into two boards |
| Boards: [base](hardware/esp32-to-fans/esp32-to-fans.kicad_pcb), [voltage board](hardware/voltage-board/voltage-board.kicad_pcb) | placed and autorouted, pass KiCad's design rule check; the soldered parts' footprints compared with their datasheets |
| [Manufacturing files](#files) | built; not yet checked with either house |
| CH32V203 firmware | [written](firmware-mcu/README.md): its control logic passes its host tests and the image builds; **not run on hardware** |
| Tasmota driver | [written](firmware/README.md): builds against Tasmota v16.1.0; **not run on hardware** |
| A working board on the bench | not started |

## Schematic

There is a KiCad 10 project for each board. Each part carries its JLCPCB part
number.

| Board | Project | Directory |
|---|---|---|
| Base | [`esp32-to-fans.kicad_pro`](hardware/esp32-to-fans/esp32-to-fans.kicad_pro) | [`hardware/esp32-to-fans`](hardware/esp32-to-fans) |
| Voltage board | [`voltage-board.kicad_pro`](hardware/voltage-board/voltage-board.kicad_pro) | [`hardware/voltage-board`](hardware/voltage-board) |

| Sheet | Contents |
|---|---|
| [Base: root](hardware/esp32-to-fans/esp32-to-fans.kicad_sch) | power input, 5 V regulator, SuperMini, sensor headers |
| [Base: voltage controller](hardware/esp32-to-fans/voltage_controller.kicad_sch) | the CH32V203 and its support parts |
| [Base: fan channel](hardware/esp32-to-fans/fan_channel.kicad_sch) | fan header, slot, voltage and current sensing, tach input and PWM driver; used four times |
| [Voltage board](hardware/voltage-board/voltage-board.kicad_sch) | buck converter and connectors |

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

<details open>
<summary>Voltage board</summary>

![Schematic of the voltage board](docs/images/schematic-voltage-board.svg)
</details>

## More

| | |
|---|---|
| [Design document](docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md) | the circuit, the parts and why, what was rejected, what is not yet verified |
| [Regenerating the files](docs/regenerating.md) | the hardware files are generated by [scripts](scripts); read this before changing them |
| [esp32-to-433mhz](https://github.com/mithro/esp32-to-433mhz), [esp32-to-gps](https://github.com/mithro/esp32-to-gps) | sibling boards |

## Licence

Apache 2.0. See [LICENSE](LICENSE).
