; Manchester transmitter: the engine codes the line itself. IEEE 802.3
; convention: a 1 is low then high, a 0 is high then low; the line idles low.
; Written by Claude; see docs/ai-use.md.
;
; For the host, a frame is N - 1 and then N bytes, sent least significant
; bit first with no gap between bytes. Every half bit is exactly 8 ticks,
; a bit 16: 625 kbit/s at CLKDIV 5, 3.125 Mbit/s at CLKDIV 1. After the last
; bit the line goes low and stays low for at least 37 ticks, two bits and
; more, before the next frame. A receiver that finds the middle of a bit by
; its first edge needs the frame to begin with a 1 (manchester_rx.s does).
; The bytes of a frame have to be in the TX FIFO in time: an empty FIFO in
; the middle of a frame stretches a half bit until the next byte comes. At
; CLKDIV 1 a byte takes 128 clocks on the line and the host port 196 to push
; one: put the frame in the FIFO with RUN = 0, the count and at most 15
; bytes, and then set RUN.
; For the other convention (G. E. Thomas: a 1 is high then low) take out the
; MOV that inverts OSR. For most significant bit first set SHIFT 0.
;
; How the line is coded without an XOR: OUT puts the inverse of the bit on
; the pin, which is the first half. JMP PIN then reads the pin's own level
; back through the pad, and the second half is the other level. So TX has to
; be a bidirectional pad, driven push-pull. The JMP looks 5 ticks after the
; OUT; at CLKDIV 1 that is 5 clocks, of which the synchronizer takes 2.
.pin TX 8                  ; a uio pad: the same index reads it back
.cfg SHIFT 1               ; OUT_RIGHT: LSB first
.cfg JMPPIN 8
.cfg CLKDIV 5

init:  SETP PIN TX, 0          ; idle low
       SETP DIR TX, 1          ; push-pull
frame: PULL                    ; N - 1
       MOV  X, OSR
byte:  PULL
       MOV  OSR, ~OSR          ; the first half of a bit is its inverse
       SET  Y, 7
bit:   OUT  PIN TX, 1 [4]      ; first half, 8 ticks
       JMP  PIN, fall [2]      ; the pin read back: which half comes next
       SETP PIN TX, 1 [1]      ; a 1: low, then high
       JMP  tail
fall:  SETP PIN TX, 0 [2]      ; a 0: high, then low
tail:  JMP  Y--, pad           ; 8 ticks from the SETP to the next OUT,
       JMP  X--, byte          ; through pad or through byte
       NOP  [2]                ; the last half bit of the frame, also 8 ticks
       SETP PIN TX, 0 [15]     ; idle: 37 ticks low before the next frame
       JMP  frame [15]
pad:   JMP  bit [3]
