"""programs/lin_slave.s in the model, on a LIN bus with a master that
sends headers and other slaves (mockingbird/lin.py). Where sigrok-cli is
installed, its uart and lin decoders read the bus. Written by Claude; see
docs/ai-use.md.

Most tests run at CLKDIV 8, a bit of 64 clocks, to be short: every time
of the program is the same number of ticks at any CLKDIV."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, framed, isa, lin, model

SOURCE = source("lin_slave")
TX, RX = 0, 1
DIV, BIT = 8, 64
LIN_DIV = 326                           # the program's own CLKDIV: 19172 baud
SIGROK = shutil.which("sigrok-cli")
DATA = [0x4A, 0x55, 0x93, 0xE5]


def run(traffic, clocks, fifo, div=DIV, r=None):
    r = r or Run(SOURCE, idle={RX: 1}, CLKDIV=div)
    r.bus = lin.Bus(TX, RX, traffic)
    r.send(*fifo)
    r.clock(clocks, device=r.bus)
    return r


def said(r, bit=BIT, since=200):
    """The bytes on the chip's TX pin alone."""
    return [value for kind, value, _ in framed.read(r.out(TX)[since:], bit) if kind == "byte"]


def headers(idents, bit=BIT, gap=45, first=4000):
    """One header after the other, gap bit times apart -> traffic and the
    clocks it takes."""
    traffic, t = [], first
    for ident in idents:
        line = lin.header(ident, bit)
        traffic.append((t, line))
        t += len(line) + gap * bit
    return traffic, t


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 30
    assert prog.cfg == {"SHIFT": 3, "JMPPIN": 1, "CLKDIV": 326}


def test_the_helpers_by_hand():
    """The identifier with its parity bits, the count less one, the data
    and the checksum over identifier and data; a header is 13 bits low, 1
    high, and two bytes of ten bits."""
    fifo, sent = lin.response(0x10, DATA)
    assert fifo == [0x50, 4, 0x4A, 0x55, 0x93, 0xE5, 0x96] and sent == DATA + [0x96]
    assert lin.response(0x10, DATA, enhanced=False)[1][-1] == framed.lin_checksum(DATA)
    assert lin.request(0x10, 5) == [0x50, 4]
    line = lin.header(0x10, 10)
    assert len(line) == 340 and line[:130] == [0] * 130 and line[130:140] == [1] * 10
    assert framed.read([1] * 5 + line + [1] * 30, 10)[1:] == [("byte", 0x55, 145), ("byte", 0x50, 245)]
    bus = lin.Bus(0, 1, [(2, [0, 0, 1])])
    assert [bus(t, out, 0)[1] for t, out in enumerate([1, 1, 1, 1, 0, 1])] == [1, 1, 0, 0, 0, 1]
    assert bus.wire == [1, 1, 0, 0, 0, 1] and bus.others == [1, 1, 0, 0, 1, 1]


def test_a_response_at_19200_baud():
    """At the program's own CLKDIV, a header for identifier 0x10 from a
    master at the same rate: the bus then holds the break, the sync byte,
    the identifier, four data bytes and the checksum. The response's
    first start bit comes 2.08 bit times after the identifier's stop bit
    began, its bytes are ten bits apart, and the whole frame takes 85.1
    bit times, where LIN allows 1.4 times 84."""
    bit = 8 * LIN_DIV
    fifo, sent = lin.response(0x10, DATA)
    r = run([(20000, lin.header(0x10, bit))], 20000 + 110 * bit, fifo, div=LIN_DIV)
    got = r.bus.read(bit, since=19000)
    assert got[0][0] == "break" and [e[:2] for e in got[1:]] == [("byte", b) for b in [0x55, 0x50, *sent]], got
    starts = [at for _, _, at in got]
    assert round((starts[3] - starts[2] - 9 * bit) / bit, 2) == 2.08
    assert {b - a for a, b in zip(starts[3:], starts[4:])} == {10 * bit}
    whole = (starts[-1] + 10 * bit - starts[0]) / bit
    assert round(whole, 1) == 85.1 and whole < 1.4 * (34 + 10 * 5)
    assert r.e.status() & isa.ST_TX_EMPTY


