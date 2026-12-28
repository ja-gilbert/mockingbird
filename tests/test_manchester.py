"""Checks for programs/manchester_tx.s and programs/manchester_rx.s. The
programs, mockingbird/manchester.py and these tests were written by Claude
(docs/ai-use.md).

The transmitter's line is compared on every clock with the Manchester code
of its bytes, built here from the definition: half a bit of the inverse,
half a bit of the bit. Its pad reads its own level back, one clock later
unless a test says otherwise. The receiver gets lines built the same way,
also from senders that are fast or slow. WINDOW is measured, and one test
holds it from both sides. The coder and decoder are our own, so the first
test checks them by hand.

Run alone:   python -m pytest tests/test_manchester.py -q
"""
import random

import pytest

from bench import Run, fail, hexes, readback, source
from mockingbird import asm, isa, manchester, model

TX_SOURCE, RX_SOURCE = source("manchester_tx"), source("manchester_rx")
TX, RX, DIV = 8, 1, 5
HALF = 8 * DIV                  # clocks: a bit is 16 ticks
# Measured 2026-12-27 at CLKDIV 5: the receiver reads a sender whose half bit is 35 to 60 clocks, at every
# alignment against the tick, where the chip's own is 40: from 12.5 % fast to 50 % slow.
WINDOW = (35, 60)
PAUSE = 45                      # measured: clocks of low line between two frames that the receiver still tells apart


def test_the_code_by_hand():
    assert manchester.bits_of([0x35]) == [1, 0, 1, 0, 1, 1, 0, 0] and manchester.bits_of([0x35], True) == [0, 0, 1, 1, 0, 1, 0, 1]
    assert manchester.encode([1, 0, 0, 1], 2) == [0, 0, 1, 1, 1, 1, 0, 0, 1, 1, 0, 0, 0, 0, 1, 1]
    line = [0] * 9 + manchester.encode([1, 0, 0, 1], 3)[3:] + [0] * 30 + manchester.encode([1, 1, 0], 3)[3:] + [0] * 20
    assert manchester.decode(line, 3) == [(6, [1, 0, 0, 1]), (57, [1, 1, 0])]
    assert manchester.decode([0] * 5 + [1] * 12 + [0] * 30, 3) == [(2, [1])]         # high too long: one bit, then no edge


# ---- the transmitter

def sent(frames, div=DIV, delay=1, filled=False, **more):
    """The line while the host pushes these frames, each as N - 1 and its
    bytes. filled: each frame is put in the TX FIFO with the engine stopped."""
    r = Run(TX_SOURCE, CLKDIV=div, **more)
    pad = readback([TX], delay)
    r.clock(400 * div, device=pad)
    for data in frames:
        if filled:
            r.fill(len(data) - 1, *data)
        else:
            r.send(len(data) - 1, *data)
        r.clock((len(data) * 16 * 8 + 40) * div + (0 if filled else (len(data) + 1) * r.host.frame), device=pad)
    return r


def wrong(r, frames, half):
    """'' when the line carries exactly these frames, every half bit half
    clocks, and is low otherwise; else what differs."""
    line, t = r.out(TX), 0
    for k, data in enumerate(frames):
        want = manchester.encode(manchester.bits_of(data), half)
        lead = want.index(1)                    # the low start of a frame cannot be told from the idle line
        if 1 not in line[t:]:
            return f"frame {k} of {len(frames)} never started: the line is low from clock {t} on"
        at = line.index(1, t) - lead
        seen = line[at:at + len(want)]
        if seen != want:
            d = next((i for i, pair in enumerate(zip(seen, want)) if pair[0] != pair[1]), len(seen))
            return (f"frame {k}, {hexes(data[:6])}: the line is {'high' if line[at + d:at + d + 1] == [1] else 'low or over'}"
                    f" at clock {at + d}, in half {d // half % 2 + 1} of bit {d // (2 * half)}, {d % half} clocks into that half of"
                    f" {half} clocks")
        t = at + len(want)
    if 1 in line[t:]:
        return f"the line goes high again at clock {line.index(1, t)}, after the last of {len(frames)} frames"
    return r.moved((TX,)) and "the program writes TX and nothing else: " + r.moved((TX,))


