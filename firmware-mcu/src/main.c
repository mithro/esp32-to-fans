// SPDX-License-Identifier: Apache-2.0
// The CH32V203C8T6 on the esp32-to-fans board: four buck converters under
// closed-loop control, with an I2C register interface to the ESP32.
//
// Everything that decides anything is in ../core/fanctl.c, which the host
// tests also run.  This file is the hardware around it:
//
//   TIM1 CH1..CH4, PA8..PA11   50 kHz PWM to the four converters
//   ADC1 IN0..IN8, PA0..PA7, PB0   scanned continuously into DMA1 channel 1
//   I2C1, PB6 SCL / PB7 SDA    slave at FANCTL_I2C_ADDRESS
//   SysTick                     the millisecond tick
//   IWDG                        independent watchdog, always on
//
// NOT YET RUN ON HARDWARE.  It compiles; the register sequences follow WCH's
// reference manual (CH32FV2x_V3xRM) and ch32fun's own code, and need the
// bench checks listed in the design document.
//
// USB must never be enabled: PA11 is TIM1_CH4 here, and the USB peripheral
// takes the pin over when it is switched on.
#include "ch32fun.h"

#include "fanctl.h"

#define PWM_HZ 50000u
#define PWM_PERIOD (FUNCONF_SYSTEM_CORE_CLOCK / PWM_HZ) // 960 counts at 48 MHz
_Static_assert(FUNCONF_SYSTEM_CORE_CLOCK == 48000000, "the PWM, ADC and I2C clocks below assume 48 MHz");
#define SCAN_LENGTH 9
// Scans expected per millisecond: 9 conversions of 71.5 + 12.5 ADC clocks at
// 12 MHz take 63 us.  Fewer than a quarter of that and the ADC is not running.
#define MIN_SCANS_PER_TICK 4

static fanctl_t fan;
static volatile uint16_t adc_scan[SCAN_LENGTH]; // v1..v4, i1..i4, vin: written by DMA
static volatile uint32_t acc[SCAN_LENGTH];      // sums since the last tick
static volatile uint16_t acc_scans;
static volatile uint8_t tick_due;

// I2C slave state.
static uint8_t i2c_reg;      // the register address, counting up
static uint8_t i2c_first;    // the next byte received is the register address
static uint8_t i2c_sending;  // we are the transmitter in this transfer

// ---- PWM ------------------------------------------------------------------
// Channels 1 and 3 switch on at the start of the period and channels 2 and 4
// at its end, so the four do not all draw from the input capacitor at once.
static void pwm_set(int n, uint16_t thousandths) {
    uint32_t on = ((uint32_t)thousandths * PWM_PERIOD) / FANCTL_DUTY_MAX;
    switch (n) {
    case 0:
        TIM1->CH1CVR = on; // PWM mode 1: high while the counter is below this
        break;
    case 1:
        TIM1->CH2CVR = PWM_PERIOD - on; // PWM mode 2: high from this to the end
        break;
    case 2:
        TIM1->CH3CVR = on;
        break;
    default:
        TIM1->CH4CVR = PWM_PERIOD - on;
        break;
    }
}

static void pwm_init(void) {
    RCC->APB2PCENR |= RCC_APB2Periph_TIM1;
    RCC->APB2PRSTR |= RCC_APB2Periph_TIM1;
    RCC->APB2PRSTR &= ~RCC_APB2Periph_TIM1;

    TIM1->PSC = 0;
    TIM1->ATRLR = PWM_PERIOD - 1;
    // Output compare mode in bits 6:4 and 14:12 (6 = PWM mode 1, 7 = PWM mode
    // 2), compare preload in bits 3 and 11.
    TIM1->CHCTLR1 = (6u << 4) | (1u << 3) | (7u << 12) | (1u << 11);
    TIM1->CHCTLR2 = (6u << 4) | (1u << 3) | (7u << 12) | (1u << 11);
    for (int n = 0; n < FANCTL_CHANNELS; n++) {
        pwm_set(n, 0);
    }
    TIM1->SWEVGR = 1;                                         // UG: load the preloaded registers
    TIM1->CCER = (1u << 0) | (1u << 4) | (1u << 8) | (1u << 12); // CC1E..CC4E, active high
    TIM1->BDTR = TIM_MOE;
    TIM1->CTLR1 = TIM_ARPE | TIM_CEN;

    // Only now give the pins to the timer.  Until here they float, and the
    // 10k pull-down on each voltage board (R3) holds its converter off.
    funPinMode(PA8, GPIO_CFGLR_OUT_10Mhz_AF_PP);
    funPinMode(PA9, GPIO_CFGLR_OUT_10Mhz_AF_PP);
    funPinMode(PA10, GPIO_CFGLR_OUT_10Mhz_AF_PP);
    funPinMode(PA11, GPIO_CFGLR_OUT_10Mhz_AF_PP);
}

