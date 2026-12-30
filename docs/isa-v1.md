# Mockingbird ISA v1 (changes from v0, in progress)

Version 1 is version 0 (docs/isa-v0.md, frozen 2026-11-20) with the changes
on this page. Anything not mentioned here is as in version 0. Written by
Claude from the decisions of 2026-11-29, 2026-11-30, 2026-12-10,
2026-12-20 and 2026-12-27 in docs/decisions.md; see docs/ai-use.md. This
page grows into the full version 1 spec later.

## Parameters

| Name | v1 value | Notes |
|---|---|---|
| NENGINES | 4 | the most the host frame's 2-bit `eng` field can address |
| DEPTH | 64 | program words per engine, in two pages of 32 words; 32 in v0 |
| FIFO_DEPTH | 16 | bytes in each TX and each RX FIFO; 4 in v0 |

The host frame format is unchanged. One instruction is new: CRC, below.

Host command 5 stays reserved in version 1 and is ignored, like 6 and 7:
there is no PEEK. The frame still returns the ID, the status and rx_head.

## Config registers

| reg | Name | Bits | Meaning |
|---|---|---|---|
| 1 | CTRL | 0 RUN, 1 CLR, 2 CLR_OVF | CLR is a self-clearing pulse; CLR_OVF clears RX_OVF only, see below |
| 2 | START | 5:0 | PC loaded by CLR; bits 4:0 in v0 |
| 5 | PTR | 5:0 | program load pointer, auto-increments on PROG; bits 4:0 in v0 |
| 6 | LINK | 2 EN, 1:0 SRC | while EN = 1, this engine's TX FIFO is fed from engine SRC's RX FIFO |
| 7 | POLY | 15:0 | the polynomial of this engine's CRC register, see "CRC register" |

CLKDIV is written while the engine is stopped, or the write is followed by a
CLR. The divider compares its running count with CLKDIV on every clock, so
on a running engine a new value counts at once: if it is greater than the
count (0 counting as 1), the period that is running ends at the new length.
If it is not, the count is already past the new value and the engine gets no
tick until the 16-bit count has wrapped, which takes up to 65,536 clocks
(1.31 ms at 50 MHz). RUN = 0 and CLR put the count back to zero, which is
why both ways are safe. So a change of speed in mid-session, such as an SD
card leaving 400 kHz, a new UART baud rate or I2C going from 100 to 400 kHz,
is done while the bus is idle: write RUN = 0, the new CLKDIV and RUN = 1,
which keeps the engine's state, or write the new CLKDIV and then CLR, which
restarts the program at START with empty FIFOs. The model does not reproduce
the wrap, and the random test writes CLKDIV to stopped engines only.

LINK resets to 0 like every config register. It can be written at any time,
running or stopped. Engine CLR does not change it; only chip reset or a new
write does.

## Links between engines

LINK is written to the destination engine. An enabled link carries bytes
from the source engine's RX FIFO to the destination engine's TX FIFO with no
host frame in between.

- **Moving bytes.** On every core clock, for each enabled link: if the
  source RX FIFO is not empty and the destination TX FIFO is not full, one
  byte moves from the head of the source RX FIFO into the destination TX
  FIFO. The decision uses the FIFO flags as they stand at the start of the
  clock, like every other FIFO user, so a byte the source engine pushes at
  one clock edge crosses at the next. RUN plays no part: a link moves bytes
  whether either engine is running or not.
- **Shared source.** If more than one enabled link names the same source,
  only the highest-numbered destination engine is served, the same way the
  higher-numbered engine wins a pin. This holds even while that engine's TX
  FIFO is full: the lower engines get nothing until the higher link is
  switched off. A byte is never copied to two engines.
- **Self link.** SRC may be the engine's own number. Its TX FIFO is then fed
  from its own RX FIFO, and both of its FIFOs are closed to the host. There
  is no special case.
- **CLR.** Engine CLR empties that engine's FIFOs and wins over a link in
  the same clock: a byte that crosses a link in the clock of the
  destination's CLR is discarded with the rest of that TX FIFO.
  The source side is different: in the clock of the source engine's CLR the
  byte at the head of its RX FIFO still crosses the link, once, while the
  rest of that FIFO is emptied. The link's decision does not look at CLR.
- **Frames.** A link carries bytes only. Frame boundaries are the programs'
  job, with a count byte or command bytes.

