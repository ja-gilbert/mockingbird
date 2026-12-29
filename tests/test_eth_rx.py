"""Checks for programs/eth_rx.s, the 10BASE-T receiver. The program,
mockingbird/ethernet.py and these tests were written by Claude
(docs/ai-use.md).

The line is a list of edges in nanoseconds, built from the definition by
ethernet.py. A test can move every edge, change the sender's speed and shift
the whole line against the chip's clock. The chip takes the level once in
every clock of 60 MHz, 16.67 ns; it is signed off at 50 MHz, see the
program's header. What the host pops has to be the frame, byte for byte.

Not covered: the levels of a real line, its transformer and its receiver,
which may add an edge of their own. No other Ethernet port has been on the
pin.

Run alone:   python -m pytest tests/test_eth_rx.py -q
"""
import random

import pytest

from bench import fail, hexes, source
from mockingbird import asm, ethernet, isa, manchester, model

PROG = asm.assemble(source("eth_rx"))
RX, FIFO, WAITING = 1, 28, PROG.labels["over"] + 1      # the pin, a START of the header, and the word that waits for the host
QUIET = 18                                              # clocks: how long the line has to be low before a frame
NS = 1000 / 60                                          # one clock
PPM = (-300, 0, 300)                                    # the header's 0.03 %; the sender's clock and the chip's are each allowed 100
MOVED, TOO_FAR = 8.2, 8.4                               # ns, the header's limit and just above it
SPEED = 0.02                                            # the header's limit for the sender's speed, with edges that are in place
LONGEST, LATE = 150, 115                                # bytes: popped at full speed, and with a host that comes after the end
AFTER = {64: (168, 164.5), LONGEST: (380, 376)}           # us after a frame of so many bytes that the host pops: from when the next one is heard, and until when it is not
PAIR = 157                                              # bytes: two frames after the shortest gap, with the host's byte pushed before them
LEFT = asm.assemble("PUSH NOBLOCK\n" * 64)               # what another program may have left behind this one


def random_frame(length=64, seed=1):
    rng = random.Random(f"eth_rx {length} {seed}")
    return ethernet.frame(rng.randbytes(6), rng.randbytes(6), 0x0800, rng.randbytes(length - 18))


class Receiver:
    """Engine 0 alone, with a host that takes each byte at once. .got has them."""

    def __init__(self, prog=PROG):
        self.chip = model.Chip(1)
        self.chip.load(prog)
        self.chip.start()
        self.engine, self.got = self.chip.engines[0], b""

    def take(self, levels):
        """One level for each clock -> the bytes that came of them."""
        before = len(self.got)
        for level in levels:
            self.chip.set_input(RX, level)
            self.chip.clock()
            while self.engine.rx:
                self.got += bytes([self.engine.pop()])
        return self.got[before:]

    def hear(self, *lines, clocks=None):
        """The same for these lists of changes, one after the other."""
        line = [change for part in lines for change in part]
        return self.take(ethernet.sampled(line, clocks or int(line[-1][0] / NS) + 40, NS))

    def waits(self):
        """Whether it has a frame and waits for the host."""
        return self.engine.stalled and self.engine.pc == WAITING


def on_the_line(data, start=600.0, **how):
    return ethernet.changes(ethernet.line(data, 1), start, **how)


def heard(data, places=12, ppm=PPM, levels=None, **how):
    """(how many of the runs give exactly this frame, how many there are): the
    line at so many places between two clocks, for each speed of the sender.
    levels: what is on the line, if it is not this frame as it should be."""
    levels = levels or ethernet.line(data, 1)
    runs = [Receiver().hear(ethernet.changes(levels, 600 + k * NS / places, half=50 * (1 + p / 1e6), **how)) for k in range(places) for p in ppm]
    return sum(got == data for got in runs), len(runs)


