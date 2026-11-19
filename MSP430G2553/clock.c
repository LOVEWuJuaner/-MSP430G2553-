/* MCLK 8 MHz 给采样中断留出处理时间，SMCLK 保持 1 MHz。 */
#include <msp430.h>
#include "clock.h"

void Clock_Init(void)
{
    DCOCTL = 0U;
    BCSCTL1 = CALBC1_8MHZ;
    DCOCTL = CALDCO_8MHZ;
    BCSCTL2 = DIVS_3;
}
