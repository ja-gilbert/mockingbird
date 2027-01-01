"""Chip tests of the line unit and of RECV, SEND and CRCB, written from the specification alone.

Written by Claude on 2026-12-31 from the section "Line unit" as docs/isa-v1.md is to get it with the full-speed USB
change (225 lines, and the diff that puts it into the page, rewrites four sentences in place and adds to the data
sheet page). No RTL for the section was in the repository. The session did not open the design note of the change,
its plan, the pack that comes with it, a scratch chip or any test or model of it, and it was told no result of any
RTL; it had read the RTL of the chip up to the tag chip-v1 and nothing of the Verilog since. Ten places could be
read in two ways or said nothing; the section was changed for each before a test took a reading.
docs/promises.md, rows U6 on, lists the sentences.

The bench (spec_bench.py) and the second model (spec_chip.py) are those of test_spec_only_chip.py. The tests were
tried on the second model alone (python spec_dry_run.py): no chip had run them when they were frozen. A test that
fails on the RTL can be wrong itself; the sentence it quotes decides.

Everything goes through the pins. D+ and D- are driven on uio_in[0] and uio_in[1] and read on uio_out[0],
uio_out[1], uio_oe[0] and uio_oe[1]. What the unit received is seen on the uio_out bus, where engine 0 shows each
byte that a RECV gave it: the edge at which the bus changes says at which edge the byte arrived. The expected
edges are sums made by hand from the section's sentences, written out below as small formulas of their own, not
taken from the second model.

Changed by Claude on 2027-01-01. The review of the change replaced two sentences of the documents and added three
points at the end of the section (263 lines now): the time before an answer, what follows a seventh 1, and which
lines are received. No rule of the unit changed, and neither did the second model. The three tests before the
random run are new, for rows U87 to U93. No expectation of the 24 tests of 2026-12-31 changed:
test_a_packet_comes_in_edge_for_edge names row U93 where it named U29, whose sentence no longer speaks of
receiving. There was still no RTL for the section in the repository, and no result of one had been told.

Changed by Claude on 2027-01-01 a second time, for a receiver that reads both lines where the first one read D+
alone: nine passages of the section are new (283 lines now). A line that falls sets the bit clock, D+ or D-, and
a line that rises sets nothing; a bit compares a level that is D+ except while both lines are high, where it
stays what it was. The second model's bit clock and receiver were written again from the new sentences, and the
hand formulas below count from the edge at which a line fell. Nine of the 27 tests changed, and the list is in
docs/promises.md: lines that fall in turn at every edge around a start, the level behind ON, what is kept up
while the unit sends, lines that do not cross in the same clock, both lines high for a whole bit, the sums of the
time before an answer at low speed, both lines low at a crossing, and both lines high in the random run. Rows U94
to U98 are new. The sender, the three instructions, the registers and the pads are as they were. Again there was
no RTL for the section in the repository, no result of one had been told, and the session had seen no model or
test of this receiver but its own.
"""

import os
import random
import zlib

from spec_bench import *  # noqa: F403  the instructions, the frame driver and the names of the document
from spec_chip import FALLBACK, LINECFG, LINEDIV, MEM, Chip

DP, DM = 8, 9                              # "D+ is uio[0], pin 8 of the pin space, and D- is uio[1], pin 9"
J, K, SE0 = "J", "K", "0"                  # the two levels of a line and both lines low
SE1 = "1"                                  # both lines high: "there it is what it was at the edge before"
OFF = "off"                                # the unit before ON = 1: what it remembers of the line is low
GATE = 2                                   # an input that lets a program go on at an edge the test chooses
MARK = 0x7E                                # what the receiving program shows for the end of a packet
FULL, FAST, SLOW = (1, 4), (1, 5), (3, 100)    # "48 MHz and full speed", "60 MHz and full speed", "50 MHz and low"


def RECV(target, d=0): return word(11, target, d)
def SEND(d=0, arg=0): return word(12, arg, d)
def CRCB(source, d=0, junk=0): return word(13, source | junk, d)


def flip(level):
    return K if level == J else J


def pads(symbol, low=0):
    """(D+, D-): "With LOW = 0, J is D+ high and D- low. With LOW = 1, J is D+ low and D- high. K is the other one".
    A pair of levels is the two lines themselves."""
    if isinstance(symbol, tuple):
        return symbol
    if symbol in (SE0, SE1, OFF):
        return (1, 1) if symbol == SE1 else (0, 0)
    return (1, 0) if (symbol == J) != bool(low) else (0, 1)


