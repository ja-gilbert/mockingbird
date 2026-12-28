; UART receiver that checks the parity bit: 8E1, LSB first, 8 ticks per bit.
; Written by Claude; see docs/ai-use.md. Same CLKDIV as uart_tx_parity.s.
;
; A frame with an even number of ones in its data and parity bits and a stop
; bit of 1 pushes its byte. A frame with the wrong parity bit, or with a stop
; bit of 0, pushes nothing: the program waits for the line to be high and
; takes the next falling edge as a start bit. The host is not told. A full RX
; FIFO drops the byte and sets RX_OVF, as in uart_rx.s.
; For odd parity (8O1) swap PIN and !PIN in the two JMPs marked "parity".
;
; How the parity is checked without an XOR: JMP PIN looks at RX one tick
; after the IN that stored the bit, and the bit loop is here twice, as in
; ps2_rx_parity.s: the copy the engine is in says whether the ones so far are
; even or odd in number.
;
; Ticks, counted from the tick at which the WAIT saw the start bit, which is
; up to one tick after the edge. Data bit k is stored at tick 11 + 8k and
; looked at again at tick 12 + 8k, 3 to 5 ticks after the bit starts. The
; parity bit is checked at tick 75 and the stop bit at tick 83. The PUSH runs
; at tick 84 and the WAIT runs again at tick 85, three ticks before a frame
; at the chip's own rate ends, as in uart_rx.s.
; Measured at CLKDIV 54: a sender whose bit is 418 to 448 clocks is read at
; every alignment, where the chip's own bit is 432: 3.2 % fast to 3.7 % slow.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT
.cfg JMPPIN 1
.cfg CLKDIV 54

       JMP  start              ; once, at the start
good:  PUSH NOBLOCK            ; byte to host, or dropped with RX_OVF
start: WAIT PIN RX, 0          ; start bit seen at tick 0
       SET  X, 7 [9]           ; ticks 1..10
even:  IN   PIN RX, 1          ; tick 11, then every 8: the ones so far are even
       JMP  PIN, toodd         ; a 1: odd from here
toeven: JMP X--, even [5]
       JMP  PIN, bad [7]       ; tick 75, parity: 0 after an even count
stop:  JMP  PIN, good          ; tick 83: stop bit
bad:   WAIT PIN RX, 1          ; parity or framing error: wait for idle
       JMP  start
odd:   IN   PIN RX, 1          ; the ones so far are odd
       JMP  PIN, toeven        ; a 1: even from here
toodd: JMP  X--, odd [5]
       JMP  !PIN, bad [6]      ; tick 75, parity: 1 after an odd count
       JMP  stop               ; tick 82
