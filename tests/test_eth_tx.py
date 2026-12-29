"""Checks for programs/eth_tx.s, the 10BASE-T sender. The program,
mockingbird/ethernet.py and these tests were written by Claude
(docs/ai-use.md).

The four engines are set up as the program's header says and a host paced
like the real port feeds them. The two pins are compared on every clock of a
transmission with the line that ethernet.py builds from the definition:
preamble, delimiter and bytes in Manchester code, 3 clocks for each half of a
bit, and the start of idle behind them. 3 clocks are 50 ns at 60 MHz, which the
program needs; the chip is signed off at 50 MHz, see the program's header.

Not covered: the levels of a real line, the driver and the transformer. No
other Ethernet port has seen these pins.

Run alone:   python -m pytest tests/test_eth_tx.py -q
"""
import random

import pytest

from bench import fail, hexes, source
from mockingbird import asm, ethernet, isa, manchester, model

PROG = asm.assemble(source("eth_tx"))
TD, EN = 0, 1
FIFO, SEND, HALF, LINK = 40, 0, 32, 48                  # the START values of the header
NS = 1000 / 60                                          # one clock
HALF_BIT, IDLE = 3, 18                                  # clocks: 50 ns, and the 300 ns high after the last bit
WAITING, LONGEST, ALONE = 82, 108, 81                   # the header's numbers, held from both sides below; 82 are N and 81 bytes
PERIOD = 958_709                                        # clocks from one link pulse to the next, measured 2026-12-28
ME, ALL = bytes.fromhex("020000000001"), b"\xff" * 6    # an address of our own and everybody's


class Sender:
    """The chip as the header sets it up, and a host with the port's timing.
    pace: clocks from one host frame to the next."""

    def __init__(self, pace=model.Host.FRAME):
        self.chip, self.pace = model.Chip(4), pace
        for engine, start, link in ((0, FIFO, 0), (1, FIFO, 4), (2, SEND, 5), (3, HALF, 6)):
            self.chip.load(PROG, eng=engine, START=start, LINK=link)
            self.ctrl(engine, isa.CTRL_RUN | isa.CTRL_CLR)
        self.chip.clock(20)

    def ctrl(self, engine, value):
        self.chip.engines[engine].host_cfg(isa.CFG["CTRL"], value)

    def stalled(self):
        return bool(self.chip.engines[2].status() & isa.ST_STALLED)

    def send(self, data, top_up=True, fill=8):
        """One frame by the header's recipe -> how many bytes waited in the
        chip when it started. fill: clocks from one push to the next before
        the start. Nothing leaves the chip then, so they only matter for the
        time between two frames."""
        assert self.stalled()
        self.ctrl(2, 0)
        left, chip = [len(data), *data], self.chip
        while left and chip.engines[0].push(left[0]):
            del left[0]
            chip.clock(fill)
        waited = 1 + len(data) - len(left)
        self.host = model.Host(chip, frame=self.pace)
        self.host.send(*(left if top_up else []))
        self.ctrl(2, isa.CTRL_RUN)
        self.started = len(chip.trace)
        self.run((8 + len(data)) * 48 + 200)
        return waited

    def run(self, clocks):
        for _ in range(clocks):
            self.host.clock()
            self.chip.clock()

    def pins(self, since=0):
        return self.chip.pin_trace(TD)[since:], self.chip.pin_trace(EN)[since:]


def wrong(td, en, frames):
    """'' when the pins carry exactly these frames, each on every clock as
    defined, with the driver on from the first clock of the preamble to the
    end of the start of idle, and are low otherwise; else what differs."""
    t = 0
    for k, data in enumerate(frames):
        if 1 not in en[t:]:
            return f"frame {k} of {len(frames)} never started"
        at = en.index(1, t)
        if 1 in td[t:at]:
            return f"TD is high at clock {td.index(1, t)}, before frame {k}"
        want = ethernet.line(data, HALF_BIT) + [1] * IDLE
        seen = [level if drives else None for level, drives in zip(td[at:at + len(want)], en[at:])]
        if seen != want:
            d = next((i for i, pair in enumerate(zip(seen, want)) if pair[0] != pair[1]), len(seen))
            bit = d // (2 * HALF_BIT)
            return (f"frame {k}, {hexes(data[:4])} ...: clock {d} of {len(want)} is wrong, in half {d // HALF_BIT % 2 + 1} of bit"
                    f" {bit % 8} of byte {bit // 8 - 8}, where the preamble begins at byte -8")
        t = at + len(want)
        if en[t]:
            return f"the driver is still on {IDLE + 1} clocks after the last bit of frame {k}"
        td = td[:t] + [0] + td[t + 1:]                  # TD may fall a clock after EN
    if 1 in td[t:] or 1 in en[t:]:
        return f"a pin goes high after the last of {len(frames)} frames"
    return ""


