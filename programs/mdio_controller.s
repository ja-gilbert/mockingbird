; MDIO controller (the station management side of the IEEE 802.3 clause 22
; management interface) at a 50 MHz clock. Written by Claude; see docs/ai-use.md.
;
; For the host, one frame is: N - 1, then N bytes the program drives on MDIO,
; most significant bit first, one bit per MDC clock, then R.
;   R = 0: nothing more (a write).
;   R > 0: MDIO is let go for the two turnaround clocks, then R bytes are read,
;          one bit per MDC clock, and pushed to the RX FIFO.
; A clause 22 write is N = 8 (32 ones of preamble and the 32-bit frame) and
; R = 0. A read is N = 6 (34 ones of preamble and the 14 bits up to the
; register address) and R = 2. mockingbird/mdio.py builds both. A PHY that is
; not there reads as 0xFFFF: MDIO has a pull-up.
;
; MDC idles low. The program drives MDIO only from the first bit of a frame to
; the last bit it drives, and moves it 4 ticks after MDC rises and 2 ticks
; before the next rise. It reads MDIO 1 tick before MDC rises, 5 ticks after
; the rise before. At CLKDIV 6 (a tick is 120 ns) MDC is at most 1.67 MHz, high
; at least 240 ns and low at least 360 ns, and a PHY's bit is read 560 ns after
; the edge it answers, counting the input synchronizer.
.pin MDC  2
.pin MDIO 8
.cfg SHIFT 0
.cfg CLKDIV 6

init:  SETP PIN MDC, 0
       SETP DIR MDIO, 0
frame: PULL
       MOV  Y, OSR             ; N - 1
       SETP DIR MDIO, 1
byte:  PULL
       SET  X, 7
bit:   OUT  PIN MDIO, 1 [1]
       SETP PIN MDC, 1 [1]
       SETP PIN MDC, 0
       JMP  X--, bit
       JMP  Y--, byte
       SETP DIR MDIO, 0        ; let go
       PULL
       MOV  Y, OSR             ; R
       JMP  !Y, frame
       SETP PIN MDC, 1 [1]     ; first turnaround bit: nobody drives
       SETP PIN MDC, 0 [2]
       SETP PIN MDC, 1 [1]     ; second: the PHY drives 0
       JMP  Y--, rbyte         ; R - 1 more after the first byte
rbyte: SET  X, 7
rbit:  SETP PIN MDC, 0 [1]
       IN   PIN MDIO, 1        ; 1 tick before MDC rises
       SETP PIN MDC, 1 [1]
       JMP  X--, rbit
       PUSH
       JMP  Y--, rbyte
       SETP PIN MDC, 0
       JMP  frame
