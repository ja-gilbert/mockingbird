"""verification/wrong-programs/run.py: does it see all of a program, and does
it call a version caught only when a test has failed on it? Written by Claude;
see docs/ai-use.md."""
import importlib.util
import re
from pathlib import Path

import pytest
from mockingbird import asm

REPO = Path(__file__).resolve().parents[1]
FOLDER = REPO / "verification" / "wrong-programs"
spec = importlib.util.spec_from_file_location("run", FOLDER / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)
# The shortest program with something on its list and a SET to write another way: one more word has to fit in it. It is not
# named here, because run.py takes a test file that names a program for one of its tests.
TEXTS = {p.stem: (REPO / "programs" / f"{p.stem}.s").read_text() for p in (FOLDER / "passes").glob("*.txt")}
NAME = min((name for name, text in TEXTS.items() if re.search(r"SET +[XY],", text) and run.listed(name)),
           key=lambda name: (len(asm.assemble(TEXTS[name]).words), name))
PROGRAM = TEXTS[NAME]
LISTED = run.listed(NAME)


def test_every_word_of_every_program():
    for path in sorted((REPO / "programs").glob("*.s")):
        text = path.read_text()
        words = {what.split(",")[0] for what, _ in run.versions(text) if what.startswith("word ")}
        assert words == {f"word {n}" for n in range(len(asm.assemble(text).words))}, path.name


@pytest.mark.parametrize("old, new", [
    (r"^(\s*\w+:|)(\s*)(SET .*)$", lambda m: m[1] + m[2] + m[3].lower()),      # set x, 5
    (r"(SET +[XY], *)(\d+)", lambda m: f"{m[1]}{int(m[2]):#x}"),               # SET X, 0x5
    (r"(JMP +[XY])(--,)", r"\1 \2"),                                           # JMP X --, there
    (r"$", "\n .word 0"),
    (r"^\.cfg CLKDIV", " .cfg CLKDIV"),
    (r"^\.cfg CLKDIV", ".cfg clkdiv"),
])
def test_a_program_written_another_way(old, new):
    """asm.py makes a program of it. The rules would find fewer places in it, so run.py refuses."""
    text = re.sub(old, new, PROGRAM.rstrip("\n"), count=1, flags=re.M)
    asm.assemble(text)
    assert text != PROGRAM.rstrip("\n")
    with pytest.raises(ValueError):
        run.versions(text)


WITH_A_CRC = """.pin DAT 2
.cfg POLY 1
       CRC  ZEROS
       IN   PIN DAT, 1
       CRC  ISR
again: JMP  again
"""


def test_the_crc_instruction_and_its_polynomial():
    """A CRC gets a version that loads or takes in the other thing, and POLY one that is one off, up and down."""
    whats = [what for what, _ in run.versions(WITH_A_CRC)]
    for what in ("word 0, CRC ZEROS: ZEROS becomes ONES", "word 2, CRC ISR: ISR becomes OSR", ".cfg POLY 1 becomes 2", ".cfg POLY 1 becomes 0"):
        assert what in whats, what


@pytest.mark.parametrize("old, new", [("CRC  ZEROS", "CRC  SWAP"), (".cfg POLY 1", ".cfg POLY 0x1")])
def test_a_crc_that_the_rules_do_not_know(old, new):
    """asm.py makes a program of both. The rules have no wrong version of a SWAP, and would make none of a POLY in hex."""
    text = WITH_A_CRC.replace(old, new)
    asm.assemble(text)
    assert text != WITH_A_CRC
    with pytest.raises(ValueError):
        run.versions(text)


def judge(monkeypatch, on_version, as_it_is=(0, "9 passed in 1.00s", None)):
    """judge() with a pytest that only pretends: on_version(what) is its answer for a wrong version."""
    what_is = {new: what for what, new in run.versions(PROGRAM)}

    def pretend(copy, tests, limit, first=()):
        text = (copy / "programs" / f"{NAME}.s").read_text()
        return as_it_is if text == PROGRAM else on_version(what_is[text])
    monkeypatch.setattr(run, "pytest", pretend)
    return run.judge(NAME, 2)


def answer(what):
    return (0, "", None) if what in LISTED else (1, "", "tests/test_x.py::test_y")


def test_the_list_has_to_be_exact(monkeypatch):
    first = min(LISTED)
    assert judge(monkeypatch, answer)[1]
    report, ok = judge(monkeypatch, lambda what: (1, "", "tests/test_x.py") if what == first else answer(what))
    assert not ok and f"listed, but does not pass: {first}" in report
    report, ok = judge(monkeypatch, lambda what: (0, "", None) if what.endswith("becomes a NOP") else answer(what))
    assert not ok and "passes and is not listed: word 0," in report


def test_what_counts_as_caught(monkeypatch):
    """A named test or file, or the time limit, which the report counts apart. A pytest that was killed, or stopped
    and named nothing, says nothing."""
    first = next(what for what, _ in run.versions(PROGRAM) if what not in LISTED)
    for code, test, fine in ((1, "tests/test_x.py::test_y", True), (2, "tests/test_x.py", True), (1, run.LATE, True),
                             (1, None, False), (2, None, False), (3, None, False), (5, None, False), (-9, None, False)):
        report, ok = judge(monkeypatch, lambda what: (code, "", test) if what == first else answer(what))
        assert ok == fine, (code, test)
        assert ("1 of them by the time limit" in report) == (test == run.LATE)


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_worker_that_dies(monkeypatch):
    def dies(what):
        raise OSError(what)
    assert judge(monkeypatch, dies) == (f"{NAME}: a version has no result", False)


@pytest.mark.parametrize("last, fine", [
    ("33 passed in 8.72s", True), ("33 passed, 2 warnings in 70.10s (0:01:10)", True), ("32 passed, 1 skipped in 8.72s", False),
    ("32 passed, 1 xfailed in 8.72s", False), ("32 passed, 1 xpassed in 8.72s", False), ("no tests ran in 0.01s", False)])
def test_the_program_as_it_is(monkeypatch, last, fine):
    assert judge(monkeypatch, answer, (0, last, None))[1] == fine


def test_which_programs_a_branch_touches():
    own = f"programs/{NAME}.s"
    assert run.touched({own, "README.md", "src/engine.v"}) == ([NAME], [])
    assert run.touched({f"verification/wrong-programs/passes/{NAME}.txt"}) == ([NAME], [])
    assert NAME in run.touched({run.tests_of(NAME)[0]})[0]
    assert run.touched({"mockingbird/asm.py"}) == ([], ["mockingbird/asm.py"])  # all programs use it
    assert run.touched({"tests/test_that_is_gone.py"}) == ([], ["tests/test_that_is_gone.py"])
