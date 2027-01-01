"""The host for a board, mockingbird/grab.py, without a board. Written by
Claude; see docs/ai-use.md.

Grab talks to a link: frames in, the reply of each back, and nothing known of
the chip between two calls. Two links stand in for the serial port here. One
has the model of the chip behind it, with capture.s loaded by the frames that
Grab sends. The other is grab.OnALine, which has no chip. The first test holds
them against each other reply by reply, with frames and calls of several
speeds. The next ones use OnALine: the pieces of the fastest host are those
of lines.grab(), a slow link never gives a piece with a lost byte inside, and
lines of the transmitter programs are named through a link with the frame
time of the Arty wrapper, 30 us.

The last tests are of the command line. It goes through the driver of the
Arty wrapper, mockingbird/host.py, and a serial port: here the port of
tests/bridge_model.py, which behaves as docs/arty-brief.md says the bridge
does and has the model of the chip behind it. The tests after those count
frames: a link that answers what the test tells it shows when a capture
ends, after 10 s of frames or after 0.25 s of a line at rest, and which
engine numbers Grab takes. No test here has a real port or a board.
"""
import json
import random
import time
from bisect import bisect_right

import pytest

from bench import fail
from bridge_model import BridgePort
from mockingbird import grab, host, identify, isa, lines, model

SIG = 0
LATCH, APPLY, START = lines.LATCH, lines.APPLY, lines.START


class OnTheModel:
    """A link with the model of the chip behind it. A frame takes its status at clock LATCH, a POP or PROG acts at
    clock APPLY, and a CFG is with the engine a clock later, as tests/test_identify.py and the chip test have it for
    the RTL. The line begins again at the frame that writes CLKDIV, and stays as it is from clock `end` on."""

    def __init__(self, line, end, frame=lines.FRAME, gap=0):
        self.line, self.end, self.frame, self.gap, self.t, self.zero = line, end, frame, gap, 0, 0
        self.chip = model.Chip()
        self.replies = []

    def level(self, clock):
        at = min(clock - self.zero, self.end - 1)
        return self.line.first ^ (bisect_right(self.line.edges, at) & 1)

    def clock(self, n):
        for _ in range(n):
            self.chip.set_input(SIG, self.level(self.t))
            self.chip.clock()
            self.t += 1

    def frames(self, words):
        out = []
        for word in words:
            cmd, e, reg, data = word >> 21, self.chip.engines[word >> 19 & 3], word >> 16 & 7, word & 0xFFFF
            if cmd == isa.CMD_CFG and reg == isa.CFG["CLKDIV"]:
                self.zero = self.t
            self.clock(LATCH)
            status = e.status()
            out.append((isa.HOST_ID, status, e.rx[0] if e.rx else 0))
            self.clock(APPLY - LATCH)
            if cmd == isa.CMD_POP and status & isa.ST_RX_VALID:
                e.pop()
            elif cmd == isa.CMD_PROG:
                e.host_prog(data)
            self.clock(START - APPLY)
            if cmd == isa.CMD_CFG:
                e.host_cfg(reg, data)
            self.clock(self.frame - START)
        self.clock(self.gap() if callable(self.gap) else self.gap)
        self.replies += out
        return out


class Listed:
    """A link that keeps every reply"""
    def __init__(self, link):
        self.link, self.replies = link, []

    def frames(self, words):
        self.replies += self.link.frames(words)
        return self.replies[-len(words):] if words else []


def drawn(rng, clocks, ticks, clkdiv, long=0):
    """A line of random phases, ticks long on average, that ends at rest. long: how many of a thousand phases are 600
    ticks longer, which is too long to count."""
    edges, at = [], 700 * clkdiv
    while at < clocks:
        edges.append(at)
        at += max(1, round(rng.expovariate(1 / (ticks * clkdiv)))) + 600 * clkdiv * (rng.randrange(1000) < long)
    return lines.Line(rng.randrange(2), edges)


