; 1-Wire master
; Host commands: 0 = RESET, 1-8 = bit slots
; Standard CLKDIV = 220
; Overdrive CLKDIV = 32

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
