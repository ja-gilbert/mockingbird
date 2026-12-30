#!/usr/bin/env python3
"""Run wrong edits of src/ against the test suites, one edit at a time.

Written by Claude (docs/ai-use.md). Each edit of edits.json is one small
wrong change to one file of src/. This script copies the checkout to a
scratch folder, makes the edit there, checks that it still compiles and runs
the simulator commands of test/run_all.py one after another until a test
fails. The checkout itself is never changed.

Run from anywhere, with the Python that has cocotb first on PATH:

    python verification/wrong-edits/run_edits.py P0101 P0313       # these edits
    python verification/wrong-edits/run_edits.py --result passes   # the edits results.csv says pass every suite
    python verification/wrong-edits/run_edits.py --result caught --jobs 4
    python verification/wrong-edits/run_edits.py --equal --result "proven equal"   # the proofs again (needs yosys)

Needs what the tests need: iverilog, sigrok-cli and test/requirements.txt.
Results go to stdout and, one JSON line per edit, to the file given with
--out; edits already in that file are skipped, so a stopped run can go on.
README.md beside this file says what the results mean.
"""
import argparse, csv, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
SRC = ("project.v", "host_port.v", "fifo8.v", "engine.v")
TOP = {"engine.v": "engine", "fifo8.v": "fifo8", "host_port.v": "host_port",
       "project.v": "tt_um_ja_gilbert_mockingbird"}
EDITS = {e["id"]: e for e in json.loads((HERE / "edits.json").read_text())}
FAIL = re.compile(r"\b(test\w*\.[\w./=\-]+) (failed|errored)\b")
SUMMARY = re.compile(r"\*\* TESTS=(\d+) PASS=(\d+) FAIL=(\d+) SKIP=(\d+)")
STEP = re.compile(r"\brunning test\w*\.|\btest\w*\.[\w./=\-]+ passed\b")
QUIET = 600   # seconds without a test starting or ending before a run counts as hung. The longest single test of
              # these benches takes about 90 s; the long random run is one test of 7 minutes and gets its full limit.
# Modules of the default list that run first, to save time: the directed tests written for the gaps this
# method found, then the random test. The order changes which test is named, not whether an edit is caught.
FIRST = ("test_reach_chip", "test_promises_chip", "test_host_timing_chip", "test_random")


MAKEFILE_ORDER = False   # --makefile-order: leave the modules of `make` in the order test/Makefile gives them


def default_modules():
    """The module list of a plain `make`, read from test/Makefile, with FIRST moved to the front."""
    lines = [l for l in (REPO / "test" / "Makefile").read_text().splitlines()
             if l.startswith("COCOTB_TEST_MODULES = test,")]
    mods = lines[0].split("=", 1)[1].strip().split(",")
    if MAKEFILE_ORDER:
        return ",".join(mods)
    return ",".join([m for m in FIRST if m in mods] + [m for m in mods if m not in FIRST])


def stages(edit):
    """(name, make arguments, build folder, time limit in seconds), in the order of test/run_all.py.

    The unit benches build one file of src/ each, so only an edit to that file can change them. Left out:
    `pytest tests` (assembler, model and decoders: it never reads src/) and the EEPROM bench (Microchip's
    model is not in the repository, so CI skips its tests)."""
    unit = {"engine.v": [("engine bench", ["UNIT=engine"], "engine", 300)],
            "fifo8.v": [("FIFO bench", ["UNIT=fifo"], "fifo", 200)]}.get(edit["file"], [])
    return unit + [
        ("make", [f"COCOTB_TEST_MODULES={default_modules()}"], "rtl", 2400),
        ("long random run", ["COCOTB_TEST_MODULES=test_random", "RANDOM_SEEDS=9,16,43"], "rtl", 2400),
        ("test_promises_long", ["COCOTB_TEST_MODULES=test_promises_long"], "rtl", 1200),
        ("SWD bench", ["UNIT=swd"], "swd", 900),
        ("JTAG bench", ["UNIT=jtag"], "jtag", 900),
        ("1-Wire bench", ["UNIT=onewire"], "onewire", 900),
    ]


def _limit():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))   # an edit that loops for ever dies alone


