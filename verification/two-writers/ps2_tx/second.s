; Written by Claude, as the second writer of this program; see ../README.md.
; From the next line on the file is as that writer delivered it.
; PS/2, host to device: the chip is the host (the computer's side).
; Written from definition.md and sheet.md alone, as the second writer.
;
; Pins  CLK pad 8 (uio[0]), DAT pad 9 (uio[1]). Both open drain: the level is
;       always 0 and the direction bit pulls the wire low. Never driven high.
; Host  pushes one data byte; pops one result for it:
;         0x00 the device acknowledged
;         0x01 it did not: Data high at the 11th clock pulse, no clock within
;              15 ms of our Clock low, or the frame not done within 2 ms
; Ticks CLKDIV 25: one tick is 0.5 us. The device makes the clock, so there is
;       no fixed number of ticks per bit; Clock is polled every 7.5 to 8 us.
; Frame Clock low 105 us, Data low, Clock let go 6 us later. Then at falling
;       edge 1..8 the data bits, LSB first, 9 odd parity, 10 Data let go
;       (stop), 11 the acknowledge is read. Every change of Data is made while
;       Clock is low.
; On a timeout the frame is aborted: Clock low 105 us, then both let go.
; All 64 words are used: the program runs from word 31 into 32 and from word
; 63 back to word 0. Those two places must not move.
.pin CLK 8
.pin DAT 9
.cfg CLKDIV 25
.cfg SHIFT 1            ; OUT LSB first; IN shifts left, so one bit lands in ISR[0]
.cfg JMPPIN 8           ; JMP PIN looks at Clock
.cfg POLY 1             ; a one-bit CRC: CRC[0] is the xor of the bits taken in
.cfg START 0

; ---- page 0: let go, wait for idle, request to send, wait for the first fall
    SETP DIR DAT, 0     ; Data first, so that no request-to-send is left behind
    SETP DIR CLK, 0
    SETP PIN DAT, 0
    SETP PIN CLK, 0
    MOV Y, ~NULL        ; wait for both wires high, at most about 2 ms
idle:
    MOV ISR, ~NULL
    IN PIN CLK, 2       ; ISR = 111111 Data Clock
    MOV X, ~ISR
    JMP !X, next
    JMP Y--, idle [11]
next:
    PULL
    MOV OSR, ~OSR       ; the direction bit is the inverse of the wire
    MOV ISR, NULL       ; ISR = 0: the parity bit is still to come
    CRC ZEROS
    SETP DIR CLK, 1     ; step 1
    SET X, 12
hold:
    JMP X--, hold [15]
    SETP DIR DAT, 1 [11] ; step 2
    SETP DIR CLK, 0     ; step 3
    SET Y, 127
rise:                   ; our own low must be gone before a low counts as a fall
    JMP PIN, up         ; stuck low: goes on after 128 us, and page 1 times out
    JMP Y--, rise
up:
    SET X, 14 [15]      ; 15 rounds of 1 ms
round:
    SET Y, 124
first:
    JMP !PIN, go        ; step 4
    JMP Y--, first [14]
    JMP X--, round
    NOP
    NOP
    NOP
    NOP
go: SET X, 7            ; word 31

; ---- page 1: the bits
    JMP PIN, fail       ; word 32. Clock still high: that was the 15 ms timeout
    MOV Y, ~NULL        ; one count for the whole frame
bit:
    CRC OSR
    OUT DIR DAT, 1      ; steps 5 and 9
high:
    JMP PIN, low [6]    ; step 6; the delay lets a slow edge settle
    JMP Y--, high [7]
    JMP fail
low:
    JMP !PIN, fell      ; step 7
    JMP Y--, low [13]
    JMP fail
fell:
    JMP X--, bit
    MOV X, ISR
    JMP !X, parity
    MOV ISR, NULL [7]   ; falling edge 11: read Data 4 us and more after it
    IN PIN DAT, 1
    JMP done
parity:                 ; falling edge 9
    SET X, 1            ; two more: parity, then the 0 behind it lets Data go
    MOV ISR, X          ; ISR = 1: next time round is the acknowledge
    MOV OSR, CRCL       ; xor of the 8 bits = inverse of the odd parity bit
    JMP bit
fail:
    SETP DIR CLK, 1     ; abort: the device must not take the rest as data
    SET X, 12
abort:
    JMP X--, abort [15]
    SETP DIR DAT, 0 [11]
    SETP DIR CLK, 0
    SET X, 1
    MOV ISR, X
    NOP
    NOP
    NOP
    NOP
done:
    PUSH                ; word 63, and on to word 0
