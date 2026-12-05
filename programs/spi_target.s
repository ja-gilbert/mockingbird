; Filler: 0x00 (X is zeroed by CLR/reset).
; Minimum SCK half of period: 7 core clocks.
; Wire rate: 3.571 MHz at 50 MHz, 4.286 MHz at 60 MHz.
; CS is used for initial synchronization only.

.pin CS   2
.pin SCK  3
.pin MOSI 4
.pin MISO 5

.cfg SHIFT 0
.cfg CLKDIV 1

init:  
       WAIT PIN CS, 1
       WAIT PIN CS, 0
       PULL NOBLOCK
       SET Y, 7
       OUT PIN MISO, 1     ; first bit after engine start

sample:
       WAIT PIN SCK, 1
       IN PIN MOSI, 1
       JMP Y--, next_bit
       PUSH NOBLOCK
       PULL NOBLOCK
       SET Y, 7

next_bit:
       WAIT PIN SCK, 0
       OUT PIN MISO, 1     ; immediate output after WAIT
       JMP sample

