"""Checks for programs/ps2_rx_parity.s, the PS/2 receiver that checks the
parity bit and the stop bit. The program and these tests were written by
Claude (docs/ai-use.md). The device, the bench and the corners of the
protocol's table are those of tests/test_ps2.py and mockingbird/ps2.py.

Expected values come from the protocol and from the header of the program: a
frame with the right parity bit and a stop bit of 1 pushes its byte, any
other frame pushes nothing, and the frame after it is read as usual. Where a
number is only what the program does, the test says "measured".

Run alone:   python -m pytest tests/test_ps2_parity.py -q
"""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, ps2
from test_ps2 import CORNERS, EARLY, FASTEST, HIGH, IDLE, LATE, LOW, NAMES, US, fail, hexes, stream
from test_ps2 import Bench as Plain

SOURCE = (Path(__file__).resolve().parents[1] / "programs" / "ps2_rx_parity.s").read_text()
DIV = 50                        # the CLKDIV of the header: a tick of 1 us
LIMIT = 583                     # measured: the largest CLKDIV that reads every corner, a tick of 11.66 us
GOOD, PARITY, STOP = "good", dict(parity_ok=False), dict(stop=0)
# A device six times faster than the table allows, 10 us high and 10 us low: the program follows it (five ticks
# of 1 us fit in its period) and the long tests take a sixth of the time. The table's own corners have their test.
QUICK = dict(high=10 * US, low=10 * US, before=5 * US, idle=20 * US)


class Bench(Plain):
    """tests/test_ps2.py's bench with this program. .jumps lists the clocks
    at which a JMP on the pin executed, as .ins does for IN."""

    def __init__(self, text=SOURCE, **more):
        super().__init__(text=text, **more)
        self.jumps = []
        execute = self.e._exec

        def watched(word, inp):
            op, _, arg = isa.decode(word)
            if op == isa.JMP and arg >> 5 in (isa.COND["PIN"], isa.COND["!PIN"]):
                self.jumps.append(len(self.chip.trace))
            return execute(word, inp)

        self.e._exec = watched


def frames(spec, shift=0, tail=800, **times):
    """spec is a list of (byte, GOOD or PARITY or STOP) -> ((clk, dat), the
    bytes of the good frames), with the frames one after the other as in
    stream()."""
    made = [ps2.frame(byte, **times, **({} if how == GOOD else how)) for byte, how in spec]
    return ps2.wave(([1] * shift, [1] * shift), *made, tail=tail), [byte for byte, how in spec if how == GOOD]


def said(spec):
    return " ".join(f"{byte:02x}{'' if how == GOOD else '(parity)' if how == PARITY else '(stop)'}" for byte, how in spec[:24])


def test_the_file():
    """What the header says of the file: the pins and SHIFT of ps2_rx.s, JMP
    PIN on DAT, a tick of 1 us, one page."""
    p = asm.assemble(SOURCE)
    assert p.pins == {"CLK": 1, "DAT": 2}
    assert (p.cfg["SHIFT"], p.cfg["JMPPIN"], p.cfg["CLKDIV"]) == (isa.SHIFT_IN_RIGHT, 2, DIV)
    assert len(p.words) <= 32, f"{len(p.words)} words: the program has to fit in one page"
    assert "Written by Claude; see docs/ai-use.md" in SOURCE


def test_all_256_bytes_right_and_wrong():
    """Every byte three times, in an order from a seed: with the right parity
    bit, with the wrong one, and with the right one and a stop bit of 0. The
    host pops the 256 good frames in their order and nothing else. The device
    is the quick one, see QUICK."""
    spec = [(byte, how) for byte in range(256) for how in (GOOD, PARITY, STOP)]
    random.Random(1).shuffle(spec)
    (clk, dat), want = frames(spec, **QUICK)
    assert sorted(want) == list(range(256))
    Bench().play(clk, dat).check(want, "256 bytes, each sent good, with the wrong parity bit and with a stop bit of 0")


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_corners_of_the_table(corner):
    """Ten frames at each corner of the protocol's times, exactly 50 us apart
    and from the sixth on 17 clocks more, which moves the device against the
    tick: good frames before and after a wrong parity bit, a stop bit of 0,
    and two wrong frames in a row."""
    spec = [(0x55, GOOD), (0xAA, PARITY), (0x00, GOOD), (0xFF, STOP), (0x1C, GOOD),
            (0xE3, PARITY), (0x80, PARITY), (0x01, GOOD), (0x7F, STOP), (0xFE, GOOD)]
    made = [ps2.frame(byte, idle=IDLE[0] + (17 if k >= 5 else 0), **corner, **({} if how == GOOD else how))
            for k, (byte, how) in enumerate(spec)]
    want = [byte for byte, how in spec if how == GOOD]
    read = [(f.parity_ok, f.stop_ok) for f in ps2.decode(*ps2.wave(*made, tail=800))]
    assert read == [(how != PARITY, how != STOP) for _, how in spec], "the decoder of mockingbird/ps2.py reads the same faults"
    Bench().play(*ps2.wave(*made, tail=800)).check(want, f"{said(spec)} with CLK high {corner['high'] // US} us and low"
                                                         f" {corner['low'] // US} us, DAT {corner['before'] // US} us before the edge")


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_good_and_wrong_frames_mixed(seed):
    """Thirty frames at the fastest clock of the table, 50 us apart, bytes
    from a seed and each good with a chance of six in ten: exactly the good
    ones are popped, in order."""
    rng = random.Random(seed)
    spec = [(rng.randrange(256), GOOD if rng.random() < 0.6 else rng.choice((PARITY, PARITY, STOP))) for _ in range(30)]
    (clk, dat), want = frames(spec, shift=rng.randrange(DIV), **FASTEST)
    Bench().play(clk, dat).check(want, f"seed {seed}: {said(spec)}")


