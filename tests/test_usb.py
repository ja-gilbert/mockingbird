"""Model tests for programs/usb_tx.s and programs/usb_rx.s, low-speed USB
packets. Written by Claude, like the two programs; see docs/ai-use.md.

The transmitter is held to the line states of each packet on every clock,
built here from the packet's bytes by mockingbird/usb.py, whose CRCs are held
to known packets and to the examples of the USB-IF's paper on its CRCs.
Where sigrok-cli is installed, its usb_signalling and usb_packet decoders
read a SETUP stage from the wire and compute both CRCs themselves. The
listener is held to senders of its own kind and of the standard's bit rate,
with the window of bit lengths it reads pinned from both sides.

What is not here: the CRCs are the host's, not the engine's; no program
answers a packet; and no USB device, host or transceiver has been on the
pins. The chip test is test/test_usb_chip.py.
"""
import random
import shutil
import subprocess

import pytest

from bench import Run, fail, hexes, readback, source
from mockingbird import asm, isa, model, usb

TX, RX = source("usb_tx"), source("usb_rx")
DP, DM = 8, 9
TICKS = 33                              # clocks in a bit of both programs: 33 ticks at CLKDIV 1
SIGROK = shutil.which("sigrok-cli")

GET_DESCRIPTOR = usb.data("DATA0", [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x12, 0x00])
# the edges: the shortest packet; the longest, with the most stuffed bits (every level is held seven bit times); one
# that swaps the lines in every bit; tokens with a stuffed bit; a packet whose last bit is the sixth 1 in a row, so
# that a 0 is stuffed after the last bit; an empty data packet
EDGE = [usb.handshake("ACK"), usb.data("DATA1", [0xFF] * 8), usb.data("DATA0", [0x00] * 8), usb.token("OUT", 0x7E, 1),
        usb.token("SETUP", 0, 0), GET_DESCRIPTOR, usb.data("DATA0", [0xCF, 0xF9]), usb.data("DATA1")]
RUNS = [usb.data("DATA1", [0xFF] * 8), usb.data("DATA0", [0x7F, 0xFE, 0xFC, 0x3F, 0xBF, 0xDF]), usb.data("DATA0", [0x00] * 8)]
WINDOW = (32.0, 34.5)                   # clocks in a sender's bit that the listener reads; measured


def packets_of(seed, n):
    rng, out = random.Random(seed), []
    for _ in range(n):
        kind = rng.choice("tddh")
        if kind == "t":
            out.append(usb.token(rng.choice(["OUT", "IN", "SETUP"]), rng.randrange(128), rng.randrange(16)))
        elif kind == "d":
            out.append(usb.data(rng.choice(["DATA0", "DATA1"]), [rng.choice([0, 0xFF, rng.randrange(256)]) for _ in range(rng.randrange(9))]))
        else:
            out.append(usb.handshake(rng.choice(["ACK", "NAK", "STALL"])))
    return out


def texts(packets):
    return [hexes(p) if p else "nothing" for p in packets]


# ---- the helpers, by hand

def test_the_packets_and_the_crcs_by_hand():
    """Packets that every trace of a USB bus shows: the SETUP token to
    address 0 is 2D 00 10, the GET_DESCRIPTOR request with a length of 0x40
    is C3 80 06 00 01 00 00 40 00 DD 94, ACK is D2 and an empty DATA1 is 4B
    00 00. The CRC examples are those of the USB-IF's paper Cyclic
    Redundancy Checks in USB, written here from memory: 0x17, 0x1C and 0x0E
    for three tokens, 0xF75E and 0x7038 for two data fields, each as a
    number whose top bit is sent first."""
    assert usb.token("SETUP", 0, 0) == [0x80, 0x2D, 0x00, 0x10]
    assert usb.data("DATA0", [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]) == [0x80, 0xC3, 0x80, 0x06, 0, 1, 0, 0, 0x40, 0, 0xDD, 0x94]
    assert usb.handshake("ACK") == [0x80, 0xD2] and usb.data("DATA1") == [0x80, 0x4B, 0x00, 0x00]

    def sent_first(crc, width):
        return int(f"{crc:0{width}b}"[::-1], 2)
    assert [sent_first(usb.crc5(addr | endp << 7), 5) for addr, endp in ((0x15, 0xE), (0x3A, 0xA), (0x70, 0x4))] == [0x17, 0x1C, 0x0E]
    assert [sent_first(usb.crc16(d), 16) for d in ([0, 1, 2, 3], [0x23, 0x45, 0x67, 0x89])] == [0xF75E, 0x7038]


