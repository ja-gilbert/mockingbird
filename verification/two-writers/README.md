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
   - `TASK.md`, the same for all six;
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
   too fast and too slow, and broken input.

The second programs are not in `programs/` and are not part of the entry.

## Result

`results.txt` is the short run, which `tests/test_two_writers.py` repeats
and compares line for line. `results-full.txt` has the long sweeps as well.

**Inside the protocol the two programs of every pair do the same.** The table
sums up the `same` lines of `results-full.txt`.

| Program | words, first / second | The same from both |
|---|---|---|
| `uart_rx_parity` | 16 / 21 | all 256 bytes; each with a wrong parity bit; each with a stop bit of 0; 600 random frames good and bad; senders 2 % fast and slow |
| `rc5_rx` | 20 / 31 | 207 frames, extended commands among them; remote controls 10 % fast and slow; bursts 178 us longer and shorter |
| `bmc_tx` | 29 / 24 | 39 frames, three of them USB Power Delivery packets: the two lines are equal clock for clock from the first driven clock to the end of the last bit |
| `can_rx` | 26 / 31 | 130 frames acknowledged and 130 not: the same 1,352 and 1,327 bytes, every frame with a right CRC; senders 1 % fast and slow |
| `ps2_tx` | 32 / 64 | every corner of the device's clock times and three delays before it clocks; 256 bytes; a device that does not acknowledge |
| `i2c_target` | 64 / 64 | the 16 transfers of the first program's tests; 60 runs of random traffic with a second device on the bus; forty bytes with a late host |

The second writers never saw `mockingbird/can.py`, `irp.py`, `bmc.py`,
`ps2.py`, `uartx.py` or `i2c.py`, which build the frames for the first
programs' tests. Their programs read and write those frames correctly, so
this is also a check of those six files against a second reading of each
protocol.

**There are 25 lines where the two differ, and all of them are outside the
frames of the protocol**: broken input, the end of a frame, or a time for
which the definition gives only a limit. None is a frame format read wrongly
by either side. Grouped by what they say:

### The first program does less than the definition asks (stated in its header each time)

- **`i2c_target`, ten lines.** A START or STOP in the middle of a byte, and a
  read that the controller ends without a NACK. UM10204 says a device has to
  reset its bus logic at every START. The first program does not see these:
  it gets out of step, gives the host wrong bytes (`84 11 e1 56` where `84
  11 84 5a` was written), stops acknowledging, and after a read that ended
  without a NACK it holds the bus with no end. The second program handles
  all ten, also in 64 words. Its price: it holds SCL low at every ACK, and at
  400 kHz it moves SDA 300 ns after SCL falls, which is the limit with no
  margin, where the first keeps 360 ns.
- **`uart_rx_parity`, one line.** After a stop bit of 0 the first program
  waits for a high line. The 16550 takes the 0 for the next start bit and
  goes on. With the next frame straight after the bad one, the first program
  loses the frames that follow in 256 of 256 cases, the second in 1. The
  comment in the first program's test, that no receiver can tell where such
  a frame begins, says too much.
- **`ps2_tx`, one line.** With no device on the wires the first program
  holds DAT low and waits with no end. The definition gives the device 15
  ms to begin clocking. The second program gives up, lets the wires go and
  tells the host: after 15.1 ms by its writer's own measurement; the
  comparison looks once, after 40 ms.
- **`can_rx`, one line.** A dominant pulse of 100 to 500 ns on an idle bus
  makes the first program push 0xFF, an empty frame, which the host's reader
  throws away. The second pushes nothing.

### The second program does less

- **`rc5_rx`.** In stretches of random bursts the host's reader finds 25
  whole frames in what the second program pushed and 5 in what the first
  pushed.
- **`ps2_tx`.** With a device three times as fast as the protocol allows,
  the second program tells the host that every byte failed although the
  device took them. The first is right.

### The definition leaves it open, and both are inside its limits

- **`bmc_tx`, four lines**: how the line is let go after the last bit (2.2
  to 5.8 us, at most 23 allowed), the gap to the next frame (34.7 and 30.7
  us, at least 25) and what a late byte from the host does.
- **`rc5_rx`, three lines**: a frame that breaks off. The first pushes the
  bits that came, marked so that the host can see how many, as its header
  says. The second pushes nothing.
- **`can_rx`, one line**: how long the bus has to be free after a start
  before a frame is taken: 11 bit times and 8.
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

| Program | wrong versions tried | noticed |
|---|---|---|
| `uart_rx_parity` | 20 of 83 | 17 |
| `rc5_rx` | 20 of 98 | 15 |
| `bmc_tx` | 20 of 132 | 20 |
| `can_rx` | 20 of 120 | 19 |
| `ps2_tx` | 20 of 141 | 16 |
| `i2c_target` | 20 of 282 | 10 |

97 of 120 are noticed. Of the 23 that are not, 14 are one tick more at some
word, which often changes nothing that the protocol sees. The other nine
change something that the short comparison does not look at.

For `rc5_rx`, which has a list of the wrong versions its own tests let
pass, the two can be set side by side. The comparison misses five of the 20.
The program's tests catch four of those five, and the fifth is on the list
as a change that makes no difference. Those tests catch 93 of all 98.

So the comparison is a second look at how the protocol was read, and not a
replacement for a program's tests. It is weakest for `i2c_target`, where it
notices half.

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
  reported that it had been given background text about the project at its
  start, with nothing in it about another program.
- Six of the 43 programs that Claude wrote were done.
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
