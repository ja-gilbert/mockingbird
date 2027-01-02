# The power grid reaches the memory macros

The program memories are macros from the process kit, not standard cells. The
flow lays the chip's power stripes across them. OpenROAD's power report, the
step that says whether every shape of VPWR and VGND is connected, fails on
these macros for a reason that is not a fault of the layout, so
src/config.json switches it off (RUN_IRDROP_REPORT). The competition page
tells entrants with macros to look at exactly that report. This folder does
the check that the report would have done, on the layout of a hardening run,
and one more that the report does not do.

Everything in this folder was written by Claude; docs/ai-use.md has the
record.

## What it checks

1. **Why the report fails.** The macro's view for placement and routing (its
   LEF) marks rectangles on Metal4 as blocked. A power stripe that crosses
   such a rectangle is, for OpenROAD, shorted to the macro. strips.py looks
   into the macro's own cell in the final GDS and measures the metal inside
   each blocked rectangle. Where there is none, a stripe above it is one
   piece of metal that touches nothing of the macro.
2. **The grid, with OpenROAD's own check.** grid.py loads the final database
   of the run and runs `check_power_grid` for each power net twice: with the
   views as they are, and with the rectangles of point 1 that hold no metal
   taken out of a copy of the view that lives only in that session. Nothing
   on disk changes. The first run shows what the switched-off step would say.
   The second has to say that all shapes are connected.
3. **The macros' supply pins, counted.** OpenROAD's check does not notice a
   macro without supply: with every VPWR wire over one macro taken away it
   still said that all shapes are connected (the fault "macro" below). So
   grid.py also counts, for each supply pin of each macro, how many of its
   shapes lie under a wire of the pin's own net on the same layer, and how
   many under a wire of another power net. Every pin needs at least one of
   the first and none of the second.
4. **LVS.** The run's own metrics have to show 0 LVS errors. LVS compares the
   routed wires with the netlist, which also names the macros' supply pins. It
   takes the wires from the router's file (DEF) and the pins of the cells and
   macros from their outlines (LEF). It does not read the GDS: in run
   53224723889 `MAGIC_EXT_USE_GDS` is false, and the log of the extraction has
   one `def read` and no `gds read`.

5. **Magic's DRC markers, when that step ran.** The competition page allows
   Magic's DRC to be non-fatal "as long as the markers are all inside the
   macro". If the run's folder holds Magic's report (drc.magic.rpt), power.py
   counts the markers and those that are not wholly inside a macro's box.
   With RUN_MAGIC_DRC 0 there is no report and power.py says so; then
   `--magic-report FILE` takes the report of a run made by hand.

power.py passes when 2 (opened), 3 and 4 hold and 5 finds no marker outside a
macro.

## What it does not show

- No voltage drop. Nothing here says how many millivolts the memory loses
  under load; the report that is switched off would have given a figure for
  the standard cells only.
- A piece of power wire that touches nothing at all is not noticed (tried).
  It carries no current and feeds nothing.
- A stripe that is connected only through a macro's pin counts as connected,
  for OpenROAD and for the count.
- The count of point 3 goes by the shapes in the database, which is what the
  GDS is written from. It does not read the macro's inside. LVS takes the
  macro's pins from its LEF as well, so neither shows that the stripes touch
  the metal of those pins in the mask data.
- Nothing here compares the wiring in the GDS with the netlist. The GDS is
  written from the same DEF that LVS reads, but the run does not get the wiring
  back out of it. Its comparison of the two GDS files, Magic's and KLayout's,
  is off (`RUN_KLAYOUT_XOR`). Point 1 reads the GDS only for the metal in the
  macros' blocked rectangles, and Tiny Tapeout's precheck for the drawing
  rules, the layers and the chip's pins.
- It trusts the macro's GDS as the truth about where the macro has metal. The
  kit's view and its GDS disagree there, and the GDS is what gets made.

## How to run it

```
python verification/layout/power.py --run 52434289161      # a run of gds.yaml, fetched with gh
python verification/layout/power.py --folder FOLDER        # its artifact GDS_logs, unpacked by hand
python verification/layout/faults.py --run 52434289161     # planted faults, see below; --folder too
```

It needs docker and takes OpenROAD and KLayout from the LibreLane image of
the version that the run itself names, so the check uses the tools that made
the layout. About two minutes. The workflow layout.yaml does it after every
hardening run that ends well, and by hand for an earlier one.

## Planted faults

faults.py plants each fault in OpenROAD's memory, after the rectangles are
opened, and runs the same check. The layout's file is never changed.

| Fault | Noticed by |
|---|---|
| The longest standard-cell rail of VPWR loses all its vias | OpenROAD's check |
| Every wire and via of VPWR over one macro is taken away | the count of supply pins only |
| A piece of VGND wire lies across a VPWR pin of a macro | both |

## Result

The trial layouts below were made on Claude's machine before the change, with
the gds job's LibreLane image and process kit and a stand-in for src/. They
are not in the repository. The first line that counts is the hardening run of
the change itself; power.py prints it and the workflow writes it to the run's
summary.

| Layout | As the views are | Rectangles opened | Supply pins under a wire of their net | LVS errors |
|---|---|---|---|---|
| trial: four 64x16 | VPWR fails, 36 entries, all "Shorts" | 57 of 58; both nets connected | at least 9 of 16 and 11 of 20 shapes of each pin, none crossed | 0 |
| trial: four 256x16 | the same | the same | the same | 0 |
| trial: four 256x16, 32-bit CRC | the same | the same | the same | 0 |
| trial: one 1024x16 beside flip-flop memories | VPWR fails, 9 entries, all "Shorts" | 57 of 58; both nets connected | the same | 0 |

The three planted faults were noticed on the third and the fourth of these.

Magic's DRC was run alone on the third: 117,188 markers, every one inside the
four macros, none outside (82 minutes on a shared machine). One marker added
to a copy of the report outside the macros made power.py fail.

## Files

| File | What it is |
|---|---|
| power.py | The check: fetches the run's files, runs the three steps, prints the result |
| grid.py | The OpenROAD half: lists blocked rectangles, runs the check, counts the pins, plants faults |
| strips.py | The KLayout half: measures the macro's metal in the final GDS |
| faults.py | The planted faults |
