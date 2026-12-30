#!/usr/bin/env python3
"""Does the comparison notice a first program that is wrong?
Written by Claude; see docs/ai-use.md and the README beside this file.

    python verification/two-writers/wrong_first.py            20 wrong versions of each first program
    python verification/two-writers/wrong_first.py 40 can_rx  40 of one

compare.py says where two programs differ. A comparison that never says so
would call every pair the same. This script puts wrong versions of the first
program in its place, the one-change versions that
verification/wrong-programs/run.py makes, drawn with a fixed seed, and runs
the short comparison against the second program each time. The first
program's own tests play no part. What becomes of a version:

    DIFFERENT    the comparison says so: a line that was "same" is DIFF, or
                 there are more DIFF lines, or the comparison's own checks
                 stop the run
    limit        no such line, but a note on a limit of the definition turns
                 from kept to NOT KEPT
    changed      only numbers or bytes change, in notes or in lines that
                 were DIFF before: someone who reads the report against
                 results.txt sees it, the comparison does not call it
    NOT NOTICED  the report is the one in results.txt

wrong-first.txt is its output. It is run by hand: about 10 minutes on 4 cores.
"""
import importlib.util
import random
import re
import signal
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from mockingbird import asm  # noqa: E402

LIMIT = 900             # seconds for one version; the short comparison of a case takes 5 to 40


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def drawn(name, count):
    """`count` wrong versions of programs/<name>.s -> (how many run.py makes, [(what is wrong, the program)])"""
    run = load(REPO / "verification" / "wrong-programs" / "run.py", "wrong_programs_run")
    text = (REPO / "programs" / f"{name}.s").read_text()
    original = asm.assemble(text)
    versions = [(what, version) for what, version in run.versions(text) if run.differs(version, original)]
    random.Random(name).shuffle(versions)
    return len(versions), versions[:count]


def recorded(name):
    return re.search(rf"^== {name}: .*?\n(?=\n|\Z)", (HERE / "results.txt").read_text(), re.M | re.S)[0]


def late(*_):
    raise TimeoutError


def judge(job):
    """One wrong version against the second program. -> what became of it"""
    name, version = job
    compare = load(HERE / "compare.py", "two_writers_compare")
    second = compare.source
    compare.source = lambda case, writer: version if writer == "first" else second(case, writer)
    signal.signal(signal.SIGALRM, late)
    signal.alarm(LIMIT)
    try:
        text, _ = compare.section(name)
    except TimeoutError:
        return f"DIFFERENT: no end after {LIMIT} s"
    except Exception as fault:                                  # the comparison's own checks on a run
        return f"DIFFERENT: the comparison stops with {type(fault).__name__}"
    finally:
        signal.alarm(0)
    was, now = recorded(name).split("\n"), text.split("\n")
    turned = sum(a.startswith("same") and b.startswith("DIFF") for a, b in zip(was, now)) if len(was) == len(now) else 0
    more = sum(line.startswith("DIFF") for line in now) - sum(line.startswith("DIFF") for line in was)
    lines = sum(a != b for a, b in zip(was, now)) + abs(len(was) - len(now))
    if turned or more > 0:
        return f"DIFFERENT: {max(turned, more)} more DIFF line(s)"
    if text.count("NOT KEPT") > recorded(name).count("NOT KEPT"):
        return "limit: a note says NOT KEPT"
    return f"changed: {lines} line(s), none to DIFF" if lines else "NOT NOTICED"


KINDS = ("DIFFERENT", "limit", "changed", "NOT NOTICED")


def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    compare = load(HERE / "compare.py", "two_writers_compare")
    names = sys.argv[2:] or list(compare.CASES)
    total = Counter()
    print("# Output of verification/two-writers/wrong_first.py, a script written by Claude; see the README beside it.\n")
    with ProcessPoolExecutor() as pool:
        for name in names:
            made, versions = drawn(name, count)
            results = list(pool.map(judge, [(name, version) for _, version in versions]))
            kinds = Counter(next(kind for kind in KINDS if result.startswith(kind)) for result in results)
            print(f"== {name}: {len(versions)} of its {made} wrong versions: " + ", ".join(f"{kinds[kind]} {kind}" for kind in KINDS))
            for (what, _), result in zip(versions, results):
                print(f"  {result:44} {what}")
            print(flush=True)
            total += kinds
    print(f"{sum(total.values())} wrong versions: " + ", ".join(f"{total[kind]} {kind}" for kind in KINDS))


if __name__ == "__main__":
    main()
