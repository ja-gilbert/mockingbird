"""How strong are the tests? Every one-change fault in the second model (spec_chip.py), and which test sees it.

Written by Claude on 2026-12-28, before opening the RTL. python mutate.py [workers] writes mutants.txt: one line for each
fault, with the first directed test that failed, or "random" if only the comparison with the second model saw it, or
"NOT CAUGHT".
"""

import ast
import copy
import multiprocessing as mp
import os
import re
import sys
import time
import types

SOURCE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "spec_chip.py")).read()

SIZES = {m[0]: int(m[1]) for m in re.findall(r"^(test_\w+) +(\d+) clocks", open("dry_run.txt").read(), re.M)}
COMPARE = {ast.Eq: [ast.NotEq], ast.NotEq: [ast.Eq], ast.Lt: [ast.LtE, ast.Gt], ast.LtE: [ast.Lt], ast.Gt: [ast.GtE, ast.Lt],
           ast.GtE: [ast.Gt], ast.Is: [ast.IsNot], ast.IsNot: [ast.Is]}
BINARY = {ast.Add: [ast.Sub], ast.Sub: [ast.Add], ast.BitAnd: [ast.BitOr], ast.BitOr: [ast.BitAnd, ast.BitXor],
          ast.BitXor: [ast.BitOr, ast.BitAnd], ast.LShift: [ast.RShift], ast.RShift: [ast.LShift], ast.Mod: [ast.Mult]}


PURE = {"bool", "len", "max", "int", "range", "enumerate", "reverse"}


def touched(st):
    """The names a statement reads and those it writes. A call that may change anything gives None."""
    reads, writes = set(), set()
    for n in ast.walk(st):
        if isinstance(n, ast.Call) and not (isinstance(n.func, ast.Name) and n.func.id in PURE):
            return None
        if isinstance(n, (ast.Name, ast.Attribute)):
            name = n.id if isinstance(n, ast.Name) else n.attr
            (writes if isinstance(n.ctx, ast.Store) else reads).add(name)
        if isinstance(n, ast.AugAssign):
            reads.add(getattr(n.target, "attr", getattr(n.target, "id", "")))
    return reads, writes


def order_matters(a, b):
    a, b = touched(a), touched(b)
    return a is None or b is None or bool(a[1] & (b[0] | b[1]) or a[0] & b[1])


def changes(node):
    """[(what, function that makes the change in a copy of this node)]"""
    out = []
    if isinstance(node, ast.Compare):
        for k, op in enumerate(node.ops):
            for new in COMPARE.get(type(op), []):
                out.append((f"{type(op).__name__} -> {new.__name__}", lambda n, k=k, new=new: n.ops.__setitem__(k, new())))
    if isinstance(node, (ast.BinOp, ast.AugAssign)):
        for new in BINARY.get(type(node.op), []):
            out.append((f"{type(node.op).__name__} -> {new.__name__}", lambda n, new=new: setattr(n, "op", new())))
    if isinstance(node, ast.BoolOp):
        new = ast.Or if isinstance(node.op, ast.And) else ast.And
        out.append((f"{type(node.op).__name__} -> {new.__name__}", lambda n, new=new: setattr(n, "op", new())))
        for k in range(len(node.values)):
            out.append((f"operand {k} left out", lambda n, k=k: n.values.__setitem__(k, ast.Constant(isinstance(n.op, ast.And)))))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        out.append(("not left out", lambda n: (setattr(n, "op", ast.Not()), setattr(n, "operand", ast.UnaryOp(ast.Not(), n.operand)))))
    if isinstance(node, ast.Constant) and type(node.value) is int:
        for d in (1, -1):
            out.append((f"{node.value} -> {node.value + d}", lambda n, d=d: setattr(n, "value", n.value + d)))
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        out.append((f"{node.value} -> {not node.value}", lambda n: setattr(n, "value", not n.value)))
    if isinstance(node, (ast.If, ast.IfExp)):
        for v in (True, False):
            out.append((f"condition always {v}", lambda n, v=v: setattr(n, "test", ast.Constant(v))))
    for field in ("body", "orelse"):
        block = getattr(node, field, None)
        if isinstance(block, list) and not isinstance(node, (ast.Module, ast.ClassDef)):
            for k, st in enumerate(block):
                if isinstance(st, (ast.Assign, ast.AugAssign, ast.Expr)) and not (
                        isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant)):
                    out.append((f"left out: {ast.unparse(st)[:60]}", lambda n, f=field, k=k: getattr(n, f).__setitem__(k, ast.Pass())))
                if k + 1 < len(block) and not isinstance(block[k + 1], ast.Return) and not (
                        isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant)) and order_matters(st, block[k + 1]):
                    out.append((f"swapped with the next: {ast.unparse(st)[:50]}", lambda n, f=field, k=k: getattr(n, f).__setitem__(
                        slice(k, k + 2), [getattr(n, f)[k + 1], getattr(n, f)[k]])))
    return out


