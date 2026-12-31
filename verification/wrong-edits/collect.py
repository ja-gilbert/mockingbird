#!/usr/bin/env python3
"""Puts the results of run_edits.py into results.csv. Written by Claude (docs/ai-use.md).

    python verification/wrong-edits/collect.py FOLDER [FOLDER ...] [--before COMMIT]

A FOLDER holds the files that run_edits.py --out wrote, one from each machine.
A result in a later FOLDER takes the place of an earlier one: that is for edits
that ran again after a new test or a change to a proof. Stops with an error,
and writes nothing, if an edit of edits.json has no result, or two different
ones in one FOLDER, if one did not apply, or if NONE, the chip without an edit,
did not run and pass every suite.

--before names the last commit whose results.csv was made for an older src/.
Every edit that was there too, the same change at the same place in the code,
gets its old id and result in two more columns, and the script lists those that
a test caught then and none catches now.

The column `why` is written by hand. It is kept as long as the edit has the
same result as in the results.csv that is there, if that one is of the same
edits, or as in COMMIT.
"""
import argparse
import csv
import difflib
import io
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

from make_edits import tokenize
from run_edits import EDITS, REPO, HERE

FIELDS = ("id", "file", "line", "kind", "edit", "result", "caught_by", "why", "id_before", "result_before")


def read(folders):
    """{id: result} from all files, and what is wrong with them."""
    got, wrong = {}, []
    for folder in folders:
        here = {}
        for file in sorted(folder.rglob("*.jsonl")):
            for r in map(json.loads, file.read_text().splitlines()):
                if r["id"] in here and here[r["id"]]["result"] != r["result"]:
                    wrong.append(f"{r['id']}: two results, {here[r['id']]['result']} and {r['result']}")
                here[r["id"]] = r
        got |= here
    wrong += [f"{i}: no result" for i in EDITS if i not in got and i != "NONE"]
    wrong += [f"{i}: {r['note']}" for i, r in got.items() if r["result"] == "does not apply"]
    if got.get("NONE", {"result": "did not run"})["result"] != "passes every suite":
        wrong.append(f"the chip without an edit: {got.get('NONE', 'did not run')}")
    return got, wrong


def old_edits(commit):
    """{(file, place in today's file, operation, new text): the row of that edit in COMMIT's results.csv}"""
    show = lambda path: subprocess.run(["git", "show", f"{commit}:{path}"], cwd=REPO, capture_output=True, text=True,  # noqa: E731
                                       check=True).stdout
    rows = {r["id"]: r for r in csv.DictReader(io.StringIO(show("verification/wrong-edits/results.csv")))}
    edits, out = json.loads(show("verification/wrong-edits/edits.json")), {}
    for file in {e["file"] for e in edits}:
        was, now = show(f"src/{file}"), (REPO / "src" / file).read_text()
        a, b = tokenize(was), tokenize(now)         # comments and spaces do not count
        starts, ends = {}, {}
        for i, j, n in difflib.SequenceMatcher(None, [t[1] for t in a], [t[1] for t in b], autojunk=False).get_matching_blocks():
            for k in range(n):
                starts[a[i + k][2]], ends[a[i + k][3]] = b[j + k][2], b[j + k][3]
        for e in edits:
            if e["file"] != file:
                continue
            assert was[e["start"]:e["end"]] == e["old"], f"{commit}: {e['id']} is not an edit of its src/"
            if e["start"] in starts and e["end"] in ends:
                out[file, starts[e["start"]], ends[e["end"]], e["new"]] = rows[e["id"]]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", type=Path, nargs="+")
    ap.add_argument("--before", metavar="COMMIT")
    a = ap.parse_args()
    got, wrong = read(a.folder)
    if wrong:
        sys.exit("\n".join(["results.csv is not written:", *wrong[:40], f"{len(wrong)} in all"]))
    path = HERE / "results.csv"
    with open(path, newline="") as f:
        there = list(csv.DictReader(f))
    # An id says nothing across two lists: the same one can be another edit of the same kind.
    ours = [(i, f"src/{e['file']}", str(e["line"]), e["desc"]) for i, e in EDITS.items() if i != "NONE"]
    same_list = [(r["id"], r["file"], r["line"], r["edit"]) for r in there] == ours
    here = {(r["id"], r["result"]): r for r in there} if same_list else {}
    before, rows = old_edits(a.before) if a.before else {}, []
    for i, e in EDITS.items():
        if i == "NONE":
            continue
        r, old = got[i], before.get((e["file"], e["start"], e["end"], e["new"]), {})
        result, proof = re.fullmatch(r"([^(]*?)(?: \((.*)\))?", r["result"]).groups()
        by = f"{r['stage']}: {r['test']}" if r["test"] else f"{r['stage']} ({r['note']})" if r["stage"] else proof or ""
        same = here.get((i, result), {})
        why = same.get("why") or (old.get("why") if old.get("result") == result else "") or ""
        rows.append(dict(zip(FIELDS, (i, f"src/{e['file']}", e["line"], e["op"], e["desc"], result,
                                      "harmless.py" if result == "proven harmless" else by, why,
                                      old.get("id", ""), old.get("result", "")))))
    with open(path, "w", newline="") as f:
        out = csv.DictWriter(f, FIELDS, lineterminator="\n")
        out.writeheader()
        out.writerows(rows)
    for name, some in (("by rule", [r for r in rows if r["id"][0] != "X"]), ("aimed", [r for r in rows if r["id"][0] == "X"])):
        print(f"{len(some)} edits {name}:", ", ".join(f"{n} {what}" for what, n in Counter(r["result"] for r in some).most_common()))
    print("first suite that fails:", dict(Counter(re.split(r": | \(", r["caught_by"])[0] for r in rows if r["result"] == "caught")))
    if a.before:
        print(f"{sum(bool(r['id_before']) for r in rows)} of them were there at {a.before}; then and now:")
        for (then, now), n in sorted(Counter((r["result_before"], r["result"]) for r in rows if r["id_before"]).items()):
            print(f"  {n:5d}  {then} -> {now}")
    for r in rows:
        if r["result"] == "passes every suite" or (r["result_before"] == "caught" and r["result"] != "caught"):
            print(f"  {r['id']} {r['file']}:{r['line']} {r['edit']}: {r['result']}" + (f" (then {r['result_before']})" if r["id_before"] else ""))


if __name__ == "__main__":
    main()
