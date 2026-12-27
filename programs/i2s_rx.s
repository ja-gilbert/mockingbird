; I2S microphone reader, the Philips format: makes the bit clock and the
; word select and reads the left word, 24 bits, of a microphone such as
; the INMP441. Written by Claude; see docs/ai-use.md.
;
; Three pins: SCK, the bit clock, and WS, low for the left word and high
; for the right, both to the microphone; SD from it. A frame is 64 periods
; of SCK, 32 for each word. WS changes while SCK is low, and the word's top
; bit is on SD one period later: the microphone moves SD when SCK falls and
; the program reads it after SCK has risen. A microphone with its select
; pin low sends in the left word, 24 bits and then nothing, and lets SD go
; in the right word, where a second one may send: SD wants a pull-down.
;
; For the host. Push nothing. The program pushes three bytes for every
; frame, the top byte first: the left word's 24 bits, a number in two's
; complement. It waits for the host at its PUSH with SCK high, so a host
; that falls behind stops the clock; the bytes stay three to a sample.
; A microphone whose clock stops needs some ms to wake again.
;
; A period is 8 ticks, SCK low for 4 and high for 4, and SD is read one
; tick after SCK rose. With CLKDIV 6 a period is 48 clocks: 1.0417 MHz,
; 16.28 kHz for a sample, 1.7 % above 16 kHz, and three bytes in 3072
; clocks, where the host port takes one in 196. CLKDIV 2 is 3.125 MHz and
; 48.83 kHz.
;
; The program starts at its word 18, with the right word, so that the
; first left word begins with WS falling, whatever the pin was before.
;
; X counts bits and then periods; Y the bytes of a sample.
.pin SCK 0                 ; output space
.pin WS 1
.pin SD 0                  ; input space
.cfg SHIFT 0               ; the first bit is the top bit
.cfg CLKDIV 6
.cfg START 18

frame: SETP PIN SCK, 0         ; tick 0 of period 0: the left word begins
       SETP PIN WS, 0
       SET  X, 6
       SET  Y, 2               ; tick 3: three bytes
       SETP PIN SCK, 1 [3]     ; ticks 4 to 7: no bit yet
bit:   SETP PIN SCK, 0 [3]     ; the first seven bits of a byte
       SETP PIN SCK, 1         ; tick 4
       IN   PIN SD, 1          ; tick 5
       JMP  X--, bit [1]       ; ticks 6 and 7
       SETP PIN SCK, 0 [2]     ; the eighth bit
       SET  X, 6               ; tick 3
       SETP PIN SCK, 1         ; tick 4
       IN   PIN SD, 1          ; tick 5
       PUSH                    ; tick 6
       JMP  Y--, bit           ; tick 7
rest:  SETP PIN SCK, 0 [3]     ; periods 25 to 31: the rest of the left word
       SETP PIN SCK, 1 [2]
       JMP  X--, rest          ; tick 7
start: SETP PIN SCK, 0         ; period 32: the right word begins
       SETP PIN WS, 1
       SET  X, 29 [1]          ; ticks 2 and 3
       SETP PIN SCK, 1 [3]
right: SETP PIN SCK, 0 [3]     ; periods 33 to 62
       SETP PIN SCK, 1 [2]
       JMP  X--, right         ; tick 7
       SETP PIN SCK, 0 [3]     ; period 63
       SETP PIN SCK, 1 [2]
       JMP  frame              ; tick 7
