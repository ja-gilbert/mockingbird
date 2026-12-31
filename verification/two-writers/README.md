# Two writers, one definition

Written by Claude; see docs/ai-use.md.

Claude wrote most of the programs in `programs/`, and Claude wrote their
tests. A test that its author wrote checks what the author understood, so a
protocol that was misread can pass every test. This folder holds a check that
does not rest on the first author's reading: for six of those programs a
second writer, who had seen neither the program nor its tests, wrote the same
program from the protocol's own definition, and the two programs were then
run side by side on the model.

## What was done

1. **The sample.** Six programs of different kinds: `uart_rx_parity`,
   `rc5_rx`, `bmc_tx`, `can_rx`, `ps2_tx` and `i2c_target`. Two transmitters,
   three receivers and one that answers on a shared bus.
2. **What each second writer got**, in a folder of its own: the two ISA
   documents, the assembler and the model (`mockingbird/asm.py`, `isa.py`,
   `model.py` and nothing else of `mockingbird/`), and three texts that are
   kept here:
   - `TASK.md`, the same for all six but for one number: it asks them to stop
     after about 45 minutes of work, and the one for `i2c_target` said 60;
   - `<name>/definition.md`: what the protocol's own documents say, taken
     from them by a reader with every source named (the 16550 data sheets,
     Bosch's CAN specification 2.0, NXP's UM10204 and so on);
   - `<name>/sheet.md`: what the program is for the host, which is the pins,
     the bytes the host pushes and pops, and the bit rate. It fixes nothing
     about how the pins behave.
3. **What each delivered**: `<name>/second.s`, tests of its own
   (`<name>/try_*.py`, kept as they were written and run by no job), and
   `<name>/NOTES.md` with every place where the definition was unclear, what
   it measured, and a list of every file it opened. All six finished, in 2
   to 21 minutes each.
4. **The comparison**, `compare.py`. Two programs written apart do not agree
   clock for clock, so it compares what the protocol and the host see: the
   bytes the host pops, the order of the levels on every pin, and each time
   on a pin against the definition's limit. The inputs are the frames of the
   first programs' tests, random frames from fixed seeds, senders that are
   too fast and too slow, and broken input. Both programs of a pair get the
   same input, clock for clock.

The second programs are not in `programs/` and are not part of the entry.
Every file here is Claude's. The files that a second writer got or
delivered have two lines at the top that say so, added afterwards; below
them each is as it was. `results.txt`, `results-full.txt` and
`wrong-first.txt` are what the two scripts print.

## Result

`results.txt` is the short run, which `tests/test_two_writers.py` repeats
and compares line for line. `results-full.txt` has the long sweeps as well.

**On whole frames that begin on an idle line, the two programs of every pair
do the same.** The table sums up the `same` lines of `results-full.txt`.

| Program | words, first / second | The same from both |
|---|---|---|
| `uart_rx_parity` | 16 / 21 | all 256 bytes; each with a wrong parity bit; each with a stop bit of 0; 600 random frames good and bad; senders 2 % fast and slow |
| `rc5_rx` | 20 / 31 | 207 frames, extended commands among them; remote controls 10 % fast and slow; bursts 178 us longer and shorter |
| `bmc_tx` | 29 / 24 | 40 frames of 1 to 2048 bits, three of them USB Power Delivery packets: the two lines are equal clock for clock from the first driven clock to the end of the last bit |
| `can_rx` | 26 / 31 | 130 frames acknowledged and 130 not: the same 1,352 and 1,327 bytes, every frame with a right CRC; senders 1 % fast and slow |
| `ps2_tx` | 32 / 64 | every corner of the device's clock times and three delays before it clocks; 256 bytes; a device that does not acknowledge |
| `i2c_target` | 64 / 64 | the 16 transfers of the first program's tests; 60 runs of random traffic with a second device on the bus; forty bytes with a late host |

The second writers never saw `mockingbird/can.py`, `irp.py`, `bmc.py`,
`ps2.py`, `uartx.py` or `i2c.py`, which build the frames for the first
programs' tests. Their programs read and write those frames correctly, so
this is also a check of those six files against a second reading of each
protocol. Neither side read a frame format wrongly.

**There are 30 lines where the two differ.** 20 of them are seven places
where the first program does less than the definition asks. Two are places
where the second does less. Eight are times and cases that the definition
leaves open.

### Seven shortfalls of the first programs

