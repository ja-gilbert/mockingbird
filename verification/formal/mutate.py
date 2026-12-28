#!/usr/bin/env python3
"""Sanity check of the proofs (written by Claude, docs/ai-use.md): break a copy of the RTL
on purpose, one edit at a time, and rerun the proof on it.  A proof that
still says PASS on a broken design is not checking that behaviour.
usage: mutate.py <mutants file> <sby file> <task> [mutant ...]
Each mutant is (file, old text, new text, note).  src/ is not touched:
the edited copy goes to mut/<set>/<mutant>/ and the .sby file is pointed at it.
"caught" means the proof no longer passes: FAIL is a counterexample within the
first clocks after reset, UNKNOWN is an induction step that no longer holds.
"""
import pathlib, subprocess, sys, re, importlib.util, shutil
SRC = "../../src"
mfile, sbyfile, task = sys.argv[1:4]
spec = importlib.util.spec_from_file_location("m", mfile)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
base = pathlib.Path(sbyfile).read_text()
labels = {}
for f in pathlib.Path("props").glob("*.vh"):
    for n, line in enumerate(f.read_text().splitlines(), 1):
        for lab in re.findall(r"/\*(\w+)\*/ assert", line): labels[(f.name, n)] = lab
only = sys.argv[4:]
wrong = 0     # real breaks that pass, and edits that change nothing but fail
for key, (fname, old, new, note) in m.MUTANTS.items():
    if only and key not in only: continue
    src = pathlib.Path(f"{SRC}/{fname}.v").read_text()
    assert src.count(old) >= 1, key
    d = pathlib.Path("mut") / pathlib.Path(mfile).stem / key
    shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True)
    (d / f"{fname}.v").write_text(src.replace(old, new, 1))
    (d / "run.sby").write_text(base.replace(f"{SRC}/{fname}.v", str((d / f"{fname}.v").resolve())))
    r = subprocess.run(["sby", "-f", "-d", str(d / "work"), str(d / "run.sby"), task], capture_output=True, text=True)
    last = [l for l in r.stdout.splitlines() if "DONE" in l]
    status = re.search(r"DONE \((\w+)", last[-1]).group(1) if last else "ERROR?"
    fails = set(re.findall(r"failed assertion \S+?\.(\w+) at", r.stdout))
    fails |= set(re.findall(r"Assert failed in [^:]+: (\w+)\s*$", r.stdout, re.M))
    for f, n in re.findall(r"Assert failed in [^:]+: (\w+\.vh):\d+\.\d+-(\d+)\.\d+", r.stdout):
        fails.add(labels.get((f, int(n)), f"{f}:{n}"))
    fails = sorted(x for x in fails if not x.endswith("_vh"))
    verdict = {"PASS": "SURVIVED", "FAIL": "caught", "UNKNOWN": "caught"}.get(status, "TOOL-ERR")
    print(f"{key:26s} {verdict:8s} {status:8s} {' '.join(fails)[:130]}  | {note}", flush=True)
    wrong += verdict != ("SURVIVED" if note.startswith("NOT A") or note.endswith("NOT A REAL BREAK") else "caught")
print(f"{'as expected' if not wrong else f'NOT AS EXPECTED: {wrong}'}: a real break must be caught, "
      "an edit marked NOT A BREAK must survive")
sys.exit(1 if wrong else 0)
