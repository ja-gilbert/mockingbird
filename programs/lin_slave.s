; LIN slave that publishes: it waits for the header of one frame and sends
; the frame's response, the data bytes and the checksum. With
; uart_tx_frames.s as the master and lin_listen.s this is both ends of a
; LIN bus. Written by Claude; see docs/ai-use.md.
;
; Two pins, TX and RX, to a LIN transceiver. Same CLKDIV as the UART
; programs: 8 ticks a bit, 19172 baud at CLKDIV 326, where LIN's fastest
; rate is 19200.
;
; For the host. For every response push the protected identifier that the
; program is to answer, the number of bytes less one, and the bytes: the
; data and then the checksum, which is the host's to compute. The program
; takes the identifier and waits for a break, a line low for 83 ticks,
; 10.4 bit times, or more. It reads the two bytes after it, the sync
; byte, which it does not check, and the identifier. If that is not the
; one it holds, it waits for the next break. If it is, it sends the
; bytes, the first start bit 2 bit times after the identifier's stop bit
; began, and takes the next identifier from the FIFO. The bytes of a
; response have to be in the FIFO when the header comes: a byte that is
; late makes a gap in the response.
;
; The program does not measure the sync byte: the bit rate is CLKDIV's,
; as in a slave with a crystal, and the master's may be 4.6 % faster or
; slower. It does not listen while it sends, so a
; second slave that answers the same header is not seen. TX is low, the
; bus held, from the chip's reset until the program starts; a transceiver
; with a time limit on TXD lets the bus go after it. A bus that is low
; when the program starts is waited out and not taken for a break.
.pin TX 0
.pin RX 1
.cfg SHIFT 3               ; OUT_RIGHT, IN_RIGHT: bit 0 first both ways
.cfg JMPPIN 1
.cfg CLKDIV 326

init:  SETP PIN TX, 1          ; the bus let go
       WAIT PIN RX, 1          ; a bus that is low at the start is no break
next:  PULL                    ; the identifier to answer
       MOV  Y, OSR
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
       WAIT PIN RX, 0          ; the identifier's start bit, tick 0
       SET  X, 7 [9]
id:    IN   PIN RX, 1          ; tick 11, then every 8
       JMP  X--, id [6]        ; to tick 74
       MOV  X, ISR
       JMP  X!=Y, low          ; tick 76: another slave's frame
       PULL                    ; the number of bytes less one
       MOV  Y, OSR [8]         ; ticks 78 to 86
byte:  PULL
       SETP PIN TX, 0 [6]      ; tick 88: start bit, 7 ticks
       SET  X, 7
bit:   OUT  PIN TX, 1
       JMP  X--, bit [6]
       SETP PIN TX, 1 [5]      ; stop bit, 6 ticks
       JMP  Y--, byte          ; and 2 more with the PULL
       JMP  next