def test_many_wrong_frames_then_a_good_one():
    """Twenty frames with the wrong parity bit, then one good frame: only
    that one is popped, and RX_OVF stays clear."""
    spec = [(0x35 + 7 * k & 0xFF, PARITY) for k in range(20)] + [(0x5A, GOOD)]
    (clk, dat), want = frames(spec, **FASTEST)
    Bench().play(clk, dat).check(want, "twenty frames with the wrong parity bit and then 5a")


def test_where_the_program_looks():
    """Measured at CLKDIV 50: an IN takes DAT 50 to 99 clocks after the
    falling edge, as in ps2_rx.s, and a JMP on the pin up to 149 clocks after
    it, one tick after the IN. The JMPs of the parity and the stop bit come
    where an IN would. All 50 alignments of the edge against the tick, by
    the method of tests/test_ps2.py: a period of 3001 clocks."""
    data, times = [0x35, 0xCA, 0x00, 0xFF, 0x1C, 0xF0, 0x5A], dict(high=HIGH[0] + 1, low=LOW[0], before=LATE, idle=IDLE[0] + 48)
    clk, dat = stream(data, **times)
    b = Bench().play(clk, dat).check(data, "seven frames with a period of 3001 clocks")
    ins, jumps = (ps2.measure(clk, clocks)["after_fall"] for clocks in (b.ins, b.jumps))
    got = (len(b.ins), len(b.jumps), ins[0][0], ins[1][0], jumps[0][0], jumps[1][0])
    if got != (56, 70, 50, 99, 50, 149):
        fail(f"measured before: 56 INs 50 to 99 clocks after the falling edge and 70 JMPs on the pin 50 to 149 clocks after it."
             f" Now {got[0]} INs {got[2]} to {got[3]} clocks after and {got[1]} JMPs {got[4]} to {got[5]} clocks after")


ALIGNMENTS = (-4, -3, -2, -1, 0, 1, 2, 3, 150, 300, 450)    # where the first falling edge comes in the tick
SPEC = [(0x55, GOOD), (0xAA, PARITY), (0xAA, GOOD)]


def lost_at(div, shifts, **times):
    """The shifts against the tick at which the host does not pop exactly the
    two good frames of SPEC, at this CLKDIV."""
    out = []
    for shift in shifts:
        (clk, dat), want = frames(SPEC, shift, tail=8 * div + 800, **times)
        if Bench(CLKDIV=div).play(clk, dat).wrong(want, ""):
            out.append(shift)
    return out


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_largest_clkdiv(corner):
    """The header gives two limits for the tick. Measured: CLKDIV 583, a tick
    of 11.66 us, reads every corner. The JMP on the pin looks at DAT up to
    three ticks after the falling edge, and the earliest DAT may move is 35
    us after it: 30 us of low time and 5 us after the rising edge.

    At 16.7 kHz with DAT 25 us ahead, the corner that sets the limit, the
    frames are tried with the first falling edge on the four clocks either
    side of a tick and at three places between; the other corners at three.
    All 583 alignments of all eight corners were run once in a scratch copy
    on 2026-12-26."""
    binding = (corner["high"], corner["low"], corner["before"]) == (HIGH[0], LOW[0], EARLY)
    shifts = [(a - IDLE[0]) % LIMIT for a in (ALIGNMENTS if binding else (-1, 0, 291))]
    lost = lost_at(LIMIT, shifts, **corner)
    if lost:
        fail(f"measured before: CLKDIV {LIMIT} reads every corner. Now {said(SPEC)} with CLK high {corner['high'] // US} us, low"
             f" {corner['low'] // US} us, DAT {corner['before'] // US} us before the edge is read wrong when it starts {lost}"
             f" clocks late, of {len(shifts)} alignments tried")


