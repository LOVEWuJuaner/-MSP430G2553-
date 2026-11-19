/* 1 ms 时基和 P1.0 LED 占空比。 */
#ifndef PROJECT_SYSTICK_H
#define PROJECT_SYSTICK_H
#include "types.h"

void Timer_Init(void);
u32 GetUptimeMs(void);
void LED_Pulse(void);
void LED_SetDuty(u8 units, u8 rx_alarm);
#endif
