/* P1.4/A4 电压 ADC10 采集接口。 */
#ifndef PROJECT_ADC_H
#define PROJECT_ADC_H

#include "types.h"

/* 使用 AVcc/AVss 参考，初始化 A4。 */
void ADC_Init(void);
/* 返回 0～1023 的原始值。 */
u16 ADC_ReadVoltageRaw(void);
#endif