def ceil(a, b):
    return -(-a // b)


def bit_end(n, inc, mod):
    """How many edges after the phase was 0 the n-th end of a bit comes: the first m with m * INC >= n * MOD."""
    return ceil(n * mod, inc)


def look(q, inc, mod):
    """How many edges after the edge at which a line fell the look at the q-th bit behind it comes (q from 0): the
    first m at which the phase, m * INC less q * MOD, is at least MOD / 2."""
    return ceil(mod // 2 + q * mod, inc)


def falls(was, now):
    """"D+ or D- is low where it was high at the edge before": the two pairs (D+, D-)."""
    return was[0] > now[0] or was[1] > now[1]


# ---------------------------------------------------------------------------------------- what a host puts on the line


def packet(data, zeros=7, stuffed=True, end=2, first=J):
    """The symbols of a packet as a USB host sends it, one for each bit of the line, from the first K of SYNC to the J
    behind the end, on a line that was at the level `first`. Returns them, the index of the symbol with the last bit
    of each byte, and the index of the first symbol with both lines low (None without an end)."""
    level, out, ones, lasts = first, [], 1, []
    for _ in range(zeros):
        level = flip(level)
        out.append(level)
    out.append(level)                                               # the 1 that ends SYNC, the first 1 of a row
    for value in data:
        for k in range(8):
            if value >> k & 1:
                ones += 1
            else:
                level, ones = flip(level), 0
            out.append(level)
            if k == 7:
                lasts.append(len(out) - 1)
            if ones == 6 and stuffed:
                level, ones = flip(level), 0
                out.append(level)
    if not end:
        return out, lasts, None
    return out + [SE0] * end + [J], lasts, len(out)


def put(b, e, symbols, clocks=4, low=0):
    """Drive D+ and D- so that the unit reads symbol k from edge e + k * clocks on (clocks can be a function of k).
    Returns the edge of each symbol and of the end of the last."""
    at = clocks if callable(clocks) else lambda k: k * clocks
    for k, symbol in enumerate(symbols):
        dp, dm = pads(symbol, low)
        b.at(e + at(k) - 3, b.inputs_to, dp << DP | dm << DM, 1 << DP | 1 << DM)
    return [e + at(k) for k in range(len(symbols) + 1)]


def looks(times, symbols, inc, mod, low=0, before=J):
    """The edge of the unit's look at each symbol: "A line that falls sets it", and from there the middle of each
    bit. "A line that rises sets nothing." With before = OFF the unit comes on at the first symbol's edge, with the
    phase at 0 and both lines remembered as low."""
    out, was, since = [], pads(before, low), 0 if before == OFF else None
    for k, symbol in enumerate(symbols):
        now = pads(symbol, low)
        if falls(was, now):
            since = k
        was = now
        assert since is not None, "the test's own line: no line has fallen yet"
        edge = times[since] + look(k - since, inc, mod)
        assert times[k] <= edge < times[k + 1], f"the test's own line: bit {k} is not looked at while it lasts"
        out.append(edge)
    return out


def idle(b, low=0):
    dp, dm = pads(J, low)
    b.inputs_to(dp << DP | dm << DM, 1 << DP | 1 << DM)


async def unit(b, speed=FULL, low=0, on=1):
    """LINEDIV and LINECFG. Returns the command edge of the LINECFG frame: the unit works from the edge after it."""
    inc, mod = speed
    await b.cfg2(0, LINEDIV, inc << 8 | mod)
    return (await b.cfg2(0, LINECFG, on | low << 1)).edge


# ------------------------------------------------------------------------------------------------- what the chip shows

# Engine 0 shows every byte and every end: a byte that arrives at edge a is taken at a + 1 and on the bus after
# a + 3; an end that is set at edge a makes the bus MARK after a + 4. The loop is back at its RECV 5 edges after
# the one that took a byte.
RECEIVER = [RECV(4), MOV(OSR, ISR), SHOW, JMP(0), SET(X, MARK), MOV(OSR, X), SHOW, JMP(0)]


def shows(b, first, last):
    """[(edge, byte)]: the edges from first to last after which the bus is another byte than before."""
    return [(e, b.bus(e)) for e in range(first, last + 1) if b.bus(e) != b.bus(e - 1)]


def line(b, first, last):
    """[(edge, D+, D-, both directions)]: the edges from first to last after which the two pads are not as before."""
    def two(e):
        return b.trace[e][1] & 1, b.trace[e][1] >> 1 & 1, b.trace[e][2] & 3
    return [(e, *two(e)) for e in range(first, last + 1) if two(e) != two(e - 1)]


def sent(data):
    """The symbols the unit puts out for these bytes: J for one bit, the bits with their stuffed 0s, the end."""
    level, out, ones = J, [J], 0
    for value in data:
        for k in range(8):
            if ones == 6:                                           # "Six 1 bits have gone out in a row"
                level, ones = flip(level), 0
                out.append(level)
            if value >> k & 1:
                ones += 1
            else:
                level, ones = flip(level), 0
            out.append(level)
    if ones == 6:                                                   # "it comes after the last bit of a packet too"
        out.append(flip(level))
    return out + [SE0, SE0, J]


def wave(start, symbols, speed=FULL, low=0, rest=(0, 0, 0), after=None):
    """What line() gives for a packet that starts at that edge: each symbol from its end of a bit on, and the pads'
    own registers again (rest, and after the packet `after`) from the end of the last."""
    inc, mod = speed
    out, now = [], rest
    for k, symbol in enumerate(symbols):
        new = (*pads(symbol, low), 3)
        if new != now:
            out.append((start + bit_end(k, inc, mod), *new))
        now = new
    after = rest if after is None else after
    if after != now:
        out.append((start + bit_end(len(symbols), inc, mod), *after))
    return out


def sender(data, gate=True):
    """A program that sends these bytes one after the other and then jumps to itself. With the gate it begins when
    input 2 is high: released at edge r, the first SEND completes at r + 4 and the unit starts at r + 5; without it
    the first SEND completes 3 edges after the first tick."""
    words = [WAIT(GATE, 1)] if gate else []
    for value in data:
        words += [*byte(X, value), MOV(OSR, X), SEND()]
    return halted(words)


async def gate(b, wait=12):
    """Start engine 0 with the gate closed and open it: the program's WAIT for input 2 completes at the edge that
    is returned, and its next word executes at the edge after."""
    b.pin(GATE, 0)
    await b.go(0)
    r = b.n + wait
    b.release(GATE, 1, r)
    return r


async def send(b, data, speed=FULL, low=0):
    """Load and gate the sender on engine 0, with the unit on. Returns the edge of the unit's start."""
    await b.load(0, sender(data), start=LAST(255))
    await unit(b, speed, low)
    return await gate(b) + 5


# ============================================================================================================ sending


@promise("U6", "U7", "U8", "U9", "U10", "U11", "U13", "U22", "U27", "U29", "U45", "U46", "U49", "U51", "U53", "U54",
         "U55", "D8", "D10", "D13")
async def test_a_packet_goes_out_edge_for_edge(b):
    """isa-v1, Line unit: "At an edge at which HELD is 1 and the unit is not sending, it begins: it has the pads from
    this edge on and drives J"; "So the edge after a SEND to the idle unit is the start, and the J lasts one bit of
    the bit clock."; "Bit 0 goes first. For a 0 both lines change and the count of 1 bits starts again, for a 1 they
    stay and it goes up."; "Both lines stay low for two bits. At the second end of a bit after they went low, J is
    driven, and at the next end of a bit the unit stops sending and gives the pads back."; "0x80 is the first byte
    of every packet, and the unit sends it as any other byte"; "50 MHz and low speed: INC 3, MOD 100, which makes
    bits of 34, 33 and 33 clocks in turn". A token, a data packet and a handshake at each of the three settings of
    the section, every edge of the two pads."""
    assert [bit_end(n, *SLOW) - bit_end(n - 1, *SLOW) for n in range(1, 7)] == [34, 33, 33, 34, 33, 33]
    packets = ([0x80, 0x2D, 0x00, 0x10], [0x80, 0xC3, 0x00, 0x05, 0x00, 0x01, 0x00, 0x00, 0x00, 0x08, 0x00, 0xEB, 0x94],
               [0x80, 0xD2])                                        # SETUP to address 0, DATA0 with SET_ADDRESS, ACK
    for speed, low in ((FULL, 0), (FAST, 0), (SLOW, 1)):
        for data in packets:
            start = await send(b, data, speed, low)
            symbols = sent(data)
            await b.until(start + bit_end(len(symbols), *speed) + 20)
            expect(line(b, start - 20, b.n), wave(start, symbols, speed, low),
                   f"D+, D- and their directions for {len(data)} bytes at INC {speed[0]}, MOD {speed[1]}, LOW {low}")
            expect(b.rows(b.n, b.n), [(0, 0, 0)], "every pad after the packet")
            await b.reset()


@promise("U48", "U50", "U53", "U55", "U57", "D9")
async def test_stuffed_bits_go_out(b):
    """isa-v1, Line unit: "Six 1 bits have gone out in a row: both lines change, and the count starts again. This is
    the stuffed 0, and it comes after the last bit of a packet too."; "the count of 1 bits sent in a row is 0,
    whatever the packet before ended with". The count is the sender's own: it starts at 0 with a first byte that is
    not 0x80, and it runs across bytes."""
    cases = ([0x80, 0xFF, 0xFF, 0xFF], [0xFF], [0x80, 0xFC], [0xFE, 0x03], [0x80, 0x7E, 0xFF, 0x81], [0x3F],
             [0x80, 0x3F, 0xF0], [0xFF, 0xFF, 0x00, 0xDF, 0xBF])
    assert sent([0xFF]) == [J] * 7 + [K, K, K, SE0, SE0, J] and sent([0x80, 0xFC])[-5:] == [K, J, SE0, SE0, J]
    for data in cases:
        start = await send(b, data)
        symbols = sent(data)
        await b.until(start + 4 * len(symbols) + 20)
        expect(line(b, start - 20, b.n), wave(start, symbols), f"the two pads for the bytes {bytes(data).hex()}")
        await b.reset()
    # Two packets, the first of which ends in 1 bits: the second begins with a count of 0.
    for first in ([0x80, 0xE0], [0xF8], [0x80, 0xFC]):
        program = [WAIT(GATE, 1), *byte(X, first[0]), MOV(OSR, X), SEND()]
        for value in first[1:]:
            program += [*byte(X, value), MOV(OSR, X), SEND()]
        program += [WAIT(GATE, 0), SET(X, 0x7F), MOV(OSR, X), SEND()]
        await b.load(0, halted(program))
        await unit(b)
        r = await gate(b)
        one = sent(first)
        again = r + 5 + 4 * len(one) + 40                           # the second SEND completes here
        b.release(GATE, 0, again - 3)
        await b.until(again + 80)
        expect(line(b, r, b.n), wave(r + 5, one) + wave(again + 1, sent([0x7F])),
               f"a packet {bytes(first).hex()} and then one with the byte 7f alone")
        await b.reset()


@promise("U21", "U45", "U51", "U52", "U56", "U57", "U65")
async def test_the_next_byte_has_to_be_held_in_time(b):
    """isa-v1, Line unit: "A SEND completes at once while HOLD is free and stalls while it is not, so a program that
    sends byte after byte is paced by the line. A byte that comes after rule 2 has been applied is the first byte of
    a packet of its own, after the end of this one."; "All eight bits of the byte have gone out and HELD is 0: the
    packet ends."; "Both stall like a WAIT: STALLED is 1 and nothing changes." A second SEND that completes at each
    edge around the end of the first byte's eighth bit."""
    # Four SENDs without a pause: the edge at which each completes shows on a pad of its own.
    words = [WAIT(GATE, 1), SET(X, 0x55), MOV(OSR, X)]
    for k in range(4):
        words += [SEND(), SETP(k, 1)]
    await b.load(0, halted(words))
    await unit(b)
    r = await gate(b, 100)
    start = r + 4                                                   # the first SEND completes at r + 3
    await b.until(start + 20 - (b.next_frame().taken - b.n))        # a status that is taken after edge start + 20
    expect(await b.status(0), RUNNING | STALLED | TX_EMPTY, "the status while the third SEND waits for HOLD")
    await b.until(start + 4 * 40)
    # The first is taken at the start and the second at once; the third when the second is taken, at the end of the
    # bit behind the first byte's eighth, which is end 9 after the start; the fourth 8 bits later.
    done = [start - 1, start + 1, start + 4 * 9 + 1, start + 4 * 17 + 1]
    expect([b.changes(k, r)[:1] for k in range(4)], [[(e + 1, 1)] for e in done], "the edge behind each SEND")
    expect(line(b, r, b.n), wave(start, sent([0x55] * 4)), "one packet of four bytes")
    await b.reset()
    # The second byte at each edge around the moment the packet ends (rule 2 at the 9th end of a bit).
    for late in range(-3, 4):
        words = [WAIT(GATE, 1), SET(X, 0x2A), MOV(OSR, X), SEND(), SET(X, 0x13), MOV(OSR, X), WAIT(GATE, 0), SEND(),
                 SETP(3, 1)]
        await b.load(0, halted(words))
        await unit(b)
        r = await gate(b)
        start = r + 4
        ninth = start + 4 * 9
        b.release(GATE, 0, ninth + late - 1)                        # the second SEND executes at ninth + late
        await b.until(ninth + 200)
        if late < 0:                                                # held before the edge of rule 2: one packet
            want = wave(start, sent([0x2A, 0x13]))
        else:
            # the first packet ends: low at the 9th end, J at the 11th, the pads back at the 12th, and the start
            # of the next at the edge after that, or at the edge after a SEND that comes later still
            again = max(start + 4 * 12, ninth + late) + 1
            want = wave(start, sent([0x2A])) + wave(again, sent([0x13]))
        expect(line(b, r, b.n), want, f"the two pads with the second SEND {late} edges after the end of bit 8")
        expect(b.changes(3, r)[:1], [(ninth + late + 1, 1)], "the second SEND completes at its first try")
        await b.reset()


async def until_command(b, edge):
    """Wait until a frame that is sent now has its command edge at that edge."""
    begin = edge - (b.next_frame().edge - b.n)
    assert begin >= b.n, f"too late for a command at edge {edge}"
    await b.until(begin)


@promise("U58", "U80", "U22", "U21")
async def test_low_and_linediv_in_the_middle_of_a_packet(b):
    """isa-v1, Line unit: "LOW is read when J is driven, at the start and at the end of a packet. INC and MOD are read
    at every edge."; "They are written at any time, running or stopped, and the unit at that command edge still uses
    the old value."; "Every edge with ON = 1 the phase goes up by INC. If the sum is MOD or more, MOD is taken off
    and the edge is the end of a bit." A write in the middle of a packet of 12 bytes."""
    data = [0x80, 0x4B, 0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC, 0xDE, 0xF0, 0x0F, 0x55]
    symbols = sent(data)
    for low in (0, 1):
        start = await send(b, data, FULL, low)
        await until_command(b, start + 4 * 60 + b.rng.randrange(4))
        await b.cfg2(0, LINECFG, 1 | (1 - low) << 1)
        await b.until(start + 4 * len(symbols) + 20)
        # the lines go on changing from where they are; only the J before the pads are given back is the new one
        want = wave(start, symbols[:-1], FULL, low, after=(*pads(J, 1 - low), 3))
        want.append((start + 4 * len(symbols), 0, 0, 0))
        expect(line(b, start - 10, b.n), want, f"the two pads with LOW written from {low} to {1 - low} in the packet")
        await b.reset()
    # MOD from 8 to 5 at each of the eight phases. The phase after the command edge c is the number of edges since
    # the last end of a bit; the first edge that adds 1 to it by the new MOD is c + 1.
    for phase in range(8):
        start = await send(b, data, (1, 8))
        c = start + 8 * 30 + phase                                  # 30 ends of a bit are over, the phase is `phase`
        await until_command(b, c)
        await b.cfg2(0, LINEDIV, 0x0105)
        if phase + 1 >= 5:                                          # the sum is 5 or more at once: an end at c + 1,
            ends = [c + 1, c + 1 + 5 - (phase + 1 - 5)]             # and the phase goes on from what is left
        else:
            ends = [c + 5 - phase]
        ends += [ends[-1] + 5 * k for k in range(1, len(symbols))]
        when = [start + 8 * k for k in range(31)] + ends            # the edge behind which symbol k shows
        want, now = [], (0, 0, 0)
        for k, symbol in enumerate([*symbols, None]):
            new = (*pads(symbol), 3) if symbol else (0, 0, 0)
            if new != now:
                want.append((when[k], *new))
            now = new
        await b.until(when[len(symbols)] + 20)
        expect(line(b, start - 10, b.n), want, f"the two pads with MOD written from 8 to 5 at phase {phase}")
        await b.reset()


@promise("U67", "U68", "U60", "U66", "U77", "U15", "U17")
async def test_send_without_a_unit(b):
    """isa-v1, Line unit: "Engines 1 to 3 have no unit. For them WAITS, ENDED and HELD are always 0: RECV stalls for
    good, and SEND completes and its byte goes nowhere. The same holds for engine 0 while the unit is in its reset
    state."; "HELD = 0: `HOLD <= OSR` and HELD becomes 1. Else it stalls. OSR is not changed."; "Their delay field is
    paid after they complete."; "The other bits of arg of SEND and CRCB are ignored". Each engine with the unit off
    and on: only engine 0 with ON = 1 gets the pads."""
    words = [SET(X, 0x35), MOV(OSR, X), SEND(5, 0xFF), SETP(0, 1), SEND(), SEND(0, 0xA5), SETP(0, 0), MOV(ISR, OSR),
             MOV(OSR, ISR, INVERT), SHOW, RECV(0), SETP(0, 1)]
    for on in (0, 1):
        for eng in range(4):
            for other in range(1, 4):                               # registers 1 and 2 of the other engines: nothing
                await b.cfg2(other, LINEDIV, 0x0104)
                await b.cfg2(other, LINECFG, 1)
            if on:
                await unit(b)
            t = await b.run(eng, halted(words))
            await b.until(t + 200)
            alone = eng == 0 and on
            # SET, MOV, SEND at t + 2 and its delay of 5, SETP at t + 8, two SENDs, SETP at t + 11. With the unit
            # the second SEND finds HOLD free again (the unit started at t + 3) and the third waits for the end of
            # the bit behind the first byte's eighth, 4 * 9 edges after the start.
            late = t + 3 + 36 + 1 if alone else t + 10
            expect(b.changes(0, t), [(t + 8, 1), (late + 1, 0)], f"pad 0 of engine {eng}, ON {on}")
            expect(b.bus(b.n) | 3, 0xCA | 3, "OSR after the three SENDs, shown inverted")
            want = wave(t + 3, sent([0x35] * 3)) if alone else []
            expect([row for row in line(b, t, b.n) if row[3] == 3], [row for row in want if row[3] == 3],
                   "D+ and D- while they are the unit's")
            expect(await b.status(eng), RUNNING | STALLED | TX_EMPTY, "the status: RECV stalls for good")
            await b.reset()
    # A byte and an end wait in the unit. A RECV of engines 1 to 3 sees neither; engine 0 gets both afterwards.
    idle(b)
    await unit(b)
    symbols, lasts, end = packet([0x31])
    times = put(b, b.n + 20, symbols)
    await b.until(times[-1] + 20)
    for eng in (1, 2, 3):
        t = await b.run(eng, halted([RECV(2), SETP(eng, 1), SETP(eng + 10, 1)]))
        await b.until(t + 100)
        expect((b.changes(eng, t), b.changes(eng + 10, t)), ([], []), f"the pads of engine {eng} behind its RECV")
        expect((await b.status(eng) & STALLED, await where(b, eng)), (STALLED, 0),
               f"STALLED and the PC of engine {eng}")
    await b.load(0, RECEIVER)
    t = await b.go(0)
    await b.until(t + 40)
    expect(shows(b, times[0], b.n), [(t + 2, 0x31), (t + 7, MARK)], "the bus: the byte and the end are engine 0's")


@promise("U47", "U49", "U24", "U25", "U10")
async def test_the_j_at_the_start_lasts_one_bit(b):
    """isa-v1, Line unit: "the phase becomes 0, also if a line falls there"; "A line that falls sets it. If the unit
    is not sending and D+ or D- is low where it was high at the edge before, the phase counts from 0 at this edge";
    "The unit reads the two as synchronized inputs". A SEND at each of nine edges in a row, with the lines quiet
    and with one of the two falling at every edge before, at and after the start: the bits that go out are the
    same."""
    data = [0x80, 0x69, 0x96]
    for noisy in (0, 1):
        for shift in range(9):
            await b.load(0, sender(data))
            await unit(b, (1, 8))
            r = await gate(b, 40 + shift)
            if noisy:
                for e in range(b.n + 1, r + 300):                   # D+ falls at one edge and D- at the next
                    b.at(e, b.inputs_to, (e & 1) << DP | (~e & 1) << DM, 1 << DP | 1 << DM)
            start = r + 5
            await b.until(start + 8 * len(sent(data)) + 20)
            expect(line(b, r - 30, b.n), wave(start, sent(data), (1, 8)),
                   f"the two pads, the gate opened {shift} edges later, the lines "
                   f"{'falling in turn at every edge' if noisy else 'quiet'}")
            await b.reset()


@promise("U79", "U81", "U82", "U83", "U9", "U15", "U18", "U86", "W7", "R2")
async def test_the_two_registers_and_clr(b):
    """isa-v1, Line unit: "LINEDIV and LINECFG are registers 1 and 2 of engine 0's second bank (CFG2, host command 6):
    `eng` 0, `reg` 1 with 16 bits of data, and `reg` 2 with ON in data bit 0 and LOW in bit 1; its other 14 data
    bits are ignored."; "CLR of engine 0 changes neither them nor the unit."; "Reset puts the two registers to 0 and the
    unit into its reset state."; CRC of 32 bits: "Registers 1, 2 and 7 of engine 0's bank are LINEDIV, LINECFG
    ("Line unit") and FALLBACK ("Engine 0 without its macro")." One byte is sent after each write."""
    data = [0xA7]
    await b.load(0, sender(data, gate=False))

    async def once(speed, low, what, on=True, clr_at=None):
        t = await b.go(0)                                           # SEND completes at t + 3, the start is t + 4
        symbols = sent(data)
        if clr_at:                                                  # a CLR of engine 0 in the middle of the packet
            await until_command(b, t + clr_at)
            await b.ctrl(0, CLR)
        await b.until(t + 4 + bit_end(len(symbols), *speed) + 20)
        expect(line(b, t, b.n), wave(t + 4, symbols, speed, low) if on else [], f"the two pads {what}")

    await once(FULL, 0, "after reset: ON is 0", on=False)
    await b.cfg2(0, LINECFG, 1)
    await b.cfg2(0, LINEDIV, 0x0209)                                # INC 2, MOD 9: bits of 5 and 4 clocks in turn
    assert [bit_end(n, 2, 9) for n in range(1, 5)] == [5, 9, 14, 18]
    await once((2, 9), 0, "with INC 2, MOD 9")
    await b.cfg2(0, LINEDIV, 0x01FF)
    await once((1, 255), 0, "with INC 1, MOD 255")
    await b.cfg2(0, LINEDIV, 0x0306)
    await b.cfg2(0, LINECFG, 0xFFFF)
    await once((3, 6), 1, "with LINECFG = FFFF: ON and LOW")
    await b.cfg2(0, LINECFG, 0xFFFC)
    await once((3, 6), 0, "with LINECFG = FFFC: ON is 0", on=False)
    await b.cfg2(0, LINECFG, 0xFFFD)
    await once((3, 6), 0, "with LINECFG = FFFD: ON, LOW is 0")
    for other in range(1, 4):
        await b.cfg2(other, LINEDIV, 0x0104)
        await b.cfg2(other, LINECFG, 2)
    for reg in (0, 3, 4, 5, 6):
        await b.cfg2(0, reg, 0)
    await b.cfg2(0, FALLBACK, 1)                                    # the engine runs: this write is ignored
    await once((3, 6), 0, "after writes to the other registers of the bank and to the other engines")
    await b.cfg2(0, LINEDIV, 0x0110)
    await once((1, 16), 0, "with a CLR of engine 0 in the packet", clr_at=250)
    await once((1, 16), 0, "after that CLR")
    # Reset in the middle of a packet: the pads are given back at the first edge with rst_n low, and ON is 0 after it.
    t = await b.go(0)
    await b.until(t + 4 + 16 * 5)
    await b.reset()
    first = b.n - 9                                                 # the first edge with rst_n low
    expect(line(b, t, b.n), [row for row in wave(t + 4, sent(data), (1, 16)) if row[0] < first] + [(first, 0, 0, 0)],
           "the two pads into a reset")
    await b.load(0, sender(data, gate=False))
    await once(FULL, 0, "after that reset: ON is 0", on=False)
    await b.cfg2(0, LINECFG, 1)
    # INC 0 and MOD 0: the sum is never less than MOD, so every edge is the end of a bit
    await once((1, 1), 0, "with ON = 1 and LINEDIV = 0 as the reset left it")


# ========================================================================================================== receiving


async def listen(b, speed=FULL, low=0, program=RECEIVER, **config):
    """The line idle, the program on engine 0 running, the unit on. Returns the command edge of LINECFG."""
    idle(b, low)
    await b.load(0, program, **config)
    await b.go(0)
    return await unit(b, speed, low)


def heard(times, symbols, lasts, end, data, speed=FULL, low=0, before=J):
    """What RECEIVER shows for a packet: each byte 3 edges after the look at its last bit, and MARK 4 edges after the
    look that sees both lines low, or after the loop is back at its RECV if that is later."""
    at = looks(times, symbols, *speed, low, before)
    out = [(at[k] + 3, value) for k, value in zip(lasts, data)]
    assert all(a[1] != c[1] for a, c in zip(out, out[1:])) and MARK not in data, "the test's own bytes: two alike"
    if end is not None:
        back = at[lasts[-1]] + 5 if lasts else 0
        out.append((max(at[end] + 1, back) + 3, MARK))
    return out


@promise("U6", "U7", "U8", "U10", "U13", "U26", "U27", "U30", "U31", "U34", "U39", "U41", "U59", "D8", "D9", "D10",
         "D12")
async def test_a_packet_comes_in_edge_for_edge(b):
    """isa-v1, Line unit: "The receiver looks at the line at the middle of a bit"; "The middle of a bit is the edge at
    which the phase, before INC is added and after a line that falls has made it 0, is at least MOD / 2 and less
    than MOD / 2 + INC."; "A 1 after three or more of them is the last bit of SYNC: a packet begins, and the next bit is
    bit 0 of its first byte."; "At the edge that takes in the eighth, BYTE becomes that byte and WAITS becomes 1.";
    "Both lines low at a look inside a packet: ENDED becomes 1"; RECV: "WAITS = 1: `ISR <= BYTE`, WAITS becomes 0,
    and PC goes on. Else ENDED = 1: ENDED becomes 0 and `PC <= target`." A token, a data packet and a handshake at the
    three settings of the section, and a line that is a little slow or fast: the edge of every byte and of the
    end."""
    assert [look(q, *FULL) for q in range(3)] == [2, 6, 10] and [look(q, *FAST) for q in range(3)] == [2, 7, 12]
    assert [look(q, *SLOW) for q in range(4)] == [17, 50, 84, 117]
    packets = ([0x2D, 0x00, 0x10], [0xC3, 0x00, 0x05, 0x00, 0x01, 0x00, 0x21, 0x00, 0x08, 0x00, 0xEB, 0x94], [0xD2])
    third = lambda k: (200 * k + 3) // 6                            # a bit of 33 1/3 clocks, to the nearest edge
    for speed, low, clocks in ((FULL, 0, 4), (FAST, 0, 5), (SLOW, 1, third), (SLOW, 1, 33), (SLOW, 0, 34),
                               ((2, 9), 0, lambda k: (9 * k + 1) // 2), ((1, 16), 1, 15), ((1, 16), 0, 17)):
        for data in packets:
            await listen(b, speed, low)
            symbols, lasts, end = packet(data)
            e = b.n + 150
            times = put(b, e, symbols, clocks, low)
            await b.until(times[-1] + 40)
            expect(shows(b, e, b.n), heard(times, symbols, lasts, end, data, speed, low),
                   f"the bus for a packet of {len(data)} bytes at INC {speed[0]}, MOD {speed[1]}, LOW {low}")
            expect([n for n in range(e, b.n + 1) if b.trace[n][2]], [], "the edges behind which a pad of uio is driven")
            await b.reset()


@promise("U36", "U37", "U38", "U42")
async def test_stuffed_bits_are_dropped(b):
    """isa-v1, Line unit: "In a packet it counts 1 bits in a row. A packet begins with that count at 1, for the last
    bit of SYNC, and with no bit of a byte taken. After six, the next bit is the stuffed 0: it is dropped and the
    count starts again at 0. If that bit is a 1, the packet has ended for the unit: ENDED becomes 1 and the receiver
    is before a packet again, with its count of 0 bits at 0."; "Bits of a byte that was not complete are dropped.
    Both lines low outside a packet sets no flag." """
    assert packet([0x1F], end=0)[0][7:] == [K] * 6 + [J, K, J, K]   # five 1 bits behind the 1 of SYNC, the stuffed 0
    for data in ([0x1F], [0xFF, 0x00], [0x7C, 0xFF, 0xFE, 0x0F], [0xFC], [0x03, 0xFE, 0x55], [0xDF, 0xBF, 0x7F, 0xFE],
                 [0x01, 0xFF, 0xFD, 0xFF, 0xFB, 0xFF, 0x07]):
        await listen(b)
        symbols, lasts, end = packet(data)
        e = b.n + 60
        times = put(b, e, symbols)
        await b.until(times[-1] + 40)
        expect(shows(b, e, b.n), heard(times, symbols, lasts, end, data), f"the bus for the bytes {bytes(data).hex()}")
        await b.reset()
    # A seventh 1: the packet has ended for the unit at that bit. What follows is the rest of the 1 bits, both
    # lines low, which sets no flag now, and a whole packet, which is received.
    # (the symbol of the seventh 1: 7 of SYNC, its 1, and the bits of the bytes; in the last case it is the eighth
    # bit of a byte, which does not arrive)
    for data, seventh in (([0xFF], 13), ([0x12, 0xFF, 0xFF], 22), ([0x12, 0xFE, 0x55], 23)):
        await listen(b)
        symbols, lasts, end = packet(data, stuffed=False)
        more, lasts2, end2 = packet([0xA5, 0x5A])
        e = b.n + 60
        times = put(b, e, symbols + more)
        await b.until(times[-1] + 40)
        at = looks(times, symbols + more, *FULL)
        whole = [k for k in lasts if k < seventh]
        want = [(at[k] + 3, value) for k, value in zip(whole, data)]
        want.append((max(at[seventh] + 1, at[whole[-1]] + 5 if whole else 0) + 3, MARK))
        base = len(symbols)
        want += [(at[base + k] + 3, value) for k, value in zip(lasts2, (0xA5, 0x5A))]
        want.append((at[base + end2] + 4, MARK))
        expect(shows(b, e, b.n), want, f"the bus for {bytes(data).hex()} without its stuffed bits, and a packet")
        await b.reset()


@promise("U34", "U35", "U32", "U16", "U41", "U42")
async def test_what_begins_a_packet(b):
    """isa-v1, Line unit: "Before a packet the receiver counts 0 bits in a row. A 1 after three or more of them is the
    last bit of SYNC ... A 1 after fewer, or both lines low, sets the count back to 0."; "Every look is a last look
    for the next one, also one that sees both lines low, after which the level is remembered as low."; "what it
    remembers of the line is low: D+ and D- at the edge before, the level and the level at the last look all count
    as 0". The byte 0xA5 behind a SYNC of any length, behind both lines low, and behind the first look after ON,
    with the line at J and with both lines high when the unit comes on."""
    for zeros in (1, 2, 3, 4, 5, 6, 7, 8, 9, 15, 16, 17, 31, 32, 33, 64, 127, 128, 129, 255, 256, 257, 700):
        await listen(b)
        symbols, lasts, end = packet([0xA5, 0x3C], zeros)
        e = b.n + 60
        times = put(b, e, symbols)
        await b.until(times[-1] + 40)
        want = heard(times, symbols, lasts, end, [0xA5, 0x3C]) if zeros >= 3 else []
        expect(shows(b, e, b.n), want, f"the bus behind {zeros} 0 bits and a 1")
        await b.reset()
    # Both lines low sets the count back: K, J, both low, J, J has two 0 bits, none, and one. What follows are 1
    # bits, seven of them: a unit that began a packet here would end it at the seventh.
    await listen(b)
    e = b.n + 60
    times = put(b, e, [K, J, SE0, J] + [J] * 12 + [SE0, SE0, J])
    await b.until(times[-1] + 60)
    expect(shows(b, e, b.n), [], "the bus behind two 0 bits, both lines low, one 0 bit and 1 bits")
    await b.reset()
    # Both lines low is remembered as a low level: both low, J, K, J are three 0 bits, and the J behind them is
    # the 1.
    await listen(b)
    body, lasts, end = packet([0xA5, 0x3C], 0)
    symbols = [SE0, J, K, J] + body
    e = b.n + 60
    times = put(b, e, symbols)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n), heard(times, symbols, [4 + k for k in lasts], 4 + end, [0xA5, 0x3C]),
           "the bus behind both lines low, J, K, J and a 1")
    await b.reset()
    # After ON the line is remembered as low, so the J that is there at the first look is a 0 bit: J, K, J are
    # three, and the next J is the 1. The unit works from the edge after the command edge. No line falls there
    # (both are remembered as low), and the phase counts from the 0 it had.
    idle(b)
    await b.load(0, RECEIVER)
    await b.go(0)
    await b.cfg2(0, LINEDIV, 0x0104)
    symbols = [J, K, J] + body
    e = b.next_frame().edge + 1
    times = put(b, e, symbols)
    await b.cfg2(0, LINECFG, 1)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n), heard(times, symbols, [3 + k for k in lasts], 3 + end, [0xA5, 0x3C], before=OFF),
           "the bus behind ON, the J that was there, K, J and a 1")
    await b.reset()
    # The same line a few bits after ON: the idle J has been looked at, and J, K, J are two 0 bits only.
    await listen(b)
    e = b.n + 61
    times = put(b, e, [K, J] + body)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n), [], "the bus behind K, J and a 1 when the idle line had been looked at")
    await b.reset()
    # ON = 0 forgets the level of the last look: the unit had looked at the idle J, was turned off and on again,
    # and the J at its first look is a 0 bit once more.
    await listen(b)
    await b.clock(40)
    await b.cfg2(0, LINECFG, 0)
    symbols = [J, K, J] + body
    e = b.next_frame().edge + 1
    times = put(b, e, symbols)
    await b.cfg2(0, LINECFG, 1)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n), heard(times, symbols, [3 + k for k in lasts], 3 + end, [0xA5, 0x3C], before=OFF),
           "the bus behind ON = 0 and 1, the J that was there, K, J and a 1")
    await b.reset()
    # ON = 0 forgets the level too. The unit had the level of the idle J, was turned off, and comes on with both
    # lines high: the level is not D+ there but what it was, and that is low now. So the first look sees no
    # change, a 1. J, K and J behind it are three 0 bits and the next J is the 1: a packet. With K, J and a 1
    # behind it there is one 0 bit only: a unit that still had the J's level, or took D+ for the level with both
    # lines high, would count three there and two in the case before.
    for behind, whole in (([J, K, J], True), ([K, J], False)):
        await listen(b)
        await b.clock(40)
        await b.cfg2(0, LINECFG, 0)
        symbols = [SE1] + behind + body
        e = b.next_frame().edge + 1
        times = put(b, e, symbols)
        await b.cfg2(0, LINECFG, 1)
        await b.until(times[-1] + 40)
        shift = 1 + len(behind)
        want = heard(times, symbols, [shift + k for k in lasts], shift + end, [0xA5, 0x3C], before=OFF)
        expect(shows(b, e, b.n), want if whole else [],
               f"the bus behind ON = 0 and 1 with both lines high, then {' '.join(behind)} and a 1")
        await b.reset()
    # ON = 0 forgets the count of 0 bits: K and J are looked at one and five edges before the command edge that
    # turns the unit off. Behind ON = 1 the J that is there, a K and a 1 are two 0 bits and no packet.
    await listen(b)
    c = b.next_frame().edge
    put(b, c - 7, [K, J])
    await b.cfg2(0, LINECFG, 0)
    behind = packet([0xA5, 0x3C], 0, first=K)[0]
    e = b.next_frame().edge + 1
    times = put(b, e, [J, K] + behind)
    await b.cfg2(0, LINECFG, 1)
    await b.until(times[-1] + 40)
    expect(shows(b, c - 20, b.n), [], "the bus behind two 0 bits, ON = 0 and 1, two 0 bits and a 1")
    await b.reset()
    # ON = 0 forgets a packet that is coming in: the bytes and the end that follow mean nothing to the unit when
    # it is on again. The rest of the packet is 1 bits with their stuffed 0s, which begin no packet.
    await listen(b)
    data = [0x31] + [0xFF] * 60
    symbols, lasts, end = packet(data)
    e = b.n + 60
    times = put(b, e, symbols)
    at = looks(times, symbols, *FULL)
    await until_command(b, at[lasts[8]] + 9)
    await b.cfg2(0, LINECFG, 0)
    await b.cfg2(0, LINECFG, 1)
    assert b.n < at[lasts[40]], "the test's own packet is too short"
    await b.until(times[-1] + 60)
    expect(shows(b, e, b.n), [(at[lasts[0]] + 3, 0x31), (at[lasts[1]] + 3, 0xFF)],
           "the bus for a packet with ON = 0 and 1 in the middle of it")


