; PWM on one pin, 256 levels: an LED dimmer or the speed of a motor driver.
; Written by Claude; see docs/ai-use.md.
;
; For the host. Push a byte, the level n. The pin is high for n + 3 ticks
; of every 267, so from 1.5 % at level 1 to 96.3 % at level 254 in steps of
; 0.37 %. Level 0 is low all the time and level 255 high all the time. The
; level stays until the next byte; before the first byte it is 0.
;
; A new level starts with a new period, never in the middle of one: the
; pin makes no pulse shorter or longer than the old or the new level's.
; Bytes that come faster than one a period are each used for one period.
;
; The period is 267 ticks whatever the level: 20.8 kHz with CLKDIV 9,
; 1 kHz with CLKDIV 187, 187 kHz with CLKDIV 1.
;
; How the level is kept: PULL NOBLOCK on an empty FIFO loads OSR from X,
; and X is counted down in every period, so ISR holds the level and gives
; it back to X just before the PULL.
.pin P 0
.cfg CLKDIV 9

init:  SETP PIN P, 0           ; also after a CLR
loop:  MOV  X, ISR             ; the level in force
       PULL NOBLOCK            ; a new one, or the same again
       MOV  ISR, OSR
       MOV  X, OSR             ; the high part
       MOV  Y, ~OSR            ; the low part, 255 - n
       JMP  !X, low            ; level 0: no high part
       SETP PIN P, 1
high:  JMP  X--, high
low:   JMP  !Y, loop           ; level 255: no low part
       SETP PIN P, 0
lo2:   JMP  Y--, lo2
       JMP  loop
