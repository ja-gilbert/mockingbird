# Brief: programs/onewire.s

Jamie writes this program. Claude wrote the simulated devices, the tests and
this brief, not the program.

## Goal

Be the master of a 1-Wire bus: the single data wire of parts like the DS18B20
thermometer and the DS2431 and DS2433 memories. This is row 15 of
`docs/flexibility-probe.md`, judged on paper so far: "expected to fit, tight
on program memory", 26 to 30 words.

The program does the three things that need exact timing: the reset pulse
with its presence detect, a time slot that writes a bit, and a time slot that
reads one. The host does everything above that: which bytes to send, the
search for devices, the checksums.

One program has to serve both speeds of the bus. 1-Wire has a standard speed
and an overdrive speed about eight times faster, with the same waveforms.
Your program runs at standard speed with the CLKDIV in its file, and at
overdrive speed with a second CLKDIV and nothing else changed. So every
stretch of the waveform is one number of ticks that has to land inside two
windows.

The pin is a pad that no program in `programs/` uses, so that 1-Wire can run
beside any of them: pad 13.

## The protocol

- One wire and ground. The wire has a pull-up resistor, and everybody on it
  is open drain: a part can pull the wire low or let go, never drive it high.
  The wire is low when anybody pulls and high when nobody does. It rests
  high.
- There is one master. Every pulse on the wire is started by the master
  pulling low. Devices never start one. All of a device's timing counts from
  the master's falling edge.
- **Reset.** The master pulls low for 480 us or longer and lets go. Each
  device waits 15 to 60 us after the wire has gone high, then pulls low for
  60 to 240 us: the presence pulse. The master looks at the wire while that
  pulse is certain to be there. Low means somebody is on the bus.
- **Time slots.** After a reset everything is bits, one per time slot, least
  significant bit of a byte first.
  - To write a 1, the master pulls low for a short moment and lets go.
  - To write a 0, the master pulls low for 60 to 120 us and lets go.
  - A device takes the bit by looking at the wire once, somewhere between
    15 and 60 us after the falling edge. Where in that window is the
    device's business, and it differs from part to part.
  - To read, the master pulls low for a short moment and lets go, and looks
    at the wire before 15 us are over. A device that sends a 0 has seen the
    falling edge and holds the wire low for at least those 15 us and at most
    60. A device that sends a 1 does nothing, and the pull-up brings the
    wire back.
  - Between two slots the wire has to be high for a recovery time.
- **Overdrive.** The same waveforms with shorter times (table below). Every
  device starts at standard speed. One that knows overdrive switches to it
  when it is told so with the command byte 0x3C or 0x69, sent at standard
  speed. A reset pulse of standard length brings every device back to
  standard speed. A reset pulse of overdrive length, 48 to 80 us, leaves
  overdrive devices where they are.
- **Above the wire**, for the host: after a reset the first byte is a ROM
  command. 0x33 reads the device's 64-bit ROM code (family code, 48-bit
  serial number, CRC-8), 0xCC skips addressing, 0x55 is followed by the ROM
  code of the one device meant, 0xF0 starts a search, 0x3C is "skip, and go
  to overdrive". After that come the commands of the device itself. In a
  search every ROM bit takes three slots: the devices still in the race send
  the bit, then send its complement, then the master writes the value it
  goes on with, and the devices that have the other value drop out. Two
  devices that disagree show as two zeros, because a 0 wins on the wire.

Timing. The numbers are from the data sheet of the DS2431 (Analog Devices,
electrical characteristics), which lists both speeds. The DS18B20's data
sheet has the same numbers at standard speed or looser ones. Two things are
added. The project's margin rule (`docs/decisions.md`, 11-25-2026): the tests
ask for 50 ns to spare on every limit, so "480 us or more" is met from
480.05 us on. And a rise time: when the last part lets go, the wire needs a
moment to come up through the pull-up. The tests let it take up to 3 us at
standard speed and up to 0.5 us in overdrive. Those two numbers are Claude's
choice. The rows marked "rise" already include them.

One clock is 20 ns, so 1 us is 50 clocks.

