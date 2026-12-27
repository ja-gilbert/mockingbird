; PS/2 device-to-host receiver that checks the frame, for a keyboard or a
; mouse. Written by Claude; see docs/ai-use.md.
;
; The device drives both lines and sets the pace, 10 to 16.7 kHz. Frame:
; start, 8 data bits LSB first, odd parity, stop. Each bit is read just after
; a falling clock edge, as in ps2_rx.s. A frame with the right parity bit and
; a stop bit of 1 pushes its byte. A frame with the wrong parity bit, or with
; a stop bit of 0, pushes nothing, and the frame after it is read as usual.
; The host is not told that a frame was dropped.
;
; How the parity is checked without an XOR: JMP PIN looks at DAT (JMPPIN) one
; tick after the IN that stored the bit, and the bit loop is here twice. The
; engine is in the first copy while the ones so far are even in number and in
; the second while they are odd, and a 1 moves it to the other copy. After
; eight bits the copy it is in says which parity bit is the right one.
;
; The JMP that looks at DAT comes a tick after the IN, so up to three ticks
; after the falling edge, and the device may move DAT 35 us after that edge
; (30 us of low time, then 5 us after the rise). Three ticks have to fit in
; 35 us: any CLKDIV up to 583 works, a tick of 11.66 us. In ps2_rx.s, which
; looks once, the limit is 750.
;
; Like ps2_rx.s the program counts falling edges and has no timeout: after a
; lost or an extra edge it is out of step until a CLR, and what it reads then
; is pushed only when parity and stop happen to fit. It drives no pad. A full
; RX FIFO drops the byte and sets RX_OVF.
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
