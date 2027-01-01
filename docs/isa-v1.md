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
| DEPTH | 256 | program words per engine, in eight pages of 32 words; 64 until 2026-12-29, 32 in v0 |
| FIFO_DEPTH | 16 | bytes in each TX and each RX FIFO; 4 in v0 |

The host frame format is unchanged. New: CRC, JMPF, RECV, SEND and CRCB.

Host command 5 is PEEK, see "Reading the program memory back", 6 is CFG2,
see "CRC of 32 bits", and 7 is MEM, see "Frame memory". Every frame but a
PEEK frame and a MEM frame still returns ID, status and rx_head.

## Config registers

| reg | Name | Bits | Meaning |
|---|---|---|---|
| 1 | CTRL | 0 RUN, 1 CLR, 2 CLR_OVF | CLR is a self-clearing pulse; CLR_OVF clears RX_OVF only, see below |
| 2 | START | 15:8 LAST, 7:0 START | START is the PC loaded by CLR, bits 5:0 until 2026-12-29; LAST is the last word of the program, see "The last word" |
| 5 | PTR | 7:0 | program load pointer, auto-increments on PROG; bits 5:0 until 2026-12-29, 4:0 in v0 |
| 6 | LINK | 2 EN, 1:0 SRC | while EN = 1, this engine's TX FIFO is fed from engine SRC's RX FIFO |
| 7 | POLY | 15:0 | the low half of the polynomial of this engine's CRC register, see "CRC register" and "CRC of 32 bits" |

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
  byte one bit early (0xDA in place of 0x6D), although its commands are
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

PC is 8 bits and program memory is 256 x 16 bits per engine since 2026-12-29
("Program memory of 256 words"): eight pages of 32 words. It was 64, two pages.

- **PC + 1.** Runs through the pages: from word 31 on to word 32, and from
  the last word back to word 0. The last word is 63 unless LAST moves it.
- **JMP.** A taken JMP stays in its page, `PC <= {PC[7:5], target}`. This is
  version 0's rule, `{PC[msb:5], target}`, which had no effect with one page
  and has one now. The assembler refuses a target in another page.
- **Longer programs.** A program longer than 32 words gets from one page to
  the next by running on past the end of the page, to the first page by
  running on past the last word, and anywhere by JMPF ("Far jump").
- **START.** Can point into any page, so one engine can hold several
  programs, and the host picks one with START and CLR.
- **PTR + 1.** Runs through the pages in the same way and wraps at 256.
- **MOV PC.** Stays reserved. The far jump is an instruction of its own.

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

Added 2026-12-27 (docs/decisions.md). Each engine has a register, CRC, of 16
bits then and of 32 since 2026-12-29 ("CRC of 32 bits"), and one instruction
that works on it. Opcodes 14 and 15 stay reserved and execute as NOPs.

| op | Mnemonic | arg | Effect |
|---|---|---|---|
| 9 | CRC | `[7] load, [1:0] source` (load 0), `[7] load, [1] swap, [0] ones` (load 1) | load 1: the register is loaded, with zeros (ZEROS) or with ones (ONES), or with swap = 1 its halves change places (SWAP, see "CRC of 32 bits"). load 0: the register takes in one bit from the source: 0 OSR, 1 ISR, 2 PIN, 3 SHIFT. The other bits of arg are ignored; the assembler writes 0. |

- **Taking in a bit.** With d the bit from the source: if `CRC[0] xor d` is
  1, `CRC <= (CRC >> 1) xor POLY`; if it is 0, `CRC <= CRC >> 1`. A 0 comes
  in at the top bit, bit 31.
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
  A width above 16 takes POLYH as well: see "CRC of 32 bits".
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
  before the first rise, and the host reads the ID byte one bit early (0xDA
  in place of 0x6D), like a mode 3 host. Status, rx_head and the command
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
  use: reg outside CFG and CFG2, data in STATUS and POP, data[15:8] in PUSH.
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

## Program memory of 256 words

Added 2026-12-29 (docs/decisions.md). Program memory is 256 x 16 bits per
engine, eight pages of 32 words, and it is no longer made of flip-flops:
each engine has one memory macro of the process,
`RM_IHPSG13_1P_256x16_c2_bm_bist`. PC, START and PTR are 8 bits.

- **Nothing moves in time.** Every instruction executes in the clock in
  which it executed with the flip-flop memory, and every pin, status bit
  and FIFO byte is as before. A host and a program written for 64 words
  work unchanged: see "The last word" for the one rule that makes it so.
- **Loading.** As before: PTR, then PROG frames, each written at PTR at its
  command edge while RUN = 0, and PTR + 1 wraps at 256. A PROG frame to a
  running engine is ignored and disturbs nothing: the engine goes on
  executing its program word for word, at its speed.
- **A word loaded where PC stands.** A stopped engine executes, at its
  first tick after RUN is set, the word that is in memory at PC then. That
  holds also for a word the host has just loaded at that very address,
  when the frame that sets RUN is the next one.
- **Not reset, and undefined at first.** As in "Reset": a word that was
  never written since power-up is undefined, and reset does not change the
  memory. The macro has no reset pin. Until its program is loaded, an
  engine is kept stopped.
- **The macro's one port** reads or writes one word in a clock. The chip
  writes in the clock of a PROG word and reads in every other clock: at
  PTR in the clock of a PEEK, at fetch in the others.

Two rules join "What src/engine.v expects of its ports":

- **fetch** is the address the program memory reads at the coming clock
  edge. In every clock, whatever rst_n, tick and clr are, it is the value
  pc has after that edge: 0 while rst_n is low, start_pc in the clock of a
  clr, the next PC in a clock that completes an instruction, and pc itself
  in every other clock.
- **instr** is the word the memory read at the last clock edge. The memory
  reads at fetch in every clock in which the host does not use it, so in
  every clock in which an instruction can execute, instr is the word at
  pc. In the clock after a PROG word instr is undefined, and in the clock
  after a PEEK it is the word that was read back; the engine is stopped in
  that clock, because a word is written or read back only with RUN = 0 and
  RUN is set by a later frame.

