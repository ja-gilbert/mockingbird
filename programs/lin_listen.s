; LIN listener: it waits for the header of one frame and reads the frame's
; response, whoever sends it. The subscribing side of a LIN slave, and a
; master's way to read what a slave answers. Written by Claude; see
; docs/ai-use.md.
;
; One pin, RX, from a LIN transceiver. Same CLKDIV as the UART programs:
; 8 ticks a bit, 19172 baud at CLKDIV 326.
;
; For the host. For every frame push the protected identifier to listen
; for and the number of bytes of its response less one, the checksum
; counted; a frame's length belongs to its identifier. The program waits
; for a break, a line low for 83 ticks, 10.4 bit times, or more, reads
; the sync byte, which it does not check, and the identifier. If that is not the
; one it holds, it waits for the next break. If it is, it pushes the
; bytes that follow, that many, and takes the next pair from the FIFO.
; Checking the checksum is the host's.
;
; The PUSH does not wait, since the bus does not: a host that does not
; pop loses bytes, with RX_OVF set. A response that never comes, or is
; shorter, leaves the program waiting for a start bit, and it takes the
; next break for a byte: the host clears the engine when a frame does not
; arrive in its time. Each bit is read 3 to 4 ticks after it began, as in
; uart_rx.s: a sender may be 3.7 % faster or 4.6 % slower than the chip
; with its bytes back to back. A bus that is low when the program starts
; is waited out and not taken for a break.
.pin RX 1
.cfg SHIFT 3               ; IN_RIGHT: bit 0 first
.cfg JMPPIN 1
.cfg CLKDIV 326

init:  WAIT PIN RX, 1          ; a bus that is low at the start is no break
next:  PULL                    ; the identifier to listen for
       MOV  Y, OSR
       PULL                    ; the number of bytes less one: kept in OSR
low:   WAIT PIN RX, 0          ; a falling edge
       SET  X, 20              ; 21 looks, 4 ticks apart
brk:   JMP  PIN, low           ; high again: that was a byte
       JMP  X--, brk [2]
       WAIT PIN RX, 1          ; a break: its end
       WAIT PIN RX, 0          ; the sync byte's start bit
       SET  X, 7 [9]
sync:  IN   PIN RX, 1
       JMP  X--, sync [6]
       WAIT PIN RX, 1          ; its stop bit
       WAIT PIN RX, 0          ; the identifier's start bit
       SET  X, 7 [9]
id:    IN   PIN RX, 1
       JMP  X--, id [6]
       MOV  X, ISR
       JMP  X!=Y, low          ; another frame
       MOV  Y, OSR             ; tick 77 of the identifier
byte:  WAIT PIN RX, 0          ; a start bit, tick 0
       SET  X, 7 [9]
data:  IN   PIN RX, 1          ; tick 11, then every 8
       JMP  X--, data [6]      ; to tick 74
       PUSH NOBLOCK
       JMP  Y--, byte          ; the WAIT again at tick 77, in the stop bit
       JMP  next