def run_stage(copy, args, build, limit, quiet):
    """-> ('pass' | 'fail' | 'timeout' | 'crash', failing test, seconds). Stops at the first failed test."""
    t0 = time.time()
    shutil.rmtree(copy / "test" / "sim_build" / build, ignore_errors=True)
    p = subprocess.Popen(["make"] + args + ["COCOTB_RESULTS_FILE=results_edit.xml"], cwd=copy / "test",
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                         start_new_session=True, preexec_fn=_limit)

    def kill():
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def alarm(*_):
        raise TimeoutError

    res, test = "crash", ""
    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(min(limit, quiet))
    try:
        for line in p.stdout:
            if STEP.search(line):   # a test started or ended: the simulator is alive
                signal.alarm(max(1, min(quiet, limit - int(time.time() - t0))))
            m = FAIL.search(line)
            if m:
                res, test = "fail", m.group(1)
                kill()
                break
            s = SUMMARY.search(line)
            if s:   # no test ran at all (the bench did not build) counts as a crash, not as a pass
                res = "pass" if s.group(3) == "0" and s.group(1) != "0" else "fail"
        p.wait()
    except TimeoutError:
        kill()
        p.wait()
        res = "timeout"
    finally:
        signal.alarm(0)
    return res, test, round(time.time() - t0, 1)


