; Step and direction pulses for a stepper motor driver such as an A4988 or
; a DRV8825.
; Written by Claude; see docs/ai-use.md.
;
; For the host. Push two bytes for a run. The first: bit 7 is the level of
; DIR, bits 6 to 0 the number of steps, 0 to 127. The second, s: STEP is
; high for s + 5 ticks and low for s + 5 ticks in every step, so the step
; rate is the tick rate divided by 2 * s + 10. With CLKDIV 50, a tick of
; 1 us: 100,000 steps a second at s = 0 and 1923 at s = 255. A run of 0
; steps only sets DIR.
;
; A ramp is a row of short runs with s going down and then up again. With
; the next run's two bytes in the FIFO the low time between two runs is 6
; ticks longer than inside a run; with the FIFO empty STEP stays low until
; they come. DIR changes 4 ticks or more before the first step of its run.
;
; What it does not do: the host counts the position, sets the enable and
; the microstep pins of the driver, and makes the ramp.
.pin STEP 0
.pin DIR  1
.cfg SHIFT 0
.cfg CLKDIV 50

init:  SETP PIN STEP, 0        ; also after a CLR
idle:  PULL                    ; direction and steps
       OUT  PIN DIR, 1         ; bit 7
       MOV  X, OSR             ; what is left: twice the number of steps
       PULL                    ; the speed
step:  JMP  X--, up
       JMP  idle               ; the run is over
up:    SETP PIN STEP, 1 [1]
       MOV  Y, OSR
hi:    JMP  Y--, hi
       JMP  X--, down          ; X was odd: this always jumps
down:  SETP PIN STEP, 0
       MOV  Y, OSR
lo:    JMP  Y--, lo
       JMP  step
