/* Timer0_A0 提供 1 ms 时基和 P1.0 软件 PWM。 */
#include <msp430.h>
#include "systick.h"

static volatile u32 uptime_ms;
static volatile u8 duty, pulse_ms, alarm;
static u8 phase;

void Timer_Init(void)
{
    TA0CCR0 = 999U;
    TA0CCTL0 = CCIE;
    TA0CTL = TASSEL_2 | MC_1 | TACLR;
}

u32 GetUptimeMs(void)
{
    u32 now;
    __disable_interrupt();
    now = uptime_ms;
    __enable_interrupt();
    return now;
}

void LED_Pulse(void) { pulse_ms = 120U; }
void LED_SetDuty(u8 units, u8 rx_alarm)
{
    duty = units;
    alarm = rx_alarm;
}

#pragma vector=TIMER0_A0_VECTOR
__interrupt void Timer0_A0_ISR(void)
{
    ++uptime_ms;
    if (phase < duty || (pulse_ms && !alarm)) P1OUT |= BIT0;
    else P1OUT &= ~BIT0;
    if (pulse_ms) --pulse_ms;
    if (++phase == 10U) phase = 0U;
}
