#!/usr/bin/env python3
"""What a commit by Claude may not do quietly. Written by Claude.

    python .github/scope.py [base]        base: origin/main

Looks at the commits between base and HEAD that have Claude's address as author,
as committer or in the message, and at every commit if the branch has the name
of a Claude session's branch, because on the owner's laptop Claude commits under
the owner's name. It fails if one of them
  - touches src/, fpga/ or info.yaml, which Claude never does, or
  - does anything that is not free, and the commit message has no line
    "Changes a check: <why>".
Free are
  - programs, READMEs, and docs other than the spec,
  - new tests, new decoders in mockingbird/, new lists of wrong versions,
  - new test functions in a test file, and new names at the end of a list of
    test modules in test/Makefile.
The line speaks for its whole commit; the report names every file it is used
for. Of a merge, only what differs from git's own merge counts.
tests/test_scope.py has the cases.

What it does not see: new tests run in one process with the old ones, so code
that means to spoil those can. Only an assignment into a module is noticed.
"""
import ast
import os
import re
import subprocess
import sys

CLAUDE = "noreply@anthropic.com"
SESSIONS = ("claude/", "worktree-")  # how the branches of its sessions begin; the second on the laptop
NEVER = ("src/", "fpga/", "info.yaml")
FREE = r"programs/\w+\.s|([\w.-]+/)*README\.md|docs/(?!isa-)[\w./-]+\.(md|png|svg)"
NEW = r"tests?/test_\w+\.py|mockingbird/[a-z]\w*\.py|verification/wrong-programs/passes/\w+\.txt"
TESTS = r"tests?/test\w*\.py"
LIST = "COCOTB_TEST_MODULES = "
PLAIN = "100644"  # git's mode of a file that is no link, no command and no other repository


def git(*args, ok=(0,)):
    run = subprocess.run(["git", *args], capture_output=True)
    if run.returncode not in ok:
        sys.exit(f"FAIL git {' '.join(args)}: {run.stderr.decode()}")
    return run.stdout.decode()


def tree(commit):
    """All files of a commit: path -> (mode, id of the content)."""
    entries = [entry.split("\t", 1) for entry in git("ls-tree", "-r", "-z", commit).split("\0") if entry]
    return {path: tuple(about.split()[::2]) for about, path in entries}


def before(commit):
    """What a commit started from: its parent, or for a merge what git makes of the two by itself."""
    parents = git("show", "-s", "--format=%P", commit).split()
    if len(parents) == 1:
        return parents[0]
    return git("merge-tree", "--write-tree", *parents, ok=(0, 1)).split("\n")[0]  # 1: with conflicts in it


def is_test(node):
    """A test function with only marks on it. A fixture or setup_module would act on the other tests."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    marks = [ast.unparse(mark) for mark in node.decorator_list]
    named = node.name.startswith("test_") or any(mark.startswith("cocotb.test") for mark in marks)
    return named and all(mark.startswith(("pytest.mark.", "cocotb.")) for mark in marks)


def reaches_into(module, code):
    """The imported module that this code of a new test assigns into, or None."""
    imports = [n for n in ast.walk(module) if isinstance(n, (ast.Import, ast.ImportFrom))]
    imported = {(name.asname or name.name).split(".")[0] for n in imports for name in n.names}
    for n in [n for part in code for n in ast.walk(part)]:
        if isinstance(n, (ast.Attribute, ast.Subscript)) and not isinstance(n.ctx, ast.Load):
            while isinstance(n, (ast.Attribute, ast.Subscript)):
                n = n.value
            if isinstance(n, ast.Name) and n.id in imported:
                return n.id
    return None


def not_free_in_python(old, new):
    """The same for a test file, or for a new module, where old is empty."""
    try:
        was, now = ast.parse(old.encode()), ast.parse(new.encode())
    except SyntaxError:
        return "a version that Python cannot read"
    words = set(re.findall(r"\w+", old))
    added = [n for n in now.body if not old or is_test(n) and n.name not in words]
    if [ast.dump(n) for n in was.body] != [ast.dump(n) for n in now.body if n not in added]:
        return "more than new test functions"
    module = reaches_into(now, added)
    return module and f"assigns to something in {module}, which other tests use too"


def not_free(path, was, now):
    """What about a change needs a reason, or None. was and now are (mode, id of the content), or None."""
    if now is None:
        return was and "deleted"
    if now[0] != (was[0] if was else PLAIN):
        return "not a plain file, or its mode changed"
    if re.fullmatch(FREE, path):
        return None
    if path != "test/Makefile" and not re.fullmatch(TESTS if was else NEW, path):
        return "changed" if was else "a new file of a kind that can decide what the tests do"
    old, new = (git("cat-file", "blob", file[1]) if file else "" for file in (was, now))
    if path.endswith(".py"):
        return not_free_in_python(old, new)
    if path == "test/Makefile":
        old, new = old.split("\n"), new.split("\n")
        longer = [a.startswith(LIST) and re.fullmatch(re.escape(a) + r"(,\w+)+", b) for a, b in zip(old, new) if a != b]
        return None if len(old) == len(new) and all(longer) else "more than new names at the end of a list"
    return None


def main():
    base = git("merge-base", sys.argv[1] if len(sys.argv) > 1 else "origin/main", "HEAD").strip()
    branch = os.environ.get("GITHUB_HEAD_REF") or git("rev-parse", "--abbrev-ref", "HEAD").strip()
    if branch == "HEAD":
        sys.exit("FAIL no branch is checked out: give its name in GITHUB_HEAD_REF")
    on_base, looked, bad, told = tree(base), 0, [], []
    for c in git("rev-list", "--reverse", f"{base}..HEAD").split():
        about = git("show", "-s", "--format=%ae %ce%n%B", c)
        if CLAUDE not in about.lower() and not branch.lower().startswith(SESSIONS):
            continue
        looked += 1
        why = re.search(r"^Changes a check: *(\S.*)$", about, re.M)
        old, new = tree(before(c)), tree(c)
        for path in sorted(p for p in old.keys() | new.keys() if old.get(p) != new.get(p)):
            was = on_base.get(path) and old.get(path, on_base[path])  # what is not on base yet is new
            if path.startswith(NEVER):
                bad.append(f"{c[:7]} {path}: Claude never changes this")
            elif (what := not_free(path, was, new.get(path))) and why:
                told.append((path, f"{c[:7]} {path}: {what}. Reason given: {why.group(1)}"))
            elif what:
                bad.append(f"{c[:7]} {path}: {what}")
    print(f"{looked} commit(s) looked at since {base[:7]}")
    for path, line in told:  # on GitHub as a warning beside the file, so that it is not overlooked
        print(f"::warning file={path},title=Changes a check::{line}" if "GITHUB_ACTIONS" in os.environ else f"changes a check: {line}")
    for line in bad:
        print("FAIL", line)
    if bad:
        print('What is not free needs a line "Changes a check: <why>" in the commit message.')
    else:
        print("ok: src/, fpga/ and info.yaml not touched, no check changed without a reason")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
