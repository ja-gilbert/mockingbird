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
    python verification/wrong-edits/run_edits.py --sort --all --shard 3/16         # what the job on GitHub does

--sort puts the proofs between the suites that catch most edits within seconds
and all others: an edit that the engine bench or FIFO bench, five modules of
`make` and its random test pass goes to the two proofs (this file's and
harmless.py's), and only what neither proves runs the rest. NONE in the place of an id is the chip without an edit. It has to pass
every suite, or a result here says nothing about an edit.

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
sys.path.insert(0, str(REPO / "test"))
import run_all                                                                          # noqa: E402  the list of suites

SRC = ("project.v", "host_port.v", "fifo8.v", "engine.v", "usb_line.v", "sram_bb.v")   # the last declares the memory macros, for Yosys
TOP = {"engine.v": "engine", "fifo8.v": "fifo8", "host_port.v": "host_port", "usb_line.v": "usb_line",
       "project.v": "tt_um_ja_gilbert_mockingbird"}
EDITS = {e["id"]: e for e in json.loads((HERE / "edits.json").read_text())}
EDITS["NONE"] = dict(id="NONE", file="project.v", line=0, op="NONE", desc="no edit", start=0, end=0, old="", new="")
MACROS = "t:RM_IHPSG13_1P_256x16_c2_bm_bist t:RM_IHPSG13_1P_4096x16_c3_bm_bist"      # the program memories, the frame memory
READ = "read_verilog -mem2reg"          # a register for each word of an array: see outside()
FAIL = re.compile(r"\b(test\w*\.[\w./=\-]+) (failed|errored)\b")
SUMMARY = re.compile(r"\*\* TESTS=(\d+) PASS=(\d+) FAIL=(\d+) SKIP=(\d+)")
STEP = re.compile(r"\brunning test\w*\.|\btest\w*\.[\w./=\-]+ passed\b")
QUIET = 600   # seconds without a test starting or ending before a run counts as hung. The longest single test of
              # these benches takes about 90 s; the long random run is one test of 7 minutes and gets its full limit.
# The modules of `make` that run first, to save time: the directed tests written for the gaps this method found, and
# those of the program memory. Then test_random in a simulator of its own, as in the test job, because its check for
# unknown values only fires there (README.md, "The order of the tests"). The order changes which test is named.
FIRST = ("test_reach_chip", "test_promises_chip", "test_host_timing_chip", "test_sram_chip", "test_readback_chip")
UNIT = {"engine.v": "units engine", "fifo8.v": "units fifo"}    # each builds one file of src/: only an edit to that file changes it
ABSENT = "outside eeprom"                                       # Microchip's model is not in the repository, so its tests are skipped


def stages(edit):
    """[(name, make arguments, build folder, time limit in seconds)]: the suites that run first, then the others.

    All that test/run_all.py lists, so a new suite joins by itself, but for `python`: pytest tests/ is about the
    assembler, the model and the decoders and never reads src/. The modules of `make` share three simulators."""
    suites = run_all.suites()
    chip = [n.split()[1] for n in suites if n.startswith("chip ")]
    rest = [m for m in chip if m not in FIRST + ("test_random",)]
    first = [("make", [f"COCOTB_TEST_MODULES={','.join(mods)}"], "rtl", 6000) for mods in (FIRST, ("test_random",), rest)]
    others = [first.pop()]
    if edit["file"] in UNIT:
        first.insert(0, (UNIT[edit["file"]], suites[UNIT[edit["file"]]].split()[1:], "unit", 900))
    if edit["file"] == "usb_line.v":        # the line unit has no bench of its own: its chip tests first
        first.insert(0, ("make", ["COCOTB_TEST_MODULES=test_usb_line_chip"], "rtl", 6000))
    others += [(n, c.split()[1:], "unit" if "UNIT=" in c else "rtl", int(300 * run_all.SLOW.get(n, 1.5))) for n, c in suites.items()
               if n.split()[0] in ("units", "long", "outside") and n not in (ABSENT, *UNIT.values())]
    return first, others


def _limit():
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (3 << 30, 3 << 30))   # an edit that loops for ever dies alone


