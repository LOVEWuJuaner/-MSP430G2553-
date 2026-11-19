/* TMP117 设备驱动；通过 I2C 接口访问，不直接操作总线寄存器。 */

#include <msp430.h>
#include "app_config.h"
#include "i2c.h"
#include "tmp117.h"


/* 读取温度并排除首次转换前的 0x8000 无效值。 */
u8 TMP117_ReadTemperatureRaw(s16 *temperature_raw)
{
    u16 raw;

    if (!I2C_ReadRegister16(TMP117_REG_TEMPERATURE, &raw))
    {
        return 0U;
    }

    if (raw == 0x8000U)
    {
        return 0U;
    }

    *temperature_raw = (s16)raw;
    return 1U;
}

/* 等待 EEPROM 装载，检查标识、写入配置并读回核对。 */
u8 TMP117_Init(void)
{
    u16 config;
    u16 device_id;
    u16 retry;

    /* 等待传感器上电装载完成；初始化失败可由应用层后续重试。 */
    __delay_cycles(40000UL);

    for (retry = 0U; retry < 100U; retry++)
    {
        if (!I2C_ReadRegister16(TMP117_REG_CONFIGURATION, &config))
        {
            return 0U;
        }

        if (!(config & 0x1000U)) /* EEPROM 装载已完成。 */
        {
            break;
        }

        __delay_cycles(8000U); /* 8 MHz 时钟下延时约 1 ms。 */
    }

    if (retry >= 100U)
    {
        return 0U;
    }

    if (!I2C_ReadRegister16(TMP117_REG_DEVICE_ID, &device_id))
    {
        return 0U;
    }

    if ((device_id & 0x0FFFU) != 0x0117U)
    {
        return 0U;
    }

    if (!I2C_WriteRegister16(TMP117_REG_CONFIGURATION,
                             TMP117_CONFIG_FAST))
    {
        return 0U;
    }

    if (!I2C_ReadRegister16(TMP117_REG_CONFIGURATION, &config))
    {
        return 0U;
    }

    /* 检查第 11～5 位：转换模式、转换周期和平均参数。 */
    if ((config & 0x0FE0U) != TMP117_CONFIG_FAST)
    {
        return 0U;
    }

    /* 写配置后等待首次快速转换，避免把上电占位值作为温度。 */
    __delay_cycles(160000UL);
    return 1U;
}

