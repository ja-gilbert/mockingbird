# Wrong edits to src/: do the tests notice?

A test suite that passes says little unless it fails when the design is
wrong. This folder asks that question 2,724 times. A program makes one
small wrong edit to one file of src/, the suites of test/run_all.py run on
the edited chip, and the edit counts as caught when a test fails. Then the
edit is thrown away and the next one is made. The method is known as mutation
testing.

Everything in this folder was written by Claude; docs/ai-use.md has the
record. src/ itself is never changed: every edit is made in a scratch copy.

## Result

The edits made by rule, one at a time (the main set). The last column is the
chip as it is, with the program memories in macros, the read-back, engine
0's fallback and the 32-bit CRC. The others are the chip before: 12-22 and
12-27 without the CRC instruction, before and after the tests of 2026-12-23,
and 12-28 with it.

| | 2026-12-22, main at d8a697d | 2026-12-27, main at 9e1dfc7 | 2026-12-28, isa/crc at dbcd73d | 2026-12-31, main at 4165e21 |
|---|---|---|---|---|
| Made | 2,129 | 2,129 | 2,301 | 2,649 |
| Do not compile (not counted below) | 153 | 153 | 168 | 201 |
| Compile | 1,976 | 1,976 | 2,133 | 2,448 |
| Caught by a test | 1,751 | 1,759 | 1,904 | 2,179 |
| Proven to be the same circuit as the original | 122 | 122 | 134 | 153 |
| Proven to make no difference that a host can see | not tried | not tried | 85 | 104 |
| Only widen a declaration by a bit or an entry nothing uses | 58 | 58 | 60 are in the row above, 2 in the row below | not counted apart |
| Pass every suite, judged by reading | 45 | 37 | 10 | 12 |

So of the 2,448 edits that compile, 2,179 are caught, 257 are proven to
do no harm, and 12 are left. Those 12 are listed below, each with what
stops it.

The ids and line numbers in this file, in edits.json and in results.csv
belong to the Verilog files of 4165e21. The timed WAIT is not on main yet, so
no edit touches it: the run has to be repeated when it is.

**Where the numbers of 12-31 come from.** The runs were made on GitHub from a
scratch branch, claude/wrong-edits-run, that is not merged: GitHub starts a
workflow by hand only when its file is on main already. All edits:
https://github.com/ja-gilbert/mockingbird/actions/runs/52908048054. Then the
117 that had passed or were proven harmless, and three that only a long suite
had caught, once more with the two new tests and a harmless.py that proves
three more: https://github.com/ja-gilbert/mockingbird/actions/runs/52925467980.
In both, the chip without an edit passed every suite. The check for addresses
outside an array (below, "Sorting what is not caught") came after these runs.
Both proofs were made again with it, here and not on GitHub: all 153 and all
104 stand.

**What the run found.** No fault in the RTL, and one gap in the tests. An
edit that ties A_DLY of the memory macros to 0 passed every suite (P0471).
IHP's model writes an error into the log then and calls $stop, and the
simulator goes on, because nobody is there to type. The model proof rejects
the edit, the tests did not. The test
test_dead_macro.the_macros_delay_pin_is_high does now. Three edits to the
rule that LAST 0 means 63 were caught by a long suite alone, which does not
run at gate level (P0352, P0354, P0355).
test_sram_chip.last_is_bits_15_to_8_of_start_and_only_0_means_63 catches
them in `make`.

**The memory change.** 422 edits of the main set have no counterpart of
12-28, because their line is new or changed or because a rule for a new
signal makes them. Of these, 32 do not compile. 2,227 were there on 12-28.
All of them that a test caught then are caught now, but for two: a condition
that no longer compiles when it is negated (E0599) and a narrower wire that
no logic reads any more (P0231, proven harmless).

Where the 2,179 are caught, in the order the suites run:

| First suite that fails | 12-22 | 12-27 | 12-28 | 12-31 |
|---|---|---|---|---|
| Engine bench (edits to engine.v) | 676 | 676 | 801 | 867 |
| FIFO bench (edits to fifo8.v) | 294 | 294 | 294 | 294 |
| `make`, the chip tests that also run at gate level | 774 | 777 | 801 | 1,016 |
| The bench with dead macros | not there | not there | not there | 1 |
| The long random run | 6 | 12 | 8 | 0 |
| The tests from the spec alone | not there | not there | not there | 1 |
| The JTAG bench | 1 | 0 | 0 | 0 |