def test_the_file():
    assert PROG.pins == {"RX": RX} and PROG.cfg == {"SHIFT": isa.SHIFT_IN_RIGHT, "JMPPIN": RX, "CLKDIV": 1}
    assert PROG.labels["start"] == 0 and PROG.labels["fifo"] == FIFO and len(PROG.words) == 32
    assert "Written by Claude; see docs/ai-use.md" in source("eth_rx")


FRAMES = {
    "zeros": bytes(64), "ones": b"\xff" * 64, "preambles": b"\x55" * 64, "delimiters": b"\xd5" * 64, "0f": b"\x0f" * 64,
    "a frame that ends with a 0": random_frame(64, 1), "a frame that ends with a 1": random_frame(64, 2),
}


@pytest.mark.parametrize("name", FRAMES)
def test_every_place_between_two_clocks(name):
    data = FRAMES[name]
    if "ends with" in name:
        assert data[-1] >> 7 == int(name[-1])
    right, runs = heard(data)
    assert right == runs == 36, f"{name}: {right} of {runs} are right"


# The edges a byte is timed from, which are in the middle of its first bit, against all others; and the two directions.
def timed_from(n):
    return n % 16 == 1


MOVES = {
    "timed from an early edge": lambda n, level: -1 if timed_from(n) else 1, "timed from a late edge": lambda n, level: 1 if timed_from(n) else -1,
    "slow to rise": lambda n, level: 1 if level else -1, "slow to fall": lambda n, level: -1 if level else 1,
    "at random": lambda n, level: random.Random(n).choice((-1, 1)),
}


@pytest.mark.parametrize("name", MOVES)
def test_edges_that_come_early_or_late(name):
    """At the limit every frame is read, wherever the line is between two
    clocks. A little above it some are not."""
    for ns, every in ((MOVED, True), (TOO_FAR, False)):
        right, runs = heard(random_frame(), 24, move=lambda n, level: ns * MOVES[name](n, level))
        if (right == runs) is not every:
            fail(f"every edge moved by {ns} ns, {name}: {right} of {runs} frames are right")


def test_the_last_bit_of_the_delimiter_comes_late():
    """The first byte is timed from an edge of its own, not from that bit."""
    last = len(ethernet.line([], 1)) - 1
    right, runs = heard(random_frame(), 24, move=lambda n, level: MOVED if n == last else -MOVED / 2 if timed_from(n) else -MOVED)
    assert right == runs, f"{right} of {runs} frames are right"


def test_a_sender_that_is_fast_or_slow():
    for off, every in ((SPEED, True), (1.15 * SPEED, False)):
        right, runs = heard(random_frame(), ppm=(-1e6 * off, 1e6 * off))
        assert right == (runs if every else 0), f"{100 * off:.1f} % off: {right} of {runs} frames are right"


@pytest.mark.parametrize("ns, off, every", [(6, 0.005, True), (4, 0.01, True), (0.3, SPEED, True),
                                            (MOVED, 0.0004, False), (6, 0.01, False), (4, 0.015, False), (0.5, SPEED, False)])
def test_speed_and_edges_share_one_margin(ns, off, every):
    """The header's pairs, and the next step beyond each. With every pattern
    of the edges, at 24 places, for a sender that is fast and one that is
    slow."""
    wrong = total = 0
    for name in MOVES:
        right, runs = heard(random_frame(), 24, ppm=(-1e6 * off, 1e6 * off), move=lambda n, level: ns * MOVES[name](n, level))
        wrong, total = wrong + runs - right, total + runs
        if wrong:
            break
    assert (wrong == 0) is every, f"edges {ns} ns off, the sender {100 * off} % off: {wrong} of {total} frames are wrong"


def opened(line, when):
    """What gets through a receiver circuit that lets the line pass from this time on."""
    level = ([0] + [level for ns, level in line if ns <= when])[-1]
    return [(when, 1)] * level + [change for change in line if change[0] > when]


PULSE = [(500.0, 1), (600.0, 0)]                        # a link pulse, 100 ns