## Host port and status byte on a linked FIFO

The host is refused on a linked FIFO, and the refusal is done in the status
byte:

| Engine | Status bit | Reads |
|---|---|---|
| its LINK has EN = 1 | 1 TX_FULL | 1 |
| its RX FIFO is named by any enabled LINK | 0 RX_VALID | 0, and rx_head reads 0 |

TX_EMPTY, RX_FULL and RX_OVF keep showing the real FIFO state, so the host
can still see a link back up or overflow.

The port latches `accept_push = !TX_FULL` and `accept_pop = RX_VALID` after
the 8th rising edge, as in version 0, so a PUSH to a linked TX FIFO and a
POP from a linked RX FIFO are never executed. LINK changes only through a
CFG frame, so it cannot change between the latch and the command of one
frame. The version 0 guarantee therefore holds in this form: only the host
fills an unlinked TX FIFO and only the host empties an unlinked RX FIFO, so
the latched status is still an exact acknowledgement.

## RX_OVF clear

Status bit 6, RX_OVF, is sticky. It is cleared by CLR, by chip reset, and by
a CTRL write with bit 2 (CLR_OVF) set. CLR_OVF clears that engine's RX_OVF
flag and nothing else: the program, the registers and both FIFOs carry on.
RUN is still taken from bit 0 of the same write, so the host writes
RUN | CLR_OVF to keep an engine running. If the engine drops a byte in the
same clock as the clear, the flag stays set: a drop is never lost.

## Host port timing in core clocks

Version 0 gives the port's timing in SCK edges. This section gives it in
core clocks. For any SCK rising edge, call edge 0 the first rising edge of
the core clock that samples SCK high, and count core clock edges from there.

- **SCK high and low.** SCK is high for at least 4 core clocks and low for
  at least 4. This replaces version 0's "SCK period must be at least 8 core
  clocks", which a clock of 1 high and 7 low would meet. In RTL simulation,
  with no pin delays, the reply comes out one bit late when SCK is high for
  1 clock or low for 2, and is right from 2 high and 3 low on. The status is
  loaded one clock after the 8th bit is counted, and a falling edge counted
  in that same clock loses its shift. And MISO changes two clocks after the
  edge that samples SCK low, so a host that reads MISO at the next rising
  edge needs SCK low for 3 clocks and its own set-up time.
- **SCK low on a board.** With no pin delays, the new bit is on MISO within
  3 core clocks (60 ns at 50 MHz) of SCK falling at the pin. A host that
  reads MISO at the next rising edge is therefore left the SCK low time less
  60 ns for the delay of SCK into the chip, the delay of MISO out of it and
  its own set-up time: 20 ns at the 4-clock limit, 100 ns at 8 clocks. On a
  board the host keeps SCK low for 8 core clocks or more, which is what the
  host driver of the chip benches uses (test/test.py). Commands are carried
  out correctly at any timing within the limit above, so only the reply is
  at stake.
- **A bit is counted at edge 2**, with the MOSI level sampled at edge 0.
- **Status.** For the 8th bit, status, rx_head and the two accept flags are
  taken at edge 3 and show the chip as it stands after edge 2: an
  instruction that completes at edge 2 is in them, one that completes at
  edge 3 is not.
- **Command.** For the 24th bit, the command takes effect at edge 3. That is
  the "24th rising edge" of version 0's command table: the PROG word and
  PTR + 1, the CFG register, the PUSH byte, the POP.
- **An instruction at the same edge** still sees the chip as it was before
  the command, by the rule that every user decides on the state at the start
  of the clock. It executes under the old RUN, SHIFT and JMPPIN: an engine
  that the command stops can complete one more instruction at that edge. A
  PULL at that edge does not see the byte a PUSH frame adds at it. A PUSH
  NOBLOCK that finds the RX FIFO full at that edge is dropped and sets
  RX_OVF, although a POP frame frees a place at the same edge.
- **CTRL in two steps.** A CTRL write sets RUN and does CLR_OVF at edge 3,
  and does CLR at edge 4. At edge 4 the cleared engine executes nothing,
  whatever its divider says, so no pin write, push or pop comes from it at
  that edge. After RUN | CLR the first tick is the clock that ends at edge
  4 + CLKDIV (edge 5 for CLKDIV 0 and 1); after RUN alone on a stopped
  engine it ends at edge 3 + CLKDIV (edge 4 for 0 and 1).
