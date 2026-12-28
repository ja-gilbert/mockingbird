"""Checks for programs/can_tx.s and programs/can_rx.s. The programs,
mockingbird/can.py and these tests were written by Claude (docs/ai-use.md).

The programs run in the model on a bus made here: the bus is dominant when
any transmitter or node pulls it. The other ends are nodes from
mockingbird/can.py, which check stuffing, form and CRC of every frame they
hear and acknowledge only a frame whose CRC is right; they also send, with
arbitration. Expected bits come from the frame format of CAN 2.0A as
can.py builds it: its CRC is held to the check value of CRC-15/CAN, and
its stuffing and its node are checked by hand in the first tests. The chip
test has sigrok's can decoder for an outside reading. Where a number is
only what the programs do, the test says "measured".

Run alone:   python -m pytest tests/test_can.py -q
"""
import random

import pytest

from bench import fail, hexes, source
from mockingbird import asm, can, isa, model

TX_SOURCE, RX_SOURCE = source("can_tx"), source("can_rx")
BIT = 50                        # clocks: 25 ticks at CLKDIV 2, 1 Mbit/s
# The last two end in five equal CRC bits, so the last stuff bit comes after the CRC.
EDGE = [(0x000, []), (0x7FF, [0xFF] * 8), (0x555, [0x00] * 8), (0x2AA, [0x55, 0xAA] * 4), (0x0F0, [0xF0, 0x0F, 0x00, 0xFF, 0x1F]),
        (0x154, [0x34]), (0x104, [])]
# The longest way a frame can go without an edge from recessive to dominant is five dominant and five recessive bits.
# These three do it over and over: the listener syncs only on that edge.
RUNS = [(0x555, [0x3C] * 8), (0x2AA, [0x87] * 7), (0x123, [0x1E] * 4)]
# Measured 2026-12-27 with those frames at every alignment: the listener reads a sender whose bit is 98 to 102 clocks
# at CLKDIV 4, where its own is 100 (49 to 51 at CLKDIV 2, 195 to 204 at CLKDIV 8).
WINDOW = (98, 102)


def frames_of(seed, n):
    rng = random.Random(seed)
    return [(rng.randrange(0x800), [rng.randrange(256) for _ in range(rng.randrange(9))]) for _ in range(n)]


def heard(frames, ack=True):
    return [dict(ident=ident, rtr=0, data=data, crc_ok=True, ack=ack) for ident, data in frames]


def on_pins(text, eng):
    """The program for engine eng: its TX on pad 8 + eng and its RX on input 1 + eng."""
    return (text.replace(".pin TX 8", f".pin TX {8 + eng}").replace(".pin RX 1", f".pin RX {1 + eng}")
            .replace(".cfg JMPPIN 1", f".cfg JMPPIN {1 + eng}"))


class Bus:
    """Engines of one chip and nodes on one bus. programs: the source for
    each engine, all at one CLKDIV. A host pushes a frame's bytes back to
    back and pops when it has nothing to push. .bus lists the level per
    clock and .tx[eng] what each transmitter alone drove."""

    def __init__(self, programs, nodes=(), div=2, levels=None, others=0):
        self.chip, self.nodes, self.levels = model.Chip(len(programs)), list(nodes), levels
        self.progs = [asm.assemble(on_pins(text, eng)) for eng, text in enumerate(programs)]
        for pin in range(16):                   # others: the level of every input that is not an RX and not the host port
            if pin not in (5, 6, 7):
                self.chip.set_input(pin, others)
        for p in self.progs:
            self.chip.set_input(p.pins["RX"], 1)
        self.chip.clock(4)
        for eng, p in enumerate(self.progs):
            self.chip.load(p, eng=eng, CLKDIV=div)
            self.chip.start(eng)
        self.hosts = [model.Host(self.chip, eng=eng, pop=True) for eng in range(len(programs))]
        self.drives, self.bus, self.tx = [1] * len(self.nodes), [], [[] for _ in programs]

    def clock(self, n):
        pins = self.chip.pins
        for _ in range(n):
            level = min(self.drives, default=1)
            if self.levels is not None and len(self.bus) < len(self.levels):
                level &= self.levels[len(self.bus)]
            for eng, p in enumerate(self.progs):
                pad = p.pins.get("TX")
                mine = 0 if pad is not None and (pins.oe >> (pad - 8)) & 1 and not (pins.out >> pad) & 1 else 1
                self.tx[eng].append(mine)
                level &= mine
            self.bus.append(level)
            self.drives = [node.step(level) for node in self.nodes]
            for p, host in zip(self.progs, self.hosts):
                self.chip.set_input(p.pins["RX"], level)
                host.pop = not host.tx
                host.clock()
            self.chip.clock()
        return self

    def send(self, eng, ident, data, rtr=0):
        self.hosts[eng].send(*can.for_fifo(ident, data, rtr))
        return self

    def rx(self, eng):
        return self.hosts[eng].rx


