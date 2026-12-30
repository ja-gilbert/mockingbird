"""programs/bmc_rx.s in the model: biphase mark code read back into bits.
Written by Claude, like the program; see docs/ai-use.md.

The lines are built from the code's definition in mockingbird/bmc.py, at
exact speeds and with their edges moved. One test has programs/bmc_tx.s
send the packets. Where sigrok-cli is installed, its usb_power_delivery
decoder reads the same line as the program.

What is not here: a real CC line with its levels, its noise and its slow
edges, and a real Qi coil. The chip test is test/test_bmc_chip.py."""
import random
import shutil

import pytest

from bench import Run, readback, source
from mockingbird import asm, bmc, isa
from mockingbird.player import Player
from test_bmc_tx import ACCEPT, SOURCE_CAP, decode

SOURCE = source("bmc_rx")
RX = 1
SIGROK = shutil.which("sigrok-cli")
NOMINAL = 50e6 / 300e3 / 2                          # clocks in half a bit
RNG = random.Random(5)
MIXED = [0, 1] * 4 + [1] * 9 + [0] * 9 + [RNG.randrange(2) for _ in range(90)] + [1, 1, 0, 1]


def line(bits, half=NOMINAL, later=0, idle=0, lead=200, end=None, tail=600):
    """The line for these bits, a level per clock: half clocks to a half
    bit, every falling edge later clocks late. It idles at idle, and end is
    the level after the last bit, by the edge that ends it where None."""
    levels = bmc.halves(bits, before=idle)
    levels.append(levels[-1] ^ 1 if end is None else end)
    out, was = [idle] * lead, idle
    for k, level in enumerate(levels):
        if level != was:
            at = lead + round(k * half) + (0 if level else later)
            out += [was] * (at - len(out))
            was = level
    return out + [was] * (lead + round(len(bits) * half * 2) + tail - len(out))


def run(levels, div=10, pop=True, text=SOURCE):
    r = Run(text, pop=pop, idle={RX: levels[0]}, CLKDIV=div)
    r.clock(levels={RX: levels + [levels[-1]] * 600})
    return r


def reads(bits, *args, **kw):
    """Whether the bits after the first come back, with at most two more."""
    r = run(line(bits, *args, **kw))
    if not r.rx or not r.rx[-1] or r.e.rx_ovf:
        return False
    got = bmc.pop(r.rx)
    return got[:len(bits) - 1] == bits[1:] and len(got) <= len(bits) + 1


# ---- the bytes, by hand

def test_the_bytes_by_hand():
    """0 1 1 0 0 from a line that idles high: the second halves are 0 0 0 1
    0, and the last edge goes high, which is a bit with 1. Six bits: at the
    top of one byte 1 0 1 0 0 0, then the mark. Eight bits are a byte and
    0x80."""
    assert run(line([0, 1, 1, 0, 0], idle=1)).rx == [0b10100010]
    assert bmc.pop([0b10100010]) == [1, 1, 0, 0, 0]
    assert run(line([0, 1, 1, 0, 0, 1, 1], idle=1)).rx == [0b10001000, 0x80]
    assert bmc.pop([0b10001000, 0x80]) == [1, 1, 0, 0, 1, 1, 0]


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 29
    assert prog.cfg == {"SHIFT": 2, "JMPPIN": 1, "CLKDIV": 10}
    assert prog.pins == {"RX": 1}


# ---- frames

@pytest.mark.parametrize("idle", [0, 1])
def test_every_length(idle):
    """1 to 40 random bits, from a line that idles low and one that idles
    high. One edge ends the last bit, so there is exactly one bit more."""
    rng = random.Random(idle)
    for n in range(1, 41):
        bits = [rng.randrange(2) for _ in range(n)]
        r = run(line(bits, idle=idle))
        assert len(r.rx) == (n + 1) // 8 + 1 and bmc.pop(r.rx)[:n - 1] == bits[1:], bits


def test_power_delivery_packets():
    for bits, says in ((ACCEPT, (0x0163, [])), (SOURCE_CAP, (bmc.pd_header(1, 2, 3), [0x0801912C, 0x0002D12C])), (bmc.pd_hard_reset(), "hard reset")):
        for idle in (0, 1):
            assert bmc.pd_read(bmc.pop(run(line(bits, idle=idle)).rx)) == says