def test_the_line_states_and_the_packing_by_hand():
    """ACK: the SYNC is KJKJKJKK, the PID 0xD2 goes out as 0 1 0 0 1 0 1 1,
    where a 0 swaps the lines, then both lines low twice and J. After six
    1s a 0 is stuffed, also after the last bit of a packet, and the 1 that
    ends the SYNC is the first of the six. For the FIFO the sixteen bits
    are 0000000, 1010010 and 11, each under a mark bit."""
    assert "".join(usb.symbols(usb.handshake("ACK"))) == "KJKJKJKK" + "JJKJJKKK" + "00J"
    assert "".join(usb.symbols([0x80, 0xFF])) == "KJKJKJKK" + "KKKKK" + "J" + "JJJ" + "00J"
    assert "".join(usb.symbols([0x80, 0xFC])) == "KJKJKJKK" + "JKKKKKKK" + "J" + "00J"
    assert usb.for_fifo(usb.handshake("ACK")) == [0b10000000, 0b10100101, 0b00000111, 0x00]
    assert len(usb.for_fifo(GET_DESCRIPTOR)) == 15 <= isa.FIFO_DEPTH
    assert usb.check(GET_DESCRIPTOR) == "" and usb.check(GET_DESCRIPTOR[:-1] + [0]) == "CRC16"
    assert usb.check(usb.token("IN", 5, 1)) == "" and usb.check([0x80, 0x69, 0x85, 0x01]) == "CRC5" and usb.check([0x80, 0xD3]) != ""


def test_parse_finds_the_end_of_a_packet():
    """D+ per bit time, with eight low levels after it as the listener's
    0x00 stands for, parses back to the packet: for 300 packets from a seed
    and those at the edges, among them one that ends in K, one that ends in
    J and one with a stuffed bit after its last bit (its CRC16 ends in six
    1s)."""
    for p in EDGE + packets_of(11, 300):
        levels = [1 if s == usb.K else 0 for s in usb.symbols(p)]
        assert usb.parse(levels + [0] * 8) == p, hexes(p)
    ends = {usb.symbols(p)[-4] for p in EDGE}
    assert ends == {usb.J, usb.K} and usb.parse([0] * 40) is None and usb.parse([1, 0, 1, 0]) is None
    assert "".join(usb.symbols(EDGE[6]))[-11:] == "KKKKKKK" + "J" + "00J" and usb.check(EDGE[6]) == ""


def test_the_files():
    tx, rx = asm.assemble(TX), asm.assemble(RX)
    assert len(tx.words) == 64 and tx.cfg["START"] == 9 and tx.pins == {"DP": DP, "DM": DM}
    assert len(rx.words) == 32 and rx.pins == {"DP": DP, "DM": DM}
    assert tx.cfg["CLKDIV"] == rx.cfg["CLKDIV"] == 1 and tx.cfg["JMPPIN"] == rx.cfg["JMPPIN"] == DP
    for text in (TX, RX):
        assert "Written by Claude; see docs/ai-use.md" in text


# ---- the transmitter

def states(r):
    """The lines on every clock of a run: J, K, 0 when both pads are low, 1
    when both are high, - when neither drives and ? when only one does."""
    out = []
    for o, oe in r.chip.trace:
        if oe & 3 != 3:
            out.append("?" if oe & 3 else "-")
        else:
            out.append({(0, 1): "J", (1, 0): "K", (0, 0): "0", (1, 1): "1"}[(o >> DP) & 1, (o >> DM) & 1])
    return out


def on_line(packet):
    """What the transmitter is to drive for a packet, as runs: J for one
    bit time, then each line state for 33 clocks."""
    return model.runs([usb.J] * TICKS + [s for s in usb.symbols(packet) for _ in range(TICKS)])


def transmitted(packets, fill=False, pop=False, **cfg):
    r = Run(TX, pop=pop, **cfg)
    r.clock(100)
    for p in packets:
        if fill:
            r.fill(*usb.for_fifo(p))
        else:
            r.send(*usb.for_fifo(p))
        if fill or p is packets[-1]:
            r.clock((len(packets) if not fill else 1) * 5000 if not fill else len(p) * 8 * 40 + 400, device=readback([DP]))
    return r


