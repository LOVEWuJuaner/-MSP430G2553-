/* GPIO 软件 I2C 接口；当前地址由项目配置指定。 */
#ifndef PROJECT_I2C_H
#define PROJECT_I2C_H

#include "types.h"

/* 初始化 P1.6/P1.7 为开漏方式工作的 GPIO，依赖外部上拉。 */
void I2C_Init(void);
/* 读写 16 位寄存器；成功返回 1，NACK 或超时返回 0。 */
u8 I2C_ReadRegister16(u8 reg, u16 *value);
u8 I2C_WriteRegister16(u8 reg, u16 value);
/* 最近一次事务：0=NACK，1=成功，2=SCL 超时，3=SDA 忙，4=STOP 失败。 */
u8 I2C_GetLastResult(void);
#endif
