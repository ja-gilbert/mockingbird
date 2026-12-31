; PS/2 host-to-device: sends a byte to a keyboard or a mouse, with the parity
; bit worked out in the engine. Written by Claude; see docs/ai-use.md.
;
; For the host: push the byte. The program asks the device for its clock,
; sends the byte and pushes one byte back: 0x00 when the device acknowledged,
; 0x01 when it did not. The PUSH waits for room, so pop one result for each
; byte sent.
;
; Both wires are open drain on two bidirectional pads: the level is 0 and the
; direction bit pulls the wire low. The program holds CLK low for 115 ticks
; (the request has to be at least 100 us), pulls DAT low, which is the start
; bit, and lets CLK go. The device then clocks. After each falling edge the
; program puts the next bit on DAT, one to two ticks after the edge, the
; parity bit two to three; the device takes it at the rising edge. (Over
; CLKDIV 312 the first bit can come later: the last paragraph.) After the
; parity bit it lets DAT go (the stop bit) and reads the acknowledge after
; the eleventh falling edge.
;
; Parity without an XOR: JMP PIN reads DAT back through the pad after each
; rising edge, and X is inverted for every 1, so X is 0 after an even number
; of ones, where odd parity sends a 1.
;
; The program waits for the device's clock and has no timeout: with no
; device, or one that stops clocking, it stays where it is, holding DAT if a
; 0 was on it, until a CLR. After a CLR it lets both wires go.
;
; With a receiver on the same wires (ps2_rx.s or ps2_rx_parity.s on another
; engine): it passes over the request, CLK low with DAT high, and reads the
; byte sent as a frame. ps2_rx.s pushes it. ps2_rx_parity.s drops it at the
; acknowledge, a 0 where the stop bit is, and then waits for an idle line:
; an answer that begins within 1.2 ms after the acknowledge is lost. Either
; can also lose its place. This program moves DAT one to two ticks after CLK
; falls, where the receiver looks for the start bit, and a 1 for bit 0 is no
; start bit to it. Where the receiver looks, ps2_rx.s can also keep its place
; and push a wrong byte: fa for f4. So CLR the receiver after each byte sent,
; before the device answers, and take no byte of it from before the CLR.
;
; A tick of 1 us at CLKDIV 50. Measured: CLKDIV 44 to 361 work. Below, the
; request is shorter than 100 us. Above, the first bit is late for a device
; that starts to clock 100 us after the request: the program lets CLK rise
; for 16 ticks before it looks at it, and puts the bit on DAT 18 ticks after
; it let CLK go. For that device the first bit comes one to two ticks after
; its edge up to CLKDIV 312 only. Over that the edge is there before the
; program looks for it, and the bit comes up to 2.9 ticks after it at 330
; and up to 4.2 at 361, which is still before the rising edge.
.pin CLK 8                 ; uio pads: the same index reads the wire
.pin DAT 9
.cfg SHIFT 1               ; OUT_RIGHT: LSB first
.cfg JMPPIN 9              ; JMP PIN looks at DAT
.cfg CLKDIV 50

init:  SETP DIR CLK, 0         ; let both wires go, also after a CLR
       SETP DIR DAT, 0
       SETP PIN CLK, 0         ; open drain: the level stays 0
       SETP PIN DAT, 0
next:  PULL                    ; block for a byte with both wires free
       MOV  OSR, ~OSR          ; a 0 bit pulls DAT low: direction 1
       SETP DIR CLK, 1         ; hold CLK low: the device stops sending
       SET  X, 6
hold:  JMP  X--, hold [15]     ; 7 x 16 ticks; X ends at 0: no ones yet
       SETP DIR DAT, 1         ; request to send, and the start bit
       SETP DIR CLK, 0 [15]    ; let CLK go and give the wire time to rise
       SET  Y, 7
bit:   WAIT PIN CLK, 0         ; falling edges 1..8
       OUT  DIR DAT, 1         ; the next data bit
       WAIT PIN CLK, 1         ; the device takes it here
       JMP  !PIN, zero
       MOV  X, ~X              ; a 1 on DAT: one more one
zero:  JMP  Y--, bit
       WAIT PIN CLK, 0         ; falling edge 9: the parity bit
       JMP  !X, one
       SETP DIR DAT, 1         ; odd number of ones: parity 0
       JMP  stop
one:   SETP DIR DAT, 0         ; even number of ones: parity 1
stop:  WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 10: the stop bit, DAT let go
       SETP DIR DAT, 0
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 11: the device's acknowledge
       IN   PIN DAT, 1         ; 0: acknowledged
       PUSH
       WAIT PIN CLK, 1
       JMP  next
