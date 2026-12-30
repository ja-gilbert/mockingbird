; Written by Claude, as the second writer of this program; see ../README.md.
; From the next line on the file is as that writer delivered it.
; RC-5 infrared receiver, one engine, written from definition.md and sheet.md.
;
; Pin    RX, input 1: output of the infrared receiver module. High at rest,
;        low during a burst. No pad is driven.
; Host   pushes nothing. Pops two bytes for each whole frame, bits inverted:
;          byte 1: ~S1 ~S2 ~toggle ~A4..~A0      byte 2: 1 1 ~C5..~C0
;        A byte that finds the RX FIFO full is dropped and sets RX_OVF.
;        A frame that breaks off gives no byte.
; Ticks  T = one bit = 1.778 ms = 88900 clocks. CLKDIV 347, 256 ticks per bit
;        (88832 clocks, 0.08 % short).
;
; A 1 is space then burst (RX high, then low); a 0 is burst then space. So the
; level in the first half of a bit is the bit, and every bit has an edge in its
; middle. From one middle edge the program waits 0.75 T, takes the level (the
; centre of the next first half) and then waits for that bit's middle edge,
; which sets the time again. The first falling edge is the middle of S1.
; No edge for 1 T after the sample: the frame is given up.
; A frame starts only after RX has been high for 2 T.
;
; ISR bits coming in; OSR first byte, finished; Y bits to go; X timers
.pin RX 1
.cfg CLKDIV 347
.cfg SHIFT  0
.cfg JMPPIN 1
.cfg START  0

quiet:  SET X, 127              ; 128 looks, 4 ticks apart = 2 T high in a row
still:  JMP !PIN, quiet
        JMP X--, still [2]
start:  WAIT PIN RX, 0 [15]     ; middle of S1
        SET Y, 12 [15]          ; 13 bits follow
        MOV ISR, ~NULL [15]     ; S1 = 1; the other ones are shifted out
        JMP PIN, start          ; gone after 0.19 T: a spike, not a burst
        SET X, 8
        JMP hold                ; the rest of 0.75 T
bit:    SET X, 10 [7]
hold:   JMP X--, hold [15]
        IN PIN RX, 1            ; first half of the bit = the bit
        SET X, 127              ; 128 looks, 2 ticks apart = 1 T
        JMP PIN, high
low:    JMP PIN, edge           ; a 0: RX rises in the middle
        JMP X--, low
        JMP quiet
high:   JMP !PIN, edge          ; a 1: RX falls in the middle
        JMP X--, high
        JMP quiet
edge:   SET X, 6
        JMP X!=Y, next
        MOV OSR, ~ISR           ; 8 bits in: the first byte
        MOV ISR, NULL           ; two zeros on top become the ones of byte 2
next:   JMP Y--, bit
        MOV X, ~ISR
        MOV ISR, OSR
        PUSH NOBLOCK
        MOV ISR, X
        PUSH NOBLOCK
        JMP quiet
