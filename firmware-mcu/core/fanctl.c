// SPDX-License-Identifier: Apache-2.0
// Fan power control: see fanctl.h.
#include "fanctl.h"

#include <string.h>

// Integral gain: thousandths of duty, times 256, per millivolt of error per
// millisecond.  With a 12 V input one thousandth of duty is 12 mV, so a gain
// of 2 closes about a tenth of the error each millisecond: a time constant
// near 10 ms, well below the output filter's 1.8 kHz resonance.
#define KI 2

uint16_t fanctl_adc_to_mv(uint16_t adc) {
    return (uint16_t)(((uint32_t)adc * FANCTL_VREF_MV * FANCTL_DIVIDER) / FANCTL_ADC_FULL_SCALE);
}

uint16_t fanctl_adc_to_shunt_mv(uint16_t adc) {
    return (uint16_t)(((uint32_t)adc * FANCTL_VREF_MV) / FANCTL_ADC_FULL_SCALE);
}

uint16_t fanctl_adc_to_ma(uint16_t adc) {
    // 1000 / 4096 is 125 / 512: the product stays inside 32 bits at full scale.
    _Static_assert(FANCTL_ADC_FULL_SCALE == 4096, "the 125 / 512 below assumes a 12-bit ADC");
    return (uint16_t)(((uint32_t)adc * FANCTL_VREF_MV * 125u) / (512u * FANCTL_SHUNT_MILLIOHM));
}

void fanctl_init(fanctl_t *f, bool watchdog_reset) {
    memset(f, 0, sizeof(*f));
    f->host_timeout_ds = FANCTL_HOST_TIMEOUT_DEFAULT_DS;
    f->status = watchdog_reset ? FANCTL_STATUS_WATCHDOG_RESET : 0;
    // Until the host says otherwise every fan runs at full voltage, reached
    // by the ramp.
    for (int n = 0; n < FANCTL_CHANNELS; n++) {
        f->ch[n].request_mv = FANCTL_MAX_SETPOINT_MV;
    }
}

static void channel_off(fanctl_channel_t *c) {
    c->ramp_mv = 0;
    c->integral = 0;
    c->duty = 0;
    c->flags &= (uint8_t)~(FANCTL_FLAG_ON | FANCTL_FLAG_SETTLED | FANCTL_FLAG_NO_LOAD | FANCTL_FLAG_FULL_ON);
    c->overload_ms = 0;
    c->undervolt_ms = 0;
    c->pinned_ms = 0;
    c->collapse_count = 0;
    c->no_load_ms = 0;
}

uint8_t fanctl_fast(fanctl_t *f, const fanctl_samples_t *s) {
    uint8_t off = 0;
    for (int n = 0; n < FANCTL_CHANNELS; n++) {
        fanctl_channel_t *c = &f->ch[n];
        if (!(c->flags & FANCTL_FLAG_FITTED)) {
            continue; // nothing here to switch off
        }
        if (fanctl_adc_to_ma(s->i[n]) > FANCTL_TRIP_MA) {
            if (++c->trip_count >= FANCTL_TRIP_SAMPLES && !(c->flags & FANCTL_FAULT_SHORT)) {
                c->flags |= FANCTL_FAULT_SHORT;
                channel_off(c);
                off |= (uint8_t)(1u << n);
            }
        } else {
            c->trip_count = 0;
        }
        // The output has halved since the last tick: a short past the shunt
        // has just landed, or the input has gone.  The duty from the last
        // tick would drive tens of amps into the first; cut it now and let
        // the tick start again from what the output shows.
        if ((c->flags & FANCTL_FLAG_ON) && c->node_mv >= FANCTL_COLLAPSE_MIN_MV && (uint32_t)fanctl_adc_to_mv(s->v[n]) * 2u < c->node_mv) {
            if (++c->collapse_count >= FANCTL_COLLAPSE_SAMPLES) {
                c->collapse_count = 0;
                c->integral = 0;
                c->duty = 0;
                c->node_mv = 0; // once only: the tick sets it again
                off |= (uint8_t)(1u << n);
            }
        } else {
            c->collapse_count = 0;
        }
    }
    return off;
}

// Voltage but no current: nothing is plugged in.
static void check_no_load(fanctl_channel_t *c, bool powered) {
    if (powered && c->current_ma < FANCTL_NO_LOAD_MA) {
        if (c->no_load_ms < FANCTL_NO_LOAD_MS) {
            c->no_load_ms++;
        } else {
            c->flags |= FANCTL_FLAG_NO_LOAD;
        }
    } else {
        c->no_load_ms = 0;
        c->flags &= (uint8_t)~FANCTL_FLAG_NO_LOAD;
    }
}

