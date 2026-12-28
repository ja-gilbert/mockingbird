# Wrong edits to src/: do the tests notice?

A test suite that passes says little unless it fails when the design is
wrong. This folder asks that question 2,347 times. A program makes one
small wrong edit to one file of src/, the suites of
.github/workflows/test.yaml run on the edited chip, and the edit counts as
caught when a test fails. Then the edit is thrown away and the next one is
made. The method is known as mutation testing.

Everything in this folder was written by Claude; docs/ai-use.md has the
record. src/ itself is never changed: every edit is made in a scratch copy.

## Result

The edits made by rule, one at a time (the main set). The last column is the
chip as it is, with the CRC instruction. The first two are the chip without
it, before and after the tests of 2026-12-23:

| | 2026-12-22, main at d8a697d | 2026-12-27, main at 9e1dfc7 | 2026-12-28, isa/crc at 576908e |
|---|---|---|---|
| Made | 2,129 | 2,129 | 2,301 |
| Do not compile (not counted below) | 153 | 153 | 168 |
| Compile | 1,976 | 1,976 | 2,133 |
| Caught by a test | 1,751 | 1,759 | 1,900 |
| Proven to be the same circuit as the original | 122 | 122 | 134 |
| Proven to make no difference that a host can see | not tried | not tried | 85 |
| Only widen a declaration by a bit or an entry nothing uses | 58 | 58 | 60 are in the row above, 2 in the row below |
| Pass every suite, judged by reading | 45 | 37 | 14 |

So of the 2,133 edits that compile, 1,900 are caught, 219 are proven to
do no harm, and 14 are left. Those 14 are listed below, each with what
stops it.

The ids and line numbers in this file, in edits.json and in results.csv
belong to src/ at 576908e. The runs were made on dbcd73d, which is the same
code. Only two comments and the indentation of one line in engine.v differ,
which makes its line numbers from 44 on one higher. Each edit has the same
id in both.

**The CRC instruction.** 223 of these edits are to lines that came with it
or changed with it. 188 are caught, 16 do not compile, 15 are
proven to be the same circuit and 4 proven to do no harm. None is left. The
other 2,078 edits were there on 12-27 too. What was caught then is caught
now, and the only thing that changed is that most of the others have a proof.

No edit showed a fault in the RTL. What the first run showed was gaps in
the tests. Of the 45 edits that passed every suite on 12-22, 6 changed what
a legal program does, all of them in the clock divider. Among the caught
edits, 6 more were caught only by the long random run and 1 only by the
JTAG bench, neither of which runs at gate level. Tests for those gaps were
written on 12-23 (test/test_reach_chip.py, test/test_promises_chip.py,
test/test_host_timing_chip.py, test/test_promises_long.py; docs/decisions.md
of that date). The second column is the same 2,129 edits against the tests
with these added.

Where the 1,900 are caught, in the order the suites run:

| First suite that fails | 12-22 | 12-27 | 12-28 |
|---|---|---|---|
| Engine bench (edits to engine.v) | 676 | 676 | 801 |
| FIFO bench (edits to fifo8.v) | 294 | 294 | 294 |
| `make`, the chip tests that also run at gate level | 774 | 777 | 793 |
| The long random run | 6 | 12 | 12 |
| The JTAG bench | 1 | 0 | 0 |

A second, aimed set of 46 edits asks two questions directly (ids starting
with X): can the tests tell when one pin is dead, and how many of CLKDIV's
16 bits do they need?

| Aimed set | 12-22 | 12-27 and 12-28 |
|---|---|---|
| One pin's output level, direction or input is dead (39 edits) | 39 caught, 4 of them only by the long random run | 39 caught, all by `make` |
| CLKDIV keeps 14, 13, 12, 11, 10, 9 or 8 bits (7 edits) | 3 caught, the 10-bit chip only by the long random run; the 14, 13, 12 and 11-bit chips pass every suite | 7 caught, all by `make` |

results.csv has one row per edit: what it changes, the result, the test that
fails first or the proof, and the id and result of the same edit on 12-27.
An edit without those two is new.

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
the simulator commands of the test job in order and stop at the first test
that fails:

1. the engine bench or the FIFO bench, when the edit is in that file
2. `make`: the chip tests, which are also what runs at gate level
3. the long random run, three seeds
4. test_promises_long
5. the SWD bench against OpenDAP
6. the JTAG bench against Hazard3
7. the 1-Wire bench against sockit_owm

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
   flip-flop's next value differ. 134 edits, 61 proven on the edited file
   alone and 73 on the whole chip. An edit that changes a clock edge or
   makes a combinational loop is never counted as proven. A bit that only the
   edit leaves undefined, such as a wire that nothing drives, counts as a
   difference. Until 12-28 this proof took it for 0; its 122 results of 12-27
   all stand. As a check, harmless.py, which works another way, proves these
   edits too.
2. No difference that a host can see (harmless.py). Most of these edits change
   what a register holds after a reset, so the circuit is not the same. The
   proof takes any contents of both chips before the reset, and a host that
   rests during the reset and for 8 clocks after it, as docs/isa-v1.md asks.
   Then both hold the same, their pins have been the same since the first
   clock edge of the reset, and from there on they stay the same whatever the
   host does, through any later reset too. No test whose host keeps that rule
   can catch such an edit at the pins. 85 edits. 60 of them only widen a
   declaration by a bit or an entry that nothing uses. As a check on the
   proof, it was run on 20 caught edits drawn at random. It refused 19, and
   Yosys did not end on the other.
3. Reading, for the last 14: one reason for each, in the table below.

## What the first run found, and what closed it

The ids are those of the list as it is now.

| Gap on 12-22 | Evidence | Since 12-27 |
|---|---|---|
| No test needed a CLKDIV above 2,047: a divider that kept only 11 of its 16 bits passed every suite, and one with 10 bits passed all of `make` | six edits to the top bit of the divider (P0101, P0103, P0322, P0324, P0326, P0328) and the aimed XD edits | all caught by test_reach_chip.clkdiv_counts_with_all_sixteen_bits |
| `make`, and so the gate-level job, passed when pin 11, 13, 14 or 15 could never become an output | nine edits (five of the main set, four aimed), caught only by the long random run | all caught by test_reach_chip.every_pin_can_be_driven_alone |
| The rule that two links cannot share a source was held by the long random run alone | P0262 | caught by test_reach_chip.links_take_every_engine_as_a_source |
| Two edits changed only the margin of the host port's timing | P0068, H0190 | caught by two tests of test_host_timing_chip |
| 24 edits to the reset and reload values of the host port, the input synchronizer and CLR passed every suite | reading: a host that holds CS high and SCK low during reset, as the spec asks, cannot see them | no test catches them. For 21 of them none can whose host keeps that rule: they are proven to do no harm. The other three (H0088, P0033, P0034) can put a 1 on MISO right after a reset, and stand in the table below |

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
the Makefile's own order (run for all 12 with `--makefile-order` on 12-27).
They count as caught here. On a chip a flip-flop wakes up as 0 or 1. There
no host can see 8 of them, as harmless.py proves. The other 4 (H0084, H0087,
H0092 and H0093) can put a wrong level on MISO around a reset.

## The 14 edits that are left

