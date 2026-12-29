; PDM microphone reader: the chip gives the clock and packs the bit stream
; of a digital MEMS microphone into bytes. Written by Claude; see
; docs/ai-use.md.
;
; Two pins: CLK, the clock to the microphone, and DAT, its one-bit output.
; A microphone whose select pin is at ground puts a bit on DAT while CLK is
; low and lets DAT go while CLK is high; the density of 1s is the sound
; pressure. The program reads the bit late in the low half and pushes eight
; at a time, the first bit read in the top of the byte. Making samples of
; them, a low-pass filter and a slower rate, is the host's.
;
; A bit is 8 ticks, CLK low for 4 and high for 4. With CLKDIV 6 that is 48
; clocks: 1.0417 MHz, inside the 1 to 3.25 MHz that such microphones want,
; and 130 kB a second for the host, whose port takes a byte in 196 clocks
; where one comes every 384. CLKDIV 5 and 4, 1.25 and 1.5625 MHz, leave
; the host and the microphone less time; with CLKDIV 3 a byte comes every
; 192 clocks, faster than the port takes one. CLKDIV 7 and more are below
; 1 MHz.
;
; The first bytes are not sound yet. An MP34DT01-M gives valid data 10 ms
; after its first clock edge, so the host drops the first 1303 bytes at
; CLKDIV 6, and again after the clock has stood still.
;
; The PUSH does not wait: the clock must not stop. A host that falls behind
; loses bytes, with RX_OVF set.
;
; Ticks in a bit: CLK falls at tick 0, DAT is read at tick 3, CLK rises at
; tick 4. With CLKDIV 6 the microphone has 300 ns from the falling edge on
; the pad to put its bit there, and the program is done with the bit 160
; ns before the pad rises.
.pin CLK 0                 ; output space
.pin DAT 1                 ; input space
.cfg SHIFT 0               ; the first bit of a byte is its top bit
.cfg CLKDIV 6

       SET  X, 6               ; once: seven bits, then the eighth
bit:   SETP PIN CLK, 0 [2]     ; ticks 0 to 2
       IN   PIN DAT, 1         ; tick 3
       SETP PIN CLK, 1 [1]     ; ticks 4 and 5
       JMP  X--, bit [1]       ; ticks 6 and 7
       SETP PIN CLK, 0 [2]     ; the eighth bit
       IN   PIN DAT, 1
       SETP PIN CLK, 1         ; tick 4
       PUSH NOBLOCK            ; tick 5
       SET  X, 6               ; tick 6
       JMP  bit                ; tick 7
