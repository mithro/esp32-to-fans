# ESP32-C3 firmware: Tasmota with the fan driver

Tasmota provides WiFi, MQTT, the web page, OTA and the drivers for DS18B20
and I2C temperature sensors. This directory adds one driver for the board and
the build settings.

**Not yet run on hardware.** It compiles against Tasmota v16.1.0 and the
driver is linked into the image; nothing more has been checked.

```
overlay/xdrv_97_esp32_to_fans.ino   the driver (GPL-3.0-or-later, as Tasmota is)
overlay/user_config_override.h      what is switched on, the pin template, boot-safety checks
overlay/platformio_override.ini     the build environment, tasmota32c3-fans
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
  each fan's measured voltage, current and state are reported. If the fan's
  slot has a voltage board, `FanVoltage<x> <mV>` sets its supply (0 for off, or
  3000 to 12000); without one the command returns an error. The driver
  rewrites every setpoint each second, which is also what tells the
  controller that the ESP32 is alive. `FanClear<x>` clears a latched fault.
* **If the controller does not answer** (it is not programmed, say), PWM and
  tach still work and the voltage commands return an error.
* **State** of each fan: `ok`, `off`, `nopower` (no voltage board and no
  supply: the slot is empty), `nofan`, `stalled` (drawing current but no tach
  pulses, from a fan that has produced pulses before), `short`, `overload`; without the controller `ok`, `stopped` or `notach`.
* **Telemetry.** A `Fans` object in the sensor JSON, and rows on the web page.

Nothing is stored. After a restart every fan is at 100 % and 12 V, which is
also what the hardware does while the ESP32 is in reset. Set other values
with a rule on `System#Boot`. Tying a fan to a temperature is likewise left
to Tasmota's rules.

## Pins

| GPIO | Use |
|---|---|
| 0, 1, 3, 20 | tach, fans 1 to 4 |
| 4, 5, 10, 21 | PWM, fans 1 to 4 |
| 2 | 1-Wire |
| 6, 7 | I2C SDA, SCL |
| 8, 9 | the CH32V203's debug port; untouched |

GPIO20 and GPIO21 are the UART's pins, so the console must stay on the
module's own USB port; the build fails if that changes. Even so, when no USB
host is attached Tasmota moves its console to the UART. The driver then shuts
the UART down as it starts, about a second into boot. Until that moment
GPIO21 is held high, which asks fan 4 for 0 % on its PWM pin.

All four PWM outputs share Tasmota's global PWM timer, which the driver sets
to 25 kHz: any other PWM on this module runs at 25 kHz too.

## Not done

* **Programming the CH32V203 from the ESP32.** The design calls for it; it is
  not written. It means porting a debug-port (RVSWD) flasher into Tasmota,
  which should not be done without a board to try it on. Until then the
  CH32V203 is programmed with a WCH-LinkE on the 4-pin debug header, J4.
* **Clearing faults by itself.** On a voltage board, a latched short or
  overload stays until `FanClear<x>` is sent.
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
* Whether a later `Baudrate` or `SerialConfig` command, with no USB host
  attached, restarts the UART on GPIO20 and GPIO21 and takes fan 4's tach
  and PWM pins back.
* The pin template: that these twenty-two entries are what Tasmota 16.1
  expects for an ESP32-C3.