def test_one_more_than_the_largest_clkdiv_reads_a_frame_wrong():
    """Measured: at CLKDIV 584 and 16.7 kHz with DAT 25 us ahead, the JMP on
    the pin can look after DAT has moved to the next bit. 46 of the 585
    alignments read the frames wrong, in pairs, so every eighth is tried
    from the third on."""
    lost = lost_at(LIMIT + 1, range(2, LIMIT + 1, 8), before=EARLY, **FASTEST)
    if not lost:
        fail(f"measured before: CLKDIV {LIMIT + 1} reads a frame wrong at 16.7 kHz at some alignments. Now none of the 73 tried"
             f" does: the largest CLKDIV has moved, measure it again")


def test_a_full_rx_fifo_drops_the_byte_and_sets_rx_ovf():
    """The header: a full RX FIFO drops the byte and sets RX_OVF. Sixteen
    good frames with no pop, a wrong one that changes nothing, a seventeenth
    good one that is lost with RX_OVF set, and after the host pops, four
    more that are read right."""
    data = [0x40 + k for k in range(isa.FIFO_DEPTH + 5)]
    spec = [(byte, GOOD) for byte in data]
    b = Bench(pop=False).play(*frames(spec[:isa.FIFO_DEPTH] + [(0x99, PARITY)], **FASTEST)[0])
    if list(b.e.rx) != data[:isa.FIFO_DEPTH] or b.e.status() & isa.ST_RX_OVF:
        fail(f"after 16 good frames and one with the wrong parity bit, with no pop, the RX FIFO holds {hexes(b.e.rx)} and the"
             f" status is {b.e.status():#04x}; expected the 16 bytes and RX_OVF clear")
    b.play(*frames(spec[isa.FIFO_DEPTH:isa.FIFO_DEPTH + 1], **FASTEST)[0])
    if list(b.e.rx) != data[:isa.FIFO_DEPTH] or not b.e.status() & isa.ST_RX_OVF:
        fail(f"after a 17th good frame the RX FIFO holds {hexes(b.e.rx)} and the status is {b.e.status():#04x}; expected the"
             f" first 16 bytes and RX_OVF set")
    b.host.pop = True
    b.play(*frames(spec[isa.FIFO_DEPTH + 1:], **FASTEST)[0])
    b.check(data[:isa.FIFO_DEPTH] + data[isa.FIFO_DEPTH + 1:], "16 bytes kept, one dropped, four more frames", ovf=True)


def test_a_host_that_is_late():
    """A host that pops one byte every 30001 clocks, where the port can do
    one every 196: nothing is lost, and a dropped frame costs it nothing."""
    spec = [(0x1C, GOOD), (0xF0, PARITY), (0x5A, GOOD), (0x00, GOOD), (0xFF, STOP), (0x35, GOOD)]
    (clk, dat), want = frames(spec, tail=3 * 30001, **FASTEST)
    Bench(frame=30001).play(clk, dat).check(want, f"{said(spec)} with a host frame every 30001 clocks")


def test_a_clr_on_an_idle_line():
    """A CLR between two frames, and one in the middle of a frame followed by
    an idle line: the next frame is read from its start bit."""
    b = Bench().play(*frames([(0x1C, GOOD)], **FASTEST)[0])
    b.clr()
    (clk, dat), _ = frames([(0xF0, GOOD)], **FASTEST)
    b.play(clk, dat).check([0x1C, 0xF0], "1c, a CLR on the idle line, then f0")
    b.play(clk[:len(clk) // 3], dat[:len(clk) // 3]).play([1] * 3000, [1] * 3000)
    b.clr()
    b.play(*frames([(0x5A, GOOD)], **FASTEST)[0]).check([0x1C, 0xF0, 0x5A], "a frame cut off after four bits, a CLR, then 5a")


def test_shortfall_a_lost_clock_edge_puts_the_program_out_of_step():
    """Shortfall, as in ps2_rx.s: the program counts falling edges and has no
    timeout. One frame with an edge left out, and the frames after it are
    read a bit late. Measured with these twelve bytes: none of them is
    popped, right or wrong, because none read a bit late has a parity and a
    stop bit that fit; a byte that did would be pushed wrong. After a CLR on
    an idle line the next frame is read right."""
    after = [0x1C, 0x70, 0x5A, 0x00, 0x35, 0xCA, 0x12, 0x61, 0x2B, 0x4D, 0x06, 0xF0]
    made = [ps2.frame(0xE0, skip=5, **FASTEST)] + [ps2.frame(byte, **FASTEST) for byte in after]
    b = Bench().play(*ps2.wave(*made, tail=800))
    if b.host.rx:
        fail(f"measured before: after a frame with a lost edge none of the twelve frames that follow is popped. Now the host"
             f" popped {hexes(b.host.rx)}")
    b.clr()
    b.play(*frames([(0x5A, GOOD)], **FASTEST)[0]).check([0x5A], "a CLR on an idle line after the lost edge, then 5a")
