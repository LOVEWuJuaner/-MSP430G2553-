/*
 * 使用用户已在实物上验证的软件 I2C 时序。
 * P1.6 为 SCL，P1.7 为 SDA；输出低电平或切换输入释放线路，绝不推挽输出高电平。
 * 依赖外部上拉电阻。与 UART 接收中断共存，保留 1 ms 系统时基。
 * 8 MHz MCLK 下配置 80 周期延时，约 10 μs，保留 GPIO 操作顺序。
 * 实际 SCL 频率还包含函数、GPIO 和中断开销，不能将延时直接当作总线频率。
 */
#include <msp430.h>
#include "app_config.h"
#include "i2c.h"

#define SCL BIT6
#define SDA BIT7
#define I2C_ACK       1U
#define I2C_NACK      0U
#define I2C_SCL_ERROR 2U
#define I2C_SDA_BUSY  3U
#define I2C_STOP_ERR  4U
#define I2C_DELAY() __delay_cycles(I2C_GPIO_DELAY_CYCLES)

/* 保存最近一次事务的结果，可在 CCS 中调用查询接口查看。 */
static volatile u8 g_i2c_last_result = I2C_ACK;

/* 拉低时钟线。 */
static void scl_low(void)
{
    P1OUT &= ~SCL;
    P1REN &= ~SCL;
    P1DIR |= SCL;
}

/* 拉低数据线。 */
static void sda_low(void)
{
    P1OUT &= ~SDA;
    P1REN &= ~SDA;
    P1DIR |= SDA;
}

/* 释放时钟线，由外部电阻上拉。 */
static void scl_release(void)
{
    P1REN &= ~SCL;
    P1OUT &= ~SCL;
    P1DIR &= ~SCL;
}

/* 释放数据线，由外部电阻上拉。 */
static void sda_release(void)
{
    P1REN &= ~SDA;
    P1OUT &= ~SDA;
    P1DIR &= ~SDA;
}

/* 等待时钟线实际变高，支持有限时间的时钟拉伸。 */
static unsigned char wait_scl_high(void)
{
    unsigned int timeout = I2C_TIMEOUT_COUNT;

    scl_release();

    while (!(P1IN & SCL) && timeout)
    {
        timeout--;
        __delay_cycles(1);
    }

    return (P1IN & SCL) ? 1 : 0;
}

/* 产生起始或重复起始条件；检测总线是否可用。 */
static unsigned char i2c_start(void)
{
    scl_release();
    sda_release();

    I2C_DELAY();

    if (!wait_scl_high())
        return I2C_SCL_ERROR;

    I2C_DELAY();

    if (!(P1IN & SDA))
        return I2C_SDA_BUSY;

    sda_low();

    I2C_DELAY();

    scl_low();

    I2C_DELAY();

    return I2C_ACK;
}

/* 产生停止条件。 */
static unsigned char i2c_stop(void)
{
    scl_low();
    sda_low();

    I2C_DELAY();

    if (!wait_scl_high())
        return 0;

    I2C_DELAY();

    sda_release();

    I2C_DELAY();

    return 1;
}

/* 高位先发一个字节，然后读取从机 ACK。 */
static unsigned char i2c_write_byte(unsigned char data)
{
    unsigned char mask;
    unsigned char ack;

    for (mask = 0x80; mask != 0; mask >>= 1)
    {
        scl_low();

        if (data & mask)
            sda_release();
        else
            sda_low();

        I2C_DELAY();

        if (!wait_scl_high())
            return I2C_SCL_ERROR;

        I2C_DELAY();

        scl_low();

        I2C_DELAY();
    }

    sda_release();

    I2C_DELAY();

    if (!wait_scl_high())
        return I2C_SCL_ERROR;

    I2C_DELAY();

    ack = !(P1IN & SDA);

    scl_low();

    I2C_DELAY();

    return ack ? I2C_ACK : I2C_NACK;
}