def test_the_first_bits_of_the_preamble_may_be_lost():
    """Receiver circuits open late, anywhere in a bit: here after 0 to 30 bits,
    in steps of a third of a clock. Before that there was a link pulse. The
    edges are moved so that what is left of a pulse is close to the next one,
    as the two 1s at the end of the delimiter are."""
    data = random_frame()
    line = on_the_line(data, 1500.0, move=lambda n, level: MOVED * MOVES["slow to fall"](n, level))
    wrong = [n for n in range(540) if Receiver().hear(PULSE, opened(line, 1500.0 + n * NS / 3)) != data]
    assert not wrong, f"opened {[round(n * NS / 300, 2) for n in wrong[:8]]} ... bits after the preamble began: {len(wrong)} of 540 are wrong"


@pytest.mark.parametrize("lost", range(4))
def test_the_first_bit_that_comes_is_wrong(lost):
    """A transceiver may give a first bit that is not the line's (data sheet
    of the ML4658, "Reception"). Here so many bits of the preamble are lost
    and the next one is turned over: a 0 for a 1, or a 1 for a 0."""
    data = random_frame()
    levels = ethernet.line(data, 1)[2 * lost:]
    levels[:2] = levels[1], levels[0]
    for name in ("slow to fall", "slow to rise", "at random"):
        right, runs = heard(data, levels=levels, move=lambda n, level: MOVED * MOVES[name](n, level))
        assert right == runs, f"{lost} bits lost, edges {name}: {right} of {runs} frames are right"


def with_preamble(data, preamble, delimiter=ethernet.DELIMITER):
    return manchester.encode(manchester.bits_of([*preamble, delimiter, *data]), 1)


def test_what_counts_as_the_delimiter():
    """0 1 1, not all eight bits. The patterns are those of the MAC test suite
    of the UNH InterOperability Laboratory, tests 4.1.7 and 4.1.9; a byte is
    written here as it goes over the line, its first bit on the left.

    A frame without the delimiter has to be dropped. Here it gives no byte, or
    bytes whose check sequence is wrong. A preamble that is not 1 0 1 0 ...
    should do no harm, and the suite says that at 10 Mbit/s it can: zeros and
    ones do none here, but 1 0 1 1 in it ends the preamble too early. The
    frame after any of these is whole."""
    def wire(bits):
        return int(bits[::-1], 2)

    usual, after = [0x55] * 7, random_frame(64, 9)
    cases = {
        "4.1.7 A, a preamble byte in place of the delimiter": (usual, wire("10101010"), False),
        "4.1.7 B, 10011011 in place of the delimiter": (usual, wire("10011011"), False),
        "4.1.9 A, zeros": ([0x55] + [0] * 6, ethernet.DELIMITER, True),
        "4.1.9 B, 01111111 and ones": ([0x55, wire("01111111")] + [0xFF] * 5, ethernet.DELIMITER, True),
        "4.1.9 C, ends with 10101000 10101111": ([0x55] * 5 + [wire("10101000"), wire("10101111")], ethernet.DELIMITER, False),
    }
    for name, (preamble, delimiter, taken) in cases.items():
        for seed in (8, 10, 11):                        # without a delimiter these give 64 bytes, 3 and none
            r, data = Receiver(), random_frame(64, seed)
            got = r.hear(ethernet.changes(with_preamble(data, preamble, delimiter), 600.0))
            assert (got == data) is taken and ethernet.good(got) is taken and r.waits() is bool(got), f"{name}: {len(got)} bytes"
            if got:
                r.engine.push(0)
            assert r.hear(on_the_line(after)) == after, f"the frame after {name}"


def test_a_preamble_as_short_as_the_delimiter():
    data = random_frame()
    levels = ethernet.line(data, 1)[-2 * 8 * (1 + len(data)):]
    assert levels[:16] == [0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1]
    assert Receiver().hear(ethernet.changes(levels, 600.0)) == data


