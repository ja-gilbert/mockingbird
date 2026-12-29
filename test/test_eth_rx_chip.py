"""programs/eth_rx.s on the chip, clocked at 60 MHz: 10BASE-T frames that come
in, alone and with programs/eth_tx.s beside it. Written by Claude, like the
programs; see docs/ai-use.md. The model tests are tests/test_eth_rx.py and
tests/test_eth_port.py.

The line is built from the definition by mockingbird/ethernet.py. From the
fifth bit on every edge is moved by 8.2 ns, the most the program's header
allows, early or late at random, and the other end's clock is 200 ppm off. The
chip takes in the level at each of its clock edges. One host does what the
header says, with the port at its fastest, and has to pop the frames byte for
byte.

In the second test one chip answers an ARP request and a ping. It is loaded
once and carries the frames. What they say is made here, by answer(), which
stands for the host: RFC 826 and RFC 792. What the chip sends is compared with
the definition on every clock, as in test_eth_tx_chip.py. In both tests the
model gets the same commands and levels, and every pad has to be the same on
every clock.

Where sigrok-cli is installed, its ook decoder reads all five frames: from the
levels the chip took in and from those it sent. It takes the widths it goes by
from the first pulses, which is why the first four bits have their edges in
place.

The clock is that of test_eth_tx_chip.py: 60 MHz in name only. The chip is
constrained and signed off at 50 MHz.

Run from test/:   make COCOTB_TEST_MODULES=test_eth_rx_chip
"""
import random
from pathlib import Path

import cocotb

from test import SpiHost                                # noqa: F401  test.py also puts the repo root on sys.path
from test_eth_tx_chip import RUN_CLR, Bench, a_frame, by_sigrok, carried, differs, replay, send
from test_sigrok import SIGROK
from mockingbird import asm, ethernet, isa, manchester

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
HERE = all((PROGRAMS / name).exists() for name in ("eth_rx.s", "eth_tx.s"))
RX = 1
NS = 1000 / 60                                          # one clock
ALONE = ((0, 0), (28, 4), (28, 5), (28, 6))             # START and LINK of the four engines: the tables in the header
LISTENING = ((0, 0), (40, 4), (40, 5), (48, 0))
SENDING = ((28, 0), (40, 4), (0, 5), (32, 6))
MOVED, PPM = 8.2, 200                                   # ns, and the two clocks against each other: 100 ppm is allowed to each
ME, MY_IP, PEER, PEER_IP = bytes.fromhex("020000000001"), bytes([10, 0, 0, 2]), bytes.fromhex("020000000002"), bytes([10, 0, 0, 1])


class Port(Bench):
    """A Bench with a line on RX. .line has the changes still to come, (ns, level)."""

    line = ()

    async def clock(self):
        await super().clock()
        while self.line and self.line[0][0] <= len(self.seen) * NS:
            self.pin(RX, self.line.pop(0)[1])

    def arrives(self, data, after=300, ppm=PPM):
        """This frame begins so many clocks from now. Keeps when it is on the
        line, up to the end of its last bit."""
        rng, levels, half = random.Random(len(data)), ethernet.line(data, 1), 50 * (1 + ppm / 1e6)
        begin = len(self.seen) + after
        self.on_line = slice(begin, begin + round(len(levels) * half / NS))
        self.line = ethernet.changes(levels, begin * NS, half, lambda n, level: rng.choice((-MOVED, MOVED)) if n > 7 else 0)

    async def receive(self, eng):
        """The bytes from the first one on until a POP finds nothing."""
        while (byte := await self.pop(eng=eng)) is None:
            assert len(self.seen) < self.on_line.stop, "the frame is over and no byte came"
        got = []
        while byte is not None:
            got.append(byte)
            byte = await self.pop(eng=eng)
        return bytes(got)

    async def starts(self, table):
        """START counts from the next CLR, so the host writes the values of the
        other column at any time before the turn."""
        for eng, (start, _) in enumerate(table):
            if start != (LISTENING if table is SENDING else SENDING)[eng][0]:
                await self.cfg("START", start, eng=eng)

    async def to_send(self):
        """The header's turn, and START for the turn back at once."""
        await self.starts(SENDING)
        for eng in (0, 1, 2):
            await self.cfg("CTRL", RUN_CLR, eng=eng)
        await self.cfg("LINK", SENDING[3][1], eng=3)
        await self.cfg("CTRL", RUN_CLR, eng=3)
        await self.starts(LISTENING)

    async def to_listen(self):
        await self.cfg("LINK", LISTENING[3][1], eng=3)
        for eng in (2, 0, 3):
            await self.cfg("CTRL", RUN_CLR, eng=eng)

    def heard(self):
        """The levels the chip took in while the last frame was on the line."""
        return [pins >> RX & 1 for pins in self.inputs[self.on_line]]


