"""Checks for programs/ps2_rx.s, the PS/2 receiver. The program,
mockingbird/ps2.py and these tests were written by Claude (docs/ai-use.md).

The program runs in the model with a host paced like the real port, and a
device from ps2.frame() on its two pins. The chip only listens: it drives no
pad, and every run here checks that.

Expected values come from the protocol as mockingbird/ps2.py has it in TABLE
(Adam Chapweske, "The PS/2 Mouse/Keyboard Protocol") and from the header of
the program. Where a number is only what the program does, the test says
"measured". The device, the decoder and measure() are our own, so the first
tests check them on waveforms written out by hand.

The tests named test_shortfall_... state what the program does today where a
PS/2 host should do better. They pass, and they are not praise. The inhibit
pulse of a PC and the recordings of a real keyboard are in
tests/test_ps2_inhibit.py.

Run alone:   python -m pytest tests/test_ps2.py -q
"""
import random
from bisect import bisect_left
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, ps2

SOURCE = (Path(__file__).resolve().parents[1] / "programs" / "ps2_rx.s").read_text()
CLK, DAT = 1, 2                 # the inputs the header gives the two lines
US = ps2.US
HIGH, LOW, BEFORE, IDLE = ([lo * US, hi and hi * US] for lo, hi, _ in (ps2.TABLE[name] for name in ("high", "low", "before_fall", "idle")))
EARLY, LATE = BEFORE[1], BEFORE[0]      # DAT moves 25 us before the falling edge, the earliest, or 5 us, the latest
FASTEST = dict(high=HIGH[0], low=LOW[0])
# The corners of the table: each high time with each low time, so 16.7 kHz, 10 kHz and both lopsided clocks at
# 12.5 kHz, and DAT as early and as late as it may move. With 30 us high, 25 us before the falling edge is also
# the 5 us after the rising edge that the table asks for.
CORNERS = [dict(high=high, low=low, before=before) for high in HIGH for low in LOW for before in (EARLY, LATE)]
NAMES = [f"{c['high'] // US}/{c['low'] // US} us, DAT {c['before'] // US} us ahead" for c in CORNERS]
DIV = 50                        # the CLKDIV of the header: a tick of 1 us
LIMIT = 750                     # measured: the largest CLKDIV that reads every corner, a tick of 15 us
FAST = 100                      # measured: the shortest half period in clocks that CLKDIV 50 follows, 2 us or 250 kHz


def fail(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def hexes(data):
    return bytes(data).hex(" ") or "nothing"


def stream(data, shift=0, tail=800, **times):
    """These bytes as frames one after the other, each after the idle time of
    the table unless times says more, the first after shift clocks more, and
    both lines high for tail clocks at the end -> (clk, dat). 800 clocks are
    two ticks for the PUSH and three host frames for the pop."""
    return ps2.wave(([1] * shift, [1] * shift), *(ps2.frame(byte, **times) for byte in data), tail=tail)


class Bench:
    """The program in the model, a paced host and the two lines. Per clock:
    .clk and .dat are the levels on the pins; .ins lists the clocks at which
    an IN executed. The clock of an IN is not on the pins: the engine's _exec
    is wrapped here, as tests/test_swd.py does, and model.py stays as it is."""

    def __init__(self, text=SOURCE, frame=model.Host.FRAME, pop=True, **cfg):
        self.prog = asm.assemble(text)
        self.chip = model.Chip()
        self.chip.load(self.prog, **cfg)
        self.chip.start()
        self.e, self.host = self.chip.engines[0], model.Host(self.chip, pop=pop, frame=frame)
        self.clk, self.dat, self.ins, self.on = [], [], [], [None, None]
        execute = self.e._exec

        def watched(word, inp):
            if isa.decode(word)[0] == isa.IN:
                self.ins.append(len(self.chip.trace))
            return execute(word, inp)

        self.e._exec = watched

    def play(self, clk, dat):
        """Put these levels on the two pins, one a clock."""
        set_input, host, chip, on = self.chip.set_input, self.host.clock, self.chip.clock, self.on
        for levels in zip(clk, dat):
            for pin, level in zip((CLK, DAT), levels):
                if level != on[pin - CLK]:
                    set_input(pin, level)
                    on[pin - CLK] = level
            host()
            chip()
        self.clk += clk
        self.dat += dat
        return self

    def clr(self):
        """The host's CLR: the engine starts the program again with empty FIFOs."""
        self.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)

    def wrong(self, want, what, ovf=False):
        """'' when the host has popped exactly these bytes, RX_OVF is as said
        and no pad was ever driven; else what is wrong, in one string."""
        said, got = [], self.host.rx
        if got != list(want):
            k = next((k for k, pair in enumerate(zip(got, want)) if pair[0] != pair[1]), min(len(got), len(want)))
            said.append(f"the host popped {len(got)} bytes for {len(want)} frames and differs from frame {k}:"
                        f" popped {hexes(got[k:k + 12])}, expected {hexes(want[k:k + 12])}")
        if bool(self.e.status() & isa.ST_RX_OVF) != ovf:
            said.append(f"RX_OVF is {'clear' if ovf else 'set'}, status {self.e.status():#04x}")
        if set(self.chip.trace) != {(0, 0)}:
            t = next(t for t, pads in enumerate(self.chip.trace) if pads != (0, 0))
            said.append(f"a receiver drives nothing, and at clock {t} (outputs, enables) are {self.chip.trace[t]}")
        return f"{what}: " + "; ".join(said) if said else ""

    def check(self, want, what, **more):
        if self.wrong(want, what, **more):
            fail(self.wrong(want, what, **more))
        return self


