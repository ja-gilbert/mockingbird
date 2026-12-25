# Mockingbird ISA v1 (changes from v0, in progress)

Version 1 is version 0 (docs/isa-v0.md, frozen 2026-11-20) with the changes
on this page. Anything not mentioned here is as in version 0. Written by
Claude from the decisions of 2026-11-29, 2026-11-30, 2026-12-10 and
2026-12-20 in docs/decisions.md; see docs/ai-use.md. This page grows into
the full version 1 spec later.

## Parameters

| Name | v1 value | Notes |
|---|---|---|
| NENGINES | 4 | the most the host frame's 2-bit `eng` field can address |
| DEPTH | 64 | program words per engine, in two pages of 32 words; 32 in v0 |
| FIFO_DEPTH | 16 | bytes in each TX and each RX FIFO; 4 in v0 |

The instruction set and the host frame format are unchanged.

Host command 5 stays reserved in version 1 and is ignored, like 6 and 7:
there is no PEEK. The frame still returns the ID, the status and rx_head.

## Config registers

| reg | Name | Bits | Meaning |
|---|---|---|---|
| 1 | CTRL | 0 RUN, 1 CLR, 2 CLR_OVF | CLR is a self-clearing pulse; CLR_OVF clears RX_OVF only, see below |
| 2 | START | 5:0 | PC loaded by CLR; bits 4:0 in v0 |
| 5 | PTR | 5:0 | program load pointer, auto-increments on PROG; bits 4:0 in v0 |
| 6 | LINK | 2 EN, 1:0 SRC | while EN = 1, this engine's TX FIFO is fed from engine SRC's RX FIFO |
| 7 | reserved | | ignored |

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
