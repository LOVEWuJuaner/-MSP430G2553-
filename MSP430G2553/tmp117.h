/* TMP117 设备初始化与温度读取接口。 */
#ifndef PROJECT_TMP117_H
#define PROJECT_TMP117_H

#include "types.h"

/* 校验器件标识并设置转换参数，成功返回 1。 */
u8 TMP117_Init(void);
/* 读取有符号原始值，每位代表 1/128 摄氏度，成功返回 1。 */
u8 TMP117_ReadTemperatureRaw(s16 *temperature_raw);
#endif