def on_the_wires(clk, dat, want, what):
    """decode() reads the same waveform: these bytes with a right parity and
    stop bit, and no time outside the table."""
    frames = ps2.decode(clk, dat)
    errors = [f"clock {clock}: {text}" for f in frames for clock, text in f.errors]
    flags = [(f.parity_ok, f.stop_ok) for f in frames]
    if [f.byte for f in frames] != list(want) or errors or flags != [(True, True)] * len(frames):
        fail(f"{what}: the decoder reads {len(frames)} frames for {len(want)} bytes, {flags.count((True, True))} with a right"
             f" parity and stop bit, and {len(errors)} errors; the first: {(errors + ['none'])[0]}")


def counted(clk, dat, checked=False, wait=0):
    """What a receiver pushes that passes over a falling edge of CLK with DAT
    high where a frame should begin, and from one with DAT low on does nothing
    but count, eleven edges to a frame, and keeps DAT at the second to the
    ninth. checked: only when parity and stop bit fit, as ps2_rx_parity.s,
    which after a stop bit of 0 looks for no frame before DAT has been high for
    wait clocks. On a clean line that is the protocol. The shortfall tests use
    it on a line that is not clean: it is how the programs behave, not how a
    host should."""
    falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]
    out, n = [], 0
    while n + ps2.BITS <= len(falls):
        if dat[falls[n]]:
            n += 1
            continue
        bits = [dat[t] for t in falls[n:n + ps2.BITS]]
        n += ps2.BITS
        if not checked or sum(bits[1:10]) % 2 and bits[10]:
            out.append(sum(bit << k for k, bit in enumerate(bits[1:9])))
        elif not bits[10]:
            t, high = falls[n - 1] + 1, 0
            while high < wait and t < len(dat):
                high = high + 1 if dat[t] else 0
                t += 1
            n = bisect_left(falls, t)
    return out


# ---- the device, the decoder and measure(), by hand

# One frame of 0x35 written out as (level, microseconds): 50 us of idle line, then CLK low for 40 and high for 35.
# The bits on DAT are 0, then 1 0 1 0 1 1 0 0 (0x35, least significant first), parity 1 for four ones, stop 1,
# each put on the line 10 us before its falling edge, which is 25 us after the rising edge.
BY_HAND_CLK = [(1, 50)] + [(0, 40), (1, 35)] * 10 + [(0, 40), (1, 20)]
BY_HAND_DAT = [(1, 40), (0, 75), (1, 75), (0, 75), (1, 75), (0, 75), (1, 150), (0, 150), (1, 145)]


def levels(runs, us=US):
    return [level for level, time in runs for _ in range(time * us)]


def by_hand(clk=(), dat=()):
    """decode() of the hand-written frame with some runs replaced: {index: (level, us)}"""
    c, d = list(BY_HAND_CLK), list(BY_HAND_DAT)
    for runs, changes in ((c, clk), (d, dat)):
        for k, run in dict(changes).items():
            runs[k] = run
    assert sum(t for _, t in c) == sum(t for _, t in d) == 860
    return ps2.decode(levels(c), levels(d))


