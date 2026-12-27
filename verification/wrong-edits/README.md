# Wrong edits to src/: do the tests notice?

A test suite that passes says little unless it fails when the design is
wrong. This folder asks that question 2,175 times. A program makes one
small wrong edit to one file of src/, the suites of
.github/workflows/test.yaml run on the edited chip, and the edit counts as
caught when a test fails. Then the edit is thrown away and the next one is
made. The method is known as mutation testing.

Everything in this folder was written by Claude; docs/ai-use.md has the
record. src/ itself is never changed: every edit is made in a scratch copy.

## Result

2,129 edits made by rule, one at a time (the main set):

| | 2026-12-22, main at d8a697d | 2026-12-27, main at 9e1dfc7 |
|---|---|---|
| Made | 2,129 | 2,129 |
| Do not compile (not counted below) | 153 | 153 |
| Compile | 1,976 | 1,976 |
| Caught by a test | 1,751 | 1,759 |
| Proven to be the same circuit as the original | 122 | 122 |
| Only widen a declaration by a bit or an entry nothing uses | 58 | 58 |
| Pass every suite and are not proven equal | 45 | 37 |

Of the 1,796 edits that are neither proven equal nor a widened declaration,
the tests catch 1,759, which is 97.9 %. No edit that was caught on 12-22
gets through on 12-27.

No edit showed a fault in the RTL. What the first run showed was gaps in
the tests. Of the 45 edits that passed every suite on 12-22, 6 changed what
a legal program does, all of them in the clock divider. Among the caught
edits, 6 more were caught only by the long random run and 1 only by the
JTAG bench, neither of which runs at gate level. Tests for those gaps were
written on 12-23 (test/test_reach_chip.py, test/test_promises_chip.py,
test/test_host_timing_chip.py, test/test_promises_long.py; docs/decisions.md
of that date). The second column is the same 2,129 edits against the tests
as they are now. src/ did not change in between.

37 edits still pass every suite. By reading, none of them changes what a
host that follows the spec can see at the pins; each is listed with its
reason in "The edits that still pass" below.

Where the 1,759 are caught, in the order the suites run:

| First suite that fails | 12-22 | 12-27 |
|---|---|---|
| Engine bench (edits to engine.v) | 676 | 676 |
| FIFO bench (edits to fifo8.v) | 294 | 294 |
| `make`, the chip tests that also run at gate level | 774 | 777 |
| The long random run | 6 | 12 |
| The JTAG bench | 1 | 0 |

A second, aimed set of 46 edits asks two questions directly (ids starting
with X): can the tests tell when one pin is dead, and how many of CLKDIV's
16 bits do they need?

| Aimed set | 12-22 | 12-27 |
|---|---|---|
| One pin's output level, direction or input is dead (39 edits) | 39 caught, 4 of them only by the long random run | 39 caught, all by `make` |
| CLKDIV keeps 14, 13, 12, 11, 10, 9 or 8 bits (7 edits) | 3 caught, the 10-bit chip only by the long random run; the 14, 13, 12 and 11-bit chips pass every suite | 7 caught, all by `make` |

results.csv has one row per edit: what it changes, the result on both
dates, and the test that fails first.

## How it works

**The edits** (make_edits.py, which writes edits.json). The edits are made
by fixed rules and not picked by hand, so that nobody chooses which faults
the tests are asked to catch. At every place in the four files of src/
where a rule fits, one token is changed: a comparison flipped (`==` to
`!=`, `<` to `<=`), `&&` swapped with `||`, `+` with `-`, a `!` or `~`
removed, an `if` condition negated or forced true or false, an assignment
deleted, a wire stuck at 0 or at all ones, `posedge` turned into `negedge`,
a signal name replaced by a similar one, a constant or a bit range off by
one. A second rule drops one operand of an `&&` or `||`, a forgotten guard.
`python make_edits.py --check` shows that edits.json is exactly what the
rules give for src/ as it is.