| Name in the tests | From, to | Standard | Overdrive | Data sheet |
|---|---|---|---|---|
| `reset_low` | pulling low for a reset, to letting go | 480 to 640 us | 48 to 80 us | tRSTL |
| `presence` | letting go after the reset pulse, to the moment your first `IN` takes the wire | 63 to 75 us | 6.5 to 10 us | tMSP, 60 to 75 and 6 to 10, and the rise |
| `settled` | letting go after the reset pulse, to the moment your second `IN` takes the wire | 306 us or more | 31 us or more | the latest end of a presence pulse, 300 and 30, and the rise twice: before the pulse and after it |
| `reset_high` | letting go after the reset pulse, to pulling low again for anything | 480 us or more | 48 us or more | tRSTH |
| `one_low` | slot of a 1: pulling low, to letting go | 5 to 12 us | 1 to 1.5 us | tRL from 5 and from 1; tW1L up to 15 and 2, less the rise |
| `sample_early` | slot of a 1: letting go, to the moment your `IN` takes the wire | 3 us or more | 0.5 us or more | the rise |
| `sample_late` | pulling low, to the moment your `IN` takes the wire | 15 us or less | 2 us or less | tMSR |
| `zero_low` | slot of a 0: pulling low, to letting go | 60 to 120 us | 6 to 15.5 us | tW0L |
| `slot` | pulling low for a slot, to pulling low for the next | 68 us or more | 8.5 us or more | a device's 0 lasts up to 60 and 6, then the rise, then tREC |
| `recovery` | letting go at the end of a slot of a 0, to pulling low again | 8 us or more | 2.5 us or more | tREC, 5 and 2, and the rise |
| `before_reset` | letting go at the end of any slot, to pulling low for a reset | 8 us or more | 5.5 us or more | tREC before a reset, 5 and 5, and the rise |

The simulated device moves inside its own windows, and the tests try the
corners: it takes a written bit anywhere from 15 to 60 us after the falling
edge (2 to 6 in overdrive), holds a 0 it sends for 15 to 60 us (2 to 6),
starts its presence pulse 15 to 60 us after the wire is high (2 to 6) and
keeps it for 60 to 240 us (8 to 24).

## The host commands

The host pushes bytes to the TX FIFO. There are two commands.

| Host pushes | The program does | The program pushes |
|---|---|---|
| `0` | a reset: the reset pulse, then two looks at the wire | one byte |
| `n` from 1 to 8, then a data byte `d` | `n` time slots. Slot `k` writes bit `k` of `d`, bit 0 first, and looks at the wire once | one byte |

**Reset.** The first look is the presence detect. The second comes when
every presence pulse is over, and shows whether the wire came back up. The
byte has the first look in bit 6 and the second in bit 7, the rest 0:

| Byte | Meaning |
|---|---|
| `0x80` | a device answered, and the wire is high again |
| `0xC0` | nobody answered |
| `0x00` | the wire is stuck low: a short circuit, or no pull-up |

**Slots.** Every slot looks at the wire, whatever it writes. The `n` looks
go into the top `n` bits of the byte, the first look lowest. With `n` = 8
that is a plain byte. With `n` = 3 the looks are in bits 5, 6 and 7. The
other bits are 0, and the bits of `d` above bit `n` - 1 are ignored.

So the host writes a byte by pushing `8` and the byte, and pops the same byte
back as long as nobody else pulls the wire low. It reads a byte by pushing
`8` and `0xFF`, and pops what the device sent. A search uses `2` with `0x03`
for the two bits the devices send, and `1` with the chosen bit.

The host does the rest: ROM commands, the search, CRC-8, the commands of the
device, and the change of speed. For overdrive it sends a reset and 0x3C at
standard speed, waits until the program is back in its `PULL`, writes
RUN = 0, the overdrive CLKDIV and RUN = 1 (the recipe in `docs/isa-v1.md`),
and sends a reset, which is now an overdrive reset.

A session at standard speed. The simulated device is a memory in the style
of the DS2433: family code 0x23, serial number 0x0000A1B2C3D4, and the byte
at address `a` holds 0x10 + `a`.

