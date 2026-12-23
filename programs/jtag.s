; JTAG bit pump. The host runs the TAP state machine; the engine moves the pins.
; Each host byte holds four (TDI, TMS) pairs, first pair in bits 1:0, with TDI
; the lower bit of each pair. For every byte the engine pushes one byte back
; holding the four TDO samples in bits 7:4, first sample in bit 4; bits 3:0
; are 0. TCK cycles come in fours, so the host pads a session with cycles in
; Run-Test/Idle. The PUSH blocks: with 16 bytes unpopped, TCK rests low.
; Five ticks per TCK cycle: 10 MHz at CLKDIV 1 on a 50 MHz clock. TDO has to
; be valid within 80 x CLKDIV - 40 ns of TCK falling: 40 ns at CLKDIV 1, 120 ns
; at CLKDIV 2. Use CLKDIV 2 or more with a real part.
.pin TDO 0                 ; input space
.pin TCK 2                 ; output space
.pin TDI 3                 ; TDI and TMS are a two-pin group
.pin TMS 4
.cfg SHIFT 3               ; OUT_RIGHT and IN_RIGHT: LSB first both ways
.cfg CLKDIV 1

init:  SETP PIN TCK, 0
loop:  PULL                    ; four pairs; TCK stays low while waiting
       SET  X, 3
bit:   OUT  PIN TDI, 2         ; TDI and TMS together, while TCK is low
       SETP PIN TCK, 1         ; rising edge: the target samples them
       IN   PIN TDO, 1         ; TDO, CLKDIV - 2 clocks after the rising edge
       SETP PIN TCK, 0         ; falling edge: the target moves TDO
       JMP  X--, bit
       PUSH                    ; four TDO samples
       JMP  loop