def line(frames, bit=BIT, gap=3, lead=1500, shift=0, ack=True):
    """Frames as levels per clock, gap recessive bits apart (three is the least the protocol allows)."""
    out = [1] * (lead + shift)
    for ident, data in frames:
        out += [level for b in can.on_bus(ident, data, ack) + [1] * gap for level in [b] * bit]
    return out + [1] * (12 * bit + 400)


def listened(levels, div=2):
    b = Bus([RX_SOURCE], div=div, levels=levels)
    b.clock(len(levels))
    return b


def read(b, eng=0):
    return [can.parse(bits) for bits in can.from_fifo(b.rx(eng))]


# ---- the helpers, by hand

def test_the_crc_and_the_stuffing_by_hand():
    """CRC-15/CAN has the check value 0x059E for the ASCII string 123456789
    in Greg Cook's catalogue of CRCs; once, while this was written, crc15()
    was also equal to the crccheck library's Crc15Can on 200 random strings.
    Stuffing: after five equal bits the other level, and a stuff bit counts
    in the next run."""
    bits = [(byte >> k) & 1 for byte in b"123456789" for k in range(7, -1, -1)]
    assert sum(bit << (14 - i) for i, bit in enumerate(can.crc15(bits))) == 0x059E
    assert can.stuff([0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1]) == [0, 0, 0, 0, 0, 1, 0, 1, 1, 1, 1, 1, 0, 1]
    assert can.stuff([0, 0, 0, 0, 0, 1, 1, 1, 1]) == [0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 0]
    f = can.fields(0x123, [0xA5])
    assert f[:27] == [0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0, 0, 1, 1, 0, 1, 0, 0, 1, 0, 1] and len(f) == 42
    assert f[27:] == can.crc15(f[:27])
    fifo = can.for_fifo(0x123, [0xA5])
    assert len(fifo) == 7 and fifo[0] == 0b00100101 and fifo[-1] == 0 and all(fifo[:-1])
    for ident, data in EDGE[-2:]:
        f = can.fields(ident, data)
        assert len(set(f[-5:])) == 1 and can.stuff(f)[-6:] == f[-5:] + [1 - f[-1]], (hex(ident), f[-15:])
    bus = can.on_bus(0x123, [0xA5])
    assert can.parse(bus) == dict(ident=0x123, rtr=0, data=[0xA5], crc_ok=True, ack=True)
    assert can.parse(bus[:20]) is None and can.parse([0] * 30) is None


