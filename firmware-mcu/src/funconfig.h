// SPDX-License-Identifier: Apache-2.0
// ch32fun's configuration for the esp32-to-fans voltage controller.
#ifndef _FUNCONFIG_H
#define _FUNCONFIG_H

#define CH32V20x 1

// The internal 8 MHz oscillator times 6: 48 MHz.  No crystal is fitted.
#define FUNCONF_USE_HSI 1
#define FUNCONF_USE_PLL 1
#define FUNCONF_PLL_MULTIPLIER 6
#define FUNCONF_SYSTICK_USE_HCLK 1

// No printf over the debug wire: the ESP32 is the only thing on it, and it
// programs the chip there; it does not listen.
#define FUNCONF_USE_DEBUGPRINTF 0
#define FUNCONF_DEBUG_HARDFAULT 0

#endif
