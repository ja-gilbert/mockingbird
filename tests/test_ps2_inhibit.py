"""A PC's inhibit pulse and the two PS/2 receivers, programs/ps2_rx.s and
programs/ps2_rx_parity.s. The programs and these tests were written by Claude
(docs/ai-use.md). The recordings were not made here: they are of real
keyboards, from the sigrok project (tests/recordings/README.md).

After a byte the PC holds CLK low, so that the device waits with the next one.
IBM's book on the PS/2 has it so ("Personal System/2 Hardware Interface
Technical Reference - Common Interfaces", 1991, chapter "Keyboard/Auxiliary
Device Controller", https://www.ardent-tool.com/docs/pdf/ibm_hitrc07.pdf, read
on 12-28 as the text that comes with the scan): "The system can hold the
'clock' signal inactive to inhibit the next transmission" (page 13), and that
it does so more than 0 and up to 50 us after clock 11 (T5 on page 14). When
CLK is high by then, this is one more falling edge, with DAT high. It belongs
to no frame, and a receiver has to read the frames before and after it as if
it were not there.

The device, the bench and the corners of the protocol's table are those of
tests/test_ps2.py. Where a number is only what the programs do, the test says
"measured". The tests named test_shortfall_... state what the programs do
where a receiver should do better.

Run alone:   python -m pytest tests/test_ps2_inhibit.py -q
"""
import os
import random
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import replace
from functools import cache
from pathlib import Path

import pytest

from mockingbird import asm, player, ps2, recording
from test_ps2 import CORNERS, DIV, EARLY, FASTEST, IDLE, LATE, NAMES, US, counted
from test_ps2_parity import QUICK, WAIT, Bench, to_device

HERE = Path(__file__).resolve().parent
PROGRAMS = {name: (HERE.parent / "programs" / f"{name}.s").read_text() for name in ("ps2_rx", "ps2_rx_parity")}
LARGEST = {"ps2_rx": 750, "ps2_rx_parity": 583}         # the largest CLKDIV of each header
PC, ALONE = "ps2_keyboard_asdfgh", "ps2_keyboard_asdfgh_no_inhibit"
# The keys A, S, D, F, G and H, each pressed (one byte) and let go (F0 and that byte), in the order of each recording:
# the bytes that sigrok's own tests have for the two files (sigrok-test at fc52cda196a4ee9fa536393dacd58eacde1f0754,
# decoder/test/ps2/*.output, read on 12-28).
KEYS = {PC: bytes.fromhex("1c f0 1c 1b f0 1b 23 f0 23 2b f0 2b 34 f0 34 33 f0 33"),
        ALONE: bytes.fromhex("1c f0 1c 1b 23 f0 1b 2b f0 23 f0 2b 34 f0 34 33 f0 33")}
SIGROK = shutil.which("sigrok-cli")
QUICK = {**QUICK, "idle": IDLE[0]}                      # six times the fastest clock, but the idle time of the table
both = pytest.mark.parametrize("name", PROGRAMS)


def play(name, *parts, **cfg):
    """One of the programs on these parts of a line, one after the other."""
    return Bench(PROGRAMS[name], **cfg).play(*ps2.wave(*parts, tail=max(800, 8 * cfg.get("CLKDIV", 0))))


def edges(clk):
    """-> (the clocks at which CLK falls, those at which it rises)"""
    return [[t for t in range(1, len(clk)) if (clk[t - 1], clk[t]) == way] for way in ((1, 0), (0, 1))]


def pulse(gap, hold):
    """The PC pulls CLK low gap clocks after it rose from clock 11, for hold
    clocks. With no gap clock 11 is only longer. DAT stays high."""
    return [1] * gap + [0] * hold, [1] * (gap + hold)


def cut(byte, n, high, hold=100 * US):
    """A frame that the PC stops after n of its falling edges, by holding CLK
    low: from the high time before the next one on, 2 us ahead of it, or from
    the low time on. The device sees that and lets go of DAT 5 us later."""
    clk, dat = ps2.frame(byte, **QUICK)
    falls = edges(clk)[0]
    at = falls[n] - 2 * US if high else falls[n - 1] + 2 * US
    return clk[:at] + [0] * hold, dat[:at] + [dat[at]] * 5 * US + [1] * (hold - 5 * US)


# ---- the recordings

