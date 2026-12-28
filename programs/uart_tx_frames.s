; UART transmitter for buses that send frames: 8 data bits, bit 0 first, no
; parity, two stop bits, with a break of any length and a driver-enable pin.
; Three protocols use it as it is, each at its own CLKDIV: DMX512, Modbus RTU
; on RS-485, and the frames of a LIN master.
; Written by Claude; see docs/ai-use.md.
;
; What it does not do: any checksum (the CRC of Modbus and the checksum and
; the identifier's parity bits of LIN are the host's; mockingbird/framed.py
; has them), and receiving: programs/uart_rx.s takes the bytes of an answer
; but does not see a break.
;
; For the host. Push a count, 1 to 255, and then that many bytes: they go
; out one after the other, each with a start bit and two stop bits, and the
; driver-enable pin goes high one bit time before the first start bit and
; stays high. A count of 0 is a command, with one more byte: 0 lets the
; driver-enable pin go low, and L, 1 to 255, sends a break, the line low for
; L + 1 bit times and one tick, then high for 3.5 bit times before the next
; start bit. So a DMX512 frame with all 512 slots is 0, 24, then 255 and 255
; bytes, 255 and 255 bytes, 3 and 3 bytes, the start code first; a Modbus
; frame is its length, its bytes with the CRC, then 0, 0.
; The program blocks for every byte with the line high and the driver on: a
; host that is late leaves a gap between two bytes, which DMX512 and LIN
; allow and Modbus does not beyond 1.5 bytes. The host port pushes a byte in
; 196 clocks and a byte is 88 ticks on the line, so from CLKDIV 3 up the host
; keeps ahead.
;
; A bit is 8 ticks. CLKDIV = clock / (8 * baud): 25 for the 250 kbaud of
; DMX512, exact; 54 for 115200 baud; 326 for the 19200 baud of LIN; 651 for
; 9600 baud. The driver-enable pin goes low 22 ticks after the last byte's
; stop bits began, when the command for it is in the FIFO by then.
.pin TX 0
.pin DE 1
.cfg SHIFT 1               ; OUT to the right: bit 0 goes out first
.cfg CLKDIV 25

init:  SETP PIN TX, 1          ; the line idles high
       SETP PIN DE, 0
idle:  PULL                    ; a count
       MOV  Y, OSR
       JMP  !Y, cmd
       SETP PIN DE, 1 [5]      ; the driver on, a bit time before the start bit
next:  JMP  Y--, send
       JMP  idle               ; the bytes are out, and the driver stays on
send:  PULL                    ; blocks with the line high
       SETP PIN TX, 0 [6]      ; the start bit
       SET  X, 7
bit:   OUT  PIN TX, 1
       JMP  X--, bit [6]
       SETP PIN TX, 1 [12]     ; two stop bits, with the 3 ticks that follow
       JMP  next
cmd:   PULL                    ; 0: the driver off. L: a break
       MOV  X, OSR
       JMP  !X, off
       SETP PIN DE, 1 [7]
       SETP PIN TX, 0          ; low for 1 + 8 * (L + 1) ticks
low:   JMP  X--, low [7]
       SETP PIN TX, 1 [15]     ; high for 28 ticks before the next start bit
       JMP  idle
off:   SETP PIN DE, 0
       JMP  idle