def test_frame_by_hand():
    """frame() against levels written out here, with small numbers of clocks:
    the eleven bits, DAT moving before clocks ahead of each falling edge, and
    each thing it can do wrong on purpose."""
    assert [ps2.parity(byte) for byte in (0x00, 0x01, 0x35, 0xFE, 0xFF)] == [1, 0, 1, 0, 1]
    clk, dat = ps2.frame(0x35, high=3, low=2, before=1, idle=4)
    assert clk == [1, 1, 1, 1] + [0, 0, 1, 1, 1] * 10 + [0, 0]
    bits = [0, 1, 0, 1, 0, 1, 1, 0, 0, 1, 1]                # start, 0x35 from bit 0, parity, stop
    assert dat == [1, 1, 1] + [level for bit in bits[:-1] for level in [bit] * 5] + [1, 1, 1]
    assert ps2.frame(0x35, 3, 2, 3, 4)[1] == [1] + [level for bit in bits[:-1] for level in [bit] * 5] + [1] * 5
    assert ps2.frame(0x35, 3, 2, 1, 4, parity_ok=False)[1][-8:] == [0, 0, 0, 0, 0, 1, 1, 1]     # parity 0, stop 1
    assert ps2.frame(0x35, 3, 2, 1, 4, stop=0)[1][-8:] == [1, 1, 1, 1, 1, 0, 0, 0]             # parity 1, stop 0
    assert ps2.frame(0x35, 3, 2, 1, 4, skip=1)[0] == [1, 1, 1, 1] + [0, 0] + [1] * 8 + [0, 0, 1, 1, 1] * 8 + [0, 0]
    assert ps2.frame(0x35, 5, 2, 1, 4, pulse=(1, 2, 1))[0][:13] == [1, 1, 1, 1, 0, 0, 1, 1, 0, 1, 1, 0, 0]
    assert ps2.wave(([1, 0], [1, 1]), ([0], [0]), tail=2) == ([1, 0, 0, 1, 1], [1, 1, 0, 1, 1])


def test_decode_by_hand():
    """decode() on the hand-written frame: the byte, the parity and stop bit,
    the clock of the first falling edge and every time of the table."""
    (f,) = by_hand()
    assert (f.clock, f.byte, f.parity_ok, f.stop_ok, f.errors) == (50 * US, 0x35, True, True, [])
    assert f.bits == [0, 1, 0, 1, 0, 1, 1, 0, 0, 1, 1]
    in_us = {name: (lo / US, hi / US) for name, (lo, hi) in f.times.items()}
    assert in_us == dict(idle=(50, 50), high=(35, 35), low=(40, 40), period=(75, 75), before_fall=(10, 10), after_rise=(25, 25))


@pytest.mark.parametrize("change,clock,text,errors", [
    (dict(clk={7: (0, 29), 8: (1, 46)}), 275 * US, "CLK is low in bit 3 for 29 us, the table has 30 to 50", 1),
    (dict(clk={7: (0, 51), 8: (1, 24)}), 275 * US, "CLK is low in bit 3 for 51 us, the table has 30 to 50", 2),
    (dict(clk={7: (0, 46), 8: (1, 29)}), 321 * US, "CLK is high before bit 4 for 29 us, the table has 30 to 50", 1),
    (dict(dat={0: (1, 46), 1: (0, 69)}), 46 * US, "DAT moves before the falling edge of bit 0 by 4 us, the table has 5 to 25", 1),
    (dict(dat={1: (0, 59), 2: (1, 91)}), 99 * US, "DAT moves before the falling edge of bit 1 by 26 us, the table has 5 to 25", 1),
    (dict(dat={1: (0, 54), 2: (1, 96)}), 94 * US,
     "DAT moves before bit 1, after the rising edge of CLK by 4 us, the table has at least 5", 2),
    (dict(dat={1: (0, 90), 2: (1, 60)}), 130 * US, "DAT moves while CLK is low in bit 1, 5 us after the falling edge", 1),
    (dict(clk={0: (1, 49), 21: (0, 41)}, dat={0: (1, 39), 8: (1, 146)}), 0,
     "CLK is high before the frame for 49 us, the table has at least 50", 1),
    (dict(dat={0: (1, 115), 1: (0, 0)}), 50 * US, "the start bit is 1", 1),
], ids=["low 29", "low 51", "high 29", "DAT 4 ahead", "DAT 26 ahead", "DAT 4 after", "DAT in low", "idle 49", "start 1"])
def test_decode_reports_what_is_outside_the_table(change, clock, text, errors):
    """One thing wrong in the hand-written frame at a time: decode() names it
    with its clock, and reports nothing else but what follows from it: a low
    time of 51 us in a period of 75 leaves a high time of 24, and DAT 4 us
    after the rising edge is 31 us ahead of the falling edge."""
    (f,) = by_hand(**change)
    assert (clock, text) in f.errors and len(f.errors) == errors, f.errors