def test_the_node_by_hand():
    """A node hears a frame written out as levels, pulls the ACK slot and
    nothing else, and does not acknowledge the same frame with one CRC bit
    turned over. Six equal bits are a stuff error."""
    def hear(bits, node):
        pulls, drive = [], 1
        for level in [1] * 700 + [b for b in bits for _ in range(BIT)] + [1] * 700:
            pulls.append(drive)
            drive = node.step(level & drive)
        return model.runs(pulls)
    good = can.on_bus(0x123, [0xA5], ack=False)
    node = can.Node()
    runs = hear(good, node)
    slot = len(can.stuff(can.fields(0x123, [0xA5]))) + 1
    assert node.frames == [dict(ident=0x123, rtr=0, data=[0xA5], crc_ok=True, ack=True)] and not node.errors
    assert runs == [(1, 700 + slot * BIT), (0, BIT), (1, 700 + (len(good) - slot - 1) * BIT)]
    bad = list(good)
    bad[30] ^= 1
    node = can.Node()
    hear(bad, node)
    assert [(f["crc_ok"], f["ack"]) for f in node.frames] == [(False, False)] or node.errors
    node = can.Node()
    hear([0] * 8 + [1] * 20, node)
    assert not node.frames and "stuff error" in node.errors[0][1]


def test_the_files():
    tx, rx = asm.assemble(TX_SOURCE), asm.assemble(RX_SOURCE)
    assert len(tx.words) == 64 and tx.cfg["START"] == 20 and tx.pins == {"TX": 8, "RX": 1}
    assert len(rx.words) <= 32 and rx.pins == {"RX": 1}
    assert tx.cfg["CLKDIV"] == rx.cfg["CLKDIV"] == 2 and tx.cfg["JMPPIN"] == rx.cfg["JMPPIN"] == 1
    for text in (TX_SOURCE, RX_SOURCE):
        assert "Written by Claude; see docs/ai-use.md" in text


# ---- the transmitter

def sent(frames, nodes, div=2, wait=None):
    b = Bus([TX_SOURCE], nodes, div)
    b.clock(30 * 25 * div)
    for ident, data in frames:
        b.send(0, ident, data)
        b.clock(wait or (150 * 25 * div + 16 * model.Host.FRAME))
    return b


def differs(b, frames, bit, eng=0):
    """'' when the transmitter drove exactly these frames, every bit for bit
    clocks, with a recessive ACK slot, and nothing else; else what differs."""
    tx, t = b.tx[eng], 0
    for k, (ident, data) in enumerate(frames):
        want = [level for bit_ in can.on_bus(ident, data, ack=False) for level in [bit_] * bit]
        if 0 not in tx[t:]:
            return f"frame {k} of {len(frames)}, identifier {ident:03x}, never started"
        at = tx.index(0, t)
        if tx[at:at + len(want)] != want:
            d = next(i for i, pair in enumerate(zip(tx[at:at + len(want)] + [None], want)) if pair[0] != pair[1])
            return (f"frame {k}, identifier {ident:03x} with {len(data)} data bytes: TX is wrong {d % bit} clocks into bit"
                    f" {d // bit} of the {len(want) // bit} on the bus, counted from the start bit")
        t = at + len(want)
    return "TX is dominant again after the last frame" if 0 in tx[t:] else ""


@pytest.mark.parametrize("ack", [True, False], ids=["acknowledged", "not acknowledged"])
def test_tx_every_clock_of_the_frames(ack):
    """Seven frames at the edges (identifier 000 and 7ff, eight bytes of 00
    and of ff, which stuff the most, two with a stuff bit after the CRC) and
    thirty from a seed. What the
    transmitter drives is the stuffed frame on every clock, each bit 50
    clocks. A node checks stuffing, form and CRC of each and acknowledges
    it, or does not: the host pops 0x00, or 0x80."""
    frames = EDGE + frames_of(1, 30)
    node = can.Node(ack=ack)
    b = sent(frames, [node])
    if differs(b, frames, BIT) or node.frames != heard(frames, ack) or node.errors or b.rx(0) != [0x00 if ack else 0x80] * len(frames):
        fail(f"37 frames: {differs(b, frames, BIT) or 'the line is right'}; the node heard {len(node.frames)} whole frames,"
             f" {sum(f == w for f, w in zip(node.frames, heard(frames, ack)))} as sent, and saw {node.errors[:1] or 'no error'};"
             f" the host popped {hexes(b.rx(0)[:40])}")


