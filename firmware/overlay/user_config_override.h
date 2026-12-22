/* user_config_override.h - ESP32-C3 SuperMini on the esp32-to-fans board
 * (github.com/mithro/esp32-to-fans)
 * SPDX-License-Identifier: GPL-3.0-or-later
 * Copied into tasmota/ of the Tasmota checkout by firmware/build.py.
 * Only #define / #undef here; the driver is xdrv_97_esp32_to_fans.ino. */
#ifndef _USER_CONFIG_OVERRIDE_H_
#define _USER_CONFIG_OVERRIDE_H_

#ifndef USE_ESP32_TO_FANS
#define USE_ESP32_TO_FANS               // the fan driver, xdrv_97_esp32_to_fans.ino
#endif
#ifndef USE_I2C
#define USE_I2C                         // the voltage controller and I2C temperature sensors
#endif
#ifndef USE_DS18x20
#define USE_DS18x20                     // 1-Wire temperature sensors on GPIO2
#endif

#undef  PROJECT
#define PROJECT             "fans"
#undef  FRIENDLY_NAME
#define FRIENDLY_NAME       "Fans"
#undef  OTA_URL
#define OTA_URL             ""          // a stock tasmota32c3 OTA image would not have this driver

/* The board's pins.  Only the pins Tasmota's own drivers use are named:
 * GPIO2 1-Wire (1312), GPIO6 I2C SDA (640), GPIO7 I2C SCL (608).  The fan
 * driver takes GPIO0, 1, 3, 20 (tach) and GPIO4, 5, 10, 21 (PWM) itself.
 * GPIO8 and GPIO9 are the CH32V203's debug port and the ESP32's strap pins,
 * and are left alone. */
#undef  USER_TEMPLATE
#define USER_TEMPLATE "{\"NAME\":\"esp32-to-fans\",\"GPIO\":[0,0,1312,0,0,0,640,608,0,0,0,0,0,0,0,0,0,0,0,0,0,0],\"FLAG\":0,\"BASE\":1}"
#undef  MODULE
#define MODULE              USER_MODULE

/* ---------- boot-safety guardrails, as in esp32-to-433mhz and esp32-to-gps ----------
 * Configuration changes that would remove the USB / ROM-download recovery
 * path become build errors here, rather than a node that cannot be recovered. */

// The USB-Serial-JTAG console must stay the console (board esp32c3, never the UART-only esp32c3ser).
// The fan driver also needs it: GPIO20 and GPIO21, the UART's pins, are a tach input and a PWM output.
#if defined(ESP32C3) && !defined(USE_USB_CDC_CONSOLE)
#error "esp32-to-fans: the USB-Serial-JTAG console must stay enabled (board esp32c3, never esp32c3ser)."
#endif
#if defined(CONFIG_ESP_CONSOLE_NONE)
#error "esp32-to-fans: CONFIG_ESP_CONSOLE_NONE disables the console."
#endif

// Secure boot, flash encryption and disabling ROM download burn eFuses and can block esptool recovery for good.
#if defined(CONFIG_SECURE_BOOT) || defined(CONFIG_SECURE_FLASH_ENC_ENABLED) || defined(CONFIG_FLASH_ENCRYPTION_ENABLED)
#error "esp32-to-fans: secure boot / flash encryption must not be enabled."
#endif
#if defined(CONFIG_SECURE_DISABLE_ROM_DL_MODE) || defined(CONFIG_SECURE_UART_ROM_DL_MODE)
#error "esp32-to-fans: ROM download mode must stay reachable."
#endif

// A crash must reboot, not hang.
#if defined(CONFIG_ESP_TASK_WDT_EN) && !defined(CONFIG_ESP_TASK_WDT_INIT)
#error "esp32-to-fans: the task watchdog must be initialised."
#endif

#endif  // _USER_CONFIG_OVERRIDE_H_
