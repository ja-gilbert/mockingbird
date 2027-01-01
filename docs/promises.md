# What the specification promises

Written by Claude on 2026-12-28 from docs/isa-v0.md, docs/isa-v1.md and
docs/info.md at main c12d17c, before any test and before opening the Verilog,
the Python model, the existing tests or the proofs.

Added when the tests had run: they are in test/test_spec_only_chip.py, and each
names its sentences by the numbers below. For a sentence with a `?`, "Sentences
made exact" in docs/isa-v1.md says which reading holds. Lines of
docs/info.md are those of c12d17c, before its list of blocks was changed.

What the session had seen. Besides the three documents it was given, for the
mechanics of a bench, test/tb.v, test/Makefile and the class in test/test.py
that sends a host frame. The headers of the test files say only that the
existing tests were not opened; they are frozen and cannot name these three.
It had also seen short notes of the project on earlier checks of the chip,
which said that those had found no fault, and nothing on how the RTL works.
That it opened nothing else rests on the instruction it was given and on its
own list of the files it opened, which is not in the repository.

Frozen meant that test/test_spec_only_chip.py, test/spec_bench.py,
test/spec_chip.py and test/spec_dry_run.py were unchanged since before their
first run on the RTL. That held for the chip of the tag chip-v1, whose ID byte
is 0x4D, and the files as frozen are in the history of main, with these
sha256:

    2a41baa01b48b90522bb338c5ec639e0053739e8887cd58ef7b718a24193aae8  test_spec_only_chip.py
    68828551d26ca4420bd8e3ccb9d12c742cac58a9e15ce9300e0e590df2f8044d  spec_bench.py
    8be9b534a69d08a36c67481c63ffdcdc3950f36a08a16688d198d05b0389ae9e  spec_chip.py
    b29c9165107ab1fa2aaa1247a8a642f3d596fe4357656cd750ba718305c04f3c  spec_dry_run.py

Changed on 2026-12-30 for the chip with its program memory in macros (ID byte
0x6D), from docs/isa-v1.md as the branch isa/sram has it and without opening
that branch's Verilog, model or other tests. By then the session had read the
RTL of the chip before it, so the four files are no longer the reading of
someone who had seen no RTL of the project. Sixteen rows quote a sentence that
the branch rewrote: A3, F17, G3, G6, C8, C9, M18, N1 to N5, X1, U3, D1 and D3
now give the new words. The rows of the last five sections, B, K, V, W and Y,
are new. D1 and D3 quote the page's example with the ID 0x6D: on the branch
the page still printed `4D 10 00` and `4D 1C 00`, which the test of the
example found. tests/test_spec_only_frozen.py holds the four files to the hashes
they have since this change.

The sections of 2026-12-30, "Reading the program memory back" and "Engine 0
without its macro", have the rows Q and Z, and their tests are in
test/test_spec_only_readback.py. Rows, tests and the two additions to the
second model were written on 2026-12-30 from the text of those sections, when
no RTL for them existed, and were frozen then: the sha256 of the files are in
tests/test_spec_only_frozen.py. No chip had run them. They were tried on the
second model, and that model was then broken in 50 places, one at a time
(a read-back that moves PTR by 2, a copy of 64 words, a FALLBACK that CLR
clears, and so on); the tests noticed each. The session had not opened the
stand-in chip, the tests or the brief that came with the change. It had seen
short notes of the project with the design in outline. test_spec_only_chip.py
itself sends no whole frame of host command 5 and never writes FALLBACK; its
rows C8 and W7 quote what the two sections left of their sentences.

Three sentences of the two sections have no row, because no pin can show them:
that the word is in the read-back register "no later than four clocks after
the command edge" (no frame can look that soon; row Q9 holds what follows from
it), that "a word never written reads back undefined", and that with
FALLBACK = 1 nothing of engine 0 "depends on what its macro puts out": both
memories always hold the same words 0 to 31, so the pins cannot tell which
one was used there.

Changed on 2026-12-30 for the section "WAIT with a limit", which
docs/isa-v1.md gets on 2026-12-31. Bit 6 of a WAIT word, one of the bits that
the sentence of row F15 calls ignored, is LIMIT from then on.
test_wait_for_every_input set bits 6:4 of its WAIT words and now sets bits
5:4. The section has the rows F18 to F38, and their tests are in
test/test_spec_only_wait.py. Rows, tests and the limit in the second model
were written that day from the section's text, when no RTL for it existed,
and were frozen then: the sha256 are in tests/test_spec_only_frozen.py. No
chip had run them. They were tried on the second model, and that model was
then broken in 52 places, one at a time (a limit in bit 5, an X that counts
in the delay in front of the WAIT or while the engine is stopped, a limit
that is one look late, and so on); the tests noticed each. The session had
not opened the brief for the change, what comes with it or a scratch chip.
No sentence of the section had to be read in more than one way. Two have no
row because they say nothing about the pins: the one on the assembler, and
"No chip with that byte has left the repository's branches".

Changed on 2026-12-31 for the section "Frame memory", which makes host
command 7 the MEM frame. Row C8 quotes the sentence as it reads now. Two
places of the tests sent a whole frame with command 7 to see that it did
nothing: test_command_7_does_nothing_and_6_is_the_second_bank, which keeps
its half on command 6 under a new name, and one line each of the random runs
of test_spec_only_chip.py and test_spec_only_readback.py, which now send
command 7 with reg 7, the frame that changes nothing. The section has the
rows K8 to K65, the data sheet page the rows D6 and D7 (lines of the page as
it is with the memory in its list), and their tests are in
test/test_spec_only_frame.py. Rows, tests and the memory in the second model
were written from the section's text, when no RTL for it existed, and were
frozen then: the sha256 are in tests/test_spec_only_frozen.py. No chip had
run them. They were tried on the second model, and that model was then
broken in 136 places, one at a time (a read that starts at an edge
with a write, a byte that is fed one edge late, a pointer write that leaves
the head alone, a loop that looks at the new END, and so on); the tests
noticed each. The session had not opened the design note of the change, the
brief, what comes with it or a scratch chip. Two sentences could be read in
more than one way: whether a byte that is written at the edge at which a read
ends holds that byte up, and at which clock a PC frame takes the PC. Both
were asked about before a test was written, and the section says it now, so
no reading had to be taken. Some sentences have no row because the pins
cannot show them or because they promise nothing: the name of the macro, "one
that was never written is undefined" (no test reads a byte that it has not
written), "a chip without the memory ignores command 7", and the one on the
assembler.

