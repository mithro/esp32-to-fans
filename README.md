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
| 3b. Fab packages | Gerbers, BOM and placement files for JLCPCB and NextPCB; **JLCPCB's placement preview and NextPCB's quote not yet checked** |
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

The KiCad 10 project is `hardware/esp32-to-fans`. It has three sheets. Each
part carries its JLCPCB part number in an `LCSC` field.

### Root sheet

Power input (jack, 3 A resettable fuse, reverse-polarity FET, TVS diode), the
5 V regulator for the SuperMini, the SuperMini with its pull-ups, and the
sensor headers.

![Root sheet of the schematic](docs/images/schematic-root.svg)

### Voltage controller

The CH32V203 and its support parts. It measures each fan's voltage and
current and the 12 V input, and drives the four buck converters. The whole
sheet can be left unfitted.

![Voltage controller sheet of the schematic](docs/images/schematic-voltage-controller.svg)

### Fan channel

One fan's buck converter, voltage and current sensing, tach input, PWM driver
and header. It is drawn once and used four times, as Fan 1 to Fan 4; this is
Fan 1.

![Fan channel sheet of the schematic, as Fan 1](docs/images/schematic-fan-channel.svg)

## The board

An 88 x 66 mm two-layer board with a mounting hole in each corner.

![The board from its front left corner, with its parts](docs/images/esp32-to-fans-3d-iso.png)

The SuperMini plugs into the two rows of holes on the right; it and the
fuse (F1) are not drawn.

Power runs one way across the board:

* **Top left, in a line:** barrel jack on the left edge, fuse,
  reverse-polarity FET, TVS diode and bulk capacitor.
* **One piece of +12 V copper** on the top layer, from the input parts and
  the regulator down to a bar across the top of the four fan channels.
* **Each fan channel is a column under the bar:** input capacitor and switch
  on the bar, then the diode, inductor and output capacitors, and the fan
  header on the bottom edge. The switched current loop is about 4 mm across.
  Gate drive, sense, tach and PWM parts are in a second column beside it.
  A white box on the silkscreen, titled FAN 1 to FAN 4, encloses each
  channel's parts, so one to four channels can be fitted. Their references
  share their last two digits: R106, R206, R306 and R406 are the same part
  of fans 1 to 4.
* **The CH32V203** is above the channels, with each decoupling capacitor
  beside the pin it serves.
* **The SuperMini** is on the right, its USB-C connector over the right-hand
  edge and no copper under its antenna.
* **Sensor headers** are on the top edge; the debug header is below the jack.
* **The revision** is on the silkscreen under the board's name, as
  `git describe` gave it when the Gerbers were made, for example
  `v0.0-63-g4dd07af`. The pictures here show `rev0` in its place.

![The board from above](docs/images/esp32-to-fans-3d-top.png)

Tracks are 1.2 mm for the 12 V input, 0.8 mm for each fan's switching, output
and ground-return nets, 0.4 mm for the 5 V and 3.3 V supplies and 0.25 mm for
signals. Both layers carry a ground pour, joined by a grid of vias.

### Connectors

| Connector | Use | Pins |
|---|---|---|
| J1 | 12 V input, 5.5 x 2.1 mm barrel jack | centre positive |
| J101, J201, J301, J401 | Fans 1 to 4, 4-pin fan header; a 3-pin fan fits pins 1 to 3 | 1 ground, 2 supply, 3 tach, 4 PWM |
| J2 | I2C sensors | 1 3.3 V, 2 ground, 3 SDA, 4 SCL |
| J3 | 1-Wire sensors | 1 3.3 V, 2 data, 3 ground |
| J4 | CH32V203 debug port | 1 3.3 V, 2 ground, 3 SWDIO, 4 SWCLK |
| JP101, JP201, JP301, JP401 | Bypass: 12 V straight to that fan's supply pin | |

### SuperMini pins

| GPIO | Use |
|---|---|
| 4, 5, 10, 21 | PWM for fans 1 to 4 |
| 0, 1, 3, 20 | Tach from fans 1 to 4 |
| 6, 7 | I2C SDA, SCL: sensors and the CH32V203 |
| 2 | 1-Wire |
| 8, 9 | CH32V203 debug port, SWDIO and SWCLK |

### Limits

* 12 V input, 3 A in total at 25 °C and 2.3 A at 50 °C, set by the fuse.
* 0.7 A continuous per fan through the voltage section.

### Two ways to build it

* **Full:** everything fitted, 116 assembled parts.
* **Base:** without the voltage section, 45 assembled parts. Each current
  sense resistor is replaced by a 0 Ω link and each bypass jumper is closed.

In both, the SuperMini, the pin headers and the jumpers are fitted by hand.

The files under `hardware/` and `docs/images/` are generated; see
[docs/regenerating.md](docs/regenerating.md) before changing them.

## Licence

Apache 2.0. See [LICENSE](LICENSE).
