; Written by Claude, as the second writer of this program; see ../README.md.
; From the next line on the file is as that writer delivered it.
; CAN 2.0 listener, second writer's version. One engine, 31 words.
;
; Pin     RX = input 1 (ui_in[1]), a transceiver's receive output:
;         1 recessive, 0 dominant. No pad is driven: no ACK, no error flag.
; Host    pushes nothing. Pops the raw bus bits (stuff bits included), eight to
;         a byte, first bit in bit 7, from start of frame on. After eight
;         recessive bits in a row it gets one 0xFF, the end mark; bits that did
;         not fill a byte are dropped. A byte that finds the FIFO full is
;         dropped and RX_OVF is set.
; Ticks   50 a bit. CLKDIV 1 = 1 Mbit/s, 2 = 500 kbit/s, 4 = 250 kbit/s.
; Timing  in quanta of 5 ticks: SYNC 1, PROP 1, PHASE1 4, PHASE2 4, jump
;         width 4. The sample is at tick 30, the jump width is 20 ticks.
;         Numbers at the right are ticks since the start of the bit.
;
; X    bits still missing in the byte, less one
; OSR  recessive bits still missing for the end of frame (Y works on it)
; CRC  a flag, not a CRC: POLY (2) when the last sample was recessive and no
;      edge came by tick 19, else 0. A dominant sample then means a late edge
;      beyond the jump width: the bit is made 2 x 10 ticks longer.

.pin RX 1
.cfg CLKDIV 1
.cfg JMPPIN 1
.cfg SHIFT  0           ; first bit of the bus ends in bit 7
.cfg START  0
.cfg POLY   2

; After CLR: 400 ticks without a dominant level, so never a piece of a frame.
start:  SET  X, 49
quiet:  JMP  !PIN, start
        JMP  X--, quiet [6]

; Bus idle: hard synchronization on the falling edge.
idle:   WAIT PIN RX, 0 [15]     ; 0
        SET  X, 7 [13]          ; 16
        JMP  PIN, idle [10]     ; 30  recessive at the sample: no start of frame

; A dominant bit: no synchronization in the next bit time.
dom:    IN   NULL, 1 [15]       ; 41
        CRC  ZEROS [15]         ; 57
        SET  Y, 7               ; 73  = 23 of the next bit

; Between the synchronization window and the sample: book the last bit.
ok:     MOV  OSR, Y             ; 24
        MOV  Y, CRCL            ; 25
        CRC  ZEROS              ; 26
        JMP  X--, pad           ; 27
        PUSH NOBLOCK            ; 28
        SET  X, 7               ; 29

smp:    JMP  !PIN, low          ; 30  the sample

; A recessive bit: a falling edge from here to tick 19 of the next bit
; restarts the bit time.
        IN   PIN RX, 1          ; 31
        SET  Y, 18              ; 32
poll:   JMP  !PIN, edge         ; 33, 35 .. 69 = 19 of the next bit
        JMP  Y--, poll
        CRC  ISR                ; 21  the last bit is 1: CRC becomes POLY
book:   MOV  Y, OSR             ; 22
        JMP  Y--, ok            ; 23

        MOV  ISR, ~NULL         ; the eighth recessive bit: end mark
        PUSH NOBLOCK
        JMP  idle

low:    JMP  Y--, smp [8]       ; 31  late edge: sample again 10 later, twice
        JMP  dom                ; 40
pad:    JMP  smp [1]            ; 28
edge:   NOP  [15]               ; 1
        JMP  book [4]           ; 17
