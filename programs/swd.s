; SWD host controller
; Transmits requests, handles ACKs, and performs conditional read/write
; data transfers with automatic SWDIO turnaround.
;
; Page 0: command handling, transmission and return dispatch.
; Page 1: reception, ACK decisions and bus turnaround.
;
; Host handles requests construction, parity, line resets and retries.
; T_READ = 1, T_WRITE = 5.
; Uses all 64 program words with CLKDIV = 3

.pin SWCLK 6
.pin SWDIO 12
.cfg SHIFT 3
.cfg CLKDIV 3
.cfg START 10

return_dispatch:
    JMP X--, pending_write
    JMP command

pending_write:
    SET X, 32
    JMP X!=Y, discard
    SET X, 4
    JMP byte_loop

discard:
    SET X, 5

discard_loop:
    PULL
    JMP X--, discard_loop
    JMP command

init: 
    SETP PIN SWCLK, 0
    SETP DIR SWDIO, 1

command: 
    PULL
    MOV X, OSR

byte_loop:
    PULL
    SET Y, 7

bit_loop:
    OUT PIN SWDIO, 1
    SETP PIN SWCLK, 0
    SETP PIN SWCLK, 1
    JMP Y--, bit_loop
    JMP X--, byte_loop

    PULL
    MOV X, OSR
    JMP X--, transaction
    JMP command

    NOP 
    NOP
    NOP
    NOP

transaction:
    SETP DIR SWDIO, 0
    SETP PIN SWCLK, 0
    SETP PIN SWCLK, 1

    SET Y, 2

ack_loop:
    SETP PIN SWCLK, 0 [6]
    IN PIN SWDIO, 1
    SETP PIN SWCLK, 1
    JMP Y--, ack_loop

    MOV Y, ISR
    PUSH

    MOV OSR, X
    SET X, 32
    JMP X!=Y, finish_nonread
    MOV X, OSR
    JMP X--, finish_nonread

read_ok:
    SET X, 3

read_byte:
    SET Y, 7

read_bit:
    SETP PIN SWCLK, 0 [6]
    IN PIN SWDIO, 1
    SETP PIN SWCLK, 1
    JMP Y--, read_bit

    PUSH
    JMP X--, read_byte

    SETP PIN SWCLK, 0 [6]
    IN PIN SWDIO, 1
    SETP PIN SWCLK, 1
    PUSH

    SET X, 0
    JMP regain

finish_nonread:
    MOV X, OSR

regain:
    SETP PIN SWCLK, 0 [7]
    SETP PIN SWCLK, 1
    SETP DIR SWDIO, 1

    NOP
    NOP