The one in the row before the last is P0366, a 17th bit in the divider's
counter. Only a host that lowers CLKDIV on a running engine can see it.

A second, aimed set of 75 edits asks some questions directly (ids starting
with X). The first two are of 12-22, the others came with the memory change:

| Aimed set | 12-22 | 12-27 and 12-28 | 12-31 |
|---|---|---|---|
| One pin's output level, direction or input is dead (39 edits) | 39 caught, 4 of them only by the long random run | 39 caught, all by `make` | 39 caught, all by `make` |
| CLKDIV keeps 14, 13, 12, 11, 10, 9 or 8 bits (7 edits) | 3 caught, the 10-bit chip only by the long random run; the 14, 13, 12 and 11-bit chips pass every suite | 7 caught, all by `make` | 7 caught, all by `make` |
| One address bit of the program memories is dead (8 edits) | | | 8 caught, all by `make` |
| One address bit of engine 0's fallback copy is dead (5 edits) | | | 5 caught, all by `make` |
| One bit of the read-back word is dead (16 edits) | | | 16 caught, all by `make` |

results.csv has one row per edit: what it changes, the result, the test that
fails first or the proof, and in the last two columns the id and result of
the same edit on 12-28. An edit without those two is new.

## How it works

**The edits** (make_edits.py, which writes edits.json). The edits are made
by fixed rules and not picked by hand, so that nobody chooses which faults
the tests are asked to catch. At every place where a rule fits, in the four
files of src/ that hold logic, one token is changed: a comparison flipped
(`==` to `!=`, `<` to `<=`), `&&` swapped with `||`, `+` with `-`, a `!` or `~`
removed, an `if` condition negated or forced true or false, an assignment
deleted, a wire stuck at 0 or at all ones, `posedge` turned into `negedge`,
a signal name replaced by a similar one, a constant or a bit range off by
one. A second rule drops one operand of an `&&` or `||`, a forgotten guard.
sram_bb.v gets no edits, because it only declares the memory macro.
`python make_edits.py --check` shows that edits.json is exactly what the
rules give for src/ as it is.

**The run** (run_edits.py). For each edit: copy the checkout to a scratch
folder, make the edit there, check that the chip still compiles, then run
the commands of test/run_all.py in this order and stop at the first test
that fails:

1. the engine bench or the FIFO bench, when the edit is in that file
2. five modules of `make`, then its random test alone
3. with `--sort`, the two proofs below: an edit that one of them proves
   needs no more suites
4. the other modules of `make`
5. every other suite that run_all.py lists and that simulates the chip: the
   dead macros, the Arty wrapper, the long random run, the long promises, the
   tests from the spec alone, SWD against OpenDAP, JTAG against Hazard3 and
   1-Wire against sockit_owm

A suite that joins run_all.py joins here by itself. NONE in the place of an
id runs the chip without an edit: if that did not pass, "caught" would mean
nothing. collect.py puts the results into results.csv and refuses when NONE
did not pass or an edit has no result.

An edit that kills the simulation counts as caught, and so does one that
hangs it: no test starts or ends for ten minutes (10 edits). `pytest tests`
is left out because it never reads src/, and the EEPROM bench because
Microchip's model is not in the repository and CI skips it.

**Sorting what is not caught.** An edit that no test catches is not yet a
hole in the tests: many edits change nothing. They are sorted with three
kinds of evidence, strongest first.

1. The same circuit (`run_edits.py --equal`). Yosys builds the original and
   the edited circuit, cuts every flip-flop open (its output becomes a free
   input, its input an output), puts the two side by side on the same inputs,
   and a SAT solver shows that no state and no input makes any output or any
   flip-flop's next value differ. The memory macros are cut open too: what
   they put out is an input, their pins are outputs. 153 edits. An edit that
   changes a clock edge or makes a combinational loop is never counted as
   proven. A bit that only the edit leaves undefined, such as a wire that
   nothing drives, counts as a difference. Until 12-28 this proof took it for
   0; its 122 results of 12-27 all stand. An address past the end of an array
   needs a check of its own (outside() in run_edits.py, for both proofs): a
   read there gives x in Verilog, but Yosys drops the address bits that the
   array has no use for and reads another word. P0652 is such an edit. A test
   catches it, and without that check both proofs would call it harmless.
   As a check, harmless.py, which works another way, proves these 153 edits
   too.
