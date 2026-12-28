; Infrared remote control transmitter, the NEC protocol: the 38 kHz carrier,
; the leader, the bits as pulse distances and the last burst, for an
; infrared LED behind a transistor.
; Written by Claude; see docs/ai-use.md.
;
; A frame is a burst of 9 ms, a pause of 4.5 ms, 32 bits and a last burst. A
; bit is a burst of 21 carrier cycles and a pause: 1.125 ms from burst to
; burst is a 0, 2.25 ms is a 1. A repeat code, sent while a key is held, is
; the burst of 9 ms, a pause of 2.25 ms and one burst.
;
; For the host. Push the pause after the leader, the number of bits, and
; the bits' bytes, bit 0 of each first: 127, 32 and four bytes for a frame
; (address, address inverted, command, command inverted, or a 16-bit
; address in the first two); 63 and 0 for a repeat code. The pause is 8
; ticks for every 1 in that byte and 8 more. The program blocks for every
; byte with the LED off; the host has 9 ms for the first three, and a byte
; lasts 9 ms or more. The time between two frames is the host's: it pushes
; the next one, or a repeat code, when that is due, 108 ms after the start
; of the one before in the usual remote control.
;
; A carrier cycle is 6 ticks, the LED on for 2. CLKDIV 219 makes it 1314
; clocks, 38.05 kHz, and a tick 4.38 us. From burst to burst a 0 is then 257
; ticks, 1.126 ms, and a 1 is 514 ticks, 2.251 ms; the first bit of every
; byte is 2 ticks, 9 us, longer, for the PULL. The leader is 342 cycles.
;
; The engine has no test of a data bit in a register that would leave ISR
; free here, so the bit goes out on a second pad, BIT, and JMP PIN reads it
; back 4 ticks later. Nothing is to be connected to that pad.
; X counts cycles and ticks. Y counts the bits of a byte. ISR holds the
; number of bits still to send.
.pin IR 0
.pin BIT 8
.cfg SHIFT 1
.cfg JMPPIN 8
.cfg CLKDIV 219

init:  SETP PIN IR, 0          ; the LED off, whatever was before
       SETP DIR BIT, 1
idle:  PULL                    ; the pause after the leader
       SET  Y, 2
lead:  SET  X, 113             ; the leader: 3 times 114 cycles
lc:    SETP PIN IR, 1 [1]
       SETP PIN IR, 0 [2]
       JMP  X--, lc
       JMP  Y--, lead
       MOV  X, OSR
gap:   JMP  X--, gap [7]
       PULL                    ; the number of bits
       MOV  ISR, OSR
mark:  SET  X, 20              ; a burst of 21 cycles
mc:    SETP PIN IR, 1 [1]
       SETP PIN IR, 0 [2]
       JMP  X--, mc
       MOV  X, ISR
       JMP  X--, more
       JMP  idle               ; no bit is left: that was the last burst
more:  MOV  ISR, X
       JMP  Y--, data
       PULL                    ; the byte is used up, or this is the first
       SET  Y, 7
data:  OUT  PIN BIT, 1 [3]     ; the bit, on the second pad
       JMP  PIN, one
       SET  X, 38 [1]          ; a 0
       JMP  sp
one:   SET  X, 124 [1]         ; a 1
sp:    JMP  X--, sp [2]
       JMP  mark
