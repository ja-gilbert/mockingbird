"""Checks for programs/eth_rx.s and programs/eth_tx.s together: one chip that
is a 10BASE-T port, one direction at a time, and two chips on one wire. The
programs, mockingbird/ethernet.py and these tests were written by Claude
(docs/ai-use.md).

The chip is set up by the table in the header of eth_rx.s, once. After that
the host changes only START, LINK and CTRL. Whatever it does takes a frame of
its port, 196 clocks. The line runs on meanwhile. The clock is 60 MHz here;
the chip is signed off at 50 MHz, see the programs' headers.

Run alone:   python -m pytest tests/test_eth_port.py -q
"""
import random

import pytest

from bench import source
from mockingbird import asm, ethernet, isa, model

HEAR, SAY = asm.assemble(source("eth_rx")), asm.assemble(source("eth_tx"))
TD, EN, RX = 0, 1, 1                                    # RX is an input, EN an output of the same number
LISTENING = ((0, 0), (40, 4), (40, 5), (48, 0))         # START and LINK of the four engines: the header's table
SENDING = ((28, 0), (40, 4), (0, 5), (32, 6))
NS = 1000 / 60                                          # one clock
LONGEST, WAITING = 107, 82                              # bytes, listening: with a host that pops at once, and that comes after the end
AGAIN, DEAF = 168, 164.5                                # us after a frame of 64 bytes that came in: from when the next one is heard, and until when it is not
RUN_CLR = isa.CTRL_RUN | isa.CTRL_CLR


def a_frame(length, seed=1):
    rng = random.Random(f"eth_port {length} {seed}")
    return ethernet.frame(rng.randbytes(6), rng.randbytes(6), 0x0800, rng.randbytes(length - 18))


class Port:
    """.line has the changes that are still to come, as (ns, level)."""

    def __init__(self):
        self.chip, self.line = model.Chip(4), []
        for engine, (start, link) in enumerate(LISTENING):
            self.chip.load(SAY if engine else HEAR, eng=engine, START=start, LINK=link)
            self.chip.engines[engine].host_cfg(isa.CFG["CTRL"], RUN_CLR)

    def clock(self, clocks=1):
        for _ in range(clocks):
            while self.line and self.line[0][0] <= len(self.chip.trace) * NS:
                self.chip.set_input(RX, self.line.pop(0)[1])
            self.chip.clock()

    def arrives(self, data, after=300, **how):
        """This frame begins so many clocks from now."""
        self.line = ethernet.changes(ethernet.line(data, 1), (len(self.chip.trace) + after) * NS, **how)

    def frame(self, engine, act, needs=0):
        """One frame of the host port: act, unless the status it sees first
        lacks a bit it needs -> what came of it."""
        e = self.chip.engines[engine]
        self.clock(model.Host.LATCH)
        ok = e.status() & needs == needs
        self.clock(model.Host.APPLY - model.Host.LATCH)
        done = act(e) if ok else None
        self.clock(model.Host.FRAME - model.Host.APPLY)
        return done

    def cfg(self, engine, **registers):
        for name, value in registers.items():
            self.frame(engine, lambda e: e.host_cfg(isa.CFG[name], value))

    def pop(self):
        return self.frame(2, lambda e: e.pop(), isa.ST_RX_VALID)

    def receive(self):
        """The bytes from the first one on until a POP finds nothing."""
        for _ in range(200):
            if (byte := self.pop()) is not None:
                break
        got = []
        while byte is not None:
            got.append(byte)
            byte = self.pop()
        return bytes(got)

    def starts(self, table):
        """START counts from the next CLR, so the host writes the values of the
        other column at any time before the turn."""
        for engine, (start, _) in enumerate(table):
            if start != (LISTENING if table is SENDING else SENDING)[engine][0]:
                self.cfg(engine, START=start)

    def to_send(self):
        """-> how many clocks the turn takes. START for the turn back is
        written at once: the longest frame leaves no time for it later."""
        self.starts(SENDING)
        begin = len(self.chip.trace)
        for engine in (0, 1, 2):
            self.cfg(engine, CTRL=RUN_CLR)
        self.cfg(3, LINK=SENDING[3][1], CTRL=RUN_CLR)
        clocks = len(self.chip.trace) - begin
        self.starts(LISTENING)
        return clocks

    def to_listen(self):
        """The same. Engine 0 listens when the third frame is over."""
        begin = len(self.chip.trace)
        self.cfg(3, LINK=LISTENING[3][1])
        for engine in (2, 0, 3):
            self.cfg(engine, CTRL=RUN_CLR)
        return len(self.chip.trace) - begin

    def out(self):
        """Asks engine 2 until its frame is out -> the clock at which EN fell."""
        while not self.frame(2, lambda e: True, isa.ST_STALLED):
            pass
        en = self.chip.pin_trace(EN)
        return len(en) - en[::-1].index(1)

    def push(self, data):
        """By the header of eth_tx.s: N and the bytes, RUN when one is refused
        or all are in."""
        assert self.chip.engines[2].stalled and self.chip.engines[2].pc == 2
        self.cfg(2, CTRL=0)
        left = [len(data), *data]
        while left:
            took = self.frame(0, lambda e: e.push(left[0]))
            if took:
                del left[0]
            elif not self.chip.engines[2].run:
                self.cfg(2, CTRL=isa.CTRL_RUN)
        if not self.chip.engines[2].run:
            self.cfg(2, CTRL=isa.CTRL_RUN)

    def send(self, data):
        """-> whether the pins carry this frame, and nothing else."""
        begin = len(self.chip.trace)
        self.push(data)
        self.out()
        td, en, want = self.chip.pin_trace(TD)[begin:], self.chip.pin_trace(EN)[begin:], ethernet.line(data, 3) + [1] * 18
        at = en.index(1)
        return td[at:at + len(want)] == want and 1 not in td[:at] + en[at + len(want):] and en[at:at + len(want)] == [1] * len(want)


