#!/usr/bin/env python3
"""Every number the docs state that the repository can give again, compared.
Written by Claude; see docs/ai-use.md and the README beside this file.

    python verification/numbers/check.py            the report; exit code 1 on a difference
    python verification/numbers/check.py --all      with a line for every number that agrees

The docs say how many words a program has, how many wrong versions of it
were made and caught, how many wrong edits of the RTL were caught, how long a
tick is. Programs and tests change after such a sentence is written. This
script finds those numbers in the text, works each one out again from the
files, and fails when the two differ.

It finds a number by the words beside it: a number or a list of numbers
before "words" is a size, and a sentence with "caught" or with a number
before "versions" is about wrong versions. Such a number that no rule
explains is an error too, so that a new sentence of these kinds cannot go
unchecked without somebody saying why. A size or a count in other words
("a 32-word page", "four of the 64 words") is not seen at all.

What it reads: docs/flexibility-probe.md, docs/info.md, the README files and
the headers of programs/*.s. Not the two logs, whose entries say what was
true on their date, not the ISA documents, whose numbers are the definition,
and not the README beside this file, which quotes the wrong sentences it
found. NOT_CHECKED below lists the kinds of numbers it finds no way to
work out, with the reason for each.
"""
import argparse
import csv
import importlib.util
import re
import sys
from collections import Counter
from functools import lru_cache
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from mockingbird import asm, isa, model  # noqa: E402

PROBE = "docs/flexibility-probe.md"
CLOCK_HZ = 50_000_000
SMALL = {"no": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}

# Numbers the script finds and cannot work out. (file, words that stand on the number's line or the line before): why.
# One that matches nothing any more is itself an error, so the list cannot outlive its sentences.
NOT_CHECKED_WORDS = {
    (PROBE, "| Program | 32 words, 9 instructions"): "the version 0 chip, as the table's heading says",
    (PROBE, "C. 32 words, no subroutines"): "the version 0 chip's limit, in the table of what the probe found then",
    (PROBE, "The I2C write alone is 31 words"): "the version 0 programs, in the table of what the probe found then",
    (PROBE, "estimated 26 to 30 words"): "a quoted estimate of an earlier version of the document",
    (PROBE, "to 20 words. Not tried"): "a quoted estimate of an earlier version of the document",
    (PROBE, "of 32 words, with no change"): "the version 0 chip's memory, which that program was written for",
    (PROBE, "the organisation of 64 words"): "the size of a 93C46 EEPROM, a fact of that part",
    (PROBE, "16 words loaded into a page"): "a count of words in one test's frame, not a program's size",
}
NOT_CHECKED = (
    "Times, rates and windows that a test measures (\"reads a sender 3.2 % fast to 3.7 % slow\", \"SDA 360 ns after "
    "SCL\"): the tests that measure them assert most of them, and the script cannot tell which sentence belongs to "
    "which assertion.",
    "Wrong versions of programs that have no list in verification/wrong-programs/passes yet: how many are caught and "
    "how many pass is held only to the sum. The number made is held to what run.py makes today, but for the "
    "sentences in STALE, which are known to be out of date and wait for a run of those versions.",
    "A rate beside its CLKDIV (\"CLKDIV 42 (99.2 kHz)\"): only that the two give a whole number of ticks. How many "
    "ticks the program takes for a period is not worked out, so a rate that is half or twice the true one passes.",
    "A size or a count in a wording the script does not read: a number not followed by \"words\" (\"a 32-word "
    "page\"), a number written as a word (\"four of the 64 words\"), and wrong versions in a sentence with neither "
    "\"versions\" nor \"caught\".",
    "The 12-22 and 12-27 columns of verification/wrong-edits/README.md: results.csv keeps the 12-27 result of each "
    "edit, and the columns' other numbers are of runs on trees that are not main.",
    "Numbers of proofs in verification/formal, verification/model and verification/netlist (broken designs caught, "
    "planted faults, flip-flops): each needs its proof run or the hardened netlist, which the formal and netlist jobs "
    "make.",
    "Area, timing and the other hardening figures in docs/info.md: they come from the hardening run on GitHub.",
    "docs/decisions.md and docs/ai-use.md: an entry says what was true on its date.",
)


