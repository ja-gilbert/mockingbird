"""The numbers the docs state, against the repository. Written by Claude; see
docs/ai-use.md and verification/numbers/README.md.

verification/numbers/check.py finds the numbers in the docs that the
repository can give again (a program's words, wrong versions made and caught,
wrong edits caught, a tick's length) and works each out. The first test here
is that check: it fails when a sentence and the repository differ, and when a
number that stands as a size or as a count of wrong versions has no rule. The
others test the script: a check that notices nothing would pass as well.

No program is named in this file. verification/wrong-programs/run.py takes a
file in tests/ that names a program for one of that program's tests.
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
TABLE = "verification/wrong-programs/README.md"
TEXTS = numbers.texts()
FOUND = numbers.check()
AGREE = [f for f in FOUND if f.state == "checked"]
VERSIONS = [f for f in FOUND if hasattr(f, "places")]           # the sentences about wrong versions
BAD = ("DRIFT", "unknown")


def test_every_number_the_docs_state_agrees_with_the_repository():
    wrong = [str(f) for f in FOUND if f.state not in ("checked", "not checked")]
    assert not wrong, ("the docs and the repository differ. Correct the sentence, or the rule if the sentence is right "
                       "(python verification/numbers/check.py prints this list):\n" + "\n".join(wrong))
    # None of the numbers read on the day this test was written may drop out unseen. More may come.
    assert len(FOUND) >= 207, f"the script reads {len(FOUND)} numbers, where it read 207: a sentence is gone or is no longer read"
    assert len(AGREE) >= 149, f"the script works out {len(AGREE)} numbers, where it worked out 149"


def put(text, span, new):
    return text[:span[0]] + str(new) + text[span[1]:]


def one_more(text, at):
    m = re.compile(r"[\d,]*\d(?:\.\d+)?").match(text, at)
    old = m[0]
    new = old[:-1] + str((int(old[-1]) + 1) % 10) if "." in old else f"{int(old.replace(',', '')) + 1:,}" if "," in old else str(int(old) + 1)
    return put(text, m.span(), new)


def at(found, f):
    """What became of the number that stood where f stands."""
    return [g.state for g in found if (g.file, g.at) == (f.file, f.at)]


def test_a_number_that_is_one_more_is_noticed_for_every_number_checked():
    """Each number the script calls right is made one more in a copy of its
    file, and the script has to call it wrong, or a number that no rule
    explains. Both are errors."""
    missed = [str(f) for f in AGREE if at(numbers.check({f.file: one_more(TEXTS[f.file], f.at)}), f) not in (["DRIFT"], ["unknown"])]
    assert not missed, "\n".join(missed)


def test_every_count_of_wrong_versions_is_held_to_run_py_or_named_as_out_of_date():
    """Also for a program with no list of passing versions: one version more
    in the sentence is an error, and so is a sentence that is known to be out
    of date and changes."""
    assert len(VERSIONS) >= 47 and len(numbers.STALE) == 13
    for f in VERSIONS:
        found = numbers.check({PROBE: one_more(TEXTS[PROBE], f.at)})
        assert any(g.state == "DRIFT" and (g.at == f.at or g.what.startswith("STALE")) for g in found), str(f)


def state_of(found, what):
    hits = [f for f in found if what in f.what]
    assert len(hits) == 1, f"{len(hits)} numbers are named {what!r}"
    return hits[0].state


def changed(file, old, new):
    assert TEXTS[file].count(old) == 1, f"{old!r} stands {TEXTS[file].count(old)} times in {file}"
    return numbers.check({file: TEXTS[file].replace(old, new)})


@pytest.mark.parametrize("caught, passing", [(-1, +1), (+1, -1), (0, +1)])
def test_wrong_versions_in_a_row_of_the_probe_are_held_to_the_list_of_those_that_pass(caught, passing):
    """The first row of the probe whose program has a list in
    verification/wrong-programs/passes and that says how many are caught and
    how many pass: with one version moved from caught to passing, or back, or
    one more passing, the row is no longer right."""
    row = next(f for f in VERSIONS if f.state == "checked" and len(f.places) == 3 and TEXTS[PROBE][slice(*f.places[2])].isdigit())
    text = TEXTS[PROBE]
    for span, by in ((row.places[2], passing), (row.places[1], caught)):       # the later number first: the places before it stay
        text = put(text, span, int(text[slice(*span)]) + by)
    assert at(numbers.check({PROBE: text}), row) == ["DRIFT"]


# Wordings that the first version of the script passed over, found by the review of 12-29: (the sentence, with the
# number in brackets; whether to look in the probe or in the programs' headers).
WORDINGS = [
    (r"Fits in (\d+) and \d+ words", "probe"),
    (r"\d+ words and a receiver of (\d+):", "probe"),
    (r"(\d+) broken versions, \d+ caught and", "probe"),
    (r"(\d+) versions, all caught", "probe"),
    (r"(\d+) broken versions all caught", "probe"),
    (r"(\d+) of the receiver, \d+ caught and \d+", "probe"),
    (r"\d+ of the receiver, (\d+) caught and \d+", "probe"),
    (r"Of (\d+) versions of the receiver with one fault \d+ are\s+caught", "probe"),
    (r"Of \d+ versions of the receiver with one fault (\d+) are\s+caught", "probe"),
    (r"The program is (\d+) words", "header"),
    (r"Same (\d+) program words", "header"),
    (r"Uses all (\d+) program words", "header"),
]


@pytest.mark.parametrize("wording, where", WORDINGS)
def test_a_wrong_number_is_noticed_in_every_wording_the_review_named(wording, where):
    file, m = next((file, m) for file, text in TEXTS.items() if (file == PROBE) == (where == "probe")
                   for m in [re.search(wording, text)] if m)
    assert not [f for f in FOUND if f.file == file and f.state in BAD]
    found = numbers.check({file: put(TEXTS[file], m.span(1), 99)})
    assert [f for f in found if f.file == file and f.state in BAD], m[0]


def test_a_sentence_about_wrong_versions_in_other_words_is_read_or_is_an_error():
    row = next(f for f in VERSIONS if f.state == "checked" and len(f.places) == 3)
    made, caught = (int(TEXTS[PROBE][slice(*span)]) for span in row.places[:2])
    reworded = put(TEXTS[PROBE], row.places[1], f"{caught} are")                  # "93 are caught and 5"
    assert at(numbers.check({PROBE: reworded}), row) == ["checked"]
    reworded = put(TEXTS[PROBE], row.places[1], f"{caught - 3} are")
    assert at(numbers.check({PROBE: reworded}), row) == ["DRIFT"]
    for unread in (f"\nOnly {caught} caught.\n", f"\nThe tool made {made} versions of it.\n", f"\n{made} versions, {caught} caught.\n"):
        found = numbers.check({PROBE: TEXTS[PROBE] + unread})
        assert [f.state for f in found if f.line > TEXTS[PROBE].count("\n")] == ["unknown"], unread


def test_a_size_is_read_across_the_end_of_a_line():
    """Every size in the running text of the probe that the script calls
    right, with a line end in place of the space before "words"."""
    sizes = [f for f in AGREE if f.file == PROBE and not f.what.startswith(("row", "note")) and re.match(r"\d+ words", TEXTS[PROBE][f.at:])]
    assert len(sizes) >= 10
    for f in sizes:
        space = TEXTS[PROBE].index(" ", f.at)
        text = put(TEXTS[PROBE], (space, space + 1), "\n")
        assert at(numbers.check({PROBE: text}), f) == ["checked"], str(f)
        assert at(numbers.check({PROBE: one_more(text, f.at)}), f) in (["DRIFT"], ["unknown"]), str(f)


def test_a_rate_beside_its_clkdiv_is_never_called_checked():
    """The script cannot work out how many ticks a program takes for a
    period. A rate that fits a whole number of ticks is listed as not
    checked; one that fits none is an error."""
    rates = [f for f in FOUND if f.what.startswith("CLKDIV")]
    assert len(rates) >= 9 and {f.state for f in rates} == {"not checked"}
    for f in rates:
        ticks = int(re.search(r"(\d+) ticks", f.detail)[1])
        m = re.compile(r"[\d.]+").match(TEXTS[PROBE], f.at)
        wrong = float(m[0]) * ticks / (ticks + 0.5)                               # half a tick out
        assert at(numbers.check({PROBE: put(TEXTS[PROBE], m.span(), f"{wrong:.2f}")}), f) == ["DRIFT"], str(f)


TABLE_ROW = re.compile(r"^\| (\w+)\.s \| (\d+) \| (\d+) \| (\d+) \|$", re.M)


@pytest.mark.parametrize("column, by", [(3, -1), (4, +1), (2, +1)])
def test_the_table_of_wrong_versions_is_held_to_run_py_and_the_lists(column, by):
    m = TABLE_ROW.search(TEXTS[TABLE])
    assert state_of(FOUND, f"{m[1]}.s: ") == "checked"
    found = numbers.check({TABLE: put(TEXTS[TABLE], m.span(column), int(m[column]) + by)})
    assert state_of(found, f"{m[1]}.s: ") == "DRIFT"


def test_a_list_of_passing_versions_without_a_row_in_the_table_is_noticed():
    m = TABLE_ROW.search(TEXTS[TABLE])
    found = numbers.check({TABLE: TEXTS[TABLE].replace(m[0] + "\n", "")})
    assert state_of(found, f"passes/{m[1]}.txt") == "DRIFT"


def test_a_size_that_no_rule_explains_is_not_passed_over():
    found = numbers.check({PROBE: TEXTS[PROBE] + "\nThe new program is 12 words long.\n"})
    assert [f.state for f in found if f.says == 12 and "The new program is 12 words" in f.what] == ["unknown"]
    header = next(file for file in TEXTS if file.endswith(".s"))
    found = numbers.check({header: TEXTS[header] + "; One loop of it is 3 words.\n"})
    assert [f.state for f in found if f.file == header and f.says == 3] == ["DRIFT"]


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
    assert len(numbers.NOT_CHECKED) == 8          # the README beside the script lists the same eight kinds