def test_a_port_takes_turns():
    """Listen, send, listen, send, listen: every frame is whole, and no program
    is loaded again. With START written before, a turn is 5 frames of the
    host's port to send and 4 to listen."""
    p = Port()
    p.arrives(a_frame(64, 0))
    assert p.receive() == a_frame(64, 0)
    for k, (out, back) in enumerate(((64, LONGEST), (108, 64))):
        assert p.to_send() == 5 * model.Host.FRAME
        assert p.send(a_frame(out, k)), f"the frame of {out} bytes that it sends"
        assert p.to_listen() == 4 * model.Host.FRAME
        p.arrives(a_frame(back, k), 30)
        assert p.receive() == a_frame(back, k), f"the frame of {back} bytes that comes back"


HEARS, GAP = 15.5, 9.6 - 0.3                            # us after EN fell: from when it hears; the shortest gap, less the start of idle


@pytest.mark.parametrize("length", (64, 108))
def test_what_follows_a_frame_that_it_sent(length):
    """The host asks engine 2 until the frame is out, at any place of its own
    frames, and turns. A frame that begins 15.5 us after EN fell is heard. One
    that begins after the shortest gap is lost, without a byte; the next one
    is whole."""
    lost, heard = a_frame(64, 4), a_frame(64, 5)
    for idle in range(0, 70, 10):
        for us, follows in ((HEARS, None), (GAP, lost)):
            p = Port()
            p.to_send()
            begin = len(p.chip.trace)
            p.push(a_frame(length, 3))
            p.clock(20)
            fell = (p.chip.pin_trace(EN).index(1, begin) + (8 + length) * 48 + 18) * NS
            first = ethernet.changes(ethernet.line(follows or heard, 1), fell + 1000 * us)
            p.line = first + ethernet.changes(ethernet.line(heard, 1), first[-1][0] - 300 + ethernet.GAP_NS) * bool(follows)
            p.clock(idle)
            assert p.out() * NS == fell
            p.to_listen()
            assert p.receive() == heard, f"{length} bytes sent, the host {idle} clocks later, the next frame {us} us after EN fell"


