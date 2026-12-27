"""programs/lin_listen.s in the model, on a LIN bus with a master and
slaves (mockingbird/lin.py). Written by Claude; see docs/ai-use.md.

Most tests run at CLKDIV 8, a bit of 64 clocks, to be short: every time
of the program is the same number of ticks at any CLKDIV."""
import random

import pytest

from bench import Run, source
from mockingbird import asm, framed, isa, lin

SOURCE = source("lin_listen")
RX = 1
DIV, BIT = 8, 64
LIN_DIV = 326                           # the program's own CLKDIV: 19172 baud
DATA = [0x4A, 0x55, 0x93, 0xE5]


def frame(ident, data, bit=BIT, space=1, between=0, enhanced=True, **header):
    """A whole frame as a line: the header, space bit times, and the data
    and checksum with between clocks more after each byte -> the line
    and the bytes of the response."""
    sent = lin.response(ident, data, enhanced=enhanced)[1]
    return lin.header(ident, bit, **header) + [1] * int(space * bit) + lin.bytes_line(sent, bit, between), sent


def run(traffic, clocks, fifo, div=DIV, pop=True, r=None):
    r = r or Run(SOURCE, pop=pop, idle={RX: 1}, CLKDIV=div)
    r.bus = lin.Bus(None, RX, traffic)
    r.send(*fifo)
    r.clock(clocks, device=r.bus)
    return r


def frames(items, gap=20, first=4000, **kw):
    """Frames one after the other -> traffic, the clocks it takes, and
    each frame's response."""
    traffic, sent, t = [], [], first
    for ident, data in items:
        line, bytes_ = frame(ident, data, **kw)
        traffic.append((t, line))
        sent.append(bytes_)
        t += len(line) + gap * BIT
    return traffic, t, sent


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 28
    assert prog.cfg == {"SHIFT": 3, "JMPPIN": 1, "CLKDIV": 326}


def test_a_frame_at_19200_baud():
    """At the program's own CLKDIV, a frame with identifier 0x10 and
    four data bytes from a master at the same rate: the host pops the
    data and the checksum, and the checksum is right."""
    bit = 8 * LIN_DIV
    line, sent = frame(0x10, DATA, bit=bit)
    r = run([(20000, line)], 20000 + len(line) + 10 * bit, lin.request(0x10, 5), div=LIN_DIV)
    assert r.rx == sent and not r.e.rx_ovf
    assert framed.lin_checksum(r.rx[:-1], framed.lin_pid(0x10)) == r.rx[-1]


@pytest.mark.parametrize("ident", range(0, 64, 3))
def test_only_its_identifier(ident):
    """Frames with four identifiers, two that differ from the program's
    in one bit: only the bytes of its own frame are pushed."""
    order = [(ident ^ 1, [1, 2]), (ident ^ 0x20, [3]), (ident, [ident, 0xFF - ident, 0x00]), ((ident + 7) % 64, [4, 5, 6])]
    traffic, clocks, sent = frames(order)
    r = run(traffic, clocks, lin.request(ident, 4))
    assert r.rx == sent[2]


@pytest.mark.parametrize("count", range(1, 9))
def test_responses_of_one_to_eight_data_bytes(count):
    rng = random.Random(count)
    data = [rng.randrange(256) for _ in range(count)]
    traffic, clocks, sent = frames([(0x2A, data)])
    assert run(traffic, clocks, lin.request(0x2A, count + 1)).rx == sent[0]


def test_frame_after_frame():
    """Eight requests wait in the FIFO, 16 bytes, for three identifiers
    in turn. Nine frames come; each request takes the next frame with
    its identifier, and the ninth frame, with no request left, is not
    read."""
    rng = random.Random(3)
    idents = [0x01, 0x3C, 0x17]
    items = [(idents[k % 3], [rng.randrange(256) for _ in range(2)]) for k in range(9)]
    traffic, clocks, sent = frames(items)
    fifo = [byte for k in range(8) for byte in lin.request(idents[k % 3], 3)]
    r = run(traffic, clocks, fifo)
    assert r.rx == [byte for bytes_ in sent[:8] for byte in bytes_] and not r.e.rx_ovf


