# Brief: programs/swd.s

Jamie writes this program. Claude wrote the simulated debug port, the tests
and this brief, not the program.

## Goal

Be the host on a Serial Wire Debug link: the two wires a debugger uses to
reach an Arm microcontroller. This is row 8 of `docs/flexibility-probe.md`.
The probe expected a bit pump of 15 to 20 words, with the host looking at
every acknowledge between packets. This program does more of the protocol in
the engine: it turns the line around, reads the acknowledge, decides by
itself whether a data phase follows, and runs it. The host sends a request
and gets an answer.

No program you have written needs more than 32 words. This one will, so it
is your first to live in both pages of program memory.

The pins are two that no program in `programs/` uses, so that SWD can run
beside any of them: SWCLK on output 6 and SWDIO on pad 12.

## The protocol

- Two lines. SWCLK is the host's, always. SWDIO is shared: the host drives
  it for the request and for write data, the target drives it for the
  acknowledge and for read data. SWDIO has a pull-up, so it reads 1 when
  nobody drives it.
- Both sides drive SWDIO push-pull. Two drivers at once is a short circuit.
  The protocol leaves one clock cycle with nobody driving at each change of
  direction: the turnaround.
- Every bit has one rising edge of SWCLK. The target takes a bit from the
  host at the rising edge. The target changes its own bit just after a
  rising edge, and the host has to read it before the next one. Arm's own
  probe firmware does a written bit as "set SWDIO, clock low, clock high"
  and a read bit as "clock low, sample SWDIO, clock high".
- Everything goes least significant bit first.
- A packet starts with a request of eight bits:

  | Bit | Name | Value |
  |---|---|---|
  | 0 | Start | 1 |
  | 1 | APnDP | 0 for a debug port register, 1 for an access port register |
  | 2 | RnW | 1 for a read, 0 for a write |
  | 3, 4 | A2, A3 | bits 2 and 3 of the register address |
  | 5 | Parity | 1 when bits 1 to 4 hold an odd number of ones |
  | 6 | Stop | 0 |
  | 7 | Park | 1, and the host stops driving after it |

- Then one turnaround cycle, then the target sends three acknowledge bits:
  1 0 0 is OK, 0 1 0 is WAIT, 0 0 1 is FAULT. With no target, or one that
  did not accept the request, the pull-up gives 1 1 1.
- After OK to a read the target sends 32 data bits and one parity bit (1
  when the data holds an odd number of ones), then lets go.
- After OK to a write the target lets go, and after one turnaround cycle the
  host sends 32 data bits and the parity bit.
- After WAIT or FAULT the target lets go and there is no data.

The three packets, one column per rising edge of SWCLK, counted from the
start bit. A bit the chip drives is taken at its edge. A bit the target
drives appears after the edge before it and has to be read before its own.

```
read, OK      0 ... 7   8      9 10 11   12 ... 43   44       45      46
              request   turn   ack       data        parity   turn    next
on SWDIO      chip      -      target    target      target   -       chip

write, OK     0 ... 7   8      9 10 11   12     13 ... 44   45       46 ...
              request   turn   ack       turn   data        parity   idle, or next
on SWDIO      chip      -      target    -      chip        chip     chip

refused       0 ... 7   8      9 10 11   12     13
              request   turn   ack       turn   next
on SWDIO      chip      -      target    -      chip
```

The target starts to drive after edge 8. It stops after the edge of its last
bit: edge 44 in a read, edge 11 otherwise.

Around the packets:

- A line reset is at least 50 cycles with SWDIO high, then at least two
  with it low.
- An idle cycle is a cycle with SWDIO low. A write only takes effect at a
  rising edge after the one of its parity bit, so something must follow it:
  the next packet or idle cycles. Before the host leaves SWCLK stopped it
  sends eight idle cycles.
- A target that also speaks JTAG is switched to SWD by a line reset, the 16
  bits 0xE79E and another line reset. A newer one that starts dormant needs
  a longer wake-up first.
- The first packet after a line reset has to be a read of DPIDR. A target
  that sees anything it does not understand stops answering until the next
  line reset.

Timing. Arm's architecture specification (IHI 0031) gives no times for SWD.
The one table I found is in Arm's guide to its DSTREAM probe (document
100956, table 2-2), and Microchip prints the same numbers as the SWD timing
of the SAM D20 (DS60001504, table 34-48). With the 50 ns of the project's
margin rule (`docs/decisions.md`, 11-25-2026) and one clock being 20 ns:

