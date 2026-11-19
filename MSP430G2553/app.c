/* 应用层：模式、通道、READY 握手与温度故障恢复。 */
#include <msp430.h>
#include "adc.h"
#include "app.h"
#include "app_config.h"
#include "clock.h"
#include "i2c.h"
#include "protocol.h"
#include "systick.h"
#include "tmp117.h"
#include "uart.h"
#include "wave.h"

#define TEMP_ENABLED STATUS_TEMP_ENABLED
#define VOLT_ENABLED STATUS_VOLT_ENABLED
#define RUN_ENABLED  0x04U
#define READY_ENABLE 0x08U
#define TEMP_INIT_OK 0x10U

static u8 flags = TEMP_ENABLED | VOLT_ENABLED | READY_ENABLE;
static u8 mode = MODE_CONTINUOUS, submode, temp_failures;
static u16 stream_ms = STREAM_DEFAULT_MS;
static u16 legacy_ms = LEGACY_DEFAULT_MS;
static u16 volt_delta = 62U, volt_10us = 10U;
static u16 temp_delta = 128U, temp_ms = 50U;
static u32 last_sample, last_ready, last_retry;

static void CaptureSingle(void);

static void StopSampling(void)
{
    Wave_Stop();
    flags &= ~RUN_ENABLED;
}

static void ResumeSampling(void)
{
    flags |= RUN_ENABLED;
    last_sample = GetUptimeMs();
    if (mode == MODE_TRIGGER)
    {
        if (submode) Wave_Start(WAVE_TRIG_TEMP, temp_ms, temp_delta);
        else Wave_Start(WAVE_TRIG_VOLT, volt_10us, volt_delta);
    }
    else if (submode) Wave_Start(WAVE_FAST, stream_ms, 0U);
}

void HandlePing(void)
{
    Protocol_SendAck(MSG_PING);
    flags &= ~READY_ENABLE;
}

void HandleStart(void)
{
    if (mode == MODE_SINGLE)
    {
        Protocol_SendAck(MSG_START);
        CaptureSingle();
        return;
    }
    if ((submode && mode == MODE_CONTINUOUS && !(flags & VOLT_ENABLED)) ||
        (mode == MODE_TRIGGER && !(flags & (submode ? TEMP_ENABLED : VOLT_ENABLED))))
    {
        Protocol_SendError(MSG_START, ERROR_INVALID_STATE);
        return;
    }
    StopSampling();
    Protocol_SendAck(MSG_START);
    ResumeSampling();
}

void HandleStop(void)
{
    StopSampling();
    last_ready = GetUptimeMs() - READY_INTERVAL_MS;
    Protocol_SendAck(MSG_STOP);
}

void HandleChannel(u8 type)
{
    switch (type)
    {
        case MSG_TEMP_ON:
            flags |= TEMP_ENABLED;
            if (!(flags & TEMP_INIT_OK)) last_retry = GetUptimeMs() - TMP117_RETRY_INTERVAL_MS;
            break;
        case MSG_TEMP_OFF:
            flags &= ~TEMP_ENABLED;
            if (mode == MODE_TRIGGER && submode) StopSampling();
            break;
        case MSG_VOLT_ON: flags |= VOLT_ENABLED; break;
        case MSG_VOLT_OFF:
            flags &= ~VOLT_ENABLED;
            if ((mode == MODE_TRIGGER && !submode) ||
                (mode == MODE_CONTINUOUS && submode)) StopSampling();
            break;
        default: return;
    }
    Protocol_SendAck(type);
}

void HandleMode(u16 value)
{
    u8 new_mode = (u8)value;
    u8 new_submode = (u8)(value >> 8);
    if (new_mode < MODE_SINGLE || new_mode > MODE_TRIGGER ||
        new_submode > 1U || (new_mode == MODE_SINGLE && new_submode))
    {
        Protocol_SendError(MSG_SET_MODE, ERROR_INVALID_PARAMETER);
        return;
    }
    StopSampling();
    mode = new_mode;
    submode = new_submode;
    last_ready = GetUptimeMs() - READY_INTERVAL_MS;
    Protocol_SendAck(MSG_SET_MODE);
}

