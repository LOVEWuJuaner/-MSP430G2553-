/* 主循环保留 while 和 switch，驱动与模式实现放在各自模块。 */
#include "app.h"
#include "protocol.h"

int main(void)
{
    Request request;
    System_Init();
    while (1)
    {
        if (Protocol_GetRequest(&request))
        {
            switch (request.type)
            {
                case MSG_PING: HandlePing(); break;
                case MSG_START: HandleStart(); break;
                case MSG_STOP: HandleStop(); break;
                case MSG_TEMP_ON: case MSG_TEMP_OFF:
                case MSG_VOLT_ON: case MSG_VOLT_OFF: HandleChannel(request.type); break;
                case MSG_SET_RATE: HandleRate(request.first); break;
                case MSG_SET_MODE: HandleMode(request.first); break;
                case MSG_SINGLE_SNAP: HandleSnap(); break;
                case MSG_TRIG_CFG: HandleTriggerConfig(request.first, request.second); break;
                case MSG_TRIG_FORCE: HandleForce(); break;
                default: Protocol_SendError(request.type, ERROR_INVALID_DIRECTION); break;
            }
        }
        StatusLedTask();
        ReadyTask();
        TemperatureRecoveryTask();
        SamplingTask();
    }
}