// More than the channel's continuous rating, for too long.
static void check_overload(fanctl_channel_t *c) {
    if (c->current_ma <= FANCTL_OVERLOAD_MA) {
        c->overload_ms = 0;
        return;
    }
    if (c->overload_ms < FANCTL_OVERLOAD_MS) {
        c->overload_ms++;
    }
    // Not only when the time is reached: with no voltage board the overload
    // goes on after the host has cleared the flag, and must show again.
    if (c->overload_ms >= FANCTL_OVERLOAD_MS) {
        c->flags |= FANCTL_FAULT_OVERLOAD;
    }
}

static uint16_t limit_setpoint(uint16_t mv) {
    if (mv < FANCTL_MIN_SETPOINT_MV) {
        return 0;
    }
    return mv > FANCTL_MAX_SETPOINT_MV ? FANCTL_MAX_SETPOINT_MV : mv;
}

void fanctl_tick(fanctl_t *f, const fanctl_samples_t *avg, uint16_t duty[FANCTL_CHANNELS]) {
    f->vin_mv = fanctl_adc_to_mv(avg->vin);
    if (f->vin_mv < FANCTL_VIN_LOW_MV) {
        f->status |= FANCTL_STATUS_VIN_LOW;
    } else if (f->vin_mv > FANCTL_VIN_OK_MV) {
        f->status &= (uint8_t)~FANCTL_STATUS_VIN_LOW;
    }

    // The host watchdog: a quiet host means every fan at full voltage.
    if (f->host_timeout_ds != 0) {
        if (f->host_quiet_ms < UINT32_MAX) {
            f->host_quiet_ms++;
        }
        if (f->host_quiet_ms >= (uint32_t)f->host_timeout_ds * 100u) {
            f->status |= FANCTL_STATUS_HOST_TIMEOUT;
        }
    }
    bool timed_out = (f->status & FANCTL_STATUS_HOST_TIMEOUT) != 0;

    bool any_fault = false;
    for (int n = 0; n < FANCTL_CHANNELS; n++) {
        fanctl_channel_t *c = &f->ch[n];
        uint16_t node_mv = fanctl_adc_to_mv(avg->v[n]);
        uint16_t shunt_mv = fanctl_adc_to_shunt_mv(avg->i[n]);
        c->voltage_mv = node_mv > shunt_mv ? (uint16_t)(node_mv - shunt_mv) : 0;
        c->current_ma = fanctl_adc_to_ma(avg->i[n]);
        c->node_mv = node_mv;
        c->target_mv = timed_out ? FANCTL_MAX_SETPOINT_MV : limit_setpoint(c->request_mv);

        if (!(avg->fitted & (1u << n))) {
            c->fitted_ms = 0;
            if (c->flags & FANCTL_FLAG_FITTED) {
                // Pulled out, or the detect contact has opened for a moment.
                // Stop the drive at once, but keep a latched fault until the
                // board has surely gone: a poor contact must not clear it.
                channel_off(c);
                duty[n] = 0;
                if (++c->absent_ms < FANCTL_FITTED_MS) {
                    any_fault = any_fault || (c->flags & FANCTL_FAULT_MASK);
                    continue;
                }
                c->flags = 0;
                c->trip_count = 0;
            }
            // An empty slot, or one with a jumper cap that feeds the fan
            // from 12 V: measure and report, control nothing.
            c->duty = 0;
            duty[n] = 0;
            check_no_load(c, node_mv >= FANCTL_POWERED_MV);
            check_overload(c);
            if (c->overload_ms == 0) {
                c->flags &= (uint8_t)~FANCTL_FAULT_OVERLOAD;
            }
            any_fault = any_fault || (c->flags & FANCTL_FAULT_MASK);
            continue;
        }
        c->absent_ms = 0;
        if (c->fitted_ms < FANCTL_FITTED_MS && ++c->fitted_ms < FANCTL_FITTED_MS) {
            // Wait for the contacts to settle.
            duty[n] = 0;
            any_fault = any_fault || (c->flags & FANCTL_FAULT_MASK);
            continue;
        }
        if (!(c->flags & FANCTL_FLAG_FITTED)) {
            channel_off(c);
            c->flags = FANCTL_FLAG_FITTED;
        }

        if (c->flags & FANCTL_FAULT_MASK) {
            any_fault = true;
            channel_off(c);
            duty[n] = 0;
            continue;
        }
        if (c->target_mv == 0) {
            channel_off(c);
            duty[n] = 0;
            continue;
        }

        // Ramp towards the target.  Starting from off, begin at what is
        // already on the output, so a spinning fan is not braked.
        if (!(c->flags & FANCTL_FLAG_ON)) {
            c->flags |= FANCTL_FLAG_ON;
            c->ramp_mv = c->voltage_mv < c->target_mv ? c->voltage_mv : c->target_mv;
            // Start the duty at what holds that voltage, not at zero.
            uint32_t start = f->vin_mv ? ((uint32_t)c->ramp_mv * FANCTL_DUTY_MAX) / f->vin_mv : 0;
            c->integral = (int32_t)(start > FANCTL_DUTY_MAX ? FANCTL_DUTY_MAX : start) * 256;
        }
        if (c->ramp_mv < c->target_mv) {
            uint16_t step = (uint16_t)(c->target_mv - c->ramp_mv);
            c->ramp_mv = (uint16_t)(c->ramp_mv + (step > FANCTL_RAMP_MV_PER_MS ? FANCTL_RAMP_MV_PER_MS : step));
        } else if (c->ramp_mv > c->target_mv) {
            uint16_t step = (uint16_t)(c->ramp_mv - c->target_mv);
            c->ramp_mv = (uint16_t)(c->ramp_mv - (step > FANCTL_RAMP_MV_PER_MS ? FANCTL_RAMP_MV_PER_MS : step));
        }
        if (c->ramp_mv == c->target_mv) {
            c->flags |= FANCTL_FLAG_SETTLED;
        } else {
            c->flags &= (uint8_t)~FANCTL_FLAG_SETTLED;
        }

        // Close to the input voltage there is nothing to regulate: hold the
        // switch on.  The integral follows, so that leaving this state later
        // starts from full duty and not from zero.
        bool full_on = (uint32_t)c->ramp_mv + FANCTL_FULL_ON_MARGIN_MV >= f->vin_mv;
        if (full_on) {
            c->flags |= FANCTL_FLAG_FULL_ON;
            c->integral = (int32_t)FANCTL_DUTY_MAX * 256;
        } else {
            c->flags &= (uint8_t)~FANCTL_FLAG_FULL_ON;
            // The loop regulates the fan's + pin against board ground: the
            // target across the fan plus what the shunt drops.
            int32_t error = (int32_t)c->ramp_mv + shunt_mv - node_mv;
            c->integral += KI * error;
            if (c->integral < 0) {
                c->integral = 0;
            }
            if (c->integral > (int32_t)FANCTL_DUTY_MAX * 256) {
                c->integral = (int32_t)FANCTL_DUTY_MAX * 256;
            }
        }
        // Never ask for much more than the output shows.  A healthy output
        // follows the duty within a millisecond; into a short from fan + to
        // board ground, which the shunt does not see, this holds the duty to
        // between a twelfth and an eighth, and the current to what the inductor's resistance
        // passes at one volt.  Measured against the input voltage, so a
        // sagging supply is not mistaken for a short.  (The output cannot be
        // above the input: if the input reads lower, the reading is wrong,
        // and the output's is used.)
        uint32_t vin_mv = f->vin_mv > node_mv ? f->vin_mv : node_mv;
        uint32_t ceiling = vin_mv ? ((uint32_t)(node_mv + FANCTL_DUTY_HEADROOM_MV) * FANCTL_DUTY_MAX) / vin_mv : FANCTL_DUTY_MAX;
        bool pinned = false;
        if (ceiling >= FANCTL_DUTY_MAX) {
            ceiling = FANCTL_DUTY_MAX;
        } else if (c->integral >= (int32_t)ceiling * 256) {
            pinned = true; // the loop wants more than the output justifies
        }
        if (c->integral > (int32_t)ceiling * 256) {
            c->integral = (int32_t)ceiling * 256;
        }
        c->duty = (uint16_t)(c->integral / 256);

        check_overload(c);
        // The output will not come up.  Held at the ceiling with next to
        // nothing on the output is a dead short; held there for longer with
        // some voltage is a partial one, which would otherwise sit at about
        // 3 A for ever.
        if (pinned) {
            c->pinned_ms++;
            c->undervolt_ms = node_mv < FANCTL_DUTY_HEADROOM_MV ? (uint16_t)(c->undervolt_ms + 1) : 0;
            if (c->undervolt_ms >= FANCTL_UNDERVOLT_MS || c->pinned_ms >= FANCTL_PINNED_MS) {
                c->flags |= FANCTL_FAULT_SHORT;
            }
        } else {
            c->pinned_ms = 0;
            c->undervolt_ms = 0;
        }
        check_no_load(c, (c->flags & FANCTL_FLAG_SETTLED) != 0);

        if (c->flags & FANCTL_FAULT_MASK) {
            any_fault = true;
            channel_off(c);
        }
        duty[n] = c->duty;
    }
    if (any_fault) {
        f->status |= FANCTL_STATUS_ANY_FAULT;
    } else {
        f->status &= (uint8_t)~FANCTL_STATUS_ANY_FAULT;
    }
}

