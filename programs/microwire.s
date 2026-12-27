; Microwire controller, for the 93C46 family of serial EEPROMs.
; Written by Claude; see docs/ai-use.md.
;
; Four pins: CS, high for a frame; SK, the clock; DI, to the part; DO, from
; it. A frame is a start bit, a 1, two bits of opcode, an address and
; perhaps data: 10 bits and more, not whole bytes, and the start bit has to
; be the first bit clocked. So this is the shipped spi_master.s with CS the
; other way round and a count of bits where that has a count of bytes.
;
; For the host (mockingbird/microwire.py). Push the number of bits less
; one, up to 255, then the bits in bytes, the first bit in the top of the
; first byte and 0s where the part is the one that sends. For every eight
; bits clocked the program pushes a byte of what DO was, and at the end of
; the frame one more for the bits left over, in its low bits. The part
; answers a read with a 0 and then the data, from the rising edge of SK
; that takes the last address bit. After a write, a frame of one bit of 0
; reads the status: 0 while the part writes, 1 when it is done.
;
; A bit is 7 ticks, SK high for 3 and low for 4; 4 ticks more of low where
; a byte is pushed and the next fetched. DI changes a tick before the
; rising edge that takes it and stays for 6 more. DO is read 2 ticks after
; that edge, less 3 clocks for the pads: 540 ns after SK rose on the pad
; with CLKDIV 15, where a 93LC46 may take 250 and a 93AA46 at 1.8 V 400.
; SK is then 476 kHz. tests/test_microwire.py measures these times.
; CLKDIV 10, 340 ns, is the fastest for a part that takes 250.
;
; The program waits for the host at its PULLs and PUSHes with SK low,
; which the part does not mind.
.pin DO 0                  ; input space: the part's output
.pin CS 2                  ; output space
.pin SK 3
.pin DI 4                  ; the part's input
.cfg SHIFT 0               ; the top bit first, both ways
.cfg CLKDIV 15

init:  SETP PIN CS, 0
       SETP PIN SK, 0
frame: PULL
       MOV  Y, OSR             ; Y = bits - 1
       SETP PIN CS, 1 [2]
byte:  PULL
       SET  X, 7
bit:   OUT  PIN DI, 1          ; tick 0: data while SK is low
       SETP PIN SK, 1 [1]      ; ticks 1 and 2: the rising edge
       IN   PIN DO, 1          ; tick 3: the part's bit, put out by that edge
       SETP PIN SK, 0          ; tick 4
       JMP  Y--, more          ; tick 5
       PUSH                    ; the last bits of the frame
       SETP PIN CS, 0 [2]
       JMP  frame
more:  JMP  X--, bit           ; tick 6
       PUSH                    ; eight bits are in
       JMP  byte