# A RECV at an edge the test chooses: with the gate opened at edge e - 1 the RECV executes at e. A byte is on the bus
# after e + 2. An end shows a number that goes down by one each time, 0x6F first, after e + 3. The program is back
# at its gate 9 edges later if the gate is closed again at e + 7.
ASK = [WAIT(GATE, 1), RECV(8), MOV(OSR, ISR), SHOW, WAIT(GATE, 0), JMP(0), NOP, NOP,
       JMP(9, Y_DEC), MOV(OSR, Y), SHOW, WAIT(GATE, 0), JMP(0), NOP, NOP, NOP,
       SET(Y, 0x70), JMP(0)]


def ask(b, *edges):
    for e in edges:
        b.release(GATE, 1, e - 1)
        b.release(GATE, 0, e + 7)


async def where(b, eng=0):
    """The PC of an engine, from the PC frame of the frame memory: "the engine's PC in place of rx_head"."""
    return (await b.send(MEM, eng, 7, 0, check=False)).head


@promise("U40", "U44", "U64", "U59", "U42", "U21")
async def test_a_byte_and_an_end_wait_for_recv(b):
    """isa-v1, Line unit: "A byte that still waits is lost to the new one"; "A flag that is set and taken at one edge
    stays set. If RECV takes the byte at the edge at which the next one arrives, the instruction got the old byte
    and the new one waits. The same holds for ENDED."; "A byte goes before an end: with WAITS and ENDED both 1, RECV
    takes the byte and the next RECV takes the end."; "Bits of a byte that was not complete are dropped." A RECV at
    each edge around the arrival of a second byte and of a second end."""
    one, two = 0x31, 0x4E
    symbols, lasts, end = packet([one, two])
    cases = (("one edge before the second byte arrives", lambda a1, a2, e: [a2 - 1, a2 + 12, e + 20],
              lambda a1, a2, e: [(a2 + 1, one), (a2 + 14, two), (e + 23, 0x6F)], False),
             ("at the edge at which the second byte arrives", lambda a1, a2, e: [a2, a2 + 12, e + 20],
              lambda a1, a2, e: [(a2 + 2, one), (a2 + 14, two), (e + 23, 0x6F)], False),
             ("one edge after the second byte has arrived", lambda a1, a2, e: [a2 + 1, a2 + 12, e + 20],
              lambda a1, a2, e: [(a2 + 3, two), (a2 + 15, 0x6F)], True),
             ("at the edge at which the first byte arrives", lambda a1, a2, e: [a1, a2 + 12, e + 20],
              lambda a1, a2, e: [(a1 + 3, one), (a2 + 14, two), (e + 23, 0x6F)], False),
             ("after the end", lambda a1, a2, e: [e + 20, e + 40, e + 60],
              lambda a1, a2, e: [(e + 22, two), (e + 43, 0x6F)], True))
    for what, asks, want, stalls in cases:
        b.pin(GATE, 0)
        await listen(b, program=ASK, start=16)
        first = b.n + 60
        times = put(b, first, symbols)
        at = looks(times, symbols, *FULL)
        a1, a2, e = at[lasts[0]], at[lasts[1]], at[end]
        assert (a2, e) == (a1 + 32, a2 + 4)
        ask(b, *asks(a1, a2, e))
        await b.until(e + 100)
        expect(shows(b, first, b.n), want(a1, a2, e), f"the bus with the first RECV {what}")
        expect(await where(b), 1 if stalls else 0, "the PC: at the RECV if the last found nothing, else at the gate")
        await b.reset()
    # Two ends: a packet of one byte, and a packet that is cut off behind three bits of its first byte.
    cut = packet([0x55], end=0)[0][:11] + [SE0, SE0, J]
    for what, when, want in (("one edge before the second end is set", -1, lambda e: [(e + 2, 0x6F), (e + 23, 0x6E)]),
                             ("at the edge at which the second end is set", 0,
                              lambda e: [(e + 3, 0x6F), (e + 23, 0x6E)]),
                             ("one edge after the second end was set", 1, lambda e: [(e + 4, 0x6F)])):
        b.pin(GATE, 0)
        await listen(b, program=ASK, start=16)
        symbols, lasts, end = packet([0x27])
        first = b.n + 60
        times = put(b, first, symbols)
        times2 = put(b, times[-1] + 80, cut)
        e1 = looks(times, symbols, *FULL)[end]
        e2 = looks(times2, cut, *FULL)[11]
        ask(b, e1 + 20, e2 + when, e2 + 20, e2 + 40)
        await b.until(e2 + 100)
        expect(shows(b, first, b.n), [(e1 + 22, 0x27), *want(e2)], f"the bus with a RECV {what}")
        expect(await where(b), 1, "the PC: the last RECV found nothing")
        await b.reset()
    # An end still waits when the first byte of the next packet arrives. A RECV at that very edge takes the end
    # and the byte waits; a RECV two edges later takes the byte, and the end is there for the next one.
    for when, want in ((0, lambda a: [(a + 3, 0x6F), (a + 14, 0x55)]), (2, lambda a: [(a + 4, 0x55), (a + 17, 0x6F)])):
        b.pin(GATE, 0)
        await listen(b, program=ASK, start=16)
        symbols, lasts, end = packet([0x27])
        first = b.n + 60
        times = put(b, first, symbols)
        e1 = looks(times, symbols, *FULL)[end]
        second, lasts2, _ = packet([0x55, 0x99, 0x3C])
        times2 = put(b, times[-1] + 80, second)
        a = looks(times2, second, *FULL)[lasts2[0]]
        ask(b, e1 + 20, a + when, a + when + 12)
        await b.until(a + 31)                                       # the second byte of that packet arrives at a + 32
        expect(shows(b, first, b.n), [(e1 + 22, 0x27), *want(a)],
               f"the bus with a RECV {when} edges after a byte arrived while an end waited")
        await b.reset()