@pytest.mark.parametrize("ns", [20, 40, 60, 100, 200, 500])
def test_link_pulses_do_nothing(ns):
    """60 to 200 ns wide is what a receiver has to expect. No byte comes of
    one, and the frame after it is whole."""
    data = random_frame()
    for k in range(6):
        begin = 500 + k * NS / 6
        r = Receiver()
        assert r.hear([(begin, 1), (begin + ns, 0)], clocks=100) == b"" and not r.waits()
        assert Receiver().hear([(begin, 1), (begin + ns, 0)], on_the_line(data, 1500.0)) == data, f"a pulse of {ns} ns, place {k}"


def test_the_line_has_to_be_low_before_a_frame():
    """For 18 clocks; 17 are enough at every other place of the looks, 16 at
    none. Else the program takes it for the middle of a frame."""
    data = random_frame()
    first = [1] * 3 + ethernet.sampled(ethernet.changes(ethernet.line(data, 1)), 3600, NS)[6:]       # from its first rise on
    for high in range(40, 46):
        for low, heard in ((QUIET, True), (QUIET - 2, False)):
            assert (Receiver().take([1] * high + [0] * low + first) == data) is heard, f"low for {low} clocks after {high} of high"


@pytest.mark.parametrize("how", ("started", "let go"))
def test_inside_a_frame(how):
    """Started, or let go by the host's byte, while a frame is on the line: it
    waits for the end of that one, wherever this was, and takes the next, 9.6
    us later."""
    first, second = random_frame(64, 3), random_frame(64, 4)
    end = 600 + 72 * 800
    levels = ethernet.sampled([*on_the_line(first), *on_the_line(second, end + ethernet.GAP_NS)], int((2 * end + 11_000) / NS), NS)
    for now in range(int(600 / NS), int(end / NS), 53):
        r = Receiver()
        if how == "let go":
            assert r.hear(on_the_line(second)) == second and r.waits()
            assert r.take(levels[now - 9:now]) == b""
            r.engine.push(0)
        assert r.take(levels[now:]) == second, f"{how} {now * NS - 600:.0f} ns after the frame began"


def test_one_frame_for_each_byte_from_the_host():
    """After a frame it waits, and does not hear the next one. A byte lets one
    frame in, two bytes two."""
    r, frames = Receiver(), [random_frame(64, n) for n in range(4)]
    assert r.hear(on_the_line(frames[0])) == frames[0] and r.waits()
    assert r.hear(on_the_line(frames[1])) == b"" and r.waits()
    r.engine.push(0xFF)
    assert r.hear(on_the_line(frames[2])) == frames[2] and r.waits()
    for byte in (0, 1):
        r.engine.push(byte)
    follows = 600 + 72 * 800 + ethernet.GAP_NS
    assert r.hear(on_the_line(frames[3]), on_the_line(frames[0], follows)) == frames[3] + frames[0] and r.waits()


def test_a_delimiter_with_nothing_behind_it():
    """No byte was pushed, so the host does not know of it. The program does
    not wait for one, but for the next frame; also when there was one before."""
    data = random_frame()
    for high in (300, 1000):
        r = Receiver()
        for _ in range(2):
            assert r.hear(ethernet.changes(ethernet.line([], 1), 600.0, idle=high)) == b"" and not r.waits()
            assert r.hear(on_the_line(data)) == data and r.waits()
            r.engine.push(0)


