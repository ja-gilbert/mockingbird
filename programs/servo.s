; Pulses for a hobby servo or a model speed controller: one pulse of 0.5 to
; 2.54 ms about every 20 ms.
; Written by Claude; see docs/ai-use.md.
;
; For the host. Push a byte, the position n. The pulse is 125 + 2 * n
; ticks long: with CLKDIV 200, a tick of 4 us, that is 500 + 8 * n us, so
; 0.5 ms at 0, 1.5 ms at 125 and 2.54 ms at 255. Most servos take 1 to 2 ms
; for their whole travel, n from 63 to 187; what a servo does outside that
; is in its data sheet. The pulses go on with the last position until the
; next byte. Before the first byte there is no pulse.
;
; The low time between two pulses is always 4621 ticks, 18.5 ms, so the
; period is 19 ms at position 0 and 21 ms at 255: 50 Hz in the middle.
; A new position is used from the next pulse on.
;
; How the position is kept: PULL NOBLOCK on an empty FIFO loads OSR from
; X, and X is counted down in every pulse, so ISR holds the position and
; gives it back to X just before the PULL.
.pin P 0
.cfg CLKDIV 200

init:  SETP PIN P, 0           ; also after a CLR
       PULL                    ; no pulse before the first position
       JMP  first
loop:  MOV  X, ISR             ; the position in force
       PULL NOBLOCK            ; a new one, or the same again
first: MOV  ISR, OSR
       MOV  X, OSR
       SETP PIN P, 1           ; the pulse: 123 ticks,
       SET  Y, 6
base:  JMP  Y--, base [15]
       NOP  [8]
hold:  JMP  X--, hold [1]      ; 2 ticks for every step of the position,
       SETP PIN P, 0           ; and 2 more
       SET  X, 2               ; the low time
outer: SET  Y, 95
wait:  JMP  Y--, wait [15]
       JMP  X--, outer
       JMP  loop