void HandleRate(u16 interval)
{
    u8 running = flags & RUN_ENABLED;
    if (mode != MODE_CONTINUOUS)
    {
        Protocol_SendError(MSG_SET_RATE, ERROR_INVALID_STATE);
        return;
    }
    if ((!submode && (interval < LEGACY_MIN_MS || interval > LEGACY_MAX_MS)) ||
        (submode && (interval < STREAM_MIN_MS || interval > STREAM_MAX_MS)))
    {
        Protocol_SendError(MSG_SET_RATE, ERROR_INVALID_PARAMETER);
        return;
    }
    if (submode)
    {
        StopSampling();
        stream_ms = interval;
    }
    else legacy_ms = interval;
    Protocol_SendAck(MSG_SET_RATE);
    if (running) ResumeSampling();
}

void HandleTriggerConfig(u16 delta, u16 interval)
{
    u8 running = flags & RUN_ENABLED;
    if (mode != MODE_TRIGGER)
    {
        Protocol_SendError(MSG_TRIG_CFG, ERROR_INVALID_STATE);
        return;
    }
    if (!delta || interval > 1000U || (!submode && (delta > 1023U || interval < 5U)) ||
        (submode && interval < 20U))
    {
        Protocol_SendError(MSG_TRIG_CFG, ERROR_INVALID_PARAMETER);
        return;
    }
    StopSampling();
    if (submode)
    {
        temp_delta = delta;
        temp_ms = interval;
    }
    else
    {
        volt_delta = delta;
        volt_10us = interval;
    }
    Protocol_SendAck(MSG_TRIG_CFG);
    if (running) ResumeSampling();
}

void HandleForce(void)
{
    if (Wave_Force()) Protocol_SendAck(MSG_TRIG_FORCE);
    else Protocol_SendError(MSG_TRIG_FORCE, ERROR_INVALID_STATE);
}

void ReadyTask(void)
{
    u32 now;
    if ((flags & (READY_ENABLE | RUN_ENABLED)) != READY_ENABLE) return;
    now = GetUptimeMs();
    if ((u32)(now - last_ready) >= READY_INTERVAL_MS)
    {
        last_ready = now;
        Protocol_SendReady();
    }
}

void TemperatureRecoveryTask(void)
{
    u32 now;
    if ((flags & (TEMP_ENABLED | TEMP_INIT_OK)) != TEMP_ENABLED) return;
    /* 连续分块采样优先处理命令和缓冲，停采后恢复完整初始化。 */
    if ((flags & RUN_ENABLED) && mode == MODE_CONTINUOUS && submode) return;
    if ((flags & RUN_ENABLED) && mode == MODE_TRIGGER && Wave_IsCapturing()) return;
    now = GetUptimeMs();
    if ((u32)(now - last_retry) < TMP117_RETRY_INTERVAL_MS) return;
    last_retry = now;
    I2C_Init();
    if (TMP117_Init()) flags |= TEMP_INIT_OK;
    temp_failures = 0U;
}

static u8 ReadTemperature(s16 *raw)
{
    if ((flags & (TEMP_ENABLED | TEMP_INIT_OK)) != (TEMP_ENABLED | TEMP_INIT_OK)) return 0U;
    if (TMP117_ReadTemperatureRaw(raw))
    {
        temp_failures = 0U;
        return 1U;
    }
    if (++temp_failures >= TMP117_READ_FAIL_LIMIT)
    {
        flags &= ~TEMP_INIT_OK;
        last_retry = GetUptimeMs();
    }
    return 0U;
}