def test_decode_reports_parity_stop_and_a_short_frame():
    """A parity bit of 0 for 0x35 and a stop bit of 0 are reported and are not
    errors. CLK high for 51 us after bit 3 ends the frame with four bits, and
    what follows is read as a new frame that the end of the capture cuts."""
    (f,) = by_hand(dat={7: (0, 295), 8: (1, 0)})                     # DAT low until the end: parity 0, stop 0
    assert (f.byte, f.parity_ok, f.stop_ok) == (0x35, False, False)
    (f,) = by_hand(dat={7: (0, 225), 8: (1, 70)})           # parity 0, stop 1
    assert (f.byte, f.parity_ok, f.stop_ok, f.errors) == (0x35, False, True, [])
    short, rest = by_hand(clk={8: (1, 51), 21: (0, 24)})
    assert (short.byte, short.bits) == (None, [0, 1, 0, 1])
    assert short.errors == [(315 * US, "CLK is high for 51 us after bit 3: the frame ends with 4 of 11 bits")]
    assert rest.byte is None and rest.errors[-1][1] == "the capture ends after 7 of 11 bits"


def test_the_device_and_the_decoder_agree():
    """Every byte through frame() and decode(), a microsecond to a clock, at
    every corner of the table: the byte, a right parity and stop bit, the
    times that were asked for and no error. Then each thing frame() does wrong
    on purpose, and each time just outside the table, is what decode() says."""
    for c in CORNERS:
        high, low, before = (c[name] // US for name in ("high", "low", "before"))
        frames = ps2.decode(*stream(range(256), tail=60, high=high, low=low, before=before, idle=50), us=1)
        assert [f.byte for f in frames] == list(range(256)) and all(f.parity_ok and f.stop_ok and not f.errors for f in frames)
        want = dict(idle=(50, 50), high=(high, high), low=(low, low), period=(high + low,) * 2, before_fall=(before, before))
        assert all({**f.times, "after_rise": None} == {**want, "after_rise": None} for f in frames), c
        # DAT moves high - before after a rising edge inside a frame, and 50 - before after the one that ends a frame
        assert all(set(f.times.get("after_rise", ())) <= {high - before, 50 - before} for f in frames), c

    def one(**more):
        times = dict(high=30, low=30, before=15, idle=50)
        second = ps2.frame(0xF0, **{**times, "idle": 51})         # 51: an idle line that no high time of a bit can be
        return ps2.decode(*ps2.wave(ps2.frame(0x1C, **{**times, **more}), second, tail=60), us=1)

    assert [(f.byte, f.parity_ok, f.stop_ok) for f in one(parity_ok=False)] == [(0x1C, False, True), (0xF0, True, True)]
    assert [(f.byte, f.parity_ok, f.stop_ok) for f in one(stop=0)] == [(0x1C, True, False), (0xF0, True, True)]
    lost = one(skip=4)
    assert lost[0].byte is None and "the frame ends with 4 of 11 bits" in lost[0].errors[-1][1] and lost[-1].byte == 0xF0
    assert any("CLK is low in bit 4 for 2 us" in text for _, text in one(pulse=(4, 5, 2))[0].errors)
    for more, text in ((dict(high=29), "CLK is high before bit 1 for 29 us"), (dict(low=51), "CLK is low in bit 0 for 51 us"),
                       (dict(before=4), "falling edge of bit 0 by 4 us"), (dict(before=26), "falling edge of bit 0 by 26 us"),
                       (dict(idle=49), "before the frame for 49 us")):
        assert any(text in said for _, said in one(**more)[0].errors), (more, one(**more)[0].errors)


def test_measure_by_hand():
    """measure() on a clock written out here: falling edges at clocks 10 and
    24, rising edges at 18 and 32. An IN at clock 15 took the level of clock
    13: 3 clocks after the edge and 5 before CLK rises. One at 22 took clock
    20, 10 after the edge, when CLK had been high for 2 clocks."""
    clk = [1] * 10 + [0] * 8 + [1] * 6 + [0] * 8 + [1] * 5
    assert ps2.measure(clk, [15, 29, 22]) == dict(after_fall=((3, 15), (10, 22)), before_rise=((-2, 22), (5, 29)))
    assert ps2.measure(clk, [15], looks=0)["after_fall"] == ((5, 15), (5, 15))


# ---- the program

def test_program_header():
    """What the header and the first lines say: 14 words, bits shifted in from
    the left so the first is bit 0, JMP PIN on DAT, a tick of 1 us, CLK on
    input 1 and DAT on input 2, and no instruction that writes a pin."""
    prog = asm.assemble(SOURCE)
    assert (len(prog.words), prog.pins) == (14, dict(CLK=CLK, DAT=DAT))
    assert prog.cfg == dict(SHIFT=isa.SHIFT_IN_RIGHT, JMPPIN=DAT, CLKDIV=DIV)
    assert not [word for word in prog.words if isa.decode(word)[0] in (isa.OUT, isa.SETP)]


def test_an_in_takes_the_level_of_two_clocks_before():
    """Where an IN looks, which measure() relies on. With a new random level
    on DAT every clock, each popped bit is the level DAT had two clocks before
    its IN, the synchroniser's delay, and no other distance fits. Only for the
    first 4 us after the falling edge of a start bit DAT is low, or the program
    would take the edge for an inhibit pulse."""
    clk, _ = stream([0] * 4, **FASTEST)
    rnd = random.Random(1)
    dat = [rnd.getrandbits(1) for _ in clk]
    for fall in [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]][::ps2.BITS]:
        dat[fall:fall + 4 * US] = [0] * 4 * US
    b = Bench().play(clk, dat)

    def read(looks):
        return [sum(dat[t - looks] << k for k, t in enumerate(b.ins[n:n + 8])) for n in range(0, len(b.ins), 8)]

    fits = [looks for looks in range(5) if read(looks) == b.host.rx]
    if len(b.ins) != 32 or fits != [ps2.LOOKS]:
        fail(f"{len(b.ins)} INs ran for 4 frames of 8 data bits, and the popped bytes {hexes(b.host.rx)} are DAT as it was"
             f" {fits} clocks before each IN; expected only {ps2.LOOKS}")


