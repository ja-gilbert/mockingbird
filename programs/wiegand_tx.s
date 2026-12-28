; Wiegand transmitter: the two data lines of a card reader or a keypad.
; Written by Claude; see docs/ai-use.md.
;
; On the lines: D0 and D1 idle high. A bit is one pulse low, on D0 for a 0
; and on D1 for a 1, 20 to 100 us long, and the pulses are 2 ms apart, more
; or less. A frame is
; a row of pulses and then silence; the common one has 26 bits.
;
; For the host. Push the number of bits - 1, then the bits, top bit of
; each byte first, the last byte filled up with anything: 25 and four
; bytes for 26 bits. The parity bits of a format are the host's
; (mockingbird/wiegand.py).
;
; A tick is 25 us with CLKDIV 1250. A pulse is 3 ticks, 75 us. A bit is 80
; ticks, and the pulse of a 1 begins 3 ticks later in its bit than the
; pulse of a 0, so two pulses are 1.925, 2 or 2.075 ms apart. After the
; last bit both lines stay high for 52 ms before the next frame begins.
; The bytes of a frame have to be in the TX FIFO in time: an empty FIFO in
; the middle of a frame stretches the time between two pulses.
;
; How the bit picks its line: OUT puts the bit on D0, which starts the
; pulse of a 0. JMP PIN then reads D0's own level back through the pad,
; and a 1 gets its pulse on D1. So D0 has to be a bidirectional pad. Both
; pads are driven push-pull. The JMP looks 2 ticks after the OUT, which
; needs CLKDIV 2 or more.
.pin D0 8                  ; a uio pad: the same index reads it back
.pin D1 9
.cfg SHIFT 0               ; top bit first
.cfg JMPPIN 8
.cfg CLKDIV 1250

init:  SETP PIN D0, 1
       SETP PIN D1, 1
       SETP DIR D0, 1
       SETP DIR D1, 1
frame: PULL                    ; the number of bits - 1
       MOV  X, OSR
       PULL                    ; the first byte
       SET  Y, 7
bit:   OUT  PIN D0, 1 [1]      ; a 0: D0 goes low here
       JMP  PIN, one           ; D0 read back
       SETP PIN D0, 1          ; the pulse of a 0 ends
       JMP  gap [2]
one:   SETP PIN D1, 0 [2]      ; the pulse of a 1
       SETP PIN D1, 1
gap:   JMP  X--, more [15]
       SET  Y, 127             ; the frame is over: 52 ms of silence
quiet: JMP  Y--, quiet [15]
       JMP  frame
more:  JMP  Y--, wait [15]
       PULL                    ; the next byte
       SET  Y, 7
       JMP  rest [13]
wait:  NOP  [15]
rest:  NOP  [15]
       JMP  bit [8]