**The run** (run_edits.py). For each edit: copy the checkout to a scratch
folder, make the edit there, check that the chip still compiles, then run
the simulator commands of test.yaml in order and stop at the first test
that fails:

1. the engine bench or the FIFO bench, when the edit is in that file
2. `make`: the chip tests, which are also what runs at gate level
3. the long random run, three seeds
4. test_promises_long
5. the SWD bench against OpenDAP
6. the JTAG bench against Hazard3
7. the 1-Wire bench against sockit_owm

An edit that kills the simulation counts as caught, and so does one that
hangs it: no test starts or ends for ten minutes (nine edits, all of which
make a `for` loop endless). `pytest tests` is left out because it never
reads src/, and the EEPROM bench because Microchip's model is not in the
repository and CI skips it.

**Sorting what is not caught.** An edit that passes is not yet a hole in
the tests: many edits change nothing. They are sorted with three kinds of
evidence, strongest first.

1. Proof (`run_edits.py --equal`). Yosys builds the original and the edited
   circuit, cuts every flip-flop open (its output becomes a free input, its
   input an output), puts the two side by side on the same inputs, and a
   SAT solver shows that no state and no input makes any output or any
   flip-flop's next value differ. 122 edits, 50 proven on the edited file
   alone and 72 on the whole chip. An edit that changes a clock edge or
   makes a combinational loop is never counted as proven.
2. Widened declarations, 58 edits found by rule: a wire, register, port or
   array gets one more bit or entry that nothing sets or nothing reads.
3. Reading, for the rest: one reason per edit, in the table below. On 12-22
   each reason was also checked in a side-by-side bench (the original and
   the edited chip in one simulation on the same inputs, every output
   compared on every clock, six runs of 150,000 clocks per edit). That
   bench is not in the repository; "no difference" there was evidence, not
   proof.

## What the first run found, and what closed it

| Gap on 12-22 | Evidence | On 12-27 |
|---|---|---|
| No test needed a CLKDIV above 2,047: a divider that kept only 11 of its 16 bits passed every suite, and one with 10 bits passed all of `make` | six edits to the top bit of the divider (P0101, P0103, P0313, P0315, P0317, P0319) and the aimed XD edits | all caught by test_reach_chip.clkdiv_counts_with_all_sixteen_bits |
| `make`, and so the gate-level job, passed when pin 11, 13, 14 or 15 could never become an output | nine edits (five of the main set, four aimed), caught only by the long random run | all caught by test_reach_chip.every_pin_can_be_driven_alone |
| The rule that two links cannot share a source was held by the long random run alone | P0253 | caught by test_reach_chip.links_take_every_engine_as_a_source |
| Two edits changed only the margin of the host port's timing | P0068, H0190 | caught by two tests of test_host_timing_chip |
| 24 edits to the reset and reload values of the host port, the input synchronizer and CLR passed every suite | reading: a host that holds CS high and SCK low during reset, as the spec asks, cannot see them | they still pass, and are in the table below |

## The order of the tests, and one thing `make` does not check

The runner moves four modules of `make` to the front (test_reach_chip,
test_promises_chip, test_host_timing_chip, test_random), because they catch
most edits within seconds. That changes which test is named in results.csv.
`--makefile-order` keeps the Makefile's order.

For 12 edits the order question had to be settled by a run. They delete or
swap a reset value in src/host_port.v (lines 41 to 50). In a simulation a
flip-flop without a reset value starts as unknown, and test_random checks
for unknown values from its first clock. That check can only fire when
test_random is the first test of a simulation, because any test before it
leaves known values behind. So the long random run, which runs test_random
alone, catches all 12, and `make` passes them, in the runner's order and in
the Makefile's own order (run for all 12 with `--makefile-order`). On 12-22
the default random test was run alone, which is why these 12 were counted
under it then. They are caught, by a suite of test.yaml, but not by `make`.

## The edits that still pass

**Nothing a host can see differs: 30.**

