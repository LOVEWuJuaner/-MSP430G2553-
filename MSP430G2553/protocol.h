/* V1.3 多模式二进制协议。 */
#ifndef PROJECT_PROTOCOL_H
#define PROJECT_PROTOCOL_H
#include "types.h"

#define FRAME_HEADER             0xAAU
#define MSG_PING                 0x01U
#define MSG_START                0x02U
#define MSG_STOP                 0x03U
#define MSG_TEMP_ON              0x04U
#define MSG_TEMP_OFF             0x05U
#define MSG_VOLT_ON              0x06U
#define MSG_VOLT_OFF             0x07U
#define MSG_SET_RATE             0x08U
#define MSG_SET_MODE             0x09U
#define MSG_SINGLE_SNAP          0x0AU
#define MSG_TRIG_CFG             0x0BU
#define MSG_TRIG_FORCE           0x0CU
#define MSG_DATA                 0x10U
#define MSG_WAVE_STREAM          0x11U
#define MSG_WAVE_TRIG            0x12U
#define MSG_ACK                  0x80U
#define MSG_ERROR                0x81U
#define MSG_READY                0x82U

#define ERROR_INVALID_PARAMETER  0x01U
#define ERROR_INVALID_DIRECTION  0x02U
#define ERROR_INVALID_STATE      0x03U
#define STATUS_TEMP_ENABLED      0x01U
#define STATUS_VOLT_ENABLED      0x02U
#define STATUS_TEMP_VALID        0x04U
#define STATUS_VOLT_VALID        0x08U
#define DATA_PAYLOAD_SIZE        8U

typedef struct {
    u16 first;
    u16 second;
    u8 type;
} Request;

u8 Protocol_GetRequest(Request *request);
void Protocol_SendFrame(u8 type, const u8 *payload, u8 length);
void Protocol_SendReady(void);
void Protocol_SendAck(u8 type);
void Protocol_SendError(u8 type, u8 error);
u8 Protocol_TxBusy(void);
u8 Protocol_TxNext(u8 *value);
/* 波形所有者须在发送完成前保留采样数组。 */
void Protocol_SendWave(u8 type, u16 metadata, u16 auxiliary,
                       const u16 *samples, u8 start);
#endif
