#!/usr/bin/env python3
"""Do the tests of a program notice when the program is wrong? Written by Claude.

    python verification/wrong-programs/run.py rc5_rx      # programs by name
    python verification/wrong-programs/run.py             # the ones this branch changes
    python verification/wrong-programs/run.py --list      # only names them, for the job that runs each in a part of its own

Makes every version of a program with one wrong instruction or setting, by the
rules in versions(), and runs the program's tests in tests/ on each, in a scratch
copy. A version is caught when a test fails, or when the tests take ten times as
long as they should, which is counted apart. Those that pass have to be listed in
passes/<program>.txt with a reason, and the list has to be exact. Whatever else
happens to a version is an error, and the run fails. Needs what the tests need:
pytest and sigrok-cli.
"""
import argparse
import json
import os
import queue
import re
import resource
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from mockingbird import asm  # noqa: E402

CODE = re.compile(r"^(\s*(?:\w+:)?\s*)(JMPF|JMP|WAIT|IN|OUT|PUSH|PULL|MOV|SETP|SET|NOP|CRC)\b([^;\[]*)(?:\[(\d+)\])?(.*)$")
SETTING = re.compile(r"^(\.(?:cfg|pin)\s+(\w+)\s+)(\d+)(?!\w)(.*)$")
CONDITIONS = (("!PIN,", "PIN,"), ("PIN,", "!PIN,"), ("!X,", ""), ("!Y,", ""), ("X--,", ""), ("Y--,", ""), ("X!=Y,", ""))
VALUES = {"CLKDIV": lambda v: (v + 1, v - 1), "JMPPIN": lambda v: (v + 1, v - 1), "SHIFT": lambda v: (v ^ 1, v ^ 2), "START": lambda v: (v + 1,),
          "POLY": lambda v: (v + 1, v - 1), "POLYH": lambda v: (v + 1, v - 1), "LAST": lambda v: (v + 1, v - 1)}
# what a CRC takes, and what the wrong one takes. A SWAP that loses its bit is a load of zeros
CRC = {"ZEROS": "ONES", "ONES": "ZEROS", "SWAP": "ZEROS", "OSR": "ISR", "ISR": "OSR", "PIN": "SHIFT", "SHIFT": "PIN"}
JUMPS = ("JMP", "JMPF")
SHARED = 4  # a changed test file or decoder that more programs use than this is named in the report, and none is run
LATE = "the time limit"


def read(text):
    """The lines with an instruction and those with a setting, taken apart. The rules in versions() know
    capitals and decimal numbers. asm.py takes more than that, so what they would miss is an error."""
    program, lines = asm.assemble(text), list(enumerate(text.split("\n")))
    code = [(i, *m.groups()) for i, line in lines if (m := CODE.match(line))]
    settings = [(i, *m.groups()) for i, line in lines if (m := SETTING.match(line))]
    for i, _, op, args, _, _ in code:
        words = [w for w in re.findall(r"\w+", args) if w not in program.labels and w not in program.pins]
        condition = args.split(",")[0].strip() + "," if op in JUMPS and "," in args else "PIN,"
        known = args.strip() in CRC if op == "CRC" else condition in dict(CONDITIONS)
        if not all(re.fullmatch(r"[A-Z]+|\d+", w) for w in words) or not known:
            raise ValueError(f"line {i + 1} is not written the way the rules know: {op}{args}")
    # LAST is written into START, and POLYH is the second bank's. So the names alone do not show that the rules
    # read every setting: START can stand for a LAST they missed. The lines that asm.py takes for settings do
    written = sorted({"START" if s[2] == "LAST" else s[2] for s in settings})
    found = sorted([*program.cfg, *program.cfg2, *program.pins])
    there = sum(bool(re.match(r"\s*(?:\w+:)?\s*\.(?:cfg|pin)(?!\w)", line)) for _, line in lines)
    if len(code) != len(program.words) or written != found or len({s[2] for s in settings}) != len(settings) or there != len(settings):
        raise ValueError(f"asm.py finds {len(program.words)} words and {len(found)} settings, "
                         f"the rules {len(code)} and {len(settings)}")
    return code, settings, list(program.labels)


