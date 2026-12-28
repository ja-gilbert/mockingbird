; DALI forward frames: a lighting controller's commands, 1200 baud
; Manchester.
; Written by Claude; see docs/ai-use.md.
;
; On the bus: idle is high. A frame is a start bit, a 1; sixteen bits, an
; address byte and a command byte, top bit first; and two bit times of
; idle. A 1 is low then high, a 0 high then low, each half 416.67 us.
;
; For the host. Push two bytes for a frame (mockingbird/dali.py). A
; command that the standard wants sent twice is four bytes.
;
; A tick is 52.08 us with CLKDIV 2604 and a half bit is 8 ticks: 416.64
; us, 1200.1 baud. After the last bit the line is high for 264 ticks,
; 13.75 ms, before the next start bit. The standard's first edition asks
; for two stop bits and 9.17 ms between two forward frames, 10.84 ms; its
; second edition, DALI-2, for 13.5 to 14.7 ms after the last rising edge,
; which is 13.75 or 14.17 ms here. The second byte has to be in the TX
; FIFO when the first has been sent; push both together.
;
; How the line is coded without an XOR: as in manchester_tx.s. OUT puts
; the inverse of the bit on the pad, the first half; JMP PIN reads the
; pad's own level back, and the second half is the other level. So TX has
; to be a bidirectional pad, driven push-pull.
;
; What it does not do: it does not read the answer of a control gear, the
; backward frame. TX is the level of the bus; an interface circuit that
; inverts needs the levels the other way round.
.pin TX 8                  ; a uio pad: the same index reads it back
.cfg SHIFT 0               ; top bit first
.cfg JMPPIN 8
.cfg CLKDIV 2604

init:  SETP PIN TX, 1          ; idle high
       SETP DIR TX, 1          ; push-pull
frame: PULL                    ; the address byte
       SETP PIN TX, 0 [7]      ; the start bit, a 1: low,
       SETP PIN TX, 1 [3]      ; then high
       SET  X, 1               ; two bytes
       JMP  go
byte:  PULL                    ; the command byte
go:    MOV  OSR, ~OSR          ; the first half of a bit is its inverse
       SET  Y, 7
bit:   OUT  PIN TX, 1 [4]      ; first half, 8 ticks
       JMP  PIN, fall [2]      ; the pad read back: which half comes next
       SETP PIN TX, 1 [1]      ; a 1: low, then high
       JMP  tail
fall:  SETP PIN TX, 0 [2]      ; a 0: high, then low
tail:  JMP  Y--, pad           ; 8 ticks from the SETP to the next OUT,
       JMP  X--, byte          ; through pad or through byte
       NOP  [2]                ; the last half bit of the frame, also 8 ticks
       SETP PIN TX, 1 [15]     ; idle
       SET  Y, 14
stop:  JMP  Y--, stop [15]
       JMP  frame [5]          ; 264 ticks of idle with the PULL
pad:   JMP  bit [3]
