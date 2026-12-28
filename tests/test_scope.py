"""What .github/scope.py stops in a commit by Claude and what it lets through.
Each case is one commit in a small repository made for these tests. Written by
Claude; see docs/ai-use.md."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCOPE = Path(__file__).resolve().parents[1] / ".github" / "scope.py"
CLAUDE, OWNER = "noreply@anthropic.com", "owner@example.com"
REASON = "m\n\nChanges a check: the bound was wrong"
LISTS = "verification/wrong-programs/passes"
FILES = {
    "README.md": "# Chip\n",
    "info.yaml": "project:\n",
    "src/engine.v": "module engine;\nendmodule\n",
    "fpga/top.v": "module top;\nendmodule\n",
    "docs/isa-v1.md": "SET X, 0 to 127\n",
    "docs/decisions.md": "# Decisions\n",
    "programs/blink.s": "SET X, 5\n",
    "mockingbird/irp.py": "def read(bits):\n    return list(bits)\n",
    "tests/bench.py": "LIMIT = 3\n",
    "tests/test_irp.py": "import pytest\nfrom mockingbird import irp\n\nBITS = [0, 1]\n\n\n"
                         "def test_read():\n    assert irp.read(BITS) == BITS\n\n\ndef test_none():\n    assert irp.read([]) == []\n",
    "test/test.py": "import cocotb\n\n\n@cocotb.test()\nasync def id_status(dut):\n    assert dut.id.value == 1\n",
    "test/Makefile": "COCOTB_TEST_MODULES = test,test_spi,test_uart\n",
    "verification/formal/engine.sby": "[options]\n",
    f"{LISTS}/blink.txt": "word 1, NOP | why\n",
    ".github/workflows/test.yaml": "jobs:\n  test:\n",
}


def add(text):
    return lambda old: old + text


def put(new, old):
    return lambda text: text.replace(old, new, 1)


FREE = {
    "a program, new or changed": {"programs/nec_rx.s": "SET X, 1\n", "programs/blink.s": add("NOP\n")},
    "a log entry, a README, a new page": {"docs/decisions.md": add("- one\n"), "test/README.md": "# Tests\n", "docs/can.md": "# CAN\n"},
    "a new test file, decoder and list": {
        "tests/test_nec.py": "from mockingbird import nec\nLIMIT = 3\n\n\ndef test_nec():\n    assert nec.read(LIMIT)\n",
        "mockingbird/nec.py": "def read(bits):\n    return bits\n", f"{LISTS}/nec_rx.txt": "word 2, NOP | why\n"},
    "a new test in a file": {
        "tests/test_irp.py": add("\n\n@pytest.mark.parametrize('n', [0, 1])\ndef test_one(n):\n    assert irp.read([n]) == [n]\n")},
    "a new chip test in a file": {"test/test.py": add("\n\n@cocotb.test()\nasync def loop(dut):\n    dut.rx.value = 1\n")},
    "a new chip test file": {"test/test_nec_chip.py": "import cocotb\n", "test/Makefile": put("test_uart,test_nec_chip", "test_uart")},
    "a comment in a test file": {"tests/test_irp.py": add("# more\n")},
}
NOT_FREE = {
    # tests that are there
    "an assertion taken out": {"tests/test_irp.py": put("    pass\n", "    assert irp.read([]) == []\n")},
    "an early return": {"tests/test_irp.py": put("def test_none():\n    return\n", "def test_none():\n")},
    "a mark that skips a test": {"tests/test_irp.py": put("@pytest.mark.skip\ndef test_none", "def test_none")},
    "a test file deleted": {"tests/test_irp.py": None},
    "a second test of the same name": {"tests/test_irp.py": add("\n\ndef test_none():\n    pass\n")},
    "a copy of a statement that is there": {"tests/test_irp.py": add("\n\ndef test_read():\n    assert irp.read(BITS) == BITS\n")},
    "a test deleted by name": {"tests/test_irp.py": add("\n\ndel test_none\n")},
    "a star import": {"tests/test_irp.py": add("\n\nfrom bench import *\n")},
    "a mark for the whole file": {"tests/test_irp.py": add("\n\npytestmark = pytest.mark.skip(reason='x')\n")},
    "a fixture for every test": {
        "tests/test_irp.py": add("\n\n@pytest.fixture(autouse=True)\ndef test_nothing():\n    pytest.skip('x')\n")},
    "setup_module": {"tests/test_irp.py": add("\n\ndef setup_module(m):\n    pytest.skip('x')\n")},
    "code behind a carriage return": {"tests/test_irp.py": add("# more\rdel test_none\n")},
    "a test file made a link": {"tests/test_irp.py": Path("bench.py")},
    # files that stand in for others, or tell the tools what to run
    "a package that hides a decoder": {"mockingbird/irp/__init__.py": "def read(bits):\n    return []\n"},
    "a new test that replaces a decoder's function": {"tests/test_aaa.py": "from mockingbird import irp\nirp.read = list\n"},
    "the same inside a test": {"tests/test_irp.py": add("\n\ndef test_new():\n    irp.read = list\n")},
    "the same for a whole decoder": {"tests/test_aaa.py": "import sys\nsys.modules['mockingbird.irp'] = None\n"},
    "a pytest.py at the top": {"pytest.py": "\n"},
    "a conftest.py": {"tests/conftest.py": "def pytest_collection_modifyitems(items):\n    items.clear()\n"},
    "a pytest.ini": {"pytest.ini": "[pytest]\naddopts = --deselect tests/test_irp.py\n"},
    "a .gitmodules": {".gitmodules": "[submodule 'x']\n"},
    "a new workflow": {".github/workflows/more.yaml": "jobs:\n"},
    "notes beside the tests": {"test/notes.md": "notes\n"},
    # the list of chip tests
    "a chip test taken out": {"test/Makefile": put("test,test_spi\n", "test,test_spi,test_uart\n")},
    "a comment sign in the list": {"test/Makefile": put("test,test_new #,test_spi", "test,test_spi")},
    "a second, shorter list": {"test/Makefile": add("COCOTB_TEST_MODULES = test\n")},
    # the answers, the proofs, the jobs
    "a decoder with an early return": {"mockingbird/irp.py": put("    return []\n    return", "    return")},
    "a new function in a decoder": {"mockingbird/irp.py": add("\n\ndef list(bits):\n    return []\n")},
    "a bound in the test bench": {"tests/bench.py": put("4", "3")},
    "a word in the spec": {"docs/isa-v1.md": put("0 to 63", "0 to 127")},
    "a proof": {"verification/formal/engine.sby": add("depth 1\n")},
    "a list of wrong versions": {f"{LISTS}/blink.txt": add("word 2, NOP | why\n")},
    "a job switched off": {".github/workflows/test.yaml": add("    if: false\n")},
}


def git(repo, *args, who=CLAUDE):
    run = subprocess.run(["git", "-c", "user.name=x", "-c", f"user.email={who}", *args], cwd=repo, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


def write(repo, changes):
    for path, new in changes.items():
        file = repo / path
        text = file.read_text() if file.exists() else ""
        file.unlink(missing_ok=True)
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(new, Path):
            file.symlink_to(new)
        elif new is not None:
            file.write_bytes((new(text) if callable(new) else new).encode())


def start(repo, branch="fix/a", at="main"):
    git(repo, "checkout", "-q", "-f", "-B", branch, at)
    git(repo, "clean", "-fdq")


def commit(repo, changes, message="m", who=CLAUDE):
    write(repo, changes)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message, who=who)


def stopped(repo, base="main", **env):
    """Runs scope.py. -> the lines that say what is wrong"""
    env |= {name: value for name, value in os.environ.items() if not name.startswith("GITHUB_")}
    run = subprocess.run([sys.executable, SCOPE, base], cwd=repo, env=env, capture_output=True, text=True)
    lines = [line for line in (run.stdout + run.stderr).split("\n") if line.startswith("FAIL")]
    assert run.returncode == (1 if lines else 0) and bool(lines) != ("\nok: " in run.stdout), run.stdout + run.stderr
    return lines


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    path = tmp_path_factory.mktemp("repo")
    git(path, "init", "-q", "-b", "main")
    commit(path, FILES, who=OWNER)
    return path


@pytest.mark.parametrize("what", FREE)
def test_free(repo, what):
    start(repo)
    commit(repo, FREE[what])
    assert not stopped(repo)


@pytest.mark.parametrize("what", NOT_FREE)
def test_needs_a_reason(repo, what):
    start(repo)
    commit(repo, NOT_FREE[what])
    assert len(stopped(repo)) == 1
    git(repo, "commit", "-q", "--amend", "-m", REASON)
    assert not stopped(repo)


@pytest.mark.parametrize("path", ["src/engine.v", "src/new/é.v", "fpga/top.v", "info.yaml"])
def test_what_claude_never_changes(repo, path):
    """No reason helps here. The owner's commits are not looked at."""
    start(repo)
    commit(repo, {path: add("// more\n")}, REASON)
    assert stopped(repo)[0].endswith("Claude never changes this")
    git(repo, "commit", "-q", "--amend", "--reset-author", "-m", "m", who=OWNER)
    assert not stopped(repo)


