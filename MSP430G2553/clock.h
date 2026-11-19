/* 系统时钟初始化接口。 */
#ifndef PROJECT_CLOCK_H
#define PROJECT_CLOCK_H


/* 使用 8 MHz DCO，分别产生 8 MHz MCLK 和 1 MHz SMCLK。 */
void Clock_Init(void);
#endif
