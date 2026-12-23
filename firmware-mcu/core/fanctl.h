// SPDX-License-Identifier: Apache-2.0
// Fan power control for the esp32-to-fans voltage controller.
//
// This file and fanctl.c have no hardware dependency: the CH32V203 firmware
// (src/main.c) and the host tests (tests/) both compile them unchanged.
//
// Call order:
//   fanctl_init()            once
//   fanctl_fast()            for every ADC scan (about 16 kHz): protection
//   fanctl_tick()            every millisecond: ramps, control loop, flags
//   fanctl_reg_read/write()  from the I2C slave
// fanctl_fast() and fanctl_tick() must not interrupt each other.
#ifndef FANCTL_H
#define FANCTL_H

#include <stdbool.h>
#include <stdint.h>

#define FANCTL_CHANNELS 4
#define FANCTL_VERSION_MAJOR 0
#define FANCTL_VERSION_MINOR 2
#define FANCTL_ID 0xFA
#define FANCTL_I2C_ADDRESS 0x16 // not used by any device Tasmota supports

// ---- The board ----------------------------------------------------------
#define FANCTL_ADC_FULL_SCALE 4096
#define FANCTL_VREF_MV 3300
#define FANCTL_DIVIDER 4       // 30k over 10k on every voltage input
#define FANCTL_SHUNT_MILLIOHM 470

// ---- Limits -------------------------------------------------------------
#define FANCTL_DUTY_MAX 1000           // duty is in thousandths
#define FANCTL_MIN_SETPOINT_MV 3000    // below this a setpoint means "off"
#define FANCTL_MAX_SETPOINT_MV 12000
#define FANCTL_FULL_ON_MARGIN_MV 500   // setpoint this close to the input: switch held on
#define FANCTL_RAMP_MV_PER_MS 20       // 12 V in 0.6 s
#define FANCTL_TRIP_MA 1400            // above this for FANCTL_TRIP_SAMPLES scans: off at once
#define FANCTL_TRIP_SAMPLES 2
#define FANCTL_OVERLOAD_MA 750         // above this for FANCTL_OVERLOAD_MS: off
#define FANCTL_OVERLOAD_MS 2000
#define FANCTL_DUTY_HEADROOM_MV 1000   // the duty may ask for this much more than the output shows
#define FANCTL_UNDERVOLT_MS 5          // duty at its ceiling and the output under 1 V this long: shorted
#define FANCTL_PINNED_MS 30            // duty at its ceiling this long, whatever the output: shorted
#define FANCTL_COLLAPSE_MIN_MV 2000    // an output above this that halves between scans is cut at once
#define FANCTL_COLLAPSE_SAMPLES 1      // one scan: every 60 us of delay is another 10 A in the inductor
#define FANCTL_NO_LOAD_MA 8
#define FANCTL_NO_LOAD_MS 500
#define FANCTL_POWERED_MV 2000         // with no voltage board: a fan supply above this is on
#define FANCTL_FITTED_MS 20            // a voltage board has to be seen this long before it is driven, and missed this long before it is forgotten
#define FANCTL_VIN_LOW_MV 10500
#define FANCTL_VIN_OK_MV 11000
#define FANCTL_HOST_TIMEOUT_DEFAULT_DS 100 // tenths of a second; 0 disables

// ---- Flags --------------------------------------------------------------
// Per channel.  The fault bits latch and hold the channel off until cleared.
// A slot with no voltage board has nothing to control: its voltage and current
// are still measured, NO_LOAD still works, and FAULT_OVERLOAD is only a
// report that goes when the current does, not when it is cleared.
#define FANCTL_FLAG_ON 0x01        // the channel is being driven
#define FANCTL_FLAG_SETTLED 0x02   // the ramp has finished
#define FANCTL_FLAG_NO_LOAD 0x04   // voltage present, no current: no fan
#define FANCTL_FLAG_FULL_ON 0x08   // switch held on, not regulating
#define FANCTL_FAULT_SHORT 0x10    // tripped on current, or the output would not come up
#define FANCTL_FAULT_OVERLOAD 0x20 // more than the channel's continuous rating
#define FANCTL_FAULT_MASK 0x30
#define FANCTL_FLAG_FITTED 0x40    // a voltage board is in the slot
// Global.
#define FANCTL_STATUS_VIN_LOW 0x01
#define FANCTL_STATUS_HOST_TIMEOUT 0x02 // the host went quiet: every channel sent to 12 V
#define FANCTL_STATUS_ANY_FAULT 0x04
#define FANCTL_STATUS_WATCHDOG_RESET 0x08 // this boot followed a watchdog reset