@pytest.mark.parametrize("div", [4, 8, 16])
def test_tx_at_other_bit_rates(div):
    """CLKDIV 4, 8 and 16: 500, 250 and 125 kbit/s."""
    frames = EDGE[:3] + frames_of(div, 3)
    node = can.Node(bit=25 * div)
    b = sent(frames, [node], div)
    assert not differs(b, frames, 25 * div), differs(b, frames, 25 * div)
    assert node.frames == heard(frames) and not node.errors and b.rx(0) == [0] * len(frames), (node.errors[:1], b.rx(0))


def test_tx_a_remote_frame_is_only_other_bits():
    node = can.Node()
    b = Bus([TX_SOURCE], [node])
    b.clock(1500)
    b.send(0, 0x321, [0, 0, 0], rtr=1).clock(6000)
    assert node.frames == [dict(ident=0x321, rtr=1, data=[], crc_ok=True, ack=True)] and b.rx(0) == [0], (node.frames, node.errors)


def test_tx_waits_for_a_free_bus():
    """A node is sending when the host pushes a frame. The program lets it
    finish and starts after the bus was recessive for 11 bit times. Measured
    over all alignments of the node against the tick: the start bit comes
    555 to 560 clocks after the ACK slot ends, where 11 bit times are 550."""
    waits = set()
    for shift in range(0, 12):
        first, ear = can.Node(gap=700 + shift), can.Node()
        b = Bus([TX_SOURCE], [first, ear])
        first.send(0x100, [1, 2, 3, 4])
        b.clock(2000).send(0, 0x200, [5, 6]).clock(13000)
        assert ear.frames == heard([(0x100, [1, 2, 3, 4]), (0x200, [5, 6])]) and not ear.errors and b.rx(0) == [0], (ear.frames, ear.errors)
        rose = max(t for t in range(1, b.tx[0].index(0)) if b.bus[t] and not b.bus[t - 1])
        waits.add(b.tx[0].index(0) - rose)
    if (min(waits), max(waits)) != (555, 560):
        fail(f"measured before: the start bit comes 555 to 560 clocks after the bus went recessive. Now {min(waits)} to {max(waits)}")


def contest(eng_id, node_id, gap):
    """A node and the transmitter both wait for the end of a third frame and
    start in the same bit, the node gap clocks after the bus went recessive.
    -> (what the host popped, the identifiers a listening node heard whole,
    its errors, the frames the other node lost)"""
    node, ear, first = can.Node(gap=gap), can.Node(), can.Node(gap=600)
    b = Bus([TX_SOURCE], [node, ear, first])
    first.send(0x7F0, [9])
    b.clock(700)
    node.send(node_id, [0xAA, 0x55])
    b.send(0, eng_id, [1, 2, 3])
    b.clock(19000)
    assert all(f["crc_ok"] and f["ack"] for f in ear.frames), ear.frames
    return b.rx(0), [f["ident"] for f in ear.frames], ear.errors, node.lost


@pytest.mark.parametrize("low, high", [(0x100, 0x101), (0x0FF, 0x100), (0x2AA, 0x555), (0x000, 0x7FF)])
def test_tx_arbitration_against_a_node(low, high):
    """The node starts 540 to 574 clocks after the bus went recessive, the
    transmitter 555 to 560. When the node is first by ten clocks or more the
    program sees its start bit and waits; when the program is first, this
    node listens; in between (measured: the node first by 1 to 9 clocks)
    both start in the same bit. Every time the bus carries whole frames with
    a right CRC and no error. With the lower identifier the program always
    gets its frame out, and a node that lost sends afterwards. With the
    higher one, when both start in the same bit, the program stops at the
    first identifier bit that differs, the host pops 0x01 and the node's
    frame is unharmed."""
    lost = 0
    for gap in range(540, 575, 2):
        rx, ids, errors, _ = contest(low, high, gap)
        assert (rx, sorted(ids), errors) == ([0], sorted([0x7F0, low, high]), []), (gap, rx, ids, errors)
        rx, ids, errors, node_lost = contest(high, low, gap)
        assert not errors and not node_lost and rx in ([0], [1]), (gap, rx, ids, errors, node_lost)
        assert ids == [0x7F0, low] if rx == [1] else sorted(ids) == sorted([low, high, 0x7F0]), (gap, rx, ids)
        lost += rx == [1]
    assert 3 <= lost <= 15, f"of 18 starts the program lost {lost}: both ways have to be in this test"