/* DATA 与 V1.2 完全相同：时间戳在读温度和电压前取得。 */
static void SendData(u32 sample_ms)
{
    u8 payload[DATA_PAYLOAD_SIZE];
    u8 status = flags & (TEMP_ENABLED | VOLT_ENABLED);
    s16 temp = 0;
    u16 volt = 0U;
    if (ReadTemperature(&temp)) status |= STATUS_TEMP_VALID;
    if (flags & VOLT_ENABLED)
    {
        volt = ADC_ReadVoltageRaw();
        status |= STATUS_VOLT_VALID;
    }
    payload[0] = (u8)sample_ms;
    payload[1] = (u8)(sample_ms >> 8);
    payload[2] = (u8)(sample_ms >> 16);
    payload[3] = (u8)(sample_ms >> 24);
    payload[4] = (u8)(u16)temp;
    payload[5] = (u8)((u16)temp >> 8);
    payload[6] = (u8)volt;
    payload[7] = (u8)((status << 2) | (volt >> 8));
    Protocol_SendFrame(MSG_DATA, payload, DATA_PAYLOAD_SIZE);
}

static void CaptureSingle(void)
{
    LED_Pulse();
    SendData(GetUptimeMs());
}

/* 兼容旧上位机的 SINGLE_SNAP，仍直接返回 DATA。 */
void HandleSnap(void)
{
    if (mode != MODE_SINGLE)
    {
        Protocol_SendError(MSG_SINGLE_SNAP, ERROR_INVALID_STATE);
        return;
    }
    CaptureSingle();
}

void SamplingTask(void)
{
    u32 now;
    s16 temp = 0;
    if (!(flags & RUN_ENABLED)) return;
    now = GetUptimeMs();
    if (mode == MODE_CONTINUOUS && !submode) /* 兼容旧版控制端的 02 00。 */
    {
        if ((u32)(now - last_sample) >= legacy_ms)
        {
            last_sample = now;
            SendData(now);
        }
        return;
    }
    if (Wave_NeedsTemperature() && (u32)(now - last_sample) >= temp_ms)
    {
        u8 valid = ReadTemperature(&temp);
        last_sample = now;
        Wave_TemperatureSample(valid, temp);
    }
    if (Wave_FrameNeedsAux())
    {
        u16 aux;
        if (mode == MODE_TRIGGER && submode)
            aux = (flags & VOLT_ENABLED) ? ADC_ReadVoltageRaw() : 0xFFFFU;
        else
            aux = ReadTemperature(&temp) ? (u16)temp : 0x8000U;
        Wave_SendFrame(aux);
    }
    if (Wave_UploadTask()) last_sample = GetUptimeMs();
}

void StatusLedTask(void)
{
    u32 now = GetUptimeMs();
    u16 phase;
    u8 duty;
    if (UART_RxAlarm())
    {
        phase = (u16)(now % 800UL);
        duty = (phase < 300U && (phase % 100U) < 50U) ? 10U : 0U;
    }
    else if (!(flags & RUN_ENABLED))
    {
        phase = (u16)(now % 2000UL);
        duty = (phase < 1000U) ? (u8)(phase / 100U) : (u8)((1999U - phase) / 100U);
    }
    else if (mode == MODE_CONTINUOUS)
    {
        duty = submode ? ((now % 200UL) < 100UL ? 10U : 0U)
                       : ((now % 1000UL) < 500UL ? 10U : 0U);
    }
    else
    {
        phase = (u16)(now % 1500UL);
        duty = (Wave_IsCapturing() || phase < 80U || (phase >= 200U && phase < 280U)) ? 10U : 0U;
    }
    LED_SetDuty(duty, UART_RxAlarm());
}

void System_Init(void)
{
    WDTCTL = WDTPW | WDTHOLD;
    if (CALBC1_8MHZ == 0xFF || CALDCO_8MHZ == 0xFF)
        while (1) {}  /* 缺失 8 MHz 出厂标定时停止。 */
    Clock_Init();
    P1DIR |= BIT0;
    P1OUT &= ~BIT0;
    UART_Init();
    I2C_Init();
    ADC_Init();
    Wave_Init();
    Timer_Init();
    submode = 1U; /* 默认选择 02 01，等 START 后开始分块采样。 */
    __enable_interrupt();
    Protocol_SendReady();
    last_ready = GetUptimeMs();
    last_retry = last_ready - TMP117_RETRY_INTERVAL_MS;
}
