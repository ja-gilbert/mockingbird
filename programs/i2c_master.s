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
; Every SCL cycle is 12 ticks. A time that starts at an SCL rise is counted
; from the tick that saw SCL high, and on a slow bus that is up to a tick
; after the rise. The three waits for SCL carry a tick to spare for that.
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