| Time | From, to | Arm's table | With 50 ns | Clocks | Name in the tests |
|---|---|---|---|---|---|
| SWCLK high | rising to falling | 10 ns | 60 ns | 3 | `high` |
| SWCLK low | falling to rising | 10 ns | 60 ns | 3 | `low` |
| Set-up | SWDIO steady before a rising edge, chip driving | 4 ns | 54 ns | 3 | `setup` |
| Hold | SWDIO steady after a rising edge, chip driving | 1 ns | 51 ns | 3 | `hold` |

No table says how long a target takes to put its bit on the line after the
rising edge. The simulated debug port has a delay for that, and the tests
try every delay from 0 to 400 ns. That number is Claude's choice: a few
times what a slow part with a cable and a level shifter would need. It gives
four more times, all for the changes of direction and the bits you read:

| Time | From, to | Clocks | Name in the tests |
|---|---|---|---|
| Release | the chip stops driving, to edge 8 | 3 or more | `release` |
| Regain | edge 11 (write, refused) or edge 44 (read), to the chip driving again | 23 or more | `regain` |
| Sample, early side | the edge before a target bit, to the moment your `IN` takes it from the pin | 23 or more | `sample_after` |
| Sample, late side | that moment, to the bit's own edge | 3 or more | `sample_before` |

23 clocks is the 400 ns plus the 3 clocks of margin.

## The host commands

The host pushes bytes to the TX FIFO. A command is:

| Byte | Meaning |
|---|---|
| `N` | `N + 1` raw bytes follow, 1 to 256 of them |
| the raw bytes | each goes out on SWDIO, least significant bit first, one cycle per bit, the chip driving |
| `T` | what happens next: `0`, `T_READ` or `T_WRITE` |

`T_READ` and `T_WRITE` are two values of your choice, different from each
other and from 0. They go into the table at the top of `tests/test_swd.py`.

**T is 0.** The command is over. The program waits for the next `N`.

**T is T_READ.** The last raw byte was the request of a read. The program
stops driving SWDIO, gives the turnaround cycle, reads the three acknowledge
bits and pushes them as one byte. If that byte is OK it reads the 32 data
bits and pushes four bytes, reads the parity bit and pushes one byte, gives
the last turnaround cycle and drives SWDIO again. If it is not OK it gives
one turnaround cycle and drives SWDIO again.

**T is T_WRITE.** The last raw byte was the request of a write, and the host
has six more bytes ready: `d0 d1 d2 d3 p 0`. The program does the same up to
the acknowledge byte. If it is OK: one turnaround cycle, drive SWDIO, then
`d0` to `d3` and `p` go out as five raw bytes, and the last byte is read as
a `T`. It is always 0, so the command ends. Bit 0 of `p` is the parity bit.
Its other seven bits are 0 and become seven idle cycles. If the acknowledge
is not OK: one turnaround cycle, drive SWDIO, and the six bytes are pulled
and thrown away without a clock.

What the host pops:

| Byte | When | Value |
|---|---|---|
| acknowledge | after every `T_READ` and `T_WRITE` | the three bits in bits 5, 6 and 7 in the order they arrived, the rest 0: `0x20` OK, `0x40` WAIT, `0x80` FAULT, `0xE0` nobody |
| data, four bytes | after OK to a read | bits 0 to 7 of the word first |
| parity | after the data | `0x80` or `0x00`: the parity bit in bit 7 |

The host does the rest. It builds the request with its parity, computes the
parity of write data, checks the parity of read data, sends line resets and
idle cycles as raw bytes, and repeats a packet after a WAIT. Requests the
tests use: `0xA5` read DPIDR, `0x81` write ABORT, `0x8D` and `0xA9` read and
write CTRL/STAT, `0xB1` write SELECT, `0xBD` read RDBUFF.

A session, with R for `T_READ` and W for `T_WRITE`:

| Host pushes | Meaning | Host pops |
|---|---|---|
| `7 FF FF FF FF FF FF FF 00 0` | line reset, then 8 idle cycles | |
| `0 A5 R` | read DPIDR | `20 77 34 01 4C 80` |
| `0 A9 W 00 00 00 50 00 0` | write 0x50000000 to CTRL/STAT | `20` |
| `0 8D R` | read CTRL/STAT | `20 00 00 00 F0 00` |
| `0 00 0` | 8 idle cycles | |

The debug port in that session has DPIDR 0x4C013477, which has an odd number
of ones.

## What you have to work with

- One clock is 20 ns (50 MHz). A tick is CLKDIV clocks. Each instruction
  takes one tick, plus its `[delay]` of 0 to 15 more ticks.
- A pin changes at the end of the tick that writes it. An input is seen two
  clocks late: the value an `IN` shifts in is the one the pin had two clocks
  before the end of the `IN`'s tick.
