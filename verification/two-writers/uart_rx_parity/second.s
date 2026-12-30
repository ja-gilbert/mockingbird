; Written by Claude, as the second writer of this program; see ../README.md.
; From the next line on the file is as that writer delivered it.
; UART receiver, 8E1, 115200 baud, with parity and stop bit check
;
; RX   input 1 (ui_in[1]), rests high. JMPPIN is the same pin. No pad is driven.
; Host pushes nothing. Host pops one byte per good frame, first data bit in
;      bit 0. A frame with wrong parity or a stop bit of 0 gives no byte.
;      A good byte that finds the RX FIFO full is dropped and sets RX_OVF.
; Time CLKDIV 31, 14 ticks per bit: 434 clocks, 115207 baud at 50 MHz.
;      The start bit is checked 6 to 7 ticks after its edge (6.9 to 8 of the
;      16 receiver clocks per bit); each later bit is sampled 14 ticks on.
; CRC  with POLY 1 the register is one bit wide: the running parity.
; Bad stop bit: all zero is a break, wait for a high line. Otherwise the low
;      level is taken as the next start bit and checked again 10 ticks later.

.pin RX 1
.cfg CLKDIV 31
.cfg START 0
.cfg SHIFT 2            ; IN_RIGHT: first bit ends in bit 0
.cfg JMPPIN 1
.cfg POLY 1

mark:   WAIT PIN RX, 1          ; after a break, and at the start: the line
        JMP !PIN, mark          ;  is high in two samples in a row
        JMP start
bit:    IN PIN RX, 1            ; centre of a data bit
        CRC ISR [11]            ; the same sample into the parity
        JMP X--, bit            ; 14 ticks per bit
        CRC PIN [11]            ; centre of the parity bit
        MOV X, CRCL             ; 0 = even
        JMP X--, badpar
        JMP !PIN, badstop       ; centre of the stop bit
        PUSH NOBLOCK
start:  WAIT PIN RX, 0 [5]      ; start edge
check:  JMP PIN, start          ; high at the centre: false start
        CRC ZEROS
        SET X, 7 [10]
        JMP bit                 ; bit 0 is sampled 14 ticks after check
badstop: MOV X, ISR             ; parity was even, so data 0 means that
        JMP !X, mark            ;  every bit was 0: a break
        JMP check [6]           ; check comes 10 ticks after the stop sample
badpar: JMP PIN, start          ; centre of the stop bit: high, frame dropped
        JMP check [8]           ; low: as after badstop