| Edit | Where | What it changes | Why no test can see it |
|---|---|---|---|
| P0002 | project.v:14 | number 4 becomes 5 | a fifth engine is built that no 2-bit address reaches, so it never runs; the pins are the same (the layout would grow) |
| P0028 | project.v:29 | if condition always false | the synchronizer is never reset: after a reset the host port sees the real pins instead of zeros; with CS high and SCK low during reset (the spec's rule) nothing differs |
| P0030 | project.v:30 | in_s1 replaced by in_s2 | first synchronizer stage not reset: one old sample reaches the host port two clocks after reset; with CS high and SCK low during reset nothing differs |
| P0031 | project.v:30 | assignment to in_s1 deleted | first synchronizer stage not reset: one old sample reaches the host port two clocks after reset; with CS high and SCK low during reset nothing differs |
| P0032 | project.v:30 | constant 16'd0 becomes 16'd1 | input 0 reads 1 in the second clock after reset, when no engine runs yet |
| P0033 | project.v:31 | in_s2 replaced by in_s1 | second synchronizer stage not reset: one old sample reaches the host port in the first clock after reset; CS high then clears the port |
| P0034 | project.v:31 | assignment to in_s2 deleted | second synchronizer stage not reset: one old sample reaches the host port in the first clock after reset; CS high then clears the port |
| P0035 | project.v:31 | constant 16'd0 becomes 16'd1 | input 0 reads 1 in the first clock after reset, when no engine runs yet |
| P0082 | project.v:53 | < becomes <= | eng <= 4 and eng < 4 are both always true for a 2-bit eng |
| P0223 | project.v:82 | - becomes + | the link loop starts at an engine that does not exist; a simulator reads X there and skips it (a lint finding, not a behavior) |
| P0224 | project.v:82 | number 1 becomes 0 | the link loop starts at an engine that does not exist; a simulator reads X there and skips it (a lint finding, not a behavior) |
| P0478 | project.v:145 | number 16 becomes 17 | the extra strobe bit lands on direction bit 0 of the next engine, which the pin file ignores |
| P0483 | project.v:145 | number 16 becomes 17 | the extra data bit lands on direction bit 0 of the next engine, which the pin file ignores |
| P0537 | project.v:164 | clr replaced by run | clr is not reset: a clr left over in the first clock after reset restarts engines that are already in their reset state |
| P0538 | project.v:164 | assignment to clr[i] deleted | clr is not reset: a clr left over in the first clock after reset restarts engines that are already in their reset state |
| P0539 | project.v:164 | constant 1'b0 becomes 1'b1 | clr is 1 in the first clock after reset: it restarts engines that are already in their reset state |
| P0671 | project.v:205 | status_sel replaced by rx_head_sel | status_sel loses its default, but host_eng_ok is always true, so it is always assigned |
| P0672 | project.v:205 | assignment to status_sel deleted | status_sel loses its default, but host_eng_ok is always true, so it is always assigned |
| H0091 | host_port.v:43 | constant 24'd0 becomes 24'd1 | sh_in is replaced by the 24 bits of a frame before cmd, eng or data are used |
| H0094 | host_port.v:44 | constant 16'd0 becomes 16'd1 | the 1 in bit 0 of the reply register is overwritten by the status latch at bit 8 before it can reach MISO |
| H0098 | host_port.v:46 | constant 2'd0 becomes 2'd1 | eng is loaded at bit 8 of every frame before the status latch and the command use it |
| H0102 | host_port.v:48 | cmd_valid replaced by latch | cmd_valid is not reset, but sh_in is, so a pulse left over at reset carries command 0 (STATUS), which changes nothing |
| H0103 | host_port.v:48 | assignment to cmd_valid deleted | cmd_valid is not reset, but sh_in is, so a pulse left over at reset carries command 0 (STATUS), which changes nothing |
| H0104 | host_port.v:48 | constant 1'b0 becomes 1'b1 | cmd_valid is 1 in the first clock after reset with sh_in 0: command 0 (STATUS), which changes nothing |
| H0107 | host_port.v:49 | constant 1'b0 becomes 1'b1 | accept_push is loaded by the status latch at bit 8 of every frame before bit 24 uses it |
| H0110 | host_port.v:50 | constant 1'b0 becomes 1'b1 | accept_pop is loaded by the status latch at bit 8 of every frame before bit 24 uses it |
| H0128 | host_port.v:57 | constant 16'd0 becomes 16'd1 | the 1 in bit 0 of the reply register is overwritten by the status latch at bit 8 before it can reach MISO |
| H0136 | host_port.v:59 | constant 5'd24 becomes 5'd25 | a 25th clock shifts sh_in once more, after the command has been taken; nothing reads cmd or data without cmd_valid |
| H0189 | host_port.v:75 | number 22 becomes 21 | bit 22 keeps its value instead of taking status bit 7; both are always 0 at the latch |
| FT09 | fifo8.v:50 | operand of && dropped: push becomes 1'b1 | the incoming byte is written into the free slot every clock, but that slot is read only after a real push has overwritten it; the head of an empty FIFO is never used |

**Differs only for a host that breaks the spec: 6.**

| Edit | Where | What it changes | Why no test can see it |
|---|---|---|---|
| P0062 | project.v:47 | in_s2 replaced by in_s1 | CS is taken from the first synchronizer stage, one clock early: with CS low 4 clocks before SCK and 4 after, as the spec asks, nothing differs |
| H0088 | host_port.v:42 | constant 1'b0 becomes 1'b1 | sck_d starts at 1: one false falling edge in the first clock after reset shifts the reply register, and CS high reloads it; only a host that holds CS low through reset sees it |
| H0096 | host_port.v:45 | constant 5'd0 becomes 5'd1 | bit counter starts at 1 after reset; CS high (required for 8 clocks after reset) clears it |
| H0099 | host_port.v:47 | latch replaced by cmd_valid | latch is not reset: a latch pulse left over at reset loads status into the reply register once; CS high reloads the ID |
| H0100 | host_port.v:47 | assignment to latch deleted | latch is not reset: a latch pulse left over at reset loads status into the reply register once; CS high reloads the ID |
| H0101 | host_port.v:47 | constant 1'b0 becomes 1'b1 | latch is 1 after reset: status is loaded into the reply register in the first clock; CS high reloads the ID |

**Only the time within a clock differs: 1.**

| Edit | Where | What it changes | Why no test can see it |
|---|---|---|---|
| P0367 | project.v:120 | posedge becomes negedge | program memory is written on the falling edge, half a clock early, with the same word at the same address |

## How to run it again

With iverilog, sigrok-cli and test/requirements.txt installed, and the
Python that has cocotb first on PATH:

```
python verification/wrong-edits/make_edits.py --check          # the edit list matches src/
python verification/wrong-edits/run_edits.py P0101 P0253       # two of the old gaps: both caught, under a minute
python verification/wrong-edits/run_edits.py --result passes --jobs 4    # the 37 that still pass, about 3 hours
python verification/wrong-edits/run_edits.py --result caught --jobs 4    # all the caught edits, about 2 hours
python verification/wrong-edits/run_edits.py --equal --result "proven equal" --jobs 4   # the 122 proofs, needs yosys, about 10 minutes
```

Times are for four cores. An edit that passes everything costs about 20
minutes of one core, a caught one usually seconds. The run of 12-27 took
about 19 hours of machine time in all. `--out FILE` keeps one JSON line per
edit and lets a stopped run go on.

## Limits

- One small change per edit. A fault that needs two changes at once is not
  covered.
- RTL only. Gate level was not run: every edit would need its own hardening
  run. What gate level would catch is taken to be what `make` catches.
- A caught edit shows that some test fails. It does not show that the test
  fails for the right reason.
- The reasons in the table above are an argument, not a proof.
- The 58 widened declarations were run through the default random test only
  on 12-22, and not again.
- The edit list belongs to src/ as it is. After any change to src/,
  `make_edits.py` has to write the list again, the ids move, and
  results.csv no longer applies until the run is repeated.
