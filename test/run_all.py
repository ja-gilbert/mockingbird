#!/usr/bin/env python3
"""Runs every test suite, as many at once as the machine has cores. Written by
Claude; see docs/ai-use.md.

    python test/run_all.py                everything, about 12 minutes on 4 cores
    python test/run_all.py chip           one group
    python test/run_all.py python units   the Python tests, engine.v and fifo8.v

This is what the test job on GitHub runs. Each file of Python tests and each
bench is a process of its own, so every bench starts from a fresh simulator. A
suite fails when a test in it fails, when it ends without a result, and when it
takes far longer than it should, because then its simulator hangs. For a suite
that fails the script prints the command that runs it alone.

Logs and results go to a folder under /tmp. No waveform is written, because the
benches would all write to test/tb.fst: the command run alone writes one.
"""
import argparse
import contextlib
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from xml.etree import ElementTree

TEST = Path(__file__).resolve().parent
REPO = TEST.parent
GROUPS = ("python", "units", "chip", "long", "outside")
OUTSIDE = ("swd", "jtag", "onewire", "eeprom")
# Minutes on 4 cores. These suites start first, and no other takes more than 1.5. One that takes five times as long is stopped.
SLOW = {"long spec": 8, "long spec readback": 4, "long spec wait": 4, "long spec frame": 4, "long spec line": 5, "long random": 9, "units arty": 7, "python test_two_writers": 6, "outside onewire": 5, "outside jtag": 3, "outside swd": 3, "chip test": 2.5, "python test_ps2_tx": 2.5, "long promises": 2}


def suites():
    """The command of every suite by its name, which begins with the group. make runs in test/, pytest one folder up."""
    makefile = (TEST / "Makefile").read_text()
    modules = re.search(r"^COCOTB_TEST_MODULES = (test,.*)", makefile, re.M)[1].split(",")
    modules += re.findall(r"^COCOTB_TEST_MODULES := \$\(COCOTB_TEST_MODULES\),(\w+)$", makefile, re.M)    # a module on a line of its own
    units = re.findall(r"\(\$\(UNIT\),(\w+)\)", makefile)
    return {
        # assembler, reference model and protocol decoders, no simulator
        **{f"python {file.stem}": f"python -m pytest -q tests/{file.name}" for file in sorted((REPO / "tests").glob("test_*.py"))},
        # src/engine.v against the model and src/fifo8.v against a queue, clock for clock, and any other UNIT the Makefile gets
        **{f"units {unit}": f"make UNIT={unit}" for unit in units if unit not in OUTSIDE},
        # the chip through the SPI host port: the modules that a plain `make` runs
        **{f"chip {module}": f"make COCOTB_TEST_MODULES={module}" for module in modules},
        # the random chip test with three seeds, the model compared on every clock
        "long random": "make COCOTB_TEST_MODULES=test_random RANDOM_SEEDS=9,26,36",
        "long promises": "make COCOTB_TEST_MODULES=test_promises_long",
        # the chip against tests written from the spec alone, by a session that had not seen the RTL or the model; what
        # it had seen is at the top of docs/promises.md. The second suite is two tests added after it had read the RTL
        "long spec": "make COCOTB_TEST_MODULES=test_spec_only_chip",
        "long spec added": "make COCOTB_TEST_MODULES=test_spec_only_added",
        "long spec readback": "make COCOTB_TEST_MODULES=test_spec_only_readback",
        "long spec wait": "make COCOTB_TEST_MODULES=test_spec_only_wait",
        "long spec frame": "make COCOTB_TEST_MODULES=test_spec_only_frame",
        "long spec line": "make COCOTB_TEST_MODULES=test_spec_only_line",
        # against Verilog from outside the project: test/opendap/, test/hazard3/, test/sockit_owm/ and Microchip's 24LC256.
        # That one is not in the repository: without it the bench builds and its tests are skipped
        **{f"outside {unit}": f"make UNIT={unit}" for unit in units if unit in OUTSIDE},
    }


def below(pid):
    """The processes that a process has started, and those that they have started."""
    children = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
    return [found for child in map(int, children) for found in (child, *below(child))]


def kill(pids):
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):  # it has ended by itself
            os.kill(pid, signal.SIGKILL)


