"""Checks for programs/ps2_rx_timeout.s, the PS/2 receiver that checks the
frame and times the clock. The program and these tests were written by Claude
(docs/ai-use.md). The device, the bench and the corners of the protocol's
table are those of tests/test_ps2.py and mockingbird/ps2.py.

Expected values come from the protocol and from the header of the program: a
frame with the right parity bit and a stop bit of 1 pushes its byte, any other
frame pushes nothing, a frame with a clock edge missing is lost alone, and
after every fault the next frame is read when the line was idle before it.
Where a number is only what the program does, the test says "measured".

The program begins with the wait for an idle line, so every line here is idle
for 100 ticks or more before its first frame.

The tests named test_shortfall_... state what the program does today where a
PS/2 host should do better. They pass, and they are not praise.

Run alone:   python -m pytest tests/test_ps2_timeout.py -q
"""
import random
from dataclasses import replace
from pathlib import Path

import pytest

from mockingbird import asm, isa, player, ps2, recording
from test_ps2 import CORNERS, EARLY, FASTEST, HIGH, IDLE, LATE, LOW, NAMES, US, fail, hexes
from test_ps2 import Bench as Plain

HERE = Path(__file__).resolve().parent
SOURCE = (HERE.parent / "programs" / "ps2_rx_timeout.s").read_text()
DIV = 50                        # the CLKDIV of the header: a tick of 1 us
SOUND = 36, 62                  # the CLKDIVs of the header from which and up to which the limits fit the protocol's table
# In ticks, from the header. CLK high inside a frame: up to the first number is always taken, more than the second
# never. The same for CLK low. And the idle line after a fault: a frame that begins when CLK has been high for the
# first number is read, with the second or less it is lost.
HIGH_LIMIT, LOW_LIMIT, IDLE_LINE = (70, 72), (75, 78), (86, 84)
LATE_FAULT = 160                # ticks of CLK high before the next frame when the fault shows only at the end of a frame
BEGIN = 100                     # ticks of idle line before the first frame of every test
GOOD, PARITY, STOP, BOTH = "good", dict(parity_ok=False), dict(stop=0), dict(parity_ok=False, stop=0)
# A device three times faster than the table allows, 10 us high and 10 us low: the program follows it (the ten
# ticks it needs for a bit fit in its period) and the long tests take a third of the time.
QUICK = dict(high=10 * US, low=10 * US, before=5 * US, idle=20 * US)
PULL = 35, 240 * US             # a PC's pull on CLK as in the recording: 0.7 us after CLK rose, and the shortest there


class Bench(Plain):
    """tests/test_ps2.py's bench with this program. .reads lists the clocks
    at which an IN from the pin executed: .ins has the IN of zeros too."""

    def __init__(self, text=SOURCE, **more):
        super().__init__(text=text, **more)
        self.reads = []
        execute = self.e._exec

        def watched(word, inp):
            op, _, arg = isa.decode(word)
            if op == isa.IN and not arg >> 7:
                self.reads.append(len(self.chip.trace))
            return execute(word, inp)

        self.e._exec = watched


def line(*frames, shift=0, div=DIV, tail=800):
    """Both lines high for BEGIN ticks and shift clocks, these frames, and both
    lines high for 16 ticks and tail clocks -> (clk, dat)"""
    before = [1] * (BEGIN * div + shift)
    return ps2.wave((before, before), *frames, tail=16 * div + tail)


def frames(spec, shift=0, tail=800, div=DIV, **times):
    """spec is a list of (byte, GOOD or PARITY or STOP) -> ((clk, dat), the
    bytes of the good frames). After a wrong frame CLK is high for as long as
    the program waits at this CLKDIV, and else for the idle time in times."""
    made, after = [], {}
    for byte, how in spec:
        made.append(ps2.frame(byte, **{**times, **after}, **({} if how == GOOD else how)))
        after = {} if how == GOOD else dict(idle=IDLE_LINE[0] * div)
    return line(*made, shift=shift, div=div, tail=tail), [byte for byte, how in spec if how == GOOD]


def said(spec):
    names = {id(GOOD): "", id(PARITY): "(parity)", id(STOP): "(stop)", id(BOTH): "(parity, stop)"}
    return " ".join(f"{byte:02x}{names[id(how)]}" for byte, how in spec[:24])


PROGRAM = asm.assemble(SOURCE)


def read(clk, dat, **cfg):
    """What the host pops with these levels on the two lines, one a clock, by
    mockingbird/player.py, which steps over the clocks in which nothing
    happens. The tests that go through many lines use it; the bench, clock by
    clock and with a look at the pads, has the others."""
    on = {pin: [(t, level) for t, level in enumerate(levels) if t == 0 or level != levels[t - 1]]
          for pin, levels in ((PROGRAM.pins["CLK"], clk), (PROGRAM.pins["DAT"], dat))}
    return list(player.Player(PROGRAM, **cfg).play(on, len(clk)).bytes)