Changed on 2027-01-01 for one sentence of "Frame memory". It said "Nothing is
ever written to a full memory". The proofs of the memory found a case in which
the chip does write to one, and the section now says "RECORD never writes to a
full memory; a PUT can" and has a new last point, "A write while a loop
plays". Row K15 and the docstring of test_full_empty_and_all_the_bytes quote
the sentence as it reads now; no expectation of the 19 tests changed. Rows K66
to K72 and test_a_write_while_a_loop_plays are new ("Two kinds of write get
past that" has no row of its own). They were written from the new point's text
when the RTL of the memory existed: the session had not read that RTL or the
first model, and the thread that redid the proofs had told it that both do in
this corner what the point says. The second model already did and was not
changed: it had the PUT accepted at the latch of its reply and written at its
command edge, whatever an engine took between the two, and RECORD decide on
the memory as it stands before the edge. It was broken again, now in 143
places, seven of them new for this point; the tests noticed each, and the
seven are noticed by the new test alone. The files were frozen again before
the new test ran on any chip.

Changed once more on 2027-01-01 for the last sentence of "A write while a loop
plays". It said "in no other case does the writing of a byte make WP equal to
RP". A review of the proofs found one more case, without REPEAT: a byte that
RECORD writes at the command edge of an RP write whose value is WP + 1. The
point says so now. Row K72 quotes the sentence that stays, "In no other case
is a byte written to a full memory.", and is seen as before. Rows K73 and K74
and test_a_recorded_byte_at_the_edge_of_an_rp_write are new. No expectation of
the 20 tests changed. The new test was written from the new sentences after
the thread that redid the proofs had told the session that the first model and
the RTL do this; the session had read neither. The second model already did
and was not changed: RECORD decides on the memory as it stands before the
edge, and the pointer write comes with the command. It was broken again, now
in 148 places, five of them new for this case; the tests noticed each, and the
five are noticed by the new test alone. None of the 20 tests had noticed that
the old sentence was false: none recorded a byte at the edge of an RP write.
The files were frozen again before the new test ran on any chip.

Changed on 2026-12-31 for the section "Line unit", which docs/isa-v1.md gets
with the full-speed USB change: one line unit beside engine 0 and the
instructions RECV (11), SEND (12) and CRCB (13). Rows F17, W7 and D5 quote
their sentences as they read now, and the rows D1 to D7 name the lines of the
page as it is with the unit in its list (D1 to D5 named those of c12d17c until
now). Four tests of test_spec_only_chip.py used opcodes 11 to 13 as reserved
ones or quote a sentence that was rewritten: test_reserved_opcodes_do_nothing
now runs 14 and 15, test_every_other_instruction_takes_one_tick_and_its_delay
and test_nothing_else_changes_the_crc_register run 12, 14 and 15 in place of
11 to 15 (a SEND takes one tick where there is no unit or the unit is off),
and the test of command 6 quotes the reserved registers as they are now. The
fallback test of test_spec_only_readback.py wrote registers 1 to 6 of engine
0's second bank as reserved ones and now writes 3 to 6. The section has the
rows U6 to U86, the data sheet page the rows D8 to D14, and their tests are in
test/test_spec_only_line.py. Rows, tests and the unit in the second model were
written from the section's text, when no RTL for it existed, and were frozen
then: the sha256 are in tests/test_spec_only_frozen.py. No chip had run them.
They were tried on the second model, and that model was then broken in 203
places, one at a time (a middle of a bit that is rounded up, a start that
leaves the phase, a seventh 1 that ends no packet, a byte that is lost when it
arrives at the edge of a RECV, a CRCB that begins again with bit 0 when its
word is changed, and so on); the tests noticed each. The session had not
opened the design note of the change, its plan, what comes with it or a
scratch chip, and was told no result of any RTL. Ten places could be read in
more than one way or said nothing: the phase when a start meets an edge of D+;
the sender's count of 1 bits at a start; the receiver's count of 0 bits when
it is before a packet again; what the last look is behind both lines low and
behind a time without looks; a CRCB whose word is changed under it; which
values of LINEDIV follow the rules; POLYH in a CRCB; the other bits of
LINECFG; D+ at the edge before while the unit sends, and the counts a packet
begins with; the first clock after ON goes from 1 to 0. All were asked about
before a test took a reading, and the section says each now, so no reading had
to be taken. Some sentences have no row because the pins cannot show them or
because they promise nothing: the engine's ports, the assembler, why full
speed is not for 50 MHz, what is "Not the unit's", and "No chip with that byte
has left the repository's branches".

Changed on 2027-01-01. The review of the full-speed USB change replaced two
sentences that rows quote and added three points at the end of the section:
the time before an answer, what follows a seventh 1, and which lines are
received. No rule of the unit changed, and the second model did not. Row U29
quotes what its sentence still says: it no longer promises that a line which
keeps the standard is received. Row D10 says 48 MHz alone. Rows U87 to U93 and
three tests of test/test_spec_only_line.py are new. No expectation of the 24
tests of 12-31 changed; test_a_packet_comes_in_edge_for_edge names U93 where
it named U29. The files were frozen again, still before any RTL for the
section existed and with no result of one told. The second model was broken
again, now in 209 places, and the tests noticed each. One sentence of the
first new point was asked about before a row quoted it. It gave the time
before an answer as one figure, which is the least: the host's edge falls
anywhere between two clock edges, so the time can be a clock more, and 24
ticks at 48 MHz could answer after 6.75 bit times where the standard's limit
is 6.5. The point says "at least" now, names the host's end of two bit times
that the figure holds for, and has new ranges of ticks; the test sums the same
ranges from the edges at the pins. The new points have sentences without a
row: what the standard asks, what a program should check, and the figures of
the third point, which its text says were measured on a model with lines in
continuous time. A test that clocks the chip cannot build such a line.

Changed again on 2027-01-01, for a receiver that reads both lines. The first
one read D+ alone; nine passages of the section are new. A line that falls
sets the bit clock, D+ or D-, and a line that rises sets nothing. A bit
compares a level that is D+ except at an edge with both lines high, where it
stays what it was. Rows U16, U24, U25, U26, U30, U31, U32, U47, U88, U89 and
U93 quote the new sentences, and rows U94 to U98 are new. The second model's
bit clock and receiver were written again from the text. Nine of the 27 tests
of test/test_spec_only_line.py changed. Five had expectations that the new
rules make different: the end of a packet now sets the bit clock behind either
level, which moves the edges of an end that comes early or late and of an end
at low speed; a packet with both lines high in place of J is no longer
received; both lines low for two clocks where D+ rises is read; and the case
that showed what the unit keeps up while it sends was built again, because
both lines going low now sets the clock itself. New cases: lines that fall in
turn at every edge around a start, the level behind ON = 0, K and both lines
high while the unit sends, lines that cross with both low or both high for one
to three clocks, and both of these in the random run. "The time before an
answer" lost "at low speed up to two clocks", and the test now sums d + 55
clocks less the length of the end there. The files were frozen a third time,
before any RTL for the section existed and with no result of one told. The
second model was broken in 230 places, and the tests noticed each; a first run
missed three breaks of the new rules, and a case was added for each. No
sentence had to be asked about. The figures of the last point keep no row: its
text says they were measured on the model.

Two sentences of "Sentences made exact" had no test among the 81: what MISO
shows on clocks beyond 24 (reading 11 below, "Not tested") and the 9th bit of a
reply when SCK is high for 1 clock (reading 7; the test leaves that bit out).
Both were written with the RTL of chip-v1 open. test/test_spec_only_added.py
holds them since 12-29, and was written with that RTL open too. The second
model as frozen had a 1 in that 9th bit where the chip has a 0; since the
change of 2026-12-30 it follows the sentence.

One row for each sentence that promises something a host or a wire can see:
pins, timing, registers, FIFOs, links, the CRC register, the host port.
`v0:35` is line 35 of docs/isa-v0.md, `v1` is docs/isa-v1.md, `info` is
docs/info.md. The words between quotation marks are the document's own. A `?`
after the number means that the sentence can be read in more than one way; the
readings are in the second part. "Seen as" says what a pin or a reply shows
when the promise is kept.

Words used below: edge 0 is the first core clock edge that samples SCK high for
the bit in question (v1:113), and edges are counted from there.

## Sizes and pins

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| A1 | v0:11 | "data path: X, Y, ISR, OSR, FIFO words" (WIDTH 8) | every register and FIFO carries 8 bits, no more and no less |
| A2 | v1:13 | "the most the host frame's 2-bit `eng` field can address" (NENGINES 4) | each of the four numbers answers for an engine of its own |
| A3 | v1:14 | "program words per engine, in eight pages of 32 words" (DEPTH 256) | 256 different words run |
| A4 | v1:15 | "bytes in each TX and each RX FIFO" (FIFO_DEPTH 16) | 16 bytes fit, the 17th does not |
| P1 | v0:23 | "`ui_in[i]`" for input 0..7, "`uio_in[i-8]`" for 8..15 | IN of one pin reads that pin and no other |
| P2 | v0:23 | "`uo_out[i]`" for output 0..7, "`uio_out[i-8]`" for 8..15 | SETP moves that pin and no other |
| P3 | v0:23 | "none (writes ignored)" for direction 0..7, "`uio_oe[i-8]`" for 8..15 | SETP DIR moves that uio_oe bit, or nothing |
| P4 | v0:26 | "input 5 = CS, input 6 = SCK, input 7 = MOSI, output 7 = MISO" | the host port answers there |
| P5 | v0:27 | "Engine writes to output 7 are masked." | MISO is not disturbed by any engine |
| P6? | v0:27 | "Engine reads of inputs 5..7 return the live pin." | an engine sees CS, SCK and MOSI, two clocks late like any input |
| P7 | v0:30 | "sets every output level to 0 and every direction to 0 (input)" | uo_out, uio_out and uio_oe are 0 in reset |
| P8 | v0:31 | "Engine CLR does not touch pins." | levels and directions stay through a CLR |

## Timing model

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| T1 | v0:35 | "A divider counter counts core clocks while RUN = 1 and asserts a tick when it reaches CLKDIV - 1, then resets to 0." | pin writes come exactly CLKDIV clocks apart, up to 65,535 |
| T2 | v0:37 | "CLKDIV values 0 and 1 both mean a tick every clock." | one instruction a clock |
| T3 | v0:38 | "the first tick after RUN rises comes exactly CLKDIV clocks later (one clock for 0 or 1), however the engine was stopped" | first pin write after a restart, for every phase of the stop |
| T4 | v0:41 | "if the delay counter is nonzero it decrements and nothing else happens" | no pin moves in a delay |
| T5 | v0:43 | "If it stalls, PC and all state hold and the delay is not started." | registers after a long stall; the whole delay follows the end of the stall |
| T6 | v0:43 | "If it completes, its effects apply, PC advances or jumps, and the delay counter is loaded from the delay field." | the delay follows every kind of instruction, a taken jump too |
| T7 | v0:46 | "WAIT with its condition false, PULL with blk = 1 on an empty TX FIFO, PUSH with blk = 1 on a full RX FIFO" are the only three things that stall | every other instruction takes one tick whatever the FIFOs hold |
| T8 | v0:47 | "Status bit STALLED is 1 while stalled." | status bit 3 |
| T9 | v0:49 | "is 0..15 extra ticks after the instruction completes, including after a stall resolves" | tick counts for all 16 values |
| T10 | v0:51 | "a pin level present before clock edge t is seen by an instruction executing at edge t + 2 or later" | not at t + 1, at t + 2 for the first time, on all 16 inputs |
| T11 | v0:54 | "the pin register file registers them at the clock edge that completes the instruction" | pins move at that edge |
| T12 | v0:57 | "The pad shows the new level from that edge on." | and at no other time |
| T13? | v0:57 | "A later instruction reads it back only after the synchronizer delay above." | a uio pad wired to itself reads back three edges later |
| T14? | v0:59 | "freezes the engine: pc, delay counter, X, Y, ISR, OSR, FIFOs, pins and the STALLED flag all hold their values" | a stopped program goes on later as if nothing had happened |
| T15 | v0:60 | "Only the divider counter is cleared." | the tick after a restart is a full CLKDIV away |

## Engine state and CLR

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| S1 | v0:66 | "sticky RX_OVF flag" | stays 1 after the FIFO has been emptied |
| S2 | v0:66 | "private to the engine" (program memory) | four programs side by side |
| S3 | v0:69 | "PC <= START, X = Y = ISR = OSR = 0, delay = 0, both FIFOs emptied, RX_OVF = 0, any stall cleared" | registers shown by the program after a CLR |
| S4 | v0:70 | "CLKDIV, START, SHIFT, JMPPIN, PTR and the program memory are unchanged." | behaviour after a CLR |

## Instructions

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| F1 | v0:75 | "`[15:12] op \| [11:8] delay \| [7:0] arg`" | every program here is coded by it |
| F2 | v0:75 | "Count fields use 0 to mean 8." | IN and OUT of 8 pins |
| F3 | v0:79 | "If cond holds, `PC <= {PC[msb:5], target}`" ... "Else PC + 1." | order in which the words run |
| F4 | v0:80 | "Stall until `in[idx] == pol`." | all 16 inputs, both levels |
| F5 | v0:81 | "Shift cnt bits into ISR from `in[idx +: cnt]`, or zeros if null = 1." | ISR shown on the pins |
| F6 | v0:82 | "Shift cnt bits out of OSR to `out[idx +: cnt]`, or to `oe[idx +: cnt]` if dir = 1." | pins, and OSR shown afterwards |
| F7 | v0:83 | "RX FIFO <= ISR, then ISR <= 0. blk = 1: stall while full. blk = 0: if full, drop, set RX_OVF, still clear ISR." | bytes popped, ISR shown afterwards |
| F8 | v0:84 | "OSR <= TX FIFO head, pop. blk = 1: stall while empty. blk = 0: if empty, OSR <= X." | OSR shown afterwards |
| F9 | v0:85 | "dst <= op(src). Codes 0 X, 1 Y, 2 ISR, 3 OSR, 4 NULL. op: 0 copy, 1 bitwise invert, 2 bit reverse." | all 256 arguments |
| F10 | v0:85 | "MOV to ISR or OSR replaces the whole register. dst 4 discards the result." | same |
| F11 | v0:85 | "is a NOP: no register changes, pc + 1, delay applied" (every other combination of MOV) | same |
| F12 | v0:86 | "reg 0: X <= imm. reg 1: Y <= imm. Range 0..127." | X and Y shown |
| F13 | v0:87 | "dir = 0: `out[idx] <= val`. dir = 1: `oe[idx] <= val`." | all 256 arguments |
| F14 | v0:88 | "NOP in v0: no state change, pc + 1, delay applied." | registers and pins unchanged |
| F15 | v0:90 | "(WAIT [6:4], PUSH and PULL [6:0], SETP [5:4]) are ignored when set" | same behaviour with the bits set; of a WAIT, bits 5:4 only since 2026-12-31 (F18) |
| F16 | v0:114 | "`NOP` is the assembler alias for `MOV Y, Y`." | 0x6021 changes nothing |
| F17 | v1:254 | "Opcodes 14 and 15 stay reserved and execute as NOPs." | registers and pins unchanged, the delay follows |
| J0 | v0:97 | cond 0 "always" | taken |
| J1 | v0:98 | cond 1 "X == 0" | taken or not, X and Y afterwards |
| J2 | v0:99 | cond 2 "X != 0", "X <= X - 1 (only when it holds)" | same |
| J3 | v0:100 | cond 3 "Y == 0" | same |
| J4 | v0:101 | cond 4 "Y != 0", "Y <= Y - 1 (only when it holds)" | same |
| J5 | v0:102 | cond 5 "X != Y" | same |
| J6 | v0:103 | cond 6 "`in[JMPPIN] == 1`" | same, for all 16 values of JMPPIN |
| J7 | v0:104 | cond 7 "`in[JMPPIN] == 0`" | same |
| H1 | v0:108 | "data = `OSR[n-1:0]`, then `OSR >>= n` (zero fill). LSB first." | pins and OSR |
| H2 | v0:109 | "data = `OSR[7:8-n]`, then `OSR <<= n`. MSB first." | pins and OSR |
| H3 | v0:110 | "`ISR = (ISR >> n) \| (data << (8-n))`" | ISR |
| H4 | v0:111 | "`ISR = (ISR << n) \| data`" | ISR |
| H5 | v0:112 | "bit k of data pairs with pin index idx + k" | pins |
| H6? | v0:112 | "Indices beyond 15 are ignored." | OUT: the bits are dropped. IN: not said what comes in |

## Config registers

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| G1 | v0:120 | "ticks every CLKDIV clocks" | T1 |
| G2 | v1:27 | "CLR is a self-clearing pulse; CLR_OVF clears RX_OVF only" | the program runs on after RUN with CLR |
| G3 | v1:28 | "START is the PC loaded by CLR" (START 7:0) | all 256 starts |
| G4 | v0:123 | "0 OUT_RIGHT, 1 IN_RIGHT" | each bit turns its own direction only |
| G5 | v0:124 | "input index tested by JMP PIN / !PIN" | all 16 |
| G6 | v1:29 | "program load pointer, auto-increments on PROG" (PTR 7:0) | where words land |
| G7 | v1:30 | "while EN = 1, this engine's TX FIFO is fed from engine SRC's RX FIFO" | all 16 pairs |
| G8 | v0:128 | "All config registers reset to 0." | behaviour after a reset |
| G9 | v1:34 | "The divider compares its running count with CLKDIV on every clock, so on a running engine a new value counts at once" | exact time of the next tick |
| G10 | v1:36 | "the period that is running ends at the new length" (new value greater than the count, 0 counting as 1) | same |
| G11 | v1:37 | "the count is already past the new value and the engine gets no tick until the 16-bit count has wrapped, which takes up to 65,536 clocks" | the tick after the wrap |
| G12 | v1:39 | "RUN = 0 and CLR put the count back to zero, which is why both ways are safe." | both recipes for a new speed |
| G13 | v1:47 | "It can be written at any time, running or stopped. Engine CLR does not change it; only chip reset or a new write does." (LINK) | the link works after a CLR, not after a reset |
| G14? | v0:118 | the column "Bits" names the bits each register has | the document does not say what the other bits of the data do |

## Host port, version 0

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| C1 | v0:132 | "Mode 0: CS active low, MOSI sampled on SCK rising edge, MISO changes on SCK falling edge. 24 clocks per frame, MSB first." | every frame |
| C2 | v0:135 | "`[23:21] cmd \| [20:19] eng \| [18:16] reg \| [15:0] data`" | every frame |
| C3 | v0:139 | STATUS: "none" | nothing changes, whatever the other fields hold |
| C4 | v0:140 | "`mem[eng][PTR] <= data; PTR <= PTR + 1`, only while the engine's RUN = 0; ignored otherwise, PTR unchanged" | where words land, and that none land while running |
| C5 | v0:141 | "`cfg[eng][reg] <= data`" | every register |
| C6 | v0:142 | "if accepted, TX FIFO of eng <= `data[7:0]`" | bytes the engine pulls |
| C7 | v0:143 | "if accepted, RX FIFO of eng pops one" | bytes the host reads |
| C8 | v1:19 | "6 is CFG2, see \"CRC of 32 bits\", and 7 is MEM, see \"Frame memory\". Every frame but a PEEK frame and a MEM frame still returns ID, status and rx_head." | the reply of every CFG2 frame; a MEM frame returns the memory's state |
| C9 | v0:147 | "`[23:16] ID = 0x4D \| [15:8] status \| [7:0] rx_head`" | the reply, with the ID of row Y1 |
| C10 | v0:149 | "ID is driven from CS falling edge, so it is valid on clocks 1..8." | the reply, and a frame cut short |
| C11 | v0:151 | "Status and rx_head are driven on clocks 9..24 and describe the state before this frame's command executes." | the reply of a frame that changes the state |
| C12 | v0:154 | "PUSH executes only if `accept_push`; POP only if `accept_pop`." | decided at the 8th bit, not at the 24th |
| C13 | v0:156 | "TX_FULL = 0 in a PUSH frame means that byte was accepted; RX_VALID = 1 in a POP frame means rx_head is exactly the byte removed" | with an engine working on the FIFO at the same time |
| C14 | v0:161 | "bit 0 RX_VALID, 1 TX_FULL, 2 RUNNING, 3 STALLED, 4 TX_EMPTY, 5 RX_FULL, 6 RX_OVF (sticky, cleared by CLR), 7 zero" | each bit alone |
| C15 | v0:162 | "STALLED is the outcome of the engine's most recent execution attempt; it holds while RUN = 0 and is cleared by CLR and by reset." | between two slow ticks, stopped, cleared |
| C16 | v0:167 | "the host can see RUNNING in the same frame's status byte" | the reply of the ignored PROG frame |
| C17 | v0:168 | "CFG writes are accepted at any time and take effect immediately." | on a running engine |
| C18 | v0:173 | "CS high resets the bit counter, so frames shorter than 24 clocks are discarded and clocks beyond 24 are ignored" | 1 to 23 and 25 to 60 clocks |
| C19 | v0:175 | "CS low at least 4 before the first SCK rising edge" | works at exactly 4 |
| C20 | v0:176 | "CS held low at least 4 after the 24th SCK rising edge, which guarantees the final bit is counted" | works at exactly 4 |
| C21? | v0:178 | "the final SCK falling edge is optional" | with v1:318 the fall has to come while CS is high |
| C22 | v0:179 | "CS high at least 4 between frames" | works at exactly 4 |
| C23 | v0:181 | "MISO is a registered output." | moves only at a rising edge of the core clock |

## Several engines

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| E1 | v0:185 | "Each engine owns its memory, PC, config, FIFOs and registers." | four different programs at four speeds |
| E2 | v0:186 | "any engine may read any input" | all four read all 16 |
| E3 | v0:186 | "if two engines write the same output or direction bit in the same clock, the higher-numbered engine wins" | all pairs, bit by bit |

## Links

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| L1 | v1:57 | "On every core clock, for each enabled link: if the source RX FIFO is not empty and the destination TX FIFO is not full, one byte moves" | 16 bytes in 16 clocks |
| L2 | v1:60 | "The decision uses the FIFO flags as they stand at the start of the clock, like every other FIFO user, so a byte the source engine pushes at one clock edge crosses at the next." | push at e, pull possible at e + 2, not at e + 1 |
| L3 | v1:62 | "RUN plays no part: a link moves bytes whether either engine is running or not." | both stopped |
| L4 | v1:64 | "only the highest-numbered destination engine is served" | bytes arrive there only |
| L5 | v1:66 | "This holds even while that engine's TX FIFO is full: the lower engines get nothing until the higher link is switched off." | same |
| L6 | v1:68 | "A byte is never copied to two engines." | each byte arrives once |
| L7 | v1:69 | "SRC may be the engine's own number. Its TX FIFO is then fed from its own RX FIFO, and both of its FIFOs are closed to the host." | the engine pulls its own pushes |
| L8 | v1:72 | "a byte that crosses a link in the clock of the destination's CLR is discarded with the rest of that TX FIFO" | the byte is nowhere afterwards |
| L9? | v1:75 | "in the clock of the source engine's CLR the byte at the head of its RX FIFO still crosses the link, once, while the rest of that FIFO is emptied" | one byte arrives; "if there is room" is not said |
| L10 | v1:88 | "its LINK has EN = 1" makes TX_FULL read 1 | status |
| L11 | v1:89 | "its RX FIFO is named by any enabled LINK" makes RX_VALID read 0, "and rx_head reads 0" | reply |
| L12 | v1:91 | "TX_EMPTY, RX_FULL and RX_OVF keep showing the real FIFO state, so the host can still see a link back up or overflow." | status |
| L13 | v1:95 | "a PUSH to a linked TX FIFO and a POP from a linked RX FIFO are never executed" | bytes afterwards |

## RX_OVF

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| O1 | v1:104 | "It is cleared by CLR, by chip reset, and by a CTRL write with bit 2 (CLR_OVF) set." | status bit 6 |
| O2 | v1:105 | "CLR_OVF clears that engine's RX_OVF flag and nothing else: the program, the registers and both FIFOs carry on." | a running program does not notice |
| O3 | v1:107 | "RUN is still taken from bit 0 of the same write" | CLR_OVF alone stops the engine |
| O4 | v1:108 | "If the engine drops a byte in the same clock as the clear, the flag stays set: a drop is never lost." | drop at the edge before, at and after |

## Host port timing in core clocks

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| M1 | v1:117 | "SCK is high for at least 4 core clocks and low for at least 4." | works at exactly 4 and 4, and with uneven ones |
| M2? | v1:119 | "the reply comes out one bit late when SCK is high for 1 clock or low for 2" | which part of the reply is late is not said |
| M3 | v1:121 | "is right from 2 high and 3 low on" | reply at 2 and 3 |
| M4 | v1:123 | "MISO changes two clocks after the edge that samples SCK low" | every bit of MISO |
| M5 | v1:126 | "With no pin delays, the new bit is on MISO within 3 core clocks (60 ns at 50 MHz) of SCK falling at the pin." | same |
| M6 | v1:132 | "Commands are carried out correctly at any timing within the limit above" | random timing within the limits |
| M7 | v1:135 | "with the MOSI level sampled at edge 0" | MOSI right for one clock only |
| M8 | v1:136 | "status, rx_head and the two accept flags are taken at edge 3 and show the chip as it stands after edge 2: an instruction that completes at edge 2 is in them, one that completes at edge 3 is not" | a push, a pull and a stall moved clock by clock |
| M9 | v1:140 | "For the 24th bit, the command takes effect at edge 3." "the PROG word and PTR + 1, the CFG register, the PUSH byte, the POP" | first instruction that can notice |
| M10 | v1:143 | "still sees the chip as it was before the command, by the rule that every user decides on the state at the start of the clock" | instruction at edge 3 |
| M11 | v1:144 | "It executes under the old RUN, SHIFT and JMPPIN: an engine that the command stops can complete one more instruction at that edge." | same |
| M12 | v1:146 | "A PULL at that edge does not see the byte a PUSH frame adds at it." | same |
| M13 | v1:147 | "A PUSH NOBLOCK that finds the RX FIFO full at that edge is dropped and sets RX_OVF, although a POP frame frees a place at the same edge." | same |
| M14 | v1:150 | "A CTRL write sets RUN and does CLR_OVF at edge 3, and does CLR at edge 4." | same |
| M15 | v1:151 | "At edge 4 the cleared engine executes nothing, whatever its divider says, so no pin write, push or pop comes from it at that edge." | an engine that moves a pin every clock |
| M16 | v1:153 | "After RUN \| CLR the first tick is the clock that ends at edge 4 + CLKDIV (edge 5 for CLKDIV 0 and 1); after RUN alone on a stopped engine it ends at edge 3 + CLKDIV (edge 4 for 0 and 1)." | first pin write |
| M17? | v1:156 | "MISO is driven at all times and reads 0 while CS is high" | how soon after CS rises is not said |
| M18 | v1:158 | "A mode 3 host reads the ID byte one bit early (0xDA in place of 0x6D), although its commands are carried out." | a mode 3 host |

## Reset

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| R1 | v1:164 | "rst_n is sampled at the rising edge of the core clock" | a pulse between two edges does nothing |
| R2 | v1:165 | "One edge with rst_n low puts everything except program memory into its reset state: PC, X, Y, ISR, OSR and the delay counter are 0, STALLED and RX_OVF are 0, every config register is 0, both FIFOs are empty, every pin level and direction is 0, and the host port is at the start of a frame." | one clock, from a busy chip and from power-up |
| R3 | v1:169 | "Reset wins over everything else at that edge: no instruction completes and no host command changes a register." | instruction and command at the reset edge |
| R4 | v1:179 | "A word written before a reset is still there after it" | the program runs after a reset |
| R5? | v1:181 | "a PROG frame whose command edge (edge 3 above) is the first edge with rst_n low still writes its word at the old PTR, and PTR is then 0 like every register" | the word |
| R6 | v1:186 | "PC is 0 after a reset, and START is loaded into PC only by CLR. An engine started with RUN alone runs on from where PC stands: from word 0 after a reset, whatever START says by then." | which word runs first |
| R7 | v1:190 | "The host holds CS high and SCK low while rst_n is low and for at least 8 core clocks after it goes high." | the first frame, exactly 8 clocks after |
| R8 | v1:191 | "A frame in progress when rst_n goes low is lost" | no effect, and the next frame works |
| R9 | v1:213 | "rx_head reads 0 while RX_VALID is 0" | reply after the last byte has gone |

## Program memory in two pages (eight since 2026-12-29)

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| N1 | v1:223 | "from word 31 on to word 32, and from the last word back to word 0. The last word is 63 unless LAST moves it." | order of the words |
| N2 | v1:225 | "A taken JMP stays in its page, `PC <= {PC[7:5], target}`." | in each of the eight pages, and at their borders |
| N3 | v1:231 | "Can point into any page, so one engine can hold several programs, and the host picks one with START and CLR." | G3 |
| N4 | v1:233 | "Runs through the pages in the same way and wraps at 256." (PTR + 1) | the 257th word lands on word 0 |
| N5 | v1:234 | "Stays reserved. The far jump is an instruction of its own." (MOV PC) | MOV to 5 does nothing |

## CRC register

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| X1 | v1:258 | "load 1: the register is loaded, with zeros (ZEROS) or with ones (ONES), or with swap = 1 its halves change places" ... "load 0: the register takes in one bit from the source: 0 OSR, 1 ISR, 2 PIN, 3 SHIFT." | CRCL and CRCH shown |
| X2 | v1:258 | "The other bits of arg are ignored" | same with the bits set |
| X3 | v1:260 | "if `CRC[0] xor d` is 1, `CRC <= (CRC >> 1) xor POLY`; if it is 0, `CRC <= CRC >> 1`" | bit by bit, and against published check values |
| X4 | v1:263 | "OSR is the bit the next OUT of one bit would send: OSR[0] with OUT_RIGHT = 1, OSR[7] with 0." | same, both directions |
| X5 | v1:264 | "ISR is the bit the last IN of one bit put there: ISR[7] with IN_RIGHT = 1, ISR[0] with 0." | same |
| X6 | v1:265 | "PIN is the synchronized input that JMPPIN selects, as JMP PIN reads it." | same, with its two clocks |
| X7 | v1:266 | "SHIFT is CRC[0] itself, so the register moves one place to the right and nothing else happens." | same |
| X8 | v1:269 | "is config register 7: 16 bits for each engine, 0 after reset, written at any time like LINK. CLR does not change it." | same |
| X9 | v1:276 | "ONES puts a 1 into every bit from bit 0 up to the highest set bit of POLY and a 0 into the bits above it" ... "With POLY = 0, ONES loads 0." | every width |
| X10 | v1:282 | "CRC[0] is the first bit of the CRC to send, CRC[1] the second, and so on" | the bits on the line |
| X11 | v1:284 | "6, CRCL, is CRC[7:0] and 7, CRCH, is CRC[15:8]. Copy, invert and bit reverse work on them as on any source. Source 5 stays reserved, and 6 and 7 as a destination do nothing, like 4 and 5." | same; MOV to 6 or 7 changes nothing |
| X12 | v1:288 | "`MOV OSR, CRCL` with OUT_RIGHT = 1, or `MOV OSR, ::CRCL` with OUT_RIGHT = 0, puts the next eight bits of the CRC into OSR in the order OUT sends them." | a CRC sent by the recipe |
| X13 | v1:291 | "A loop that sends data with `CRC OSR` before each OUT can send the CRC as it is without change" | same |
| X14 | v1:296 | "A CRC sent as it is leaves 0 in the register. One that is sent inverted leaves a fixed value: 0xB001 for USB's CRC16, 0x06 for its CRC5." | a receiver |
| X15 | v1:300 | "CRC never stalls. Like every instruction it executes on a tick with the delay counter at 0, and its delay field follows." | tick count |
| X16 | v1:301 | "The register changes in that clock and in no other, except that reset and CLR set it to 0." | CRC shown after other instructions, CLR and reset |
| X17 | v1:305 | "the instruction at that edge uses the old value" (POLY) | POLY written at the edge of a CRC instruction |

## Rules for the host's pins

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| U1 | v1:312 | "Under these rules and the earlier ones, and with no pin delays, every frame works, at any phase between the host's edges and the core clock." | a host with a clock of its own |
| U2 | v1:319 | "SCK is low for at least 2 core clocks before CS falls." | works at exactly 2 |
| U3 | v1:321 | "the host reads the ID byte one bit early (0xDA in place of 0x6D), like a mode 3 host. Status, rx_head and the command are still right." | what a frame that breaks U2 gives |
| U4 | v1:324 | "SCK does not rise for at least 1 core clock after CS has risen." | after 23 bits, exactly 1 clock later: discarded |
| U5 | v1:328 | "MOSI is stable until the port has sampled the SCK rise" | MOSI changes right after edge 0 |

## Program memory of 256 words

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| B1 | v1:387 | "Program memory is 256 x 16 bits per engine, eight pages of 32 words" ... "PC, START and PTR are 8 bits." | words run in every page |
| B2 | v1:392 | "Every instruction executes in the clock in which it executed with the flip-flop memory, and every pin, status bit and FIFO byte is as before. A host and a program written for 64 words work unchanged" | every test written for the chip before, with nothing changed but the ID |
| B3 | v1:396 | "each written at PTR at its command edge while RUN = 0, and PTR + 1 wraps at 256. A PROG frame to a running engine is ignored and disturbs nothing: the engine goes on executing its program word for word, at its speed." | a pad moved at every tick while PROG frames come |
| B4 | v1:400 | "A stopped engine executes, at its first tick after RUN is set, the word that is in memory at PC then. That holds also for a word the host has just loaded at that very address, when the frame that sets RUN is the next one." | the new word's pad at the first tick |

Not rows: "Until its program is loaded, an engine is kept stopped" is a rule
for the host, and the two rules for `fetch` and `instr` describe ports of
src/engine.v, which no pin shows.

## The last word

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| K1 | v1:432 | "An instruction that completes at word LAST and is not a taken JMP or JMPF is followed by word 0. At every other word PC + 1 is the next word, and word 0 follows word 255." | order of the words |
| K2 | v1:435 | "A JMP or JMPF at word LAST that is taken goes to its target; one that is not taken is followed by word 0." | same |
| K3 | v1:437 | "With bits 15:8 written as 0, the last word is 63. Reset leaves the register at 0." | word 0 follows word 63, as before |
| K4 | v1:442 | "LAST is read in the clock an instruction executes. A START write changes it at the command edge, and the instruction at that edge uses the old value." | the word that follows word LAST, one edge before, at and after the command edge |
| K5 | v1:444 | "CLR loads bits 7:0 into PC and leaves LAST alone." | the same round after each CLR |
| K6 | v1:446 | "PC above LAST is no error: PC + 1 runs on, through word 255 to word 0." | order of the words |
| K7 | v1:447 | "PTR takes no notice of LAST." | where words land |

## Far jump

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| V1 | v1:461 | "If cond holds, `PC <= target`, any of the 256 words. Else PC + 1, by the rule of \"The last word\"." | order of the words |
| V2 | v1:463 | "The conditions are the eight of JMP with the same numbers, and X-- and Y-- count down on a far jump as on a JMP, only when it is taken." | X and Y shown behind each jump |
| V3 | v1:465 | "JMPF is the one instruction without a delay field: bits 11:9 hold the condition. The delay counter is 0 after it, taken or not, so the next instruction executes at the next tick. Bit 8 is ignored" | the next pad one tick later, whatever bit 8 is |
| V4 | v1:469 | "JMP is unchanged. It keeps its delay and stays in its page." | T4, N2 |
| V5 | v1:470 | "Never stalls. PIN and !PIN read the synchronized input that JMPPIN selects, as JMP does." | each of the 16 inputs, high and low |

## CRC of 32 bits

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| W1 | v1:477 | "The CRC register and its polynomial are 32 bits. Everything in \"CRC register\" holds with that width; a program and a host that use 16 bits or less see no difference." | the tests of the 16-bit register unchanged; all 32 bits shown |
| W2 | v1:481 | "POLYH is the upper half of the polynomial: bits 31:16, where POLY (config register 7) is bits 15:0. The highest set bit of the 32 marks the width, up to 32." | what ONES loads |
| W3 | v1:485 | "The frame is that of CFG, with a second bank of eight registers for each engine. Register 0 of it is POLYH, 16 bits, 0 after reset, written at any time, unchanged by CLR." | same, one engine at a time |
| W4 | v1:491 | "A write to POLY clears POLYH." ... "A write to POLYH leaves POLY alone." | what ONES loads after each write |
| W5 | v1:494 | "ONES fills from bit 0 up to the highest set bit of the 32-bit polynomial. A step shifts all 32 bits, with a 0 into bit 31." | all 33 widths; a published CRC of 32 bits |
| W6 | v1:496 | "CRCL and CRCH are still CRC[7:0] and CRC[15:8]." | the bytes shown |
| W7 | v1:490 | "Registers 3 to 6, and registers 1, 2 and 7 of the other engines, are reserved and a write to them is ignored." | nothing changes |
| W8 | v1:497 | "CRC[31:16] and CRC[15:0] change places. Nothing else changes, and a second SWAP puts them back." | the bytes shown |
| W9 | v1:499 | "Bit 0 is ignored when bit 1 is set. CRCL and CRCH then read what was CRC[23:16] and CRC[31:24]." | all 128 arguments with bit 7 set |
| W10 | v1:501 | "`MOV OSR, CRCL` brings the next eight bits each time, four times for 32 bits." | 32 bits on a pad |
| W11 | v1:504 | "An Ethernet frame taken in with its check sequence leaves 0xDEBB20E3." | the register after a message and its check sequence |
| W12 | v1:483 | "0xEDB88320 is the 32-bit polynomial usually written 0x04C11DB7, of Ethernet: POLY 0x8320, POLYH 0xEDB8." | the published check value 0xCBF43926 |

## The ID byte

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| Y1 | v1:513 | "The first byte of every reply is 0x6D." | every reply of every test |
| Y2 | v1:520 | "Bit 7 stays 0, so MISO is low in the first bit of a frame" ... "A host that reads the byte one bit early sees 0xDA" | M18, U3 |

## Reading the program memory back

Written on 2026-12-30, when no RTL for this section or the next existed.
test/test_spec_only_readback.py holds the rows of both.

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| Q1 | v1:531 | "The read-back register is 16 bits, one for the whole chip, 0 after reset. Nothing but a PEEK and reset changes it." | the first reply is 0; a frame of every other command leaves it |
| Q2 | v1:533 | "A PEEK to a stopped engine reads the word at that engine's PTR from its macro at the command edge, and PTR + 1 follows as for a PROG word, wrapping at 256." | four memories of 256 words read back |
| Q3 | v1:536 | "The reg and data fields of the frame are ignored." | anything in them |
| Q4 | v1:538 | "A PEEK to a running engine reads nothing: PTR and the read-back register stay, and the engine goes on executing its program word for word, at its speed." | a pad moved at every tick; PTR afterwards |
| Q5 | v1:541 | "The reply of a PEEK frame carries the read-back register in place of status and rx_head: ID, then bits 15:8, then bits 7:0." ... "so it holds the word of the PEEK before this one" | every reply |
| Q6 | v1:545 | "That goes for every frame with command 5, whichever engine it names and whether that engine runs." | the word of one engine in the reply of a frame to another |
| Q7 | v1:546 | "A frame that is cut off after its 8th bit still returns it, and reads nothing." | frames of 0 to 23 clocks; one of 31 |
| Q8 | v1:548 | "N words take N + 1 frames: write PTR, send N + 1 PEEK frames and drop the first reply. The last frame reads word PTR + N as well, and that word stays in the register." | the next reply, and where a PROG word lands |
| Q9 | v1:550 | "The fastest frames of \"Host port timing\" leave 67 clocks between one command edge and the next reply latch." | every frame at the limits; the bench counts the 67 |
| Q10 | v1:553 | "A PEEK frame returns no status, and the push and pop flags of its latch are not used." | both FIFOs afterwards |
| Q11 | v1:556 | "A PEEK changes nothing in the memory and nothing in the engine." ... "an engine started by the next frame executes the word at PC" | a program stopped at each of its ticks runs on as without |
| Q12 | v1:559 | "Reset clears the register, also when it comes in the clocks between a PEEK's command edge and the word's arrival." | reset 0 to 5 clocks after the command edge |

## Engine 0 without its macro

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| Z1 | v1:570 | "A PROG word to engine 0 with PTR below 32 is written to the macro and to the flip-flop copy, whatever FALLBACK is. With PTR at 32 or above it is written to the macro alone." | words 5 and 37, loaded with FALLBACK 0 and 1 |
| Z2 | v1:572 | "Like the macro, the copy has no reset" ... "a PROG word at the first reset edge is still written to both" | the copy's program after a reset; the word of that edge executed from the copy |
| Z3 | v1:575 | "FALLBACK is bit 0 of register 7 of engine 0's second bank (host command 6, CFG2). It is 0 after reset and unchanged by CLR." | which of two programs runs |
| Z4? | v1:576 | "A write takes effect only while engine 0 is stopped (RUN = 0 at the command edge); a write to a running engine 0 is ignored. Bits 15:1 are ignored." | writes of 1, 0, FFFE and FFFF, stopped and running |
| Z5 | v1:579 | "Engines 1 to 3 have no copy and no such bit." | register 7 of their second bank written; their own programs |
| Z6 | v1:580 | "With FALLBACK = 1 the word engine 0 executes at PC is the word of the copy at PC bits 4:0." ... "each of the seven pages above the first shows the copy once more" | all 256 starts |
| Z7 | v1:583 | "A program whose PC stays in the first page runs clock for clock as it runs from the macro." | every pad in every clock, the registers, the status, a FIFO byte |
| Z8 | v1:585 | "from the macro it goes on to word 32, from the copy it is at the copy's first word again. LAST = 31 makes both go back to word 0." | a pad that word 0 raises, one that word 32 raises |
| Z9? | v1:590 | "A word loaded where PC stands is the one executed, as with the macro." | PC in the first page and above it |
| Z10 | v1:592 | "PEEK reads the macro, whatever FALLBACK is." | words 0 to 255 read back with FALLBACK = 1 |

## WAIT with a limit

The rows go on with the numbers of "Instructions", because every letter is in
use.

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| F18 | v1:603 | "Bit 6 of a WAIT word is LIMIT." ... "bits 5:4 stay ignored" | a WAIT with bit 6 = 0 stalls for each of the 16 inputs with bits 5:4 set; a WAIT with bit 6 = 1 keeps its limit with them set |
| F19 | v1:609 | "limit = 0: stall until `in[idx] == pol`, as before. limit = 1: stall until `in[idx] == pol` or X == 0, and `X <= X - 1` on every tick it stalls." | the pad behind the WAIT and X on the bus, for all 16 inputs and both levels |
| F20 | v1:611 | "The instruction looks at the input first. If `in[idx] == pol`, it completes and X is left alone." | an input seen at the first look leaves X as it was; seen at the k-th, X is k - 1 less |
| F21 | v1:612 | "If not, and X is 0, it completes too: the limit has run out." | the next word executes one tick after that look |
| F22 | v1:613 | "If not, and X is not 0, it stalls and X goes down by one." | X on the bus after the wait |
| F23 | v1:615 | "With X = n when the instruction is reached, it looks at the input on at most n + 1 ticks in a row and completes on the last of them whatever the input shows." | every n from 0 to 255; ticks of a delay in front of the WAIT do not count |
| F24 | v1:617 | "With X = 0 it never stalls: it looks once and the program goes on." | the next word one tick later with the input at the wrong level |
| F25 | v1:619 | "If the input came, the ticks that were left: n less the ticks it stalled. So the same instruction measures how long an input took." | X on the bus for an input at the first look, in the middle, at the last but one |
| F26 | v1:621 | "If the limit ran out, 0. An input that comes at the last look leaves 0 as well." | X on the bus; the next word at the same tick in both cases |
| F27 | v1:622 | "a program that has to know looks at the input again, with JMP PIN, or loads X one higher than the longest time it accepts" | a JMP PIN behind the WAIT is taken when the input came at the last look; X is not 0 exactly when the input came before the last look |
| F28 | v1:625 | "It completes like any instruction." ... "the delay field is paid after it, whichever way it ended" | word 0 behind a WAIT in word LAST, for four delays and both endings |
| F29 | v1:627 | "STALLED is 1 while it stalls." | status bit 3 after each look: 1 after the look that leaves X at 0, 0 after the one that completes |
| F30 | v1:627 | "The input is the synchronized one." | a level set two edges before a look ends the wait at that look and not at the one before |
| F31 | v1:627 | "Y, ISR, OSR, the CRC register, the FIFOs and the pins are not touched." | the registers shown, the FIFO bytes, every pad in every clock of the stall |
| F32 | v1:630 | "a WAIT with LIMIT whose condition is false stalls only while X is not 0" ... "Everything but X holds here too." | F24, F31 |
| F33 | v1:634 | "A stopped engine has no ticks, so X holds in the middle of a wait and counts on when RUN is 1 again." | a stop after 10 of 40 ticks, the input coming and going meanwhile: 30 ticks are left |
| F34 | v1:635 | "CLR sets X to 0, as always." | X shown by the program at START after a CLR in the middle of a wait |
| F35 | v1:637 | "A WAIT with bit 6 = 0 is unchanged and never writes X." | it stalls far beyond X ticks and X is what it was |
| F36 | v1:638 | "Y counts rounds of a WAIT with X = 255, which `MOV X, ~NULL` loads." | three rounds of 255 ticks, to the tick |
| F37 | v1:640 | "Engine 0 in fallback does the same: the engine does not know where its word came from." | the same waits with FALLBACK = 1 |
| F38 | v1:642 | "The ID byte stays 0x6D." | every reply of every test |

## Frame memory

Written on 2026-12-31, when no RTL for this section existed; rows K66 to
K74 on 2027-01-01, when the RTL existed.
test/test_spec_only_frame.py holds its rows. They go on with the numbers of
"Program memory of 256 words", the chip's other memory in macros, because
every letter is in use. "The bus" is uio_out, where an engine shows each byte
that the memory feeds into its TX FIFO.

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| K8 | v1:649 | "8,192 bytes in one macro of the process" ... "It is a queue of bytes with a write pointer and a read pointer." | bytes come out in the order they went in; 8,191 of them at once |
| K9 | v1:655 | "Host command 7, MEM, is the way to all of it, and one MEM frame returns an engine's program counter." | every test of this section; C8 |
| K10 | v1:656 | "No instruction is new and src/engine.v does not change: a program uses PULL and PUSH as before." | the engines of these tests push and pull |
| K11 | v1:667 | "The bytes have the addresses 0 to 8191, and WP + 1 and RP + 1 go from 8191 to 0." | a byte written at 8191, WP and RP read as 0 behind it; bytes 8000 to 99 leave |
| K12 | v1:668 | "Like the program memory, the bytes are not reset" | the bytes after a reset |
| K13 | v1:670 | "The memory is empty when RP = WP. It is full when WP + 1 = RP, so it holds 8,191 bytes at a time." | an engine pushes 8,192: one stays in its RX FIFO |
| K14 | v1:671 | "Every pair of pointers is a legal state: the memory holds the bytes from RP up to WP - 1." | RP = 8000 and WP = 100; pointers written inside what was written |
| K15 | v1:675 | "A byte is written at WP, and WP + 1 follows at the same edge. RECORD never writes to a full memory; a PUT can" | WP after each byte; a recorded byte that stays in its RX FIFO when the memory is full; a PUT that the full memory refuses, and K67, K68 |
| K16 | v1:675 | "A byte is taken from the head, never from the macro itself. At that edge the head becomes empty and RP moves on: to RP + 1, or to BEGIN when REPEAT is 1 and RP was equal to END." | RP after each GET; the loop |
| K17 | v1:678 | "At a clock edge at which no byte is written, the head is empty, no read is under way and RP is not WP, the macro reads the byte at RP: a read is under way. At the next edge that byte is in the head, and it stays there until it is taken." | the edge at which each byte reaches the bus |
| K18 | v1:681 | "All four conditions are as they stand before the edge. The macro has one port, which is why a write goes first." | 1 to 16 bytes recorded in a row: the first leaves when the last is in |
| K19 | v1:683 | "A byte written to an empty memory at edge t is read at t + 1, is in the head at t + 2 and can be taken at t + 3 at the earliest." | a PUT at edge c is on the bus after c + 5 |
| K20 | v1:685 | "After a byte is taken at edge t, the next one can be taken at t + 3 at the earliest, and one edge later for each edge from t + 1 on at which a byte is written before the macro has read." | bytes on the bus every third clock; later by one clock for each write |
| K21 | v1:687 | "A byte that is written at the edge after the read, or later, costs nothing." | two bytes pushed 1 to 6 ticks apart |
| K22 | v1:689 | "With REPEAT = 1, the byte at END is followed by the byte at BEGIN, so the bytes from BEGIN to END leave again and again." | loops of 5 bytes, of 1 byte, high in the memory |
| K23 | v1:690 | "RP = WP still means empty: for a loop that never ends, WP lies outside it." | a loop with WP in it ends there |
| K24 | v1:691 | "The rule looks only at the address of the byte that is taken, so an RP outside the loop runs on by + 1 until it comes to END." | RP in front of the loop and behind it; BEGIN behind END |
| K25 | v1:696 | "`[23:21] 7 \| [20:19] eng \| [18:16] reg \| [15:0] data`" ... "The reg field says what the frame does at its command edge and what its reply carries." | frames of every reg |
| K26 | v1:702 | "if accepted: `data[7:0]` is written" ... "MSTAT, head byte" ... "if accepted: the head byte is taken" | PUT and GET |
| K27 | v1:704 | "if `data[15]` = 1: `WP <= data[12:0]`" ... "`{3'b000, WP}`" ... "if `data[15]` = 1: `RP <= data[12:0]`" ... "`{3'b000, RP}`" | pointers written and read |
| K28 | v1:706 | "`BEGIN <= data[12:0]`" ... "`END <= data[12:0]`" ... "`ROUTE <= data`, the seven bits it has" | loops at 10 to 14 and at 8100 to 8104; RECORD, FEED and REPEAT |
| K29 | v1:711 | "MSTAT is a byte: bit 0 VALID, bit 1 FULL, bits 7:2 zero. VALID is 1 when the head holds a byte and FEED is off. FULL is 1 when the memory is full or RECORD is on." | the reply of every PUT, GET and ROUTE frame |
| K30 | v1:713 | "The head byte of a reply reads 0 whenever VALID is 0, as rx_head does." | empty, and with FEED on while a byte is in the head |
| K31 | v1:715 | "The reply is taken where every reply is taken, at edge 3 of the 8th bit (\"Host port timing\"), and shows the memory as it stands after edge 2. The first byte is the ID as always." | WP and VALID one edge before and at the edge that changes them |
| K32 | v1:718 | "PUT and GET are accepted or refused at that latch, as PUSH and POP are: a PUT is carried out only if FULL was 0 in its reply, a GET only if VALID was 1." | a GET whose byte comes into the head after its latch is refused |
| K33 | v1:720 | "So FULL = 0 in the reply of a PUT frame means that byte was written, and VALID = 1 in the reply of a GET frame means the head byte of the reply is exactly the byte that was taken." | WP and RP behind each |
| K34 | v1:725 | "A WP or RP frame with `data[15]` = 0 changes nothing, and its reply is the pointer. With `data[15]` = 1 the reply is still the pointer as it was at the latch." | every pointer read has anything in data[14:0] |
| K35 | v1:728 | "`data[14:13]` are ignored. The reply is the 13 bits of the register: an RP read while a byte is in the head is the address of that byte." | RP between two GETs, and while bytes leave every third clock |
| K36 | v1:730 | "A write to WP or RP empties the head and drops a read that is under way, at the command edge, whatever the value." ... "so it is in the head two edges after the command edge if nothing is written at the first of them" | a write at each of the three places between two bytes; WP written with its own value |
| K37 | v1:734 | "If a byte is written at the command edge of a WP write, the byte goes to the old WP and WP is the host's value." | WP written at the edge of a recorded byte and one edge sooner |
| K38 | v1:735 | "If a byte is taken at the command edge of an RP write, the byte is taken and RP is the host's value." | RP written one edge before a take, at it and after it |
| K39 | v1:738 | "BEGIN, END and ROUTE are written at any time and take effect at the command edge. What is decided at that edge still uses the old value." | END, BEGIN, REPEAT and FEED written at the take of the byte at END |
| K40 | v1:740 | "`data[15:13]` of BEGIN and END and the bits of ROUTE that the table does not name are ignored." | all of them set |
| K41 | v1:742 | "eng is used by the PC frame only, and data by neither GET nor PC. PUT ignores `data[15:8]`." | anything in them |
| K42 | v1:744 | "A frame cut off before its 24th bit does nothing, and from its 8th bit on it has returned its reply, like every frame." | frames of 0 to 23 clocks of every reg, bit for bit |
| K43 | v1:746 | "No other host command changes the memory, its pointers, BEGIN, END or ROUTE." | frames of every other command with the same fields |
| K44 | v1:751 | "While RECORD EN = 1, at every clock edge: if the RX FIFO of engine SRC is not empty and the memory is not full, one byte moves from the head of that RX FIFO into the memory. It is written as every byte is, at WP." | 16 bytes in 16 clocks |
| K45 | v1:755 | "While FEED EN = 1, at every clock edge: if the head holds a byte and the TX FIFO of engine DST is not full, the head byte is taken and goes into that TX FIFO." | 16 bytes into a stopped engine, the 17th waits |
| K46 | v1:758 | "Both decide on the flags as they stand before the edge, so a byte an engine pushes at one edge is recorded at the next, and a byte fed at one edge can be pulled at the next." | the edges of the bus |
| K47 | v1:760 | "RUN plays no part. SRC and DST may be the same engine." | stopped engines on both sides; one engine that pulls what it pushed |
| K48 | v1:761 | "Engine CLR empties that engine's FIFOs and changes nothing in the memory, its pointers or ROUTE" | WP and RP behind each CLR; the next byte goes the same way |
| K49 | v1:762 | "a byte that is fed at the edge of the destination's CLR is lost with the rest of that TX FIFO, and the byte at the head of the source's RX FIFO is still recorded at the edge of the source's CLR" | a CLR one edge before, at and after that edge |
| K50 | v1:766 | "The host is refused on those two FIFOs, as on a linked one" ... "while RECORD names an engine, its RX_VALID reads 0 and rx_head reads 0; while FEED names an engine, its TX_FULL reads 1. The other status bits show the real FIFO state." | 16 bytes and RX_OVF behind RX_VALID = 0; a POP and a PUSH that are refused |
| K51 | v1:770 | "RECORD names engine SRC, and FEED engine DST, only while its EN is 1." | SRC and DST written without their EN |
| K52 | v1:771 | "while RECORD is on, FULL reads 1 and no PUT is accepted; while FEED is on, VALID reads 0 and no GET is accepted. Pointers, BEGIN, END and ROUTE stay open to the host." | a PUT and a GET that are refused; pointers written meanwhile |
| K53 | v1:775 | "While an enabled LINK names the RX FIFO of engine SRC, RECORD moves nothing: the link has that FIFO. While the LINK of engine DST itself is enabled, FEED moves nothing: the link has that TX FIFO." | WP and RP stay until the link is off |
| K54 | v1:778 | "The status bits of the rule before this one read the same either way." | FULL and VALID while the link has the FIFO |
| K55 | v1:780 | "Where a frame ends is the host's business: it reads WP before and after, or the program sends a count." | WP before and after 1 to 16 bytes |
| K56 | v1:786 | "The PC frame is a MEM frame with reg = 7. Its reply is the status byte of engine eng, as in every frame, and after it the engine's PC in place of rx_head." | four engines |
| K57 | v1:788 | "Both are taken where every reply is taken, so the PC is the one after edge 2 of the 8th bit: an instruction that completes at edge 2 has moved it, and one that completes at edge 3 has not." | a reply at each tick of a loop; a WAIT that completes at that edge and one later |
| K58 | v1:790 | "The frame changes nothing, and the accept flags of its latch are not used." | the memory and a TX FIFO afterwards |
| K59 | v1:792 | "PC is the address of the word the engine executes next. It moves on at the edge that completes an instruction, so while the delay of an instruction runs it is already the address after it; while an instruction stalls it is the address of that instruction." | delays, a jump, a far jump, the last word, a stall, a stopped engine |
| K60 | v1:799 | "Reset makes WP, RP, BEGIN, END and ROUTE 0 and empties the head; a read that is under way is dropped. The bytes are not reset." | pointers, FULL, the head and the loop after a reset |
| K61 | v1:800 | "A byte that is written at the first edge with rst_n low, by a PUT or from an RX FIFO, is still written at the old WP, as a PROG word is" | rst_n low one edge before, at and after that edge |
| K62 | v1:804 | "now reads: reg outside CFG, CFG2 and MEM" | reg says what a MEM frame does |
| K63 | v1:806 | "The ID byte stays 0x6D. A host that has to know whether the memory is there writes RP with 0x8000 + n and reads it back" | the ID of every MEM frame; RP written and read |
| K64 | v1:809 | "Engine 0 in fallback and every program are as before." | the PC of engine 0 in fallback, through words 0 to 200; the other files of these tests |
| K65 | v1:812 | "The memory gives a byte every third clock and takes one every clock. A program that pulls faster than that stalls or, with NOBLOCK, gets X." | an engine that pulls every second tick, with PULL and with PULL NOBLOCK |
| K66 | v1:817 | "With REPEAT = 1 and BEGIN equal to WP + 1, the take of the byte at END puts RP at WP + 1: after that edge the memory is full." | FULL in a reply taken at that edge and up to two edges behind it, and not one edge before or three behind |
| K67 | v1:819 | "A byte that RECORD or a PUT writes at that very edge found the memory not full before the edge: it is written, and WP is then equal to RP." | a PUT with its command edge at that take, and a byte that RECORD can write there: nothing more leaves, WP is RP, the byte is read back from the address WP had; the same with FEED off when a GET takes the byte at END |
| K68 | v1:821 | "A PUT whose reply said FULL = 0 before that edge, and whose own edge comes later and finds the memory still full, is written all the same (this needs FEED on): WP is then equal to RP unless a byte is taken at the PUT's own edge." | a PUT 1 to 3 edges behind that take; with an engine that pulls a byte on command: WP and RP read equal behind the PUT, and read 10 and 11 with FULL when a byte was taken at the PUT's own edge |
| K69 | v1:824 | "With WP equal to RP the memory counts as empty while the bytes are still in it." | no byte leaves after the write but one that was in the head; a GET is refused; the loop ends where RP comes to WP |
| K70 | v1:826 | "After a PUT to a full memory, FULL = 0 in a reply no longer means that the memory has room, and a write can make WP equal to RP again, until the host writes WP or RP." | one more PUT lands on the first byte of the loop, which leaves in its place; a second PUT with a take between its reply and its edge: WP is RP again; with WP and RP written again FULL reads 1 and a PUT is refused |
| K71 | v1:828 | "A host that writes bytes while a loop plays keeps WP + 1 away from BEGIN." | the same PUT with WP + 1 one short of BEGIN: written, and the loop plays on |
| K72 | v1:829 | "In no other case is a byte written to a full memory." | a PUT whose reply said FULL is refused at each of those edges; a byte that RECORD could write one to three edges behind that take waits until the memory is not full; RECORD as in K15 |
| K73 | v1:830 | "The writing of a byte makes WP equal to RP in one case more, and that one needs no REPEAT: RECORD writes a byte at the command edge of an RP write whose value is WP + 1." | a byte that RECORD can write one edge before that command edge and at it: written at the address WP had; one and two edges behind it the memory is full, and the byte waits in its RX FIFO until the host has taken a byte |
| K74 | v1:832 | "WP moves on to the value the host gave RP (\"A pointer write wins\"), and the memory counts as empty." | WP and RP read the host's value; no byte in the head, a GET is refused, a PUT is accepted; the recorded byte and the PUT's are read back from the address WP had and the next |

## Line unit

Written on 2026-12-31, when no RTL for this section existed; rows U87 to
U93 on 2027-01-01, when there was still none, and U94 to U98 later that
day with the receiver that reads both lines.
test/test_spec_only_line.py holds its rows. They go on with the numbers of
"Rules for the host's pins", the document's other rules for pads that the
engines do not have to themselves, because every letter is in use. "The two
pads" are uio_out[1:0] and uio_oe[1:0]. "The bus" is uio_out, where engine 0
shows each byte that a RECV gave it and a mark for each end of a packet.

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| U6 | v1:835 | "The chip has one line unit, beside engine 0" ... "It turns the two lines into bytes for a program and a program's bytes into the two lines, with the bit stuffing and the end of a packet done on the way." | every test of this section |
| U7 | v1:841 | "What the bytes mean is the program's and the host's: the unit knows no PID, no address and no CRC." | a token, a data packet and a handshake go out and come in as any bytes; the CRC16 is made by the program |
| U8 | v1:846 | "a bit of the line lasts MOD / INC clocks" | bits of 4, 5 and 34, 33, 33 clocks, out and in |
| U9 | v1:847 | "ON = 1: the unit works. LOW = 1: low speed, the idle level is D- high" | the two pads with LINECFG 0, 1, 2 and 3 |
| U10 | v1:853 | "D+ is uio[0], pin 8 of the pin space, and D- is uio[1], pin 9. The unit reads the two as synchronized inputs, the same `in[8]` and `in[9]` that a WAIT of that clock reads." | a level set three clocks before an edge is the one the unit has at that edge |
| U11 | v1:856 | "While the unit sends it has both pads: uio_oe[0] and uio_oe[1] are 1 and uio_out[0] and uio_out[1] are its levels for D+ and D-." | the two pads at every edge of a packet |
| U12 | v1:857 | "The output and direction registers of pins 8 and 9 are not changed by that. An OUT or a SETP still writes them, and they show again at the edge at which the unit stops sending." | another engine writes the four registers before and in the middle of a packet |
| U13 | v1:861 | "With LOW = 0, J is D+ high and D- low. With LOW = 1, J is D+ low and D- high. K is the other one of the two. J is the idle level." | packets out and in with LOW 0 and 1 |
| U14 | v1:862 | "The pull-up that tells a host the speed is not the unit's: a program drives a third pad for it." | no pad but the two changes while the unit sends or receives |
| U15 | v1:865 | "ON = 0 holds the unit in its reset state: the phase is 0, no byte waits, no packet has ended, no byte is held, it does not send, the receiver is before a packet with all its counts at 0" | a byte, an end, a held byte, a packet under way and two 0 bits are gone after ON = 0 |
| U16 | v1:867 | "what it remembers of the line is low: D+ and D- at the edge before, the level and the level at the last look all count as 0" | the first look after ON = 1 at a line that is J is a 0 bit, also when the unit had been on before; with both lines high at that look it is a 1 (the two lines at the edge before cannot be seen: the phase is 0 at the first edge either way) |
| U17 | v1:869 | "Every edge at which ON is 0 leaves the unit in that state, as a chip reset does." | a SEND with ON = 0 completes and nothing goes out, also not when ON is 1 again |
| U18 | v1:870 | "LINEDIV and LINECFG themselves are 0 after a chip reset and are changed by nothing but a write." | no pads after a reset; with ON written, bits of one clock |
| U19 | v1:872 | "ON is read before the edge, like everything else. A write that makes ON 0 at command edge c changes nothing at c. The unit goes to its reset state at edge c + 1." | the pads of a packet that is cut off at each of eight edges |
| U20 | v1:874 | "In the clock between the two it is as edge c left it: it still has the pads if it sends, and a RECV at edge c + 1 still takes a byte that waits or a packet's end, and a SEND at c + 1 completes or stalls by HELD as it stands; what it writes is lost." | a RECV and a SEND at c, c + 1 and c + 2 |
| U21 | v1:878 | "Everything below happens at clock edges, and every condition is taken as it stands before the edge: the two inputs, LINEDIV and LINECFG, the unit's own state, and what engine 0's instruction of that edge does." | a SEND one edge before, at and after the edge at which a packet ends; a RECV around the arrival of a byte; LINEDIV written at each phase |
| U22 | v1:885 | "Every edge with ON = 1 the phase goes up by INC. If the sum is MOD or more, MOD is taken off and the edge is the end of a bit." | the edge of every bit that goes out, at seven settings |
| U23 | v1:886 | "The sum has nine bits and the phase keeps the low eight of the result." | INC 100 with MOD 250: bits of 3 and 2 clocks; INC above MOD; with MOD 0 a packet with bits of 256 / 5 clocks comes in |
| U24 | v1:888 | "A line that falls sets it. If the unit is not sending and D+ or D- is low where it was high at the edge before, the phase counts from 0 at this edge: the sum is INC. This is all the clock recovery there is." | bits of 7 to 10 clocks at a setting of 8; both lines low early or late behind J and behind K: the end is seen four clocks behind the line that fell |
| U25 | v1:893 | "D+ and D- at the edge before are kept up at every edge with ON = 1, also while the unit sends, when they set nothing." | lines that fall in turn at every edge before, at and after a start; both lines go low while the unit sends at low speed, from J and from both lines high: nothing falls for the unit behind its packet, and its first look is where the phase puts it |
| U26 | v1:895 | "The middle of a bit is the edge at which the phase, before INC is added and after a line that falls has made it 0, is at least MOD / 2 and less than MOD / 2 + INC. MOD / 2 is rounded down." | the edge at which each byte and each end arrives |
| U27 | v1:898 | "48 MHz and full speed: INC 1, MOD 4. 60 MHz and full speed: INC 1, MOD 5. 50 MHz and low speed: INC 3, MOD 100, which makes bits of 34, 33 and 33 clocks in turn." | packets out and in at the three settings |
| U28 | v1:902 | "Every value of LINEDIV follows these rules and those of the two sections below, also INC 0, MOD 0 and a MOD below 4 times INC." | MOD 0, INC above MOD, INC 0, bits of 7 / 3 clocks; any value in the random run |
| U29 | v1:903 | "Only with a bit of 4 clocks or more does what is sent keep the standard." | what goes out at the section's three settings has bits of MOD / INC clocks: 4, 5, and 34, 33 and 33 in turn |
| U30 | v1:915 | "The receiver looks at the line at the middle of a bit, if no byte is held and the unit is not sending. It reads the level, D+ and D- of that edge." | the edge at which each byte arrives, also with lines that do not cross in the same clock |
| U31 | v1:923 | "The bit is 1 if the level is what it was at the last look, and 0 if it has changed (NRZI). Both lines low is not a bit: it is the end of a packet." | the bytes that come in |
| U32 | v1:925 | "Every look is a last look for the next one, also one that sees both lines low, after which the level is remembered as low." | K behind both lines low is a 1, J a 0 |
| U33 | v1:927 | "Through a time without looks the level of the last look before it is kept." | a line that goes to K while the unit sends: the first look behind it is a 0 |
| U34 | v1:929 | "Before a packet the receiver counts 0 bits in a row. A 1 after three or more of them is the last bit of SYNC: a packet begins, and the next bit is bit 0 of its first byte." | a SYNC of 2 to 12 zeros |
| U35 | v1:931 | "A 1 after fewer, or both lines low, sets the count back to 0." | two zeros, a 1 and two zeros; zeros with both lines low between them |
| U36 | v1:933 | "In a packet it counts 1 bits in a row. A packet begins with that count at 1, for the last bit of SYNC, and with no bit of a byte taken." | a first byte of five 1 bits and of six |
| U37 | v1:935 | "After six, the next bit is the stuffed 0: it is dropped and the count starts again at 0." | bytes with six and more 1 bits, also across two bytes |
| U38 | v1:936 | "If that bit is a 1, the packet has ended for the unit: ENDED becomes 1 and the receiver is before a packet again, with its count of 0 bits at 0." | a seventh 1: the end is shown, and what follows is no byte |
| U39 | v1:939 | "Every other bit is a data bit, the first of a byte its bit 0. At the edge that takes in the eighth, BYTE becomes that byte and WAITS becomes 1." | each byte on the bus three edges after the look at its last bit |
| U40 | v1:941 | "A byte that still waits is lost to the new one: no flag says so" | a RECV one edge after the second byte: the second, then the end |
| U41 | v1:943 | "Both lines low at a look inside a packet: ENDED becomes 1 and the receiver is before a packet again, with its count of 0 bits at 0." | the end shown; K, J, K behind it begin nothing |
| U42 | v1:945 | "Bits of a byte that was not complete are dropped. Both lines low outside a packet sets no flag." | a packet cut off behind three bits; both lines low on an idle line |
| U43 | v1:947 | "While a byte is held or the unit sends the receiver does not look: at every such edge it is put back to before a packet with its count of 0 bits at 0. BYTE, WAITS and ENDED stay as they are." | a SEND in the middle of a packet that comes in, and one edge before a look; a byte and an end that wait through it |
| U44 | v1:950 | "A flag that is set and taken at one edge stays set. If RECV takes the byte at the edge at which the next one arrives, the instruction got the old byte and the new one waits. The same holds for ENDED." | a RECV one edge before, at and after the arrival of a second byte and of a second end; an end taken at the edge a byte arrives |
| U45 | v1:956 | "SEND fills HOLD, and HELD is 1 from that edge." | the start one edge behind a SEND; a second SEND at the next edge stalls |
| U46 | v1:957 | "At an edge at which HELD is 1 and the unit is not sending, it begins: it has the pads from this edge on and drives J" | the two pads from the start on |
| U47 | v1:958 | "the phase becomes 0, also if a line falls there" | a start at each of nine edges, with the lines quiet and with one of them falling at every edge |
| U48 | v1:959 | "the byte in HOLD becomes the byte being sent, HELD becomes 0, and the count of 1 bits sent in a row is 0, whatever the packet before ended with" | a packet that begins with 0x7F behind one that ended with five 1 bits |
| U49 | v1:961 | "So the edge after a SEND to the idle unit is the start, and the J lasts one bit of the bit clock." | the first change of the pads one bit after the start |
| U50 | v1:966 | "Six 1 bits have gone out in a row: both lines change, and the count starts again. This is the stuffed 0, and it comes after the last bit of a packet too." | 0xFF bytes, six 1 bits across two bytes, a last byte that ends with six |
| U51 | v1:969 | "All eight bits of the byte have gone out and HELD is 0: the packet ends. Both lines go low." | a packet of one byte; a second byte held one edge too late |
| U52 | v1:971 | "Otherwise the next bit goes out. If all eight bits of the byte have gone out, the byte in HOLD becomes the byte being sent first, and HELD becomes 0." | the edge at which a waiting SEND completes: one behind the 9th end of a bit |
| U53 | v1:973 | "Bit 0 goes first. For a 0 both lines change and the count of 1 bits starts again, for a 1 they stay and it goes up." | every edge of the two pads for the bytes of a packet |
| U54 | v1:975 | "Both lines stay low for two bits. At the second end of a bit after they went low, J is driven, and at the next end of a bit the unit stops sending and gives the pads back." | the last three bits of every packet |
| U55 | v1:978 | "0x80 is the first byte of every packet, and the unit sends it as any other byte" | a packet whose first byte is 0x80 and one whose first byte is not |
| U56 | v1:980 | "A SEND completes at once while HOLD is free and stalls while it is not, so a program that sends byte after byte is paced by the line." | four SENDs in a row: the edge behind each on a pad of its own, STALLED meanwhile |
| U57 | v1:982 | "A byte that comes after rule 2 has been applied is the first byte of a packet of its own, after the end of this one." | a second SEND three edges before to three edges after the 9th end of a bit |
| U58 | v1:985 | "LOW is read when J is driven, at the start and at the end of a packet. INC and MOD are read at every edge." | LOW and MOD written in the middle of a packet |
| U59 | v1:992 | "WAITS = 1: `ISR <= BYTE`, WAITS becomes 0, and PC goes on. Else ENDED = 1: ENDED becomes 0 and `PC <= target`. Else it stalls." | ISR shown behind each RECV; a mark shown from the target; a third RECV stays |
| U60 | v1:993 | "HELD = 0: `HOLD <= OSR` and HELD becomes 1. Else it stalls. OSR is not changed." | OSR shown behind a SEND; the byte that goes out |
| U61 | v1:994 | "over eight ticks the CRC register takes in the eight bits of OSR (source 0) or ISR (source 1), one a tick, as CRC takes in a bit" | the register behind a CRCB of each source, on each engine |
| U62 | v1:996 | "RECV with a byte completes like any instruction: PC goes on by the rule of \"The last word\"." | a RECV as the last word, at word 34: word 0 follows |
| U63 | v1:997 | "RECV at the end of a packet is a jump to any word, as JMPF is, and goes first at the last word." | the same RECV at the end of a packet: word 200 follows |
| U64 | v1:998 | "A byte goes before an end: with WAITS and ENDED both 1, RECV takes the byte and the next RECV takes the end." | RECVs long after a packet of two bytes |
| U65 | v1:1001 | "Both stall like a WAIT: STALLED is 1 and nothing changes." | the status, every pad and the registers through a long stall of each |
| U66 | v1:1001 | "Their delay field is paid after they complete." | delays of 0 to 15 behind a RECV, a SEND and a SEND that waited |
| U67 | v1:1003 | "Engines 1 to 3 have no unit. For them WAITS, ENDED and HELD are always 0: RECV stalls for good, and SEND completes and its byte goes nowhere." | each engine sends with the unit on; a byte and an end wait and engines 1 to 3 do not see them |
| U68 | v1:1005 | "The same holds for engine 0 while the unit is in its reset state." | engine 0 with ON = 0 |
| U69 | v1:1007 | "On each of eight ticks in a row the register takes in one bit of the byte by the rule of \"CRC register\", \"Taking in a bit\"." | the register against the test's own sum, with a polynomial of 16 and of 32 bits |
| U70 | v1:1008 | "On the first seven the instruction stays where it is: PC and the delay counter do not change, and STALLED is 0. On the eighth it completes, and its delay field is paid after that." | PC and STALLED behind each tick, at a tick every 300 clocks; the pad behind the delay |
| U71 | v1:1012 | "OSR: bit 0 first with OUT_RIGHT = 1, bit 7 first with 0, the order in which OUT would send them. ISR: bit 0 first with IN_RIGHT = 1, bit 7 first with 0, the order in which IN took them." | both sources with each of the four values of SHIFT |
| U72 | v1:1015 | "The unit's bytes have their first bit in bit 0, so a program for it sets both. OSR and ISR are not changed." | a data packet received and one sent, with USB's CRC16; OSR and ISR shown behind a CRCB |
| U73 | v1:1016 | "POLY, POLYH and the two SHIFT bits are read at each of the eight ticks." | each written between two ticks |
| U74 | v1:1018 | "The number of the bit to take next is the engine's, not the word's. A tick of a CRCB that has bits left adds one to it. Every instruction that completes sets it to 0, a CRCB at its eighth tick too, and so do CLR and reset." | two CRCBs in a row; a CLR behind 3 and 6 ticks |
| U75 | v1:1021 | "An instruction that stalls leaves it. So RUN = 0 holds a CRCB where it is, and it goes on with the next bit when RUN is 1 again." | stopped behind 1, 4 and 7 ticks; a WAIT that stalls put in its place and taken out again |
| U76 | v1:1023 | "If the word at PC is changed under it (the engine stopped and the word loaded, or FALLBACK written), a CRCB found there goes on with the next bit number, of the source it names, and any other instruction, once it completes, lets the next CRCB begin with its first bit." | a CRCB of the other source and a NOP loaded there; FALLBACK written |
| U77 | v1:1028 | "The other bits of arg of SEND and CRCB are ignored" | any value in those bits |
| U78 | v1:1032 | "Five things stall: the three of version 0, RECV with no byte and no end, and SEND with HOLD taken. A CRCB that has bits left is no stall, and it is the one instruction that takes more than one tick and its delay." | STALLED in the status for each; T7 |
| U79 | v1:1048 | "LINEDIV and LINECFG are registers 1 and 2 of engine 0's second bank (CFG2, host command 6): `eng` 0, `reg` 1 with 16 bits of data, and `reg` 2 with ON in data bit 0 and LOW in bit 1; its other 14 data bits are ignored." | a byte sent after each write; LINECFG FFFF, FFFC and FFFD |
| U80 | v1:1051 | "They are written at any time, running or stopped, and the unit at that command edge still uses the old value." | MOD from 8 to 5 at each of the eight phases of a bit |
| U81 | v1:1052 | "CLR of engine 0 changes neither them nor the unit." | a CLR in the middle of a packet; a CLR while a byte is held |
| U82 | v1:1053 | "Registers 1 and 2 of the other engines stay reserved, and so do 3 to 6 of all." | writes to them change nothing of the next packet; W7 |
| U83 | v1:1055 | "Reset puts the two registers to 0 and the unit into its reset state." | a reset in the middle of a packet: the pads are given back at its first edge |
| U84 | v1:1057 | "A stopped engine 0 does not stop the unit: with ON = 1 it receives into BYTE and sends what is held." | the engine stopped with a byte held, and at the edge of its SEND and of its RECV; a packet that comes in meanwhile |
| U85 | v1:1059 | "Engine 0 in fallback uses the unit as before." | the same tests with FALLBACK = 1 |
| U86 | v1:1060 | "The ID byte stays 0x6D." | the first byte of every reply |
| U87 | v1:1070 | "The unit keeps no such time: it sends when a SEND tells it to, also while the host's end is still on the lines." | the two pads for a SEND 1 to 228 ticks behind the RECV that took the end, also while both lines are still low |
| U88 | v1:1072 | "With a tick at every clock and a host's end of two bit times, a SEND d ticks after the RECV that took the end has that first edge at least 0.5 + d / 4 bit times after the host's end at 48 MHz, 0.2 + d / 5 at 60 MHz and about d / 33.3 - 0.36 at low speed and 50 MHz, and up to a clock later: the host's edge falls anywhere between two clocks." | the first K of the answer comes d + 3 edges (d + 2 at 60 MHz; at low speed d + 56 less the 66 or 67 clocks of the test's end) behind the edge after which the lines leave both low |
| U89 | v1:1077 | "The look that sets ENDED is counted from the start of the host's end, where a line falls, so after a longer end the answer is earlier by as much." | the end is seen half a bit behind its first edge, behind J and behind K; both lines low for three and four bits: the answer's edges are 4 and 8 clocks earlier against the end |
| U90 | v1:1079 | "With an end of 160 to 175 ns, 1.25 to 1.50 us at low speed, which is what a host may send, a SEND 7 to 22 ticks after that RECV keeps the 2 to 6.5 bit times at 48 MHz, 10 to 30 at 60 MHz, 88 to 222 at low speed." | the pads for a SEND at the first and last of those ticks and one outside; the ranges summed in the test from the times the pins gave (an end of such a length is not a whole number of clocks, so no test drives one) |
| U91 | v1:1083 | "After a seventh 1 the receiver looks for a SYNC at once, and three 0 bits and a 1 in the rest of the same packet pass for one." | a packet without its stuffed bits: what follows three 0 bits and a 1 behind the seventh 1 arrives as bytes |
| U92 | v1:1084 | "RECV does not tell that end from the end of a whole packet." | the same mark on the bus for the seventh 1 and for both lines low |
| U93 | v1:1094 | "A line that falls sets the bit clock, so the look comes half a bit after the lines began to cross, when a crossing is long over and an end is not." | both lines low for one or two clocks where the lines cross: the look two clocks behind the line that fell finds a level; for three clocks at one crossing: the packet ends at that look |
| U94 | v1:891 | "Where J and K follow each other one of the two lines falls, and one falls where both go low for the end of a packet." | every look of a packet is half a bit behind the edge at which J and K last changed places, and the look at its end half a bit behind the end's first edge |
| U95 | v1:892 | "A line that rises sets nothing." | both lines low for one to three clocks where they cross: the look is four clocks behind the line that fell, not behind the one that rose |
| U96 | v1:918 | "The level is D+, except at an edge with both lines high: there it is what it was at the edge before." | both lines high where a packet has J, and where it has K: no bit changes and nothing is received; both lines high when the unit comes on: the first look is a 1 |
| U97 | v1:919 | "So where the lines cross with both high for a moment, the level changes when the second one falls." | both lines high for one to three clocks where they cross, where D+ rises and where it falls: the packet's bytes, each four clocks behind the second line |
| U98 | v1:920 | "It is kept up at every edge with ON = 1, like the two lines at the edge before." | K and then both lines high while the unit sends, the K for ten clocks and for the one clock of the start, at which a byte is held: the first look behind the packet is a 0 bit |

## The data sheet page

| Id | Line | Sentence | Seen as |
|---|---|---|---|
| D1 | info:94 | "The reply is `6D 10 00`: the ID, a status of \"TX FIFO empty\", and no received data." | reply |
| D2 | info:97 | "These frames load `programs/uart_tx.s`, queue the byte `0x55` and start the engine. The byte leaves on `uo[0]` as 8N1 at 115200 baud." | the frames of the table, typed in as they stand |
| D3 | info:110 | "A later `000000` frame replies `6D 1C 00`: running, waiting for the next byte, TX FIFO empty. Push more bytes at any time." | reply, and more bytes |
| D4 | info:112 | "A push is accepted when the status byte in its own reply has bit 1 (TX full) clear." | C13 |
| D5 | info:72 | "Everything else takes exactly one tick, but CRCB, which takes eight, so a program's timing can be counted by hand." | T7, U78 |
| D6 | info:32 | "A queue of 8,192 bytes in one memory macro, beside the engines." | K8, K13 |
| D7 | info:91 | "Command 5 returns a program word after the ID, and command 7, which works the frame memory, the memory's state or an engine's program counter." | K26, K56 |
| D8 | info:36 | "One, beside engine 0, on `uio[0]` and `uio[1]`: the bit clock, receiver and sender of a USB line." | U6, U10 |
| D9 | info:37 | "It finds the start of a packet, takes the stuffed bits out and gives the program one byte at a time, and it sends a program's bytes with stuffing and the end of the packet." | U34, U37, U39, U50, U54 |
| D10 | info:39 | "Full speed needs a 48 MHz clock; low speed works at the chip's 50 MHz." | U27 |
| D11 | info:66 | "Take a whole byte into the CRC register, over eight ticks" | U61 |
| D12 | info:67 | "The next byte from the line unit into ISR, or a jump to the label when the packet has ended" | U59 |
| D13 | info:68 | "OSR to the line unit, which sends it" | U60 |
| D14 | info:69 | "Only five things stall the engine: a WAIT whose pin is not there yet, a PULL with nothing to send, a PUSH with the RX FIFO full, a RECV with nothing from the line and a SEND while the line unit still holds a byte." | U78 |


# Sentences that can be read in more than one way

Written before the freeze. "Reading used" is what the tests and the stand-in
follow; "not tested" means that no test depends on it.

1. **P6, v0:27 "Engine reads of inputs 5..7 return the live pin."**
   (a) They go through the two-flop synchronizer like every other input, and
   "live" only means that nothing is masked. (b) "Live" is the pin itself, with
   no synchronizer. Line 51 says "Inputs pass through a two-flop synchronizer"
   without an exception. Reading used: (a).
2. **H6, v0:112 "Indices beyond 15 are ignored."** For OUT it can only mean
   that those bits of OSR go nowhere. For IN it does not say what comes into
   ISR: (a) n bits are shifted in and the bits without a pin are 0; (b) only the
   pins that exist are shifted in, so ISR moves by fewer than n; (c) undefined.
   Reading used: (a), in a test of its own, so that a failure of it says no
   more than that.
3. **T13, v0:57 "A later instruction reads it back only after the synchronizer
   delay above."** (a) Any output can be read back. (b) Only a uio pad can,
   because its input path sees the pad: input 0..7 is `ui_in`, not `uo_out`,
   although the output with that number is `uo_out`. The pin table settles it
   for (b), the sentence alone does not. Reading used: (b), with the pad's own
   loop made by the bench.
4. **T14, v0:59 "RUN = 0 freezes the engine: ... FIFOs, pins ... all hold their
   values."** (a) Nothing changes them. (b) The engine does not change them: a
   host PUSH or POP and a link still move bytes (v1:61 "RUN plays no part"), and
   another engine can still write the same pins. Reading used: (b).
5. **M17, v1:155 "MISO is driven at all times and reads 0 while CS is high".**
   (a) From the moment CS rises. (b) From when the port has seen CS rise; MISO is
   a registered output (v0:181) and CS comes through two flops, so a clock or
   three later. Reading used: (b), checked from 3 core clocks after CS rises.
6. **C21, v0:178 "the final SCK falling edge is optional".** (a) SCK may stay
   high until after the next CS fall. (b) SCK need not fall before CS rises, but
   it has to be low again before the next frame. v1:318 ("SCK is low for at least
   2 core clocks before CS falls") allows only (b) and does not say that it
   narrows this sentence. Reading used: (b).
7. **M2, v1:118 "the reply comes out one bit late when SCK is high for 1 clock
   or low for 2".** (a) All 24 bits. (b) For SCK high for 1 clock only what follows
   the ID, since the reason given ("a falling edge counted in that same clock
   loses its shift") is about the 8th bit. Reading used: (b) for high 1, (a) for
   low 2.
8. **L9, v1:74 "in the clock of the source engine's CLR the byte at the head of
   its RX FIFO still crosses the link, once".** (a) Always. (b) If the
   destination has room, as in every other clock (v1:76 "The link's decision does
   not look at CLR"). Reading used: (b).
9. **G14, v0:118 the column "Bits".** What a write does with data bits that the
   register does not have (START 15:6, SHIFT 15:2, JMPPIN 15:4, PTR 15:6, LINK
   15:3, CTRL 15:3): (a) ignored; (b) has to be 0. Reading used: (a), in a test of
   its own.
10. **C2, v0:135 the fields a command does not use** (reg outside CFG, data in
    STATUS and POP, data 15:8 in PUSH): (a) ignored; (b) have to be 0. Reading
    used: (a), in a test of its own.
11. **C18, v0:174 "clocks beyond 24 are ignored".** Said of the command. What
    MISO shows on those clocks is not said. Not tested.
12. **T8, v0:47 "Status bit STALLED is 1 while stalled."** When what the engine
    waits for has come, but its next tick has not: (a) no longer stalled; (b)
    still 1, because v0:162 calls it "the outcome of the engine's most recent
    execution attempt". Reading used: (b).
13. **M14, v1:149 "A CTRL write sets RUN".** (a) Makes it 1. (b) Gives it the
    value of bit 0. Reading used: (b).
14. **info:20-34, the data sheet's list of blocks**, speaks of one engine, one
    program memory and one pair of FIFOs. That there are four, and that links can
    join them, is on none of its lines; only the frame's `engine[2]` hints at it.
    Nothing to test.
15. **R5, v1:180 "a PROG frame whose command edge (edge 3 above) is the first
    edge with rst_n low still writes its word at the old PTR".** For an engine
    that runs at that edge: (a) the word is ignored, as v0:140 says ("only while
    the engine's RUN = 0"); (b) it is written, because the sentence makes no
    exception. Reading used: (a), as the last but two cases of its test.
16. **Z4, "A write takes effect only while engine 0 is stopped".** What else
    the write does to a stopped engine 0 is not said. (a) Nothing: PC, the
    delay counter and the status stay, and an engine that goes on without CLR
    takes its next word from the other memory. (b) The engine has to be
    started anew with CLR. Reading used: (a).
17. **Z9, "A word loaded where PC stands is the one executed, as with the
    macro."** With FALLBACK = 1 and PC above 31, "where PC stands" is (a) the
    word of the copy at PC bits 4:0, so PTR is PC minus a multiple of 32, and a
    word loaded at PTR = PC goes to the macro alone and is not executed; (b)
    PTR = PC. Reading used: (a), which follows from Z1 and Z6.