class Found:
    """One number in a text: where it stands, what it says, and what became of it."""

    def __init__(self, file, text, at, says, what):
        self.file, self.at, self.says, self.what = file, at, says, what
        self.line = text.count("\n", 0, at) + 1
        self.state, self.detail = None, ""

    def settle(self, state, detail=""):
        if self.state in (None, "unknown"):
            self.state, self.detail = state, detail
        return self

    def __str__(self):
        return f"{self.state:<11} {self.file}:{self.line}  {self.what}{': ' + self.detail if self.detail else ''}"


# ---- what the repository says

@lru_cache(maxsize=None)
def words(name):
    path = REPO / "programs" / f"{name}.s"
    return len(asm.assemble(path.read_text()).words) if path.exists() else None


@lru_cache(maxsize=None)
def wrong_programs():
    spec = importlib.util.spec_from_file_location("wrong_programs_run", REPO / "verification" / "wrong-programs" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=None)
def made(name):
    """The wrong versions that verification/wrong-programs/run.py makes of a program today: what is wrong in each."""
    run, text = wrong_programs(), (REPO / "programs" / f"{name}.s").read_text()
    original = asm.assemble(text)
    return tuple(what for what, version in run.versions(text) if run.differs(version, original))


@lru_cache(maxsize=None)
def passing(name):
    """The versions listed as passing, or None for a program with no list."""
    path = REPO / "verification" / "wrong-programs" / "passes" / f"{name}.txt"
    if not path.exists():
        return None
    return tuple(line.split(" | ")[0].strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#"))


def number(text):
    return SMALL[text] if text in SMALL else int(text.replace(",", ""))


# ---- the probe: its result rows and their notes

def probe_rows(text):
    """-> {row number: (offset of the row's line, the line)} for the result table."""
    rows, at = {}, 0
    for line in text.split("\n"):
        m = re.match(r"\| (\d+) \| ", line)
        if m and line.count("|") >= 6 and int(m[1]) not in rows:
            rows[int(m[1])] = (at, line)
        at += len(line) + 1
    return rows


def probe_notes(text):
    """-> {row number: the text of its note}: the paragraphs from "**19, ...**" to the next such heading."""
    notes = {}
    for m in re.finditer(r"^\*\*([\d, and]+?), [^*]*?\*\*(.*?)(?=^\*\*[\d, and]+?, |^## |\Z)", text, re.M | re.S):
        for n in re.findall(r"\d+", m[1]):
            notes[int(n)] = notes.get(int(n), "") + m[2]
    return notes


def probe_note_spans(text):
    """-> [(where a note begins, where it ends, the rows it is about)]"""
    return [(m.start(), m.end(), [int(n) for n in re.findall(r"\d+", m[1])])
            for m in re.finditer(r"^\*\*([\d, and]+?), [^*]*?\*\*(.*?)(?=^\*\*[\d, and]+?, |^## |\Z)", text, re.M | re.S)]


def row_programs(n, rows, notes, seen=()):
    """The programs a row is about: those it names, those its note names, and those of a row it points to."""
    line = rows[n][1]
    names = set(re.findall(r"programs/(\w+)\.s", line + notes.get(n, "")))
    for other in re.findall(r"rows? (\d+)", line.split("|")[3]):
        if int(other) in rows and int(other) != n and int(other) not in seen:
            names |= row_programs(int(other), rows, notes, seen + (n,))
    return {name for name in names if words(name) is not None}


NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)"

# Where a number says how many words something has. The first group holds the number, or a list of them.
SIZES = (
    re.compile(rf"((?:{NUM}(?:,\s+|\s+and\s+|\s+or\s+|\s+to\s+))*{NUM})\s+(?:program\s+)?words\b"),      # 23 words; 18 and 17 words; 15 to 20 words
    re.compile(rf"({NUM})\s+of\s+the\s+{NUM}\s+(?:program\s+)?words\b"),                                    # 63 of the 64 words
    re.compile(rf"\bwords\s+and\s+an?\s+\w+\s+(?:of|in)\s+({NUM})(?=[:;,)|]|\.(?:\s|$))"),                    # ... of 29 words and a receiver of 29:
)


