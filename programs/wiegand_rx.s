; Wiegand receiver: the controller's side of a card reader's two lines.
; Written by Claude; see docs/ai-use.md.
;
; On the lines: D0 and D1 idle high. A bit is one pulse low, on D0 for a 0
; and on D1 for a 1, 20 to 100 us long, and the pulses are 0.2 to 20 ms
; apart.
;
; For the host. Pop one byte for every pulse: 1 for a pulse on D0, a 0
; bit; 2 for a pulse on D1, a 1 bit; 3 when both lines were low at once,
; which is a fault of the wiring or of the reader. The host puts the bits
; together, takes a frame as over when no byte has come for some time,
; and checks the parity bits (mockingbird/wiegand.py). A byte that finds
; the RX FIFO full is dropped and RX_OVF is set.
;
; A tick is 2 us with CLKDIV 100. The program looks at both lines in the
; same clock, every 4 ticks. A pulse of 8 us or more is always seen.
; After a pulse it waits for both lines to be high again, and it is
; looking again 4 us later.
;
; What it does not do: it has no filter, so a spike that a look falls on
; counts as a pulse.
.pin D0 0
.pin D1 1
.cfg SHIFT 0
.cfg CLKDIV 100

poll:  MOV  ISR, ~NULL
       IN   PIN D0, 2          ; six 1s and the two lines
       MOV  X, ~ISR            ; 0 when both are high
       JMP  !X, poll
       MOV  ISR, X             ; 1: D0 is low. 2: D1 is low. 3: both
       PUSH NOBLOCK
       WAIT PIN D0, 1          ; the pulse is over
       WAIT PIN D1, 1
       JMP  poll
