; Quadrature decoder: keeps the position of an incremental encoder, such
; as a motor's or a rotary knob's, from its two outputs A and B.
; Written by Claude; see docs/ai-use.md.
;
; The two outputs are square waves a quarter of a period apart. Forward, A
; changes while B still has A's old level; backward, B has changed first.
; The program counts the edges of A, two for a period: up when A rises
; with B low or falls with B high, down the other way. A contact that
; bounces on A counts up and down again and ends right. It waits for A
; high and A low in turn, so the position is even whenever A is low.
;
; For the host. Pop a byte after every edge of A: the position, from 0 to
; 255 and round again, 0 where the engine was cleared and started. A host
; that pops every byte adds up the differences for a longer count
; (mockingbird/quad.py). A byte that finds the RX FIFO full is dropped
; and RX_OVF is set; the count goes on, so the next byte the host gets is
; the position again, not a step.
;
; A tick is 0.5 us with CLKDIV 25. The program takes 5 to 9 ticks from an
; edge of A to waiting for the next. With 8 ticks to a quarter of a period,
; 4 us, it follows an encoder that turns round as often as it likes: 62,500
; periods a second, 125,000 bytes. With 6 ticks, 3 us, it follows one that
; turns round at most twice in any six quarters: 83,000 periods a second,
; 167,000 bytes. One that turns more often there can lose counts for good. B
; has to hold its level for 2 ticks after an edge of A.
;
; What it does not do: it does not count the edges of B, which would give
; four counts for a period. It has no filter: a spike on A that it sees
; is two edges, and nets nothing. It starts counting once A is low. There
; is no index input.
.pin A 0                   ; B is the JMPPIN, pin 1
.cfg JMPPIN 1
.cfg CLKDIV 25

init:  WAIT PIN A, 0           ; begin with A low; X, the position, is 0
       JMP  rise
low:   MOV  ISR, X             ; the position, for the host
       PUSH NOBLOCK
rise:  WAIT PIN A, 1           ; A rises:
       JMP  PIN, rdown         ; with B high, a step backward
       MOV  X, ~X              ; with B low, forward: X + 1 is ~(~X - 1).
       JMP  X--, rup           ; X is even while A is low, so ~X is not 0
rup:   MOV  X, ~X
       JMP  high
rdown: JMP  X--, high
       MOV  X, ~NULL           ; 0 - 1 is 255
high:  MOV  ISR, X
       PUSH NOBLOCK
       WAIT PIN A, 0           ; A falls:
       JMP  PIN, fup           ; with B high, a step forward
       JMP  X--, low           ; with B low, backward: X is odd, never 0
fup:   MOV  X, ~X
       JMP  X--, fup2
       MOV  X, ~NULL           ; 255 + 1 is 0
fup2:  MOV  X, ~X
       JMP  low
