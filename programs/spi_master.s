; SPI master, mode 0, MSB first, 6 ticks per bit.
; Host pushes (byte count - 1), then the bytes. Every byte sent pushes one
; received byte to the RX FIFO.
;
; Timing at CLKDIV 1 and a 50 MHz clock (SCK 8.33 MHz), measured in the
; Python model with ideal edges on 2026-12-22. Modes 0 and 2 / modes 1 and 3:
;   MOSI set up before the sampling edge   20 ns / 40 ns
;   MOSI held after the sampling edge     100 ns / 80 ns
;   CS low before the first SCK edge      120 ns / 100 ns
;   CS high after the last SCK edge        80 ns / 100 ns
;   SCK high, SCK low                      60 ns each
;   the device's bit has to be on MISO in less than 60 ns / 40 ns after
;   the SCK edge that shifts it out
; All but the last grow in proportion to CLKDIV. The last is
; 100 x CLKDIV - 40 ns / 80 x CLKDIV - 40 ns.
; With a real device use CLKDIV 3 or more in modes 0 and 2 and CLKDIV 2 or
; more in modes 1 and 3: every time above is then 50 ns or more. Check the
; device's datasheet against these times before going lower.
.pin MISO 0                ; input space
.pin CS   2                ; output space
.pin SCK  3
.pin MOSI 4
.cfg SHIFT 0
.cfg CLKDIV 1

init:  SETP PIN CS, 1
       SETP PIN SCK, 0
frame: PULL
       MOV  Y, OSR             ; Y = bytes - 1
       SETP PIN CS, 0 [2]
byte:  PULL
       SET  X, 7
bit:   OUT  PIN MOSI, 1        ; data while SCK low
       SETP PIN SCK, 1 [1]     ; rising edge, 3 ticks high
       IN   PIN MISO, 1        ; sample during high
       SETP PIN SCK, 0         ; falling edge
       JMP  X--, bit           ; 3 ticks low
       PUSH                    ; received byte
       JMP  Y--, byte
       SETP PIN CS, 1 [2]
       JMP  frame