def differs(r, packets):
    """'' when the pads drove exactly these packets and were let go between
    them; else what differs."""
    got = [list(g) for g in model.runs(states(r))]
    parts, now = [], []
    for s, n in got:                    # split at the stretches where no pad drives
        if s == "-":
            if now:
                parts.append(now)
            now = []
        else:
            now.append((s, n))
    if now:
        return "the pads still drive at the end of the run"
    if len(parts) != len(packets):
        return f"the pads drove {len(parts)} stretches for {len(packets)} packets"
    for k, (part, p) in enumerate(zip(parts, packets)):
        if part != on_line(p):
            d = next(i for i, pair in enumerate(zip(part + [None], on_line(p) + [None])) if pair[0] != pair[1])
            return (f"packet {k}, {hexes(p)}: run {d} of the line is {part[d] if d < len(part) else 'missing'} and"
                    f" {on_line(p)[d] if d < len(on_line(p)) else 'nothing'} was expected (line state, clocks)")
    return ""


def test_tx_every_clock_of_the_packets():
    """The eight packets at the edges and thirty from a seed, each put in
    the TX FIFO with RUN = 0 and then started: the pads drive J for one bit
    time, then every line state of the packet for 33 clocks, the end of
    packet, and are let go. Both pads turn on and off in the same clock and
    are never both high."""
    for p in EDGE + packets_of(1, 30):
        r = transmitted([p], fill=True)
        s = states(r)
        if differs(r, [p]) or "?" in s or "1" in s or r.moved(but=[DP, DM]):
            fail(f"{differs(r, [p]) or 'the packet is right'}; clocks with one pad driving: {s.count('?')}, with both high: {s.count('1')};"
                 f" {r.moved(but=[DP, DM]) or 'no other pad moved'}")


def test_tx_a_host_that_pushes_back_to_back():
    """The same packets pushed by a host at the port's pace while the
    engine runs, one after the other with nothing between: every packet is
    whole. Measured: when the next packet is in the FIFO already, the pads
    are let go for 10 clocks between the two, so with the J before and
    after, the lines are idle for 76 clocks, 2.3 bit times, where the
    standard asks for two or more."""
    packets = EDGE + packets_of(2, 30)
    r = transmitted(packets)
    s = states(r)
    assert not differs(r, packets) and "?" not in s and "1" not in s, differs(r, packets)
    gaps = {n for state, n in model.runs(s)[1:-1] if state == "-"}
    if min(gaps) != 10 or len(gaps) > 3:
        fail(f"measured before: the pads are let go for 10 clocks between two packets, longer after the first few. Now: {sorted(gaps)}")


def test_tx_shortfall_a_host_that_pops_between_pushes_is_too_slow():
    """Shortfall, as the header says. A host that pops after every push
    needs 392 clocks a byte and a byte lasts 231 on the line: the FIFO is
    empty when the first seven bits are out, and the program ends the
    packet there, with a proper end of packet. The lines are never held.
    The later bytes go out the same way, as ten or more packets of their
    own, which no receiver takes for the packet."""
    r = transmitted([GET_DESCRIPTOR], pop=True)
    got = model.runs(states(r))
    first = model.runs([usb.J] * TICKS + [s for s in usb.symbols(GET_DESCRIPTOR)[:7] + [usb.SE0, usb.SE0, usb.J] for _ in range(TICKS)])
    assert got[1:1 + len(first)] == first, got[:12]
    ends = [n for s, n in got if s == "0"]
    assert len(ends) >= 10 and set(ends) == {2 * TICKS} and got[-1][0] == "-", (ends, got[-6:])


def test_tx_a_0x00_alone_is_skipped():
    """A 0x00 with no packet before it starts nothing: the pads never
    drive. The packet pushed after it goes out."""
    r = Run(TX)
    r.send(0x00, 0x00).clock(1500, device=readback([DP]))
    assert not any(oe & 3 for _, oe in r.chip.trace)
    r.send(*usb.for_fifo(usb.handshake("NAK"))).clock(2500, device=readback([DP]))
    assert not differs(r, [usb.handshake("NAK")]), differs(r, [usb.handshake("NAK")])


