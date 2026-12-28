"""programs/dali_query.s in the model: a DALI controller that sends a
forward frame and reads a control gear's answer. Written by Claude, like
the program; see docs/ai-use.md.

The bus and the control gear are simulated (dali.Gear): the gear reads
each forward frame off the bus by itself and answers as the test tells
it. Most tests run with a tick of 4 clocks to be short: every time of the
program is the same number of ticks at any CLKDIV. Where sigrok-cli is
installed, its dali decoder names two queries and reads their answers.

What is not here: the bus itself, 16 V through an interface circuit; no
control gear has been on the line. The chip test is
test/test_dali_rc5_chip.py."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, dali, isa

SOURCE = source("dali_query")
TX, RX = 0, 1
DIV = 4
HALF = dali.HALF * DIV
FRAME = 34 * HALF
SIGROK = shutil.which("sigrok-cli")
QUERY = dali.command(dali.short(5), 144)        # query status: last bit 0
LEVEL = dali.command(dali.short(5), 161)        # query max level: last bit 1
BYTES = [0x00, 0xFF, 0x55, 0xAA, 0x0F, 0xF0, 0x80, 0x01, 0xA5]


def run(frames, answer=lambda first, second: None, clocks=None, div=DIV, pop=True, **gear):
    r = Run(SOURCE, pop=pop, CLKDIV=div)
    r.gear = dali.Gear(TX, RX, dali.HALF * div, answer, **gear)
    for frame in frames:
        r.send(*frame)
    r.clock(clocks or (len(frames) * 900 + 600) * div, device=r.gear)
    return r


def in_turn(*replies):
    """An answer function that gives these, one for each forward frame."""
    left = list(replies)
    return lambda first, second: left.pop(0)


def starts(r, half=HALF):
    """The clock of every forward frame's start on the bus: a fall that
    is not the gear's, after four half bits of high."""
    out, high = [], 0
    for t, level in enumerate(r.gear.wire):
        if not level and high >= 4 * half and r.gear.pull.get(t, 1):
            out.append(t)
        high = high + 1 if level else 0
    return out


# ---- the helper, by hand

def test_the_answers_by_hand():
    """0xa5 is 1010 0101: after the start bit, low then high, the bus
    goes low-high, high-low, low-high, high-low, high-low, low-high,
    high-low, low-high. The host pops an answer and a mark for each
    frame."""
    assert dali.backward(0xA5) == [0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1, 0, 0, 1, 1, 0, 0, 1]
    assert dali.answers([0xA5, 0, 0, 8, 0x40, 9]) == [0xA5, None, "broken"]
    with pytest.raises(AssertionError):
        dali.answers([0xA5, 0, 0])


def test_the_file():
    """64 words. The look at RX is the last word of page 0 and the read
    of an answer the first of page 1."""
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 64
    assert prog.labels["look"] == 31 and prog.labels["start"] == 32
    assert prog.cfg == {"SHIFT": 0, "JMPPIN": 1, "CLKDIV": 2604}
    assert prog.pins == {"TX": 0, "RX": 1}


# ---- the forward frame

@pytest.mark.parametrize("frame", [QUERY, LEVEL, [0x00, 0x00], [0xFF, 0xFF], [0x55, 0xAA], [0xAA, 0x55], dali.level(dali.short(5), 128)])
def test_a_forward_frame_clock_for_clock(frame):
    """The bus from the start bit's fall is the line built from the
    frame's definition on every clock, and high for two bit times after;
    the gear reads the frame."""
    r = run([frame])
    wire = r.gear.wire
    at = starts(r)[0]
    assert wire[at:at + FRAME] == dali.line(frame, HALF)
    assert all(wire[at + FRAME:at + FRAME + 4 * HALF])
    assert r.gear.frames == [tuple(frame)]
    assert r.moved(but=[TX]) == ""


def test_the_bus_is_left_alone_before_the_first_frame():
    """TX is low from reset. The program lets the bus go and the first
    start bit comes 242 ticks, 12.6 ms, later, though the host pushed the
    frame long before."""
    r = run([QUERY])
    wire = r.gear.wire
    assert wire.index(0, wire.index(1)) - wire.index(1) == 242 * DIV


