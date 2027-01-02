# The finished GDS file is the netlist, and so src/ in gates

The GDS file is the drawing that goes to the foundry. The hardening run has a
step called LVS that compares layout and netlist, but in our runs that step
reads the routed design and the cells' outlines before the GDS is written
(LibreLane's setting MAGIC_EXT_USE_GDS is false). Nothing in the run reads the
GDS back. The flow also writes the GDS twice, with Magic and with KLayout, and
Tiny Tapeout's settings switch its comparison of the two off to save time. This
folder does both on the files that every run keeps. Nothing in the hardening run
changes.

Everything in this folder was written by Claude; docs/ai-use.md has the record.

## Result

| Hardening run | src/ | Cells in the GDS | Wired cells compared | Result |
|---|---|---|---|---|
| 53060806218 | 14aba39, main with the limit of a WAIT | 95,270 | 79,993 | the GDS is the netlist, and src/ in gates |
| 52904968403 | 4165e21, main before that | 95,542 | 80,290 | the same |
| 53224723889 | 1711558, the branch with the 8 KB frame memory | 74,299 | 58,310 | the same |

The first was read by the workflow on GitHub, the other two on a cloud machine,
on January 2, 2027. None of them is the chip that is submitted: that one comes
from a later hardening run, and this page says nothing about it until its line
is in the table. The workflow read_gds.yaml reads each new run and writes the
result into its summary.

## How to run it

```
sudo apt-get install yosys
python verification/gds/read_gds.py --run 52904968403 --src FOLDER/src    # a run of gds.yaml, fetched with gh
python verification/gds/read_gds.py --folder FOLDER --src FOLDER/src      # its artifacts GDS_logs and tt_submission
python verification/gds/faults.py --run 52904968403 --src FOLDER/src      # planted faults, see below
```

`--src` is src/ at the commit of that run; without it the checkout's own src/ is
taken. It needs docker, and takes KLayout from the LibreLane image that the run
names. About five minutes, and about five more for each fault. The workflow does
it after every hardening run that ends well, with the right src/, and by hand
for an earlier one.

## What it checks

1. **Files.** The submitted GDS and netlist are the run's own, byte for byte.
   The netlist with supply pins has the same cells and wires as the one without.
   Every supply pin that the kit gives a cell or a macro is on its supply there.
2. **Shapes.** KLayout's GDS (the one that is submitted), Magic's GDS and the
   submitted OASIS file cover the same area on every layer. A difference of one
   unit, a nanometre, counts.
3. **Macros.** Each memory macro in the GDS has the shapes of the GDS file in
   IHP's kit, on every layer, and its labels in the same places. Step 5 knows
   the macro's pins by those labels.
4. **Cells.** The GDS places as many cells of each kind as the netlist names,
   fill cells too. Its labels are the chip's pins.
5. **Circuit.** IHP's own LVS rules for KLayout find the transistors and the
   wires in the GDS. The transistors inside each kind of standard cell have to
   be those of the kit's circuit of that cell; KLayout compares them. Then the
   wiring between the cells has to be the netlist's, see below. And every supply
   pin that the kit gives a cell or a macro has to be on VPWR or VGND in the
   GDS. That part does not ask the netlist, because OpenROAD's netlist does not
   name a pin that hangs on nothing.
6. **Proof.** The signals found in step 5 are written out as Verilog and go to
   prove.py in ../netlist, which proves them equal to src/. It takes every cell
   as powered; step 5 has to show that. For the signals the run's netlist is no
   part of the statement. It gives names, which prove.py takes for hints, and it
   tells IHP's rules which cells to look for. Three kinds of name do count: the
   chip's pins, which come from the labels in the GDS, the macros' pins, which
   come from the labels that step 3 compares, and the macros themselves, which
   get their names from the comparison in step 5.

**Why step 5 compares the wiring itself.** KLayout compares two circuits by
pairing what looks alike. With the macros as boxes that is not enough: it called
two chips the same in a trial where two address wires of one macro were swapped,
and again with two output wires of a macro swapped. So read_gds.py does this
part on its own (`same_wiring`). It starts from the labelled pins and gives two
nets the same name if no other net is connected in the same way. Then both chips
have to be the same list of cells, name for name. A wrong guess makes that fail;
it cannot make it pass. It notices both swaps. A cell's pin that nothing is
connected to, on both sides, is left out: IHP's rules do not report a pin that
is open wherever its cell stands. KLayout's verdict is still asked for and has
to be good too. ../../tests/test_gds_wiring.py compares this function with the
truth on a small chip, where every way to pair the wires can be tried.

IHP's rules would also compare the inside of the macros. In a trial that had not
ended after eight minutes, and the kit's circuit of the macro names some parts
differently from the rules. So a macro is a box with named pins here, and step 3
stands for its inside.

## Planted faults

faults.py makes each fault in a copy of the GDS and asks steps 2 to 6 again.
Step 2 sees any change of a shape, because it has an unharmed second file to
compare with. A fault of the flow could be in both files. So the other steps are
listed on their own.

| Fault | 3 macros | 4 cells | 5 circuit | 6 proof |
|---|---|---|---|---|
| A signal's via between Metal2 and Metal3 is gone | | | noticed | noticed |
| A piece of Metal3 joins two signals side by side | | | noticed | noticed |
| The labels of two chip pins have changed places | | | noticed | noticed |
| One transistor in the cell nand2_1 is gone | | | noticed | |
| The power wires over the pins VDDARRAY! of the macros are gone, and the netlist does not name these pins | | | noticed | |
| A piece of Metal1 inside the memory macro is gone | noticed | | not asked | not asked |
| Two labels of address pins inside the memory macro have changed places | noticed | | not asked | not asked |

All seven were noticed like this in the GDS of run 52904968403. The proof does
not see the missing transistor because it takes a cell for what its name says,
nor the missing supply. The workflow plants the faults again when this folder
changes.

The faults of the supply and of the labels in a macro came from a review by a
second Claude session. The first version passed a chip whose memories had no
supply for their bits, if the netlist left those pins out too.

## What it does not show

- **The inside of a memory macro** is the kit's drawing. That the drawing is a
  working memory is IHP's word.
- **Wells and substrate.** Whether every well is tied to its supply is not
  compared: the rules' tap devices are switched off here.
- **Fill cells** without a transistor are counted in step 4 and not looked at in
  step 5: nothing in them can be wired wrongly but their supply rails.
- **One via less among several.** Supply wires meet through many vias side by
  side. If one of them is missing the circuit is still the same.
- **Anything about time or voltage.** A wire that is connected counts, however
  long or thin it is. The timing report and ../layout have their own part.
- **The design rules.** That is the precheck.
- **Where the pins are.** That a pin lies where the shuttle's frame expects it
  is the precheck's business too.
- **What happens after us.** The shuttle puts the chip into its frame and the
  foundry adds fill. Neither is in this file.
- **That IHP's rules and KLayout read the layers right.** Magic's GDS does not
  help there: Magic writes shapes and is not asked for the circuit.
- **What ../netlist/README.md lists** for the proof, such as the time before the
  first reset and the cells' models.

## Files

| File | What it is |
|---|---|
| read_gds.py | The check: fetches the run's files, runs the six steps, prints the result |
| inside.py | The part that needs KLayout; runs in the LibreLane image, and plants the faults |
| faults.py | Plants each fault and asks which steps notice it |
