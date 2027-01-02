# The Python model and the RTL are the same machine

The 1,900 Python tests run programs on mockingbird/model.py and not on the
RTL. That is only worth something if the model does what src/ does. Until
now the random test showed it (test/test_random.py): it runs both side by
side and compares them, on the programs it happens to draw. The proof in
this folder shows it for every program, every input and every host command,
at every clock, with no limit on time and with one exception, which is
under Result.

Everything in this folder was written by Claude; docs/ai-use.md has the
record. Neither src/ nor the model was changed for it: the proof reads both
as they are.

## Result

Take the chip, with its four engines, and a `model.Chip(4)`. If both have
the same contents before a clock edge, they have the same contents after
it. One clock of reset gives both the same contents, whatever the registers
held before. So from the first reset on they do not differ.

The exception is a host that lowers CLKDIV while the engine runs. That can
leave the tick divider behind its new end. The chip's divider then counts to
65,535 and starts again at 0, which docs/isa-v1.md documents as a limit of
the chip. The model leaves this out: its divider counts on. So the two are
the same up to that clock and not after it. Nothing else leads there: a
divider stays in its period as long as nobody lowers CLKDIV while the engine
runs (part `always`).

"Contents" is every register of every engine (PC, X, Y, ISR, OSR, CRC, the
delay counter, the bit number of a CRCB, STALLED), RX_OVF, the divider, all
config registers of both banks, the four program memories with what each
macro puts out, engine 0's copy of its first page, the read-back register,
the bytes in all eight FIFOs, the pin levels and directions, the input
synchronizer, the frame memory: its 8,192 bytes, WP, RP, BEGIN, END, ROUTE,
the head and a read that is under way; and the line unit for USB: LINEDIV,
LINECFG, the bit clock, the receiver and the sender.