# ---- no answer

@pytest.mark.parametrize("frame, rise", [(QUERY, 0), (LEVEL, 8)])
def test_no_answer(frame, rise):
    """The host pops a 0 and the mark 8. The next frame's start bit comes
    266 ticks after the last bit, 13.85 ms at 52.08 us a tick, and 274
    ticks, 14.27 ms, after the last rising edge where the last bit is a
    1: DALI-2 asks for 13.5 to 14.7 ms. A command sent twice, as
    configuration commands must be, is so repeated within 42.2 ms, where
    the standard allows 100."""
    r = run([frame, frame])
    assert dali.answers(r.rx) == [None, None] and r.rx == [0, 8, 0, 8]
    first, second = starts(r)
    assert second - (first + FRAME) == 266 * DIV
    assert 13.5 <= (266 + rise) * 2604 * 0.02 / 1000 <= 14.7
    assert r.gear.frames == [tuple(frame)] * 2 and (second + FRAME - first) / DIV * 2604 * 0.02 / 1000 < 42.2


# ---- an answer

def test_every_answer():
    """256 queries, each answered with another byte 4.58 ms after its
    last bit: the host pops every byte with the mark 0."""
    r = run([QUERY] * 256, in_turn(*range(256)))
    assert dali.answers(r.rx) == list(range(256))


def test_when_an_answer_may_begin():
    """The standard has an answer begin 2.92 to 9.17 ms after the forward
    frame's stop bits: 88 to 208 ticks after its last bit. Every clock
    of that is read here, and answers from 0 to 258 ticks, for a last bit
    of 0 and of 1; an answer that begins at 259 ticks comes too late and
    the host is told there was none."""
    for frame in (QUERY, LEVEL):
        for settle in list(range(0, 88 * DIV, 7)) + list(range(88 * DIV, 208 * DIV + 1)) + list(range(208 * DIV, 258 * DIV + 2, 5)) + [258 * DIV + 1]:
            r = run([frame], lambda first, second: 0xA5, settle=settle, clocks=1200 * DIV)
            assert r.rx == [0xA5, 0], settle
        assert run([frame], lambda first, second: 0xA5, settle=259 * DIV, clocks=1200 * DIV).rx == [0, 8]


def test_how_fast_and_slow_a_control_gear_may_be():
    """A receiver has to take half bits of 333.3 to 500 us, 80 to 120 %
    of 416.7. Here the gear's half bit is 24 to 40 clocks where the
    program's is 32, 75 to 125 %, and nine bytes are read at every one
    of eight places of the answer against the program's ticks. At 23 and
    at 41 clocks some are not."""
    def wrong(gear_half):
        return [(value, shift) for value in BYTES for shift in range(8)
                if run([QUERY], lambda first, second: value, settle=11 * HALF + shift, gear_half=gear_half, clocks=900 * DIV).rx != [value, 0]]
    for gear_half in range(24, 41):
        assert wrong(gear_half) == [], gear_half
    assert wrong(23) and wrong(41)
    assert 24 / 32 * 416.67 < 333.3 and 40 / 32 * 416.67 > 500


def test_an_answer_whose_half_bits_are_not_equal():
    """The range is for each half bit by itself. Here every half bit of
    an answer has its own length, 26 to 38 clocks, 81 to 119 %: 300
    answers with random lengths, and 300 with only the shortest and the
    longest. Every one is read."""
    rng = random.Random(15)
    for lengths in (list(range(26, 39)), [26, 38]):
        values = [rng.randrange(256) for _ in range(300)]
        levels = [[level for half in dali.backward(value) for level in [half] * rng.choice(lengths)] for value in values]
        r = Run(SOURCE, pop=True, CLKDIV=DIV)
        r.gear = dali.Gear(TX, RX, HALF, in_turn(*levels), settle=11 * HALF, gear_half=1)
        for _ in values:
            r.gear.settle = 11 * HALF + rng.randrange(8)
            r.send(*QUERY).clock(860 * DIV, device=r.gear)
        r.clock(400 * DIV, device=r.gear)
        assert dali.answers(r.rx) == values


