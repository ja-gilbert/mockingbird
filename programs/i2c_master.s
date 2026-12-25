; I2C master, write transaction, clock stretching, 83 kHz at 1 us ticks.
; SDA and SCL are bidirectional pads: level held 0, direction 1 drives low,
; direction 0 releases to the pull-up. Host pushes (byte count - 1), then
; the address byte and data bytes. The program is 32 words: it fills the first page.
; On a NACK the program pushes 0xFF to the RX FIFO and sends a STOP. What
; follows depends on Y, the bytes of the frame not yet pulled. After a NACK on
; the last byte nothing of the frame is left in the TX FIFO, and the program
; takes the next frame as usual. After a NACK with bytes still to come it
; halts behind the STOP with the bus free and those bytes still in the TX
; FIFO. The host then issues CLR, which empties the FIFOs and restarts the
; program. Without the halt the first byte left over would be taken for a
; byte count and a second START would follow.
; Every SCL cycle is 12 ticks, except the first of each byte after an ACK,
; which is 15: the program fetches the next byte there. A time that starts
; at an SCL rise is counted from the tick that saw SCL high, and on a slow
; bus that is up to a tick after the rise. The three waits for SCL carry a
; tick to spare for that.
;
; On a slow rise the model was measured where the specification measures
; (UM10204 Table 11: the 0.3 and 0.7 VDD points of the edges), with the
; chip's input switching at 0.3, 0.5 and 0.7 VDD, in tests/test_i2c_rise.py.
; An input that switches below 0.7 VDD reads a slow SCL high early, so SCL
; high and STOP setup come out shorter than counted. With the shipped
; CLKDIV 50 every standard-mode time is still 50 ns inside its limit at
; every rise time up to 1000 ns, the longest the mode allows (SCL high is
; 4579 ns at the worst). CLKDIV 42 (99.2 kHz) holds that only up to a rise
; time of 680 ns, or with an input that switches at 0.7 VDD: at 1000 ns and
; 0.3 VDD SCL high is 3619 ns against 4000. CLKDIV 12 (347.2 kHz) holds
; every fast-mode time up to 300 ns. This is a model of an RC rise at
; 50 MHz with ideal falls: no real bus was measured.
.pin SDA 8
.pin SCL 9
.cfg SHIFT 0
.cfg JMPPIN 8
.cfg CLKDIV 50

init:  SETP PIN SDA, 0         ; levels stay 0 forever
       SETP PIN SCL, 0
       SETP DIR SDA, 0         ; both released
       SETP DIR SCL, 0
frame: PULL
       MOV  Y, OSR             ; Y = bytes - 1
       SETP DIR SDA, 1 [4]     ; START: SDA low while SCL high
       SETP DIR SCL, 1 [1]
byte:  PULL
       MOV  OSR, ~OSR          ; 1 -> release, 0 -> drive low
       SET  X, 7
bit:   OUT  DIR SDA, 1 [3]     ; data while SCL low
       SETP DIR SCL, 0         ; release SCL
       WAIT PIN SCL, 1 [4]     ; clock stretch: go on only when SCL is high
       SETP DIR SCL, 1         ; SCL low
       JMP  X--, bit
       SETP DIR SDA, 0 [3]     ; release SDA for ACK
       SETP DIR SCL, 0
       WAIT PIN SCL, 1 [2]
       JMP  PIN, nack [1]      ; SDA high during SCL high = NACK
       SETP DIR SCL, 1
       JMP  Y--, byte
stop:  SETP DIR SDA, 1 [3]     ; SDA low while SCL low
       SETP DIR SCL, 0
       WAIT PIN SCL, 1 [4]
       SETP DIR SDA, 0 [4]     ; SDA rises while SCL high = STOP, then bus free
       JMP  !Y, frame          ; the frame is complete
halt:  JMP  halt               ; NACK with bytes left over: wait for CLR, bus free
nack:  SETP DIR SCL, 1
       MOV  ISR, ~NULL         ; 0xFF marker
       PUSH
       JMP  stop
