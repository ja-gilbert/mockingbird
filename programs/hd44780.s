; A character display with an HD44780 or a compatible controller, on its
; 4-bit interface: six pins write text to the common 16 x 2 and 20 x 4
; modules. Written by Claude; see docs/ai-use.md.
;
; D4 to D7 of the display are outputs 0 to 3, RS is output 4 and E output
; 5; the display's R/W pin is tied low, so nothing is read back. The host
; pushes one byte for every write of four bits:
;
;     bits 0 to 3   D4 to D7
;     bit 4         RS: 0 for an instruction, 1 for a character
;     bits 5 to 7   n: this many long waits after the write
;
; The program puts the five lines out, raises E a tick later, lowers it
; after one more and then waits, so that the next write begins 57 ticks
; after this one, and n times 4098 ticks later still. A byte of the
; display is two such writes, the high four bits first; splitting it, the
; long wait after a clear or a home, and the writes that start a display
; up are the host's side, mockingbird/lcd.py.
;
; With CLKDIV 60 a tick is 1.2 us: RS and the data are there 1.2 us before
; E rises, E is high for 1.2 us, a write takes 68.4 us and a long wait
; 4.92 ms. The data sheet asks for 60 ns, 450 ns, 37 us (53 us with the
; slowest oscillator it allows), 1.52 ms after a clear or a home, and 4.1
; ms after the first write of the start. It also asks for 40 ms between
; power and the first write: that wait is the host's.
.pin D4 0
.pin RS 4
.pin E  5
.cfg SHIFT 3               ; bit 0 of the byte to D4
.cfg CLKDIV 60

init:  SETP PIN E, 0
next:  PULL
       OUT  PIN D4, 5          ; D4 to D7 and RS
       SETP PIN E, 1
       SETP PIN E, 0           ; the display takes the four bits here
       MOV  Y, OSR             ; the three bits left: n
       SET  X, 2
wait:  JMP  X--, wait [15]     ; 3 times 16 ticks; in a long wait 256 times
       MOV  X, ~NULL
       JMP  Y--, wait
       JMP  next