def test_the_file():
    """What the header says of the file: the pins and SHIFT of the other PS/2
    receivers, JMP PIN on CLK, the CRC register as one bit, a tick of 1 us,
    one page, and a start at the wait for an idle line."""
    p = asm.assemble(SOURCE)
    assert p.pins == {"CLK": 1, "DAT": 2}
    assert (p.cfg["SHIFT"], p.cfg["JMPPIN"], p.cfg["POLY"], p.cfg["CLKDIV"]) == (isa.SHIFT_IN_RIGHT, 1, 1, DIV)
    assert len(p.words) == 32 and p.cfg["START"] == p.labels["lost"] == 28
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert all(len(text) <= 80 for text in SOURCE.splitlines())


def test_all_256_bytes_right_and_wrong():
    """Every byte four times, in an order from a seed: with the right parity
    bit, with the wrong one, with the right one and a stop bit of 0, and with
    the wrong one and a stop bit of 0, which has an even number of ones in
    all. The host pops the 256 good frames in their order and nothing else.
    The device is the quick one, see QUICK, and after each wrong frame CLK is
    high for 86 ticks. CLKDIV and all times are a tenth, which is the same
    line to the program tick by tick."""
    spec = [(byte, how) for byte in range(256) for how in (GOOD, PARITY, STOP, BOTH)]
    random.Random(1).shuffle(spec)
    (clk, dat), want = frames(spec, div=DIV // 10, **{name: clocks // 10 for name, clocks in QUICK.items()})
    assert sorted(want) == list(range(256))
    Bench(CLKDIV=DIV // 10).play(clk, dat).check(want, "256 bytes, each sent good, with the wrong parity bit, with a stop bit of 0 and with both")


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_corners_of_the_table(corner):
    """Ten frames at each corner of the protocol's times, exactly 50 us apart
    and from the sixth on 17 clocks more, which moves the device against the
    tick: good frames before and after a wrong parity bit, a stop bit of 0,
    both at once, and two wrong frames in a row. The frame after a wrong one
    comes as soon as the program is sure to look for it, when CLK has been
    high for 86 ticks."""
    spec = [(0x55, GOOD), (0xAA, PARITY), (0x00, GOOD), (0xFF, STOP), (0x1C, GOOD),
            (0xE3, PARITY), (0x80, BOTH), (0x01, GOOD), (0x7F, STOP), (0xFE, GOOD)]
    idle = [IDLE[0] if how == GOOD else IDLE_LINE[0] * DIV for _, how in [spec[0], *spec]]
    made = [ps2.frame(byte, idle=max(idle[k], corner["before"]) + (17 if k >= 5 else 0), **corner, **({} if how == GOOD else how))
            for k, (byte, how) in enumerate(spec)]
    want = [byte for byte, how in spec if how == GOOD]
    clk, dat = line(*made)
    decoded = [(f.parity_ok, f.stop_ok) for f in ps2.decode(clk, dat)]
    assert decoded == [(how not in (PARITY, BOTH), how not in (STOP, BOTH)) for _, how in spec], "the decoder of mockingbird/ps2.py reads the same faults"
    Bench().play(clk, dat).check(want, f"{said(spec)} with CLK high {corner['high'] // US} us and low"
                                       f" {corner['low'] // US} us, DAT {corner['before'] // US} us before the edge")


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_good_and_wrong_frames_mixed(seed):
    """Thirty frames at the fastest clock of the table, 50 us apart but for the
    idle line after a wrong one, bytes from a seed and each good with a chance
    of six in ten: exactly the good ones are popped, in order."""
    rng = random.Random(seed)
    spec = [(rng.randrange(256), GOOD if rng.random() < 0.6 else rng.choice((PARITY, STOP, BOTH))) for _ in range(30)]
    (clk, dat), want = frames(spec, shift=rng.randrange(DIV), **FASTEST)
    Bench().play(clk, dat).check(want, f"seed {seed}: {said(spec)}")


def test_where_the_program_looks():
    """Measured at CLKDIV 50: an IN takes DAT 50 to 149 clocks after the
    falling edge, 1 to 3 us, and the device holds a bit for 30 us or more
    after it. All 50 alignments of the edge against the tick, by the method of
    tests/test_ps2.py: a period of 3001 clocks."""
    data, times = [0x35, 0xCA, 0x00, 0xFF, 0x1C, 0xF0, 0x5A], dict(high=HIGH[0] + 1, low=LOW[0], before=LATE, idle=IDLE[0] + 48)
    clk, dat = line(*(ps2.frame(byte, **times) for byte in data))
    b = Bench().play(clk, dat).check(data, "seven frames with a period of 3001 clocks")
    first, last = ps2.measure(clk, b.reads)["after_fall"]
    if (len(b.reads), first[0], last[0]) != (77, 50, 149):
        fail(f"measured before: 77 INs from the pin, 50 to 149 clocks after the falling edge. Now {len(b.reads)} INs"
             f" {first[0]} to {last[0]} clocks after it")


# ---- the limits for CLK high and CLK low, and the CLKDIVs they fit

def test_the_limits_in_the_numbers_of_the_header():
    """The counts in the program against the header. CLK high: 35 looks, 2
    ticks apart, the first up to 2 ticks after the level came. So a falling
    edge up to 70 ticks after the rising one is always seen by the last look,
    and one more than 72 ticks after it never. With these, the protocol's
    longest high time, 50 us, is taken from CLKDIV 36 on, and its shortest
    with a lost edge, 90 us, is not up to 62."""
    words = asm.assemble(SOURCE).words
    looks = {label: isa.decode(words[asm.assemble(SOURCE).labels[label]])[2] & 0x7F for label in ("low0", "rose", "lost")}
    assert looks == {"low0": 34, "rose": 34, "lost": 40}
    assert HIGH_LIMIT == (2 * (looks["rose"] + 1), 2 * (looks["rose"] + 1) + 2)
    assert HIGH_LIMIT[0] * SOUND[0] >= HIGH[1] > HIGH_LIMIT[0] * (SOUND[0] - 1)
    assert HIGH_LIMIT[1] * SOUND[1] < 2 * HIGH[0] + LOW[0] <= HIGH_LIMIT[1] * (SOUND[1] + 1)
    assert LOW_LIMIT[0] * SOUND[0] >= LOW[1] and LOW_LIMIT[1] * SOUND[1] < ps2.TABLE_HOST["inhibit"] * US


@pytest.mark.parametrize("ticks, taken", [(HIGH_LIMIT[0], True), (HIGH_LIMIT[1] + 1, False)])
def test_how_long_clk_may_be_high_in_a_frame(ticks, taken):
    """Out of the table on purpose: a device whose clock is high for 70 ticks
    is read at all 50 alignments, and one whose clock is high for 73 at none:
    the program takes every high time for a lost edge. The idle line before
    each frame is 86 ticks, so that the frames after a fault could be read."""
    data = [0x35, 0xCA, 0x5A]
    for shift in range(DIV):
        clk, dat = line(*(ps2.frame(byte, high=ticks * DIV, low=LOW[0], before=LATE, idle=IDLE_LINE[0] * DIV) for byte in data), shift=shift)
        if read(clk, dat) != (data if taken else []):
            fail(f"CLK high for {ticks} ticks inside a frame, {shift} clocks into the tick: the host pops {hexes(read(clk, dat))}")


def stretched(byte, k, ticks, shift):
    """A frame at the fastest clock with CLK low for ticks after the falling
    edge of bit k and DAT as it is for as long, then c3 -> what the host pops."""
    clk, dat = ps2.frame(byte, **FASTEST)
    edge, more = IDLE[0] + k * (HIGH[0] + LOW[0]), ticks * DIV - LOW[0]
    longer = clk[:edge] + [0] * more + clk[edge:], dat[:edge] + [dat[edge]] * more + dat[edge:]
    return read(*line(longer, ps2.frame(0xC3, **FASTEST), shift=shift))


@pytest.mark.parametrize("ticks, taken", [(LOW_LIMIT[0], True), (LOW_LIMIT[1] + 1, False)])
def test_how_long_clk_may_be_low_in_a_frame(ticks, taken):
    """Out of the table on purpose: ff with CLK low for 75 ticks after one of
    its first ten falling edges is read at all 50 alignments, and with 79
    ticks at none: the program takes that for a host and looks for a start
    bit again. The bits that follow in ff are all 1, so none of their edges
    is a start bit, and c3 after it is read either way. After the eleventh
    edge the program does not time CLK low: the last two tests of "a frame
    that the host cuts short"."""
    for k in range(ps2.BITS - 1):
        for shift in range(DIV):
            got, want = stretched(0xFF, k, ticks, shift), ([0xFF] if taken else []) + [0xC3]
            if got != want:
                fail(f"CLK low for {ticks} ticks after the edge of bit {k}, {shift} clocks into the tick: the host pops {hexes(got)},"
                     f" expected {hexes(want)}")


@pytest.mark.parametrize("corner", [c for c in CORNERS if c["high"] == HIGH[1]], ids=[n for n in NAMES if n.startswith("50/")])
def test_the_smallest_clkdiv(corner):
    """At CLKDIV 36 the slowest clock of the table, 50 us high, is read: three
    frames 50 us apart at each alignment of the edge against the tick."""
    data = [0x55, 0x00, 0xFF]
    for shift in range(SOUND[0]):
        clk, dat = line(*(ps2.frame(byte, **corner) for byte in data), shift=shift, div=SOUND[0])
        if read(clk, dat, CLKDIV=SOUND[0]) != data:
            fail(f"CLKDIV {SOUND[0]}, {shift} clocks into the tick: the host pops {hexes(read(clk, dat, CLKDIV=SOUND[0]))}")


def test_one_less_than_the_smallest_clkdiv_loses_a_good_frame():
    """Measured at CLKDIV 35, 50 us high and 50 us low: in three frames the 72
    ticks are over before a falling edge is seen at least once, at every
    seventh alignment tried, and that frame is lost as one with a lost edge
    would be."""
    data, corner = [0x55, 0x00, 0xFF], dict(high=HIGH[1], low=LOW[1], before=LATE)
    for shift in range(0, SOUND[0] - 1, 7):
        got = read(*line(*(ps2.frame(byte, **corner) for byte in data), shift=shift, div=SOUND[0] - 1), CLKDIV=SOUND[0] - 1)
        assert got != data, f"all three read {shift} clocks into the tick"


def pulled(byte, k, low, shift, div, then=0xC3):
    """A frame at the fastest clock with the falling edge of bit k missing and
    low clocks of low time, a PC's pull on CLK right after it, and 300 us
    later a second frame -> what the host pops."""
    times = dict(high=HIGH[0], low=low, before=LATE)
    lost, after = ps2.frame(byte, skip=k, **times), ps2.frame(then, idle=sum(PULL) + 300 * US, pulse=(0, *PULL), **times)
    return read(*line(lost, after, shift=shift, div=div), CLKDIV=div)


@pytest.mark.parametrize("low", [LOW[0], 1531, 1717, 2213, LOW[1]])
def test_the_largest_clkdiv(low):
    """At CLKDIV 62 a lost edge is seen as one at the fastest clock, where it
    leaves CLK high for 90 us. The frame is fe with the edge of one of its 1s
    missing, and a PC pulls CLK low right after it, which is an eleventh edge
    with DAT high: if the program had not seen the lost edge it would push 7e,
    since the parity fits. Each of the seven 1s, every third alignment, and
    five low times, because the place of the program's looks in the tick
    follows from the edges before."""
    for k in range(2, 9):
        for shift in range(0, SOUND[1], 3):
            got = pulled(0xFE, k, low, shift, SOUND[1])
            if got != [0xC3]:
                fail(f"fe without the edge of bit {k - 1}, CLK low for {low} clocks, {shift} clocks into the tick, CLKDIV {SOUND[1]}:"
                     f" the host pops {hexes(got)}, expected c3 alone")


def test_one_more_than_the_largest_clkdiv_lets_a_lost_edge_pass():
    """Measured at CLKDIV 63, with CLK low for 1531 clocks and the edge 43
    clocks into the tick: the 90 us are over before the 72 ticks are, the PC's
    pull counts as the eleventh edge and 7e is pushed for fe. At CLKDIV 62
    the same line gives c3 alone."""
    assert pulled(0xFE, 4, 1531, 43, SOUND[1] + 1) == [0x7E, 0xC3]
    assert pulled(0xFE, 4, 1531, 43, SOUND[1]) == [0xC3]


# ---- a lost clock edge

SOME = (0, 13, 37)              # clocks into the tick


@pytest.mark.parametrize("corner", CORNERS[::3], ids=NAMES[::3])
def test_a_lost_edge_costs_that_frame_alone(corner):
    """The header: one lost edge costs one frame. 1c, then 5a without one of
    its eleven falling edges, then c3 and 77. CLK is high for 160 ticks before
    c3 and for 50 us before the others. The host pops 1c c3 77: nothing for
    5a and nothing wrong. Each of the eleven edges, three alignments, and
    three corners of the table."""
    for k in range(ps2.BITS):
        for shift in SOME:
            made = [ps2.frame(0x1C, **corner), ps2.frame(0x5A, skip=k, **corner), ps2.frame(0xC3, **{**corner, "idle": LATE_FAULT * DIV}),
                    ps2.frame(0x77, **corner)]
            if read(*line(*made, shift=shift)) != [0x1C, 0xC3, 0x77]:
                fail(f"5a without the edge of bit {k}, {shift} clocks into the tick: the host pops {hexes(read(*line(*made, shift=shift)))}")


@pytest.mark.parametrize("k", range(1, 10))
def test_after_a_lost_edge_inside_a_frame_86_ticks_are_enough(k):
    """When the lost edge is one of the eight data bits' or the parity bit's,
    the program sees it there, the rest of the frame keeps it waiting, and the
    next frame is read when CLK was high for 86 ticks before it. All 50
    alignments at the fastest clock. Not the start bit's and not the stop
    bit's edge: after those the fault shows only at the end of the frame, and
    the two shortfall tests below have them."""
    for shift in range(DIV):
        made = [ps2.frame(0x5A, skip=k, **FASTEST), ps2.frame(0xC3, **{**FASTEST, "idle": IDLE_LINE[0] * DIV})]
        if read(*line(*made, shift=shift)) != [0xC3]:
            fail(f"5a without the edge of bit {k}, {shift} clocks into the tick: the host pops {hexes(read(*line(*made, shift=shift)))}")


def test_shortfall_after_a_lost_start_bit_the_next_frame_needs_a_longer_pause():
    """The header: when the lost edge is the start bit's, the program takes
    the next 0 for the start bit, reads from the wrong place to the end of the
    frame and finds the fault 72 ticks after the last edge. A frame 100 us
    after that one is lost with it, at all 50 alignments. Measured: with 157
    us it is lost at some alignment, with 160 us it is read at all. A host
    should lose one frame."""
    def after(us, shift):
        made = [ps2.frame(0x5A, skip=0, **FASTEST), ps2.frame(0xC3, **{**FASTEST, "idle": us * US}), ps2.frame(0x77, idle=LATE_FAULT * DIV, **FASTEST)]
        return read(*line(*made, shift=shift))
    seen = {us: [after(us, shift) for shift in range(DIV)] for us in (100, 157, LATE_FAULT)}
    assert all(got == [0x77] for got in seen[100]), "100 us"
    assert [0x77] in seen[157], "157 us"
    assert all(got == [0xC3, 0x77] for got in seen[LATE_FAULT]), "160 us"


def test_shortfall_after_a_lost_stop_bit_edge_the_next_frame_needs_a_longer_pause():
    """The header: when the lost edge is the stop bit's, the program waits for
    it for 72 ticks after CLK rose for the last time, and only then for the
    idle line. So the next frame is read when CLK was high for 160 ticks
    before it, counted from that rise, and the 86 ticks do not do. At the
    fastest clock the frame would have ended 60 us after the rise: c3 86 us
    after that end, 146 us in all, is lost at all 50 alignments, and with 160
    us in all it is read at all 50, with the device's low time from 30 us up
    in steps of 9 clocks, because the place of the program's looks in the
    tick follows from the edges before. Measured: 158 us are too few at some
    alignment. A host should read the frame 50 us after the one it lost."""
    def after(us, shift, low=LOW[0]):
        times = dict(high=HIGH[0], low=low, before=LATE)
        made = [ps2.frame(0x5A, skip=10, **times), ps2.frame(0xC3, **{**times, "idle": us * US - HIGH[0] - low}),
                ps2.frame(0x77, **{**times, "idle": LATE_FAULT * DIV})]
        return read(*line(*made, shift=shift))
    end = (HIGH[0] + LOW[0]) // US
    assert all(after(end + IDLE_LINE[0], shift) == [0x77] for shift in range(DIV)), "86 us after the end of the frame"
    assert [0x77] in [after(158, shift) for shift in range(DIV)], "158 us"
    for low in range(LOW[0], LOW[0] + 2 * DIV, 9):
        for shift in range(DIV):
            assert after(LATE_FAULT, shift, low) == [0xC3, 0x77], f"160 us, CLK low for {low} clocks, {shift} clocks into the tick"


@pytest.mark.parametrize("byte", [0xFE, 0x35, 0x00, 0xFF, 0x80])
def test_a_lost_edge_and_a_pc_that_pulls_clk_low_after_every_frame(byte):
    """With a PC the pull after the frame is one more falling edge, with DAT
    high. A receiver that counts edges takes it for the eleventh and pushes a
    wrong byte when the parity fits. Here the frame is dropped at each of its
    first ten edges, and the frame after the pull is read. Without the stop
    bit's edge the pull is where that edge was, with DAT high, and the byte
    is pushed, the right one."""
    for k in range(ps2.BITS):
        for shift in SOME:
            lost = ps2.frame(byte, skip=k, **FASTEST)
            after = ps2.frame(0xC3, idle=sum(PULL) + 300 * US, pulse=(0, *PULL), **FASTEST)
            got, want = read(*line(lost, after, shift=shift)), ([byte] if k == 10 else []) + [0xC3]
            if got != want:
                fail(f"{byte:02x} without the edge of bit {k}, then a pull and c3, {shift} clocks into the tick: the host pops"
                     f" {hexes(got)}, expected {hexes(want)}")


# ---- the recordings of two keyboards

PC, ALONE = "ps2_keyboard_asdfgh", "ps2_keyboard_asdfgh_no_inhibit"
KEYS = {PC: bytes.fromhex("1c f0 1c 1b f0 1b 23 f0 23 2b f0 2b 34 f0 34 33 f0 33"),
        ALONE: bytes.fromhex("1c f0 1c 1b 23 f0 1b 2b f0 23 f0 2b 34 f0 34 33 f0 33")}


@pytest.mark.parametrize("name", [PC, ALONE])
def test_a_recording_with_one_clock_edge_taken_out(name):
    """The two recordings of tests/recordings, a keyboard on a PC that pulls
    CLK low after each byte and the same keys on a host that only listens, at
    their full length (mockingbird/player.py). The bytes are the make and
    break codes of the keys A, S, D, F, G and H in scan code set 2. First as
    recorded: all 18 bytes. Then with each of the 198 falling edges that the
    keyboard makes taken out in turn, CLK high through that low time: the
    frame without the edge is lost, the other 17 are read and nothing else is
    pushed, at all 198 places of both. For edges that we took out, not for
    ones that a keyboard lost."""
    taken = recording.read(HERE / "recordings" / f"{name}.sr", "Clock", "Data")
    prog, (first, changes), keys = PROGRAM, taken.lines["Clock"], KEYS[name]
    per = len(changes) // (2 * len(keys))                   # the falling edges of a frame: with a PC one more, its pull
    assert first == 1 and len(changes) == 2 * per * len(keys) and per == (12 if name == PC else 11)

    def pushed(clock):
        on = {prog.pins["CLK"]: player.line(replace(taken, lines={**taken.lines, "Clock": (1, clock)}), "Clock"),
              prog.pins["DAT"]: player.line(taken, "Data")}
        return bytes(player.Player(prog).play(on, player.clock(taken, taken.samples) + 4000 * US).bytes)

    assert pushed(changes) == keys
    for j in range(len(keys)):
        for edge in range(ps2.BITS):
            k = j * per + edge
            got = pushed(changes[:2 * k] + changes[2 * k + 2:])
            assert got == keys[:j] + keys[j + 1:], f"frame {j} without edge {edge}: {got.hex(' ')}"


# ---- a frame that the host cuts short

def cut_short(byte, k, held, keep, shift):
    """A frame at the fastest clock up to the low time of bit k, where the
    host takes CLK and holds it low for held clocks more. The device lets DAT
    go keep clocks into that. When the host lets CLK go, the device waits 50
    us and sends the whole frame again -> what the host pops."""
    clk, dat = ps2.frame(byte, **FASTEST)
    end = IDLE[0] + k * (HIGH[0] + LOW[0]) + LOW[0]
    first = clk[:end] + [0] * held, dat[:end] + [dat[end - 1]] * keep + [1] * (held - keep)
    return read(*line(first, ps2.frame(byte, **FASTEST), shift=shift))


@pytest.mark.parametrize("byte", [0x5A, 0x00, 0xFF])
def test_a_frame_that_the_host_cuts_short(byte):
    """The protocol: a host that pulls CLK low for 100 us or more before the
    eleventh falling edge stops the frame, and the device sends the byte again
    when CLK has been high for 50 us. Here the host takes CLK while it is low
    after the edge of one of the first ten bits, and the byte is popped once.
    CLK is low for 100 us and for 300 us from that edge, and the device lets
    DAT go at once, after 50 us, or not before the host lets CLK go. Three
    alignments. A host that takes CLK while it is high before the eleventh
    edge is the shortfall test below."""
    for k in range(ps2.BITS - 1):
        for held, keep in ((70 * US, 0), (70 * US, 50 * US), (270 * US, 50 * US), (270 * US, 270 * US)):
            for shift in SOME:
                got = cut_short(byte, k, held, keep, shift)
                if got != [byte]:
                    fail(f"{byte:02x} cut short in bit {k} with CLK low for {(LOW[0] + held) // US} us, DAT let go after {keep // US} us,"
                         f" {shift} clocks into the tick: the host pops {hexes(got)}, expected {byte:02x} once")


def test_a_pull_after_the_eleventh_edge_cuts_nothing_short():
    """The protocol again: after the eleventh falling edge the byte is sent,
    and a host that pulls CLK low then gets no second copy from the device.
    The program has pushed it by then: a device that sent it again all the
    same would have it popped twice."""
    assert cut_short(0x5A, 10, 270 * US, 0, 0) == [0x5A, 0x5A]


def cut_high(byte, at, held, keep, shift):
    """A frame at the fastest clock up to at clocks into the high time before
    its eleventh falling edge, where the host takes CLK and holds it low for
    held clocks. The device lets DAT go keep clocks into that. When the host
    lets CLK go, the device waits 50 us and sends the whole frame again, and
    160 us after that c3 -> what the host pops."""
    clk, dat = ps2.frame(byte, **FASTEST)
    end = IDLE[0] + 9 * (HIGH[0] + LOW[0]) + LOW[0] + at
    first = clk[:end] + [0] * held, dat[:end] + [dat[end - 1]] * keep + [1] * (held - keep)
    return read(*line(first, ps2.frame(byte, **FASTEST), ps2.frame(0xC3, **{**FASTEST, "idle": LATE_FAULT * DIV}), shift=shift))


def test_shortfall_a_host_that_stops_the_device_before_the_eleventh_edge():
    """The protocol: stopped before the eleventh falling edge, the device
    sends the byte again. When the host takes CLK in the high time before
    that edge, the program cannot tell its pull from the edge, and it does
    not time CLK low after the eleventh. Measured, 10 to 29 us after CLK
    rose, CLK held for 100 us and for 300 us, three alignments. With DAT high
    three ticks after the pull the byte is pushed, and the device's second
    copy too: popped twice. DAT is high when the stop bit is out, which it is
    from 15 us on here, when the parity bit is a 1, or when the device lets
    DAT go at once. With a parity bit of 0 still on DAT (01, pulled 10 or 14
    us after the rise, DAT kept) the frame counts as one with a stop bit of 0,
    and the second copy, 50 us after the host lets go, is lost in the wait:
    the byte is not popped at all. c3 after it is read. A pull in the first 2
    ticks after CLK rose is taken as CLK still low and the byte popped once;
    that is not pinned here. A host should pop the byte once."""
    for byte in (0x5A, 0x01):
        for at in (10 * US, 14 * US, 16 * US, 20 * US, 29 * US):
            for held in (100 * US, 300 * US):
                for keep in (0, held):
                    for shift in SOME:
                        low = ps2.parity(byte) == 0 and at < 15 * US and keep
                        got, want = cut_high(byte, at, held, keep, shift), ([] if low else [byte, byte]) + [0xC3]
                        if got != want:
                            fail(f"{byte:02x} stopped {at // US} us into the high time before the eleventh edge for {held // US} us,"
                                 f" DAT let go after {keep // US} us, {shift} clocks into the tick: the host pops {hexes(got)},"
                                 f" expected {hexes(want)}")


# ---- the idle line after a fault

@pytest.mark.parametrize("how", [PARITY, STOP], ids=["parity", "stop"])
@pytest.mark.parametrize("ticks", IDLE_LINE)
def test_how_long_the_line_has_to_be_idle(ticks, how):
    """After a frame with a wrong parity bit or a stop bit of 0, the next
    frame is read when CLK was high for 86 ticks before its first falling
    edge, and lost when it was high for 84. The place of the program's looks
    in the tick follows from the edges before, so the device's low time goes
    from 30 us up in steps of 9 clocks, twelve of them, at two alignments. A
    third frame is read either way: it comes 160 ticks after the second,
    because a frame that begins in the last ticks of the wait is read from
    the wrong place."""
    for low in range(LOW[0], LOW[0] + 2 * DIV, 9):
        for shift in (0, 25):
            times = dict(high=HIGH[0], low=low, before=LATE)
            made = [ps2.frame(0x1C, **times, **how), ps2.frame(0x5A, **{**times, "idle": ticks * DIV}), ps2.frame(0xC3, **{**times, "idle": LATE_FAULT * DIV})]
            got, want = read(*line(*made, shift=shift)), ([0x5A] if ticks == IDLE_LINE[0] else []) + [0xC3]
            if got != want:
                fail(f"CLK high for {ticks} ticks after a wrong frame, CLK low for {low} clocks, {shift} clocks into the tick:"
                     f" the host pops {hexes(got)}, expected {hexes(want)}")


def test_the_wait_in_the_numbers_of_the_header():
    """41 looks at CLK, 2 ticks apart, the first less than 2 ticks after CLK
    rose, then four instructions until the program waits for the falling
    edge: 84 ticks of CLK high are never enough and 86 always. At the largest
    CLKDIV that is 107 us, at the smallest 62 us, and the wait is longer than
    the limit for CLK high at any."""
    looks = isa.decode(PROGRAM.words[PROGRAM.labels["lost"]])[2] & 0x7F
    assert IDLE_LINE == (2 * (looks + 1) + 4, 2 * (looks + 1) + 2) and IDLE_LINE[1] > HIGH_LIMIT[1]
    assert (-(-IDLE_LINE[0] * SOUND[1] // US), -(-IDLE_LINE[0] * SOUND[0] // US)) == (107, 62)


def test_the_other_inputs_do_not_matter():
    """The program reads two pins. With every other input high, and with
    every other input low, it reads the same frames."""
    spec = [(0x55, GOOD), (0xAA, PARITY), (0x00, GOOD), (0xFF, STOP), (0x1C, GOOD)]
    (clk, dat), want = frames(spec, **FASTEST)
    for level in (1, 0):
        b = Bench()
        for pin in range(isa.NPINS):
            if pin not in PROGRAM.pins.values():
                b.chip.set_input(pin, level)
        b.play(clk, dat).check(want, f"{said(spec)} with the other inputs at {level}")


@pytest.mark.parametrize("gap", [50, 80])
def test_shortfall_frames_close_together_are_lost_after_a_fault(gap):
    """The price in the header. A frame with a stop bit of 0, then twelve good
    frames with CLK high for 50 us between them, which the protocol allows,
    or for 80: none is read, because CLK is never high for 86 ticks. After
    one pause of that length the next twelve are all read. A host should
    lose none of the good ones."""
    lost = [ps2.frame(0xFF, **FASTEST, stop=0)] + [ps2.frame(0x40 + k, **{**FASTEST, "idle": gap * US}) for k in range(12)]
    after = [ps2.frame(0x60 + k, **{**FASTEST, "idle": (IDLE_LINE[0] * DIV if k == 0 else gap * US)}) for k in range(12)]
    for shift in SOME:
        got = read(*line(*lost, *after, shift=shift))
        assert got == [0x60 + k for k in range(12)], f"{gap} us, {shift} clocks into the tick: {hexes(got)}"


def test_shortfall_a_wrong_byte_when_frames_follow_within_the_limit():
    """The header: below 72 us a wrong byte can be pushed. Measured: 35
    without the edge of its start bit, then 35 and 77, 50 us apart. The
    program takes the first 0 of the data for the start bit, reads on into
    the next frame, since CLK is never high for longer than a frame allows,
    and twice the parity and the stop bit fit: cd is pushed twice. The frame
    after a pause, 12, is read. A host should push nothing for a frame it
    cannot read."""
    made = [ps2.frame(0x35, skip=0, **FASTEST), ps2.frame(0x35, **FASTEST), ps2.frame(0x77, **FASTEST), ps2.frame(0x12, idle=LATE_FAULT * DIV, **FASTEST)]
    for shift in SOME:
        assert read(*line(*made, shift=shift)) == [0xCD, 0xCD, 0x12], f"{shift} clocks into the tick"


# ---- the FIFO, the host, a CLR and the start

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


def test_a_clr_and_a_start_in_the_middle_of_a_frame():
    """A CLR between two frames, and one in the middle of a frame: the program
    begins with the wait for an idle line, so the rest of that frame is passed
    over, and the frame that follows an idle line is read from its start bit.
    The same for a first start in the middle of a frame."""
    b = Bench().play(*frames([(0x1C, GOOD)], **FASTEST)[0])
    b.clr()
    b.play(*frames([(0xF0, GOOD)], **FASTEST)[0]).check([0x1C, 0xF0], "1c, a CLR on the idle line, then f0")
    clk, dat = ps2.frame(0x00, **FASTEST)
    b.play(clk[:len(clk) // 3], dat[:len(clk) // 3])
    b.clr()
    b.play(clk[len(clk) // 3:], dat[len(clk) // 3:])
    b.play(*ps2.wave(ps2.frame(0x5A, **{**FASTEST, "idle": IDLE_LINE[0] * DIV}), tail=16 * DIV + 800))
    b.check([0x1C, 0xF0, 0x5A], "a CLR after four bits of 00, the rest of it, then 5a")
    first = Bench().play(clk[len(clk) // 3:], dat[len(clk) // 3:])
    first.play(*ps2.wave(ps2.frame(0x5A, **{**FASTEST, "idle": IDLE_LINE[0] * DIV}), tail=16 * DIV + 800)).check([0x5A], "a start inside 00, then 5a")


@pytest.mark.parametrize("level", [0, 1])
def test_from_word_0_without_a_clr(level):
    """The header: a reset leaves the engine at word 0, which is not where
    this program begins. Started there without a CLR, with DAT low or high,
    it pushes nothing, comes to the wait for an idle line and reads the
    frames that follow."""
    b = Bench()
    b.e.pc = 0
    b.play([1] * BEGIN * DIV, [level] * 20 * DIV + [1] * (BEGIN - 20) * DIV)
    b.play(*ps2.wave(ps2.frame(0x1C, **FASTEST), ps2.frame(0xF0, **FASTEST), tail=16 * DIV + 800)).check([0x1C, 0xF0], "1c f0 after a start at word 0")


# ---- a byte that the PC sends to the device

def to_device(byte, late, ack, answer_after):
    """The PC sends a byte: CLK low for 120 us, DAT low for the last 5 of them
    and on, the start bit. It lets CLK go, and 100 us later the device clocks
    eleven times at the fastest clock. The PC puts the next bit on DAT late
    clocks after a falling edge. With ack the device holds DAT low at the
    eleventh edge, the acknowledge. Then the device answers fa, when CLK has
    been high for answer_after clocks -> (clk, dat)"""
    high, low = HIGH[0], LOW[0]
    bits = [0] + [byte >> k & 1 for k in range(8)] + [ps2.parity(byte), 1]
    clk = [0] * 120 * US + [1] * 100 * US + ([0] * low + [1] * high) * 11
    dat = [1] * 115 * US + [0] * 105 * US
    for level, after in zip(bits, [*bits[1:], 1]):
        dat += [level] * late + [after] * (low + high - late)
    if ack:
        dat[-low - high - EARLY:-high] = [0] * (EARLY + low)
    return line((clk, dat), ps2.frame(0xFA, **{**FASTEST, "idle": answer_after - high}))


@pytest.mark.parametrize("late", [150, 250, 1000])
def test_a_byte_that_the_pc_sends(late):
    """The header: a byte that the PC sends is read as a frame when the PC
    moves DAT 3 us or more after CLK falls, and dropped at the acknowledge,
    which is a 0 where the stop bit is. The device's answer is read when CLK
    was high for 86 ticks before it and lost with 84. Measured, not the
    protocol: without the acknowledge the PC's byte is a good frame to the
    program and is pushed."""
    for byte in (0xF4, 0xED, 0x00, 0xFF, 0xAA):
        for ticks, want in ((IDLE_LINE[0], [0xFA]), (IDLE_LINE[1], [])):
            got = read(*to_device(byte, late, True, ticks * DIV))
            if got != want:
                fail(f"the PC sends {byte:02x} and moves DAT {late} clocks after the edge, the answer comes after {ticks} ticks:"
                     f" the host pops {hexes(got)}, expected {hexes(want)}")
        assert read(*to_device(byte, late, False, IDLE_LINE[0] * DIV)) == [byte, 0xFA], f"{byte:02x} with no acknowledge"


def test_shortfall_a_pc_that_moves_dat_right_after_the_edge():
    """The header: when the PC moves DAT sooner than 3 us after CLK falls, the
    program reads some of its bits a place early. Measured with DAT 2 us after
    the edge and no acknowledge: fc is pushed for ed. A host should read ed
    or nothing."""
    assert read(*to_device(0xED, 100, False, IDLE_LINE[0] * DIV)) == [0xFC, 0xFA]
