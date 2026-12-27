# Brief: programs/uart_tx_fast.s and programs/uart_rx_fast.s

Jamie writes these two programs. Claude wrote the tests and this brief, not
the programs.

## Goal

UART at 921600 and 460800 baud, 8N1, both directions. This is row 2 of
`docs/flexibility-probe.md`: "fits after the delay fields are retimed",
marked "prove". Today the evidence is one test in `tests/test_probe.py` that
edits the shipped programs as text and moves 32 bytes each way at one
alignment. There is no program file, nothing on the chip, and nobody has
measured how far a sender may be off the rate.

Each program is small, 8 and 9 words in the shipped pair. The work is in the
counting: where the receiver looks at each bit, and what that does to the
senders it can follow.

## Why the shipped pair cannot do it

- One clock is 20 ns. At 921600 baud a bit is 54.25 clocks, at 460800 it is
  108.5.
- `programs/uart_tx.s` and `programs/uart_rx.s` spend 8 ticks on a bit, so a
  bit is 8 x CLKDIV clocks: 48 or 56 near 921600, never 54. 56 is 3.1 % slow,
  too far for a UART.
- 54 clocks is 0.47 % fast, which is fine, and 108 is the same at 460800. So
  the bit has to be a number of ticks that divides 54. The probe names one
  such split: 9 ticks at CLKDIV 6. You may pick another, if you can say why.

## What you have to work with

- A tick is CLKDIV clocks. Each instruction takes one tick, plus its
  `[delay]` of 0 to 15 more ticks.
- A pin changes at the end of the tick that writes it. An input is seen two
  clocks late, and a `WAIT` sees an edge up to one tick after it happened.
- The shipped pair is the starting point, and their headers explain every
  tick. Read the header of `programs/uart_rx.s` twice: the two inequalities
  under "Tolerance" are the method you need here.
- The spec is `docs/isa-v0.md`, with `docs/isa-v1.md` for what changed.

## Requirements

1. Two files. `programs/uart_tx_fast.s` with `.pin TX 0` and `.cfg SHIFT 1`.
   `programs/uart_rx_fast.s` with `.pin RX 1`, `.cfg SHIFT 2` and
   `.cfg JMPPIN 1`. Both carry the same `.cfg CLKDIV`.
2. With the CLKDIV in the files a bit is exactly 54 clocks (921600 baud).
   With twice that CLKDIV, set by the host, it is exactly 108 clocks
   (460800 baud). Nothing else changes between the two rates.
3. Transmitter. The line is high when idle. A frame is a start bit, eight
   data bits least significant first and a stop bit, each exactly one bit
   long. When the next byte is already waiting, its start bit follows the
   stop bit directly, so a frame is 10 bits. With nothing waiting the line
   stays high for any length of time. A stop bit is never short.
4. Receiver. A stream of any length with no idle time between the frames is
   received whole (every byte, in order, RX_OVF clear) from any sender
   between 3 % slower and 3 % faster than the nominal rate, wherever its
   edges fall against your ticks. In clocks per bit that is 52.67 to 55.93
   at 921600 and 105.35 to 111.86 at 460800.
5. The receiver keeps what the shipped one does: a byte with a bad stop bit
   is dropped, and the program waits for a high line before it looks for a
   start bit again. A byte that finds the RX FIFO full is dropped with
   RX_OVF set, and the program never waits for the host.
6. 16 words or fewer each.
7. A header in each file in the style of the shipped ones: ticks per bit,
   the tick at which each thing happens, and for the receiver the window of
   senders it follows, as inequalities and in percent.

## A question to start from

The shipped receiver reads each bit 3 to 4 ticks into a bit of 8 ticks. With
more ticks in a bit there is a spare tick to place. Put it before the read
and everything after it moves later. Put it after and the read stays early.
What does each choice do to the fast limit, and what does it do to the slow
one? And since the chip's own bit is 0.47 % short of a nominal sender's at
both rates: which side needs the room more?

## Count before you run

Fill this in for your receiver. Ticks are counted from the tick at which the
`WAIT` saw the start bit.

| Event | Tick |
|---|---|
| Data bit k is read | |
| The stop bit is checked | |
| The PUSH runs | |
| The WAIT runs again | |

Then the window, for a sender whose bit is b clocks long:

| Limit | Inequality | b at your CLKDIV | Against 52.67 or 55.93 |
|---|---|---|---|
| Fast, back to back | 10 b >= (tick of the WAIT) x CLKDIV | | |
| Slow | 9 b <= (tick of the stop check) x CLKDIV | | |
| Fast, with an idle bit | 9 b >= (tick of the read of bit 7 + 1) x CLKDIV | | |

The last column is your margin in clocks. If one side has much more than the
other, the spare tick is in the wrong place.

For the transmitter, count the ticks of the start bit, of one data bit and
of the stop bit including the instructions that fetch the next byte. All
three must come to the same number.

## Check your work

The model tests are in `tests/test_uart_fast.py`. From the root of the
repository:

    python -m pytest tests/test_uart_fast.py -q

31 tests, about a minute. Add `-k` and a piece of a name to run one, for
example `-k tx_one_byte`. A failure is one message: the rate, what was sent
and what came, or which level on TX had the wrong length.

