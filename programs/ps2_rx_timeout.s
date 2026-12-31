; PS/2 device-to-host receiver that checks the frame and times the clock, for
; a keyboard or a mouse. Written by Claude; see docs/ai-use.md.
;
; The device drives both lines and sets the pace, 10 to 16.7 kHz. Frame:
; start, 8 data bits LSB first, odd parity, stop. Each bit is read 1 to 3 us
; after a falling clock edge. A frame with the right parity bit and a stop bit
; of 1 pushes its byte. Any other frame pushes nothing, and the host is not
; told.
;
; What is new against ps2_rx_parity.s: this program looks at the time between
; the clock edges of a frame, so one lost edge costs one frame. There the
; edges are counted and no more, and a lost edge can cost every frame up to
; the next pause of 1.2 ms, or have a wrong byte pushed.
;
; The times, in ticks, 1 us each at CLKDIV 50. JMP PIN looks at CLK (JMPPIN),
; once every 2 ticks while the program waits for an edge of a frame.
; - CLK high inside a frame: up to 70 ticks is always taken, more than 72 never.
;   The protocol's longest is 50 us. After a lost edge CLK is high for 90 us
;   or more: 30 high, 30 where it should be low, 30 high.
; - CLK low after each of the first ten edges: up to 75 ticks is always taken,
;   more than 78 never. The protocol's longest is 50 us. A host that stops
;   the device holds CLK low for 100 us or more: the frame is dropped, and
;   the program looks for a start bit as soon as CLK is high again, since the
;   device sends that byte once more. Not so when the host takes CLK while it
;   is high before the eleventh edge: "What it does not do".
; - After every fault the program waits for an idle line before it looks for
;   a start bit again: CLK high at 41 looks in a row. A frame that begins when
;   CLK has been high for 86 ticks is read; with 84 or less it is lost. The
;   faults: CLK high for too long, a wrong parity bit, a stop bit of 0.
; So CLKDIV has to be 36 to 62 with these counts: below 36 a clock of 50 us
; high is taken for a lost edge, above 62 a lost edge can pass at the fastest
; clock. For another tick change the counts 34, 34 and 40 with it.
;
; Why it waits after a fault. A frame with a wrong parity bit or stop bit may
; be one that the program read from the wrong place, and a lost edge leaves
; it in the middle of a frame. If it looked for a start bit at once, the next
; 0 of the same frame would do. The wait is longer than the limit for CLK high,
; so what passes for an idle line is not inside a frame that the program would
; still follow.
;
; How the parity is checked: the CRC register with POLY 1 is one bit that
; turns over with every 1 it takes in. It takes in the eight data bits, the
; parity bit and the stop bit, and has to be 0 at the end. The stop bit is
; looked at alone as well.
;
; A PC that has taken a byte can hold CLK low for a while, the inhibit, which
; may be one more falling edge, with DAT high. As in ps2_rx.s, where the
; header has more on this, an edge with DAT high begins no frame. Checked with
; the same two recordings of keyboards (tests/recordings), and with each of
; their 198 clock edges taken out in turn: every time that frame is lost, the
; others are read and nothing wrong is pushed.
;
; The price. After a fault, frames that follow each other with CLK high for
; less than 86 us between them are lost, good ones too, until a longer pause
; or a CLR, and the protocol allows 50 us. Below 72 us a wrong byte can be
; pushed there as well, when the parity fits a frame read from the wrong
; place. When the program finds the fault only at the end of a frame, 72 us
; after CLK rose for the last time, the next frame is read if CLK was high
; for 160 us before it. That is so when the edge of the stop bit was lost,
; and when the program has read from the wrong place, because the edge of a
; start bit was lost or a frame began in the last ticks of the wait. In the two
; recordings CLK is high for 1.08 ms or more before every frame. That is two
; recordings, with keys typed by hand: nothing in the protocol says that a
; device has to.
;
; What it does not do. It does not tell the host that a frame was dropped.
; Two lost edges in one frame, an edge too many, or a wrong level on DAT are
; caught only as far as the parity bit and the stop bit catch them. It starts
; with the wait for an idle line (START), so a start in the middle of a frame
; costs that frame and no more; from word 0, where a reset leaves the engine
; without a CLR, it comes to the same wait without a push.
;
; It does not time CLK low after the eleventh edge. So a host that stops the
; device while CLK is high before that edge, from 2 ticks after CLK rose, is
; not seen as one: its pull is the eleventh edge. With DAT high then, the
; byte is pushed, and pushed again when the device sends it once more, as
; the protocol tells it to. With DAT low, a parity bit of 0 still on the
; line, the frame counts as a wrong one, and the device's second copy, 50 us
; after the host lets go, is lost in the wait: that byte is not pushed at
; all.
;
; A byte that the PC sends to the device is read as a frame too, when the PC
; moves DAT 3 us or more after CLK falls, and dropped when the device
; acknowledges it, a 0 for the stop bit; an answer of the device that begins
; within 86 us after the acknowledge is lost. When the PC moves DAT sooner,
; the program reads some of its bits a place early. programs/ps2_tx.s on
; another engine moves DAT one to two ticks after CLK falls. So CLR this
; program after each byte that ps2_tx.s has sent, before the device answers.
;
; It drives no pad. A full RX FIFO drops the byte and sets RX_OVF.
.pin CLK 1                 ; input space
.pin DAT 2
.cfg SHIFT 2               ; IN_RIGHT: LSB first
.cfg JMPPIN 1              ; JMP PIN looks at CLK
.cfg POLY 1                ; the CRC register is one bit: the parity of the ones
.cfg CLKDIV 50             ; 1 us ticks at 50 MHz
.cfg START 28              ; lost: the first frame follows an idle line

fell:  IN   PIN DAT, 1         ; falling edges 2..11: a bit is valid
       CRC  ISR                ; the bit just read goes into the parity
       JMP  X--, bit
       IN   NULL, 7            ; after edge 11: the stop bit alone in ISR
       MOV  X, ISR
       JMP  !X, lost           ; a stop bit of 0: nothing is pushed
       MOV  X, CRCL            ; the parity of the ten bits after the start bit
       JMP  X--, lost          ; odd: the parity bit was the wrong one
       MOV  ISR, OSR
       PUSH NOBLOCK
start: MOV  ISR, NULL
       WAIT PIN CLK, 1
       WAIT PIN CLK, 0         ; falling edge 1
       IN   PIN DAT, 1
       MOV  X, ISR
       JMP  X--, start         ; DAT is high: an inhibit pulse and no start bit
       CRC  ZEROS
       SET  X, 9               ; ten more edges: eight data bits, parity, stop
bit:   SET  Y, 1
       JMP  X!=Y, low0
       MOV  OSR, ISR           ; before edge 10: ISR holds the eight data bits
low0:  SET  Y, 34
low:   JMP  PIN, rose          ; CLK is low: 35 looks, 2 ticks apart
       JMP  Y--, low
       JMP  start              ; low for too long: the host holds CLK
rose:  SET  Y, 34
high:  JMP  !PIN, fell         ; CLK is high: 35 looks, 2 ticks apart
       JMP  Y--, high
lost:  SET  Y, 40              ; high for too long, or a fault: wait for idle
quiet: JMP  !PIN, lost         ; CLK is low: count from the start again
       JMP  Y--, quiet         ; 41 looks at CLK, 2 ticks apart
       JMP  start