The program memories and the frame memory are macros, and src/ has no
Verilog of a macro. The proof takes IHP's simulation models of the two kinds
(test/sram_model, the files the chip's tests run with) and proves that they
are memories of 256 words and of 4,096 with one port (part `macro`).
Everything here about a program word or a byte of the frame memory is
therefore true of a chip whose macros do what IHP's models do.

One thing of the frame memory is outside the claim: the clock in which its
macro reads, as long as the head gets the right byte at the right edge. The
model has no macro to compare it with. ../formal states when the macro reads
(F4). Two things of the model's line unit are outside it too: `events`, a
list of names for tests and traces, and the oldest of the eight received
bits that the model keeps, where the RTL keeps seven. The model never reads
that bit again, and the proof holds for either value of it.

| Part | What it shows | Cases |
|---|---|---|
| `numbers` | the unknown numbers used here calculate as Python does (a test on random values, not a proof) | 6,000 |
| `fifo` | src/fifo8.v does to its bytes what a Python deque of at most 16 does; the stand-ins for the model's lists do what a list does | 10 |
| `macro` | IHP's models of the two memory macros, with their self-test pins at 0, are lists of 256 words and of 4,096: a write stores the bits that the mask lets through at the address, a read puts the word at the address out after the edge, and the output stays until the next read | 6 |
| `wiring` | src/project.v connects each engine, each FIFO, each macro, the host port and the pins to the registers it should; engine 0 gets its copy's word at PC bits 4:0 when FALLBACK is set; the frame memory's macro has its self-test off and never writes and reads in one clock, and the host port gets its two pointers; the line unit has its two registers, inputs 8 and 9 and the strobes of engine 0 alone, only engine 0 sees its byte and its flags, and it has pads 8 and 9 while it sends | 7 |
| `reset` | one clock with rst_n low gives a new `Chip`, whatever was there; only the program memories, engine 0's copy and the bytes of the frame memory stay, and a byte that was due in the frame memory at that edge is written at the old WP. The line unit is a new one | 327 |
| `always` | what the other parts take for granted is true after a reset and stays true. With the macros: while an engine runs, its macro puts out the word at PC; and in the one clock in which a word read back is on its way, the host port neither gives a command nor loads a reply. With the frame memory: from a reply to the command of its frame an accepted PUT has no RECORD beside it and an accepted GET still has its byte. With the line unit: its counts never pass their ends | 2 |
| `clear` | CLR leaves the same engine, a byte of the line unit is taken only while one waits and given only while there is room, and the address an engine gives its memory is the PC of the next clock | 5 |
| `ticks` | the divider, the delay counter, STALLED and the bit number of a CRCB: an engine executes the same word on the same clocks, from the macro or from the copy | 60 |
| `instructions` | each instruction does the same, for all 4,096 pairs of opcode and arg, any delay field, any LAST and any registers, pins and FIFOs, whether it completes or stalls; a WAIT with LIMIT that stalls leaves X one less in both, and a CRCB takes the same bit at each of its ticks. RECV and SEND run twice, with a line unit as engine 0 has one and without one as engines 1 to 3, and leave the same for it | 40,592 |
| `line` | one clock edge of the line unit alone, src/usb_line.v against the model's: any registers, any LINEDIV, ON and LOW, any levels on the two lines, and any byte or end that a RECV takes or byte that a SEND gives at that edge | 16,168 |
| `commands` | each of the eight host commands does the same, PEEK, the second register bank and the eight MEM frames among them, for every engine, register and value: a PUT and a GET as the reply said, the pointer writes, BEGIN, END and ROUTE. No other command changes anything of the frame memory. LINEDIV and LINECFG change by a write to engine 0 alone, and at that edge the line unit still uses the old value | 539 |
| `links` | the links between engines move the same bytes, for every setting of LINK and every fill of the FIFOs | 11,305 |
| `clock` | one clock of the whole chip: pins, synchronizer, FIFOs, links and the line unit together, with the frame memory in its place among them | 2,626 |
| `frame` | one clock of the frame memory: RECORD, FEED and reading ahead, for every pair of engines that they can name, and for each of them off | 4,832 |
| `status` | the status byte, and the reply and accept flags that the host port loads; the reply of a PEEK frame is the model's read-back register, and that of each MEM frame what `Memory.reply()` gives; RECORD and FEED close their FIFOs to the host in both | 12,716 |
| `apart` | four statements about the RTL alone, see "Two chips side by side" below: a PEEK to a running engine changes nothing; in fallback nothing depends on what engine 0's macro puts out but the read-back register; the read-back register reaches nothing but the reply of a PEEK frame; the reply register reaches nothing but MISO | 7 |
| `host` | the model's class `Host`, which most Python tests use: in every frame, of any length from the fastest that the spec allows to 2^24 clocks, it asks for the status byte and gives its command at the clocks at which the chip does. Its bytes go in and come out in order, however many wait | 16 |
| `chips` | a `Chip` with one, two or three engines, which most Python tests use, is one with four of which the others are never started; and `clock(n)` is n clocks. This takes as given that FEED names no engine that the smaller `Chip` lacks | 12,553 |

All parts pass on isa/usb at 5702304 (2027-01-01), the RTL with the line
unit (docs/isa-v1.md, "Line unit"). They passed before on isa/frame at
f646e0c (2026-12-31), with the frame memory, on isa/wait at 7faeb4d, with
the limit of a WAIT, on isa/sram at 977b68f (2026-12-30), with the program
memory in macros, and on isa/crc at 576908e (2026-12-28). No difference
between the model and src/ was found. A run takes about 14 minutes on the
four cores of GitHub's machine.

For the line unit the part `line` is new, and `wiring`, `reset`, `always`,
`clear`, `ticks`, `instructions`, `commands`, `clock`, `apart` and `chips`
take the unit or its three instructions in. What the parts said before they
still say.

A case is one path through the model's Python code with everything else
unknown, so one case stands for a very large number of runs. The case "a
PUSH into a full FIFO" covers every byte, every fill of the other FIFOs and
every value of every register.

## How to run it

```
sh verification/formal/install-tools.sh     # Yosys, as for the other proofs
pip install z3-solver                       # the solver, a Python package
python verification/model/prove.py          # the whole proof
python verification/model/prove.py --only clock
python verification/model/faults.py         # planted faults, see below
python verification/model/gaps.py           # every register in every case, see below
```

A part that fails prints the registers that differ and one set of values
for which they do.

## How it works

**The RTL as formulas.** Yosys reads the Verilog and writes, for one clock
edge, the next value of each register as a formula of the registers and
inputs (rtl.py).

**The model on unknown numbers.** The proof runs the methods of model.py
themselves, `Engine.clock()`, `Chip.clock()`, `host_cfg()` and the rest. In
place of a number, each register holds an object that stands for every value
it can have and writes down what Python does to it (symbolic.py). When the
code reaches an `if` that can go both ways, the method is run once for each
way. The result is again a formula for each register, one for each path.

**The comparison.** The solver z3 is asked for values that make the two
formulas differ. If it proves that there are none, the two are equal for
all values. This is the same step as in the proofs of verification/formal:
from any contents, not only those a test has reached.

**Everything a method could have done.** After a method has run, the proof
compares not only what the method is for but every field of every engine, so
a side effect is a difference too. A field that should play no part, such as
CLKDIV in an instruction, holds an object that stops the proof when the code
touches it.

**Taking the chip apart.** Four engines with 256 words each, eight FIFOs and
every instruction in one question would be too much for any solver. So the
chip is proven in parts. The part `clock`, for example, does not run
instructions. It lets each engine do anything an engine can do to the pins,
its FIFOs and the line unit, and `instructions`, `ticks` and `line` show
that the model's engine and unit and the RTL's do the same thing. Where a
part takes something for granted, another part proves it (`always`, `clear`,
`links`).

**What stands in for a deque.** The model keeps its FIFOs in Python deques
and a program and the bytes of the frame memory in lists. The proof gives it
three classes with unknown bytes and words in their place, and the part
`fifo` proves that these do what a deque and a list do. A 17th byte is an error, so the proof also shows that
the model never holds one.

**The macros.** Yosys reads IHP's models as a fourth and a fifth design
(rtl.py), and `macro` proves what each does at a clock edge. In every other
part the macro of a program memory is that: a list of 256 unknown words and
the word it puts out. One thing is left open on purpose. After a write IHP's data sheet does not say what the
output is, and its model keeps the old word. The parts about the chip take
the output after a write as unknown, so nothing proven here leans on it.
What they need instead is in `always`: an engine that runs has the word at
its PC in front of it, because the macro read at `fetch` at the last edge
and nothing wrote since.

The words of the frame memory's macro are too many, 4,096, to name each in a
formula. So they are one array of the solver, and `macro` shows in
three steps that IHP's model is that: for each of the 4,096 addresses the
word it finds is the word of that address; with any word in that place,
every word after the edge is the right one; and the array says the same of
any word. The model keeps bytes, two of them in a word of the macro. Here
too the output after a write is left open.

**Two chips side by side** (`apart`). Three sentences of the spec say that
something has no effect, and a fourth statement closes the argument. Each
is proven on the RTL alone, for one clock and
every content of the chip: two copies of the chip differ in one thing, and
the proof compares every register after the edge, every input of every
engine, FIFO and macro in that clock, and every output pin. The list of
what to compare comes from Yosys, so no register is left out by hand.

1. A PEEK command to an engine that runs, against no command at all:
   nothing differs. Its macro still reads at `fetch`, nothing is written,
   PTR and the read-back register stay as they are. So a PEEK never changes
   what a running engine executes.
2. FALLBACK is set and engine 0's macro puts out one word or another:
   nothing differs but the read-back register after the edge, and that only
   in the clock in which the chip takes a word of engine 0's macro into it.
   That is the clock after a PEEK of engine 0 (`commands`). So in fallback
   nothing of engine 0, and nothing of the rest of the chip, depends on
   what its macro puts out. A dead macro can show only in a word the host
   reads back.
3. The read-back register holds one word or another: nothing differs but
   the register itself and the reply that the host port loads in a frame of
   command 5.
4. The host port's reply register holds one value or another: nothing
   differs but that register after the edge and MISO in that clock.

One clock is enough for "for ever". After statement 1 the two copies are
the same again in every register. After statements 2 and 3 they are not:
they can differ in the read-back register and in the reply register. But
3 and 4 say what a difference in these two can change in the next clock:
the same two registers and MISO, nothing else. So from then on the copies
differ at most there, in every later clock, and nothing outside the chip
shows it but MISO.

**The sender's state.** The model's line unit has a name for each state of
its sender. The RTL has a count of the bits still to go and a place in the
end of a packet. The proof translates one into the other, and `always` shows
that the translation is never in doubt: all eight bits are still to go only
before the first bit of a packet. One promise is needed here as in ../formal:
a SEND fills HOLD only while it is free. `instructions` and `clear` prove it
of the model and of the RTL.

## What one clock means

The model has no SPI pins: a host command is a method call. These five
rules say which calls stand for one clock edge of the chip. They are the
rules by which test/test_random.py keeps the two in step.

1. `Chip.clock()` makes the step.
2. A host command whose edge this is (docs/isa-v1.md, "Command") is called
   after that step. The host pushes only if its frame's status byte had
   TX_FULL = 0, and pops only if it had RX_VALID = 1. A MEM frame is
   `Memory.command()`, which is told for a PUT whether the reply's MSTAT had
   FULL = 0, and for a GET whether it had VALID = 1.
3. A CTRL write sets RUN and does CLR_OVF at its own edge, except that a
   byte dropped at that very edge keeps RX_OVF set. Its CLR comes one edge
   later: that engine does not run in that step, and `clr()` follows. The
   model's `start()`, with which most tests begin, does both at once. For an
   engine that was stopped, that is the chip one clock after the command.
4. An edge with rst_n low gives a new `Chip` with the old program memories,
   the old copy of engine 0 and the old bytes of the frame memory. A PROG
   command whose edge this is still writes its word into them, and nothing
   else of it stays. A byte that the frame memory was to write at this edge,
   from an RX FIFO or from an accepted PUT, is still written at the old WP.
5. `Chip.peek()` has the word in the model's read-back register at once.
   The chip has it there one clock later, and in that clock it is what the
   macro puts out. No command comes and no reply is loaded in that clock
   (`always`), so no host can tell the two apart.

From the pins to such a command is the subject of another proof:
verification/formal/host.sby shows that a frame the host clocks in, at any
phase, gives exactly one command with the bits the host sent, and that the
host reads the reply this proof is about. A POP takes the byte that was in
the reply of its frame (`always`). The two proofs together say: a program and
a host that work in the model work in the RTL, as long as the host keeps the
rules for its pins (docs/isa-v1.md, the last section) and does not lower
CLKDIV on a running engine.

## Checks on the proof itself

**Planted faults** (faults.py). One fault at a time goes into a copy of the
model or of the RTL, and the parts that look at it run. One has to fail. A
fault that gives the RTL one more register counts as noticed without that:
prove.py does not start on a register it does not know, and no part runs.

| Set | Real faults | Noticed | Edits that change nothing | Pass, as they must |
|---|---|---|---|---|
| in model.py and isa.py | 332 | 332 | 4 | 4 |
| in src/engine.v | 153 | 153 | 4 | 4 |
| in src/project.v | 183 | 182 | 2 | 2 |
| in src/fifo8.v | 17 | 17 | 1 | 1 |
| in src/usb_line.v | 110 | 110 | 3 | 3 |

The faults of the RTL are the broken designs of verification/formal and ten
more. Of the model's, 127 entries are for the line unit and its three
instructions, one of them among the four that change nothing; 75 are for the
frame memory, two of them among those four; seven, and 24 of the engine's,
are for the limit of a WAIT. The one fault of src/project.v that is not
noticed is `r05_read_at_pointer_write`: the frame memory's macro starts a
read at the edge of a pointer write, and the read is dropped at that same
edge. No register and no pin differs, only the clock in which the macro
reads, which is outside this proof. The chip proof of ../formal catches it
(F4), and faults.py lists it with that reason. It is the other way round for
six broken line units (n01 to n06), which leave a register alone that a
reset or ON = 0 clears and that nobody can read then. ../formal has to pass
them. This proof compares register with field and notices them, so they
count as real here. The faults of src/host_port.v belong to host.sby and are
not in this table. Its reset is in this proof, though. On the RTL of
576908e, before the macros, twelve wrong edits delete or swap one of its
reset values. `make` in test/ catches the four that a host can see. The
other eight show only when test_random runs on its own
(verification/wrong-edits). The part `reset` noticed all twelve, in a second
each.

**Every register, every case** (gaps.py). A fault that nobody thinks of is
not in that list. So this program goes through both sides without
choosing. In the RTL it flips one bit of a register's next value, or of a
signal between two modules, in one case only (reset, CLR, a command, no
tick, a delay, an instruction, and so on). In the model it sets one field
to 0 or to all ones after a method has done its work. A part has to fail
each time. 2,106 of these changes are noticed. 91 are not and need not be,
such as the bytes of a FIFO that is empty; the program lists them with the
reason. Before the first change every part that can be given one runs with
nothing changed and has to pass (`--control` runs only these). A change
that makes the proof stop with an error counts as noticed only if the
proof raises that error on purpose, when a method touches what it has no
business with: 81 of the 2,106. Any other error is reported as wrong. The
program draws one bit for each register and case, takes one engine for
each register, four of the 256 program words of IHP's model, the first and
the last word of its larger one, and four words of engine 0's copy. Every
register of the line unit is taken in five cases: reset, ON = 0, sending,
a byte held, receiving. The place in the end of a packet is flipped only
while the unit sends, because it counts for nothing in an idle one. The
registers of the host port outside reset belong to host.sby and are left
out.

These checks and a review by a second Claude session found holes in earlier
versions of the proof, and none in the RTL or the model. In the first, no
part compared the tick divider in the one clock of a CLR. In the next, no
part compared an engine's registers after a host command, an instruction
always began with RX_OVF = 0, PUSH, POP and PROG came only with 0 in the bits
that name a config register, and a FIFO was taken to wake up with at most 16
bytes. In the last, an instruction could have changed the bytes in a FIFO
without a push or a pop. On the chip with macros gaps.py found two more: no
part said that the host port is given the read-back register, and the part
`clear` could not have seen a CLR write engine 0's copy. With the frame
memory faults.py found one: prove.py took the place of EN in ROUTE from
isa.py, so a wrong place there went unnoticed, because its jobs then never
looked at the RTL's own cases. The layout is now written out in prove.py.
Each of them is
closed, and a planted fault or a change of gaps.py stands for it now.

## What it does not say

- **That either of them is right.** Both could misread the spec in the same
  way. The engine proof of verification/formal is against the tables of the
  spec, and the decoders and outside models in the test suites are against
  the protocols.
- **Output bit 7**, which is the host port's MISO. The model has no host
  port; host.sby is about that pin.
- **Two Hosts at once.** Some Python tests give each of two engines a `Host`
  of its own. The chip has one host port, and it cannot carry two at full
  speed. The proof is about one.
- **Gates and timing.** The proof is about the RTL as Yosys reads it. That
  the netlist does the same is proven in ../netlist, and the hardening run
  and the gate-level tests cover the timing.
- **More than four engines.** It is for the four of src/project.v and fewer.
- **FEED to an engine that a smaller `Chip` lacks.** The chip fills that
  engine's TX FIFO, and a `Chip` with fewer engines feeds nothing. The part
  `chips` leaves this case out.
- **That a macro on the chip is IHP's model.** `macro` is about the
  Verilog that IHP gives for simulation. That the silicon does the same is
  IHP's word. If engine 0's macro does not, the copy and FALLBACK are there
  for that, and statement 2 of `apart` says what a broken macro can still
  reach then.
- **That its tools are right.** It trusts Yosys's reading of the Verilog, z3's
  "there are none", and two files of this folder that no proof covers: rtl.py,
  which turns Yosys's output into formulas, and symbolic.py, which lets Python
  calculate with unknown numbers. `numbers` tests symbolic.py on random values
  only. The planted faults are the check on all four.

## Files

- prove.py: the proof, one function for each part.
- symbolic.py: numbers with unknown values, and the paths of a function.
- rtl.py: from Verilog to formulas.
- faults.py: the planted faults.
- gaps.py: one register at a time, on both sides.
