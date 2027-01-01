"""The job `programs` of .github/workflows/programs.yaml runs in parts: does its
last job, the one whose name the rule for main asks for, fail whenever a part
failed or did not run? Written by Claude; see docs/ai-use.md.

GitHub counts a skipped job as passed, and a job made of parts reports under
other names, "part (name)". So the last job has to run always and to look at
the two before it. Its step is a few lines of shell, which this file takes out
of the workflow and runs on every result that GitHub can hand it. What GitHub
itself does with the file, only a pull request shows."""
import itertools
import re
import subprocess
from pathlib import Path

import pytest

TEXT = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "programs.yaml").read_text()
JOBS = dict(re.findall(r"^  (\w+):\n((?:    .*\n|\n)+)", TEXT.split("\njobs:\n")[1], re.M))
RESULTS = ("success", "failure", "cancelled", "skipped")
LISTS = ("[]", '["one"]', '["one", "two"]', "", "null", "[", "one")


def last_step(result_of_list, result_of_part, programs):
    """The exit code of the last job's step, run as GitHub runs it: bash -e."""
    script = re.search(r"^        run: \|\n((?:          .*\n)+)", JOBS["programs"], re.M)[1]
    env = {"PATH": "/usr/bin:/bin", "LIST": result_of_list, "PART": result_of_part, "PROGRAMS": programs}
    return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True).returncode


def test_the_three_jobs():
    """The names, and that the last one waits for both others and runs whatever they did."""
    assert list(JOBS) == ["list", "part", "programs"]
    assert "    needs: [list, part]\n    if: always()\n" in JOBS["programs"]
    assert "      fail-fast: false\n" in JOBS["part"] and "    needs: list\n" in JOBS["part"]
    # what the step reads is what the two jobs before it gave
    for line in ("LIST: ${{ needs.list.result }}", "PART: ${{ needs.part.result }}", "PROGRAMS: ${{ needs.list.outputs.programs }}"):
        assert line in JOBS["programs"], line
    assert "programs: ${{ steps.list.outputs.programs }}" in JOBS["list"]
    assert not re.search(r"^    (if|continue-on-error):", JOBS["list"], re.M)
    assert not re.search(r"continue-on-error|\|\| *true", TEXT)


def test_it_passes_in_two_cases_only():
    """No program and no part, or programs and every part passed."""
    passed = [case for case in itertools.product(RESULTS, RESULTS, LISTS) if last_step(*case) == 0]
    assert passed == [("success", "success", '["one"]'), ("success", "success", '["one", "two"]'), ("success", "skipped", "[]")]


@pytest.mark.parametrize("case", [
    ("success", "failure", '["one", "two"]'),      # a part failed
    ("success", "cancelled", '["one"]'),            # a part was stopped, by hand or by its time limit
    ("success", "skipped", '["one"]'),              # there were programs, and no part ran
    ("failure", "skipped", ""),                     # the list was not made
    ("success", "success", "[]"),                   # parts without a list of programs
    ("success", "failure", ""),                     # the list came out empty, and GitHub could make no parts of it
])
def test_it_fails(case):
    assert last_step(*case) != 0
