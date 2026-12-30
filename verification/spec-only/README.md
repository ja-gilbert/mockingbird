# Records of the chip tests written from the spec alone

Written by Claude. These are the two runs that docs/decisions.md and
docs/ai-use.md of 12-28-2026 cite for test/test_spec_only_chip.py, as they ran
in the session's scratch folder. They are a record: the two scripts name
folders of that scratch folder and do not run from here as they stand. No job
runs them.

**The second model with one place changed** (before the freeze, before the RTL
was opened). `mutate.py` makes every one-place change it can to
test/spec_chip.py and runs the tests on each in plain Python.
`mutants.txt` has one line for each: the line of spec_chip.py, the change, the
first test that failed or `NOT CAUGHT`, and the text of the line.

**The Verilog with one wrong edit** (after the freeze). `rtl_edits.py` takes
edits from verification/wrong-edits/edits.json, makes each in a scratch copy
of src/ and runs the frozen tests on it, the short ones first
(`short_first.py`), up to the first that fails.

- `wrong-edits-sample.csv`: the sample, `sample:300:1`, drawn with seed 1 from
  the edits that the project's suites had found on c12d17c. In this pass the
  random test ran shortened.
- `wrong-edits-second-pass.csv`: the edits the first pass had missed, with the
  random test at its full length. One more of the sample fails here, E0696.
- `wrong-edits-left.csv`: the edits that passed every suite of the project on
  c12d17c, and a run with no edit at all.

The columns: the edit's id, file, line and description and the project's
result as verification/wrong-edits/results.csv had them, then what the frozen
tests did and the first test that failed with its message.
