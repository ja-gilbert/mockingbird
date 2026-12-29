#!/usr/bin/env python3
"""Every number the docs state that the repository can give again, compared.
Written by Claude; see docs/ai-use.md and the README beside this file.

    python verification/numbers/check.py            the report; exit code 1 on a difference
    python verification/numbers/check.py --all      with a line for every number that agrees

The docs say how many words a program has, how many wrong versions of it
were made and caught, how many wrong edits of the RTL were caught, how long a
tick is. Programs and tests change after such a sentence is written. This
script finds those numbers in the text, works each one out again from the
files, and fails when the two differ. It also fails on a number of a kind it
knows that it has no rule for, so that a new sentence cannot go unchecked
without somebody saying why.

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
    "Wrong-version counts of programs that have no list in verification/wrong-programs/passes yet: only that made = "
    "caught + passing is checked. Where the number made is no longer what run.py makes today, the report says so.",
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


def row_programs(n, rows, notes, seen=()):
    """The programs a row is about: those it names, those its note names, and those of a row it points to."""
    line = rows[n][1]
    names = set(re.findall(r"programs/(\w+)\.s", line + notes.get(n, "")))
    for other in re.findall(r"rows? (\d+)", line.split("|")[3]):
        if int(other) in rows and int(other) != n and int(other) not in seen:
            names |= row_programs(int(other), rows, notes, seen + (n,))
    return {name for name in names if words(name) is not None}


def check_probe(text, out):
    rows, notes = probe_rows(text), probe_notes(text)
    for n, (at, line) in rows.items():
        programs = row_programs(n, rows, notes)
        sizes = {name: words(name) for name in sorted(programs)}
        cells = line.split("|")
        verdict_at = at + len("|".join(cells[:3])) + 1
        for m in re.finditer(r"(\d+) (?:of the \d+ )?words", cells[3]):
            f = Found(PROBE, text, verdict_at + m.start(1), int(m[1]), f"row {n}: {m[0]}")
            if re.search(r"(?:of|in) the $", cells[3][:m.start()]) and int(m[1]) == isa.DEPTH and int(m[1]) not in sizes.values():
                f.settle("checked", "the size of the program memory")
            elif int(m[1]) in sizes.values():
                f.settle("checked", " and ".join(f"programs/{k}.s" for k, v in sizes.items() if v == int(m[1])))
            else:
                f.settle("DRIFT", "the row's programs are " + (", ".join(f"{k}.s {v}" for k, v in sizes.items()) or "none that is named"))
            out.append(f)
        evidence_at = at + len("|".join(cells[:4])) + 1
        for m in re.finditer(r"(\d+) versions([^;|]*?) with one change each, (\d+) caught and (\w+)", cells[4]):
            counts = [int(m[1])] + [int(x) for x in re.findall(r"and (\d+) of", m[2])]
            caught, rest = int(m[3]), number(m[4]) if m[4] in SMALL or m[4].isdigit() else None
            f = Found(PROBE, text, evidence_at + m.start(1), sum(counts), f"row {n}: {sum(counts)} wrong versions, {caught} caught, {m[4]} passing")
            out.append(f)
            if rest is None or sum(counts) != caught + rest:
                f.settle("DRIFT", "made is not caught plus passing")
                continue
            subsets = [c for k in range(1, len(programs) + 1) for c in combinations(sorted(programs), k) if sum(len(made(p)) for p in c) == sum(counts)]
            listed = [p for p in programs if passing(p) is not None]
            if len(subsets) == 1 and all(passing(p) is not None for p in subsets[0]):
                want = sum(len(passing(p)) for p in subsets[0])
                names = ", ".join(f"passes/{p}.txt" for p in subsets[0])
                f.settle("checked" if rest == want else "DRIFT", f"{names} lists {want} that pass, so {sum(counts) - want} are caught")
            elif not subsets and listed and len(listed) == len(programs):
                f.settle("DRIFT", "run.py makes " + ", ".join(f"{len(made(p))} of {p}.s" for p in sorted(programs)))
            elif not subsets:
                f.settle("not checked", "no list in passes/; the sum is right, but run.py makes "
                         + ", ".join(f"{len(made(p))} of {p}.s" for p in sorted(programs)) + " today, so the program or the rules changed since")
            else:
                f.settle("not checked", "no list in passes/ for " + ", ".join(sorted(set(subsets[0]) - set(listed))) + "; the sum and the number made are right")
    # the notes and the rest: a program named with its size
    covered = {f.at for f in out if f.file == PROBE}
    for m in re.finditer(r"(\d+) words", text):
        if m.start(1) in covered:
            continue
        f = Found(PROBE, text, m.start(1), int(m[1]), text[max(text.rfind("\n", 0, m.start()) + 1, m.start() - 40):m.end()].strip())
        out.append(f)
        before = text[max(0, m.start() - 160):m.start()]
        named = re.search(r"programs/(\w+)\.s`?(?:,| \(| fills both pages,|:)\s*$", before)
        if named and words(named[1]) is not None:
            f.settle("checked" if words(named[1]) == f.says else "DRIFT", f"programs/{named[1]}.s is {words(named[1])} words")
            continue
        for rule, (pattern, names) in RULES_WORDS.items():
            if re.search(pattern, text[max(0, m.start() - 200):m.end() + 60], re.S):
                sizes = sorted({words(name) for name in names} if names else {isa.DEPTH})
                f.settle("checked" if sizes == [f.says] else "DRIFT", f"{rule}: {', '.join(map(str, sizes))}")
                break
        else:
            start = max(0, m.start() - 60)
            near = [(text.find(mark, start, m.end() + 30), why) for (file, mark), why in NOT_CHECKED_WORDS.items() if file == PROBE]
            near = [(at, why) for at, why in near if at >= 0]
            if near:
                f.settle("not checked", max(near)[1])           # the words that stand closest before the number
            elif f.says == isa.DEPTH and re.search(r"\bthe $", text[start:m.start()]):
                f.settle("checked", "the size of the program memory")
            else:
                f.settle("unknown", "no rule says what this is the size of")
    # the host port's frame and byte rates
    frame = model.Host.FRAME
    for m in re.finditer(r"A frame is (\d+) clocks", text):
        out.append(Found(PROBE, text, m.start(1), int(m[1]), m[0]).settle("checked" if int(m[1]) == frame else "DRIFT", f"model.Host.FRAME is {frame}"))
    for m in re.finditer(r"(\d+) kB/s one way at 50 MHz, (\d+) kB/s each way[^|]*?(\d+) and (\d+) kB/s at 60 MHz", text):
        want = [round(hz / frame / k / 1000) for hz in (50e6, 60e6) for k in (1, 2)]
        got = [int(g) for g in m.groups()]
        out.append(Found(PROBE, text, m.start(1), got[0], "host byte rates " + ", ".join(map(str, got)) + " kB/s")
                   .settle("checked" if got == want else "DRIFT", f"a byte a frame of {frame} clocks gives {', '.join(map(str, want))}"))
    # a rate beside its CLKDIV: the two have to give a whole number of ticks, at 50 MHz or at 60 where the text says 60
    for m in re.finditer(r"CLKDIV (\d+) \(([\d.]+) (k|M)Hz", text):
        unit, digits = (1e3 if m[3] == "k" else 1e6), len(m[2].split(".")[1]) if "." in m[2] else 0
        clocks = [CLOCK_HZ] + ([60_000_000] if "60 MHz" in text[max(0, m.start() - 400):m.start()] else [])
        fits = []
        for hz in clocks:
            ticks = max(1, round(hz / int(m[1]) / (float(m[2]) * unit)))
            exact = hz / int(m[1]) / ticks / unit
            fits.append((abs(exact - float(m[2])) <= 0.51 * 10 ** -digits, f"{ticks} ticks a period at {hz // 1_000_000} MHz give {exact:.{digits + 1}f}"))
        f = Found(PROBE, text, m.start(2), float(m[2]), f"CLKDIV {m[1]} ({m[2]} {m[3]}Hz)")
        out.append(f.settle("checked" if any(ok for ok, _ in fits) else "DRIFT", next((d for ok, d in fits if ok), fits[0][1])))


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
    for m in re.finditer(r"programs/(\w+)\.s`?(?:,| \(| fills both pages,)\s+(\d+) words", text):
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
            else:
                for m in re.finditer(r"(\d+) words", text):
                    if not any(f.file == file and f.at == m.start(1) for f in out):
                        f = Found(file, text, m.start(1), int(m[1]), text[max(text.rfind("\n", 0, m.start()) + 1, m.start() - 40):m.end()].strip())
                        memory = int(m[1]) == isa.DEPTH
                        out.append(f.settle("checked" if memory else "unknown", "the size of the program memory" if memory else "no rule says what this is the size of"))
        if file == "verification/wrong-programs/README.md":
            check_wrong_programs(file, text, out)
        if file == "verification/wrong-edits/README.md":
            check_wrong_edits(file, text, out)
    probe = all_texts.get(PROBE, "")
    for (file, mark), why in NOT_CHECKED_WORDS.items():
        if file == PROBE and mark not in probe:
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
