"""Do the frozen tests notice a wrong edit of the Verilog? Runs them on edits from the project's own list.

Written by Claude on 2026-12-28, after the freeze. python rtl_edits.py <out.csv> <edit id | all | sample:N:seed> ...
The list is verification/wrong-edits/edits.json, made by rule for src/ at 576908e (the code of main, two comments differ).
Every edit is made in a scratch copy; the run stops at the first test that fails. src/ itself is never touched.
"""

import csv
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from multiprocessing.pool import ThreadPool
from pathlib import Path

here = Path(__file__).resolve().parent
repo, src = here.parent / "repo", here.parent / "src576"
edits = {e["id"]: e for e in json.load(open(repo / "verification/wrong-edits/edits.json"))}
theirs = {r["id"]: r for r in csv.DictReader(open(repo / "verification/wrong-edits/results.csv"))}
def config(*args):
    return subprocess.run([sys.executable, "-m", "cocotb_tools.config", *args], capture_output=True, text=True, check=True).stdout.strip()


VPI = config("--lib-entry", "vpi", "icarus")
USERS = config("--libpython") + ";" + config("--pygpi-entry-point")
FILES = ("project.v", "host_port.v", "fifo8.v", "engine.v")


def judge(name):
    e, d = edits.get(name, {"file": ""}), Path(tempfile.mkdtemp(prefix="edit_", dir="/dev/shm"))
    try:
        for f in FILES:
            text = (src / f).read_text()
            if f == e["file"]:
                assert text[e["start"]:e["end"]] == e["old"], name
                text = text[:e["start"]] + e["new"] + text[e["end"]:]
            (d / f).write_text(text)
        c = subprocess.run(["iverilog", "-o", "sim.vvp", "-s", "tb", "-g2012", *FILES, str(repo / "test/tb.v")], cwd=d,
                           capture_output=True, text=True)
        if c.returncode:
            return name, "does not compile", ""
        env = dict(os.environ, COCOTB_TEST_MODULES="short_first", COCOTB_TOPLEVEL="tb", TOPLEVEL_LANG="verilog", PYTHONPATH=str(here),
                   COCOTB_MAX_FAILURES="1", COCOTB_TEST_FILTER=os.environ.get("ONLY", ""), DRY_RUN=str(here / "dry_run.txt"), PYTHONDONTWRITEBYTECODE="1", SPEC_ONLY_ROUNDS=os.environ.get("ROUNDS", "1"),
                   PYGPI_PYTHON_BIN=sys.executable, GPI_USERS=USERS)
        try:
            r = subprocess.run(["vvp", "-m", VPI, "sim.vvp", "-none"], cwd=d, env=env, capture_output=True, text=True,
                               timeout=int(os.environ.get("LIMIT", "1500")))
        except subprocess.TimeoutExpired:
            return name, "caught", "(the simulation hangs)"
        bad = re.findall(r"test_spec_only_chip\.(test_\w+) failed", r.stdout)
        if bad:
            why = re.findall(r"AssertionError: (.*)|(\w+Error: .*)", r.stdout)
            return name, "caught", bad[0] + "  [" + ("".join(why[0]) if why else "")[:140] + "]"
        done = re.findall(r"TESTS=(\d+) PASS=(\d+)", r.stdout)
        if done and done[0][0] == done[0][1] and int(done[0][0]) == (81 if not os.environ.get("ONLY") else 1):
            return name, "NOT CAUGHT", ""
        return name, "caught", "(the simulation dies) " + r.stdout[-100:].replace("\n", " ")
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    wanted = []
    for a in sys.argv[2:]:
        if a == "all":
            wanted += [i for i in edits if theirs[i]["result"] in ("caught", "passes every suite")]
        elif a == "left":
            wanted += [i for i in edits if theirs[i]["result"] == "passes every suite"]
        elif a.startswith("sample:"):
            pool = [i for i in edits if theirs[i]["result"] == "caught"]
            wanted += random.Random(int(a.split(":")[2])).sample(pool, int(a.split(":")[1]))
        else:
            wanted.append(a)
    t, rows = time.time(), []
    with ThreadPool(int(os.environ.get("WORKERS", "4"))) as pool, open(sys.argv[1], "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "file", "line", "edit", "project's result", "project's first test", "frozen tests", "first test"])
        for name, verdict, by in pool.imap_unordered(judge, wanted):
            e = edits.get(name, dict(file="", line="", desc="no edit"))         # "none": the Verilog as it is
            r = theirs.get(name, dict(result="", caught_by=""))
            rows.append(verdict)
            w.writerow([name, e["file"], e["line"], e["desc"], r["result"], r["caught_by"], verdict, by])
            f.flush()
            if verdict == "NOT CAUGHT":
                print(f"{time.time() - t:.0f} s {name} {e['file']}:{e['line']} {e['desc']}: NOT CAUGHT (project: {r['result']}, "
                      f"{r['caught_by']})", flush=True)
    print(f"{len(rows)} edits, {rows.count('caught')} caught, {rows.count('NOT CAUGHT')} not caught, {time.time() - t:.0f} s")
