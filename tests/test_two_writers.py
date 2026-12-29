"""The comparison of verification/two-writers, repeated. Written by Claude; see
docs/ai-use.md and verification/two-writers/README.md.

For six programs a second writer, who had not seen the program or its tests,
wrote the same program from the protocol's definition. compare.py runs each
pair on the model with the same inputs and reports where they differ. These
tests run its short form and hold the report to results.txt line for line,
so a change to one of the six programs, to a second program or to the model
that moves a byte or a time in the report fails here until someone has read
the new lines and committed them.
"""
import importlib.util
import re
from pathlib import Path

import pytest

from mockingbird import asm

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "verification" / "two-writers"
spec = importlib.util.spec_from_file_location("two_writers_compare", HERE / "compare.py")
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)

RESULTS = (HERE / "results.txt").read_text()
AGAIN = "python verification/two-writers/compare.py > verification/two-writers/results.txt"


def recorded(name):
    return re.search(rf"^== {name}: .*?\n(?=\n|\Z)", RESULTS, re.M | re.S)[0]


@pytest.mark.parametrize("name", compare.CASES)
def test_the_two_programs_still_compare_as_recorded(name):
    text, _ = compare.section(name)
    assert text == recorded(name), f"the comparison of {name} is not the one in results.txt. Read what changed, then: {AGAIN}"


def test_the_record_has_every_case_and_its_total_is_the_sum():
    heads = re.findall(r"^== (\w+): first (\d+) words, second (\d+) words, (\d+) differences$", RESULTS, re.M)
    assert [h[0] for h in heads] == list(compare.CASES)
    assert RESULTS.rstrip().endswith(f"\n{sum(int(h[3]) for h in heads)} differences in all")
    for name, _, _, diffs in heads:
        assert recorded(name).count("\nDIFF ") == int(diffs)


def test_the_long_form_has_the_same_differences():
    """results-full.txt is the same report with the long sweeps, made by hand
    with --full. It may measure more, and has to have a DIFF line for every
    case that has one in the short form."""
    full = (HERE / "results-full.txt").read_text()
    for name in compare.CASES:
        short = re.search(rf"^== {name}: .*, (\d+) differences$", RESULTS, re.M)[1]
        assert re.search(rf"^== {name}: .*, {short} differences$", full, re.M), f"{name}: results-full.txt counts other differences than results.txt"


@pytest.mark.parametrize("name", compare.CASES)
def test_a_second_program_fits_the_chip_and_is_not_in_the_entry(name):
    words = asm.assemble((HERE / name / "second.s").read_text()).words
    assert len(words) <= 64
    for kept in ("sheet.md", "definition.md", "NOTES.md"):
        assert (HERE / name / kept).is_file(), f"{name}/{kept} is what the second writer was given or wrote"
    assert not list((ROOT / "programs").glob("*second*")), "the second programs are for the comparison only"