- **MISO is always driven.** MISO is driven at all times and reads 0 while
  CS is high, so the host port cannot share a MISO line with another device.
- **Mode 0 only.** The port is SPI mode 0 only. A mode 3 host reads the ID
  byte one bit early (0x9A in place of 0x4D), although its commands are
  carried out.

## Reset

- **Synchronous, and one clock is enough.** rst_n is sampled at the rising
  edge of the core clock. One edge with rst_n low puts everything except
  program memory into its reset state: PC, X, Y, ISR, OSR and the delay
  counter are 0, STALLED and RX_OVF are 0, every config register is 0, both
  FIFOs are empty, every pin level and direction is 0, and the host port is
  at the start of a frame. Reset wins over everything else at that edge: no
  instruction completes and no host command changes a register.
  rst_n goes to every flip-flop without a synchronizer, so one clock is
  enough when rst_n meets set-up and hold at that edge. A host that is not
  in step with the core clock holds rst_n low for two clocks or more.
- **Before the first reset clock.** Until the first rising clock edge with
  rst_n low, every register holds whatever it powered up with, so pin levels
  and uio directions are undefined, and with a running clock an engine can
  execute what is in its memory. Start the clock, hold rst_n low, and only
  then let anything else drive the uio pins.
- **Program memory is not reset.** A word written before a reset is still
  there after it, and a word never written since power-up is undefined. The
  write of a word is not held back by reset either: a PROG frame whose
  command edge (edge 3 above) is the first edge with rst_n low still writes
  its word at the old PTR, and PTR is then 0 like every register.
  An engine started before its program is loaded runs whatever the memory
  holds and can drive any pin.
- **PC and START.** PC is 0 after a reset, and START is loaded into PC only
  by CLR. An engine started with RUN alone runs on from where PC stands:
  from word 0 after a reset, whatever START says by then. To start at START,
  write RUN | CLR.
- **The host through a reset.** The host holds CS high and SCK low while
  rst_n is low and for at least 8 core clocks after it goes high. A frame in
  progress when rst_n goes low is lost (but see the PROG word above), and
  the host starts again from the reset state. What a host gets that keeps
  clocking a frame through a reset is not defined: the input synchronizer is
  reset too and reads every input as 0 for the first two clocks after a
  reset.

## What src/engine.v expects of its ports

These are rules between the engine and the rest of src/project.v. No pin
shows them; test/test_engine_random.py drives the engine by them.

- **tick and clr while rst_n is low.** The engine's strobes are not gated by
  rst_n, so a tick in a reset clock raises them. In the chip RUN and CLR are
  reset, which keeps tick and clr low from the second reset clock on, and in
  the first one the pin file, the FIFOs and RX_OVF give reset the priority.
- **out_right, in_right and jmppin** are read in the clock an instruction
  executes. The chip changes them only at a command edge, and the
  instruction at that edge uses the old value (see "Host port timing").
- **tx_rdata while tx_empty** is not used: PULL NOBLOCK on an empty FIFO
  loads X and pops nothing. The bytes a FIFO stores have no reset, so the
  head of an empty FIFO is undefined inside the chip. The host never sees
  it: rx_head reads 0 while RX_VALID is 0.
- **The clock of a clr** gives no strobe: no pin write, tx_pop, rx_push or
  rx_drop, whatever tick and the instruction are.
- **pc after reset** is 0, not start_pc. start_pc is loaded by clr only.

## Program memory in two pages

PC is 6 bits and program memory is 64 x 16 bits per engine: two pages of 32
words, words 0 to 31 and words 32 to 63.

- **PC + 1.** Runs through both pages: from word 31 on to word 32, and from
  word 63 back to word 0.
- **JMP.** A taken JMP stays in its page, `PC <= {PC[5], target}`. This is
  version 0's rule, `{PC[msb:5], target}`, which had no effect with one page
  and has one now. The assembler refuses a target in the other page.
- **Longer programs.** A program longer than 32 words therefore gets from
  the first page to the second only by running on past word 31, and back
  only by running on past word 63.
- **START.** Can point into either page, so one engine can hold two
  programs, and the host picks one with START and CLR.
- **PTR + 1.** Runs through both pages in the same way and wraps at 64.
- **MOV PC.** Stays reserved: there is no far jump.