def after_the_answers(levels, shift=0):
    """Two queries in the FIFO, the first answered with these levels, one
    for a clock: the ticks from the end of the levels to the next start
    bit, and what the host popped for the first."""
    r = run([QUERY, QUERY], in_turn(levels, None), settle=11 * HALF + shift, gear_half=1)
    assert r.gear.frames == [tuple(QUERY)] * 2
    return (starts(r)[1] - r.gear.sent[0] - len(levels)) / DIV, r.rx[:2]


def test_the_next_frame_after_an_answer():
    """After an answer the next start bit comes 293 to 296 ticks after
    the answer's last bit, at least 261 ticks, 13.6 ms, after its two
    stop bits: the standard asks for 9.17 ms."""
    gaps = set()
    for value in (0x00, 0xFF):
        for shift in range(8):
            gap, rx = after_the_answers([level for level in dali.backward(value) for _ in range(HALF)], shift)
            assert rx == [value, 0]
            gaps.add(gap)
    assert 293 <= min(gaps) and max(gaps) <= 296, sorted(gaps)
    assert (293 - 32) * 2604 * 0.02 / 1000 > 9.17


def test_the_next_frame_after_two_answers():
    """Two control gears answer, the second up to 120 ticks after the
    first, the width of the standard's window. The host may get a mark 9
    or a byte long before the second is done. The next start bit still
    comes at least 279 ticks after the last bit of the later one, 247
    ticks or 12.9 ms after its stop bits."""
    gaps, marks = [], set()
    for a, b in ((0xFF, 0xFF), (0x00, 0xFF), (0x7F, 0xFF), (0x55, 0xAA), (0xFF, 0x00), (0x00, 0x00)):
        for later in range(0, 121, 4):
            one, two = ([level for level in dali.backward(x) for _ in range(HALF)] for x in (a, b))
            wait = [1] * (later * DIV)
            gap, rx = after_the_answers([x & y for x, y in zip(one + wait, wait + two)])
            gaps.append(gap)
            marks.add(rx[1])
    assert marks == {0, 9}
    assert 279 <= min(gaps) and max(gaps) <= 308, (min(gaps), max(gaps))
    assert (279 - 32) * 2604 * 0.02 / 1000 > 9.17


def test_frame_after_frame():
    """Ten frames: levels, commands and queries, some answered. The gear
    reads every frame and the host pops an answer or the mark for none
    for each, in order."""
    frames = [dali.level(dali.short(5), 128), QUERY, dali.command(dali.BROADCAST, 0), LEVEL, dali.command(dali.group(3), 5),
              dali.command(dali.short(63), 160), [0xA1, 0x00], dali.command(dali.short(0), 153), QUERY, [0xB7, 0x05]]
    reply = {144: 0x04, 161: 0xFE, 160: 0x00, 153: 0xFF}
    r = run(frames, lambda first, second: reply.get(second) if first & 1 else None)
    assert r.gear.frames == [tuple(frame) for frame in frames]
    assert dali.answers(r.rx) == [None, 0x04, None, 0xFE, None, 0x00, None, 0xFF, 0x04, None]


def test_a_query_at_1200_baud():
    """At the program's own CLKDIV: a half bit of the forward frame is
    20832 clocks, 416.64 us; the gear answers 0xa5 after 4.58 ms with
    half bits of 416.66 us, and the host pops it."""
    div = 2604
    r = run([QUERY], lambda first, second: 0xA5, clocks=1100 * div, div=div, gear_half=20833)
    at = starts(r, 8 * div)[0]
    assert r.gear.wire[at:at + 34 * 8 * div] == dali.line(QUERY, 8 * div)
    assert r.rx == [0xA5, 0]


# ---- answers that are not whole

@pytest.mark.parametrize("bits", range(0, 8))
def test_an_answer_that_stops(bits):
    """An answer cut off after its start bit and some of its bits: the
    mark is 9 and the first byte holds the bits that came."""
    halves = dali.backward(0xA5)[:2 + 2 * bits] + [1]
    r = run([QUERY, QUERY], in_turn(halves, 0x33))
    assert r.rx == [0xA5 >> (8 - bits), 9, 0x33, 0]


