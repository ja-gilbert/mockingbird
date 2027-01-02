; I2C line check for the bench: what is wrong with the two wires of a bus, and
; who is on it. Written by Claude; see docs/ai-use.md.
;
; Three parts. First it pulls SCL low for 5 us and lets go, and then SDA, and
; counts how long each needs to be high. Then it calls every address, and last
; it calls them once more with the two wires exchanged. The definition is NXP's
; UM10204. mockingbird/i2c_line.py turns the bytes into words (report()).
;
; Bytes 1 and 2 are about SCL, 3 and 4 about SDA. The host pushes nothing for
; them. Bytes 1 and 3 are four looks at both wires, two bits each, SCL before
; SDA: at rest, with the wire pulled low, when it was let go and is high or
; 5 us have passed, and at the end. Bytes 2 and 4 are the count: the clocks of
; 20 ns from letting go to the first look at a high wire, and one more.
;
;   a good wire: byte 1 is 223 (11 01 11 11), byte 3 is 239 (11 10 11 11)
;   the count is 255, the last look at the wire is 1: nobody pulls it up
;   the count is 255, the last look is 0: a short to ground, a device that
;       holds it, or a pull-up that hangs on a module without power
;   the wire is high while it is pulled low: a short to the supply
;   the other wire is low too while this one is pulled: the two touch
;
; The one time it drives a wire high. I2C never does. This program does it for
; 16 clocks, 0.32 us, and only on a wire that stayed low for 5 us after it was
; let go. Then it lets go for 5 us more and looks. A wire that nobody pulls
; stays high, one that somebody pulls down falls again. When a device or a
; short holds the wire low, the two drive against each other for that time. At
; 3.3 V with the 200 ohm that the Arty has in series on JA that is 16 mA;
; without a resistor it is what the pad can give. An engine that the host stops
; (RUN 0) inside those 0.32 us leaves the pad driving high until it runs again.
;
; The count as a time. With a pull-up R and the capacitance C of the wire the
; level is 1 - exp(-t / RC) of the supply, so at an input that switches in the
; middle the count less 1 is 0.69 RC, and the standard's rise time, which may
; be 1000 ns in standard mode, is 0.85 RC. An input may switch anywhere from
; 0.3 to 0.7 of the supply (0.36 to 1.2 RC), so the count tells a 10 kohm
; pull-up from a 2.2 kohm one on the same wire, and is no measurement of R.
; The longest rise it counts is 253 clocks, 5.06 us.
;
; On the Arty two looks are different. fpga/arty.xdc gives every pin of JA a
; weak pull-up inside the FPGA, so a wire with no resistor is not "nobody pulls
; it up" there: it comes up slowly, and only the count shows it. Take the count
; of one wire with its resistor and without. And behind 200 ohm a short to the
; supply lets the pad be pulled low: it shows as a count of 2, high at once.
;
; The calls. When both look bytes are right, and only then, the host pushes the
; first address byte: the address to begin with times 2, 238 for 119, which
; calls all. The program sends START, the address with a 0 for write, looks at
; SDA in the ninth clock and sends STOP, for that address and each one below it
; down to 8. Above 119 and below 8 the standard has its reserved addresses. It
; pushes the address byte of each that answers, and a 0 at the end. With a
; second byte pushed it does it all again with SDA as the clock and SCL as the
; data, and pushes a 0 at the end of that too. So with the wires of a module
; exchanged its address comes after the first 0 and not before it.
;
; Push the second byte only when nobody answered in the first list. On a bus
; that is right the second list addresses nobody: no target sees more than two
; clock pulses after a START before a STOP comes. But it sees 504 STARTs and 504
; STOPs for the 112 addresses, and 156 times a STOP comes right after a START.
; UM10204 calls that an illegal format, which many devices take all the same.
; The last thing it sees is a START, and it listens from there until the next.
;
; The times, at CLKDIV 1 and 50 MHz. SCL is low for 5.5 us and high for 5.2 us
; or more, START and STOP are held for 5.1 us or more, and between STOP and
; START are 6.2 us: the standard mode of the standard with 50 ns to spare, at a
; rise time of up to 1000 ns. A call takes about 120 us and a list of all 112
; about 14 ms. At another CLKDIV the count is in other ticks and the calls are
; slower; there is none below 1.
;
; What it does not do. It has no time limit in the calls: a target may hold SCL
; for as long as it likes, and a byte pushed with a wire that stays low hangs
; the program until a CLR. It is the only controller on the bus and does not
; look for another. The first address byte has to be even, from 16 to 238, as
; first_byte() of mockingbird/i2c_line.py makes it: the list goes down by 2 and
; ends at 14. From an odd byte, or from one below 16, it goes on to address 0,
; the general call, and never ends, until a CLR. A target that is busy does not
; answer (an EEPROM that writes), so nobody there means nobody there now. The
; check of SDA makes a START with a STOP right after it as well, once. And a
; wire that is pulled down so weakly that it falls with an RC of more than 4 us
; passes for one that nobody pulls.
;
; What only the bench can show: that real wires rise as the formula says, and
; the counts that go with its resistors.

.pin SDA 8
.pin SCL 9
.cfg SHIFT 0               ; MSB first, both ways
.cfg CLKDIV 1              ; 20 ns ticks at 50 MHz
.cfg LAST 134

       SETP DIR SDA, 0
       SETP DIR SCL, 0
       SETP PIN SDA, 0         ; levels stay 0, but for the test pulses
       SETP PIN SCL, 0
       SET  X, 15
