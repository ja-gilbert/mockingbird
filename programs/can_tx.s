; CAN transmitter: sends a frame onto a CAN bus through a transceiver, with
; the start bit and the bit stuffing done in the engine. It waits for a
; free bus, checks every recessive bit it sends against the bus, so it
; loses an arbitration the way a CAN node does, and reads the ACK slot.
; Written by Claude; see docs/ai-use.md.
;
; What it does not do: the CRC, which is the host's (the engine has no
; XOR). It sends no error frame, does not check its dominant bits, does not
; acknowledge the frames of others and does not send a frame again by
; itself. programs/can_rx.s is the listener.
;
; For the host. A frame is every bit from the first identifier bit to the
; last CRC bit, unstuffed, and after them the CRC delimiter, a 1. Pack them
; seven to a byte, the first bit on the bus in bit 7, with a 1 below the
; last bit of the byte and zeros below that: seven bits b fill a byte as
; bbbbbbb1, three as bbb10000. Then push 0x00, which ends the frame. The
; engine knows nothing of the fields, so a remote frame or one with a
; 29-bit identifier is only other bits. A frame with 8 data bytes is 15
; bytes with its 0x00 and fits the TX FIFO. For each frame the program
; pushes one byte back: 0x00 acknowledged, 0x80 sent and not acknowledged,
; 0x01 given up, because a recessive bit read dominant: the arbitration was
; lost, or there was an error on the bus. The rest of that frame is dropped
; and the host sends it again.
; The bytes of a frame have to be there in time. At 1 Mbit/s a byte lasts
; 350 clocks or more on the bus and the host port needs 196 to push one, so
; push a frame's bytes back to back, or with RUN = 0. The program never
; holds the bus: when the TX FIFO is empty inside a frame, it ends the
; frame there, as if the 0x00 had come, lets the bus go and pushes what it
; reads where the ACK slot would be. The other nodes see an error. Bytes
; that come later are taken as a new frame, except a 0x00 alone, which is
; skipped.
;
; A bit is 25 ticks: 1 Mbit/s at CLKDIV 2, 500 kbit/s at 4, 250 at 8, 125
; at 16. Ticks are counted from the OUT or SETP that starts a bit. At tick
; 18, 72 % into the bit, a recessive bit has to read recessive. The bus is
; free after 92 looks 3 ticks apart that all read recessive, 11 bit times,
; and the start bit follows the last look by 3 ticks.
;
; Stuffing: Y is the number of equal bits that may still follow. Before a
; bit goes out, JMP PIN reads the level of the bit before it from the bus.
; The same level counts Y down, another level sets it to 4. At 0 the
; program sends the other level for one bit time without taking a bit from
; OSR. The branch on the next bit is the one of uart_tx_parity.s.
;
; TX is a bidirectional pad, so that nothing drives the transceiver before
; the program starts: its input then needs a pull-up, which transceivers
; have. RX is the transceiver's output.
.pin TX 8
.pin RX 1
.cfg SHIFT 2               ; OUT to the left, IN to the right
.cfg JMPPIN 1              ; JMP PIN looks at the bus
.cfg CLKDIV 2
.cfg START 20

; ---- page 0: the ends of a frame, and the wait for a free bus
out:   JMP  !X, tail           ; from word 63. X is 0: the frame is out
lost:  PULL                    ; X is 1: a recessive bit read dominant. Drop the
       MOV  X, OSR             ; rest of the frame, up to the 0x00 that ends it
       JMP  !X, rep
       JMP  lost
rep:   SET  X, 1
       MOV  ISR, X             ; result 0x01
       JMP  push
tail:  SETP PIN TX, 1 [15]     ; in the CRC delimiter: on to the ACK slot
       NOP  [15]
       IN   PIN RX, 1          ; the ACK slot at tick 17: 0x00 acked, 0x80 not
push:  PUSH NOBLOCK
       JMP  next
       NOP                     ; words 13 to 19 are never executed: they fill
       NOP                     ; the page: the bit loop has to start at word 32
       NOP
       NOP
       NOP
       NOP
       NOP
start: SETP PIN TX, 1          ; recessive, then drive the pad
       SETP DIR TX, 1
next:  PULL                    ; the first byte of a frame
       MOV  X, OSR
       JMP  !X, next           ; a 0x00 with no frame before it: skip it
       SET  Y, 4               ; the start bit begins a run of dominant bits
       MOV  ISR, NULL          ; and is not checked
idle:  SET  X, 91              ; 92 looks, 3 ticks apart
poll:  JMP  PIN, hi
       JMP  idle               ; dominant: somebody is sending, count again
hi:    JMP  X--, poll [1]
       SETP PIN TX, 0 [1]      ; word 31: the start bit

; ---- page 1: one bit every 25 ticks
post:  MOV  X, ::OSR           ; tick 2: 1 when only the mark bit is left
       JMP  X--, t
t:     JMP  !X, fresh
       NOP  [1]
       JMP  wait
fresh: PULL NOBLOCK            ; tick 5. X is 0: an empty FIFO ends the frame
       MOV  X, OSR
       JMP  !X, exit           ; 0x00 ends the frame
wait:  MOV  X, ISR             ; tick 8: the bit on the bus, 0 for a stuff bit
       MOV  ISR, OSR
       IN   NULL, 7 [6]        ; ISR: the bit that comes next
       JMP  !X, na             ; tick 17: a dominant bit is not checked
       JMP  PIN, nb            ; tick 18: a recessive bit has to read recessive
       JMP  exit               ; it read dominant
na:    NOP
nb:    MOV  X, ISR             ; tick 19
dec:   JMP  !Y, stuff          ; tick 20: five equal bits are on the bus
       JMP  PIN, p1            ; the level of the bit that is on the bus
       JMP  !X, same           ; a 0 after a 0
chg:   SET  Y, 4 [1]           ; another level: four more of it may follow
send:  OUT  PIN TX, 1          ; tick 0 of the next bit
       JMP  post
p1:    JMP  !X, chg            ; a 0 after a 1
same:  JMP  Y--, send [1]      ; the same level again: one fewer may follow
stuff: MOV  ISR, NULL          ; a stuff bit is not checked
       SET  Y, 4
       JMP  PIN, s1 [1]
       SETP PIN TX, 1          ; tick 0: after five 0s a 1
       JMP  post
s1:    SETP PIN TX, 0          ; tick 0: after five 1s a 0
       JMP  post
exit:  MOV  ISR, NULL          ; word 63, on to word 0
