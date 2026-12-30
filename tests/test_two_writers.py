"""The comparison of verification/two-writers, repeated. Written by Claude; see
docs/ai-use.md and verification/two-writers/README.md.

For six programs a second writer, who had not seen the program or its tests,
wrote the same program from the protocol's definition. compare.py runs each
pair on the model with the same inputs and reports where they differ. These
tests run its short form and hold the report to results.txt line for line,
so a change to one of the six programs, to a second program or to the model
that moves a byte or a time in the report fails here until someone has read
the new lines and committed them.

wrong_first.py puts wrong versions of a first program into the comparison, to
see that it can say "different" at all. Its result, wrong-first.txt, is made
by hand; the last tests hold it to its own sums and make some of its lines
again.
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
spec = importlib.util.spec_from_file_location("two_writers_wrong_first", HERE / "wrong_first.py")
wrong_first = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wrong_first)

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


WRONG = (HERE / "wrong-first.txt").read_text()


def test_the_record_of_wrong_first_programs_adds_up():
    heads = re.findall(r"^== (\w+): (\d+) of its (\d+) wrong versions, (\d+) noticed$", WRONG, re.M)
    assert [h[0] for h in heads] == list(compare.CASES)
    for name, tried, made, noticed in heads:
        lines = re.search(rf"^== {name}: .*?\n(?=\n|\Z)", WRONG, re.M | re.S)[0].split("\n")[1:-1]
        assert len(lines) == int(tried) <= int(made) == wrong_first.drawn(name, 0)[0]
        assert sum(line.startswith("  noticed: ") for line in lines) == int(noticed)
        assert sum(line.startswith("  NOT NOTICED ") for line in lines) == int(tried) - int(noticed)
    assert WRONG.rstrip().endswith(f"\n{sum(int(h[3]) for h in heads)} of {sum(int(h[1]) for h in heads)} noticed")


@pytest.mark.parametrize("name", list(compare.CASES)[2:4])           # the two cases whose comparison is shortest
def test_a_wrong_first_program_is_noticed_again_as_recorded(name):
    """The first three recorded versions of two cases, made and judged
    again: the same versions, with the same results."""
    recorded = re.search(rf"^== {name}: .*?\n(?=\n|\Z)", WRONG, re.M | re.S)[0].split("\n")[1:4]
    _, versions = wrong_first.drawn(name, 3)
    again = [f"  {wrong_first.judge((name, version)):42} {what}" for what, version in versions]
    assert again == recorded
    assert any(line.startswith("  noticed: ") for line in again)
