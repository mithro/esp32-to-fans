# Design: esp32-to-fans, a four-channel 12 V fan controller

Date: 2026-12-22, revised 2026-12-23: the buck converters moved to plug-in voltage
boards. Status: written from the agreed conversation, awaiting review.

## Goal

A small board that runs at least four 12 V fans from one 12 V barrel-jack
supply, with an ESP32-C3 SuperMini for WiFi. Each fan header takes a 3-pin or
a 4-pin fan and gives it:

* a variable supply voltage (for fans with no PWM input);
* the 25 kHz PWM control signal on pin 4 (for fans that have one);
* tachometer sensing, where the fan has a tach wire.

The board also has headers for 1-Wire and I2C temperature sensors, and it
detects a missing fan, a shorted header and a sagging 12 V supply.

It is a sibling of [esp32-to-gps](https://github.com/mithro/esp32-to-gps),
[esp32-to-433mhz](https://github.com/mithro/esp32-to-433mhz) and esp32-volts,
and follows their layout and conventions.

### The fans it must work with

From the owner's spreadsheet "Fans and fan controller - photo analysis
(2026-12-20)". The 110-120 V AC Jinyuda fan is out of scope.

| Fan | Rated | Wires | PWM input | Tach |
|---|---|---|---|---|
| Sunon EF40201BX-Q110-S99 (x4) | 12 V, 0.14 A | 4 | likely | likely |
| Y.S. Tech FD122510LL-N | 12 V, 0.06 A | 3 | no | likely |
| Delta FFB0412SHN-CX25 | 12 V, 0.60 A | not all visible | unknown | likely |
| Cooler Master A12025-12CB-3BN-F1 | 12 V, 0.16 A | 3 | no | yes |
| Jamicon KF1225S1LSBR | 12 V, 0.14 A | not counted | no | unknown |

The connector family of several of these was not confirmed from the photos, so
some may need an adapter lead to the standard PC fan header.

## Goals, non-goals, anti-goals

**Goals**

* Four independent channels; any header takes any of the fans above.
* Few parts, cheap, and assembled by JLCPCB or NextPCB with parts from their
  own stores wherever possible.
* When the ESP32 resets or stops talking, or the second microcontroller's
  firmware hangs, the fans go to full speed. (A dead or unprogrammed second
  microcontroller leaves the fans on voltage boards off; those on a jumper cap
  run. See "Reset state".)
* Voltage control is optional for each fan: it is a plug-in board, and a single
  jumper cap in its place gives the fan 12 V. Voltage sensing, current sensing,
  tach and pin-4 PWM work either way.
* Per channel up to 0.7 A continuous; the whole board up to 2.3 A in a 50 C
  enclosure (3 A at 25 C). See "Current limits" below.

**Non-goals**

* 5 V or 24 V fans, mains fans, more than 0.7 A per channel.
* Closed-loop temperature control inside the board's own microcontroller. The
  ESP32 (or Home Assistant) decides the speed; the board carries it out.
* A case.

**Anti-goals**

* A power stage that turns the unused part of the 12 V into heat (linear
  regulation, or a series resistor).
* A tach reading that is wrong whenever the supply voltage is reduced.

## Decisions

Decided by the owner in conversation:

| Decision | Choice |
|---|---|
| Supply | 12 V barrel connector |
| WiFi module | ESP32-C3 SuperMini, as in the sibling projects |
| Channels | 4 |
| Second microcontroller | Yes: a cheap RISC-V part with its own firmware and its own flashing step |
| Voltage control | One buck converter per fan (P-FET, inductor, Schottky diode, capacitor), with the microcontroller measuring the output and closing the loop |
| Fault detection | Missing fan, shorted header, sagging 12 V supply |
| Fuses | One resettable fuse at the input only; none per channel |
| Split of work | Tach and pin-4 PWM stay on the ESP32. The second microcontroller does only fan power: voltage and current sensing and the buck converters |
| Voltage boards (2026-12-23) | Each buck converter is its own board; up to four plug into one base |
| Where the CH32V203 goes (2026-12-23) | One, on the base, always fitted |
| Empty slot (2026-12-23) | Fan headers on the base; a single jumper cap in the slot gives the fan 12 V |
| Mounting (2026-12-23) | Flat, stacked on the base |
| What works without a voltage board (2026-12-23) | Voltage sense, current sense, tach and the PWM driver |
| Programming the CH32V203 | From the ESP32, over the chip's two-wire debug port on GPIO8 and GPIO9 |
| Which microcontroller | CH32V203C8T6 (LQFP-48), accepting its higher price over the CH32V003; see "Why the CH32V203" |
| 1-Wire pin | GPIO2, a boot strap pin, held high by the bus pull-up |

Calls made while writing this up, for the owner to check:

| Call | Choice | Why |
|---|---|---|
| Pin-4 PWM drive | One AO3400A per channel, open drain | ESP32-C3 pins are not 5 V-tolerant and the fan pulls pin 4 up to as much as 5.25 V |
| Slot | A 2-pin power header (12 V, fan supply) and, 24 mm away and at right angles, a 4-pin control socket (drive, board detect, two grounds); the voltage board has a socket and pins to match | The cap goes on the power header. Turned round, a voltage board brings socket to socket and pins to pins, so it cannot go on at both ends; the power end alone still accepts it. Two pin headers at right angles, chosen first, did not prevent that (2026-12-24) |
| Board detect | The voltage board grounds a pin that the CH32V203 pulls up | The firmware must not look for faults in a converter that is not there |
| Current sensing | One 0.47 ohm resistor per fan, in the ground return | Voltage alone cannot show a missing fan; 0.1 ohm gave too small a signal for the 0.06 A fan |
| Switching frequency | 50 kHz to start, set in firmware | Keeps the simple two-part gate drive cool enough; see "Gate drive" |
| Reset state of a channel | FET off; the firmware then ramps every fan to 12 V until told otherwise | A hard-on reset state would slam 12 V into the output filter with no soft start; see "Reset state" |
| Microcontroller watchdog | The independent hardware watchdog is always on | So a hung firmware restarts and the fans return to full |
| Reverse polarity | A P-FET in the input | A diode-and-fuse crowbar does not work here: each channel's D1 and Q1 body diode conduct first |
| 5 V for the SuperMini | L78M05 linear regulator | One Basic part and two capacitors; about 0.7 W of heat |
| Protection | Firmware trip within 1 ms, backed by the input fuse, plus a TVS diode | The fuse is slow; the firmware is the main protection |
| USB and 12 V together | Allowed, with a diode and a warning | The SuperMini's 5V pin is its USB power pin, so the two cannot be isolated on this board |
| Order of work | The rev0 board is the first bench vehicle | Unlike the siblings, there is no jumper-wire version to prove first |

## Approaches considered for the fan supply voltage

| Approach | Outcome |
|---|---|
| Low-side FET chopping the fan's ground | Rejected: the tach output and pin 4 are referenced to the fan's ground |
| High-side FET into a capacitor, or two FETs and two capacitors | Rejected: efficiency is fan voltage / 12 whatever the parts, the same as linear. Simulated at three FET resistances with the same result |
| Series resistor, one FET, capacitor | Works and is simple, but moves 1.1 to 1.8 W per high-current fan into a resistor and cannot reach 12 V |
| Linear regulator (LM324 section and P-FET) | Works, clean, but the same 1.1 to 1.8 W lands in the FET for the 0.6 A fan |
| Switched-capacitor converter | Rejected: efficient only at fixed ratios, and needs four or more floating switches per fan |
| Buck regulator IC per fan, steered through its feedback pin | Works; not chosen. Kept as the fallback if the discrete gate drive proves troublesome |
| **Discrete buck, microcontroller closes the loop** | **Chosen**: no heat to speak of, close to the full 12 V at 100 %, and the parts are cents |

The heat figures assume the fan's current falls between linearly and with the
square of its voltage; they are estimates, not measurements.

## Hardware

### Block diagram

![Block diagram of the fan controller](../../images/block-diagram.svg)

Drawn by `scripts/draw_block_diagram.py`. The same thing as text:

```
 12 V jack -> fuse -> reverse FET -> TVS -> bulk cap -+-> L78M05 -> diode -> SuperMini 5V
                                                      |
              +---------------------------------------+
              |                                       |
   4 x slot, each with a voltage board (buck) or a      |
   jumper cap  <- CH32V203 (PWM out, board detect in,  |
              |        voltage and current in)         |
              v               ^                        |
        fan + (pin 2)         | I2C                    |
                              |
 SuperMini: I2C, 1-Wire, 4 x pin-4 PWM out, 4 x tach in
        fan header pins 3 and 4, I2C sensor header, 1-Wire sensor header
```

There are two boards. The **base** has the power input, the SuperMini, the
CH32V203, the sensor headers and, for each fan, the header, tach input, pin-4 PWM
driver, voltage divider, current sense resistor and slot. A **voltage board** has
one buck converter: Q1, Q2, D1, L1, C1, Cin and R1 to R3 below. R4, R5, R6, C2 and
Rs are on the base.

The part numbers below are this drawing's, not those on the boards.

### One buck channel

```
              Q1 (P-FET)           L1
 +12V ----+----[S    D]------+----UUUU----+----------+------> fan + (pin 2)
          |       G          |            |          |
          R1      |          |            |          R4
          |       |         -+-          -+-         |
          +-------+          ^  D1       -+- C1      +------> ADC (voltage)
                  |          |            |          |
                  R2         |            |          R5
                  |          |            |          |
                  D          |            |          |
 PWM --+------G   Q2         |            |          |
       R3         S          |            |          |
       |          |          |            |          |
      GND        GND        GND          GND        GND

 fan - (pin 1) --+-- Rs -- GND          tach (pin 3) -- pull-up, series R --> MCU
                 +-- R6, C2 --> ADC (current)   PWM (pin 4) -- series R ----- MCU
```

R1 is from Q1's source to its gate; R2 is from the gate to Q2's drain. With Q2
on they form a divider that puts the gate about 6 V below the source.

| Ref | Part | JLCPCB | Notes |
|---|---|---|---|
| Q1 | AO3401A, SOT-23 | C15127, Basic | 30 V, 4 A |
| Q2 | AO3400A, SOT-23 | C20917, Basic | Level shifter. Not a 2N7002, whose threshold can be 2.5 V, too close to a 3.3 V drive |
| R1, R2 | 470 ohm, 0805 | Basic values | About 0.15 W between them while Q1 is on |
| R3 | 10 k to GND | Basic value | Holds Q1 off while the MCU pin floats |
| L1 | 68 uH, 6 x 6 mm (Sunlord SWPA6045S680MT): 1.0 A heat-rated, 1.2 A saturation, 0.29 ohm | C53663, Extended | No Basic or Preferred power inductor exists. No 6045 part with a higher saturation current is stocked by both houses |
| D1 | SS14, SMA | C2480, Basic | |
| C1 | 100 uF 35 V electrolytic (Panasonic EEEFT1V101AP: 0.26 ohm, 300 mA ripple at 100 kHz) plus 10 uF ceramic | C128464 and C13585 | The electrolytic's resistance damps the filter. It carries roughly 0.2 A of the 0.25 A RMS ripple, against its 0.3 A rating. A polymer part (0.05 ohm) was rejected: it would leave the filter damped only by the inductor |
| Cin | 10 uF 50 V ceramic, 1206, from +12 V to ground beside Q1 and D1 | C13585, Basic | Added at layout: closes the switched current loop locally instead of through the input bulk capacitor |
| Rd, Rp (R111, R112) | 220 ohm in the drive line, 4.7 k in the detect line, on the base | C22962, C23162, Basic | Limit the current from and into the CH32V203's pins if a slot's contacts are shorted |
| R4, R5 | 30 k, 10 k, with a capacitor across R5 | Basic values | 13.2 V full scale into a 3.3 V ADC |
| Rs | 0.47 ohm 1 %, 1206, 1/4 W | C28320, Extended | 0.28 V and 0.17 W at 0.6 A; at its 1/4 W rating at 0.73 A |
| R6, C2 | 10 k, 1 nF | Basic values | R6 limits the current into the ADC pin when a shorted header dumps C1 through Rs |
| J | 4-pin PC fan header, Molex 47053-1000 | C240840, Extended | Through-hole. The header Intel's 4-wire fan specification names; its tab is behind pins 1 to 3, so 3-pin plugs fit. C722747, chosen first, turned out to be a right-angle part |

The 12-bit ADC resolves about 3 mV on the fan voltage and about 2 mA on the
fan current. The 12 V input is measured through a second 30 k / 10 k divider.

**What the fan actually gets at 100 %.** The input protection, Q1, the
inductor's 0.29 ohm and Rs are all in series, so the 0.6 A fan sees roughly
0.6 to 0.8 V less than the input, and a 0.15 A fan about 0.2 V less. The
voltage target is +/-3 % of the setpoint, calibrated against the CH32V203's
internal reference because its supply is the SuperMini's WiFi-loaded 3.3 V.

**Light loads.** The ripple current is about 0.9 A peak to peak at half
voltage, so most of these fans run the converter in discontinuous mode, where
the output is no longer duty x 12 V. The closed loop handles that. With no fan
plugged in the output drifts up to 12 V at any duty and the loop drives the
duty to zero, which is itself a "no fan" signal.

### Reset state

While the CH32V203 is in reset, blank or being flashed, R3 holds every channel
off. After boot the firmware ramps every channel to 12 V and stays there
until the ESP32 commands otherwise. The hardware watchdog restarts
a hung firmware, which leads back to the same ramp.

The alternative, a pull-up so that reset means "FET hard on", would fail
towards cooling even with a dead chip. It was rejected because applying 12 V
as a step through 68 uH into 110 uF saturates the inductor, draws many amps on
four channels at once, and can ring the fan header above 12 V; it would also
leave a shorted header unprotected except by a slow fuse.

### Current limits

* **Per channel: 0.7 A continuous.** The sense resistor reaches its 1/4 W
  rating at 0.73 A, and the inductor is heat-rated for 1.0 A and saturates at
  1.2 A. At 50 kHz the ripple is up to 0.9 A peak to peak, so a 0.6 A fan
  peaks at about 1.05 A. The firmware's over-current limit enforces this. With
  a jumper cap in place of the voltage board the inductor is out of the path but
  the sense resistor is not, so the limit is the same; the firmware can then only
  report an overload, not stop it.
* **Whole board:** the fuse holds 3.0 A at 25 C, 2.5 A at 40 C, 2.3 A at 50 C
  and 2.0 A at 60 C.
* **5 V regulator:** it turns (12 V - 5 V) x the ESP32's current into heat,
  about 0.8 W at 0.1 A. Its tab sits on the top ground pour, but the pads and
  tracks around it left room for only a couple of extra vias to the bottom
  pour. Its temperature has not been calculated or measured.

### Short circuits

* The firmware switches a channel off within 1 ms when its current exceeds a
  limit, or when its voltage stays far below the setpoint (a short from fan +
  straight to board ground bypasses Rs, so the voltage check is needed too).
* During that millisecond the current is limited only by the parts' resistance
  to very roughly 10 A. The builder must check Q1, D1 and L1 against that
  pulse, and the bench test must confirm it.
* The input fuse (3 A hold, 6 A trip, 30 V: ASMD2920-300-30V, C2982291,
  Extended) is the backstop for a firmware failure, not the primary
  protection. It is too slow to save Q1, and when it opens every fan stops.
  Per-channel fuses were considered and dropped: they would keep the other
  three fans running in that case, but cost four parts and some voltage.

### Gate drive

The CH32V203's 3.3 V pin cannot switch a P-FET whose source sits at 12 V, so Q2
pulls the gate down through R2 and R1 pulls it back up. Turn-off is the slow
edge, because only R1 discharges the gate. Estimated worst case for the 0.6 A
fan at 50 kHz: about 0.2 W of switching loss in Q1, and 0.15 W in R1 and R2
together while the FET is on (each 0805 at about 60 % of its rating).

This is the part of the design most likely to need bench adjustment. The
frequency is a firmware constant. If the loss is too high, the options in
order are: lower the frequency, change R1 and R2, or add an emitter-follower
pair (S8050 and S8550 are both Basic).

### Why the CH32V203

With tach and pin-4 PWM on the ESP32, the second microcontroller needs 4 buck
PWM outputs, 4 voltage and 4 current ADC inputs, 2 I2C pins and a debug pin.

The CH32V003F4P6 first proposed (US$0.29) could carry that on paper: all 8 of
its ADC channels, three PWM outputs from timer 1 and one from timer 2 (mapping
from the ch32fun hardware header, not tried). It would have a 10-bit ADC, no
channel left to measure the 12 V input, and 960 PWM steps at 50 kHz.

The CH32V203C8T6 costs US$0.88 (C3001172, Extended, 9,790 in stock on
2026-12-22) and has a 12-bit ADC, a spare channel for the 12 V input and
2,880 PWM steps at 50 kHz. The owner chose it. It is also the chip the RVSWD
programming component was tested on; the CH32V003 uses a different,
single-wire debug protocol.

### CH32V203 pin plan

| Function | Pins | Source of the mapping |
|---|---|---|
| Buck PWM, channels 1-4 | PA8, PA9, PA10, PA11 (TIM1 CH1-4, no remap) | ch32fun `ch32v20xhw.h` |
| Voltage sense, channels 1-4 | PA0-PA3 (ADC 0-3) | STM32F103-style layout, to verify |
| Current sense, channels 1-4 | PA4-PA7 (ADC 4-7) | to verify |
| 12 V input sense | PB0 (ADC 8) | to verify |
| Voltage board detect, slots 1-4 | PB12-PB15, internal pull-ups, through 4.7 k | datasheet |
| Spare ADC | PB1 (ADC 9) | to verify |
| I2C slave | PB6 (SCL), PB7 (SDA) (I2C1, no remap) | to verify |
| Debug and flashing | PA13 (SWDIO), PA14 (SWCLK) | to verify |

The builder must confirm every "to verify" row against WCH's CH32V203DS0
datasheet before the schematic is frozen. That datasheet could not be
downloaded while writing this; the mapping marked as verified came from the
ch32fun header.

### Fan header signals

* **Pin 4, PWM.** The fan pulls this pin up to as much as 5.25 V, which an
  ESP32-C3 pin does not tolerate. Each channel has an AO3400A (C20917, Basic)
  with its drain on pin 4 and a pull-down on its gate, so pin 4 is released
  (fan at full speed) whenever the ESP32 pin floats. The stage inverts, which
  the firmware allows for.
* **Pin 3, tach.** Open collector, two pulses per revolution. Pull up to 3V3
  and feed the ESP32 through a series resistor.
* **Pin 2, supply.** From the voltage board, or from 12 V through the jumper
  cap.
* **Pin 1, ground.** Returns through the sense resistor, so the fan's ground
  sits up to 0.28 V above board ground. That is inside the 0.8 V logic-low
  limit for pin 4 and does not disturb the tach.

### Slots

| End | On the base | On the voltage board | Pins |
|---|---|---|---|
| Power, 1 x 2 | pins | socket | 1 +12 V, 2 fan supply |
| Control, 1 x 4 | socket | pins | 1 drive, 2 board detect, 3 ground, 4 ground |

* **Voltage board fitted:** the buck converter sets the fan's voltage.
* **Jumper cap on the power header:** the fan gets 12 V. The two cannot be
  fitted together. There is no protection on that channel except the input fuse. A shorted fan
  puts up to 12 V across Rs, which will probably burn out before the fuse opens.
* **Nothing fitted:** the fan is off.

The base has pins at the power end, so that an ordinary jumper cap fits. Its
control end is a socket, for keying: with pins at both ends, a voltage board
turned half round and slid 0.5 mm went on at both ends and put 12 V on the
CH32V203's drive pin, and one place further along on its detect pin. With one
of each, 12 V can only reach the voltage board's power end, however it is held.
A board turned by about 6 degrees can go on one place along the control socket
if no voltage board is beside it on that side, which is always so at the outer
edges of slots 1 and 4. One way, that shorts the drive to ground, which Rd
limits to 15 mA. The other way, the converter's gate line is on the detect pin:
the board is usually still detected, but the drive reaches nothing, and the
pin's pull-up might turn the converter partly on. An arrow in the same place on both boards
points at the fan header. The base's parts under a voltage board are all small
(0603 and SOT-23) and sit below the sockets' height.

`scripts/generate_pcb.py` checks that a voltage board meets every slot with the
right signal on each pin, that it cannot go on at both ends turned round, that
12 V cannot reach its control end, and that a board out of place makes only
contacts that take no 12 V to the CH32V203 and short no supply. `scripts/export_manufacturing.py` writes separate
manufacturing files for each board.

### ESP32-C3 SuperMini

| Function | GPIO |
|---|---|
| Pin-4 PWM, channels 1-4 | 4, 5, 10, 21 |
| Tach, channels 1-4 | 0, 1, 3, 20 |
| I2C SDA, SCL (to the CH32V203 and the sensor header) | 6, 7 |
| 1-Wire | 2 (boot strap, see below) |
| CH32V203 debug port: SWDIO, SWCLK | 8, 9 (boot straps, see below) |

That is 13 signals for 13 pins, of which only 10 are not boot straps (GPIO2,
GPIO8 and GPIO9 are). esp32-to-433mhz found that a strap pin loaded with capacitance and
held up only by the chip's weak internal pull-up can read low at reset. The
1-Wire bus idles high and has its own 4.7 k pull-up to 3V3, so it goes on
GPIO2. A sensor cable shorted to ground would stop the ESP32 booting; the docs
must say so.

GPIO8 and GPIO9 carry the CH32V203's debug port, each with a 10 k pull-up to
3V3 on this board. Both must read high when the ESP32 resets; GPIO9 low at
reset puts the ESP32 into download mode. The CH32V203's debug pins are inputs
unless the ESP32 is clocking them, and its firmware must never reconfigure
them. GPIO9 is also the SuperMini's BOOT button and GPIO8 its LED: pressing
BOOT toggles the debug clock, which is harmless, and the LED flickers during
programming.

GPIO20 and GPIO21 are the boot ROM's serial pins, and the ROM prints on GPIO21
at reset. On a pin-4 PWM line that is a few milliseconds of harmless noise.
The builder may move functions between the non-strap pins to suit routing.

There are no spare ESP32 pins, so the CH32V203 has no alert line; faults are
polled over I2C. It is reset through the debug port.

The SuperMini mounts as in esp32-to-433mhz: through-holes for pin headers, with
pads extended for soldering by its castellations, USB-C over the board edge and
no copper under its antenna.

### Power

* **Input:** 5.5 x 2.1 mm barrel jack, centre positive, rated 3 A or more; a
  3 A resettable fuse, a P-FET for reverse-polarity protection (rated for the
  fuse current, with its gate protected if its limit is below the input
  voltage), a TVS diode and a 220 uF 35 V bulk electrolytic capacitor (Panasonic
  EEEFK1V221P, C178562). The jack (DC-005C-20A) has a 2.0 mm pin: a 5.5 x 2.5 mm
  plug will not make reliable contact. The supply must be
  rated for the fans' total current plus 0.3 A.
* **5 V:** L78M05ABDT (C58069, Basic, DPAK) feeding the SuperMini's 5V pin
  through an SS14. The diode stops USB power from back-feeding the regulator.
* **3.3 V:** the CH32V203 runs from the SuperMini's 3V3 pin, with a ferrite
  bead and capacitors on its analogue supply.

The siblings' rule is never to connect USB while another supply feeds the 5V
pin. Here 12 V is always present, so that rule cannot hold: the diode keeps
USB from driving the regulator, and the docs must warn that the board's 5 V
(about 4.6 V) reaches the USB cable's power pin, so it must not be plugged into
an unpowered computer while 12 V is on.

### Sensor headers

* I2C: 3V3, GND, SDA, SCL on a 4-pin 2.54 mm header, with one pair of 4.7 k
  pull-ups on the board.
* 1-Wire: 3V3, DQ, GND on a 3-pin 2.54 mm header, with a 4.7 k pull-up.

### Board

Two layers, 1.6 mm, 1 oz copper, standard JLCPCB and NextPCB design rules, M3
mounting holes. Surface-mount parts on one side. Fan headers, barrel jack and
pin headers are through-hole. Size is the builder's to minimise.

## Firmware

### CH32V203 (this repository, `firmware-mcu/`)

Written in C with [ch32fun](https://github.com/cnlohr/ch32fun). It does fan
power and nothing else:

* **Voltage loop.** Sample each channel's voltage and current at 10 kHz or
  more and adjust that channel's duty towards its setpoint with an integrating
  controller running at about 1 kHz. Ramp every setpoint change, including the
  first one after boot. The ADC clock limit and the sampling time for the
  divider's source impedance are the builder's to check.
* **Staggering.** Where the timer allows, switch the channels at different
  points in the period to ease the load on the input capacitor.
* **Protection.** Over-current, or a voltage far below the setpoint, switches
  that channel off within 1 ms and latches a fault until cleared.
* **Fault flags per channel:** no load (voltage present, no current, duty near
  zero), shorted. Global: 12 V input below a limit.
* **Watchdogs.** The independent hardware watchdog is always enabled. If the
  ESP32 has not written for a set time, every channel goes to 12 V.
* **I2C slave** with a small register map: per channel a voltage setpoint to
  write, and measured voltage, current and flags to read; plus input voltage,
  firmware version and the watchdog time. The builder picks an address clear
  of the temperature sensors Tasmota supports and records it.

The control logic lives in plain C files with no hardware dependency so the
host tests run the device's code, as in esp32-volts.

**Programming.** The ESP32 programs, resets and recovers the CH32V203 over its
two-wire debug port (WCH's RVSWD), including a blank chip, so no separate
programmer is needed. The starting point is the MIT-licensed ESP-IDF component
[esp32-component-rvswd](https://github.com/Nicolai-Electronics/esp32-component-rvswd),
whose README says it has been tested only on the CH32V203. It has not been
tried here, on an ESP32-C3, or inside a Tasmota build. The Tasmota driver
carries the CH32V203 image and programs the chip when it finds it blank or
running a different version.

A 4-pin header (3V3, GND, SWDIO, SWCLK) on the same two lines takes a
WCH-LinkE as a fallback and for debugging. The chip's serial bootloader is not
available, because its pins carry buck PWM.

### ESP32-C3 (Tasmota)

As in the siblings: Tasmota provides WiFi, MQTT, settings, web page and OTA,
and its existing drivers read the DS18B20 and I2C temperature sensors.

* **Without the CH32V203.** Pin-4 PWM at 25 kHz and tach counting
  should be possible with Tasmota's own PWM and counter features and no new
  code. This is to be confirmed; if it is not, the driver below covers them.
* **With it.** A new driver in the `mithro/Tasmota` fork, on a branch
  `esp32-to-fans`, talks to the CH32V203. It detects at boot whether the chip
  is fitted, programs it if needed (see "Programming" above), and adds:
  * commands to set each channel's voltage and PWM duty;
  * RPM from the tach inputs, and a stalled flag (current but no tach pulses,
    for fans known to have a tach) and a no-fan flag that combine the tach
    with the CH32V203's readings;
  * telemetry and Home Assistant discovery for each channel's voltage,
    current, RPM and fault state, and for the input voltage;
  * an optional simple rule tying a channel to a temperature sensor.

If the ESP32 resets, its PWM pins float and every 4-pin fan goes to full speed.

`firmware/build.py` builds the fork at a pinned commit with this repository's
overlay, as in esp32-to-gps.

## This repository

```
README.md  CLAUDE.md  LICENSE           Apache 2.0
docs/                                   design notes, images
hardware/esp32-to-fans/                 KiCad 10 project of the base
hardware/voltage-board/                 KiCad 10 project of the voltage board
scripts/                                generators, as in esp32-to-433mhz
firmware-mcu/                           CH32V203 firmware and its host tests
firmware/build.py  firmware/overlay/    Tasmota build, as in esp32-to-gps
.github/workflows/
```

Conventions are the siblings': Python through `uv` only; generated artefacts
come from scripts and regenerate byte-identically, checked in CI; ERC and DRC
run in CI; release packages for JLCPCB and NextPCB are built by CI; small
commits, one branch per piece of work in its own worktree. The Tasmota driver
is GPL-3.0, as Tasmota is.

## Testing

**Host (CI).** The control core compiled with warnings as errors and fed
synthetic samples: steps in setpoint and load, a missing fan, a short, a
stalled rotor, a sagging input, a silent ESP32.

**Build (CI).** Both firmwares compile; KiCad ERC and DRC pass; generated files
regenerate without differences; fab packages build.

**Bench**, with results recorded in `docs/`:

1. A blank board powers up with every fan off; once flashed, every fan ramps
   to 12 V with no overshoot at the header.
2. Q1 temperature and waveforms at 50 kHz with the 0.6 A fan across the voltage
   range; adjust frequency or gate resistors.
3. Voltage accuracy and ripple on every listed fan, 4 V to 12 V.
4. Tach readings stay correct across the voltage range.
5. Pin-4 PWM on the Sunon fans; whether the Delta has a PWM input. The ESP32
   boots reliably with a 1-Wire sensor and cable on GPIO2.
6. Unplug a fan, short a header (fan + to fan -, and fan + to board ground),
   sag the supply, reverse the supply: each is flagged or survived, nothing is
   damaged. "No fan" is detected for the 0.06 A fan at reduced voltage.
7. Stop the ESP32: fans go to full. Halt the CH32V203 in a debugger: the
   watchdog restarts it and fans go to full.
8. Heat in the L78M05 with WiFi busy.
9. A base with no voltage boards and four jumper caps runs 4-pin fans by PWM,
   and reads tach, voltage and current. Overloading a fan is reported.
   Voltage boards and jumper caps work side by side; pulling the detect pin of
   a running board high stops its drive.
10. The ESP32 programs a blank CH32V203, reprograms a running one and resets
    it. The ESP32 itself boots reliably, and can still be put into download
    mode, with the debug lines on GPIO8 and GPIO9.

## Firmware as written (2026-12-22)

Both firmwares exist and build; neither has run on hardware. Where they
differ from the sections above:

* **I2C address** of the CH32V203: 0x16. The register map is in
  `firmware-mcu/README.md`.
* **Short circuits.** A short through the shunt trips at 1.4 A for two ADC
  scans (about 0.13 ms); whether that clears real fans' start-up current is
  not known. A separate limit switches a channel off after 2 s above 0.75 A.
  A short past the shunt (fan + to board ground) is not switched off within
  1 ms. The duty is cut within one ADC scan (before which the model's
  inductor current reaches 3 to 10 A), then held to about an eighth (about
  3 A in a switch rated 4 A continuous) until the channel is switched off: 5
  to 60 ms later on a running channel, up to 470 ms at power-up. A fault
  there that draws less than about 2.9 A is not detected at all, because
  the current sense is in the ground return; `firmware-mcu/README.md` lists
  this and two other undetected cases. None of this has been tried on hardware, and the inductor
  saturates at 1.2 A, which the model ignores: do not short a header on a
  real board before checking it with a current-limited supply.
* **Supply dips.** A sagging input is not a fault, but when it steps back
  the output filter rings; the model shows 14 to 16 V at the fan briefly.
* **GPIO20 and GPIO21**, fan 4's tach and PWM, are the ESP32-C3's UART pins.
  Tasmota uses them as its console when no USB host is attached; the driver
  shuts the UART down when it starts. A different pin for fan 4 would avoid
  this, but the SuperMini has none left.
* **Tasmota** is upstream v16.1.0 with the driver carried in this
  repository's overlay, not a branch of the `mithro/Tasmota` fork.
* **Not written:** programming the CH32V203 from the ESP32 over RVSWD. Use a
  WCH-LinkE on J4 until it is. Also not written: stored setpoints, the
  optional temperature rule (Tasmota's own rules can do both), and Home
  Assistant discovery beyond Tasmota's own.

## Checked against datasheets (2026-12-22)

* **CH32V203C8T6 pins:** all 48 match WCH's datasheet (CH32V203DS0 V3.0) and
  reference manual: ADC channels on PA0 to PA7 and PB0, TIM1 channels on PA8
  to PA11, I2C1 on PB6 and PB7, the debug port on pins 34 and 37, BOOT0 low
  for flash boot. Firmware must never enable USB (it takes PA11), and should
  pull or drive the unused pins.
* **Footprints and pinouts:** every part was compared with its datasheet.
  Two were wrong and are fixed: the fan header part, and the barrel jack's
  footprint (KiCad's generic one has the sleeve and switch tabs 0.65 mm and
  0.45 mm from where this jack has them; the project has its own footprint).
  The slots are still KiCad's 3.0 x 1.0 mm, looser than the 1.5 x 0.8 mm the
  jack's drawing recommends. That drawing is ambiguous about which side the
  switch tab is on; the footprint follows its front view and KiCad. Try a
  real jack on a printed footprint before ordering.
  The fan header's locating hole is 1.25 mm, as Molex draws it.
* **Gate limits:** AO3401A is +/-12 V and sees half the input: 6 V at 12 V,
  12.2 V for the length of a surge clamped by the TVS at 24.4 V. AO4407A is
  +/-25 V and sees the whole input: 24.4 V in that surge.
* **Stock:** every part is in stock at JLCPCB and listed by NextPCB's parts
  store (HQ Online), checked on 2026-12-22. Ten parts are Extended at JLCPCB.
* **Not from a manufacturer's drawing:** SOT-23 and SO-8 pin numbering (the
  AOS datasheets do not number the pins; the standard is assumed), and the
  SuperMini's dimensions.

## Order of work

1. Schematic, with the "to verify" items below closed.
2. PCB layout and fab packages for both fabs; the owner orders boards.
3. CH32V203 firmware and host tests (can start on a CH32V203 dev board).
4. Tasmota driver.
5. Bench confirmation on the rev0 board.

## Not yet verified

* That GPIO2 with a 4.7 k pull-up and a 1-Wire cable always reads high at
  reset, and what the ESP32-C3 does if it reads low.
* That stock Tasmota can output 25 kHz PWM and count tach pulses on an
  ESP32-C3 without new code.
* That the RVSWD component works on an ESP32-C3 and inside Tasmota, and that
  the CH32V203's debug pins (including any internal pull-down on its clock pin)
  leave GPIO8 and GPIO9 high at the ESP32's reset.

* That 68 uH at 50 kHz keeps the inductor below saturation with the 0.6 A fan;
  the estimate is a 1.05 A peak against a 1.2 A rating.
* Where the SuperMini's antenna really is. The keep-out is placed from a
  third-party drawing; measure a module. The antenna end of the module points
  into the board, over a gap in the ground pour, which will cost range.
* NextPCB's actual quote. Its parts store lists every part by manufacturer
  number, but the assembly quote needs an account and was not run.
* JLCPCB's placement preview: the rotation corrections in
  `scripts/export_manufacturing.py` are from the community table, unchecked.
* That Q1, D1 and L1 survive a shorted header for the 1 ms before the firmware
  trips.
* The CH32V203's ADC clock limit, and how its hardware threshold interrupt can
  cover four current channels.
* That a voltage board fits its slot, and that switching currents crossing the
  slot's pins do not disturb the sensing: the high-current loop is closed on the
  voltage board by its own input capacitor, but its ground returns through two
  pins.
* Whether the fans' own connectors fit the standard PC fan header.
* All loss and temperature figures, which are estimates.
