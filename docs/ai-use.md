# AI Use Log

## 11-10-2026

Claude Code drafted an initial CLAUDE.md, currently it has not been committed
into this repository.

## 11-20-2026

Claude Code (Claude Fable 5.1) acted as hardware architect for ISA v0. I set the
constraints (Tiny Tapeout 8x4 tile, PIO-style engine, UART, SPI and I2C as
targets, I write the engine myself). Claude recommended the six design
constraints, the instruction encoding, the SPI host protocol and the FIFO
acceptance scheme, and wrote docs/isa-v0.md. I reviewed and accepted each in
writing before the freeze. Claude also sketched the UART TX/RX, SPI master and
I2C master programs to show the ISA covers them.

## 11-21-2026

Claude wrote directly, with me reviewing the diffs: mockingbird/ (isa.py,
asm.py, model.py, uart.py), programs/\*.s, src/host_port.v, src/fifo8.v,
src/project.v, test/test.py, test/test_engine.py, tests/\*.py and the
test/Makefile changes. Claude gave the port list and behavioral contract for
src/engine.v, which I write myself. I raised six spec questions (output timing,
divider reset, reserved MOV, CS hold, PROG while running, STALLED meaning);
Claude proposed the resolutions, I accepted them, and they are logged in
docs/decisions.md.

## 11-22-2026

Claude wrote the code for src/engine.v in five passes with a short lesson per
pass; I wrote each pass in, linted it and reviewed it against the spec. Claude
test-ran pass 5 in a scratch copy before I typed it, and fixed three bugs in its
own test files that the first real engine run exposed (compare timing and one
wrong expectation in test/test_engine.py, the pin sampler in test/test.py). All
15 engine tests, 3 chip tests and 23 model tests pass.

Also on the 22nd, after the engine passed, Claude wrote the verification for the
remaining protocols: independent SPI and I2C decoders (mockingbird/spi.py,
mockingbird/i2c.py), a simulated I2C device with clock stretching, the decoder
tests in tests/test_decoders.py, and four chip-level tests in test/test.py (UART
RX, SPI loopback, I2C write with ACK and stretching, I2C NACK). Claude also
added the Python and engine tests to the CI workflow and wrote the first draft
of docs/info.md. I reviewed the diff. Totals now: 27 Python tests, 15 engine
tests, 7 chip tests, all passing.

## 11-23-2026

A separate Claude review session found a bug in programs/uart_rx.s, which Claude
had written: a blocking PUSH froze the receiver when the RX FIFO was full, so it
lost its place in the stream and returned garbage bytes with no overflow flag. I
brought the finding to the implementation session. Claude confirmed it in the
model (garbage in 256 of 320 trial timings), and wrote one model test and
chip-level test that fail on the old program, and changed the PUSH to
non-blocking. 28 Python tests, 15 engine tests and 8 chip tests pass.

Claude proposed a roadmap after version 0: a flexibility probe in the Python
model, then version 1 decisions, build, verification, potential FPGA prototype
and write-up. A second Claude session reviewed the proposal against the
competition page and made two changes: build the gap list from the page's own
protocol list, and judge each row against the whole chip, including the host
port's byte rate and the 4-byte FIFOs, with tests paced at one byte per 196
clocks. Claude then wrote the paced host model, the SPI mode, JTAG and PS/2
programs, the WS2812 decoder and test, the probe tests and
docs/flexibility-probe.md. I am going to write programs/ws2812.s myself from
Claude's brief.

## 11-25-2026

I wrote programs/ws2812.s myself from a brief by Claude: 8 words. My first
version used CLKDIV 5 and passed the tests with zero margin on the four low
times. Claude reviewed it without changing anything, it confirmed my timing in
the model and on the RTL, showed that the zero margin was forced at that tick,
and gave the best possible margin for each CLKDIV. Then, I retimed the program
to CLKDIV 2 with delays 9, 9, and 8, which I worked out myself. Claude's second
review confirmed the 80 ns worst-case margin in the model and on the RTL through
the host port, measured that the engine consumes one byte per 486 clocks and
tolerates a byte up to 4 clocks late, and ran the full regression suite. Claude
then updated row 14 and the gap list in docs/flexibility-probe.md with these
results.

After I committed the WS2812 program, Claude wrote four robustness tests for it,
which I reviewed before pushing: a 50 ns margin floor under normal host
feeding,a 180-byte frame with a full FIFO and refused pushes, the starvation
limit at 490 and 491 clocks per byte, and a chip-level test through the host
port that also runs on the gate-level netlist. To support them Claude added a
margin measurement to the WS2812 decoder and an optional frame length to the
paced host model. The program, the instruction set and the RTL were not changed.
Totals: 55 Python tests, 15 engine tests, 9 chip tests.

## 11-29-2026

Version 1 decisions and the four-engine change, in a Claude chat session (Claude
Fable 5.2). Claude's Research feature ran twice.

Claude checked the repository before I started. It cloned main, ran the 55
Python, 15 engine and 9 chip tests and the lint, and compared my plan with the
competition page. Claude recommended the marks in the new v1 column of
docs/flexibility-probe.md (four prove, seven leave, none needing a chip change)
and wrote the column and its legend. I pasted them in.

Claude recommended four engines and I accepted. The evidence was Claude's, from
scratch copies that are not in this repository: RTL simulations with two and
four engines, Yosys synthesis against the IHP cell library for area, a synthesis
of the engine alone and a WS2812 margin search to judge a time-sliced design,
and a research report on prior art and other public entries.

My part of the change: I edited NENGINES from 1 to 4 in src/project.v, pasted
Claude's edit to the id_and_idle_status test and pushed; the CI test run passed.
Claude then wrote three chip-level tests for four engines (host addressing, the
pin conflict rule, four protocols at once) and checked them in its scratch
copies against ten deliberate RTL bugs and on a gate-level netlist it
synthesized. I pasted them in and ran them.

The four-engine hardening run (gds run 23) passed. Claude read its timing and
area figures out of the run's GDS_logs artifact, which I downloaded and gave it.

Claude also wrote two things that are not in this repository. One is a
host-driven I2C read program, 31 words, which showed that row 5 of the probe
fits without a larger memory. The other is a prototype of the bridge between
engines, 26 lines in src/project.v with three tests, which priced it. I will
write the I2C read program from a brief, and the bridge RTL against Claude's
failing tests. A second research report covered design rules for the bridge and
which protocols could be added later as programs. Claude recommended the three
bridge rules and the RX_OVF fix and I accepted them.

Claude drafted today's two entries in docs/decisions.md and this entry, which I
edited.

Totals: 55 Python tests, 15 engine tests, 12 chip tests, all passing.

## 11-30-2026

In a chat session Claude wrote the reference-model change for the bridge and the
RX_OVF clear (mockingbird/isa.py, mockingbird/model.py), seven chip tests in
test/test.py and six model tests in tests/test_link.py. Claude checked the tests
against a scratch RTL version that I have not seen and that is not in this
repository, in RTL and on a gate-level netlist, and against 16 deliberately
broken versions of it. I applied the patch before any RTL existed, so the seven
chip tests failed first.

I then wrote the RTL in src/project.v myself, in five steps, while Claude
checked the work. For every step, Claude provided an explanation of what the
step had to do and recommended a shape: one combinational block that loops over
the destinations, a loop from the highest engine down with a per-source vector,
masking in the status byte, and for the clear either statement order or a
condition. I chose the condition and typed the logic. Claude read each diff and
ran the tests, Verilator and a Yosys latch check.

On one of Claude's reviews, it caught one mistake: in the first step I deleted
the reset of SHIFT by accident. No test noticed, because every program writes
SHIFT itself. Claude then restored this line at my request. Also at my request,
Claude made the cosmetic fixes in src/project.v: indentation, trailing spaces,
moving one wire declaration and two comments. Apart from the restored line,
Claude did not write or change any logic.

Claude proposed bit 2 as the RX_OVF clear and I confirmed it. I explained why
the host and link cannot collide on a FIFO, and Claude added how the host port's
latched accept flags enforce it, something I had overlooked. Claude then drafted
today's entry in docs/decisions.md and this entry, which I edited.

Claude also drafted the new top comment of src/project.v, which I pasted in,
wrote docs/isa-v1.md from the contract, which I reviewed, and corrected three
small errors in this entry.

Totals: 61 Python tests, 15 engine tests, 19 chip tests, all passing.

## 12-01-2026

The hardening run for the bridge passed and I merged the pull request. Claude
downloaded the run's stats, precheck report and gate-level results itself,
compared the timing and area figures with the four-engine run, and drafted
today's entry in docs/decisions.md.

Probe row 5, the I2C read, in a Claude Code session (Claude Fable 5.2). I set
the contract for the program: the three host commands, the pins and the timing
to meet. The command set is the one Claude's scratch version of 11-29 used.

Claude wrote docs/i2c-read-brief.md, extended the simulated I2C target in
mockingbird/i2c.py so that it can be read, and wrote tests/test_i2c_target.py,
tests/test_i2c_read.py and one chip-level test in test/test.py. Claude checked
the tests against its own scratch program, two correct variants of it with
different tick counts, and 28 deliberately broken versions. The scratch program
is 31 words. I have not seen it and it is not in this repository.

I wrote programs/i2c_pump.s myself from the brief: 31 words. Claude's review
found one typo, a label in the wrong case that stopped the assembler, and I
fixed it. I filled in the four CLKDIV values. Claude did not give them to me and
confirmed afterwards that they matched its own count.

Claude's review then showed that START hold and STOP setup sat exactly on the
4.0 us minimum, and that with a slow SCL rise STOP setup and repeated START
setup fell below their minimums in the model. I decided to add margin. At my
request Claude added a rise time to the simulated bus and a slow-rise test, and
told me which two WAIT delays to lengthen and why.

Claude found the same weakness in programs/i2c_master.s, which Claude had
written. With my approval it lengthened two of that program's waits by one tick,
changed its dividers in tests/test_probe.py and added a slow-rise test for it.

## 12-02-2026

I lengthened the two waits in programs/i2c_pump.s by one tick more than Claude
had said was enough. While checking the margins Claude read the 11-25 entry in
docs/decisions.md and reported that both I2C programs had times less than 50 ns
inside their limits: START hold at 100 kHz and SCL low at 400 kHz in my program,
and SCL low at 400 kHz and the SCL period at 60 MHz and 100 kHz in
programs/i2c_master.s. Those last ones came from the dividers Claude had chosen
the day before as the smallest that passed. I decided that the 50 ns rule
applies to I2C.

Claude named the two instructions that set the short times in my program. I
added one tick to each and worked out new dividers: 36, 10, 44 and 12. Claude
changed the write program's dividers to 42, 12, 51 and 14, made the timing tests
of both programs ask for the 50 ns, and checked my numbers with a second
measurement written separately from the tests, at every allowed SCL rise time
and on the RTL.

Claude then updated rows 4 and 5, the gap list and the limits in
docs/flexibility-probe.md and the brief, and wrote today's entry in
docs/decisions.md and these two entries, at my request.

Totals: 86 Python tests, 15 engine tests, 20 chip tests, all passing.

## 12-03-2026

In a Claude Code session (Claude Fable 5.2). After I merged the I2C read I asked
Claude to plan what is next. Claude re-read the competition page, compared it
with the repository and proposed a plan to the deadline with four decisions for
me: whether the chip stays frozen, a 60 MHz trial run, who writes what, and an
FPGA prototype. Claude had recommended the freeze and the trial run. It had
offered to write the UART retime and the 1-Wire program, and I kept writing all
programs myself. Moving all final documentation behind the engineering was my
change to its plan.

Claude's plan named clock_hz in info.yaml as the setting for the trial. Before
the run Claude found that the flow takes its period from CLOCK_PERIOD in
src/config.json, confirmed that in the Tiny Tapeout tool source and told me. A
run with only clock_hz changed would have repeated the 20 ns check and looked
like a pass at 60 MHz. Claude changed the one number in src/config.json. I made
the branch, committed, pushed and started the FPGA workflow.

When the hardening run had finished, Claude downloaded its stats, compared them
with main's run and reported the result. The FPGA job failed and I pasted its
log. Claude traced the failure to a GitHub rate limit in the toolchain download,
ran the same synthesis locally and reported the cell counts. At my request
Claude checked whether the demo board can supply 50 MHz, by reading the board
firmware, MicroPython, the Pico SDK and the board's KiCad files.

Probe row 6, the SPI target. Claude proposed the contract for the program, with
the alternatives for CS, and the plan for the brief and tests. I approved both.
Claude wrote docs/spi-target-brief.md, a simulated SPI controller in
mockingbird/spi.py, tests/test_spi_controller.py, tests/test_spi_target.py and
one chip-level test in test/test.py. Claude checked the tests against its own
scratch program, seven correct variants of it (two with a slower tick) and 30
deliberately broken versions. The scratch program is 11 words. I have not seen
any of them and they are not in this repository.

Totals: 93 Python tests, 15 engine tests, 20 chip tests, all passing. Ten more
Python tests and one chip test are skipped until my program exists.

## 12-04-2026

An independent review of the SPI target package found two flaws in Claude's
work, and I brought them to the session. The review was done by a separate
Claude session that I started for it. The counting rule in the brief added the
synchronizer's two clocks to three rows where they cancel, so it was two clocks
too strict. The MISO timing test tried only one alignment of the bus against the
engine's tick, so a program with a slower tick could pass by luck. Claude
reproduced both findings, reworded the brief and made the test try every
alignment.

Claude then pointed out a gap the review had not raised: the contract asked for
50 ns on MISO and for nothing on the MOSI side. I asked for the check. Claude
added the rule to the brief, an option in the simulated controller that takes
each MOSI bit away early, and a test for it.

I wrote programs/spi_target.s myself from the brief: 14 words. I counted the six
stretches and a shortest half period of 8 clocks. Claude confirmed each count
from a trace of the model, reproduced my test results and checked the boundary.
I had also asked what could be improved. Claude found a SET X, 0 that a CLR
makes redundant, showed that the jump between the WAIT for the falling edge and
the OUT cost one clock of half period, and described the change: the OUT
directly after the WAIT, and an OUT of its own for the first bit. I made that
change, and the half period went from 8 clocks to 7. Claude confirmed the new
counts in the model, at the boundary and on the RTL, and pointed out two
comments that I then fixed.

The review session read and ran Claude's scratch programs. The text I pasted
from it names two of them and gives figures, among them that one holds a half
period of 7 clocks. After my own version had passed at 8 clocks, one listing
appeared in the review session and I skimmed it. I have not read the others.

While drafting the log entries Claude noticed that main's hardening figures of
12-03 differ from those of 12-01 with no source change, and traced the
difference to a newer LibreLane and PDK in Tiny Tapeout's flow.

Claude updated row 6, the gap list and the limits in docs/flexibility-probe.md,
and drafted the 12-03 and 12-04 entries in docs/decisions.md and these two
entries. I pasted them in and left its entry on the plan to the deadline out of
the decision log. Claude then checked what I had pasted, asked me who did the
review and what I had seen of its scratch programs, and, at my request, changed
these two entries in four places from my answers.

Totals: 105 Python tests, 15 engine tests, 21 chip tests, all passing.