@promise("U62", "U63", "U66", "V1")
async def test_recv_and_the_program_counter(b):
    """isa-v1, Line unit: "RECV with a byte completes like any instruction: PC goes on by the rule of "The last word".
    RECV at the end of a packet is a jump to any word, as JMPF is, and goes first at the last word."; "Their delay
    field is paid after they complete." The RECV is the last word of its program, at word 34: behind a byte word 0
    follows, behind an end word 200."""
    for d in (0, 1, 5, 15):
        idle(b)
        await b.load(0, [MOV(OSR, ISR), SHOW, JMPF(34)])
        await b.load(0, [NOP, NOP, RECV(200, d), SET(X, 0x11), MOV(OSR, X), SHOW, JMP(6)], at=32)
        await b.load(0, [SET(X, MARK), MOV(OSR, X), SHOW, MOV(OSR, ISR), SHOW, JMPF(34)], at=200, start=LAST(34, 32))
        await b.go(0)
        await unit(b)
        data = [0x5C, 0xA3, 0x1E]
        symbols, lasts, end = packet(data)
        first = b.n + 60
        times = put(b, first, symbols)
        at = looks(times, symbols, *FULL)
        await b.until(times[-1] + 80)
        # a byte: RECV at a + 1, its delay, MOV and SHOW; the loop is back at the RECV 2 edges after the SHOW
        want = [(at[k] + 3 + d, value) for k, value in zip(lasts, data)]
        took = max(at[end] + 1, at[lasts[-1]] + 5 + d)
        want.append((took + 3 + d, MARK))
        want.append((took + 5 + d, data[-1]))                       # ISR is still the last byte
        expect(shows(b, first, b.n), want, f"the bus with a delay of {d} in the RECV")
        await b.reset()


# Engine 0 sends the one byte 0x80 when the gate opens (at edge r: the SEND completes at r + 4, the unit starts at
# r + 5 and stops 12 bits later) and is a receiver like RECEIVER once the gate is closed again.
SEND_AND_HEAR = [WAIT(GATE, 1), SET(X, 0x7F), MOV(X, X, INVERT), MOV(OSR, X), SEND(), WAIT(GATE, 0), RECV(10),
                 MOV(OSR, ISR), SHOW, JMP(6), SET(X, MARK), MOV(OSR, X), SHOW, JMP(6)]


@promise("U43", "U33", "U25", "U98", "U85", "Z1")
async def test_the_receiver_does_not_look_while_a_byte_is_held_or_sent(b):
    """isa-v1, Line unit: "While a byte is held or the unit sends the receiver does not look: at every such edge it is
    put back to before a packet with its count of 0 bits at 0. BYTE, WAITS and ENDED stay as they are."; "Through a
    time without looks the level of the last look before it is kept."; "It is kept up at every edge with ON = 1,
    like the two lines at the edge before."; "D+ and D- at the edge before are kept up at every edge with ON = 1,
    also while the unit sends, when they set nothing."; "Engine 0 in fallback uses the unit as before." With
    FALLBACK = 0 and 1, where the program runs from engine 0's second copy."""
    assert sent([0x80]) == [J, K, J, K, J, K, J, K, K, SE0, SE0, J]
    for fallback in (0, 1):
        # A packet of three bytes is coming in when the SEND completes, in the middle of the second byte. The first
        # byte waits and stays; the rest of the packet and its end are not received.
        b.pin(GATE, 0)
        await listen(b, program=SEND_AND_HEAR)
        if fallback:
            await b.ctrl(0, 0)
            await b.cfg2(0, FALLBACK, 1)
            await b.go(0)
        symbols, lasts, end = packet([0x31, 0x4E, 0x62])
        first = b.n + 60
        times = put(b, first, symbols)
        a1 = looks(times, symbols, *FULL)[lasts[0]]
        r = a1 + 6
        b.release(GATE, 1, r)
        g = r + 5 + 48 + 60
        b.release(GATE, 0, g)
        await b.until(g + 100)
        expect(line(b, first, r + 5 + 48 + 8), wave(r + 5, sent([0x80])),
               "the two pads: the byte 0x80 and the end of its packet")
        expect([(e, v) for e, v in shows(b, first, b.n) if e > r + 60], [(g + 3, 0x31)],
               "the bus: the byte that waited, and nothing of the rest")
        expect(await b.status(0) & STALLED, STALLED, "STALLED: no second byte and no end")
        await b.reset()
        # The line was J at the last look before the SEND, goes to K while the unit sends and is still K at the
        # first look after it: that K is a 0 bit. J and K behind it make three, and the next K is the 1.
        b.pin(GATE, 0)
        await listen(b, program=SEND_AND_HEAR)
        if fallback:
            await b.ctrl(0, 0)
            await b.cfg2(0, FALLBACK, 1)
            await b.go(0)
        r = b.n + 60
        b.release(GATE, 1, r)
        start = r + 5
        put(b, start + 20, [K])
        b.release(GATE, 0, start + 49)
        body, lasts, end = packet([0xA5, 0x3C], 0, first=K)
        symbols = [J, K] + body
        times = put(b, start + 52, symbols)                         # the unit stops at start + 48 and looks at + 50
        await b.until(times[-1] + 40)
        expect(shows(b, start + 49, b.n),
               heard(times, symbols, [2 + k for k in lasts], 2 + end, [0xA5, 0x3C], before=K),
               "the bus behind a K that came while the unit sent, J, K and a 1")
        await b.reset()
        # The same with the line at J all through the send: J, K and a 1 are two 0 bits only.
        b.pin(GATE, 0)
        await listen(b, program=SEND_AND_HEAR)
        r = b.n + 60
        b.release(GATE, 1, r)
        b.release(GATE, 0, r + 54)
        times = put(b, r + 57 + 4, [K] + body)
        await b.until(times[-1] + 40)
        expect(shows(b, r + 54, b.n), [], "the bus behind a line that stayed J, then K and a 1")
        await b.reset()
    # The SEND completes one edge before the look at the last bit of the second byte. At the edge of that look a
    # byte is held: the receiver does not look, and the second byte does not arrive.
    b.pin(GATE, 0)
    await listen(b, program=SEND_AND_HEAR)
    symbols, lasts, end = packet([0x31, 0x4E, 0x62])
    first = b.n + 60
    times = put(b, first, symbols)
    r = looks(times, symbols, *FULL)[lasts[1]] - 5                  # the SEND completes at r + 4
    b.release(GATE, 1, r)
    g = r + 5 + 48 + 60
    b.release(GATE, 0, g)
    await b.until(g + 100)
    expect([(e, v) for e, v in shows(b, first, b.n) if e > r + 60], [(g + 3, 0x31)],
           "the bus with a byte held at the edge of the look at the second byte's last bit")
    await b.reset()
    # A byte and an end wait when the SEND comes: both are there behind the unit's own packet.
    b.pin(GATE, 0)
    await listen(b, program=SEND_AND_HEAR)
    symbols, lasts, end = packet([0x31])
    first = b.n + 60
    times = put(b, first, symbols)
    r = times[-1] + 20
    b.release(GATE, 1, r)
    g = r + 5 + 48 + 60
    b.release(GATE, 0, g)
    await b.until(g + 100)
    expect([(e, v) for e, v in shows(b, first, b.n) if e > r + 60], [(g + 3, 0x31), (g + 8, MARK)],
           "the bus: the byte and the end that waited through the unit's packet")
    await b.reset()
    # Two 0 bits just before the SEND do not count behind it. K and J are looked at five edges and one edge before
    # the SEND completes. The K that comes while the unit sends is one 0 bit at the first look behind the packet,
    # and the K behind it is a 1 after fewer than three.
    b.pin(GATE, 0)
    await listen(b, program=SEND_AND_HEAR)
    r = b.n + 60
    b.release(GATE, 1, r)
    put(b, r + 4 - 7, [K, J])
    start = r + 5
    put(b, start + 20, [K])
    b.release(GATE, 0, start + 49)
    times = put(b, start + 52, body)
    await b.until(times[-1] + 40)
    expect(shows(b, start + 49, b.n), [], "the bus behind two 0 bits, the unit's packet, a 0 bit and a 1")
    await b.reset()
    # The level is kept up while the unit sends. The line was J at the last look before the SEND. While the unit
    # sends it goes to K and then to both lines high, where the level stays that of the K. At the first look
    # behind the packet both lines are still high: the level is low, a 0 bit. J and K behind it make three, and
    # the next K is the 1. A unit that left the level alone while it sent, or took D+ for it, would see a 1 there.
    # Then the K is there at one edge only, that of the start, at which a byte is held and the unit does not send
    # yet: "every edge with ON = 1".
    for when, clocks in ((20, 10), (0, 1)):
        b.pin(GATE, 0)
        await listen(b, program=SEND_AND_HEAR)
        r = b.n + 60
        b.release(GATE, 1, r)
        start = r + 5
        put(b, start + when, [K, SE1], clocks)
        b.release(GATE, 0, start + 49)
        body, lasts, end = packet([0xA5, 0x3C], 0, first=K)
        symbols = [J, K] + body
        times = put(b, start + 52, symbols)                         # the unit stops at start + 48 and looks at + 50
        await b.until(times[-1] + 40)
        expect(line(b, r, start + 50), wave(start, sent([0x80])), "the two pads: the byte 0x80")
        expect(shows(b, start + 49, b.n),
               heard(times, symbols, [2 + k for k in lasts], 2 + end, [0xA5, 0x3C], before=SE1),
               f"the bus behind K for {clocks} clocks from {when} edges behind the start and both lines high, which "
               "came while the unit sent, then J, K and a 1")
        await b.reset()
    # D+ and D- at the edge before are kept up while the unit sends. With bits of 100 / 3 clocks a packet of 13
    # bits stops with the phase at 2, so the next look is 17 edges behind the stop. The lines went low during the
    # packet and stay low until that look has seen them: no bit. No line falls behind the stop. A unit that still
    # had the J from before its packet would take D+ for fallen at the first edge behind the stop, count from 0
    # there and look one edge later, at the J that the line has by then, which is a 1 for it. For this one the J is
    # looked at 34 edges behind the first look and is a 0 bit, K and J behind it make three, and the next J is
    # the 1. The second time both lines are high before the SEND, so that D- falls too while the unit sends: a
    # unit that had kept D+ up and not D- would do the same.
    assert len(sent([0x7F])) == 13 and bit_end(13, *SLOW) == 434 and 3 * 434 - 13 * 100 == 2
    assert 2 + 3 * 16 == 50 and 50 + 3 * 34 - 100 == 52            # the phase before the edges stop + 17 and + 51
    for idle in (J, SE1):
        b.pin(GATE, 0)
        await listen(b, SLOW, program=SEND_AND_HEAR[:2] + [NOP] + SEND_AND_HEAR[3:])    # it sends 0x7F
        r = b.n + 160
        put(b, r - 100, [idle])
        b.release(GATE, 1, r)
        start = r + 5
        stop = start + 434
        put(b, start + 100, [SE0])
        b.release(GATE, 0, stop + 4)
        body, lasts, end = packet([0xA5, 0x3C], 0)
        symbols = [J, K, J] + body
        times = put(b, stop + 18, symbols, lambda k: ceil(100 * k, 3))
        assert times[0] <= stop + 51 < times[1]                     # the look at the first J
        await b.until(times[-1] + 100)
        expect(line(b, r, stop + 10), wave(start, sent([0x7F]), SLOW),
               "the two pads: the byte 0x7F with bits of 100 / 3")
        expect(shows(b, stop + 5, b.n),
               heard(times[1:], symbols[1:], [2 + k for k in lasts], 2 + end, [0xA5, 0x3C], SLOW),
               f"the bus behind {'J' if idle == J else 'both lines high'} before the packet, both lines low that "
               "came while the unit sent, then J, K, J and a 1")
        await b.reset()


def crossed(symbols, per, skew=lambda k, rises: 0):
    """The two lines clock for clock, `per` clocks to a bit, for a line at full speed. Where the level of a bit is
    not that of the bit before, skew(k, whether D+ rises there) says how the lines cross: 0 together; s above 0,
    both are low for the first s clocks of the bit (the line that falls goes first); s below 0, both are high for
    the first -s clocks (the line that rises goes first). Returns the lines and the clock of the unit's look at
    each bit with INC 1 and MOD `per`: per / 2 clocks behind the clock at which a line fell, and every per-th from
    there. The level is checked on the way: "D+, except at an edge with both lines high"."""
    fine, was = [], pads(J)
    for k, symbol in enumerate(symbols):
        now = pads(symbol)
        crosses = k and symbol != symbols[k - 1] and SE0 not in (symbol, symbols[k - 1])
        s = skew(k, now[0] > was[0]) if crosses else 0
        fine += [(0, 0) if s > 0 else (1, 1)] * abs(s) + [now] * (per - abs(s))
        was = now
    at, since, was, level = [], None, pads(J), 1
    for i, now in enumerate(fine):
        if falls(was, now):
            since = i
        level, was = level if now == (1, 1) else now[0], now
        if since is not None and (i - since) % per == per // 2:
            k = len(at)
            assert per * k <= i < per * k + per, "the test's own line: a look outside its bit"
            if symbols[k] != SE0 and now != (0, 0):
                assert level == pads(symbols[k])[0], "the test's own line: a look that does not see its bit"
            at.append(i)
    return fine, at