def test_tx_a_clr_inside_a_packet_lets_the_lines_go():
    """A CLR while a packet is going out: both pads are let go within three
    clocks and stay so, and the next packet pushed is sent whole."""
    r = Run(TX)
    r.send(*usb.for_fifo(GET_DESCRIPTOR))
    while r.host.tx:
        r.clock(1, device=readback([DP]))
    r.clock(200, device=readback([DP]))
    assert r.chip.trace[-1][1] & 3 == 3 and r.e.tx, "the CLR is to come while the pads drive, after the host's last push"
    r.clr()
    at = len(r.chip.trace)
    r.clock(3000, device=readback([DP]))
    driven = [t for t, (_, oe) in enumerate(r.chip.trace) if t >= at + 3 and oe & 3]
    assert not driven, f"a pad drives {driven[0] - at} clocks after the CLR"
    r.send(*usb.for_fifo(usb.handshake("STALL"))).clock(2500, device=readback([DP]))
    last = model.runs(states(r))
    assert [run for run in last if run[0] != "-"][-len(on_line(usb.handshake("STALL"))):] == on_line(usb.handshake("STALL"))


@pytest.mark.parametrize("left", [0, 1], ids=["low and off", "high and driving"])
def test_tx_leaves_the_other_pads_alone(left):
    """The levels of all other outputs and the directions of all other
    pads, as another engine's program may have left them, all 0 or all 1:
    none of them moves while two packets go out and a CLR comes."""
    others = 0xFFFF & ~(1 << DP | 1 << DM | 1 << isa.HOST_MISO)
    r = Run(TX)
    r.chip.pins.out = (r.chip.pins.out & ~others) | (others if left else 0)
    r.chip.pins.oe = (r.chip.pins.oe & 3) | (0xFC if left else 0)
    at = len(r.chip.trace)
    r.send(*usb.for_fifo(usb.token("SETUP", 0, 0)), *usb.for_fifo(usb.handshake("ACK"))).clock(2800, device=readback([DP]))
    r.clr()
    r.clock(300, device=readback([DP]))
    assert states(r).count("0") == 4 * TICKS, "two packets were to go out"
    moved = [t for t, (out, oe) in enumerate(r.chip.trace) if t >= at and (out & others != (others if left else 0) or oe & 0xFC != (0xFC if left else 0))]
    assert not moved, f"at clock {moved[0] - at} after the start the outputs are {r.chip.trace[moved[0]][0]:#06x} and the enables {r.chip.trace[moved[0]][1]:#04x}"


def test_tx_reads_no_pin_but_its_own_pad():
    """Every input but D+ held high changes nothing on the pads."""
    def run(level):
        r = Run(TX, idle={pin: level for pin in range(16) if pin not in (5, 6, 7, DP)})
        r.send(*usb.for_fifo(usb.token("IN", 5, 1))).clock(2500, device=readback([DP]))
        return r
    assert states(run(1)) == states(run(0)) and not differs(run(1), [usb.token("IN", 5, 1)])


# ---- the listener

def listened(packets, **kw):
    """The listener on the wire of another sender -> (the packets its
    host's bytes parse to, the run)."""
    dp, dm = usb.wire(packets, **kw)
    r = Run(RX, pop=True, idle={DP: 0, DM: 1})
    r.clock(levels={DP: dp, DM: dm}).clock(17 * model.Host.FRAME)     # and time for the host to pop what is left
    return [usb.parse(levels) for levels in usb.from_fifo(r.rx)], r


def test_rx_reads_what_is_on_the_lines():
    """Sixty packets from a seed and those at the edges, from a sender at
    1.5 Mbit/s, two bit times apart, which is the least: the host's bytes
    parse to every packet, each with a right CRC, nothing overflows with
    the host popping at the port's pace, and the program drives no pad."""
    packets = EDGE + packets_of(3, 60)
    got, r = listened(packets)
    if got != packets or any(usb.check(p) for p in got) or r.e.status() & isa.ST_RX_OVF or r.moved():
        fail(f"68 packets: the listener gave {len(got)}, {sum(g == p for g, p in zip(got, packets))} of them as sent;"
             f" the first bytes popped: {hexes(r.rx[:12])}; {r.moved() or 'no pad moved'}")


def test_rx_the_bytes_by_hand():
    """An ACK is SYNC and PID, sixteen levels of D+: 1 0 1 0 1 0 1 1 and 0 0
    1 0 0 1 1 1, the first in bit 0: 0xD5 and 0xE4. Its last byte had just
    been filled when both lines went low, so two 0x00 follow. A NAK and a
    token with a stuffed bit end inside a byte: the byte is filled with 0s
    and one 0x00 follows."""
    assert listened([usb.handshake("ACK")])[1].rx == [0xD5, 0xE4, 0x00, 0x00]
    token = usb.token("OUT", 0x7E, 1)
    levels = [1 if s == usb.K else 0 for s in usb.symbols(token)[:-3]]
    assert len(levels) == 33
    want = [sum(b << i for i, b in enumerate(levels[k:k + 8])) for k in range(0, 33, 8)] + [0x00]
    assert listened([token])[1].rx == want and want[4] == levels[32]


