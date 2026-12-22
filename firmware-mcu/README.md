# CH32V203 firmware: the voltage controller

Runs the four buck converters under closed-loop control and answers the ESP32
over I2C. It does fan power and nothing else; PWM and tach stay on the ESP32.

**Not yet run on hardware.** The control core passes its host tests against a
model of the converters, and the whole firmware compiles to a 3.6 kB image.
The hardware layer (`src/main.c`) has never met a chip: its register
sequences follow WCH's reference manual and ch32fun, and need the bench checks
in the [design document](../docs/superpowers/specs/2026-12-22-esp32-to-fans-design.md).

```
core/fanctl.c, fanctl.h   everything that decides anything; no hardware dependency
src/main.c                TIM1 PWM, ADC scan with DMA, I2C slave, tick, watchdog
tests/                    host tests: the core against a model of the converters
build.py                  fetches ch32fun at a pinned commit and builds dist/fanctl.bin
```

## Build and test

```
uv run --with pytest --with cffi --with setuptools pytest firmware-mcu/tests
uv run firmware-mcu/build.py
```

The build needs a bare-metal RISC-V GCC (`gcc-riscv64-unknown-elf` on Debian
and Ubuntu). The tests need only a host C compiler.

## What it does

* **At reset** every converter is off: the pins float and the board's
  pull-downs hold the switches open. Once running, every channel ramps to 12 V
  at 20 V/s; that is the state until the host writes a setpoint.
* **Voltage loop.** Each millisecond, an integrating controller moves each
  channel's duty towards its setpoint, measured across the fan (the fan's +
  pin less the drop in its ground-return shunt). Every change of setpoint is
  ramped. Within 0.5 V of the input the switch is simply held on.
* **Protection.** Every ADC scan (about 16 kHz): more than 1.4 A for two scans
  switches the channel off at once. Every millisecond: more than 0.75 A for
  2 s (the channel's continuous rating), or an output that stays below half
  its target for 20 ms (a short past the shunt), does the same. Faults latch
  until the host clears them; the other channels keep running.
* **No fan.** Voltage present and under 15 mA for half a second sets a flag.
  It is not a fault.
* **Host watchdog.** If the host writes nothing for 10 s (settable, 0 to
  disable), every channel goes to 12 V and a status bit says so.
* **Hardware watchdog.** Always on, about 200 ms, fed only after a control
  step that had ADC data. A reset is reported in the status register.
* **Staggering.** Channels 1 and 3 switch on at the start of the 50 kHz
  period, channels 2 and 4 at the end.

Two differences from the design document, both deliberate: the "voltage far
below setpoint" check takes 20 ms, not 1 ms, because the output capacitor
cannot be told from a short in less; and the over-current trip is at 1.4 A,
above a fan's start-up current, with the 0.75 A continuous limit separate.

## I2C registers

Address `0x16`, which no device supported by Tasmota uses. Write one byte of
register address, then read or write data; the address counts up. 16-bit
values are little-endian; reading the low byte latches the high byte, and a
16-bit write takes effect when the high byte arrives.

| Register | Access | Meaning |
|---|---|---|
| `0x00` | R | ID, `0xFA` |
| `0x01`, `0x02` | R | firmware version, major and minor |
| `0x03` | R | status: bit 0 input below 10.5 V, bit 1 host timed out, bit 2 a channel has a fault, bit 3 this boot followed a watchdog reset |
| `0x04` | R, 16 bit | input voltage, mV |
| `0x06` | RW, 16 bit | host timeout, tenths of a second; 0 = never |
| `0x08` | W | bit n clears channel n's faults |
| `0x10 + 8n` | RW, 16 bit | channel n setpoint, mV; below 3000 = off; at most 12000 |
| `0x12 + 8n` | R, 16 bit | voltage across the fan, mV |
| `0x14 + 8n` | R, 16 bit | fan current, mA |
| `0x16 + 8n` | R | flags: bit 0 on, bit 1 ramp finished, bit 2 no fan, bit 3 switch held on, bit 4 fault: short, bit 5 fault: overload |
| `0x17 + 8n` | R | duty, 0 to 255 |

Any data write counts as the host being alive.

## Not yet verified

* Anything on hardware: the clock, PWM polarity and stagger, the ADC scan and
  its timing, the I2C slave's event handling, the watchdog period.
* The loop's gain and the protection thresholds against real fans, which are
  not resistors: start-up current, the 0.06 A fan at low voltage, PWM fans
  with their PWM input driven.
* Aliasing between the ADC scan and the 50 kHz ripple. The scan is not
  synchronised to the PWM; the inputs' RC filters and the averaging of about
  16 scans a millisecond are relied on.
