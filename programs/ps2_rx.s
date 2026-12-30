; PS/2 device-to-host receiver (keyboard or mouse). Written by Claude; see
; docs/ai-use.md.
;
; The device drives both lines and sets the pace, 10 to 16.7 kHz; each bit is
; read just after a falling clock edge. Frame: start, 8 data bits LSB first,
; odd parity, stop. Pushes the 8 data bits. This program checks neither the
; parity bit nor the stop bit; ps2_rx_parity.s checks both. A full RX FIFO
; drops the byte and sets RX_OVF, as in uart_rx.s.
;
; The inhibit pulse. A PC that has taken a byte can hold CLK low for a while,
; so that the device waits with the next one. If CLK was high by then, that is
; one more falling edge and no bit. DAT tells: it is high, where a start bit
; is 0. So the program looks at DAT after each edge that could begin a frame,
; and while it is high waits for the next edge. The pulse may be of any
; length and may come more than once. Checked with a recording of a keyboard
; on a PC, which has one after every byte (tests/recordings).
;
; What it does not do. The other ten edges of a frame are counted, with no
; look at the time. One edge too many inside a frame costs that frame. So
; does one too few when an inhibit pulse follows, which is then counted as the
; eleventh. With no pulse, one too few puts the program out of step, and so
; can a frame that the PC cuts short by holding CLK low before its end. It
; checks nothing and does not notice: it pushes a wrong byte for every frame,
; which the host cannot tell from a right one, until a frame happens to begin
; where it looks for one. That can take many frames, and while one byte
; repeats it never happens, but for FF. A CLR on an idle line brings it back
; at once. ps2_rx_parity.s notices most of the time and is back after the next
; idle line.
;
; A byte that the PC sends to the device is read too: the PC's request, CLK
; low with DAT high, is passed over like an inhibit pulse, and the eleven
; clocks are a frame. It is pushed as it is when the PC moves DAT two ticks
; after CLK falls or later. When DAT moves sooner, the program can see the
; next bit where it looks: the byte pushed can be wrong, and a 1 for bit 0,
; seen where the start bit should be, puts the program out of step.
; programs/ps2_tx.s on another engine moves DAT one to two ticks after CLK
; falls. So CLR this program after each byte that ps2_tx.s has sent, before
; the device answers (tests/test_ps2_tx.py, with a CLR and without).
.pin CLK 1                 ; input space
.pin DAT 2
.cfg SHIFT 2               ; IN_RIGHT: LSB first
.cfg JMPPIN 2              ; JMP PIN looks at DAT
.cfg CLKDIV 50             ; 1 us ticks at 50 MHz; any CLKDIV up to 750 works: four ticks have to fit in 60 us

start: WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 1
       JMP  PIN, start         ; DAT is high: an inhibit pulse and no start bit
       SET  X, 7
bit:   WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edges 2..9: a data bit is valid
       IN   PIN DAT, 1
       JMP  X--, bit
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 10: parity, not stored
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 11: stop
       PUSH NOBLOCK
       JMP  start
