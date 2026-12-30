; programs/ps2_rx_parity.s as it was until 12-28, kept for lost_edge.py: every
; falling edge of CLK counts, also a PC's inhibit pulse. Not a program to use.
; Written by Claude; see docs/ai-use.md.
.pin CLK 1                 ; input space
.pin DAT 2
.cfg SHIFT 2               ; IN_RIGHT: LSB first
.cfg JMPPIN 2              ; JMP PIN looks at DAT
.cfg CLKDIV 50             ; 1 us ticks at 50 MHz

start: WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 1: start bit, not stored
       SET  X, 7
even:  WAIT PIN CLK, 1         ; the ones so far are even in number
       WAIT PIN CLK, 0         ; falling edges 2..9: a data bit is valid
       IN   PIN DAT, 1
       JMP  PIN, toodd         ; a 1: odd from here
toeven: JMP X--, even
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 10: the parity bit has to be 1
       JMP  PIN, stop
drop:  WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 11 of a frame that is dropped
       JMP  start
odd:   WAIT PIN CLK, 1         ; the ones so far are odd in number
       WAIT PIN CLK, 0
       IN   PIN DAT, 1
       JMP  PIN, toeven        ; a 1: even from here
toodd: JMP  X--, odd
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 10: the parity bit has to be 0
       JMP  PIN, drop
stop:  WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 11: the stop bit has to be 1
       JMP  !PIN, start        ; a stop bit of 0: nothing is pushed
       PUSH NOBLOCK
       JMP  start
