; Low-speed USB packet transmitter: sends a packet on D+ and D-, with the
; NRZI coding, the bit stuffing and the end of packet done in the engine.
; Written by Claude; see docs/ai-use.md.
;
; What it does not do: the CRC5 or CRC16, which are the host's (the engine
; has no XOR), and anything above one packet. An answer on a USB bus is due
; 7.5 bit times after the packet before it, 248 clocks, and the host port
; needs 196 clocks for one byte, so the host cannot read a packet and then
; answer it in time: this is a transmitter of packets, not a USB device or
; host. programs/usb_rx.s is the listener.
;
; For the host. A packet is its bytes from the SYNC, 0x80, to the last CRC
; byte, each byte's bit 0 first, as USB sends them. Pack the bits seven to
; a byte, the first in bit 0, with a 1 above the last bit of the byte and
; zeros above that: seven bits b fill a byte as 1bbbbbbb, two as 000001bb.
; Then push 0x00, which ends the packet. A data packet with 8 bytes is 15
; bytes with its 0x00 and fits the TX FIFO. The program pushes nothing
; back.
; The bytes have to be there in time: a byte lasts 231 clocks or more on
; the line and the host port needs 196 to push one, so push a packet's
; bytes back to back, or with RUN = 0. When the TX FIFO is empty inside a
; packet, the program ends the packet there with a proper end of packet,
; as if the 0x00 had come; the receiver then sees a wrong CRC. Bytes that
; come later are taken as a new packet, except a 0x00 alone, which is
; skipped.
;
; A bit is 33 ticks, and CLKDIV is 1: 1.515 Mbit/s, 1.0 % above the
; 1.5 Mbit/s of low speed, which allows 1.5 %. Both lines change in the
; same clock, by an OUT of two bits to the two pads, at tick 30 of a bit.
; A 1 leaves the lines as they are and a 0 swaps them: JMP PIN reads D+
; back from its pad to know which way. Y is the number of 1s that may
; still follow before a stuffed 0. The end of a packet is both lines low
; for two bit times, then J (D+ low, D- high) for one, then both pads let
; go. Before a packet the pads drive J for one bit time.
;
; OUT is the only way to put two pads in one clock, and it takes its bits
; from OSR, where the packet's bits are: so the bits wait in ISR meanwhile,
; and a bit is taken from OSR by a turn through ISR as well.
.pin DP 8
.pin DM 9
.cfg SHIFT 3
.cfg JMPPIN 8
.cfg CLKDIV 1
.cfg START 9

; ---- page 0, entered from word 63: the end of a packet
       MOV  OSR, NULL          ; tick 29 of the last bit
       OUT  PIN DP, 2 [15]     ; tick 30: both lines low for two bit times
       NOP  [15]
       NOP  [15]
       NOP  [15]
       SET  X, 2               ; tick 28 of the second
       MOV  OSR, X
       OUT  PIN DP, 2 [15]     ; tick 30: J for one bit time
       NOP  [15]
start: MOV  OSR, NULL          ; tick 29
       OUT  DIR DP, 2          ; tick 30: both pads let go
next:  PULL                    ; the first byte of a packet
       MOV  X, OSR
       JMP  !X, next           ; a 0x00 alone is nothing
       JMP  go
       NOP                     ; words 15 to 23 are never executed
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
go:    MOV  ISR, OSR           ; word 24
       SET  X, 2
       MOV  OSR, X
       OUT  PIN DP, 2          ; the levels of J, before the pads drive
       MOV  OSR, ~NULL
       OUT  DIR DP, 2          ; both pads drive, in one clock
       MOV  OSR, ISR
       SET  Y, 5               ; word 31, and on into page 1
; ---- page 1: one bit every 33 ticks
bit:   MOV  X, OSR             ; tick 0
       JMP  X--, t
t:     JMP  !X, fresh          ; only the mark bit is left: the byte is used up
       NOP  [1]
       JMP  wait
fresh: PULL NOBLOCK            ; X is 0: an empty FIFO reads as the 0x00
       MOV  X, OSR
       JMP  !X, eop
wait:  MOV  ISR, ::OSR         ; tick 6
       IN   NULL, 7
       MOV  X, ISR             ; X is the bit
       MOV  ISR, OSR           ; tick 9: OSR one bit on, through ISR
       IN   NULL, 1
       MOV  OSR, ISR
       JMP  !X, zero [13]      ; ticks 12 to 25
       JMP  Y--, bit [6]       ; a 1: the lines stay
       NOP  [15]               ; it was the sixth 1: the lines stay for this
       NOP  [9]                ; bit, and a 0 is stuffed after it
zero:  SET  Y, 5               ; tick 26
       JMP  PIN, toj
       SET  X, 1               ; tick 28
       MOV  OSR, X
       OUT  PIN DP, 2          ; tick 30: K, D+ high and D- low
       MOV  OSR, ISR
       JMP  bit
toj:   SET  X, 2               ; tick 28
       MOV  OSR, X
       OUT  PIN DP, 2          ; tick 30: J, D+ low and D- high
       MOV  OSR, ISR
       JMP  bit
eop:   NOP  [15]               ; ticks 6 to 21
       NOP  [6]                ; ticks 22 to 28, word 63, and on into word 0
