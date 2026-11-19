/* USCI_A0 字节接口。 */
#ifndef PROJECT_UART_H
#define PROJECT_UART_H
#include "types.h"

void UART_Init(void);
void UART_SendByte(u8 value);
void UART_EnableTxInterrupt(void);
u8 UART_TxWireIdle(void);
u8 UART_RxPop(u8 *value);
u8 UART_RxTakeOverflow(void);
u8 UART_RxAlarm(void);
void UART_ClearRxAlarm(void);
#endif
