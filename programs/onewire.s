; 1-Wire master
; Open drain: direction 1 pulls low, 0 releases.
; Host commands: 0 = reset, 1-8 = bit count followed by data
; Reset returns presence and settled samples in bits 6 and 7.
; Bit slots return n samples in the upper n bits of the RX byte.
; Host handles ROM commands, device searches and CRC.
; Standard CLKDIV 220; overdrive CLKDIV 32.
; Same 23 program words at both speeds.

.pin OW 13
.cfg SHIFT 3
.cfg CLKDIV 220

init:
    SETP DIR OW, 0
    SETP PIN OW, 0

command:
    PULL
    MOV X, OSR
    JMP X--, slots

reset:
    SET Y, 5
    SETP DIR OW, 1 [15]

reset_low:
    JMP Y--, reset_low [15]

    SETP DIR OW, 0 [14]
    IN PIN OW, 1

    SET Y, 5

reset_high:
    JMP Y--, reset_high [15]
    IN PIN OW, 1
    JMP reply

slots:
    PULL
    MOV OSR, ~OSR

bit: 
    SETP DIR OW, 1 [1]
    OUT DIR OW, 1
    IN PIN OW, 1 [12]
    SETP DIR OW, 0 [4]
    JMP X--, bit

reply: 
    PUSH
    JMP command