BYTES = [0x00, 0xFF] + [1 << k for k in range(8)] + random.Random(2).sample(range(256), 36)


def test_bytes_at_the_fastest_clock():
    """00, FF, every byte with one bit set and 36 others, back to back at
    16.7 kHz with 50 us between two frames: the host pops each of them."""
    clk, dat = stream(BYTES, **FASTEST)
    on_the_wires(clk, dat, BYTES, "46 frames at 16.7 kHz")
    Bench().play(clk, dat).check(BYTES, "46 frames at 16.7 kHz")


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_corners_of_the_table(corner):
    """Six frames at each corner: three back to back with exactly 50 us of
    idle line, then three with 17 clocks more each, which moves the device
    against the tick."""
    data = [0x55, 0xAA, 0x00, 0xFF, 0x1C, 0xE3]
    clk, dat = ps2.wave(*(ps2.frame(byte, idle=IDLE[0] + (17 if k >= 3 else 0), **corner) for k, byte in enumerate(data)), tail=800)
    what = f"CLK high {corner['high'] // US} us and low {corner['low'] // US} us, DAT {corner['before'] // US} us before the edge"
    on_the_wires(clk, dat, data, what)
    Bench().play(clk, dat).check(data, what)


def test_a_long_pause_between_frames():
    """5 ms of idle line between two frames, 100 times the least."""
    data = [0x1C, 0xF0]
    clk, dat = ps2.wave(ps2.frame(data[0], **FASTEST), ps2.frame(data[1], idle=5000 * US, **FASTEST), tail=800)
    on_the_wires(clk, dat, data, "two frames 5 ms apart")
    Bench().play(clk, dat).check(data, "two frames 5 ms apart")