## The last word

Added 2026-12-29 (docs/decisions.md). Bits 15:8 of the START register are
LAST, the address of the last word of the program.

- **PC + 1 from the last word is word 0.** An instruction that completes
  at word LAST and is not a taken JMP or JMPF is followed by word 0. At
  every other word PC + 1 is the next word, and word 0 follows word 255.
- **A jump goes first.** A JMP or JMPF at word LAST that is taken goes to
  its target; one that is not taken is followed by word 0.
- **0 means 63.** With bits 15:8 written as 0, the last word is 63. Reset
  leaves the register at 0. So a host that writes START as it did for the
  64-word memory, and a host that never writes it, gets what it had: word
  0 follows word 63. Five of the programs of 2026-12-27 fill 64 words and
  run on into word 0. For a memory used to its end, LAST is 255.
- **Read like START's neighbours.** LAST is read in the clock an
  instruction executes. A START write changes it at the command edge, and
  the instruction at that edge uses the old value. CLR loads bits 7:0 into
  PC and leaves LAST alone.
- **PC above LAST** is no error: PC + 1 runs on, through word 255 to word
  0. PTR takes no notice of LAST.
- **The assembler** takes `.cfg LAST n`, 1 to 255, and puts it into the
  upper byte of the START value it carries with the program. It refuses a
  program of more than 64 words that has no `.cfg LAST`.
- **The engine's port.** `last` is the last word itself, 63 for a register
  that holds 0.

## Far jump

Added 2026-12-29 (docs/decisions.md). Opcodes 14 and 15 stay reserved and
execute as NOPs.

| op | Mnemonic | Word | Effect |
|---|---|---|---|
| 10 | JMPF | `[15:12] 10, [11:9] cond, [8] ignored, [7:0] target` | If cond holds, `PC <= target`, any of the 256 words. Else PC + 1, by the rule of "The last word". |

- **The conditions** are the eight of JMP with the same numbers, and X--
  and Y-- count down on a far jump as on a JMP, only when it is taken.
- **No delay.** JMPF is the one instruction without a delay field: bits
  11:9 hold the condition. The delay counter is 0 after it, taken or not,
  so the next instruction executes at the next tick. Bit 8 is ignored; the
  assembler writes 0 and refuses a delay in brackets.
- **JMP is unchanged.** It keeps its delay and stays in its page.
- **Never stalls.** PIN and !PIN read the synchronized input that JMPPIN
  selects, as JMP does.
- **Assembler.** `JMPF [cond,] label`, with the conditions written as for
  JMP. The label can be in any page.

## CRC of 32 bits

Added 2026-12-29 (docs/decisions.md). The CRC register and its polynomial
are 32 bits. Everything in "CRC register" holds with that width; a program
and a host that use 16 bits or less see no difference.

- **POLYH** is the upper half of the polynomial: bits 31:16, where POLY
  (config register 7) is bits 15:0. The highest set bit of the 32 marks
  the width, up to 32. 0xEDB88320 is the 32-bit polynomial usually written
  0x04C11DB7, of Ethernet: POLY 0x8320, POLYH 0xEDB8.
- **CFG2, host command 6.** The frame is that of CFG, with a second bank of
  eight registers for each engine. Register 0 of it is POLYH, 16 bits, 0
  after reset, written at any time, unchanged by CLR. Registers 1, 2 and 7
  of engine 0's bank are LINEDIV, LINECFG ("Line unit") and FALLBACK
  ("Engine 0 without its macro"). Registers 3 to 6, and registers 1, 2 and
  7 of the other engines, are reserved and a write to them is ignored.
- **A write to POLY clears POLYH.** So a host that knows only POLY always
  gets a CRC of 16 bits or less. For a wider one, write POLY first and
  POLYH after it. A write to POLYH leaves POLY alone.
- **ONES** fills from bit 0 up to the highest set bit of the 32-bit
  polynomial. A step shifts all 32 bits, with a 0 into bit 31.
- **CRCL and CRCH** are still CRC[7:0] and CRC[15:8].
- **SWAP.** `CRC SWAP` is a load with arg bit 1 set (arg 0x82): CRC[31:16]
  and CRC[15:0] change places. Nothing else changes, and a second SWAP
  puts them back. Bit 0 is ignored when bit 1 is set. CRCL and CRCH then
  read what was CRC[23:16] and CRC[31:24].
- **Sending a wide CRC** needs no SWAP: the sender of "CRC register"
  shifts the register as it goes, so `MOV OSR, CRCL` brings the next eight
  bits each time, four times for 32 bits.
- **Checking a wide CRC.** Compare CRCL and CRCH, `CRC SWAP`, compare
  again. An Ethernet frame taken in with its check sequence leaves
  0xDEBB20E3.
- **The engine's port.** `poly` is 32 bits, POLYH above POLY.
- **The assembler** takes `.cfg POLYH`, and `isa.crc_poly` gives all 32
  bits.

## The ID byte

Added 2026-12-29 (docs/decisions.md). The first byte of every reply is 0x6D.
It was 0x4D (docs/isa-v0.md line 147) for the chip with its program memory
in flip-flops, up to the tag chip-v1.

- **A host tells the two chips apart by it,** and their FPGA builds too.
  With 0x4D it has 64 words, a 16-bit CRC and no host command 6. With 0x6D
  it has what the sections dated 2026-12-29 and later describe.
- **Only bit 5 differs.** Bit 7 stays 0, so MISO is low in the first bit of
  a frame, and the byte has as many changes of level as before, which the
  test of MISO's timing counts on. A host that reads the byte one bit early
  sees 0xDA, where it saw 0x9A.

## Reading the program memory back

Added 2026-12-30 (docs/decisions.md). Host command 5 is PEEK: the host
reads the words of a stopped engine's memory macro, so it can check what it
loaded before it starts an engine.

