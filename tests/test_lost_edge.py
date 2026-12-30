"""Holds the numbers behind the table "what one lost clock edge costs" in note
9 of docs/flexibility-probe.md. Written by Claude; see docs/ai-use.md.

verification/ps2-lost-edge/lost_edge.py makes up lines of a PS/2 keyboard and
a mouse, takes one falling edge of CLK out of each and counts what the
receiver with the parity check loses and pushes wrong: as it was until 12-28,
with the change for the inhibit alone, and as it is. Its header has the
rules. results.txt there is its run of 1,100 lines, which the probe quotes,
and short.txt a run of 44 lines. This test makes the short run again and
compares, so a change to the receiver or to the model that moves a number
shows here: make both files again, as the header of the script says, and
correct the table.

Run alone:   python -m pytest tests/test_lost_edge.py -q
"""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "verification" / "ps2-lost-edge"


def script():
    spec = importlib.util.spec_from_file_location("lost_edge", HERE / "lost_edge.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_short_run_is_what_the_file_has():
    made, kept = script().report(44), (HERE / "short.txt").read_text()
    assert made == kept, "verification/ps2-lost-edge/short.txt is not what the script makes now: see the header of this file"


def test_the_long_run_is_of_the_same_script():
    """The long run is not made again here, it takes minutes. Its lines have
    to be those of the short run but for the numbers, and its first line the
    1,100 lines that the probe names."""
    def shape(text):
        return re.sub(r"\d+(\.\d+)?", "N", re.sub(r" +", " ", text))

    long, short = (HERE / "results.txt").read_text(), (HERE / "short.txt").read_text()
    assert long.startswith("One lost clock edge in each of 1100 lines of 30 frames")
    assert shape(long) == shape(short)


def test_the_table_of_the_probe_has_the_numbers_of_the_long_run():
    """Every number of the table's two columns with the changed program, and
    of the paragraph on a PC after it, as results.txt has it."""
    rows = {}
    for line in (HERE / "results.txt").read_text().splitlines():
        if ":" in line and not line.startswith(("One lost", "With a PC")):
            kind, version = re.match(r"(typed letters|one key held|a mouse) +(.*?) +frames lost", line).groups()
            lost, middle, _, wrong, _, some, away = re.findall(r"\d+(?:\.\d+)?", line.split("frames lost")[1])
            rows[kind, version] = dict(lost=lost, middle=middle, wrong=wrong, some=some, away=away)
        elif line.startswith(("the inhibit alone", "with the wait")):
            rows.setdefault("pc", []).append(re.findall(r"(\d+) %", line))
    probe = re.sub(r"\s+", " ", (ROOT / "docs" / "flexibility-probe.md").read_text())
    alone, wait = "the inhibit alone", "with the wait"
    for said in (
            "| Typed letters | silent to the end of the line | {a[lost]} frames lost and {a[wrong]} wrong bytes on average; in {a[away]} % of the"
            " lines not back when the line ends | {w[lost]} frames lost, a wrong byte in {w[some]} % of the lines |".format(
                a=rows["typed letters", alone], w=rows["typed letters", wait]),
            "| One key held | silent to the end of the line | not back while it repeats, wrong bytes in {a[some]} % of the lines |"
            " back after 2 frames; in {w[away]} % of the lines not while it repeats, with wrong bytes |".format(
                a=rows["one key held", alone], w=rows["one key held", wait]),
            "| A mouse, three bytes at a time | silent to the end of the line | {a[lost]} frames lost and {a[wrong]} wrong bytes on average; in"
            " {a[away]} % of the lines not back when the line ends | {w[lost]} frames lost, a wrong byte in {w[some]} % of the lines |".format(
                a=rows["a mouse", alone], w=rows["a mouse", wait]),
            "it dropped {0} %, pushed {1} % right and {2} % as a wrong byte. With the start bit's edge".format(*rows["pc"][0]),
            "it dropped {0} %, pushed {1} % right and {2} % as a wrong byte, and in {3} % more than that one frame went wrong.".format(*rows["pc"][2])):
        assert said in probe, f"the probe does not say: {said}"
    assert rows["pc"][0] == rows["pc"][1] and rows["pc"][2] == rows["pc"][3], "with a PC the wait changes nothing, the probe says"
    for kind in ("typed letters", "one key held", "a mouse"):
        before = rows[kind, "until 12-28"]
        assert (before["wrong"], before["away"]) == ("0.0", "100"), "the probe says: silent to the end of the line"
    assert (rows["one key held", alone]["away"], rows["one key held", wait]["middle"]) == ("100", "2.0"), "one key held, as the probe has it"
