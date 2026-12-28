; Biphase mark transmitter: the line code of USB Power Delivery and of Qi
; wireless power. The numbers here are USB Power Delivery's, 300 kbit/s.
; Written by Claude; see docs/ai-use.md.
;
; On the line: an edge at the start of every bit, and a second edge in its
; middle for a 1.
;
; For the host. A frame is N - 1, K - 1 and N bytes: the first byte sends
; its low K bits, 1 to 8, the others all eight, bit 0 first. That makes
; frames of any length up to 2048 bits. The bits are not the data but the
; line's level in the second half of each bit; the level in the first half
; is the inverse of the half before, so that is all the line needs.
; mockingbird/bmc.py makes them: the level turns over at every 0 and stays
; at every 1. Preamble, line symbols, CRC and checksum are the host's too.
; The bytes have to be in the TX FIFO in time; an empty FIFO inside a frame
; stretches a half bit. The host port needs 196 clocks a byte, so with
; CLKDIV 7 only a first byte of one bit is too short for it. No packet of
; USB Power Delivery has one: they are 149 bits and 40 more an object, or
; 84.
;
; A tick is 140 ns with CLKDIV 7 and a half bit is 12 ticks: 297.6 kbit/s,
; where the standard has 270 to 330. For Qi, 2 kbit/s, CLKDIV is 1042:
; 1999.4 bit/s.
;
; Before a frame and after it TX is not driven. The frame's first half bit
; is low, and TX is driven from its start. The last bit is ended by an
; edge. If that goes low, TX is held low for 16 ticks, 2.24 us; if it goes
; high, TX is high for 24 ticks, a bit, and then low for 16. The standard
; asks for 1 us of low and for the line to be let go within 23 us of the
; last bit. A frame that is waiting in the FIFO starts 232 ticks, 32.5 us,
; after that; the standard asks for 25.
;
; How a half bit knows what to be: JMP PIN reads TX back through its pad,
; so TX has to be a bidirectional pad. The look comes 11 ticks after the
; half bit's start.
;
; What it does not do: it does not look whether the line is free, and it
; does not make the CRC. The levels of USB Power Delivery, 0 to 1.125 V
; with edges of 300 ns or more, are a driver's outside the chip.
.pin TX 8                  ; a uio pad: the same index reads it back
.cfg SHIFT 1               ; OUT_RIGHT: bit 0 first
.cfg JMPPIN 8
.cfg CLKDIV 7

init:  SETP DIR TX, 0          ; not driven
       SETP PIN TX, 0
frame: PULL                    ; bytes less one
       MOV  Y, OSR
       PULL                    ; bits of the first byte less one
       MOV  X, OSR
       PULL                    ; the first byte
       SETP DIR TX, 1 [10]     ; tick 0: driven low, the first half bit
       JMP  mid
bit:   JMP  PIN, down          ; the level of the half bit before
       SETP PIN TX, 1 [10]     ; tick 0: it was low
       JMP  mid
down:  SETP PIN TX, 0 [11]     ; tick 0: it was high
mid:   OUT  PIN TX, 1 [5]      ; tick 12: the second half
       JMP  X--, pad           ; tick 18
       JMP  Y--, byte
       NOP  [2]                ; no byte left: the last half bit goes on
       JMP  PIN, last          ; tick 23
       SETP PIN TX, 1 [15]     ; the edge that ends the last bit goes high,
       NOP  [7]                ; 24 ticks,
last:  SETP PIN TX, 0 [15]     ; or low; low for 16 ticks
       SETP DIR TX, 0          ; the line let go
       SET  X, 13
idle:  JMP  X--, idle [15]     ; 224 ticks
       JMP  frame
byte:  PULL                    ; ticks 20 to 22
       SET  X, 7
       JMP  bit
pad:   JMP  bit [3]            ; ticks 19 to 22
