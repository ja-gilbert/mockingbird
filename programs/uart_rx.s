; UART RX, 8N1, LSB first, 8 ticks per bit. Same CLKDIV as uart_tx.
; A bad stop bit drops the byte.
; A full RX FIFO also drops the byte and sets RX_OVF. The PUSH must not
; block: the sender owns the timing, so a stalled engine would lose its
; place in the stream and take a data bit for the next start bit.
;
; Ticks, counted from the tick at which the WAIT saw the start bit, which is
; up to one tick after the edge. Data bit k is read at tick 11 + 8k, 3 to 4
; ticks after the bit starts. The stop bit is checked at tick 75. The PUSH
; runs at tick 76 and the WAIT runs again at tick 77, three ticks before a
; frame at the chip's own rate ends. That slack is what lets a sender be
; faster than the chip without the receiver falling behind byte by byte.
;
; Tolerance. A sender whose bit is b clocks long is received whole, at every
; alignment of its stream against the tick, when
;   back to back:           10 b >= 77 CLKDIV   and   9 b <= 75 CLKDIV
;   one idle bit or more:    9 b >= 68 CLKDIV   and   9 b <= 75 CLKDIV
; Back to back that is a sender up to 3.90 % faster or 4.00 % slower than the
; chip's own bit of 8 CLKDIV clocks, and up to 5.88 % faster with an idle bit.
; With CLKDIV 54 the chip's bit is 432 clocks and the sender's may be 416 to
; 450 clocks back to back, 408 to 450 with an idle bit.
; tests/test_uart_tolerance.py pins the back-to-back edges at CLKDIV 54 and
; the edges of both windows at CLKDIV 8.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT
.cfg JMPPIN 1
.cfg CLKDIV 54

       JMP  start              ; once, at the start
good:  PUSH NOBLOCK            ; byte to host, or dropped with RX_OVF; ISR cleared
start: WAIT PIN RX, 0          ; start bit seen at tick 0
       SET  X, 7 [9]           ; ticks 1..10
bit:   IN   PIN RX, 1          ; tick 11, then every 8
       JMP  X--, bit [6]
       JMP  PIN, good          ; tick 75: stop bit
       WAIT PIN RX, 1          ; framing error: wait for idle
       JMP  start