@pytest.mark.parametrize("shift", [k / 4 for k in range(0, 8)])
def test_rx_every_alignment(shift):
    packets = RUNS + packets_of(4 + int(shift * 4), 10)
    assert listened(packets, shift=shift)[0] == packets


def test_the_packets_with_long_runs():
    """The first of RUNS holds the lines for seven bit times, the longest a
    packet can, eleven times, the second six times between shorter runs,
    and the third swaps them in every bit."""
    for p, n in zip(RUNS[:2], (11, 6)):
        text = "".join(usb.symbols(p))
        assert text.count("K" * 7) + text.count("J" * 7) == n, text
    assert "JK" * 30 in "".join(usb.symbols(RUNS[2]))


@pytest.mark.parametrize("bit", WINDOW)
def test_rx_the_window_of_senders(bit):
    """Measured: a sender whose bit is 32.0 to 34.5 clocks is read at every
    alignment, where the standard's bit is 33.3 clocks and a low-speed
    sender may be 1.5 % off, 32.8 to 33.8."""
    packets = RUNS + EDGE + packets_of(int(bit * 8), 40)
    for shift in range(8):
        got = listened(packets, bit=bit, shift=shift / 4)[0]
        if got != packets:
            fail(f"a sender with bits of {bit} clocks, {shift / 4} clocks into a clock: {sum(g == p for g, p in zip(got, packets))}"
                 f" of {len(packets)} packets read as sent")


@pytest.mark.parametrize("bit", [WINDOW[0] - 0.125, WINDOW[1] + 0.125])
def test_rx_outside_the_window_packets_are_lost(bit):
    packets = RUNS + EDGE + packets_of(int(bit * 8), 40)
    if all(listened(packets, bit=bit, shift=shift / 4)[0] == packets for shift in range(8)):
        fail(f"measured before: a sender with bits of {bit} clocks is read wrong at some alignment. Now it is read at all 8:"
             f" the window has moved, measure it again")


def uneven(packets, bit, late, first, shift):
    """usb.wire() with edges that are not on time: every second edge
    between J and K of a packet, from its edge number first on, comes late
    clocks after its place in the sender's bits, or before it when late is
    negative. So the time to the next edge is off by late and the time to
    the one after that by nothing."""
    changes, t = [(0, usb.J)], 400 + shift
    for p in packets:
        was, edges = usb.J, 0
        for state in usb.symbols(p) + [usb.J] * 2:
            if state != was:
                moved = usb.SE0 not in (state, was) and edges % 2 == first
                changes.append((round(t + late * moved), state))
                was, edges = state, edges + 1
            t += bit
    dp, dm = [], []
    for (at, state), (end, _) in zip(changes, changes[1:] + [(round(t) + 600, usb.J)]):
        dp += [int(state == usb.K)] * (end - at)
        dm += [int(state == usb.J)] * (end - at)
    return dp, dm


def test_the_uneven_line_by_hand():
    """With no edge moved it is usb.wire()'s line. With every second edge
    of an ACK three clocks late, the levels last 33 + 3 and 33 - 3 clocks
    in turn at a bit of 33, and the end of the packet is on time."""
    assert uneven(RUNS + EDGE, usb.BIT, 0, 0, 0.25) == usb.wire(RUNS + EDGE, shift=0.25)
    dp = uneven([usb.handshake("ACK")], 33, 3, 1, 0)[0]
    assert [n for _, n in model.runs(dp)][1:9] == [36, 30, 36, 30, 36, 30, 66 + 3, 66 - 3]
    assert len(dp) == len(usb.wire([usb.handshake("ACK")], bit=33)[0])


# ns by which every second edge is early or late -> clocks in a sender's bit that the listener reads; measured
UNEVEN = {75: (32.625, 34.0), 152: (33.0, 33.75)}