def test_the_link_without_a_chip_answers_as_the_model():
    """The same host on both links: every status and every byte of every
    frame is the same, but for STALLED, which OnALine does not have and Grab
    does not read. The lines are faster and slower than the host, a frame
    takes 196 to 3,000 clocks, a call has 1 to 64 frames, and up to 20,000
    clocks pass between two calls. So what the other tests find with OnALine
    holds for the model of the chip."""
    rng, frames, lost, pieces = random.Random(3), 0, 0, 0
    for k in range(36):
        clkdiv = rng.choice([1, 1, 2, 3, 7, 19])
        frame = rng.choice([196, 196, 197, 300, 500, 1500, 3000])
        window = rng.choice([1, 5, 64, 64])
        most = rng.choice([0, 0, 300, 5000, 20000])
        seed = rng.random()
        line = drawn(rng, 60000, rng.choice([3, 6, 12, 40, 150, 700]), clkdiv, long=rng.choice([0, 0, 30]))
        end = line.edges[-1] + 100 * clkdiv
        links = []
        for link in (OnTheModel, grab.OnALine):
            pause = random.Random(seed)
            links.append(Listed(link(line, end, frame, lambda: pause.randrange(most + 1))))
            host = grab.Grab(links[-1], window=window, frame=frame / lines.HZ, seconds=0.004, quiet=0.0004)
            links[-1].got = host(clkdiv), host(clkdiv + 1)
        a, b = links
        a.replies = [(ident, status & ~isa.ST_STALLED, head) for ident, status, head in a.replies]
        if a.replies != b.replies:
            at = next(n for n, (x, y) in enumerate(zip(a.replies, b.replies)) if x != y)
            fail(f"line {k}, CLKDIV {clkdiv}, frame {frame}, {window} in a call, pauses up to {most}: frame {at} of "
                 f"{len(a.replies)} and {len(b.replies)} is {a.replies[at]} on the model and {b.replies[at]} without")
        assert a.got == b.got
        frames += len(a.replies)
        lost += sum(1 for n in range(1, len(a.replies)) if a.replies[n][1] & ~a.replies[n - 1][1] & isa.ST_RX_OVF)
        pieces += sum(map(len, a.got))
    assert frames > 15000 and lost > 200 and pieces > 200, (frames, lost, pieces)


def test_the_fastest_link_gets_the_pieces_of_lines_grab():
    """One frame in a call, a frame every 196 clocks and no pause: Grab is
    then the host that mockingbird/lines.py describes, and its pieces are
    those that the table of drawn lines was made with, byte for byte, with
    the closing 255 where the line ends at rest."""
    rng, n, closed = random.Random(4), 0, 0
    for k in range(40):
        clkdiv = rng.choice([1, 2, 3, 7, 19, 40])
        line = drawn(rng, rng.choice([30000, 300000]), rng.choice([3, 6, 12, 40, 150]), clkdiv)
        shift = lines.FRAME + START                     # the program's first clock, counted from the frame with CLKDIV
        there = lines.Line(line.first, [e + shift for e in line.edges])
        end = line.edges[-1] + 600 * clkdiv
        link = grab.OnALine(there, end + shift, frame=lines.FRAME)
        longest = max(b - a for a, b in zip(line.edges, line.edges[1:]))
        got = grab.Grab(link, window=1, frame=lines.FRAME / lines.HZ, quiet=(longest + 1000) / lines.HZ)(clkdiv)
        want = lines.grab(line, end)(clkdiv)
        if got != want:
            fail(f"line {k} at CLKDIV {clkdiv}: {len(got)} pieces of {[len(p) for p in got][:12]} bytes through the "
                 f"link, {len(want)} of {[len(p) for p in want][:12]} with lines.grab()")
        n += sum(map(len, got))
        closed += bool(got) and got[-1][-1] == lines.LONG
    assert n > 12000 and closed > 15, (n, closed)


def whole(line, clkdiv, begin, piece, end):
    """Is this piece a row of bytes that capture.s pushes one after the other when its first clock is `begin`? A
    closing 255 that the host added is right when the program pushes 255 there, or nothing more before the line ends."""
    span = 600 * clkdiv * (len(piece) + 2)
    while True:
        pushed = [byte for _, byte in lines.pushes(line, clkdiv, begin, min(end, begin + span))]
        if len(pushed) >= len(piece) or begin + span >= end:
            return pushed[:len(piece)] == piece or piece[-1] == lines.LONG and pushed == piece[:-1]
        span *= 4


@pytest.mark.parametrize("frame, window, most", [(1500, 64, 0), (1500, 64, 100000), (1500, 7, 2000), (15000, 64, 0),
                                                 (400, 64, 300000)])
