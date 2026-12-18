# Brief: programs/spi_target.s

Jamie writes this program. Claude wrote the simulated controller, the tests
and this brief, not the program.

## Goal

Be the target on an SPI bus. Another device owns CS and SCK and clocks bytes
in and out. Your program answers. This is row 6 of
`docs/flexibility-probe.md`, judged on paper so far as "fits awkwardly".

Every program in `programs/` up to now sets its own pace with CLKDIV and
delays, or follows a clock a thousand times slower than the chip. This one
has no pace of its own, and the clock it follows is only a few times slower
than the chip's. The controller never waits, so the time your program takes
between an SCK edge and its answer is the whole problem.

The pins are chosen for the bridge demo that comes later: the outputs of
`programs/spi_master.s` (CS 2, SCK 3, MOSI 4) wire straight to your inputs 2,
3 and 4, and your MISO returns to its input 0.

## The protocol

- Four lines. The controller drives CS, SCK and MOSI. The target drives MISO.
- Mode 0. SCK rests low. Each side puts a bit on its data line while SCK is
  low, and reads the other side's line at the rising edge.
- Bytes go most significant bit first, eight bits each, in both directions
  at once: every SCK pulse moves one bit each way. The eight pulses that
  carry one byte each way are called a slot below.
- CS low marks a frame. A frame holds any number of slots, with or without a
  pause between them. The controller may also stop SCK anywhere for as long
  as it likes and then carry on.
- The first bit of a byte has no falling edge of its own before it. It has to
  be on MISO before the first rising edge of the slot.

What the simulated controller does, with T its SCK period:

| Time | From, to | Length |
|---|---|---|
| CS set-up | CS falling to the first rising SCK edge | T |
| SCK low, SCK high | | T/2 each, or longer |
| MOSI | changes when SCK falls; the first bit comes with CS falling | still from T/2 before each rising edge to the falling edge after it |
| CS hold | the last falling SCK edge to CS rising | T/2 |
| CS high | between frames | T or longer |

What it needs from you: MISO changes only while SCK is low, and a bit is on
MISO before the rising edge that reads it. The project's margin rule
(`docs/decisions.md`, 11-25-2026) turns "before" into "at least 50 ns
before".

## What you have to work with

- One clock is 20 ns at 50 MHz and 16.7 ns at 60 MHz. 50 ns is three whole
  clocks at both.
- A tick is CLKDIV clocks. Each instruction takes one tick, plus its
  `[delay]`. You choose CLKDIV.
- An input is seen two clocks late: a level that is on the pin before clock
  edge t is seen by the instruction that executes at edge t + 2. A pin has
  its new level from the edge that completes the instruction that writes it.
- The tests count the way a controller would: from the clock in which SCK
  changes to the first clock in which MISO has its new level. The smallest
  that can be is four clocks, the number in note 6 of the probe.
- `WAIT PIN` watches one pin. Only `WAIT`, a blocking `PULL` and a blocking
  `PUSH` can hold the program still.
- `PULL NOBLOCK` on an empty TX FIFO copies X into OSR. `PUSH NOBLOCK` on a
  full RX FIFO drops the byte, sets RX_OVF and still clears ISR.
- `.cfg SHIFT 0` makes `OUT` take the most significant bit first and makes
  `IN` shift in from the right.
- The FIFOs hold four bytes each. The host moves one byte per 196 clocks, in
  one direction per frame, so a byte each way costs it 392 clocks. A slot at
  1 MHz takes 400. Faster than that, the host cannot keep up for long.
- You should need only `WAIT PIN`, `IN PIN`, `OUT PIN`, `PULL NOBLOCK`,
  `PUSH NOBLOCK`, `SET`, `MOV` and `JMP`.
- The spec is `docs/isa-v0.md`. `programs/ps2_rx.s` is the closest example
  for a clock the other side owns, `programs/uart_rx.s` for a receiver that
  must not block, `programs/spi_master.s` for the other end of this bus.

## Requirements

- File `programs/spi_target.s` with `.pin CS 2`, `.pin SCK 3`, `.pin MOSI 4`
  in the input space and `.pin MISO 5` in the output space. SHIFT and CLKDIV
  are yours. 32 words or fewer. No chip change.
- Mode 0, most significant bit first, eight-bit bytes.
- Bytes out. Each slot sends the oldest byte in the TX FIFO. With nothing
  queued it sends a filler byte, the same one every time. You choose it. A
  byte pushed into an empty FIFO goes out in the next slot or the one after.
- Bytes in. Every byte clocked in is pushed as soon as its eighth bit is in.
  The last byte of a frame does not wait for the next frame. If the RX FIFO
  is full the byte is dropped with RX_OVF set, the transmit side carries on,
  and the next byte is still received correctly.
- MISO changes only while SCK is low. Every bit is on MISO at least 50 ns
  before the rising edge that reads it. That includes the first bit of a
  frame and the first bit of every byte when there is no pause between
  bytes.
- Every bit is read from MOSI at least 50 ns before the falling edge that
  moves it on. This is the same margin rule on the input side: the
  controller promises MOSI only up to that edge.
- Speed. You state the shortest SCK half period, in clocks, at which all of
  the above holds. It has to be 25 or less, which is 1 MHz at 50 MHz. The
  program has to work at that speed, at any slower one, and with a clock
  that pauses.
- CS is used once. After a start the program takes no part in a frame that
  is already under way: nothing from it is received and no queued byte is
  spent on it. The program waits for CS high and then for CS low. After that
  it counts bytes.