@pytest.mark.parametrize("ident", range(64))
def test_every_identifier_is_answered_by_its_slave_only(ident):
    """The slave holds one identifier. Headers come for four: two that
    differ from it in one bit, its own, and another. It answers its own
    and no other."""
    fifo, sent = lin.response(ident, [ident, 0xFF - ident])
    order = [ident ^ 1, ident ^ 0x20, ident, (ident + 7) % 64]
    traffic, clocks = headers(order)
    r = run(traffic, clocks, fifo)
    assert said(r) == sent
    events = r.bus.read(BIT, since=3000)
    breaks = [k for k, e in enumerate(events) if e[0] == "break"]
    assert len(breaks) == 4 and [len(events[a + 1:b]) for a, b in zip(breaks, breaks[1:] + [len(events)])] == [2, 2, 5, 2]


@pytest.mark.parametrize("count", range(1, 9))
def test_responses_of_one_to_eight_data_bytes(count):
    rng = random.Random(count)
    data = [rng.randrange(256) for _ in range(count)]
    for enhanced in (True, False):
        fifo, sent = lin.response(0x2A, data, enhanced=enhanced)
        traffic, clocks = headers([0x2A], gap=20 + 10 * count)
        assert said(run(traffic, clocks, fifo)) == sent


def test_response_after_response():
    """Three responses wait in the FIFO, 15 bytes. The slave answers them
    in the order pushed, each to the next header with its identifier,
    and is silent to a header that comes out of order."""
    order = [(0x01, [0x11, 0x22]), (0x3C, [0x00, 0x00]), (0x17, [0xFF, 0x80])]
    fifo, sent = [], []
    for ident, data in order:
        pushed, bytes_ = lin.response(ident, data)
        fifo += pushed
        sent += bytes_
    traffic, clocks = headers([0x17, 0x01, 0x01, 0x3C, 0x17])
    r = run(traffic, clocks, fifo)
    assert said(r) == sent
    events = r.bus.read(BIT, since=3000)
    breaks = [k for k, e in enumerate(events) if e[0] == "break"]
    assert [len(events[a + 1:b]) for a, b in zip(breaks, breaks[1:] + [len(events)])] == [2, 5, 2, 5, 5]


def test_another_slaves_response_is_not_a_break():
    """A frame that another slave answers with eight bytes of 0x00, each
    nine bit times low, and then this slave's frame: the zeros are not
    taken for a break and the answer is whole."""
    fifo, sent = lin.response(0x05, DATA)
    first = lin.header(0x30, BIT)
    traffic = [(4000, first), (4000 + len(first) + BIT, lin.bytes_line([0x00] * 8 + [0xFF], BIT))]
    second = 4000 + len(first) + 110 * BIT
    traffic.append((second, lin.header(0x05, BIT)))
    r = run(traffic, second + 110 * BIT, fifo)
    assert said(r) == sent
    assert not any(level == 0 for level in r.out(TX)[200:second])


def test_how_long_a_break_has_to_be():
    """The line low for 83 ticks is a break wherever its edge falls, and
    for 82 ticks it never is; a byte of zeros from a sender 4 % slow is
    75. LIN's master sends 13 bit times, 104 ticks."""
    fifo, sent = lin.response(0x10, DATA)
    for low, well in ((83 * DIV, True), (82 * DIV, False)):
        for offset in range(DIV):
            line = framed.line([("low", low), ("high", BIT), ("bytes", [0x55]), ("bytes", [0x50])], BIT, stop=1)
            r = run([(4000 + offset, line)], 4000 + len(line) + 70 * BIT, fifo)
            assert (said(r) == sent) is well, (low, offset)


