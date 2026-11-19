/* 采样模式、命令处理和周期任务。 */
#ifndef PROJECT_APP_H
#define PROJECT_APP_H
#include "types.h"

#define MODE_SINGLE     0x01U
#define MODE_CONTINUOUS 0x02U
#define MODE_TRIGGER    0x03U

void System_Init(void);
void HandlePing(void);
void HandleStart(void);
void HandleStop(void);
void HandleChannel(u8 type);
void HandleRate(u16 interval);
void HandleMode(u16 mode);
void HandleSnap(void);
void HandleTriggerConfig(u16 delta, u16 interval);
void HandleForce(void);
void ReadyTask(void);
void SamplingTask(void);
void TemperatureRecoveryTask(void);
void StatusLedTask(void);
#endif