def test_the_file():
    p = asm.assemble(TX_SOURCE)
    assert p.pins == {"TX": TX} and (p.cfg["SHIFT"], p.cfg["JMPPIN"], p.cfg["CLKDIV"]) == (isa.SHIFT_OUT_RIGHT, TX, DIV)
    assert len(p.words) <= 32 and "Written by Claude; see docs/ai-use.md" in TX_SOURCE
    p = asm.assemble(RX_SOURCE)
    assert p.pins == {"RX": RX} and (p.cfg["SHIFT"], p.cfg["JMPPIN"], p.cfg["CLKDIV"]) == (isa.SHIFT_IN_RIGHT, RX, DIV)
    assert len(p.words) <= 32 and "Written by Claude; see docs/ai-use.md" in RX_SOURCE


def test_tx_all_256_bytes():
    """Every byte, in an order from a seed, in sixteen frames of sixteen:
    every clock of the line is the Manchester code of the frame, a half bit
    40 clocks, and the line is low between frames and at the end."""
    data = random.Random(1).sample(range(256), 256)
    frames = [data[k:k + 16] for k in range(0, 256, 16)]
    r = sent(frames)
    if wrong(r, frames, HALF):
        fail(f"sixteen frames of sixteen bytes at CLKDIV {DIV}: {wrong(r, frames, HALF)}")


@pytest.mark.parametrize("div", [2, 25])
def test_tx_at_other_rates(div):
    """CLKDIV 2 and 25: half bits of 16 and 200 clocks, 1.5625 Mbit/s and
    125 kbit/s. At CLKDIV 2 a byte takes 256 clocks on the line and the host
    port 196 to push one, so the host still keeps up."""
    rng = random.Random(div)
    frames = [[rng.randrange(256) for _ in range(n)] for n in (1, 2, 15, 7, 40)]
    r = sent(frames, div)
    if wrong(r, frames, 8 * div):
        fail(f"five frames at CLKDIV {div}: {wrong(r, frames, 8 * div)}")


def test_tx_at_clkdiv_1_from_a_full_fifo():
    """CLKDIV 1: a half bit of 8 clocks, 3.125 Mbit/s. A byte takes 128
    clocks on the line and the host port 196 to push one, so the host puts a
    whole frame in the TX FIFO with the engine stopped, the count and at most
    fifteen bytes, and then sets RUN, as the header says."""
    rng = random.Random(11)
    frames = [[rng.randrange(256) for _ in range(n)] for n in (1, 2, 15, 7)]
    r = sent(frames, 1, filled=True)
    if wrong(r, frames, 8):
        fail(f"four frames at CLKDIV 1: {wrong(r, frames, 8)}")
    late = sent([[0x35, 0xCA, 0x0F]], 1)
    assert wrong(late, [[0x35, 0xCA, 0x0F]], 8), "the host port keeps up at CLKDIV 1 now: correct the header and this test"


@pytest.mark.parametrize("delay", [1, 2, 3])
def test_tx_the_pad_read_back_sooner_or_later(delay):
    """At CLKDIV 1 the JMP looks at the pad 5 clocks after the OUT and the
    synchronizer takes 2 of them: a pad whose input shows what it drives in
    the same clock, one clock later or two clocks later gives the same line.
    Measured: three clocks later does not. That is 60 ns."""
    frames = [[0x55, 0x00, 0xFF, 0x35], [0xCA]]
    r = sent(frames, 1, delay, filled=True)
    if wrong(r, frames, 8):
        fail(f"two frames at CLKDIV 1 with the pad read back with delay {delay}: {wrong(r, frames, 8)}")
    assert wrong(sent(frames, 1, 4, filled=True), frames, 8), "measured before: a delay of 4 spoils the line at CLKDIV 1"


