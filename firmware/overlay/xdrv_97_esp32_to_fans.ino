/*
  xdrv_97_esp32_to_fans.ino - four-fan controller board (github.com/mithro/esp32-to-fans)

  SPDX-License-Identifier: GPL-3.0-or-later

  Copied into tasmota/tasmota_xdrv_driver/ of the Tasmota checkout by
  firmware/build.py.

  The ESP32-C3 drives each fan's PWM pin and counts its tach pulses.  If the
  board's voltage controller (a CH32V203 on I2C) is fitted, this also sets
  each fan's supply voltage through it and reports what it measures.

  NOT YET RUN ON HARDWARE.

  Commands (x = 1..4; without a value they report):
    FanPwm<x> 0..100       duty on the fan's PWM pin, per cent
    FanVoltage<x> mV       supply voltage: 0 = off, 3000..12000
    FanClear<x>            clear a latched short or overload fault
  Nothing is stored: after a restart every fan is at 100 % and 12 V, which is
  also what the hardware does while the ESP32 is in reset.  Set other values
  from a rule on System#Boot.
*/

#ifdef ESP32
#ifdef USE_ESP32_TO_FANS

#define XDRV_97 97

#define FANS_CHANNELS 4
#define FANS_PWM_HZ 25000           // Intel's 4-wire fan specification
#define FANS_PWM_RANGE 255
#define FANS_TACH_PULSES_PER_REV 2
#define FANS_TACH_MIN_US 1000       // closer edges are noise: 30000 rpm
#define FANS_STALL_MA 30            // drawing this with no tach pulses: stalled
#define FANS_STALL_SECONDS 3

// The voltage controller (firmware-mcu/core/fanctl.h).
#define FANS_I2C_ADDRESS 0x16
#define FANS_REG_ID 0x00
#define FANS_ID 0xFA
#define FANS_REG_CLEAR 0x08
#define FANS_REG_CHANNEL0 0x10
#define FANS_REG_CHANNEL_SIZE 0x08
#define FANS_REG_COUNT (FANS_REG_CHANNEL0 + FANS_REG_CHANNEL_SIZE * FANS_CHANNELS)
#define FANS_FLAG_ON 0x01
#define FANS_FLAG_NO_LOAD 0x04
#define FANS_FAULT_SHORT 0x10
#define FANS_FAULT_OVERLOAD 0x20
#define FANS_FLAG_FITTED 0x40       // a voltage board is in the slot
#define FANS_POWERED_MV 2000        // with no voltage board: a supply above this is on
#define FANS_STATUS_VIN_LOW 0x01
#define FANS_STATUS_WATCHDOG_RESET 0x08

// The board's wiring.  The PWM pins drive an open-drain FET, which inverts.
static const uint8_t kFansPwmPin[FANS_CHANNELS] = { 4, 5, 10, 21 };
static const uint8_t kFansTachPin[FANS_CHANNELS] = { 0, 1, 3, 20 };

struct FansChannel {
  volatile uint32_t pulses;       // tach edges, counted in the interrupt
  volatile uint32_t last_edge_us;
  uint32_t pulses_seen;           // as of the last second
  uint16_t rpm;
  bool has_tach;                  // has ever produced a pulse
  uint8_t quiet_seconds;          // seconds without one
  uint8_t pwm;                    // per cent
  uint16_t set_mv;
  uint16_t mv;                    // measured across the fan
  uint16_t ma;
  uint8_t flags;
};

struct {
  FansChannel ch[FANS_CHANNELS];
  bool controller;                // the CH32V203 answers
  uint8_t version_major;
  uint8_t version_minor;
  uint8_t status;
  uint16_t vin_mv;
  uint8_t seconds;
} Fans;

static void IRAM_ATTR FansTachIsr(void *arg) {
  FansChannel *c = (FansChannel *)arg;
  uint32_t now = micros();
  if (now - c->last_edge_us >= FANS_TACH_MIN_US) {
    c->pulses = c->pulses + 1;
    c->last_edge_us = now;
  }
}

