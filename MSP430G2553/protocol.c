/* 短帧及控制响应直接发送；波形逐字节发送，无需另复制整块 RAM。 */
#include "app_config.h"
#include "protocol.h"
#include "systick.h"
#include "uart.h"

static u16 rx_left, rx_crc, rx_last_ms;
static u8 rx_type, rx_crc_high;


static const u16 *tx_samples;
static u16 tx_pos, tx_crc;
static u8 tx_start, tx_header[6];
static volatile u8 tx_active;

/* CRC-16/CCITT-FALSE，覆盖帧头、类型和载荷。 */
static u16 UpdateCrc(u16 crc, u8 byte)
{
    u8 bit;
    crc ^= (u16)byte << 8;
    for (bit = 0U; bit < 8U; ++bit)
        crc = (crc & 0x8000U) ? (u16)((crc << 1) ^ 0x1021U) : (u16)(crc << 1);
    return crc;
}

static u16 PayloadLength(u8 type)
{
    switch (type)
    {
        case MSG_PING: case MSG_START: case MSG_STOP:
        case MSG_TEMP_ON: case MSG_TEMP_OFF: case MSG_VOLT_ON: case MSG_VOLT_OFF:
        case MSG_SINGLE_SNAP: case MSG_TRIG_FORCE: case MSG_READY:
            return 0U;
        case MSG_SET_RATE: case MSG_SET_MODE: case MSG_ACK: case MSG_ERROR:
            return 2U;
        case MSG_TRIG_CFG: return 4U;
        case MSG_DATA: return DATA_PAYLOAD_SIZE;
        case MSG_WAVE_STREAM: return 4U + 2U * FAST_POINTS;
        case MSG_WAVE_TRIG: return 4U + 2U * TRIG_POINTS;
        default: return 0xFFFFU;
    }
}

static void ResetRx(void)
{
    rx_type = 0U;
    rx_left = 0U;
}

u8 Protocol_GetRequest(Request *request)
{
    u8 value, budget = RX_RING_SIZE;
    if (UART_RxTakeOverflow()) ResetRx();
    /* 接收停顿超过 50 ms 后丢弃残帧。波形反向测试也按长度逐字节校验。 */
    if ((rx_left || rx_type) && ((u16)((u16)GetUptimeMs() - rx_last_ms) >= 50U))
        ResetRx();
    while (budget-- && UART_RxPop(&value))
    {
        rx_last_ms = (u16)GetUptimeMs();
        if (!rx_left)
        {
            if (rx_type == FRAME_HEADER)
            {
                u16 length = PayloadLength(value);
                if (length != 0xFFFFU)
                {
                    rx_type = value;
                    rx_crc = UpdateCrc(UpdateCrc(0xFFFFU, FRAME_HEADER), value);
                    rx_left = length + 2U;
                    request->first = request->second = 0U;
                }
                else if (value != FRAME_HEADER) ResetRx();
            }
            else if (value == FRAME_HEADER) rx_type = FRAME_HEADER;
            continue;
        }
        if (rx_left > 2U)
        {
            if (rx_type == MSG_SET_RATE || rx_type == MSG_SET_MODE || rx_type == MSG_TRIG_CFG)
            {
                u16 offset = PayloadLength(rx_type) + 2U - rx_left;
                if (offset == 0U) request->first = value;
                else if (offset == 1U) request->first |= (u16)value << 8;
                else if (offset == 2U) request->second = value;
                else request->second |= (u16)value << 8;
            }
            rx_crc = UpdateCrc(rx_crc, value);
        }
        else if (rx_left == 2U) rx_crc_high = value;
        else
        {
            u8 type = rx_type;
            ResetRx();
            if (rx_crc != (((u16)rx_crc_high << 8) | value)) continue;
            request->type = type;

            UART_ClearRxAlarm();
            return 1U;
        }
        --rx_left;
    }
    return 0U;
}

void Protocol_SendFrame(u8 type, const u8 *payload, u8 length)
{
    u8 i;
    u16 crc = UpdateCrc(UpdateCrc(0xFFFFU, FRAME_HEADER), type);
    for (i = 0U; i < length; ++i) crc = UpdateCrc(crc, payload[i]);
    /* 等到已有波形完整送出后，再向硬件提交短帧，避免字节交错。 */
    while (tx_active) {}
    UART_SendByte(FRAME_HEADER);
    UART_SendByte(type);
    for (i = 0U; i < length; ++i) UART_SendByte(payload[i]);
    UART_SendByte((u8)(crc >> 8));
    UART_SendByte((u8)crc);
}

void Protocol_SendReady(void) { Protocol_SendFrame(MSG_READY, 0, 0U); }

void Protocol_SendAck(u8 type)
{
    u8 body[2];
    body[0] = type;
    body[1] = 0U;
    Protocol_SendFrame(MSG_ACK, body, 2U);
}

void Protocol_SendError(u8 type, u8 error)
{
    u8 body[2];
    body[0] = type;
    body[1] = error;
    Protocol_SendFrame(MSG_ERROR, body, 2U);
}

u8 Protocol_TxBusy(void) { return tx_active; }

void Protocol_SendWave(u8 type, u16 metadata, u16 auxiliary,
                       const u16 *samples, u8 start)
{
    tx_header[0] = FRAME_HEADER;
    tx_header[1] = type;
    tx_header[2] = (u8)metadata;
    tx_header[3] = (u8)(metadata >> 8);
    tx_header[4] = (u8)auxiliary;
    tx_header[5] = (u8)(auxiliary >> 8);
    tx_pos = 0U;
    tx_crc = 0xFFFFU;
    tx_samples = samples;
    tx_start = start;
    tx_active = 1U;
    UART_EnableTxInterrupt();
}

/* 仅由 TX 中断调用。长帧位置使用 16 位，支持超过 255 字节。 */
u8 Protocol_TxNext(u8 *value)
{
    u16 tx_end = 6U + 2U * ((tx_header[1] == MSG_WAVE_STREAM) ? FAST_POINTS : TRIG_POINTS);
    if (tx_pos < tx_end)
    {
        if (tx_pos < 6U) *value = tx_header[tx_pos];
        else
        {
            u16 offset = tx_pos - 6U;
            u16 index = tx_start + (offset >> 1);
            u16 sample;
            if (index >= TRIG_POINTS) index -= TRIG_POINTS;
            sample = tx_samples[index];
            *value = (offset & 1U) ? (u8)(sample >> 8) : (u8)sample;
        }
        tx_crc = UpdateCrc(tx_crc, *value);
    }
    else if (tx_pos == tx_end) *value = (u8)(tx_crc >> 8);
    else if (tx_pos == tx_end + 1U) *value = (u8)tx_crc;
    else
    {
        tx_active = 0U;
        return 0U;
    }
    ++tx_pos;
    return 1U;
}