def test_response_spaces_and_spaces_between_bytes():
    """The response may begin right after the identifier or 20 bit times
    later, and its bytes may come back to back or 5 bit times apart."""
    for space, between in ((0, 0), (0.5, 0), (20, 0), (1, 5 * BIT), (3, BIT // 2)):
        line, sent = frame(0x10, DATA, space=space, between=between)
        r = run([(4000, line)], 4000 + len(line) + 10 * BIT, lin.request(0x10, 5))
        assert r.rx == sent, (space, between)


def test_delimiters_and_spaces_in_the_header():
    """The break may be 13 to 30 bit times, the delimiter 1 to 14, and
    the identifier may come up to 20 bit times after the sync byte: the
    frame is read each time."""
    sent = lin.response(0x10, DATA)[1]
    for break_bits, delimiter, space in ((13, 1, 0), (30, 1, 0), (13, 14, 0), (13, 2, 20 * BIT), (20, 3, 5 * BIT), (13, 5, BIT // 2)):
        line = lin.header(0x10, BIT, break_bits=break_bits, delimiter=delimiter, space=space) + [1] * BIT + lin.bytes_line(sent, BIT)
        r = run([(4000, line)], 4000 + len(line) + 10 * BIT, lin.request(0x10, 5))
        assert r.rx == sent, (break_bits, delimiter, space)


@pytest.mark.parametrize("space", [0, 1])
def test_how_fast_and_slow_a_sender_may_be(space):
    """At CLKDIV 54 the chip's bit is 432 clocks. A frame of nine bytes,
    0x00 and 0xFF and bytes with one bit unlike the rest among them, is
    read whole at every place of a tick from a sender whose bit is 416
    to 452 clocks with its bytes back to back, 3.7 % faster to 4.6 %
    slower; a sender with 400 or 462 is not, at some place."""
    data = [0x00, 0xFF, 0x55, 0xAA, 0x80, 0x01, 0xFE, 0x7F]

    def whole(bit):
        out = set()
        for offset in range(0, 54, 6):
            line, sent = frame(0x31, data, bit=bit, space=space, between=space * bit)
            r = run([(4000 + offset, line)], 4000 + len(line) + 10 * 432, lin.request(0x31, 9), div=54)
            out.add(r.rx == sent)
        return out

    assert whole(416) == {True} and whole(432) == {True} and whole(452) == {True}
    assert False in whole(400) and False in whole(462)


def test_another_slaves_zeros_are_not_a_break():
    """A frame for another identifier with eight bytes of 0x00, then the
    program's frame: only that one is pushed."""
    traffic, clocks, sent = frames([(0x30, [0x00] * 8), (0x05, DATA)])
    assert run(traffic, clocks, lin.request(0x05, 5)).rx == sent[1]


def test_how_long_a_break_has_to_be():
    """As in lin_slave.s: low for 83 ticks is a break wherever its edge
    falls, and low for 82 ticks never is."""
    sent = lin.response(0x10, DATA)[1]
    for low, well in ((83 * DIV, True), (82 * DIV, False)):
        for offset in range(DIV):
            line = framed.line([("low", low), ("high", BIT), ("bytes", [0x55]), ("bytes", [0x50]), ("high", BIT), ("bytes", sent)], BIT, stop=1)
            r = run([(4000 + offset, line)], 4000 + len(line) + 10 * BIT, lin.request(0x10, 5))
            assert (r.rx == sent) is well, (low, offset)


def test_a_host_that_does_not_pop():
    """Eight requests and nine frames of three bytes, nobody popping: 16
    bytes are in the FIFO, the rest are lost with RX_OVF set, and the
    program has gone on: all eight requests are taken."""
    items = [(0x22, [k, 0xF0 | k]) for k in range(9)]
    traffic, clocks, sent = frames(items)
    r = run(traffic, clocks, lin.request(0x22, 3) * 8, pop=False)
    assert list(r.e.rx) == [byte for bytes_ in sent for byte in bytes_][:16]
    assert r.e.rx_ovf and r.e.status() & isa.ST_TX_EMPTY


def test_a_response_that_never_comes():
    """A header that nobody answers leaves the program waiting for a
    start bit: it takes the next frame's break and bytes for the
    response. The host, which sees no bytes in the frame's time, clears
    the engine; the request it pushes then reads the next frame whole."""
    silent = lin.header(0x10, BIT)
    line, sent = frame(0x10, DATA)
    second = 4000 + len(silent) + 60 * BIT
    r = run([(4000, silent), (second, line)], second + len(line) + 10 * BIT, lin.request(0x10, 5))
    assert len(r.rx) == 5 and r.rx != sent
    r = run([(4000, silent)], 4000 + len(silent) + 60 * BIT, lin.request(0x10, 5))
    assert r.rx == []
    r.clr()
    at = len(r.chip.trace) + 600
    r = run([(at, line)], 600 + len(line) + 10 * BIT, lin.request(0x10, 5), r=r)
    assert [byte for byte in r.rx if byte is not None] == sent


def test_requests_that_come_late():
    """With no request in the FIFO frames pass unread. A request pushed
    in the middle of a frame takes the next one."""
    traffic, clocks, sent = frames([(0x10, DATA), (0x10, [9, 8, 7, 6]), (0x10, [1, 2, 3, 4])])
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.bus = lin.Bus(None, RX, traffic)
    r.clock(traffic[1][0] + 20 * BIT, device=r.bus)
    assert r.rx == []
    r.send(*lin.request(0x10, 5)).clock(clocks - len(r.bus.wire), device=r.bus)
    assert r.rx == sent[2]


def test_a_start_while_the_bus_is_low():
    """The bus is held low for 47 bit times after the program starts.
    The program waits for it to go high before it looks for a break, so
    the first frame that comes is read."""
    for gap in (2, 100):
        line, sent = frame(0x15, DATA)
        first = 3000 + gap * BIT
        r = Run(SOURCE, pop=True, idle={RX: 0}, CLKDIV=DIV)
        r = run([(0, [0] * 3000), (first, line)], first + len(line) + 10 * BIT, lin.request(0x15, 5), r=r)
        assert r.rx == sent


def test_it_moves_no_pin_and_reads_one():
    traffic, clocks, sent = frames([(0x10, DATA)])
    r = run(traffic, clocks, lin.request(0x10, 5))
    assert r.moved() == ""
    assert r.used() == ["IN", "JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 28 words and reads two frames, with
    one for another identifier in between: pin 6 never moves, so no word
    past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    traffic, clocks, sent = frames([(0x10, DATA), (0x3F, [1]), (0x11, [7])])
    r = run(traffic, clocks, lin.request(0x10, 5) + lin.request(0x11, 2), r=r)
    assert r.rx == sent[0] + sent[2]
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"