static void FansApplyPwm(uint32_t n) {
  // The output is inverted when attached, so this is the fan's duty.
  analogWrite(kFansPwmPin[n], (Fans.ch[n].pwm * FANS_PWM_RANGE) / 100);
}

// Tasmota's I2cReadBuffer() and I2cWriteBuffer() return true on FAILURE.
// These two return true on success.
static bool FansRead(uint8_t reg, uint8_t *data, uint16_t len) {
  return !I2cReadBuffer(FANS_I2C_ADDRESS, reg, data, len);
}

static bool FansWrite16(uint8_t reg, uint16_t value) {
  uint8_t data[2] = { (uint8_t)value, (uint8_t)(value >> 8) };  // little-endian
  return !I2cWriteBuffer(FANS_I2C_ADDRESS, reg, data, 2);
}

static void FansDetect(void) {
  if (!TasmotaGlobal.i2c_enabled[0]) { return; }
  if (!I2cSetDevice(FANS_I2C_ADDRESS)) { return; }
  uint8_t id[3];
  if (!FansRead(FANS_REG_ID, id, 3) || (id[0] != FANS_ID)) { return; }
  Fans.controller = true;
  Fans.version_major = id[1];
  Fans.version_minor = id[2];
  I2cSetActiveFound(FANS_I2C_ADDRESS, "CH32V203 fans");
}

static void FansPollController(void) {
  uint8_t reg[FANS_REG_COUNT];
  if (!FansRead(0, reg, sizeof(reg)) || (reg[FANS_REG_ID] != FANS_ID)) {
    // Gone: it is being reprogrammed or has lost power.  Keep trying.
    Fans.controller = false;
    I2cResetActive(FANS_I2C_ADDRESS);
    return;
  }
  Fans.status = reg[0x03];
  Fans.vin_mv = reg[0x04] | (reg[0x05] << 8);
  for (uint32_t n = 0; n < FANS_CHANNELS; n++) {
    const uint8_t *r = &reg[FANS_REG_CHANNEL0 + FANS_REG_CHANNEL_SIZE * n];
    Fans.ch[n].mv = r[2] | (r[3] << 8);
    Fans.ch[n].ma = r[4] | (r[5] << 8);
    Fans.ch[n].flags = r[6];
    // Written every second: it is the controller's sign that we are alive,
    // and it puts the setpoints back after the controller restarts.
    FansWrite16(FANS_REG_CHANNEL0 + FANS_REG_CHANNEL_SIZE * n, Fans.ch[n].set_mv);
  }
}

static void FansInit(void) {
#ifdef USE_USB_CDC_CONSOLE
  // With no USB host attached, Tasmota moves its console to the UART, whose
  // pins on an ESP32-C3 are GPIO20 and GPIO21: fan 4's tach and PWM.  Nothing
  // can be listening there on this board, so give the pins back.  (Until
  // here, about a second into boot, the UART holds GPIO21 high and fan 4's
  // PWM input at 0 %.)
  if (tasconsole_serial) {
    Serial.end();
  }
#endif  // USE_USB_CDC_CONSOLE
  // All four outputs share LEDC timer 0, which is Tasmota's global PWM
  // timer: set it to 25 kHz, and the pins attached below use it.  Giving
  // each pin its own frequency would take a timer each, and there are four.
  analogWriteFreqRange(FANS_PWM_HZ, FANS_PWM_RANGE);
  for (uint32_t n = 0; n < FANS_CHANNELS; n++) {
    FansChannel *c = &Fans.ch[n];
    c->pwm = 100;
    c->set_mv = 12000;
    pinMode(kFansTachPin[n], INPUT);  // the board has the pull-up
    attachInterruptArg(kFansTachPin[n], FansTachIsr, c, FALLING);
    analogAttach(kFansPwmPin[n], true);
    FansApplyPwm(n);
  }
  FansDetect();
  AddLog(LOG_LEVEL_INFO, PSTR("FAN: esp32-to-fans, voltage controller %s"), Fans.controller ? "found" : "not found");
}