def test_a_packet_with_an_error_is_none():
    """One bit after the preamble turned over, wherever it is, and there is
    no packet; the preamble's own bits do not matter. A whole packet cut
    short is none either."""
    got = bmc.pop(run(line(ACCEPT)).rx)
    assert bmc.pd_read(got) == (0x0163, [])
    for at in range(83, 148 - 1):
        wrong = list(got)
        wrong[at] ^= 1
        assert bmc.pd_read(wrong) is None, at
    assert bmc.pd_read(got[1:]) == bmc.pd_read(got[40:]) == (0x0163, [])
    assert bmc.pd_read(got[:140]) is None and bmc.pd_read([]) is None


def test_qi_packets():
    """Three packets at the speed of the tests above, where a wrong bit in
    any byte is found, save the first start bit, which qi_read() does not
    need, and one at Qi's 2 kbit/s with CLKDIV 1650."""
    for header, message in ((0x01, [0x80]), (0x03, [0xFE]), (0x71, [0x10, 1, 2, 3, 4, 5, 6])):
        got = bmc.pop(run(line(bmc.qi_packet(header, message))).rx)
        assert bmc.qi_read(got) == (header, message)
        for at in range(12, 12 + 11 * (len(message) + 2)):
            wrong = list(got)
            wrong[at - 1] ^= 1
            assert (bmc.qi_read(wrong) == (header, message)) == (at == 12), at
    slow = run(line(bmc.qi_packet(0x01, [0x80]), half=12500, lead=3000, tail=60000), div=1650)
    assert bmc.qi_read(bmc.pop(slow.rx)) == (0x01, [0x80])


def long_qi_packets():
    """The four headers of the longest packets, 27 bytes of message, each
    with a message that makes the checksum byte 0xFF."""
    for header in range(0xFC, 0x100):
        message, total = [(7 * k + 3) & 255 for k in range(26)], header ^ 0xFF
        for byte in message:
            total ^= byte
        assert bmc.qi_size(header) == 27 and bmc.qi_packet(header, message + [total])[-10:-2] == [1] * 8
        yield header, message + [total]


def test_qi_a_long_preamble_is_not_taken_for_a_header():
    """Ten ones behind a 0 are a byte 0xFF with its parity and stop bit, and
    a preamble of 14 ones or more has four ones and ten more. qi_read() tries
    a packet without its first start bit, and until the review of this change
    it tried that at every one of a preamble: with a header of 0xFC to 0xFF
    and a checksum byte of 0xFF it then read the ten ones as a header 0xFF
    and 27 wrong bytes behind it, right in every parity bit and in the
    checksum. Here are those packets with every preamble, also with their
    first bits not received, and each with the longest preamble through the
    program."""
    for header, message in long_qi_packets():
        for preamble in range(11, 26):
            bits = bmc.qi_packet(header, message, preamble)
            for cut in range(8):
                assert bmc.qi_read(bits[cut:]) == (header, message), (header, preamble, cut)
            headless = bits[:1 + preamble] + bits[2 + preamble:]         # the start bit not read
            # the price: the header 0xFF is read with its start bit, and not without
            assert bmc.qi_read(headless) == (None if header == 0xFF else (header, message)), (header, preamble)
        got = bmc.pop(run(line(bmc.qi_packet(header, message, 25))).rx)
        assert bmc.qi_read(got) == (header, message)


@pytest.mark.parametrize("preamble", [11, 14, 15, 25])
def test_qi_one_wrong_bit_in_a_long_packet(preamble):
    """From the header on, every wrong bit makes qi_read() refuse the packet,
    save the first start bit, which it does not need. A wrong bit in the
    preamble leaves the packet as it is or, where fewer than four ones are
    left, loses it. One place is different, and no reader can help it: a 0
    in the preamble with four ones before it and ten behind it is a start
    bit and a header 0xFF, and with this checksum the bytes behind it are a
    packet that is right in every bit the code can check."""
    header, message = next(long_qi_packets())
    bits = bmc.qi_packet(header, message, preamble)
    start = 1 + preamble                                    # the header's start bit
    for at in range(len(bits)):
        wrong = list(bits)
        wrong[at] ^= 1
        got = bmc.qi_read(wrong)
        if at > start:
            assert got is None, at
        elif at == start - 11 and at >= 5:
            assert got == (0xFF, [header, *message[:-1]]), at
        elif at == start or at < start - 4:
            assert got == (header, message), at
        else:
            assert got is None, at