Later on, in a new Claude Code session, I asked for a second opinion on
programs/spi_target.s from code this project did not write: a chip-level test
with the controller from cocotbext-spi on the pins in place of
mockingbird/spi.py. I set the rules. Expected values come from the test's own
data and the brief, not from the model. The RTL, the programs, the simulated
controller and the existing tests stay as they are. If the library disagrees
with the existing tests, Claude would report it and adjust neither side.

Claude wrote test/test_spi_cocotbext.py, with a small adapter between the
library's single-bit signals and the testbench vectors, added the module to
test/Makefile and pinned cocotbext-spi 0.6.2 in test/requirements.txt. The test
passes on my program at half periods of 7 and 25 clocks. In a scratch copy that
is not in this repository Claude ran it against ten broken versions of the
program or of its claimed half period, three wrong controller settings and two
correct variants with a slower tick. It fails on six of the ten and on two of
the three settings, and passes both correct variants.

On my program the library agrees with the existing tests on every byte. Claude
reported two limits of the check, which are in docs/decisions.md. The library
reads MISO at the rising edge itself, so the four broken versions that pass are
the ones that only come too close to the edge. A controller set to mode 1 passes
as well. Claude drafted that entry and these paragraphs, and I typed them in.

Totals now: 105 Python tests, 15 engine tests, 25 chip tests, all passing.

## 12-05-2026

An independent review session, not the session that wrote the test, found a loop
without a bound in test/test_spi_cocotbext.py. It popped the RX FIFO until the
FIFO was empty, so a program that never stops pushing would have hung the test,
and CI's gate-level job has no time limit of its own.

A planning session then wrote the prompt for the day's work. It tried
cocotbext-uart and sigrok-cli in a scratch copy of its own, listed what it had
found for Claude to confirm or correct, and was the first to see that
programs/uart_rx.s loses bytes from a sender that runs a little fast.

I set the rules. Only the files the prompt names change, and nothing under src/,
programs/, mockingbird/, tests/ or docs/. Expected values come from tables in
the tests and from the contract, not from our decoders or the model. Broken
versions of a program exist only in a scratch copy outside this repository. If
an outside tool disagrees with our tests, the model or the docs, Claude reports
it and adjusts neither side. I run every git command.

Claude did the work in one Claude Code session while I was away. It bounded the
loop with one line and showed in the scratch copy that a broken program now
fails the test in seconds where it hung before.

Claude wrote test/test_uart_cocotbext.py: seven tests that run
programs/uart_tx.s and programs/uart_rx.s on the chip against UartSink and
UartSource from cocotbext-uart 0.1.4. It added a one-bit wire to test/tb.v, the
one change I had allowed for the library, added the module to test/Makefile and
pinned the library in test/requirements.txt. In the scratch copy it ran the
tests against 44 broken versions of the two programs and 12 library settings.
The tests fail on 32 of the 44, and Claude gave the reason for each of the 12
that pass.

Claude measured how far a sender's rate can move from the chip's before
uart_rx.s loses bytes, in the model and on the RTL. It confirmed the planning
session's numbers and its explanation, and corrected one point: 64 bytes hide a
slip of one clock per frame, so the limit for an unending stream is lower than
64 bytes show. The program is unchanged.

Claude wrote test/test_sigrok.py: eight tests that record the pins of each bus
into a small VCD file and have sigrok-cli decode it with sigrok's uart, spi and
i2c decoders. Everything the decoders print is compared with tables in the test.
It added the module to test/Makefile and sigrok-cli to the packages that
.github/workflows/test.yaml installs. In the scratch copy it ran the tests
against 79 changed programs, 31 decoder settings and 10 changes to the bench or
the VCD file.

On my programs as shipped, neither tool disagrees with our tests, the model or
the docs. Claude reported the limits of both tools, and gaps in our own tests
that the broken versions showed. The main ones are in docs/decisions.md, marked
open. None of them is fixed in this commit.

Partway through, WSL restarted and the scratch copy was lost. Claude's reading
is that one of its own measurements ran the machine out of memory. The
repository was not affected, and Claude repeated the lost runs.

A second independent review session then checked the work before I committed it.
It reran the three suites, rebuilt a sample of the broken versions (31 UART
programs, 25 SPI and I2C programs, 3 decoder settings and the bench cases) and
reproduced the four main findings. Everything it reran matched Claude's report,
and its verdict was that the tests are fit to commit. It found two things the
report did not have. Four more loops in test/test.py pop a FIFO until it is
empty with no bound, and no test there or in test/test_spi_cocotbext.py has a
timeout. And the I2C finding is worse than reported: after a NACK, the bytes
left over go out as a new frame. Neither is fixed in this commit.

Claude drafted the entry in docs/decisions.md and this one, and I typed them in.

Totals now: 105 Python tests, 15 engine tests, 40 chip tests, all passing.

## 12-06-2026

The second review of 12-05 ended with a prompt to bound the waits it had found
in the older chip tests. I ran it in one Claude Code session. Only test/test.py
and test/test_spi_cocotbext.py changed, and I ran every git command.

Claude bounded the four loops in test/test.py that popped a FIFO until it was
empty. Each now stops one byte past the most that may be there. It gave all 21
tests in test/test.py and the one in test/test_spi_cocotbext.py a timeout of
about three times the passing time, in whole milliseconds.

Claude made three choices the prompt did not spell out. The I2C read loop had no
check of its own, so it added an assertion after the loop that names the round
and prints the popped bytes. cocotb cuts a list used as an assertion message to
six items, which hid the extra byte, so it made five messages strings. And it
set the I2C read test to 4 ms, not 3, because at 3 ms a bare timeout would
replace the test's own message for a stuck round. I kept all three.

In a scratch copy outside the repository it changed uart_rx.s so that it never
stops pushing. The old tests hung in the overflow test. The new ones end in 48
seconds with 6 failures, all assertions and none a timeout. With src/project.v
changed in a scratch copy so that a pop never empties the RX FIFO, all four
loops end on their bound.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

Totals unchanged: 105 Python tests, 15 engine tests, 40 chip tests, all passing.

Later the same day, in a new Claude Code session, I had the four findings of
12-05 fixed. The outside-checks session of 12-05 found them. A planning session
then reproduced each one in a scratch copy of its own, read up on how far off
rate a UART receiver should follow a sender, proposed the fixes and wrote the
prompt. I chose among the options it gave me.

I set the rules. The new tests come first and run on the unchanged program
before it changes. Only the files the prompt names change, and nothing under
src/, docs/ or .github/. Expected values are tables in the tests. Broken
versions of a program exist only in a scratch copy outside this repository. I
run every git command.

Claude did the work in one session while I was away. It changed two programs,
both of which Claude wrote on 11-21. In programs/uart_rx.s the PUSH now sits
directly above the WAIT and the first delay is one tick shorter. In
programs/i2c_master.s one new word halts the program behind the STOP when a NACK
leaves bytes of the frame unsent. The new program text for both came from the
planning session. Claude confirmed its tick counts and its reasoning about Y in
a trace of the model before relying on them, and wrote both headers.

Claude wrote 45 Python tests and 6 chip tests. tests/test_uart_tolerance.py pins
the edges of the receiver's window and the rate as shipped. Seven tests in
tests/test_model.py and one in test/test.py cover a write after a NACK.
tests/test_spi_master_miso.py puts a simulated device of our own on the four SPI
master programs and pins how long it may take to answer.
test/test_spi_master_cocotbext.py runs the same four programs on the chip
against the loopback and three device models from cocotbext-spi 0.6.2, and
test/test_uart_cocotbext.py gained a sender 3 % off the chip's rate and a check
of the bit length on TX. Claude also made decode() in mockingbird/i2c.py raise
on a START with no STOP, added two one-bit wires to test/tb.v, and made the two
edits to existing tests that the program changes force: the delay strings in
tests/test_probe.py and the word count in tests/test_asm.py.

Before each program change Claude ran the new tests on the old program. Of the
21 Python tests for the UART receiver and the I2C write, 10 failed, and so did
the chip tests for the sender off rate and for the NACK. The other 11 passed
before the change and show nothing about the fix. The SPI master programs are
unchanged, and their 28 new tests passed on them as shipped.

In the scratch copy Claude ran both suites against 8 changed UART programs, 4
changed I2C programs and 7 changed SPI master programs, and the four shipped SPI
master programs against a device of every mode. Each of the 19 fails at least
one test. Claude reported what the new tests and the outside devices still
cannot see, and the main points are in docs/decisions.md.

Every number of the planning session that Claude checked held, with three
exceptions that change no result. The Python suite takes 11.7 s here, not 9. A
device test costs 0.38 to 0.48 ms of simulated time, not 0.45. And the sender at
117,647 baud has a bit of exactly 425 clocks at 50 MHz, not a fraction of a
clock. Claude did not run the bit lengths between the edges at CLKDIV 54.
Claude's own simulated SPI device was wrong on its first run: it took the time
from reset to the program's first instruction for a frame. Claude fixed the test
and left the programs alone.

Claude listed the lines in docs/ that the changes make out of date, and drafted
this entry and the one in docs/decisions.md. I typed them in.

Totals now: 150 Python tests, 15 engine tests, 46 chip tests, all passing.

## 12-07-2026

I asked Claude for the tradeoffs between a 50 and a 60 MHz clock. It read the CI
logs of the hardening runs, Tiny Tapeout's and IHP's pad documentation, the
competition page and every program and planned protocol in the repo, and gave me
pros and cons with a recommendation of 50 MHz. It changed no file. The slack
figures are from my 12-03 runs; Claude confirmed from the logs that today's
layout is the same. I made the decision. Claude drafted the entry in
docs/decisions.md and this one, and I typed them in.

## 12-08-2026

I downloaded Microchip's Verilog model of the 24LC256 EEPROM from Microchip's
page for the part. Its header reserves all rights, so I made the decision that
it stays outside of the repository, and I set the rules for the work: which five
files may change, no git beyond status, diff and check-ignore, broken variants
only in a scratch copy, and neither side adjusted if the EEPROM model disagrees
with our tests, our model or the docs.

A planning session in my Claude project read the EEPROM model and the datasheet,
tried the model against the RTL in its own scratch copy and wrote the prompt for
the build: the bench, the six tests and what each has to show, and its findings
as claims to check.

Claude wrote test/tb_eeprom.v, test/test_i2c_eeprom.py, the eeprom block in
test/Makefile, the two commands in .github/workflows/test.yaml and the line in
.gitignore. It read the EEPROM model and copied no line of it. It chose the
cells and bytes in the tables, the helpers and timeouts. No program, no RTL and
no existing test changed.

In a scratch copy Claude ran the new tests against 13 changed I2C programs, 3
changed host sequences and 7 wrong bench settings, and for each changed program
also the Python suite and the I2C chip tests. 11 of the 13 programs fail at
least one of the eight results. The two that pass are timing faults, which the
EEPROM model cannot see under Icarus 12.0 and which the Python suite catches.
One of Claude's tests was loose: a pump whose START does not let SDA go first
passed all eight results. Claude tightened the current address read and ran all
23 variants again. Claude also measured the smallest dividers that work against
the EEPROM model, the bus times at the 400 kHz dividers, and that Icarus prints
no timing message at CLKDIV 2. What the check cannot see is in
docs/decisions.md.

Every claim of the planning session that Claude checked held, with five
differences that change no result. The eight results take 25.6 ms of simulated
time and 100 s here, not 24.3 ms and about three minutes. The simulator does
about 257,000 ns per second here, not 140,000. The first ACK of the busy device
came 5.047 ms after the STOP and after 52 refused polls, not 5.111 ms and 44. At
CLKDIV 2 i2c_master.s holds SCL high for 280 ns, not 240. At CLKDIV 6 the pump's
read was wrong from the first data byte, not from the third.

Claude listed the lines in docs/ that the check makes out of date, and drafted
this entry and the one in docs/decisions.md. I did the git and typed the entries
in.

Totals now: 150 Python tests, 15 engine tests, 46 chip tests, all passing, and 8
results against the EEPROM model, which are skipped where the file is absent.

## 12-09-2026

The EEPROM check of 12-08 left a gap open: a pump that reads SDA too early
passed everything CI runs. I asked for it to be closed, under the rules I set
for the outside checks. A planning session in my Claude project (Claude Fable
5.2; its first minutes, on Claude Opus 5.5, only read files) reproduced the gap,
found that one delay is not enough and that the write program has the same hole,
and wrote the prompt.

I started the build on the night of 12-08 in one Claude Code session (Claude
Fable 5.2). Claude wrote the delay of Target in mockingbird/i2c.py, 16 Python
tests and one chip test, and moved the body of the existing read test in
test/test.py into a helper that both chip tests use. No program and no RTL
changed. In scratch copies it ran 26 changed versions of the two programs. It
corrected two claims of the planning session that matter: a delay of 48 clocks
puts the level on SDA 980 ns after SCL falls, not 960, and the prompt's tests
missed a late look that does not wait for SCL, so Claude added two tests for it.
Its other corrections change no result.

Claude listed the lines in docs/ that this makes out of date, and on 12-09 it
wrote the new wording into docs/flexibility-probe.md and docs/i2c-read-brief.md.
It drafted this entry and the one in docs/decisions.md. The drafts were long for
the change, so I had the planning session shorten them. I did the git and typed
the entries in.

Totals now: 166 Python tests, 15 engine tests, 47 chip tests, all passing, and 8
results against the EEPROM model, which are skipped where the file is absent.

## 12-10-2026

After the merge of 12-09 I brainstormed the next steps. A planning session in my
Claude project read the repository and the competition page again and gave me an
ordered plan to the deadline. It pointed to a sentence on the page that the
repository does not mention, that designs which make the most of the area are
favored, and asked whether to change the chip. I chose a trial first: 64 words
of program memory, and 16-byte FIFOs on top, as two branches.

The planning session made both edits in a scratch copy of its own, checked that
its new tests fail on seven broken versions of the first edit (five of them pass
every test main has) and four of the second, estimated the area from a synthesis
without placement and wrote the prompt. That night I ran the prompt in one
Claude Code session. Claude made both edits, 15 lines of RTL for the memory and
src/fifo8.v for the FIFOs, wrote three tests, and marked the 16 tests written
for 4-byte FIFOs as expected failures. The edits are throwaway: if I change the
chip I'll write the RTL myself. I made the two branches and pushed them.

On 12-10 the planning session read both hardening runs from the job logs,
compared them with main's run and reported. Its area estimates, 52% and 60%,
were about 3 points below the measured 54.9% and 63.2%. It could not download
the runs' reports so the entry in docs/decisions.md has no slack figures. It
recommended 64 words first and the FIFOs after, each dropped if its not merged
and hardened by 12-27, and I took that.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

Totals on main are unchanged: 166 Python tests, 15 engine tests, 47 chip tests,
all passing, and 8 results against the EEPROM model, which are skipped where the
file is absent.

## 12-11-2026

The first change decided on 12-10 is on the branch isa/depth64: 64 words of
program memory. A planning session in my Claude project gave me the steps and
wrote the prompt for Claude Code. I wrote the RTL myself, 15 lines in
src/engine.v and src/project.v, and it passed the three suites, the trial's two
tests among them.

