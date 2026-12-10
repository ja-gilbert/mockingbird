# Brief: programs/i2c_pump.s

Jamie writes this program. Claude wrote the read target, the tests and this
brief, not the program.

## Goal

Read from an I2C device: write a pointer byte, send a repeated START, read
bytes back. This is row 5 of `docs/flexibility-probe.md`. The write program
`programs/i2c_master.s` is 31 of 32 words and cannot read, so a whole read
transaction does not fit in one program.

This program does not run a transaction. The host does, one piece at a time.
The program knows three pieces: a START, a STOP, and "shift n bits". It is a
pump, like `programs/jtag.s`, with the I2C timing built in.

## The protocol

- Two lines, SDA and SCL, each with a pull-up. Any device may pull a line
  low. Nobody drives one high. Idle is both lines high.
- SDA changes only while SCL is low and is read while SCL is high. Bytes go
  most significant bit first.
- A START is SDA falling while SCL is high. A STOP is SDA rising while SCL is
  high. A repeated START is a START with no STOP before it: the transaction
  carries on with a new address byte.
- Every ninth bit is the ACK bit. Whoever received the byte pulls SDA low to
  acknowledge it.
- In a read the target puts eight bits on SDA and the controller keeps SDA
  released. The controller then sends the ACK bit: low to ask for another
  byte, released after the last one.
- A target may hold SCL low to gain time. A controller that releases SCL has
  to wait until SCL really is high.

Minimum times from the I2C specification:

| Time | From, to | 100 kHz | 400 kHz | Name in the tests |
|---|---|---|---|---|
| SCL low | SCL falling to SCL rising | 4.7 us | 1.3 us | `low` |
| SCL high | SCL rising to SCL falling, around a data bit | 4.0 us | 0.6 us | `high` |
| START hold | SDA falling to SCL falling | 4.0 us | 0.6 us | `hd_sta` |
| Repeated START set-up | SCL rising to SDA falling | 4.7 us | 0.6 us | `su_sta` |
| STOP set-up | SCL rising to SDA rising | 4.0 us | 0.6 us | `su_sto` |
| Data set-up | SDA changing to SCL rising | 0.25 us | 0.1 us | `su_dat` |
| Bus free | a STOP to the next START | 4.7 us | 1.3 us | `buf` |
| SCL period | one SCL rise to the next | 10 us | 2.5 us | `period` |

A released line is brought up by its pull-up, and that takes time: up to
1000 ns at 100 kHz and up to 300 ns at 400 kHz. SCL high, repeated START
set-up and STOP set-up are measured from the moment SCL is high, not from the
moment it was released.

The project's margin rule (`docs/decisions.md`, 11-25-2026) asks for 50 ns
more than each number in the table, the SCL period included.

## The host commands

The host pushes command bytes to the TX FIFO.

| Byte | Command | What the program does |
|---|---|---|
| 9 | START | Release SDA, release SCL, wait for SCL to be high, pull SDA low, pull SCL low. |
| 0 | STOP | Pull SDA low, release SCL, wait for SCL to be high, release SDA. |
| 1 to 8 | Shift that many bits | Pull one more byte: the data, most significant bit first. For each bit: put it on SDA while SCL is low (1 releases, 0 pulls low), release SCL, wait for SCL to be high, sample SDA, pull SCL low. After the last bit push one byte holding the sampled bits, right-aligned. |

Other values are not used.

The host builds everything else out of these. One byte written is `8`, the
byte, `1`, `0x80`, and gives two results: the byte as it was on the bus and
the ACK bit, 0 for acknowledged. One byte read is `8`, `0xFF`, and gives the
byte. The host then answers with `1`, `0x00` to ACK or `1`, `0x80` to NACK.
The read the tests use:

| Host pushes | Meaning | Host pops |
|---|---|---|
| `9` | START | |
| `8 0xA0 1 0x80` | address 0x50, write | `0xA0 0x00` |
| `8 0x10 1 0x80` | the pointer byte | `0x10 0x00` |
| `9` | repeated START | |
| `8 0xA1 1 0x80` | address 0x50, read | `0xA1 0x00` |
| `8 0xFF 1 0x00` | read a byte, ACK it | `0xC5 0x00` |
| `8 0xFF 1 0x80` | read a byte, NACK it | `0x3A 0x01` |
| `0` | STOP | |

## What you have to work with

- One clock is 20 ns at 50 MHz and 16.7 ns at 60 MHz. A tick is CLKDIV
  clocks. One program serves both modes and both clocks. Only CLKDIV
  changes, so you choose four values.
- Each instruction takes one tick, plus its `[delay]` of 0 to 15 more ticks.
- A pin changes at the end of the tick that writes it. An input is seen two
  clocks late.
- Open drain as in `programs/i2c_master.s`: the pin levels stay 0, direction
  1 pulls the line low and direction 0 releases it.
- You should need only `PULL`, `PUSH`, `MOV`, `SET`, `SETP DIR`, `OUT DIR`,
  `IN PIN`, `WAIT PIN` and `JMP`.
- `.cfg SHIFT 0` makes `OUT` take the most significant bit first and makes
  `IN` shift in from the right. `PUSH` clears ISR.
- The FIFOs hold four bytes each. The host moves one byte per 196 clocks, in
  one direction per frame. A byte on the bus costs it four pushes and two
  pops, so at 400 kHz the host is slower than the bus and your program will
  wait for it between commands. That is expected.
- The spec is `docs/isa-v0.md`. `programs/i2c_master.s` is the closest
  example for the pins and the bit clock, `programs/jtag.s` for taking
  orders from the host.

## Requirements