def test_tx_two_frames_in_the_fifo_are_37_ticks_apart():
    """Two frames that are both in the TX FIFO, the first ending with a 1
    and the second beginning with a 0: the line is low for exactly 37 ticks
    between them, 185 clocks, as the header says."""
    frames = [[0x35, 0x80], [0xFE, 0x01]]
    r = Run(TX_SOURCE)
    r.fill(1, *frames[0], 1, *frames[1]).clock(6000, device=readback([TX]))
    line = r.out(TX)
    first = manchester.encode(manchester.bits_of(frames[0]), HALF)
    at = line.index(1) - HALF
    assert line[at:at + len(first)] == first, "the first frame is not on the line"
    low = line.index(1, at + len(first)) - (at + len(first))
    assert low == 37 * DIV, f"the line is low for {low} clocks between the frames; the header says 37 ticks, {37 * DIV} clocks"
    assert not wrong(r, frames, HALF), wrong(r, frames, HALF)


def test_tx_a_pad_left_high_by_an_earlier_program():
    """Pins keep their state across a CLR, so the pad's level can be 1 when
    the program starts: it sets the level to 0 before it drives the pad."""
    r = Run(TX_SOURCE)
    r.chip.pins.out |= 1 << TX
    r.send(0, 0x35).clock(3000, device=readback([TX]))
    driven = [out >> TX & 1 if oe & 1 << (TX - 8) else 0 for out, oe in r.chip.trace]     # the pad as it drives the line
    frames = manchester.decode(driven, HALF)
    assert [bits for _, bits in frames] == [manchester.bits_of([0x35])], f"the pad drove {frames} for the one byte 35"


def test_tx_reads_no_pin_but_its_own():
    r = sent([[0x35, 0xCA, 0x00, 0xFF]])
    assert r.used() == ["JMP"], f"the program executed {r.used()}: only the JMP on its own pin looks at a pin"
    other = sent([[0x35, 0xCA, 0x00, 0xFF]], idle={pin: 1 for pin in range(isa.NPINS) if pin != TX})
    assert other.out(TX) == r.out(TX), "the line differs when every other input is 1"


def test_tx_shortfall_an_empty_fifo_in_a_frame_stretches_a_half_bit():
    """Shortfall, as the header says: the count says three bytes and the
    host is late with the third. The second half of the last bit of byte two
    lasts until the byte comes, and the frame goes on from there."""
    r = Run(TX_SOURCE).send(2, 0x55, 0x0F)
    r.clock(4000, device=readback([TX]))
    assert r.e.status() & isa.ST_STALLED and r.out(TX)[-1] == 0, "0x0F ends with a 0, so the line waits low"
    r.send(0x01).clock(3000, device=readback([TX]))
    frames = manchester.decode(r.out(TX), HALF)
    assert [len(bits) for _, bits in frames] == [16, 8] and frames[1][1] == manchester.bits_of([0x01]), frames


# ---- the receiver

def line(frames, half=HALF, gap=None, lead=300, shift=0):
    """Frames of bytes as a line that idles low for gap clocks between them (four bits unless said)."""
    gap = 8 * half if gap is None else gap
    out = [0] * (lead + shift)
    for data in frames:
        out += manchester.encode(manchester.bits_of(data), half) + [0] * gap
    return out + [0] * (8 * half + 800)


def received(levels, **more):
    return Run(RX_SOURCE, pop=True, **more).clock(levels={RX: levels})


def check(r, frames, what):
    want = [byte for data in frames for byte in data]
    if r.rx != want or r.e.status() & isa.ST_RX_OVF or r.moved():
        k = next((k for k, pair in enumerate(zip(r.rx, want)) if pair[0] != pair[1]), min(len(r.rx), len(want)))
        fail(f"{what}: the host popped {len(r.rx)} bytes for {len(want)}, from byte {k} on {hexes(r.rx[k:k + 10])} where"
             f" {hexes(want[k:k + 10])} was sent; RX_OVF {'set' if r.e.status() & isa.ST_RX_OVF else 'clear'};"
             f" {r.moved() or 'no pad driven'}")