@pytest.mark.parametrize("stays", (0, 1))
def test_a_line_that_breaks_off(stays):
    """In the preamble: no byte comes of it. Later: the bytes before that place
    are there, and at most one more. The next frame is whole, though its line
    opens late, with 12 ns of the first pulse."""
    data, after = random_frame(64, 5), random_frame(64, 6)
    levels, late = ethernet.line(data, 1), opened(on_the_line(after), 600 + 150 - 12)
    for halves in range(1, 2 * 88):                     # up to the end of byte 2
        r, end = Receiver(), 600 + 50 * halves
        got = r.hear([c for c in ethernet.changes(levels[:halves], 600.0, idle=0) if c[0] < end] + [(end, stays), (end + 3000, 0)])
        whole = max(0, halves // 16 - 8)
        assert got[:whole] == data[:whole] and len(got) <= whole + (halves > 128), f"after half bit {halves}: {hexes(got)}"
        assert r.waits() is bool(got)
        if got:
            r.engine.push(0)
        assert r.hear(late) == after, f"the frame after one that broke off in half bit {halves}"


def test_bits_left_over():
    """A frame may end with 1 to 7 bits too many, and is to be taken without
    them (the same test suite, 4.1.8). Whatever they are and however long the
    start of idle is, they come as one byte more."""
    data, rng = random_frame(), random.Random("eth_rx bits left over")
    for bits in range(1, 8):
        for idle in (ethernet.IDLE_NS, 300.0, 450.0):
            extra = [half for _ in range(bits) for half in rng.choice(([1, 0], [0, 1]))]
            got = Receiver().hear(ethernet.changes(ethernet.line(data, 1) + extra, 600.0, idle=idle))
            assert got[:-1] == data and len(got) == len(data) + 1 and ethernet.good(got[:-1]), f"{bits} bits {extra}, then high for {idle} ns"


def test_the_shortest_start_of_idle():
    for data in (random_frame(64, 1), random_frame(64, 2)):
        right, runs = heard(data, idle=ethernet.IDLE_NS)
        assert right == runs


class Queue:
    """The four engines as the header sets them up, and a host with the
    port's timing on engine 3."""

    def __init__(self):
        self.chip = model.Chip(4)
        for n in range(4):
            self.chip.load(LEFT, eng=n)
            self.chip.load(PROG, eng=n, START=FIFO if n else 0, LINK=isa.LINK_EN | n - 1 if n else 0)
            self.chip.engines[n].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)

    def hear(self, line, host_from, clocks):
        """The host begins to pop at this clock -> (the bytes, the clocks from one to the next)."""
        host, when = model.Host(self.chip, eng=3, pop=True), []
        for t, level in enumerate(ethernet.sampled(line, clocks, NS)):
            self.chip.set_input(RX, level)
            if t >= host_from:
                host.clock()
                if len(host.rx) > len(when):
                    when.append(t)
            self.chip.clock()
        return bytes(host.rx), {after - before for before, after in zip(when, when[1:])}

    def follow(self, line, host_from, clocks, ahead=0):
        """One host on the port, a frame of 196 clocks for each thing it does.
        It pops engine 3, and after a POP that finds nothing behind a byte it
        pushes a byte to engine 0. ahead: it pushes so many before the line
        begins, and none later -> the bytes, cut where a POP found nothing."""
        levels = iter(ethernet.sampled(line, clocks + model.Host.FRAME, NS))

        def frame(engine, act, needs=0):
            for t in range(model.Host.FRAME):
                if t == model.Host.LATCH:
                    ok = self.chip.engines[engine].status() & needs == needs
                if t == model.Host.APPLY:
                    done = act(self.chip.engines[engine]) if ok else None
                self.chip.set_input(RX, next(levels))
                self.chip.clock()
            return done

        for _ in range(host_from):
            self.chip.set_input(RX, next(levels))
            self.chip.clock()
        for _ in range(ahead):
            assert frame(0, lambda e: e.push(0))
        cut = [b""]
        while len(self.chip.trace) < clocks:
            byte = frame(3, lambda e: e.pop(), isa.ST_RX_VALID)
            if byte is not None:
                cut[-1] += bytes([byte])
            elif cut[-1]:
                cut.append(b"")
                if not ahead:
                    assert frame(0, lambda e: e.push(0))
        return cut[:-1] if cut[-1] == b"" else cut

    def lost_some(self):
        return bool(self.chip.engines[0].status() & isa.ST_RX_OVF)