def test_a_slow_link_gets_shorter_pieces_and_no_wrong_byte(frame, window, most):
    """A link like the Arty's: 30 us and more for a frame, some frames in a
    call, and a pause before the next call. Every piece is still a row of
    bytes that the program pushed one after the other from the fall at which
    it was started: where a byte was lost, the piece ends, with the 16 bytes
    and more that were pushed before the loss."""
    rng, n, short, closed = random.Random(frame + window + most), 0, 0, 0
    for k in range(40):
        clkdiv = rng.choice([1, 2, 3, 7, 19, 40])
        ticks, long = rng.choice([3, 6, 12, 40, 150, 1000]), rng.choice([0, 0, 20])
        line = drawn(rng, 270 * frame + 8 * most, ticks, clkdiv, long)
        end = line.edges[-1] + 600 * clkdiv
        link = grab.OnALine(line, end, frame, lambda: rng.randrange(most + 1))
        got = grab.Grab(link, window=window, frame=frame / lines.HZ, quiet=0.0001)(clkdiv)
        assert len(link.starts) in (len(got), len(got) + 1), (len(link.starts), len(got))
        for at, (begin, piece) in enumerate(zip(link.starts, got)):
            last = at == len(got) - 1
            closed += last and piece[-1] == lines.LONG
            if not whole(line, clkdiv, begin, piece, end):
                fail(f"line {k} at CLKDIV {clkdiv}: piece {at} of {len(got)}, {len(piece)} bytes from clock {begin} "
                     f"on, is not what capture.s pushes there")
            if not last:
                assert len(piece) >= 16, (k, at, len(piece))
                short += 1
        n += sum(map(len, got))
    assert n > 1000 and short > 20 and closed > 5, (n, short, closed)


def test_grab_says_when_a_byte_was_lost():
    """A line that the link cannot follow, a phase every 100 clocks with a
    frame every 1,500: every piece ends at a lost byte, and lost() says so.
    It says so as well of 60 such phases and then none, which is a single
    piece that ended at a loss, and of the same 60 with slow phases after
    them, which the link follows: two pieces, and only the first ended at a
    loss. A line with a phase every 4,000 clocks comes as one piece, from
    its second fall to the 255 for the level it rests at, and nothing was
    lost."""
    fast = lines.Line(1, range(1000, 3_000_000, 100))
    host = grab.Grab(grab.OnALine(fast, 3_100_000, frame=1500), quiet=0.001)
    got = host(1)
    assert host.cut[1] == (32, 32) and host.lost(1) and all(16 <= len(piece) <= 18 for piece in got), host.cut
    burst = lines.Line(1, range(1000, 7000, 100))
    host = grab.Grab(grab.OnALine(burst, 200_000, frame=1500), quiet=0.001)
    got, = host(1)
    assert host.cut[1] == (1, 1) and host.lost(1) and 16 <= len(got) <= 18, (host.cut, got)
    both = lines.Line(1, [*range(1000, 7000, 100), *range(50_000, 2_000_000, 4000)])
    host = grab.Grab(grab.OnALine(both, 2_100_000, frame=1500), quiet=0.001)
    first, second = host(19)
    assert host.cut[19] == (2, 1) and host.lost(19) and second[-1] == lines.LONG, host.cut
    assert len(second) > 450 and set(second[1:-1]) <= {102, 103}, (len(second), set(second))
    slow = lines.Line(1, range(1000, 3_000_000, 4000))
    host = grab.Grab(grab.OnALine(slow, 3_100_000, frame=1500), quiet=0.001)
    got, = host(19)
    assert host.cut[19] == (1, 0) and not host.lost(19), host.cut
    assert len(got) == len(slow.edges) - 2 and set(got[:-1]) <= {102, 103}, (len(got), set(got))
    assert got[-1] == lines.LONG and not host.lost(64), "a CLKDIV with no capture"


def test_what_grab_does_with_a_wrong_answer():
    """A link that answers with another ID, with fewer replies than frames
    or with more is not read as a line: GrabError, which says how many
    frames were answered by the chip."""
    line = drawn(random.Random(6), 30000, 20, 1)

    class Deaf(grab.OnALine):
        def frames(self, words):
            return [(0x00, 0x00, 0x00)] * len(words)

    class Short(grab.OnALine):
        def frames(self, words):
            return super().frames(words)[:-1]

    class Long(grab.OnALine):
        def frames(self, words):
            return super().frames(words) + [(0x00, 0x00, 0x00)]

    for link, said in ((Deaf, "22 frames sent, 22 answered, 0 of them"),
                       (Short, "22 frames sent, 21 answered, 21 of them"),
                       (Long, "22 frames sent, 23 answered, 22 of them")):
        with pytest.raises(grab.GrabError, match=said):
            grab.Grab(link(line, 40000))(1)


def test_no_call_of_the_link_has_more_frames_than_the_window():
    """The bridge of the wrapper promises 64 commands in a row and no more.
    Grab cuts what it sends into calls of `window` frames: the program and
    its settings, which are 22 frames, and the pops."""
    line = drawn(random.Random(7), 300000, 6, 1)
    for window in (7, 64):
        calls = []

        class Counted(grab.OnALine):
            def frames(self, words):
                calls.append(len(words))
                return super().frames(words)

        assert grab.Grab(Counted(line, 400000), window=window, quiet=0.001)(1)
        assert max(calls) == window and sum(n == window for n in calls) > 3, (window, calls[:9])
        assert calls[:4] == ([7, 7, 7, 1] if window == 7 else [22, 64, 64, 64]), calls[:4]