def test_tx_after_a_lost_arbitration_the_next_frame_goes_out():
    """The host pushes a frame that loses and then the same frame again:
    it pops 0x01 and 0x00, and the bus carries the frame once."""
    node, ear, first = can.Node(gap=550), can.Node(), can.Node(gap=600)
    b = Bus([TX_SOURCE], [node, ear, first])
    first.send(0x7F0, [9])
    b.clock(700)
    node.send(0x100, [0xAA])
    b.send(0, 0x300, [1, 2, 3, 4, 5, 6, 7, 8])
    b.clock(12000).send(0, 0x300, [1, 2, 3, 4, 5, 6, 7, 8]).clock(12000)
    assert b.rx(0) == [1, 0] and [f["ident"] for f in ear.frames] == [0x7F0, 0x100, 0x300] and not ear.errors, (b.rx(0), ear.frames, ear.errors)


def test_tx_shortfall_an_empty_fifo_inside_a_frame_ends_it():
    """Shortfall, as the header says: the host pushes half a frame and the
    rest 3000 clocks later. The program does not hold the bus: it ends the
    frame where the bytes ran out, in a dominant bit here, and the pad is
    recessive 70 clocks after that bit began, 20 clocks more than a bit.
    The node sees an error and hears no frame; the host pops a result for
    the half and one for the rest, which went out as a frame of its own
    that nobody acknowledged."""
    node = can.Node()
    b = Bus([TX_SOURCE], [node])
    data = can.for_fifo(0x123, [0x00, 0x00, 0x00, 0x00])
    b.clock(1500)
    b.hosts[0].send(*data[:4])
    b.clock(3000)
    low = model.runs(b.tx[0])
    assert low[-1][0] == 1 and low[-2] == (0, BIT + 20) and max(n for level, n in low if not level) <= 5 * BIT, f"the pad's (level, clocks): {low[-6:]}"
    assert len(b.rx(0)) == 1 and not node.frames and node.errors, (b.rx(0), node.frames, node.errors)
    b.hosts[0].send(*data[4:])
    b.clock(9000)
    assert b.rx(0)[1:] == [0x80] and not node.frames and b.tx[0][-1] == 1, (b.rx(0), node.frames)


@pytest.mark.parametrize("div, clock", [(2, 31), (4, 65)])
def test_tx_reads_the_ack_slot_at_one_clock(div, clock):
    """Nobody acknowledges, and something pulls the bus for one clock in or
    near the ACK slot. Measured: the host pops 0x00 only when that clock is
    clock 31 of the slot's 50 at CLKDIV 2, and 65 of 100 at CLKDIV 4: tick
    17 of 25, less the three clocks an input takes to reach an IN."""
    frame, bit = (0x123, [0xA5]), 25 * div
    slot = len(can.stuff(can.fields(*frame))) + 1

    def run(levels=None):
        return Bus([TX_SOURCE], div=div, levels=levels).clock(750 * div).send(0, *frame).clock(3000 * div)
    clean = run()
    at = clean.tx[0].index(0)
    assert clean.rx(0) == [0x80]
    seen = [p for p in range(-10, bit + 10) if run([1] * (at + slot * bit + p) + [0]).rx(0) == [0x00]]
    if seen != [clock]:
        fail(f"measured before: only a pull at clock {clock} of the ACK slot reads as an acknowledge. Now: clocks {seen}")


