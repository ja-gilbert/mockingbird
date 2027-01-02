# The netlist of the chip is src/ in gates

What goes to the foundry is not src/ but what the hardening run makes of it.
Synthesis turns the Verilog into cells and rearranges the logic. Placement
and routing then add the clock tree, thousands of buffers and delay cells.
The gate-level job runs the chip's tests on the result, so it checks what
those tests touch. The proof in this folder compares the final netlist with
src/ for every input and every content of the registers.

Everything in this folder was written by Claude; docs/ai-use.md has the
record.

## Result

| Netlist | src/ | Flip-flops | AND gates in src/ | in the netlist | Result |
|---|---|---|---|---|---|
| run 52049223986 | main at 9e1dfc7, without the CRC instruction | 5,706 | 63,780 | 46,529 | equal |
| run 52228045531 | 576908e, with the CRC instruction | 5,834 | 68,127 | 47,442 | equal |
| run 52847391623 | isa/sram at 977b68f, with the four memory macros | 2,459 | 50,788 | 25,872 | equal, with the macros taken out of both |
| run 53224723889 | isa/pointers at 1711558, with the 8 KB frame memory | 2,532 | 52,830 | 27,913 | equal |
| run 53251769387 | isa/usb at 4ced751, with the USB line unit too | 2,631 | 56,557 | 25,681 | equal, with one register in another code |

The third row is the hardening run of 977b68f, proven by the netlist job
on GitHub (2026-12-30). The proof with macros was written and tried on a
scratch netlist that the same flow made of 977b68f on a cloud machine. It
has the same counts. The changed proof also passed again there on the
second row's netlist, which has no macro.

The last two rows are branches that are not on main yet. The fourth was proven
on a cloud machine, with the file of that run, and the last one by the netlist
job on GitHub, both on 2027-01-02. The last is the first layout in which
synthesis put a register in another code; see below. None of the five is the
chip that is submitted: that one comes from a later hardening run and needs its
own proof.

A proof takes a minute or two. From the first clock with rst_n low on, the
netlist does what src/ does, at every clock and for ever. That holds for
every fact about src/ that another proof or test shows (../formal, ../model,
test/), as far as it is not about time within a clock.

## How to run it

```
sudo apt-get install yosys                                            # brings the solver, yosys-abc
python verification/netlist/prove.py --run 52049223986                # a run of gds.yaml, fetched with gh
python verification/netlist/prove.py --submission FOLDER              # its artifact tt_submission, unpacked by hand
python verification/netlist/faults.py --submission FOLDER             # planted faults, see below
python verification/netlist/cases.py                                  # small chips, a few seconds
```

The workflow netlist.yaml does it too, always with src/ as it was at the
commit of the hardening run. On a pull request that changes this folder it
takes the newest run that ended well. Once it is on main it also does it after
every hardening run that ends well, and by hand for an earlier one.

## How it works

**Two graphs.** Yosys reads src/ on one side and the netlist with the PDK's
own Verilog models of the cells on the other. It turns the logic of each into
AND gates and inverters.

**Pairs.** Synthesis kept the names of most registers, so a flip-flop of
the netlist has the name of a register in src/. A few have none. Some are
second copies that synthesis made to share a load: the engine number in the
host port, and in the netlist of 977b68f five bits of engine 0's
PC. Others are flip-flops whose net got another name: there, the two high
bits of each engine's LAST. The program finds out by itself which register
such a flip-flop behaves like. It tries random contents until one register
is left, because registers that only hold their value in most clocks look
alike at first. Seven registers of src/ have no flip-flop, the low bits of
the host port's reply. They are always 0, and synthesis left them out.

**A register in another code.** Yosys takes some registers for state machines
and gives their states new numbers. The first one is tx_eop in the USB line unit
(src/usb_line.v on isa/usb). It has two bits and four states, and the netlist
has four flip-flops for it, of which one is 1 (0 is 0001, 1 is 0100, 2 is 0010,
3 is 1000). None of the four behaves like a bit of tx_eop.

The program looks for such a register only when a flip-flop behaves like no
register of src/, so a netlist without one is proven as before. It knows the
register by a flip-flop whose name has a bit number that src/ does not have,
here tx_eop[2]. Copies of these flip-flops that synthesis made belong to the
code too. One clock with rst_n low shows the code of the reset state. From there
it goes on: where src/ goes from a state whose code is known, the flip-flops go
too, and that is the next code. Each of the flip-flops then has a partner in
src/ that is no register but a function of one, such as "tx_eop holds 2". The
step and the reset are proven with that function as with a register. So the
codes need no trust, and Yosys's log is not needed for them: a wrong code makes
the proof fail, and from the first reset on no other content of the four can
occur. The codes that it finds here are those in the log of the synthesis.

Some netlists are refused though they may be right. That is so when src/ never
enters one of the states from the reset, because nothing shows its code; when
the new code has no more bits than the register, because then the names mislead;
when a flip-flop of the code has lost its name; and when the register has no
reset value.