| Host pushes | Meaning | Host pops |
|---|---|---|
| `0` | reset | `80` |
| `8 33` | Read ROM | `33` |
| `8 FF`, eight times | the ROM code | `23 D4 C3 B2 A1 00 00 17` |
| `0` | reset | `80` |
| `8 CC` | Skip ROM | `CC` |
| `8 F0`, `8 05`, `8 00` | read memory from address 0x0005 | `F0 05 00` |
| `8 FF`, `8 FF` | two bytes | `15 16` |
| `3 07` | three bits of the next byte, 0x17: 1, 1, 1 | `E0` |
| `3 07` | its next three bits: 0, 1, 0 | `40` |

With no device on the wire, `0` pops `C0` and `8 A5` pops `A5`.

## What you have to work with

- One clock is 20 ns (50 MHz). A tick is CLKDIV clocks, and CLKDIV is a
  16-bit number. Each instruction takes one tick, plus its `[delay]` of 0 to
  15 more ticks. A wait longer than 16 ticks needs more than one instruction.
- A pin changes at the end of the tick that writes it. An input is seen two
  clocks late: the value an `IN` shifts in is the one the pin had two clocks
  before the end of the `IN`'s tick. At overdrive speed 40 ns is not nothing.
- Open drain is done as in the I2C programs. Your program sets the pad's
  level to 0 once, before it first pulls, and the level stays 0.
  `SETP DIR OW, 1` pulls the wire low, `SETP DIR OW, 0` lets go, and
  `OUT DIR` puts a data bit on the direction. An `IN` reads the wire itself,
  so it sees your own pull too.
- A CLR puts the program back at START and empties the FIFOs. It does not
  touch the pins: a pad that was pulling low goes on pulling until the
  program lets go, and a level that an earlier program left on the pad is
  still there.
- `.cfg SHIFT 3` makes `OUT` and `IN` both work least significant bit first.
  `IN` shifts in from the top of ISR, so `n` bits shifted in alone sit in the
  top `n` bits. `PUSH` clears ISR, and so does a CLR.
- The engine cannot test one bit of a register. It can test X or Y for zero.
  `JMP X--` jumps when X is not zero and then takes one off.
- The program is asked to fit in one page: 32 words. Then a `JMP` reaches
  every word and the page rule of `docs/isa-v1.md` does not come into it.
- The host moves one byte per 196 clocks, in one direction per frame. At
  standard speed that is much faster than the bus, and in overdrive it still
  keeps up. The program waits for the host between commands with the wire
  released, and that is harmless: the wire may rest high for any time.
- You should need only `PULL`, `PUSH`, `MOV`, `SET`, `SETP PIN`,
  `SETP DIR`, `OUT DIR`, `IN PIN`, `JMP` and `NOP`. No `WAIT`.
- `programs/i2c_pump.s` is the closest example of yours: a command byte, an
  open-drain line, a bit count from the host. `programs/ws2812.s` is your
  example of a waveform made with delay fields alone.

## Requirements

- File `programs/onewire.s` with `.pin OW 13`, `.cfg SHIFT 3` and your
  `.cfg CLKDIV` for standard speed. 32 words or fewer. Under 28 is possible.
- A second CLKDIV of your choice that makes the same words run at overdrive
  speed. It goes on the line marked "Jamie:" at the top of
  `tests/test_onewire.py`.
- The two commands and the popped bytes exactly as above.
- The eleven times of the table, at standard speed with the first CLKDIV and
  at overdrive speed with the second, each with 50 ns to spare, for a device
  at any corner of its windows and for a wire that rises at once or as
  slowly as the tests allow.
- The pad is never driven high. The program sets its level to 0 before it
  first pulls, also when an earlier program left the level at 1, and after
  that only its direction changes.
- The program waits for the host only in a blocking `PULL` or `PUSH`, and
  only while it has let go of the wire. The host may be late with any byte
  and may leave popped bytes waiting until the RX FIFO is full. Nothing is
  lost, and no low time gets longer because of it.