In one Claude Code session Claude read my RTL against the prompt's list, which
follows the trial's edit, found that it matches on every point and has no lint
warnings, and did not edit it. It took the trial marking out of the two tests,
added five Python tests, ran the four suites, and ran seven broken versions of
my edit and two broken models in scratch copies. It wrote the new section of
docs/isa-v1.md. It found that two chip tests had come close to their timeouts,
which the prompt had not foreseen. I had it raise them and correct the lines the
change made stale in the docs, the Python package and test/test.py, and one
comment line of programs/i2c_master.s, whose assembled words are unchanged. I
changed the comment in src/engine.v myself.

It also downloaded the reports of the three hardening runs of 12-10, which the
planning session cannot reach, and read the slack, the longest paths and the
nets behind the warnings. It suggested setting MAX_TRANSITION_CONSTRAINT and
MAX_CAPACITANCE_CONSTRAINT a little under the library limits. The planning
session read LibreLane's source at the flow's version and advised against it,
for the reason in docs/decisions.md, and I left src/config.json alone.

The planning session read the hardening run of the branch from the job logs and
found it the same as the trial run in every figure the log shows. Claude drafted
this entry and the one in docs/decisions.md, and I typed them in.

Totals now: 171 Python tests, 16 engine tests, 48 chip tests, all passing, and 8
results against the EEPROM model, which are skipped where the file is absent.

## 12-17-2026

The second change decided on 12-10 is on the branch isa/fifo16: 16-byte FIFOs.
On 12-11 a planning session in my Claude project tried it in a scratch copy with
the trial's FIFO. It found which tests fail and which pass but no longer fill a
FIFO, ran eleven broken FIFOs through the chip tests, and tried a bench for the
FIFO alone. From that it gave me the steps and wrote the prompt for Claude Code.
I wrote the RTL myself, in src/fifo8.v. With it the suites failed in exactly the
sixteen tests the prompt names.

Claude Code did the prompt's eight parts in three sessions, because the first
read whole test logs and ran out of room after two parts. Claude read my RTL
against the prompt's list, found no fault and no lint warning, and did not edit
it. It wrote test/test_fifo.py with its Makefile branch and CI lines, added the
trial's chip test, reworked the sixteen tests and checked them against FIFOs of
half the size. For the 30 tests that had lost their full FIFO it decided whether
that was their point, brought it back in two, and wrote one new chip test for
the SPI target. It found two tests against the EEPROM model with the size built
in, which the planning session could not see, and reworked them. It set ten
timeouts by the rule, ran eleven broken versions of my FIFO in scratch copies,
and edited docs/info.md, docs/isa-v1.md, docs/flexibility-probe.md, one item of
docs/spi-target-brief.md and the stale comments in the tests.

It also found that the two I2C pump tests would now time out before their own
message for a stuck round, and left the choice to me. The planning session
recommended 12 and 5 ms, and I had Claude Code set them.

The planning session read the pushed commit and the hardening run of the branch
from the job logs, which do not show the nets behind the warnings. On 12-18 a
Claude Code session downloaded the run's reports and read the slack, the longest
path and the nets, and changed nothing. The planning session's prompt had
expected the nets in my FIFO; Claude Code found them in the read of the program
memories and in pc + 1. The planning session still advised leaving
src/config.json as it is, and I left it. Claude drafted this entry and the one
in docs/decisions.md, and I typed them in.

Totals now: 171 Python tests, 6 FIFO tests, 16 engine tests, 50 chip tests, all
passing, and 8 results against the EEPROM model, which are skipped where the
file is absent.

## 12-18-2026

After the RTL freeze a planning session compared the protocols on the
competition page with docs/flexibility-probe.md and recommended SWD run by the
engine. I took SWD for myself and asked Claude to write the two runners-up, an
I2C target and an MDIO controller, with no involvement from me, as long as it
proved they work. Claude wrote the first programs on 11-21 and 11-23, but since
the WS2812 program of 11-25 I have written each new program myself, and these
two are the exception.

Claude wrote programs/i2c_target.s and programs/mdio_controller.s, their bench
code in mockingbird/i2c.py and mockingbird/mdio.py, all of their tests and rows
16 and 17 of docs/flexibility-probe.md, in a scratch copy in its cloud
container. It ran the four suites as CI does, ran 30 broken versions of the
target and 20 of the controller there (they are not in the repository), and
checked both against cocotbext-i2c's controller and sigrok's decoders. Its first
target failed when the host cleared it mid-traffic, so it rewrote it. A second
Claude session reviewed both patches and found an unstated limit of the target,
which is now stated and tested. The patches waited for the random tests of
12-20; see that entry.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

## 12-20-2026

The random tests of the RTL against the model are on the branch
verify/random-rtl. On 12-17 a planning session in my Claude project built rough
versions of both tests in a scratch copy, with 73 broken versions of the RTL to
measure them against, and found findings 1 to 3 of docs/decisions.md there. From
that it wrote a prompt in four stages, one Claude Code session each.

I ran the four sessions on 12-19 and 12-20 and passed each report back to the
planning session. Stage 1 wrote test/test_engine_random.py and ran 36 broken
engines against it, 6 of them its own. Stage 2 wrote test/test_random.py,
confirmed the three findings on my RTL and listed the timing rules it had to
take from src/project.v. Stage 3 ran 93 broken versions, 73 from the prompt and
20 that the sessions added, and chose the seeds. Stage 4 added the CI lines, ran
every suite and wrote the PR text. I wrote none of the test code and changed no
RTL. The broken versions and the reports stay on my machine.

The planning session read the pushed commit and the runs, and wrote the lines
for docs/isa-v1.md from the RTL and the two tests. Reading src/project.v for
them it found finding 4, showed it in a scratch simulation and wrote the three
lines that fix the bench, which I applied as a patch. What to do about each
finding was my decision. Claude drafted this entry and the one in
docs/decisions.md, and I typed them in.

Totals with the random tests: 171 Python tests, 17 engine tests, 6 FIFO tests,
51 chip tests, all passing, the long random run in CI, and 8 results against the
EEPROM model, skipped where the file is absent.

Later the same day, the planning session rebuilt the two patches of 12-18 to fit
on top of the random tests. I applied them after the bench patch on the branch
programs/i2c-target-mdio, ran the suites, read both programs and pushed.

Totals now: 318 Python tests, 17 engine tests, 6 FIFO tests, 56 chip tests, all
passing, the long random run in CI, and 8 results against the EEPROM model,
skipped where the file is absent.

## 12-21-2026

On 12-18 a planning session wrote docs/swd-brief.md for the SWD host program I
had picked for myself, and a prompt in three stages for Claude Code. It tried
the contract on the RTL against OpenDAP with scratch programs of its own, which
it did not give me. Its first one was wrong, a read one clock edge short, and
only OpenDAP showed it; that is why the brief counts edges and the simulated
port is strict. The pins, the host commands and the 400 ns of target delay are
its proposals, which I took.

On 12-21, in two Claude Code sessions, Claude wrote the simulated debug port and
decoder in mockingbird/swd.py, all the tests, test/tb_swd.v and the lines in the
Makefile and the workflow, and put OpenDAP's four files in test/opendap/ with an
eight-line fix. It proved the tests with scratch programs of its own outside the
repository: six correct ones pass and 37 broken ones each fail. The first
session broke a rule of the prompt once: a tool output showed about 25 lines of
one of its scratch programs. I did not use anything from them.

I wrote programs/swd.s myself from the brief and chose the T values. A third
session then ran it, measured its times, broke it in 34 ways and checked it
against the brief line by line. It changed nothing in the program. It gave the
port the READOK bit that OpenDAP has and rewrote row 8 of
docs/flexibility-probe.md. Of its remarks I took the one on the missing header
comment, which I then wrote.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

Totals: 390 Python, 17 engine, 6 FIFO, 59 chip and 10 OpenDAP tests pass; the 8
EEPROM results pass here and are skipped in CI.

## 12-22-2026

programs/jtag.s and programs/ps2_rx.s are Claude's, from the probe of 11-23, and
had one model test each. A planning session checked what existed, tried both on
the RTL in a scratch copy, JTAG against Hazard3's debug transport module, and
wrote a prompt in two stages for Claude Code. Its scratch run found the 40 ns
that TDO gets at CLKDIV 1 and the fault in sigrok's ps2 decoder.

In two Claude Code sessions Claude wrote mockingbird/jtag.py and
mockingbird/ps2.py, all the tests, test/tb_jtag.v and the lines in the Makefile
and the workflow, copied Hazard3's five files into test/hazard3/ unchanged, and
rewrote rows 7 and 9 of docs/flexibility-probe.md. It proved the tests with 53
broken versions of the two programs in scratch copies. It changed no program.

I wrote no code for this. I ran the sessions, read both reports and decided to
leave jtag.s at CLKDIV 1 with the limit stated. The planning session then worded
the new header comments of the two programs from the findings, and I applied
them: comments only, no assembled word changes.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

Totals: 500 Python, 17 engine, 6 FIFO, 61 chip, 21 Hazard3 and 10 OpenDAP tests
pass; the 8 EEPROM results pass here and are skipped in CI.

## 12-23-2026

On the night of 12-22 I had Claude run seven stress jobs in the cloud on a clone
of main at d8a697d, with no pushes: wrong edits to the RTL, random soaks, a
hostile host, formal proofs, an audit of the RTL with the spec set against the
tests, every program's timing against its published specification, and the
repository against the competition rules. They found no fault in the RTL. Their
reports are outside the repository. A planning session turned the findings into
a fix plan and four prompts for Claude Code, and put four questions to me.

I was away on 12-23, so Claude ran the prompts on my laptop through a remote
session that I allowed before I left, each stage in a fresh Claude Code session
and each branch in a git worktree of its own. I answered the four questions from
my phone, read the reports in the evening and made every commit.

For the assembler, one session changed mockingbird/asm.py, which has been
Claude's code since 11-21, added 68 cases to tests/test_asm.py and wrote the
section Assembler checks in docs/isa-v1.md. It compared the words of all 15
programs before and after and ran the new tests against the old assembler. I
decided that a delay in hex is accepted and not refused. I wrote no code for
this.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

Totals: 568 Python, 17 engine, 6 FIFO, 61 chip, 21 Hazard3 and 10 OpenDAP tests
pass.

Later the same day, on the branch docs/timing-claims, four more of those
sessions worked on the timing findings. Claude wrote the slow rise in
mockingbird/i2c.py and tests/test_i2c_rise.py, every added sentence of
docs/isa-v1.md and docs/info.md with the table of external hardware, and the
changes to rows 3, 4, 5, 6, 14 and 16 of docs/flexibility-probe.md and their
notes. It read the datasheets it cites and ran the overnight timing scripts
again on my checkout, so every figure in the probe page was produced again that
day. The sentences on the host port in docs/isa-v1.md still rest on the
overnight numbers.

I decided three things: the host limit stays at 4 clocks with a board rule of 8
clocks low, the pump's divider goes up, and ws2812.s stays while the page names
the datasheet it meets. That the SPI controllers keep CLKDIV 1 with the limit
stated was carried over by the planning session from my jtag.s decision of
12-22, and I agreed when I read it. I changed .cfg CLKDIV in programs/i2c_pump.s
from 36 to 40 myself, from the measured table. Claude then changed one entry of
the table in tests/test_i2c_read.py and three lines of the tables in
tests/test_i2c_rise.py.

Claude worded new header comments for its own programs, the four SPI
controllers, i2c_target.s and i2c_master.s, and I pasted them: comments only, no
assembled word changes. For my own programs it listed the facts and left the
wording to me.

Claude drafted this part and the entry in docs/decisions.md, and I typed them
in.

Totals: 510 Python and 61 chip tests pass, and the 8 EEPROM results pass here
and are skipped in CI. The engine, FIFO, Hazard3 and OpenDAP benches last ran
before the divider changed (17, 6, 21 and 10 pass); no file they use changed
after that.

Later the same day, on the branch tests/overnight-holes, four sessions wrote
tests for the holes the stress jobs found. Claude wrote test/test_reach_chip.py,
test/test_promises_chip.py, test/test_host_timing_chip.py and
test/test_promises_long.py, their lines in test/Makefile and the workflow, and
the change of reset() in test/test.py from 5 clocks to 8. It worked every
expected value out from the spec text and proved the tests with 100 wrong edits
to src/ and the assembler in scratch copies. One subagent ran 30 of those edits
and returned the table, which the session checked.

The planning session's prompt named the wrong rows of the overnight tables for
six groups of tests, and one of its sentences on reset went against
docs/isa-v1.md. The first session on those tests noticed the rows, the planning
session corrected the prompt, and each later session looked every row up in the
tables before it wrote one down.

I wrote no code for this and it needed no decision from me. I ran the last stage
myself, read the three reports and made every commit.

Claude drafted this part and the entry in docs/decisions.md, and I typed them
in.

Totals: 500 Python, 17 engine, 6 FIFO, 82 chip, 5 long-module, 21 Hazard3 and 10
OpenDAP tests pass.

Later the same day, on the branch programs/onewire, I wrote the 1-Wire program.
On 12-22 a planning session had written docs/onewire-brief.md for it, and a
prompt in stages for Claude Code. It tried the contract first with a scratch
program of its own, which it did not give me: in the model, under sigrok's
decoders and on the RTL against the slave model of sockit_owm. The pad, the two
host commands, the table of eleven times and the rise time of the wire are its
proposals, which I took. I agreed to LGPL code under test/ for the outside
device.

On 12-22 and 12-23, in four Claude Code sessions, Claude wrote the simulated
wire, device and decoder in mockingbird/onewire.py, all the tests,
test/tb_onewire.v and the lines in the Makefile and the workflow, and put
sockit_owm's files in test/sockit_owm/ unchanged. It proved the tests with
scratch programs of its own outside the repository: three correct ones pass and
31 broken ones each fail. No report or output showed me one. Two of the sessions
were cut off, one when its context ran out and one at my usage limit, and each
was finished by a fresh session from the report it left. The sessions corrected
the planning session's brief: one time in its table was a rise time short, and
two sentences on the pad's level and on CLR were unclear. They also found a
fault in their own chip test through one of the broken programs and fixed it.

