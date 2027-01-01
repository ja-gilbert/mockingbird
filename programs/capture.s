; Input capture: how long a line is low and how long it is high, phase
; after phase, as counts of looks. For SENT sensors, the pulses of a radio
; control receiver, a tachometer, or any signal whose times carry the data.
; Written by Claude; see docs/ai-use.md.
;
; One input, SIG. The program waits for a falling edge and then pushes one
; byte for every phase of the line, low first, then high, and so on: the
; number of looks, 2 ticks apart, that found the line where it was. A phase
; that lasted t ticks gives (t - 5) / 2, to a look more or less, and so do
; a low and a high together, from fall to fall, with t - 10; the host's
; side is mockingbird/capture.py. A phase of 515 ticks or more gives 255,
; and the program waits for its end, so the bytes stay in step with the
; phases. A phase of 5 ticks or more is always counted, in a row of any
; length. A shorter one sets the program back by what it lacks of 5
; ticks, and a longer one gives that back: six phases of 4.5 ticks in a
; row are all seen and three of 4 ticks, and of longer rows some are not.
; A phase that is not seen counts, with the one after it, as part of the
; phase before, so low and high stay in step. A single pulse of 2 ticks
; between phases of 5 ticks or more is seen, with a count of 0.
;
; The PUSH does not wait, since the line does not: a host that does not
; pop loses bytes, with RX_OVF set, and then no longer knows low from
; high. It clears the engine and starts again. The host port takes a byte
; in 196 clocks, so it follows a line with a phase every 200 clocks.
;
; With CLKDIV 19 a tick is 0.38 us and a look 0.76 us. A SENT sensor
; sends a nibble as the time from one falling edge to the next, 12 to 27
; of its ticks of 3 us, after a pulse of 56: here 42 to 102 looks, and 216
; for the 56. With CLKDIV 200 a look is 8 us: the 1 to 2 ms of a radio
; control channel are 122 to 248 looks, and the pause between them reads
; 255.
.pin SIG 0                 ; input space
.cfg JMPPIN 0
.cfg CLKDIV 19

start: WAIT PIN SIG, 1
       WAIT PIN SIG, 0 [3]     ; a falling edge: the first low phase
low:   MOV  X, ~NULL           ; 255 looks to go
l:     JMP  PIN, lend          ; the line rose
       JMP  X--, l
       WAIT PIN SIG, 1 [1]     ; low for 255 looks: wait for the end
lend:  MOV  ISR, ~X            ; the looks made
       PUSH NOBLOCK
       MOV  X, ~NULL [1]       ; the high phase, as many ticks after its edge
h:     JMP  !PIN, hend         ; the line fell
       JMP  X--, h
       WAIT PIN SIG, 0 [1]     ; high for 255 looks
hend:  MOV  ISR, ~X
       PUSH NOBLOCK
       JMP  low