// ---- Registers (I2C) ------------------------------------------------------
// One byte of register address, then data; the address counts up.  16-bit
// values are little-endian, and reading the low byte latches the high byte.
#define FANCTL_REG_ID 0x00            // R   FANCTL_ID
#define FANCTL_REG_VERSION_MAJOR 0x01 // R
#define FANCTL_REG_VERSION_MINOR 0x02 // R
#define FANCTL_REG_STATUS 0x03        // R   FANCTL_STATUS_*
#define FANCTL_REG_VIN 0x04           // R   u16 mV
#define FANCTL_REG_HOST_TIMEOUT 0x06  // RW  u16 tenths of a second, 0 = never
#define FANCTL_REG_CLEAR 0x08         // W   bit n clears channel n's faults
#define FANCTL_REG_CHANNEL0 0x10      // channel n is at 0x10 + 0x08 * n
#define FANCTL_REG_CHANNEL_SIZE 0x08
#define FANCTL_CH_SETPOINT 0x00 // RW  u16 mV; 0 = off; written on the high byte
#define FANCTL_CH_VOLTAGE 0x02  // R   u16 mV across the fan
#define FANCTL_CH_CURRENT 0x04  // R   u16 mA
#define FANCTL_CH_FLAGS 0x06    // R   FANCTL_FLAG_* and FANCTL_FAULT_*
#define FANCTL_CH_DUTY 0x07     // R   0..255

typedef struct {
    uint16_t request_mv;  // what the host asked for (0 = off)
    uint16_t target_mv;   // the same, after limits and the host watchdog
    uint16_t ramp_mv;     // where the ramp has got to
    int32_t integral;     // duty, in thousandths, times 256
    uint16_t duty;        // thousandths, as last returned
    uint16_t voltage_mv;  // across the fan
    uint16_t current_ma;
    uint8_t flags;
    uint8_t trip_count;
    uint16_t overload_ms;
    uint16_t undervolt_ms;
    uint16_t pinned_ms;
    uint16_t node_mv;     // fan + against board ground, at the last tick
    uint8_t collapse_count;
    uint16_t no_load_ms;
    uint8_t fitted_ms;    // how long the board has been seen without a break
    uint8_t absent_ms;    // how long a fitted board has not been seen
} fanctl_channel_t;

typedef struct {
    fanctl_channel_t ch[FANCTL_CHANNELS];
    uint16_t vin_mv;
    uint8_t status;
    uint16_t host_timeout_ds;
    uint32_t host_quiet_ms;
    // I2C register access.
    uint8_t latch_hi;         // high byte latched by reading a low byte
    uint8_t pending_lo;       // low byte of a 16-bit write
} fanctl_t;

// One ADC scan, as raw 12-bit readings.
typedef struct {
    uint16_t v[FANCTL_CHANNELS]; // fan + against board ground, after the divider
    uint16_t i[FANCTL_CHANNELS]; // across the shunt in the fan's ground return
    uint16_t vin;                // 12 V input, after the divider
    uint8_t fitted;              // bit n: a voltage board is in slot n (read by the tick only)
} fanctl_samples_t;

void fanctl_init(fanctl_t *f, bool watchdog_reset);

// Protection.  Returns a bit per channel that must be switched off NOW (its
// duty set to zero before returning from the caller's interrupt).  That is
// not always a fault: a channel whose output has just collapsed is cut until
// the next tick, which then decides.
uint8_t fanctl_fast(fanctl_t *f, const fanctl_samples_t *s);

// The millisecond step.  `avg` is the mean of the scans since the last call.
// Writes the duty for each channel, in thousandths, to duty[].
void fanctl_tick(fanctl_t *f, const fanctl_samples_t *avg, uint16_t duty[FANCTL_CHANNELS]);

uint8_t fanctl_reg_read(fanctl_t *f, uint8_t reg);
void fanctl_reg_write(fanctl_t *f, uint8_t reg, uint8_t value);

// Conversions, exposed for the tests.
uint16_t fanctl_adc_to_mv(uint16_t adc); // a divided voltage input
uint16_t fanctl_adc_to_ma(uint16_t adc); // the shunt
uint16_t fanctl_adc_to_shunt_mv(uint16_t adc);

#endif