def sizes(text):
    """Every number that stands as a count of words -> [(where it stands, the number)], in the text's order."""
    found = {}
    for pattern in SIZES:
        for m in pattern.finditer(text):
            for digits in re.finditer(NUM, m[1]):
                found[m.start(1) + digits.start()] = number(digits[0])
    return sorted(found.items())


def the_memory(text, at, says):
    """Whether the number at `at` is the size of the program memory: "the 64 words", "all 64 program words"."""
    return says == isa.DEPTH and bool(re.search(r"\b(?:the|all)\s+$", text[max(0, at - 12):at]))


def near(text, at):
    """The words around a number, for the report: up to 40 characters of its line before it, and to "words"."""
    end = re.compile(rf"{NUM}(?:\s+(?:program\s+)?words\b)?").match(text, at).end()
    return " ".join(text[max(text.rfind("\n", 0, at) + 1, at - 40):end].split())


def check_probe(text, out):
    rows, notes, spans = probe_rows(text), probe_notes(text), probe_note_spans(text)
    stated = sizes(text)
    in_a_row = set()
    for n, (at, line) in rows.items():
        programs = row_programs(n, rows, notes)
        have = {name: words(name) for name in sorted(programs)}
        cells = line.split("|")
        verdict_at = at + len("|".join(cells[:3])) + 1
        free = Counter(have.values())                # a size the row states twice needs two programs of that size
        for where, says in stated:
            if not verdict_at <= where < verdict_at + len(cells[3]):
                continue
            in_a_row.add(where)
            f = Found(PROBE, text, where, says, f"row {n}: {says} words")
            if the_memory(text, where, says) and says not in have.values():
                f.settle("checked", "the size of the program memory")
            elif free[says]:
                free[says] -= 1
                f.settle("checked", " and ".join(f"programs/{k}.s" for k, v in have.items() if v == says))
            elif says in have.values():
                f.settle("DRIFT", f"the row says {says} words more often than it has programs of that size: "
                         + ", ".join(f"{k}.s {v}" for k, v in have.items()))
            else:
                f.settle("DRIFT", "the row's programs are " + (", ".join(f"{k}.s {v}" for k, v in have.items()) or "none that is named"))
            out.append(f)
    # the notes and the rest: a program named with its size
    for where, says in stated:
        if where in in_a_row:
            continue
        f = Found(PROBE, text, where, says, near(text, where))
        out.append(f)
        named = re.search(r"programs/(\w+)\.s`?(?:,| \(| fills both pages,|:)\s*$", text[max(0, where - 160):where])
        if named and words(named[1]) is not None:
            f.settle("checked" if words(named[1]) == says else "DRIFT", f"programs/{named[1]}.s is {words(named[1])} words")
            continue
        for rule, (pattern, names) in RULES_WORDS.items():
            if re.search(pattern.replace(" ", r"\s+"), text[max(0, where - 200):where + 70], re.S):
                want = sorted({words(name) for name in names} if names else {isa.DEPTH})
                f.settle("checked" if want == [says] else "DRIFT", f"{rule}: {', '.join(map(str, want))}")
                break
        else:
            start = max(0, where - 60)
            marks = [(text.find(mark, start, where + 40), why) for (file, mark), why in NOT_CHECKED_WORDS.items() if file == PROBE]
            marks = [(at, why) for at, why in marks if at >= 0]
            if marks:
                f.settle("not checked", max(marks)[1])          # the words that stand closest before the number
            elif the_memory(text, where, says):
                f.settle("checked", "the size of the program memory")
            else:
                f.settle("unknown", "no rule says what this is the size of")
    check_versions(text, rows, notes, spans, out)
    # the host port's frame and byte rates
    frame = model.Host.FRAME
    for m in re.finditer(r"A frame is (\d+) clocks", text):
        out.append(Found(PROBE, text, m.start(1), int(m[1]), m[0]).settle("checked" if int(m[1]) == frame else "DRIFT", f"model.Host.FRAME is {frame}"))
    for m in re.finditer(r"(\d+) kB/s one way at 50 MHz, (\d+) kB/s each way[^|]*?(\d+) and (\d+) kB/s at 60 MHz", text):
        want = [round(hz / frame / k / 1000) for hz in (50e6, 60e6) for k in (1, 2)]
        got = [int(g) for g in m.groups()]
        out.append(Found(PROBE, text, m.start(1), got[0], "host byte rates " + ", ".join(map(str, got)) + " kB/s")
                   .settle("checked" if got == want else "DRIFT", f"a byte a frame of {frame} clocks gives {', '.join(map(str, want))}"))
    # A rate beside its CLKDIV: the two have to give a whole number of ticks, at 50 MHz or at 60 where the text says
    # 60. How many ticks the program takes for a period is not worked out, so a rate that fits is not called checked.
    for m in re.finditer(r"CLKDIV\s+(\d+)\s+\(([\d.]+)\s+(k|M)Hz", text):
        unit, digits = (1e3 if m[3] == "k" else 1e6), len(m[2].split(".")[1]) if "." in m[2] else 0
        clocks = [CLOCK_HZ] + ([60_000_000] if "60 MHz" in text[max(0, m.start() - 400):m.start()] else [])
        fits = []
        for hz in clocks:
            ticks = max(1, round(hz / int(m[1]) / (float(m[2]) * unit)))
            exact = hz / int(m[1]) / ticks / unit
            fits.append((abs(exact - float(m[2])) <= 0.51 * 10 ** -digits, f"{ticks} ticks a period at {hz // 1_000_000} MHz give {exact:.{digits + 1}f}"))
        f = Found(PROBE, text, m.start(2), float(m[2]), f"CLKDIV {m[1]} ({m[2]} {m[3]}Hz)")
        if any(ok for ok, _ in fits):
            f.settle("not checked", next(d for ok, d in fits if ok) + ", so the two fit; that the program takes that many ticks is not worked out")
        else:
            f.settle("DRIFT", fits[0][1] + ": no whole number of ticks gives this rate")
        out.append(f)