## Assembler checks

What `mockingbird/asm.py` accepts as of 2026-12-23. `tests/test_asm.py` holds
each rule in both directions.

- **Numbers.** Decimal digits, leading zeros allowed, or `0x` (or `0X`) and
  hex digits. One rule for operands, the delay in brackets, `.pin`, `.cfg`
  and `.word`, so `[0xF]` is a delay of 15. A sign, `0b`, `0o` and `_` are
  errors.
- **Refused, with the line number.** A delay that is not 0 to 15. Brackets
  that hold anything but one number, or that are not at the end of the line.
  An operand after `NOP`. A `MOV` with both `~` and `::`. A `.cfg` value wider
  than its register. A `.pin` name or a label defined twice.

## CRC register

Added 2026-12-27 (docs/decisions.md). Each engine has a 16-bit register,
CRC, and one instruction that works on it. Opcodes 10 to 15 stay reserved
and execute as NOPs.

| op | Mnemonic | arg | Effect |
|---|---|---|---|
| 9 | CRC | `[7] load, [1:0] source` (load 0), `[7] load, [0] ones` (load 1) | load 1: the register is loaded, with zeros (ZEROS) or with ones (ONES). load 0: the register takes in one bit from the source: 0 OSR, 1 ISR, 2 PIN, 3 SHIFT. The other bits of arg are ignored; the assembler writes 0. |

- **Taking in a bit.** With d the bit from the source: if `CRC[0] xor d` is
  1, `CRC <= (CRC >> 1) xor POLY`; if it is 0, `CRC <= CRC >> 1`. A 0 comes
  in at bit 15.
- **The sources.** OSR is the bit the next OUT of one bit would send:
  OSR[0] with OUT_RIGHT = 1, OSR[7] with 0. ISR is the bit the last IN of
  one bit put there: ISR[7] with IN_RIGHT = 1, ISR[0] with 0. PIN is the
  synchronized input that JMPPIN selects, as JMP PIN reads it. SHIFT is
  CRC[0] itself, so the register moves one place to the right and nothing
  else happens.
- **POLY** is config register 7: 16 bits for each engine, 0 after reset,
  written at any time like LINK. CLR does not change it. It holds the
  polynomial with its bits in reverse order and its top term left out. The
  highest bit that is set marks the width of the CRC: 0xA001 is the 16-bit
  polynomial usually written 0x8005, 0x4CD1 is CAN's 15-bit 0x4599 and
  0x14 is USB's 5-bit 0x05. `isa.crc_poly` turns one form into the other.
  A width above 16 does not fit.
- **ZEROS and ONES.** ZEROS makes the register 0. ONES puts a 1 into every
  bit from bit 0 up to the highest set bit of POLY and a 0 into the bits
  above it, which is the all-ones start of a CRC of that width. With POLY =
  0, ONES loads 0.
- **The order of bits.** The register takes the bits of a message in the
  order they are on the line, whichever end of a byte goes first. After
  the last one, CRC[0] is the first bit of the CRC to send, CRC[1] the
  second, and so on.
- **Reading it.** MOV has two more sources: 6, CRCL, is CRC[7:0] and 7,
  CRCH, is CRC[15:8]. Copy, invert and bit reverse work on them as on any
  source. Source 5 stays reserved, and 6 and 7 as a destination do nothing,
  like 4 and 5.
- **Sending it.** `MOV OSR, CRCL` with OUT_RIGHT = 1, or `MOV OSR, ::CRCL`
  with OUT_RIGHT = 0, puts the next eight bits of the CRC into OSR in the
  order OUT sends them. For each bit, OUT of one bit and `CRC SHIFT`: the
  register moves on, so the same MOV brings the next eight. A loop that
  sends data with `CRC OSR` before each OUT can send the CRC as it is
  without change: the bit it takes in is CRC[0], which shifts the register
  too. A CRC that is sent inverted takes `~` in the MOV and `CRC SHIFT`.
- **Checking one.** The receiver takes in the bits of the CRC after those
  of the message. A CRC sent as it is leaves 0 in the register. One that
  is sent inverted leaves a fixed value: 0xB001 for USB's CRC16, 0x06 for
  its CRC5. A program compares CRCL and CRCH with that value by MOV and
  JMP.