def run(name, command, logs, minutes):
    """Run one suite: how many of its tests passed, failed and were skipped, what failed, its log, the seconds it took."""
    count, failed = Counter(), []
    log, results = logs / f"{name.replace(' ', '-')}.log", logs / f"{name.replace(' ', '-')}.xml"
    results.unlink(missing_ok=True)  # an earlier run's
    began = time.time()
    with open(log, "w") as out, tempfile.TemporaryDirectory() as build:
        if name.startswith("python "):
            folder, words = REPO, [sys.executable, *command.split()[1:], "-p", "no:cacheprovider", f"--junitxml={results}"]
        else:
            folder, words = TEST, [*command.split(), "FST=-none", f"SIM_BUILD={build}", f"COCOTB_RESULTS_FILE={results}"]
        # the Makefile goes by PWD, and finds cocotb by PATH
        env = {**os.environ, "PWD": str(folder), "PATH": f"{Path(sys.executable).parent}:{os.environ['PATH']}"}
        process = subprocess.Popen(words, cwd=folder, env=env, stdout=out, stderr=subprocess.STDOUT)
        try:
            process.wait(60 * minutes)
        except subprocess.TimeoutExpired:
            failed.append(f"stopped after {minutes:g} minutes")
            kill([process.pid, *below(process.pid)])
        code = process.wait()
    try:
        for test in ElementTree.parse(results).iter("testcase"):
            marks = {mark.tag for mark in test}
            if marks & {"failure", "error"}:
                failed.append(test.get("name"))
            else:
                count["skipped" if "skipped" in marks else "passed"] += 1
    except (OSError, ElementTree.ParseError):
        pass  # no results, or cut short
    if not failed and not count:
        failed = [f"no test has a result, exit code {code}"]
    elif not failed and code:
        failed = [f"no test failed, but exit code {code}"]
    count["failed"] = len(failed)
    return count, failed, log, time.time() - began


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("groups", nargs="*", metavar="group", help=f"{', '.join(GROUPS)}; default: all")
    parser.add_argument("--jobs", type=int, default=os.cpu_count(), help="suites at once; default: one per core")
    parser.add_argument("--logs", type=Path, default=Path(tempfile.gettempdir()) / "mockingbird-tests")
    args = parser.parse_args()
    if set(args.groups) - set(GROUPS):
        parser.error(f"the groups are {', '.join(GROUPS)}")
    logs = args.logs.resolve()
    logs.mkdir(parents=True, exist_ok=True)
    todo = {name: command for name, command in suites().items() if name.split()[0] in (args.groups or GROUPS)}
    slow_first = sorted(todo, key=lambda name: [*SLOW, name].index(name))
    began, total, bad = time.time(), {}, []
    pool = ThreadPoolExecutor(args.jobs)
    try:
        running = {pool.submit(run, name, todo[name], logs, 5 * SLOW.get(name, 1.5)): name for name in slow_first}
        for done in as_completed(running):
            name = running[done]
            count, failed, log, seconds = done.result()
            total.setdefault(name.split()[0], Counter()).update(count)
            line = f"{name}: {count['passed']} passed, {count['failed']} failed, {count['skipped']} skipped, {seconds:.0f} s"
            if failed:
                alone = todo[name] if name.startswith("python ") else f"cd test && {todo[name]}"
                bad.append(f"FAIL {name}: {', '.join(failed)}\n    {alone}\n    log: {log}")
            if "GITHUB_ACTIONS" not in os.environ:
                print("FAIL" if failed else "ok  ", line, flush=True)
            elif failed:  # GitHub gets the whole logs, folded if nothing failed
                print(f"FAIL {line}\n{log.read_text(errors='replace')}", flush=True)
            else:
                print(f"::group::{line}\n{log.read_text(errors='replace')}\n::endgroup::", flush=True)
    except BaseException:  # above all Ctrl-C, which a simulator does not listen to
        pool.shutdown(wait=False, cancel_futures=True)
        kill(below(os.getpid()))
        raise
    print(f"\n{'':8} {'passed':>6} {'failed':>6} {'skipped':>7}")
    for group in sorted(total, key=GROUPS.index):
        print(f"{group:8} {total[group]['passed']:6} {total[group]['failed']:6} {total[group]['skipped']:7}")
    print(f"{len(todo)} suites in {(time.time() - began) / 60:.1f} minutes, {args.jobs} at once", *bad, sep="\n")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