def test_nothing_is_left_of_the_program_that_ran_before():
    """Grab loads capture.s into an engine that another program has used:
    START, LAST, SHIFT, JMPPIN, LINK and both halves of POLY are as after a
    reset, the program is in the memory from word 0 on, and the pieces are
    those of a chip that was reset."""
    line = drawn(random.Random(8), 60000, 40, 2)
    fresh, used = OnTheModel(line, 80000), OnTheModel(line, 80000)
    e = used.chip.engines[0]
    for name, value in (("START", 0x0503), ("SHIFT", 3), ("JMPPIN", 5), ("LINK", isa.LINK_EN | 1), ("POLY", 0x8005),
                        ("PTR", 9)):
        e.host_cfg(isa.CFG[name], value)
    e.host_cfg2(isa.CFG2["POLYH"], 0x04C1)
    clean = model.Chip().engines[0]
    was = [(x.start, x.last, x.out_right, x.in_right, x.jmppin, x.link, x.poly) for x in (e, clean)]
    assert all(a != b for a, b in zip(*was)), was
    got = [grab.Grab(link, quiet=0.0004)(2) for link in (fresh, used)]
    assert got[0] == got[1] and sum(map(len, got[0])) > 20, got
    assert (e.start, e.last, e.out_right, e.in_right, e.jmppin, e.link, e.poly) == was[1]
    assert e.mem[:15] == grab.Grab(None).program.words and len(grab.Grab(None).program.words) == 15


def test_the_table_takes_the_frame_time_and_the_window():
    """One Manchester line of the drawn ones. With a frame every 196 clocks
    and one frame in a call, the line is named as the table of
    mockingbird/lines.py names it, whose host that is. With 64 frames in a
    call, or with a frame every 1,500 clocks, it is not named."""
    fastest = grab.one(("grab", "manch", 0, 196, 1, 0, 0))
    same = lines.one(("grab", "manch", 0))
    assert fastest["verdict"] == "right" and fastest["cut"] == (5, 5), fastest
    assert all(fastest[key] == same[key] for key in ("verdict", "family", "clkdiv", "truth")), (fastest, same)
    assert grab.one(("grab", "manch", 0, 196, 64, 0, 0))["cut"] == (2, 2)
    assert grab.one(("grab", "manch", 0, 1500, 1, 0, 0))["cut"] == (1, 1)
    assert {grab.one(("grab", "manch", 0, *how, 0, 0))["verdict"] for how in ((196, 64), (1500, 1))} == {"not named"}


def test_an_empty_frame_after_a_loss_ends_the_piece():
    """After a status with RX_OVF the FIFO holds 15 or 16 more bytes, so an
    empty frame before those have come cannot be. If a link shows one all
    the same, Grab ends the piece there with what it has, counts it as cut,
    and does not take the silence for a line at rest."""
    valid, lost = isa.ST_RX_VALID | isa.ST_RUNNING, isa.ST_RX_VALID | isa.ST_RUNNING | isa.ST_RX_OVF

    class Scripted:
        pops = [(valid, 11), (valid, 12), (lost, 13), (lost, 14), (isa.ST_RUNNING | isa.ST_RX_OVF, 0)]

        def frames(self, words):
            out = []
            for word in words:
                pop = word >> 21 == isa.CMD_POP and self.pops
                out.append((isa.HOST_ID, *(self.pops.pop(0) if pop else (0, 0))))
            return out

    host = grab.Grab(Scripted(), quiet=0.001)
    assert host(1) == [[11, 12, 13, 14]] and host.cut[1] == (1, 1), (host(1), host.cut)


def test_a_pause_of_16_ms_costs_a_frame_its_beginning_and_the_warning_says_so():
    """One DALI line of the drawn ones, as the table of
    docs/naming-a-signal.md counts 200. With no pause between two calls the
    link follows it in one piece, and it is named. With 16 ms after every
    call of 64 frames, the latency timer of an FTDI chip as delivered, every
    piece ends at a lost byte, most of them in the middle of a frame: the
    tool sees the half bits and too few whole frames, says "Manchester or
    biphase mark code", which is wrong by the rule of the table, and the
    warning of lost bytes stands under it."""
    fast = grab.one(("grab", "dali_", 0, 1500, 64, 0, 0))
    slow = grab.one(("grab", "dali_", 0, 1500, 64, 800000, 800000))
    assert (fast["verdict"], fast["cut"], fast["warned"]) == ("right", (1, 0), False), fast
    assert fast["text"].startswith("DALI 1.199 kbit/s"), fast["text"]
    assert (slow["verdict"], slow["cut"], slow["warned"]) == ("wrong", (5, 5), True), slow
    assert slow["text"].startswith("Manchester or biphase mark code, 1.199 kbit/s"), slow["text"]