- SWDIO is push-pull here, not open drain as in the I2C programs.
  `SETP DIR SWDIO, 1` drives the pad with the level last written to it,
  `SETP DIR SWDIO, 0` lets go, and `OUT PIN` writes the level.
- `.cfg SHIFT 3` makes `OUT` and `IN` both work least significant bit first.
  `IN` shifts in from the top of ISR, so three bits shifted in alone sit in
  bits 5 to 7. `PUSH` clears ISR, and so does a CLR.
- The engine has no parity and cannot test one bit of a register. It can
  test X or Y for zero, and whether X and Y differ. `SET` loads 0 to 127.
- Program memory is 64 words in two pages of 32 (`docs/isa-v1.md`). The
  program counter runs from word 31 on to word 32 and from word 63 on to
  word 0. A `JMP` stays in its page, and the assembler refuses one that does
  not. START can point at any word. `.cfg START` takes a number, not a
  label.
- The FIFOs hold 16 bytes each. The host moves one byte per 196 clocks, in
  one direction per frame, so it is slower than your SWCLK will be and the
  program waits for it between bytes. That is expected.
- You should need only `PULL`, `PUSH`, `MOV`, `SET`, `SETP PIN`,
  `SETP DIR`, `OUT PIN`, `IN PIN`, `JMP` and `NOP`.
- `programs/jtag.s` is the closest example of yours for taking orders from
  the host and for a clock made with `SETP`, `programs/i2c_pump.s` for a line
  that changes direction. Claude's `programs/mdio_controller.s` has a
  push-pull line with a turnaround, and Claude's `programs/i2c_target.s` is
  the one program in two pages so far.

## Requirements

- File `programs/swd.s` with `.pin SWCLK 6`, `.pin SWDIO 12`,
  `.cfg SHIFT 3`, your `.cfg CLKDIV` and your `.cfg START`. 64 words or
  fewer.
- The commands and the popped bytes exactly as above, and the numbers of
  rising edges exactly as in the three packets: 46 for a read that got OK,
  13 for a refused packet, 13 up to the first data bit of a write.
- Packets work back to back, with no idle command between them, in every
  order of read and write. After a read or a refused packet the next start
  bit is at the next rising edge. After a write it comes after the seven
  idle cycles of `p`.
- The eight times in the two tables, each with at least the clocks given.
  For the last four that means: they hold for a target that answers at once
  and for one that answers 400 ns late.
- SWDIO is never driven while the target drives it, with the `release` and
  `regain` distances on either side.
- The SWCLK period between two bits of the same byte, sent or read, is 50
  clocks or less: 1 MHz or faster.
- The program waits for the host only in a blocking `PULL` or `PUSH`. The
  host may be late with any byte and may leave popped bytes waiting until
  the RX FIFO is full. The link has to survive both: SWCLK stands still
  while the program waits, and nothing is lost.
- After a CLR the program gives SWCLK no rising edge until a command comes
  (it may bring SWCLK low once), drives SWDIO and waits for a command. A
  CLR in the middle of a packet, then a line reset and a read of DPIDR,
  works.
- A write refused with WAIT or FAULT leaves nothing behind in the TX FIFO:
  the next command is read as a command.

Not asked for: sticky overrun mode (ORUNDETECT, where a data phase follows
even after WAIT or FAULT), multi-drop SWD (SWD protocol version 2, selected
with TARGETSEL), SWO, and SWCLK faster than about 1.9 MHz.

## A question to start from

Draw the three packets of the diagram under each other on paper and mark
which stretches are the same in all three. Then add the page rule: a `JMP`
cannot leave its page, and there is one way from page 0 to page 1 and one
way back. Which stretches does each page need for itself, and which can it
reach only by running off its end? Decide that before you write a word.

## Count before you run

Fill this in for your program. The first table is the one that is easiest to
get wrong by one.

| Packet | Rising edges | Yours |
|---|---|---|
| Read, OK: start bit to last turnaround, both included | 46 | |
| Write, OK: start bit to parity bit, both included | 46 | |
| Refused: start bit to last turnaround, both included | 13 | |

| Time | Instructions | Ticks | Clocks at your CLKDIV | Needs |
|---|---|---|---|---|
| SWCLK high, the shortest anywhere | | | | 3 or more |
| SWCLK low, the shortest anywhere | | | | 3 or more |
| Set-up of a bit you send | | | | 3 or more |
| Hold of a bit you send, the last bit of a byte included | | | | 3 or more |
| Release: letting go of SWDIO to edge 8 | | | | 3 or more |
| Sample, early side: for the first acknowledge bit and for a data bit | | | | 23 or more |
| Sample, late side | | | | 3 or more |
| Regain after edge 11 | | | | 23 or more |
| Regain after edge 44 | | | | 23 or more |
| SWCLK period between two bits of a byte you send | | | | 50 or less |
| SWCLK period between two bits of a byte you read | | | | 50 or less |

