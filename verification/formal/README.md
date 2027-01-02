# Formal proofs of the FIFO, the engine, the line unit, the byte handoffs and the host port

Five proofs of the RTL in src/, run by SymbiYosys with the Yices solver.
Each one is a full proof by induction: the statements hold on every clock,
for ever, for every possible input, not for the inputs of a test and not for
a bounded number of clocks. CI runs all five on every push, with the quick
searches (.github/workflows/formal.yaml: `make prove`, `make reach` and
`make rules`). A sixth proof, that the Python model and the RTL are the same
machine, is in ../model, and a seventh, that the netlist of a hardening run
is src/ in gates, in ../netlist.

Everything in this folder was written by Claude; docs/ai-use.md has the
record. No line of src/ was changed for the proofs: the RTL is read from
src/ byte for byte.

## Result

| Proof | What is proven | Time |
|---|---|---|
| `fifo.sby prove` | src/fifo8.v behaves exactly like a 16-byte queue for every input sequence: nothing lost, nothing duplicated, order kept | 79 s |
| `engine.sby prove` | src/engine.v does what docs/isa-v0.md and docs/isa-v1.md say for every instruction word, every state and every input; it can only wait for the five documented reasons, and a WAIT with LIMIT for X ticks at most; a CRCB takes its byte bit by bit over eight ticks; the line unit gets its strobes exactly when a RECV or a SEND completes; a delay always runs out; clr recovers it from any state; the address it gives the program memory is always the PC of the next clock | 2 s |
| `line.sby prove` | src/usb_line.v, the line unit for USB, does at every clock edge what docs/isa-v1.md, "Line unit", says, for any levels on the two lines, any LINEDIV and any use of its strobes that engine 0 can make: the bit clock, the receiver, the sender, and ON = 0 | under 1 s |
| `chip.sby prove` | the whole chip with 4 engines: no FIFO is ever pushed while full or popped while empty; the host's accept flags are always right; a link never copies or loses a byte; a dropped byte always sets RX_OVF; the tick divider always ticks; each program memory macro is asked for the word at PC in every clock in which its engine runs and is written only by a PROG frame to a stopped engine; PTR, the read-back register and FALLBACK change only as the spec says; the frame memory writes, reads ahead, gives its bytes and moves its pointers at the edges the spec names and at no others; the line unit is joined to engine 0, to its two registers and to pads 8 and 9 as the spec says, and to nothing else | 22 s |
| `host.sby prove` | src/host_port.v from the pins: for a host that keeps the timing rules, at any phase to the core clock, every frame of 24 bits gives its command once with the bits the host sent, and the host reads the right reply on MISO, which in a PEEK frame is the read-back register and in a MEM frame what its reg field asks for | 2 s |

All five pass on isa/usb at 5702304 (2027-01-01), the RTL with the line unit
(docs/isa-v1.md, "Line unit"). That change is src/usb_line.v, three
instructions in src/engine.v and the wiring in src/project.v. So the unit
has a proof of its own, the engine proof has the statements E14 and E15 and
knows two more reasons to stall, and the chip proof has a section X. The
proofs of the FIFO and of the host port are as they were. The RTL before it
passed too: the first three proofs on 2026-12-22, and all but the line
unit's with the CRC instruction on 2026-12-28, with the program memory in
four macros of 256 words each on 2026-12-30, with the limit of a WAIT on
2026-12-31, and with the frame memory on isa/frame at f646e0c on the same
day. Times are from a 4-core cloud machine with Yosys 0.33, SymbiYosys at
tag yosys-0.33 and Yices 2.6.5.

No fault was found in the RTL. What the proofs did turn up, among it a
sentence of the spec that was not true, is in "What the proofs turned up"
below.

## How to run them

On Ubuntu 24.04 or WSL2:

```
sh verification/formal/install-tools.sh    # about three minutes, uses sudo
cd verification/formal
make prove       # the five proofs, about two minutes; each must end in DONE (PASS, rc=0)
make reach       # the FIFO, engine, line unit and host port situations below are reachable, 6 minutes
make rules       # one timing rule of the host relaxed, and the line unit without engine 0's promise on SEND:
                 # a fault has to turn up each time, 40 s
make cover       # reach, and the same for the chip, about an hour and a quarter
make broken      # the proofs on designs broken on purpose, one after the other; the chip's take an hour and a half
make pdr         # FIFO, engine and line unit again with a second proof engine, about 15 minutes
```

A failing proof and every reached situation write a waveform to
`<name>_<task>/engine_0/trace*.vcd`, which GTKWave or Surfer opens.
`python3 trace_summary.py <trace.vcd>` prints the host commands in a chip
trace.

## How the proofs work

**What the tool does.** A simulation tries the inputs someone thought of. A
formal tool treats every input as "0 or 1, unknown, in every clock" and
hands the design and the property to a solver, a program that decides
whether any choice of those unknowns can make the property false. If one
exists it is printed as a waveform (a counterexample). If none exists, that
is a proof for all inputs at once.

**Induction.** The tool asks two questions.

1. Base case: starting from reset, can any property be false in the first 2
   or 3 clocks (10 for the host port), for any inputs? Answer: no.
2. Step: take any contents of the registers for which all the properties
   have held for that many clocks in a row (not only states the chip can
   reach, any bit pattern), and any inputs. Can a property be false one
   clock later? Answer: no.

From 1 the properties hold at the start; from 2, once they hold they keep
holding. So they hold on every clock.

**Helper properties.** Question 2 starts from any bit pattern, including
nonsense the chip can never be in, such as FIFO pointers 20 apart. From
nonsense a true property can break one clock later, and the tool would
answer "cannot prove it". The cure is to state more properties that rule
the nonsense out ("the count is at most 16"). They are proven with the rest
by the same two questions. They are not assumptions. The tables below mark
them "helper".

**Seeing inside the modules without changing them.** A wrapper module
(fifo8_formal.v, engine_formal.v, line_formal.v, chip_formal.v, host_pins.v)
instantiates the design, and Yosys's `expose` command turns the internal
registers the properties need into extra outputs, so the wrapper can read
them. For the chip proof src/project.v is read with `-mem2reg`, which stores
each array as separate registers so that `expose` can reach them; it does
not change what the design does.

