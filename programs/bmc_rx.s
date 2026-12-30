; Biphase mark receiver: the line code of USB Power Delivery and of Qi
; wireless power. The numbers here are USB Power Delivery's, 300 kbit/s.
; Written by Claude; see docs/ai-use.md.
;
; On the line: an edge at the start of every bit, and a second edge in its
; middle for a 1. It idles at either level.
;
; For the host. It pops the line's level in the second half of every bit,
; eight to a byte, bit 0 first, from the first edge on (mockingbird/bmc.py
; turns them into bits: a bit is a 1 where the level is that of the bit
; before). When no edge comes any more, one byte ends the frame: the 0 to 7
; bits left over at its top, below them a 1, and zeros; 0x80 is no bit. The
; edge that a sender puts after its last bit reads as one bit more, or two.
; The first bit's value cannot be told, and a first bit whose first half is
; at the idle line's level shows no edge there and is missed or misread:
; a preamble's first bits do not count. A full RX FIFO drops the byte and
; sets RX_OVF.
;
; A tick is 200 ns with CLKDIV 10 and a bit of 300 kbit/s is 16.7 ticks. The
; program finds every bit by the edge at its start, so it follows a sender
; that is faster or slower; 240 to 340 kbit/s in the tests, where USB Power
; Delivery allows 270 to 330, and with every falling edge 500 ns early or
; late at 300. Two frames need 7.5 us between them; the standard has 25.
;
; For Qi, 2 kbit/s give or take 4 %, CLKDIV is 1650. A bit is 15.2 ticks then
; and the level is read 363 to 429 us after the bit's first edge. One of the
; two Qi receivers in tests/recordings needs it that late: its 1 has its
; second edge up to 350 us after the first, where the middle of a bit is at
; 250, and every packet of it is read with 1620 to 1730. The other's comes
; up to 304 us after, and it is read with 1490 to 1680. So every packet of
; both is read with 1620 to 1680.
;
; Ticks, counted from the tick at which a bit's first edge was seen, up to
; 2 ticks late: the level is read at tick 11 and looked at again at tick
; 12, where it says which edge begins the next bit; the wait for that edge
; runs from tick 14 to tick 24, and with none the frame is over. The byte
; that ends it comes 5.4 to 6.6 us after the last edge.
;
; What it does not do: it does not look for a preamble, check a CRC or find
; the symbols; the host does. A short pulse on an idle line gives a byte.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT: the first bit ends in bit 0
.cfg JMPPIN 1
.cfg CLKDIV 10

start: SET  X, 1
       MOV  ISR, ::X           ; the mark: 0x80
       SET  Y, 8
       JMP  PIN, busy          ; which level does the line idle at?
       WAIT PIN RX, 1          ; low: the first edge is a rise, tick 0
       JMP  got
busy:  WAIT PIN RX, 0          ; high: it is a fall
got:   JMP  Y--, same [1]      ; tick 1: eight bits there?
       PUSH NOBLOCK
       SET  X, 1
       MOV  ISR, ::X           ; the mark again
       SET  Y, 7
       JMP  look [3]
same:  JMP  look [7]           ; ticks 3 to 10
look:  IN   PIN RX, 1          ; tick 11: the second half of the bit
       JMP  PIN, high
       SET  X, 5               ; low: the next bit begins with a rise
rise:  JMP  PIN, got           ; ticks 14, 16 .. 24
       JMP  X--, rise
       JMP  end
high:  SET  X, 5               ; high: with a fall
fall:  JMP  !PIN, got
       JMP  X--, fall
end:   JMP  Y--, rest          ; no edge: the frame is over
       PUSH NOBLOCK            ; eight bits: they go first
       SET  X, 1
       MOV  ISR, ::X
rest:  PUSH NOBLOCK
       JMP  start
