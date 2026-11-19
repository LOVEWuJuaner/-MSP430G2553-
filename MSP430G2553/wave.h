/* 高速连续与条件采样：互斥复用采样内存。 */
#ifndef PROJECT_WAVE_H
#define PROJECT_WAVE_H
#include "types.h"

#define WAVE_FAST      1U
#define WAVE_TRIG_VOLT 2U
#define WAVE_TRIG_TEMP 3U

void Wave_Init(void);
void Wave_Start(u8 kind, u16 period, u16 delta);
void Wave_Stop(void);
u8 Wave_Force(void);
/* 温度模式由应用层按周期读取；失败会重新填充历史。 */
u8 Wave_NeedsTemperature(void);
void Wave_TemperatureSample(u8 valid, s16 temperature);
u8 Wave_FrameNeedsAux(void);
void Wave_SendFrame(u16 aux);
u8 Wave_UploadTask(void);
u8 Wave_IsCapturing(void);
#endif