# ---- the probe: wrong versions of a program, made and caught

# Counts of wrong versions in the probe that are not what run.py makes today: (where, the number the sentence
# gives). The programs have no list in passes/ yet, and the right numbers need the versions run, which is what
# gives a program its list. Any other count that run.py does not make is an error, and so is an entry here whose
# sentence is gone or has become right.
STALE = {
    ("row 2", 20), ("row 7", 25), ("row 8", 34), ("row 9", 28), ("row 15", 29), ("row 16", 30), ("row 17", 20),     # far from today's: counted before run.py's rules
    ("row 11", 387), ("row 34", 111), ("row 35", 150), ("row 44", 50), ("row 47", 72), ("row 48", 54), ("row 51", 253),  # off by one to three
}

CAUGHT = re.compile(rf"\b({NUM}|all|none)(?:\s+(?:are|were))?\s+caught\b(?:\s+and\s+({NUM}|{'|'.join(SMALL)})\b)?")
MADE = re.compile(rf"\b({NUM})\s+(?:(?:broken|wrong)\s+)?versions\b")
MORE = re.compile(rf"\b({NUM})\s+of\s+the\s+[a-z]+\b")


def check_versions(text, rows, notes, spans, out):
    """Every sentence that says how many wrong versions were caught: "N versions ..., M caught and K", "N broken
    versions all caught", "Of N versions ... M are caught", "N of the receiver, M caught and K". A number before
    "caught" with no count of versions before it, and a count of versions with no word of how many were caught,
    are errors: the wording is one this script cannot read."""
    def programs_at(where):
        for n, (at, line) in rows.items():
            if at <= where < at + len(line):
                return f"row {n}", row_programs(n, rows, notes)
        for start, end, numbers in spans:
            if start <= where < end:
                return "note " + ", ".join(map(str, numbers)), set().union(*(row_programs(n, rows, notes) for n in numbers if n in rows))
        return f"line {text.count(chr(10), 0, where) + 1}", set()

    used, end = set(), 0
    for c in CAUGHT.finditer(text):
        start = max([end, c.start() - 400] + [text.rfind(mark, 0, c.start()) + 1 for mark in ";|"])
        clause = text[start:c.start()]
        end = c.end()
        counts = list(MADE.finditer(clause))[-1:]
        counts += list(MORE.finditer(clause, counts[0].end())) if counts else list(MORE.finditer(clause))[-1:]
        if not counts:
            where, _ = programs_at(c.start(1))
            out.append(Found(PROBE, text, c.start(1), 0, f"{where}: {' '.join(c[0].split())}")
                       .settle("unknown", "no count of versions stands before it in a wording this script reads"))
            continue
        used |= {start + m.start(1) for m in counts}
        total = sum(number(m[1]) for m in counts)
        caught = total if c[1] == "all" else 0 if c[1] == "none" else number(c[1])
        rest = number(c[2]) if c[2] else None
        where, programs = programs_at(start + counts[0].start(1))
        f = Found(PROBE, text, start + counts[0].start(1), total, f"{where}: {total} wrong versions, {caught} caught, {total - caught} passing")
        f.places = [(start + m.start(1), start + m.end(1)) for m in counts] + [c.span(1)] + ([c.span(2)] if c[2] else [])
        out.append(f)
        if caught > total or (rest is not None and total != caught + rest):
            f.settle("DRIFT", "made is not caught plus passing")
            continue
        makes = ", ".join(f"{len(made(p))} of {p}.s" for p in sorted(programs))
        fits = [s for k in range(1, len(programs) + 1) for s in combinations(sorted(programs), k) if sum(len(made(p)) for p in s) == total]
        with_list = [s for s in fits if all(passing(p) is not None for p in s)]
        wants = {sum(len(passing(p)) for p in s) for s in with_list}
        if not programs:
            f.settle("unknown", "no row or note says which program this is about")
        elif with_list and total - caught in wants:
            s = next(s for s in with_list if sum(len(passing(p)) for p in s) == total - caught)
            f.settle("checked", ", ".join(f"passes/{p}.txt" for p in s) + f" lists {total - caught} that pass, so {caught} are caught")
        elif with_list and len(with_list) == len(fits):
            f.settle("DRIFT", " or ".join(", ".join(f"passes/{p}.txt" for p in s) + f" lists {sum(len(passing(p)) for p in s)} that pass" for s in with_list))
        elif fits:
            without = sorted({p for s in fits for p in s if passing(p) is None})
            f.settle("not checked", "no list in passes/ for " + ", ".join(without) + "; the sum and the number made are right")
        elif (where, total) in STALE:
            f.stale = (where, total)
            f.settle("not checked", f"known to be out of date: run.py makes {makes} today, and the right numbers need those versions run")
        else:
            f.settle("DRIFT", f"run.py makes {makes}")
    for entry in sorted(STALE - {getattr(f, "stale", None) for f in out}):
        out.append(Found(PROBE, text, 0, entry[1], f"STALE: {entry[0]}, {entry[1]} versions")
                   .settle("DRIFT", "no sentence is out of date in this way any more: take the entry out"))
    for m in MADE.finditer(text):
        if m.start(1) not in used:
            where, _ = programs_at(m.start(1))
            out.append(Found(PROBE, text, m.start(1), number(m[1]), f"{where}: {' '.join(m[0].split())}")
                       .settle("unknown", "a count of versions with no word of how many were caught in a wording this script reads"))