In each of these the second program does what the definition or the sheet
asks, and the first does not. No program is changed here.

| | What the first program does | The definition | Does its header say so? |
|---|---|---|---|
| 1 | `i2c_target`, ten lines: a START or STOP in the middle of a byte, and a read that the controller ends without a NACK. It gets out of step, gives the host wrong bytes (`84 11 e1 56` where `84 11 84 5a` was written), stops acknowledging, and after a read that ended without a NACK it holds the bus with no end | UM10204: a device resets its bus logic at every START | Since 12-28-2026, yes: it states the limit for an address byte and for a data byte of a write, and the one for a read. Until then only partly: it said that a START is seen at any time while the target is not addressed, and one after 4 bits of the address byte is not |
| 2 | `uart_rx_parity`, four lines: a low pulse shorter than half a bit on an idle line is taken for a start bit. When two good frames follow within 10 bit times, they are not both read in 104 of 156 runs, and in up to 42 of those the host gets a byte that was never sent. With 14 bit times of idle after the pulse every frame is read | The 16550 looks at the line again in the middle of the start bit and drops a start that is high there (two of the four data sheets describe it, two only name it) | No |
| 3 | `uart_rx_parity`, one line: after a stop bit of 0 it waits for a high line. With the next frame straight after the bad one, it loses the frames that follow in 256 of 256 cases, the second program in 1 | The 16550 takes the 0 for the next start bit and goes on | It says what the program does, not what is lost. The comment in its test, that no receiver can tell where such a frame begins, says too much |
| 4 | `can_rx`, two lines: started in the middle of a frame, it loses the next whole frame at 47 of 143 places. It waits for up to 11.2 bit times of free bus, and the end of one frame and the gap to the next are 11 | Bosch's text names no time in which a frame on the bus may be missed. The sheet: started in the middle of a frame, give the host nothing of it. That a node which joins waits for 11 recessive bits is from ISO 11898, which was not read | No. The header says that the wait keeps it from beginning in the middle of a frame, and says nothing of the frame after |
| 5 | `can_rx`, one line: a dominant pulse of 100 to 500 ns on an idle bus makes it push 0xFF, an empty frame, which the host's reader throws away | Not in the definition. The sheet says what the host gets for a frame, and this is none | No |
| 6 | `ps2_tx`, one line: with no device on the wires it holds DAT low and waits with no end. The second program gives up, lets the wires go and tells the host: after 15.1 ms by its writer's own measurement; the comparison looks once, after 40 ms | The device has 15 ms to begin clocking; after that it is an error | Yes |
| 7 | `bmc_tx`, one line: a frame whose first byte carries one bit (9, 17, 25 or 33 bits here) from a host at the port's fastest: the next byte is not there in time, and a level is held for 4.34 us, where the code never holds one for more than 3.36 us | The sheet gives frames of 1 to 2048 bits | Yes: only such a frame is too short for the host port, and no USB Power Delivery packet is one. The sheet, written from the header, left it out |

The first version of this comparison did not show numbers 2 and 4. It left
14 bit times of idle after the pulse, and it started in mid-frame at one
place only, where the first program happens to be right; its README then
said that every difference was outside the protocol. A review on 12-29
found both by trying other distances. So a `same` line says that the inputs
that were tried show no difference, and not more.

### The second program does less

- **`rc5_rx`.** In stretches of random bursts the host's reader finds 25
  whole frames in what the second program pushed and 5 in what the first
  pushed.
- **`ps2_tx`.** With a device three times as fast as the protocol allows,
  the second program tells the host that every byte failed although the
  device took them. The first is right.

The second `i2c_target` handles all of number 1 and is as long as the
first (`programs/i2c_target.s`, 64 words). Its price is in the next list:
it holds SCL low at every ACK, and at 400 kHz it moves SDA 300 ns after SCL
falls, which is the limit with no margin, where the first keeps 360 ns.

### The definition leaves it open, and both are inside its limits

- **`bmc_tx`, three lines**: how the line is let go after the last bit (2.2
  to 5.8 us, at most 23 allowed) and the gap to the next frame (34.7 and
  30.7 us, at least 25).
- **`rc5_rx`, three lines**: a frame that breaks off. The first pushes the
  bits that came, marked so that the host can see how many, as its header
  says. The second pushes nothing.
- **`i2c_target`, two lines**: the clock stretching named above, and a read
  that begins while the RX FIFO is full, where the first drops the address
  byte and sets RX_OVF and the second holds SCL for 930 us and loses
  nothing.