- **The read-back register** is 16 bits, one for the whole chip, 0 after
  reset. Nothing but a PEEK and reset changes it.
- **A PEEK to a stopped engine** reads the word at that engine's PTR from
  its macro at the command edge, and PTR + 1 follows as for a PROG word,
  wrapping at 256. The word is in the read-back register no later than
  four clocks after the command edge. The reg and data fields of the frame
  are ignored.
- **A PEEK to a running engine** reads nothing: PTR and the read-back
  register stay, and the engine goes on executing its program word for
  word, at its speed.
- **The reply of a PEEK frame** carries the read-back register in place of
  status and rx_head: ID, then bits 15:8, then bits 7:0. It is the
  register as it stands at the clock in which other frames take the status
  (edge 3 of the 8th bit), so it holds the word of the PEEK before this
  one. That goes for every frame with command 5, whichever engine it names
  and whether that engine runs. A frame that is cut off after its 8th bit
  still returns it, and reads nothing.
- **N words take N + 1 frames:** write PTR, send N + 1 PEEK frames and
  drop the first reply. The last frame reads word PTR + N as well, and
  that word stays in the register. The fastest frames of "Host port
  timing" leave 67 clocks between one command edge and the next reply
  latch.
- **A PEEK frame returns no status,** and the push and pop flags of its
  latch are not used.
- **A word never written** reads back undefined, as it would execute.
- **The engine afterwards.** A PEEK changes nothing in the memory and
  nothing in the engine. The rule of "Program memory of 256 words" holds
  after it: an engine started by the next frame executes the word at PC.
- **Reset** clears the register, also when it comes in the clocks between
  a PEEK's command edge and the word's arrival.

## Engine 0 without its macro

Added 2026-12-30 (docs/decisions.md). Engine 0 keeps a second copy of its
words 0 to 31, the first page, in flip-flops, and the host can tell it to
execute from that copy. The memory macro is new to this process's shuttles;
if the macros of a chip do not work, engine 0 still runs every program that
stays in one page.

- **Two copies.** A PROG word to engine 0 with PTR below 32 is written to
  the macro and to the flip-flop copy, whatever FALLBACK is. With PTR at 32
  or above it is written to the macro alone. Like the macro, the copy has
  no reset, a word never written is undefined, and a PROG word at the
  first reset edge is still written to both ("Reset").
- **FALLBACK** is bit 0 of register 7 of engine 0's second bank (host
  command 6, CFG2). It is 0 after reset and unchanged by CLR. A write
  takes effect only while engine 0 is stopped (RUN = 0 at the command
  edge); a write to a running engine 0 is ignored. Bits 15:1 are ignored.
  Engines 1 to 3 have no copy and no such bit.
- **With FALLBACK = 1** the word engine 0 executes at PC is the word of
  the copy at PC bits 4:0. PC, START, LAST, PTR and the target of JMPF are
  8 bits as always, so each of the seven pages above the first shows the
  copy once more. A program whose PC stays in the first page runs clock for
  clock as it runs from the macro. One that runs on past word 31 does not:
  from the macro it goes on to word 32, from the copy it is at the copy's
  first word again. LAST = 31 makes both go back to word 0.
- **Nothing of the macro is used then.** With FALLBACK = 1, no pin, status
  bit, FIFO byte or reply of engine 0 depends on what its macro puts out,
  except the reply of a PEEK.
- **A word loaded where PC stands** is the one executed, as with the
  macro.
- **PEEK reads the macro,** whatever FALLBACK is. That is the check: load
  engine 0, read it back, and if the words are wrong, set FALLBACK: the
  copy holds the program already. The host decides; the chip does not
  test its macros.
- **The other engines** have no second copy. An engine whose macro reads
  back wrong is left stopped.
- **The assembler** has no word for FALLBACK: it says something about one
  chip, not about a program. `isa.FALLBACK_REG` is the register's number.

## WAIT with a limit

Added 2026-12-31 (docs/decisions.md). Bit 6 of a WAIT word is LIMIT. It was
one of the three bits that docs/isa-v0.md line 90 calls ignored; bits 5:4
stay ignored.

| op | Mnemonic | arg bits | Semantics |
|---|---|---|---|
| 1 | WAIT | `[7] pol, [6] limit, [5:4] ignored, [3:0] idx` | limit = 0: stall until `in[idx] == pol`, as before. limit = 1: stall until `in[idx] == pol` or X == 0, and `X <= X - 1` on every tick it stalls. |

- **One tick of a WAIT with LIMIT.** The instruction looks at the input
  first. If `in[idx] == pol`, it completes and X is left alone. If not, and
  X is 0, it completes too: the limit has run out. If not, and X is not 0,
  it stalls and X goes down by one.
- **X is the most ticks it stalls.** With X = n when the instruction is
  reached, it looks at the input on at most n + 1 ticks in a row and
  completes on the last of them whatever the input shows. With X = 0 it
  never stalls: it looks once and the program goes on.
- **What X holds afterwards.** If the input came, the ticks that were
  left: n less the ticks it stalled. So the same instruction measures how
  long an input took. If the limit ran out, 0. An input that comes at the
  last look leaves 0 as well. X alone does not tell these two apart; a
  program that has to know looks at the input again, with JMP PIN, or
  loads X one higher than the longest time it accepts.
- **It completes like any instruction.** PC goes on by the rule of "The
  last word", and the delay field is paid after it, whichever way it ended.
  STALLED is 1 while it stalls. The input is the synchronized one. Y, ISR,
  OSR, the CRC register, the FIFOs and the pins are not touched.
- **Two sentences of the Timing model, amended.** "Only three things
  stall: WAIT with its condition false" is still the list, but a WAIT with
  LIMIT whose condition is false stalls only while X is not 0. "If it
  stalls, PC and all state hold" holds for every stall but this one, in
  which X counts. Everything but X holds here too.
