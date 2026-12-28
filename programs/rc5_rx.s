; RC-5 infrared receiver: the frames of a Philips remote control, read
; from the output of a receiver module.
; Written by Claude; see docs/ai-use.md.
;
; On the line: a receiver module's output is high, and low while it sees
; a burst of the 36 kHz carrier. A frame is 14 bits of 1.778 ms: two
; start bits, both 1; the toggle bit, which changes each time a key is
; pressed again; five bits of address and six of command, top bit first.
; A 1 is a pause and then a burst, a 0 a burst and then a pause, so there
; is an edge in the middle of every bit: a fall for a 1, a rise for a 0.
; A held key repeats its frame every 113.8 ms.
;
; For the host. Two bytes for a frame (mockingbird/irp.py reads them).
; They are the line's levels after each bit's edge, so every bit is
; inverted. The first byte is the two start bits, the toggle bit and the
; address. The second has the command in its low six bits under two 1s.
; Those two 1s were put in before the six bits came, so where they
; stand says how many bits came: in a frame cut short they stand lower,
; and a burst of noise gives one byte and no second. A full RX FIFO
; drops the byte and sets RX_OVF.
;
; A tick is 111.12 us with CLKDIV 5556 and a bit is 16 ticks: 1.778 ms.
; The first edge on an idle line is the fall in the middle of the first
; start bit. From there the program finds the middle of every bit by its
; edge, so it follows a remote control that is faster or slower and a
; module that makes its bursts longer or shorter; the tests have the
; measured limits. The frame is over when no burst has come 23 ticks
; after its last edge; the second byte is pushed 3.0 to 3.2 ms after
; that edge.
;
; How it waits for an edge with a time limit: as manchester_rx.s does,
; two JMPs in a loop, one on the pin and one that counts X down.
;
; Ticks, counted from the tick at which an edge was seen: the level is
; read at tick 1; the first half of the next bit is looked at at tick 11,
; where the line says which edge comes next; and the wait for that edge
; runs from tick 13 to tick 23.
;
; What it does not do: it does not check the start bits, and it does not
; tell a repeated frame from a new one; the host does, by the toggle bit.
; RC-6 and Sony's SIRC are other codes.
.pin RX 1
.cfg SHIFT 0               ; top bit first
.cfg JMPPIN 1
.cfg CLKDIV 5556

start: SET  Y, 7
       WAIT PIN RX, 1          ; an idle line
       WAIT PIN RX, 0          ; the middle of the first start bit, tick 0
got:   IN   PIN RX, 1 [4]      ; tick 1: the line after the edge
       JMP  Y--, same          ; tick 6
       PUSH NOBLOCK            ; eight bits: to the host
       SET  X, 3
       MOV  ISR, X             ; two 1s under the bits to come
       SET  Y, 127             ; the rest goes when the frame is over
next:  JMP  PIN, high          ; tick 11: the first half of the next bit
       SET  X, 5               ; low, a burst: a 0, wait for the rise
rise:  JMP  PIN, got           ; ticks 13, 15 .. 23
       JMP  X--, rise
       JMP  end                ; a burst that long is no frame
high:  SET  X, 5               ; high: a 1, wait for the fall
fall:  JMP  !PIN, got
       JMP  X--, fall
end:   PUSH NOBLOCK            ; no burst: the frame is over
       JMP  start
same:  JMP  next [3]           ; ticks 7 to 10
