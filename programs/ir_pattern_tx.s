; Infrared remote control transmitter for protocols made of units: RC-5 as
; it stands, RC-6 and Sony's SIRC with two numbers changed. Written by
; Claude; see docs/ai-use.md.
;
; One pin, IR, to the driver of an infrared LED. A remote control sends
; bursts of a carrier and pauses, each a whole number of units long. In
; RC-5 a unit is 889 us, 32 periods of 36 kHz, and a bit is two units: a
; pause and a burst for a 1, a burst and a pause for a 0. The program knows
; nothing of bits. It sends a pattern of units, a burst for a 1 and a
; pause for a 0.
;
; For the host (mockingbird/irp.py). Push the number of units less one, up
; to 255, then the pattern in bytes, the first unit in the top bit of the
; first byte. An RC-5 frame is 14 bits, 28 units, and the next may begin
; 128 units after it began: push 127 and 16 bytes, the last 100 units 0,
; and frames that are pushed one after the other begin 114.0 ms apart,
; where a remote control with a key held down has 113.8.
;
; The pad is driven only during a burst: the unit's bit goes to the pad's
; enable with OUT DIR, with no test of the bit, and the carrier runs in
; pauses too, on a pad that is not driven. So IR has to be a bidirectional
; pad, and the LED's driver wants a pull-down at its input.
;
; Ticks, 4.68 us each with CLKDIV 234. A period of the carrier is 6 ticks,
; high for 2: 35.61 kHz, 1.1 % under 36 kHz, with a duty cycle of a third.
; A unit is 190 ticks, 889.2 us: 30 periods in the loop, 10 ticks to count
; the unit and fetch the next, and in them the 31st pulse, which belongs
; to the unit before and is seen only if that was a burst. A burst of two
; units has no gap in it but one period of 10 ticks in 31. Where a byte is
; fetched a unit is 2 ticks longer.
;
; For another protocol change CLKDIV and the 29 of the loop, the periods
; in a unit less three: RC-6, 444 us at 36 kHz, CLKDIV 236 and 13; SIRC,
; 600 us at 40 kHz, CLKDIV 211 and 21.
.pin IR 8                  ; a bidirectional pad
.cfg SHIFT 0               ; the first unit is the top bit
.cfg CLKDIV 234

init:  SETP DIR IR, 0          ; not driven: the LED is off
idle:  PULL                    ; the number of units less one
       MOV  ISR, OSR
       SET  Y, 0               ; no bits yet: the first unit fetches a byte
unit:  SETP PIN IR, 1 [1]      ; ticks 0, 1: the last pulse of the unit before
       SETP PIN IR, 0          ; tick 2
       JMP  Y--, data          ; tick 3
       PULL                    ; the next eight units
       SET  Y, 7
data:  OUT  DIR IR, 1          ; tick 4: a 1 drives the pad for this unit
       SET  X, 29              ; tick 5
cyc:   SETP PIN IR, 1 [1]      ; 30 periods of 6 ticks
       SETP PIN IR, 0 [2]
       JMP  X--, cyc
       MOV  X, ISR             ; ticks 186 to 189: one unit less to go
       JMP  X--, go
       SETP DIR IR, 0          ; that was the last: the LED is off
       JMP  idle
go:    MOV  ISR, X
       JMP  unit