def random_frame(length, seed=1):
    rng = random.Random(f"eth_tx {length} {seed}")
    return ethernet.frame(ALL, ME, 0x0800, rng.randbytes(length - 18))


def test_the_file():
    assert PROG.pins == {"TD": TD, "EN": EN} and PROG.cfg == {"SHIFT": isa.SHIFT_OUT_RIGHT, "CLKDIV": 1}
    assert [PROG.labels[name] for name in ("fifo", "send", "half", "link")] == [FIFO, SEND, HALF, LINK]
    assert len(PROG.words) == 54 and "Written by Claude; see docs/ai-use.md" in source("eth_tx")


def test_the_definition_by_hand():
    """The check sequence of 123456789 is cbf43926 in every catalogue of CRCs,
    and goes out low byte first. The line begins 0 1 1 0 0 1 1 0 in half
    bits, and the delimiter ends with two 1s."""
    assert ethernet.good(b"123456789" + bytes.fromhex("2639f4cb")) and not ethernet.good(b"123456789" + bytes.fromhex("cbf43926"))
    short = ethernet.frame(ALL, ME, 0x0806, b"\x01")
    assert len(short) == 64 and short[:15] == ALL + ME + b"\x08\x06\x01" and not any(short[15:60]) and ethernet.good(short)
    half_bits = ethernet.line([], 1)
    assert half_bits == [0, 1, 1, 0] * 31 + [0, 1, 0, 1] and len(half_bits) == 2 * 64
    assert ethernet.line([0x02], 1)[128:] == [1, 0, 0, 1] + [1, 0] * 6


FRAMES = {
    "an ARP request": ethernet.frame(ALL, ME, 0x0806, bytes.fromhex("0001080006040001") + ME + bytes([10, 0, 0, 2]) + bytes(6) + bytes([10, 0, 0, 1])),
    "zeros": bytes(64), "ones": b"\xff" * 64, "preambles": b"\x55" * 64, "delimiters": b"\xd5" * 64,
    "a frame that ends with a 0": random_frame(64, 2), "a frame that ends with a 1": random_frame(64, 1),
}


@pytest.mark.parametrize("name", FRAMES)
def test_the_line_is_the_definition(name):
    s, data = Sender(), FRAMES[name]
    if "ends with" in name:
        assert data[-1] >> 7 == int(name[-1])
    s.send(data)
    if found := wrong(*s.pins(), [data]):
        fail(f"{name}: {found}")
    others = [t for t, (out, oe) in enumerate(s.chip.trace) if out & ~3 or oe]
    assert not others and s.stalled(), f"another pad moved at clock {others[:1]}, or engine 2 does not wait"


def test_the_times():
    """50 ns, 300 ns and the rest are clocks of 60 MHz, inside what the
    definition asks for. The high that ends a frame is taken from the pin: 300
    ns after a last bit of 0 and 350 after a 1, whose second half is high."""
    assert HALF_BIT * NS == pytest.approx(ethernet.HALF_NS) and IDLE * NS == pytest.approx(300) and 300 >= ethernet.IDLE_NS
    for last, ns in ((0, 300), (1, 350)):
        s, data = Sender(), FRAMES[f"a frame that ends with a {last}"]
        s.send(data)
        td, en = s.pins()
        end = len(en) - en[::-1].index(1)
        high = end - (len(td[:end]) - td[:end][::-1].index(0))
        assert high * NS == pytest.approx(ns) and ethernet.IDLE_NS <= high * NS <= ethernet.IDLE_MOST_NS, f"high for {high} clocks after a {last}"


def test_two_frames_and_the_gap_between_them():
    """The second begins as the first did. It is the shortest there is, and
    the host pushes it with the port at its fastest: on the pins the driver is
    off between the two for longer than the gap asks for, 9.6 us or 576
    clocks."""
    s, frames = Sender(), [random_frame(75), random_frame(64)]
    waited = [s.send(data, fill=model.Host.FRAME) for data in frames]
    td, en = s.pins()
    if found := wrong(td, en, frames):
        fail(found)
    off = en.index(0, en.index(1))
    gap = en.index(1, off) - off
    assert waited == [76, 65] and gap * NS >= ethernet.GAP_NS and 1 not in td[off + 1:off + gap], f"the driver is off for {gap} clocks"


