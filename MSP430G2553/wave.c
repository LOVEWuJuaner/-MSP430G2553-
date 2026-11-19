/* Timer1 定时采 A4。温度采样留在主循环，TX 中断只读锁定的缓冲区。 */
#include <msp430.h>
#include "app_config.h"
#include "adc.h"
#include "protocol.h"

#include "uart.h"
#include "wave.h"

#define BANK_FREE 2U
#define TRIG_PREFILL 0U
#define TRIG_ARMED   1U
#define TRIG_POST    2U
#define TRIG_READY   3U
#define TRIG_UPLOAD  4U

typedef union {
    u16 fast[2][FAST_POINTS];
    u16 trigger[TRIG_POINTS];
} SamplePool;

static SamplePool pool;
static volatile u8 kind, write_index;
/* 只有 ISR 发布缓冲；只有主循环在 TX 已读完后释放它。 */
static union {
    struct {
        u16 sequence;
        volatile u16 held_sequence;
        volatile u8 held_bank;
        u8 write_bank, drop_block, sending;
    } fast;
    struct {
        s32 sum;
        volatile u8 state, count, force;
    } trigger;
} state;

static u16 period_value, threshold;

static void StartTimer(u16 us)
{
    TA1CTL = MC_0;
    TA1CCR0 = us - 1U;
    TA1CCTL0 = CCIE;
    TA1CTL = TASSEL_2 | MC_1 | TACLR;
}

static void StopTimer(void)
{
    TA1CTL = MC_0;
    TA1CCTL0 = 0U;
}

void Wave_Init(void)
{
    P1DIR &= ~BUTTON_PIN;
    P1SEL &= ~BUTTON_PIN;
    P1SEL2 &= ~BUTTON_PIN;
    P1OUT |= BUTTON_PIN;
    P1REN |= BUTTON_PIN;
    P1IES |= BUTTON_PIN;
    P1IFG &= ~BUTTON_PIN;
    P1IE |= BUTTON_PIN;
}

void Wave_Stop(void)
{
    StopTimer();
    kind = 0U;
    /* UART 可能还持有 pool。调用者须等旧帧退出，再启动另一模式。 */
}

static void ResetTrigger(void)
{
    write_index = 0U;
    state.trigger.count = 0U;
    state.trigger.sum = 0L;
    state.trigger.force = 0U;
    state.trigger.state = TRIG_PREFILL;
}

void Wave_Start(u8 mode, u16 period, u16 delta)
{
    period_value = period;
    threshold = delta;
    kind = mode;
    if (mode == WAVE_FAST)
    {
        write_index = 0U;
        state.fast.write_bank = 0U;
        state.fast.held_bank = BANK_FREE;
        state.fast.sending = 0U;
        state.fast.drop_block = 0U;
        state.fast.sequence = 0U;
        StartTimer(period * 1000U);
    }
    else
    {
        ResetTrigger();
        if (mode == WAVE_TRIG_VOLT) StartTimer(period * 10U);
    }
}

u8 Wave_Force(void)
{
    u8 armed;
    __disable_interrupt();
    armed = (kind >= WAVE_TRIG_VOLT && state.trigger.state == TRIG_ARMED);
    if (armed) state.trigger.force = 1U;
    __enable_interrupt();
    return armed;
}

static void TriggerPush(u16 sample)
{
    pool.trigger[write_index] = sample;
    if (++write_index == TRIG_POINTS) write_index = 0U;
}

static void TriggerSample(u16 raw, s32 current)
{
    if (state.trigger.state == TRIG_PREFILL)
    {
        TriggerPush(raw);
        state.trigger.sum += current;
        if (++state.trigger.count == TRIG_PRE_POINTS) state.trigger.state = TRIG_ARMED;
    }
    else if (state.trigger.state == TRIG_ARMED)
    {
        s32 avg = state.trigger.sum >> 6;
        /* 先扩展为 32 位，保留负温度，并避免差值溢出。 */
        u16 delta = (u16)((current < avg) ? avg - current : current - avg);
        if (state.trigger.force || delta >= threshold)
        {
            state.trigger.force = 0U;
            TriggerPush(raw);
            state.trigger.count = 1U;  /* 触发样本是后段第一个点。 */
            state.trigger.state = TRIG_POST;
        }
        else
        {
            u16 index = (u16)write_index + TRIG_POST_POINTS;
            u16 oldest;
            if (index >= TRIG_POINTS) index -= TRIG_POINTS;
            oldest = pool.trigger[index];
            state.trigger.sum += current - ((kind == WAVE_TRIG_TEMP) ? (s32)(s16)oldest : (s32)oldest);
            TriggerPush(raw);
        }
    }
    else if (state.trigger.state == TRIG_POST)
    {
        TriggerPush(raw);
        if (++state.trigger.count == TRIG_POST_POINTS)
        {
            if (kind == WAVE_TRIG_VOLT) StopTimer();
            state.trigger.state = TRIG_READY;
        }
    }
}

