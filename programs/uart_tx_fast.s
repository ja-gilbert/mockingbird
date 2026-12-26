; UART TX, 8N1, LSB first, 9 ticks per bit.
; 50 MHz: CLKDIV 6 for 921600 baud, 12 for 460800 baud.
; 54 or 108 clocks per bit, approximately 0.47% fast.
; Back-to-back frames take 90 ticks each.
.pin TX 0
.cfg SHIFT 1               ; OUT_RIGHT
.cfg CLKDIV 6

init:  SETP PIN TX, 1          ; idle high (outputs reset to 0)
loop:  PULL                    ; block for a byte; line stays high
       SETP PIN TX, 0 [7]      ; start bit, 8 ticks
       SET  X, 7               ; 9th tick of start bit
bit:   OUT  PIN TX, 1          ; data bit
       JMP  X--, bit [7]       ; 9 ticks per bit, eight bits
       SETP PIN TX, 1 [6]      ; stop bit, 7 ticks
       JMP  loop               ; +1, PULL +1 = 9 ticks of stop