def same_by_sigrok(levels, data):
    """'' when sigrok reads this frame, from its second bit on."""
    bits = [str(bit) for bit in manchester.bits_of([*ethernet.PREAMBLE, ethernet.DELIMITER, *data])][1:]
    read = by_sigrok([0] * 40 + levels + [0] * 400)
    return "" if read[:len(bits)] == bits else f"sigrok reads {''.join(read)} and not {''.join(bits)}"


def checksum(data):
    """The one of IP and ICMP, RFC 1071. 0 over data that has it in it."""
    total = sum(data[k] << 8 | data[k + 1] for k in range(0, len(data), 2))
    while total > 0xFFFF:
        total = (total >> 16) + (total & 0xFFFF)
    return 0xFFFF - total


def summed(data, at):
    """The same with its checksum at this place."""
    data = data[:at] + bytes(2) + data[at + 2:]
    return data[:at] + checksum(data).to_bytes(2, "big") + data[at + 2:]


def requests():
    """Who has 10.0.0.2, and an echo request with 56 bytes of data, which is what ping sends."""
    arp = bytes.fromhex("0001080006040001") + PEER + PEER_IP + bytes(6) + MY_IP
    echo = summed(bytes.fromhex("0800000012340001") + bytes(range(56)), 2)
    head = summed(bytes.fromhex("45000054abcd400040010000") + PEER_IP + MY_IP, 10)
    return ethernet.frame(b"\xff" * 6, PEER, 0x0806, arp), ethernet.frame(ME, PEER, 0x0800, head + echo)


def answer(data):
    """What the host makes of a request."""
    assert ethernet.good(data)
    source, kind, body = data[6:12], int.from_bytes(data[12:14], "big"), data[14:-4]
    if kind == 0x0806:                                  # an ARP request: its last field asks for this address
        return ethernet.frame(source, ME, kind, body[:6] + b"\0\2" + ME + body[24:28] + body[8:18])
    assert not checksum(body[:20]) and not checksum(body[20:]) and body[20] == 8
    return ethernet.frame(source, ME, kind, body[:12] + body[16:20] + body[12:16] + summed(b"\0" + body[21:], 2))


async def set_up(dut, table):
    bench = await Port(dut).reset()
    for eng, (start, link) in enumerate(table):
        name = "eth_tx.s" if eng and table is LISTENING else "eth_rx.s"
        await bench.load(asm.assemble((PROGRAMS / name).read_text()), eng=eng, START=start, LINK=link)
        await bench.cfg("CTRL", RUN_CLR, eng=eng)
    return bench


def as_the_model(bench):
    found = differs(bench, replay(bench))
    assert not found, found


@cocotb.test(skip=not HERE, timeout_time=4, timeout_unit="ms")         # three times the passing 1.02 ms, rounded up
async def a_frame_of_150_bytes(dut):
    """The longest one the header names, for the four engines with this
    program alone. A link pulse comes first."""
    bench, data = await set_up(dut, ALONE), a_frame(150)
    bench.arrives(data, 600)
    pulse = (bench.on_line.start - 400) * NS
    bench.line = [(pulse, 1), (pulse + ethernet.PULSE_NS[0], 0), *bench.line]
    got = await bench.receive(3)
    assert got == data, f"{len(got)} bytes, and byte {next((k for k, pair in enumerate(zip(got, data)) if pair[0] != pair[1]), len(got))} is wrong"
    as_the_model(bench)
    dut._log.info(f"a frame of 150 bytes, its edges {MOVED} ns early or late; chip and model agree on {len(bench.seen)} clocks")
    if SIGROK:
        found = same_by_sigrok(bench.heard(), data)
        assert not found, found


@cocotb.test(skip=not HERE, timeout_time=7, timeout_unit="ms")         # and of 2.05 ms
async def an_arp_request_and_a_ping_are_answered(dut):
    bench, sent = await set_up(dut, LISTENING), []
    for data in requests():
        bench.arrives(data, 20 if sent else 300)        # the ping begins 20 clocks after the turn's last frame
        got = await bench.receive(2)
        assert got == data, f"{len(got)} of {len(data)} bytes came in, or they are not the same"
        if SIGROK:
            found = same_by_sigrok(bench.heard(), data)
            assert not found, found
        await bench.to_send()
        sent.append(answer(got))
        await send(bench, sent[-1])                     # ends when engine 2 is STALLED again
        await bench.to_listen()
    await bench.wait(200)
    assert [len(data) for data in sent] == [64, 102]
    found = carried(bench, sent, 0)
    assert not found, found
    as_the_model(bench)
    dut._log.info(f"an ARP request and a ping are answered; chip and model agree on {len(bench.seen)} clocks")
    if SIGROK:
        td, en, t = bench.out(0), bench.out(1), 0
        for data in sent:
            first = en.index(1, t)
            t = en.index(0, first)
            found = same_by_sigrok(td[first:t - 18], data)
            assert not found, found
