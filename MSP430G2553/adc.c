/* ADC10 固定使用 A4、AVcc/AVss。每次清标志后启动单次转换。 */
#include <msp430.h>
#include "adc.h"
#include "app_config.h"

void ADC_Init(void)
{
    P1DIR &= ~VOLTAGE_ADC_PIN;
    P1SEL &= ~VOLTAGE_ADC_PIN;
    P1SEL2 &= ~VOLTAGE_ADC_PIN;
    ADC10AE0 |= VOLTAGE_ADC_PIN;
    /* ADC10OSC 不分频；64 个采样时钟为模拟输入保留建立时间。 */
    ADC10CTL0 = ADC10SHT_3 | ADC10ON;
    ADC10CTL1 = VOLTAGE_ADC_CHANNEL;
}

u16 ADC_ReadVoltageRaw(void)
{
    ADC10CTL0 &= ~ADC10IFG;
    ADC10CTL0 |= ENC | ADC10SC;
    while (!(ADC10CTL0 & ADC10IFG)) {}
    return ADC10MEM & 0x03FFU;
}