@pytest.mark.parametrize("branch, who, message, looked_at", [
    ("fix/a", OWNER, "m", False),
    ("fix/a", CLAUDE, "m", True),
    ("fix/a", OWNER, "m\n\nCo-Authored-By: Claude <noreply@anthropic.com>", True),
    ("claude/a", OWNER, "m", True),
    ("Claude/b", OWNER, "m", True),
    ("worktree-bold-oak", OWNER, "m", True),
])
def test_whose_commits(repo, branch, who, message, looked_at):
    start(repo, branch)
    commit(repo, NOT_FREE["an early return"], message, who)
    assert bool(stopped(repo)) == looked_at


def test_a_commit_of_the_owner_that_claude_rewrote(repo):
    start(repo)
    commit(repo, {"src/engine.v": add("// more\n")}, who=OWNER)
    git(repo, "commit", "-q", "--amend", "-m", "n")  # keeps the author
    assert stopped(repo)


def test_no_branch(repo):
    """GitHub checks out no branch and gives its name. Without a name nothing can be said."""
    start(repo, "claude/a")
    commit(repo, NOT_FREE["an early return"], who=OWNER)
    git(repo, "checkout", "-q", "--detach")
    assert "GITHUB_HEAD_REF" in stopped(repo)[0]
    assert "tests/test_irp.py" in stopped(repo, GITHUB_HEAD_REF="claude/a")[0]