idle:  JMP  X--, idle [15]     ; every wait of this form is 257 ticks

       IN   PIN SDA, 2         ; the wires at rest: SCL, SDA
       SETP DIR SCL, 1
       SET  X, 15
clow:  JMP  X--, clow [15]
       IN   PIN SDA, 2         ; the wires while SCL is pulled low
       MOV  X, ~NULL
       SETP DIR SCL, 0
       WAIT PIN SCL, 1, LIMIT  ; X counts down until SCL is high
       MOV  Y, ~X
       IN   PIN SDA, 2         ; the wires when it is, or after 255 ticks
       JMP  X--, cup
       SETP PIN SCL, 1         ; still low: the test pulse
       SETP DIR SCL, 1 [15]
       SETP DIR SCL, 0
       SETP PIN SCL, 0
       SET  X, 15
cfall: JMP  X--, cfall [15]    ; 5 us to fall, if somebody pulls it down
cup:   IN   PIN SDA, 2         ; the wires after it
       PUSH
       MOV  ISR, Y
       PUSH

       SET  X, 15
rest:  JMP  X--, rest [15]
       IN   PIN SDA, 2         ; the same four looks and the count for SDA
       SETP DIR SDA, 1
       SET  X, 15
dlow:  JMP  X--, dlow [15]
       IN   PIN SDA, 2
       MOV  X, ~NULL
       SETP DIR SDA, 0
       WAIT PIN SDA, 1, LIMIT
       MOV  Y, ~X
       IN   PIN SDA, 2
       JMP  X--, dup
       SETP PIN SDA, 1
       SETP DIR SDA, 1 [15]
       SETP DIR SDA, 0
       SETP PIN SDA, 0
       SET  X, 15
dfall: JMP  X--, dfall [15]    ; 5 us to fall, if somebody pulls it down
dup:   IN   PIN SDA, 2
       PUSH
       MOV  ISR, Y
       PUSH

       PULL                    ; the first address byte, wires as named
       MOV  ISR, OSR
call:  SET  X, 18
free:  JMP  X--, free [15]     ; bus free
       SETP DIR SDA, 1         ; START
       SET  X, 15
hold:  JMP  X--, hold [15]
       SETP DIR SCL, 1 [15]
       MOV  OSR, ~ISR          ; 1 pulls low, 0 lets go
       SET  Y, 8
bit:   OUT  DIR SDA, 1         ; the ninth is a 0: let go for the answer
       SET  X, 15
low:   JMP  X--, low [15]
       SETP DIR SCL, 0
       WAIT PIN SCL, 1         ; a target may hold the clock
       SET  X, 15
high:  JMP  X--, high [15]
       SET  X, 1
       WAIT PIN SDA, 0, LIMIT  ; X stays 1 when the data wire is low
       SETP DIR SCL, 1 [15]
       JMPF Y--, bit
       MOV  Y, X               ; the look in the ninth clock
       SETP DIR SDA, 1
       SET  X, 15
last:  JMP  X--, last [15]
       SETP DIR SCL, 0
       WAIT PIN SCL, 1
       SET  X, 15
stop:  JMP  X--, stop [15]
       SETP DIR SDA, 0         ; STOP
       JMPF !Y, next
       MOV  OSR, ISR
       PUSH                    ; somebody answered
       MOV  ISR, OSR
next:  MOV  X, ISR
       JMP  X--, odd           ; the next lower address
odd:   JMP  X--, even
even:  MOV  ISR, X
       SET  Y, 14
       JMPF X!=Y, call         ; down to 16, which is address 8
       MOV  ISR, NULL
       PUSH                    ; 0: that was the last

       PULL                    ; the first address byte, wires exchanged
       MOV  ISR, OSR
call2: SET  X, 18
free2: JMP  X--, free2 [15]    ; bus free
       SETP DIR SCL, 1         ; START
       SET  X, 15
hold2: JMP  X--, hold2 [15]
       SETP DIR SDA, 1 [15]
       MOV  OSR, ~ISR          ; 1 pulls low, 0 lets go
       SET  Y, 8
bit2:  OUT  DIR SCL, 1         ; the ninth is a 0: let go for the answer
       SET  X, 15
low2:  JMP  X--, low2 [15]
       SETP DIR SDA, 0
       WAIT PIN SDA, 1         ; a target may hold the clock
       SET  X, 15
high2: JMP  X--, high2 [15]
       SET  X, 1
       WAIT PIN SCL, 0, LIMIT  ; X stays 1 when the data wire is low
       SETP DIR SDA, 1 [15]
       JMPF Y--, bit2
       MOV  Y, X               ; the look in the ninth clock
       SETP DIR SCL, 1
       SET  X, 15
last2: JMP  X--, last2 [15]
       SETP DIR SDA, 0
       WAIT PIN SDA, 1
       SET  X, 15
stop2: JMP  X--, stop2 [15]
       SETP DIR SCL, 0         ; STOP
       JMPF !Y, next2
       MOV  OSR, ISR
       PUSH                    ; somebody answered
       MOV  ISR, OSR
next2: MOV  X, ISR
       JMPF X--, odd2          ; the next lower address
odd2:  JMP  X--, even2
even2: MOV  ISR, X
       SET  Y, 14
       JMPF X!=Y, call2        ; down to 16, which is address 8
       MOV  ISR, NULL
       PUSH                    ; 0: that was the last
halt:  JMP  halt