@pytest.mark.parametrize("before", [0, 1])
@pytest.mark.parametrize("speed", [1920, 2000, 2080])
def test_qi_at_both_ends_of_its_speed_from_either_level(speed, before):
    """Qi's 2 kbit/s may be 4 % off. The line idles at 0. Where the level
    before the first bit counts as a 1, that bit's first half is 0 too and has
    no edge: the first edge is the middle of the bit, the receiver takes the
    ones a half bit late, and the header's start bit puts it right."""
    for header, message in ((0x01, [0x80]), (0x03, [0xFE]), (0x71, [0x10, 1, 2, 3, 4, 5, 6])):
        for preamble in (11, 12, 25):
            changes = [(0, 0)]
            for k, level in enumerate([*bmc.halves(bmc.qi_packet(header, message, preamble), before), 0]):
                if level != changes[-1][1]:
                    changes.append((100_000 + round(k * 25e6 / speed), level))
            p = Player(SOURCE, CLKDIV=1650).play({RX: changes}, changes[-1][0] + 2_000_000)
            assert bmc.qi_read(bmc.pop(p.bytes)) == (header, message), (header, preamble)


# ---- the limits

@pytest.mark.parametrize("idle", [0, 1])
def test_the_speeds_it_reads(idle):
    """240 to 340 kbit/s, wherever the line's edges fall against the tick;
    USB Power Delivery has 270 to 330. 360 and 220 are too much."""
    for lead in range(200, 210):
        for speed in (240, 270, 300, 330, 340):
            assert reads(MIXED, 25000 / speed, idle=idle, lead=lead), (speed, lead)
        for speed in (220, 360):
            assert not reads(MIXED, 25000 / speed, idle=idle, lead=lead), (speed, lead)


@pytest.mark.parametrize("speed, clocks", [(300, 25), (330, 10), (270, 15)])
def test_edges_that_are_moved(speed, clocks):
    """Every falling edge 500 ns early or late at 300 kbit/s, 200 ns at 330
    and 300 ns at 270: what a receiver whose threshold is not in the middle
    of the edges does to the line."""
    for lead in range(200, 210, 2):
        for idle in (0, 1):
            for later in (-clocks, clocks):
                assert reads(MIXED, 25000 / speed, later, idle=idle, lead=lead), (later, idle, lead)
    assert not all(reads(MIXED, 25000 / speed, later, lead=lead) for lead in range(200, 210, 2) for later in (-2 * clocks, 2 * clocks))


def test_the_gap_it_needs():
    """Two frames are two when the second begins 7.5 us after the edge that
    ends the first, also after a frame of eight bits, whose end takes the
    program longest; USB Power Delivery leaves 25. After 6 us they are not
    read right."""
    after = [1, 1, 0, 1, 0, 0]
    for bits in ([0, 1] * 6, [0, 1, 1, 0, 0, 1, 1]):
        def frames(gap, lead=200):
            first = line(bits, tail=gap, lead=lead)
            return run(first + line(after, idle=first[-1], lead=0)).rx
        first = line(bits)
        both = run(first).rx + run(line(after, idle=first[-1])).rx
        for lead in range(200, 210):
            assert frames(375, lead) == frames(1250, lead) == both, (bits, lead)
            assert frames(300, lead) != both, (bits, lead)


def test_when_the_last_byte_comes():
    """5.4 to 6.2 us after the last edge, whether that goes up or down, and
    6.1 to 6.6 us after a frame of eight bits, which has a byte more."""
    for bits, first, last in (([0, 1, 1, 0, 0], 270, 310), ([0, 1, 1, 0, 1], 270, 310), ([0, 1, 1, 0, 0, 1, 1], 305, 330), ([0, 1, 1, 0, 0, 0, 1], 305, 330)):
        for lead in range(200, 210):
            levels = line(bits, lead=lead)
            edge = max(t for t in range(1, len(levels)) if levels[t] != levels[t - 1])
            pushes = [t for t, name, _ in run(levels).seen if name == "PUSH"]
            assert first <= pushes[-1] - edge <= last, (bits, lead, pushes[-1] - edge)


def test_what_bmc_tx_sends():
    """The line of programs/bmc_tx.s, low while it is not driven, read back:
    three packets. The first bit is a 0 and low like the line before it, so
    the first edge is the second bit's."""
    for bits, says in ((ACCEPT, (0x0163, [])), (bmc.pd_hard_reset(), "hard reset"), (bmc.qi_packet(0x01, [0x80]), None)):
        t = Run(source("bmc_tx"))
        t.send(*bmc.push(bits)).clock(len(bits) * 168 + 3000, device=readback([8]))
        r = run([level & drives for level, drives in zip(t.out(8), t.oe(8))])
        got = bmc.pop(r.rx)
        assert got[:len(bits) - 2] == bits[2:]
        assert bmc.pd_read(got) == says
    assert bmc.qi_read(got) == (0x01, [0x80])