@cache
def recorded(name):
    """One of the two recordings -> (clk, dat). Pauses with both lines high are
    cut to 100 us, more than any high time inside a frame."""
    return tuple(recording.play(recording.read(HERE / "recordings" / f"{name}.sr", "Clock", "Data"), "Clock", "Data", pause=100 * US))


def test_what_the_recordings_have_on_the_wires():
    """With a PC: 18 frames, and after each one more low pulse, with DAT high.
    It begins 0.66 to 0.80 us after CLK rose from clock 11 and lasts 240 us
    after an F0 and 502 to 508 us after any other byte. Without these pulses
    decode() reads the 18 bytes, each with the right parity and stop bit, and
    finds one thing outside the table: clock 11 is low for up to 50.3 us and
    not 50. Without a PC: 18 frames, no edge more, all as in the table."""
    clk, dat = recorded(PC)
    falls, rises = edges(clk)
    assert len(falls) == len(rises) == 18 * 12
    pulses = [(rises[k - 1], falls[k], rises[k]) for k in range(11, len(falls), 12)]
    for byte, (before, start, end) in zip(KEYS[PC], pulses):
        shortest, longest = (239, 241) if byte == 0xF0 else (502, 508)
        assert 33 <= start - before <= 40 and shortest * US <= end - start <= longest * US, (byte, start - before, end - start)
        assert set(dat[before:end]) == {1}
    clean = list(clk)
    for _, start, end in pulses:
        clean[start:end] = [1] * (end - start)
    for name, lines, outside in ((PC, (clean, dat), 18), (ALONE, recorded(ALONE), 0)):
        frames = ps2.decode(*lines)
        assert bytes(f.byte for f in frames) == KEYS[name] and all(f.parity_ok and f.stop_ok for f in frames)
        said = [text for f in frames for _, text in f.errors]
        assert len(said) == outside and all(re.match(r"CLK is low in bit 10 for 50\.[0-3]\d? us, the table", text) for text in said), said


def test_how_long_dat_is_high_before_a_frame_in_the_recordings():
    """After a stop bit of 0 programs/ps2_rx_parity.s reads no frame until DAT
    has been high for 1.2 ms, and the protocol lets a device begin 50 us after
    a frame. Measured on the two recordings, with no pause cut: before each of
    the 17 frames that follow another one, DAT is high for 1.78 ms or more with
    a PC, which holds CLK low for 0.24 or 0.5 ms of that, and for 2.28 ms or
    more without. So the keyboards of these two recordings leave the wait
    room, with keys typed by hand. That is two recordings and no promise of
    the protocol. Neither has a key that is held down, and there is none of
    a PS/2 mouse."""
    for name, shortest in ((PC, 1779.2), (ALONE, 2283.6)):
        taken = recording.read(HERE / "recordings" / f"{name}.sr", "Data")
        first, changes = taken.lines["Data"]
        assert first == 1
        high = [(fall - rise) * 1e6 / taken.rate for rise, fall in zip(changes[1::2], changes[2::2])]
        between = [us for us in high if us > 1000]      # inside a frame DAT is high for ten bits at the most, 1 ms
        assert len(between) == 17 and round(min(between), 1) == shortest, (name, len(between), min(between))
        assert max(us for us in high if us <= 1000) < 300 and shortest > WAIT[1] * DIV / US


@both
@pytest.mark.parametrize("line", [PC, ALONE])
def test_the_recordings_of_a_keyboard(name, line):
    """Each program reads all 18 bytes of each recording."""
    play(name, recorded(line)).check(KEYS[line], f"the recording {line}")


# (frames lost from the one without the edge on, wrong bytes pushed for them): at how many of the 198 places. Measured.
WITHOUT_AN_EDGE = {
    ("ps2_rx", PC): {(0, 0): 56, (1, 0): 1, (1, 1): 86, (2, 2): 9, (3, 2): 1, (7, 6): 1, (9, 8): 1, (10, 9): 1, (11, 10): 10, (12, 11): 10,
                     (13, 12): 1, (14, 13): 10, (15, 14): 1, (16, 15): 10},
    ("ps2_rx", ALONE): {(18 - j, 17 - j): 11 for j in range(18)},
    ("ps2_rx_parity", PC): {(0, 0): 43, (1, 0): 68, (1, 1): 32, (2, 0): 53, (3, 1): 2},
    ("ps2_rx_parity", ALONE): {(1, 0): 11, (2, 0): 185, (3, 1): 2},
}
# The same with a PC and ticks of half the length, CLKDIV 25, at which the programs see every pull of the PC. Measured.
WITH_HALF_THE_TICK = {
    "ps2_rx": {(0, 0): 74, (1, 0): 1, (1, 1): 116, (3, 2): 1, (3, 3): 1, (5, 5): 1, (6, 6): 1, (8, 8): 1, (9, 9): 1, (11, 11): 1},
    "ps2_rx_parity": {(0, 0): 54, (1, 0): 95, (1, 1): 42, (2, 0): 5, (3, 1): 2},
}
MISSED = 2, 4, 6, 7, 11                                 # the frames of the recording after which the programs do not see the PC's pull