def ones(n, seed):
    """n bytes from a seed, the first with its bit 0 set: a frame has to begin with a 1."""
    rng = random.Random(seed)
    return [rng.randrange(256) | 1] + [rng.randrange(256) for _ in range(n - 1)]


def test_rx_all_256_bytes():
    """Every byte in frames of eight, each frame behind a first byte of
    0x55, four bit times of idle line between frames."""
    data = random.Random(2).sample(range(256), 256)
    frames = [[0x55] + data[k:k + 8] for k in range(0, 256, 8)]
    check(received(line(frames)), frames, "32 frames of nine bytes")


@pytest.mark.parametrize("shift", range(0, DIV))
def test_rx_every_alignment_and_frame_length(shift):
    """Frames of 1 to 16 bytes, at each of the five alignments against the
    tick, one and a half bit times apart: the shortest pause that ends a
    frame, by the header."""
    frames = [ones(n, 16 * shift + n) for n in range(1, 17)]
    for gap in (3 * HALF, 8 * HALF + 3):
        check(received(line(frames, gap=gap, shift=shift)), frames, f"sixteen frames {gap} clocks apart, {shift} clocks into a tick")


def test_rx_bits_left_over_are_dropped():
    """A frame of 20 bits: two bytes are pushed and the last four bits are
    dropped. The next frame is read from its first bit."""
    bits = manchester.bits_of([0x35, 0xCA]) + [1, 0, 1, 1]
    levels = [0] * 300 + manchester.encode(bits, HALF) + [0] * 8 * HALF + line([[0x0F, 0xF0]], lead=0)
    check(received(levels), [[0x35, 0xCA], [0x0F, 0xF0]], "a frame of 20 bits, then a frame of two bytes")


@pytest.mark.parametrize("half", WINDOW)
def test_rx_the_window_of_senders(half):
    """Measured: a sender with a half bit of 35 to 60 clocks is read at every
    alignment, where the chip's own half bit is 40 clocks."""
    frames = [ones(n, half + n) for n in (1, 5, 16, 3)]
    for shift in range(DIV):
        check(received(line(frames, half, shift=shift)), frames, f"a sender with a half bit of {half} clocks, {shift} clocks into a tick")


@pytest.mark.parametrize("half", [WINDOW[0] - 1, WINDOW[1] + 1])
def test_rx_outside_the_window_bytes_are_lost(half):
    frames = [ones(n, half + n) for n in (1, 5, 16, 3)]
    want = [byte for data in frames for byte in data]
    if all(received(line(frames, half, shift=shift)).rx == want for shift in range(DIV)):
        fail(f"measured before: a sender with a half bit of {half} clocks is read wrong at some alignment. Now all five are"
             f" right: the window has moved, measure it again")


@pytest.mark.parametrize("tail", [[1, 0, 1, 1], [1, 0, 1, 0], [1]], ids=["1011", "1010", "1"])
def test_rx_the_shortest_pause_between_frames(tail):
    """Measured at CLKDIV 5: a frame with bits left over and the next frame
    are told apart when the line is low for 45 clocks or more between them,
    9 ticks, at every alignment; at 44 clocks one alignment in five reads
    wrong. That pins the receiver's time limit from both sides."""
    def popped(gap, shift):
        bits = manchester.bits_of([0x35, 0xCA]) + tail
        levels = [0] * (300 + shift) + manchester.encode(bits, HALF) + [0] * gap + line([[0x0F, 0xF0]], lead=0)
        return received(levels).rx
    for shift in range(DIV):
        assert popped(PAUSE, shift) == [0x35, 0xCA, 0x0F, 0xF0], f"a pause of {PAUSE} clocks, {shift} clocks into a tick"
    assert any(popped(PAUSE - 1, shift) != [0x35, 0xCA, 0x0F, 0xF0] for shift in range(DIV)), (
        f"measured before: a pause of {PAUSE - 1} clocks is too short at some alignment. Now it is not: measure again")