2. No difference that a host can see (harmless.py). Most of these edits change
   what a register holds after a reset, so the circuit is not the same. The
   proof takes any contents of both chips before the reset, and a host that
   rests during the reset and for 8 clocks after it, as docs/isa-v1.md asks.
   Then both hold the same, their pins have been the same since the first
   clock edge of the reset, and from there on they stay the same whatever the
   host does, through any later reset too. No test whose host keeps that rule
   can catch such an edit at the pins. 104 edits. Most only widen a
   declaration by a bit or an entry that nothing uses.
   The memory macros are cut open here as well. The proof counts a pin of a
   macro only while the macro looks at it, by IHP's model: the self-test pins
   while A_BIST_EN is 1, the data in a write. As a check on the proof, it was
   run on 40 caught edits drawn at random. It refused 39. The other, E0025,
   makes the engine's instruction port a bit wider. The engine bench stops
   there because the widths differ, and on the chip nothing reads that bit.
3. Reading, for the last 12: one reason for each, in the table below.

## What the first run found, and what closed it

The ids are those of the list of 12-28, before the memory change.

| Gap on 12-22 | Evidence | Now |
|---|---|---|
| No test needed a CLKDIV above 2,047: a divider that kept only 11 of its 16 bits passed every suite, and one with 10 bits passed all of `make` | six edits to the top bit of the divider (P0101, P0103, P0322, P0324, P0326, P0328) and the aimed XD edits | all caught by test_reach_chip.clkdiv_counts_with_all_sixteen_bits |
| `make`, and so the gate-level job, passed when pin 11, 13, 14 or 15 could never become an output | nine edits (five of the main set, four aimed), caught only by the long random run | all caught by test_reach_chip.every_pin_can_be_driven_alone |
| The rule that two links cannot share a source was held by the long random run alone | P0262 | caught by test_reach_chip.links_take_every_engine_as_a_source |
| Two edits changed only the margin of the host port's timing | P0068, H0190 | caught by two tests of test_host_timing_chip |
| 24 edits to the reset and reload values of the host port, the input synchronizer and CLR passed every suite | reading: a host that holds CS high and SCK low during reset, as the spec asks, cannot see them | for 21 of them no test can whose host keeps that rule: they are proven to do no harm. The other three (H0088, P0033, P0034) can put a 1 on MISO right after a reset, and are caught by test_host_timing_chip.miso_reads_0_from_the_reset_of_a_frame_on |
| No test lowered SCK just before CS fell | P0062 | caught by test_host_timing_chip.an_sck_fall_before_cs_falls_is_no_part_of_the_frame |

## The order of the tests, and one thing `make` does not check

The runner moves five modules of `make` to the front, because they catch
most edits within seconds, and runs test_random next, in a simulator of its
own. That changes which test is named in results.csv.

test_random has to be alone. In a simulation a flip-flop without a reset
value starts as unknown, and test_random checks for unknown values from its
first clock. That check can only fire when it is the first test of a
simulation, because any test before it leaves known values behind. It is what
catches edits that delete or swap a reset value in src/host_port.v. The test
job runs every module on its own since 12-28, so it catches them too. A plain
`make`, as at gate level, does not. On a chip a flip-flop wakes up as 0 or 1.

## The 12 edits that are left