- **RUN = 0 and CLR.** A stopped engine has no ticks, so X holds in the
  middle of a wait and counts on when RUN is 1 again. CLR sets X to 0, as
  always.
- **A WAIT with bit 6 = 0 is unchanged** and never writes X.
- **Longer limits** are a loop around it: Y counts rounds of a WAIT with
  X = 255, which `MOV X, ~NULL` loads.
- **Engine 0 in fallback** does the same: the engine does not know where
  its word came from.
- **The ID byte stays 0x6D.** No chip with that byte has left the
  repository's branches.
- **Assembler.** `WAIT PIN name, pol, LIMIT`. Without the third word it
  assembles as before, with bit 6 = 0. `isa.WAIT_LIMIT` is the bit.

## Frame memory

Added 2026-12-31 (docs/decisions.md). The chip has one memory more: 8,192
bytes in one macro of the process, `RM_IHPSG13_1P_4096x16_c3_bm_bist`,
beside the four engines. It is a queue of bytes with a write pointer and a
read pointer. The host fills it and one engine's TX FIFO is fed from it, or
one engine's RX FIFO is emptied into it and the host reads it later, so a
frame far longer than a FIFO goes out or comes in with no host frame in
between. Host command 7, MEM, is the way to all of it, and one MEM frame
returns an engine's program counter. No instruction is new and
src/engine.v does not change: a program uses PULL and PUSH as before.

| Name | Bits | Meaning |
|---|---|---|
| WP | 13 | the address the next byte is written at |
| RP | 13 | the address of the next byte to leave |
| BEGIN, END | 13 each | the loop of REPEAT: its first and its last byte |
| ROUTE | 2:0 RECORD (2 EN, 1:0 SRC), 6:4 FEED (6 EN, 5:4 DST), 8 REPEAT | which RX FIFO is emptied into the memory, which TX FIFO is fed from it |
| head | 8 and a flag | the byte at RP, read out of the macro ahead of its use |

- **The bytes** have the addresses 0 to 8191, and WP + 1 and RP + 1 go from
  8191 to 0. Like the program memory, the bytes are not reset, and one that
  was never written is undefined.
- **Empty and full.** The memory is empty when RP = WP. It is full when
  WP + 1 = RP, so it holds 8,191 bytes at a time. Every pair of pointers is
  a legal state: the memory holds the bytes from RP up to WP - 1.
- **A byte is written** at WP, and WP + 1 follows at the same edge. RECORD
  never writes to a full memory; a PUT can ("A write while a loop plays").
- **A byte is taken** from the head, never from the macro itself. At that
  edge the head becomes empty and RP moves on: to RP + 1, or to BEGIN when
  REPEAT is 1 and RP was equal to END.
- **Reading ahead.** At a clock edge at which no byte is written, the head
  is empty, no read is under way and RP is not WP, the macro reads the byte
  at RP: a read is under way. At the next edge that byte is in the head, and
  it stays there until it is taken. All four conditions are as they stand
  before the edge. The macro has one port, which is why a write goes first.
- **So a byte needs three edges.** A byte written to an empty memory at
  edge t is read at t + 1, is in the head at t + 2 and can be taken at
  t + 3 at the earliest. After a byte is taken at edge t, the next one can
  be taken at t + 3 at the earliest, and one edge later for each edge from
  t + 1 on at which a byte is written before the macro has read. A byte
  that is written at the edge after the read, or later, costs nothing.
- **REPEAT.** With REPEAT = 1, the byte at END is followed by the byte at
  BEGIN, so the bytes from BEGIN to END leave again and again. RP = WP
  still means empty: for a loop that never ends, WP lies outside it. The
  rule looks only at the address of the byte that is taken, so an RP
  outside the loop runs on by + 1 until it comes to END.

### The MEM frame

`[23:21] 7 | [20:19] eng | [18:16] reg | [15:0] data`. The reg field says
what the frame does at its command edge and what its reply carries.

| reg | Name | At the command edge | Reply, bits 15:8 and 7:0 |
|---|---|---|---|
| 0 | PUT | if accepted: `data[7:0]` is written | MSTAT, head byte |
| 1 | GET | if accepted: the head byte is taken | MSTAT, head byte |
| 2 | WP | if `data[15]` = 1: `WP <= data[12:0]` | `{3'b000, WP}` |
| 3 | RP | if `data[15]` = 1: `RP <= data[12:0]` | `{3'b000, RP}` |
| 4 | BEGIN | `BEGIN <= data[12:0]` | MSTAT, head byte |
| 5 | END | `END <= data[12:0]` | MSTAT, head byte |
| 6 | ROUTE | `ROUTE <= data`, the seven bits it has | MSTAT, head byte |
| 7 | PC | nothing | status of engine eng, PC of engine eng |

- **MSTAT** is a byte: bit 0 VALID, bit 1 FULL, bits 7:2 zero. VALID is 1
  when the head holds a byte and FEED is off. FULL is 1 when the memory is
  full or RECORD is on. The head byte of a reply reads 0 whenever VALID is
  0, as rx_head does.
- **The reply** is taken where every reply is taken, at edge 3 of the 8th
  bit ("Host port timing"), and shows the memory as it stands after edge 2.
  The first byte is the ID as always.
- **PUT and GET are accepted or refused at that latch,** as PUSH and POP
  are: a PUT is carried out only if FULL was 0 in its reply, a GET only if
  VALID was 1. So FULL = 0 in the reply of a PUT frame means that byte was
  written, and VALID = 1 in the reply of a GET frame means the head byte of
  the reply is exactly the byte that was taken. This is exact because
  ROUTE changes only through a MEM frame: while RECORD is off only the host
  writes, and while FEED is off only the host takes.
- **A pointer is read without writing it.** A WP or RP frame with
  `data[15]` = 0 changes nothing, and its reply is the pointer. With
  `data[15]` = 1 the reply is still the pointer as it was at the latch.
  `data[14:13]` are ignored. The reply is the 13 bits of the register:
  an RP read while a byte is in the head is the address of that byte.