**The memory macros have no model here.** src/ only declares the two kinds
of macro (src/sram_bb.v): the one of 256 words that each engine's program is
in, and the 4,096-word one that the frame memory is. In the chip proof a
module with the same pins stands in the place of each (macro_any.v), and its
output is any 16 bits, new in every clock. So whatever the chip proof shows,
it shows for a macro that puts out anything at all: one that works, one that
forgets, one that is dead. What the chip asks of a macro is stated at the
macro's pins (M1 to M7 and F1 to F4 below). That a macro which does what
IHP's simulation model does then hands the engine the word the host loaded,
and gives back the byte the frame memory was given, is proven in ../model.

## The FIFO: nothing lost, duplicated or reordered

props/fifo8_props.vh. Every input of fifo8 (push, pop, flush, wdata, and
rst_n after the first clock) is free in every clock.

The proof builds a second FIFO next to the real one, written the simplest
possible way: a row of 16 bytes where the oldest byte is always in place 0,
everything shifts down by one on a pop, and a counter says how many bytes
are in the row. Its rules:

1. Reset or flush empties it, and wins over a push or pop in the same clock.
2. A push when it is not full adds the byte at the end. A push when it is
   full is ignored, even if a pop happens in the same clock.
3. A pop when it is not empty removes the oldest byte. A pop when it is
   empty is ignored, even if a push happens in the same clock.
4. The oldest byte is visible whenever it is not empty.

That row cannot lose, duplicate or reorder a byte. The real FIFO is built
differently (two pointers that wrap, sixteen named registers, a mux). The
proof shows the two can never be told apart from outside:

| Property | Statement |
|---|---|
| F1 | `empty` of fifo8 equals "the row is empty", on every clock |
| F2 | `full` of fifo8 equals "the row holds 16", on every clock |
| F3 | whenever not empty, `rdata` equals the row's oldest byte |
| F4 | helper: `wp - rp` equals the row's count |
| F5 | helper: the count is never above 16 |
| F6 | helper: for every stored byte, the register it sits in holds the same value as its place in the row |
| F7 | the clock after a reset or flush the FIFO is empty and not full |
| F8 | a push while full changes neither the write pointer nor any stored byte |
| F9 | a pop while empty does not move the read pointer |
| F10 | with no pop, flush or reset, a non-empty FIFO stays non-empty and shows the same head |

F1 to F3 are the theorem. F7 to F10 follow from them and are kept because
they are the sentences one says aloud.

## The engine: the instruction tables, and never stuck

props/engine_props.vh. Every input of the engine is free in every clock:
the instruction word (all 65,536 values, including the reserved ones), the
16 pins, the FIFO flags and data, tick, clr and the config inputs. The
properties decode the instruction again from its bits, from the tables in
docs/isa-v0.md and docs/isa-v1.md, without using any of the engine's own
decode wires. The byte and the three flags that the line unit gives are free
too.

| Property | Statement |
|---|---|
| E1 | the clock after a reset: PC, X, Y, ISR, OSR, CRC and delay are 0, STALLED is 0 |
| E2 | the clock after a clr, from any state: PC is START, the registers (CRC among them) and delay are 0, STALLED is 0 |
| E3 | with no tick nothing changes |
| E4 | on a tick with delay not 0: delay goes down by one and nothing else changes |
| E5 | on a tick with delay 0 where the instruction is blocked: STALLED is 1 and nothing else changes, but for X when the instruction is a WAIT with LIMIT (bit 6 of its word): X was not 0 and is one less after the edge. In every other stall X holds too. "Blocked" is exactly the five documented cases: WAIT with the pin at the wrong level, and if it has LIMIT with X not 0 as well; blocking PULL with TX empty; blocking PUSH with RX full; RECV with neither a byte nor an end waiting; SEND while the unit still holds a byte. Bits 5:4 of a WAIT, and bit 6 of a PULL or PUSH, change nothing |
| E6 | on a tick with delay 0 where it is not blocked, and is no CRCB with bits left (E14): the instruction completes at that edge. STALLED is 0, delay is the instruction's delay field, PC is the documented next PC (the target of a taken jump, which is in the same 32-word page for JMP and anywhere in the 256 words for the far jump JMPF; else word 0 after word LAST; else PC + 1, with word 0 after word 255), and X, Y, ISR, OSR and CRC are what the instruction table says, for every opcode including the reserved ones (no change). A WAIT that completes changes none of them, whether its input came or its limit ran out. JMPF takes its condition from bits 11:9 and has no delay. A RECV takes the waiting byte into ISR, or at the end of a packet goes to its target, any of the 256 words, also from word LAST; with both waiting it takes the byte. For the CRC instruction that is the load, the swap of the two halves or the one-bit step of docs/isa-v1.md, "CRC register" and "CRC of 32 bits", with any 32 bits on poly; MOV reads either of the two low bytes of the register |
| E7 | the engine is never more than 15 ticks away from trying an instruction (with a helper: ticks spent in delay plus delay left is at most 15) |
| E8 | tx_pop, rx_push and rx_drop are given exactly when a PULL or PUSH completes; never a pop of an empty FIFO, never a push into a full one, never push and drop together, never a drop from a blocking PUSH; the byte pushed is ISR |
| E9 | the pin write strobes and data of OUT and SETP are exactly the documented ones, for out and oe |
| E10 | no strobe of any kind, those to the line unit among them, unless an instruction completes in that clock (none in the clock of a clr, none while stalled, none in a delay) |
| E11 | a byte popped from the TX FIFO is the byte that lands in OSR |
| E12 | `fetch`, the address the engine gives the program memory for the coming edge, is the value PC has after that edge: 0 in a reset clock, START in the clock of a clr, the next PC when an instruction completes, PC in every other clock |
| E13 | "X is the most ticks it stalls". The proof keeps two counts of its own: what X was when the last instruction completed (0 after a reset or a clr), and the ticks since then on which a WAIT with LIMIT stalled. X is always the first less the second (the helper), so there are never more such ticks than X was; and a WAIT with LIMIT that is tried after that many completes at that edge, whatever its input shows |
| E14 | a CRCB on a tick with delay 0 takes one bit of OSR or ISR into the CRC register, in the order the SHIFT bit of that register gives at that tick. On the first seven ticks PC, delay and every other register stay and STALLED is 0; at the eighth it completes (E6). The number of the bit is a count that the proof keeps by the spec's own rules ("A CRCB that is cut off") and the engine's equals it on every clock: one more at a tick that leaves bits over, 0 after every instruction that completes, after a CLR and after a reset, and unchanged by a stall |
| E15 | the strobes to the line unit: `ln_take` exactly when a RECV takes the byte, `ln_clear` exactly when it takes the end, `ln_send` exactly when a SEND completes, and the byte given is OSR. So a byte is taken only while one waits, an end only with no byte waiting, never both, and a SEND never comes while the unit holds a byte |

