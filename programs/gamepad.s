; Gamepad reader, NES and SNES, and any chain of 4021 or 74HC165 shift
; registers. Written by Claude; see docs/ai-use.md.
;
; Three pins: LATCH and CLK to the pad, DATA from it. A pulse on LATCH takes
; the buttons into the pad's shift register and puts the first on DATA; each
; rising edge of CLK puts out the next. A pressed button reads 0. An NES pad
; has 8 buttons, in the order A, B, Select, Start, Up, Down, Left, Right; an
; SNES pad has 12 and four bits that read 1.
;
; For the host. Push one byte for a reading: the number of bits less one, 7
; for an NES pad, 15 for an SNES pad, up to 255 for a chain of registers.
; The program pushes a byte for every eight bits, the first bit in its top
; bit, and one more for bits left over, in its low bits. A console reads its
; pads 60 times a second; here the host sets the pace with its pushes.
;
; Ticks, 3 us each with CLKDIV 150. LATCH is high for 4 ticks, 12 us, as a
; console makes it. DATA is read 3 ticks after LATCH fell, and then 3 ticks
; after each rising edge of CLK, less 3 clocks for the pads: 8.94 us for
; the register. CLK is low for 2 ticks and high for 4, or 7 where a byte is
; pushed. A 4021 loads while LATCH is high, as the pads do; a 74HC165 loads
; while its pin is low and wants an inverter on LATCH.
;
; The program waits for the host at its PULL and at its PUSH, with CLK high
; and LATCH low: the register keeps its bits.
.pin DATA 0                ; input space
.pin LATCH 2               ; output space
.pin CLK 3
.cfg SHIFT 0               ; the first bit is the top bit
.cfg CLKDIV 150

init:  SETP PIN LATCH, 0
       SETP PIN CLK, 1
read:  PULL                    ; the number of bits less one
       MOV  Y, OSR
       SETP PIN LATCH, 1 [3]   ; 12 us: the buttons are taken
       SETP PIN LATCH, 0 [1]
byte:  SET  X, 7
bit:   IN   PIN DATA, 1        ; tick 0
       SETP PIN CLK, 0 [1]     ; ticks 1 and 2
       SETP PIN CLK, 1         ; tick 3: the next bit comes out
       JMP  Y--, more          ; tick 4
       PUSH                    ; the last bits of the reading
       JMP  read
more:  JMP  X--, bit           ; tick 5
       PUSH                    ; eight bits are in
       JMP  byte
