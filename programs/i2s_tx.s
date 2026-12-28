; I2S transmitter, the Philips format: 16-bit words, left and right, the top
; bit first, to a DAC or an amplifier that takes its clocks from here.
; Written by Claude; see docs/ai-use.md.
;
; Three pins: SCK, the bit clock; WS, low for the left word and high for the
; right; SD, the data. SD and WS change while SCK is low and are taken on
; its rising edge, and WS changes one bit before the first bit of a word, as
; the format wants: in the last bit of the word before.
;
; For the host. Push four bytes for every pair of samples: the left word's
; high byte, its low byte, then the right word's two. The program blocks
; for every byte with SCK high: a host that is late stops the clock, and the
; bits go on when the byte comes. At the start the program sends one bit
; with WS high and one in which WS goes low, whatever the pins were before,
; and waits for the first byte with SCK high: the left word follows.
;
; A bit is 16 ticks, SCK low for 8 and high for 8. With CLKDIV 2 that is
; 32 clocks: 1.5625 MHz, 48.83 kHz for a pair of samples, 1.7 % above 48
; kHz. The host port pushes a byte in 196 clocks and a byte lasts 256 here,
; so the host keeps ahead. CLKDIV 6 is 16.28 kHz and CLKDIV 12 is 8.14 kHz.
; 44.1 kHz is not reached: the nearest are 48.83 and 39.06 kHz.
;
; X counts the bits of a byte. Y is 0 in the left word and 255 in the right.
.pin SCK 0
.pin WS 1
.pin SD 2
.cfg SHIFT 0
.cfg CLKDIV 2
.cfg START 27

hi:    SETP PIN SCK, 0         ; tick 0: a bit of a word's high byte
       OUT  PIN SD, 1
       JMP  X--, him [5]       ; ticks 2 to 7
       SETP PIN SCK, 1         ; tick 8 of the byte's last bit
       PULL                    ; the low byte
       SET  X, 6 [5]           ; ticks 10 to 15
lo:    SETP PIN SCK, 0         ; tick 0: a bit of the low byte, but not its last
       OUT  PIN SD, 1
       JMP  X--, lom [5]
       SETP PIN SCK, 1 [6]     ; ticks 8 to 14 of the last bit but one
       JMP  !Y, right          ; tick 15
left:  SETP PIN SCK, 0         ; tick 0 of the last bit of a right word
       SETP PIN WS, 0          ; the left word is next
       OUT  PIN SD, 1 [5]      ; ticks 2 to 7
next:  SETP PIN SCK, 1         ; tick 8
       PULL                    ; the next word's high byte
       MOV  Y, ~Y
       SET  X, 7 [3]           ; ticks 11 to 14
       JMP  hi                 ; tick 15
right: SETP PIN SCK, 0         ; tick 0 of the last bit of a left word
       SETP PIN WS, 1          ; the right word is next
       OUT  PIN SD, 1 [4]      ; ticks 2 to 6
       JMP  next               ; tick 7
him:   SETP PIN SCK, 1 [6]     ; ticks 8 to 14
       JMP  hi
lom:   SETP PIN SCK, 1 [6]
       JMP  lo
init:  SETP PIN SCK, 0         ; word 27, the start: one bit with WS high
       SETP PIN WS, 1 [6]
       SETP PIN SCK, 1 [5]
       MOV  Y, ~NULL
       JMP  left               ; then WS goes low, one bit before the first word