@pytest.mark.parametrize("length", [64, LONGEST, LONGEST + 3])
def test_the_longest_frame(length):
    """The host pops from before the frame begins, at any place of its own
    frames. From the first byte to the last every POP finds one, so the first
    that finds nothing says that the frame is over."""
    data = random_frame(length)
    for host_from in range(0, model.Host.FRAME, 28):
        q = Queue()
        got, gaps = q.hear(on_the_line(data), host_from, (length + 12) * model.Host.FRAME)
        if length <= LONGEST:
            assert got == data and gaps == {model.Host.FRAME} and not q.lost_some(), f"the host began at clock {host_from}"
        else:
            assert got != data and q.lost_some()


def test_the_longest_frame_from_a_fast_sender():
    """2 % fast: one byte less. At clocks 16 to 19 of the host's frames 150
    bytes lose one."""
    for length in (LONGEST - 1, LONGEST):
        for host_from in (16, 17, 18, 19) + tuple(range(0, model.Host.FRAME, 28)) * (length < LONGEST):
            q, data = Queue(), random_frame(length)
            got, _ = q.hear(on_the_line(data, half=50 * (1 - SPEED)), host_from, (length + 12) * model.Host.FRAME)
            assert (got == data and not q.lost_some()) is (length < LONGEST), f"{length} bytes, the host began at clock {host_from}"


def test_a_host_that_comes_late():
    """115 bytes wait in the chip. One more is lost, and engine 0 says so."""
    for length, whole in ((LATE, True), (LATE + 1, False)):
        q, data = Queue(), random_frame(length)
        got, _ = q.hear(on_the_line(data), (length + 12) * 48, (length + 12) * (48 + model.Host.FRAME))
        assert (got == data) is whole and q.lost_some() is not whole and got[:LATE] == data[:LATE]


@pytest.mark.parametrize("length", AFTER)
def test_what_follows_a_frame_that_it_received(length):
    """The line brings a byte in 48 clocks and the host takes one in 196, so
    48 of 64 bytes still wait when the frame is over, and the POP that finds
    nothing comes late. Only then does the host push its byte. A frame that
    begins 168 us after the end of the first is heard, wherever the host's
    frames are. One that begins 164.5 us after it, or after the shortest gap,
    is lost without a byte, and the frame after that is whole. After 150
    bytes it is 380 and 376 us."""
    first, lost, heard = random_frame(length, 1), random_frame(64, 2), random_frame(64, 3)
    hears, deaf = AFTER[length]
    end = 600 + (8 + length) * 800
    for host_from in range(0, model.Host.FRAME, 7 if length == 64 else 28):
        for us, follows in ((hears, None), (deaf, lost), (ethernet.GAP_NS / 1000, lost)):
            line = on_the_line(first) + on_the_line(follows or heard, end + 1000 * us)
            if follows:
                line += on_the_line(heard, max(line[-1][0] + ethernet.GAP_NS, end + 1000 * hears))
            q = Queue()
            got = q.follow(line, host_from, int(line[-1][0] / NS) + 66 * model.Host.FRAME)
            assert got == [first, heard] and not q.lost_some(), f"the host began at clock {host_from}, the next frame {us} us after the first: {[len(g) for g in got]} bytes"


def test_a_byte_that_the_host_pushes_before_the_frame():
    """Two bytes let two frames in, and the second is heard after the shortest
    gap. But the host is still popping the first then, so no POP finds nothing
    between them: the bytes of both come in one piece, which only their
    content cuts. The queue has to hold both: 157 bytes get through, 159 do
    not."""
    for length, whole in ((PAIR - 64, True), (PAIR - 62, False)):
        first, second = random_frame(length, 1), random_frame(64, 2)
        line = on_the_line(first) + on_the_line(second, 600 + (8 + length) * 800 + ethernet.GAP_NS)
        for host_from in range(0, model.Host.FRAME, 28):
            q = Queue()
            got = q.follow(line, host_from, int(line[-1][0] / NS) + (length + 76) * model.Host.FRAME, ahead=2)
            assert (got == [first + second] and not q.lost_some()) is whole, f"{length} and 64 bytes, the host began at clock {host_from}: {[len(g) for g in got]}"
            assert got[0][:length] == first