# A size in the probe that stands without its program's name: (words near it, the programs it is the size of, or
# () for the program memory).
RULES_WORDS = {
    "the program memory": (r"among them 64 words of program memory", ()),
    "programs/uart_tx_frames.s": (r"one new program of 25 words", ("uart_tx_frames",)),
    "the four SPI controllers": (r"One program per mode, 16 words each", ("spi_master", "spi_master_mode1", "spi_master_mode2", "spi_master_mode3")),
    "programs/spi_target.s": (r"spi-target-brief\.md`[^.]*?\n?14 words|14 words, mode 0", ("spi_target",)),
    "programs/swd.s": (r"swd-brief\.md`: 64 words in both pages", ("swd",)),
    "programs/usb_rx.s": (r"the loop is 32 words and all four registers", ("usb_rx",)),
    "programs/ws2812.s": (r"ws2812-brief\.md`: 8 words", ("ws2812",)),
    "programs/onewire.s": (r"onewire-brief\.md`: 23 words in one page|15 was expected to be tight and takes 23 words", ("onewire",)),
    "programs/uart_tx_parity.s and uart_tx.s": (r"23 words against 8", ("uart_tx_parity",)),
}


# ---- every scanned file: a program named with its size

def check_named(file, text, out):
    for m in re.finditer(r"programs/(\w+)\.s`?(?:,| \(| fills both pages,)\s+(\d+)\s+words", text):
        if words(m[1]) is None:
            continue
        f = Found(file, text, m.start(2), int(m[2]), f"programs/{m[1]}.s, {m[2]} words")
        out.append(f.settle("checked" if words(m[1]) == int(m[2]) else "DRIFT", f"the assembler gives {words(m[1])}"))