- **A write to WP or RP empties the head** and drops a read that is under
  way, at the command edge, whatever the value. The byte at the new RP is
  then read by the rule of "Reading ahead", so it is in the head two edges
  after the command edge if nothing is written at the first of them.
- **A pointer write wins.** If a byte is written at the command edge of a
  WP write, the byte goes to the old WP and WP is the host's value. If a
  byte is taken at the command edge of an RP write, the byte is taken and
  RP is the host's value.
- **BEGIN, END and ROUTE** are written at any time and take effect at the
  command edge. What is decided at that edge still uses the old value.
  `data[15:13]` of BEGIN and END and the bits of ROUTE that the table does
  not name are ignored.
- **eng** is used by the PC frame only, and data by neither GET nor PC.
  PUT ignores `data[15:8]`.
- **A frame cut off** before its 24th bit does nothing, and from its 8th
  bit on it has returned its reply, like every frame.
- **No other host command** changes the memory, its pointers, BEGIN, END
  or ROUTE.

### RECORD and FEED

- **RECORD.** While RECORD EN = 1, at every clock edge: if the RX FIFO of
  engine SRC is not empty and the memory is not full, one byte moves from
  the head of that RX FIFO into the memory. It is written as every byte is,
  at WP.
- **FEED.** While FEED EN = 1, at every clock edge: if the head holds a
  byte and the TX FIFO of engine DST is not full, the head byte is taken
  and goes into that TX FIFO.
- **Like a link.** Both decide on the flags as they stand before the edge,
  so a byte an engine pushes at one edge is recorded at the next, and a
  byte fed at one edge can be pulled at the next. RUN plays no part. SRC
  and DST may be the same engine. Engine CLR empties that engine's FIFOs
  and changes nothing in the memory, its pointers or ROUTE; a byte that is
  fed at the edge of the destination's CLR is lost with the rest of that
  TX FIFO, and the byte at the head of the source's RX FIFO is still
  recorded at the edge of the source's CLR.