Two limits are accepted and are not yours to solve. A frame cut off in the
middle of a byte leaves the program out of step until the host sends CLR and
RUN. And MISO is always driven, so the bus cannot be shared with a second
target.

## A question to start from

Draw SCK for the last two bits of one byte and the first two of the next,
with no pause. Mark every moment by which a new bit has to be on MISO. Then
mark where a byte has to leave the TX FIFO and where one has to go into the
RX FIFO. How much time is there between the earliest point at which that
FIFO work can start and the next mark?

## Count before you run

Fill this in for your program. It is the whole exercise.

| Stretch | Instructions | Ticks | Clocks: ticks x CLKDIV, plus 2 in rows one to three only |
|---|---|---|---|
| SCK falling to the new bit on MISO, inside a byte | | | |
| SCK falling to the new bit on MISO, from the last bit of a byte to the first of the next | | | |
| CS falling to the first bit of a frame on MISO | | | |
| SCK rising to MOSI sampled | | | |
| SCK rising to waiting for the falling edge, inside a byte | | | |
| SCK rising to waiting for the falling edge, after the last bit of a byte | | | |

Rows one to three run from an edge on an input to the new level on MISO.
Count from the `WAIT` that sees the edge through the `OUT` that puts the bit
on MISO, both included. In clocks that is the ticks times CLKDIV, plus the
two clocks of the synchronizer, because the edge is two clocks old when the
`WAIT` sees it. Rows one and two decide your half period: the larger of
them, plus the three clocks of the margin rule. Row three has a whole period
to fit in, margin included.

Rows four to six run from the rising edge to the program reading an input
again: MOSI in row four, SCK for the falling edge in rows five and six. Count
from the `WAIT` that sees the rising edge, through the `IN` in row four, and
up to but not including the `WAIT` for the falling edge in rows five and
six. In clocks that is the ticks times CLKDIV and nothing more. The rising
edge and the input read at the end both come through the synchronizer, so
its two clocks cancel. Row four, plus the three clocks of the margin rule,
has to be at most one half period, because MOSI moves on at the falling
edge. Rows five and six have to be at most one half period each. Over that,
the program answers the falling edge late by the difference, which adds to
row one or row two.

With CLKDIV above 1 an edge can come on any clock of a tick. The counts
above are the worst of those cases, and the MISO timing and MOSI margin
tests try them all.

| | Value |
|---|---|
| Shortest half period, in clocks | |
| SCK rate that gives at 50 MHz and at 60 MHz | |
| Filler byte, and where it comes from | |

The half period and the filler go into the table at the top of
`tests/test_spi_target.py`, as `HALF_PERIOD` and `FILL`.

## Check your work

```
.venv/bin/python -m mockingbird.asm programs/spi_target.s
.venv/bin/python -m pytest tests/test_spi_target.py -q
```

The first prints your listing. The second runs your program in the model on
the wires of a simulated controller, with the host paced as the real port
is:

- sixteen bytes each way in one frame, at 1 MHz and at your `HALF_PERIOD`,
  checked at the host, at the controller and on the wires by a decoder that
  does not know the model;
- frames of one and two bytes with a gap, so the bytes keep their order
  across frames;
- the MISO timing at your `HALF_PERIOD`, with no pause between bytes and
  with data that changes MISO on every bit. A tick slower than one clock is
  tried at every alignment against the bus, with the frames one clock later
  each time, and the worst one counts. When a bit is late the error names
  the frame, the byte and the bit, and the time that was measured. A
  `HALF_PERIOD` above 25 fails here too;
- the MOSI margin at your `HALF_PERIOD`. The controller holds each bit only
  until 50 ns before SCK falls and drives the opposite level from there to
  the edge, so a program that reads MOSI too late receives wrong bytes. The
  error says how many clocks before the edge your program read it. A slower
  tick is tried at every alignment here too;
- a clock that pauses, by one clock and by 100 us, in the low time and in
  the high time;
- an empty TX FIFO: your `FILL` in every slot, then three bytes pushed while
  the bus is idle;
- a full RX FIFO: two bytes dropped, RX_OVF set, the transmit side still
  running, and the next frame received whole;
- a start in the middle of a frame;
- a frame cut off in the middle of a byte, then CLR and RUN;
- 64 bytes each way in one frame at 1 MHz with the host feeding and emptying
  the FIFOs as fast as the port allows.

A test that needs `HALF_PERIOD` or `FILL` fails with a message until the
value is in the table. No test has a time limit that depends on your
program's speed. Every start is followed by 1024 ticks of idle bus, enough
for all 64 words at full delay, and a run ends when no byte has moved for
longer than the host and the program can take.

Then the chip. In `test/`:

```
make
```

`spi_target_frames_match_model` runs two frames at 1 MHz on the RTL and
compares MISO with the model on every clock. Until the file exists all of
these report "skipped".

## If you get stuck

Read this only after a real attempt.

Every tick between an edge and your answer is a clock the controller does
not wait for. This program wants the fastest tick and no delays.

The first bit of a byte cannot wait for a falling edge. It can go out as
soon as the byte is in OSR.

`JMP Y--` with Y = n goes round n + 1 times.

Nothing has to happen on MISO while SCK is high. The high time of a byte's
last bit is free time.

## Afterwards

Note the word count, your half period with the SCK rate it gives at 50 and
at 60 MHz, the filler, and what was awkward. Those go into row 6 of
`docs/flexibility-probe.md`. Note 6 there estimated four clocks of reaction
and roughly 5 MHz. Compare that with what you measured.