def test_tx_a_0x00_alone_is_skipped():
    """A 0x00 with no frame before it starts nothing: no start bit, no
    result. The frame pushed after it goes out."""
    node = can.Node()
    b = Bus([TX_SOURCE], [node]).clock(1500)
    b.hosts[0].send(0x00, 0x00)
    b.clock(3000)
    assert 0 not in b.tx[0] and not b.rx(0)
    b.send(0, 0x321, [7]).clock(8000)
    assert b.rx(0) == [0] and node.frames == heard([(0x321, [7])]) and not node.errors, (b.rx(0), node.frames, node.errors)


def test_tx_a_recessive_bit_that_reads_dominant_gives_up():
    """Not an arbitration: something pulls the bus for one bit time while
    the program sends a recessive data bit. The program stops driving at
    that bit, the host pops 0x01, and the frame pushed after it goes out."""
    frame, bits = (0x555, [0xFF, 0x0F]), can.on_bus(0x555, [0xFF, 0x0F], ack=False)
    k = next(k for k in range(20, len(bits)) if bits[k - 1:k + 2] == [1, 1, 1])     # a 1 of the first data byte, on the bus
    clean = Bus([TX_SOURCE]).clock(1500).send(0, *frame).clock(3000)
    at = clean.tx[0].index(0)
    levels = [1] * (at + k * BIT) + [0] * BIT
    node = can.Node()
    b = Bus([TX_SOURCE], [node], levels=levels).clock(1500).send(0, *frame).clock(8000)
    assert b.tx[0][at:at + k * BIT] == clean.tx[0][at:at + k * BIT] and 0 not in b.tx[0][at + k * BIT:], "the pad after the bit that read dominant"
    assert b.rx(0) == [1] and not node.frames, (b.rx(0), node.frames)
    b.send(0, 0x321, [7]).clock(8000)
    assert b.rx(0) == [1, 0] and node.frames == heard([(0x321, [7])]), (b.rx(0), node.frames, node.errors)


def test_tx_a_clr_inside_a_frame_lets_the_bus_go():
    """A CLR while a frame is going out: the pad is recessive four ticks
    later at most and stays so, and the next frame pushed is sent whole."""
    node = can.Node()
    b = Bus([TX_SOURCE], [node]).clock(1500).send(0, 0x000, [0x00] * 8)
    while 0 not in b.tx[0]:
        b.clock(1)
    bits = can.on_bus(0x000, [0x00] * 8)
    b.clock(next(k for k in range(60, len(bits)) if bits[k - 1:k + 2] == [0, 0, 0]) * BIT + 10)     # inside dominant bits
    assert b.tx[0][-1] == 0 and not b.hosts[0].tx, "the CLR is to come in a dominant bit, after the host's last push"
    b.chip.engines[0].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    cleared = len(b.bus)
    b.clock(4000)
    assert 0 not in b.tx[0][cleared + 8:], f"the pad is dominant {len(b.tx[0]) - 1 - b.tx[0][::-1].index(0) - cleared} clocks after the CLR"
    b.send(0, 0x321, [7]).clock(8000)
    assert b.rx(0) == [0] and node.frames == heard([(0x321, [7])]), (b.rx(0), node.frames)


def test_tx_and_rx_read_no_pin_but_rx():
    """Every other input held high changes nothing: results and bytes are
    those of the same run with them low."""
    def run(others):
        node = can.Node()
        b = Bus([TX_SOURCE, RX_SOURCE], [node], others=others).clock(1500)
        for ident, data in EDGE[3:6]:
            b.send(0, ident, data).clock(150 * BIT)
        return b.rx(0), b.rx(1), node.frames
    assert run(1) == run(0) and run(1)[0] == [0, 0, 0] and run(1)[2] == heard(EDGE[3:6])