- **The host is refused on those two FIFOs,** as on a linked one ("Host
  port and status byte on a linked FIFO"): while RECORD names an engine,
  its RX_VALID reads 0 and rx_head reads 0; while FEED names an engine,
  its TX_FULL reads 1. The other status bits show the real FIFO state.
  RECORD names engine SRC, and FEED engine DST, only while its EN is 1.
- **The host is refused at the memory's two ends as well:** while RECORD
  is on, FULL reads 1 and no PUT is accepted; while FEED is on, VALID
  reads 0 and no GET is accepted. Pointers, BEGIN, END and ROUTE stay
  open to the host.
- **A link goes first.** While an enabled LINK names the RX FIFO of engine
  SRC, RECORD moves nothing: the link has that FIFO. While the LINK of
  engine DST itself is enabled, FEED moves nothing: the link has that TX
  FIFO. The status bits of the rule before this one read the same either
  way.
- **Frames.** The memory carries bytes only. Where a frame ends is the
  host's business: it reads WP before and after, or the program sends a
  count.

### The program counter

- **The PC frame** is a MEM frame with reg = 7. Its reply is the status
  byte of engine eng, as in every frame, and after it the engine's PC in
  place of rx_head. Both are taken where every reply is taken, so the PC
  is the one after edge 2 of the 8th bit: an instruction that completes at
  edge 2 has moved it, and one that completes at edge 3 has not. The frame
  changes nothing, and the accept flags of its latch are not used.
- **PC** is the address of the word the engine executes next. It moves on
  at the edge that completes an instruction, so while the delay of an
  instruction runs it is already the address after it; while an
  instruction stalls it is the address of that instruction.

### Reset, and what else stays as it was

- **Reset** makes WP, RP, BEGIN, END and ROUTE 0 and empties the head; a
  read that is under way is dropped. The bytes are not reset. A byte that
  is written at the first edge with rst_n low, by a PUT or from an RX
  FIFO, is still written at the old WP, as a PROG word is ("Reset").
- **One sentence of "Sentences made exact", amended.** "So are the fields
  that a command does not use: reg outside CFG and CFG2" now reads: reg
  outside CFG, CFG2 and MEM.
- **The ID byte stays 0x6D.** A host that has to know whether the memory
  is there writes RP with 0x8000 + n and reads it back: a chip without the
  memory ignores command 7 and returns status and rx_head.
- **Engine 0 in fallback** and every program are as before. The assembler
  has no word for the memory: ROUTE says something about the host's use of
  a program, not about the program.
- **Speed.** The memory gives a byte every third clock and takes one every
  clock. A program that pulls faster than that stalls or, with NOBLOCK,
  gets X.
- **A write while a loop plays.** With REPEAT = 1 and BEGIN equal to
  WP + 1, the take of the byte at END puts RP at WP + 1: after that edge
  the memory is full. Two kinds of write get past that. A byte that RECORD
  or a PUT writes at that very edge found the memory not full before the
  edge: it is written, and WP is then equal to RP. A PUT whose reply said
  FULL = 0 before that edge, and whose own edge comes later and finds the
  memory still full, is written all the same (this needs FEED on): WP is
  then equal to RP unless a byte is taken at the PUT's own edge. With WP
  equal to RP the memory counts as empty while the bytes are still in it.
  After a PUT to a full memory, FULL = 0 in a reply no longer means that
  the memory has room, and a write can make WP equal to RP again, until
  the host writes WP or RP. A host that writes bytes while a loop plays
  keeps WP + 1 away from BEGIN. In no other case is a byte written to a
  full memory. The writing of a byte makes WP equal to RP in one case
  more, and that one needs no REPEAT: RECORD writes a byte at the command
  edge of an RP write whose value is WP + 1. WP moves on to the value the
  host gave RP ("A pointer write wins"), and the memory counts as empty.

## Line unit

Added 2026-12-31 (docs/decisions.md). The chip has one line unit, beside
engine 0: the bit clock, the receiver and the sender of a USB line at full
speed (12 Mbit/s) or low speed (1.5 Mbit/s). It turns the two lines into
bytes for a program and a program's bytes into the two lines, with the bit
stuffing and the end of a packet done on the way. Three instructions are
new: RECV and SEND speak to the unit, and CRCB takes a whole byte into the
CRC register. What the bytes mean is the program's and the host's: the unit
knows no PID, no address and no CRC.

| Name | Bits | Meaning |
|---|---|---|
| LINEDIV | 15:8 INC, 7:0 MOD | a bit of the line lasts MOD / INC clocks |
| LINECFG | 0 ON, 1 LOW | ON = 1: the unit works. LOW = 1: low speed, the idle level is D- high |
| phase | 8 | the bit clock |
| BYTE, WAITS | 8 and a flag | the last byte received; WAITS is 1 from its arrival until RECV takes it |
| ENDED | a flag | a packet has ended; 1 until RECV takes it |
| HOLD, HELD | 8 and a flag | the byte SEND wrote; HELD is 1 until the sender takes it |

- **The pads are fixed.** D+ is uio[0], pin 8 of the pin space, and D- is
  uio[1], pin 9. The unit reads the two as synchronized inputs, the same
  `in[8]` and `in[9]` that a WAIT of that clock reads.
- **While the unit sends** it has both pads: uio_oe[0] and uio_oe[1] are 1
  and uio_out[0] and uio_out[1] are its levels for D+ and D-. The output
  and direction registers of pins 8 and 9 are not changed by that. An OUT
  or a SETP still writes them, and they show again at the edge at which
  the unit stops sending.
- **J and K.** With LOW = 0, J is D+ high and D- low. With LOW = 1, J is D+
  low and D- high. K is the other one of the two. J is the idle level. The
  pull-up that tells a host the speed is not the unit's: a program drives
  a third pad for it.
- **ON = 0** holds the unit in its reset state: the phase is 0, no byte
  waits, no packet has ended, no byte is held, it does not send, the
  receiver is before a packet with all its counts at 0, and what it
  remembers of the line is low: D+ and D- at the edge before, the level
  and the level at the last look all count as 0. Every edge at which ON is 0 leaves the unit in
  that state, as a chip reset does. LINEDIV and LINECFG themselves are 0
  after a chip reset and are changed by nothing but a write.
- **ON is read before the edge, like everything else.** A write that
  makes ON 0 at command edge c changes nothing at c. The unit goes to its
  reset state at edge c + 1. In the clock between the two it is as edge c
  left it: it still has the pads if it sends, and a RECV at edge c + 1
  still takes a byte that waits or a packet's end, and a SEND at c + 1
  completes or stalls by HELD as it stands; what it writes is lost.
- **One edge.** Everything below happens at clock edges, and every
  condition is taken as it stands before the edge: the two inputs, LINEDIV
  and LINECFG, the unit's own state, and what engine 0's instruction of
  that edge does.

### The bit clock

- **Every edge** with ON = 1 the phase goes up by INC. If the sum is MOD
  or more, MOD is taken off and the edge is the end of a bit. The sum has
  nine bits and the phase keeps the low eight of the result.
- **A line that falls sets it.** If the unit is not sending and D+ or
  D- is low where it was high at the edge before, the phase counts from
  0 at this edge: the sum is INC. This is all the clock recovery there
  is. Where J and K follow each other one of the two lines falls, and
  one falls where both go low for the end of a packet. A line that
  rises sets nothing. D+ and D- at the edge before are kept up at every
  edge with ON = 1, also while the unit sends, when they set nothing.
- **The middle of a bit** is the edge at which the phase, before INC is
  added and after a line that falls has made it 0, is at least MOD / 2
  and less than MOD / 2 + INC. MOD / 2 is rounded down.
- **Settings.** 48 MHz and full speed: INC 1, MOD 4. 60 MHz and full
  speed: INC 1, MOD 5. 50 MHz and low speed: INC 3, MOD 100, which makes
  bits of 34, 33 and 33 clocks in turn. `isa.linediv_for` gives the value
  for a clock and a bit rate.
- **Every value of LINEDIV** follows these rules and those of the two
  sections below, also INC 0, MOD 0 and a MOD below 4 times INC. Only
  with a bit of 4 clocks or more does what is sent keep the standard.
  Which lines are received is the last point of this section.
- **Full speed is not for 50 MHz.** There a bit would be 4 or 5 clocks in
  turn, 80 or 100 ns where the standard asks 83.33 ns within 0.25 % and
  an edge within 3.5 ns. The unit is exact only where the clock is a
  whole multiple of the bit rate, or as with low speed at 50 MHz close
  enough for the standard: its edges are at most 13.3 ns from their
  places, and a low-speed device may be 95 ns off.

### Receiving

The receiver looks at the line at the middle of a bit, if no byte is held
and the unit is not sending. It reads the level, D+ and D- of that edge.

- **The level** is D+, except at an edge with both lines high: there it
  is what it was at the edge before. So where the lines cross with both
  high for a moment, the level changes when the second one falls. It is
  kept up at every edge with ON = 1, like the two lines at the edge
  before.
- **The bit** is 1 if the level is what it was at the last look, and 0
  if it has changed (NRZI). Both lines low is not a bit: it is the end
  of a packet. Every look is a last look for the next one, also one
  that sees both lines low, after which the level is remembered as low.
  Through a time without looks the level of the last look before it is
  kept.
- **Before a packet** the receiver counts 0 bits in a row. A 1 after
  three or more of them is the last bit of SYNC: a packet begins, and the
  next bit is bit 0 of its first byte. A 1 after fewer, or both lines
  low, sets the count back to 0.
- **In a packet** it counts 1 bits in a row. A packet begins with that
  count at 1, for the last bit of SYNC, and with no bit of a byte taken.
  After six, the next bit is the stuffed 0: it is dropped and the count
  starts again at 0. If that bit is a 1, the packet has ended for the
  unit: ENDED becomes 1 and the receiver is before a packet again, with
  its count of 0 bits at 0.
- **A byte.** Every other bit is a data bit, the first of a byte its bit
  0. At the edge that takes in the eighth, BYTE becomes that byte and
  WAITS becomes 1. A byte that still waits is lost to the new one: no
  flag says so, and a program that has to know checks the packet's CRC.
- **The end.** Both lines low at a look inside a packet: ENDED becomes
  1 and the receiver is before a packet again, with its count of 0 bits
  at 0. Bits of a byte that was not complete are dropped. Both lines low
  outside a packet sets no flag.
- **While a byte is held or the unit sends** the receiver does not look:
  at every such edge it is put back to before a packet with its count of
  0 bits at 0. BYTE, WAITS and ENDED stay as they are.
- **A flag that is set and taken at one edge stays set.** If RECV takes
  the byte at the edge at which the next one arrives, the instruction got
  the old byte and the new one waits. The same holds for ENDED.

### Sending

- **SEND fills HOLD,** and HELD is 1 from that edge.
- **The start.** At an edge at which HELD is 1 and the unit is not
  sending, it begins: it has the pads from this edge on and drives J, the
  phase becomes 0, also if a line falls there, the byte in HOLD becomes
  the byte being sent, HELD becomes 0, and the count of 1 bits sent in a
  row is 0, whatever the packet before ended with. So the edge after a
  SEND to the idle unit is the start, and the J lasts one bit of the bit
  clock.
- **At every end of a bit after the start,** the first of these that
  applies:
  1. Six 1 bits have gone out in a row: both lines change, and the count
     starts again. This is the stuffed 0, and it comes after the last bit
     of a packet too.
  2. All eight bits of the byte have gone out and HELD is 0: the packet
     ends. Both lines go low.
  3. Otherwise the next bit goes out. If all eight bits of the byte have
     gone out, the byte in HOLD becomes the byte being sent first, and
     HELD becomes 0. Bit 0 goes first. For a 0 both lines change and the
     count of 1 bits starts again, for a 1 they stay and it goes up.
- **The end of a packet.** Both lines stay low for two bits. At the
  second end of a bit after they went low, J is driven, and at the next
  end of a bit the unit stops sending and gives the pads back.
- **A program sends the SYNC itself:** 0x80 is the first byte of every
  packet, and the unit sends it as any other byte.
- **The next byte has to be held in time.** A SEND completes at once
  while HOLD is free and stalls while it is not, so a program that sends
  byte after byte is paced by the line. A byte that comes after rule 2
  has been applied is the first byte of a packet of its own, after the
  end of this one.
- **LOW is read when J is driven,** at the start and at the end of a
  packet. INC and MOD are read at every edge.

### RECV, SEND and CRCB

| op | Mnemonic | arg | Effect |
|---|---|---|---|
| 11 | RECV | `[7:0] target` | WAITS = 1: `ISR <= BYTE`, WAITS becomes 0, and PC goes on. Else ENDED = 1: ENDED becomes 0 and `PC <= target`. Else it stalls. |
| 12 | SEND | ignored | HELD = 0: `HOLD <= OSR` and HELD becomes 1. Else it stalls. OSR is not changed. |
| 13 | CRCB | `[0] source`, the others ignored | over eight ticks the CRC register takes in the eight bits of OSR (source 0) or ISR (source 1), one a tick, as CRC takes in a bit |

- **RECV with a byte** completes like any instruction: PC goes on by the
  rule of "The last word". **RECV at the end of a packet** is a jump to
  any word, as JMPF is, and goes first at the last word. A byte goes
  before an end: with WAITS and ENDED both 1, RECV takes the byte and the
  next RECV takes the end.
- **Both stall like a WAIT:** STALLED is 1 and nothing changes. Their
  delay field is paid after they complete.
- **Engines 1 to 3 have no unit.** For them WAITS, ENDED and HELD are
  always 0: RECV stalls for good, and SEND completes and its byte goes
  nowhere. The same holds for engine 0 while the unit is in its reset
  state.
- **CRCB.** On each of eight ticks in a row the register takes in one bit
  of the byte by the rule of "CRC register", "Taking in a bit". On the
  first seven the instruction stays where it is: PC and the delay counter
  do not change, and STALLED is 0. On the eighth it completes, and its
  delay field is paid after that.
- **The order of the bits.** OSR: bit 0 first with OUT_RIGHT = 1, bit 7
  first with 0, the order in which OUT would send them. ISR: bit 0 first
  with IN_RIGHT = 1, bit 7 first with 0, the order in which IN took them.
  The unit's bytes have their first bit in bit 0, so a program for it sets
  both. OSR and ISR are not changed. POLY, POLYH and the two SHIFT bits
  are read at each of the eight ticks.
- **A CRCB that is cut off.** The number of the bit to take next is the
  engine's, not the word's. A tick of a CRCB that has bits left adds one
  to it. Every instruction that completes sets it to 0, a CRCB at its
  eighth tick too, and so do CLR and reset. An instruction that stalls
  leaves it. So RUN = 0 holds a CRCB where it is, and it goes on with the
  next bit when RUN is 1 again. If the word at PC is changed under it
  (the engine stopped and the word loaded, or FALLBACK written), a CRCB
  found there goes on with the next bit number, of the source it names,
  and any other instruction, once it completes, lets the next CRCB begin
  with its first bit.
- **The other bits of arg** of SEND and CRCB are ignored; the assembler
  writes 0. CRC is unchanged, also in "The other bits of arg are
  ignored".
- **Opcodes 14 and 15** stay reserved and execute as NOPs.
- **The Timing model, amended again.** Five things stall: the three of
  version 0, RECV with no byte and no end, and SEND with HOLD taken. A
  CRCB that has bits left is no stall, and it is the one instruction that
  takes more than one tick and its delay.
- **The engine's ports.** `ln_byte` (8 bits), `ln_waits`, `ln_ended` and
  `ln_held` are inputs, read in the clock a RECV or a SEND executes.
  `ln_take` is 1 in the clock a RECV takes the byte, `ln_clear` in the
  clock it takes the end, `ln_send` in the clock a SEND completes, and
  `ln_wdata` is OSR. The three strobes are 0 in every other clock and in
  the clock of a clr. Engines 1 to 3 have the four inputs at 0.
- **Assembler.** `RECV label`, `SEND`, `CRCB OSR` and `CRCB ISR`, each
  with a delay in brackets if wanted. `.cfg LINEDIV` and `.cfg LINECFG`
  are for a program of engine 0.

### The registers, reset, and what else stays as it was

- **LINEDIV and LINECFG** are registers 1 and 2 of engine 0's second bank
  (CFG2, host command 6): `eng` 0, `reg` 1 with 16 bits of data, and `reg`
  2 with ON in data bit 0 and LOW in bit 1; its other 14 data bits are
  ignored. They are written at any time, running or stopped, and the unit
  at that command edge still uses the old value. CLR of engine 0 changes
  neither them nor the unit. Registers 1 and 2 of the other engines stay
  reserved, and so do 3 to 6 of all.
- **Reset** puts the two registers to 0 and the unit into its reset
  state.
- **A stopped engine 0** does not stop the unit: with ON = 1 it receives
  into BYTE and sends what is held.
- **Engine 0 in fallback** uses the unit as before.
- **The ID byte stays 0x6D.** No chip with that byte has left the
  repository's branches.
- **Not the unit's:** the bus reset, both lines low for 2.5 us or more,
  which a second engine sees with a WAIT with a limit; suspend, a line
  idle for 3 ms; the speed pull-up; PIDs, addresses, CRCs and
  handshakes, which are the program's; the host's part of a bus; high
  speed.
- **The time before an answer is the program's.** The standard asks a
  device to begin its answer 2 to 6.5 bit times after the end of the
  host's packet, counted from the edge at which the lines leave both
  low to the first edge of the SYNC. The unit keeps no such time: it
  sends when a SEND tells it to, also while the host's end is still on
  the lines. With a tick at every clock and a host's end of two bit
  times, a SEND d ticks after the RECV that took the end has that first
  edge at least 0.5 + d / 4 bit times after the host's end at 48 MHz,
  0.2 + d / 5 at 60 MHz and about d / 33.3 - 0.36 at low speed and 50
  MHz, and up to a clock later: the host's edge falls anywhere between
  two clocks. The look that sets ENDED is counted from the start of the
  host's end, where a line falls, so after a longer end the answer is
  earlier by as much. With an end of 160 to 175 ns, 1.25 to 1.50 us at
  low speed, which is what a host may send, a SEND 7 to 22 ticks after
  that RECV keeps the 2 to 6.5 bit times at 48 MHz, 10 to 30 at 60 MHz,
  88 to 222 at low speed.
- **After a seventh 1** the receiver looks for a SYNC at once, and three
  0 bits and a 1 in the rest of the same packet pass for one. RECV does
  not tell that end from the end of a whole packet. A program checks
  the second half of the PID, the length and the CRC of what it gets.
- **Which lines are received.** The chip has no input that compares
  the two lines, so the receiver reads each for itself at every clock.
  The standard asks two things of a receiver with "must". Both lines
  may be low for up to 14 ns where they cross, 210 ns at low speed, and
  a receiver must not take that for an end (USB 2.0, 7.1.4). And an end
  of 82 ns, 670 ns at low speed, must be accepted (tables 7-9, 7-10),
  with edges up to 18.5 ns out of place between two, at low speed 75 ns
  for a device and 152 ns for a host (7.1.15.1). A line that falls sets
  the bit clock, so the look comes half a bit after the lines began to
  cross, when a crossing is long over and an end is not. Measured on
  the model:
  - With both lines low for the same time at every crossing, all of it
    is read. At 48 MHz edges up to 19 ns out of place between two are
    read, with the lines crossing in the same instant as with both low
    for up to 30 ns or both high for 14 ns. At 60 MHz it is 30 ns with
    14 ns, at low speed and 50 MHz 230 ns with 210 ns.
  - An end is taken wherever it falls if it lasts 63 ns or more at
    48 MHz, 51 ns at 60 MHz, 365 ns at low speed.
  - Not all is read where the two kinds of crossing differ, J to K
    and K to J: both lines low for longer at one than at the other, or
    low at one and high at the other, as when one line is slower than
    the other or slower in one direction. Count the time both are low
    as above 0 and the time both are high as below 0. The line that
    falls is then early at every second crossing by half the difference
    between the two, and the edges have that much less room: about
    19 ns less half the difference at 48 MHz, 31 ns less at 60 MHz,
    235 ns less at low speed.
    - Both low for 14 ns one way and not at all the other way, or both
      high for 14 ns one way only: edges up to 12 ns out of place
      between two are read at 48 MHz, where the standard allows 18.5,
      and 24 ns at 60 MHz. At low speed with 210 ns it is 125 ns: a
      device's 75 ns is read, a host's 152 ns is not.
    - Both low for 14 ns one way and both high for 14 ns the other way,
      which is one line 14 ns late in both directions: 5 ns at 48 MHz,
      17.5 ns at 60 MHz, and at low speed with 210 ns 25 ns. None of
      the standard's three figures is read there.
    The standard gives its 14 and 210 ns for both lines low and no
    time for both lines high. It lets the lines cross anywhere from
    1.3 to 2.0 V (7.1.2.1) and an input switch anywhere from 0.8 to
    2.0 V (7.1.4.1), so an input can see either at a crossing.
  - A sender that keeps a sender's own limits, as a port without a hub
    before it does (3.5 ns, at low speed 25 ns), is read in all of
    these.
