# The numbers in the docs, checked against the repository

Written by Claude; see docs/ai-use.md.

The docs say that a program has 17 words, that 92 of its 98 wrong versions
are caught, that 1,950 wrong edits of the RTL are caught, that a tick is
111.12 us. Such a sentence is right on the day it is written. Then a program
loses a word or a test is added, and nothing makes the sentence follow.

`check.py` finds these numbers in the text, works each one out again from
the files, and fails when the two differ. `tests/test_numbers.py` runs it in
the test job, so a pull request that changes a program and not the sentence
about it is red.

    python verification/numbers/check.py            what differs, and what is not checked
    python verification/numbers/check.py --all      every number, with what it was compared to

## What is checked

On the day it was written the script found 191 numbers and worked out 149.

| Number | Where | Worked out from |
|---|---|---|
| The words of a program | docs/flexibility-probe.md: each row of the result table, and every "programs/x.s, N words"; the other docs | the assembler |
| Wrong versions made, caught and passing, for a program with a list | the probe's rows; the table in verification/wrong-programs/README.md | run.py's rules and passes/x.txt |
| Wrong versions for a program without a list | the probe's rows | only that made is caught plus passing |
| Wrong edits made, caught, proven and left | the 12-28 column and the sentences of verification/wrong-edits/README.md | results.csv |
| The host port's frame and byte rates | the probe | mockingbird/model.py |
| A rate beside its CLKDIV | the probe | that the two give a whole number of ticks at 50 MHz, or at 60 where the text says so |
| The length of a tick beside its CLKDIV | the headers of programs/*.s | 20 ns a clock, and the program's own .cfg line |

A number of one of these kinds that no rule covers is an error too. A new
sentence with a size in it has to get a rule, or an entry in the script's
list of what is not checked, with the reason.

## What it found when it was first run

Three sentences in docs/flexibility-probe.md were wrong, and the pull request
that brought this check corrects them:

- Row 16 said that programs/i2c_target.s is 63 of the 64 words. It is 64, and
  was on the day the row was written. The log entry of 12-18 says 63 as
  well; it stays as it was written.
- Row 19 and its note said that programs/uart_rx_parity.s is 17 words. It is
  16, and was on the day it was written.
- Row 52 said that 92 of the 98 wrong versions of programs/rc5_rx.s are
  caught and 6 pass. A test added on 12-28 caught one more: 93 and 5, as the
  list in verification/wrong-programs has it.

For ten rows whose program has no list yet, the number of wrong versions in
the row is not the number run.py makes today. In rows 2, 8 and 15 the
versions came from an earlier script with other rules: 20, 34 and 29, where
run.py makes 88, 267 and 106. In rows 11, 34, 35, 44, 47, 48 and 51 the
count is off by one to three, so the program or the rules changed after it.
The script reports these and does not fail on them: the right numbers need
the versions run again, which is what gives a program its list.

## What is not checked

The script prints this list at every run.

- Times, rates and windows that a test measures. The tests assert most of
  them, but the script cannot tell which sentence belongs to which assertion.
- Wrong-version counts of programs without a list, beyond the sum.
- The 12-22 and 12-27 columns of verification/wrong-edits/README.md.
- The numbers of the proofs in verification/formal, model and netlist. Each
  needs its proof run, or the hardened netlist.
- Area, timing and the other hardening figures in docs/info.md.
- docs/decisions.md and docs/ai-use.md: an entry says what was true on its
  date. The ISA documents are not read either: their numbers are the
  definition, and the tests hold the chip to them.

## How the script itself is tested

`tests/test_numbers.py` makes each of the 149 numbers one more in a copy of
its file and looks whether the script notices. It does for 147. The two it
misses are listed in the test with the reason: a row with a program of 17
words and one of 18, where the script does not know which the sentence
means, and a rate written with no decimal place.
