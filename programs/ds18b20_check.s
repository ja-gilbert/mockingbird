; DS18B20 check for the bench: is this temperature sensor a fast copy. Written
; by Claude; see docs/ai-use.md.
;
; Many parts sold as DS18B20 are not made by Maxim (Analog Devices), and some
; of them convert a temperature much faster. This program reads the ROM code of
; the one sensor on the wire, starts a conversion and times it. Definitions:
; the DS18B20 data sheet, and the study of copies by Chris Petrich
; (github.com/cpetrich/counterfeit_DS18B20), from which all numbers about
; copies are. mockingbird/ds18b20.py turns the bytes into words (report()).
;
; What the answer is worth. It can say "not genuine", it can never say
; "genuine". At 12 bits, 5 V and room temperature the study has 580 to 615 ms
; for genuine parts. Copies take 11, 21 to 30, 226 to 320 and 325 to 525 ms.
; But two families of copies take 577 to 626 and 585 to 730 ms. So it reads the
; ROM code too: genuine ones are 28-xx-xx-xx-xx-00-00 and the CRC. Another code
; is a copy, but some copies have that pattern.
;
; The limit: report() calls less than 551 ms, 5 % under the study's shortest
; time, "not genuine". The data sheet has no shortest time, only 750 ms as the
; longest, and nobody here has measured a genuine part at 3.3 V, which is what
; the Arty gives. So time a part that is known to be genuine first, on the same
; bench, and move the limit (TOO_FAST) if it is not at 580 to 615 ms. Three
; bands below the limit get no verdict: 276 to 323, 138 to 161 and 69 to 81 ms,
; where a genuine part is that is set to 11, 10 or 9 bits, a setting it keeps
; without power. The slower of the copies with 226 to 320 ms are in the first
; band. Set the sensor to 12 bits to time it.
;
; Fourteen bytes, which all fit in the FIFO. The host pushes nothing.
;   1       the presence pulse began byte 1 + 11 us after the reset pulse
;   2       and was byte 2 + 4 us long. 255 and 0: nobody answered.
;           0 and 255: the wire stays low
;   3 - 10  the ROM code as it comes, family code 28 (hex) first, CRC last
;   11      the CRC over those eight: 0 when they are right. Two sensors on
;           the wire give a wrong one
;   12      a 0 from the sensor is byte 12 + 8 us long
;   13, 14  n, how often it was asked: (byte 13 less 192) times 256 + byte 14
; The conversion took 1384 + byte 12 + 75 n + 2 (n / 256) us, n / 256 rounded
; down, or up to 77 us less, since it is asked every 75 us. 255 255 is the end
; of the program's patience, after 1.23 s. All this is for ticks of 1 us: for
; others give report() the tick, CLKDIV divided by the clock in MHz.
;
; The session, in 1 us ticks at CLKDIV 50 and LSB first: a reset pulse of 514
; us; Read ROM (33 hex), 64 read slots, and then Convert T (44 hex) at once,
; which the data sheet allows after Read ROM with one sensor on the wire; and
; read slots, to which the sensor answers 0 while it converts and 1 after. A 0
; is pulled low for 68 us and a 1 for 6, a read slot for 5. The wire is looked
; at 13 us after it fell and 8 us after the chip let go: the data sheet has 15
; at most, and what is left is for the rise. Slots are 70 us or longer with 8
; or more between them. The first slot after Convert T comes 1.29 ms after it,
; because the study's family A3 answers wrongly in the first one. CLKDIV can be
; 47 to 57: below it the reset pulse is too short, above it the look too late.
;
; What is needed. The sensor has its own supply: a sensor that takes its power
; from the wire cannot answer while it converts, and one family of copies does
; not work that way at all. A genuine part whose supply wire is loose can look
; as if it were done at once: n is 0, and report() gives no verdict. One sensor
; on the wire. A pull-up of 4.7 kohm.
;
; What it does not do. It does not read the temperature or the setting of the
; bits. A conversion that cannot be asked about, as in the study's family F,
; gives no time: n is 0 or the end of the patience, and a genuine part with its
; own supply gives neither. After a run that was cut short by a CLR wait a
; second, until the sensor has finished its conversion, before the next.
;
; What only the bench can show: that the sensors at hand take the times of the
; study, and how long their zeros and presence pulses are.

.pin DQ 13
.cfg SHIFT 3               ; LSB first, both ways
.cfg JMPPIN 13             ; JMP PIN looks at DQ
.cfg POLY 140              ; x^8 + x^5 + x^4 + 1, 0x8C in reverse order
.cfg CLKDIV 50             ; 1 us ticks at 50 MHz
.cfg LAST 71

       SETP PIN DQ, 0          ; the level stays 0: the direction pulls low
       SETP DIR DQ, 1          ; the reset pulse
       SET  X, 31
reset: JMP  X--, reset [15]
       SETP DIR DQ, 0 [9]
       MOV  X, ~NULL
       WAIT PIN DQ, 0, LIMIT   ; X counts down until the sensor pulls
       MOV  ISR, ~X
       PUSH                    ; byte 1
       MOV  X, ~NULL
       WAIT PIN DQ, 1, LIMIT   ; and until it lets go
       MOV  ISR, ~X
       PUSH                    ; byte 2
       SET  X, 31
quiet: JMP  X--, quiet [15]

       SET  X, 51              ; 0x33, Read ROM
       MOV  OSR, ~X            ; 1 pulls low, 0 lets go
       SET  Y, 7
ask:   SETP DIR DQ, 1 [5]
       OUT  DIR DQ, 1
       SET  X, 3
keep:  JMP  X--, keep [14]
       SETP DIR DQ, 0 [6]
       JMP  Y--, ask

       SET  Y, 7
byte:  SET  X, 7
bit:   SETP DIR DQ, 1 [4]
       SETP DIR DQ, 0 [7]
       IN   PIN DQ, 1 [7]
       CRC  ISR [15]
       NOP  [15]
       NOP  [15]
       JMPF X--, bit
       PUSH                    ; bytes 3 to 10
       JMPF Y--, byte
       MOV  ISR, CRCL
       PUSH                    ; byte 11: 0 when the eight are right

       SET  X, 68              ; 0x44, Convert T
       MOV  OSR, ~X
       SET  Y, 7
start: SETP DIR DQ, 1 [5]
       OUT  DIR DQ, 1
       SET  X, 3
keep2: JMP  X--, keep2 [14]
       SETP DIR DQ, 0 [6]
       JMP  Y--, start

       SET  X, 79
early: JMP  X--, early [15]
       MOV  X, ~NULL
       SETP DIR DQ, 1 [4]      ; a read slot, to time the 0
       SETP DIR DQ, 0 [2]
       WAIT PIN DQ, 1, LIMIT
       MOV  ISR, ~X
       PUSH                    ; byte 12
       SET  X, 4
pause: JMP  X--, pause [15]
       SET  Y, 63
round: MOV  X, ~NULL
poll:  SETP DIR DQ, 1 [4]
       SETP DIR DQ, 0 [7]
       JMPF PIN, done
       NOP  [15]
       NOP  [15]
       NOP  [15]
       NOP  [11]
       JMPF X--, poll
       JMPF Y--, round
done:  MOV  ISR, ~Y
       PUSH                    ; byte 13
       MOV  ISR, ~X
       PUSH                    ; byte 14
halt:  JMP  halt