### One thing the second writers did that no first program does

Two of them used the CRC instruction with POLY 1 or 2 as an XOR of one bit:
for the parity in `uart_rx_parity` and for a flag in `can_rx`. The first
programs were written before the instruction was there and keep the same
state in two copies of a loop.

## Does the comparison notice a wrong program?

A comparison that never says "different" would call every pair the same. So
`wrong_first.py` puts wrong versions of the first program in its place and
runs the short comparison against the second program: 20 of the one-change
versions that `verification/wrong-programs/run.py` makes of each of the six,
drawn with a fixed seed. The first program's own tests play no part.
`wrong-first.txt` is the result.

| Program | tried | the comparison says "different" | a limit is broken | only a number changes | not noticed |
|---|---|---|---|---|---|
| `uart_rx_parity` | 20 of 83 | 17 | 0 | 0 | 3 |
| `rc5_rx` | 20 of 98 | 11 | 0 | 4 | 5 |
| `bmc_tx` | 20 of 132 | 14 | 1 | 5 | 0 |
| `can_rx` | 20 of 120 | 16 | 0 | 3 | 1 |
| `ps2_tx` | 20 of 141 | 11 | 0 | 5 | 4 |
| `i2c_target` | 20 of 282 | 8 | 1 | 1 | 10 |
| all | 120 | 77 | 2 | 18 | 23 |

For 77 of the 120 the comparison says so itself: a line that was `same`
becomes DIFF, there are more DIFF lines, or the run stops. For 2 more, a
note says that a limit of the definition is NOT KEPT. For 18 only a number
or a byte changes, in a note or in a line that was DIFF before: a time of
115 us becomes 113 us. Someone who holds the report against `results.txt`
sees that, as the test does, but the comparison does not call it a
difference. 23 leave the report as it was. 14 of those are one tick more at
some word, which often changes nothing that the protocol sees.

For `rc5_rx`, which has a list of the wrong versions its own tests let
pass, the two can be set side by side. The comparison leaves five of the 20
unnoticed. The program's tests catch four of those five, and the fifth is
on the list as a change that makes no difference. Those tests catch 93 of
all 98.

So the comparison is a second look at how the protocol was read, and not a
replacement for a program's tests. It is weakest for `i2c_target`, where it
says "different" for 8 of 20.

## What this does not show

- Both writers are Claude. A misreading that the model brings to a protocol
  whatever it is given would be in both programs and would not show here.
- The definition was taken from the documents by a reader, not copied, and
  has gaps: the end of a BMC frame, which half of an RC-5 bit has the burst,
  and CAN's bit segments were filled in by the second writers from what they
  knew, and each says so in its NOTES.md.
- Two definitions do not come from the standard itself. For USB Power
  Delivery the standard's chapter on the line code was not reached, and the
  definition is from four data sheets of chips that restate it. For PS/2
  there is no standard, and the definition is from the page that is
  commonly used. Each definition.md begins with what was read.
- The sheet was written from the first program's header. It gives the pins
  and the host's bytes, so those are not tested here: a first program with
  the wrong pin would get a second program with the same wrong pin.
- That a second writer saw nothing else rests on its folder, its
  instruction and the list of opened files in its NOTES.md. One of the six
  said in its last message to the session that it had been given
  background text about the project at its start, with nothing in it about
  another program. That message was not kept: no NOTES.md has it, and which
  of the six it was is not recorded.
- Six of the 45 programs that Claude wrote were done.
- A `same` line is as strong as its inputs. The review of 12-29 found two
  that were too weak, as said above; others may be.
- The comparison runs on the model, which `verification/model` proves equal
  to the RTL. No second program was run on the chip.

## Running it

    python verification/two-writers/compare.py              about 1.5 minutes
    python verification/two-writers/compare.py can_rx       one case
    python verification/two-writers/compare.py --full       the long sweeps: 20 minutes with the six cases as six processes
    python verification/two-writers/wrong_first.py          the 120 wrong first programs: 10 minutes on 4 cores

A second writer's own tests run from its folder, which held a copy of
`mockingbird/` then:

    cd verification/two-writers/can_rx && PYTHONPATH=../../.. python try_frames.py

`i2c_target/try_broken.py` copies that folder by its path and does not run
this way.

A change to one of the six programs changes `results.txt`: run the first
line, read the lines that changed, and commit the new file with the program.