@both
@pytest.mark.parametrize("line", [PC, ALONE])
def test_a_recording_with_one_clock_edge_taken_out(name, line):
    """Each of the 198 falling edges that the keyboard makes in a recording,
    eleven in each of 18 frames, taken out in turn: CLK stays high through that
    low time. Everything else is as recorded, at the recording's full length
    with no pause cut (mockingbird/player.py). The frames before are read each
    time. Counted from the frame without the edge: how many frames are lost,
    up to the last one that is not pushed as it was sent, and how many bytes
    are pushed for them. Measured, for edges that we took out and not for ones
    that a keyboard lost.

    Without a PC. ps2_rx.s never gets back, at all 198 places: no frame from
    the one without the edge on is pushed as it was sent, and for them it
    pushes one byte fewer than there are frames, each made of the end of one
    frame and the beginning of the next. ps2_rx_parity.s pushes nothing wrong
    at 196 places: it loses that frame and the next at 185, and that frame
    alone at the 11 of the last frame, which has no next. At the other two
    the edge of a start bit is gone and the first 0 after it is taken for it:
    three frames lost and one wrong byte, 63, pushed.

    With a PC, whose pull after each frame is one more edge. A program that
    sees it counts it as the eleventh and is in step again for the next
    frame, but what it read is the frame with its bits moved by one.
    ps2_rx_parity.s pushes that byte when the parity fits: the right byte at
    43 places, at each of which every bit from the lost edge on is a 1, and a
    wrong byte in the frame's place at 32. At 68 it drops the frame alone.
    ps2_rx.s pushes a wrong byte in the frame's place at 86 places and the
    right one at 56, and drops the frame at one.

    At the other 55 places neither program is in step for the next frame.
    ps2_rx_parity.s drops that frame and the next at 53 and pushes a wrong
    byte and loses three at two; ps2_rx.s is out of step for 2 to 16 frames.
    There are two causes. The first is the tick. In the recording CLK is high
    for 16 to 19 samples at 24 MHz, 0.67 to 0.79 us, between the stop bit's
    clock and the PC's pull. That is less than a tick of 1 us, and a program
    that does not look in that time takes the pull for the low time of the
    stop bit's clock: the start bit of the next frame is its eleventh edge.
    It is so after five of the 18 frames here, 2, 4, 6, 7 and 11, and those
    are 50 of the 55 places, every edge of the five frames but the stop
    bit's. Which frames they are follows from when the program was started.
    The second cause is the start bit's edge of a byte that begins with a 1:
    1b, 23, 2b and 33, seven frames that have a next one. The edges with DAT
    high are passed over as a pull is, the first 0 is taken for the start
    bit, and more than one edge is missing then. Two of those seven places
    are in frames 6 and 11, so the two causes share them.

    The second table holds that. With CLKDIV 25, ticks of 0.5 us, the
    programs see every pull, and of the 55 places the seven of the second
    cause are left. That is less than the 42 that the header of
    ps2_rx_parity.s asks for, because its wait is then too short for the 1s
    of a slow byte; this keyboard is not slow, and the number is here only to
    show the cause."""
    taken = recording.read(HERE / "recordings" / f"{line}.sr", "Clock", "Data")
    prog, (first, changes), keys = asm.assemble(PROGRAMS[name]), taken.lines["Clock"], KEYS[line]
    per = len(changes) // (2 * len(keys))                   # the falling edges of a frame: with a PC one more, its pull
    assert first == 1 and len(changes) == 2 * per * len(keys) and per == (12 if line == PC else 11)

    def pushed(clock, **cfg):
        on = {prog.pins["CLK"]: player.line(replace(taken, lines={**taken.lines, "Clock": (1, clock)}), "Clock"), prog.pins["DAT"]: player.line(taken, "Data")}
        return bytes(player.Player(prog, **cfg).play(on, player.clock(taken, taken.samples) + 4000 * US).bytes)

    def costs(**cfg):
        """-> {(frame, edge): (frames lost, bytes pushed for them)} with that edge taken out"""
        assert pushed(changes, **cfg) == keys
        cost = {}
        for j in range(len(keys)):
            for edge in range(ps2.BITS):
                k = j * per + edge
                got = pushed(changes[:2 * k] + changes[2 * k + 2:], **cfg)
                assert got[:j] == keys[:j], f"frame {j} without edge {edge}: the frames before it are read as {got[:j].hex(' ')}"
                rest, after, back = got[j:], keys[j:], 0
                while back < min(len(rest), len(after)) and rest[-1 - back] == after[-1 - back]:
                    back += 1
                cost[j, edge] = len(after) - back, len(rest) - back
        return cost

    cost = costs()
    assert dict(Counter(cost.values())) == WITHOUT_AN_EDGE[name, line], sorted(Counter(cost.values()).items())
    if line == PC:
        high = [changes[2 * (j * per + ps2.BITS)] - changes[2 * (j * per + ps2.BITS) - 1] for j in range(len(keys))]
        assert taken.rate == 24_000_000 and (min(high), max(high)) == (16, 19), "CLK is high for 16 to 19 samples before the PC pulls it low"
        ones = {j for j in range(len(keys) - 1) if keys[j] & 1}                    # a first data bit of 1, and a next frame
        two = {place for place, (lost, _) in cost.items() if lost > 1}
        assert two == {(j, edge) for j in MISSED for edge in range(ps2.BITS - 1)} | {(j, 0) for j in ones}
        assert len(two) == 55 and len(ones) == 7 and ones & set(MISSED) == {6, 11}
        half = costs(CLKDIV=DIV // 2)
        assert dict(Counter(half.values())) == WITH_HALF_THE_TICK[name], sorted(Counter(half.values()).items())
        assert {place for place, (lost, _) in half.items() if lost > 1} == {(j, 0) for j in ones}


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_same_bytes():
    """sigrok's ps2 decoder on the file itself. The one in Ubuntu, of
    libsigrokdecode 0.5.3, reads the recording with a PC. On the other it loses
    its place, because it takes for granted that one more edge follows each
    frame; sigrok repaired that later (commit 4370348 of 2019-12-21). KEYS says
    where the bytes of that recording come from."""
    said = subprocess.run([SIGROK, "-i", str(HERE / "recordings" / f"{PC}.sr"), "-P", "ps2:clk=Clock:data=Data",
                           "-A", "ps2=word:parity-ok:parity-err"],
                          capture_output=True, text=True, timeout=60, env={**os.environ, "PYTHONWARNINGS": "ignore"})
    want = [text for byte in KEYS[PC] for text in (f"ps2-1: Data: {byte:02x}", "ps2-1: Parity OK")]
    assert (said.stdout.splitlines(), said.stderr) == (want, "")


# ---- pulses of our own

@both
def test_a_pulse_of_any_place_and_length(name):
    """After each of 24 frames: a pulse that begins 0, 1 or 35 clocks, 5 us or
    50 us after clock 11 and lasts 60, 100, 240 or 505 us, each with each; one
    that begins after 1 ms; two pulses; ten; one of 5 ms. One more comes before
    the first frame. The next frame begins 50 us after a pulse, the least that
    the table has."""
    pulses = [[(gap, hold * US)] for gap in (0, 1, 35, 5 * US, 50 * US) for hold in (60, 100, 240, 505)]
    pulses += [[(1000 * US, 100 * US)], [(35, 100 * US)] * 2, [(5 * US, 60 * US)] * 10, [(35, 5000 * US)]]
    data = random.Random(3).sample(range(256), len(pulses)) + [0x5A]
    parts = [part for byte, after in zip(data, pulses) for part in (ps2.frame(byte, **QUICK), *(pulse(*p) for p in after))]
    play(name, pulse(100, 100 * US), *parts, ps2.frame(data[-1], **QUICK)).check(data, "25 frames with pulses between them")


@both
@pytest.mark.parametrize("k", [0, 3, 5, 6], ids=lambda k: NAMES[k])
def test_pulses_at_the_corners_of_the_table(name, k):
    """Three frames and a pulse after each, 0.7 us, 1 clock and 50 us after
    clock 11, at four corners of the protocol's times: each value of a time
    meets each value of the others. test_ps2.py has all eight without pulses."""
    data, pulses = [0xAA, 0x55, 0x1C], [(35, 100 * US), (1, 60 * US), (50 * US, 100 * US)]
    parts = [part for byte, p in zip(data, pulses) for part in (ps2.frame(byte, **CORNERS[k]), pulse(*p))]
    play(name, *parts, ps2.frame(0xE3, **CORNERS[k])).check([*data, 0xE3], "four frames with a pulse between them")


@both
def test_every_alignment_of_a_pulse(name):
    """Fifty frames, each followed by a pulse of 100.02 us, so that the start
    of a frame and of a pulse comes at each of the 50 clocks of a tick.
    Measured: the program takes DAT for the start bit 50 to 99 clocks after the
    falling edge, as an IN does for a data bit."""
    data = random.Random(4).sample(range(256), DIV)
    parts = [part for byte in data for part in (ps2.frame(byte, **QUICK), pulse(37, 100 * US + 1 + (-37) % DIV))]
    b = play(name, *parts).check(data, "fifty frames with a pulse after each")
    falls = edges(b.clk)[0]
    starts, begins = falls[::12], falls[11::12]
    assert len({t % DIV for t in starts}) == len({t % DIV for t in begins}) == DIV
    looks = [min(t for t in b.jumps if t - ps2.LOOKS >= fall) - ps2.LOOKS - fall for fall in starts]
    assert (min(looks), max(looks)) == (50, 99), looks


@both
@pytest.mark.parametrize("before", [EARLY, LATE], ids=["DAT 25 us ahead", "DAT 5 us ahead"])
def test_pulses_at_the_largest_clkdiv(name, before):
    """At the largest CLKDIV of the header and 16.7 kHz: the look at the start
    bit comes up to two ticks after the edge, 30 us at 750, and DAT may move
    35 us after it. The first pulse comes 50 us after clock 11 and is an edge
    to the program at every alignment. The second comes after 0.7 us, before
    the program waits for CLK high again: to the program clock 11 is longer.
    Tried at every 250th clock of the tick. All alignments of all eight
    corners, with such pulses after each frame and without, were run once in a
    scratch copy on 12-28, the model's engine stepped tick by tick."""
    div, times = LARGEST[name], dict(before=before, **FASTEST)
    for shift in range(0, div, 250):
        parts = ([1] * shift, [1] * shift), ps2.frame(0x55, **times), pulse(50 * US, 100 * US), ps2.frame(0xAA, **times), pulse(35, 100 * US)
        play(name, *parts, ps2.frame(0x1C, **times), CLKDIV=div).check([0x55, 0xAA, 0x1C], f"CLKDIV {div}, {shift} clocks late")


# ---- what the headers say of a line that is not as it should be

QUIET = [1] * 1300 * US, [1] * 1300 * US                # an idle line, longer than the wait of ps2_rx_parity.s


@both
@pytest.mark.parametrize("seed", [21, 22])
def test_any_edges_are_read_as_the_headers_say(name, seed):
    """Sixty things on a line, drawn from a seed: good frames, with an inhibit
    pulse or without, frames with an edge lost or with a pulse of 2 us too many,
    frames that the PC cuts short, bytes from the PC, and idle lines. The
    headers say that an edge with DAT high begins no frame, that eleven edges
    from one with DAT low are a frame, whatever comes between them, and that
    ps2_rx_parity.s waits for an idle line after a stop bit of 0. counted() is
    that, and the program pops the same."""
    rng = random.Random(seed)

    def thing():
        byte, n = rng.randrange(256), rng.randrange(1, 11)
        good, faults = ps2.frame(byte, **QUICK), [lambda: ps2.frame(byte, **QUICK, skip=n), lambda: ps2.frame(byte, **QUICK, pulse=(n, 75, 2 * US)),
                                                  lambda: cut(byte, n, rng.random() < 0.5),
                                                  lambda: to_device(byte, 5 * US, rng.random() < 0.5, **QUICK)]
        return rng.choice([lambda: good, lambda: ps2.wave(good, pulse(5 * US, 100 * US)), rng.choice(faults), lambda: QUIET])()

    b = play(name, *(thing() for _ in range(60)))
    want = counted(b.clk, b.dat, checked=name == "ps2_rx_parity", wait=WAIT[1] * DIV)
    assert len(want) > 9, "too few frames read to say anything"
    b.check(want, f"seed {seed}: sixty things on a line")


def test_what_one_edge_costs_for_every_byte():
    """The headers on one edge too many and one too few, for each of the 256
    bytes and at each place, with counted(), which the test before holds
    against the programs. A bit is four clocks here.

    ps2_rx.s: one too many inside a frame, with DAT before or after its change,
    and the next frames are read. One too few, and then the same byte again and
    again: thirty frames later it is still read wrong. FF is the one byte that
    is read, because from any of its bits to the end all are 1.

    ps2_rx_parity.s, where the wait is twelve bits, 1.2 ms at the slowest clock:
    one too few costs that frame and those that follow it at once, nothing wrong
    is pushed, and after an idle line all is read. One too many: after an idle
    line all is read. But when the edge of the start bit itself is lost, the
    first 0 after it is taken for the start. With the same byte again and again,
    an idle line before each, 127 of the 256 bytes are then pushed wrong for as
    long as they repeat."""
    times, wait = dict(high=3, low=1), 48
    soon, late = ([ps2.frame(byte, before=1, idle=idle, **times) for byte in (0x1C, 0xF0)] for idle in (3, wait + 1))
    never, still = set(), set()
    for byte in range(256):
        for k in range(1, 11):
            short = ps2.frame(byte, before=1, idle=3, skip=k, **times)
            assert counted(*ps2.wave(short, *soon, *late), True, wait) == [0x1C, 0xF0], (byte, k)
            for before in (1, 2):
                line = ps2.frame(byte, before=before, idle=3, pulse=(k, 1, 1), **times)
                assert counted(*ps2.wave(line, *soon))[1:] == [0x1C, 0xF0], (byte, k, before)
                assert counted(*ps2.wave(line, *late), True, wait)[-2:] == [0x1C, 0xF0], (byte, k, before)
        again = [ps2.frame(byte, before=1, idle=3, **times)] * 30
        if all(counted(*ps2.wave(ps2.frame(byte, before=1, idle=3, skip=k, **times), *again))[-1] != byte for k in range(1, 11)):
            never.add(byte)
        again = [ps2.frame(byte, before=1, idle=wait + 1, **times)] * 30
        read = counted(*ps2.wave(ps2.frame(byte, before=1, idle=3, skip=0, **times), *again), True, wait)
        if read[-9:] != [byte] * 9:
            assert len(read) > 25 and byte not in read
            still.add(byte)
    assert never == set(range(255)) and len(still) == 127


@pytest.mark.parametrize("n,plain,checked", [(3, "00 1c 5a 23 2b", "00 1c 5a 23 2b"), (8, "f0 fc 87 6b 44", "5a 23 2b"),
                                             (10, "f0 f0 1c 5a 23 2b", "f0 f0 1c 5a 23 2b")], ids=["after 3 edges", "8", "10"])
def test_shortfall_a_frame_that_the_pc_cuts_short(n, plain, checked):
    """Shortfall. IBM's page 13: "The system can terminate transmission anytime
    during the first 10 clock cycles", and the device sends the byte again from
    its start. The programs have counted the edges of the cut frame and take
    the rest of the eleven from the whole one. Measured with F0, cut after some
    of its edges and sent again, 1C, an idle line of 1.3 ms and three more
    bytes. After 3 edges F0 is lost and the next bytes are read, because all
    that is left of F0's frame is 1s. After 8 the place is lost too: ps2_rx.s
    pushes nothing but wrong bytes, and ps2_rx_parity.s nothing before the idle
    line and all that comes after it. After 10 the PC's pull is the eleventh
    edge, and F0 is pushed twice. A CLR on the idle line brings both programs
    back."""
    f0, x1c, *more = [ps2.frame(byte, **QUICK) for byte in (0xF0, 0x1C, 0x5A, 0x23, 0x2B)]
    for name, want in (("ps2_rx", plain), ("ps2_rx_parity", checked)):
        b = play(name, cut(0xF0, n, True), f0, x1c, QUIET, *more).check(
            bytes.fromhex(want), f"{name}, F0 cut after {n} edges, then f0 1c, an idle line, 5a 23 2b")
        b.clr()
        b.host.rx.clear()
        b.play(*ps2.wave(f0, x1c, *more, tail=800)).check([0xF0, 0x1C, 0x5A, 0x23, 0x2B], f"{name} after a CLR")


@both
def test_shortfall_a_lost_edge_before_a_pulse(name):
    """Shortfall. A frame that has lost a clock edge, and then the PC's pulse:
    the programs count the pulse as the eleventh edge. DAT is high there, as
    for a stop bit, so they stay in step and read the next frame. But what they
    took at the edges after the lost one was each time the next bit. ps2_rx.s
    pushes that. ps2_rx_parity.s pushes it when the parity fits, which it does
    when the bit at the lost edge was a 1. Here 1C loses the edge of bit 2, a
    1, and both push 0c. Then it loses the edge of bit 0, a 0: ps2_rx.s pushes
    0e and ps2_rx_parity.s nothing. When it is the edge of the stop bit that is
    lost, the byte is right."""
    lines = [ps2.frame(byte, **QUICK, **fault) for byte, fault in ((0x5A, {}), (0x1C, dict(skip=3)), (0x1C, dict(skip=1)), (0x23, dict(skip=10)), (0x35, {}))]
    want = "5a 0c 0e 23 35" if name == "ps2_rx" else "5a 0c 23 35"
    play(name, *(part for line in lines for part in (line, pulse(5 * US, 100 * US)))).check(
        bytes.fromhex(want), "5a, 1c without the edge of bit 2, 1c without that of bit 0, 23 without that of the stop bit, 35, a pulse after each")


@both
def test_a_byte_is_pushed_at_the_eleventh_edge_and_not_before(name):
    """The PC stops a frame while CLK is low from its tenth edge, so there is
    no eleventh. The program has the eight bits and the parity bit by then, and
    pushes nothing: the frame did not end, and the device sends it again."""
    b = play(name, ps2.frame(0x1C, **QUICK), cut(0xF0, 10, False), ([1] * 100 * US, [1] * 100 * US))
    b.check([0x1C], "a frame, one that stops after ten edges, and an idle line")


@both
def test_shortfall_a_byte_from_the_pc(name):
    """Shortfall. The programs cannot tell that it is the PC that sends. Its
    request, CLK low with DAT high, is passed over like an inhibit pulse, and
    the eleven clocks are read as a frame. ps2_rx.s pushes the PC's byte.
    ps2_rx_parity.s drops it, because the device's acknowledge is a 0 where the
    stop bit is, and waits for an idle line, so that it loses what the device
    sends within 1.2 ms. When the device does not acknowledge, it pushes the
    byte too.

    Both read the device's next byte, ps2_rx_parity.s after the idle line, when
    the PC moves DAT 2 us after CLK falls or later. Sooner, bit 0 of its byte
    can be on DAT when the program looks for the start bit, and a 1 there costs
    it its place: measured at 1.8 us."""
    data, checks = [0xFA, 0x1C, 0xF0, 0x5A, 0x00], name == "ps2_rx_parity"
    want = [sent for byte in data for sent in ((byte,) if checks else (0xED, byte))]

    def line(late, ack=True, idle=WAIT[1] * DIV + EARLY if checks else IDLE[0]):
        """ED from the PC and a byte from the device, five times, each time ten clocks later in the tick"""
        idle += (10 - idle) % DIV
        turns = [part for byte in data for part in (to_device(0xED, late, ack, **QUICK), ps2.frame(byte, **{**QUICK, "idle": idle}))]
        return [([1] * 48, [1] * 48), *turns]           # 48 clocks, so that the latest look at the start bit is among the five

    b = play(name, *line(100)).check(want, "ED from the PC, DAT moved 2 us after CLK falls, and a byte from the device, five times")
    starts = edges(b.clk)[0][1::23]                     # the request is one edge, the PC's byte eleven and the device's eleven
    looks = [min(t for t in b.jumps if t - ps2.LOOKS >= fall) - ps2.LOOKS - fall for fall in starts]
    assert looks == [99, 89, 79, 69, 59]
    assert play(name, *line(90)).wrong(want, ""), "measured before: DAT moved 1.8 us after CLK falls costs a program its place"
    play(name, *line(100, ack=False)[:5]).check([0xED, data[0], 0xED, data[1]], "a device that does not acknowledge")
    if checks:
        play(name, *line(100, idle=1100 * US)).check([], "five answers that come 1.1 ms after the acknowledge")