def test_lines_are_named_through_a_link_of_30_us_a_frame():
    """Lines of the transmitter programs, drawn as in tests/test_identify.py,
    and the whole search through a link with the numbers of the Arty wrapper:
    a frame in 30 us, 64 in a call. That host is 7.6 times slower than the
    one the tool was made with, and a piece of a fast line has little more
    than the 16 bytes of the FIFO. Of these 38 lines 27 are named rightly and
    none wrongly. The eleven that are not named are the fast ones: Manchester
    code, CAN, low-speed USB, USB PD, a remote control with its carrier, a
    short 1-Wire exchange and a UART at 250,000 baud.

    The link here has no pause between two calls. The serial port of a PC
    has one, and docs/naming-a-signal.md has what it costs."""
    counts, unnamed = {"right": 0, "not named": 0, "wrong": 0}, set()
    for name in [f.__name__ for f in dict.fromkeys(lines.KNOWN)]:
        for k in range(2):
            line, truth = lines.draw("grab", name, k)
            link = grab.OnALine(line, line.edges[-1] + 200000, frame=1500)
            answer = identify.search(grab.Grab(link))
            counts[lines.verdict(line, truth, answer)[0]] += 1
            if answer.family is None:
                unnamed.add(truth["family"])
    assert counts == {"right": 27, "not named": 11, "wrong": 0}, counts
    assert unnamed == {"Manchester", "CAN", "USB low speed", "USB PD", "RC-6", "1-Wire", "UART"}, unnamed


class Sender:
    """A device for the port of bridge_model.py: a line at input 0 of the chip that is high at first, changes at the
    clocks `edges`, an even number of them, and begins again every `period` clocks. It does not begin again when a
    capture begins, as a real line does not."""

    def __init__(self, port, edges, period):
        assert len(edges) % 2 == 0 and edges[-1] < period
        self.edges, self.period, self.clock = list(edges), period, 0
        port.attach(self)

    def __call__(self, chip):
        chip.set_input(SIG, 1 ^ bisect_right(self.edges, self.clock % self.period) & 1)
        self.clock += 1


def test_the_command_line_names_a_line_through_the_driver_and_a_port(monkeypatch, capsys):
    """python -m mockingbird.grab PORT 2, with the port of bridge_model.py
    in the place of the Arty's: the driver of mockingbird/host.py, a break,
    64 commands in a row at most, three bytes for a frame, a frame every
    1,500 clocks, and the model of the chip with a UART line of 115,741
    baud, 8E1, at input 0. The answer is printed, with the usual rate, by
    engine 2, which is stopped at the end. The line has pauses, the link
    follows it, and no warning is printed. The port raises Misuse for
    anything that the bridge does not promise. To keep the test short, a
    capture ends after 300 lengths; the command line itself takes 4,000."""
    port = BridgePort()
    line, truth = lines.draw("grab", "uart", 0)
    assert truth["format"] == "8E1" and 115000 < truth["rate"] < 116000 and line.first == 0, truth
    Sender(port, line.edges[1:], line.edges[-1] + 40000)
    monkeypatch.setattr(host, "open_serial", lambda name: {"COM7": port}[name])
    monkeypatch.setattr(time, "sleep", port.sleep)          # the driver's wait after a break, on the model's clock
    assert grab.main(["grab", "COM7", "2"], most=300) == 0
    said = capsys.readouterr()
    out = said.out.splitlines()
    assert said.err.startswith("Looking at input 0 through engine 2.") and len(said.err.splitlines()) == 1, said.err
    assert len(out) == 2 and out[0] == "UART 115200 baud, 8E with one or more stop bits", out
    assert "bits of evidence" in out[1] and "tried 1, 24" in out[1], out
    assert port.breaks == 1 and port.most_in_flight == 64, (port.breaks, port.most_in_flight)
    assert len(port.popped) >= 600 and {eng for eng, _ in port.popped} == {2}
    assert not any(engine.run for engine in port.chip.engines)