@promise("U24", "U26", "U30", "U94", "U95", "U96", "U97")
async def test_a_line_that_falls_sets_the_bit_clock(b):
    """isa-v1, Line unit: "A line that falls sets it. If the unit is not sending and D+ or D- is low where it was
    high at the edge before, the phase counts from 0 at this edge: the sum is INC. This is all the clock recovery
    there is. Where J and K follow each other one of the two lines falls, and one falls where both go low for the
    end of a packet. A line that rises sets nothing."; "It reads the level, D+ and D- of that edge."; "The level
    is D+, except at an edge with both lines high: there it is what it was at the edge before. So where the lines
    cross with both high for a moment, the level changes when the second one falls." Bits of 7 to 10 clocks at a
    setting of 8; an end of the packet that comes up to three clocks early or late, behind J and behind K: a line
    falls there and the end is seen four clocks later; and lines that do not cross in the same clock: the look is
    four clocks behind the line that fell, whether the other one rose before it or rises after it. With both lines
    high for the whole bit wherever a packet has J, or K, the level never changes and nothing is received."""
    data = [0x2A, 0x55, 0x00, 0x15, 0x40]                           # no two 1 bits in a row
    for turn in range(6):
        await listen(b, (1, 8))
        symbols, lasts, end = packet(data)
        marks = [0]
        for _ in symbols:
            marks.append(marks[-1] + b.rng.randrange(7, 11))
        first = b.n + 60
        times = put(b, first, symbols, marks.__getitem__)
        await b.until(times[-1] + 40)
        expect(shows(b, first, b.n), heard(times, symbols, lasts, end, data, (1, 8)),
               f"the bus for bits of {[marks[k + 1] - marks[k] for k in range(12)]} ... clocks")
        await b.reset()
    for data in ([0x2A], [0x2B]):                                   # the last level is J, and K
        for shift in range(-3, 4):
            await listen(b, (1, 8))
            symbols, lasts, end = packet(data)
            first = b.n + 60
            times = put(b, first, symbols, lambda k: 8 * k + (shift if k >= end else 0))
            at = looks(times, symbols, 1, 8)
            assert at[end] == times[end] + 4                        # behind J, D+ has fallen there; behind K, D-
            await b.until(times[-1] + 40)
            expect(shows(b, first, b.n), heard(times, symbols, lasts, end, data, (1, 8)),
                   f"the bus with both lines low {shift} clocks late behind {symbols[end - 1]}")
            await b.reset()
    # The lines do not cross in the same clock. Both low for s clocks: the line that falls goes first and sets the
    # bit clock, and the other one has risen when the look comes. Both high for s clocks: the line that rises
    # goes first and sets nothing, the level stays, and the look is four clocks behind the second one. Each way
    # for D+ rising and for D+ falling, then a different way at every crossing.
    data = [0x2A, 0x55, 0x00, 0x15, 0x40, 0x6B]
    symbols, lasts, end = packet(data)
    ways = [lambda k, rises, s=s, d=d: s if rises == d else 0 for s in (1, 2, 3, -1, -2, -3) for d in (True, False)]
    draws = [b.rng.randrange(-3, 4) for _ in symbols]
    for number, way in enumerate(ways + [lambda k, rises: draws[k]]):
        fine, at = crossed(symbols, 8, way)
        assert len(at) > end
        s, d = ((1, 2, 3, -1, -2, -3)[number // 2], number % 2 == 0) if number < 12 else (None, None)
        if s is not None:                                           # where the look is against the bit's first clock
            moved = [at[k] - 8 * k for k in range(1, end) if symbols[k] != symbols[k - 1]
                     and (pads(symbols[k])[0] > pads(symbols[k - 1])[0]) == d]
            assert len(moved) > 8 and set(moved) == {4 if s > 0 else 4 - s}, (s, d, moved)
        await listen(b, (1, 8))
        e = b.n + 60
        times = put(b, e, fine, 1)
        await b.until(times[-1] + 40)
        want = [(times[at[k]] + 3, value) for k, value in zip(lasts, data)]
        want.append((max(times[at[end]] + 1, times[at[lasts[-1]]] + 5) + 3, MARK))
        what = "another way at every crossing" if s is None else (
            f"both lines {'low' if s > 0 else 'high'} for {abs(s)} clocks where D+ {'rises' if d else 'falls'}")
        expect(shows(b, e, b.n), want, f"the bus with {what}")
        await b.reset()
    # Both lines high where a packet has J, for the whole bit. D+ has an edge at every such bit, but the level
    # does not follow it while both lines are high: it stays low from the first K on, every look sees a 1, and no
    # packet begins. With both lines high where the packet has K the level stays that of the J: the same.
    data = [0x4B, 0xE1]
    symbols, lasts, end = packet(data)
    for gone in (J, K):
        await listen(b)
        high = [SE1 if symbol == gone else symbol for symbol in symbols[:end]] + symbols[end:]
        e = b.n + 60
        times = put(b, e, high)
        await b.until(times[-1] + 40)
        expect(shows(b, e, b.n), [], f"the bus for a packet with both lines high in place of {gone}")
        await b.reset()


@promise("U23", "U28", "U22", "U26")
async def test_every_value_of_linediv_follows_the_rules(b):
    """isa-v1, Line unit: "Every value of LINEDIV follows these rules and those of the two sections below, also INC 0,
    MOD 0 and a MOD below 4 times INC."; "The sum has nine bits and the phase keeps the low eight of the result."
    A packet goes out and comes in with bits of 7 / 3 and of 250 / 100 clocks, where the sum goes beyond 255; with
    MOD 0 and with INC above MOD every edge is the end of a bit; with INC 0 no bit ends until LINEDIV is written;
    with MOD 0 the phase comes round through its eight bits, and a packet with bits of 256 / 5 clocks comes in."""
    data = [0x80, 0xD2, 0x7F, 0x01]
    symbols = sent(data)
    assert [bit_end(n, 100, 250) for n in range(1, 5)] == [3, 5, 8, 10]      # 100, 200, 300 - 250, 150, 250 - 250
    assert [bit_end(n, 3, 7) for n in range(1, 5)] == [3, 5, 7, 10]
    for (inc, mod), like in (((3, 7), (3, 7)), ((100, 250), (100, 250)), ((250, 251), (250, 251)), ((5, 0), (1, 1)),
                             ((200, 100), (1, 1)), ((255, 255), (1, 1)), ((0, 0), (1, 1))):
        start = await send(b, data, (inc, mod))
        await b.until(start + bit_end(len(symbols), *like) + 20)
        expect(line(b, start - 10, b.n), wave(start, symbols, like), f"the two pads with INC {inc}, MOD {mod}")
        await b.reset()
    # INC 0 with a MOD: the phase stays 0 and the J of the start stays on the pads. A LINEDIV of INC 1, MOD 4 at
    # command edge c counts from c + 1 on, so the J ends at c + 4.
    start = await send(b, data, (0, 9))
    await b.until(start + 700)
    c = (await b.cfg2(0, LINEDIV, 0x0104)).edge
    await b.until(c + 4 * len(symbols) + 20)
    expect(line(b, start - 10, b.n), [(start, 1, 0, 3)] + wave(c, symbols)[1:], "the two pads with INC 0, MOD 9")
    await b.reset()
    # Receiving at 7 / 3 and 250 / 100 clocks a bit, from a line whose bits end where the unit's do: counted, as
    # the unit counts, from the last edge at which a line fell.
    data = [0x4B, 0xE1, 0x96]
    for speed in ((3, 7), (100, 250)):
        await listen(b, speed)
        symbols, lasts, end = packet(data)
        marks, since = [0], 0
        for k, symbol in enumerate(symbols[1:], 1):
            if falls(pads(symbols[k - 1]), pads(symbol)):
                since = k
                marks.append(marks[-1] + bit_end(1, *speed))
            else:
                marks.append(marks[since] + bit_end(k - since, *speed))
        marks.append(marks[-1] + 8)
        first = b.n + 60
        times = put(b, first, symbols, marks.__getitem__)
        await b.until(times[-1] + 40)
        expect(shows(b, first, b.n), heard(times, symbols, lasts, end, data, speed),
               f"the bus with INC {speed[0]}, MOD {speed[1]}")
        await b.reset()
    # INC 5, MOD 0. Nothing is taken off, so the phase goes 0, 5, ... 255 and on with the low eight bits of 260: 4.
    # It is below INC, which with MOD / 2 = 0 is the middle of a bit, at the edge at which a line falls and then at
    # the first edge m with 5 * m at or above each multiple of 256. The line's bits change at those edges, or 10
    # clocks before them where no line falls.
    await listen(b, (5, 0))
    symbols, lasts, end = packet(data)
    marks, at, since = [], [], None
    for k, symbol in enumerate(symbols):
        if falls(pads(symbols[k - 1] if k else J), pads(symbol)):
            since = k
            marks.append(marks[-1] + 40 if marks else 0)
            at.append(marks[k])
        else:
            at.append(marks[since] + ceil(256 * (k - since), 5))
            marks.append(at[k] - 10)
    assert all(m <= a < n for m, a, n in zip(marks, at[:-1], marks[1:])), "the test's own line"
    first = b.n + 60
    put(b, first, symbols, (marks + [marks[-1] + 60]).__getitem__)
    await b.until(first + marks[-1] + 100)
    want = [(first + at[k] + 3, value) for k, value in zip(lasts, data)]
    want.append((first + max(at[end] + 1, at[lasts[-1]] + 5) + 3, MARK))
    expect(shows(b, first, b.n), want, "the bus with INC 5, MOD 0")


# ============================================================================== the engine, ON and the pads' registers


@promise("U84", "U81", "U21")
async def test_a_stopped_engine_0_does_not_stop_the_unit(b):
    """isa-v1, Line unit: "A stopped engine 0 does not stop the unit: with ON = 1 it receives into BYTE and sends what
    is held."; "CLR of engine 0 changes neither them nor the unit." The engine is stopped while its third byte is
    held, a packet comes in while it is stopped, and it is started again with RUN and CLR."""
    data = [0x80, 0x69, 0x5A, 0x33, 0x0F, 0xC1]
    await b.load(0, sender(data), start=LAST(255))
    await unit(b)
    idle(b)
    r = await gate(b, 260)
    start = r + 5
    # The SENDs complete at start - 1 and start + 3, the third when the second byte is taken, at start + 37, and
    # the fourth would at start + 69.
    await until_command(b, start + 50)
    await b.ctrl(0, 0)
    await b.until(start + 400)
    expect(line(b, r, b.n), wave(start, sent(data[:3])), "the two pads: the three bytes that were held go out")
    expect(await b.status(0) & (RUNNING | STALLED), STALLED, "the status of the stopped engine")
    symbols, lasts, end = packet([0x31, 0x4E])
    times = put(b, b.n + 20, symbols)
    await b.until(times[-1] + 20)
    await b.load(0, RECEIVER)
    t = await b.go(0)
    await b.until(t + 40)
    # the second byte at the first tick; the loop is back 4 edges later and finds the end
    expect(shows(b, times[0], b.n), [(t + 2, 0x4E), (t + 7, MARK)], "the bus: the byte and the end that waited")
    await b.reset()
    # CLR of engine 0 while its third byte is held: the unit is not changed, and the byte goes out.
    await b.load(0, sender(data[:3]), start=LAST(255))
    await unit(b)
    idle(b)
    r = await gate(b, 260)
    start = r + 5
    await until_command(b, start + 50)
    await b.cfg(0, CTRL, CLR)
    await b.until(start + 400)
    expect(line(b, r, b.n), wave(start, sent(data[:3])), "the two pads with a CLR of engine 0 while a byte is held")
    await b.reset()
    # The engine is stopped at the very edge at which its SEND completes: the byte goes out once.
    await b.load(0, sender(data[:1]))
    await unit(b)
    idle(b)
    b.pin(GATE, 0)
    await b.go(0)
    c = b.next_frame().edge
    b.release(GATE, 1, c - 4)                                       # the SEND executes at c
    await b.ctrl(0, 0)
    await b.until(c + 300)
    expect(line(b, c - 20, b.n), wave(c + 1, sent(data[:1])), "the two pads with RUN = 0 at the edge of the SEND")
    await b.reset()
    # ... and at the very edge at which its RECV takes a byte, with an end waiting too. The byte of a second
    # packet arrives while the engine is stopped: it waits, and so does the end.
    b.pin(GATE, 0)
    await listen(b, program=ASK, start=16)
    symbols, lasts, end = packet([0x31])
    times = put(b, b.n + 20, symbols)
    await b.until(times[-1] + 20)
    c = b.next_frame().edge
    ask(b, c)                                                       # the RECV executes at c
    await b.ctrl(0, 0)
    symbols, lasts, end = packet([0x4E])
    times = put(b, b.n + 20, symbols)
    await b.until(times[-1] + 20)
    c2 = (await b.ctrl(0, RUN)).edge                                # the first tick is c2 + 1: MOV, then SHOW
    ask(b, c2 + 30, c2 + 42, c2 + 54)
    await b.until(c2 + 80)
    expect(shows(b, c - 20, b.n), [(c2 + 2, 0x31), (c2 + 32, 0x4E), (c2 + 45, 0x6F)],
           "the bus: the byte taken at the edge of RUN = 0, the byte that came meanwhile, and one end")
    expect(await where(b), 1, "the PC: the last RECV found nothing")
    await b.reset()
    # ... and at the very edge at which its RECV takes an end. The second packet's byte and end wait.
    b.pin(GATE, 0)
    await listen(b, program=ASK, start=16)
    symbols, lasts, end = packet([0x31])
    times = put(b, b.n + 20, symbols)
    await b.until(times[-1] + 20)
    c = b.next_frame().edge
    ask(b, c - 12, c)                                               # the byte, and the end at c
    await b.ctrl(0, 0)
    symbols, lasts, end = packet([0x4E])
    times = put(b, b.n + 20, symbols)
    await b.until(times[-1] + 20)
    c2 = (await b.ctrl(0, RUN)).edge                                # the first tick is c2 + 1: JMP, MOV, then SHOW
    ask(b, c2 + 30, c2 + 42, c2 + 54)
    await b.until(c2 + 80)
    expect(shows(b, c - 20, b.n), [(c - 10, 0x31), (c2 + 3, 0x6F), (c2 + 32, 0x4E), (c2 + 45, 0x6E)],
           "the bus: the byte, the end taken at the edge of RUN = 0, and the byte and the end that came meanwhile")
    expect(await where(b), 1, "the PC: the last RECV found nothing")


@promise("U19", "U20", "U15", "U17", "U68")
async def test_on_is_read_before_the_edge(b):
    """isa-v1, Line unit: "ON is read before the edge, like everything else. A write that makes ON 0 at command edge c
    changes nothing at c. The unit goes to its reset state at edge c + 1. In the clock between the two it is as edge
    c left it: it still has the pads if it sends, and a RECV at edge c + 1 still takes a byte that waits or a
    packet's end, and a SEND at c + 1 completes or stalls by HELD as it stands; what it writes is lost." """
    # The pads of a packet that is cut off.
    data = [0x80, 0x5A, 0xC3, 0x66, 0x3C]
    for extra in range(8):
        start = await send(b, data, (1, 8))
        c = start + 8 * 30 + extra
        await until_command(b, c)
        await b.cfg2(0, LINECFG, 0)
        await b.until(c + 300)
        want = [row for row in wave(start, sent(data), (1, 8)) if row[0] <= c] + [(c + 1, 0, 0, 0)]
        expect(line(b, start - 10, b.n), want, f"the two pads with ON written to 0 at edge {c - start} of a packet")
        await b.reset()
    # A byte and an end wait. A RECV at c and at c + 1 takes the byte, one at c + 2 finds nothing.
    for k, want, pc in ((0, 0x31, 1), (1, 0x31, 1), (2, None, 1)):
        for taken in (0, 1):                                        # with the byte taken before, it is the end
            b.pin(GATE, 0)
            await listen(b, program=ASK, start=16)
            symbols, lasts, end = packet([0x31])
            times = put(b, b.n + 60, symbols)
            await b.until(times[-1] + 20)
            if taken:
                ask(b, b.n + 10)
                await b.until(b.n + 30)
            since = b.n
            c = b.next_frame().edge
            ask(b, c + k, c + k + 20)
            await b.cfg2(0, LINECFG, 0)
            await b.until(c + 100)
            shown = [(c + k + 3, 0x6F)] if taken else [(c + k + 2, 0x31)]
            expect(shows(b, since, b.n), shown if want else [],
                   f"the bus for a RECV {k} edges after the command edge, the byte taken before: {taken}")
            expect(await where(b), 1, "the PC: the RECV after that finds nothing")
            await b.reset()
    # A SEND with HOLD free at c + 1 completes at once and what it writes is lost: nothing goes out, also not when
    # ON is 1 again. So does one at c, whose byte was held at c, and one at c + 2.
    for k in range(3):
        b.pin(GATE, 0)
        await b.load(0, halted([WAIT(GATE, 1), SET(X, 0x55), MOV(OSR, X), SEND(), SETP(0, 1)]))
        await unit(b)
        await b.go(0)
        c = b.next_frame().edge
        b.release(GATE, 1, c + k - 3)                               # the SEND executes at c + k
        await b.cfg2(0, LINECFG, 0)
        await b.until(c + 40)
        await unit(b)
        await b.until(b.n + 200)
        expect(b.changes(0, c - 20), [(c + k + 1, 1)], f"pad 0: the SEND {k} edges after the command edge completes")
        expect(line(b, c - 20, b.n), [], "the two pads")
        await b.reset()
    # A SEND that finds HOLD taken at c + 1 stalls there and completes at c + 2, in the unit's reset state.
    b.pin(GATE, 0)
    await b.load(0, halted([WAIT(GATE, 1), SET(X, 0x55), MOV(OSR, X), SEND(), SEND(), WAIT(GATE, 0), SEND(),
                            SETP(0, 1)]))
    await unit(b, (1, 16))
    r = await gate(b, 160)
    start = r + 4
    c = start + 16 * 5 + 3
    b.release(GATE, 0, c)
    await until_command(b, c)
    await b.cfg2(0, LINECFG, 0)
    await b.until(c + 300)
    expect(b.changes(0, r), [(c + 3, 1)], "pad 0: the SEND at c + 1 stalls and completes at c + 2")
    want = [row for row in wave(start, sent([0x55, 0x55]), (1, 16)) if row[0] <= c] + [(c + 1, 0, 0, 0)]
    expect(line(b, r, b.n), want, "the two pads")


DUMP = [SHOW, MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, MOV(OSR, ISR), SHOW, MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW]
LOADED = [SET(X, 0x35), SET(Y, 0x4E), MOV(ISR, X, INVERT), CRC_ONES(), CRC(FROM_CRC), MOV(OSR, X, REVERSE)]


def dumped(b, edge):
    """What DUMP showed when its first word executed at that edge: OSR, X, Y, ISR, CRCL, CRCH."""
    return tuple(b.bus(edge + 2 * k) for k in range(6))


@promise("U65", "U66", "U78", "U60", "U14", "T9", "D14")
async def test_a_stall_of_recv_and_send_changes_nothing(b):
    """isa-v1, Line unit: "Both stall like a WAIT: STALLED is 1 and nothing changes. Their delay field is paid after
    they complete."; "Five things stall: the three of version 0, RECV with no byte and no end, and SEND with HOLD
    taken."; info.md: "a RECV with nothing from the line and a SEND while the line unit still holds a byte". The
    registers before and behind a long stall of each, the pads through it, and the delay."""
    assert reverse(0x35) == 0xAC
    words = [*LOADED, SETP(0, 1), RECV(40, 3), SETP(0, 0), *DUMP]
    idle(b)
    await b.load(0, halted(words), poly=0xA001)
    await unit(b)
    t = await b.go(0)                                               # SETP at t + 6, the RECV from t + 7 on
    await b.until(t + 300)
    expect(await b.status(0), RUNNING | STALLED | TX_EMPTY, "the status while the RECV waits")
    symbols, lasts, end = packet([0xC6])
    times = put(b, b.n + 30, symbols)
    a = looks(times, symbols, *FULL)[lasts[0]]
    await b.until(a + 40)
    expect(set(b.rows(t + 6, a + 4)), {(1, 0, 0)}, "every pad from the first try of the RECV to the end of its delay")
    expect(b.changes(0, t + 7), [(a + 5, 0)], "pad 0: the RECV takes the byte at a + 1 and its delay of 3 follows")
    expect(dumped(b, a + 6), (0xAC, 0x35, 0x4E, 0xC6, 0xFF, 0x7F), "OSR, X, Y, ISR and the CRC register behind it")
    await b.reset()
    # The same RECV when a packet ends without a whole byte: it jumps to word 40, and ISR is what it was.
    idle(b)
    await b.load(0, halted(DUMP), at=40)
    await b.load(0, halted(words), poly=0xA001)
    await unit(b)
    t = await b.go(0)
    await b.until(t + 300)
    cut = packet([0x55], end=0)[0][:11] + [SE0, SE0, J]
    times = put(b, b.n + 30, cut)
    e = looks(times, cut, *FULL)[11]
    await b.until(e + 40)
    expect(b.changes(0, t + 7), [], "pad 0: the word behind the RECV is not executed")
    # the RECV takes the end at e + 1, and the word at its target executes when the delay of 3 is over
    expect(dumped(b, e + 5), (0xAC, 0x35, 0x4E, 0xCA, 0xFF, 0x7F), "OSR, X, Y, ISR and the CRC register at word 40")
    await b.reset()
    words = [*LOADED, SEND(), SEND(), SETP(0, 1), SEND(2), SETP(0, 0), WAIT(GATE, 1), *DUMP]
    b.pin(GATE, 0)
    await b.load(0, halted(words), poly=0xA001)
    await unit(b, (1, 32))
    t = await b.go(0)
    start = t + 7                                                   # the first SEND at t + 6
    await b.until(start + 80 - (b.next_frame().taken - b.n))
    expect(await b.status(0), RUNNING | STALLED | TX_EMPTY, "the status while the third SEND waits")
    g = start + 32 * 32
    b.release(GATE, 1, g)
    await b.until(g + 40)
    # the second SEND stalls for one edge and completes at t + 8; the third waits until the second byte is taken, at
    # the 9th end of a bit, and completes at the edge behind it
    done = start + 32 * 9 + 1
    expect(b.changes(0, t), [(t + 9, 1), (done + 3, 0)], "pad 0: before the third SEND, and behind it and its delay")
    expect({(uo, uio & ~3, oe & ~3) for uo, uio, oe in b.rows(t + 9, done + 2)}, {(1, 0, 0)},
           "every pad but D+ and D- while the SEND waits")
    expect(dumped(b, g + 1), (0xAC, 0x35, 0x4E, 0xCA, 0xFF, 0x7F), "OSR, X, Y, ISR and the CRC register behind it")
    expect(line(b, t, g), wave(start, sent([0xAC] * 3), (1, 32)), "the two pads: three bytes")


@promise("U11", "U12", "U14")
async def test_the_pads_come_back_as_their_registers_are(b):
    """isa-v1, Line unit: "While the unit sends it has both pads: uio_oe[0] and uio_oe[1] are 1 and uio_out[0] and
    uio_out[1] are its levels for D+ and D-. The output and direction registers of pins 8 and 9 are not changed by
    that. An OUT or a SETP still writes them, and they show again at the edge at which the unit stops sending."
    Engine 1 writes the four registers before the packet and again in the middle of it."""
    data = [0x80, 0x1B, 0xE4]
    before = [SETP(8, 1), SETP_DIR(8, 1), SETP(9, 1), SETP(10, 1), SETP_DIR(10, 1), SET(X, 2), MOV(OSR, X)]
    during = [WAIT(3, 1), OUT(8, 2), SETP_DIR(8, 0), SETP_DIR(9, 1)]
    b.pin(3, 0)
    await b.load(0, sender(data))
    await b.run(1, halted(before + during), shift=OUT_RIGHT)
    await unit(b)
    r = await gate(b)
    start = r + 5
    b.release(3, 1, start + 30)
    symbols = sent(data)
    await b.until(start + 4 * len(symbols) + 20)
    # pin 8 was high and driven and pin 9 high and not driven; the OUT makes them low and high, and the directions
    # are exchanged
    expect(line(b, r - 5, b.n), wave(start, symbols, rest=(1, 1, 1), after=(0, 1, 2)), "the two pads")
    expect({(uio >> 2, oe >> 2) for _, uio, oe in b.rows(r - 5, b.n)}, {(1, 1)}, "the other pads of uio meanwhile")


# =============================================================================================================== CRCB


def crc_of(reg, bits, poly):
    """isa-v1, CRC register: "if CRC[0] xor d is 1, CRC <= (CRC >> 1) xor POLY; if it is 0, CRC <= CRC >> 1"."""
    for d in bits:
        reg = reg >> 1 ^ (poly if (reg ^ d) & 1 else 0)
    return reg


def order(value, right):
    """The eight bits as a CRCB takes them: "bit 0 first with OUT_RIGHT = 1, bit 7 first with 0", and the same for
    ISR with IN_RIGHT."""
    return [value >> (k if right else 7 - k) & 1 for k in range(8)]


def ones(poly):
    """What CRC ONES loads: 1s in the width of the polynomial."""
    return (1 << poly.bit_length()) - 1


SHOW32 = [MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW, CRC_SWAP(), MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW]


def shown32(b, edge, div=1):
    """The CRC register that SHOW32 showed when its first word executed at that edge."""
    return sum(b.bus(edge + k * div) << shift for k, shift in ((1, 0), (3, 8), (6, 16), (8, 24)))


async def until_latch(b, edge):
    """Wait until the reply of a frame that is sent now shows the chip as it stands after that edge."""
    begin = edge - (b.next_frame().taken - b.n)
    assert begin >= b.n, f"too late for a reply taken at edge {edge}"
    await b.until(begin)


@promise("U61", "U69", "U70", "U71", "U72", "U77", "U78", "D11", "X3")
async def test_crcb_takes_a_byte_in_eight_ticks(b):
    """isa-v1, Line unit: "over eight ticks the CRC register takes in the eight bits of OSR (source 0) or ISR (source
    1), one a tick, as CRC takes in a bit"; "On the first seven the instruction stays where it is: PC and the delay
    counter do not change, and STALLED is 0. On the eighth it completes, and its delay field is paid after that.";
    "OSR: bit 0 first with OUT_RIGHT = 1, bit 7 first with 0, the order in which OUT would send them. ISR: bit 0
    first with IN_RIGHT = 1, bit 7 first with 0, the order in which IN took them. ... OSR and ISR are not changed.";
    info.md: "Take a whole byte into the CRC register, over eight ticks". Both sources with each SHIFT, on each
    engine, with a polynomial of 16 and of 32 bits."""
    # the test's own sum against the library's CRC-32 of the one character "1"
    assert crc_of(0xFFFFFFFF, order(0x31, 1), 0xEDB88320) ^ 0xFFFFFFFF == zlib.crc32(b"1") == 0x83DCEFB7
    turn = 0
    for shift in range(4):
        for source in (0, 1):
            eng, d = turn % 4, (0, 4, 15, 1)[turn % 4]
            poly = (0xA001, 0xEDB88320)[turn // 2 % 2]
            osr, isr = b.rng.randrange(1, 255), b.rng.randrange(1, 255)
            words = [*byte(X, osr), MOV(OSR, X), *byte(X, isr), MOV(ISR, X), CRC_ONES(), SETP(0, 1),
                     CRCB(source, d, b.rng.randrange(128) << 1), SETP(0, 0), SHOW, MOV(OSR, ISR), SHOW, *SHOW32]
            t = await b.run(eng, halted(words), shift=shift, poly=poly)
            await b.until(t + 60)
            # the CRCB from t + 8 to t + 15, its delay, the SETP
            expect(b.changes(0, t), [(t + 7, 1), (t + 16 + d, 0)], f"pad 0 around a CRCB with a delay of {d}")
            expect((b.bus(t + 17 + d), b.bus(t + 19 + d)), (osr, isr), "OSR and ISR behind it")
            value, right = (isr, shift >> 1) if source else (osr, shift & 1)
            expect(shown32(b, t + 20 + d), crc_of(ones(poly), order(value, right), poly),
                   f"the CRC register: {'ISR' if source else 'OSR'} = {value:02X} with SHIFT = {shift}, POLY {poly:X}")
            await b.reset()
            turn += 1
    # The PC and STALLED after each of the eight ticks, at a tick every 300 clocks. The WAIT before it stalls for
    # one tick.
    for eng in (0, 2):
        b.pin(GATE, 0)
        words = [NOP, NOP, NOP, WAIT(GATE, 1), CRCB(0, 2), NOP]
        t = await b.run(eng, halted(words), clkdiv=300)
        b.release(GATE, 1, t + 1000)                                # the WAIT stalls at t + 900, completes at t + 1200
        first = t + 1500
        for k in range(1, 11):                                      # the tenth tick is the second of the delay
            await until_latch(b, first + 300 * (k - 1) + 100)
            r = await b.send(MEM, eng, 7, 0, check=False)
            expect((r.status & (RUNNING | STALLED), r.head), (RUNNING, 4 if k < 8 else 5),
                   f"RUNNING, STALLED and the PC of engine {eng} behind tick {k} of a CRCB")
        await until_latch(b, first + 300 * 10 + 100)
        expect(await where(b, eng), 6, "the PC behind the delay of 2 and the NOP")
        await b.reset()


@promise("U74", "U75", "U76", "U70", "U85", "S3", "X16")
async def test_a_crcb_that_is_cut_off(b):
    """isa-v1, Line unit: "The number of the bit to take next is the engine's, not the word's. A tick of a CRCB that
    has bits left adds one to it. Every instruction that completes sets it to 0, a CRCB at its eighth tick too, and
    so do CLR and reset. An instruction that stalls leaves it. So RUN = 0 holds a CRCB where it is, and it goes on
    with the next bit when RUN is 1 again. If the word at PC is changed under it (the engine stopped and the word
    loaded, or FALLBACK written), a CRCB found there goes on with the next bit number, of the source it names, and
    any other instruction, once it completes, lets the next CRCB begin with its first bit." Two CRCBs of OSR one
    behind the other; the engine is stopped after 1 to 7 ticks of the first."""
    div, poly, osr, isr = 400, 0xEDB88320, 0x9D, 0x46
    first, second = order(osr, 1), order(isr, 0)                    # SHIFT = 1: OUT_RIGHT is 1 and IN_RIGHT 0
    head = [*byte(X, osr), MOV(OSR, X), *byte(X, isr), MOV(ISR, X), CRC_ONES(), CRCB(0)]         # the CRCB is word 7
    tail = [CRCB(0), SETP(0, 1), *SHOW32]

    async def begin(eng, k, at=0):
        """Run the program and stop the engine behind tick k of the first CRCB."""
        b.pin(GATE, 0)
        await b.load(eng, halted(head + tail), at=at, start=at, shift=OUT_RIGHT, poly=poly, clkdiv=div)
        t = await b.go(eng, div)
        await until_command(b, t + div * (7 + k - 1) + div // 2)
        await b.ctrl(eng, 0)

    async def finish(eng, ticks, bits, what, reg=ones(poly), stalled=None):
        """RUN again. The SETP behind the two CRCBs executes `ticks` ticks after the first tick, and the register
        has taken in these bits. With `stalled`, STALLED is read behind the first tick."""
        r = await b.ctrl(eng, RUN)
        setp = r.edge + div * (1 + ticks)                           # the first tick comes CLKDIV after the command
        if stalled is not None:
            await until_latch(b, r.edge + div + 100)
            expect(await b.status(eng) & STALLED, stalled, f"STALLED behind the first tick, {what}")
        await b.until(setp + div * 10)
        expect(b.changes(0, r.edge)[:1], [(setp, 1)], f"pad 0: the tick of the SETP, {what}")
        expect(shown32(b, setp + div, div), crc_of(reg, bits, poly), f"the CRC register, {what}")
        await b.reset()

    for eng, k in ((0, 1), (3, 4), (1, 7)):
        await begin(eng, k)
        await b.clock(1500)
        await finish(eng, 16 - k, first + first, f"engine {eng} stopped and started behind {k} ticks")
    for eng, k in ((2, 3), (0, 6)):                                 # CLR: the program again, from its first word
        await begin(eng, k)
        await b.cfg(eng, CTRL, CLR)
        await finish(eng, 7 + 16, first + first, f"engine {eng} with a CLR behind {k} ticks")
    for eng, k in ((1, 4), (0, 2)):
        # CLR with START at the CRCB: it is the first word to execute and takes eight ticks again, with OSR and
        # the register at 0 ("reset and CLR set it to 0")
        await begin(eng, k)
        await b.cfg(eng, START, 7)
        await b.cfg(eng, CTRL, CLR)
        await finish(eng, 16, [0] * 16, f"engine {eng} with a CLR behind {k} ticks and START at the CRCB", reg=0)
    for eng, k in ((1, 2), (0, 5)):                                 # the word is now a CRCB of ISR
        await begin(eng, k)
        await b.cfg(eng, PTR, 7)
        await b.send(PROG, eng, 0, CRCB(1))
        await finish(eng, 16 - k, first[:k] + second[k:] + first, f"engine {eng}, CRCB ISR loaded behind {k} ticks")
    for eng, k in ((3, 3), (0, 7)):                                 # the word is now a NOP: one tick, then 8
        await begin(eng, k)
        await b.cfg(eng, PTR, 7)
        await b.send(PROG, eng, 0, NOP)
        await finish(eng, 1 + 8, first[:k] + first, f"engine {eng}, a NOP loaded behind {k} ticks")
    for eng, k in ((2, 5), (0, 2)):                                 # a WAIT that stalls, and the CRCB back
        await begin(eng, k)
        await b.cfg(eng, PTR, 7)
        await b.send(PROG, eng, 0, WAIT(GATE, 1))
        await b.ctrl(eng, RUN)
        await b.clock(4 * div)
        expect(await b.status(eng) & STALLED, STALLED, "STALLED while the WAIT is the word")
        await b.ctrl(eng, 0)
        await b.cfg(eng, PTR, 7)
        await b.send(PROG, eng, 0, CRCB(0))
        # STALLED was 1 for the WAIT; "On the first seven ... STALLED is 0"
        await finish(eng, 16 - k, first + first, f"engine {eng}, a WAIT stalled there behind {k} ticks", stalled=0)
    # FALLBACK: the program is at word 32 on, its first CRCB at word 39. Word 7 of the copy is a CRCB of ISR and
    # the words behind it are the tail: with FALLBACK = 1 engine 0 goes on there.
    for k in (1, 4, 6):
        await b.load(0, [NOP] * 7 + [CRCB(1)] + halted(tail)[:-1] + [JMP(len(tail) + 8)])
        await begin(0, k, at=32)
        await b.cfg2(0, FALLBACK, 1)
        await finish(0, 16 - k, first[:k] + second[k:] + first, f"engine 0, FALLBACK written behind {k} ticks")


@promise("U73", "X8", "W4")
async def test_poly_and_shift_are_read_at_each_tick_of_a_crcb(b):
    """isa-v1, Line unit: "POLY, POLYH and the two SHIFT bits are read at each of the eight ticks." A write of each
    between two ticks of a CRCB of OSR and of ISR."""
    div, value = 400, 0xB2
    for source in (0, 1):
        for k, what, reg, data in ((3, "SHIFT", SHIFT, 0), (5, "POLY", POLY, 0x8408), (2, "POLYH", None, 0xEDB8),
                                   (6, "SHIFT", SHIFT, 3 ^ (2 if source else 1))):
            eng = b.rng.randrange(4)
            words = [*byte(X, value), MOV(OSR, X), MOV(ISR, X), CRC_ONES(), CRCB(source), SETP(0, 1), *SHOW32]
            was = (OUT_RIGHT | IN_RIGHT, 0x8320)
            await b.load(eng, halted(words), shift=was[0], poly=was[1], clkdiv=div)
            t = await b.go(eng, div)
            await until_command(b, t + div * (5 + k - 1) + div // 2)        # the CRCB is word 5
            if reg is None:
                await b.cfg2(eng, POLYH, data)
            else:
                await b.cfg(eng, reg, data)
            shift, poly = (data, was[1]) if what == "SHIFT" else (was[0], data if reg else data << 16 | was[1])
            right = shift >> 1 & 1 if source else shift & 1
            reg32 = crc_of(ones(was[1]), order(value, 1)[:k], was[1])
            for n in range(k, 8):
                reg32 = crc_of(reg32, [order(value, right)[n]], poly)
            await b.until(t + div * 24)
            expect(b.changes(0, t)[:1], [(t + div * 13, 1)], "pad 0: the CRCB takes its eight ticks")
            expect(shown32(b, t + div * 14, div), reg32,
                   f"the CRC register with {what} written behind tick {k} of a CRCB of {'ISR' if source else 'OSR'}")
            await b.reset()


def crc16(data):
    """The CRC16 of USB as it goes on the line, low byte first: the register from all ones, inverted."""
    reg = 0xFFFF
    for value in data:
        reg = crc_of(reg, order(value, 1), 0xA001)
    return [(reg ^ 0xFFFF) & 255, (reg ^ 0xFFFF) >> 8]


@promise("U7", "U72", "X14")
async def test_a_data_packet_with_its_crc(b):
    """isa-v1, Line unit: "The unit's bytes have their first bit in bit 0, so a program for it sets both."; CRC
    register: "One that is sent inverted leaves a fixed value: 0xB001 for USB's CRC16". A program that receives a
    data packet and takes every byte behind the PID into the register with CRCB ISR, and one that sends a packet
    and makes its CRC with CRCB OSR."""
    data = [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]         # GET_DESCRIPTOR
    assert crc16(data) == [0xDD, 0x94]                              # the CRC16 that the USB standard's own example has
    receiver = [RECV(7), CRC_ONES(), RECV(7), CRCB(1), JMP(2), NOP, NOP, MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW,
                JMP(11)]
    for what, body in (("right", data + crc16(data)),
                       ("with one bit wrong", [*data[:3], data[3] ^ 0x04, *data[4:], *crc16(data)])):
        await listen(b, program=receiver, shift=OUT_RIGHT | IN_RIGHT, poly=0xA001)
        symbols, lasts, end = packet([0xC3, *body])
        first = b.n + 60
        times = put(b, first, symbols)
        a = looks(times, symbols, *FULL)[lasts[-1]]
        await b.until(times[-1] + 60)
        left = 0xFFFF
        for value in body:
            left = crc_of(left, order(value, 1), 0xA001)
        assert (left == 0xB001) == (what == "right") and left & 255 and left >> 8 != left & 255
        # the last byte at a + 1, its CRCB to a + 9, the jump, the RECV that finds the end at a + 11
        expect(shows(b, first, b.n), [(a + 13, left & 255), (a + 15, left >> 8)],
               f"CRCL and CRCH behind a packet {what}")
        await b.reset()
    words = [WAIT(GATE, 1), *byte(X, 0x80), MOV(OSR, X), SEND(), *byte(X, 0xC3), MOV(OSR, X), SEND(), CRC_ONES()]
    for value in data:
        words += [*byte(X, value), MOV(OSR, X), SEND(), CRCB(0)]
    words += [MOV(OSR, CRCL, INVERT), SEND(), MOV(OSR, CRCH, INVERT), SEND()]
    await b.load(0, halted(words), start=LAST(255), shift=OUT_RIGHT | IN_RIGHT, poly=0xA001)
    await unit(b)
    r = await gate(b)
    symbols = sent([0x80, 0xC3, *data, *crc16(data)])
    await b.until(r + 5 + 4 * len(symbols) + 20)
    expect(line(b, r, b.n), wave(r + 5, symbols), "the two pads: SYNC, DATA0, eight bytes and their CRC16")


# ======================================================================== the three points added on 2027-01-01


def answer(d, value=0xD2):
    """A program that takes what comes in and SENDs one byte d ticks after the RECV that took the end of a packet.
    Then it halts. The ticks between are NOPs with their delays."""
    fill, left = [], d - 1
    while left:
        step = min(left, 16)
        fill.append(MOV(Y, Y, d=step - 1))
        left -= step
    return halted([*byte(X, value), MOV(OSR, X), RECV(5), JMP(3), *fill, SEND()])


@promise("U87", "U88", "U89", "U90")
async def test_the_time_before_an_answer_is_the_programs(b):
    """isa-v1, Line unit: "The unit keeps no such time: it sends when a SEND tells it to, also while the host's end is
    still on the lines."; "With a tick at every clock and a host's end of two bit times, a SEND d ticks after the
    RECV that took the end has that first edge at least 0.5 + d / 4 bit times after the host's end at 48 MHz,
    0.2 + d / 5 at 60 MHz and about d / 33.3 - 0.36 at low speed and 50 MHz, and up to a clock later: the host's
    edge falls anywhere between two clocks."; "The look that sets ENDED is counted from the start of the host's
    end, where a line falls, so after a longer end the answer is earlier by as much."; "With an end of 160 to 175
    ns, 1.25 to 1.50 us at low speed, which is what a host may send, a SEND 7 to 22 ticks after that RECV keeps the
    2 to 6.5 bit times at 48 MHz, 10 to 30 at 60 MHz, 88 to 222 at low speed." A packet comes in, the RECV that
    waited takes its end, and the unit's own packet follows the SEND: every edge of the two pads, by the rules of
    the receiver, of RECV and of the sender. The sentences' figures are then summed from those edges. The test
    changes the lines between two clock edges and the answer's first edge comes just behind one, so the time
    between them is more than a whole number of clocks, here called the least, and less than one clock more. At
    low speed the test's end is 66 or 67 clocks long where two bit times are 66 2/3, and the least is put right
    by the difference before it is held against the sentence."""
    third = lambda k: (200 * k + 3) // 6                            # a bit of 33 1/3 clocks, to the nearest edge
    ns = {FULL: 1000 / 48, FAST: 1000 / 60, SLOW: 20}               # a clock
    for speed, low, clocks, ticks in ((FULL, 0, 4, (1, 2, 3, 4, 5, 6, 7, 16, 22, 23, 24, 25, 40)),
                                      (FAST, 0, 5, (1, 5, 9, 10, 17, 30, 31)), (SLOW, 1, third, (1, 79, 88, 222, 228))):
        inc, mod = speed
        bit = mod / inc
        for d in ticks:
            for data in ([0x2D, 0x2A], [0x2D, 0x2B]):               # the level before both lines go low is J, and K
                await listen(b, speed, low, answer(d))
                symbols, lasts, end = packet(data)
                first = b.n + 150
                times = put(b, first, symbols, clocks, low)
                at = looks(times, symbols, inc, mod, low)
                assert at[end] >= at[lasts[-1]] + 2                 # the RECV is back and waits when the end is set
                assert at[end] == times[end] + look(0, inc, mod)    # "the start of the host's end, where a line falls"
                took = at[end] + 1                                  # the RECV that takes the end
                start = took + d + 1                                # the SEND completes at took + d
                out = sent([0xD2])
                stop = start + bit_end(len(out), inc, mod)
                await b.until(max(stop, times[-1]) + 40)
                what = f"{d} ticks behind the RECV, INC {inc}, MOD {mod}, the packet's last level {symbols[end - 1]}"
                expect(line(b, first, b.n), wave(start, out, speed, low), f"the two pads for a SEND {what}")
                # The lines leave both low between the edges n and n + 1 (the unit reads the J from times[end + 2]
                # on, three edges later). The first edge of the answer is the K behind the J of the start.
                n = times[end + 2] - 3
                least = start + bit_end(1, inc, mod) - (n + 1)
                if speed == FULL:
                    assert least == d + 2 and least / bit == 0.5 + d / 4, (least, d)
                elif speed == FAST:
                    assert least == d + 1 and least / bit == 0.2 + d / 5, (least, d)
                else:                                               # "about": within half a clock
                    length = times[end + 2] - times[end]
                    assert length in (66, 67) and least == d + 55 - length, (least, length, d)
                    two_bits = least + length - 2 * bit             # the least after an end of two bit times
                    assert abs(two_bits - (d / 33.3 - 0.36) * bit) < 0.5, (two_bits, d)
                await b.reset()
        # What a host may send: its end is 160 to 175 ns long, at low speed 1250 to 1500. An end that is longer
        # than two bits by some time has the answer earlier by that time. The ticks that keep 2 to 6.5 bit times
        # for every such end and every place of the host's edge, summed from the least times the pins gave:
        short, long = ((1250, 1500) if speed == SLOW else (160, 175))
        lo, hi = {FULL: (2, 3), FAST: (1, 2), SLOW: (55 - 2 * bit, 56 - 2 * bit)}[speed]    # between d + lo, d + hi
        keep = [d for d in range(1, 400) if d + lo - (long / ns[speed] - 2 * bit) >= 2 * bit - 1e-9
                and d + hi + (2 * bit - short / ns[speed]) <= 6.5 * bit + 1e-9]
        if speed == SLOW:
            assert keep[0] <= 88 and keep[-1] >= 222, (keep[0], keep[-1])
        else:
            assert (keep[0], keep[-1]) == ((7, 22) if speed == FULL else (10, 30)), (keep[0], keep[-1])
    # Both lines low for three and four bits: the look that sets ENDED is in the first of them, so the answer is a
    # bit or two earlier against the end of the host's end. With one or two ticks it begins, J and the first edge,
    # while the host still has both lines low: the unit does not wait for it.
    for bits in (3, 4):
        for d in (1, 2, 12):
            await listen(b, program=answer(d))
            symbols, lasts, end = packet([0x2D, 0x2A], end=bits)
            first = b.n + 60
            times = put(b, first, symbols)
            start = looks(times, symbols, *FULL)[end] + 1 + d + 1
            n = times[end + bits] - 3
            assert start + 4 - (n + 1) == d + 2 - 4 * (bits - 2)
            assert d == 12 or bits == 3 or start + 4 < n, "the test's own case: the host's end is over"
            await b.until(start + 48 + 40)
            expect(line(b, first, b.n), wave(start, sent([0xD2])),
                   f"the two pads for a SEND {d} ticks behind the RECV and both lines low for {bits} bits")
            await b.reset()


@promise("U91", "U92")
async def test_after_a_seventh_1_a_sync_in_the_same_packet(b):
    """isa-v1, Line unit: "After a seventh 1 the receiver looks for a SYNC at once, and three 0 bits and a 1 in the
    rest of the same packet pass for one."; "RECV does not tell that end from the end of a whole packet." A packet
    without its stuffed bits: what follows the seventh 1 in it has three or four 0 bits and a 1, and the bits
    behind them are taken as the bytes of a packet, eight at a time from wherever they begin."""
    # 0xFF: the seventh 1 is its bit 5. 0x10: four 0 bits and a 1, which passes for the end of SYNC. Its last three
    # bits and the first five of 0xA5 are a byte, 0x28. Three bits are left when both lines go low.
    symbols, lasts, end = packet([0xFF, 0x10, 0xA5], stuffed=False)
    assert (lasts, end) == ([15, 23, 31], 32)
    await listen(b)
    e = b.n + 60
    times = put(b, e, symbols)
    at = looks(times, symbols, *FULL)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n), [(at[13] + 4, MARK), (at[28] + 3, 0x28), (at[32] + 4, MARK)],
           "the bus for ff 10 a5 without a stuffed bit: an end, a byte of the same packet, an end")
    expect(await where(b), 0, "the PC: the RECV, which waits")
    await b.reset()
    # A whole byte first, 0x12. 0xFF: the seventh 1 is its bit 6. 0x08: three 0 bits and a 1. Its last four bits
    # and the first four of 0x5A are 0xA0, the last four of 0x5A and the first four of 0x03 are 0x35.
    symbols, lasts, end = packet([0x12, 0xFF, 0x08, 0x5A, 0x03], stuffed=False)
    assert (lasts, end) == ([15, 23, 31, 39, 47], 48)
    await listen(b)
    e = b.n + 60
    times = put(b, e, symbols)
    at = looks(times, symbols, *FULL)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n),
           [(at[15] + 3, 0x12), (at[22] + 4, MARK), (at[35] + 3, 0xA0), (at[43] + 3, 0x35), (at[48] + 4, MARK)],
           "the bus for 12 ff 08 5a 03 without a stuffed bit: a byte, an end, two bytes of the same packet, an end")
    await b.reset()
    # Two 0 bits and a 1 behind the seventh 1 pass for nothing: 0x04 in place of 0x08, and 1 bits to the end.
    symbols, lasts, end = packet([0x12, 0xFF, 0x04, 0xFF, 0xFF], stuffed=False)
    await listen(b)
    e = b.n + 60
    times = put(b, e, symbols)
    at = looks(times, symbols, *FULL)
    await b.until(times[-1] + 40)
    expect(shows(b, e, b.n), [(at[15] + 3, 0x12), (at[22] + 4, MARK)],
           "the bus for 12 ff 04 ff ff without a stuffed bit: a byte and one end")


@promise("U93")
async def test_both_lines_low_counts_only_at_a_look(b):
    """isa-v1, Line unit: "A line that falls sets the bit clock, so the look comes half a bit after the lines began
    to cross, when a crossing is long over and an end is not." Both lines are low for one clock where the two
    levels of a packet cross, at every crossing: the look is two clocks behind the line that fell, finds a level,
    and the packet is received. With two clocks it is the same, at every crossing, where D+ falls and where D+
    rises. With three clocks at one crossing the look falls into them, and the packet has ended there."""
    data = [0x31, 0x4E, 0xF2, 0x07]
    symbols, lasts, end = packet(data)
    for clocks, which, what in ((1, lambda rises: True, "one clock at every crossing"),
                                (2, lambda rises: True, "two clocks at every crossing"),
                                (2, lambda rises: not rises, "two clocks wherever D+ falls"),
                                (2, lambda rises: rises, "two clocks wherever D+ rises")):
        fine, at = crossed(symbols, 4, lambda k, rises: clocks if which(rises) else 0)
        assert fine.count((0, 0)) > 8 + 10 * clocks, "the test's own line: too few crossings"
        assert all(at[k] == 4 * k + 2 and fine[at[k]] == pads(symbols[k]) for k in range(end + 1)), (
            "the test's own line: a look that is not two clocks behind the line that fell")
        await listen(b)
        e = b.n + 60
        times = put(b, e, fine, 1)
        await b.until(times[-1] + 40)
        want = [(times[at[k]] + 3, value) for k, value in zip(lasts, data)]
        want.append((max(times[at[end]] + 1, times[at[lasts[-1]]] + 5) + 3, MARK))
        expect(shows(b, e, b.n), want, f"the bus with both lines low for {what}")
        await b.reset()
    # Three clocks at the first crossing of the second byte: the look of that bit sees both lines low. The first
    # byte has arrived, the packet has ended, and the rest of it begins no packet: 0xFE is one 0 bit and 1 bits.
    symbols, lasts, end = packet([0x31, 0xFE])
    cut = lasts[0] + 1
    assert symbols[cut] != symbols[cut - 1] and symbols[cut + 1:cut + 7] == [symbols[cut]] * 6
    fine, at = crossed(symbols, 4, lambda k, rises: 3 if k == cut else 0)
    assert fine[4 * cut:4 * cut + 4] == [(0, 0)] * 3 + [pads(symbols[cut])] and at[cut] == 4 * cut + 2
    await listen(b)
    e = b.n + 60
    times = put(b, e, fine, 1)
    await b.until(times[-1] + 60)
    a = times[at[lasts[0]]]
    assert times[at[cut]] == a + 4
    expect(shows(b, e, b.n), [(a + 3, 0x31), (a + 4 + 4, MARK)],
           "the bus with both lines low for three clocks at one crossing: a byte, and the end at that look")
    expect(await where(b), 0, "the PC: the RECV, which waits")


# ================================================================================================= everything at once


MIXES = ((8, 1, 3), (5, 6, 4), (1, 8, 3))    # how often RECV, SEND and CRCB are drawn for engine 0: a round of each


def random_word(rng, eng, mix=MIXES[1]):
    """Any instruction whose meaning the document leaves in no doubt, as in test_spec_only_frame.py, with RECV, SEND
    and CRCB among them: often on engine 0, which has the unit, now and then on the others."""
    ops = [0, 0, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 6, 7, 7, 8, 9, 10, rng.randrange(16)]
    recv, send, crcb = mix
    op = rng.choice(ops + ([11] * recv + [12] * send + [13] * crcb if eng == 0 else [13, 13]))
    arg = rng.getrandbits(8)
    if op == 10:
        return 10 << 12 | rng.getrandbits(12)                       # JMPF: any condition, any word, bit 8 as it comes
    if op == 1:
        arg &= 0x8F                                                 # no limit: that has a test file of its own
        if arg & 15 in HOST:
            arg |= 8                                                # not the host's pins, which rest for long
    if op == 2 and not arg & 0x80:
        n = arg & 7 or 8
        arg = arg & 0x87 | min(arg >> 3 & 15, 16 - n) << 3          # no pin beyond 15
    if op in (4, 5) and rng.random() < 0.5:
        arg &= 0x7F                                                 # NOBLOCK
    return word(op, arg, rng.choice([0, 0, 0, 0, 1, 2, rng.randrange(16)]))


@promise("U6", "U22", "U24", "U25", "U28", "U30", "U43", "U44", "U45", "U56", "U59", "U60", "U61", "U74", "U79")
async def test_random_traffic_with_the_line_unit(b):
    """Four engines with random programs in which RECV, SEND and CRCB are frequent, a line that brings whole packets,
    packets cut off, packets whose lines are both low or both high for a clock where they cross, and levels that
    change at any clock, both lines high among them, a host that writes LINEDIV and LINECFG to any value among
    its other frames, and now and then the two pads read back as the chip drives them: compared after every clock
    with spec_chip.py. "Every value of LINEDIV follows these rules and those of the two sections below, also INC 0,
    MOD 0 and a MOD below 4 times INC."
    All 256 words of each engine are written first, so nothing that is read is undefined, and the frame memory is
    left alone. SPEC_ONLY_ROUNDS and SPEC_ONLY_SEED make the run longer or another. In a dry run the second model
    is compared with itself, which shows nothing."""
    rounds, seed = int(os.environ.get("SPEC_ONLY_ROUNDS", "2")), int(os.environ.get("SPEC_ONLY_SEED", "1"))
    rng, twin, log = random.Random(seed + 4000), Chip(), []
    free = [k for k in range(16) if k not in (*HOST, DP, DM)]
    wire = dict(left=0, rest=[], low=0, quiet=40)                   # the line's driver: symbols still to come

    def burst():
        """What the line does next: [(symbol, clocks)]."""
        inc, mod = twin.linediv >> 8, twin.linediv & 255
        bit = mod / inc if inc and mod >= inc else rng.choice([4, 5, 8])
        pick = rng.random()
        if pick < 0.6:                                              # a packet, at the unit's speed or near it
            symbols = packet([rng.getrandbits(8) for _ in range(rng.choice([1, 1, 2, 3, 5]))],
                             zeros=rng.choice([7, 7, 3, 2, 12]), stuffed=rng.random() < 0.9,
                             end=rng.choice([2, 2, 1, 0]))[0]
            if rng.random() < 0.3:
                symbols = symbols[:rng.randrange(1, len(symbols))] + rng.choice([[], [SE0], [SE0, SE0, J]])
            slip = rng.choice([0, 0, 0, 0.02, -0.02, 0.2])
            marks = [round(k * bit * (1 + slip)) + rng.choice([0, 0, 0, 0, 1]) for k in range(len(symbols) + 1)]
            out = [(s, max(1, marks[k + 1] - marks[k])) for k, s in enumerate(symbols)]
            if rng.random() < 0.4:                                  # the lines do not cross in the same clock
                between, skewed = rng.choice([[SE0], [SE1], [SE0, SE1]]), out[:1]
                for (was, _), (s, clocks) in zip(out, out[1:]):
                    if {was, s} == {J, K} and clocks > 2 and rng.random() < 0.7:
                        skewed += [(rng.choice(between), 1), (s, clocks - 1)]
                    else:
                        skewed.append((s, clocks))
                out = skewed
            return out
        if pick < 0.85:                                             # levels of any length
            return [(rng.choice([J, K, K, SE0, SE1]), rng.randrange(1, 14)) for _ in range(rng.randrange(1, 30))]
        return [(J, rng.randrange(1, 400))]

    def drive():
        if wire["left"] == 0:
            if not wire["rest"]:
                if rng.random() < 0.2:
                    wire["low"] = rng.choice([twin.linecfg >> 1 & 1] * 4 + [0, 1])
                wire["rest"] = burst() + [(J, rng.choice([2, 20, 20, 60, 200]))]
            symbol, wire["left"] = wire["rest"].pop(0)
            dp, dm = pads(symbol, wire["low"])
            b.pin(DP, dp)
            b.pin(DM, dm)
        wire["left"] -= 1

    def compare():
        now = b.before[b.n]
        twin.clock(b.rst_n, now & 255, now >> 8)
        got, want = b.trace[b.n], twin.outputs()
        # the document does not say how soon MISO falls after CS rises
        if now >> CS & 1 and not b.before[b.n - 3] >> CS & 1:
            got, want = [(uo & 0x7F, uio, oe) for uo, uio, oe in (got, want)]
        if got != want:
            u = twin.line
            engines = [(e.pc, e.x, e.y, e.isr, e.osr, e.delay, e.count, e.clkdiv, e.run, e.stalled, e.bit, len(e.tx),
                        len(e.rx)) for e in twin.engines]
            raise AssertionError(f"seed {seed}, edge {b.n}: uo, uio, oe are {got}, the second model says {want}. "
                                 f"Last host commands: {log[-6:]}. The second model's unit: LINEDIV "
                                 f"{twin.linediv:04X}, LINECFG {twin.linecfg:04X}, phase {u.phase}, BYTE {u.byte:02X}, "
                                 f"WAITS {u.waits}, ENDED {u.ended}, HOLD {u.hold:02X}, HELD {u.held}, sending "
                                 f"{u.sending}, in a packet {u.packet}; its engines: {engines}")
        drive()
        for _ in range(2):
            if rng.random() < 0.05:
                b.pin(rng.choice(free), rng.getrandbits(1))

    async def host(cmd, eng, reg, data, **timing):
        log.append(f"{b.n}: cmd {cmd} engine {eng} reg {reg} data {data:04X} {timing or ''}")
        await b.send(cmd, eng, reg, data, check=False, **timing)

    await b.reset()                                                 # both start from here
    b.every = compare
    await b.reset()
    speeds = [0x0104, 0x0104, 0x0105, 0x0364, 0x0108, 0x0210, 0x0503]
    for turn in range(rounds):
        b.loop = rng.choice([0, 0, 3])
        for eng in range(4):
            await host(CFG, eng, CTRL, 0)
            await host(CFG, eng, PTR, rng.randrange(256))
            for _ in range(64 if turn else 256):
                await host(PROG, eng, 0, random_word(rng, eng, MIXES[turn % 3]))
            await host(CFG, eng, SHIFT, rng.choice([3, 3, rng.randrange(4)]))
            await host(CFG, eng, CTRL, RUN | CLR)
        await host(CFG2, 0, LINEDIV, rng.choice(speeds))
        await host(CFG2, 0, LINECFG, rng.choice([1, 1, 3]))
        for _ in range(500):
            eng = rng.choice([0, 0, 0, 1, 2, 3])
            timing = {}
            if rng.random() < 0.3:
                timing = dict(high=rng.randrange(4, 8), low=rng.randrange(4, 9), lead=rng.randrange(4, 7),
                              hold=rng.randrange(4, 7),
                              gap=rng.randrange(4, 30))
            pick = rng.random()
            if pick < 0.08:                                         # a speed that is used, or any value at all
                value = rng.choice(speeds + [rng.getrandbits(16), rng.getrandbits(8), rng.getrandbits(8) << 8,
                                             rng.randrange(1, 4) << 8 | rng.randrange(1, 12)])
                await host(CFG2, 0, LINEDIV, value, **timing)
            elif pick < 0.18:
                await host(CFG2, 0, LINECFG, rng.choice([1, 1, 1, 3, 3, 0, 2, rng.getrandbits(16)]), **timing)
            elif pick < 0.21:                                       # off for a moment
                await host(CFG2, 0, LINECFG, 0, **timing)
                await host(CFG2, 0, LINECFG, rng.choice([1, 3]), **timing)
            elif pick < 0.25:                                       # reserved registers, and the two of other engines
                await host(CFG2, rng.randrange(4), rng.randrange(1, 7), rng.getrandbits(16), **timing)
            elif pick < 0.30:
                await host(MEM, eng, 7, rng.getrandbits(16), **timing)       # a PC frame
            elif pick < 0.40:
                await host(HOST_PUSH, eng, 0, rng.getrandbits(8), **timing)
            elif pick < 0.46:
                await host(POP, eng, 0, 0, **timing)
            elif pick < 0.50:
                await host(STATUS, eng, 0, 0, **timing)
            elif pick < 0.62:
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN | CLR, RUN | CLR, RUN | CLR_OVF, rng.randrange(8)]),
                           **timing)
            elif pick < 0.70:                                       # a stop in the middle of whatever it does
                await host(CFG, eng, CTRL, 0, **timing)
                await b.clock(rng.randrange(40))
                await host(CFG, eng, CTRL, RUN, **timing)
            elif pick < 0.78:
                reg, bits = rng.choice([(START, 8), (SHIFT, 2), (SHIFT, 2), (JMPPIN, 4), (LINK, 3), (POLY, 16),
                                        (PTR, 8)])
                await host(CFG, eng, reg, rng.getrandbits(bits), **timing)
            elif pick < 0.81:
                await host(CFG2, eng, POLYH, rng.getrandbits(16), **timing)
            elif pick < 0.85:                                       # FALLBACK the way a host sets it: stop, write, go
                await host(CFG, 0, CTRL, 0, **timing)
                await host(CFG2, 0, FALLBACK, rng.choice([0, 1, 1, rng.getrandbits(16)]), **timing)
                await host(CFG, 0, CTRL, rng.choice([RUN, RUN, RUN | CLR]), **timing)
            elif pick < 0.90:                                       # another speed, by the document's first recipe
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, CLKDIV, rng.choice([0, 1, 1, 1, 2, 3, 4, 7, 19, rng.randrange(300)]), **timing)
                await host(CFG, eng, CTRL, RUN | CLR, **timing)
            elif pick < 0.96:                                       # a word under a stopped engine, maybe under a CRCB
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, PTR, rng.choice([twin.engines[eng].pc, rng.randrange(256)]), **timing)
                await host(PROG, eng, 0, rng.choice([random_word(rng, eng), CRCB(rng.getrandbits(1))]), **timing)
                await host(CFG, eng, CTRL, RUN, **timing)
            elif pick < 0.99:                                       # a frame of any command that is cut off
                await host(rng.choice([0, 1, 2, 3, 4, 6]), eng, 0, rng.getrandbits(16), clocks=rng.randrange(24),
                           **timing)
            else:
                await b.reset(rng.choice([1, 2]), 8)
    b.every = None
    b.loop = 0
