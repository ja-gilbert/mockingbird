"""Model tests for programs/wiegand_tx.s, the two data lines of a card
reader. Written by Claude, like the program; see docs/ai-use.md.

The pulses on D0 and D1 are read back by mockingbird/wiegand.py and
counted in ticks, with a tick of 4 clocks. Where sigrok-cli is installed,
its wiegand decoder reads a 26-bit frame at the program's own CLKDIV
1250.

What is not here: no access controller has been on the lines. The chip
test is test/test_wiegand_dali_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, readback, source
from mockingbird import asm, isa, model, wiegand

SOURCE = source("wiegand_tx")
D0, D1 = 8, 9
DIV = 4
BIT = 80 * DIV
SIGROK = shutil.which("sigrok-cli")
CARD = wiegand.frame26(123, 45678)


def sent(bits, clocks=None, div=DIV, **kw):
    r = Run(SOURCE, CLKDIV=div, **kw)
    r.send(*wiegand.fifo(bits)).clock(clocks or (len(bits) + 2) * 80 * div + 600, device=readback([D0, D1]))
    return r


def wires(r, start=0):
    """The two lines as a controller with pull-ups sees them: high while
    a pad does not drive."""
    return [[level if drives else 1 for level, drives in zip(r.out(pad)[start:], r.oe(pad)[start:])] for pad in (D0, D1)]


# ---- the helper, by hand

def test_the_frame_by_hand():
    """Facility 1, card 1. The 24 data bits are 00000001 and
    0000000000000001. The first twelve hold one 1, so the even parity bit
    in front is 1. The last twelve hold one 1, so the odd parity bit at
    the end is 0. For the program: 25, and four bytes with the last six
    bits filled up."""
    assert wiegand.frame26(1, 1) == "1" + "00000001" + "0000000000000001" + "0"
    assert wiegand.fifo(wiegand.frame26(1, 1)) == [25, 0b10000000, 0b10000000, 0b00000000, 0b10000000]
    assert wiegand.parse26(wiegand.frame26(1, 1)) == (1, 1, True)
    assert wiegand.parse26("0" + wiegand.frame26(1, 1)[1:])[2] is False
    assert wiegand.parse26(wiegand.frame26(1, 1)[:25] + "1")[2] is False


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 25
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 0, "JMPPIN": 8, "CLKDIV": 1250}


def test_a_card():
    """26 bits: 26 pulses, each 3 ticks low, on D0 for a 0 and on D1 for
    a 1, never both lines low at once; two pulses begin 77, 80 or 83
    ticks apart. Both pads drive all the time."""
    r = sent(CARD)
    got = wiegand.read(*wires(r))
    assert "".join(bit for _, bit, _ in got) == CARD
    assert wiegand.parse26(CARD) == (123, 45678, True)
    assert {low for _, _, low in got} == {3 * DIV}
    apart = {(b[0] - a[0]) / DIV for a, b in zip(got, got[1:])}
    assert apart == {77, 80, 83}
    for (a, bit_a, _), (b, bit_b, _) in zip(got, got[1:]):
        assert (b - a) / DIV == 80 + 3 * (int(bit_b) - int(bit_a))
    assert 0 not in r.oe(D0)[r.oe(D0).index(1):] and 0 not in r.oe(D1)[r.oe(D1).index(1):]
    assert r.oe(D1).index(1) <= 5 * DIV


@pytest.mark.parametrize("n", [1, 2, 7, 8, 9, 16, 34, 37, 64])
def test_other_lengths(n):
    """Frames of other lengths, also ones that end on a byte boundary:
    exactly n pulses, and no byte more is taken from the host."""
    bits = "".join("1" if (k * 7 + n) % 3 else "0" for k in range(n))
    r = sent(bits)
    got = wiegand.read(*wires(r))
    assert "".join(bit for _, bit, _ in got) == bits
    assert len([s for s in r.seen if s[1] == "PULL"]) == 2 + (n - 1) // 8


def test_the_longest_frame():
    bits = "".join("1" if (k * 5) % 7 < 3 else "0" for k in range(256))
    r = sent(bits)
    assert "".join(bit for _, bit, _ in wiegand.read(*wires(r))) == bits


def test_the_silence_between_two_frames():
    """Two frames in the FIFO at the start: from the end of the first
    frame's last pulse to the first pulse of the second both lines are
    high for 2071 ticks, 52 ms at CLKDIV 1250."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(*wiegand.fifo("1011"), *wiegand.fifo("0110")).clock(4 * BIT * 2 + 2300 * DIV, device=readback([D0, D1]))
    got = wiegand.read(*wires(r))
    assert "".join(bit for _, bit, _ in got) == "10110110"
    assert (got[4][0] - got[3][0] - got[3][2]) / DIV == 2071
    assert round(2071 * 1250 / 50e6 * 1000) == 52