def test_delimiters_and_spaces_in_the_header():
    """The break may be 13 to 30 bit times, the delimiter 1 to 14, and
    the identifier may come up to 20 bit times after the sync byte: the
    slave answers each."""
    fifo, sent = lin.response(0x10, DATA)
    for break_bits, delimiter, space in ((13, 1, 0), (30, 1, 0), (13, 14, 0), (13, 2, 20 * BIT), (20, 3, 5 * BIT)):
        line = lin.header(0x10, BIT, break_bits=break_bits, delimiter=delimiter, space=space)
        r = run([(4000, line)], 4000 + len(line) + 70 * BIT, fifo)
        assert said(r) == sent, (break_bits, delimiter, space)


def test_how_fast_and_slow_the_master_may_be():
    """The program does not measure the sync byte. At CLKDIV 54 its bit
    is 432 clocks: a master whose bit is 412 to 452 clocks, 4.6 % faster
    or slower, is answered at every place of a tick, and one with 404 or
    462 is not at some. LIN allows a master 0.5 % and a slave 1.5 %."""
    fifo, sent = lin.response(0x10, DATA)

    def answered(bit):
        out = set()
        for offset in range(0, 54, 6):
            line = lin.header(0x10, bit)
            r = run([(4000 + offset, line)], 4000 + len(line) + 70 * 432, fifo, div=54)
            out.add(said(r, 432) == sent)
        return out

    assert answered(412) == {True} and answered(432) == {True} and answered(452) == {True}
    assert False in answered(404) and False in answered(462)


def test_a_header_with_nothing_to_send():
    """No identifier in the FIFO: the program waits at its PULL, headers
    pass, and TX stays high. With an identifier and a count but no bytes
    it takes the header and waits, still with TX high; the bytes that
    come later are sent then, which is too late for a master."""
    traffic, clocks = headers([0x10, 0x10])
    r = run(traffic, clocks, [])
    assert all(r.out(TX)[200:])
    fifo, sent = lin.response(0x10, DATA)
    r = run(traffic[:1], clocks, fifo[:2])
    assert all(r.out(TX)[200:]) and r.e.status() & isa.ST_TX_EMPTY
    r.send(*fifo[2:]).clock(70 * BIT, device=lin.Bus(TX, RX, []))
    assert said(r) == sent


def test_only_the_identifier_is_there_when_the_header_comes():
    """The host has pushed the identifier and nothing more. The program
    takes the header and waits for the count with TX high; the count and
    the bytes pushed 40 bit times later are sent as they are, whole."""
    fifo, sent = lin.response(0x10, DATA)
    traffic, _ = headers([0x10])
    r = run(traffic, 4000 + 34 * BIT + 40 * BIT, fifo[:1])
    assert all(r.out(TX)[200:])
    r.send(*fifo[1:]).clock(70 * BIT, device=lin.Bus(TX, RX, []))
    assert said(r) == sent


def test_a_byte_that_comes_late_makes_a_gap():
    """The response's last two bytes are pushed 30 bit times late: the
    line is high in between and the bytes are whole."""
    fifo, sent = lin.response(0x10, DATA)
    traffic, clocks = headers([0x10])
    r = run(traffic, 4000 + 34 * BIT + 2 * BIT + 30 * BIT + 30 * BIT, fifo[:-2])
    assert said(r) == sent[:-2]
    r.send(*fifo[-2:]).clock(40 * BIT, device=lin.Bus(TX, RX, []))
    assert said(r) == sent


def test_a_clr_in_a_response():
    """CLR while a byte is on the line: TX is high a tick later and stays
    high, and the next response pushed is sent whole."""
    fifo, sent = lin.response(0x10, DATA)
    traffic, _ = headers([0x10])
    r = run(traffic, 4000 + 34 * BIT + 2 * BIT + 14 * BIT + 20, fifo)
    assert 0 in r.out(TX)[-BIT:]
    r.clr()
    at = len(r.out(TX))
    r.clock(20 * BIT, device=lin.Bus(TX, RX, []))
    assert all(r.out(TX)[at + DIV + 1:])
    again, end = headers([0x21], first=len(r.out(TX)) + 1000)
    fifo, sent = lin.response(0x21, [1, 2, 3])
    r = run(again, end - len(r.out(TX)), fifo, r=r)
    assert said(r, since=at + 2 * DIV) == sent