- The program never waits for the wire. With no device, or with the wire
  stuck low, a reset still pushes its byte and slots still push theirs.
- After a CLR the program lets go of the wire within 4 ticks and waits for a
  command. A CLR in the middle of a slot or of a reset pulse, then a reset
  command and a session, works.
- The program never runs into a word that it does not load. What stands
  there was left by an earlier program.

Not asked for: command bytes from 9 to 255, a strong pull-up for parts that
take their power from the wire, the three slots of a search step as one
command, and any checksum.

## A question to start from

Draw the three slots under each other, aligned at the falling edge: writing
a 1, writing a 0, reading. Under them mark the window in which a device
looks at the wire and the moment you look. How many different waveforms does
the master make, and in which stretch do they differ?

Then give every stretch a number of ticks and write both columns of the
timing table next to it, one at your standard CLKDIV and one at your
overdrive CLKDIV. Which row leaves you the fewest choices? Settle that one
first: it decides both CLKDIVs.

## Count before you run

Fill this in for your program. It is most of the exercise.

| Time | Instructions | Ticks | us at standard | Needs | us in overdrive | Needs |
|---|---|---|---|---|---|---|
| `reset_low` | | | | 480 to 640 | | 48 to 80 |
| `presence` | | | | 63 to 75 | | 6.5 to 10 |
| `settled` | | | | 306 or more | | 31 or more |
| `reset_high`, reset then slot | | | | 480 or more | | 48 or more |
| `reset_high`, reset then reset | | | | 480 or more | | 48 or more |
| `one_low` | | | | 5 to 12 | | 1 to 1.5 |
| `sample_early` | | | | 3 or more | | 0.5 or more |
| `sample_late` | | | | 15 or less | | 2 or less |
| `zero_low` | | | | 60 to 120 | | 6 to 15.5 |
| `slot`, inside a command | | | | 68 or more | | 8.5 or more |
| `recovery`, inside a command | | | | 8 or more | | 2.5 or more |
| `before_reset`, with the reset command already waiting | | | | 8 or more | | 5.5 or more |

Remember the 50 ns on every limit, and the 40 ns that an `IN` looks back.

| | |
|---|---|
| CLKDIV at standard speed | |
| CLKDIV in overdrive | |
| Words | |

## Check your work

```
.venv/bin/python -m mockingbird.asm programs/onewire.s
.venv/bin/python -m pytest tests/test_onewire.py -q
```

The first prints your listing. The second runs your program in the model on
a simulated wire with simulated devices, with the host paced as the real
port is. The tests are:

- `test_program_header`: `.pin OW 13`, `.cfg SHIFT 3`, a standard CLKDIV
  that is not the overdrive one, 32 words or fewer, no `WAIT`;
- `test_before_the_first_command_the_wire_is_released`: after a start nobody
  pulls, the pad's level is 0 and the engine waits in its `PULL`;
- `test_a_pad_whose_level_an_earlier_program_left_at_1`: a start with the
  pad released and its level at 1. The pad is never driven high, and a
  reset, a byte written and a byte read come out right;
- `test_the_session_of_the_brief`: the session from the table above at
  standard speed, byte for byte;
- `test_overdrive_and_back`: 0x3C, the change of CLKDIV, the session in
  overdrive, then the standard CLKDIV and a reset that brings the device
  back;
- `test_the_eleven_times`, at both speeds: the least and the most of each of
  the eleven times, measured on the wire. When one is off the error names
  the time, the speed, what was measured and what it needs;
- `test_the_device_at_every_corner`, at both speeds, with the wire rising at
  once and slowly: a reset, a byte written and a byte read with a device at
  each of the 16 corners of its windows;
- `test_commands_of_1_to_8_slots`: every `n`, with the looks in the top `n`
  bits and exactly `n` slots on the wire;
- `test_a_search_finds_three_devices`: three devices at different corners on
  a slow wire, two of them with codes one bit apart;
- `test_nobody_on_the_wire`, at both speeds: `0` pops `C0` and `8 A5` pops
  `A5`;