def test_rx_a_line_stuck_high_is_not_a_frame():
    """The line goes high and stays high for ten bit times, then idles: no
    byte is pushed, and the frame that follows is read from its first bit."""
    levels = [0] * 300 + [1] * 20 * HALF + [0] * 8 * HALF + line([[0x35, 0xCA, 0x01]], lead=0)
    check(received(levels), [[0x35, 0xCA, 0x01]], "a line stuck high for ten bit times, then a frame")


def test_rx_after_a_line_stuck_high_a_short_idle_is_enough():
    """The program waits for the stuck line to fall and is ready at once:
    whenever the line falls, a frame whose first rise comes 50 clocks later
    is read whole."""
    for more in range(0, 130, 5):
        levels = [0] * 300 + [1] * (20 * HALF + more) + [0] * (50 - HALF) + line([[0x35, 0xCA, 0x01]], lead=0)
        check(received(levels), [[0x35, 0xCA, 0x01]], f"a line high for {20 * HALF + more} clocks, then a frame 50 clocks after it fell")


def test_rx_shortfall_a_frame_that_begins_with_a_0():
    """Shortfall, as the header says: the first edge of a frame that begins
    with a 0 is at the start of the bit, not in its middle, and the frame is
    read wrong."""
    frames = [[0x54, 0x35]]
    assert received(line(frames)).rx != frames[0]


def test_rx_a_full_fifo_drops_bytes_and_sets_rx_ovf():
    frames = [[0x55] + list(range(0x40, 0x40 + isa.FIFO_DEPTH + 2))]
    r = Run(RX_SOURCE, pop=False).clock(levels={RX: line(frames)})
    assert list(r.e.rx) == frames[0][:isa.FIFO_DEPTH] and r.e.status() & isa.ST_RX_OVF, (hexes(r.e.rx), r.e.status())
    r.host.pop = True
    r.clock(levels={RX: line([[0x35, 0xCA]])}).clock(20 * r.host.frame)
    assert r.rx == frames[0][:isa.FIFO_DEPTH] + [0x35, 0xCA], hexes(r.rx)


@pytest.mark.parametrize("div", [1, 2, 5])
def test_through_both_programs_on_two_engines(div):
    """The transmitter on engine 0 with its pad wired to RX of the receiver
    on engine 1: frames of 1 to 15 bytes from the host come back whole. At
    CLKDIV 1, 3.125 Mbit/s, the line is faster than the host port, so each
    frame is put in the TX FIFO with the transmitter stopped and popped
    after it has ended."""
    tx, rx = asm.assemble(TX_SOURCE), asm.assemble(RX_SOURCE)
    chip = model.Chip(2)
    chip.load(tx, eng=0, CLKDIV=div)
    chip.load(rx, eng=1, CLKDIV=div)
    chip.start(0)
    chip.start(1)
    to, back = model.Host(chip, eng=0), model.Host(chip, eng=1, pop=True)

    def clock(n):
        for _ in range(n):
            level = (chip.pins.out >> TX) & 1
            chip.set_input(TX, level)
            chip.set_input(RX, level)
            to.clock()
            back.clock()
            chip.clock()

    clock(100)
    frames = [ones(n, div + n) for n in (1, 15, 4, 9, 2, 12)]
    for data in frames:
        if div == 1:
            chip.engines[0].host_cfg(isa.CFG["CTRL"], 0)
        to.send(len(data) - 1, *data)
        while to.tx:
            clock(to.frame)
        chip.engines[0].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        clock(len(data) * 16 * 8 * div + 17 * back.frame)
    want = [byte for data in frames for byte in data]
    assert back.rx == want, f"CLKDIV {div}: {len(back.rx)} of {len(want)} bytes came back, the first {hexes(back.rx[:12])}"