Why this is "never stuck". An engine that has a tick can be in only four
situations: paying a delay (E4, at most 15 ticks, E7), taking one of the
first seven bits of a CRCB (E14), completing an instruction (E6), or blocked
(E5). Blocked means one of five named outside conditions and nothing else;
the moment the condition is gone at a tick, E6 applies and the instruction
completes at that very edge. A WAIT with LIMIT does not even need its
condition to go: it is blocked on X ticks at most (E13), 255 if X holds all
it can. There is no instruction word and no register state from which the
engine cannot move, because E5, E6 and E14 are proven for every state,
reachable or not. And E2 says one clr brings it back from anywhere.

What it does not mean: a program can wait for ever by its own choice (a
blocking PULL that the host never feeds, a RECV on a line on which no packet
comes, a JMP to itself). That is the program, not the hardware, and the host
can always stop or CLR it (R2 below).

## The line unit: a second one, written from the spec

props/line_props.vh. Every input of src/usb_line.v is free in every clock:
both lines, LINEDIV (INC 0 and MOD 0 too), ON, LOW, the strobes and the byte.

As for the FIFO, the proof builds a second unit next to the real one. It
keeps what the section "Line unit" of docs/isa-v1.md says a unit keeps, and
does at each edge what the section says, with the sentence it follows quoted
beside each line. It reads nothing of the real unit. The theorem is that the
two show the same at their ports on every clock:

| Property | Statement |
|---|---|
| U1 to U4 | WAITS, ENDED, HELD and "the unit is sending" are those of the second unit, on every clock |
| U5 | while a byte waits, BYTE is the second unit's. At other times the section gives it no value |
| U6 | while the unit sends, its levels for D+ and D- are the second unit's |
| U7, U8 | the phase of the bit clock is the second unit's, and so is HOLD while a byte is held |
| R1 to R3 | after every edge with ON = 0 or in reset the unit is in the reset state of the section: phase 0, nothing waits, nothing is held, it does not send, the receiver is before a packet with its counts at 0, and the line is remembered as low |
| S1 | while a byte is held or the unit sends, the receiver is before a packet with its count of 0 bits at 0, and BYTE, WAITS and ENDED stay, but for what a RECV takes |
| S2, S3 | a SEND fills HOLD; the edge after a SEND to the idle unit is the start: the unit has the pads, drives J and the phase is 0 |
| S4 | WAITS and ENDED fall only to a RECV, or to ON = 0 and a reset |
| N1 to N3 | the counts have ends: never more than six 1 bits in a row, received or sent, never more than eight bits of a byte to go |
| L1 to L5 | helpers: every other register of the unit is one of the second unit's, compared while it is read |

S1 to S4 follow from U and L. They are kept because they are sentences of
the section, and a reader can check them one by one.

**What is taken for granted of engine 0.** One thing: a SEND never comes
while HELD is 1, because it stalls then. E15 proves it of every engine, and
X2 that the unit's strobes and flags are engine 0's. `line.sby open`, part of
`make rules`, leaves the promise out, and the proof then has to fail. It
does. About the two strobes of a RECV nothing is taken for granted.

**Two readings of the section.** "All its counts at 0" after ON = 0 (R2)
takes in the count of bits taken of a byte, not only the counts of 0 and 1
bits. And U5 and U6 compare BYTE and the levels only while something reads
them, because the section gives them no value at other times.

## The chip: every handoff of a byte

props/chip_props.vh. The whole of src/project.v with host_port, fifo8,
engine and usb_line, 4 engines, and the stand-ins for the five macros. ui_in
and uio_in are free in every clock: any SCK, CS and MOSI waveform, however
badly timed, and any pin levels. So is the output of every macro. Every
property is proven for each of the four engines.

Frame decoding:

| Property | Statement |
|---|---|
| H1 to H3 | helpers: the bit count is 0 to 24; the command pulse comes only at count 24; the reply is loaded only at count 8 |
| H4 | the command pulse comes in the clock after the 24th bit is counted and at no other time |
| G1, G2 | helpers: the port's bit count and shift register equal a second copy kept by the proof straight from the pins |
| G3 | helper: from the 8th bit on, `eng` is bits 20:19 of the frame being received |
| G4 | when a command executes, cmd, eng, reg and data are bits 23:21, 20:19, 18:16 and 15:0 of the 24 bits the host clocked in |

Who touches a FIFO:

| Property | Statement |
|---|---|
| S1 | a TX FIFO is pushed only by an accepted host PUSH, by its link or by FEED of the frame memory |
| S2 | a TX FIFO is popped only by its engine's PULL |
| S3 | an RX FIFO is pushed only by its engine's PUSH |
| S4 | an RX FIFO is popped only by an accepted host POP, by a link or by RECORD of the frame memory |
| S5 | both FIFOs of an engine are flushed exactly by that engine's CLR |

No byte lost or duplicated at a handoff:

| Property | Statement |
|---|---|
| K1 | helper: every FIFO's count is at most 16 |
| K2 | no FIFO in the chip is ever pushed while full |
| K3 | no FIFO in the chip is ever popped while empty |
| K4 | a host PUSH and a link never push the same TX FIFO in one clock (the host byte would be lost) |
| K5 | a host POP and a link never pop the same RX FIFO in one clock (the byte would go to both) |
| K6 | the byte a host POP removes is exactly the rx_head that was loaded into that frame's reply |
| K7 | the byte a host PUSH stores is data[7:0] of that frame |
| K8 | the byte an engine PUSH stores is its ISR |
| K9 | a host PUSH never executes on a linked TX FIFO, a host POP never on a linked RX FIFO |
| K10, K11 | FEED never pushes a TX FIFO in a clock in which the host or a link pushes it, and RECORD never pops an RX FIFO in a clock in which the host or a link pops it. With K4 and K5: one pusher and one popper for each FIFO |
| K12 | a host PUSH never executes on the TX FIFO that FEED names, a host POP never on the RX FIFO that RECORD names |
| K13 | the byte FEED pushes is the head byte of the frame memory |
| I1 to I3 | helpers: CLR pulses only right after a command; from the load of the reply to the command of the same frame, accept_push means "TX not full, not linked and not named by FEED" is still true, and accept_pop means "RX not empty, not linked, not named by RECORD, and its head is still the byte in the reply" |

