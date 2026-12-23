# CH32V203 firmware: the voltage controller

Measures each fan's voltage and current, runs the buck converters of the
voltage boards that are plugged in under closed-loop control, and answers the
ESP32 over I2C. It does fan power and nothing else; PWM and tach stay on the ESP32.

**Not yet run on hardware.** The control core passes its host tests against a
model of the converters, and the whole firmware compiles to a 4.1 kB image.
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

The build needs a bare-metal RISC-V GCC and newlib's headers
(`gcc-riscv64-unknown-elf` and `libnewlib-dev` on Debian and Ubuntu). The
tests need only a host C compiler.

## What it does

* **At reset** every converter is off: the pins float and a pull-down
  on each voltage board holds its switch open. Once running, every channel ramps to 12 V
  at 20 V/s; that is the state until the host writes a setpoint.
* **Voltage boards.** A board in slot 1 to 4 grounds PB12 to PB15; the chip's
  pull-ups hold the pin high otherwise. A board is driven once it has been seen
  for 20 ms, and starts with the ramp. Pulling it out stops the drive at the
  next millisecond. Its faults are cleared once it has been gone for 20 ms, so
  that a poor contact cannot clear a fault and restart the fan.
* **A slot with no voltage board** (empty, or with a jumper cap feeding the fan
  from 12 V) is still measured, and a missing fan is still flagged. There is no
  switch, so nothing can be turned off: the short-circuit checks do not run, and
  the overload flag is only a report, which goes when the current does and which
  the clear register does not hide for longer than a millisecond. The
  setpoint is kept for a board fitted later.
* **Voltage loop.** Each millisecond, an integrating controller moves each
  channel's duty towards its setpoint, measured across the fan (the fan's +
  pin less the drop in its ground-return shunt). Every change of setpoint is
  ramped. Within 0.5 V of the input the switch is simply held on.
* **Protection**, for channels with a voltage board. Faults latch until the host clears them; the other
  channels keep running.
  * *Through the shunt* (fan + to fan -): more than 1.4 A for two ADC scans,
    about 0.13 ms, switches the channel off.
  * *Past the shunt* (fan + to board ground), which the current sense does
    not see. Three things, all figures from the host model, none measured:
    * an output that halves between one ADC scan and the last millisecond's
      average has its duty cut at once. Before that the inductor current
      climbs unchecked: 3 to 7 A for a dead short, and up to 10 A for a 1 ohm
      fault on a channel at 12 V, whose output takes longer to halve;
    * the duty is then never allowed to ask for more than 1 V above what the
      output shows, which holds the current near 3 A;
    * with the duty held there and under 1 V on the output for 5 ms, or held
      there for 30 ms whatever the output (a partial short), the channel
      goes off: 5 to 8 ms after a dead short lands on a running channel, 30
      to 60 ms for a partial one, and 40 to 470 ms for a short already there
      at power-up, where the duty is not held until the ramp has risen far
      enough.

    **Not detected at all:** a fault from fan + to board ground that draws
    less than about 2.9 A, for example 4 ohm at 12 V. The loop simply
    regulates into it, the shunt reads nothing, and the channel reports "no
    fan", in an inductor heat-rated for 1 A. Only a current sense on the
    high side would see it. Two more cases drive a short with no fault: a
    dead short while the supply itself has folded back below about 1 V, and
    a dead short while the input-voltage reading is stuck at zero (a double
    fault; the model shows full duty then).

    These compare the output with the duty and the input voltage, so a
    sagging supply is not taken for a short. When the supply comes back
    after a dip, though, the switches are still fully on and the output
    filter rings: the model shows 14 to 16 V at the fan for a fraction of a
    millisecond, and 6 to 11 A in the inductor.
  * *Overload:* more than 0.75 A for 2 s, the channel's continuous rating.
* **No fan.** Voltage present and under 8 mA for half a second sets a flag.
  It is not a fault.
* **Host watchdog.** If the host writes nothing for 10 s (settable, 0 to
  disable), every channel with a voltage board goes to 12 V and a status bit says so.
* **Hardware watchdog.** Always on, about 200 ms, fed only after a control
  step that had ADC data. A reset is reported in the status register.
* **Staggering.** Channels 1 and 3 switch on at the start of the 50 kHz
  period, channels 2 and 4 at the end.

Two differences from the design document, both deliberate: a short past the
shunt takes 5 to 30 ms to switch off, not 1 ms, with the duty held low
meanwhile; and the over-current trip is at 1.4 A with the 0.75 A continuous
limit separate. Whether 1.4 A clears real fans' start-up current is not
known: a fan that draws more when plugged in live at 12 V will trip, and
needs `FanClear`.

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
| `0x16 + 8n` | R | flags: bit 0 on, bit 1 ramp finished, bit 2 no fan, bit 3 switch held on, bit 4 fault: short, bit 5 fault: overload, bit 6 a voltage board is in the slot. Bits 0, 1 and 3 are always 0 without a voltage board |
| `0x17 + 8n` | R | duty, 0 to 255 |

Any data write counts as the host being alive.

The firmware keeps one latched high byte for reads and one pending low byte
for writes, for all registers together. Read and write each 16-bit value as
its two bytes in order, low then high, and do not interleave two of them. A
high byte written alone takes whatever low byte was written last.

## Not yet verified

* Anything on hardware: the clock, PWM polarity and stagger, the ADC scan and
  its timing, the I2C slave's event handling, the watchdog period.
* The loop's gain and the protection thresholds against real fans, which are
  not resistors: start-up current, the 0.06 A fan at low voltage, PWM fans
  with their PWM input driven.
* The host tests' converter model is averaged: the output never exceeds duty
  times input. Real converters run discontinuous at these fans' currents,
  where the output rises well above that and the loop's gain is several times
  higher. The tests check sequencing and logic, not loop stability, no-load
  drift, minimum on-time or ripple.
* What the I2C peripheral does with a byte already loaded when the master
  ends a read, and recovery if the master stops mid-transfer.
* The "no fan" flag's threshold, 8 mA, is 4 ADC counts across the 0.47 ohm
  sense resistor. A few counts of ADC offset would make an empty header read
  "ok" or a 10 mA fan read "nofan". It is a status flag, not a fault.
* The ADC interrupt copies a scan while the next one is being written, and
  runs late once a millisecond while the tick holds it off, so a copy can mix
  two scans. Each value is still a reading of its own input.
* An emergency cut of the duty takes effect at the next PWM period, up to
  20 us later, because the compare registers are preloaded.
* Whether calibrating the ADC with its DMA request enabled shifts the scan
  buffer by one channel.
* That the chip's pull-ups (about 40 k) hold the board-detect pins high beside
  the converters' switching noise.
* Aliasing between the ADC scan and the 50 kHz ripple. The scan is not
  synchronised to the PWM; the inputs' RC filters and the averaging of about
  16 scans a millisecond are relied on.