static void FansEverySecond(void) {
  Fans.seconds++;
  for (uint32_t n = 0; n < FANS_CHANNELS; n++) {
    FansChannel *c = &Fans.ch[n];
    uint32_t pulses = c->pulses;
    uint32_t delta = pulses - c->pulses_seen;
    c->pulses_seen = pulses;
    c->rpm = (delta * 60) / FANS_TACH_PULSES_PER_REV;
    if (delta) {
      c->has_tach = true;
      c->quiet_seconds = 0;
    } else if (c->quiet_seconds < 255) {
      c->quiet_seconds++;
    }
  }
  if (Fans.controller) {
    FansPollController();
  } else if (0 == (Fans.seconds % 5)) {
    FansDetect();
  }
}

static const char *FansState(uint32_t n) {
  const FansChannel *c = &Fans.ch[n];
  if (Fans.controller) {
    if (c->flags & FANS_FAULT_SHORT) { return "short"; }
    if (c->flags & FANS_FAULT_OVERLOAD) { return "overload"; }
    if (c->flags & FANS_FLAG_FITTED) {
      if (!(c->flags & FANS_FLAG_ON)) { return "off"; }
    } else if (c->mv < FANS_POWERED_MV) {
      return "nopower";  // neither a voltage board nor a jumper cap
    }
    if (c->flags & FANS_FLAG_NO_LOAD) { return "nofan"; }
    if (c->has_tach && (c->ma > FANS_STALL_MA) && (c->quiet_seconds >= FANS_STALL_SECONDS)) { return "stalled"; }
    return "ok";
  }
  if (c->has_tach && (c->quiet_seconds >= FANS_STALL_SECONDS)) { return "stopped"; }
  return c->has_tach ? "ok" : "notach";
}

static void FansShow(bool json) {
  if (json) {
    ResponseAppend_P(PSTR(",\"Fans\":{\"Controller\":%d"), Fans.controller);
    if (Fans.controller) {
      ResponseAppend_P(PSTR(",\"Version\":\"%d.%d\",\"Vin\":%d.%03d,\"VinLow\":%d,\"WatchdogReset\":%d"), Fans.version_major, Fans.version_minor,
        Fans.vin_mv / 1000, Fans.vin_mv % 1000, (Fans.status & FANS_STATUS_VIN_LOW) ? 1 : 0, (Fans.status & FANS_STATUS_WATCHDOG_RESET) ? 1 : 0);
    }
    for (uint32_t n = 0; n < FANS_CHANNELS; n++) {
      const FansChannel *c = &Fans.ch[n];
      ResponseAppend_P(PSTR(",\"Fan%d\":{\"Rpm\":%d,\"Pwm\":%d,\"State\":\"%s\""), n + 1, c->rpm, c->pwm, FansState(n));
      if (Fans.controller) {
        ResponseAppend_P(PSTR(",\"VoltageBoard\":%d,\"SetVoltage\":%d.%03d,\"Voltage\":%d.%03d,\"Current\":%d.%03d"),
          (c->flags & FANS_FLAG_FITTED) ? 1 : 0, c->set_mv / 1000, c->set_mv % 1000, c->mv / 1000, c->mv % 1000, c->ma / 1000, c->ma % 1000);
      }
      ResponseAppend_P(PSTR("}"));
    }
    ResponseAppend_P(PSTR("}"));
#ifdef USE_WEBSERVER
  } else {
    if (Fans.controller) {
      WSContentSend_PD(PSTR("{s}Fan supply{m}%d.%02d V%s{e}"), Fans.vin_mv / 1000, (Fans.vin_mv % 1000) / 10, (Fans.status & FANS_STATUS_VIN_LOW) ? " (low)" : "");
    }
    for (uint32_t n = 0; n < FANS_CHANNELS; n++) {
      const FansChannel *c = &Fans.ch[n];
      if (Fans.controller) {
        WSContentSend_PD(PSTR("{s}Fan %d{m}%d rpm, %d %%, %d.%02d V, %d mA, %s{e}"), n + 1, c->rpm, c->pwm, c->mv / 1000, (c->mv % 1000) / 10, c->ma, FansState(n));
      } else {
        WSContentSend_PD(PSTR("{s}Fan %d{m}%d rpm, %d %%, %s{e}"), n + 1, c->rpm, c->pwm, FansState(n));
      }
    }
#endif  // USE_WEBSERVER
  }
}