def test_two_control_gears_that_answer_at_once():
    """Two answers on the bus together, which is low where either is
    low. Where their edges fall together and the bytes differ, a bit has
    no edge in its middle: mark 9. Where one begins a little later the
    host still sees that something answered, which is what a search for
    control gears asks. Two that say the same read as one."""
    def both(a, b, later):
        one, two = dali.backward(a), dali.backward(b)
        per = HALF
        first = [level for level in one for _ in range(per)] + [1] * later
        second = [1] * later + [level for level in two for _ in range(per)]
        mixed = [x & y for x, y in zip(first, second)]
        return run([QUERY], lambda f, s: mixed, gear_half=1, clocks=900 * DIV).rx
    assert both(0xF0, 0x0F, 0)[1] == 9
    assert both(0xFF, 0xFF, 0) == [0xFF, 0]
    for later in range(1, 3 * HALF, 5):
        for a, b in ((0xFF, 0xFF), (0xF0, 0x0F), (0x55, 0xAA), (0x00, 0xFF)):
            assert both(a, b, later)[1] in (0, 9), (a, b, later)


def test_a_bus_held_low_inside_an_answer():
    """Three bits of an answer and then the bus low for 28 ticks, longer
    than any bit: the mark is 9 and the first byte holds the three bits.
    The next query, after the time the bus is left alone, is answered."""
    for value in (0x00, 0xA0, 0xFF):
        halves = dali.backward(value)[:8]
        held = [level for level in halves for _ in range(HALF)] + [0] * (28 * DIV) + [1]
        for shift in range(8):
            r = Run(SOURCE, pop=True, CLKDIV=DIV)
            r.gear = dali.Gear(TX, RX, HALF, in_turn(held), settle=11 * HALF + shift, gear_half=1)
            r.send(*QUERY).clock(900 * DIV, device=r.gear)
            r.gear.answer, r.gear.gear_half = in_turn(0x33), HALF
            r.send(*QUERY).clock(900 * DIV, device=r.gear)
            assert r.rx == [value >> 5, 9, 0x33, 0], (value, shift)


def test_a_bus_that_stays_low():
    """The bus goes low in the answer's time and stays low: the program
    waits, sends nothing and pushes nothing. When the bus rises it takes
    that for a start bit's middle, finds no bits and pushes the mark 9;
    the next frame goes out."""
    r = run([QUERY, LEVEL], lambda first, second: [0] * 400 + [1] if second == 144 else None, clocks=6000 * DIV)
    assert r.rx == [0, 9, 0, 8]
    assert r.gear.frames == [tuple(QUERY), tuple(LEVEL)]
    first, second = starts(r)
    assert second - (first + FRAME) > (88 + 400 * 8) * DIV


# ---- the host

def test_a_host_that_does_not_pop():
    """Twelve frames and nobody pops: the RX FIFO holds the first eight
    answers and marks, RX_OVF is set, and all twelve frames go out."""
    frames = [dali.command(dali.short(k), 144) for k in range(12)]
    r = run(frames, lambda first, second: first, pop=False)
    assert r.gear.frames == [tuple(frame) for frame in frames]
    assert r.e.rx_ovf
    assert list(r.e.rx) == [byte for frame in frames[:8] for byte in (frame[0], 0)]


def test_a_host_that_does_not_pop_marks_for_no_answer():
    """The same without answers: the first eight pairs are kept and all
    twelve frames go out."""
    frames = [dali.command(dali.short(k), 144) for k in range(12)]
    r = run(frames, pop=False)
    assert r.gear.frames == [tuple(frame) for frame in frames]
    assert r.e.rx_ovf and list(r.e.rx) == [0, 8] * 8