def run_stage(copy, args, build, limit, quiet):
    """-> ('pass' | 'fail' | 'timeout' | 'crash', failing test, seconds). Stops at the first failed test."""
    t0 = time.time()
    folder = copy / "test" / "sim_build" / build
    shutil.rmtree(folder, ignore_errors=True)
    p = subprocess.Popen(["make"] + args + ["FST=-none", f"SIM_BUILD={folder}", "COCOTB_RESULTS_FILE=results_edit.xml"], cwd=copy / "test",
                         env={**os.environ, "PWD": str(copy / "test")},                     # the Makefile goes by PWD
                         stdin=subprocess.DEVNULL,      # or a $stop in IHP's model waits for someone to type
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


def outside(files):
    """What Yosys says if a chip in some state reads or writes past the end of an array, '' if none can.

    In Verilog such a read gives x and such a write does nothing. Yosys drops the address bits that an array has no
    use for, so in its circuit the address starts again at the first word, and no proof on that circuit sees the
    difference. array_ends.v asks for every address that is not fixed, with any contents of the flip-flops.
    -nomem2reg, because `read_verilog` would drop the bits of some arrays by itself. At a fixed address, such as one
    in a loop, READ is right, so the proofs read the files that way."""
    script = (f"read_verilog -nomem2reg {' '.join(map(str, files))}; hierarchy -top {TOP['project.v']}; proc; flatten; "
              f"expose -evert {MACROS}; memory_collect; select -assert-min 1 t:$mem_v2; "
              f"techmap -max_iter 1 -map {HERE / 'array_ends.v'} t:$mem_v2; select -assert-min 1 t:$assert; "
              "memory_map; delete t:$*dff*; opt_clean; sat -verify -prove-asserts -timeout 400")
    p = subprocess.run(["yosys", "-p", script], capture_output=True, text=True)
    if p.returncode == 0 and "SAT proof finished - no model found: SUCCESS!" in p.stdout:
        return ""
    return "an address can leave its array" if "proof did fail" in p.stdout + p.stderr else (p.stderr.strip() or "no result")[-160:]


def prove_equal(edit, copy):
    """Proof that the edited design is the same circuit as the original, with Yosys.

    Every flip-flop is cut open (its output becomes a free input, its input an output), the two designs are
    put side by side on the same inputs, and a SAT solver shows that no input and no state makes any output
    or any flip-flop's next value differ. First the edited file alone, then the whole chip. A bit that only
    the edit leaves undefined is a difference: synthesis may make a 0 or a 1 of it. The memory macros leave
    both designs: what they put out is a free input, and each of their input pins an output. An edited chip that
    can leave an array is never proven: see outside()."""
    if edit["op"] == "EDGE":  # the proof compares flip-flop inputs and does not look at the clock edge
        return "not proven", "a clock edge changed: this proof cannot judge it"
    note = ""
    for level in ("module", "chip"):
        if level == "module":
            if edit["file"] == "project.v":
                continue
            # simplemap: `check` then looks for a loop bit by bit, and a wire whose bits depend on its own higher bits
            # is none. For the whole chip it would make the proof many times slower.
            top, prep, limit = TOP[edit["file"]], "opt_clean; simplemap; opt_clean; ", 120
            gold, gate = [REPO / "src" / edit["file"]], [copy / "src" / edit["file"]]
        else:
            # The two sides are matched by name, and a register in an array has more than one: jmppin[3] of the chip is
            # jmppin in engine 3. opt_clean -purge keeps one, that with the most attributes, so the chip's get three.
            top, limit = TOP["project.v"], 600
            prep = f"setattr -set a 1 -set b 1 -set c 1 {top}/w:*; flatten; expose -evert {MACROS}; opt_clean -purge; "
            gold, gate = [REPO / "src" / f for f in SRC], [copy / "src" / f for f in SRC]
        prep = f"hierarchy -top {top}; proc; {prep}check; expose -evert-dff -dff; "
        script = (f"{READ} {' '.join(map(str, gold))}; {prep} rename {top} gold; design -stash gold;\n"
                  f"{READ} {' '.join(map(str, gate))}; {prep} rename {top} gate; design -stash gate;\n"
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
            note = outside([copy / "src" / f for f in SRC])
            return ("not proven", note) if note else (f"proven equal ({'the edited file alone' if level == 'module' else 'whole chip'})", "")
        errors = [l for l in out.splitlines() if "ERROR" in l]
        note = ("a state and input exist where an output or a flip-flop's next value differs"
                if "model found: FAIL!" in out or "proof did fail" in out
                else (errors[-1][:160] if errors else "no result"))
    return "not proven", note


def run_edit(job):
    eid, work, how = job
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
                       ["-DFUNCTIONAL", "-DSIM"] + [str(copy / "src" / f) for f in SRC] +
                       [str(f) for f in sorted((copy / "test" / "sram_model").glob("*.v"))] + [str(copy / "test" / "tb.v")],
                       capture_output=True, text=True, preexec_fn=_limit)
    if p.returncode != 0:
        return dict(id=eid, result="does not compile", stage="", test="", secs=round(time.time() - t0, 1))
    if how == "equal":
        result, note = prove_equal(edit, copy)
        return dict(id=eid, result=result, stage="", test="", secs=round(time.time() - t0, 1), note=note)
    first, others = stages(edit)
    note = ""
    for part in (first, others):
        for name, args, build, limit in part:
            res, test, _ = run_stage(copy, args, build, limit, limit if name == "long random" else QUIET)
            if res != "pass":
                note = {"fail": "", "timeout": "the simulation hangs",
                        "crash": "the bench does not build or the simulation dies"}[res]
                return dict(id=eid, result="caught", stage=name, test=test, secs=round(time.time() - t0, 1), note=note)
        if part is first and how == "sort" and eid != "NONE":
            result, note = prove_equal(edit, copy)
            if result == "not proven":
                import harmless     # here, because it imports this file
                differ = harmless.check(eid)[1]
                result, note = ("not proven", differ[0]) if differ else ("proven harmless", "")
            if result != "not proven":
                return dict(id=eid, result=result, stage="", test="", secs=round(time.time() - t0, 1), note=note)
    return dict(id=eid, result="passes every suite", stage="", test="", secs=round(time.time() - t0, 1), note=note)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="ids from edits.json, such as P0101")
    ap.add_argument("--result", help="the edits whose result in results.csv starts with this text")
    ap.add_argument("--all", action="store_true", help="every edit of edits.json (days of machine time)")
    ap.add_argument("--equal", action="store_true", help="run the proof of equality with Yosys, not the suites")
    ap.add_argument("--sort", action="store_true", help="the first suites, then the two proofs, then all other suites")
    ap.add_argument("--shard", metavar="K/N", help="only every Nth of these edits, from the Kth on (K from 1 to N)")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--work", help="scratch folder (default: a new temporary folder)")
    ap.add_argument("--out", help="append one JSON line per edit to this file; ids already in it are skipped")
    a = ap.parse_args()
    ids = list(a.ids)
    if a.result:
        with open(HERE / "results.csv", newline="") as f:
            ids += [r["id"] for r in csv.DictReader(f) if r["result"].startswith(a.result)]
    if a.all:
        ids += [i for i in EDITS if i != "NONE"]
    unknown = [i for i in ids if i not in EDITS]
    if unknown or not ids:
        sys.exit(f"unknown ids: {unknown}" if unknown else "no edit named: give ids, --result or --all")
    ids = list(dict.fromkeys(ids))
    if a.shard:
        k, n = map(int, a.shard.split("/"))
        ids = ids[k - 1::n]
    done = set()
    if a.out and Path(a.out).exists():
        done = {json.loads(l)["id"] for l in Path(a.out).read_text().splitlines() if l.strip()}
    ids = [i for i in ids if i not in done]
    how = "equal" if a.equal else "sort" if a.sort else "suites"
    work = a.work or tempfile.mkdtemp(prefix="wrong-edits-")
    Path(work).mkdir(parents=True, exist_ok=True)
    with Pool(a.jobs) as pool:
        for r in pool.imap_unordered(run_edit, [(i, work, how) for i in ids]):
            e = EDITS[r["id"]]
            where = f"{r['stage']}: {r['test']}" if r["stage"] else r.get("note", "")
            print(f"{r['id']:6s} src/{e['file']}:{e['line']:<4d} {r['result']:20s} {where}  ({r['secs']} s)",
                  flush=True)
            if a.out:
                with open(a.out, "a") as f:
                    f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