# ---- the listener

def test_rx_reads_what_is_on_the_bus():
    """Forty frames from a seed, the seven at the edges and the three with
    long runs, three bits apart,
    which is the least the protocol allows: the host's bytes parse to every
    frame, CRC right, acknowledged. The same frames not acknowledged read
    the same but for the ACK."""
    frames = RUNS + EDGE + frames_of(2, 40)
    for ack in (True, False):
        b = listened(line(frames, ack=ack))
        got = read(b)
        if got != heard(frames, ack) or b.chip.engines[0].status() & isa.ST_RX_OVF:
            fail(f"50 frames, {'acknowledged' if ack else 'not acknowledged'}: the listener gave {len(got)} frames,"
                 f" {sum(g == w for g, w in zip(got, heard(frames, ack)))} of them as sent; the first bytes popped {hexes(b.rx(0)[:12])}")


@pytest.mark.parametrize("shift", range(0, BIT, 7))
def test_rx_every_alignment(shift):
    frames = frames_of(3 + shift, 12)
    assert read(listened(line(frames, shift=shift))) == heard(frames)


def test_the_frames_with_long_runs():
    """Each of RUNS has, on the bus, at least four stretches of ten bits
    with no edge from recessive to dominant inside."""
    for ident, data in RUNS:
        text = "".join(map(str, can.stuff(can.fields(ident, data))))
        assert text.count("0000011111") >= 4, (hex(ident), text)


@pytest.mark.parametrize("bit", WINDOW)
def test_rx_the_window_of_senders(bit):
    """Measured at CLKDIV 4: a sender whose bit is 98 to 102 clocks is read
    at every alignment against the tick and the looks, where the listener's
    own bit is 100."""
    frames = RUNS + EDGE + frames_of(bit, 12)
    for shift in range(0, 16):
        got = read(listened(line(frames, bit, shift=shift), div=4))
        if got != heard(frames):
            fail(f"a sender with bits of {bit} clocks, {shift} clocks into a bit: {sum(g == w for g, w in zip(got, heard(frames)))}"
                 f" of {len(frames)} frames read as sent")


@pytest.mark.parametrize("bit", [WINDOW[0] - 1, WINDOW[1] + 1])
def test_rx_outside_the_window_frames_are_lost(bit):
    frames = RUNS + EDGE + frames_of(bit, 12)
    if all(read(listened(line(frames, bit, shift=shift), div=4)) == heard(frames) for shift in range(0, 16)):
        fail(f"measured before: a sender with bits of {bit} clocks is read wrong at some alignment. Now it is read at all 16:"
             f" the window has moved, measure it again")


@pytest.mark.parametrize("div, bits", [(2, (49, 51)), (8, (195, 204))])
def test_rx_the_window_at_other_bit_rates(div, bits):
    frames = RUNS + EDGE
    for bit in bits:
        for shift in range(0, 2 * div):
            assert read(listened(line(frames, bit, shift=shift, lead=400 * div), div=div)) == heard(frames), (bit, shift)


def test_rx_started_in_the_middle_of_a_frame():
    """The engine starts while a frame is on the bus: the program waits for
    a free bus, and the first frame it gives is the next whole one."""
    frames = frames_of(5, 3)
    levels = line(frames, lead=0)
    b = Bus([RX_SOURCE], levels=[1] * 20 + levels[BIT * 30:])
    b.clock(len(levels))
    assert read(b) == heard(frames[1:])