def versions(text):
    """(what is wrong, the whole program) for every place where a rule fits."""
    lines, out = text.split("\n"), []
    code, settings, labels = read(text)

    def put(what, *changes):
        new = lines[:]
        for i, line in changes:
            new[i] = line
        out.append((what, "\n".join(new)))

    def write(lead, op, args, delay, rest):
        return f"{lead}{op}{args}" + (f" [{delay}]" if delay else "") + " " + rest

    for word, (i, lead, op, args, delay, rest) in enumerate(code):
        args, delay = args.rstrip(), int(delay or 0)
        name = f"word {word}, {op} {' '.join(args.split())}".rstrip()

        def edit(what, op=op, args=args, delay=delay):
            put(f"{name}: {what}", (i, write(lead, op, args, delay, rest)))

        def number(*values):
            before, last, limit = re.fullmatch(r"(.*,\s*)(\d+)((?:\s*,\s*LIMIT)?)", args).groups()
            for value in values:
                edit(f"{last} becomes {value(int(last))}", args=f"{before}{value(int(last))}{limit}")
            if limit:
                edit("without LIMIT", args=f"{before}{last}")

        if op != "NOP":
            edit("becomes a NOP", op="NOP", args="")
        if delay < 15:
            edit("one tick more", delay=delay + 1)
        if delay > 0:
            edit("one tick less", delay=delay - 1)
        if op in JUMPS:
            for old, new in CONDITIONS:
                if re.search(r"(^|\s)" + re.escape(old), args):
                    edit(f"condition {old[:-1]} becomes {new[:-1] or 'always'}", args=re.sub(r"(^|\s)" + re.escape(old), r"\1" + new, args, count=1))
                    break
            target = args.split(",")[-1].strip()
            if target in labels and len(labels) > 1:
                other = labels[(labels.index(target) + 1) % len(labels)]
                edit(f"goes to {other}", args=args[:len(args) - len(target)] + other)
        elif op in ("SETP", "WAIT"):
            number(lambda v: 1 - v)
        elif op == "SET":
            number(lambda v: v + 1, lambda v: v - 1)
        elif op in ("IN", "OUT"):
            number(lambda v: v % 8 + 1, lambda v: v - 1)
        elif op in ("PUSH", "PULL"):
            edit("waits" if "NOBLOCK" in args else "does not wait", args="" if "NOBLOCK" in args else " NOBLOCK")
        elif op == "CRC":
            edit(f"{args.strip()} becomes {CRC[args.strip()]}", args=f" {CRC[args.strip()]}")
        elif op == "MOV":
            dst, src = [s.strip() for s in args.split(",")]
            sign = next((s for s in ("~", "::") if src.startswith(s)), None)
            if sign:
                edit(f"without {sign}", args=f" {dst}, {src.removeprefix(sign).strip()}")
            else:
                edit("inverted", args=f" {dst}, ~{src}")
        if word + 1 < len(code):  # changes places with the next instruction, the labels stay
            j, lead2, op2, args2, delay2, rest2 = code[word + 1]
            put(f"{name}: changes places with word {word + 1}", (i, write(lead, op2, args2.rstrip(), int(delay2 or 0), rest)),
                (j, write(lead2, op, args, delay, rest2)))
    for i, start, name, value, rest in settings:
        kind = start.split()[0]
        for v in VALUES.get(name, lambda v: ())(int(value)) if kind == ".cfg" else (int(value) + 1,):
            put(f"{kind} {name} {value} becomes {v}", (i, f"{start}{v}{rest}"))
    return out


def differs(text, original):
    """Whether a version is a program, and not the same one."""
    try:
        new = asm.assemble(text)
    except asm.AsmError:
        return False
    return (new.words, new.cfg, new.cfg2) != (original.words, original.cfg, original.cfg2)


def tests_of(name):
    """The files in tests/ that name the program, its own first."""
    found = [p for p in (REPO / "tests").glob("test_*.py") if re.search(rf"\b{name}\b", p.read_text())]
    return [f"tests/{p.name}" for p in sorted(found, key=lambda p: (name not in p.name, p.name))]


def used_by(name):
    """The program's tests and all that they import from tests/ and mockingbird/, one from the other."""
    found, todo = set(), tests_of(name)
    while todo:
        path = todo.pop()
        if path not in found and (REPO / path).exists():
            found.add(path)
            imports = re.findall(r"^\s*(?:from|import)\b[^(\n]*(?:\([^)]*\))?", (REPO / path).read_text(), re.M)
            todo += [f"{folder}/{word}.py" for word in re.findall(r"\w+", " ".join(imports)) for folder in ("tests", "mockingbird")]
    return found


def changed():
    """The files that this branch adds, changes or deletes."""
    def git(*args):
        return subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True, text=True).stdout
    return set(git("diff", "--name-only", "--no-renames", "-z", git("merge-base", "origin/main", "HEAD").strip(), "HEAD").split("\0"))


def touched(files):
    """(the programs to run for these files, the files that would need a run and get none)"""
    names = [p.stem for p in sorted((REPO / "programs").glob("*.s"))]
    has_list = {p.stem for p in (HERE / "passes").glob("*.txt")}
    run = {n for n in names if files & {f"programs/{n}.s", f"{HERE.relative_to(REPO)}/passes/{n}.txt"}}
    uses, left = {n: used_by(n) for n in names}, []
    for path in sorted(f for f in files if re.fullmatch(r"(tests|mockingbird)/\w+\.py", f)):
        users = {n for n in names if path in uses[n]}
        if len(users) <= SHARED:
            run |= users & has_list
        if users - run or not (REPO / path).exists():
            left.append(path)
    return sorted(run), left


