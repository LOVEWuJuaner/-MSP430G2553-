/* 板级引脚、采样周期、串口缓存与 TMP117 配置。 */
#ifndef PROJECT_APP_CONFIG_H
#define PROJECT_APP_CONFIG_H


/* 连续采样的电压周期，单位 ms。 */
#define STREAM_DEFAULT_MS        3U
#define STREAM_MIN_MS            3U
#define STREAM_MAX_MS            50U
/* 旧版控制端显式选择 02 00 时使用的 DATA 周期。 */
#define LEGACY_DEFAULT_MS        50U
#define LEGACY_MIN_MS            20U
#define LEGACY_MAX_MS            60000U
#define READY_INTERVAL_MS        1000UL

#define FAST_POINTS              64U
#define TRIG_PRE_POINTS          64U
#define TRIG_POST_POINTS         96U
#define TRIG_POINTS              (TRIG_PRE_POINTS + TRIG_POST_POINTS)
#define BUTTON_PIN               BIT3

#define RX_RING_SIZE             16U
#define RX_RING_MASK             (RX_RING_SIZE - 1U)

#define TMP117_I2C_ADDRESS       0x48U
#define TMP117_REG_TEMPERATURE   0x00U
#define TMP117_REG_CONFIGURATION 0x01U
#define TMP117_REG_DEVICE_ID     0x0FU
/* MOD=00 连续转换，CONV=000 典型 15.5 ms，AVG=00 不平均。 */
#define TMP117_CONFIG_FAST  0x0000U

#define VOLTAGE_ADC_CHANNEL      INCH_4
#define VOLTAGE_ADC_PIN          BIT4

/* 软件 I2C 延时单位为 8 MHz 的 CPU 周期，实际速度还包含代码开销。 */
#define I2C_GPIO_DELAY_CYCLES     80U
#define I2C_TIMEOUT_COUNT         2048U
#define TMP117_RETRY_INTERVAL_MS  1000UL
#define TMP117_READ_FAIL_LIMIT    3U


/* 环形缓存通过掩码回绕，大小必须是 2 的幂且索引能由 u8 表示。 */
#if (RX_RING_SIZE < 2U) || (RX_RING_SIZE > 256U) || ((RX_RING_SIZE & RX_RING_MASK) != 0U)
#error RX_RING_SIZE_must_be_a_power_of_two_from_2_to_256
#endif
#endif