def lost(bit, ns):
    """Packets read wrong or not at all, over eight alignments, edges early
    and late, and either half of them moved."""
    packets = RUNS + packets_of(12, 6) + [usb.token("IN", 5, 1), usb.handshake("ACK")]
    n = 0
    for shift in range(8):
        for late in (ns / 20, -ns / 20):
            for first in (0, 1):
                dp, dm = uneven(packets, bit, late, first, shift / 4)
                r = Run(RX, pop=True, idle={DP: 0, DM: 1})
                r.clock(levels={DP: dp, DM: dm}).clock(17 * model.Host.FRAME)
                got = [usb.parse(levels) for levels in usb.from_fifo(r.rx)]
                n += 0 if got == packets else max(1, sum(p not in got for p in packets))
    return n


@pytest.mark.parametrize("ns", UNEVEN)
def test_rx_edges_that_are_early_or_late(ns):
    """Measured. A device's receiver has to take edges that are 75 ns off
    from one to the next: the listener does over the whole range of
    senders the standard allows. A hub's port has to take 152 ns from a
    device: the listener does for a sender up to 1 % fast or 1.25 % slow,
    not at 1.5 %."""
    low, high = UNEVEN[ns]
    assert (low <= usb.BIT / 1.015 and high >= usb.BIT * 1.015) == (ns == 75)
    assert low <= usb.BIT / 1.01 and high >= usb.BIT * 1.0125
    for bit in (low, usb.BIT, high):
        assert lost(bit, ns) == 0, f"a sender with bits of {bit} clocks and every second edge {ns} ns off"


@pytest.mark.parametrize("ns", UNEVEN)
def test_rx_outside_that_window_packets_are_lost(ns):
    low, high = UNEVEN[ns]
    for bit in (low - 0.125, high + 0.125):
        assert lost(bit, ns), f"measured before: packets are lost at bits of {bit} clocks with edges {ns} ns off. Measure the window again"


def test_rx_the_standards_two_ends():
    """1.5 % slow and 1.5 % fast, as the standard allows a low-speed sender."""
    packets = RUNS + packets_of(9, 20)
    for bit in (usb.BIT / 1.015, usb.BIT * 1.015):
        assert listened(packets, bit=bit)[0] == packets, bit


def test_rx_lets_go_of_the_two_lines_and_of_no_other():
    """Pads keep their direction over a CLR and a new program. After one
    that left all eight driven the listener lets go of D+ and D- on its
    first clocks, leaves the other six as they are, and reads a packet."""
    r = Run(source("centronics"), pop=True, idle={DP: 0, DM: 1})
    r.clock(2000)
    assert r.chip.pins.oe == 0xFF
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(RX))
    r.chip.start()
    r.clock(4)
    assert r.chip.pins.oe == 0xFF & ~(1 << (DP - 8) | 1 << (DM - 8))
    packet = usb.token("IN", 5, 1)
    dp, dm = usb.wire([packet], lead=400)
    r.clock(levels={DP: dp, DM: dm}).clock(17 * model.Host.FRAME)
    assert [usb.parse(levels) for levels in usb.from_fifo(r.rx)] == [packet]
    assert r.chip.pins.oe == 0xFC


@pytest.mark.parametrize("ctrl, driven", [(isa.CTRL_RUN | isa.CTRL_CLR, 0), (isa.CTRL_RUN, 3)])
def test_rx_has_to_be_started_with_clr(ctrl, driven):
    """The program before it waits at word 0 with 1s in OSR and drives
    nothing. Started with CLR the listener never drives a line. A shortfall:
    with RUN alone PC and OSR stay, and its first word drives both."""
    r = Run("wait: PULL\n      JMP wait", idle={DP: 0, DM: 1}).send(0xFF).clock(2 * model.Host.FRAME)
    assert (r.e.pc, r.e.osr, r.chip.pins.oe) == (0, 0xFF, 0)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(RX))
    r.e.host_cfg(isa.CFG["CTRL"], ctrl)
    before = len(r.chip.trace)
    r.clock(1000)
    assert {oe for _, oe in r.chip.trace[before + 2:]} == {driven}


def test_rx_started_in_the_middle_of_a_packet():
    """The engine starts while a packet is on the lines: the program waits
    until D+ has been low for 8 bit times, and the first packet it gives is
    the next whole one."""
    packets = packets_of(5, 4)
    dp, dm = usb.wire(packets, gap=12, lead=0)
    r = Run(RX, pop=True, idle={DP: dp[40 * TICKS], DM: dm[40 * TICKS]})
    r.clock(levels={DP: dp[40 * TICKS:], DM: dm[40 * TICKS:]})
    assert len(usb.symbols(packets[0])) > 45 or packets[0] != packets[0], "the first packet has to be longer than the 40 bits cut off"
    assert [usb.parse(levels) for levels in usb.from_fifo(r.rx)] == packets[1:], texts([usb.parse(levels) for levels in usb.from_fifo(r.rx)])