# ---- the FIFO, starting and stopping

def test_a_full_fifo_drops_bytes_and_says_so():
    """With no host popping, a packet of 19 bytes leaves the first 16 and
    RX_OVF; the program goes on and reads the next packet."""
    levels = line(ACCEPT)
    r = Run(SOURCE, idle={RX: 0}, CLKDIV=10)
    r.clock(levels={RX: levels + [levels[-1]] * 600})
    whole = run(levels).rx
    assert len(whole) == 19 and list(r.e.rx) == whole[:16] and r.e.rx_ovf
    r.e.rx.clear()
    again = line([0, 1, 0, 0], idle=levels[-1])
    r.clock(levels={RX: again + [again[-1]] * 600})
    assert list(r.e.rx) == run(again).rx


def test_a_full_fifo_at_the_end_of_a_frame():
    """The FIFO is full when a frame ends with a whole byte: both last
    bytes are dropped, and the program goes on and reads the next frame."""
    bits = [0, 1] * 67 + [0]
    levels = line(bits)
    r = run(levels, pop=False)
    assert len(run(levels).rx) == 18 and list(r.e.rx) == run(levels).rx[:16] and r.e.rx_ovf
    r.e.rx.clear()
    again = line([0, 1, 0, 0], idle=levels[-1])
    r.clock(levels={RX: again + [again[-1]] * 600})
    assert list(r.e.rx) == run(again).rx


def test_a_start_in_the_middle_of_a_packet():
    """Started inside a packet, the program ends it like any other, and the
    next one is whole."""
    r = Run(SOURCE, pop=True, idle={RX: 0}, CLKDIV=10)
    first = line(ACCEPT, lead=0)[15000:]
    r.clock(levels={RX: first + [first[-1]] * 1000})
    n = len(r.rx)
    assert bmc.pd_read(bmc.pop(r.rx)) is None
    second = line(ACCEPT, idle=first[-1])
    r.clock(levels={RX: second + [second[-1]] * 600})
    assert bmc.pd_read(bmc.pop(r.rx[n:])) == (0x0163, [])


def test_a_clr_inside_a_packet():
    """CLR throws the bits so far away; the next packet is whole."""
    r = Run(SOURCE, pop=True, idle={RX: 0}, CLKDIV=10)
    r.clock(levels={RX: line(ACCEPT, lead=0)[:5000]})
    r.clr()
    r.clock(levels={RX: [0] * 500})
    n = len(r.rx)
    second = line(ACCEPT)
    r.clock(levels={RX: second + [second[-1]] * 600})
    assert bmc.pd_read(bmc.pop(r.rx[-19:])) == (0x0163, []) and len(r.rx) - n == 19


def test_a_quiet_line_gives_nothing():
    for level in (0, 1):
        assert run([level] * 5000).rx == []


def test_it_reads_one_pad_and_moves_none():
    r = run(line(ACCEPT))
    assert r.moved() == ""
    assert r.used() == ["IN", "JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 29 words and reads a frame of eight
    bits and one of five: pin 3 never moves, so no word past the program's
    last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={RX: 0}, CLKDIV=10)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=10)
    r.chip.start()
    first = line([0, 1, 1, 0, 0, 1, 1])
    second = line([1, 1, 0, 0], idle=first[-1])
    r.clock(levels={RX: first + second + [second[-1]] * 600})
    assert r.rx == run(first).rx + run(second).rx and len(r.rx) == 3
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_same_line(tmp_path):
    """The line that the program is given above, at 300 kbit/s."""
    levels = line(SOURCE_CAP, tail=60000)
    said = decode(tmp_path, levels, 20, "cc1", "usb_power_delivery:cc1=cc1:fulltext=yes")
    assert [text.split("): ", 1)[1] for text in said if text.startswith("#")] == ["(r2) SRC[3]: SOURCE CAP - [1] [Fixed] 5V 3A (15W) [unconstrained] - [2] [Fixed] 9V 3A (27W)"], said
    assert bmc.pd_read(bmc.pop(run(levels).rx)) == (bmc.pd_header(1, 2, 3), [0x0801912C, 0x0002D12C])
