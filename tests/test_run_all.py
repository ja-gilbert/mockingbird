"""test/run_all.py: does it run every test file, and is a suite without a good
result ever taken for one that passed? Written by Claude; see docs/ai-use.md."""
import importlib.util
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_all", REPO / "test" / "run_all.py")
run_all = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_all)

# Stands in for test/Makefile. Its simulator copies the results it is to give, and fails if it is told to.
MAKEFILE = """\
ifeq ($(UNIT),new)
COCOTB_TEST_MODULES = test_b
else
COCOTB_TEST_MODULES = test,test_b
endif
all:
\t@test ! -f $(COCOTB_TEST_MODULES).xml || cp $(COCOTB_TEST_MODULES).xml $(COCOTB_RESULTS_FILE)
\t@test ! -f $(COCOTB_TEST_MODULES).error
"""
RESULTS = '<testsuites><testsuite><testcase name="one" /><testcase name="two">{}</testcase></testsuite></testsuites>'


@pytest.fixture
def repo(tmp_path):
    """A repository with two Python tests in one file and two benches of two tests each."""
    for folder in ("test", "tests"):
        (tmp_path / folder).mkdir()
    shutil.copy(REPO / "test" / "run_all.py", tmp_path / "test")
    (tmp_path / "test" / "Makefile").write_text(MAKEFILE)
    (tmp_path / "test" / "test.xml").write_text(RESULTS.format(""))
    (tmp_path / "test" / "test_b.xml").write_text(RESULTS.format("<skipped />"))
    (tmp_path / "tests" / "test_a.py").write_text("def test_one(): pass\ndef test_two(): pass\n")
    return tmp_path


def start(repo, group):
    """-> (exit code, the group's line in the table at the end, everything that was printed)"""
    done = subprocess.run([sys.executable, repo / "test" / "run_all.py", group, "--logs", repo / "logs"], capture_output=True, text=True)
    table = re.search(rf"^{group} +(\d+) +(\d+) +(\d+)$", done.stdout, re.M)
    return done.returncode, tuple(map(int, table.groups())), done.stdout


def test_every_test_file_is_in_a_suite():
    assert set(run_all.SLOW) < set(run_all.suites())
    commands = " ".join(run_all.suites().values())
    python = {path.relative_to(REPO).as_posix() for path in (REPO / "tests").rglob("*.py") if re.fullmatch("test_.*|.*_test", path.stem)}
    assert set(re.findall(r"tests/\w+\.py", commands)) == python
    lists = dict(re.findall(r"\(\$\(UNIT\),(\w+)\)\n(?:.*\n)*?COCOTB_TEST_MODULES = (.*)", (REPO / "test" / "Makefile").read_text()))
    assert set(re.findall(r"UNIT=(\w+)", commands)) == set(lists)
    benches = {module for modules in lists.values() for module in modules.split(",")} | set(re.findall(r"COCOTB_TEST_MODULES=(\w+)", commands))
    assert benches == {path.stem for path in (REPO / "test").glob("test*.py")}


def test_all_good(repo):
    assert start(repo, "chip")[:2] == (0, (3, 0, 1))
    assert start(repo, "python")[:2] == (0, (2, 0, 0))
    assert start(repo, "units")[:2] == (0, (1, 0, 1))      # make UNIT=new: the script has no list of the units


@pytest.mark.parametrize("results", [
    RESULTS.format("<failure />"),
    RESULTS.format("<error />"),
    RESULTS.format("")[:60],                      # cut short
    "<testsuites><testsuite /></testsuites>",     # no test was run
    None,                                         # the simulator crashed, or nothing was compiled
])
def test_a_bench_without_a_good_result(repo, results):
    start(repo, "chip")                           # leaves good results behind, which are not to be taken for new ones
    (repo / "test" / "test_b.xml").unlink()
    if results:
        (repo / "test" / "test_b.xml").write_text(results)
    code, (passed, failed, _), text = start(repo, "chip")
    assert (code, failed) == (1, 1) and passed >= 2
    assert re.search(r"^FAIL chip test_b: .*\n    cd test && make COCOTB_TEST_MODULES=test_b$", text, re.M)


def test_a_bench_that_ends_with_an_error(repo):
    (repo / "test" / "test_b.error").touch()
    assert start(repo, "chip")[:2] == (1, (3, 1, 1))


def test_a_bench_that_hangs(repo, monkeypatch):
    (repo / "test" / "Makefile").write_text("all:\n\t@sleep 100 & echo $$! > simulator; wait\n")
    monkeypatch.setattr(run_all, "TEST", repo / "test")
    count, failed, *_ = run_all.run("chip test", "make", repo, minutes=0.1)
    assert (count["passed"], failed) == (0, ["stopped after 0.1 minutes"])
    simulator = (repo / "test" / "simulator").read_text().strip()
    for _ in range(100):                          # a killed process needs a moment
        if subprocess.run(["ps", "-o", "stat=", "-p", simulator], capture_output=True, text=True).stdout.strip() in ("", "Z"):
            return
        time.sleep(0.1)
    pytest.fail("the simulator goes on")


@pytest.mark.parametrize("text", ["def test_one(): assert 0", "import nothing_of_this_name", "def helper(): pass"])
def test_a_python_file_without_a_good_result(repo, text):
    (repo / "tests" / "test_b.py").write_text(text)
    code, counts, text = start(repo, "python")
    assert (code, counts) == (1, (2, 1, 0))
    assert re.search(r"^FAIL python test_b: .*\n    python -m pytest -q tests/test_b.py$", text, re.M)