def test_rx_the_wait_for_idle_lines():
    """D+ is high after the start, then low for some clocks, then a packet
    comes. Measured over the alignments of the looks: the packet is read
    when D+ was low for 286 to 288 clocks or more, 8.6 bit times, and not
    when it was shorter."""
    packet, least = usb.token("IN", 5, 1), set()
    dp, dm = usb.wire([packet], lead=0)

    def reads(shift, idle):
        r = Run(RX, pop=True, idle={DP: 0, DM: 1})
        r.clock(levels={DP: [0] * 20 + [1] * (100 + shift) + [0] * idle + dp, DM: [1] * 20 + [0] * (100 + shift) + [1] * idle + dm})
        return [usb.parse(levels) for levels in usb.from_fifo(r.clock(17 * model.Host.FRAME).rx)] == [packet]
    for shift in range(3):
        first = next(idle for idle in range(280, 295) if reads(shift, idle))
        assert not reads(shift, first - 1) and reads(shift, first + 1) and reads(shift, 400)
        least.add(first)
    if (min(least), max(least)) != (286, 288):
        fail(f"measured before: a packet is read after 286 to 288 clocks of D+ low. Now {min(least)} to {max(least)}")


def test_rx_both_lines_low_with_no_packet_pushes_nothing():
    """A keep-alive, both lines low for two bit times, and a bus reset, both
    low for 3000 clocks: nothing is pushed, and the packet after them is
    read."""
    dp, dm = usb.wire([usb.handshake("ACK")], lead=0)
    idle = ([0] * 400, [1] * 400)
    se0 = lambda n: ([0] * n, [0] * n)
    parts = [idle, se0(67), idle, se0(3000), idle, (dp, dm)]
    r = Run(RX, pop=True, idle={DP: 0, DM: 1})
    r.clock(levels={DP: [x for part in parts for x in part[0]], DM: [x for part in parts for x in part[1]]})
    assert r.rx == [0xD5, 0xE4, 0x00, 0x00], hexes(r.rx)


def test_rx_a_full_fifo_drops_bytes_and_sets_rx_ovf():
    """Nobody pops while three packets go by: the FIFO keeps the first 16
    bytes and RX_OVF is set, and the program has gone on listening. Once
    the host has popped, the bytes of the next packet are all it gets."""
    first = [GET_DESCRIPTOR, usb.token("IN", 5, 1), usb.handshake("NAK")]
    dp, dm = usb.wire(first, tail=0)
    more = usb.wire([usb.data("DATA1", [1, 2, 3])], lead=6000)
    r = Run(RX, pop=True, idle={DP: 0, DM: 1})
    pace, r.host.clock = r.host.clock, lambda: None     # a host that does nothing
    r.clock(levels={DP: dp, DM: dm})
    assert len(r.e.rx) == isa.FIFO_DEPTH and r.e.status() & isa.ST_RX_OVF
    r.host.clock = pace
    r.clock(levels={DP: more[0], DM: more[1]}).clock(17 * model.Host.FRAME)
    assert [usb.parse(levels) for levels in usb.from_fifo(r.rx[:isa.FIFO_DEPTH] + [0])][:1] == [GET_DESCRIPTOR]
    assert r.rx[isa.FIFO_DEPTH:] == listened([usb.data("DATA1", [1, 2, 3])])[1].rx, hexes(r.rx[isa.FIFO_DEPTH:])


def test_rx_reads_no_pin_but_its_two():
    """Every other input held high changes nothing in what the host pops."""
    def run(level):
        dp, dm = usb.wire(EDGE[:4])
        r = Run(RX, pop=True, idle={**{pin: level for pin in range(16) if pin not in (5, 6, 7)}, DP: 0, DM: 1})
        return r.clock(levels={DP: dp, DM: dm}).rx
    assert run(1) == run(0) and [usb.parse(levels) for levels in usb.from_fifo(run(1))] == EDGE[:4]


# ---- together