- **Timing.** CRC never stalls. Like every instruction it executes on a
  tick with the delay counter at 0, and its delay field follows. The
  register changes in that clock and in no other, except that reset and
  CLR set it to 0.
- **The engine's port.** `poly` is read in the clock a CRC instruction
  executes, like out_right, in_right and jmppin. The chip changes it only
  at a command edge, and the instruction at that edge uses the old value.

## Rules for the host's pins

Added 2026-12-28 (docs/decisions.md). Two rules that version 0's electrical
rules and "Host port timing" leave out, and a tighter form of a third. They
come from a proof of the host port from its pins (verification/formal,
host.sby). Under these rules and the earlier ones, and with no pin delays,
every frame works, at any phase between the host's edges and the core clock.
On a board the reply needs more SCK low time: see "SCK low on a board". For
each of the three rules the tool also shows a frame that goes wrong without
it.

- **SCK is low for at least 2 core clocks before CS falls.** An SCK fall
  closer to CS can reach the port inside the new frame. MISO then moves on
  before the first rise, and the host reads the ID byte one bit early (0x9A
  in place of 0x4D), like a mode 3 host. Status, rx_head and the command
  are still right.
- **SCK does not rise for at least 1 core clock after CS has risen.** This is
  for a host that breaks a frame off after 23 bits. If SCK rises together
  with CS, the port can see the SCK edge first. It then counts a 24th bit
  and carries out the command of a frame that version 0 discards.
- **MOSI is stable until the port has sampled the SCK rise**, so for 1 core
  clock and the set-up and hold time of a flip-flop after it. This replaces
  version 0's "1 after", which is the limit itself: an SCK rise that just
  misses one clock edge is sampled at the next one, together with the MOSI
  level at that edge.

A mode 0 host that rests SCK low between frames and changes MOSI on the
falling edge keeps all three without doing anything for them.

## Sentences made exact

Added 2026-12-28 (docs/decisions.md). A session of Claude that had not seen the
RTL wrote chip tests from version 0, this page and docs/info.md alone, and noted
every sentence that can be read in more than one way or leaves something open.
This is the reading that holds. The chip does all of this already: nothing here
changes it.

In version 0:

- **Inputs 5..7** (Pins). "The live pin" is not a way round the synchronizer. An
  engine reads CS, SCK and MOSI like any other input, two clocks late.
- **STALLED** (Timing model). The bit is the outcome of the last execution
  attempt. Between two ticks it stays 1, also when what the engine waits for has
  come.
- **Reading an output back** (Timing model). With no pin delays, a level written
  at edge t to a uio pad that the chip drives is read by an instruction that
  executes at edge t + 3 or later. On a board the delay of the pads comes on
  top. uo_out cannot be read back: inputs 0..7 are ui_in.
- **RUN = 0** (Timing model). The stopped engine changes nothing itself. The
  host can still push and pop, links still move bytes, and other engines can
  still write the same pins.
- **Indices beyond 15** (Shift semantics). An OUT bit there goes nowhere, and an
  IN bit from there is 0. OSR and ISR shift by n all the same.
- **Bits without a use** (Config registers, Host port). Data bits that a config
  register does not have are ignored. So are the fields that a command does not
  use: reg outside CFG, data in STATUS and POP, data[15:8] in PUSH.
- **Clocks beyond 24** (Host port). They change nothing, and MISO is 0 on them.
- **"The final SCK falling edge is optional"** (Host port). SCK need not fall
  before CS rises. It has to be low again 2 core clocks before the next fall of
  CS, see "Rules for the host's pins".

On this page:

- **CLR of a link's source.** The byte at the head of the RX FIFO crosses in
  that clock only if the destination TX FIFO has room, as in every other clock.
  Otherwise it is lost with the rest.
- **An SCK that is too short** (Host port timing). In RTL simulation, with SCK
  low for 2 clocks the whole reply is one bit late. With SCK high for 1 clock
  the ID is right, the 9th bit reads 0, and status and rx_head come one bit
  late.
- **CTRL "sets RUN"** (Host port timing). RUN takes the value of bit 0. A write
  of CLR or CLR_OVF without bit 0 stops the engine.
- **MISO "reads 0 while CS is high"** (Host port timing). MISO is 0 from two
  clocks after the edge that first samples CS high until the next frame.
- **A PROG word at the reset edge** (Reset). It is written if the engine is
  stopped, like every PROG word.
