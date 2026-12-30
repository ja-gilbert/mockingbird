"""Checks for programs/ps2_rx_parity.s, the PS/2 receiver that checks the
parity bit and the stop bit. The program and these tests were written by
Claude (docs/ai-use.md). The device, the bench and the corners of the
protocol's table are those of tests/test_ps2.py and mockingbird/ps2.py.

Expected values come from the protocol and from the header of the program: a
frame with the right parity bit and a stop bit of 1 pushes its byte, and any
other frame pushes nothing. After a wrong parity bit the next frame is read as
usual, after a stop bit of 0 the next one that comes after an idle line of 1.2
ms. Where a number is only what the program does, the test says "measured".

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
SOUND = 42, 181                 # the CLKDIVs of the header from which and up to which the wait after a stop bit of 0 is sound
# The wait after a stop bit of 0: DAT high at 121 looks in a row, 10 ticks apart but for the last, 11 after the one before,
# 1201 ticks in all. The first look comes up to two ticks after DAT rose. So DAT has to be high for more than the first
# number of ticks here, and the second is enough at any place in the tick, up to a CLKDIV of 250.
WAIT = 1201, 1203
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


def frames(spec, shift=0, tail=800, div=DIV, **times):
    """spec is a list of (byte, GOOD or PARITY or STOP) -> ((clk, dat), the
    bytes of the good frames), with the frames one after the other as in
    stream(). After a stop bit of 0 the line is idle for as long as the
    program waits at this CLKDIV."""
    made, after = [], {}
    for byte, how in spec:
        made.append(ps2.frame(byte, **{**times, **after}, **({} if how == GOOD else how)))
        after = dict(idle=WAIT[1] * div + EARLY) if how == STOP else {}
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
    is the quick one, see QUICK, and after each stop bit of 0 the line is idle
    for 1203 ticks. With 256 of these the line would be 24 million clocks long
    at CLKDIV 50, so CLKDIV and all times are a tenth, which is the same line
    to the program tick by tick."""
    spec = [(byte, how) for byte in range(256) for how in (GOOD, PARITY, STOP)]
    random.Random(1).shuffle(spec)
    (clk, dat), want = frames(spec, div=DIV // 10, **{name: clocks // 10 for name, clocks in QUICK.items()})
    assert sorted(want) == list(range(256))
    Bench(CLKDIV=DIV // 10).play(clk, dat).check(want, "256 bytes, each sent good, with the wrong parity bit and with a stop bit of 0")


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_corners_of_the_table(corner):
    """Ten frames at each corner of the protocol's times, exactly 50 us apart
    and from the sixth on 17 clocks more, which moves the device against the
    tick: good frames before and after a wrong parity bit, a stop bit of 0,
    and two wrong frames in a row. The frame after a stop bit of 0 comes as
    soon as the program is sure to look for it, after 1203 ticks with DAT
    high."""
    spec = [(0x55, GOOD), (0xAA, PARITY), (0x00, GOOD), (0xFF, STOP), (0x1C, GOOD),
            (0xE3, PARITY), (0x80, PARITY), (0x01, GOOD), (0x7F, STOP), (0xFE, GOOD)]
    idle = [WAIT[1] * DIV + corner["before"] if how == STOP else IDLE[0] for _, how in [spec[0], *spec]]
    made = [ps2.frame(byte, idle=idle[k] + (17 if k >= 5 else 0), **corner, **({} if how == GOOD else how))
            for k, (byte, how) in enumerate(spec)]
    want = [byte for byte, how in spec if how == GOOD]
    read = [(f.parity_ok, f.stop_ok) for f in ps2.decode(*ps2.wave(*made, tail=800))]
    assert read == [(how != PARITY, how != STOP) for _, how in spec], "the decoder of mockingbird/ps2.py reads the same faults"
    Bench().play(*ps2.wave(*made, tail=800)).check(want, f"{said(spec)} with CLK high {corner['high'] // US} us and low"
                                                         f" {corner['low'] // US} us, DAT {corner['before'] // US} us before the edge")


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_good_and_wrong_frames_mixed(seed):
    """Thirty frames at the fastest clock of the table, 50 us apart but for the
    idle line after a stop bit of 0, bytes from a seed and each good with a
    chance of six in ten: exactly the good ones are popped, in order."""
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
    it, one tick after the IN. The JMPs of the start, the parity and the stop
    bit come where an IN would. All 50 alignments of the edge against the
    tick, by the method of tests/test_ps2.py: a period of 3001 clocks."""
    data, times = [0x35, 0xCA, 0x00, 0xFF, 0x1C, 0xF0, 0x5A], dict(high=HIGH[0] + 1, low=LOW[0], before=LATE, idle=IDLE[0] + 48)
    clk, dat = stream(data, **times)
    b = Bench().play(clk, dat).check(data, "seven frames with a period of 3001 clocks")
    ins, jumps = (ps2.measure(clk, clocks)["after_fall"] for clocks in (b.ins, b.jumps))
    got = (len(b.ins), len(b.jumps), ins[0][0], ins[1][0], jumps[0][0], jumps[1][0])
    if got != (56, 77, 50, 99, 50, 149):
        fail(f"measured before: 56 INs 50 to 99 clocks after the falling edge and 77 JMPs on the pin 50 to 149 clocks after it."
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


# ---- the wait after a stop bit of 0

def to_device(byte, late, ack=True, *, high, low, before, idle):
    """The PC sends a byte: after the idle time CLK low for 120 us, DAT low for
    the last 5 of them and on, the start bit. It lets CLK go, and 100 us later
    the device clocks eleven times. The PC puts the next bit on DAT late clocks
    after a falling edge. The device holds DAT low at the eleventh edge, the
    acknowledge."""
    bits = [0] + [byte >> k & 1 for k in range(8)] + [ps2.parity(byte), 1]
    clk = [1] * idle + [0] * 120 * US + [1] * 100 * US + ([0] * low + [1] * high) * 11
    dat = [1] * (idle + 115 * US) + [0] * 105 * US
    for level, after in zip(bits, [*bits[1:], 1]):
        dat += [level] * late + [after] * (low + high - late)
    if ack:
        dat[-low - high - before:-high] = [0] * (before + low)
    return clk, dat


def short_0s(byte, **times):
    """A frame with its 0s as short and its 1s as long as the table allows: DAT
    goes down 5 us before a falling edge and up 25 us before one."""
    (clk, up), (_, down) = (ps2.frame(byte, before=before, **times) for before in (EARLY, LATE))
    return clk, [a | b for a, b in zip(up, down)]


def after_a_stop_bit_of_0(ticks, div, shift=0, held=False, **times):
    """Play a frame with a stop bit of 0, then 35 after DAT was high for some
    ticks, and 5a after an idle line that is long enough at any place in the
    tick. held: a PC holds CLK low until 50 us before the edge of 35."""
    parts = [ps2.frame(byte, idle=high * div + times["before"], stop=stop, **times)
             for byte, high, stop in ((0x1C, 50, 0), (0x35, ticks, 1), (0x5A, WAIT[1], 1))]
    if held:
        clk = parts[1][0]
        end = clk.index(0) - IDLE[0]
        clk[35:end] = [0] * (end - 35)
    return Bench(CLKDIV=div).play(*ps2.wave(([1] * shift, [1] * shift), *parts, tail=800))


@pytest.mark.parametrize("ticks", [50, 720, 1000, *WAIT])
def test_how_long_the_line_has_to_be_idle(ticks):
    """After a stop bit of 0 and up to 1201 ticks with DAT high a good frame is
    lost, and nothing is pushed in its place. After 1203 ticks it is read. Tried
    at each place in the tick, with a tenth of all times, and with CLK low for
    30 ticks and for 31, because the program looks for the end of a low DAT
    every second tick."""
    for shift in range(5):
        for low in (150, 155):
            after_a_stop_bit_of_0(ticks, 5, shift, high=150, low=low, before=25).check(
                [0x35, 0x5A] if ticks == WAIT[1] else [0x5A], f"{shift} clocks late, CLK low for {low}: a stop bit of 0, DAT high for {ticks} ticks, 35, 5a")


def test_the_wait_in_the_numbers_of_the_header():
    """At CLKDIV 50 and the fastest clock: 35 is lost after 1.2 ms with DAT high
    and read after 1.204 ms, and after 1.3 ms when a PC holds CLK low for all
    but the last 50 us of them."""
    for us, held, want in ((1200, False, [0x5A]), (1204, False, [0x35, 0x5A]), (1300, True, [0x35, 0x5A])):
        after_a_stop_bit_of_0(us * US // DIV, DIV, held=held, before=LATE, **FASTEST).check(
            want, f"a stop bit of 0, DAT high for {us} us{', CLK held low' if held else ''}, 35, 5a")


@pytest.mark.parametrize("gap", [50, 300])
def test_shortfall_every_frame_is_lost_until_the_line_has_been_idle(gap):
    """Shortfall, the price of the wait. After a stop bit of 0 the program
    reads nothing until DAT has been high for 1.2 ms, and every start bit
    begins that time again. A device may begin its next frame when CLK has
    been high for 50 us (the idle row of the table). So good frames that
    follow one another closely are lost one and all, with no end to it: here
    seven of them, 50 us apart and 300 us apart, at the fastest clock. The
    first frame after 1.2 ms of DAT high is read."""
    lost = [0x35, 0xCA, 0x00, 0xFF, 0x1C, 0xF0, 0x23]
    parts = [ps2.frame(0x1C, stop=0, **FASTEST), *(ps2.frame(byte, **{**FASTEST, "idle": gap * US}) for byte in lost),
             ps2.frame(0x5A, **{**FASTEST, "idle": WAIT[1] * DIV + EARLY})]
    Bench().play(*ps2.wave(*parts, tail=800)).check([0x5A], f"a stop bit of 0, seven good frames {gap} us apart, 1.2 ms of idle line, 5a")


@pytest.mark.parametrize("div", [SOUND[0] - 1, SOUND[0]])
def test_the_wait_is_longer_than_a_row_of_ones(div):
    """The wait must not end inside a byte. DAT is high there for ten bits at
    most. In a frame of a device they are the end of FF, and then the line is
    idle; the longest row with a 0 after it is of seven bits. In a byte that the
    PC sends they are FF, its parity bit and stop bit, and then comes the
    acknowledge, a 0. At the slowest clock, 100 us a bit, with DAT up at the
    falling edge and down 5 us before one, that is 995 us.

    After a stop bit of 0 come 7F, FE and BF from the device, with DAT up 25 us
    before an edge and down 5 us before one, then FF from the PC, and after an
    idle line FA and AA, as a keyboard answers. At CLKDIV 42 the wait is 1009 us:
    nothing of the first four is pushed, and FA and AA are read. At 41 it is 985
    us, ends before the acknowledge, which the program takes for a start bit, and
    FA is lost."""
    slow = dict(high=HIGH[1], low=LOW[1])
    line = [ps2.frame(0x1C, stop=0, **slow), *(short_0s(byte, **slow) for byte in (0x7F, 0xFE, 0xBF))]
    line += [to_device(0xFF, 0, before=LATE, idle=IDLE[0], **slow), ps2.frame(0xFA, idle=WAIT[1] * div + EARLY, **slow), ps2.frame(0xAA, **slow)]
    b = Bench(CLKDIV=div).play(*ps2.wave(*line, tail=800))
    if div == SOUND[0]:
        b.check([0xFA, 0xAA], f"CLKDIV {div}: bytes in both directions after a stop bit of 0")
    else:
        b.check([0xAA], f"measured before: CLKDIV {div} takes the acknowledge for a start bit and loses the frame after it")


@pytest.mark.parametrize("div", [SOUND[1], SOUND[1] + 1])
def test_a_start_bit_at_the_end_of_the_wait(div):
    """A 0 on DAT lasts 40 us or more: a bit of 60 us at the fastest clock, with
    DAT down 5 us before its edge and up 25 us before the next one. The looks of
    the wait are 10 ticks apart and the last two 11, which is 39.82 us at CLKDIV
    181 and 40.04 us at 182.

    After a stop bit of 0 and an idle line, 35 begins with such a start bit one
    clock after the last look but one, and FF follows. At 181 the last look sees
    the start bit, the wait begins again, and nothing is pushed. At 182 it comes
    when bit 0, a 1, is on DAT: the program takes the next 0 for the start bit
    and pushes cd, which nobody sent. Clock by clock around this place, in a
    scratch copy on 12-28: no wrong byte at 181, and at 182 with a start bit
    that begins one or two clocks after that look.

    And when 35 begins one clock after the last look, with DAT 5 us ahead of CLK,
    the program is at the start in time for the edge: both frames are read."""
    first = ps2.frame(0x1C, stop=0, before=LATE, **FASTEST)
    rise = len(first[0])                                # DAT is high from this clock on
    b = Bench(CLKDIV=div).play(*ps2.wave(first, tail=(WAIT[1] + 3) * div))
    looks = [t - ps2.LOOKS - rise for t in b.jumps if t - ps2.LOOKS >= rise]
    assert [late - soon for soon, late in zip(looks, looks[1:])] == [10 * div] * 119 + [11 * div], "121 looks, the last 11 ticks after the one before"

    def then_35_ff(high):
        """the same, and 35 and ff after DAT was high for so many clocks"""
        frames = short_0s(0x35, idle=high + LATE, **FASTEST), ps2.frame(0xFF, before=LATE, **FASTEST)
        return Bench(CLKDIV=div).play(*ps2.wave(first, *frames, tail=800 + 8 * div))

    if div == SOUND[1]:
        then_35_ff(looks[119] + 1).check([], f"CLKDIV {div}: a stop bit of 0, and 35 ff from one clock after look 120 of the wait")
        then_35_ff(looks[120] + 1).check([0x35, 0xFF], f"CLKDIV {div}: a stop bit of 0, and 35 ff from one clock after the last look of the wait")
    else:
        then_35_ff(looks[119] + 1).check([0xCD], f"measured before: at CLKDIV {div} the start bit of 35 falls between the last two looks and cd is pushed")


def test_the_wait_at_the_largest_clkdiv():
    """Outside the range of the header: at CLKDIV 583 the wait is 14 ms. A frame
    is read when DAT was high for 1204 ticks before it. After 1203 ticks, with
    DAT 5 us ahead of CLK, its first edge can come less than a tick after the
    last look of the wait, before the program waits for it. Then the frame is
    lost, as here at the slowest clock. In a scratch run on 12-28 with every
    corner of the table at every place in the tick, 1203 ticks lost the frame
    at 330 of 4664 places at CLKDIV 583 and at none up to 250, and 1204 ticks
    at none."""
    slow = dict(high=HIGH[1], low=LOW[1], before=LATE)
    for ticks, want in ((WAIT[1], []), (WAIT[1] + 1, [0x35])):
        line = ps2.frame(0x1C, stop=0, **slow), ps2.frame(0x35, **{**slow, "idle": ticks * LIMIT + LATE})
        Bench(CLKDIV=LIMIT).play(*ps2.wave(*line, tail=8 * LIMIT + 800)).check(
            want, f"{'' if want else 'measured before: '}CLKDIV {LIMIT}: a stop bit of 0, DAT high for {ticks} ticks, then 35")


def test_shortfall_a_lost_clock_edge_puts_the_program_out_of_step():
    """Shortfall: the program counts the edges inside a frame, with no look at
    the time. After one frame with an edge left out its eleventh edge is the
    start bit of the next, a 0 where the stop bit should be, and it waits for an
    idle line. So none of these twelve frames 50 us apart is popped, right or
    wrong. After an idle line of 1.2 ms the next frame is read right, and after
    a CLR on an idle line at once."""
    after = [0x1C, 0x70, 0x5A, 0x00, 0x35, 0xCA, 0x12, 0x61, 0x2B, 0x4D, 0x06, 0xF0]
    made = [ps2.frame(0xE0, skip=5, **FASTEST)] + [ps2.frame(byte, **FASTEST) for byte in after]
    b = Bench().play(*ps2.wave(*made, tail=800))
    if b.host.rx:
        fail(f"measured before: after a frame with a lost edge none of the twelve frames that follow is popped. Now the host"
             f" popped {hexes(b.host.rx)}")
    b.play([1] * WAIT[1] * DIV, [1] * WAIT[1] * DIV).play(*ps2.wave(ps2.frame(0x5A, **FASTEST), *made, tail=800))
    b.check([0x5A], "a lost edge, twelve frames, an idle line of 1.2 ms, 5a, and the same thirteen frames again")
    b.clr()
    b.play(*frames([(0xA5, GOOD)], **FASTEST)[0]).check([0x5A, 0xA5], "a CLR on an idle line after the lost edge, then a5")