// ---- ADC ------------------------------------------------------------------
void DMA1_Channel1_IRQHandler(void) __attribute__((interrupt));
void DMA1_Channel1_IRQHandler(void) {
    DMA1->INTFCR = DMA1_IT_GL1; // clear this channel's flags

    fanctl_samples_t s;
    for (int n = 0; n < FANCTL_CHANNELS; n++) {
        s.v[n] = adc_scan[n];
        s.i[n] = adc_scan[FANCTL_CHANNELS + n];
    }
    s.vin = adc_scan[2 * FANCTL_CHANNELS];
    s.fitted = 0; // not used here

    uint8_t off = fanctl_fast(&fan, &s);
    for (int n = 0; n < FANCTL_CHANNELS; n++) {
        if (off & (1u << n)) {
            pwm_set(n, 0);
        }
    }
    for (int k = 0; k < SCAN_LENGTH; k++) {
        acc[k] += adc_scan[k];
    }
    acc_scans++;
}

static void adc_init(void) {
    for (int pin = PA0; pin <= PA7; pin++) {
        funPinMode(pin, GPIO_CFGLR_IN_ANALOG);
    }
    funPinMode(PB0, GPIO_CFGLR_IN_ANALOG);

    // ADC clock: PCLK2 / 4 = 12 MHz, inside the 14 MHz limit.
    RCC->CFGR0 = (RCC->CFGR0 & ~RCC_ADCPRE) | RCC_ADCPRE_DIV4;
    RCC->APB2PCENR |= RCC_APB2Periph_ADC1;
    RCC->APB2PRSTR |= RCC_APB2Periph_ADC1;
    RCC->APB2PRSTR &= ~RCC_APB2Periph_ADC1;
    RCC->AHBPCENR |= RCC_AHBPeriph_DMA1;

    // Nine conversions, channels 0 to 8 in order.
    ADC1->RSQR1 = (uint32_t)(SCAN_LENGTH - 1) << 20;
    ADC1->RSQR2 = (6u << 0) | (7u << 5) | (8u << 10);
    ADC1->RSQR3 = (0u << 0) | (1u << 5) | (2u << 10) | (3u << 15) | (4u << 20) | (5u << 25);
    // 71.5 cycles of sampling (code 6) on every channel: the dividers are
    // 7.5 k behind a capacitor, the shunt signals 10 k behind one.
    uint32_t sample = 0;
    for (int ch = 0; ch < SCAN_LENGTH; ch++) {
        sample |= 6u << (3 * ch);
    }
    ADC1->SAMPTR2 = sample;

    DMA1_Channel1->PADDR = (uint32_t)&ADC1->RDATAR;
    DMA1_Channel1->MADDR = (uint32_t)adc_scan;
    DMA1_Channel1->CNTR = SCAN_LENGTH;
    // Circular, memory increment, 16-bit both sides, interrupt on each
    // completed scan.
    DMA1_Channel1->CFGR = DMA_CFGR1_CIRC | (1u << 7) | (1u << 8) | (1u << 10) | (1u << 1) | (1u << 0);
    NVIC_EnableIRQ(DMA1_Channel1_IRQn);

    ADC1->CTLR1 = ADC_SCAN;
    // On, continuous, DMA, software start as the trigger.
    ADC1->CTLR2 = ADC_ADON | ADC_CONT | ADC_DMA | ADC_EXTSEL | ADC_EXTTRIG;
    Delay_Ms(1);
    ADC1->CTLR2 |= ADC_RSTCAL;
    while (ADC1->CTLR2 & ADC_RSTCAL) {
    }
    ADC1->CTLR2 |= ADC_CAL;
    while (ADC1->CTLR2 & ADC_CAL) {
    }
    ADC1->CTLR2 |= ADC_SWSTART;
}

