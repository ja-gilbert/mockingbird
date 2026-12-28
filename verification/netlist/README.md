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
| a trial layout, not made by GitHub | 576908e, with the CRC instruction | 5,834 | 68,127 | 47,442 | equal |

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
```

The workflow netlist.yaml does it too, always with src/ as it was at the
commit of the hardening run. On a pull request that changes this folder it
takes the newest run that ended well. Once it is on main it also does it after
every hardening run that ends well, and by hand for an earlier one.

## How it works

**Two graphs.** Yosys reads src/ on one side and the netlist with the PDK's
own Verilog models of the cells on the other. It turns the logic of each into
AND gates and inverters.

**Pairs.** Synthesis kept the names of the registers, so each flip-flop of
the netlist has the name of a register in src/. Two have none. They are
second copies of the engine number in the host port, made to share the load,
and the program finds out by itself which register they copy. Seven
registers of src/ have no flip-flop, the low bits of the host port's reply.
They are always 0, and synthesis left them out.

**The step.** Suppose that every pair holds the same value now, and that the
seven registers hold 0. The solver ABC proves that then all outputs are the
same, and that after the next clock edge every pair again holds the same
value and the seven are 0. It does so for all values at once. A name that is
wrong would make this fail; it cannot make it pass.

**The reset.** One clock with rst_n low gives both sides of a pair the same
value, whatever they held before. This is where the step starts. The program
memories and the bytes in the FIFOs have no reset. A netlist that wakes up
with some content in them is like an RTL that woke up with the same.

**The clock.** Every flip-flop has to hang on the input clk, through buffers
only, and none may have a reset of its own that is ever active.

**No loose ends.** A net of the netlist that has no driver, or two of them, is
an error, and so is a loop of gates. A bit that src/ leaves undefined gets a
free input of its own, so the result holds for any value of it.

## Planted faults

faults.py makes one random edit to a copy of the netlist and runs the proof
on it: a cell with the same pins and another function, an input on another
net, two inputs of a multiplexer swapped, two flip-flops that take each
other's value, another clock, a reset, a gate with an input connected to
nothing, a second driver on a net, a cell that is gone. All 52 were noticed,
in the netlist of run 52049223986.

The last three kinds came after a review by a second Claude session. The first
version of the proof took an input connected to nothing for 0, and so did not
see a new OR gate with such an input behind another gate.

## What it does not say

- **Anything about time.** That a signal arrives before the next clock edge
  is the timing report's business.
- **That the layout is the netlist.** The hardening run compares the two
  itself (LVS).
- **Anything before the first reset.**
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