def mutants():
    tree = ast.parse(SOURCE)
    nodes = [n for n in ast.walk(tree)]
    for at, node in enumerate(nodes):
        for which, (what, _) in enumerate(changes(node)):
            yield at, which, getattr(node, "lineno", 0), what


def build(at, which):
    tree = copy.deepcopy(ast.parse(SOURCE))
    node = list(ast.walk(tree))[at]
    changes(node)[which][1](node)
    m = types.ModuleType("mutant")
    exec(compile(ast.fix_missing_locations(tree), "mutant", "exec"), m.__dict__)
    return m, ast.unparse(tree)


def judge(job):
    import signal
    import spec_bench
    import spec_dry_run
    import test_spec_only_chip  # noqa: F401
    at, which, line, what = job
    try:
        m, text = build(at, which)
    except Exception:  # noqa: BLE001  the module itself does not load
        return (*job, "no program")
    if text == ast.unparse(ast.parse(SOURCE)):
        return (*job, "same text")

    def late(*_):
        raise TimeoutError
    signal.signal(signal.SIGALRM, late)
    cases = [fn for fn in spec_bench.CASES if "random_programs" not in fn.__name__]
    cases.sort(key=lambda fn: SIZES.get(fn.__name__, 0))            # the short ones first
    last = [fn for fn in spec_bench.CASES if "random_programs" in fn.__name__]
    for fn in cases + last:
        try:
            signal.alarm(20)
            spec_dry_run.run_one(fn, spec_dry_run.power_up(chip=m.Chip()))
        except Exception as e:  # noqa: BLE001
            return (*job, ("random" if fn in last else fn.__name__) + f"  [{type(e).__name__}: {str(e)[:90]}]")
        finally:
            signal.alarm(0)
    return (*job, "NOT CAUGHT")


if __name__ == "__main__":
    jobs = list(mutants())
    if len(sys.argv) > 2:
        jobs = [j for j in jobs if any(a in j[3] or a == str(j[2]) for a in sys.argv[2:])]
    print(len(jobs), "faults", flush=True)
    t, lines = time.time(), []
    with mp.Pool(int(sys.argv[1]) if len(sys.argv) > 1 else os.cpu_count()) as pool:
        for at, which, line, what, verdict in pool.imap_unordered(judge, jobs, chunksize=1):
            lines.append((line, what, verdict))
            if "NOT" in verdict or len(lines) % 50 == 0:
                print(f"{len(lines)} {time.time() - t:.0f} s  {line}: {what}: {verdict}", flush=True)
    lines.sort()
    src = SOURCE.split("\n")
    with open("mutants.txt" if len(sys.argv) < 3 else "mutants_some.txt", "w") as f:
        for line, what, verdict in lines:
            f.write(f"{line:4} {what:75} {verdict}   | {src[line - 1].strip()[:80]}\n")
    n = len(lines)
    dead = [v for *_, v in lines if v in ("no program", "same text")]
    print(f"{n - len(dead)} faults, {sum('NOT' in v for *_, v in lines)} not caught, "
          f"{sum(v.startswith('random') for *_, v in lines)} by the random test only, {time.time() - t:.0f} s")
