; Written by Claude, as the second writer of this program; see ../README.md.
; From the next line on the file is as that writer delivered it.
; USB Power Delivery BMC (biphase mark) transmitter, one engine.
;
; Pin:  TX = pad 8 (uio[0]). Released outside a frame. Never read.
; Host pushes, per frame: N-1, K-1, then N bytes of line levels, bit 0 first.
;       The first byte sends its low K bits, the others eight. A pushed bit is
;       TX's level in the second half of that bit time. The host pops nothing.
; Rate: CLKDIV 12, 14 ticks (168 clocks, 3.36 us) per bit = 297.6 kbit/s;
;       half a bit is 7 ticks.
; Start: TX is driven low from the first instant of the first bit; that low is
;       the first half of the first bit.
; End:  one more edge closes the last bit (the trailing edge). Its level stays
;       for one bit time, then TX is low for 10 ticks (2.4 us), then released.
;       The next frame starts no sooner than 25 us after the trailing edge.
;
; X = bytes left, Y = bits left in this byte, OSR = bits to send.
; ISR = ~OSR, taken before each data bit goes out, so that its bit 0 is the
; level of the next edge.
.pin TX 8
.cfg CLKDIV 12
.cfg SHIFT 1

idle:   SETP DIR TX, 0          ; release: end of a frame, or restart by CLR
        SETP PIN TX, 0          ; level for the next start
        SET X, 5                ; rest of the gap between frames, 96 ticks
gap:    JMP X--, gap [15]
        PULL
        MOV X, OSR              ; N-1
        PULL
        MOV Y, OSR              ; K-1
        PULL                    ; nothing is driven before the first byte is here
        SETP DIR TX, 1 [3]      ; tick 0 of the first bit: low
        JMP load                ; tick 4

same:   MOV OSR, ~OSR [1]       ; 2: undo the inversion
        JMP load                ; 4
next:   SET Y, 7                ; 3
        PULL                    ; 4
load:   MOV ISR, ~OSR [1]       ; 5
        OUT PIN TX, 1           ; 7: second half, the host's level
        MOV OSR, ISR [5]        ; 8
        OUT PIN TX, 1           ; 0: edge, the inverse of that level
        JMP Y--, same           ; 1
        JMP X--, next           ; 2
        NOP [10]                ; 3: trailing edge was tick 0; hold one bit time
        SETP PIN TX, 0 [8]      ; 14: low, if it was not
        JMP idle                ; 23: release comes at 24