# ---- verification/wrong-programs/README.md: the table

def check_wrong_programs(file, text, out):
    for m in re.finditer(r"^\| (\w+)\.s \| (\d+) \| (\d+) \| (\d+) \|$", text, re.M):
        name, says = m[1], [int(m[k]) for k in (2, 3, 4)]
        f = Found(file, text, m.start(2), says[0], f"{name}.s: {says[0]} wrong versions, {says[1]} caught, {says[2]} pass")
        out.append(f)
        if passing(name) is None:
            f.settle("DRIFT", f"there is no passes/{name}.txt")
            continue
        want = [len(made(name)), len(made(name)) - len(passing(name)), len(passing(name))]
        gone = sorted(set(passing(name)) - set(made(name)))
        if gone:
            f.settle("DRIFT", f"passes/{name}.txt lists a version that run.py no longer makes: {gone[0]}")
        else:
            f.settle("checked" if says == want else "DRIFT", f"run.py makes {want[0]}, passes/{name}.txt lists {want[2]}")
    for path in sorted((REPO / "verification" / "wrong-programs" / "passes").glob("*.txt")):
        if not re.search(rf"^\| {path.stem}\.s \|", text, re.M):
            out.append(Found(file, text, 0, 0, f"passes/{path.name}").settle("DRIFT", "the table has no row for this list"))


# ---- verification/wrong-edits/README.md: the last column of its tables against results.csv

def check_wrong_edits(file, text, out):
    with open(REPO / "verification" / "wrong-edits" / "results.csv", newline="") as fh:
        rows = list(csv.DictReader(fh))
    swept = [r for r in rows if not r["id"].startswith("X")]                    # the aimed set's ids start with X
    by = Counter(r["result"] for r in swept)
    compile_ = len(swept) - by["does not compile"]
    harmless = by["proven equal"] + by["proven harmless"]
    claims = [
        (r"asks that question ([\d,]+) times", len(rows), "edits in results.csv"),
        (r"^\| Made \|.*\| ([\d,]+) \|$", len(swept), "edits of the sweep in results.csv"),
        (r"^\| Do not compile[^|]*\|.*\| ([\d,]+) \|$", by["does not compile"], "that do not compile"),
        (r"^\| Compile \|.*\| ([\d,]+) \|$", compile_, "that compile"),
        (r"^\| Caught by a test \|.*\| ([\d,]+) \|$", by["caught"], "caught"),
        (r"^\| Proven to be the same circuit[^|]*\|.*\| ([\d,]+) \|$", by["proven equal"], "proven equal"),
        (r"^\| Proven to make no difference[^|]*\|.*\| ([\d,]+) \|$", by["proven harmless"], "proven harmless"),
        (r"^\| Pass every suite[^|]*\|.*\| ([\d,]+) \|$", by["passes every suite"], "that pass every suite"),
        (r"So of the ([\d,]+)\s+edits\s+that\s+compile", compile_, "that compile"),
        (r"edits\s+that\s+compile,\s+([\d,]+)\s+are\s+caught", by["caught"], "caught"),
        (r"are caught,\s+([\d,]+) are\s+proven\s+to\s+do\s+no\s+harm", harmless, "proven equal or harmless"),
        (r"to\s+do\s+no\s+harm,\s+and\s+([\d,]+)\s+are\s+left", by["passes every suite"], "that pass every suite"),
        (r"A second, aimed set of ([\d,]+) edits", len(rows) - len(swept), "edits whose id starts with X"),
    ]
    for pattern, want, what in claims:
        m = re.search(pattern, text, re.M)
        if not m:
            out.append(Found(file, text, 0, 0, pattern).settle("DRIFT", "the sentence this rule checks is gone: change the rule with it"))
            continue
        f = Found(file, text, m.start(1), number(m[1]), re.sub(r"\s+", " ", m[0])[-60:])
        out.append(f.settle("checked" if number(m[1]) == want else "DRIFT", f"results.csv has {want:,} {what}"))