- File `programs/i2c_pump.s` with `.pin SDA 8`, `.pin SCL 9`, `.cfg SHIFT 0`
  and your `.cfg CLKDIV`. 32 words or fewer.
- The three commands exactly as in the table above.
- START works from an idle bus and as a repeated START, where SCL is low and
  SDA may be low or high.
- Every command ends with SCL low, except STOP, which leaves both lines
  released.
- After a CLR the program releases both lines and waits for a command.
- The program waits for a command or a data byte in a blocking `PULL` and
  for room in the RX FIFO in a blocking `PUSH`. An empty TX FIFO or a full RX
  FIFO may pause the bus for any length, but only with SCL low or with the
  bus idle.
- No pad is ever driven high.
- Every time in the timing table at least 50 ns longer than its minimum, at
  100 kHz and at 400 kHz, at 50 MHz and at 60 MHz, each with the CLKDIV you
  choose for it. That includes the SCL period, so SCL never reaches the
  mode's rate.
- The same, with the 50 ns, when SCL takes any time up to 1000 ns (100 kHz)
  or 300 ns (400 kHz) to rise.
- Only the timing may depend on CLKDIV. Some tests run your program at
  CLKDIV 2 to keep them short, and it has to give the same bytes there.

## A question to start from

For each of the three commands, write down the level of SDA and of SCL when
the command starts and when it ends. Then mark every place where the program
may have to wait for the host. What do those places have in common, and what
would go wrong on the bus if one of them were different?

## Count before you run

Fill this in for your program. It is the whole exercise.

| Time | Instructions | Ticks | 100 kHz needs | 400 kHz needs |
|---|---|---|---|---|
| SCL low, between two bits of one shift | | | 4.7 us | 1.3 us |
| SCL low, from the last bit of a shift to a STOP | | | 4.7 us | 1.3 us |
| SCL low, from the last bit of a shift to a repeated START | | | 4.7 us | 1.3 us |
| SCL high | | | 4.0 us | 0.6 us |
| SCL period, the shortest | | | 10 us | 2.5 us |
| START hold | | | 4.0 us | 0.6 us |
| Repeated START set-up | | | 4.7 us | 0.6 us |
| STOP set-up | | | 4.0 us | 0.6 us |
| Data set-up, the shortest | | | 0.25 us | 0.1 us |
| Bus free, a STOP to the next START | | | 4.7 us | 1.3 us |

Count rows two, three and ten with the next command already waiting in the
FIFO. That is the fastest your program can go, and it is what the bus has to
survive.

Rows four, seven and eight start when SCL goes high. Your program cannot see
that moment. It can only count from the tick in which it found SCL high. For
each of the three, work out the shortest the time can get when SCL rises
slowly, and use that number, not the count with ideal edges.

Then the dividers. Add the 50 ns of the margin rule to every number in the
two right-hand columns. For each line find the row that then needs the most
clocks per tick. That row sets CLKDIV.

| Clock | Mode | The row that decides | CLKDIV | SCL rate it gives |
|---|---|---|---|---|
| 50 MHz | 100 kHz | | | |
| 50 MHz | 400 kHz | | | |
| 60 MHz | 100 kHz | | | |
| 60 MHz | 400 kHz | | | |

The four values go into the `CLKDIV` table at the top of
`tests/test_i2c_read.py`. Your `.cfg CLKDIV` is one of them.

## Check your work

```
.venv/bin/python -m mockingbird.asm programs/i2c_pump.s
.venv/bin/python -m pytest tests/test_i2c_read.py tests/test_i2c_late_target.py -q
```

The first prints your listing. The second runs your program in the model
against a target that can be read, with the host paced as the real port is:

- the read from the table above, checked at the target, at the host and on
  the bus by a decoder that does not know the model;
- the bus timing in all four cases. A case fails with a message until its
  CLKDIV is in the table. A time has to be 50 ns inside its minimum. When
  one is not, the error names the time, what was measured and the minimum;
- the same timing with SCL slow to rise: every rise time the mode allows,
  one clock apart. The error also names the rise time that was worst;
- a target that stretches the clock before a data bit, before a repeated
  START and before a STOP;
- an address nobody answers;
- a slow host that pops late, so that both FIFOs make your program wait;
- START twice in a row, so that the second one begins with both lines low;
- a CLR in the middle of a transaction;
- a target that answers late, in `tests/test_i2c_late_target.py`: at the
  longest data valid time in all four cases, and at CLKDIV 4 at every time
  before SCL is high. Its table says the SCL low of your bit loop is 7
  ticks. With another count the error names both numbers: change the table.

No test has a time limit that depends on your program's speed. A run ends
when your program has stopped in a `PULL`, a `PUSH` or a `WAIT` and nothing
is left that could wake it. If a test reports that the program "ran 16384
ticks without taking or returning a byte", it is in a loop.

Then the chip. In `test/`:

```
make
```

`i2c_read_with_repeated_start_matches_model` runs the same read on the RTL
at CLKDIV 2 and compares both lines with the model, clock for clock.
`i2c_read_from_a_late_target_matches_model` does the same at CLKDIV 10 from
a target that answers 980 ns after SCL falls. Until the file exists all of
these report "skipped".

## If you get stuck

Read this only after a real attempt.

The engine cannot compare a register with a number in one instruction. It
can test X for zero, and it can test whether X and Y differ. Three kinds of
command need two tests.

`JMP X--` with X = n goes round n + 1 times.

The program never needs to know whether a bit is being written or read. Look
at what the host pushes for a read.

A data bit and the direction bit that puts it on the bus are opposites.
`programs/i2c_master.s` deals with that once per byte.

## Afterwards

Note the word count, your four CLKDIV values with the SCL rate each gives,
and what was awkward. Those go into row 5 of `docs/flexibility-probe.md`.
