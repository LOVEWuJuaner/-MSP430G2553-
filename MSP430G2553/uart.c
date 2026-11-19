/* USCI_A0 串口。RX 缓存字节，TX 中断只推进已提交的波形。 */
#include <msp430.h>
#include "app_config.h"
#include "protocol.h"
#include "uart.h"

#define RX_OVERFLOW 0x01U
#define RX_ALARM    0x02U

static volatile u8 rx_ring[RX_RING_SIZE];
static volatile u8 rx_head, rx_tail, rx_flags;

void UART_Init(void)
{
    P1SEL |= BIT1 | BIT2;
    P1SEL2 |= BIT1 | BIT2;
    UCA0CTL1 = UCSWRST | UCSSEL_2;
    UCA0CTL0 = 0U;
    UCA0BR0 = 104U;
    UCA0BR1 = 0U;
    UCA0MCTL = UCBRS0;
    UCA0CTL1 &= ~UCSWRST;
    IE2 |= UCA0RXIE;
}

void UART_SendByte(u8 value)
{
    while (!(IFG2 & UCA0TXIFG)) {}
    UCA0TXBUF = value;
}

void UART_EnableTxInterrupt(void) { IE2 |= UCA0TXIE; }
u8 UART_TxWireIdle(void) { return (UCA0STAT & UCBUSY) == 0U; }
u8 UART_RxAlarm(void) { return (rx_flags & RX_ALARM) != 0U; }

void UART_ClearRxAlarm(void)
{
    __disable_interrupt();
    if (!(rx_flags & RX_OVERFLOW)) rx_flags &= ~RX_ALARM;
    __enable_interrupt();
}

u8 UART_RxTakeOverflow(void)
{
    u8 overflow;
    __disable_interrupt();
    overflow = rx_flags & RX_OVERFLOW;
    if (overflow)
    {
        rx_flags &= ~RX_OVERFLOW;
        rx_tail = rx_head;
    }
    __enable_interrupt();
    return overflow;
}

u8 UART_RxPop(u8 *value)
{
    /* 单生产者、单消费者；先读字节，再更新单字节尾指针。 */
    if (rx_head == rx_tail || (rx_flags & RX_OVERFLOW)) return 0U;
    *value = rx_ring[rx_tail];
    rx_tail = (rx_tail + 1U) & RX_RING_MASK;
    return 1U;
}

#pragma vector=USCIAB0RX_VECTOR
__interrupt void USCI0RX_ISR(void)
{
    if (IFG2 & UCA0RXIFG)
    {
        u8 status = UCA0STAT;
        u8 value = UCA0RXBUF;
        u8 next = (rx_head + 1U) & RX_RING_MASK;
        if (next == rx_tail || (status & UCOE)) rx_flags |= RX_OVERFLOW | RX_ALARM;
        if (!(rx_flags & RX_OVERFLOW))
        {
            rx_ring[rx_head] = value;
            rx_head = next;
        }
    }
}

#pragma vector=USCIAB0TX_VECTOR
__interrupt void USCI0TX_ISR(void)
{
    u8 value;
    if (IFG2 & UCA0TXIFG)
    {
        if (Protocol_TxNext(&value)) UCA0TXBUF = value;
        else IE2 &= ~UCA0TXIE;
    }
}