| | Words |
|---|---|
| Page 0 | |
| Page 1 | |
| START | |

## Check your work

```
.venv/bin/python -m mockingbird.asm programs/swd.s
.venv/bin/python -m pytest tests/test_swd.py -q
```

The first prints your listing. The second runs your program in the model
against a simulated debug port, with the host paced as the real port is. The
debug port is strict: it counts every rising edge, answers nothing after a
request it did not expect, and reports any clock in which both sides drove
SWDIO.

While `programs/swd.s` is missing or holds no instruction, every test
reports "skipped". After that each fails with one message until `T_READ`
and `T_WRITE` are in the table at the top of `tests/test_swd.py`. That is
the only table: the chip tests below read it too.

The tests, by name:

- `test_program_header`: the two pins, `SHIFT 3`, a CLKDIV and a START, 64
  words or fewer;
- `test_after_a_clr_swclk_is_still_and_swdio_is_driven`: before any command
  SWCLK does not rise and SWDIO is driven;
- `test_the_session_of_the_brief`: the session from the table above, checked
  at the host, at the debug port and on the wires by a decoder that does not
  know the model;
- `test_edge_counts`: 46, 46 and 13 rising edges, the first table of "Count
  before you run", counted for one command at a time;
- `test_two_packets_back_to_back`: every order of read and write, with no
  idle command between the two;
- `test_a_long_run_back_to_back`: access port writes and reads with random
  data of both parities, a random delay at the debug port and a random pace
  of the host;
- `test_a_refused_packet` and `test_nobody_on_the_wire`: WAIT and FAULT to a
  read and to a write, and a request nobody answers. The acknowledge byte,
  13 edges, nothing left in the TX FIFO, and the next packet answered;
- `test_fault_after_a_write_with_a_wrong_parity_bit`: bit 0 of `p` reaches
  the wire as the host gave it;
- `test_the_eight_times`: the eight times, measured on the wires, with the
  debug port answering at every delay from 0 to 400 ns. When one is too
  short the error names the time, what was measured and what it needs;
- `test_swclk_is_1_mhz_or_faster_inside_a_byte`: the SWCLK period between
  two bits of a byte, sent and read;
- `test_a_host_that_is_late_with_every_byte`,
  `test_three_reads_while_the_host_pops_nothing` and
  `test_the_host_stops_in_the_middle_of_a_write`: a slow host, one that pops
  nothing until the RX FIFO is full, and one that stops in the middle of
  the six bytes of a write;
- `test_a_clr_in_the_middle_of_a_packet`: a CLR in the data of a read and of
  a write, then a line reset and a read of DPIDR. That line reset is 120
  cycles long, because the simulated debug port finishes the packet it was
  in before it looks for a line reset.

Then the chip. In `test/`:

```
make
make UNIT=swd
```

The first has `test_swd_chip.py` among the chip tests, with three tests.
`swd_session_matches_model` runs the session on the RTL against the same
simulated debug port, 400 ns late, and compares the three pins with the
model clock for clock. `swd_reads_dpidr_while_another_engine_sends_uart` has
SWD on one engine while another sends UART. In
`sigrok_reads_the_swd_session` sigrok's SWD decoder has to print the same
packets. It is skipped where `sigrok-cli` is not installed.

The second runs `test_swd_opendap.py` against OpenDAP, an open-source debug
port in Verilog that Claude did not write (`test/opendap/`): the wake-up
from dormant and a read of DPIDR, reads and writes back to back, WAIT to a
read and to a write, FAULT after a wrong parity bit and ABORT, and a CLR in
the middle of a read. Each runs twice, with OpenDAP answering at once and
400 ns late.

## If you get stuck

Read this only after a real attempt.

The engine cannot compare a register with a number in one instruction. It
can test whether X and Y differ, and `SET` costs a word each time. You
choose `T_READ` and `T_WRITE`. A value that is already in a register costs
nothing to compare with.

Sending the five bytes of a write is the same job as sending `N + 1` raw
bytes.

`JMP X--` with X = n goes round n + 1 times.

The program is a ring: word 63 runs on into word 0. START can point at any
word, so code that runs once after a CLR does not have to sit at word 0.
`NOP` moves a block to where it has to be.

In a read the parity bit is a bit like the 32 before it. Count its rising
edge.

## Afterwards

Note the words in each page, your CLKDIV with the SWCLK rate it gives, the
two T values and why you chose them, and what was awkward. Those go into row
8 of `docs/flexibility-probe.md`.