| Edit | Line | Change | Why no test catches it | What stops it |
|---|---|---|---|---|
| P0033 | project.v:31 | in_s2 replaced by in_s1 | **A gap in the tests.** The second synchronizer stage keeps its value through a reset. If that was CS low and SCK high, as in a frame that the reset breaks off, MISO reads 1 for one clock after the reset, with CS high | verification/model, part `reset` |
| P0034 | project.v:31 | assignment to in_s2 deleted | The same as P0033 | verification/model, part `reset` |
| P0062 | project.v:47 | in_s2 replaced by in_s1 | **A gap in the tests.** CS reaches the host port one clock before SCK does. A host may lower SCK 2 clocks before CS, and the synchronizer may take that edge one clock late. Then the port sees SCK fall inside the frame, and the reply comes one bit early. The benches move a pin only between clock edges, where nothing is taken late | verification/model, part `wiring` |
| P0232 | project.v:83 | - becomes + | The link loop starts at an engine that does not exist. A simulator reads an unknown value there and skips it, and synthesis may make anything of it | verification/model, part `always` |
| P0233 | project.v:83 | number 1 becomes 0 | The link loop starts at an engine that does not exist. A simulator reads an unknown value there and skips it, and synthesis may make anything of it | verification/model, part `always` |
| P0323 | project.v:108 | number 15 becomes 16 | The divider counter gets a 17th bit. Only a host that lowers CLKDIV on a running engine, which docs/isa-v1.md tells it not to do, can see that: the engine may then stand still for up to 131,072 clocks, not 65,536 | verification/model, part `always` |
| P0378 | project.v:121 | posedge becomes negedge | Program memory takes its word half a clock early, the same word at the same address. The engine is stopped then and does not read it in that clock | verification/model, which allows one clock edge |
| P0489 | project.v:146 | number 16 becomes 17 | The second driver reaches only direction bit 0 of the next engine, which the pin file ignores | synthesis: one wire gets two drivers |
| P0494 | project.v:146 | number 16 becomes 17 | The second driver reaches only direction bit 0 of the next engine, which the pin file ignores | synthesis: one wire gets two drivers |
| H0088 | host_port.v:42 | constant 1'b0 becomes 1'b1 | **A gap in the tests.** The port takes the first clock after a reset for the end of an SCK pulse and shifts the reply by one bit. MISO reads 1 for two clocks with CS high, where docs/isa-v1.md says 0. A host reads MISO only in a frame, and no test looks at it there | verification/model, part `reset` |
| H0136 | host_port.v:59 | constant 5'd24 becomes 5'd25 | A 25th SCK clock shifts the frame once more, after its command has been taken. Nothing reads those bits | verification/formal/host.sby |
| H0189 | host_port.v:75 | number 22 becomes 21 | Bit 22 of the reply keeps its value and does not take status bit 7. Both are 0 at that time | verification/formal/host.sby |
| F0033 | fifo8.v:17 | number 4 becomes 5 | The FIFO pointers get a sixth bit. Write minus read stays between 0 and 16, so full and empty read the same | verification/model, part `fifo` |
| FT09 | fifo8.v:50 | operand of && dropped: push becomes 1'b1 | The incoming byte is written into the next free place on every clock. That place is read only after a push has written it again | verification/model, part `fifo` |

**The proofs stop more than the tests do.** The proofs of the formal job
compare the registers too, also where no pin shows a difference. They reject
34 of the 37 edits that passed every suite on 12-27. The other three are
P0082, a comparison that is always true with `<` and with `<=`, and the two
that synthesis refuses.

## How to run it again

With iverilog, sigrok-cli and test/requirements.txt installed, and the
Python that has cocotb first on PATH:

```
python verification/wrong-edits/make_edits.py --check          # the edit list matches src/
python verification/wrong-edits/run_edits.py P0101 P0262       # two of the old gaps: both caught, under a minute
python verification/wrong-edits/run_edits.py --result passes --jobs 4    # the 14 that still pass, about 1 hour
python verification/wrong-edits/run_edits.py --result caught --jobs 4    # all the caught edits, about 2 hours
python verification/wrong-edits/run_edits.py --equal --result "proven equal" --jobs 4   # the 134 proofs, needs yosys, about 5 minutes
python verification/wrong-edits/harmless.py --result "proven harmless" --jobs 4         # the 85 others, needs yosys, about 10 minutes
```

Times are for four cores. An edit that passes everything costs about 20
minutes of one core, a caught one usually seconds. The run of 12-28 took
about 16 hours of machine time in all. `--out FILE` keeps one JSON line
per edit and lets a stopped run go on.

## Limits

- One small change per edit. A fault that needs two changes at once is not
  covered.
- RTL only. Gate level was not run: every edit would need its own hardening
  run. What gate level would catch is taken to be what `make` catches.
- A caught edit shows that some test fails. It does not show that the test
  fails for the right reason.
- The 85 edits proven to do no harm were not run through every suite this
  time, because a proof says more than a run. 25 of them passed every suite
  on 12-27.
- The reasons in the table of the 14 are an argument, not a proof.
- No job and no test checks that the edit list fits src/; by hand,
  `make_edits.py --check` does. When only comments change, the line numbers
  move: `make_edits.py` has to write the list again, and the ids and results
  stay. After any other change to src/ the ids move too, and results.csv no
  longer applies until the run is repeated.