def prove_equal(edit, copy):
    """Proof that the edited design is the same circuit as the original, with Yosys.

    Every flip-flop is cut open (its output becomes a free input, its input an output), the two designs are
    put side by side on the same inputs, and a SAT solver shows that no input and no state makes any output
    or any flip-flop's next value differ. First the edited file alone, then the whole chip. A bit that only
    the edit leaves undefined is a difference: synthesis may make a 0 or a 1 of it."""
    if edit["op"] == "EDGE":    # the proof compares flip-flop inputs and does not look at the clock edge
        return "not proven", "a clock edge changed: this proof cannot judge it"
    note = ""
    for level in ("module", "chip"):
        if level == "module":
            if edit["file"] == "project.v":
                continue
            # simplemap: `check` then looks for a loop bit by bit, and a wire whose bits depend on its own higher bits
            # is none. For the whole chip it would make the proof many times slower.
            top, prep, limit = TOP[edit["file"]], "memory_map; opt_clean; simplemap; opt_clean; ", 120
            gold, gate = [REPO / "src" / edit["file"]], [copy / "src" / edit["file"]]
        else:
            top, prep, limit = TOP["project.v"], "flatten; memory_map; opt_clean; ", 600
            gold, gate = [REPO / "src" / f for f in SRC], [copy / "src" / f for f in SRC]
        prep = f"hierarchy -top {top}; proc; {prep}check; expose -evert-dff -dff; "
        script = (f"read_verilog {' '.join(map(str, gold))}; {prep} rename {top} gold; design -stash gold;\n"
                  f"read_verilog {' '.join(map(str, gate))}; {prep} rename {top} gate; design -stash gate;\n"
                  "design -copy-from gold -as gold gold; design -copy-from gate -as gate gate;\n"
                  "miter -equiv -flatten -make_outputs gold gate m; hierarchy -top m;\n"
                  # -keepdc: opt must not choose a value for an undefined bit, -enable_undef: nor may the solver
                  "opt -fine -keepdc -share_all; opt -fine -keepdc -share_all;\n"
                  "sat -verify -prove trigger 0 -enable_undef -set-def-inputs -timeout 400 m;\n")
        try:
            p = subprocess.run(["yosys", "-p", script], capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            note = "the solver ran out of time"
            continue
        out = p.stdout + p.stderr
        if "logic loop" in out:   # a wire defined by itself: the proof would hold for the wrong reason
            return "not proven", "the edit makes a combinational loop"
        if p.returncode == 0 and "SAT proof finished - no model found: SUCCESS!" in out:
            return f"proven equal ({'the edited file alone' if level == 'module' else 'whole chip'})", ""
        errors = [l for l in out.splitlines() if "ERROR" in l]
        note = ("a state and input exist where an output or a flip-flop's next value differs"
                if "model found: FAIL!" in out or "proof did fail" in out
                else (errors[-1][:160] if errors else "no result"))
    return "not proven", note


def run_edit(job):
    eid, work, equal = job
    edit = EDITS[eid]
    copy = Path(work) / f"copy{os.getpid()}"
    if not copy.exists():
        shutil.copytree(REPO, copy, ignore=shutil.ignore_patterns(".git", "verification", "sim_build", ".venv",
                                                                  "runs", "__pycache__", "*.fst", "*.xml"))
    source = (REPO / "src" / edit["file"]).read_text()
    if source[edit["start"]:edit["end"]] != edit["old"]:
        return dict(id=eid, result="does not apply", stage="", test="", secs=0,
                    note=f"src/{edit['file']} is not the file the edits were made for")
    for f in SRC:
        shutil.copyfile(REPO / "src" / f, copy / "src" / f)
    (copy / "src" / edit["file"]).write_text(source[:edit["start"]] + edit["new"] + source[edit["end"]:])
    t0 = time.time()
    p = subprocess.run(["iverilog", "-g2012", "-s", "tb", "-I", str(copy / "src"), "-o", os.devnull] +
                       [str(copy / "src" / f) for f in SRC] + [str(copy / "test" / "tb.v")],
                       capture_output=True, text=True, preexec_fn=_limit)
    if p.returncode != 0:
        return dict(id=eid, result="does not compile", stage="", test="", secs=round(time.time() - t0, 1))
    if equal:
        result, note = prove_equal(edit, copy)
        return dict(id=eid, result=result, stage="", test="", secs=round(time.time() - t0, 1), note=note)
    total = 0.0
    for name, args, build, limit in stages(edit):
        res, test, secs = run_stage(copy, args, build, limit, limit if "RANDOM_SEEDS" in " ".join(args) else QUIET)
        total += secs
        if res != "pass":
            note = {"fail": "", "timeout": "the simulation hangs",
                    "crash": "the bench does not build or the simulation dies"}[res]
            return dict(id=eid, result="caught", stage=name, test=test, secs=round(total, 1), note=note)
    return dict(id=eid, result="passes every suite", stage="", test="", secs=round(total, 1))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="ids from edits.json, such as P0101")
    ap.add_argument("--result", help="the edits whose result in results.csv starts with this text")
    ap.add_argument("--all", action="store_true", help="every edit of edits.json (days of machine time)")
    ap.add_argument("--equal", action="store_true", help="run the proof of equality with Yosys, not the suites")
    ap.add_argument("--makefile-order", action="store_true",
                    help="run the modules of `make` in the Makefile's own order (slower; see README.md, 'The order of the tests')")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--work", help="scratch folder (default: a new temporary folder)")
    ap.add_argument("--out", help="append one JSON line per edit to this file; ids already in it are skipped")
    a = ap.parse_args()
    global MAKEFILE_ORDER
    MAKEFILE_ORDER = a.makefile_order
    ids = list(a.ids)
    if a.result:
        with open(HERE / "results.csv", newline="") as f:
            ids += [r["id"] for r in csv.DictReader(f) if r["result"].startswith(a.result)]
    if a.all:
        ids += list(EDITS)
    unknown = [i for i in ids if i not in EDITS]
    if unknown or not ids:
        sys.exit(f"unknown ids: {unknown}" if unknown else "no edit named: give ids, --result or --all")
    done = set()
    if a.out and Path(a.out).exists():
        done = {json.loads(l)["id"] for l in Path(a.out).read_text().splitlines() if l.strip()}
    ids = [i for i in dict.fromkeys(ids) if i not in done]
    work = a.work or tempfile.mkdtemp(prefix="wrong-edits-")
    Path(work).mkdir(parents=True, exist_ok=True)
    with Pool(a.jobs) as pool:
        for r in pool.imap_unordered(run_edit, [(i, work, a.equal) for i in ids]):
            e = EDITS[r["id"]]
            where = f"{r['stage']}: {r['test']}" if r["stage"] else r.get("note", "")
            print(f"{r['id']:6s} src/{e['file']}:{e['line']:<4d} {r['result']:20s} {where}  ({r['secs']} s)",
                  flush=True)
            if a.out:
                with open(a.out, "a") as f:
                    f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
