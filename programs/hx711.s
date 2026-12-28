; HX711 reader: the 24-bit converter of load cells and kitchen scales.
; Written by Claude; see docs/ai-use.md.
;
; Two pins: SCK, the clock to the HX711's PD_SCK, and DOUT, its data. DOUT
; goes low when a conversion is ready, 10 or 80 times a second. Each rising
; edge of SCK then puts out the next of 24 bits, the top bit first, and one
; to three pulses more set the input and gain of the next conversion: 25
; pulses in all for input A with a gain of 128, 26 for input B with 32, 27
; for input A with 64. The 25th pulse lets DOUT go high again.
;
; For the host. Every conversion is three bytes to pop, the top byte first,
; a number in two's complement. To change the gain push one byte: 0 for 25
; pulses, 1 for 26, 2 for 27, and no other. It counts from the conversion
; after the next one read. With nothing pushed it is 0.
;
; SCK must not stay high for 60 us, or the HX711 powers down. It is high
; for one tick at a time, 0.5 us with CLKDIV 25, and the program waits for
; the host only at its PUSH, with SCK low. A host that does not pop stops
; the clock there; the conversion that was being read is then an old one,
; or parts of two.
;
; Ticks in a bit: SCK rises at tick 0 and falls at tick 1, DOUT is read at
; tick 2, 0.94 us after the pad rose where the HX711 needs 0.1, and the
; next bit begins at tick 4. CLKDIV 10 is the fastest that keeps SCK high
; for the 0.2 us the HX711 wants.
.pin SCK 0                 ; output space
.pin DOUT 1                ; input space
.cfg SHIFT 0               ; the top bit first
.cfg CLKDIV 25

       SETP PIN SCK, 0         ; once: after a CLR the pad may be high
start: WAIT PIN DOUT, 0        ; a conversion is ready
       MOV  X, OSR
       PULL NOBLOCK            ; a new gain, or with nothing pushed the old
       SET  Y, 2               ; three bytes
byte:  SET  X, 7
bit:   SETP PIN SCK, 1         ; tick 0: the HX711 puts the next bit out
       SETP PIN SCK, 0         ; tick 1
       IN   PIN DOUT, 1        ; tick 2
       JMP  X--, bit           ; tick 3
       PUSH                    ; SCK is low: waiting here does no harm
       JMP  Y--, byte
       MOV  X, OSR             ; 0, 1 or 2: one, two or three pulses more
gain:  SETP PIN SCK, 1
       SETP PIN SCK, 0
       JMP  X--, gain
       JMP  start
