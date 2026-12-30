"""The numbers the docs state, against the repository. Written by Claude; see
docs/ai-use.md and verification/numbers/README.md.

verification/numbers/check.py finds the numbers in the docs that the
repository can give again (a program's words, wrong versions made and caught,
wrong edits caught, a tick's length) and works each out. The first test here
is that check: it fails when a sentence and the repository differ, and when a
number of a kind the script knows has no rule. The others test the script: a
check that notices nothing would pass as well.
"""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("numbers_check", ROOT / "verification" / "numbers" / "check.py")
numbers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(numbers)

PROBE = numbers.PROBE
TEXTS = numbers.texts()
FOUND = numbers.check()
AGREE = [f for f in FOUND if f.state == "checked"]

# Numbers the script calls right and would also call right if they were one more: (file, the number as the report
# names it): why. The second test holds this list exact.
WEAK = {
    (PROBE, "row 20: 17 words"): "the row has a program of 17 words and one of 18, and the script does not know which the sentence means",
    (PROBE, "CLKDIV 2 (5 MHz)"): "a rate with no decimal place: 6 MHz would pass as 4 ticks, which give 6.25",
}


def test_every_number_the_docs_state_agrees_with_the_repository():
    wrong = [str(f) for f in FOUND if f.state not in ("checked", "not checked")]
    assert not wrong, ("the docs and the repository differ. Correct the sentence, or the rule if the sentence is right "
                       "(python verification/numbers/check.py prints this list):\n" + "\n".join(wrong))
    assert len(AGREE) >= 140, f"only {len(AGREE)} numbers were checked, where 149 were when this test was written: has a document moved?"


def one_more(text, at):
    m = re.compile(r"[\d,]*\d(?:\.\d+)?").match(text, at)
    old = m[0]
    new = old[:-1] + str((int(old[-1]) + 1) % 10) if "." in old else f"{int(old.replace(',', '')) + 1:,}" if "," in old else str(int(old) + 1)
    return text[:at] + new + text[m.end():]


def test_a_number_that_is_one_more_is_noticed_for_every_number_checked():
    """Each number the script calls right is made one more in a copy of its
    file, and the script has to stop calling it right. The two for which it
    does not are in WEAK with the reason."""
    weak = set()
    for f in AGREE:
        again = [g for g in numbers.check({f.file: one_more(TEXTS[f.file], f.at)}) if (g.file, g.at) == (f.file, f.at)]
        if again and again[0].state == "checked":
            weak.add((f.file, f.what))
    assert weak == set(WEAK)


def state_of(found, what):
    hits = [f for f in found if what in f.what]
    assert len(hits) == 1, f"{len(hits)} numbers are named {what!r}"
    return hits[0].state


def changed(file, old, new):
    assert TEXTS[file].count(old) == 1, f"{old!r} stands {TEXTS[file].count(old)} times in {file}"
    return numbers.check({file: TEXTS[file].replace(old, new)})


VERSIONS = re.compile(r"(\d+) versions([^;|]*?) with one change each, (\d+) caught and (\w+)")
TABLE = "verification/wrong-programs/README.md"
TABLE_ROW = re.compile(r"^\| (\w+)\.s \| (\d+) \| (\d+) \| (\d+) \|$", re.M)


def with_number(file, m, group, value):
    """The file's text with one number of a match replaced."""
    text = TEXTS[file]
    return text[:m.start(group)] + str(value) + text[m.end(group):]


@pytest.mark.parametrize("caught, passing", [(-1, +1), (+1, -1), (0, +1)])
def test_wrong_versions_in_a_row_of_the_probe_are_held_to_the_list_of_those_that_pass(caught, passing):
    """The first row of the probe whose program has a list in
    verification/wrong-programs/passes: with one version moved from caught to
    passing, or back, or one more passing, the row is no longer right. No
    program is named here, so that this file does not count as a test of
    one for verification/wrong-programs/run.py."""
    row = next(f for f in FOUND if f.file == PROBE and "wrong versions" in f.what and f.state == "checked")
    m = VERSIONS.match(TEXTS[PROBE], row.at)
    text = with_number(PROBE, m, 4, numbers.number(m[4]) + passing)        # the later number first: the places before it stay
    text = text[:m.start(3)] + str(int(m[3]) + caught) + text[m.end(3):]
    again = [f for f in numbers.check({PROBE: text}) if (f.file, f.at) == (PROBE, row.at)]
    assert [f.state for f in again] == ["DRIFT"]


@pytest.mark.parametrize("column, by", [(3, -1), (4, +1), (2, +1)])
def test_the_table_of_wrong_versions_is_held_to_run_py_and_the_lists(column, by):
    m = TABLE_ROW.search(TEXTS[TABLE])
    assert state_of(FOUND, f"{m[1]}.s: ") == "checked"
    found = numbers.check({TABLE: with_number(TABLE, m, column, int(m[column]) + by)})
    assert state_of(found, f"{m[1]}.s: ") == "DRIFT"


def test_a_list_of_passing_versions_without_a_row_in_the_table_is_noticed():
    m = TABLE_ROW.search(TEXTS[TABLE])
    found = numbers.check({TABLE: TEXTS[TABLE].replace(m[0] + "\n", "")})
    assert state_of(found, f"passes/{m[1]}.txt") == "DRIFT"


def test_a_size_that_no_rule_explains_is_not_passed_over():
    found = numbers.check({PROBE: TEXTS[PROBE] + "\nThe new program is 12 words long.\n"})
    assert [f.state for f in found if f.says == 12 and "The new program is 12 words" in f.what] == ["unknown"]


def test_an_entry_for_words_that_are_gone_is_noticed():
    """NOT_CHECKED_WORDS and the sentences of the wrong-edits README that
    have a rule: when the words go, the entry or rule has to go with them."""
    found = changed(PROBE, "estimated 26 to 30 words", "estimated 26 to 30 instructions")
    assert any(f.state == "DRIFT" and "NOT_CHECKED_WORDS" in f.what for f in found)
    found = changed("verification/wrong-edits/README.md", "A second, aimed set of", "A second set of")
    assert any(f.state == "DRIFT" and "sentence this rule checks is gone" in f.detail for f in found)


def test_what_the_script_reads_and_what_it_leaves():
    assert PROBE in TEXTS and "verification/wrong-edits/README.md" in TEXTS and any(file.startswith("programs/") for file in TEXTS)
    assert not any(file.startswith("docs/isa-") or file in ("docs/decisions.md", "docs/ai-use.md") for file in TEXTS)
    assert len(numbers.NOT_CHECKED) == 6          # the README beside the script lists the same six kinds