- `test_the_wire_stuck_low`, at both speeds: `0` pops `00`, every slot reads
  a 0, and the chip still makes every pulse with the times it always has;
- `test_a_host_that_is_late_with_every_byte`: nothing is lost, the wire is
  released while the program waits, and no low time changes;
- `test_the_host_pops_nothing_until_the_rx_fifo_is_full`: the engine waits
  in its `PUSH` with the wire released, and nothing is lost;
- `test_a_clr_in_the_middle_of`, a reset pulse and the low of a 0, at both
  speeds: four ticks later the wire is released, then a reset and a read of
  the ROM code work.

With their parameters that is 23 tests. Every run goes through one check:
the bytes the host popped, what a decoder that does not know the model reads
off the wire, each device's log, a pad that is never driven high, and a wire
that is never held low while the engine waits on a FIFO.

Until `programs/onewire.s` holds an instruction all of these report
"skipped". After that each fails with one message until `OVERDRIVE_CLKDIV`
at the top of `tests/test_onewire.py` holds your overdrive CLKDIV.

Then the chip. In `test/`:

```
make COCOTB_TEST_MODULES=test_onewire_chip
make
make UNIT=onewire
```

The first runs the three tests of `test/test_onewire_chip.py` alone. The
second runs all the chip tests, with these three at the end:

- `onewire_session_matches_model`: a reset and 0x3C at standard speed, the
  change of CLKDIV with the engine stopped, and in overdrive a reset, Skip
  ROM, a read of one memory byte and a command of three slots. The device
  is at the late end of its windows and the wire rises slowly. The bytes,
  the wire and the device's log are checked as in the model tests, and the
  pad's level, its direction and the wire are compared with the model clock
  for clock;
- `onewire_reads_a_rom_code_while_another_engine_sends_uart`: on engine 1 a
  reset and a Read ROM in overdrive, as far as the family code, while
  `programs/uart_tx.s` sends two bytes on engine 0;
- `sigrok_reads_the_onewire_session`: the commands of the first test on a
  wire that rises at once. sigrok's 1-Wire decoders have to print that
  session line for line, without a warning. It is skipped where `sigrok-cli`
  is not installed.

The third command runs the seven tests of `test/test_onewire_sockit.py`:
your program against a 1-Wire device model in Verilog that Claude did not
write (`test/sockit_owm/`), on the wire of `test/tb_onewire.v`. Six of them
are one session each, with the device looking at the wire early, in the
middle and late, at standard speed and in overdrive: a reset, four bytes
written, two bytes read, a command of three slots, a second reset, and a
reset with no device on the wire. The seventh changes from standard speed to
overdrive in one run. In all seven the wire is never X and the pad never
drives it high.

The chip tests are skipped, and fail on an empty `OVERDRIVE_CLKDIV`, as the
model tests are. In all of them the host pushes whole commands while the
engine is stopped, so the host is never late with a byte there: that is the
model tests' part. A round that ends with the engine waiting for a command
while the chip still pulls the wire low fails, in the chip tests and on the
bench.

## If you get stuck

Read this only after a real attempt.

The engine cannot branch on a data bit, and it does not need to. Split the
slot into three stretches: always low, then whatever the data bit says, then
always released. `OUT DIR` puts a bit on the direction. Mind which value of
the direction means "let go".

*Note, 2026-12-27.* "Cannot branch on a data bit" was too strong: a program
can, with four instructions (docs/flexibility-probe.md, note 18). The advice
stands: this program does not need it.

Writing a 1 and reading are the same slot. So is a slot of a 0, if you look
at the wire anyway.

`JMP X--` tells 0 from everything else and counts down in the same
instruction. `JMP X--` with X = n goes round n + 1 times.

A long wait is a `JMP Y--` to itself with a delay.

In overdrive the wire has to be low for 1 us, be let go, come up, and be
looked at before 2 us are over. Find a tick and two tick counts that do
that, and see what the same counts give at standard speed.

## Afterwards

Note the word count, the two CLKDIVs with the slot length they give, and
what was awkward. Those go into row 15 of `docs/flexibility-probe.md`.