static uint8_t read16(fanctl_t *f, uint16_t value, bool high) {
    if (high) {
        return f->latch_hi;
    }
    f->latch_hi = (uint8_t)(value >> 8);
    return (uint8_t)value;
}

uint8_t fanctl_reg_read(fanctl_t *f, uint8_t reg) {
    switch (reg) {
    case FANCTL_REG_ID:
        return FANCTL_ID;
    case FANCTL_REG_VERSION_MAJOR:
        return FANCTL_VERSION_MAJOR;
    case FANCTL_REG_VERSION_MINOR:
        return FANCTL_VERSION_MINOR;
    case FANCTL_REG_STATUS:
        return f->status;
    case FANCTL_REG_VIN:
    case FANCTL_REG_VIN + 1:
        return read16(f, f->vin_mv, reg != FANCTL_REG_VIN);
    case FANCTL_REG_HOST_TIMEOUT:
    case FANCTL_REG_HOST_TIMEOUT + 1:
        return read16(f, f->host_timeout_ds, reg != FANCTL_REG_HOST_TIMEOUT);
    default:
        break;
    }
    if (reg >= FANCTL_REG_CHANNEL0 && reg < FANCTL_REG_CHANNEL0 + FANCTL_REG_CHANNEL_SIZE * FANCTL_CHANNELS) {
        const fanctl_channel_t *c = &f->ch[(reg - FANCTL_REG_CHANNEL0) / FANCTL_REG_CHANNEL_SIZE];
        uint8_t field = (uint8_t)((reg - FANCTL_REG_CHANNEL0) % FANCTL_REG_CHANNEL_SIZE);
        switch (field & 0xFE) {
        case FANCTL_CH_SETPOINT:
            return read16(f, c->request_mv, field & 1);
        case FANCTL_CH_VOLTAGE:
            return read16(f, c->voltage_mv, field & 1);
        case FANCTL_CH_CURRENT:
            return read16(f, c->current_ma, field & 1);
        default:
            return field == FANCTL_CH_FLAGS ? c->flags : (uint8_t)(((uint32_t)c->duty * 255u) / FANCTL_DUTY_MAX);
        }
    }
    return 0;
}