def listed(name):
    path = HERE / "passes" / f"{name}.txt"
    lines = [l for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")] if path.exists() else []
    out = dict(map(str.strip, l.split(" | ", 1)) if " | " in l else (l.strip(), "") for l in lines)
    if missing := [what for what, why in out.items() if not why]:
        sys.exit(f"{path.name}: no reason given for: {missing[0]}")
    return out


def pytest(copy, tests, limit, first=()):
    """(exit code, last line, the test or file that failed). Those in first run before the others."""
    order = copy / ".pytest_cache" / "v" / "cache" / "lastfailed"  # what --ff goes by
    order.parent.mkdir(parents=True, exist_ok=True)
    order.write_text(json.dumps(dict.fromkeys(first, True)))
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "--ff", *tests],
                           cwd=copy, capture_output=True, text=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return 1, f"stopped after {limit:.0f} s", LATE
    failed = re.search(r"^(?:FAILED|ERROR) (\S+)", r.stdout, re.M)
    return r.returncode, r.stdout.strip().split("\n")[-1], failed.group(1) if failed else None


def judge(name, jobs):
    """Runs all versions of one program. -> (summary, whether all is as it should be)"""
    began = time.time()
    text = (REPO / "programs" / f"{name}.s").read_text()
    original, tests, reasons = asm.assemble(text), tests_of(name), listed(name)
    try:
        made = [v for v in versions(text) if differs(v[1], original)]
    except ValueError as e:
        return f"{name}: {e}", False
    if len(made) < 2 * len(original.words):
        return f"{name}: only {len(made)} versions of {len(original.words)} words", False
    if not tests:
        return f"{name}: no file in tests/ names it", False
    todo, caught, passed, errors = queue.Queue(), {}, [], []
    for v in made:
        todo.put(v)
    with tempfile.TemporaryDirectory() as scratch:
        copies = [Path(scratch) / str(n) for n in range(jobs)]
        for copy in copies:
            shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".git", ".venv", "sim_build", "__pycache__", "verification"))
        start = time.time()
        code, last, _ = pytest(copies[0], tests, 1800)
        if code or not re.fullmatch(r"\d+ passed(, \d+ warnings?)? in .*", last):
            return f"{name}: every test has to pass on the program as it is, none skipped (sigrok-cli?): {last}", False
        limit = 60 + 10 * (time.time() - start)

        def work(copy):
            while not errors:
                try:
                    what, new = todo.get_nowait()
                except queue.Empty:
                    return
                (copy / "programs" / f"{name}.s").write_text(new)
                # a test that caught one version often catches the next, so those run first
                code, last, test = pytest(copy, tests, limit, {t for t in list(caught.values()) if "::" in t})
                if code == 0:
                    passed.append(what)
                elif code in (1, 2) and test:
                    caught[what] = test
                else:
                    errors.append(f"{what}: pytest ended with {code} and named no test: {last}")
                sys.stdout.write(f"  {'PASSES' if code == 0 else f'caught by {test}':60} {what}\n")  # one write: threads share no line
                sys.stdout.flush()

        threads = [threading.Thread(target=work, args=(copy,)) for copy in copies]
        [t.start() for t in threads]
        [t.join() for t in threads]
    if errors or len(passed) + len(caught) != len(made):
        return f"{name}: {errors[0] if errors else 'a version has no result'}", False
    new, old, late = sorted(set(passed) - set(reasons)), sorted(set(reasons) - set(passed)), list(caught.values()).count(LATE)
    lines = [f"{name}: {len(made)} wrong versions, {len(caught)} caught{f', {late} of them by {LATE}' if late else ''}, {len(passed)} pass, "
             f"{len(passed) - len(new)} of them listed with a reason ({time.time() - began:.0f} s, {' '.join(tests)})"]
    lines += [f"  passes and is not listed: {what}" for what in new] + [f"  listed, but does not pass: {what}" for what in old]
    return "\n".join(lines), not new and not old


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("programs", nargs="*")
    parser.add_argument("--jobs", type=int, default=os.cpu_count())
    parser.add_argument("--list", action="store_true", help="name the programs and the files that get no run, as JSON, and run nothing")
    args = parser.parse_args()
    if args.list:
        names, left = touched(changed())
        print(json.dumps({"programs": names, "left": left}))
        if "GITHUB_OUTPUT" in os.environ:  # the list that the job makes its parts of
            with open(os.environ["GITHUB_OUTPUT"], "a") as file:
                file.write(f"programs={json.dumps(names)}\n")
        if "GITHUB_STEP_SUMMARY" in os.environ:
            report = [f"a part each: {' '.join(names)}" if names else "no program to run"]
            report += [f"changed, and not every program that uses it was run: {path}" for path in left]
            Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text("```\n" + "\n".join(report) + "\n```\n")
        return
    # a wrong program that never ends fills the memory: each run may have its share, then its test fails
    share = int(0.8 * os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / args.jobs)
    resource.setrlimit(resource.RLIMIT_AS, (share, share))
    names, left = ([Path(p).stem for p in args.programs], []) if args.programs else touched(changed())
    results = [judge(name, args.jobs) for name in names] or [("no program to run", True)]
    report = "\n".join([summary for summary, _ in results] + [f"changed, and not every program that uses it was run: {path}" for path in left])
    print(report)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(f"```\n{report}\n```\n")
    sys.exit(0 if all(ok for _, ok in results) else 1)


if __name__ == "__main__":
    main()