def test_a_late_byte_stretches_a_gap():
    """The count and the first byte, and the second byte only later: the
    ninth pulse waits for it, the bits are all right, and no pulse is
    longer than 3 ticks."""
    bits = "1100101001110001"
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*wiegand.fifo(bits)[:2]).clock(BIT * 12, device=readback([D0, D1]))
    r.send(wiegand.fifo(bits)[2]).clock(BIT * 10, device=readback([D0, D1]))
    got = wiegand.read(*wires(r))
    assert "".join(bit for _, bit, _ in got) == bits
    assert {low for _, _, low in got} == {3 * DIV}
    assert (got[8][0] - got[7][0]) / DIV > 300


def test_a_clr_inside_a_pulse():
    """A CLR while D1 is low: two ticks later both lines are high, and
    the next frame is whole."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*wiegand.fifo("1111")).clock(1, device=readback([D0, D1]))
    while r.out(D1)[-1] or not r.oe(D1)[-1]:
        r.clock(1, device=readback([D0, D1]))
    at = len(r.out(D1))
    r.clr()
    r.clock(BIT * 2, device=readback([D0, D1]))
    assert set(r.out(D0)[at + 2 * DIV + 1:]) == {1} and set(r.out(D1)[at + 2 * DIV + 1:]) == {1}
    r.send(*wiegand.fifo("0101")).clock(BIT * 6, device=readback([D0, D1]))
    assert "".join(bit for _, bit, _ in wiegand.read(*wires(r, at + 2 * DIV + 1))) == "0101"


def test_a_start_from_pads_left_low():
    """An earlier program left both pads driving low. This program sets
    their levels high in its first two ticks; before the first frame
    there is no pulse."""
    r = Run("       SETP PIN 8, 0\n       SETP PIN 9, 0\n       SETP DIR 8, 1\n       SETP DIR 9, 1\nhold:  JMP  hold\n", CLKDIV=DIV)
    r.clock(60)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(BIT * 2, device=readback([D0, D1]))
    assert set(r.out(D0)[at + 2 * DIV + 1:]) == {1} and set(r.out(D1)[at + 2 * DIV + 1:]) == {1}
    r.send(*wiegand.fifo("10")).clock(BIT * 4, device=readback([D0, D1]))
    assert "".join(bit for _, bit, _ in wiegand.read(*wires(r, at + 2 * DIV + 1))) == "10"


def test_the_slowest_pad_and_the_smallest_clkdiv():
    """JMP PIN looks at D0 two ticks after the OUT. With CLKDIV 4 that is
    8 clocks: a pad that takes 6 clocks to show its level is still read
    right, one that takes 7 is not. With CLKDIV 2 a pad may take 2 clocks
    and not 3; with CLKDIV 1 no pad is fast enough."""
    def right(div, delay):
        r = Run(SOURCE, CLKDIV=div)
        r.send(*wiegand.fifo("0110")).clock(6 * 80 * div + 300, device=readback([D0, D1], delay=delay))
        try:
            return "".join(bit for _, bit, _ in wiegand.read(*wires(r))) == "0110"
        except AssertionError:
            return False
    assert right(4, 6) and not right(4, 7)
    assert right(2, 2) and not right(2, 3)
    assert not right(1, 1)


def test_it_moves_two_pads_and_reads_one():
    r = sent(CARD)
    assert r.moved(but=[D0, D1]) == ""
    assert r.used() == ["JMP"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 25 words and sends a card: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.send(*wiegand.fifo(CARD)).clock(28 * BIT + 2300 * DIV, device=readback([D0, D1]))
    assert "".join(bit for _, bit, _ in wiegand.read(*wires(r, at + 2 * DIV + 1))) == CARD
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_a_card_is_read_by_sigrok(tmp_path):
    """sigrok's wiegand decoder on the two lines at CLKDIV 1250, where a
    pulse is 75 us and a bit 2 ms: it reads the 26 bits. The file is
    written in steps of 1 us."""
    r = sent(CARD, clocks=27 * 100_000 + 500_000, div=1250)
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 d0 d0 $end", "$var wire 1 d1 d1 $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(zip(*wires(r))):
        if now != was and t % 50 == 0:
            text += [f"#{t // 50}", f"{now[0]}d0", f"{now[1]}d1"]
            was = now
    vcd = tmp_path / "wiegand.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.out(D0)) // 50}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "wiegand:d0=d0:d1=d1", "-A", "wiegand=state"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert said == [f"26 bits {CARD}"], said