void fanctl_reg_write(fanctl_t *f, uint8_t reg, uint8_t value) {
    // Any write shows that the host is alive.
    f->host_quiet_ms = 0;
    f->status &= (uint8_t)~FANCTL_STATUS_HOST_TIMEOUT;

    if (reg == FANCTL_REG_HOST_TIMEOUT) {
        f->pending_lo = value;
    } else if (reg == FANCTL_REG_HOST_TIMEOUT + 1) {
        f->host_timeout_ds = (uint16_t)(((uint16_t)value << 8) | f->pending_lo);
    } else if (reg == FANCTL_REG_CLEAR) {
        for (int n = 0; n < FANCTL_CHANNELS; n++) {
            if (value & (1u << n)) {
                f->ch[n].flags &= (uint8_t)~FANCTL_FAULT_MASK;
                f->ch[n].trip_count = 0;
            }
        }
    } else if (reg >= FANCTL_REG_CHANNEL0 && reg < FANCTL_REG_CHANNEL0 + FANCTL_REG_CHANNEL_SIZE * FANCTL_CHANNELS) {
        fanctl_channel_t *c = &f->ch[(reg - FANCTL_REG_CHANNEL0) / FANCTL_REG_CHANNEL_SIZE];
        uint8_t field = (uint8_t)((reg - FANCTL_REG_CHANNEL0) % FANCTL_REG_CHANNEL_SIZE);
        if (field == FANCTL_CH_SETPOINT) {
            f->pending_lo = value;
        } else if (field == FANCTL_CH_SETPOINT + 1) {
            c->request_mv = (uint16_t)(((uint16_t)value << 8) | f->pending_lo);
        }
    }
}