# ---- programs/*.s: the length of a tick beside its CLKDIV

def check_header(file, text, out):
    cfg = re.search(r"^\.cfg\s+CLKDIV\s+(\d+)", text, re.M)
    header = "\n".join(line for line in text.split("\n") if line.lstrip().startswith(";"))
    for m in re.finditer(r"tick is ([\d.]+) (ns|us|ms) with CLKDIV (\d+)", header):
        f = Found(file, text, text.find(m[0]) + len("tick is "), float(m[1]), m[0])
        ns = int(m[3]) * 1e9 / CLOCK_HZ
        want = ns / {"ns": 1, "us": 1e3, "ms": 1e6}[m[2]]
        digits = len(m[1].split(".")[1]) if "." in m[1] else 0
        if abs(want - float(m[1])) > 0.51 * 10 ** -digits:
            f.settle("DRIFT", f"CLKDIV {m[3]} at 50 MHz is {want:g} {m[2]}")
        elif cfg and int(cfg[1]) != int(m[3]):
            f.settle("DRIFT", f"the program's .cfg line has CLKDIV {cfg[1]}")
        else:
            f.settle("checked", f"{m[3]} clocks of 20 ns")
        out.append(f)


def texts():
    files = [PROBE, "docs/info.md", "README.md", "test/README.md"]
    files += sorted(str(p.relative_to(REPO)) for p in (REPO / "verification").glob("*/README.md") if p.parent != HERE)
    files += sorted(str(p.relative_to(REPO)) for p in (REPO / "programs").glob("*.s"))
    return {file: (REPO / file).read_text() for file in files if (REPO / file).exists()}


def check(given=None):
    """-> every number found, each with its state: checked, DRIFT, not checked or unknown.
    `given` replaces the text of some files, for the tests of this script."""
    out, all_texts = [], {**texts(), **(given or {})}
    for file, text in all_texts.items():
        if file == PROBE:
            check_probe(text, out)
        else:
            check_named(file, text, out)
            if file.endswith(".s"):
                check_header(file, text, out)
            for where, says in sizes(text):
                if any(f.file == file and f.at == where for f in out):
                    continue
                f = Found(file, text, where, says, near(text, where))
                out.append(f)
                own = words(Path(file).stem) if file.endswith(".s") else None
                marks = [why for (name, mark), why in NOT_CHECKED_WORDS.items() if name == file and mark in text[max(0, where - 60):where + 40]]
                if file.endswith(".s") and ";" not in text[text.rfind("\n", 0, where) + 1:where]:
                    f.settle("unknown", "a size outside a comment")
                elif own == says:
                    f.settle("checked", f"the assembler gives {own} for this program")
                elif marks:
                    f.settle("not checked", marks[0])
                elif the_memory(text, where, says) if file.endswith(".s") else says == isa.DEPTH:
                    f.settle("checked", "the size of the program memory")
                elif own is not None:
                    f.settle("DRIFT", f"the assembler gives {own} for this program")
                else:
                    f.settle("unknown", "no rule says what this is the size of")
        if file == "verification/wrong-programs/README.md":
            check_wrong_programs(file, text, out)
        if file == "verification/wrong-edits/README.md":
            check_wrong_edits(file, text, out)
    probe = all_texts.get(PROBE, "")
    for (file, mark), why in NOT_CHECKED_WORDS.items():
        if mark not in all_texts.get(file, ""):
            out.append(Found(file, probe, 0, 0, f'NOT_CHECKED_WORDS: "{mark}"').settle("DRIFT", "these words are no longer in the file: take the entry out"))
    return sorted(out, key=lambda f: (f.file, f.at))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--all", action="store_true", help="a line for every number, also those that agree")
    args = parser.parse_args()
    found = check()
    count = Counter(f.state for f in found)
    for f in found:
        if args.all or f.state != "checked":
            print(f)
    print(f"\n{len(found)} numbers found: {count['checked']} agree with the repository, {count['not checked']} not checked, "
          f"{count['DRIFT']} differ, {count['unknown']} with no rule")
    print("\nKinds of numbers this script does not check:")
    for why in NOT_CHECKED:
        print(f"- {why}")
    return 1 if count["DRIFT"] or count["unknown"] else 0


if __name__ == "__main__":
    sys.exit(main())
