# The numbers in the docs, checked against the repository

Written by Claude; see docs/ai-use.md.

The docs say that a program has 17 words, that 92 of its 98 wrong versions
are caught, that 2,254 wrong edits of the RTL are caught, that a tick is
111.12 us. Such a sentence is right on the day it is written. Then a program
loses a word or a test is added, and nothing makes the sentence follow.

`check.py` finds these numbers in the text, works each one out again from
the files, and fails when the two differ. `tests/test_numbers.py` runs it in
the test job, so a pull request that changes a program and not the sentence
about it is red.

    python verification/numbers/check.py            what differs, and what is not checked
    python verification/numbers/check.py --all      every number, with what it was compared to

## What is checked

On the day it was written the script found 207 numbers and worked out 149.

| Number | Where | Worked out from |
|---|---|---|
| The words of a program | docs/flexibility-probe.md: each row of the result table, and every "programs/x.s, N words"; the other docs; the headers of programs/*.s | the assembler |
| Wrong versions made, caught and passing, for a program with a list | the probe's rows and notes; the table in verification/wrong-programs/README.md | run.py's rules and passes/x.txt |
| Wrong versions made, for a program without a list | the probe's rows | run.py's rules; caught and passing only by their sum |
| Wrong edits made, caught, proven and left | the 12-31 column and the sentences of verification/wrong-edits/README.md | results.csv |
| The host port's frame and byte rates | the probe | mockingbird/model.py |
| The length of a tick beside its CLKDIV | the headers of programs/*.s | 20 ns a clock, and the program's own .cfg line |

The script finds a number by the words beside it. A number, or a list of
numbers, before "words" is a size: "23 words", "18 and 17 words", "all 64
program words". A sentence with "caught", or with a number before
"versions", is about wrong versions: "98 versions with one change each, 93
caught and 5", "36 versions, all caught", "Of 157 versions 147 are caught".
A row that gives two sizes needs two programs of those sizes.

Such a number that no rule explains is an error, and so is a sentence about
wrong versions that the script cannot read. A new sentence of these kinds
has to get a rule, or an entry in the script's lists of what is not checked,
with the reason.

A size or a count in other words is not seen at all, and so not checked: "a
32-word page", "four of the 64 words", a count of wrong versions in a
sentence with neither "versions" nor "caught". The first version of this
script claimed more than that. A review on 12-29 changed numbers in wordings
it did not read, and it stayed green; the wordings found then are read now,
and tests/test_numbers.py holds each of them.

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

For eleven rows whose program has no list yet, the number of wrong versions in
the row is not the number run.py makes today. In rows 2, 7, 8, 15 and 17 the
versions were counted before run.py's rules: 20, 25, 34, 29 and 20, where
run.py makes 88, 49, 267, 106 and 136. In rows 11, 34, 35, 44, 48 and 51 the
count is off by one to three, so the program or the rules changed after it.
The script names these eleven in a list, STALE, and reports them at every run.
It does not fail on them: the right numbers need the versions run again, which
is what gives a program its list. It fails on any other count that run.py does
not make, and on an entry of the list whose sentence has changed. Row 9 was
the fourteenth, until its two programs got their lists. Row 16 was the
thirteenth, until the versions of programs/i2c_target.s were run when the
program changed on 12-28: the row has their count now, 282. Row 47 was the
twelfth, until the versions of programs/capture.s were run when its header
changed on 12-31: the row has their count now, 71.

## What is not checked

The script prints this list at every run.

- Times, rates and windows that a test measures. The tests assert most of
  them, but the script cannot tell which sentence belongs to which assertion.
- Wrong versions of programs without a list: how many are caught and how
  many pass, beyond the sum; and the eleven counts in STALE.
- A rate beside its CLKDIV, as in "CLKDIV 42 (99.2 kHz)". The script only
  looks whether the two give a whole number of ticks, and fails if they do
  not. It cannot work out how many ticks the program takes for a period, so
  a rate that is half or twice the true one passes. These nine are counted
  as not checked.
- A size or a count in a wording the script does not read, as said above.
- The columns of verification/wrong-edits/README.md before the last one.
- The numbers of the proofs in verification/formal, model and netlist. Each
  needs its proof run, or the hardened netlist.
- Area, timing and the other hardening figures in docs/info.md.
- docs/decisions.md and docs/ai-use.md: an entry says what was true on its
  date. The ISA documents are not read either: their numbers are the
  definition, and the tests hold the chip to them.

## How the script itself is tested

`tests/test_numbers.py` makes each of the 149 numbers one more in a copy of
its file and looks whether the script calls it wrong. It does for all 149.
It does the same with the number made in each of the 47 sentences about
wrong versions, also those of programs without a list. It puts a wrong
number into each wording that the review of 12-29 found unread, splits
sizes over a line end, and adds sentences that the script cannot read,
which have to come out as errors. It also holds the script to the 207
numbers it reads today, so that none drops out unseen.

One more is a small change. A number that is wrong by more can still pass
where the rule is weak: a size that happens to be the size of another
program of the same row, and the rates named above.
