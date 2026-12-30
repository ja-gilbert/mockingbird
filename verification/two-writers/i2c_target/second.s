; Written by Claude, as the second writer of this program; see ../README.md.
; From the next line on the file is as that writer delivered it.
; I2C target, address 0x42, 100 kHz and 400 kHz. Second writer's program.
;
; Pins   SDA pad 8 (uio[0]), SCL pad 9 (uio[1]). Open drain: the output levels
;        stay 0 (reset value, never written) and the direction bit pulls low.
; Host   pops: the address byte of each transfer to 0x42 (0x84 write, 0x85
;        read), then the bytes of a write. pushes: the bytes of a read.
; Ticks  CLKDIV 1, one tick is 20 ns. The controller makes the clock, so there
;        is no fixed number of ticks per bit (125 at 400 kHz, 500 at 100 kHz).
; Start  RUN | CLR with START = 13 (idle). RUN alone after a reset is wrong.
;
; Page 0 receives and watches the bus, page 1 acknowledges and does reads.
; Page 0 goes to page 1 past word 31, page 1 goes back past word 63 to `go`.
;
; Page 0 state: OSR = ~expected. expected 0x42: an address byte comes next;
;   0: a byte of a write comes next; odd: ignore all until a START.
; CRC with POLY 0x8000 is a 16-bit shift register, new bit at the top. A 1 goes
;   in ahead of each byte, so CRCL is 0 until 8 bits have followed it; then
;   CRCL = 0x80 and CRCH is the byte with its first bit in bit 0.
; Y = SDA as it was when SCL rose, X = SDA now.

.pin SDA 8
.pin SCL 9
.cfg CLKDIV 1
.cfg START 13
.cfg SHIFT 0
.cfg JMPPIN 9
.cfg POLY 0x8000

; ---- page 0
go:     MOV OSR, ~X         ; X = expected
        CRC ZEROS
        CRC OSR             ; the leading 1 (OSR[7] is 1)
watch:  MOV ISR, NULL       ; SCL high: wait for its fall or an SDA change
        IN PIN SDA, 1
        MOV X, ISR
        JMP !PIN, low       ; SCL is looked at after SDA: no false START
        JMP X!=Y, cond
        JMP watch
cond:   MOV Y, X            ; SDA moved with SCL high: X = 0 START, 1 STOP
        JMP X--, idle
        SET X, 0x42
        JMP go
idle:   SET X, 1            ; word 13, the entry
        JMP go
low:    MOV X, CRCL
        JMP X--, done       ; 8 bits are in; X = 0x7F
        WAIT PIN SCL, 1
        MOV ISR, NULL
        IN PIN SDA, 1
        MOV Y, ISR
        CRC ISR
        JMP watch
done:   MOV Y, ~OSR
        JMP !Y, hold        ; a byte of a write
        MOV ISR, CRCH       ; address bits reversed, R/W in bit 7
        IN NULL, 1          ; R/W drops out
        MOV X, ISR
        JMP X!=Y, idle      ; not for us, or ignoring (X is even)
        MOV X, ~CRCH        ; read 0x5E, write 0xDE
hold:   SETP DIR SCL, 1     ; stretch
        MOV ISR, ::CRCH [5]

; ---- page 1
        SETP DIR SDA, 1 [15]    ; ACK, 64 ticks before SCL is let go
        PUSH [15]               ; SCL is held while the RX FIFO is full
        SET Y, 0x5E [15]
        CRC ZEROS [15]
        SETP DIR SCL, 0
        WAIT PIN SCL, 1         ; SDA is held low by us: no START or STOP here
        WAIT PIN SCL, 0 [13]
        SETP DIR SDA, 0
        JMP X!=Y, out           ; write: out makes X = 0
rbyte:  SETP DIR SCL, 1         ; stretch
        PULL                    ; SCL is held while the TX FIFO is empty
        MOV OSR, ~OSR           ; 1 = pull low
        OUT DIR SDA, 1 [15]     ; first bit, 64 ticks before SCL is let go
        CRC ONES [15]           ; bit counter: CRCH is 0 after 8 shifts
        NOP [15]
rbit:   MOV ISR, NULL [15]
        SETP DIR SCL, 0
        WAIT PIN SCL, 1
        IN PIN SDA, 1
        MOV Y, ISR
rwatch: MOV ISR, NULL
        IN PIN SDA, 1
        MOV X, ISR
        JMP !PIN, rlow
        JMP X!=Y, out           ; START or STOP: X = 0xFF, page 0 sees it again
        JMP rwatch
rlow:   MOV X, CRCH [5]
        CRC SHIFT [5]
        OUT DIR SDA, 1          ; next bit; zeros after the 8th release SDA
        JMP X--, rbit
        JMP !Y, rbyte           ; 9th bit was ACK
out:    MOV X, CRCL             ; 0 after a write ACK, odd after a read