def test_the_command_line_warns_when_the_link_is_too_slow_for_the_line(monkeypatch, capsys):
    """The same with a clock of 250 kHz at input 0, a phase every 100
    clocks, and no engine named, which is engine 0. The link pops a byte
    every 1,500 clocks, so every piece is the 16 lengths of the FIFO and
    little more, and ends at a lost byte. The clock is named all the same,
    and the warning stands under the answer."""
    port = BridgePort()
    Sender(port, range(0, 20000, 100), 20000)
    monkeypatch.setattr(host, "open_serial", lambda name: port)
    monkeypatch.setattr(time, "sleep", port.sleep)
    assert grab.main(["grab", "COM7"], pieces=6) == 0
    said = capsys.readouterr()
    out = said.out.splitlines()
    assert said.err.startswith("Looking at input 0 through engine 0."), said.err
    assert len(out) == 3 and out[0] == "clock 250 kHz, high for 50 % of the time" and out[1] == grab.WARNING, out
    assert {eng for eng, _ in port.popped} == {0} and not port.chip.engines[0].run


def test_the_command_line_takes_the_rest_that_ends_a_capture(monkeypatch, capsys):
    """quiet=SECONDS on the command line, before or after the engine, is
    Grab's setting of that name for the search, and nothing else is: the
    search gets the link of the port, the engine and that number. What the
    search returns is printed, the port is closed, and the end is 0."""
    asked = []

    class Port:
        def close(self):
            asked.append("closed")

    def search(link, eng, **settings):
        asked.append((type(link), type(link.port), eng, settings))
        return ["cannot tell", "and why"]

    monkeypatch.setattr(host, "open_serial", lambda name: Port())
    monkeypatch.setattr(grab, "on_a_board", search)
    for argv, eng, settings in ((["grab", "COM7", "quiet=0.4", "3"], 3, {"quiet": 0.4}),
                                (["grab", "COM7", "1", "quiet=2"], 1, {"quiet": 2.0}),
                                (["grab", "COM7", "quiet=1e-3"], 0, {"quiet": 0.001}), (["grab", "COM7"], 0, {})):
        assert grab.main(argv) == 0
        assert asked == [(host.SerialLink, Port, eng, settings), "closed"], asked
        assert capsys.readouterr().out == "cannot tell\nand why\n"
        asked.clear()
    assert grab.main(["grab", "COM7", "quiet=0.4"], most=300) == 0 and asked[0][3] == {"most": 300, "quiet": 0.4}


def test_the_command_line_says_what_the_port_did_not_do(monkeypatch, capsys):
    """A port that answers nothing, as with no bitstream loaded or a switch
    up: the command line prints the driver's message, with what to check on
    the board, and no answer about a line, closes the port and ends with 1.
    The same for a port that answers every byte with 0, which the driver
    takes and Grab does not: no reply has the chip's ID. A port that cannot
    be opened, or a Python without pyserial, ends with 2 and one line. A
    command line that is not understood, or an engine that the chip does
    not have, ends with the text of the module and opens no port."""

    class Silent:
        closed = 0

        def write(self, data):
            return len(data)

        def read(self, n):
            return b""

        def send_break(self, seconds):
            pass

        def reset_input_buffer(self):
            pass

        def close(self):
            self.closed += 1

    class Zeros(Silent):
        def read(self, n):
            return bytes(n)

    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    for port, said in ((Silent(), "answered 0 of 3 bytes"), (Zeros(), "22 frames sent, 22 answered, 0 of them")):
        monkeypatch.setattr(host, "open_serial", lambda name: port)
        assert grab.main(["grab", "COM7", "2"]) == 1
        out = capsys.readouterr().out
        assert said in out and len(out.splitlines()) == 1 and port.closed == 1, out
        assert (host.BOARD_CHECKS in out) == isinstance(port, Silent) - isinstance(port, Zeros), out

    def missing(error):
        def open_serial(name):
            raise error
        return open_serial

    for error, said in ((OSError("no such port"), "cannot open COM7: no such port\n"),
                        (ImportError("No module named 'serial'"),
                         "pyserial is not installed in this Python: pip install pyserial\n")):
        monkeypatch.setattr(host, "open_serial", missing(error))
        assert grab.main(["grab", "COM7", "2"]) == 2
        assert capsys.readouterr() == (said, ""), said
    monkeypatch.setattr(host, "open_serial", missing(AssertionError("no port is opened for this")))
    for argv in (["grab"], ["grab", "COM7", "0", "1"], ["grab", "lines", "12", "1"],
                 ["grab", "lines", "12", "1", "some"], ["grab", "lines", "12", "1", "known", "gap=3"],
                 ["grab", "COM7", "4"], ["grab", "COM7", "-1"], ["grab", "COM7", "two"], ["grab", "COM7", "1.0"],
                 ["grab", "COM7", "quiet=long"], ["grab", "COM7", "2", "seconds=3"], ["grab", "COM7", "pause=3"],
                 ["grab", "COM7", "quiet=0"], ["grab", "COM7", "quiet=-1"], ["grab", "COM7", "quiet=inf"],
                 ["grab", "COM7", "2", "quiet=nan"]):
        with pytest.raises(SystemExit) as stopped:
            grab.main(argv)
        assert stopped.value.code == grab.__doc__, argv


