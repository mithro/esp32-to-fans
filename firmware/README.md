# ESP32-C3 firmware: Tasmota with the fan driver

Tasmota provides WiFi, MQTT, the web page, OTA and the drivers for DS18B20
and I2C temperature sensors. This directory adds one driver for the board, the
build settings and two small changes to [how Tasmota handles USB](#usb).

**Not yet run on hardware.** It compiles against Tasmota v16.1.0 and the
driver is linked into the image; nothing more has been checked.

```
overlay/xdrv_97_esp32_to_fans.ino   the driver (GPL-3.0-or-later, as Tasmota is)
overlay/user_config_override.h      what is switched on, the pin template, boot-safety checks
overlay/platformio_override.ini     the build environment, tasmota32c3-fans
overlay/usb-always-on.patch         keeps Tasmota's USB on with no computer attached
overlay/usb-no-stall.patch          keeps an unread USB console from stalling the board
build.py                            fetches Tasmota at a pinned commit, adds the overlay, builds
```

## Build

```
uv run firmware/build.py
```

The first run downloads Tasmota and the ESP32 toolchain. It leaves
`firmware/dist/tasmota32c3-fans.factory.bin` (flash a blank module with it at
address 0) and `tasmota32c3-fans.bin` (for an OTA upgrade).

## What the driver does

* **PWM.** 25 kHz on each fan's pin 4. `FanPwm<x> 0..100` sets the duty.
* **Tach.** Counts each fan's pulses and reports rpm, two pulses to a turn.
* **Voltage controller.** If the CH32V203 answers at I2C address `0x16`,
  `FanVoltage<x> <mV>` sets a fan's supply (0 for off, or 3000 to 12000), and
  the fan's measured voltage, current and state are reported. The driver
  rewrites every setpoint each second, which is also what tells the
  controller that the ESP32 is alive. `FanClear<x>` clears a latched fault.
* **Without the controller** (the base build of the board), PWM and tach work
  and the voltage commands return an error.
* **State** of each fan: `ok`, `off`, `nofan`, `stalled` (drawing current but
  no tach pulses, from a fan that has produced pulses before), `short`,
  `overload`; without the controller `ok`, `stopped` or `notach`.
* **Telemetry.** A `Fans` object in the sensor JSON, and rows on the web page.

Nothing is stored. After a restart every fan is at 100 % and 12 V, which is
also what the hardware does while the ESP32 is in reset. Set other values
with a rule on `System#Boot`. Tying a fan to a temperature is likewise left
to Tasmota's rules.

## USB

**The module must appear on USB whenever a computer is plugged in**, however long
it has been running. The board normally runs from 12 V with nothing on USB, so
this is how it is reached when WiFi is not working.

Tasmota as released does not do that. It looks for a USB host for 250 ms as it
starts, and if there is none it switches USB off until the next restart. Two
patches, which `build.py` applies, change that:

| Patch | Does |
|---|---|
| [`usb-always-on.patch`](overlay/usb-always-on.patch) | keeps the USB console with no host attached |
| [`usb-no-stall.patch`](overlay/usb-no-stall.patch) | stops the console from holding the board up while nobody reads it, and from cutting replies short |

[esp32-to-gps](https://github.com/mithro/esp32-to-gps/blob/main/firmware/docs/HWTEST-RESULTS.md#usb-console-faults-2026-11-22-to-2026-12-02)
found the faults and tested the same changes on its boards. **They have not been
tried on this one.**

The factory image also holds Tasmota's own recovery image, safeboot, downloaded
from Tasmota at build time. It has neither change, so USB may be off while it
runs: during an OTA upgrade, or after repeated crashes.

### Testing it

The cable must reach a computer without the module restarting, so use either:

* **the board on its 12 V supply**, with a USB cable ready. Only plug it into a
  computer that is switched on: the board's 5 V reaches the cable;
* **a bare SuperMini on a USB hub with its own power supply**, with the hub's
  cable to the computer unplugged.

1. Power it with no computer connected, and wait at least a minute.
2. Connect the computer. Within a few seconds it should list USB device
   `303a:1001`, on Linux as `/dev/ttyACM*`.
3. Open that port and send `Status 0`. Every reply from `STATUS` to `STATUS11`
   should arrive whole.
4. Disconnect the computer, wait, and connect it again. It should come back each
   time.
5. Leave it connected with no program reading the port. The web page should
   still answer at once.

If USB does not come up, the chip's own loader always has it: hold **BOOT**
while plugging it in.

## Pins

| GPIO | Use |
|---|---|
| 0, 1, 3, 20 | tach, fans 1 to 4 |
| 4, 5, 10, 21 | PWM, fans 1 to 4 |
| 2 | 1-Wire |
| 6, 7 | I2C SDA, SCL |
| 8, 9 | the CH32V203's debug port; untouched |

GPIO20 and GPIO21 are the UART's pins, so the console must stay on the
module's own USB port. The build fails if that changes, and the
[USB patch](#usb) keeps it there with no computer attached. The boot ROM still
prints on GPIO21, and leaves it high until the driver takes the pin about a
second into boot. Until that moment fan 4 is asked for 0 % on its PWM pin.

All four PWM outputs share Tasmota's global PWM timer, which the driver sets
to 25 kHz: any other PWM on this module runs at 25 kHz too.

## Not done

* **Programming the CH32V203 from the ESP32.** The design calls for it; it is
  not written. It means porting a debug-port (RVSWD) flasher into Tasmota,
  which should not be done without a board to try it on. Until then the
  CH32V203 is programmed with a WCH-LinkE on the 4-pin debug header, J4.
* **Clearing faults by itself.** A latched short or overload stays until
  `FanClear<x>` is sent.
* **Home Assistant discovery** beyond what Tasmota's own integration makes of
  the sensor JSON.

## Not yet verified

* Everything on hardware, including that Tasmota's PWM runs at 25 kHz on an
  ESP32-C3, that the tach inputs count cleanly, and that the module boots
  reliably with the 1-Wire bus on GPIO2 and the debug lines on GPIO8 and 9.
* `FanVoltage<x>` cannot report a failed write: Tasmota 16.1's
  `I2cWriteBuffer()` does not look at the bus's answer. If the controller
  does not acknowledge, the command still replies as if it worked, and the
  next one-second poll either rewrites the setpoint or marks the controller
  gone.
* The pin template: that these twenty-two entries are what Tasmota 16.1
  expects for an ESP32-C3.
