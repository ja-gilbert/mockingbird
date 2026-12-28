; UART transmitter with a parity bit that the engine works out itself: 8E1,
; LSB first, 8 ticks per bit. Written by Claude; see docs/ai-use.md.
; CLKDIV = clock / (8 * baud): 50 MHz at 115200 baud -> 54
;
; The host pushes the data byte and nothing else. Every frame is 11 bits of
; exactly 8 ticks: start, 8 data bits, even parity, stop. With bytes waiting
; the frames follow back to back; otherwise the line idles high.
; For odd parity (8O1) swap the levels of the two SETPs marked "parity".
;
; How the engine tests a data bit without a test instruction: MOV ISR, OSR
; copies what is left of the byte, IN NULL, 7 shifts it left by seven so that
; only the bit that goes out next is left, and MOV X, ISR / JMP !X branch on
; it. A JMP takes one tick whether it jumps or not, so a 0 and a 1 take the
; same time. The bit loop is here twice: the engine is in the first copy while
; the ones sent so far are even in number and in the second while they are
; odd, and after eight bits the copy it is in says which parity bit to send.
; The test costs four words and four ticks for a bit, in each copy.
;
; The program writes TX and no other pin, and reads none. It uses X, Y and
; ISR, so it cannot receive as well.
.pin TX 0
.cfg SHIFT 1               ; OUT_RIGHT: LSB first to the pin. IN shifts left
.cfg CLKDIV 54

init:  SETP PIN TX, 1          ; idle high (outputs reset to 0)
next:  PULL                    ; block for a byte; the line stays high
       SETP PIN TX, 0 [3]      ; start bit: 4 ticks here, SET, and 3 to the OUT
       SET  Y, 7
even:  MOV  ISR, OSR           ; the ones so far are even in number
       IN   NULL, 7
       MOV  X, ISR             ; X is 0 when the next bit is 0
       OUT  PIN TX, 1          ; the data bit
       JMP  !X, toeven         ; a 0: still even
toodd: JMP  Y--, odd [2]       ; 8 ticks from OUT to OUT
       NOP  [2]
       SETP PIN TX, 1 [6]      ; parity: 1 after an odd number of ones
       JMP  stop
odd:   MOV  ISR, OSR           ; the ones so far are odd in number
       IN   NULL, 7
       MOV  X, ISR
       OUT  PIN TX, 1
       JMP  !X, toodd          ; a 0: still odd
toeven: JMP Y--, even [2]
       NOP  [2]
       SETP PIN TX, 0 [7]      ; parity: 0 after an even number of ones
stop:  SETP PIN TX, 1 [5]      ; stop bit, 6 ticks
       JMP  next               ; +1, PULL +1 = 8 ticks of stop