def test_a_late_second_byte_stretches_a_half_bit():
    """The command byte has to be in the TX FIFO when the address byte
    has gone out. Pushed 2000 clocks later, the frame's ninth bit has a
    first half that much longer, and a control gear does not take the
    frame."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.gear = dali.Gear(TX, RX, HALF, lambda first, second: 0xA5)
    r.send(QUERY[0]).clock(900 * DIV, device=r.gear)
    r.send(QUERY[1]).clock(1200 * DIV, device=r.gear)
    assert r.gear.frames == [] and r.rx == [0, 8]


def test_a_clr_inside_an_answer():
    """CLR while an answer is on the bus: the program starts again, lets
    the bus alone for 242 ticks and sends the next frame, whose answer
    the host pops; of the first, nothing."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.gear = dali.Gear(TX, RX, HALF, lambda first, second: second)
    r.send(*QUERY).clock((242 + 272 + 88 + 60) * DIV, device=r.gear)
    assert r.rx == []
    at = len(r.gear.wire)
    r.clr()
    r.send(*LEVEL).clock(1100 * DIV, device=r.gear)
    assert r.rx == [161, 0]
    assert starts(r)[1] - at >= 242 * DIV


def test_how_late_the_bus_may_follow_tx():
    """The second half of a bit is made from the bus read back. With RX
    17 clocks, 4.25 ticks, behind the bus, four frames go out as they
    should and an answer is read; with 18 they do not."""
    frames = [QUERY, LEVEL, [0xFF, 0x00], [0x55, 0xAA]]
    r = run(frames, lambda first, second: 0x5A if second == 144 else None, delay=17)
    assert r.gear.frames == [tuple(frame) for frame in frames]
    assert dali.answers(r.rx) == [0x5A, None, None, None]
    assert run(frames, delay=18).gear.frames != [tuple(frame) for frame in frames]


def test_it_moves_one_pin_and_reads_one():
    r = run([QUERY, LEVEL], lambda first, second: 0xA5 if second == 144 else None)
    assert r.moved(but=[TX]) == ""
    assert r.used() == ["IN", "JMP", "WAIT"]


def test_every_word_is_its_own():
    """The program fills the 64 words, so there is no word of an earlier
    program to stray into. The three NOPs of page 0 are never executed:
    with them changed to drive pin 6, an answered and an unanswered
    query leave pin 6 alone."""
    text = SOURCE.replace("       NOP                     ; not reached: these three fill the page\n       NOP\n       NOP\n", "       SETP PIN 6, 1\n" * 3)
    assert text != SOURCE
    r = Run(text, pop=True, CLKDIV=DIV)
    r.gear = dali.Gear(TX, RX, HALF, lambda first, second: 0xA5 if second == 144 else None)
    r.send(*QUERY, *LEVEL).clock(2400 * DIV, device=r.gear)
    assert r.rx == [0xA5, 0, 0, 8]
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace)


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_two_queries_and_their_answers_are_named_by_sigrok(tmp_path):
    """sigrok's dali decoder on the bus, every clock written 651 times
    as long: a query of the status and its answer, a query of the
    highest level and its answer."""
    reply = {144: 0x04, 161: 0xFE}
    r = run([QUERY, LEVEL], lambda first, second: reply[second])
    assert r.rx == [0x04, 0, 0xFE, 0]
    scale = 2604 / DIV
    line = r.gear.wire[r.gear.wire.index(1):]
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 dali dali $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{round(t * 0.02 * scale)}", f"{now}dali"]
            was = now
    vcd = tmp_path / "dali.vcd"
    vcd.write_text("\n".join(text + [f"#{round(len(line) * 0.02 * scale)}"]) + "\n")
    done = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "dali:dali=dali", "-A", "dali=address:command:raw"], capture_output=True, text=True, timeout=120)
    assert done.stderr == "", done.stderr
    said = [line.split(": ", 1)[1] if ": " in line else line for line in done.stdout.splitlines()]
    assert said == ["Startbit: 1", "Raw data: 0B", "Raw data: 90", "Short address: 5", "Command: 144 (Query Status)", "Startbit: 1", "Reply: 04",
                    "Startbit: 1", "Raw data: 0B", "Raw data: A1", "Short address: 5", "Command: 161 (Query Max Level)", "Startbit: 1", "Reply: FE"], said
