# Wrong versions of a program: do its tests notice?

A program passes its tests. Would they fail if one instruction were wrong?
run.py asks that for every instruction. It makes every version of a program
with one small fault, runs the program's model tests on each in a scratch
copy, and counts a version as caught when a test fails. The folder
wrong-edits beside this one does the same to the RTL in src/.

Everything in this folder was written by Claude; docs/ai-use.md has the
record.

    python verification/wrong-programs/run.py rc5_rx  # a program by name
    python verification/wrong-programs/run.py         # what this branch changes

**The faults** are made by rule, so that nobody chooses which ones the tests
are asked to catch. An instruction becomes a NOP, takes one tick more or
less, or changes places with the next one. A jump, far or not, loses or
turns its condition, or goes to the next label. A number is one off, a level
is the other one, a WAIT with a limit loses the limit, a PUSH or PULL waits
or stops waiting, a MOV is inverted or loses its inversion. A CRC loads ones
for zeros or zeros for ones, or zeros where its halves should change places,
or takes its bit from the other shift register, or from itself for the pin
and the other way round. A .cfg or .pin value is one off, the last word and
the upper half of the polynomial among them. A version that does not
assemble, or gives the same words and settings as the program, is not
counted.

**Caught** means that pytest has named a test or a file that failed. Tests
that take ten times as long as on the right program count too, and the report
says how many. Whatever else happens is an error of the run: a line of the
program that the rules cannot read, a test that is skipped on the right
program, a pytest that is killed, a version without a result.

**The versions that pass** are in passes/, one file for each program, with a
reason for each. Most are two instructions that may stand in either order, or
a wait that may be a tick longer. A reason that begins with "not measured:"
names a number in the program's header or in the docs that would then be
wrong, while every device that keeps to its protocol still works. One that
begins with "hole:" names something that could go wrong without a test
failing. The list has to be exact: the run fails when a version passes that is
not listed, and also when a listed one is caught by now. Whether a reason is a
good one, only a reader can tell.

| Program | Wrong versions | Caught | Pass, listed with a reason |
|---|---|---|---|
| bmc_rx.s | 140 | 134 | 6 |
| capture.s | 71 | 71 | 0 |
| dht22.s | 88 | 80 | 8 |
| ds18b20_check.s | 321 | 277 | 44 |
| eth_rx.s | 157 | 147 | 10 |
| eth_tx.s | 234 | 215 | 19 |
| i2c_line_check.s | 599 | 458 | 141 |
| i2c_target.s | 282 | 220 | 62 |
| ir_nec_rx.s | 149 | 131 | 18 |
| link_pulse.s | 36 | 36 | 0 |
| manchester_rx.s | 86 | 82 | 4 |
| pdm_rx.s | 54 | 52 | 2 |
| ps2_rx.s | 66 | 58 | 8 |
| ps2_rx_parity.s | 149 | 136 | 13 |
| ps2_rx_timeout.s | 155 | 147 | 8 |
| ps2_tx.s | 141 | 113 | 28 |
| pulse_width.s | 76 | 66 | 10 |
| quadrature.s | 98 | 93 | 5 |
| rc5_rx.s | 98 | 93 | 5 |
| usb_rx.s | 152 | 141 | 11 |

**On a pull request**, .github/workflows/programs.yaml does what the second
line above does, with a job of its own for each program, side by side: its
first job asks run.py --list for the names, and its last job, `programs`,
fails unless every one of them passed. It takes every program that the pull
request adds or changes, or whose list it changes. A changed test file or
decoder counts for the programs that use it, if they have a list and are not
more than four. The first job's report names the changed files that got no
run, or not for all programs that use them. asm.py, model.py and
tests/bench.py are always among those.

Programs without a list have not been through it here yet. They get theirs
when a pull request next touches them.
