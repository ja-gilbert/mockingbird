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


@pytest.mark.parametrize("old, new", [("CRC  ZEROS", "CRC  swap"), (".cfg POLY 1", ".cfg POLY 0x1"), (".cfg POLY 1", ".cfg POLY 1\n.cfg POLYH 0x1")])
def test_a_crc_that_the_rules_do_not_know(old, new):
    """asm.py makes a program of each. The rules know a SWAP in capitals only, and would make no version of a POLY or a
    POLYH in hex."""
    text = WITH_A_CRC.replace(old, new)
    asm.assemble(text)
    assert text != WITH_A_CRC
    with pytest.raises(ValueError):
        run.versions(text)


# The forms of 2026-12-29 and 2026-12-31 (docs/isa-v1.md: "The last word", "Far jump", "CRC of 32 bits", "WAIT with a
# limit"). The program does nothing useful.
WITH_THE_NEW_FORMS = """.pin DAT 2
.cfg JMPPIN 2
.cfg POLY 33568
.cfg POLYH 60856
.cfg LAST 9
idle:  WAIT PIN DAT, 0
       SET  X, 120
       WAIT PIN DAT, 1, LIMIT [3]
       JMPF !X, idle
       CRC  ONES
       IN   PIN DAT, 8
       CRC  ISR
       CRC  SWAP
       JMPF PIN, done
done:  JMPF idle
"""


def versions_of(text, word):
    """What is wrong in each version of one word, without the versions every instruction has."""
    original, start = asm.assemble(text), f"word {word}, "
    found = [what.split(": ", 1)[1] for what, new in run.versions(text) if what.startswith(start) and run.differs(new, original)]
    return sorted(w for w in found if w != "becomes a NOP" and not w.startswith("changes places"))


def test_the_forms_of_the_larger_memory_and_the_timed_wait():
    """A WAIT with a limit gets the other level and a version without the limit, and keeps its delay in both. A JMPF
    gets what a JMP gets but the delay, which it cannot have. A SWAP becomes a load of zeros. POLYH and LAST are one
    off, up and down."""
    assert versions_of(WITH_THE_NEW_FORMS, 0) == ["0 becomes 1", "one tick more"]                 # without LIMIT: as before
    assert versions_of(WITH_THE_NEW_FORMS, 2) == ["1 becomes 0", "one tick less", "one tick more", "without LIMIT"]
    assert versions_of(WITH_THE_NEW_FORMS, 3) == ["condition !X becomes always", "goes to done"]
    assert versions_of(WITH_THE_NEW_FORMS, 7) == ["SWAP becomes ZEROS", "one tick more"]
    assert versions_of(WITH_THE_NEW_FORMS, 8) == ["condition PIN becomes !PIN", "goes to idle"]
    assert versions_of(WITH_THE_NEW_FORMS, 9) == ["goes to done"]
    texts = dict(run.versions(WITH_THE_NEW_FORMS))
    original = asm.assemble(WITH_THE_NEW_FORMS)
    for what, word, right in (("word 2, WAIT PIN DAT, 1, LIMIT: 1 becomes 0", 2, "WAIT PIN 2, 0, LIMIT [3]"),
                              ("word 2, WAIT PIN DAT, 1, LIMIT: without LIMIT", 2, "WAIT PIN 2, 1 [3]"),
                              ("word 3, JMPF !X, idle: condition !X becomes always", 3, "JMPF 0"),
                              ("word 3, JMPF !X, idle: goes to done", 3, "JMPF !X, 9"),
                              ("word 7, CRC SWAP: SWAP becomes ZEROS", 7, "CRC ZEROS")):
        words = asm.assemble(texts[what]).words
        assert words[word] == asm.assemble(right).words[0], what
        assert words[:word] + words[word + 1:] == original.words[:word] + original.words[word + 1:], what
    for what, cfg, cfg2 in ((".cfg POLYH 60856 becomes 60857", original.cfg, {"POLYH": 60857}),
                            (".cfg POLYH 60856 becomes 60855", original.cfg, {"POLYH": 60855}),
                            (".cfg LAST 9 becomes 10", {**original.cfg, "START": 10 << 8}, original.cfg2),
                            (".cfg LAST 9 becomes 8", {**original.cfg, "START": 8 << 8}, original.cfg2)):
        new = asm.assemble(texts[what])
        assert (new.words, new.cfg, new.cfg2) == (original.words, cfg, cfg2), what
        assert run.differs(texts[what], original), what


def test_every_word_of_a_program_with_the_new_forms():
    """What test_every_word_of_every_program asks of the programs in programs/, of which none has these forms yet."""
    words = {what.split(",")[0] for what, _ in run.versions(WITH_THE_NEW_FORMS) if what.startswith("word ")}
    assert words == {f"word {n}" for n in range(10)}


def test_a_first_word_and_a_last_word_together():
    """START and LAST share a register. Written so that the rules read both, each gets its wrong versions."""
    text = WITH_THE_NEW_FORMS.replace(".cfg LAST 9", ".cfg START 0\n.cfg LAST 9")
    assert asm.assemble(text).cfg == asm.assemble(WITH_THE_NEW_FORMS).cfg
    settings = [what for what, _ in run.versions(text) if what.startswith(".cfg START") or what.startswith(".cfg LAST")]
    assert settings == [".cfg START 0 becomes 1", ".cfg LAST 9 becomes 10", ".cfg LAST 9 becomes 8"]


@pytest.mark.parametrize("old, new", [
    ("JMPF !X, idle", "jmpf !X, idle"),              # the mnemonic in small letters
    ("JMPF !X, idle", "JMPF !x, idle"),              # the condition
    ("1, LIMIT", "1, limit"),
    (".cfg LAST 9", ".cfg LAST 0x9"),
    (".cfg LAST 9", ".cfg last 9"),
    (".cfg LAST 9", ".cfg LAST 9\n.cfg START 0\n.cfg START 0"),      # a setting twice
    # LAST is written into START. With both in the text, one that the rules cannot read must not hide behind the other
    (".cfg LAST 9", ".cfg START 0\n.cfg LAST 0x9"),
    (".cfg LAST 9", ".cfg START 0x0\n.cfg LAST 9"),
    (".cfg LAST 9", ".cfg START 0\n.cfg last 9"),
    (".cfg LAST 9", ".cfg START 0\n  .cfg LAST 9"),                # a setting that does not begin its line
    (".cfg LAST 9", "  .cfg START 0\n.cfg LAST 9"),
])
def test_new_forms_that_the_rules_do_not_know(old, new):
    """asm.py makes the same program of each. The rules would find fewer places in it, so run.py refuses."""
    text = WITH_THE_NEW_FORMS.replace(old, new)
    assert text != WITH_THE_NEW_FORMS
    there, here = asm.assemble(text), asm.assemble(WITH_THE_NEW_FORMS)
    assert (there.words, there.cfg, there.cfg2) == (here.words, here.cfg, here.cfg2)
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