def test_a_frame_that_the_host_gives_up():
    """Bytes that wait in the queue, or a frame that stands still because its
    last bytes never came: the turn to sending, once more, empties the queue
    and lets the line go. Then the turn to listening leaves nothing to pop."""
    for pushed, started in ((100, False), (90, True)):
        p, data = Port(), a_frame(100, 6)
        p.to_send()
        p.cfg(2, CTRL=0)
        for byte in [len(data), *data[:pushed]]:
            if not p.frame(0, lambda e: e.push(byte)):
                break
        if started:
            p.cfg(2, CTRL=isa.CTRL_RUN)
            p.clock(100 * 48)
            assert p.chip.engines[2].stalled and p.chip.pins.out >> EN & 1, "it waits for a byte and holds the line"
        p.to_send()
        assert not p.chip.pins.out >> EN & 1 and not p.chip.pins.out >> TD & 1
        p.to_listen()
        assert p.receive() == b""
        p.arrives(data)
        assert p.receive() == data


def test_two_frames_come_in_without_a_turn():
    """After the POP that found nothing the host pushes a byte to engine 0, as
    the header of eth_rx.s says, and the chip listens again. That POP comes
    late, because the host is slower than the line: a frame that begins 168 us
    after the end of one of 64 bytes is heard, one that begins 164.5 us after
    it is lost without a byte, and the frame after that is whole."""
    first, lost, heard = a_frame(64, 7), a_frame(64, 8), a_frame(64, 9)
    for place in range(0, model.Host.FRAME, 14):
        for us, follows in ((AGAIN, None), (DEAF, lost)):
            p = Port()
            p.arrives(first, 300 + place)
            end = p.line[0][0] + 72 * 800
            p.line += ethernet.changes(ethernet.line(follows or heard, 1), end + 1000 * us)
            if follows:
                p.line += ethernet.changes(ethernet.line(heard, 1), p.line[-1][0] + ethernet.GAP_NS)
            assert p.receive() == first
            assert p.frame(0, lambda e: e.push(0))
            assert p.receive() == heard, f"place {place}, the next frame {us} us after the first"
            assert p.frame(0, lambda e: e.push(0)) and p.receive() == b""


@pytest.mark.parametrize("length", [LONGEST, LONGEST + 2])
def test_the_longest_frame_with_three_engines(length):
    """The host pops from before it begins, at any place of its own frames.
    A frame one byte above the header's number gets through at some places."""
    data = a_frame(length)
    for place in range(0, model.Host.FRAME, 28):
        p = Port()
        p.arrives(data, 300 + place)
        got, lost = p.receive(), bool(p.chip.engines[0].status() & isa.ST_RX_OVF)
        assert (got == data and not lost) if length == LONGEST else (got != data and lost), f"place {place}: {len(got)} bytes"


def test_the_longest_frame_from_a_fast_sender():
    """2 % fast: one byte less. At these places 107 bytes lose one."""
    for length in (LONGEST - 1, LONGEST):
        for place in (113, 140, 171) + tuple(range(0, model.Host.FRAME, 28)) * (length < LONGEST):
            p, data = Port(), a_frame(length)
            p.arrives(data, 300 + place, half=50 * (1 - 0.02))
            got, lost = p.receive(), bool(p.chip.engines[0].status() & isa.ST_RX_OVF)
            assert (got == data and not lost) is (length < LONGEST), f"{length} bytes, place {place}"


def test_a_host_that_comes_late():
    for length in (WAITING, WAITING + 1):
        p, data = Port(), a_frame(length)
        p.arrives(data)
        p.clock((length + 12) * 48 + 300)
        assert (p.receive() == data) is (length == WAITING), f"{length} bytes"


@pytest.mark.parametrize("clocks", range(0, 2400, 200))
def test_a_frame_that_comes_in_during_the_turn(clocks):
    """It is lost, and nothing of it is left in the chip: what goes out next
    is whole."""
    p = Port()
    p.arrives(a_frame(64, 1), 100)
    p.clock(clocks)
    p.to_send()
    assert p.send(a_frame(64, 2))


@pytest.mark.parametrize("ppm", (-200, 200))
def test_two_chips(ppm):
    """What one sends the other hears. Their clocks are as far apart as the
    standard allows."""
    data, a, b = a_frame(LONGEST), Port(), Port()
    a.to_send()
    a.send(data)
    wire = model.runs([level & drives for level, drives in zip(a.chip.pin_trace(TD), a.chip.pin_trace(EN))])
    t = 0
    for level, clocks in wire:
        b.line.append((t * NS * (1 + ppm / 1e6), level))
        t += clocks
    assert b.receive() == data