| Test | What it checks |
|---|---|
| `test_files_meet_the_brief` | Requirements 1 and 6: pins, SHIFT, JMPPIN, the same CLKDIV in both files, 16 words or fewer |
| `test_tx_64_bytes_with_the_host_at_its_fastest` | A byte is always waiting: every level a whole number of bits of 54 (108) clocks, every frame 10 bits, high before and after |
| `test_tx_one_byte_after_an_idle_line` | One byte alone, pushed at every clock of one tick: high, one frame of ten whole bits, high |
| `test_tx_host_slower_than_the_line` | A gap between frames is a longer stop bit, never a short one |
| `test_rx_back_to_back_at_every_quarter_clock` | Requirement 4: 24 bytes back to back from a sender at 100, 103 and 97 % of the nominal rate, at every quarter-clock phase over one tick |
| `test_rx_400_bytes_back_to_back` | The same three senders with 400 bytes at four phases: a receiver that falls a little behind with every byte loses one only after many |
| `test_rx_bad_stop_bit_drops_the_byte_and_the_next_frame_arrives` | Requirement 5: a low stop bit drops the byte, a line that stays low is not a start bit, the next frame arrives |
| `test_rx_full_fifo_drops_with_rx_ovf_and_never_waits_for_the_host` | Requirement 5: 16 bytes fill the FIFO, the next four are dropped with RX_OVF set, the bytes after the host's first POP arrive whole |
| `test_rx_clr_in_the_middle_of_a_frame_and_a_clean_start_after` | Not a requirement above: after a CLR inside a frame, at most one byte from the cut frame, then every frame whole |
| `test_both_programs_on_one_chip_tx_wired_to_rx` | Both programs on two engines of one chip, TX wired to RX, one host port between them, 32 bytes |
| `test_rx_window_is_the_one_measured` | Not a requirement above: the receiver's window in whole clocks is still the one measured on 2026-12-25, `WINDOW` at the top of the file, back to back and with one idle bit |

Every test but the first runs twice: at 921600 with the CLKDIV of the file
and at 460800 with twice that. Each program runs at the CLKDIV of its own
file. The window test runs four times: both rates, back to back and with
one idle bit.

"Skipped" means not written yet. While either file is missing or holds no
instruction (empty, or comments, labels and directives only), every test is
skipped and the last line reads `31 skipped`. A skip is not a pass: it says
nothing about a program. A file that does not assemble counts as written,
and the tests fail with the assembler's message.

The whole suite is `python -m pytest tests -q`, about three and a half
minutes. It includes a test in `tests/test_asm.py` that runs once for every
file in `programs/`.

`window()` in the same file is not a test. It measures your receiver's
window in whole clocks: the sender's bit that is first lost on the fast
side, the shortest and the longest received whole, and the first lost on
the slow side. Compare it with the table you filled in above. At 921600,
back to back, a few seconds:

    python -c "import sys; sys.path.insert(0, 'tests'); import test_uart_fast as t; print(t.window(t.program(t.RX)[1]))"

For 460800 write `t.program(t.RX, 460800)[1]`, and for one idle bit between
the frames add `, 1` after it.

The chip tests are in `test/test_uart_fast_chip.py`: the same two programs
on the RTL, with cocotbext-uart and sigrok at the far end of the lines.
From `test/`:

    make COCOTB_TEST_MODULES=test_uart_fast_chip

Five tests, about 15 seconds. The totals are in the last line of the table
it prints. While a program is not written yet that line reads `SKIP=5`.

| Test | What it checks |
|---|---|
| `uart_fast_both_ways_at_once_sustained_with_cocotbext` | Both programs on two engines, the library at the nominal rate on both lines, the host at its fastest: 64 bytes each way at 921600 and 20 at 460800. Every byte arrives, RX_OVF stays clear, and TX read every clock is exactly the frames, every bit 54 (108) clocks |
| `uart_rx_fast_follows_cocotbext_source_off_rate` | Requirement 4 at one alignment: 24 bytes back to back at 921600 from the library's source 2.95 % fast, then 2.95 % slow, the nearest it comes to 3 % from inside |
| `uart_tx_fast_bytes_match_model` | Two bytes at 921600: TX on the chip against the model, level for level in clocks |
| `uart_fast_lines_are_decoded_by_sigrok` | Both lines at 921600 read by sigrok's uart decoder. Skipped where sigrok-cli is not installed |

The module is last in the default list, so a plain `make` in `test/` runs
it too. It says less about your receiver's window than the model tests do:
the library's sender stands at one alignment in each test.

## If you get stuck

Read this only after a real attempt. `tests/test_probe.py` has two small
functions, `nine_ticks_tx` and `nine_ticks_rx`, that turn the shipped files
into 9-tick versions by changing delay fields. They were written to try the
rate once. Nobody in the repository has measured what the receiver they make
tolerates. Put its ticks in the table above before you trust it.

## Afterwards

Note the word counts, your ticks per bit and CLKDIV, the window you counted
and the window the tests measured, and which side you gave the room to and
why. Those go into row 2 of `docs/flexibility-probe.md`.