The status byte (docs/isa-v0.md, "Status byte"; docs/isa-v1.md, "Host port
and status byte on a linked FIFO" and "RECORD and FEED"):

| Property | Statement |
|---|---|
| T1 | TX_FULL reads 1 on a TX FIFO that is full, that a link has or that FEED names; RX_VALID reads 0 on an RX FIFO that is empty, that a link has or that RECORD names; the other bits show the real state |

K2 to K6 together are the sentence in docs/isa-v0.md: "the latched status is
an exact acknowledgement". The host's accept flags are decided at the 8th
bit of a frame and used at the 24th; I2 and I3 state what stays true in
between, and the tool proves it for any SCK and CS waveform, including a
frame cut short by CS, a reset in mid-frame, and more than 24 clocks.

Links (docs/isa-v1.md, "Links between engines"):

| Property | Statement |
|---|---|
| L1 | a byte crosses into engine d's TX exactly when: d's link is enabled, d is the highest-numbered engine linked to that source, the source RX is not empty, and d's TX is not full |
| L2 | an RX FIFO reads as "linked" exactly when some enabled link names it |
| L3 | at most one link takes a byte out of an RX FIFO in a clock: a byte is never copied to two engines |
| L4 | an RX FIFO is popped by the links exactly when one link takes its byte |
| L5 | the byte that crosses is the head of the source RX FIFO |

Overflow flag:

| Property | Statement |
|---|---|
| O1 | the clock after an engine drops a byte, RX_OVF is 1 (unless that clock was a reset): a drop is never lost, also when CLR_OVF is written in the same clock |
| O2 | RX_OVF stays 1 until a CLR, a CLR_OVF write or a reset |

Host control and the tick divider:

| Property | Statement |
|---|---|
| R1 to R3 | RUN and CLR are 0 after reset; a CTRL frame to an engine sets RUN to bit 0 and pulses CLR from bit 1, whatever state the engine is in; nothing else changes RUN, and CLR is a one-clock pulse |
| D1 | a stopped engine gets no tick |
| D2 | helper: the divider's counter equals a stopwatch the proof keeps since the last restart (reset, stop, CLR or tick) |
| D3 | if CLKDIV was not written while the engine was running: a tick comes exactly when the stopwatch reaches CLKDIV - 1 (0 for CLKDIV 0 and 1), so the period is exactly max(CLKDIV, 1) clocks |
| D4 | in every case: counted from the last tick, start, CLR or CLKDIV write, a running engine never waits more than 65,535 clocks, so its next tick comes within 65,536 (with a helper: time waited plus time still to go is at most 65,535) |
| D5 | helper: the compare value is CLKDIV - 1, or 0 for CLKDIV 0 and 1 |

The pins of the memory macros (docs/isa-v1.md, "Program memory of 256
words"). A macro takes its pins at the clock edge and puts the word out
after it, so "at the last edge" is the edge before the clock that the
statement is about:

| Property | Statement |
|---|---|
| M1 | each macro hangs on the chip's clock with one port: in every clock it is enabled and either writes or reads, all 16 bits, with the self-test off |
| M2 | a macro writes exactly in the clock of a PROG command to its engine while that engine is stopped: the 16 bits of the frame, at PTR |
| M3 | a PEEK command to a stopped engine reads at PTR |
| M4 | in every other clock the macro reads at `fetch`, so that after the edge it has read at the PC of that clock. Also in a reset clock and in the clock of a CLR |
| M5 | while an engine runs its macro is never written, whatever the host sends |
| M6 | in every clock in which an engine runs, its macro read at the last edge, at the PC of this clock: what it puts out is the word at PC |
| M7 | `instr` of an engine is its macro's output; only engine 0 with FALLBACK set takes its copy instead |

M6 with E12 is the sentence "in every clock in which an instruction can
execute, instr is the word at PC". It needs no helper about the macro,
because it is about addresses, not about contents.

PTR, the read-back register and FALLBACK (docs/isa-v1.md, "Reading the
program memory back" and "Engine 0 without its macro"):

| Property | Statement |
|---|---|
| P1 to P4 | PTR is 0 after reset; it goes up by one after a PROG or a PEEK command to a stopped engine, with 0 after 255; a write to config register 5 sets it; nothing else changes it |
| B1 to B3 | the read-back register is 0 after reset; two edges after a PEEK command to a stopped engine it holds what that engine's macro put out, which by M3 is the word it read at PTR; it changes at no other time, so a PEEK to a running engine leaves it alone |
| B4 | a reply is never loaded in the one clock in which a word is on its way into the register (with a helper on where the host port stands in that clock) |
| Y1 to Y3 | FALLBACK is 0 after reset; a write to register 7 of engine 0's second bank sets it from bit 0 if engine 0 is stopped; nothing else changes it, not a CLR and not a write while engine 0 runs |

The frame memory (docs/isa-v1.md, "Frame memory"). The proof works out from
the spec, in signals of its own, which byte is written, taken or read in a
clock, and compares the chip with that. The macro's pins and its use:

| Property | Statement |
|---|---|
| F1 | the macro has one port on the chip's clock with the self-test off, and never writes and reads in one clock |
| F2 | it writes exactly when a PUT is accepted or RECORD moves a byte, never both in one clock: the byte of the frame, or the head of the RX FIFO, at WP, in the low half of its word for an even address, with the other half masked. Also in a reset clock |
| F3 | RECORD never writes to a full memory. A PUT does so only in the case of "A write while a loop plays": the first one since a reset or a pointer write finds REPEAT and FEED on and RP at BEGIN. Until such a PUT the head holds a byte, or a read is under way, only while RP is not WP. A byte that is written leaves WP equal to RP in two cases only: with REPEAT on and BEGIN at WP + 1, at the take of the byte at END or as that PUT; and when RECORD writes it at the command edge of an RP write whose value is WP + 1 |
| F4 | it reads the word of the byte at RP exactly when the spec says: no byte is written, the head is empty, no read is under way, RP is not WP, and no pointer is written at that edge |

What the host and the FIFOs see of it:

| Property | Statement |
|---|---|
| F5 | a byte is taken only from a full head, by a GET or by FEED and never by both; the head is never full while a read is under way |
| F6 | MSTAT and the head byte that the host port is given: VALID is 1 when the head is full and FEED is off, FULL when the memory is full or RECORD is on, bits 7:2 are 0, and the head byte is 0 when VALID is 0 |
| F7 | the program counter that the host port is given is that of the engine the frame names |
| F8 | an accepted GET takes exactly the byte of its reply; a PUT is carried out only if FULL was 0 in its reply |
| F9 | the head is empty after a reset and after a pointer write, which also drops a read under way; one edge after a read the macro's byte at RP is in it; a take empties it; at no other time does it change |
| I4 to I6 | helpers: from the load of the reply to the command of the same frame an accepted PUT still has room, but for the case of F3 and what follows such a PUT, and an accepted GET still has its byte in the head; accept_put is 1 exactly when FULL was 0 in the reply |

Its registers:

| Property | Statement |
|---|---|
| F10 | WP is 0 after reset; a WP frame with bit 15 sets it, also at the edge at which a byte is written; else it goes up by one with each byte written, with 0 after 8191; nothing else changes it |
| F11 | RP is 0 after reset; an RP frame with bit 15 sets it, also at the edge at which a byte is taken; else with each byte taken it goes to BEGIN if REPEAT is on and it was equal to END, and up by one if not; nothing else changes it |
| F12 to F14 | BEGIN, END and ROUTE are 0 after reset, are written by their own MEM frame, and by nothing else |

The last sentence of F3 (`F3_write_meets_rp`) looks at WP and RP after every
edge at which a byte was written. Two kinds of edge are left out, each for
what the spec says of it: a WP write at that edge, because WP is then the
host's value and not the old WP + 1, and the time after a PUT to a full
memory until the host writes WP or RP. The statement follows from the rest
of F3 with F5, F10 and F11, and no broken design fails it alone. It is
stated because the spec says it.

The line unit in the chip (docs/isa-v1.md, "Line unit"). What the unit does
with its inputs is the line unit's own proof, and what an engine does with
the unit's flags is the engine's. These say that the chip joins the two as
the section says:

| Property | Statement |
|---|---|
| X1 | LINEDIV and LINECFG are 0 after reset; a write to register 1 or 2 of engine 0's second bank sets them, running or stopped; nothing else changes them, not a CLR and not the same write to another engine |
| X2 | the unit runs on the chip's clock and reset, with ON, LOW and LINEDIV as the registers stand, and reads D+ and D- at the synchronized inputs 8 and 9. (That a WAIT of the same clock reads the same two is shown in verification/model, part `wiring`, and not here.) Its byte, its flags and its strobes are engine 0's. Engines 1 to 3 have all four inputs at 0. A SEND never comes while the unit holds a byte |
| X3 | while the unit sends, pads uio[0] and uio[1] are outputs with its levels for D+ and D-; at every other time, and on every other pad but MISO at all times, the pin registers show |
| X4 | the output and direction registers of pins 8 and 9 are 0 after reset and change by what the engines' OUT and SETP write, the higher-numbered engine first, also while the unit sends, and by nothing else |

## The host port: every frame, at any phase

host_pins.v. src/host_port.v behind the two-flop synchronizer of
src/project.v, and in front of it a host that may do anything the timing
rules allow (docs/isa-v0.md, "Electrical rules"; docs/isa-v1.md, "Host port
timing in core clocks" and "Rules for the host's pins"). Its clock has
nothing to do with the core clock: CS, SCK and MOSI change at any moment
between two core clock edges, and a change very close to an edge is sampled
at that edge or at the next, for each pin on its own. Frames have any
length and any pauses, a frame can be broken off at any bit, and status,
rx_head, MSTAT, the head byte and the pointers of the frame memory and the
program counter can change in every clock. A reset can come in any clock, also in
the middle of a frame, and the pins may do anything while it lasts. After
it the host rests for 8 clocks (docs/isa-v1.md, "Reset").

| Property | Statement |
|---|---|
| P1 | the command pulse comes once for each frame with at least 24 SCK rises, at edge 3 of the 24th (docs/isa-v1.md, "Command"), and at no other time. So a frame that is broken off gives none |
| P2 | cmd, eng, reg and data are then the 24 bits that were on MOSI at those rises |
| P3 | at each of its first 24 rises the host finds the right bit on MISO: the ID 0x6D, then status, then rx_head, both as they stood before edge 3 of the 8th rise. In a frame whose first three bits are 5, a PEEK, the 16 bits are the read-back register as it stood then. In a frame whose first three bits are 7, a MEM frame, its reg field chooses them: 2 is WP and 3 is RP, each under three zeros, 7 is the status and the program counter of the engine, and any other is MSTAT and the head byte |
| P4 | the accept flags that go with the command are those of the status byte the host has read; the two of the frame memory are those of MSTAT as it stood at the same moment, which in a PUT or a GET frame is the byte the host has read |
| P5 | the status and rx_head of the reply are those of the engine that the frame names |
| P6 | after 24 bits MISO reads 0 |
| P7 | MISO is 0 while CS is high, from 4 clocks after CS rose |
| N1 to N9 | helpers: what the port's registers hold, given the host's own count of SCK rises and falls |

P2 and P4 are what the chip proof builds on: it shows what happens to a byte
once the port has given the command (G4 and K2 to K7).

**Is every rule needed?** `make rules` relaxes one at a time. The tool then
has to find a run from reset in which a claim is false, so each run has to
end in DONE (FAIL, rc=0):

| Relaxed rule | What goes wrong | Found after |
|---|---|---|
| SCK low for 3 clocks, not 4 | the host reads a wrong bit | 20 clocks |
| SCK high for 2 clocks, not 4 | the host reads a wrong bit | 61 clocks |
| SCK low for 1 clock before CS falls, not 2 | the host reads the ID one bit early | 18 clocks |
| MOSI may change before the port has sampled the SCK rise | a wrong bit is taken in | 72 clocks |
| SCK may rise together with CS | a frame with 23 bits runs its command | 197 clocks |

The numbers count the core clock edges between two changes of a pin, as the
proof does. Three edges are a real width between 2 and 4 clocks, so the
table shows that some width in that range fails, not that exactly 3 does.
The rules of the spec lie above these ranges, and there the proof passes.

The proof still passes with SCK high for 3 clocks, CS low for 2 before the
first rise or after the last one, and CS high for 3 between frames. The
spec asks for 4 in all of these, so there is a margin of a clock or two.

## The end-to-end sentences, and which proofs carry them

- "A byte the host pushes reaches OSR once, in order": P1, P2 and G4 (the
  frame is taken in and decoded right), K2, K4, K7 (it is stored, not refused or overwritten),
  F1 to F3 (kept in order), E8 and E11 (a PULL pops exactly one byte and it
  lands in OSR).
- "A byte an engine pushes reaches the host once, in order": E8 and K8
  (stored, or dropped with rx_drop), O1 (a drop is flagged), F1 to F3, K3,
  K5, K6 (the host removes exactly the byte it was shown), P3 (it reads
  that byte on MISO).
- "A byte crosses a link once": L1 to L5 with K2, K3 and the FIFO proof.
- "An engine never gets stuck": D1 to D4 (a running engine gets ticks), E3
  to E7 (every tick makes progress or waits for one of five outside
  conditions), E14 (a CRCB is done after eight ticks), E13 (a WAIT with
  LIMIT stops waiting by itself), R2 with E2 (the host can always stop it or
  restart it).
- "An engine executes the word the host loaded at its PC": P1 to P4 (PTR is
  where the host put it), M2 (the word of the frame is written there, and
  nothing else ever writes), M5 (not while the engine runs), E12, M4 and M6
  (the macro is asked for the word at PC in time), M7 (that word is the
  instruction). The link that is missing here, that a macro gives back at
  an address what was last written there, is in ../model for IHP's
  simulation model of the macro.
- "A byte that goes into the frame memory comes out once, in order": F8 (the
  host knows whether its PUT was written), F2 and F10 (each byte is written
  once, at WP, and WP moves on), F4 and F9 (the byte at RP is read and put
  into the head), F5, F8 and K13 (a taker gets the head byte, once), F11 (RP
  moves on), K10 to K12 (no byte lost or doubled at the FIFOs), P3 (the host
  reads it on MISO). It holds as long as the writing of a byte does not make
  WP equal to RP, which F3 narrows down to the two cases of "A write while a
  loop plays". That the macro gives back at an address what was last written
  there is in ../model.
- "The host reads back the word that is in the memory": M3 (the macro reads
  at PTR), B1 to B3 (its output reaches the register and stays), B4 and P3
  (the reply of a later PEEK frame is that register).

Each sentence is a chain of separately proven links. The chains are
reasoning written here; no single run of the tool proves a whole chain. The
proofs of fifo8 and engine leave every input free, so they hold inside the
chip whatever the chip does to them. That of the line unit leaves all free
but for the one promise on SEND, which X2 proves of the chip. The proof of
the host port leaves status and rx_head free in the same way.

## Checks that the proofs are not empty

A proof that passes says nothing if its properties are too weak to notice a
fault. Three checks:

**Broken designs** (`make broken`: mutate.py with the lists in
mutants_*.py). Each proof is run again on copies of the RTL with one
deliberate fault each. "Caught" means the proof no longer passes.

| Set | Real faults | Caught | Edits that change nothing | Pass, as they must |
|---|---|---|---|---|
| fifo8 | 16 | 16 | 1 (the same full flag written another way) | 1 |
| engine | 153 | 153 | 4 (three of MOV, see the note below; one of RECV) | 4 |
| line unit | 104 | 104 | 9 (see "What the proofs turned up") | 9 |
| chip | 187 | 187 | 2 (the byte of an empty head, which shows nowhere; the strobe of engines 1 to 3, see below) | 2 |
| host port | 46 | 46 | 1 (an edge that cannot come in that clock) | 1 |

Of the engine's 153, 36 are faults of the CRC instruction, 16 of the far
jump and the last word, 8 of `fetch`, 24 of the limit of a WAIT and 42 of
the line unit's three instructions. The 24 are the bit the limit is read
from, when it runs out, what X does in the stall, in the delay in front of
it and at the look that completes, and a limit on a PULL or a PUSH; with E13
taken out, E3 to E6, E8, E10 and E12 still caught each of them on the RTL
before the line unit. The 42 are when RECV and SEND stall, what RECV takes
and where it goes, the order and number of a CRCB's bits, what a stall, a
CLR, a reset and another instruction do to that number, and the strobes to
the unit. Of the 113 broken line units, 55 are the unit faults of the unit's
own test pack, made anew on this RTL from their descriptions, and 51 more
are of the same kind. The other seven, and two of the 55, change nothing
that can come or show. Of the chip's 187, 32 are faults at the program
macros' pins, in PTR, in the read-back register and in FALLBACK, 94 are
faults of the frame memory (what is written and where, when it reads ahead,
how the pointers move, BEGIN, END and ROUTE, reset, and what the host and
the FIFOs see of it), and 30 are faults of how the line unit is joined to
the chip: its two registers, its inputs, which engine it serves, and the
pads. Thirteen older entries edit lines that the line unit changed, and were
written again for the new text with the same fault; the one that used the
reserved opcode 11, which is RECV now, uses 14. 21 of the host port's are
faults in the reply of a MEM frame and its two accept flags. The lists of
fifo8 and of the host port were not run again for the line unit, which
changes neither file, neither proof and neither list.
Most broken host ports already fail at a helper. For the 18 host ports of
the chip before the read-back, a search from reset (not kept here) also
gave a run for each in which one of P1 to P7 is false, so the claims
themselves notice every one of those. The 7 that came with the read-back
and the 21 of the MEM frame were not searched in that way.

This check found two weaknesses, in the proofs and not in the RTL. The first
set of chip properties passed a host port that took `eng` from the wrong
frame bits. The accept flags stayed consistent, only for the wrong engine.
Properties G1 to G4 were added for that and catch it. And the first set for
the frame memory passed a chip that decided on a PUT one clock after the
reply was loaded (x22), because nothing tied accept_put to the FULL bit that
the host had read. F8 for a PUT and I6 were added for that.

**Reachability** (`make cover`). The tool searches from reset for an input
sequence that reaches each situation the properties talk about. All 89 are
reached:

- fifo8, 5: full; full again after 20 pops (the pointers have wrapped);
  push and pop in one clock on a full FIFO; the same in mid-fill after 18
  pops; empty after 33 pops (two laps).
- engine, 21: a stall that resolves; 15 ticks of delay; a taken `X--` jump;
  a drop; an 8-bit OUT of 0xA5 to pins 12 and up; PC going from word 63 to
  word 0 with LAST 63; a CRC step that xors CAN's polynomial into a register
  of 0x7FFF; a MOV that reads the second byte of a CRC register of 0xB001; a
  far jump taken on `X--` from word 3 to word 200; PC running on above LAST
  from word 255 to word 0; a CRC step with Ethernet's polynomial from a
  register of all ones; a SWAP of the halves of 0xDEBB20E3; a JMP not taken
  at word LAST 40 that is followed by word 0; a WAIT with LIMIT that stalls
  3 ticks from X = 3 and completes at the fourth look with its input still
  at the wrong level, X at 0 and its delay of 2 loaded; one that stalls 2
  ticks from X = 7 and completes when its input comes, with 5 left in X; a
  RECV with a byte and an end both waiting that takes the byte; a RECV that
  takes an end at word LAST 40 and goes to word 200; a SEND that stalled and
  completes; a whole CRCB that takes the byte 0x80 into 0xFFFF with USB's
  CRC16 and gives 0xE0BE; a CRCB cut off after five bits, with the bit
  number 0 after the next instruction; one that is held up by a stall after
  five bits and goes on with its sixth.
- chip, 33: a host PUSH accepted; a host PUSH refused; a host POP accepted
  with the byte 0xA5 in the reply; a host POP refused; a byte crossing a
  link; a dropped byte; a tick with CLKDIV 7; a PULL that pops a byte; a
  link move in the clock of the source engine's CLR; the word 0xC0DE
  arriving in the read-back register; engine 0 executing with FALLBACK set;
  a PROG frame and a PEEK frame sent to a running engine; and of the frame
  memory (V14 to V26) a PUT accepted and one refused; a GET accepted with
  the byte 0xA5 in the reply and one refused; a byte recorded; a byte fed; a
  byte written at the edge of a WP write and one taken at the edge of an RP
  write; the loop of REPEAT going back to BEGIN; the byte 0xC3 arriving in
  the head; a read that waits for a write; RECORD waiting because the memory
  is full; a PC frame to engine 2 with its PC at 0x44. And the three cases
  of F3 (V27 to V29): a byte written at the very edge at which the byte at
  END is taken with BEGIN at WP + 1; a byte that RECORD writes at the
  command edge of an RP write of WP + 1, with REPEAT off and the memory not
  empty; and a PUT written to a full memory. The last takes four frames from
  reset, one more than the search goes, and has a search of its own
  (`chip.sby corner`, 17 minutes). And of the line unit (V30 to V33): both
  its registers written; the unit driving its pads while their direction
  registers say input; engine 0 taking the byte 0xA5 that the unit received;
  engine 0's own OUT writing pin 9 while the unit sends.
- line unit, 21: the byte 0xA5 received at four clocks a bit, after three 0
  bits and a 1; a byte that arrives while one still waits, and one that
  arrives at the very edge of a RECV; an end set and taken at one edge; a
  stuffed 0 dropped; a seventh 1 that ends the packet; both lines low after
  three bits of a byte; both lines low before a packet; a line that falls
  and sets a phase that was not 0; a look with both lines high; the start at
  low speed; a bit stuffed inside a byte and one after the last bit of a
  packet; the held byte following the one before; the end of a packet; the
  pads given back; a SEND at the edge at which a packet ends; ON set to 0
  while the unit sends; a line that falls at the edge of the start; a bit
  ended by the ninth bit of the sum; a look with MOD 0.
- host port, 9: a whole frame with a given command and reply, one SCK rise
  sampled late and one on time; the first bit of a second frame after a
  command; a 26th SCK rise in one frame; a frame broken off after 23 bits;
  a whole PEEK frame whose reply is the read-back register and not the
  status (`host.sby peek`); a whole MEM frame with reg 0, 2, 3 and 7, each
  with its own reply (`host.sby put wp rp pc`).

The chip search holds CS and SCK to one fixed pattern, a 24-bit frame every
50 clocks, because with a free waveform it slowed to minutes per clock past
clock 90 and was stopped. MOSI, all other pins and what the memory macros
put out stay free. This narrowing (`F_GUIDE` in props/chip_props.vh) is compiled into
the `cover`, `limit` and `corner` searches only. The proofs do not have it:
`chip.sby prove` leaves SCK and CS free. A situation the narrowed search
reaches is a real run of the chip; the narrowing could only make it miss
one. The searches on the host port are narrowed in the same way (`SEARCH`
and `ONE_FRAME` in host_pins.v): the host moves SCK as soon as the rules
allow it.

**Second proof engine** (`make pdr`). The FIFO, engine and line unit proofs
pass again with ABC's PDR algorithm, which shares nothing with Yices (about
11 minutes for the FIFO, 4 for the engine and 2 seconds for the unit). The
same for the chip did not finish in 40 minutes and was stopped: no result
either way. That was the chip before the macros, and it was not tried again.
The chip proof stands on the Yices run and the 187 broken chips.

## What the proofs turned up

None of these is a fault in the RTL, and none needed a change to src/.

- **A sentence of the spec about the frame memory was not true.** It said
  "Nothing is ever written to a full memory". The proof of that failed, and
  the RTL and mockingbird/model.py agree in what they do there. With
  REPEAT = 1 and BEGIN = WP + 1 the take of the byte at END puts RP at
  WP + 1, and the memory is full. A byte that RECORD or a PUT writes at that
  very edge, and a PUT whose reply said FULL = 0 before it, are written all
  the same, and WP can then be equal to RP: the memory counts as empty with
  the bytes still in it. docs/isa-v1.md now says "RECORD never writes to a
  full memory; a PUT can" and has the point "A write while a loop plays",
  with what a host does to stay clear of it. F3 holds the chip to that text.
- **That new text had a sentence that was not true either.** It ended "in
  no other case does the writing of a byte make WP equal to RP". A review of
  these proofs found a second case, which needs no REPEAT: RECORD writes a
  byte at the command edge of an RP write whose value is WP + 1, so WP moves
  on to the value the host gave RP. The statement had not looked at an edge
  with a pointer write, and did not say so. It looks at them now, the proof
  stops at this case when it is not named, and the spec names it.
- **Two rules for the host that the spec left out.** SCK has to be low for
  2 clocks before CS falls, and must not rise together with CS. The proof
  of the host port did not close without them, and `make rules` shows what
  happens. Every ordinary mode 0 host keeps both. They are now in
  docs/isa-v1.md, "Rules for the host's pins", with a tighter form of a
  third, how long MOSI has to hold.
- **A link in the clock of the source engine's CLR.** The link's decision
  does not look at CLR (L1). In the clock of the source engine's CLR the
  head byte of its RX FIFO still crosses into the destination's TX FIFO
  while the rest is emptied; it is delivered once. The spec did not say so
  when the proofs were first run; docs/isa-v1.md now does ("The source side
  is different"). `sby -f chip.sby cover` reaches it
  (V9_link_in_source_clr).
- **CLKDIV lowered on a running engine**, the limit documented on
  12-20-2026 (docs/decisions.md). D3 and D4 put exact numbers on it: with
  no CLKDIV write on a running engine the period is exact; in every other
  case the next tick comes within 65,536 clocks, 1.31 ms at 50 MHz. It is a
  late tick, never a hang. Asked for an example, the tool finds the
  documented case by itself (`sby -f chip.sby limit`).
- **The FIFO's "ignore" rules are never used in the chip.** fifo8 ignores a
  push while full and a pop while empty. K2 and K3 show that in the whole
  chip neither ever happens: the host is refused by the accept flags first,
  and the engine and the links check the flags first. The only ways a byte
  is discarded are the documented ones: a non-blocking PUSH on a full RX
  FIFO, which always sets RX_OVF (O1), and a CLR or a reset.
- **A PROG frame whose command comes in a reset clock still writes its
  word,** as docs/isa-v1.md says ("Program memory is not reset"). The macro
  has no reset, and the write does not look at rst_n (M2). The word goes to the address PTR had, and PTR is 0 after that clock
  (P1). The chip before the macros did the same with its flip-flops. A PEEK
  in a reset clock reads, and the read-back register stays 0 (B1).
- **Two guards in the engine's MOV make each other redundant.** `mov_ok`
  keeps destinations 4 to 7 out, and the `case (dst)` under it has no
  branch for them either. An edit to either one alone changes nothing,
  which is why three of the engine's broken designs pass.
- **The line unit clears registers that nobody can read.** In reset and at
  ON = 0 it sets BYTE, HOLD, its two levels, the bits of a byte not yet
  complete, and what the sender keeps of a packet to 0. The section gives
  them no value then, and no port shows them: a unit that leaves them alone
  passes the proof. These are seven of the nine broken units that pass, n01
  to n07 in mutants_line.py.
- **A SEND while the unit holds a byte would be lost** if it came at the
  edge of a start, or at the edge at which the held byte is taken. It cannot
  come: SEND stalls while HELD is 1 (E15). The other two broken units that
  pass, u23 and u24, differ from the unit only there, and the task `open`
  shows that the promise is needed.
- **A RECV of engine 1, 2 or 3 cannot take the unit's byte,** even on a chip
  that wires their strobes to the unit: their WAITS input is 0 (X2), and an
  engine takes a byte only while it is 1 (E15). That is the broken chip z16,
  the same circuit by these two statements.
- **One of RECV changes nothing either,** k39 in the engine's list: where an
  instruction completes, a RECV with WAITS = 1 is always one that takes the
  byte, so asking for WAITS or for the strobe is the same.

## What the proofs rely on

1. **The first clock is a reset clock** (rst_n low at one rising edge).
   In the proofs of the FIFO, the engine and the chip this is the only
   `assume`. After that rst_n is free, so a reset at any later moment is
   covered. (props/chip_props.vh has three more under `F_GUIDE`, for the
   searches only, see above.) The proof of the line unit also assumes that a
   SEND never comes while HELD is 1, which the engine's and the chip's
   prove. The proof of the host port also assumes that the host keeps its
   timing rules. They are the block "the rules" of host_pins.v, a dozen
   lines.
2. **RTL, one clock, as Yosys reads the Verilog.** Nothing here is about
   timing or silicon, which the hardening run and the gate-level tests
   cover. For a netlist that has passed the proof in ../netlist, what is
   proven here holds as well, from its first reset on.
3. **The two-flop synchronizer is taken as ideal.** The pins are free, and
   the proof of the host port lets the first flop take a change one clock
   late. But a flip-flop that is still undecided after a whole clock is not
   something RTL can express.
4. **NENGINES = 4**, the value in src/project.v, for the chip proof.
5. **Registers without a reset start with any value** (FIFO bytes, engine
   0's copy of its first page). The tool tries all of them. This is
   stronger than simulation, not an assumption. The memory macros are not
   in these proofs at all: what they put out is free in every clock.
6. **The tools are trusted**: Yosys's reading of the Verilog and the
   solver. The broken designs and the second engine are the check on that.
7. **The reference queue, the second line unit and the properties are a
   reading of the spec.** A proof shows the RTL matches the properties, so a
   property that says the wrong thing proves the wrong thing. They are short
   enough to read: 81, 375, 370, 582 and 262 lines.

## What is not proven

- The pin register file (which engine wins a pin, out and oe), but for pins
  8 and 9 (X4), and the config registers other than CTRL, LINK, CLKDIV, PTR,
  FALLBACK, LINEDIV and LINECFG. These are proven against the Python model
  instead (../model), not against the spec.
- What a memory macro does with its pins. ../model proves that IHP's
  simulation models of the two macros are memories of 256 words and of
  4,096, and with them the whole way of a program word from the frame to the
  engine and of a byte through the frame memory. That the macro
  on the chip does what that model says is IHP's word, and the tests on the
  chip that comes back are the check.
- Engine 0's copy: here only that `instr` is the macro's output unless
  FALLBACK is set (M7) and when FALLBACK changes (Y1 to Y3). That the copy
  holds the words written below word 32, and that engine 0 then executes
  the copy's word at PC bits 4:0, is proven in ../model.
- Anything with NENGINES other than 4.
- That the line unit is enough for USB. The proof holds it to the section of
  docs/isa-v1.md, not to the USB standard: what signals it reads, how far
  out of place an edge may be, and how a packet is made from bytes is for
  the tests.
- A whole end-to-end sentence in one run (see above).

## Files

- fifo.sby, engine.sby, line.sby, chip.sby, host.sby: what SymbiYosys runs.
- fifo8_formal.v, engine_formal.v, line_formal.v, chip_formal.v: the
  wrappers. gen_chip.py writes chip_formal.v and the `expose` line of chip.sby.
- host_pins.v: the wrapper of the host port, with the synchronizer, the
  host's rules and the properties in one file.
- macro_any.v: what stands in for the two memory macros in the chip proof.
- props/fifo8_props.vh, props/engine_props.vh, props/line_props.vh,
  props/chip_props.vh: the properties, with the names used here.
- mutate.py, mutants_fifo.py, mutants_engine.py, mutants_line.py,
  mutants_chip.py, mutants_host.py: the broken designs.
- trace_summary.py: prints the host commands in a chip trace.
- install-tools.sh, Makefile: setup and the runs named above.

What the proofs do not cover rests on the tests. ../wrong-edits/ measures
those: 2,724 small wrong edits to src/, and how many of them a test catches.
