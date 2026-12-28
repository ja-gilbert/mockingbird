; CAN listener: reads every bit of every frame on a CAN bus and gives the
; bits to the host as they are, stuff bits and all. It drives no pad, so it
; does not acknowledge. Written by Claude; see docs/ai-use.md.
; programs/can_tx.s is the transmitter. Same CLKDIV: a bit is 25 ticks,
; 1 Mbit/s at CLKDIV 2.
;
; For the host. Each byte popped is eight bits of the bus, the first in bit
; 7, beginning with the start bit of a frame. 0xFF ends a frame. The bits
; after the last whole byte, seven at most, are not pushed: all of them
; were recessive, so the host reads them as 1s. The host takes out the
; stuff bits and checks the CRC; mockingbird/can.py does both. A full RX
; FIFO drops bytes and sets RX_OVF.
;
; The program syncs on every edge from recessive to dominant, as a CAN
; node does: after a recessive bit it looks for that edge seven times, 2
; ticks apart, around the place where the bit ends, and takes the next bit
; 13 ticks after the look that saw it. Measured with frames that have the
; longest runs of equal bits, at every alignment: it reads a sender whose
; bit is 49 to 51 clocks at CLKDIV 2, 98 to 102 at CLKDIV 4 and 195 to 204
; at CLKDIV 8, 2 % either way.
;
; The end of a frame is eight recessive bits in a row, which no frame has
; inside. PUSH clears ISR, so the byte is copied to OSR and back: ISR
; always holds the last eight bits, and MOV X, ~ISR is 0 when all are 1.
; After a start or a CLR the program first waits for a free bus, 92 looks
; over 11 bit times, so that it does not begin in the middle of a frame.
.pin RX 1
.cfg SHIFT 0               ; IN to the left: the first bit ends up highest
.cfg JMPPIN 1
.cfg CLKDIV 2

begin: SET  X, 91              ; a free bus: 92 looks, 3 ticks apart
look:  JMP  PIN, high
       JMP  begin
high:  JMP  X--, look [1]
       JMP  start
rec:   MOV  X, ~ISR            ; recessive: were the last eight?
       JMP  !X, eof
       SET  X, 6 [1]
poll:  JMP  !PIN, edge         ; seven looks for the edge
       JMP  X--, poll
pack:  JMP  Y--, more          ; no edge: the next bit is recessive too
       MOV  OSR, ISR           ; eight bits are in
       PUSH NOBLOCK
       MOV  ISR, OSR
       SET  Y, 7
samp:  IN   PIN RX, 1          ; the bit
       JMP  PIN, rec
       NOP  [15]               ; dominant: the next bit 25 ticks after this one
       JMP  pack [1]
more:  NOP  [2]
       JMP  samp
eof:   PUSH NOBLOCK            ; ISR is 0xFF: the frame is over
start: SET  Y, 8               ; pack runs once before the first bit
       WAIT PIN RX, 0          ; the start bit
edge:  NOP  [5]                ; an edge: read the bit 13 ticks after the look
       JMP  pack