def test_the_table_of_drawn_lines_through_a_link(tmp_path, capsys):
    """python -m mockingbird.grab lines: one line of each of the 19 kinds
    through Grab, with a frame every 1,500 clocks and 1 to 3 ms between two
    calls, which are 50,000 to 150,000 clocks, as the second row of the
    table in docs/naming-a-signal.md has 200 of each. The table counts every
    line once, the rows that it writes are those it counts, and the warning
    stands under a line when a piece of its capture ended at a lost byte."""
    assert [grab.pause(text) for text in ("1:3", "16", "0.5", "0:0")] == [(50000, 150000), (800000, 800000),
                                                                          (25000, 25000), (0, 0)]
    rows = tmp_path / "rows.jsonl"
    grab.main(["grab", "lines", "grab", "1", "known", "pause=1:3", str(rows)])
    out = capsys.readouterr().out.splitlines()
    total, warned = [int(x) for x in out[-2].split()[1:4]], [int(x) for x in out[-1].split()[-3:]]
    verdicts = ("right", "not named", "wrong")
    assert out[-2].startswith("all ") and out[-1].startswith("of them with the warning")
    assert sum(total) == 19 and total[2] == 0 and total[0] >= 10, out[-2]
    written = [json.loads(line) for line in rows.read_text().splitlines()]
    assert len(written) == 19
    assert [sum(row["verdict"] == v for row in written) for v in verdicts] == total
    assert [sum(row["verdict"] == v and row["warned"] for row in written) for v in verdicts] == warned
    assert 0 < sum(warned) < 19, out[-1]
    for row in written:
        pieces, cut = row["cut"]
        assert row["warned"] == (cut > 0) and cut >= pieces - 1, row


class Counted:
    """A link with no chip and no line behind it. Every frame is answered with the chip's ID; a POP with the status
    and the byte that `pops` gives for its number, counted from 0, and any other frame with `status`. .n is the
    number of POP frames so far, .other that of the other frames, .sent the engines that frames were for."""

    def __init__(self, pops, status=0):
        self.pops, self.status, self.n, self.resets, self.other, self.sent = pops, status, 0, 0, 0, set()

    def reset(self):
        self.resets += 1

    def frames(self, words):
        out = []
        for word in words:
            pop = word >> 21 == isa.CMD_POP
            out.append((isa.HOST_ID, *(self.pops(self.n) if pop else (self.status, 0))))
            self.n, self.other = self.n + pop, self.other + (not pop)
            self.sent.add(word >> 19 & 3)
        return out


EMPTY, BYTE = (isa.ST_RUNNING, 0), (isa.ST_RUNNING | isa.ST_RX_VALID, 7)


def test_a_capture_takes_ten_seconds_of_frames_and_no_more():
    """What a capture costs when nothing ends it, with Grab as the command
    line makes it: 10 s of frames of 30 us, which are 333,333, to the end of
    the call that passes them. So it is on a line that brings a byte every
    100 frames and never rests, which gives one piece that did not end at a
    loss or at a rest, and on a line where nothing moves, which gives no
    piece."""
    limit = 333_333
    link = Counted(lambda n: EMPTY if n % 100 else BYTE)
    host = grab.Grab(link)
    got, = host(1)
    assert limit <= link.n < limit + 64 and len(got) == (link.n - 1) // 100 + 1 and set(got) == {7}, (link.n, len(got))
    assert host.cut[1] == (1, 0) and not host.rested[1]
    link = Counted(lambda n: EMPTY)
    host = grab.Grab(link)
    assert host(1) == [] and limit <= link.n < limit + 64, link.n
    assert host.cut[1] == (0, 0) and not host.rested[1] and not host.lost(1)