u8 Wave_NeedsTemperature(void)
{
    return kind == WAVE_TRIG_TEMP && state.trigger.state < TRIG_READY;
}

void Wave_TemperatureSample(u8 valid, s16 temperature)
{
    if (valid) TriggerSample((u16)temperature, (s32)temperature);
    else ResetTrigger();
}

u8 Wave_FrameNeedsAux(void)
{
    if (Protocol_TxBusy()) return 0U;
    if (kind == WAVE_FAST)
    {
        if (state.fast.sending)
        {
            state.fast.sending = 0U;
            state.fast.held_bank = BANK_FREE;
            return 0U;
        }
        return state.fast.held_bank != BANK_FREE;
    }
    return kind >= WAVE_TRIG_VOLT && state.trigger.state == TRIG_READY;
}

void Wave_SendFrame(u16 aux)
{
    if (kind == WAVE_FAST)
    {
        Protocol_SendWave(MSG_WAVE_STREAM, state.fast.held_sequence, aux, pool.fast[state.fast.held_bank], 0U);
        state.fast.sending = 1U;
    }
    else
    {
        u16 metadata = ((u16)TRIG_PRE_POINTS << 8) | (kind == WAVE_TRIG_TEMP);
        Protocol_SendWave(MSG_WAVE_TRIG, metadata, aux, pool.trigger, write_index);
        state.trigger.state = TRIG_UPLOAD;
    }
}

u8 Wave_UploadTask(void)
{
    if (kind < WAVE_TRIG_VOLT || state.trigger.state != TRIG_UPLOAD ||
        Protocol_TxBusy() || !UART_TxWireIdle()) return 0U;
    ResetTrigger();
    if (kind == WAVE_TRIG_VOLT) StartTimer(period_value * 10U);

    return 1U;
}

u8 Wave_IsCapturing(void)
{
    return (kind >= WAVE_TRIG_VOLT && state.trigger.state >= TRIG_POST);
}

static void FastSample(u16 raw)
{
    if (write_index == 0U) state.fast.drop_block = (state.fast.write_bank == state.fast.held_bank);
    if (!state.fast.drop_block) pool.fast[state.fast.write_bank][write_index] = raw;
    if (++write_index == FAST_POINTS)
    {
        /* 来不及发送时丢完整块，序号留缺口，绝不覆盖正在发送的数据。 */
        if (!state.fast.drop_block && state.fast.held_bank == BANK_FREE)
        {
            state.fast.held_sequence = state.fast.sequence;
            state.fast.held_bank = state.fast.write_bank;
        }
        ++state.fast.sequence;
        write_index = 0U;
        state.fast.write_bank ^= 1U;
    }
}

#pragma vector=TIMER1_A0_VECTOR
__interrupt void Wave_Timer_ISR(void)
{
    u16 raw;
    if (kind == WAVE_FAST)
    {
        raw = ADC_ReadVoltageRaw();
        FastSample(raw);
    }
    else if (kind == WAVE_TRIG_VOLT)
    {
        raw = ADC_ReadVoltageRaw();
        TriggerSample(raw, (s32)raw);
        /* 定时比较再次到期说明本次处理超时，丢弃该段并重新填历史。 */
        if (TA1CCTL0 & CCIFG)
        {
            TA1CCTL0 &= ~CCIFG;
            ResetTrigger();
        }
    }
}

#pragma vector=PORT1_VECTOR
__interrupt void Wave_Button_ISR(void)
{
    if (P1IFG & BUTTON_PIN)
    {
        P1IFG &= ~BUTTON_PIN;
        if (kind >= WAVE_TRIG_VOLT && state.trigger.state == TRIG_ARMED) state.trigger.force = 1U;
    }
}
