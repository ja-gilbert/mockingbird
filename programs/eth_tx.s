; 10 Mbit Ethernet sender, 10BASE-T, for a chip that is clocked at 60 MHz.
; Written by Claude; see docs/ai-use.md.
;
; Half a bit is 50 ns: 3 clocks of 60 MHz, but 2.5 of 50 MHz. The chip is
; constrained and signed off at 50 MHz. With a clock of 60 MHz the chip tests
; pass on the RTL and at gate level without delays (GitHub run 53060806218),
; which says nothing about speed. Nothing has run at 60 MHz on a board. Note 13
; of docs/flexibility-probe.md says more.
;
; Coding a bit and fetching the next byte do not both fit in the 6 clocks of
; a bit, so two engines share the pin. One sends the first half of every bit,
; its inverse, and 3 clocks later the other sends the second half, the bit.
; All four engines hold these same words, and START picks the part:
;
;   engine  START      LINK        part
;   0       fifo, 40   0           takes the bytes from the host
;   1       fifo, 40   4 (from 0)  makes the queue longer
;   2       send, 0    5 (from 1)  preamble, first halves, driver enable
;   3       half, 32   6 (from 2)  second halves
;   3       link, 48   6           between frames: a link pulse every 16 ms
;
; START counts from the next CLR, so engine 3 changes its part with START and
; then CTRL = RUN and CLR.
;
; For the host, a frame is N and then N bytes, from the destination address
; to the check sequence (FCS). The chip sends the preamble and the start of
; frame delimiter before them, each byte least significant bit first, and
; after them holds the line high for 300 ns, the start of idle. Filling up to
; 60 bytes and the FCS are the host's: the FCS has 32 bits, the CRC register
; of an engine 16.
;
; The line takes a byte in 48 clocks and the host port needs 196 to bring
; one. So the host stops engine 2 (RUN = 0), pushes N and bytes until one is
; refused, 82 in all, sets RUN and goes on pushing: 108 bytes at most with
; the port at its fastest, 81 if nothing comes after the start. A byte that
; comes too late stretches half a bit, and the frame is lost. When engine 2
; is STALLED again the frame is out. The next N must not come before that:
; the gap between two frames, 9.6 us at least, is the host's as well.
;
; EN is high while the chip drives the line. TD and EN are logic levels: a
; port needs a line driver with an enable and a transformer behind them.
;
; eth_rx.s receives. Its header says how one chip does both.
.pin TD 0
.pin EN 1
.cfg SHIFT 1               ; OUT_RIGHT: least significant bit first
.cfg CLKDIV 1

send:  SETP PIN EN, 0
       SETP PIN TD, 0
       PULL                    ; N
       MOV  X, OSR
       SET  Y, 42              ; the start of frame delimiter, D5, inverted
       MOV  OSR, Y             ; for this engine
       MOV  ISR, ~Y            ; and as it is for the other one
       SET  Y, 26
       SETP PIN EN, 1 [2]      ; the preamble begins with a 1: low, then high
pre:   SETP PIN TD, 1 [5]      ; 1 0 1 0 ...: high and low for a whole bit each
       SETP PIN TD, 0 [4]
       JMP  Y--, pre           ; 27 times, and the 28th below
       SETP PIN TD, 1 [5]
       SETP PIN TD, 0
       PUSH                    ; the other engine's first OUT is 5 clocks after
       JMP  byte               ; this, and 3 after the first one here
next:  PULL
       MOV  ISR, OSR
       PUSH
       MOV  OSR, ~OSR
byte:  OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1 [5]
       OUT  PIN TD, 1
       JMP  X--, next          ; the delimiter first, then N bytes
       NOP  [3]
       SETP PIN TD, 1 [15]     ; the start of idle, 18 clocks with the JMP
       JMP  send [1]

half:  SETP PIN EN, 0          ; word 32. Link pulses may have been stopped in
       SETP PIN TD, 0          ; the middle of one
more:  PULL
       SET  Y, 6 [1]
bit:   OUT  PIN TD, 1 [4]
       JMP  Y--, bit
       OUT  PIN TD, 1 [1]      ; the eighth
       JMP  more

fifo:  PULL                    ; word 40
       MOV  ISR, OSR
       PUSH
       JMP  fifo

pulse: SETP PIN TD, 1
       SETP PIN EN, 1 [5]      ; 6 clocks: 100 ns
       SETP PIN EN, 0
       SETP PIN TD, 0
link:  SET  Y, 116             ; word 48: the wait comes first
outer: MOV  X, ~NULL           ; 255
inner: NOP  [15]
       JMP  X--, inner [15]    ; 256 x 32 clocks
       JMP  Y--, outer         ; 117 times
       JMP  pulse