@pytest.mark.parametrize("clkdiv, rest", [(1, 8333), (24000, 8333), (60000, 20800)])
def test_a_line_is_at_rest_after_a_quarter_of_a_second_without_a_byte(clkdiv, rest):
    """Ten bytes and then none: the capture ends when 0.25 s of frames have
    found the FIFO empty, which are 8,333 frames of 30 us, and the piece
    gets the 255 of the phase that the line is in. At a CLKDIV of 60,000
    that takes the 520 ticks in which capture.s may still push: 0.624 s,
    20,800 frames and the two that a status is old. Fewer empty frames in
    a row do not end it: after 8,000 of them more bytes come."""
    link = Counted(lambda n: BYTE if n < 10 else EMPTY)
    host = grab.Grab(link)
    assert host(clkdiv) == [[7] * 10 + [lines.LONG]] and host.rested[clkdiv] and host.cut[clkdiv] == (1, 0)
    assert rest <= link.n - 10 < rest + 3 + 64, link.n
    link = Counted(lambda n: BYTE if n < 10 or 8010 <= n < 8020 else EMPTY)
    host = grab.Grab(link)
    assert host(1) == [[7] * 20 + [lines.LONG]] and 8333 <= link.n - 8020 < 8333 + 64, link.n


def test_an_engine_that_the_chip_does_not_have_is_refused_before_a_frame_is_sent():
    """Grab builds its frames itself, and an engine number of 4 would run
    over into the command: a POP would go out as a PEEK, which reads the
    program memory. So Grab takes 0 to 3 and nothing else, and the search
    on a board refuses another number before the chip is reset."""
    link = Counted(lambda n: EMPTY)
    for eng in (4, -1, 7, 65536, "2", 1.0, None):
        with pytest.raises(grab.GrabError, match="the chip has engines 0 to 3"):
            grab.Grab(link, eng)
        with pytest.raises(grab.GrabError, match="the chip has engines 0 to 3"):
            grab.on_a_board(link, eng)
    assert (link.n, link.other, link.resets) == (0, 0, 0)
    for eng in range(4):
        link = Counted(lambda n: EMPTY)
        grab.Grab(link, eng, seconds=0.01)(1)
        assert link.n and link.sent == {eng}, (eng, link.sent)


def test_an_engine_that_does_not_stop_is_not_captured_from():
    """The first frame of a load stops the engine, and its own reply still
    has the status from before. If a later reply of the load says that the
    engine runs, the program memory was written under a running program:
    GrabError, and no capture. An engine that ran until then is loaded."""
    link = Counted(lambda n: EMPTY, isa.ST_RUNNING)
    with pytest.raises(grab.GrabError, match="the engine did not stop, so the program is not loaded"):
        grab.Grab(link)(1)
    assert link.n == 0 and link.other == 22, (link.n, link.other)

    class RanBefore(Counted):
        def frames(self, words):
            first, self.status = self.status, 0
            return [(isa.HOST_ID, first, 0)] + super().frames(words)[1:]

    link = RanBefore(lambda n: EMPTY, isa.ST_RUNNING)
    assert grab.Grab(link, seconds=0.01)(1) == [] and link.n >= 333


def messages(period, count=12, baud=9600):
    """A UART line, 8N1, high at rest: `count` short messages, one every `period` seconds"""
    bit, edges, level = lines.HZ / baud, [], 1
    for k in range(count):
        t = 50000 + k * period * lines.HZ
        for byte in b"%d\r\n" % (k * 37 + 12):
            for now in (0, *(byte >> i & 1 for i in range(8)), 1):
                if now != level:
                    edges.append(round(t))
                    level = now
                t += bit
    return lines.Line(1, edges)


class Rests(grab.OnALine):
    def reset(self):
        pass


def test_a_line_of_short_messages_needs_a_rest_setting_above_its_rests():
    """Twelve messages of four or five characters at 9600 baud. With 0.2 s
    between them the capture goes on over the rests and the line is named.
    With 0.3 s the capture ends after the first message, which is too
    little: "cannot tell", and the search says that the line rested, with
    the setting to use. With quiet at 0.4 s the same line is named, and one
    with 0.5 s between two messages is not, which the search says with the
    0.4 s that it was given. lines.grab(), the host of the tests of the
    tool, goes on after every rest and names all of them."""
    named = "UART 9600 baud, 8N1"
    for period, quiet, text in ((0.2, 0.25, named), (0.3, 0.25, "cannot tell"), (0.3, 0.4, named),
                                (0.5, 0.4, "cannot tell")):
        line = messages(period)
        end = line.edges[-1] + 2 * lines.HZ
        out = grab.on_a_board(Rests(line, end), **({} if quiet == 0.25 else {"quiet": quiet}))
        assert out[0].startswith(text) and len(out) == 2 + (text != named), (period, quiet, out)
        assert out[1:-1] == [grab.RESTED.format(quiet=quiet)] * (text != named), out
        assert identify.search(lines.grab(line, end)).text == named
    assert grab.RESTED.format(quiet=0.4).startswith("The line rested for 0.4 s and the capture ended there.")