**The step.** Suppose that every pair holds the same value now, and that the
seven registers hold 0. The solver ABC proves that then all outputs are the
same, and that after the next clock edge every pair again holds the same
value and the seven are 0. It does so for all values at once. A name that is
wrong would make this fail; it cannot make it pass.

**The reset.** One clock with rst_n low gives both sides of a pair the same
value, whatever they held before. This is where the step starts. The bytes
in the FIFOs and engine 0's copy of its first page have no reset, and
before the macros the program memories had none. A netlist that wakes up
with some content in them is like an RTL that woke up with the same.

**The macros.** A memory macro is a black box on both sides: src/ only
declares it (src/sram_bb.v), and the netlist only names it. Yosys takes the
four out of both. What a macro puts out becomes an input with the same name
on both sides, and each signal at one of its input pins becomes an output.
So the step proves, with the chip's own outputs, that the netlist puts the
same value on every pin of every macro as src/ does, in every clock: the
address, the word, write and read enable, the mask, the self-test pins and
the clock pin, which is the chip's clock. Two macros that get the same at
their pins in every clock put out the same, if they held the same when the
chip woke up; what a macro holds then is, as for the FIFO bytes, something
the RTL's macro can hold too. In the reset clock the two sides get macro
outputs of their own, so a reset value cannot lean on what a macro puts out.
A macro that is missing, or one too many, gives other pins on the two sides
and stops the proof.

**The clock.** Every flip-flop has to hang on the input clk, through buffers
only, and none may have a reset of its own that is ever active.

**No loose ends.** A net of the netlist that has no driver, or two of them, is
an error, and so is a loop of gates. A bit that src/ leaves undefined gets a
free input of its own, so the result holds for any value of it. One thing is
left out: a read past the end of an array is undefined too, but Yosys drops the
address bits that the array has no use for, so this proof would not notice it.
src/ has no such read: no address that it computes can leave its array, in any
state (4165e21, `python verification/wrong-edits/run_edits.py --equal NONE`).

## Planted faults

faults.py makes one random edit to a copy of the netlist and runs the proof
on it: a cell with the same pins and another function, an input on another
net, two inputs of a multiplexer swapped, two flip-flops that take each
other's value, another clock, a reset, a gate with an input connected to
nothing, a second driver on a net, a cell that is gone. All 52 were noticed,
in the netlist of run 52049223986.

With macros there are four more kinds: an input pin of a macro on another
net, two bits of its address or of its data swapped, two of its output bits
swapped (in one macro, or the same bit of two macros), and its clock pin or
its self-test clock pin on another net. All 68 faults of a run on the
scratch netlist of 977b68f were noticed, 16 of them at the macros.

With a register in another code there are four more: the flip-flops of two
states take each other's value, one gate reads one state for another, the
flip-flop of a state is stuck at 0 or 1, and one state turns on the flip-flop of
another too. The program also gives the proof wrong codes for the good netlist:
the codes of two states swapped, and one bit of one code inverted. In the
netlist of 4ced751 all 84 faults were noticed, 16 of them at the four flip-flops
of tx_eop, and all 22 wrong codes.

cases.py has the other half of the question: is a right netlist proven? It holds
small chips for which the answer is known, and wrong versions of them. Most came
from a review that found right netlists refused. All 17 answers are right. The
netlist job runs it first.

Two more trials used netlists that Yosys alone made from a changed copy of
src/usb_line.v. One copy skips the second state of the end of a packet, one the
first, and the proof against the real src/ failed for both. A copy in which only
the numbers of two states were exchanged is the same machine, and it passed.

Before any fault the program now proves the netlist as it is. Without that it
would have called every fault noticed in a netlist that cannot be proven at all.

The last three of the first kinds came after a review by a second Claude
session. The first version of the proof took an input connected to nothing for
0, and so did not see a new OR gate with such an input behind another gate.

## What it does not say

- **Anything about time.** That a signal arrives before the next clock edge
  is the timing report's business.
- **That the layout is the netlist.** The hardening run compares the two
  itself (LVS).
- **Anything before the first reset.**
- **What a macro does.** The proof is about what the chip puts on its pins
  and takes from it, not about the memory inside. ../model has IHP's
  simulation model of it.
- **That the cells do what their models say.** It takes the PDK's word for
  it. The model of the flip-flop is written out in prove.py, because Yosys
  cannot read the PDK's. The two agree in a simulation with 20,000 random
  changes at their inputs.
- **That Yosys reads the Verilog right.** The hardening run uses Yosys too,
  another version of it. A misreading that both share would not show here.
  The gate-level tests are the check for that: they were written against
  src/ as Icarus Verilog reads it.

## Files

- prove.py: the proof.
- faults.py: the planted faults.
- cases.py: small chips, right and wrong, for which the answer is known.