def test_rx_the_wait_for_a_free_bus():
    """The bus is dominant, then recessive for some clocks, then a frame
    comes. Measured over the alignments of the tick and the looks: the
    frame is read when the bus was recessive for 547 to 552 clocks or more,
    where 11 bit times are 550, and not when it was shorter."""
    frame = [(0x2A5, [0xDE, 0xAD])]
    tail, least = line(frame, lead=0), set()

    def reads(shift, idle):
        levels = [1] * 20 + [0] * (200 + shift) + [1] * idle + tail
        return read(Bus([RX_SOURCE], levels=levels).clock(len(levels))) == heard(frame)
    for shift in range(6):
        first = next(idle for idle in range(540, 560) if reads(shift, idle))
        assert not reads(shift, first - 1) and reads(shift, first + 1) and reads(shift, 700)
        least.add(first)
    if (min(least), max(least)) != (547, 552):
        fail(f"measured before: a frame is read after 547 to 552 clocks of free bus. Now {min(least)} to {max(least)}")


def test_rx_a_full_fifo_drops_bytes_and_sets_rx_ovf():
    """Nobody pops while two frames go by: the FIFO keeps the first 16
    bytes, RX_OVF is set, and the program has gone on listening, so the
    0xFF after the second frame was dropped too. Once the host has popped,
    the next frame is read whole and is all the host gets."""
    frames = [(0x123, [1, 2, 3, 4, 5, 6, 7, 8])] * 2
    levels = line(frames)
    b = Bus([RX_SOURCE], levels=levels + line([(0x321, [7])], lead=6000))
    pace, b.hosts[0].clock = b.hosts[0].clock, lambda: None     # a host that does nothing
    b.clock(len(levels))
    e = b.chip.engines[0]
    assert len(e.rx) == isa.FIFO_DEPTH and e.status() & isa.ST_RX_OVF
    assert can.parse(can.from_fifo(list(e.rx) + [0xFF])[0]) == heard(frames[:1])[0]
    b.hosts[0].clock = pace
    b.clock(4000)
    assert len(b.rx(0)) == isa.FIFO_DEPTH and not e.rx
    b.clock(len(b.levels) - len(b.bus))
    assert [can.parse(bits) for bits in can.from_fifo(b.rx(0)[isa.FIFO_DEPTH:])] == heard([(0x321, [7])]), hexes(b.rx(0)[isa.FIFO_DEPTH:])


# ---- together

def test_transmitter_listener_and_node():
    """The transmitter on engine 0, the listener on engine 1 and a node:
    twenty-two frames go out, the node acknowledges each, and the listener's
    host reads the same frames, acknowledged."""
    frames = EDGE + frames_of(7, 15)
    node = can.Node()
    b = Bus([TX_SOURCE, RX_SOURCE], [node])
    b.clock(1500)
    for ident, data in frames:
        b.send(0, ident, data).clock(150 * BIT + 16 * model.Host.FRAME)
    assert b.rx(0) == [0] * len(frames) and node.frames == heard(frames) and read(b, 1) == heard(frames), (b.rx(0), node.errors)


def test_two_transmitters_contend():
    """The transmitter on engines 0 and 1, both waiting for the end of a
    node's frame, start in the same bit. The lower identifier goes out, the
    other host pops 0x01 and sends again: the listening node hears all
    three frames whole. Then the same with the identifiers the other way."""
    for ids in ((0x155, 0x154), (0x154, 0x155)):
        ear, first = can.Node(), can.Node(gap=600)
        b = Bus([TX_SOURCE, TX_SOURCE], [ear, first])
        first.send(0x7F0, [9])
        b.clock(700)
        b.send(0, ids[0], [0x11]).send(1, ids[1], [0x22, 0x33])
        b.clock(12000)
        loser = ids.index(max(ids))
        assert (b.rx(loser), b.rx(1 - loser)) == ([1], [0]) and not ear.errors, (ids, b.rx(0), b.rx(1), ear.errors)
        b.send(loser, max(ids), [0x44]).clock(8000)
        assert b.rx(loser) == [1, 0] and [f["ident"] for f in ear.frames] == [0x7F0, min(ids), max(ids)], (b.rx(loser), ear.frames)
        assert all(f["crc_ok"] and f["ack"] for f in ear.frames) and not ear.errors