// ---- I2C slave ------------------------------------------------------------
void I2C1_EV_IRQHandler(void) __attribute__((interrupt));
void I2C1_EV_IRQHandler(void) {
    uint16_t s1 = I2C1->STAR1;

    if (s1 & I2C_STAR1_ADDR) {
        // Reading STAR2 after STAR1 clears ADDR and says which way we go.
        i2c_sending = (I2C1->STAR2 & I2C_STAR2_TRA) != 0;
        if (!i2c_sending) {
            i2c_first = 1;
        }
    }
    if (s1 & I2C_STAR1_RXNE) {
        uint8_t byte = (uint8_t)I2C1->DATAR;
        if (i2c_first) {
            i2c_reg = byte;
            i2c_first = 0;
        } else {
            fanctl_reg_write(&fan, i2c_reg++, byte);
        }
    }
    if ((s1 & I2C_STAR1_TXE) && i2c_sending) {
        I2C1->DATAR = fanctl_reg_read(&fan, i2c_reg++);
    }
    if (s1 & I2C_STAR1_STOPF) {
        // STOPF is cleared by reading STAR1 (done) and writing CTLR1.
        I2C1->CTLR1 |= I2C_CTLR1_PE;
        i2c_sending = 0;
    }
}

void I2C1_ER_IRQHandler(void) __attribute__((interrupt));
void I2C1_ER_IRQHandler(void) {
    // An acknowledge failure is how the master ends a read; the others are
    // bus faults.  Either way: clear, and stop sending.
    I2C1->STAR1 &= (uint16_t)~(I2C_STAR1_AF | I2C_STAR1_BERR | I2C_STAR1_ARLO | I2C_STAR1_OVR);
    i2c_sending = 0;
}

static void i2c_init(void) {
    // PCLK1 = HCLK / 2 = 24 MHz, which the I2C clock field can describe.
    RCC->CFGR0 = (RCC->CFGR0 & ~RCC_PPRE1) | RCC_PPRE1_DIV2;
    RCC->APB1PCENR |= RCC_APB1Periph_I2C1;
    RCC->APB1PRSTR |= RCC_APB1Periph_I2C1;
    RCC->APB1PRSTR &= ~RCC_APB1Periph_I2C1;

    funPinMode(PB6, GPIO_CFGLR_OUT_10Mhz_AF_OD);
    funPinMode(PB7, GPIO_CFGLR_OUT_10Mhz_AF_OD);

    uint32_t pclk1_mhz = FUNCONF_SYSTEM_CORE_CLOCK / 2 / 1000000;
    I2C1->CTLR2 = (uint16_t)(pclk1_mhz | I2C_CTLR2_ITERREN | I2C_CTLR2_ITEVTEN | I2C_CTLR2_ITBUFEN);
    I2C1->CKCFGR = (uint16_t)(FUNCONF_SYSTEM_CORE_CLOCK / 2 / (2 * 100000)); // 100 kHz, used only as a master
    I2C1->OADDR1 = (uint16_t)(FANCTL_I2C_ADDRESS << 1);
    I2C1->CTLR1 = I2C_CTLR1_PE;
    I2C1->CTLR1 |= I2C_CTLR1_ACK;
    NVIC_EnableIRQ(I2C1_EV_IRQn);
    NVIC_EnableIRQ(I2C1_ER_IRQn);
}