def test_where_the_program_looks():
    """The header says each bit is read just after a falling clock edge.
    Measured: the IN takes DAT 50 to 99 clocks after the edge, 1.00 to 1.98 us,
    at CLKDIV 50. The WAIT sees the edge at the next tick, up to a tick late,
    and the IN is a tick after it; both go through the synchroniser. The
    earliest DAT may move is 5 us after CLK rises, so with the shortest low
    time of 30 us the level stays for 33.02 us more.

    All 50 alignments of the edge against the tick: CLK is high for 30.02 us,
    one clock more than the least, so every edge of a frame comes a clock
    later in the tick than the one before, and seven frames 50.96 us apart
    put a data bit on every clock of the tick."""
    data, times = [0x35, 0xCA, 0x00, 0xFF, 0x1C, 0xF0, 0x5A], dict(high=HIGH[0] + 1, low=LOW[0], before=LATE, idle=IDLE[0] + 48)
    clk, dat = stream(data, **times)
    on_the_wires(clk, dat, data, "seven frames with a period of 3001 clocks")
    b = Bench().play(clk, dat).check(data, "seven frames with a period of 3001 clocks")
    falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]
    seen = {t % DIV for n in range(0, len(falls), ps2.BITS) for t in falls[n + 1:n + 9]}      # the edges of the data bits
    (nearest, _), (farthest, at) = ps2.measure(clk, b.ins)["after_fall"]
    (left, _), _ = ps2.measure(clk, b.ins)["before_rise"]
    left += ps2.TABLE["after_rise"][0] * US
    if len(seen) != DIV or (nearest, farthest, left) != (50, 99, 1651):
        fail(f"measured before: an IN takes DAT 50 to 99 clocks after the falling edge of CLK, which leaves 1651 clocks before"
             f" DAT may move. Now {nearest} to {farthest} (the IN at clock {at}), which leaves {left}, over"
             f" {len(seen)} of {DIV} alignments")


ALIGNMENTS = (-4, -3, -2, -1, 0, 1, 2, 3, 150, 300, 450, 600)   # where the first falling edge comes in the tick
FEWER = (-1, 0, 250, 500)


def lost_at(div, shifts, **times):
    """The shifts of a single frame against the tick at which the host does
    not pop its byte, at this CLKDIV."""
    byte = 0x35
    return [shift for shift in shifts
            if Bench(CLKDIV=div).play(*stream([byte], shift, tail=8 * div + 800, **times)).wrong([byte], "")]


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_largest_clkdiv(corner):
    """The header says the tick only has to be much faster than the device.
    Measured: CLKDIV 750, a tick of 15 us, reads every corner. From the WAIT
    that sees a falling edge the program takes four ticks to the WAIT for the
    next high time (IN, JMP and the two WAITs), and the first of them can be a
    tick late, so four ticks have to fit in the shortest period of 60 us.

    At 16.7 kHz a frame is tried with its first falling edge on the four
    clocks either side of a tick and at four clocks between: there the period
    is exactly four ticks and every edge of a frame meets the tick alike. The
    other corners are tried at four alignments, and their edges move through
    the tick by themselves. All 750 alignments of all eight corners were run
    once in a scratch copy on 2026-12-22."""
    fastest = (corner["high"], corner["low"]) == (HIGH[0], LOW[0])
    shifts = [(a - IDLE[0]) % LIMIT for a in (ALIGNMENTS if fastest else FEWER)]
    lost = lost_at(LIMIT, shifts, **corner)
    if lost:
        fail(f"measured before: CLKDIV {LIMIT} reads every corner. Now a frame of CLK high {corner['high'] // US} us, low"
             f" {corner['low'] // US} us, DAT {corner['before'] // US} us before the edge is lost when it starts {lost} clocks"
             f" late, of {len(shifts)} alignments tried")


@pytest.mark.parametrize("before", [EARLY, LATE], ids=["DAT 25 us ahead", "DAT 5 us ahead"])
def test_one_more_than_the_largest_clkdiv_loses_a_frame(before):
    """Measured: at CLKDIV 751 and 16.7 kHz the fourth tick can come after the
    next falling edge, and the program waits through a whole period for a
    high time that it has already missed. 32 of the 751 alignments lose the
    frame, all next to each other, so every sixteenth is tried."""
    lost = lost_at(LIMIT + 1, range(0, LIMIT + 1, 16), before=before, **FASTEST)
    if not lost:
        fail(f"measured before: CLKDIV {LIMIT + 1} loses a frame at 16.7 kHz at some alignments. Now none of the 47 tried"
             f" loses it: the largest CLKDIV has moved, measure it again")