I wrote programs/onewire.s myself from the brief and chose both CLKDIVs. A last
session then ran it, measured its times, broke it in 29 ways and checked it
against the brief line by line. It changed nothing in the program. It made four
small changes that the planning session had decided (three sentences of the
brief, and a chip session that starts with the pad's level left at 1), shortened
that session by two bytes to keep its gate-level time, and rewrote row 15 of
docs/flexibility-probe.md. Of its remarks I took the one on the header comment,
which I then wrote.

Claude drafted this part and the entry in docs/decisions.md, and I typed them
in.

Totals: 638 Python, 85 chip and 7 sockit_owm tests pass on the branch rebased on
main. The engine, FIFO, Hazard3 and OpenDAP benches were not run again after the
rebase.

## 12-25-2026

On 12-22 a planning session wrote docs/uart-fast-brief.md for the fast UART
pair, which I had kept for myself on 12-03, and a prompt in three stages for
Claude Code. It tried the contract first with scratch programs of its own, in
the model and on the RTL, and did not give them to me. The 3 % each way, the
pins and the limit of 16 words are its proposals, which I took. The brief names
9 ticks at CLKDIV 6 from the probe of 11-23, points to the shipped pair as the
starting point and to the inequalities in the header of programs/uart_rx.s as
the method, and asks where the spare tick should go.

On 12-25, in the first two stages, Claude wrote tests/test_uart_fast.py,
test/test_uart_fast_chip.py and its line in test/Makefile. It proved the tests
with scratch programs of its own outside the repository, which I never saw.

I wrote programs/uart_tx_fast.s and programs/uart_rx_fast.s myself from the
brief, with their headers. They keep the instructions and the order of the
shipped pair, which Claude wrote; the delays, and with them where the receiver
reads each bit, are mine.

The last session ran them that night, into 12-26. They passed every test on the
first run with no hint, and it changed nothing in them. It measured the
receiver's window, compared every number of my headers with it and pinned the
window in a table with one test. It broke my programs in twenty ways in scratch
copies; one subagent ran those and returned the totals, which the session
checked against the logs. It rewrote row 2 of docs/flexibility-probe.md,
corrected one cell of its second table, which gave the full RX FIFO as 4 bytes,
and filled in "Check your work" in the brief. Its review of my programs is
findings and questions, with no line rewritten. I have changed nothing in the
programs since I wrote them.

Claude drafted this entry and the one in docs/decisions.md, and I typed them in.

Totals: 671 Python and 90 chip tests pass on the branch rebased on main. The
engine, FIFO, long-module, Hazard3, OpenDAP and sockit_owm benches were not run
again after the rebase.

## 12-28-2026

On 12-27 I had asked Claude to queue more verification until the CRC instruction
was in: a proof that the hardened netlist does what the RTL does, a proof that
the Python model and the RTL are the same machine, a proof of the SPI host port
from its pins, and the wrong edits again for the new RTL. In one cloud session
Claude wrote everything in verification/model/ and verification/netlist/, and in
verification/formal/ the proof of the host port (host_pins.v, host.sby,
mutants_host.py) and the 26 broken designs for the CRC instruction. It also
wrote harmless.py in verification/wrong-edits/, the section "Rules for the
host's pins" at the end of docs/isa-v1.md, the new steps of
.github/workflows/formal.yaml, .github/workflows/netlist.yaml and the changes to
the READMEs.

A trial by another Claude session on 12-27 had shown that the proofs of the
model and of the host port were within reach. Claude checked that trial's
scripts and wrote its own from the start, for the whole chip and not only the
engine.

Claude generated the wrong edits for src/ with the CRC instruction, 2,347 in
place of 2,175, and ran them against the test suites, about 16 hours of machine
time. The reasons for the 14 edits that are left are Claude's reading of the
RTL.

A second session, also Claude, reviewed all of it: it applied the patches to a
copy of its own, ran the proofs and planted faults of its own. It found four
holes in the proof of the model, one in the proof of the netlist and one in
harmless.py, and it asked for changes in the wording of the spec, of the READMEs
and of these entries. The first session made them, and found the hole of the
netlist's proof in run_edits.py too. I got all of it as a pull request.

Claude drafted this entry and the one of the same date in docs/decisions.md.

Totals: no test was added or changed. On the branch the 1,985 Python, 26 engine
and 114 chip tests pass, and so do the proofs.

Later the same day, the test job. On 12-27 I had asked Claude what would speed
up the work, and one of its proposals was to run the test suites side by side.
I said yes, on the condition that no corner is cut: everything still runs and
everything is still verified. In a cloud session Claude wrote
test/run_all.py, its tests in tests/test_run_all.py and the change in
.github/workflows/test.yaml. To show that nothing is lost it compared the old
job and the new one test by test, planted a failing test in every suite, and ran
the wrong edits of verification/wrong-edits again that the order of the benches
could matter for.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Later the same day, fixes in two programs from two checks by sessions of Claude.
One read the documents of 27 programs' protocols and wrote down what the pins
should do before it opened a program, except for eight that it had opened
already. Another ran the wrong versions of all 59 programs and found the two
pads that programs/usb_rx.s kept driving and the speed that
programs/quadrature.s did not reach.

A third session, the one that wrote the two programs, measured each finding
again with scripts of its own and wrote the changes. For the encoder it tried
longer walks and came to 8 ticks where the other had said 7. For the listener it
found a cure in one word where the other had two. It wrote the new first word
and the shorter start loop of programs/usb_rx.s, both headers, notes 12 and 36
and their rows, eleven tests, one line in tests/test_wrong_programs.py and the
reasons in the two lists of wrong versions.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Later the same day, two more chip tests and the wrong edits. Claude wrote the
two tests at the end of test/test_host_timing_chip.py for the four wrong edits
in verification/wrong-edits that were gaps in the tests. It wrote the edit list,
its results and the READMEs again, for these tests and for the two comments that
came back to src/engine.v. It tried both tests on the four edits and on twelve
more that change a reset value, and on a netlist of the CRC chip from a trial
layout. It ran the 84 edits again for which another test could now be the first
to fail.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 2 new chip tests. 2,008 Python, 26 engine and 116 chip tests pass.

Later the same day, two more findings of the comparison with the protocols'
documents. The session of Claude that wrote programs/pulse_width.s and
programs/pdm_rx.s looked at three more HC-SR04 documents and agreed with both.
It wrote the changes to the two headers, to notes 28 and 39 of the probe and to
the description in mockingbird/pulse.py, where the 38 ms without an echo are now
gone, and the reasons in the two lists of wrong versions.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Later the same day, 10 Mbit Ethernet. I had asked Claude for a last look at what
the competition page names and the chip does not do. In a cloud session it tried
frames on the unchanged chip, against row 13 of its own probe, and they went
through. It told me that what it had said before was wrong, and I said yes to
programs for the repository.

Another session wrote programs/eth_tx.s, mockingbird/ethernet.py,
tests/test_eth_tx.py, test/test_eth_tx_chip.py, the reasons in the two new lists
of wrong versions, and the changes in the probe, docs/info.md, the header of
programs/link_pulse.s and tests/test_wrong_programs.py. It started from the idea
of the first session's trial and wrote the program anew. The check from outside
is sigrok's decoder. The numbers of the standard are from web pages, a data
sheet and a patent that Claude read. Nobody read the standard itself.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

The receiver followed the same evening, from the same session:
programs/eth_rx.s, tests/test_eth_rx.py, tests/test_eth_port.py for both
programs on one chip, test/test_eth_rx_chip.py, two functions in
mockingbird/ethernet.py, the list of its wrong versions, one line in the header
of programs/eth_tx.s, and the lines in the probe and docs/info.md. sigrok's
decoder reads the frames that come in and those that go out. Once, outside the
repository, Claude gave the ARP and ping frames of the chip test to scapy, a
packet library: it takes the two answers for answers to the two requests.

Claude then had a second session of its own check both programs. That one got
the protocol and the two files, and not the tests or how the programs came
about. It read public pages on 10BASE-T first, wrote down what the line has to
look like, and then tried the programs against that. What it found is in
docs/decisions.md. Its scripts are not in the repository. A third session then
reviewed the pull request, as one does for each pull request of Claude's. It
found two things that no file said: how long the receiver does not hear after a
frame that came in, and that frames which are too short reach the host. Claude
measured the first, added four tests and wrote both into the header, the probe
and the entry.

Claude drafted this part and its entry in docs/decisions.md too, and opened the
pull request.

Later the same day, recordings of real devices. Claude had proposed more checks
of the programs that exist, and I said yes. In a cloud session it picked 32
recordings from sigrok-dumps, the example files of the sigrok project, 31 of
real devices and one of LIN frames from a generator, and wrote
mockingbird/player.py, tests/test_player.py, tests/test_recorded_devices.py,
test/test_recordings_chip.py and tests/recordings/README.md. The reader of the
files, mockingbird/recording.py, and its test were written by another session,
for the PS/2 receivers. This one made them take two older kinds of file.

It compared the player with the model in 4,080 random programs and read every
file with a second reader. It ran all one-fault versions of the 16 programs
against the recordings alone, to see that the new tests can fail. It played
many more recordings than it kept, found a fault in programs/i2c_target.s and
wrong numbers for Qi that way, both of them Claude's work, and left them for a
pull request of their own.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 74 new Python tests and 1 new chip test. 2,186 Python, 26 engine and
120 chip tests pass.

Later the same day, I asked Claude for more checks on the code it writes, to
be sure that it is good. It proposed three. This is the one on numbers. In a
cloud session Claude wrote verification/numbers/check.py, its README and
tests/test_numbers.py, and ran every suite. The script found three
wrong numbers in docs/flexibility-probe.md, all in rows that Claude had
written: the size of programs/i2c_target.s, the size of
programs/uart_rx_parity.s, and the wrong versions of programs/rc5_rx.s that
are caught. Claude corrected the three sentences. It also found fourteen rows
whose count of wrong versions is not what the tool makes today, and left
them, because the right numbers need a new run.

On 12-29 a second Claude session that had not written the script reviewed
the pull request. It put wrong numbers into sentences worded in other ways
than the script expected, and the script stayed green: Claude's README had
said that such a number is an error, and it was not. Claude widened what the
script reads, made what it cannot read an error, and wrote a test for each
wording the review named. Claude drafted these two paragraphs and the entry
in docs/decisions.md.

Totals: 28 new Python tests. 2,313 Python, 63 engine and FIFO and 120 chip
tests pass.

Later the same day, another of the three checks I had asked Claude for. In a
cloud session Claude chose six of its programs and, for each, wrote down what
the protocol's documents say and a sheet with the pins and the host's bytes.
Three of these texts came from the files of the earlier check of programs
against their specs, three from documents it read for this: Bosch's CAN
specification 2.0, a page on the PS/2 protocol and NXP's UM10204. It then
started six subagents, three at a time, each in a folder with those texts, the
ISA documents, the assembler and the model, and with the instruction to open
nothing else. Each wrote the program again with tests and notes of its own.
The session wrote verification/two-writers/compare.py, ran both programs of
each pair through it, wrote the README and tests/test_two_writers.py, and ran
every suite. On 12-29, before the pull request, it also put 120 wrong versions
of the first programs into the comparison, to see that it notices them.

On 12-29 a second Claude session that had not written the comparison reviewed
the pull request. It found two inputs for which the comparison said "same"
and the first program fails: a short pulse on a UART line with a frame soon
after it, and a CAN receiver started in the middle of a frame. Claude's README
had said that every difference was outside the protocol, and that each
shortfall was stated in the program's header. Both were wrong. Claude widened
the comparison, gave both programs of a pair the same random input in the two
places where they had not had it, and rewrote the result: seven shortfalls of
the first programs, each with whether its header states it. It also counted
the 120 wrong versions again, by what the comparison itself says: 77. Nothing
in programs/ changed. Claude drafted these two paragraphs and the entry in
docs/decisions.md.

Totals: 18 new Python tests. 2,331 Python, 63 engine and FIFO and 120 chip
tests pass.

Later the same day, chip tests by a session that had not seen the chip. Claude
had proposed tests written from the spec alone, because the model and the RTL
could share a misreading of it, and I said yes. A cloud session got
docs/isa-v0.md, docs/isa-v1.md and docs/info.md, and for the mechanics of a
bench test/tb.v, test/Makefile and the class in test/test.py that sends a host
frame. It was told to open nothing else until its tests were done, and it kept a
list of every file it opened. It had also seen short notes of the project on
earlier checks of the chip, which said that they had found no fault.

From the text it wrote the list of promises in docs/promises.md, a second model
of the chip (test/spec_chip.py), a bench (test/spec_bench.py,
test/spec_dry_run.py) and the 81 tests. It tried the tests on the second model
and on 942 broken versions of it. Then it froze the files, wrote down their
hashes and ran the tests on src/. Only after that did it read the RTL, to see
what the chip does with the 15 sentences that were unclear, and ran the tests on
300 of the wrong edits in verification/wrong-edits. It wrote the section
"Sentences made exact" in docs/isa-v1.md, the list of blocks in docs/info.md and
the line in test/run_all.py.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request. On 12-29 a second session of Claude reviewed it. It found two sentences
of the new section without a test, and that the texts did not say the same
about what the writer had seen. Claude then added test/test_spec_only_added.py
(two tests, written after the RTL had been read), tests/test_spec_only_frozen.py
and the records of the runs in verification/spec-only/, and corrected the texts.

Totals: 83 new chip tests, in the long run. 2,336 Python, 63 engine and FIFO,
120 chip and 89 long tests pass, and so do the benches against outside models.

Later the same day, input edges that come between two clocks, the second half of
the checks that began with the recordings. A search for gaps had tried it that
morning, in a copy. It broke no program inside its stated limits, but it said
that one line about the SPI target in docs/flexibility-probe.md was wrong.
Claude was to write the tests and to correct the line.

It wrote tests/test_late_edges.py, which runs tests of the 48 programs that
look at a pin a second time, with late edges. To choose them it ran the tests of
those programs that way and read each one that failed: all but one hold a moment
or a last value to the clock, and that one gives the I2C target a setup time
60 ns under the standard's. Then it measured the SPI target on the RTL with a
controller whose clock does not move with the chip's, and the line was right:
the trial had counted one clock twice. So the line stays, and
test/test_spi_phase_chip.py now holds it in nanoseconds.

The Ethernet receiver was merged while this waited for its turn. Its tests have
the line in nanoseconds, and 26 of the 75 fail with the coin: each has a sender
that is off the chip's speed or edges moved to the limit, where the coin counts
a clock twice. Eight with a sender in step with the chip are in the table.

A second Claude session, which had not written these tests, reviewed the pull
request. It found no fault in a program. It found two tests in the table in
which no input moves, a last test that did not notice a missing row, and
sentences that said more than was true. Claude took the two tests out, made the
last test follow what each test loads into the chip, and corrected the
sentences.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 355 new Python tests and 1 new chip test. Every suite passes: 2,691
Python tests, 63 of the engine, the FIFO and the Arty wrapper, 121 chip tests,
89 in the long runs and 38 against outside models.

Later the same day, a tool that names an unknown line. Claude had proposed a
host script that takes what programs/capture.s measures on a line and says what
is on it, and I said yes. In a cloud session it wrote mockingbird/identify.py,
the tool; mockingbird/lines.py, which has capture.s and a host on a line and
draws the lines of the tests; tests/test_identify.py,
tests/test_identify_recordings.py and test/test_identify_chip.py; and
docs/naming-a-signal.md, with a note in the probe.

It wrote down how an answer is judged before it wrote the tool, froze the tool
before 893 recordings of the sigrok project were opened, wrote the right answers
for them from their notes, and ran it once: 51 wrong names. It looked at each,
repaired the tool twice, and reports the results side by side. The three
versions are the first three commits of the tool. The scripts for those
recordings and the table of right answers are Claude's too, and are not in the
repository. In scratch it measured the three clock numbers of the host port that
lines.py counts with on the RTL, in 5,292 frames.

On 12-30 a second Claude session that had not written the tool reviewed the pull
request. It found UART formats that the tool named wrongly every time, three
wrong answers that the page had counted as right, a rule that the code did not
keep as the page stated it, and that 15 of 28 one-line faults in the tool passed
every test. Claude made a fourth version of the tool, the fourth commit of the
file, wrote tests/test_identify_names.py, ran every table again and corrected
the page and both entries.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 104 new Python tests and 5 new chip tests. 2,795 Python, 26 engine and
126 chip tests pass.

Later the same day, the PS/2 receivers. A session of Claude that looked for what
the chip could still gain had played recordings of real devices to twelve of the
receivers, and found that the two for PS/2 lose their place when a PC holds the
clock low. It tried a cure of one instruction in each and proposed it, with
recordings as a test. I said yes.

Another session made the change. Before it touched the programs it read the two
chapters on the keyboard in IBM's book on the PS/2 and wrote down what a
receiver should do. It wrote the new instruction and the new headers of
programs/ps2_rx.s and programs/ps2_rx_parity.s. When it measured what a lost
clock edge costs with them, it added the wait for an idle line to
programs/ps2_rx_parity.s, which is more than I had said yes to. On 12-30 I was
shown that choice and left it to Claude, and the wait stays. It wrote
tests/test_ps2_inhibit.py, test/test_ps2_inhibit_chip.py, the tests of the wait
in tests/test_ps2_parity.py, the changes in twelve existing tests and the one in
the numbers check, note 9 of the probe with its row, and the reasons in the two
lists of wrong versions. The two recordings are neither Claude's nor mine:
tests/recordings/README.md says who added them to the sigrok project and under
which license they are.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request. On 12-30 a second session of Claude, which had not written the change,
reviewed it once. It found no fault in the two programs. It found that the texts
understated the price of the wait, that the test of programs/ps2_tx.s with a
receiver on the same wires gave a reason that was no longer true, and that the
table of what a lost edge costs could not be made again from the repository.
Claude corrected the texts and the two headers, added tests for each point, and
put the script behind the table, with its inputs and results, into
verification/ps2-lost-edge.

Totals: 64 new Python tests and 2 new chip tests. 2,859 Python, 63 engine and
FIFO, 128 chip and 89 long tests pass, and so do the benches against outside
models.

Later the same day, the two faults that the recordings had shown, both in
programs that Claude wrote. In programs/i2c_target.s Claude moved one word, so
that a STOP leads to the wait for the next START, and corrected a sentence of
the header that claimed too much. For Qi it measured the bits in the two
recordings, changed the CLKDIV in the header of programs/bmc_rx.s from 1500 to
1650, and changed the host's reader in mockingbird/bmc.py, which had asked for a
start bit that is not always there. It wrote the tests for both and added the
three recordings, which fail on the old programs.

It ran all one-fault versions of both programs again and listed those that no
test catches, with a reason for each, in verification/wrong-programs/passes. The
check with two writers had left a question open: whether anything of the I2C
target that a second session wrote blind,
verification/two-writers/i2c_target/second.s, should go into this one. Claude
played the recorded I2C buses into both and answered no, with the reason in
docs/decisions.md.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

On 12-30 a second Claude session, which had not written these programs and had
first written down from UM10204 and from Qi's definition what the pins should
do, reviewed the pull request once. It found no fault in the I2C cure. It found
that the new reader for Qi could read a right packet wrong, that one more case
is not seen by the I2C target, and three sentences that claimed too much. Claude
repaired the reader, added tests for both, and corrected the sentences;
docs/decisions.md has each.

Totals: 55 new Python tests. 2,914 Python, 63 engine and FIFO and 128 chip tests
pass, and so do the long runs and the benches against outside models.

On 12-30, three more kinds of test for the PS/2 receivers. I had pasted in a
review by another AI assistant of the change to the receivers, which asked for
them. The session of Claude that had made the change wrote one model test with
four cases, which takes each of the 198 clock edges out of each of the two
recordings in turn, and two chip tests. It measured the counts that the model
test holds the programs to. A review by another session of Claude found that the
first chip test passed whichever edge was left out and that one sentence on the
PC's pull was false; the first session repaired both and found the cause of what
the sentence had left out. No program changed.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 4 new Python tests and 2 chip tests. 2,918 Python, 63 engine and FIFO,
130 chip and 89 long tests pass, and so do the benches against outside models.

On 12-30, rules for a second AI reviewer. Claude looked into how Codex, OpenAI's
coding agent, can review pull requests here, and I decided to use it beside the
review by a second session of Claude. Claude wrote AGENTS.md, which tells Codex
what to report and what to leave alone. Another session of Claude reviewed the
file and found that it asked nothing about new tests or about a change to the
ISA documents; the first session repaired that. When this was written, no review
by Codex had run.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: no new test. 2,918 Python, 63 engine and FIFO, 130 chip and 89 long
tests pass, and so do the benches against outside models.

On 12-30, the header of programs/ps2_tx.s. The change to the PS/2 receivers had
left it with a reason that was no longer true. The session of Claude that made
that change wrote the header's new lines, took the sentences about the old
reason out of one test and out of note 10 of the probe, ran the 141 wrong
versions of the program and wrote a reason for each of the 28 that no test
catches. The list showed one hole, and it wrote a test for it. A review by
another session of Claude found one sentence here and in the probe that was
wrong and two in the header that said too much; the first session measured each,
corrected them and wrote one more test. No instruction changed.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 2 new Python tests. 3,244 Python, 95 unit, 152 chip and 107 long tests
pass, and so do the benches against outside models.

On 12-30, a third PS/2 receiver, programs/ps2_rx_timeout.s. I had pasted in a
review by another AI assistant of the change to the PS/2 receivers, which asked
whether a recovery by the clock should be looked into. The session of Claude
that had made that change tried four forms of such a receiver in scratch,
measured each on made-up lines with a lost clock edge and on the two recordings
of keyboards, and kept the fourth. It wrote the program and its header, 74 model
tests, three chip tests, the rows in the table of late edges and in the probe,
taught the tool for wrong versions the CRC instruction, ran the 155 wrong
versions and wrote a reason for each of the 8 that no test catches. Another
session of Claude, which had not written the program, reviewed the pull request
and found three statements about it that were not true; the first session
measured each, corrected the header and the texts and added tests for them. I
had not asked for this program. When I was told of it, I said that it could go
as a pull request of its own. I wrote none of it.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 91 new Python tests and 3 chip tests. 3,339 Python, 96 unit, 156 chip
and 107 long tests pass, and so do the benches against outside models.

On 12-28, the header of programs/capture.s. While it tried the tool on rows of
short phases, Claude found that two sentences of the header, which it had
written on 12-27, were wrong. It measured on the model what the program does
with phases under 5 ticks, corrected the header and wrote three tests in
tests/test_capture.py. No instruction of the program changed. The change waited
for its turn until 12-31. Then Claude put it on the main of that day, tried the
new sentences at four more CLKDIVs, which is a fourth test, ran the 71
one-change wrong versions of capture.s, which are all caught, and put that count
into row 47 of the probe, which had an older one. Another session of Claude,
which had not written this, reviewed the pull request. It found that the header
said too much about a pulse of 2 ticks, and that one new test failed on a
harmless change to the program, which made a count in the probe wrong by one.
Claude corrected the sentence and the test. Later on 12-31, after the WAIT with
a limit was merged, Claude put the change on that main and ran everything
again.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 7 new Python tests. 3,409 Python, 108 unit, 163 chip and 118 long tests
pass, and so do the benches against outside models.

## 12-27-2026

On 12-26, after the fast UART pair was merged, I asked Claude what was still
worth doing before the freeze. Its check of main found that a program can
branch on a data bit, which docs/flexibility-probe.md and the header of
programs/ps2_rx.s said the chip could not do. It showed it with two scratch
programs in the model and on the RTL.

I first asked for a brief, so that I would write the two programs myself. The
same night another Claude session read the public entries of the competition
for me, and I changed my mind. At this point in the project, I had learned a
lot from writing the assembly programs myself, but with about three weeks left
in the competition, I felt that AI could leverage the workflow that I had
established to develop more programs in less time, allowing me to focus on the
FPGA implementation and other aspects of the project. From here on Claude
writes new programs, proved the way the I2C target and the MDIO controller were
on 12-18, and I read each one before I push it. The Arty wrapper is the last
thing I write by hand.

Claude wrote programs/ps2_rx_parity.s and programs/uart_tx_parity.s with their
headers, mockingbird/uartx.py, tests/test_ps2_parity.py,
tests/test_uart_parity.py, test/test_parity_chip.py and its line in
test/Makefile, in a cloud copy of main, and ran every suite there. A script of
its own made 230 versions of the two programs with one change each; it ran them
through the tests and judged the 19 that pass by hand. In the probe it rewrote
gap B and row 9, added row 18 and note 18, and changed the sentences of notes
9, 11, 12 and 13 that rested on gap B. It changed one sentence in the header of
programs/ps2_rx.s, whose assembled words are the same, one in a docstring of
tests/test_ps2.py and one in docs/info.md, and added a dated note to
docs/onewire-brief.md and docs/ws2812-brief.md. It gave me all of it as one
patch.

Later the same day, Claude wrote five more programs in the same cloud copy, on
top of the parity pair: programs/ps2_tx.s, programs/uart_rx_parity.s,
programs/manchester_tx.s, programs/manchester_rx.s and programs/link_pulse.s,
each with its header. It chose them from a list it had given me first, of
protocols that the competition page names and the probe had only on paper or as
not tried. It also wrote mockingbird/manchester.py, the device for a sending
host in mockingbird/ps2.py, tests/bench.py, tests/test_ps2_tx.py,
tests/test_uart_rx_parity.py, tests/test_manchester.py,
tests/test_link_pulse.py, test/play.py, test/test_play_chip.py,
test/test_coding_chip.py and their two names in test/Makefile, and ran every
suite there. Its script made 431 versions of the five programs with one change
each; it ran them through the model tests, judged by hand the 37 that pass, and
added eight tests where a version showed a hole. In the probe it rewrote rows
10 and 13 and their notes, added rows 19 and 20 with notes, and changed gaps B
and D; in docs/info.md it added a table row and a sentence. It gave me all of
it as patches.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first two batches: programs/can_tx.s and programs/can_rx.s, each
with its header. CAN was next on the list it had given me. It also wrote
mockingbird/can.py, tests/test_can.py, test/test_can_chip.py and its name in
test/Makefile, and ran every suite there. Twice it changed a program that
already passed its tests: the transmitter, when a test showed that it could
hold the bus, and the listener's stated window, when frames it built for the
worst case read narrower than random ones. Its script made 387 versions of the
two programs with one change each; it ran them through the model tests, judged
by hand the 44 that pass, and added two tests and tightened two where a version
showed a hole. In the probe it rewrote row 11 and its note, changed a sentence
in note 12 and one in gap B, and took out a stray word that its parity patch
had left in note 13; in docs/info.md it added a table row. It gave me all of it
as patches.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first three batches: programs/usb_tx.s and programs/usb_rx.s, each
with its header. Low-speed USB was next on the list it had given me. It also
wrote mockingbird/usb.py, tests/test_usb.py and test/test_usb_chip.py, added a
gap between engine starts to its own test/play.py and a name to test/Makefile,
and ran every suite there. It rewrote each program once before the tests: the
transmitter, after a first run showed both lines low for a clock at every swap,
and the listener, whose first draft could not have split packets two bit times
apart. Its script made 393 versions of the two programs with one change each;
it ran them through the model tests, judged by hand the 29 that pass, and added
two tests and tightened two where a version showed a hole. In the probe it
rewrote row 12 and its note and changed a sentence in gap B; in docs/info.md it
added a table row. It gave me all of it as patches.

Later the same day, Claude wrote one more program in the same cloud copy, on
top of the first four batches: programs/uart_tx_frames.s, with its header.
Buses that are a UART with a break or a driver-enable pin were next on the list
it had given me. It also wrote mockingbird/framed.py,
tests/test_uart_tx_frames.py, tests/test_midi.py and
test/test_uart_tx_frames_chip.py, added a name to test/Makefile, and ran every
suite there. tests/test_midi.py runs the UART programs that shipped; Claude
changed nothing in them. Its script made 117 versions of the new program with
one change each; it ran them through the model tests, read the 2 that pass, and
added three tests where a version showed a hole. In the probe it added rows 21
to 24 and their notes; in docs/info.md it added three table rows. It gave me
all of it as patches.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first five batches: programs/i2s_tx.s and programs/ir_nec_tx.s, each
with its header. Sound and infrared were next on the list it had given me. It
also wrote mockingbird/i2s.py, mockingbird/nec.py, tests/test_i2s.py,
tests/test_ir_nec.py, test/test_i2s_chip.py and test/test_ir_nec_chip.py, added
two names to test/Makefile, and ran every suite there. It changed the start of
the I2S program once, after its own test showed a first word that a receiver
could not frame. Its script made 305 versions of the two programs with one
change each; it ran them through the model tests and read the 6 that pass. In
the probe it added rows 25 and 26 and their notes and a sentence each to gaps B
and J; in docs/info.md it added two table rows. It gave me all of it as
patches.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first six batches: programs/dht22.s and programs/pulse_width.s, each
with its header. Sensors and common SPI devices were next on the list it had
given me. It also wrote mockingbird/dht.py and mockingbird/pulse.py, which hold
the simulated sensor and ranger, tests/test_dht22.py,
tests/test_pulse_width.py, tests/test_spi_devices.py and
test/test_sensors_chip.py, added one name to test/Makefile, and ran every suite
there. The SPI tests use programs/spi_master.s unchanged. Its script made 164
versions of the two programs with one change each; it ran them through the
model tests and read the 18 that pass. One version that passed at first made it
change the reader: its PUSH no longer waits for the host. In the probe it added
rows 27 to 29 and their notes and two row numbers to gap D; in docs/info.md it
added three table rows. It gave me all of it as patches.

The times of the AM2302, the HC-SR04 and the MAX7219 in the models and tests
are the data sheets' as Claude first gave them, from what it knew. Later that
night it read public copies and reported: the AM2302's times are those of
Aosong's table and the example reading is the data sheet's; the MAX7219's 25 ns
and 50 ns are in the maker's data sheet; for the HC-SR04 the trigger of at
least 10 us and the 58 us for a centimetre are in three sellers' sheets, and
none of the three gives the 38 ms without an echo, which stays as Claude gave
it. The AM2302's times also lie inside the ranges that sigrok's am230x decoder
accepts.

Later the same day, Claude wrote three more programs in the same cloud copy, on
top of the first seven batches: programs/pwm.s, programs/servo.s and
programs/stepper.s, each with its header. Motors and lights were next on the
list it had given me. It also wrote mockingbird/motion.py, tests/test_pwm.py,
tests/test_servo.py, tests/test_stepper.py and test/test_motion_chip.py, added
one name to test/Makefile, and ran every suite there. It changed the start of
the servo program once, after its own test showed that a position could be
lost. Its script made 209 versions of the three programs with one change each;
it ran them through the model tests and read the 8 that pass. In the probe it
added rows 30 to 32 and their notes; in docs/info.md it added three table rows.
It gave me all of it as patches.

The times of the A4988 and the DRV8825 in the stepper test are as Claude first
gave them, from what it knew. Later that night it reported that the A4988's are
in Allegro's data sheet and that both drivers' are in the table of stepper
drive times in LinuxCNC's documentation; the timing table of the DRV8825's own
data sheet it could not open.

Later the same day, Claude wrote three more programs in the same cloud copy, on
top of the first eight batches: programs/wiegand_tx.s, programs/wiegand_rx.s
and programs/dali_tx.s, each with its header. It also wrote
mockingbird/wiegand.py, mockingbird/dali.py, tests/test_wiegand_tx.py,
tests/test_wiegand_rx.py, tests/test_dali.py and
test/test_wiegand_dali_chip.py, added one name to test/Makefile, and ran every
suite there. Its script made 266 versions of the three programs with one change
each; it ran them through the model tests and read the 13 that pass. In the
probe it added rows 33 and 34 and their notes and a sentence each to gaps B and
D; in docs/info.md it added two table rows. The decoders of sigrok accept the
lines. It gave me all of it as patches.

The Wiegand pulse times are as Claude gave them, not held against a document.
The DALI times it first gave from what it knew. Later that night it held them
against two makers' pages, not the standard itself, and reported: Silicon Labs'
AN1220 has the half bit of 416.67 us, the 10 % and the first edition's 9.17 ms
between forward frames; Beckhoff's documentation of the EL6821 has DALI-2's
13.5 to 14.7 ms before a forward frame and the 100 ms for a command sent twice.
That made it lengthen the program's idle time from 211 to 264 ticks before it
gave me the patches.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first nine batches: programs/ir_nec_rx.s and programs/quadrature.s,
each with its header. It also wrote mockingbird/quad.py, two functions in
mockingbird/nec.py, tests/test_ir_nec_rx.py, tests/test_quadrature.py and
test/test_ir_nec_rx_chip.py, added one name to test/Makefile, and ran every
suite there. Its script made 248 versions of the two programs with one change
each; it ran them through the model tests and read the 23 that pass. In the
probe it added rows 35 and 36 and their notes and a sentence to gap D; in
docs/info.md it added two table rows. The decoders of sigrok accept the lines.
It gave me all of it as patches.

The NEC times are those of row 26's transmitter. Claude held them against one
public description of the protocol, a page of the CoreELEC project, not against
a document of NEC's, and reported that they agree. The encoder's two lines are
built from the definition of quadrature; no encoder's data sheet was read.

Later the same day, Claude wrote four more programs in the same cloud copy, on
top of the first ten batches: programs/dmx512_rx.s, programs/microwire.s,
programs/pdm_rx.s and programs/hx711.s, each with its header. It also wrote
mockingbird/microwire.py, mockingbird/pdm.py and mockingbird/hx711.py, two
functions and a constant in mockingbird/framed.py, tests/test_dmx512_rx.py,
tests/test_microwire.py, tests/test_pdm_rx.py, tests/test_hx711.py and
test/test_readers_chip.py, added one name to test/Makefile, and ran every suite
there. Its script made 291 versions of the four programs with one change each;
it ran them through the model tests and read the 18 that pass. In the probe it
added rows 37 to 40, their notes and gap K; in docs/info.md it added four table
rows. The decoders of sigrok accept the lines of the DMX512 receiver and of
Microwire; sigrok has no decoder for a PDM stream or for the HX711. It gave me
all of it as patches.

The parts in these tests are simulated, and Claude wrote them from data sheets
that it read on the web and from what it knows. It reported what it took from
each. The HX711's sheet, in a copy on a forum of Texas Instruments: the times
of its clock, the 25 to 27 pulses and the 60 us. The sheet of the MP34DT01-M
microphone, in a copy at a distributor: the clock of 1 to 3.25 MHz with a duty
cycle of 40 to 60 %, the half of the clock in which the bit is driven, and 18
ns for the bit to be there. Two sheets of Microchip's, DS20067K for the 93AA46
and DS20001797N for the 93xx86: the times of the bus, of which the tests quote
the 1.8 V column of the second. The 93LC46B's own sheet was read for the
instructions; its table of times was not legible in the copy Claude had. The
DMX512 times are those of row 21, from ANSI E1.11 as Claude knows it; the
standard was not read.

Later the same day, Claude wrote four more programs in the same cloud copy, on
top of the first eleven batches: programs/gamepad.s, programs/ir_pattern_tx.s,
programs/cec_tx.s and programs/centronics.s, each with its header. It also
wrote mockingbird/gamepad.py, mockingbird/irp.py, mockingbird/cec.py and
mockingbird/centronics.py, tests/test_gamepad.py, tests/test_ir_pattern_tx.py,
tests/test_cec_tx.py, tests/test_centronics.py and test/test_ports_chip.py,
added one name to test/Makefile, and ran every suite there. Its script made 365
versions of the four programs with one change each; it ran them through the
model tests and read the 18 that pass. In the probe it added rows 41 to 44 and
their notes; in docs/info.md it added four table rows. The decoders of sigrok
accept the lines of all four, but for SIRC, for which sigrok has none. It gave
me all of it as patches.

The parts in these tests are simulated, and Claude wrote them from what it
knows; it read two sources on the web afterwards and reported what each
confirmed. The CEC chapter of an ST reference manual for the STM32F37, in a
copy on a documentation site: the start bit of 3.7 ms low in 4.5, the bit of
2.4 ms with 0.6 or 1.5 ms low, their tolerances, the look at 1.05 ms, 16 blocks
at most, and that a message which is not acknowledged is given up. The HDMI
specification itself is not public and was not read; how long the line has to
be free is from what Claude knows, and the manual counts it another way.
Wikipedia's page on RC-5: 36 kHz, 32 pulses in half a bit, 1.778 ms a bit, 14
bits and 113.8 ms from frame to frame. Not read anywhere: the times of RC-6, of
SIRC, of the gamepads, of Centronics printers and of IEEE 1284.

Later the same day, Claude wrote three more programs in the same cloud copy, on
top of the first twelve batches: programs/i2s_rx.s, programs/capture.s and
programs/hd44780.s, each with its header. It also wrote
mockingbird/spiparts.py, mockingbird/capture.py and mockingbird/lcd.py, added a
microphone to mockingbird/i2s.py, wrote tests/test_spi_parts.py,
tests/test_i2s_rx.py, tests/test_capture.py, tests/test_hd44780.py and
test/test_meters_chip.py, added one name to test/Makefile, and ran every suite
there. Its script made 265 versions of the three programs with one change each;
it ran them through the model tests and read the 9 that pass. In the probe it
added rows 45 to 48 and their notes; in docs/info.md it added four table rows.
The decoders of sigrok accept the flash and AVR instructions and the I2S words
and measure the captured line; sigrok has none for SENT or for the display's
bus. It gave me all of it as patches.

The parts in these tests are simulated, and Claude wrote them. For the display
it read, before it wrote the program, a copy of Hitachi's HD44780U data sheet
on a university course site, through a tool that fetches a page and answers
questions about it: the bus times at both supply ranges, the flow that starts a
display by instruction with its waits, and the state after power; and
Wikipedia's page on the controller: 37 us and 1.52 ms for instructions, the
range they take with the oscillator, the instruction codes and the addresses of
the lines. For SENT it wrote the host's side first and then read a Microchip
page on its SENT module and Wikipedia's page: a tick of 3 to 90 us, 20 %
allowed, the pulse of 56 ticks, nibbles of 12 to 27, 5 ticks low, a pause of 12
to 768, and the checksum's polynomial, its seed and the 0 after the data. SAE
J2716 itself was not read. Claude had first set the AVR tests to CLKDIV 25, too
fast for a part on its factory clock; it saw that while writing the probe row,
slowed them to CLKDIV 40 with a test of the rule, and then read the rule on a
copy of a page of the ATmega168 data sheet. Not read anywhere, and from what
Claude knows: the instruction set of the W25Q80DV, the AVR's other programming
rules and times, and the INMP441.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first thirteen batches: programs/lin_slave.s and
programs/lin_listen.s, each with its header. It also wrote mockingbird/lin.py,
tests/test_lin_slave.py, tests/test_lin_listen.py and test/test_lin_chip.py,
added one name to test/Makefile, and ran every suite there. Its script made 283
versions of the two programs with one change each; it ran them through the
model tests and read the 33 that pass. In the probe it added rows 49 and 50 and
their notes; in docs/info.md it added one table row. The lin decoder of sigrok
accepts the frames. It gave me all of it as patches.

The bus in these tests is simulated, and Claude wrote it. After the programs
were written Claude read two pages on the web, National Instruments'
introduction to the LIN bus and Wikipedia's page on it. They give the break of
13 bit times, the delimiter of one, the sync byte 0x55, the two parity bits,
the two kinds of checksum, identifiers 60 to 63 with the older kind, the
response's longest time of 1.4 times its nominal, and 20 kbit/s as the top
rate, and the tests agree with them. The allowance of 0.5 % for a master and
1.5 % for a slave is on neither page; it is from what Claude knows. Nobody read
the LIN specification itself.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first fourteen batches: programs/dali_query.s and programs/rc5_rx.s,
each with its header. It also wrote tests/test_dali_query.py,
tests/test_rc5_rx.py and test/test_dali_rc5_chip.py, added a simulated control
gear to mockingbird/dali.py, the RC-5 reader to mockingbird/irp.py and one name
to test/Makefile, and ran every suite there. Its script made 351 versions of
the two programs with one change each; it ran them through the model tests and
read the 13 that pass. A second review, also by Claude, found that the DALI
program could send its next frame too early after two answers at once; Claude
changed the program and added a test for it. In the probe it added rows 51 and
52 and their notes and a pointer in note 34; in docs/info.md it added two table
rows. It gave me all of it as patches.

The bus, the control gear and the receiver module in these tests are simulated,
and Claude wrote them. Before writing the programs it read, on the web, a
Silicon Labs note on DALI, a Renesas note that gives the standard's times for a
receiver, a Microchip page on DALI-2's frames and a page on RC-5; afterwards,
the data sheet of Vishay's TSOP322 for how much a receiver module changes a
burst. The 13.5 to 14.7 ms between DALI-2's forward frames are from the pages
read for row 34. Nobody read the DALI standard itself.

Later the same day, Claude wrote two more programs in the same cloud copy, on
top of the first fifteen batches: programs/bmc_tx.s and programs/bmc_rx.s, each
with its header. It also wrote mockingbird/bmc.py, tests/test_bmc_tx.py,
tests/test_bmc_rx.py and test/test_bmc_chip.py, added one name to
test/Makefile, and ran every suite there. Its script made 272 versions of the
two programs with one change each; it ran them through the model tests and read
the 10 that pass. In the probe it added rows 53 and 54 and their notes; in
docs/info.md it added two table rows. It gave me all of it as patches.

The lines in these tests are simulated, and Claude wrote the code that makes
and reads them; sigrok's two decoders are the check from outside. Claude read,
on the web, Texas Instruments' pages on the TPS25730, the TUSB422 and the
BQ51013C and NXP's AN4701, and the source of the two decoders. The 4b5b table,
the start symbols and the CRC were written from those decoders and from what
Claude knew. Nobody read the USB Power Delivery or the Qi standard.

I applied the patches with a script that Claude wrote, which stops unless every
commit has the tree that passed in its cloud copy, ran the suites and read the
41 programs before I pushed. I changed nothing in them.

Claude drafted this entry and the ones of the same date in docs/decisions.md,
and its script added them to the two files.

Totals: 1820 Python and 112 chip tests pass. The engine, FIFO, long-module,
Hazard3, OpenDAP and sockit_owm benches were not run again: nothing they test
changed.

Later the same day, checks for Claude's own pull requests. I asked Claude to
find out how others make sure that code written by an AI is good, and what fits
here. In a cloud session it read about it and tried its idea on a batch of tests
that another session had ready: one test passed for the session that wrote it
and would have failed on every new machine. It proposed four things and I said
yes to them.

It then wrote .github/scope.py, verification/wrong-programs, the two jobs that
run them and the tests of both. Another chat of mine with Claude had found four
commits that got past the first version of scope.py, with a fix for three of
them. The session repeated all four, took the fix over in a wider form and
closed the fourth. Before the pull request was ready a third session of Claude
reviewed it and found more ways past both checks, which the first one repaired.
The list of wrong versions of rc5_rx.s that may pass, with the reasons, is
Claude's, and so is the test for the longest burst in tests/test_rc5_rx.py.

The lines in .github/workflows/gds.yaml that start the hardening only when src/
or info.yaml changes are Claude's as well. It counted the runs since 12-08,
proposed the change and gave me the commit as one command, which I ran before I
pushed programs/more-protocols.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Later the same day, everything under verification/ and
.github/workflows/formal.yaml was written by Claude. I wrote none of it and
changed none of it.

The proofs and the wrong-edit programs come from two of the stress jobs of the
night of 12-22, which this file records under 12-23. In those jobs Claude wrote
the properties, the reference queue, the wrappers and the broken designs, and
the programs that make the edits, run them and prove an edit equal to the
original. It sorted the edits that no test caught and gave each a reason. My
rules for that night were no fixes, no pushes, the harmless edits kept apart
from real holes, and each proof explained plainly enough for me to defend it.

On 12-26 I asked for that work to go into the repository. In one cloud session
Claude moved the proof files into verification/formal/, wrote their README, the
Makefile, the install script and the CI job, and made one runner and one
generator out of the scratch programs of 12-22. It ran the proofs and their
checks again on main at 9e1dfc7 and ran all 2,175 edits against today's tests,
which took about 19 hours of machine time. The reasons for the 37 edits that
still pass are Claude's reading of the RTL. It also wrote an explanation for me,
which is not in the repository.

I read the three property files
against docs/isa-v0.md and docs/isa-v1.md and both READMEs, ran the proofs on my
laptop, and applied the patch and made the commits myself.

Claude drafted this entry and the one in docs/decisions.md, and a script added
them.

Totals: the three proofs pass, and 1,759 of the 1,976 wrong edits that compile
are caught. No test was added or changed: 671 Python, 17 engine, 6 FIFO and 90
chip tests pass on main at 9e1dfc7, as before.

Later the same day, the CRC instruction. I asked Claude whether a CRC could be
added and how hard it would be. In a cloud session it built a trial of the
change in a scratch copy, RTL included, measured it, and ran a CAN node and a
low-speed USB device on it. It gave me a report with the cost and the limits
and advised adding it. I decided to.
I have not seen the trial's RTL.

Claude then wrote the text in docs/isa-v1.md, the changes to the model and the
assembler, tests/test_crc.py, the new engine and chip tests, the changes to the
two random tests, and the CRC part of the engine proof in verification/formal.
It checked them against its trial RTL and against 34 broken versions of it,
which are all caught. It gave me the tests as patches, with a brief in words of
what the RTL has to do. I applied the patches with a script that Claude wrote.
The proof says in Verilog what the CRC register does, so a script holds
it back until my own RTL passes the tests. The changes under src/ are mine to
write.

Claude drafted this entry and the one of the same date in docs/decisions.md,
and its script added them to the two files.

## 12-29-2026

Claude's review of my plan on 12-28 proposed asking somebody who has never seen
the chip to write a program from the documents, and I wanted to do it. In a
cloud session Claude wrote what a guest needs: mockingbird/run.py with
tests/test_run.py, and the four pages in docs/guest-program, which are the
request, the list of five protocols, the form and the page on how a result is
recorded. It read the public definition of each protocol and took the numbers
under "Works" from there. It wrote a rough program for each of the five to see
that it fits the chip. Those are not in the repository.

Claude then had two sessions that had not been shown the chip do the request
from a fresh clone, one protocol each, and checked their two programs against
the list itself. It repaired the request and the command from what they reported
and left the chip's documents as they were. Its list of where those documents
were thin is held back until the guests are done.

Another session of Claude reviewed the pull request once. From its report
Claude repaired the --loop option of the command, widened the comparison with
the model from one program to every program, made the rules for a result in
record.md exact and corrected five places in the other pages.

Claude also drafted the posts with which I ask for a guest. I read the four
pages and the posts before I used them.

Claude drafted this entry and the one in docs/decisions.md and put them into the
two files in its pull request.

Totals: the 38 new tests pass. The other suites run on GitHub with the pull
request.

## 12-28-2026

On the evening of 12-27 a Claude Code session reviewed my RTL for the CRC
instruction against the brief. It found no fault, ran every suite and the
proofs, which all pass, and proposed two comments. I put them into src/engine.v
and pushed (dbcd73d). The hardening of that push failed. The reason is in
docs/decisions.md under this date.

In a cloud session Claude read the log, repeated the synthesis and found the
cause. It put 21 versions of the text through synthesis and five through the
layout, and gave me two ways out: go back to the text that had hardened, or keep
the pads out of synthesis with a setting. In the morning I did the first, so
that I could merge the CRC instruction. Then I decided to add the setting too.

Claude wrote the setting and its comment in src/config.json, and a script that
makes the branch from main, takes the two comments from dbcd73d, checks that
nothing else in src/ differs, runs the engine tests, shows me the change and
pushes it. I ran it and read the change before I let it push.

Claude drafted this entry and the one in docs/decisions.md, and its script added
them to the two files.

Totals for the CRC instruction, from the review: 1913 Python, 26 engine, 6 FIFO
and 114 chip tests pass, and so do the long runs and the benches against outside
models. For the setting: the 26 engine tests again. The other suites run on
GitHub with the push.

Later the same day, the chip on an Arty A7-100T. On 12-22 a planning session
wrote docs/arty-brief.md for a wrapper that puts the chip on the board, and a
prompt in stages for Claude Code. The pins, the switches, the serial bridge and
its numbers are its proposals, which I took. It tried the contract first in
simulation with a scratch wrapper of its own, which I never saw.

On 12-26, in the first stage, Claude Code wrote the driver for the PC:
mockingbird/host.py, mockingbird/board.py, mockingbird/flash.py,
tests/bridge_model.py, tests/test_host.py and docs/host-driver.md. It broke the
driver in 32 ways in scratch copies and closed two holes in its own tests that
this showed. On 12-28, in the second stage, it wrote the bench: test/tb_arty.v,
test/test_arty.py and the lines for UNIT=arty in test/Makefile. It proved the
bench with scratch wrappers of its own outside the repository, right ones and
broken ones, which I never saw.

I wrote fpga/arty_top.v myself from the brief. Before that I gave ChatGPT the
brief and asked how such a wrapper is laid out, and it gave me an outline in
words and showed me no Verilog. fpga/arty.xdc and fpga/build.tcl are different.
I did not know XDC or Tcl, so ChatGPT explained the syntax and showed me the
lines of both files, the whole of each. I took notes and typed them in, and
checked each part before moving on.

My first version of the wrapper passed 30 of the 31 tests. I pasted it into a
planning session, which read it against the brief and named three things to look
at: rst_n came from a comparison and not from a flip-flop, a wire was used above
its declaration, and a break did nothing while sw[3] was up. From the message of
the failing test it told me that the serial line to the PC had no start value,
and to look at every register that drives a pin. It wrote no line of the
wrapper. I made the changes after that.

In the third stage one session ran my wrapper, measured its times with a script
of its own and reviewed it against the twelve requirements of the brief. Two of
its remarks I acted on: sw[3] reached the reset with no synchronizer, and
nothing told Vivado that my pairs of flip-flops are synchronizers. I added the
two flip-flops and the ASYNC_REG attributes myself, and the next session ran the
new file before anything else. That session made the 44 broken versions of my
wrapper in scratch copies, found the hole in its own bench that
docs/decisions.md describes, and closed it in test/test_arty.py. It compared
fpga/arty.xdc with the brief and with Digilent's file by script, read
fpga/build.tcl, and gave me the four lines that start Vivado from a Windows
prompt. I ran Vivado. A last session read Vivado's reports, checked its I/O
report against the brief by script, ran every suite again and proposed the
commits and the text of the pull request. None of these sessions changed a line
of the three files in fpga/: the reviews are findings and remarks.

Claude drafted this part and the entry in docs/decisions.md, and its script
added them to the two files.

Totals: 61 new Python tests for the driver and 31 new tests on the wrapper. 2069
Python, 26 engine, 6 FIFO and 114 chip tests pass, and so do the long runs and
the benches against outside models.

## 12-29-2026

The memory change: what Claude wrote before the RTL. On 12-28 I asked whether
program memory in IHP's macros was still in reach. A cloud session of Claude
made trial layouts in a scratch copy, with a stand-in of its own for src/, and
reported that four macros of 256 words fit and close timing. I decided on that
to do it. The figures are in docs/decisions.md under this date.

A second cloud session then wrote what the change needs around the RTL: the
four new sections of docs/isa-v1.md, the changes to the model and the
assembler, the engine and chip tests, a script that puts the macro settings
into src/config.json and info.yaml, a brief that says what the RTL has to do
and not how, and the prompts for a review. It tested all of this against a
second stand-in of its own. The session of the layout trial wrote
verification/layout and its job. The four files that feed the macros with
power and IHP's model of the macro in test/sram_model are Tiny Tapeout's and
IHP's, unchanged.

I have seen neither stand-in, and no RTL of Claude's for this change.

The RTL is not written as this entry goes in. The next entry says how it was
written and what help I had with it. I ran the settings script myself.

Claude drafted this entry and the one in docs/decisions.md, and its script
added them to the two files.

Before the RTL the tests of the model and the assembler pass. The engine
tests and the new chip tests fail until the RTL is in.

The RTL of the memory change, part 1: how it was written. For the RTL I gave
another AI tool the brief that Claude wrote for this change. It walked me
through the implementation and showed most of the code. It explained it to
me, and I went through the changes. I typed everything in by hand, except the
instance of the memory macro in src/project.v
(RM_IHPSG13_1P_256x16_c2_bm_bist sram, with its list of ports), which is
pasted from that tool. I used it more for explanation than for copying and
pasting code, and that is all it was used for in these changes.

This part went into the log after the entries of 12-30 below it. Until then
my account stood only in the text of pull request 46. It is that account,
with the tool's name left out; Claude's script added it here.

## 12-30-2026

The proofs on the chip with memory macros. After my second push of the memory
change the formal job was red, as expected: the proofs were written for the
chip with flip-flop memory. In one cloud session Claude redid them on my RTL
and changed nothing in src/. It wrote the new statements of the engine, chip
and host port proofs in verification/formal/, the module that stands in for a
macro there (macro_any.v), the 73 new broken designs, the parts `macro` and
`apart` of the model proof and the changes to its other parts, the new planted
faults, the handling of macros in the netlist proof, the changes to the
three READMEs, and one change to the scope job, which docs/decisions.md
explains. Another cloud session of Claude, the one of the layout trials,
made the scratch netlist that the netlist proof was tried on.

The entries of 12-29 and 12-30 in docs/decisions.md had listed the proofs
as not redone. The two statements about read-back and the fallback come from
Claude's own notes on that part. What they say exactly, how they are proven
and what each proof takes a macro to be is Claude's choice.

A second Claude session, which had not written the proofs, reviewed the
pull request once. It tried 12 wrong edits of the RTL and 2 wrong netlists
against the proofs, which caught all of them, and ran the netlist proof and
two parts of the model proof itself. The engine proof and the other parts it
only read. It found no loosened statement. It found that the changed scope
job would not have run again when a pull request is pointed at another
branch, one sentence in docs/decisions.md that was wrong (the spec does say
what a PROG frame in a reset clock does), and an argument in the model
proof's README that claimed too much. Claude repaired the three and added a
fourth statement to the part `apart` for the last.

Claude drafted this entry and the one in docs/decisions.md.

Totals: no test was added or changed. All 146 suites pass on the branch, with
3,628 tests, none failed.

## 12-31-2026

The wrong edits of verification/wrong-edits, for the RTL with the memory
macros. In one cloud session Claude added the new signals to the rules that
make the edits, wrote 29 aimed edits for the memories, brought the runner and
the two proofs that sort out harmless edits up to the macros, and wrote
collect.py and the workflow that runs all of it on GitHub. It started the
runs, read the results, wrote the reasons for the 12 edits that nothing
catches, and tried on each of them the proof or the synthesis that stops it.
It wrote the two new tests, one in test/test_dead_macro.py and one in
test/test_sram_chip.py, and brought the README up to date. It changed nothing
in src/. The reasons and the choice of the aimed edits are Claude's. A second
session, which did not write any of this, reviewed it. It found that both
proofs missed a read past the end of an array, and Claude added a check.

Claude drafted this entry and the one in docs/decisions.md.

Totals: two chip tests added, none changed. All 146 suites pass on the branch,
with 3,638 tests, none failed.

Also on 12-31, the host driver, after the first findings of the second reviewer.
Late on 12-30 I asked Codex to review pull request 46, the memory change. It
reported two faults. A cloud session of Claude read them, compared each with
docs/isa-v1.md and ran each against the model of the bridge. Both are real, and
both are in mockingbird/host.py, which Claude Code wrote and which the pull
request did not change. Claude drafted a reply to each finding. I read the two
and had Claude post them under my account; each ends with a line that says
Claude Code made it. Then I merged the pull request.

The same session wrote the repair: the change to mockingbird/host.py, four tests
in tests/test_host.py, the page docs/host-driver.md as it is now, and the new ID
byte in the examples of docs/arty-brief.md. It ran fourteen wrong versions of
the repaired driver against the tests. Codex wrote none of this. Its part is the
two findings, and without them the two faults would have waited for the first
program with a 32-bit CRC and the first read-back on the board.

Another session of Claude reviewed the pull request once, starting from the
specification and not from the change. It found a sentence in docs/decisions.md
that said too much about the brief, and two wrong drivers that the tests let
pass. The first session repaired both. What the entry in docs/decisions.md says
now is the state after that.

Claude drafted this entry and the one in docs/decisions.md.

Totals: 4 tests added, none changed. All 146 suites pass: 3,642 tests passed,
none failed, on main with pull requests 53 and 58 in it.

## 12-30-2026

Part 2 of the memory change: what Claude wrote before the RTL. The cloud
session that wrote the spec and the tests of the memory change wrote the same
for reading the memory back and for engine 0's fallback: two more sections of
docs/isa-v1.md, the model, three new calls of the host driver, 75 tests of
the model, 14 chip tests, a build of the chip with dead memories and its 3
tests, the changes to the random chip test and to the Arty bench, a brief
that says what the RTL has to do and not how, and a review prompt. It tested
them against a scratch version of its own on top of my RTL of the memory
change. The layout figures in docs/decisions.md under this date come from the
layout trial's session and its design, and from my own hardening run.

I have seen no scratch version and no RTL of Claude's for this part.

The RTL of this part is not written as this entry goes in. The next entry
says how it was written and what help I had with it.

Taking main into this branch, 12-29 and 12-30. Three scripts of Claude's
merged main into this branch, after the Arty wrapper, after the number check
and after the two writers, and settled the places where both sides had
changed a file. They added four commits of Claude's, each with Claude in its
message: one fits the Arty bench and the host driver's tests to the chip
with memory macros, and three correct five sentences of the docs, four that
still gave the memory 64 words and one that the number check misread. I ran
every suite on the merged branch before the first push. For the second merge
Claude had run them on the same files. The third is the first step of this
part's start script, so the full run before the second push covers it.

Claude drafted this entry and the one in docs/decisions.md, and its script
added them to the two files.

Before the RTL the tests of the model pass. The new chip tests fail until
the RTL is in.

Claude's chip tests from the spec alone (12-28) came into this branch with the
merge of main, and they are tests of the chip before this one. Claude changed
them for this chip from docs/isa-v1.md as it is here, without opening the RTL,
the model or the other tests of this branch: 10 tests rewritten, 6 new, the
bench test/spec_bench.py, the second model test/spec_chip.py, 30 more rows in
docs/promises.md, the hashes in tests/test_spec_only_frozen.py. One of its
tests failed because docs/info.md still showed replies with the old ID byte;
Claude corrected that page in six places. It had read the RTL of the chip
before this one by then, which the files and docs/promises.md say.

For read-back (host command 5) and engine 0's fallback Claude wrote 12 more
tests, test/test_spec_only_readback.py, from the two sections of the spec
and before the RTL of that part was written, and added both to its second
model. No chip had run them when they were frozen.

A fourth script of Claude's merged main into this branch, after the RTL of
part 2 was committed. Main held these tests by then, and three later pull
requests of Claude's: tests with late input edges, a host tool that names
an unknown line, and PS/2 receivers that keep their place when the clock
is held. Both sides had changed three files, and the script settled them:
docs/isa-v1.md has main's section "Sentences made exact" first and the
sections of the memory change after it, docs/info.md has main's list of
blocks with 256 words of program memory, and test/run_all.py has both
sides' entries in its list of slow suites. Nothing of the three later pull
requests collided with this branch.

I read this part and the entry in docs/decisions.md before they went in.

Claude drafted this part and the entry in docs/decisions.md, and its script
added them to the two files.

The layout setting DESIGN_REPAIR_MAX_WIRE_LENGTH. Claude found it with trial
layouts of a scratch chip of its own, wrote the line and its comment in
src/config.json and the entry in docs/decisions.md under this date, and its
script added them and this part. The figures in that entry are Claude's, from
its layouts; I did not run those.

I read the new lines in src/config.json and both entries before they went in.

The RTL of part 2 of the memory change: how it was written. I wrote the RTL
of read-back and of engine 0's fallback on 12-30 with another AI tool beside
me. It walked me through the implementation. It wrote the declarations of
the registers and wires, among them wires that are set to a constant, and
the comments that changed, and it told me how the conditional expressions
are built. I wrote those expressions and every other line of the Verilog
myself, and I typed all of it in by hand, the tool's declarations and
comments too. Two comments have wording of Claude's: the one on the host
commands that change nothing in src/project.v and the one on the engine's
instruction input in src/engine.v. One lint warning, a name declared twice,
I repaired myself. I have not yet gone over the whole implementation again,
and I will, so that I can explain every line of it.

A Claude Code session then read my RTL from Claude's review prompt and ran the checks. It changed no file.

The order of that day, because the entry of part 2 above says that the RTL
"is not written as this entry goes in": Claude's script showed me that
entry before I began, and it was true then. I confirmed it at 1:09 PM, when
the RTL was written and not yet committed, so the entry is a commit before
the RTL and was confirmed after it. I committed the RTL at 2:00 PM, after
every suite had passed on it.

A fifth script of Claude's merged main into this branch after the second
push. Main had one more pull request of Claude's by then: its repair of the
I2C target after a STOP and of the Qi reader, two faults that recordings of
real devices had shown. Nothing of it collided with this branch. Before it
committed the merge the script compared every file with the one Claude had
tested, and ran the number check, the tests of the two programs and the
recordings on the chip with my RTL.

Claude read the jobs of the second push on GitHub. The figures in
docs/decisions.md under this date, in the entry on the layout after the
second push, are from their logs.

I read this part and the entry in docs/decisions.md before they went in.

Claude drafted this part and the entry in docs/decisions.md, and its script
added them to the two files.

## 01-01-2027

The guest request again, for a public post and for the chip as it is on main. A
research session of Claude's proposed on 12-31 to ask several people instead of
one, to do it now, and to have at least three of them write without an AI
assistant. I said yes to adding it. On 01-01 I decided to ask strangers on a
message board and to let them use AI; that results with and without AI are
counted apart is Claude's proposal. In a cloud session Claude changed the
request, the form and the page on how a result is recorded, and brought the
reading list up to date. In mockingbird/run.py it repaired the end of a run that
stands at a WAIT with a limit and added the names LAST and POLYH, with 7 tests.
It tried 15 one-change faults in its new lines. 13 were caught. One could not
change what the command does, and Claude took those few characters out. For the
other one it added a check.

It ran its rough programs for the five protocols on the models of this chip, of
the frame memory and of the USB line unit and compared the output. The programs
are not in the repository. Claude also drafted the posts with which I ask.

Another session of Claude reviewed the pull request before the change to a
public post. From its report Claude gave the results a last day, added a
question to the form and moved the entry in docs/decisions.md, which stood
between two that refer to each other. A second one read the change to a public
post. From its report Claude put a limit on the check of late results, gave the
short answers a place and a number of their own, and said on the page that
Claude wrote most of the documents.

Claude drafted this entry and the one in docs/decisions.md and put them into the
two files in its pull request.

Totals: the 45 tests of tests/test_run.py pass. The other suites run on GitHub
with the pull request.

Also on 01-01: after my first post a reader wrote that the request was where it
stopped being fun, all text and no pictures. Claude wrote docs/guest-program's
README.md again at less than half its length and made its picture, example.svg,
from programs/uart_tx.s and the levels that the command prints for it. Claude
drafts the posts and answers to comments, and I do the posting. It changed none
of the chip's documents. Claude drafted this part and the entry in
docs/decisions.md.

Also on 01-01: the board's side of the tool that names a line, which I asked for
on 12-28. That evening Claude wrote mockingbird/grab.py and tests/test_grab.py
from the description of the driver, mockingbird/host.py, which was not in the
repository yet, and the change waited for its turn. On 12-31 Claude put it on
main, read the driver, and ran the command line for the first time through the
driver and the stand-in serial port of the tests; no line of Grab had to change.
It added a command that makes the table of the page from the repository, put 35
one-line faults into grab.py, wrote nine more tests until 32 of the faults were
noticed and only three were left that change nothing, and ran the 3,800 drawn
lines and the 5,000 lines to refuse again, because the numbers of 12-28 were
from an older version of the tool. "A host for a board" in
docs/naming-a-signal.md has them. Nothing ran on a board, and the pauses of the
serial link in the table are assumed. Claude also corrected a date in its
entries on the header of capture.s, which said 01-01 for the evening of 12-31.

A second Claude session, which had not written any of this, reviewed the pull
request once. It wrote down from the driver's page and the spec what such a host
must do before it opened grab.py, and reported seven things to repair and five
smaller ones; it found the handling of the bytes right. Claude checked each with
a run of its own before it changed anything, and each was so. It made the
warning stand wherever a byte was lost, had Grab refuse an engine that the chip
does not have, gave the command line a setting for the rest that ends a capture,
exit codes and a line about how long a silent line takes, and wrote the
sentences of the page again that the review had found wrong: the cause of the
wrong answers for DALI lines, which it measured this time, the figure for a
deeper FIFO, which it ran again, and the range of the FTDI timer, for which it
read FTDI's notes again through a tool that quotes them. The reviewer had put 16
one-line faults of its own into grab.py, and the tests had missed 8. Claude
wrote eight more tests and ran 78 faults: 75 are noticed, and 3 change nothing.

Claude drafted this part and the entry in docs/decisions.md and opened the pull
request.

Totals: 27 new Python tests. 3,443 Python, 108 unit, 163 chip and 118 long tests
pass, and so do the benches against outside models.

Also on 01-01: getting ready for a round of twenty programs. On 12-31 I asked
Claude for a pool of programs to choose from, and for a way to merge five pull
requests of four programs and one of docs back to back. A cloud session, which
wrote no program, came back with the pool and a plan: one small pull request
first, so that the five do not all fail at the same checks or change the same
pages. On 01-01 I agreed to the round and to that plan.

In one cloud session Claude then wrote all of this pull request. It changed
the tool for wrong versions, verification/wrong-programs/run.py, and its
tests, so that the tool reads the forms that came with the larger memory and
the WAIT with a limit. It split the job programs into parts and wrote
tests/test_programs_job.py for the last of them. It chose 32 recordings of
sigrok-dumps by their size, wrote their rows in tests/recordings/README.md,
and changed tests/test_recording.py for the two of them that sigrok-cli
writes out wrong as VCD, which it found when that test failed on them. It
corrected four program headers that said WAIT has no time limit. Three of
those programs had no list of wrong versions; the lists and their reasons are
from a run of 12-28 by another Claude session, and this session ran all
versions again and read the reasons against the programs. It changed nothing
in src/.

Which faults the new rules make of the new forms is Claude's choice, and so
is which recordings are here. I chose neither.

A second Claude session, which had not written any of this, reviewed the pull
request once. It found one fault in the tool: a program with a START line and a
LAST line was accepted when one of the two was written in a way the rules cannot
read, and that one got no wrong version. Claude wrote the cases as tests, saw
four of them fail, and repaired the tool. From the same report the second export
of a recording compares the sample rate, two sentences say what is an estimate
and what was found, and two commit messages give their reason for changing a
check on the one line that the scope check prints. Claude wrote those two
messages again when it put the branch on main once more.

Claude drafted this part and the entry in docs/decisions.md.

Totals: 56 new Python tests, 33 for the recordings, 15 for the tool and 8 for
the job. All 153 suites pass on the branch, with 3,926 tests, none failed.

## 12-31-2026

The proofs for the WAIT with a limit, the change that the two parts after this
one are about. After my push of the RTL of the limit the formal job was red,
as expected: the engine proof still said that a stalled engine keeps all its
state. In one cloud session Claude redid that proof on my RTL and changed
nothing in src/. It rewrote the statement E5 and what the proof calls blocked,
and wrote the new statement E13, two searches, 24 broken designs for the limit
and 7 planted faults for the model proof. It wrote two older broken designs
again for the lines that the limit changed, and updated the two READMEs. The
program of the model proof did not change.

The sentences that the statements follow are in the section "WAIT with a
limit" of docs/isa-v1.md. What E13 says exactly, and the two counts it is
proven with, are Claude's choice.

A second Claude session, which had not written the proofs, reviewed the pull
request once. It reported that it tried 19 wrong engines of its own against
the proofs, which caught all of them, and that no statement is looser than the
section allows. It found that this part stood between the two parts after it,
where the words "the part before this one" in the second of them pointed at
it; Claude moved it here and changed nothing in those two. It also found a
sentence in docs/decisions.md that named only one of the two statements at
which the formal job had failed, and a comment in the proof that said more
than is true. Claude repaired both.

Claude drafted this part and the entry in docs/decisions.md.

Totals: no test was added or changed. All 149 suites pass on the branch, with
3,727 tests, none failed.

WAIT with a limit: what Claude wrote for it. The cloud session that wrote the
spec and the tests of the memory change wrote the same for a WAIT that gives
up: the section "WAIT with a limit" of docs/isa-v1.md, the model's and the
assembler's part, 62 tests of the model and the assembler, 12 engine tests, 7
chip tests, new counts in the two random tests, a brief that says what the RTL
has to do and not how, and a review prompt. It tested them against a scratch
version of its own on top of my engine.

On 12-30, for the WAIT with a limit, Claude also changed one of its chip tests
from the spec alone, which had set the bit that is LIMIT now, and wrote 11
more, test/test_spec_only_wait.py, from the section's text and before the RTL
of the limit was written. It added the limit to its second model and 21 rows
to docs/promises.md. It pointed out one sentence of the Timing model that the
section had to amend. No chip had run the new tests when they were frozen.

I have seen no scratch version and no RTL of Claude's for this change.

These files were written and committed before the RTL of this change. The
RTL is a commit of its own after them on this branch, and a later entry
says how it was written and what help I had with it.

Claude drafted this part and the two entries in docs/decisions.md, and its
script added them to the two files.

The RTL of WAIT with a limit: how it was written. I read the brief in full
first. Then I gave the brief to another AI tool and talked the change through
with it before writing anything. I wrote all of the RTL for the limit in
src/engine.v myself. When I had the tool check my code, it found one syntax
error and suggested some extra comments. I typed the fix and the comments in
myself. The tool wrote nothing into the file.

That is my account as I wrote it down for Claude's script on 12-30, after I
committed the RTL, word for word.

A Claude session that worked in my checkout that evening ran the checks of the
pack on my RTL and reviewed it. It changed no file under src/ and found no
fault.

The order of that evening, because the part before this one says that the RTL
is a commit after Claude's files: Claude's script showed me that part and the
two entries in docs/decisions.md before I began the RTL, and I confirmed them
at 8:10 PM. I committed the RTL at 9:28 PM, after every suite had passed on
it, and pushed the branch at 9:59 PM.

A script of Claude's then merged main into this branch. Main had four more
pull requests by then: Claude's further tests of the PS/2 receivers, its
proofs on the chip with memory macros, its AGENTS.md, and my memory change.
Nothing of them collided with this branch. Before it committed the merge the
script compared the merged files with the ones Claude had tested, and ran the
number check.

Claude read the jobs of the push on GitHub, and started the power check of the
layout after I said yes to it. The figures in docs/decisions.md under this
date, in the entry on the RTL and its layout, are from their logs. The figures
of the runs on my laptop are the ones the session there reported.

I read this part and the entry in docs/decisions.md before they went in.

Claude drafted this part, but for my account, and the entry in
docs/decisions.md, and its script added them to the two files.

The proofs for the frame memory, the change that the part after this one is
about. After my push of its RTL the formal job was red, as expected. In one
cloud session Claude brought isa/wait into a branch of its own, wrote the
statements about the memory in the proof of the chip and in the proof of the
host port, taught the proof of the model the memory, and wrote 116 broken
designs and 75 planted faults to test them with. It changed nothing in src/.
What the statements say follows the section "Frame memory" of docs/isa-v1.md;
how they are cut up and the helpers are Claude's choice.

One sentence of that section did not hold, and Claude rewrote it and added a
point, "A write while a loop plays". The entry in docs/decisions.md says what
it is about. A review by another session of Claude then found that the new
point ended in a sentence that was not true either, and that the proof had left
that case out without saying so. Claude corrected both. The text is Claude's
proposal for me to accept or to strike.

Claude then moved the quotation in its tests from the spec alone and wrote one
more test and seven rows of docs/promises.md for the new point, from the
point's text. When the review found its last sentence false, Claude moved the
quotation again and wrote a second test and two rows for the case that the
point now names. Unlike the first 19 tests of the memory, these two were
written after the RTL; Claude had not read the RTL and had been told that it
does what the point says.

A second cloud session took main in, ran the proofs and every suite again,
brought the two READMEs of the proofs up to date and drafted this part and the
entry in docs/decisions.md. It changed no statement, no broken design and no
planted fault. It took seven lines out of the list of wrong versions of
programs/eth_tx.s that may pass, because a test catches them now.

Totals: two tests were added. All 155 suites pass on the branch with main in it,
3,942 tests, none failed, 14 skipped.

Frame memory: what Claude wrote for it. On 12-30 Claude put four choices to
me in a design note (the size, a queue beside the engines or a memory the
program addresses, which host command, where the program counter is read)
with a recommendation for each, and I took all four. A cloud session then
wrote the section "Frame memory" of docs/isa-v1.md, the model's part,
64 tests of the model, 20 chip tests, the frames of the memory in
the random chip test, a dead model of the macro for the bench of dead
macros, the layout settings of the macro, a brief that says
what the RTL has to do and not how, and a review prompt. It tested them
against a scratch version of its own, and laid that version out once to
try the settings.

For the frame memory, Claude also changed two places of its chip tests from
the spec alone, which had sent the host command that is the MEM frame now,
and wrote 19 more, test/test_spec_only_frame.py, from the section's text and
before the RTL of the memory was written. It added the memory to its second
model and 60 rows to docs/promises.md. It asked about two sentences of the
section that could be read in two ways, and they were reworded before a test
was written. No chip had run the new tests when they were frozen.

I have seen no scratch version and no RTL of Claude's for this change.

These files were written and committed before the RTL of this change. The
RTL is a commit of its own after them on this branch, and a later entry
says how it was written and what help I had with it.

Claude drafted this part and the two entries in docs/decisions.md, and its
script added them to the two files.

Line unit: what Claude wrote for it. On 12-31 Claude put five choices to
me in a design note (how many units, fixed pads or chosen ones, the clock
at which full speed is stated, a bit for low speed, the day it stops),
with a recommendation for each, and I took all five. Three more it
settled inside those answers and put in front of me in the brief: that
LINECFG has two bits, that ON = 0 holds the unit in its reset state, and
that CRCB takes eight ticks without stalling. A cloud session then wrote
the section "Line unit" of docs/isa-v1.md, the model's part and the
assembler's, a far end of the line and a listener for the tests,
94 tests of the model, 14 tests of the engine, 23
chip tests, the new instructions and the line's packets in both random
tests, a brief that says what the RTL has to do and not how, and a review
prompt. It tested them against a scratch version of its own, laid that
version out to see whether it routes, and ran it against a USB host core
it did not write. A second session reviewed all of it before it reached
me, with the USB standard's numbers written down first from pages of
revision 1.1 and from what it knew, and found the texts claiming more
than the receiver does; Claude read USB 2.0 itself for the repair, and
the section, the brief and the log entry were corrected and now give
the limits as measured. That first receiver read D+ alone. Claude
measured a second one that reads both lines and laid it out, I chose it
on 01-01, and Claude rewrote the section, the model and the tests for
it before any RTL. The same session reviewed that too and found the
case left open wider than the texts said; they say it now as measured.

For the line unit, Claude also changed five of its chip tests from the spec
alone, which had used opcodes 11 to 13 and two registers as reserved ones,
and wrote 27 more, test/test_spec_only_line.py, from the section's text and
before the RTL of the unit was written. It added the unit and the three
instructions to its second model and 100 rows to docs/promises.md. It asked
about ten places of the section that could be read in more than one way or
said nothing, and the section was reworded before a test took a reading.
When I chose the receiver that reads both lines, Claude wrote that part of
its second model again from the new text and changed nine of the tests,
still before the RTL. No chip had run the tests when they were frozen.

I have seen no scratch version and no RTL of Claude's for this change.

These files were written and committed before the RTL of this change. The
RTL is a commit of its own after them on this branch, and a later entry
says how it was written and what help I had with it.

Claude drafted this part and the entry in docs/decisions.md, and its
script added them to the two files.
