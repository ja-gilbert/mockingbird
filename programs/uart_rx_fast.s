; UART RX, 8N1, LSB first, 9 ticks per bit.
; CLKDIV 6: 921600 baud; CLKDIV 12: 460800 baud (nominal).
; Bad stop bit: drop byte and wait for idle.
; Full RX FIFO: drop byte, set RX_OVF, never block.
;
; From start WAIT: data bit k at 13 + 9k, stop check at 85,
; PUSH at 86, WAIT at 87 (3 ticks before frame end).
;
; Tolerance (b = sender bit period in clocks):
; Back-to-back: 10 b >= 87 CLKDIV, 9 b <= 85 CLKDIV
; With idle:     9 b >= 77 CLKDIV, 9 b <= 85 CLKDIV
; Relative to chip baud: 3.45% fast, 4.71% slow,
; or 5.19% fast with idle.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT
.cfg JMPPIN 1
.cfg CLKDIV 6

       JMP  start              ; once, at the start
good:  PUSH NOBLOCK            ; byte to host, or dropped with RX_OVF; ISR cleared
start: WAIT PIN RX, 0          ; start bit seen at tick 0
       SET  X, 7 [11]           ; ticks 1..12
bit:   IN   PIN RX, 1          ; tick 13, then every 9
       JMP  X--, bit [7]
       JMP  PIN, good          ; tick 85: stop bit
       WAIT PIN RX, 1          ; framing error: wait for idle
       JMP  start