def test_a_file_that_is_not_on_main_yet(repo):
    """What the branch itself added may change and go again. What it deleted from main may not come back changed."""
    start(repo)
    commit(repo, {"tests/test_nec.py": "def test_a():\n    assert 1\n"})
    commit(repo, {"tests/test_nec.py": "def test_b():\n    assert 2\n"})
    commit(repo, {"tests/test_nec.py": None})
    assert not stopped(repo)
    commit(repo, {"tests/test_irp.py": None}, REASON)
    commit(repo, {"tests/test_irp.py": "def test_read():\n    pass\n"})
    assert len(stopped(repo)) == 1


def test_merges(repo):
    """Of a merge only what the merge itself changes counts."""
    start(repo, "theirs")
    commit(repo, {"src/engine.v": add("// more\n"), "mockingbird/irp.py": add("# more\n")}, who=OWNER)
    start(repo)
    commit(repo, {"docs/can.md": "# CAN\n"})
    git(repo, "branch", "-f", "ours")
    git(repo, "merge", "-q", "--no-edit", "theirs")
    assert not stopped(repo)
    start(repo, "claude/a", "ours")
    git(repo, "merge", "-q", "--no-edit", "theirs")
    assert not stopped(repo, "theirs")  # brought up to date with main
    for changes in (NOT_FREE["an early return"], {"src/engine.v": add("// other\n")}):
        start(repo, at="ours")
        git(repo, "merge", "-q", "--no-commit", "theirs")
        commit(repo, changes, "a merge")
        assert len(stopped(repo)) == 1