| Edit | Line | Change | Why no test catches it | What stops it |
|---|---|---|---|---|
| P0255 | project.v:89 | - becomes + | The link loop starts at an engine that does not exist. A simulator reads an unknown value there and skips it, and synthesis may make anything of it | verification/model, part `always` |
| P0256 | project.v:89 | number 1 becomes 0 | The same | verification/model, part `always` |
| P0434 | project.v:131 | sel replaced by cmd_valid | A PEEK to one engine makes the macro of every stopped engine read at its own PTR for that clock. A stopped engine does not look at its word, the read-back takes the addressed engine's, and in the next clock the macro reads at the engine's fetch address again | verification/formal/chip.sby, M4 |
| PT17 | project.v:131 | operand of && dropped: sel becomes 1'b1 | The same, in every clock in which the three command bits of the host's shift register read 5, also while a frame comes in. In the clock of the command that sets RUN they read 2, so the macro has read at the fetch address before the first instruction | verification/formal/chip.sby, M4 |
| P0547 | project.v:171 | number 8 becomes 7 | The engines' PCs overlap on the chip's own bus. All that is read there is bits 4:0 of engine 0, for the fallback copy, and no other engine drives those | synthesis: one wire gets two drivers |
| P0550 | project.v:171 | number 8 becomes 9 | A second driver on bit 0 of the next engine's PC on that bus, which nothing reads | synthesis: one wire gets two drivers |
| P0570 | project.v:174 | number 16 becomes 17 | The second driver reaches only direction bit 0 of the next engine, which the pin file ignores | synthesis: one wire gets two drivers |
| P0575 | project.v:174 | number 16 becomes 17 | The same | synthesis: one wire gets two drivers |
| P0627 | project.v:190 | posedge becomes negedge | Engine 0's fallback copy takes its word half a clock early, the same word at the same address. The engine is stopped then and does not read it in that clock | verification/model, which allows one clock edge |
| H0142 | host_port.v:61 | constant 5'd24 becomes 5'd25 | A 25th SCK clock shifts the frame once more, after its command has been taken. Nothing reads those bits | verification/formal/host.sby |
| F0033 | fifo8.v:17 | number 4 becomes 5 | The FIFO pointers get a sixth bit. Write minus read stays between 0 and 16, so full and empty read the same | verification/model, part `fifo` |
| FT09 | fifo8.v:50 | operand of && dropped: push becomes 1'b1 | The incoming byte is written into the next free place on every clock. That place is read only after a push has written it again | verification/model, part `fifo` |

The last column was tried for each of the 12: the proof named fails on the
edited chip, or Yosys stops on it.

## How to run it again

With iverilog, sigrok-cli and test/requirements.txt installed, and the
Python that has cocotb first on PATH:

```
python verification/wrong-edits/make_edits.py --check          # the edit list matches src/
python verification/wrong-edits/run_edits.py XD10 XE13         # two of the old gaps: both caught, about a minute
python verification/wrong-edits/run_edits.py --equal --result "proven equal" --jobs 4   # the 153 proofs, needs yosys
python verification/wrong-edits/run_edits.py --equal NONE P0652               # src/ is proven, P0652 leaves its array
python verification/wrong-edits/harmless.py --result "proven harmless" --jobs 4         # the 104 others, needs yosys
```

The whole run is made on GitHub: Actions, wrong-edits, Run workflow. It takes
ten machines for about two and a half hours, 56 hours of simulation in all.
An edit that passes everything costs about 40 minutes, a caught one usually
seconds. After a change to src/:

1. `make_edits.py` writes the list again, and names of new signals go into
   its table of swaps. Push that on a branch and start the workflow on it.
2. Its last job prints one JSON line for each edit and makes results.csv.
   With the lines in a folder, `collect.py FOLDER --before COMMIT` makes the
   same file and compares with the results of COMMIT, edit by edit.
3. What passes every suite needs a test or a reason in the table above, and
   the numbers in this file have to follow (verification/numbers).

The workflow is no check of a pull request. One that changes this folder runs
only its first job: the list fits src/, and two edits are caught.

## Limits

- One small change per edit. A fault that needs two changes at once is not
  covered.
- RTL only. Gate level was not run: every edit would need its own hardening
  run. What gate level would catch is taken to be what `make` catches.
- A caught edit shows that some test fails. It does not show that the test
  fails for the right reason.
- The edits proven to do no harm did not run through every suite, because a
  proof says more than a run.
- The reasons in the table of the 12 are an argument, not a proof.
- No job checks after a change to src/ that the edit list still fits; by hand,
  `make_edits.py --check` does. When only comments change, the line numbers
  move: `make_edits.py` has to write the list again, and the ids and results
  stay. After any other change to src/ the ids move too, and results.csv no
  longer applies until the run is repeated.
