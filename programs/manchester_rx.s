; Manchester receiver, IEEE 802.3 convention: a 1 is low then high, a 0 is
; high then low; the line idles low. Written by Claude; see docs/ai-use.md.
; Same CLKDIV as manchester_tx.s: a bit is 16 ticks.
;
; A frame has to begin with a 1: the first edge on an idle line is then the
; rise in the middle of that bit. From there the program finds the middle
; of every bit by its edge, so it follows a sender that is faster or slower:
; measured at CLKDIV 5, a half bit of 35 to 60 clocks where its own is 40.
; The level after the edge is the bit itself.
; Bits are pushed eight at a time, least significant first. A frame ends
; when no edge comes for a bit time and a half with the line low: bits left
; over, fewer than eight, are dropped, and the host is not told where a
; frame ended. Measured: 9 ticks of low line between two frames are enough
; (manchester_tx.s leaves 37). A full RX FIFO drops the byte and sets RX_OVF.
;
; How it waits for an edge with a time limit: two JMPs in a loop, one on
; the pin and one that counts X down. A turn of the loop is 2 ticks, so an
; edge is seen up to 2 ticks late. A WAIT could not do that when this was
; written; it can since 2026-12-31 (docs/isa-v1.md, "WAIT with a limit"),
; and this program does not use it.
;
; Ticks, counted from the tick at which an edge was seen: the bit is read
; at tick 1, the first half of the next bit is looked at at tick 12, where
; the line says which edge comes next, and the wait for that edge runs from
; tick 14 to tick 25.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT: LSB first
.cfg JMPPIN 1
.cfg CLKDIV 5

start: SET  Y, 7
       WAIT PIN RX, 1          ; the middle of the first bit, a 1
got:   IN   PIN RX, 1 [7]      ; tick 1: after the edge the line is the bit
       JMP  Y--, same          ; tick 9
       PUSH NOBLOCK            ; eight bits: to the host
       SET  Y, 7
next:  JMP  PIN, high          ; tick 12: the first half of the next bit
       SET  X, 5               ; low: a 1 is coming, wait for the rise
rise:  JMP  PIN, got           ; ticks 14, 16 .. 24
       JMP  X--, rise
       JMP  start              ; no rise: the frame is over
high:  SET  X, 5               ; high: a 0 is coming, wait for the fall
fall:  JMP  !PIN, got
       JMP  X--, fall
       WAIT PIN RX, 0          ; stuck high: not a frame; wait for idle
       JMP  start
same:  JMP  next [1]           ; ticks 10 and 11