def test_the_longest_frame():
    """With the port at its fastest: N and 81 bytes wait, 108 get out whole
    and 109 do not, because the 109th is not there in time. Of 81 bytes all
    wait."""
    for length, whole in ((LONGEST, True), (LONGEST + 1, False)):
        s, data = Sender(), random_frame(length)
        assert s.send(data) == WAITING
        found = wrong(*s.pins(), [data])
        if bool(found) is whole:
            fail(f"{length} bytes: {found or 'whole, but the header gives ' + str(LONGEST)}")
        assert whole or f"of byte {LONGEST}," in found, found
    for length, whole in ((ALONE, True), (ALONE + 1, False)):
        s, data = Sender(), random_frame(length)
        s.send(data, top_up=False)
        assert bool(wrong(*s.pins(), [data])) is not whole, f"{length} bytes with nothing pushed after the start"


def test_a_byte_that_comes_too_late():
    """A slow port: half a bit is stretched, and from the late byte on the
    two halves are 3 clocks apart again. The frame after it is whole."""
    s, data = Sender(pace=700), random_frame(100)
    assert s.send(data) == WAITING
    s.run(20 * 700)
    td, en = s.pins()
    at, line = en.index(1), ethernet.line(data, HALF_BIT)
    seen = td[at:]
    late = next(i for i, pair in enumerate(zip(seen, line)) if pair[0] != pair[1])
    byte = (late - 1) // 48 - 8                             # the last one that was whole
    tail = ethernet.line(data, HALF_BIT)[-48:] + [1] * IDLE
    end = len(en) - 1 - en[::-1].index(1) - at + 1
    assert WAITING <= byte + 1 < 100 and seen[end - len(tail):end] == tail, (byte, end)
    assert s.stalled() and not s.chip.engines[0].tx
    now, s.pace, after = len(s.chip.trace), model.Host.FRAME, random_frame(64)
    s.send(after)
    if found := wrong(*s.pins(now), [after]):
        fail(f"the frame after a broken one: {found}")


def test_the_queue_alone():
    """One engine with the part that makes the queue longer: what goes in
    comes out, in order. Two of them in a row would hide a byte that each
    turns round."""
    chip, data = model.Chip(1), random.Random("the queue").randbytes(isa.FIFO_DEPTH)
    chip.load(PROG, START=FIFO)
    chip.start()
    for byte in data:
        assert chip.engines[0].push(byte)
    chip.clock(len(data) * 48)
    assert bytes(chip.engines[0].rx) == data


def test_link_pulses():
    """The part alone on engine 3: a quiet line first, then a pulse of 100 ns
    every 16 ms, TD set a clock before the driver goes on and a clock after
    it is off."""
    chip = model.Chip(1)
    chip.load(PROG, START=LINK)
    chip.start()
    chip.clock(2 * PERIOD)
    td, en = model.runs(chip.pin_trace(TD)), model.runs(chip.pin_trace(EN))
    if (td, en) != ([(0, PERIOD - 9), (1, 8), (0, PERIOD - 8), (1, 8), (0, 1)], [(0, PERIOD - 8), (1, 6), (0, PERIOD - 6), (1, 6), (0, 2)]):
        fail(f"(level, clocks) of TD {td}, of EN {en}")
    assert 6 * NS == pytest.approx(ethernet.PULSE_NS[0])
    assert ethernet.PULSE_MS[0] < PERIOD * NS / 1e6 < ethernet.PULSE_MS[1] and round(PERIOD * NS / 1e6, 1) == 16.0


@pytest.mark.parametrize("clocks", range(12))
def test_from_link_pulses_back_to_frames(clocks):
    """Engine 3 is taken out of a link pulse at any clock: both pins go low,
    and the next frame is whole."""
    s = Sender()
    three = s.chip.engines[3]
    three.host_cfg(isa.CFG["START"], PROG.labels["pulse"])  # the wait before it is left out
    s.ctrl(3, isa.CTRL_RUN | isa.CTRL_CLR)
    s.chip.clock(clocks)
    three.host_cfg(isa.CFG["START"], HALF)
    s.ctrl(3, isa.CTRL_RUN | isa.CTRL_CLR)
    s.chip.clock(3)
    now, data = len(s.chip.trace), random_frame(64)
    s.send(data)
    if found := wrong(*s.pins(now - 1), [data]):
        fail(f"{clocks} clocks into the pulse: {found}")
