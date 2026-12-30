; PS/2 device-to-host receiver that checks the frame, for a keyboard or a
; mouse. Written by Claude; see docs/ai-use.md.
;
; The device drives both lines and sets the pace, 10 to 16.7 kHz. Frame:
; start, 8 data bits LSB first, odd parity, stop. Each bit is read just after
; a falling clock edge, as in ps2_rx.s. A frame with the right parity bit and
; a stop bit of 1 pushes its byte. A frame with the wrong parity bit, or with
; a stop bit of 0, pushes nothing, and the host is not told. After a wrong
; parity bit the next frame is read as usual, after a stop bit of 0 the next
; one that comes after an idle line (see below).
;
; How the parity is checked without an XOR: JMP PIN looks at DAT (JMPPIN) one
; tick after the IN that stored the bit, and the bit loop is here twice. The
; engine is in the first copy while the ones so far are even in number and in
; the second while they are odd, and a 1 moves it to the other copy. After
; eight bits the copy it is in says which parity bit is the right one.
;
; The JMP that looks at DAT comes a tick after the IN, so up to three ticks
; after the falling edge, and the device may move DAT 35 us after that edge
; (30 us of low time, then 5 us after the rise). Three ticks have to fit in
; 35 us: any CLKDIV up to 583 works, a tick of 11.66 us. In ps2_rx.s, which
; looks once, the limit is 750.
;
; A PC that has taken a byte can hold CLK low for a while, the inhibit, which
; may be one more falling edge, with DAT high. As in ps2_rx.s, where the
; header has more on this, an edge with DAT high begins no frame. Checked with
; the same recording of a keyboard on a PC (tests/recordings).
;
; A stop bit of 0 says that the program is out of step: after a clock edge
; that was lost, the eleventh edge it counts is the start bit of the next
; frame. So it waits for an idle line before it looks for a start bit again:
; DAT high at 121 looks in a row, 10 ticks apart and the last one 11, which is
; 1201 ticks or 1.2 ms. Within a byte DAT is high for ten bits at most, 1 ms at
; the slowest clock, 50 us high and 50 us low (IBM, "Personal System/2 Hardware
; Interface Technical Reference - Common Interfaces", 1991, "Keyboard/Auxiliary
; Device Controller", T3 and T4 in figure 6, T7 and T8 in figure 7). For this
; CLKDIV has to be 42 to 181. With less, the wait is shorter than the 1s of a
; byte and can end inside one. With more, a frame that begins as the wait ends
; can be lost or read wrong: a start bit, which can be as short as 40 us, fits
; between the last two looks, and over 250 its edge can come before the program
; waits for it.
;
; The price of the wait: after a stop bit of 0 every frame is lost until DAT
; has been high for 1.2 ms, good ones too, and the protocol allows the next
; frame 50 us after the last. Every start bit begins the 1.2 ms again, so a
; device that sends frame after frame without such a pause is not read at
; all until it makes one, or until a CLR. In the two recordings of keyboards
; (tests/recordings) DAT is high for 1.78 ms or more before every frame. That
; is two recordings, with keys typed by hand: nothing in the protocol says
; that a device has to.
;
; What it does not do. The edges inside a frame are counted, with no look at
; the time. After one that is lost, the eleventh is the next falling edge.
; If that is the start bit of the next frame, both frames are lost, and all
; after them until the line is idle for 1.2 ms; nothing wrong is pushed. If it
; is a PC's inhibit pulse, DAT is high as for a stop bit: the program stays in
; step, and pushes what it read, a wrong byte, when the parity fits. If the
; lost edge is the start bit's, the first 0 after it is taken for the start
; bit, and again a wrong byte can fit. The host cannot tell such a byte from a
; right one, and while one key repeats this can go on until the key is let go.
; An edge too many, or a frame that the PC cuts short by holding CLK low, can
; have a wrong byte pushed too. A CLR on an idle line brings the program back
; into step at once.
;
; A byte that the PC sends to the device is read as a frame too, and dropped
; when the device acknowledges it, a 0 for the stop bit; an answer that begins
; within 1.2 ms after the acknowledge is lost. As in ps2_rx.s, it costs the
; place when the PC moves DAT less than two ticks after CLK falls and bit 0 of
; its byte is a 1. programs/ps2_tx.s on another engine moves DAT one to two
; ticks after CLK falls. So CLR this program after each byte that ps2_tx.s has
; sent, before the device answers (tests/test_ps2_tx.py, with a CLR and
; without).
;
; It drives no pad. A full RX FIFO drops the byte and sets RX_OVF.
.pin CLK 1                 ; input space
.pin DAT 2
.cfg SHIFT 2               ; IN_RIGHT: LSB first
.cfg JMPPIN 2              ; JMP PIN looks at DAT
.cfg CLKDIV 50             ; 1 us ticks at 50 MHz

start: WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 1
       JMP  PIN, start         ; DAT is high: an inhibit pulse and no start bit
       SET  X, 7
even:  WAIT PIN CLK, 1         ; the ones so far are even in number
       WAIT PIN CLK, 0         ; falling edges 2..9: a data bit is valid
       IN   PIN DAT, 1
       JMP  PIN, toodd         ; a 1: odd from here
toeven: JMP X--, even
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 10: the parity bit has to be 1
       JMP  PIN, stop
drop:  WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 11 of a frame that is dropped
idle:  JMP  PIN, start         ; a stop bit of 1, or the last look of the wait
lost:  SET  X, 119             ; a stop bit of 0: wait for an idle line
quiet: JMP  !PIN, lost         ; DAT is low: count from the start again
       JMP  X--, quiet [8]     ; 120 looks at DAT, one every 10 ticks
       JMP  idle
odd:   WAIT PIN CLK, 1         ; the ones so far are odd in number
       WAIT PIN CLK, 0
       IN   PIN DAT, 1
       JMP  PIN, toeven        ; a 1: even from here
toodd: JMP  X--, odd
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 10: the parity bit has to be 0
       JMP  PIN, drop
stop:  WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 11: the stop bit has to be 1
       JMP  !PIN, lost         ; a stop bit of 0: nothing is pushed
       PUSH NOBLOCK
       JMP  start