def test_tx_is_low_until_the_program_starts():
    """The pad is low from reset. The program's first instruction lets
    the bus go: TX is high within two ticks of the start."""
    r = Run(SOURCE, idle={RX: 1}, CLKDIV=DIV)
    r.clock(100)
    tx = r.out(TX)
    assert tx[0] == 0 and all(tx[2 * DIV:])


@pytest.mark.parametrize("ident", [0x10, 0x15])
def test_a_start_while_the_bus_is_low(ident):
    """The bus is held low for 47 bit times after the program starts, as
    it is while another node's pad is still low from reset. The program
    waits for it to go high before it looks for a break, so the first
    header that comes is answered, 2 or 100 bit times later. Identifier
    0x15 is here because its protected form is the sync byte's 0x55."""
    fifo, sent = lin.response(ident, DATA)
    for gap in (2, 100):
        line = lin.header(ident, BIT)
        first = 3000 + gap * BIT
        r = Run(SOURCE, idle={RX: 0}, CLKDIV=DIV)
        r = run([(0, [0] * 3000), (first, line)], first + len(line) + 70 * BIT, fifo, r=r)
        got = [e for e in framed.read(r.out(TX)[200:], BIT)]
        assert [value for _, value, _ in got] == sent
        assert got[0][2] + 200 - (first + len(line)) < 2 * BIT


def test_it_moves_one_pin_and_reads_one():
    fifo, _ = lin.response(0x10, DATA)
    traffic, clocks = headers([0x10])
    r = run(traffic, clocks, fifo)
    assert r.moved(but=[TX]) == ""
    assert r.used() == ["IN", "JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 30 words and answers two headers,
    with one for another slave in between: pin 6 never moves, so no word
    past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), idle={RX: 1}, CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    first, sent1 = lin.response(0x10, DATA)
    second, sent2 = lin.response(0x11, [7])
    traffic, clocks = headers([0x10, 0x3F, 0x11])
    r = run(traffic, clocks, first + second, r=r)
    assert said(r) == sent1 + sent2
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

def sigrok(tmp_path, wire, name="lin"):
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 t tx $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(wire):
        if now != was:
            text += [f"#{t * 20}", f"{now}t"]
            was = now
    vcd = tmp_path / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{len(wire) * 20}"]) + "\n")
    done = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "uart:tx=tx:baudrate=19200,lin", "-A", "lin"], capture_output=True, text=True, timeout=120)
    assert done.stderr == "", done.stderr
    return [line.split(": ", 1)[1] for line in done.stdout.splitlines()]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_the_frame_is_read_by_sigrok(tmp_path):
    """sigrok's uart decoder at 19200 baud and its lin decoder on the bus,
    at the program's own CLKDIV: the master's header and the slave's
    response make one frame with a right checksum, which that decoder
    computes itself. With a checksum the host got wrong it says so."""
    bit = 8 * LIN_DIV
    fifo, sent = lin.response(0x10, DATA)
    want = ["Break condition", "Sync", "ID: 10 Parity: 1 (ok)", "Data: 0x4A", "Data: 0x55", "Data: 0x93", "Data: 0xE5", "Checksum: 0x96"]
    r = run([(20000, lin.header(0x10, bit))], 20000 + 110 * bit, fifo, div=LIN_DIV)
    assert sigrok(tmp_path, [1] * 400 + r.bus.wire[400:]) == want
    r = run([(20000, lin.header(0x10, bit))], 20000 + 110 * bit, fifo[:-1] + [fifo[-1] ^ 1], div=LIN_DIV)
    assert sigrok(tmp_path, [1] * 400 + r.bus.wire[400:], "bad") == want[:-1] + ["Checksum: 0x97", "Checksum invalid"]