// ---- Tick and watchdog -----------------------------------------------------
void SysTick_Handler(void) __attribute__((interrupt));
void SysTick_Handler(void) {
    SysTick->CMP += DELAY_MS_TIME;
    SysTick->SR = 0;
    tick_due = 1;
}

static void tick_init(void) {
    SysTick->CTLR = 0;
    SysTick->CMP = DELAY_MS_TIME - 1;
    SysTick->CNT = 0;
    SysTick->CTLR = SYSTICK_CTLR_STE | SYSTICK_CTLR_STIE | SYSTICK_CTLR_STCLK;
    NVIC_EnableIRQ(SysTick_IRQn);
}

static void watchdog_init(void) {
    IWDG->CTLR = IWDG_WriteAccess_Enable;
    IWDG->PSCR = IWDG_Prescaler_32; // 40 kHz / 32: 0.8 ms a count
    IWDG->RLDR = 250;               // about 200 ms
    IWDG->CTLR = 0xAAAA;            // reload
    IWDG->CTLR = 0xCCCC;            // start; it cannot be stopped again
}

int main(void) {
    SystemInit();

    bool watchdog_reset = (RCC->RSTSCKR & RCC_IWDGRSTF) != 0;
    RCC->RSTSCKR |= RCC_RMVF;
    watchdog_init();
    fanctl_init(&fan, watchdog_reset);

    funGpioInitAll();
    // Pins nothing is connected to: inputs with a pull-down, so that they do
    // not float.  PA13 and PA14 stay the debug port, which the ESP32 uses.
    static const uint8_t unused[] = {PA12, PA15, PB1, PB2, PB3, PB4, PB5, PB8, PB9, PB10, PB11, PC13, PC14, PC15};
    for (unsigned k = 0; k < sizeof(unused); k++) {
        funPinMode(unused[k], GPIO_CFGLR_IN_PUPD);
        funDigitalWrite(unused[k], FUN_LOW);
    }
    // PB12 to PB15: a voltage board in slot 1 to 4 grounds its pin, through
    // 4.7k on the base; the pull-ups here hold it high otherwise.
    for (int pin = PB12; pin <= PB15; pin++) {
        funPinMode(pin, GPIO_CFGLR_IN_PUPD);
        funDigitalWrite(pin, FUN_HIGH);
    }

    pwm_init();
    adc_init();
    i2c_init();
    tick_init();

    for (;;) {
        if (!tick_due) {
            continue;
        }
        tick_due = 0;

        // The core's functions must not interrupt each other.  The DMA keeps
        // scanning meanwhile, and the I2C peripheral stretches the clock.
        NVIC_DisableIRQ(DMA1_Channel1_IRQn);
        NVIC_DisableIRQ(I2C1_EV_IRQn);
        uint16_t scans = acc_scans;
        if (scans >= MIN_SCANS_PER_TICK) {
            fanctl_samples_t avg;
            for (int n = 0; n < FANCTL_CHANNELS; n++) {
                avg.v[n] = (uint16_t)(acc[n] / scans);
                avg.i[n] = (uint16_t)(acc[FANCTL_CHANNELS + n] / scans);
            }
            avg.vin = (uint16_t)(acc[2 * FANCTL_CHANNELS] / scans);
            avg.fitted = (uint8_t)(~(GPIOB->INDR >> 12) & 0x0F);
            for (int k = 0; k < SCAN_LENGTH; k++) {
                acc[k] = 0;
            }
            acc_scans = 0;

            uint16_t duty[FANCTL_CHANNELS];
            fanctl_tick(&fan, &avg, duty);
            for (int n = 0; n < FANCTL_CHANNELS; n++) {
                pwm_set(n, duty[n]);
            }
            // Fed only here: if the ADC stops, or this loop does, the
            // watchdog resets the chip and every converter goes off.
            IWDG->CTLR = 0xAAAA;
        }
        NVIC_EnableIRQ(I2C1_EV_IRQn);
        NVIC_EnableIRQ(DMA1_Channel1_IRQn);
    }
}
