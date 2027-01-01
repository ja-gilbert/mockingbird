; Pulse width meter with a trigger: the HC-SR04 ultrasonic distance sensor.
; Written by Claude; see docs/ai-use.md.
;
; The sensor: a pulse of 10 us or more on its TRIG input starts a
; measurement, and its ECHO output is then high for as long as the sound
; took to the object and back, 58 us for every centimetre. Any other pulse
; can be measured the same way; TRIG is then left unconnected.
;
; For the host. Push any byte: one measurement. The sensor's data
; sheets want 60 ms or more from one trigger to the next, so that an old
; echo is not taken for the new one. The program does not wait for that: a
; byte in the FIFO triggers as soon as the pulse before is counted. So push
; the next one 60 ms after the last.
;
; Pop two bytes, the high byte first: how many times the program found ECHO
; high. It looks every 2 ticks, and 2 ticks later than that after every
; 256th look, so the width is 2 * n + 2 * (n / 256) + 2 ticks, from 2 ticks
; too many to 1 too few (mockingbird/pulse.py).
; A pulse of 65,536 looks or more ends the count and reads as ff 00.
;
; A tick is 1 us with CLKDIV 50: TRIG is high for 16 us, and the width is
; known to 2 us, a third of a millimetre, up to 131 ms.
;
; What it does not do: its WAIT has no time limit, so with no pulse on
; ECHO the program stays where it is until the host clears the engine. A
; WAIT can have a limit since 2026-12-31 (docs/isa-v1.md, "WAIT with a
; limit"); this program is older and does not use it.
.pin TRIG 0
.pin ECHO 1
.cfg JMPPIN 1
.cfg CLKDIV 50

init:  SETP PIN TRIG, 0        ; also after a CLR
idle:  PULL                    ; any byte: one measurement
       SETP PIN TRIG, 1 [15]   ; the trigger pulse, 16 ticks
       SETP PIN TRIG, 0
       WAIT PIN ECHO, 1        ; the pulse begins
       MOV  X, ~NULL
       MOV  Y, ~NULL
high:  JMP  PIN, more          ; a look: still high?
       JMP  done
more:  JMP  X--, high
       MOV  X, ~NULL           ; 256 looks: one off Y
       JMP  Y--, high
done:  MOV  ISR, ~Y
       PUSH
       MOV  ISR, ~X
       PUSH
       JMP  idle
