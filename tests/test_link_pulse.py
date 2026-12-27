"""Checks for programs/link_pulse.s, the 10BASE-T link pulse. The program
and this test were written by Claude (docs/ai-use.md). The limits are IEEE
802.3 clause 14 as commonly quoted: a link test pulse about 100 ns wide,
16 ms +- 8 ms apart. The standard itself was not read.

Run alone:   python -m pytest tests/test_link_pulse.py -q
"""
from bench import Run, source
from mockingbird import asm, model

SOURCE = source("link_pulse")
MS = 50_000                     # clocks


def test_the_file():
    p = asm.assemble(SOURCE)
    assert p.pins == {"TP": 0} and p.cfg["CLKDIV"] == 1 and len(p.words) == 8
    assert "Written by Claude; see docs/ai-use.md" in SOURCE


def test_the_pulse_and_its_period():
    """Three pulses: each high for 5 clocks, 100 ns, and 803,020 clocks from
    one to the next, 16.06 ms, inside 8 to 24 ms. No other pad moves and no
    pin is read."""
    r = Run(SOURCE).clock(2 * 803_020 + 200)
    runs = model.runs(r.out(0))
    assert runs[:6] == [(0, 4), (1, 5), (0, 803_015), (1, 5), (0, 803_015), (1, 5)], runs[:7]
    assert 8 * MS <= 803_020 <= 24 * MS
    assert not r.moved((0,)) and not r.used()
