; Reader for the AM2302 (DHT22) humidity and temperature sensor, on its one
; open-drain wire with a pull-up.
; Written by Claude; see docs/ai-use.md.
;
; A reading on the wire: the host pulls low for 1 ms or more and lets go;
; the sensor answers with 80 us low and 80 us high, and then sends 40 bits,
; the top bit of each byte first. A bit is 50 us low and then high for 26
; us, a 0, or for 70 us, a 1.
;
; For the host. Push any byte: one reading. Pop five bytes: humidity high
; and low, temperature high and low, each pair a number of tenths, and a
; checksum, the sum of the four, which the host checks (mockingbird/dht.py).
; The sensor wants two seconds between readings; that wait is the host's.
;
; A tick is 5 us with CLKDIV 250. The start is low for 257 ticks, 1.3 ms.
; The program looks for the answer from 20 us after it let go. In every bit
; it looks at the wire 9 ticks after it saw the wire go high: 45 to 50 us.
;
; A host that does not pop: a byte that finds the RX FIFO full is dropped
; and RX_OVF is set. The program stays in step with the sensor and takes
; the next reading.
;
; What it does not do: its WAITs have no time limit, so with no sensor on
; the wire the program stays where it is until the host clears the engine.
; A WAIT can have a limit since 2026-12-31 (docs/isa-v1.md, "WAIT with a
; limit"); this program is older and does not use it. The pad is never
; driven high.
.pin DATA 8
.cfg SHIFT 0
.cfg CLKDIV 250

init:  SETP DIR DATA, 0        ; the wire let go, also after a CLR
       SETP PIN DATA, 0        ; the pad only ever pulls low
idle:  PULL                    ; any byte: one reading
       SETP DIR DATA, 1        ; the start: low
       SET  X, 127
low:   JMP  X--, low [1]
       SETP DIR DATA, 0 [3]    ; let go
       WAIT PIN DATA, 0        ; the sensor's answer: low,
       WAIT PIN DATA, 1        ; high,
       WAIT PIN DATA, 0        ; and the low before the first bit
       SET  Y, 4               ; five bytes
byte:  SET  X, 7
bit:   WAIT PIN DATA, 1 [8]    ; a bit's high begins
       IN   PIN DATA, 1        ; still high 9 ticks later: a 1
       WAIT PIN DATA, 0        ; the low before the next bit
       JMP  X--, bit
       PUSH NOBLOCK            ; a full FIFO must not hold up the bits
       JMP  Y--, byte
       JMP  idle
