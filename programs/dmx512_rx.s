; DMX512 receiver: one whole frame at a time, from its break to the next.
; 250 kbaud, 8 ticks a bit, the same CLKDIV as uart_tx_frames.s.
; Written by Claude; see docs/ai-use.md.
;
; A frame is a break, the line low for 88 us or more; a mark; then slots,
; each a start bit, eight bits and two stop bits: the start code and up to
; 512 levels. Nothing in the bytes says where a frame begins. Only the
; break does, and a byte to the host cannot carry it. So the program takes
; one frame for every two bytes that the host pushes, and the second of
; them is the mark:
;
;   the host pushes two bytes, any values;
;   the program takes the first, waits for a break, and pushes every slot
;   as it comes;
;   at the next break it takes the second byte and waits for the next two.
;   The status byte then says that the TX FIFO is empty: the frame is over,
;   and what the host has popped since its two bytes, with what is still
;   in the RX FIFO, is that frame. Nothing more comes until it pushes again.
;
; The status cannot tell a program that waits for a byte from one that
; waits for a start bit: both are stalled. That is why the mark is a byte
; taken and not the stop itself.
;
; The host has to pop while the frame comes: a slot is 44 us, 2200 clocks,
; and a pop takes 196. A full RX FIFO drops the slot and sets RX_OVF. The
; PUSH must not wait: the sender owns the timing.
;
; A break is the line low for 40 us without a look that finds it high: the
; longest low in a slot is 36 us, a start bit and eight 0s. The program
; looks every 2 ticks. A frame is over when a slot's first stop bit is low,
; 37.5 us into the next break. If the host's next byte is there within 8
; us, the 40 us are still left of the shortest break and the next frame is
; read; with a break of 176 us, as most controllers send, the host has 98
; us. A byte that comes later costs a frame: the program reads the one
; after.
;
; Ticks in a slot, from the tick at which the WAIT saw the start bit, as in
; uart_rx.s: bit k is read at tick 11 + 8k, the first stop bit is looked at
; at tick 75, and the WAIT runs again at tick 78, 10 ticks before the next
; slot's start bit at the chip's own rate.
.pin RX 1
.cfg SHIFT 2               ; IN_RIGHT: bit 0 first
.cfg JMPPIN 1
.cfg CLKDIV 25

arm:   PULL                    ; the host's first byte: go
hunt:  WAIT PIN RX, 0
       SET  X, 39
low:   JMP  PIN, hunt          ; high again: a slot's bits, not a break
       JMP  X--, low
       WAIT PIN RX, 1          ; low for 40 us: a break. Here it ends
slot:  WAIT PIN RX, 0          ; a start bit, seen at tick 0
       SET  X, 7 [9]           ; ticks 1..10
bit:   IN   PIN RX, 1          ; tick 11, then every 8
       JMP  X--, bit [6]
       JMP  PIN, good          ; tick 75: the first stop bit
       PULL                    ; low: the next break. The host's second
       JMP  arm                ; byte goes, and its TX FIFO is empty
good:  PUSH NOBLOCK            ; tick 76
       JMP  slot
