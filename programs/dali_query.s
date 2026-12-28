; DALI controller: sends a forward frame and reads the answer of a
; control gear, the backward frame. 1200 baud Manchester.
; Written by Claude; see docs/ai-use.md.
;
; On the bus: idle is high. A 1 is low then high, a 0 high then low, each
; half 416.67 us. A forward frame is a start bit, a 1, and sixteen bits,
; an address byte and a command byte, top bit first. A control gear that
; answers sends a start bit and eight bits the same way, beginning 2.92
; to 9.17 ms after the forward frame's two stop bits, which is 4.58 to
; 10.83 ms after its last bit.
;
; For the host. Push two bytes for a frame (mockingbird/dali.py) and pop
; two for each: the answer and a mark. Mark 0: the first byte is the
; answer. Mark 8: no answer; the first byte is 0. Mark 9: an answer began
; and an edge was missing in the middle of a bit, as when two control
; gears answer at once; the first byte holds the bits read up to there.
; Two control gears that answer the same at the same time read as one.
;
; TX and RX are the levels of the bus on the two sides of an interface
; circuit: TX low pulls the bus low, and RX is the bus, with the chip's
; own frame on it. An interface that inverts needs the levels the other
; way round.
;
; A tick is 52.08 us with CLKDIV 2604 and a half bit is 8 ticks: 416.64
; us. From 7 ticks after the last bit the program looks at RX every 2
; ticks, 127 times. With no answer the next frame's start bit comes 266
; ticks, 13.85 ms, after the last bit, as DALI-2 asks (13.5 to 14.7 ms
; after the last rising edge). An answer is read from its edges, one in
; the middle of every bit, so the control gear's half bit may be 334 to
; 500 us, the range a DALI receiver has to take; the tests have the
; measured limits. At the start the bus is left alone for 242 ticks, 12.6
; ms. After an answer, good or broken, the program waits until the bus has
; been high for 32 ticks, since another control gear may still be
; answering, and then those 242 ticks: the next start bit comes at least
; 247 ticks, 12.9 ms, after the last answer's stop bits, where the
; standard asks for 9.17 ms.
;
; The host has to pop: with the RX FIFO full a byte is dropped and RX_OVF
; is set, and from then on answers and marks no longer pair up.
;
; How the line is coded without an XOR: as in dali_tx.s. OUT puts the
; inverse of the bit on TX, the first half; JMP PIN reads the bus back,
; and the second half is the other level. So RX has to follow TX within
; 4 ticks, 208 us.
;
; The program is two pages. A JMP stays in its page, so the two meet
; where one runs into the other: the look at RX is the last word of page
; 0, and a low bus there runs on into page 1, which reads the answer and
; runs from its last word into word 0. The NOPs fill the pages: the three
; in page 0 are never reached, the twelve in page 1 are run through.
;
; What it does not do: it does not check the times of an answer beyond
; its edges, and a bus that stays low after an answer began holds it until
; the bus rises. It sends no frames of 24 bits, the frames of
; DALI-2 input devices. TX is low from reset until the program starts.
.pin TX 0
.pin RX 1
.cfg SHIFT 0               ; top bit first, both ways
.cfg JMPPIN 1
.cfg CLKDIV 2604

init:  SETP PIN TX, 1 [15]     ; the bus let go, and left alone:
       SET  X, 13
idle:  JMP  X--, idle [15]     ; 242 ticks to the first start bit
frame: PULL                    ; the address byte
       SETP PIN TX, 0 [7]      ; the start bit, a 1: low,
       SETP PIN TX, 1 [3]      ; then high
       SET  X, 1               ; two bytes
       JMP  go
byte:  PULL                    ; the command byte
go:    MOV  OSR, ~OSR          ; the first half of a bit is its inverse
       SET  Y, 7
bit:   OUT  PIN TX, 1 [4]      ; first half, 8 ticks
       JMP  PIN, fall [2]      ; the bus read back: which half comes next
       SETP PIN TX, 1 [1]      ; a 1: low, then high
       JMP  tail
fall:  SETP PIN TX, 0 [2]      ; a 0: high, then low
tail:  JMP  Y--, pad           ; 8 ticks from the SETP to the next OUT,
       JMP  X--, byte          ; through pad or through byte
       NOP  [2]                ; the last half bit of the frame, also 8 ticks
       SETP PIN TX, 1 [3]      ; the end of the last bit
       SET  X, 127             ; 127 looks for an answer
       SET  Y, 8               ; the mark for none
ans:   JMP  X--, look
       PUSH NOBLOCK            ; no answer: a 0,
       MOV  ISR, Y
       PUSH NOBLOCK            ; and the mark
       JMP  frame
pad:   JMP  bit [3]
       NOP                     ; not reached: these three fill the page
       NOP
       NOP
look:  JMP  PIN, ans           ; word 31. High: look again. Low: an answer

start: WAIT PIN RX, 1          ; word 32: the middle of the start bit, tick 0
       SET  Y, 7 [8]
next:  JMP  PIN, high          ; tick 10: the first half of the next bit
       SET  X, 5               ; low: a 1 is coming, wait for the rise
rise:  JMP  PIN, got           ; ticks 12, 14 .. 22
       JMP  X--, rise
       JMP  brk                ; no edge
got:   IN   PIN RX, 1 [6]      ; tick 1: after the edge the bus is the bit
       JMP  Y--, next [1]      ; ticks 8 and 9
       JMP  done               ; eight bits; Y is 0, the mark
high:  SET  X, 5               ; high: a 0 is coming, wait for the fall
fall2: JMP  !PIN, got
       JMP  X--, fall2
brk:   SET  Y, 9               ; the mark for a broken answer
done:  PUSH NOBLOCK            ; the answer,
       MOV  ISR, Y
       PUSH NOBLOCK            ; and the mark
quiet: SET  X, 15              ; now wait for a quiet bus: another control
still: JMP  !PIN, quiet        ; gear may still be answering. High for 16
       JMP  X--, still         ; looks, 32 ticks: longer than in any answer
       NOP                     ; these twelve fill the page: word 63 runs
       NOP                     ; into word 0
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
       NOP