/* 读取一个字节；master_ack 为 1 时发送 ACK，为 0 时发送 NACK。 */
static unsigned char i2c_read_byte(
    unsigned char master_ack,
    unsigned char *value)
{
    unsigned char mask;
    unsigned char data = 0;

    sda_release();

    for (mask = 0x80; mask != 0; mask >>= 1)
    {
        scl_low();
        sda_release();

        I2C_DELAY();

        if (!wait_scl_high())
            return 0;

        I2C_DELAY();

        if (P1IN & SDA)
            data |= mask;

        scl_low();

        I2C_DELAY();
    }

    /* 主机发送 ACK 或 NACK。 */
    scl_low();

    if (master_ack)
        sda_low();
    else
        sda_release();

    I2C_DELAY();

    if (!wait_scl_high())
        return 0;

    I2C_DELAY();

    scl_low();
    sda_release();

    *value = data;

    return 1;
}

/* 发送寄存器地址，重复起始后读取高、低字节，末字节发送 NACK。 */
static unsigned char i2c_read_reg16(
    unsigned char address,
    unsigned char reg,
    unsigned int *value)
{
    unsigned char result;
    unsigned char msb;
    unsigned char lsb;

    result = i2c_start();

    if (result != I2C_ACK)
        return result;

    /* 从机地址与写方向位。 */
    result = i2c_write_byte(address << 1);

    if (result != I2C_ACK)
    {
        i2c_stop();
        return result;
    }

    /* 寄存器地址。 */
    result = i2c_write_byte(reg);

    if (result != I2C_ACK)
    {
        i2c_stop();
        return result;
    }

    /* 重复起始。 */
    result = i2c_start();

    if (result != I2C_ACK)
    {
        i2c_stop();
        return result;
    }

    /* 从机地址与读方向位。 */
    result = i2c_write_byte((address << 1) | 1);

    if (result != I2C_ACK)
    {
        i2c_stop();
        return result;
    }

    /* 先读高字节并发送 ACK。 */
    if (!i2c_read_byte(1, &msb))
    {
        i2c_stop();
        return I2C_SCL_ERROR;
    }

    /* 再读低字节并发送 NACK，结束读取。 */
    if (!i2c_read_byte(0, &lsb))
    {
        i2c_stop();
        return I2C_SCL_ERROR;
    }

    if (!i2c_stop())
        return I2C_STOP_ERR;

    *value = ((unsigned int)msb << 8) | lsb;

    return I2C_ACK;
}

/* 初始化为普通 GPIO；停用 B0，UART A0 及其接收中断不受影响。 */
void I2C_Init(void)
{
    UCB0CTL1 |= UCSWRST;
    UCB0I2CIE = 0U;
    IE2 &= ~(UCB0RXIE | UCB0TXIE);
    P1SEL &= ~(SCL | SDA);
    P1SEL2 &= ~(SCL | SDA);
    ADC10AE0 &= ~(SCL | SDA);
    P1REN &= ~(SCL | SDA);
    scl_release();
    sda_release();
    g_i2c_last_result = I2C_ACK;
}

/* 仅用于定位读取失败；返回值定义见头文件。 */
u8 I2C_GetLastResult(void)
{
    return g_i2c_last_result;
}

/* 对上层维持原接口：成功为 1，失败为 0。 */
u8 I2C_ReadRegister16(u8 reg, u16 *value)
{
    u8 result = i2c_read_reg16(TMP117_I2C_ADDRESS, reg, value);
    g_i2c_last_result = result;
    if (result != I2C_ACK)
    {
        /* 出错后也释放线路，避免主机持续拉低总线。 */
        scl_release();
        sda_release();
        return 0U;
    }
    return 1U;
}

/* 配置寄存器的运行时写入；不解锁、不写 EEPROM。 */
u8 I2C_WriteRegister16(u8 reg, u16 value)
{
    u8 result;
    result = i2c_start();
    if (result != I2C_ACK) goto failed;
    result = i2c_write_byte(TMP117_I2C_ADDRESS << 1);
    if (result != I2C_ACK) goto failed;
    result = i2c_write_byte(reg);
    if (result != I2C_ACK) goto failed;
    result = i2c_write_byte((u8)(value >> 8));
    if (result != I2C_ACK) goto failed;
    result = i2c_write_byte((u8)value);
    if (result != I2C_ACK) goto failed;
    if (!i2c_stop())
    {
        result = I2C_STOP_ERR;
        goto failed;
    }
    g_i2c_last_result = I2C_ACK;
    return 1U;

failed:
    /* 保留原始失败原因，不用清理阶段的结果覆盖它。 */
    g_i2c_last_result = result;
    i2c_stop();
    scl_release();
    sda_release();
    return 0U;
}