def fast(half, shift, data=(0x35, 0xCA, 0x1C)):
    """A device outside the table: CLK high and low for half clocks each, DAT
    moving in the middle of the high time, one period of idle line."""
    return stream(data, shift, high=half, low=half, before=half // 2, idle=2 * half), list(data)


def test_how_fast_a_clock_the_program_follows():
    """A device that leaves the standard. Measured at CLKDIV 50: a clock of
    250 kHz, 2 us high and 2 us low, is read at all 50 alignments, fifteen
    times the fastest clock of the table. One clock less each, and most
    alignments lose bytes: four ticks no longer fit in a period."""
    for shift in range(DIV):
        (clk, dat), data = fast(FAST, shift)
        Bench().play(clk, dat).check(data, f"measured before: a half period of {FAST} clocks is read. Now, {shift} clocks late")
    lost = [shift for shift in range(DIV) if Bench().play(*fast(FAST - 1, shift)[0]).wrong(fast(FAST - 1, shift)[1], "")]
    if not lost:
        fail(f"measured before: a half period of {FAST - 1} clocks loses bytes at CLKDIV 50. Now all 50 alignments are read:"
             f" the fastest clock has moved, measure it again")


def test_a_full_rx_fifo_drops_the_byte_and_sets_rx_ovf():
    """The header: a full RX FIFO drops the byte and sets RX_OVF, as in
    uart_rx.s. The host pops nothing for seventeen frames: sixteen bytes
    wait, the seventeenth is gone and RX_OVF is set. Then it pops, and the
    four frames that follow are read right, so the program kept its place."""
    data = [0x40 + k for k in range(isa.FIFO_DEPTH + 5)]
    b = Bench(pop=False).play(*stream(data[:isa.FIFO_DEPTH], **FASTEST))
    full = isa.ST_RX_VALID | isa.ST_RX_FULL | isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY
    if (list(b.e.rx), b.e.status()) != (data[:isa.FIFO_DEPTH], full):
        fail(f"after 16 frames with no pop the RX FIFO holds {hexes(b.e.rx)} and the status is {b.e.status():#04x}; expected"
             f" the 16 bytes sent and {full:#04x}: full, no overflow, waiting for CLK")
    b.play(*stream(data[isa.FIFO_DEPTH:isa.FIFO_DEPTH + 1], **FASTEST))
    if (list(b.e.rx), b.e.status()) != (data[:isa.FIFO_DEPTH], full | isa.ST_RX_OVF):
        fail(f"after a 17th frame the RX FIFO holds {hexes(b.e.rx)} and the status is {b.e.status():#04x}; expected the first"
             f" 16 bytes and {full | isa.ST_RX_OVF:#04x}: the 17th dropped, RX_OVF set, and the engine waiting for CLK again")
    b.host.pop = True
    b.play(*stream(data[isa.FIFO_DEPTH + 1:], **FASTEST))
    b.check(data[:isa.FIFO_DEPTH] + data[isa.FIFO_DEPTH + 1:], "16 bytes kept, one dropped, four more frames", ovf=True)


@pytest.mark.parametrize("frame", [1000, 30001])
def test_a_host_that_is_late(frame):
    """A host that pops one byte every 1000 or 30001 clocks, where the port
    can do one every 196. A frame takes 34000 clocks at the fastest, so
    nothing is lost."""
    data = [0x1C, 0xF0, 0x5A, 0x00, 0xFF, 0x35]
    b = Bench(frame=frame).play(*stream(data, tail=3 * frame, **FASTEST))
    b.check(data, f"a host with one frame every {frame} clocks")


# ---- the shortfalls

AFTER = [0x1C, 0x70, 0x5A, 0x00, 0x35, 0xCA, 0x12, 0x61, 0x2B, 0x4D, 0x06]    # none reads the same a bit late


@pytest.mark.parametrize("more,flags", [(dict(parity_ok=False), (False, True)), (dict(stop=0), (True, False))],
                         ids=["parity", "stop"])
def test_shortfall_a_wrong_parity_or_stop_bit_is_pushed_like_a_right_one(more, flags):
    """Shortfall. The program looks at DAT in neither the parity bit nor the
    stop bit (programs/ps2_rx_parity.s does), so a frame with the wrong parity bit, or
    with a stop bit of 0, is pushed like any other. decode() reports it on
    the same wires. A host that wants the check has to do without it."""
    data = [0x1C, 0xE0, 0x5A]
    clk, dat = ps2.wave(*(ps2.frame(byte, **FASTEST, **(more if k == 1 else {})) for k, byte in enumerate(data)), tail=800)
    read = [(f.byte, f.parity_ok, f.stop_ok) for f in ps2.decode(clk, dat)]
    assert read == [(0x1C, True, True), (0xE0, *flags), (0x5A, True, True)], read
    Bench().play(clk, dat).check(data, f"a frame with {more} between two good ones")


def test_shortfall_a_lost_clock_edge_puts_the_program_out_of_step():
    """Shortfall. The program counts the edges inside a frame and has no
    timeout. One frame with an edge left out, and from then on it looks for a
    start bit inside the frames and takes the first 0 it meets there for one.
    Eleven frames are tried, with 2 ms of idle line among them: every byte is
    popped wrong, and no idle time brings the program back. The first ones are
    a frame late and one bit out of step, bits 1 to 7 with the parity bit on
    top; then it meets a 1, passes over it and is out of step by more. A CLR
    while the lines are idle brings it back. So does a frame with nothing but
    1s from the bit it looks at to the end, as every FF is."""
    good, again = [0x1C, 0xF0], [0xE0, 0x1C, 0xF0]
    lost = ps2.frame(0x5A, skip=4, **FASTEST)
    line = ps2.wave(*(ps2.frame(byte, **FASTEST) for byte in good), lost,
                    *(ps2.frame(byte, idle=IDLE[0] + (2000 * US if k == 5 else 0), **FASTEST) for k, byte in enumerate(AFTER)),
                    tail=800)
    one_bit_out = [byte >> 1 | ps2.parity(byte) << 7 for byte in AFTER[:4]]
    want = [*good, 0xAA, *one_bit_out, 0xCD, 0x79, 0x62, 0x4C, 0x65, 0x9A]
    assert counted(*line) == want and not set(want[2:]) & set(AFTER), "the test's own arithmetic"
    b = Bench().play(*line).check(want, "two frames, one with the falling edge of bit 3 left out, eleven more")
    b.clr()
    b.host.rx.clear()
    b.play(*stream(again, **FASTEST)).check(again, "three frames after a CLR on an idle line")
    line = ps2.wave(lost, *(ps2.frame(byte, **FASTEST) for byte in [*AFTER[:2], 0xFF, *again]), tail=800)
    assert counted(*line) == [0xAA, *one_bit_out[:2], *again], "the test's own arithmetic: every edge of the ff is passed over"
    Bench().play(*line).check([0xAA, *one_bit_out[:2], *again], "one with an edge left out, two frames, ff, three more")


def test_shortfall_a_short_pulse_on_clk_costs_a_frame():
    """Shortfall. A low pulse of 2 us on CLK, in the high time before bit 3, is
    one more edge to the program: the 30 us of the table are not checked. The
    byte of that frame is popped wrong. The five after it are read right: the
    stop bit of the frame comes as a twelfth edge, with DAT high, and the
    program passes over it as over an inhibit pulse.

    2 us are two ticks, so a tick falls inside the pulse wherever it comes;
    this is run at one alignment. A shorter pulse is seen at some."""
    good, after = [0x1C, 0xF0], AFTER[:5]
    line = ps2.wave(*(ps2.frame(byte, **FASTEST) for byte in good), ps2.frame(0x5A, pulse=(4, 5 * US, 2 * US), **FASTEST),
                    *(ps2.frame(byte, **FASTEST) for byte in after), tail=800)
    want = [*good, 0xB2, *after]                        # 5a with bit 2 taken twice: 0 1 0 0 1 1 0 1 from bit 0
    assert counted(*line) == want, "the test's own arithmetic"
    Bench().play(*line).check(want, "two frames, one with a pulse of 2 us on CLK, five more")
