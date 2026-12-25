; I2C target (the device side), 7-bit address 0x42, for 100 kHz and 400 kHz
; buses at a 50 MHz clock. Written by Claude; see docs/ai-use.md.
;
; For the host: every transfer to this address puts its address byte in the RX
; FIFO, 0x84 for a write and 0x85 for a read. The bytes of a write follow it.
; The bytes of a read are taken from the TX FIFO, one for each byte the
; controller clocks out, until the controller answers NACK.
; The target never loses a byte and never invents one: it holds SCL low
; (clock stretching) while the RX FIFO is full, and before each byte of a
; read while the TX FIFO is empty. A read from a host with nothing to send
; therefore holds the bus until the host pushes a byte or issues CLR.
; A full RX FIFO does not delay the ACK of a read's address byte: that byte
; is dropped and RX_OVF is set.
;
; Another address A: the three lines marked "address" compare the address
; byte with 2A (write) and 2A + 1 (read). SET takes 0..127, so for A from
; 0x40 up the byte is inverted first, as here: 123 = 255 - 0x84 and
; 122 = 255 - 0x85. For A below 0x40 use MOV X, ISR and the two bytes as
; they are.
;
; Pins: open drain like the controller programs, level 0 and the direction
; bit pulls low. SCL must be the pin after SDA: IN PIN SDA, 2 reads both in
; one clock, and init writes both with one OUT.
;
; State between bytes is in OSR: 0xFF the address byte comes next, 0 a data
; byte. A START or STOP is seen at any time while the target is not
; addressed, and between bytes while it is addressed for a write, which is
; where a controller puts them. Two limits follow, each measured by a test:
; - In the middle of a byte of a write, a START or STOP is not seen.
; - A read ends only with the controller's NACK. A START or STOP in a read is
;   not seen at all: the target goes on sending its TX bytes in whatever
;   transfer comes next, to any address, and once the TX FIFO is empty it
;   holds SCL low, which stops the whole bus.
; After either, the target is out of step until the host issues CLR.
;
; Timing at CLKDIV 1, one clock = one tick, set by the delay fields: SDA moves
; 360 ns or more after SCL falls and is valid within 480 ns, and when the
; target holds SCL low, SDA is set at least 600 ns before it lets SCL go.
;
; A limit of the chip, not of this program: the inputs have no spike
; filter. UM10204 asks a fast-mode (400 kHz) device to suppress spikes of
; up to 50 ns on SDA and SCL (tSP, Table 10) and asks nothing in standard
; mode. In the Python model on a 400 kHz bus, one spike of 20 ns on SCL
; gave wrong bytes or a wrong ACK at 523 of 708 positions in a write of
; two bytes, and one of 40 ns at 553 of 708. On SDA a 20 ns spike gave
; none at 708 positions, and a 40 ns spike gave wrong bytes, a wrong ACK
; or a held line at 22 of 694. Measured 2026-12-22; see note 16 of
; docs/flexibility-probe.md.
.pin SDA 8
.pin SCL 9
.cfg SHIFT 0
.cfg JMPPIN 9
.cfg CLKDIV 1
.cfg START 58

; ---- page 0: acknowledge a byte, then receive the next one
back:  JMP  PIN, st2            ; from page 1 with SCL high: a START was seen there
wack:  SETP DIR SCL, 1 [8]      ; from page 1 with SCL low: hold it, a byte to acknowledge
       SETP DIR SDA, 1          ; ACK
       PUSH                     ; to the host; waits here, SCL held, while the RX FIFO is full
       MOV  OSR, NULL           ; addressed for a write: what follows is data
       SETP DIR SCL, 0
       WAIT PIN SCL, 1
       WAIT PIN SCL, 0 [14]
       SETP DIR SDA, 0
       JMP  byte
       NOP                      ; not used
cond:  SET  Y, 3
       JMP  X!=Y, pre           ; SDA was low and rose: a STOP
       MOV  OSR, ~NULL          ; SDA fell: a START, the address byte comes next
st2:   WAIT PIN SCL, 0
pre:   MOV  ISR, NULL
byte:  WAIT PIN SCL, 1
       IN   PIN SDA, 2          ; SCL and SDA of one clock: 2 + the first bit
       MOV  X, ISR
poll:  MOV  ISR, NULL
       IN   PIN SDA, 2
       MOV  Y, ISR
       JMP  X!=Y, moved
       JMP  poll
moved: JMP  PIN, cond           ; SCL still high, so SDA moved: a START or a STOP
       MOV  ISR, X              ; SCL fell: that was the first bit of a byte
       SET  X, 6
bit:   WAIT PIN SCL, 1
       IN   PIN SDA, 1
       WAIT PIN SCL, 0
       JMP  X--, bit
       MOV  X, OSR              ; word 31: a whole byte runs on into page 1
; ---- page 1: the address, the read side, and waiting for a START
done:  JMP  !X, tail            ; a data byte: page 0 acknowledges it
       MOV  X, ~ISR             ; address
       SET  Y, 123              ; address, write
       JMP  X!=Y, nw
       JMP  tail                ; our address, write: page 0 acknowledges it
nw:    SET  Y, 122              ; address, read
       JMP  X!=Y, idle [7]      ; not our address
       SETP DIR SDA, 1          ; our address, read: ACK
       PUSH NOBLOCK             ; the host sees the address byte; ISR is 0 again
       WAIT PIN SCL, 1
rbyte: WAIT PIN SCL, 0 [14]
       SETP DIR SCL, 1          ; hold SCL low until the host has a byte
       SETP DIR SDA, 0          ; the ACK of the address ends here, before the wait for the host
       PULL
       MOV  OSR, ~OSR           ; a 1 releases SDA, a 0 pulls it low
       SET  X, 8
       JMP  first
rbit:  WAIT PIN SCL, 0 [14]
first: OUT  DIR SDA, 1 [15]     ; eight bits; the ninth time OSR is empty and SDA is released
       NOP  [13]
       SETP DIR SCL, 0
       WAIT PIN SCL, 1
       JMP  X--, rbit
       IN   PIN SDA, 1          ; ninth clock: the controller's ACK
       MOV  X, ISR
       JMP  !X, rbyte           ; NACK: OSR is 0, so the next two words only release
init:  OUT  PIN SDA, 2          ; both levels 0 (OSR is 0 after CLR as well)
       OUT  DIR SDA, 2          ; both released
idle:  WAIT PIN SDA, 1
       WAIT PIN SDA, 0
       JMP  !PIN, idle          ; SDA fell with SCL low: that was data
tail:  MOV  OSR, ~NULL          ; word 63, on to word 0; page 0 clears OSR again for data