/*********************************************************************************************\
 * Commands
\*********************************************************************************************/

const char kFansCommands[] PROGMEM = "Fan|"  // prefix
  "Pwm|Voltage|Clear";

void CmndFanPwm(void);
void CmndFanVoltage(void);
void CmndFanClear(void);

void (* const FansCommand[])(void) PROGMEM = {
  &CmndFanPwm, &CmndFanVoltage, &CmndFanClear };

static bool FansIndexOk(void) {
  if ((XdrvMailbox.index >= 1) && (XdrvMailbox.index <= FANS_CHANNELS)) { return true; }
  ResponseCmndError();
  return false;
}

void CmndFanPwm(void) {
  if (!FansIndexOk()) { return; }
  uint32_t n = XdrvMailbox.index - 1;
  if (XdrvMailbox.data_len > 0) {
    if ((XdrvMailbox.payload < 0) || (XdrvMailbox.payload > 100)) { ResponseCmndError(); return; }
    Fans.ch[n].pwm = XdrvMailbox.payload;
    FansApplyPwm(n);
  }
  ResponseCmndIdxNumber(Fans.ch[n].pwm);
}

void CmndFanVoltage(void) {
  if (!FansIndexOk()) { return; }
  uint32_t n = XdrvMailbox.index - 1;
  if (XdrvMailbox.data_len > 0) {
    int32_t mv = XdrvMailbox.payload;
    // Without a voltage board in the slot there is nothing to set.
    if (!Fans.controller || !(Fans.ch[n].flags & FANS_FLAG_FITTED) || (mv < 0) || (mv > 12000) || ((mv > 0) && (mv < 3000))) { ResponseCmndError(); return; }
    Fans.ch[n].set_mv = mv;
    if (!FansWrite16(FANS_REG_CHANNEL0 + FANS_REG_CHANNEL_SIZE * n, Fans.ch[n].set_mv)) { ResponseCmndFailed(); return; }
  }
  ResponseCmndIdxNumber(Fans.ch[n].set_mv);
}

void CmndFanClear(void) {
  if (!FansIndexOk()) { return; }
  if (!Fans.controller || !I2cWrite8(FANS_I2C_ADDRESS, FANS_REG_CLEAR, 1 << (XdrvMailbox.index - 1))) { ResponseCmndError(); return; }
  ResponseCmndDone();
}

/*********************************************************************************************\
 * Interface
\*********************************************************************************************/

bool Xdrv97(uint32_t function) {
  bool result = false;

  switch (function) {
    case FUNC_INIT:
      FansInit();
      break;
    case FUNC_EVERY_SECOND:
      FansEverySecond();
      break;
    case FUNC_JSON_APPEND:
      FansShow(true);
      break;
#ifdef USE_WEBSERVER
    case FUNC_WEB_SENSOR:
      FansShow(false);
      break;
#endif  // USE_WEBSERVER
    case FUNC_COMMAND:
      result = DecodeCommand(kFansCommands, FansCommand);
      break;
    case FUNC_ACTIVE:
      result = true;
      break;
  }
  return result;
}

#endif  // USE_ESP32_TO_FANS
#endif  // ESP32