class Port:
    """The transmitter on engine 0 and the listener on engine 1 of one chip,
    on the same two pads, with the lines as a bus makes them: what the
    transmitter drives, else what another sender puts there, else idle.
    .wire lists (D+, D-) per clock."""

    def __init__(self):
        self.chip = model.Chip(2)
        self.chip.set_input(DP, 0)
        self.chip.set_input(DM, 1)
        self.chip.clock(4)
        for eng, text in enumerate((TX, RX)):
            self.chip.load(asm.assemble(text), eng=eng)
            self.chip.start(eng)
        self.tx, self.rx = model.Host(self.chip, eng=0), model.Host(self.chip, eng=1, pop=True)
        self.wire, self.other = [], {}

    def clock(self, n):
        pins = self.chip.pins
        for _ in range(n):
            if pins.oe & 3 == 3:
                now = ((pins.out >> DP) & 1, (pins.out >> DM) & 1)
            else:
                now = self.other.get(len(self.wire), (0, 1))
            self.wire.append(now)
            pins.set_input(DP, now[0])
            pins.set_input(DM, now[1])
            self.tx.clock()
            self.rx.clock()
            self.chip.clock()
        return self

    def say(self, packet, after):
        """Another sender, at the standard's bit rate, after some clocks."""
        dp, dm = usb.wire([packet], lead=0, tail=0)
        self.other.update({len(self.wire) + after + t: pair for t, pair in enumerate(zip(dp, dm))})
        return self.clock(after + len(dp) + 600)

    def heard(self):
        return [usb.parse(levels) for levels in usb.from_fifo(self.rx.rx)]


def test_transmitter_and_listener_on_the_same_pads():
    """Forty packets go out of engine 0, and engine 1's host reads the same
    forty from the two pads."""
    packets = EDGE + packets_of(6, 32)
    port = Port().clock(400)
    for p in packets:
        port.tx.send(*usb.for_fifo(p))
    port.clock(len(packets) * 4200)
    assert port.heard() == packets and not port.chip.engines[1].status() & isa.ST_RX_OVF, texts(port.heard()[:4])


def setup_stage():
    """The first thing a host says to a new device: a SETUP token to
    address 0 and the GET_DESCRIPTOR request from the transmitter, and an
    ACK from another sender 4 bit times later."""
    port = Port().clock(400)
    port.tx.send(*usb.for_fifo(usb.token("SETUP", 0, 0)), *usb.for_fifo(GET_DESCRIPTOR))
    while len([1 for a, b in zip(port.wire, port.wire[1:]) if a == (0, 0) and b != (0, 0)]) < 2:
        port.clock(1)
    return port.say(usb.handshake("ACK"), after=TICKS + 133)


def test_a_setup_stage_with_an_answer():
    """The listener hears all three packets, each with a right CRC: two
    from the transmitter beside it and one from a sender at 1.5 Mbit/s."""
    port = setup_stage()
    assert port.heard() == [usb.token("SETUP", 0, 0), GET_DESCRIPTOR, usb.handshake("ACK")], texts(port.heard())


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_a_setup_stage_is_read_by_sigrok(tmp_path):
    """sigrok's usb_signalling and usb_packet decoders, set to low speed,
    read the wire of that SETUP stage: the three packets with their fields.
    usb_packet computes CRC5 and CRC16 itself and names a wrong one, and
    its output here has no such line."""
    port = setup_stage()
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 dp dp $end", "$var wire 1 dm dm $end",
                 "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(port.wire):
        if now != was:
            text += [f"#{t * 20}", f"{now[0]}dp", f"{now[1]}dm"]
            was = now
    vcd = tmp_path / "usb.vcd"
    vcd.write_text("\n".join(text + [f"#{len(port.wire) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P",
                          "usb_signalling:dp=dp:dm=dm:signalling=low-speed,usb_packet:signalling=low-speed", "-A", "usb_packet"],
                         capture_output=True, text=True, timeout=60)
    got = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    says = ["SYNC: 00000001", "PID: SETUP", "Address: 0", "Endpoint: 0", "CRC5: 0x02", "SETUP ADDR 0 EP 0",
            "SYNC: 00000001", "PID: DATA0", *(f"Databyte: {byte:02X}" for byte in GET_DESCRIPTOR[2:-2]), "CRC16: 0xF4E0",
            "DATA0 [ 80 06 00 01 00 00 12 00 ]", "SYNC: 00000001", "PID: ACK", "ACK"]
    assert (got, run.stderr) == (says, ""), (got, run.stderr)
