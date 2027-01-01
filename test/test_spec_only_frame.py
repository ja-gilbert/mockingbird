"""Chip tests of the frame memory, written from the specification alone and before any RTL for it existed.

Written by Claude in the night of 2026-12-30 to 31 from the section "Frame memory" as docs/isa-v1.md is to get it
(168 lines, and the diff that puts it into the page and changes lines 19 to 21 and one line of "The ID byte"). The
RTL of this change was not written yet. The session did not open the design note of the change, the brief, the pack
that comes with it, a scratch chip or any test of it; it had read the RTL of the chip up to the tag chip-v1 and
nothing of the Verilog since. Two sentences could be read in two ways (a byte written at the edge at which a read
ends; the clock at which a PC frame takes the PC): the section was changed before a test took a reading.
docs/promises.md, rows K8 to K65, lists the sentences.

The bench (spec_bench.py) and the second model (spec_chip.py) are those of test_spec_only_chip.py. The tests were
tried on the second model alone (python spec_dry_run.py): no chip had run them when they were frozen. A test that
fails on the RTL can be wrong itself; the sentence it quotes decides.

Everything goes through the pins. What the memory holds is seen in the replies of MEM frames and on the uio_out
bus, where an engine shows each byte that the memory feeds into its TX FIFO: the edge at which the bus changes says
at which edge the byte left the memory. No test reads a byte that it has not written.

Changed by Claude on 2027-01-01. The proofs of the frame memory found one sentence too strong, "Nothing is ever
written to a full memory", and the section now says "RECORD never writes to a full memory; a PUT can" and has a new
last point, "A write while a loop plays". test_full_empty_and_all_the_bytes quotes the sentence as it reads now;
none of its expectations changed, and none of any other test. test_a_write_while_a_loop_plays is new, for rows K66
to K72. It was written from the new point's text when the RTL of the memory existed: the session had not read that
RTL or the first model, and the thread that redid the proofs had told it that both do in this corner what the point
says. The second model already did, and was not changed.

Changed by Claude on 2027-01-01 once more. A review of the proofs found the last sentence of that point false: it
said that in no other case does the writing of a byte make WP equal to RP. There is one more, without REPEAT: a
byte that RECORD writes at the command edge of an RP write whose value is WP + 1. The point says so now.
test_a_write_while_a_loop_plays quotes the sentence that stays, and none of its expectations changed.
test_a_recorded_byte_at_the_edge_of_an_rp_write is new, for rows K73 and K74. It was written from the new
sentences after the thread that redid the proofs had told the session that the first model and the RTL do this;
the session had read neither. The second model already did, and was not changed.
"""

import os
import random

from spec_bench import *  # noqa: F403  the instructions, the frame driver and the names of the document
from spec_chip import BEGIN, END, FALLBACK, GET, MEM, MEM_PC, MEM_RP, MEM_WP, PEEK, PUT, ROUTE, Chip

VALID, FULL = 1, 2                         # MSTAT
REPEAT = 0x100                             # ROUTE
SHOWER = [PULL(), SHOW]                    # with LAST = 1: each byte of the TX FIFO on the bus, one in two ticks
MARK = 0xEE                                # a byte from the host that the shower shows between two streams


def record(eng):
    """ROUTE with RECORD on: 2 EN, 1:0 SRC."""
    return 4 | eng


def feed(eng):
    """ROUTE with FEED on: 6 EN, 5:4 DST."""
    return 0x40 | eng << 4


def pattern(k):
    """Byte number k of what filler() pushes."""
    return 127 - k % 128


def filler(m):
    """A program that pushes 128 * m bytes, 127 down to 0 again and again, and then jumps to itself."""
    return [*byte(Y, m - 1), SET(X, 127), MOV(ISR, X), PUSH(), JMP(3, X_DEC), JMP(2, Y_DEC), JMP(7)]


def shows(b, first, last):
    """[(edge, byte)]: the edges from first to last after which the bus is another byte than before."""
    return [(e, b.bus(e)) for e in range(first, last + 1) if b.bus(e) != b.bus(e - 1)]


async def mem(b, reg, data=0, eng=None, **timing):
    """One MEM frame. eng is anything unless it is given: "eng is used by the PC frame only"."""
    r = await b.send(MEM, b.rng.randrange(4) if eng is None else eng, reg, data, check=False, **timing)
    expect(r.id, 0x6D, "the ID in the reply of a MEM frame")
    r.value = r.status << 8 | r.head
    return r


async def ptr(b, reg):
    """WP or RP, read with data[15] = 0 and anything in the other bits."""
    return (await mem(b, reg, b.rng.getrandbits(15))).value


async def state(b, route=0):
    """MSTAT and the head byte, from a ROUTE frame that writes the value ROUTE has."""
    r = await mem(b, ROUTE, route)
    return r.status, r.head


async def take(b):
    """A GET frame with anything in its data. Returns MSTAT and the head byte of its reply."""
    r = await mem(b, GET, b.rng.getrandbits(16))
    return r.status, r.head


async def until_command(b, edge):
    """Wait until a frame that is sent now has its command edge at that edge."""
    start = edge - (b.next_frame().edge - b.n)
    assert start >= b.n, f"too late for a command at edge {edge}"
    await b.until(start)


async def until_latch(b, edge):
    """Wait until the reply of a frame that is sent now shows the chip as it stands after that edge."""
    start = edge - (b.next_frame().taken - b.n)
    assert start >= b.n, f"too late for a reply taken at edge {edge}"
    await b.until(start)


async def fill(b, eng, m):
    """128 * m bytes of pattern() into the memory through RECORD, which is left on. The engine is left halted."""
    await mem(b, ROUTE, record(eng))
    t = await b.run(eng, filler(m))
    await b.until(t + 390 * m + 20)


async def place(b, eng, words):
    """Write these words of a stopped engine, each at its address."""
    for at, w in words.items():
        await b.cfg(eng, PTR, at)
        await b.send(PROG, eng, 0, w)


# ================================================================================================ through the host


@promise("K8", "K9", "K13", "K15", "K16", "K25", "K26", "K27", "K29", "K30", "K32", "K33", "K34", "K35", "K41", "K58",
         "K62", "K63", "D6", "D7", "C8")
async def test_put_and_get_through_the_host(b):
    """isa-v1, Frame memory: "It is a queue of bytes with a write pointer and a read pointer."; "The memory is empty
    when RP = WP."; "A byte is written at WP, and WP + 1 follows at the same edge."; "MSTAT is a byte: bit 0 VALID,
    bit 1 FULL, bits 7:2 zero."; "The head byte of a reply reads 0 whenever VALID is 0"; "a PUT is carried out only if
    FULL was 0 in its reply, a GET only if VALID was 1"; "VALID = 1 in the reply of a GET frame means the head byte of
    the reply is exactly the byte that was taken"; "With `data[15]` = 1 the reply is still the pointer as it was at
    the latch."; "an RP read while a byte is in the head is the address of that byte"; "PUT ignores `data[15:8]`.";
    "The ID byte stays 0x6D."

    No engine runs. Twenty bytes go in and come out, with anything in the fields that a frame does not use; then the
    host moves the pointers inside what it has written."""
    values = [b.rng.randrange(1, 256) for _ in range(20)]
    expect(await take(b), (0, 0), "a GET from the memory after reset: refused, and the head byte reads 0")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (0, 0), "WP and RP after reset")
    for k, v in enumerate(values):
        r = await mem(b, PUT, b.rng.getrandbits(8) << 8 | v)
        # the next reply is taken long after the first byte has come into the head
        expect((r.status, r.head), (VALID, values[0]) if k else (0, 0), f"the reply of PUT number {k}")
    r = await mem(b, MEM_PC, 0xFFFF, eng=2)                         # "the accept flags of its latch are not used"
    expect((r.status, r.head), (TX_EMPTY, 0), "a PC frame while a byte is in the head")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (20, 0), "WP and RP behind 20 bytes")
    for k, v in enumerate(values):
        expect(await ptr(b, MEM_RP), k, f"RP while byte {k} is in the head")
        expect(await take(b), (VALID, v), f"GET number {k}")
    expect(await take(b), (0, 0), "a GET from the empty memory")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (20, 20), "WP and RP of the empty memory")
    r = await mem(b, MEM_RP, 0x8000 | 0x6000 | 5)                   # data[14:13] are ignored
    expect(r.value, 20, "the reply of a write to RP: RP as it was")
    expect(await ptr(b, MEM_RP), 5, "RP after the write")
    expect(await state(b), (VALID, values[5]), "the head behind the new RP")
    r = await mem(b, MEM_WP, 0x8000 | 0x2000 | 12)
    expect(r.value, 20, "the reply of a write to WP: WP as it was")
    expect(await ptr(b, MEM_WP), 12, "WP after the write")
    expect([await take(b) for _ in range(8)], [*((VALID, v) for v in values[5:12]), (0, 0)],
           "the bytes from RP up to WP - 1, then a GET that is refused")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (12, 12), "WP and RP at the end")
    for v in (0x5A, 0xA5):                                          # a byte in and out again, at address 12 and 13
        r = await mem(b, PUT, v)
        expect((r.status, r.head), (0, 0), "the reply of a PUT to the empty memory")
        expect(await take(b), (VALID, v), "the GET behind it")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (14, 14), "WP and RP after two more bytes")


@promise("K42", "K43", "K22", "K31")
async def test_a_frame_that_is_cut_off_and_the_other_commands(b):
    """isa-v1: "A frame cut off before its 24th bit does nothing, and from its 8th bit on it has returned its reply,
    like every frame."; "No other host command changes the memory, its pointers, BEGIN, END or ROUTE."; "The first
    byte is the ID as always."

    Eight bytes, a loop from 2 to 4 and RP at 1. MEM frames of every reg with 0 to 23 clocks would change all of
    that; their replies are compared bit for bit as far as they come. Then frames of every other command with the
    same fields. The bytes that leave afterwards show that the pointers, BEGIN, END and ROUTE are as they were."""
    values = [0x11 * k for k in range(1, 9)]
    for v in values:
        await mem(b, PUT, v)
    await mem(b, BEGIN, 2)
    await mem(b, END, 4)
    await mem(b, ROUTE, REPEAT)
    await mem(b, MEM_RP, 0x8000 | 1)
    replies = {PUT: VALID << 8 | values[1], GET: VALID << 8 | values[1], MEM_WP: 8, MEM_RP: 1,
               BEGIN: VALID << 8 | values[1], END: VALID << 8 | values[1], ROUTE: VALID << 8 | values[1],
               MEM_PC: TX_EMPTY << 8}                               # engine 3 after reset: stopped at word 0
    for clocks in range(24):
        for reg, data in ((PUT, 0xFFFF), (GET, 0), (MEM_WP, 0xFFFF), (MEM_RP, 0x8006), (BEGIN, 0), (END, 7),
                          (ROUTE, record(1) | feed(2)), (MEM_PC, 0xFFFF)):
            r = await b.frame(MEM << 21 | 3 << 19 | reg << 16 | data, clocks=clocks, check=False)
            whole = 0x6D << 16 | replies[reg]
            expect(r.bits, [whole >> 23 - k & 1 for k in range(clocks)], f"the reply of {clocks} clocks of reg {reg}")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (8, 1), "WP and RP after the frames that were cut off")
    expect([await take(b) for _ in range(8)], [(VALID, values[k]) for k in (1, 2, 3, 4, 2, 3, 4, 2)],
           "the bytes that leave: the loop from 2 to 4, FEED and RECORD off")
    for cmd in (STATUS, HOST_PUSH, POP, CFG2):
        for reg in range(8):
            await b.send(cmd, 1, reg, 0x9FF8)
    for reg in (CLKDIV, CTRL, START, SHIFT, JMPPIN, LINK, POLY):    # bits 2:0 are 0: no RUN, no CLR, no link
        await b.cfg(1, reg, 0x9FF8)
    for cmd in (PROG, PEEK):                                        # eight words written, and read back
        await b.cfg(1, PTR, 0)
        for reg in range(8):
            await b.send(cmd, 1, reg, 0x9FF8, check=False)
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (8, 3), "WP and RP after frames of every other command")
    expect([await take(b) for _ in range(5)], [(VALID, values[k]) for k in (3, 4, 2, 3, 4)],
           "the bytes that leave after them")


# ============================================================================================= to the clock, going out


@promise("K19", "K17", "K45", "K46", "K52", "K10")
async def test_a_byte_needs_three_edges(b):
    """isa-v1: "A byte written to an empty memory at edge t is read at t + 1, is in the head at t + 2 and can be taken
    at t + 3 at the earliest."; "While FEED EN = 1, at every clock edge: if the head holds a byte and the TX FIFO of
    engine DST is not full, the head byte is taken and goes into that TX FIFO."; "a byte fed at one edge can be pulled
    at the next"; "while FEED is on, VALID reads 0".

    An engine waits in a PULL at every clock and shows what it gets one tick later. A PUT whose command edge is c is
    written at c, read at c + 1, in the head at c + 2, fed at c + 3, pulled at c + 4 and on the bus after c + 5."""
    await b.run(2, SHOWER, start=LAST(1))
    await mem(b, ROUTE, feed(2))
    for k in range(8):
        v = 0x30 + 9 * k
        await b.clock(b.rng.randrange(3))
        since = b.n
        r = await mem(b, PUT, v)
        expect((r.status, r.head), (0, 0), "the reply of a PUT while FEED is on: FULL 0, VALID 0, head byte 0")
        await b.clock(6)
        expect(shows(b, since, b.n), [(r.edge + 5, v)], f"the bus behind PUT number {k}, command edge {r.edge}")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (8, 8), "WP and RP")


@promise("K20", "K65", "K16", "K39", "K45", "K10")
async def test_the_memory_gives_a_byte_every_third_clock(b):
    """isa-v1: "After a byte is taken at edge t, the next one can be taken at t + 3 at the earliest"; "The memory
    gives a byte every third clock and takes one every clock. A program that pulls faster than that stalls or, with
    NOBLOCK, gets X."; "BEGIN, END and ROUTE are written at any time and take effect at the command edge."

    Twelve bytes wait in the memory, the first in the head. FEED comes on at command edge c: the bytes are taken at
    c + 1, c + 4, c + 7 and so on. An engine that pulls in every second tick shows them every third clock. Then the
    same with PULL NOBLOCK: a pull that finds nothing shows X, 0x55, in the place of a byte."""
    values = [0x21 + 7 * k for k in range(12)]
    for v in values:
        await mem(b, PUT, v)
    await b.run(2, SHOWER, start=LAST(1))
    since = b.n
    c = (await mem(b, ROUTE, feed(2))).edge
    await b.until(c + 3 * len(values) + 8)
    expect(shows(b, since, b.n), [(c + 3 + 3 * k, v) for k, v in enumerate(values)],
           f"the bus behind FEED, which came on at edge {c}")
    await mem(b, ROUTE, 0)
    # CLR starts it at word 2: X = 0x55, then PULL NOBLOCK and SHOW in turn by LAST = 1
    await b.load(2, [PULL_NOBLOCK(), SHOW, SET(X, 0x55), JMP(0)], start=LAST(1, 2))
    t = await b.go(2)
    for parity in range(2):
        for v in values[:9]:
            await mem(b, PUT, v)
        await b.clock(parity)
        c = (await mem(b, ROUTE, feed(2))).edge
        await b.until(c + 40)
        fed, pulled, want, got = [c + 1 + 3 * k for k in range(9)], 0, [], []
        for q in range(c + (t - c) % 2, c + 36, 2):                 # the edges of its pulls: t + 2, t + 4, ...
            if pulled < 9 and fed[pulled] < q:                      # fed at an edge before this one
                want.append((q + 1, values[pulled]))
                pulled += 1
            else:
                want.append((q + 1, 0x55))
            got.append((q + 1, b.bus(q + 1)))
        expect(got, want, f"the bus after each SHOW behind FEED at edge {c}, with pulls at "
                          f"{'odd' if (t - c) % 2 else 'even'} edges after it")
        await mem(b, ROUTE, 0)


# ============================================================================================== to the clock, coming in


@promise("K44", "K18", "K20", "K46", "K47", "K55", "K39")
async def test_record_takes_a_byte_every_clock_and_a_write_goes_first(b):
    """isa-v1: "While RECORD EN = 1, at every clock edge: if the RX FIFO of engine SRC is not empty and the memory is
    not full, one byte moves from the head of that RX FIFO into the memory."; "The macro has one port, which is why a
    write goes first."; "one edge later for each edge from t + 1 on at which a byte is written before the macro has
    read"; "RUN plays no part."; "it reads WP before and after".

    An engine leaves n bytes in its RX FIFO, n from 1 to 16; for some n it is stopped afterwards. RECORD and FEED
    come on together at command edge c. The n bytes are written at c + 1 to c + n; only then the macro reads, at
    c + n + 1; the first byte is in the head at c + n + 2, fed at c + n + 3 and on the bus after c + n + 5, the others
    every third clock behind it."""
    a, shower, written = 1, 2, 0
    await b.run(shower, SHOWER, start=LAST(1))
    await b.load(a, halted([SET(X, 0), MOV(ISR, X), PUSH(), JMP(1, X_DEC)]))
    for n in range(1, 17):
        flip = 255 if n % 2 else 0                                  # no stream begins with the last one's last byte
        await b.ctrl(a, 0)
        await place(b, a, {0: SET(X, n - 1), 1: MOV(ISR, X, INVERT if flip else COPY)})
        await b.go(a)
        await b.clock(3 * n + 8)
        if n % 3 == 0:
            await b.ctrl(a, 0)
        expect(await ptr(b, MEM_WP), written, f"WP before the {n} bytes")
        since = b.n
        c = (await mem(b, ROUTE, record(a) | feed(shower))).edge
        await b.until(c + 4 * n + 9)
        expect(shows(b, since, b.n), [(c + n + 5 + 3 * k, n - 1 - k ^ flip) for k in range(n)],
               f"the bus behind {n} bytes that were recorded from edge {c + 1} on")
        await mem(b, ROUTE, 0)
        written += n
        expect(await ptr(b, MEM_WP), written, f"WP after the {n} bytes")


@promise("K21", "K17", "K46", "K44", "K10")
async def test_a_byte_written_at_the_edge_after_the_read_costs_nothing(b):
    """isa-v1: "A byte that is written at the edge after the read, or later, costs nothing."; "At the next edge that
    byte is in the head, and it stays there until it is taken."; "a byte an engine pushes at one edge is recorded at
    the next".

    An engine pushes two bytes g ticks apart, at edges e and e + g, into the empty memory; RECORD and FEED are on.
    The first is written at e + 1. With g = 1 the second is written at e + 2, so the macro reads at e + 3 and the
    first byte is on the bus after e + 7. With g = 2 the second is written at e + 3, the edge after the read: the
    first byte is in the head at e + 3 all the same and on the bus after e + 6. The second byte follows by the same
    rules: the table has the edges for each g."""
    a, shower = 1, 2
    await b.run(shower, SHOWER, start=LAST(1))
    await mem(b, ROUTE, record(a) | feed(shower))
    for g, (first, second) in {1: (7, 10), 2: (6, 9), 3: (6, 9), 4: (6, 10), 5: (6, 11), 6: (6, 12)}.items():
        v1, v2 = 0x10 + g, 0x60 + g if g > 1 else 0
        if g == 1:
            words = [SET(X, v1), NOP, MOV(ISR, X), PUSH(), PUSH()]  # the second PUSH finds ISR at 0
        else:
            words = [SET(X, v1), SET(Y, v2), MOV(ISR, X), PUSH(), *[NOP] * (g - 2), MOV(ISR, Y), PUSH()]
        e = await b.run(a, halted(words)) + 3
        await b.until(e + 18)
        expect(shows(b, e, b.n), [(e + first, v1), (e + second, v2)],
               f"the bus behind two bytes pushed at edges {e} and {e + g}")


@promise("K47", "K10", "K44", "K45", "K50")
async def test_record_and_feed_on_the_same_engine(b):
    """isa-v1: "SRC and DST may be the same engine."; "No instruction is new and src/engine.v does not change: a
    program uses PULL and PUSH as before."

    One engine pushes 4, 3, 2, 1, 0 at every third tick and then pulls and shows what its own TX FIFO holds. Each
    byte is written one edge after its push and fed three edges after that."""
    await mem(b, ROUTE, record(3) | feed(3))
    t = await b.run(3, [SET(X, 4), MOV(ISR, X), PUSH(), JMP(1, X_DEC), PULL(), SHOW, JMP(4)])
    await b.until(t + 36)
    expect(shows(b, t, b.n), [(t + 17, 4), (t + 20, 3), (t + 23, 2), (t + 26, 1), (t + 29, 0)], "the bus")
    r = await b.send(STATUS, 3)
    expect((r.status, r.head), (TX_FULL | RUNNING | STALLED | TX_EMPTY, 0), "its status: TX_FULL reads 1, and it waits")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (5, 5), "WP and RP")


# ======================================================================================================= the pointers


@promise("K36", "K34", "K35", "K47", "K45")
async def test_a_pointer_write_empties_the_head(b):
    """isa-v1: "A write to WP or RP empties the head and drops a read that is under way, at the command edge, whatever
    the value."; "so it is in the head two edges after the command edge if nothing is written at the first of them";
    "The reply is the 13 bits of the register"; "RUN plays no part."

    256 bytes are recorded. FEED fills the TX FIFO of a stopped engine with 16 of them and the 17th waits in the
    head, at RP = 16. RP is written with 200: the engine, once started, shows bytes 0 to 15 and then byte 200.

    Then the bytes go out to the running engine every third clock, and a pointer is written at command edge c,
    which lies at each of the three places between two bytes: on the edge of a take, one after it, two after it.
    Whatever was in the head or on its way is dropped, the byte at RP is in the head at c + 2, is taken at c + 3
    and is on the bus after c + 5. For RP = 200 that is byte 200; for WP, written with the value it has, it is the
    byte that was next anyway, late by 0, 1 or 2 clocks. No byte is lost and none comes twice."""
    a, shower = 1, 2
    await fill(b, a, 2)
    expect(await ptr(b, MEM_WP), 256, "WP behind 256 recorded bytes")
    await b.load(shower, SHOWER, start=LAST(1))
    await mem(b, ROUTE, feed(shower))
    expect(await ptr(b, MEM_RP), 16, "RP when 16 bytes have gone into the TX FIFO: the address of the 17th")
    expect(await take(b), (0, 0), "a GET while FEED is on")
    r = await mem(b, MEM_RP, 0x8000 | 200)
    expect(r.value, 16, "the reply of the write to RP")
    t = (await b.ctrl(shower, RUN)).edge + 1                        # RUN alone: CLR would empty its TX FIFO
    await b.until(t + 60)
    expect(shows(b, t, t + 55), [(t + 1 + 2 * m, pattern(k)) for m, k in enumerate([*range(16), *range(200, 212)])],
           "the bus: the 16 bytes of the TX FIFO, then the bytes from the new RP on")
    for reg in (MEM_RP, MEM_WP):
        for pad in range(3):
            await mem(b, ROUTE, 0)
            await mem(b, MEM_RP, 0x8000)
            await b.push(shower, MARK)
            since = b.n
            c0 = (await mem(b, ROUTE, feed(shower))).edge           # the bytes are taken at c0 + 1 + 3k
            await b.clock(pad)
            ahead = b.next_frame()
            c, k0 = ahead.edge, (ahead.edge - c0 - 1) // 3          # byte k0 is the last one taken at c or before
            r = await mem(b, reg, 0x8000 | (200 if reg == MEM_RP else 256))
            expect(r.value, (ahead.taken - c0 - 1) // 3 + 1 if reg == MEM_RP else 256,
                   f"the reply of the write to reg {reg}: the pointer after edge {ahead.taken}")
            await b.until(c + 24)
            nxt = 200 if reg == MEM_RP else k0 + 1
            expect(shows(b, since, c + 20),
                   [*((c0 + 3 + 3 * k, pattern(k)) for k in range(k0 + 1)),
                    *((c + 5 + 3 * j, pattern(nxt + j)) for j in range(6))],
                   f"the bus around a write to reg {reg} at edge {c}, {(c - c0 - 1) % 3} edges after a take")


@promise("K37", "K38", "K12", "K35")
async def test_a_pointer_write_wins(b):
    """isa-v1: "If a byte is written at the command edge of a WP write, the byte goes to the old WP and WP is the
    host's value. If a byte is taken at the command edge of an RP write, the byte is taken and RP is the host's
    value."

    An engine with a tick every 40 clocks pushes 5, 4, 3, 2, 1, 0; RECORD writes each one edge after its push. WP is
    written with 100 at the edge at which 3 is written, and one edge sooner. At that edge: 3 is at address 2, the
    old WP, and 2, 1, 0 are at 100 to 102. One edge sooner: 3, 2, 1, 0 are at 100 to 103.

    Then 40 bytes, FEED into the full TX FIFO of an engine that pulls every 80 clocks: one edge after each pull the
    head byte is taken. RP is written with 30 one edge before the take of byte 19, at that take and one edge after
    it. One edge before, byte 19 is dropped from the head and never arrives; at the take and after it, it arrives
    and byte 30 follows it."""
    a, shower = 1, 2
    for off in (-1, 0):
        await b.reset()
        await b.load(a, halted([SET(X, 5), MOV(ISR, X), PUSH(), JMP(1, X_DEC)]), clkdiv=40)
        await mem(b, ROUTE, record(a))
        t = await b.go(a, 40)
        await until_command(b, t + 40 * 8 + 1 + off)                # the PUSH of 3 is the 9th tick
        r = await mem(b, MEM_WP, 0x8000 | 100)
        expect(r.value, 1, "WP in the reply of the write: one byte was recorded before its latch")
        await b.until(t + 40 * 17 + 10)
        await mem(b, ROUTE, 0)
        expect(await ptr(b, MEM_WP), 103 - off, f"WP in the end, written {-off} edges before a byte was recorded")
        if off == 0:
            await mem(b, MEM_WP, 0x8000 | 3)
            expect([await take(b) for _ in range(3)], [(VALID, 5), (VALID, 4), (VALID, 3)], "addresses 0 to 2")
        await mem(b, MEM_RP, 0x8000 | 100)
        await mem(b, MEM_WP, 0x8000 | 103 - off)
        want = [(VALID, 3), (VALID, 2), (VALID, 1), (VALID, 0)] if off else [(VALID, 2), (VALID, 1), (VALID, 0), (0, 0)]
        expect([await take(b) for _ in range(4)], want, "addresses from 100 on, and no byte more")
    values = [0x40 + k for k in range(40)]
    await b.reset()
    for v in values:
        await mem(b, PUT, v)
    for off in (-1, 0, 1):
        await b.reset()
        await mem(b, MEM_WP, 0x8000 | 40)                           # "the bytes are not reset"
        await b.load(shower, SHOWER, clkdiv=40, start=LAST(1))
        await mem(b, ROUTE, feed(shower))                           # 16 bytes into its TX FIFO, byte 16 in the head
        t = (await b.ctrl(shower, RUN)).edge + 40                   # its pulls: t, t + 80, ...; a take one edge later
        await until_command(b, t + 80 * 3 + 1 + off)                # byte 19 is taken at t + 241
        await mem(b, MEM_RP, 0x8000 | 30)
        await b.until(t + 80 * 26)
        arrive = [*range(19 if off < 0 else 20), *range(30, 40)][:26]
        expect(shows(b, t, b.n), [(t + 40 + 80 * m, values[k]) for m, k in enumerate(arrive)],
               f"the bus: RP written {off} edges after the take of byte 19")


@promise("K22", "K23", "K24", "K28", "K40", "K16")
async def test_repeat(b):
    """isa-v1: "With REPEAT = 1, the byte at END is followed by the byte at BEGIN, so the bytes from BEGIN to END
    leave again and again."; "RP = WP still means empty: for a loop that never ends, WP lies outside it."; "The rule
    looks only at the address of the byte that is taken, so an RP outside the loop runs on by + 1 until it comes to
    END."; "`data[15:13]` of BEGIN and END and the bits of ROUTE that the table does not name are ignored."

    256 recorded bytes, WP = 256. Bytes go out to an engine that shows them, one every third clock from the edge
    after FEED comes on. RP in front of a loop from 10 to 14; the same without REPEAT; BEGIN behind END; a loop
    whose END is the last byte in front of WP. Then through the host: a loop that holds WP ends there, and a loop
    of one byte gives that byte again and again."""
    a, shower = 1, 2
    await fill(b, a, 2)
    await b.run(shower, SHOWER, start=LAST(1))
    for rp, begin, end, repeat in ((5, 10, 14, 1), (12, 10, 14, 0), (12, 20, 14, 1), (250, 3, 255, 1), (20, 10, 14, 1)):
        await mem(b, ROUTE, 0)
        await mem(b, BEGIN, b.rng.randrange(8) << 13 | begin)
        await mem(b, END, b.rng.randrange(8) << 13 | end)
        await mem(b, MEM_RP, 0x8000 | rp)
        await b.push(shower, MARK)
        since = b.n
        c0 = (await mem(b, ROUTE, feed(shower) | repeat << 8 | 0xFE88)).edge       # every bit without a name is set
        await b.until(c0 + 3 * 30 + 6)
        at, leave = rp, []
        for _ in range(30):
            leave.append(at)
            at = begin if repeat and at == end else at + 1
        expect(shows(b, since, c0 + 3 * 30), [(c0 + 3 + 3 * k, pattern(at)) for k, at in enumerate(leave)],
               f"the bus: RP = {rp}, BEGIN = {begin}, END = {end}, REPEAT = {repeat}")
    await mem(b, ROUTE, REPEAT | 0xFE88)                            # no EN among them: FEED and RECORD are off
    await mem(b, MEM_RP, 0x8000 | 11)                               # BEGIN = 10 and END = 14 still
    await mem(b, MEM_WP, 0x8000 | 13)
    expect([await take(b) for _ in range(3)], [(VALID, pattern(11)), (VALID, pattern(12)), (0, 0)],
           "a loop from 10 to 14 with WP = 13 in it: empty at RP = WP")
    expect(await ptr(b, MEM_RP), 13, "RP there")
    await mem(b, MEM_WP, 0x8000 | 256)
    await mem(b, BEGIN, 7)
    await mem(b, END, 7)
    await mem(b, MEM_RP, 0x8000 | 7)
    expect([await take(b) for _ in range(4)], [(VALID, pattern(7))] * 4, "a loop of one byte")
    expect(await ptr(b, MEM_RP), 7, "RP in a loop of one byte")


@promise("K39", "K16", "K22")
async def test_what_is_decided_at_the_command_edge_uses_the_old_value(b):
    """isa-v1: "BEGIN, END and ROUTE are written at any time and take effect at the command edge. What is decided at
    that edge still uses the old value."

    A loop from 10 to 14 goes out every third clock. The command edge c of a write is the edge at which byte 14,
    the one at END, is taken. END written with 12 there: RP still goes to BEGIN, and the loop is 10 to 12 from then
    on; written one edge sooner, byte 14 is no longer the last and RP runs on to 15. BEGIN written with 12 there:
    RP goes to the old BEGIN, 10, once more. REPEAT taken away there: RP goes to BEGIN once more and then runs on.
    FEED taken away there: byte 14 is still taken and arrives, and nothing after it."""
    a, shower = 1, 2
    await fill(b, a, 2)
    await b.run(shower, SHOWER, start=LAST(1))
    on = feed(shower) | REPEAT
    for what, reg, data, off, after in (
            ("END = 12 at the take of byte 14", END, 12, 0, [10, 11, 12, 10, 11, 12, 10, 11]),
            ("END = 12 one edge before the take of byte 14", END, 12, -1, [15, 16, 17, 18, 19, 20, 21, 22]),
            ("BEGIN = 12 at the take of byte 14", BEGIN, 12, 0, [10, 11, 12, 13, 14, 12, 13, 14]),
            ("REPEAT off at the take of byte 14", ROUTE, feed(shower), 0, [10, 11, 12, 13, 14, 15, 16, 17]),
            ("FEED off at the take of byte 14", ROUTE, REPEAT, 0, [])):
        await mem(b, ROUTE, 0)
        await mem(b, BEGIN, 10)
        await mem(b, END, 14)
        await mem(b, MEM_RP, 0x8000 | 10)
        await b.push(shower, MARK)
        since = b.n
        c0 = (await mem(b, ROUTE, on)).edge
        k0 = 69                                                     # take number 69 is the 14th take of byte 14
        c = c0 + 1 + 3 * k0
        await until_command(b, c + off)
        await mem(b, reg, data)
        await b.until(c + 30)
        expect(shows(b, since, c + 2 + 3 * 8),
               [*((c0 + 3 + 3 * k, pattern(10 + k % 5)) for k in range(k0 + 1)),
                *((c + 2 + 3 * (j + 1), pattern(at)) for j, at in enumerate(after))], f"the bus: {what}")


# ================================================================================================== full, empty, reset


@promise("K11", "K13", "K14", "K15", "K32", "K33", "K8", "K55", "K50", "K29", "K28", "K22", "D6")
async def test_full_empty_and_all_the_bytes(b):
    """isa-v1: "The bytes have the addresses 0 to 8191, and WP + 1 and RP + 1 go from 8191 to 0."; "It is full when
    WP + 1 = RP, so it holds 8,191 bytes at a time."; "RECORD never writes to a full memory; a PUT can"; "So
    FULL = 0 in the reply of a PUT frame means that byte was written"; "Every pair of pointers is a legal state:
    the memory holds the bytes from RP up to WP - 1."

    An engine pushes 8,192 bytes. RECORD takes 8,191 and the last one stays in the RX FIFO. A PUT is refused; a GET
    makes room for one PUT, which is written at address 8191 and takes WP to 0. Then every byte goes out to an
    engine that shows it, 8,191 in the order they came in, and RP is 0 as well. Last, RP = 8000 and WP = 100: the
    292 bytes from 8000 through 8191 and 0 to 99 leave. And a loop from 8100 to 8104."""
    a, shower = 1, 2
    await fill(b, a, 64)
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (8191, 0), "WP and RP of the full memory")
    r = await b.send(STATUS, a)
    expect((r.status, r.head), (RUNNING | TX_EMPTY, 0), "the engine's status while RECORD names it: RX_VALID reads 0")
    expect(await state(b), (VALID | FULL, 127), "MSTAT and the head byte with RECORD off")
    r = await b.send(STATUS, a)
    expect((r.status, r.head), (RX_VALID | RUNNING | TX_EMPTY, 0), "its status now: byte 8192 is still in its RX FIFO")
    r = await mem(b, PUT, 0xAB)
    expect((r.status, r.head), (VALID | FULL, 127), "the reply of a PUT to the full memory")
    expect(await ptr(b, MEM_WP), 8191, "WP after the PUT that was refused")
    expect(await take(b), (VALID | FULL, 127), "a GET")
    expect(await ptr(b, MEM_RP), 1, "RP after it")
    r = await mem(b, PUT, 0xAB)
    expect((r.status, r.head), (VALID, 126), "the reply of a PUT when there is room for one byte")
    expect(await ptr(b, MEM_WP), 0, "WP after a byte was written at 8191")
    r = await mem(b, PUT, 0xCD)
    expect((r.status, r.head), (VALID | FULL, 126), "the reply of one PUT more")
    expect(await ptr(b, MEM_WP), 0, "WP after it")
    await b.run(shower, SHOWER, start=LAST(1))
    await b.push(shower, MARK)
    since = b.n
    c0 = (await mem(b, ROUTE, feed(shower))).edge
    await b.until(c0 + 3 * 8191 + 8)
    expect(shows(b, since, b.n), [(c0 + 3 + 3 * k, v) for k, v in enumerate([*map(pattern, range(1, 8191)), 0xAB])],
           "the bus: bytes 1 to 8191")
    await mem(b, ROUTE, 0)
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (0, 0), "WP and RP of the empty memory")
    expect(await take(b), (0, 0), "a GET from it")
    await mem(b, MEM_RP, 0x8000 | 8000)
    await mem(b, MEM_WP, 0x8000 | 100)
    await b.push(shower, MARK)
    since = b.n
    c0 = (await mem(b, ROUTE, feed(shower))).edge
    await b.until(c0 + 3 * 292 + 30)
    held = [*map(pattern, range(8000, 8191)), 0xAB, *map(pattern, range(100))]
    expect(shows(b, since, b.n), [(c0 + 3 + 3 * k, v) for k, v in enumerate(held)],
           "the bus: bytes 8000 to 8191, 0 to 99")
    await mem(b, ROUTE, 0)
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (100, 100), "WP and RP in the end")
    await mem(b, BEGIN, 0xE000 | 8100)                              # a loop high in the memory: all 13 bits count
    await mem(b, END, 8104)
    await mem(b, MEM_RP, 0x8000 | 8102)
    await b.push(shower, MARK)
    since = b.n
    c0 = (await mem(b, ROUTE, feed(shower) | REPEAT)).edge
    await b.until(c0 + 3 * 12 + 6)
    expect(shows(b, since, c0 + 3 * 12),
           [(c0 + 3 + 3 * k, pattern(8100 + (k + 2) % 5)) for k in range(12)], "the bus: a loop from 8100 to 8104")


@promise("K12", "K60", "K63", "K28")
async def test_reset_leaves_the_bytes(b):
    """isa-v1: "Like the program memory, the bytes are not reset"; "Reset makes WP, RP, BEGIN, END and ROUTE 0 and
    empties the head; a read that is under way is dropped. The bytes are not reset."; "A host that has to know whether
    the memory is there writes RP with 0x8000 + n and reads it back".

    Eight bytes, a loop from 2 to 4, RECORD on and byte 3 in the head. After a reset the pointers are 0 and FULL
    reads 0. With WP at 8 again the bytes come from address 0 on and run through 4 without a loop. With REPEAT on
    again, the loop is the one byte at address 0: BEGIN and END are 0."""
    values = [0x91 + 13 * k for k in range(8)]
    for v in values:
        await mem(b, PUT, v)
    await mem(b, BEGIN, 2)
    await mem(b, END, 4)
    await mem(b, MEM_RP, 0x8000 | 3)
    expect(await state(b, REPEAT | record(1)), (VALID, values[3]), "the head before the reset")
    expect(await take(b), (VALID | FULL, values[3]), "RECORD is on: FULL reads 1")
    await b.reset()
    expect(await take(b), (0, 0), "a GET after the reset: nothing in the head, RECORD off")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (0, 0), "WP and RP after the reset")
    await mem(b, MEM_WP, 0x8000 | 8)
    expect([await take(b) for _ in range(6)], [(VALID, v) for v in values[:6]], "the bytes from address 0 on, no loop")
    await mem(b, ROUTE, REPEAT)
    await mem(b, MEM_RP, 0x8000)
    expect([await take(b) for _ in range(3)], [(VALID, values[0])] * 3,
           "a loop with BEGIN and END as the reset left them")
    r = await mem(b, MEM_RP, 0x8000 + 6)
    expect((r.value, await ptr(b, MEM_RP)), (0, 6), "RP written with 0x8000 + 6: the reply, and RP read back")


@promise("K61", "K15", "K44")
async def test_a_byte_written_at_the_first_reset_edge(b):
    """isa-v1: "A byte that is written at the first edge with rst_n low, by a PUT or from an RX FIFO, is still written
    at the old WP, as a PROG word is".

    Addresses 0 to 3 hold four bytes and WP is 3. A PUT whose command edge is the one edge with rst_n low writes
    its byte at address 3; with the reset one edge sooner the frame is lost, and one edge later the byte was
    written before it. Then a byte that an engine pushes: RECORD writes it one edge after the push, also when that
    is the edge of the reset; a reset at the edge of the push itself leaves nothing to record."""
    base = [0x51, 0x52, 0x53, 0x54]

    async def before():
        await b.reset()
        for v in base:
            await mem(b, PUT, v)
        await mem(b, MEM_WP, 0x8000 | 3)

    async def after(new, written, what):
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (0, 0), f"WP and RP after the reset, {what}")
        await mem(b, MEM_WP, 0x8000 | 4)
        expect([await take(b) for _ in range(4)], [(VALID, v) for v in (*base[:3], new if written else base[3])],
               f"addresses 0 to 3, {what}")

    for edge, written in ((3, True), (2, False), (4, True)):
        await before()
        r = b.next_frame()
        b.at(r.last + edge - 1, b.reset_to, 0)                      # low at that edge of the 24th bit and at no other
        b.at(r.last + edge, b.reset_to, 1)
        await b.send(MEM, 0, PUT, 0xA0 + edge, hold=edge, gap=12, check=False)
        await after(0xA0 + edge, written, f"a PUT with rst_n low at edge {edge} of its 24th bit")
    for off, written in ((1, True), (0, False), (2, True)):
        await before()
        await b.load(1, halted([SET(X, 0x70 + off, 15), MOV(ISR, X, COPY, 15), PUSH()]))
        await mem(b, ROUTE, record(1))
        e = await b.go(1) + 32                                      # the PUSH, behind two words with 15 ticks of delay
        b.at(e + off - 1, b.reset_to, 0)
        b.at(e + off, b.reset_to, 1)
        await b.until(e + off + 10)
        await after(0x70 + off, written, f"rst_n low {off} edges after a PUSH that RECORD takes")


# ============================================================================================================ replies


@promise("K31", "K32", "K33", "K29", "K52", "K34")
async def test_the_reply_shows_the_memory_after_edge_2(b):
    """isa-v1: "The reply is taken where every reply is taken, at edge 3 of the 8th bit ("Host port timing"), and shows
    the memory as it stands after edge 2."; "PUT and GET are accepted or refused at that latch, as PUSH and POP are";
    "FULL is 1 when the memory is full or RECORD is on."

    An engine pushes one byte at edge e. RECORD writes it at e + 1, so WP in a reply that shows the chip after edge e
    is the old one and after e + 1 the new one. The byte is in the head at e + 3: a GET whose reply shows the chip
    after e + 2 has VALID = 0 and is refused, although the byte is there long before its command edge; one edge
    later VALID is 1, the head byte is in the reply and the byte is taken.

    Then a PUT. The memory is full, and FEED waits with the head byte for room in the TX FIFO of an engine that
    pulls one byte between the latch of the PUT and its command edge. FULL was 1 in the reply: the PUT is refused,
    although there is room at its command edge. The next PUT is accepted."""
    a, n = 1, 0
    await mem(b, ROUTE, record(a))
    for reg, k in ((MEM_WP, 0), (MEM_WP, 1), (GET, 2), (GET, 3)):
        v = 0x35 + 0x11 * n
        await b.load(a, halted([SET(X, v, 15), MOV(ISR, X), PUSH()]), clkdiv=8)
        e = await b.go(a, 8) + 17 * 8                               # the PUSH is the 18th tick
        await until_latch(b, e + k)
        r = await mem(b, reg, 0x1234)
        what = f"reg {reg}, reply taken {k} edges after the PUSH"
        if reg == MEM_WP:
            expect(r.value, n + k, f"WP: {what}")
        else:
            expect((r.status, r.head), (VALID | FULL, v) if k == 3 else (FULL, 0), f"MSTAT and the head byte: {what}")
            expect(await ptr(b, MEM_RP), n + (k == 3), f"RP afterwards: {what}")
        expect(await take(b), (FULL, 0) if (reg, k) == (GET, 3) else (VALID | FULL, v), f"the next GET: {what}")
        n += 1
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (n, n), f"WP and RP in the end: {what}")
    await mem(b, ROUTE, 0)
    for k in range(20):                                             # addresses 4 to 23
        await mem(b, PUT, 0x80 + k)
    await b.load(2, halted([PULL()]), clkdiv=100)                   # one PULL, at its first tick
    await mem(b, ROUTE, feed(2))                                    # 16 bytes into its TX FIFO, the 17th in the head
    await mem(b, MEM_WP, 0x8000 | 19)                               # RP is 20: full
    expect((await ptr(b, MEM_RP), await take(b)), (20, (FULL, 0)), "RP, MSTAT and the head byte: full, FEED on")
    r = await b.ctrl(2, RUN)                                        # its PULL at r.edge + 100, the take one edge later
    ahead = b.next_frame()
    assert ahead.taken < r.edge + 101 < ahead.edge
    r = await mem(b, PUT, 0xB7)
    expect((r.status, r.head), (FULL, 0), "the reply of a PUT whose latch saw the memory full")
    expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (19, 21), "WP and RP: a byte left, and the PUT was refused")
    r = await mem(b, PUT, 0xB8)
    expect((r.status, r.head), (0, 0), "the reply of the next PUT")
    expect(await ptr(b, MEM_WP), 20, "WP after it")
    await mem(b, ROUTE, 0)
    await mem(b, MEM_RP, 0x8000 | 19)
    expect(await take(b), (VALID, 0xB8), "the byte at address 19")


@promise("K56", "K57", "K58", "K59", "K41", "K9", "K64", "K25", "D7")
async def test_the_pc_frame(b):
    """isa-v1: "The PC frame is a MEM frame with reg = 7. Its reply is the status byte of engine eng, as in every
    frame, and after it the engine's PC in place of rx_head."; "so the PC is the one after edge 2 of the 8th bit: an
    instruction that completes at edge 2 has moved it, and one that completes at edge 3 has not"; "PC is the address
    of the word the engine executes next. It moves on at the edge that completes an instruction, so while the delay
    of an instruction runs it is already the address after it; while an instruction stalls it is the address of that
    instruction."; "The frame changes nothing, and the accept flags of its latch are not used."; "Engine 0 in
    fallback and every program are as before."

    Engine 1 runs a loop of 12 ticks with two delays, a jump, a far jump and LAST: the PC after each tick is in
    the table, and a PC frame is sent for each of the 12 places, twice. Then the WAIT in it stalls, and the input is
    let go so that the WAIT completes at the edge the reply shows, and one edge later. Then the engine is stopped.
    Engines 2 and 3 are stopped at START and at 0. Engine 0 runs in fallback through words 0 to 200."""
    e, table = 1, [1, 2, 2, 2, 2, 5, 6, 7, 7, 7, 0x40, 0]
    await b.ctrl(e, 0)
    await place(b, e, {0: SETP(0, 1), 1: NOP | 3 << 8, 2: JMP(5), 5: WAIT(1, 1), 6: NOP | 2 << 8, 7: JMPF(0x40),
                       0x40: NOP})
    await b.cfg(e, START, LAST(0x40))
    b.pin(1, 1)
    t = await b.go(e)

    async def pc(eng, taken=None):
        if taken is not None:
            await until_latch(b, taken)
        r = await mem(b, MEM_PC, b.rng.getrandbits(16), eng=eng)
        return r.status, r.head

    for k in range(24):
        taken = b.n + 70 + (k - (b.n + 70 - t)) % 12                # the next edge at place k of the loop
        expect(await pc(e, taken), (RUNNING | TX_EMPTY, table[k % 12]),
               f"status and PC after edge {taken}, tick {k % 12}")
    for late in (1, 0):
        b.pin(1, 0)
        await b.clock(30)
        expect(await pc(e), (RUNNING | STALLED | TX_EMPTY, 5), "status and PC while the WAIT stalls")
        done = b.next_frame().taken + late
        b.release(1, 1, done)                                       # the WAIT completes at that edge
        expect(await pc(e), (RUNNING | STALLED | TX_EMPTY, 5) if late else (RUNNING | TX_EMPTY, 6),
               f"status and PC of a reply taken {late} edges before the WAIT completes")
    r = await b.ctrl(e, 0)                                          # the tick at its command edge still executes
    stopped = table[(r.edge - (done - 6)) % 12]
    expect([await pc(e), await pc(e)], [(TX_EMPTY, stopped)] * 2, "status and PC of the stopped engine")
    await b.cfg(2, START, 0x77)
    await b.ctrl(2, CLR)
    await b.push(2, 0x99)
    expect([await pc(2), await pc(3), await pc(2)], [(0, 0x77), (TX_EMPTY, 0), (0, 0x77)],
           "engine 2, cleared with START = 0x77 and one byte in its TX FIFO, and engine 3, never started")
    expect(await b.status(2), 0, "the status of engine 2 afterwards: the byte is still there")
    await b.load(0, [NOP] * 32, start=LAST(200))
    await b.cfg2(0, FALLBACK, 1)
    t = await b.go(0)
    for _ in range(8):
        await b.clock(b.rng.randrange(50))
        taken = b.next_frame().taken
        expect(await pc(0), (RUNNING | TX_EMPTY, (taken - t + 1) % 201), f"engine 0 in fallback after edge {taken}")


# ======================================================================================== the host and the two FIFOs


@promise("K50", "K51", "K52", "K53", "K54", "K30", "K44", "K45", "K47")
async def test_the_host_is_refused_and_a_link_goes_first(b):
    """isa-v1: "while RECORD names an engine, its RX_VALID reads 0 and rx_head reads 0; while FEED names an engine, its
    TX_FULL reads 1. The other status bits show the real FIFO state."; "RECORD names engine SRC, and FEED engine DST,
    only while its EN is 1."; "while RECORD is on, FULL reads 1 and no PUT is accepted; while FEED is on, VALID reads 0
    and no GET is accepted. Pointers, BEGIN, END and ROUTE stay open to the host."; "While an enabled LINK names the
    RX FIFO of engine SRC, RECORD moves nothing: the link has that FIFO. While the LINK of engine DST itself is
    enabled, FEED moves nothing: the link has that TX FIFO."; "The status bits of the rule before this one read the
    same either way."

    Engine 1 is stopped with 16 bytes in its RX FIFO and RX_OVF set. A link from it to engine 3, whose TX FIFO is
    full, holds the FIFO: RECORD moves nothing. Then the link is off and the memory is full by its pointers: RECORD
    moves nothing either, and the host gets RX_VALID = 0 and no POP. With room in the memory the 16 bytes are
    recorded. The other way: FEED to engine 2, whose own LINK is on, moves nothing; without the link three bytes
    go into its TX FIFO, and a PUSH from the host is refused."""
    s, d, other = 1, 2, 3
    await b.run(s, halted([SET(X, 15), MOV(ISR, X), PUSH(), JMP(1, X_DEC), PUSH_NOBLOCK()]))
    await b.clock(70)
    await b.ctrl(s, 0)
    all_there, hidden = RX_VALID | TX_EMPTY | RX_FULL | RX_OVF, TX_EMPTY | RX_FULL | RX_OVF

    async def status(eng, cmd=STATUS):
        r = await b.send(cmd, eng)
        return r.status, r.head

    expect(await status(s), (all_there, 15), "engine 1 with 16 bytes and one that was dropped")
    for k in range(16):
        await b.push(other, k)
    await b.cfg(other, LINK, LINK_ON | s)
    for v in (0x31, 0x32, 0x33):
        await mem(b, PUT, v)
    await mem(b, ROUTE, s | d << 4)                                 # SRC and DST without their EN
    expect([await status(s), await status(d)], [(hidden, 0), (TX_EMPTY, 0)], "status with EN = 0: the link alone hides")
    await mem(b, ROUTE, record(s))
    await b.clock(30)
    expect(await ptr(b, MEM_WP), 3, "WP while a link has the RX FIFO that RECORD names")
    r = await mem(b, PUT, 0x99)
    expect((r.status, r.head), (VALID | FULL, 0x31), "the reply of a PUT while RECORD is on: FULL reads 1")
    expect(await ptr(b, MEM_WP), 3, "WP after that PUT")
    expect(await take(b), (VALID | FULL, 0x31), "a GET while RECORD is on")
    r = await mem(b, MEM_WP, 0x8000)                                # RP is 1: the memory is full now
    expect(r.value, 3, "the reply of a write to WP while RECORD is on")
    await b.cfg(other, LINK, 0)
    await b.clock(30)
    expect(await status(s), (hidden, 0), "engine 1 while RECORD names it and the memory is full")
    expect(await status(s, POP), (hidden, 0), "the reply of a POP")
    expect(await ptr(b, MEM_WP), 0, "WP of the full memory")
    expect(await state(b, s | d << 4), (VALID | FULL, 0x32), "MSTAT and the head byte of the full memory")
    expect([await status(s), await status(d)], [(all_there, 15), (TX_EMPTY, 0)],
           "engines 1 and 2 as SRC and DST with EN = 0: nothing is hidden, and the 16 bytes are still there")
    await mem(b, ROUTE, record(s) | d << 4)                         # RECORD on; DST is engine 2, FEED's EN is 0
    await mem(b, MEM_WP, 0x8000 | 3)
    await b.clock(20)
    expect(await ptr(b, MEM_WP), 19, "WP once the memory has room: the 16 bytes were recorded")
    expect([await status(s), await status(d)], [(TX_EMPTY | RX_OVF, 0), (TX_EMPTY, 0)], "engines 1 and 2 after that")
    await mem(b, ROUTE, 0)
    expect([await take(b) for _ in range(19)],
           [(VALID, 0x32), (VALID, 0x33), *((VALID, v) for v in range(15, -1, -1)), (0, 0)], "the bytes in the memory")

    await b.load(d, SHOWER, start=LAST(1))
    await b.cfg(d, LINK, LINK_ON | 0)                               # its own link, from engine 0's empty RX FIFO
    await mem(b, ROUTE, feed(d))
    for v in (0x41, 0x42, 0x43):
        r = await mem(b, PUT, v)
        expect((r.status, r.head), (0, 0), "the reply of a PUT while FEED is on: VALID reads 0")
    await b.clock(12)
    expect(await ptr(b, MEM_RP), 19, "RP while the LINK of the engine that FEED names is on")
    expect(await take(b), (0, 0), "a GET while FEED is on")
    expect(await ptr(b, MEM_RP), 19, "RP after that GET")
    expect(await status(d), (TX_FULL | TX_EMPTY, 0), "engine 2: TX_FULL reads 1, TX_EMPTY is real")
    await b.cfg(other, LINK, LINK_ON | d)                           # a link that names its RX FIFO is no hindrance
    await b.cfg(d, LINK, 0)
    await b.clock(12)
    expect(await ptr(b, MEM_RP), 22, "RP with the link off: three bytes were fed")
    expect(await status(d), (TX_FULL, 0), "engine 2 with three bytes: TX_FULL still reads 1")
    expect(await status(d, HOST_PUSH), (TX_FULL, 0), "the reply of a PUSH")
    await mem(b, ROUTE, 0)
    expect(await status(d), (0, 0), "engine 2 with FEED off")
    t = (await b.ctrl(d, RUN)).edge + 1
    await b.clock(14)
    expect(shows(b, t, b.n), [(t + 1, 0x41), (t + 3, 0x42), (t + 5, 0x43)], "the bus: three bytes, none from the host")


@promise("K48", "K49", "K46")
async def test_clr_of_the_two_engines(b):
    """isa-v1: "Engine CLR empties that engine's FIFOs and changes nothing in the memory, its pointers or ROUTE; a byte
    that is fed at the edge of the destination's CLR is lost with the rest of that TX FIFO, and the byte at the head
    of the source's RX FIFO is still recorded at the edge of the source's CLR."

    A CTRL write does its CLR one edge after its command edge. Engine 1 pushes one byte at edge e: it is recorded
    at e + 1 and fed to the stopped engine 2 at e + 4. Engine 2 is cleared one edge after that, at that edge and
    one edge before: the byte is lost twice and kept once, and the memory's pointers have moved on each time. Then
    engine 1 itself is cleared two edges and one edge after its push: both bytes are in the memory. A CLR that
    stops it one edge before the push leaves nothing to record."""
    a, d, n = 1, 2, 0
    await b.load(d, SHOWER, start=LAST(1))
    await mem(b, ROUTE, record(a) | feed(d))

    async def pushed(v):
        await b.load(a, halted([SET(X, v, 15), MOV(ISR, X), PUSH()]), clkdiv=16)
        return await b.go(a, 16) + 17 * 16                          # the edge of the PUSH, its 18th tick

    for off, kept in ((-1, False), (0, False), (1, True)):
        e = await pushed(0x51 + off)
        await until_command(b, e + 4 - off - 1)
        await b.ctrl(d, CLR)
        await b.clock(8)
        n += 1
        expect(await b.status(d), TX_FULL | (0 if kept else TX_EMPTY),
               f"engine 2: the byte was fed {off} edges after its CLR")
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (n, n), "WP and RP")
    t = (await b.ctrl(d, RUN)).edge + 1
    await b.clock(8)
    expect(shows(b, t, b.n), [(t + 1, 0x52)], "the bus: the one byte that was fed after the CLR")
    await mem(b, ROUTE, record(a))
    for off, recorded in ((2, True), (1, True), (0, False)):
        e = await pushed(0x60 + off)
        await until_command(b, e + off - 1)
        await b.ctrl(a, CLR)                                        # stopped at the command edge, cleared one later
        await b.clock(8)
        n += recorded
        expect(await ptr(b, MEM_WP), n, f"WP: engine 1 cleared {off} edges after its PUSH")
        expect(await take(b), (VALID | FULL, 0x60 + off) if recorded else (FULL, 0), "the byte in the memory")
        expect(await b.status(a), TX_EMPTY, "engine 1 afterwards")


# ======================================================================== the point added on 2027-01-01


@promise("K15", "K66", "K67", "K68", "K69", "K70", "K71", "K72")
async def test_a_write_while_a_loop_plays(b):
    """isa-v1, Frame memory: "RECORD never writes to a full memory; a PUT can"; "With REPEAT = 1 and BEGIN equal to
    WP + 1, the take of the byte at END puts RP at WP + 1: after that edge the memory is full. Two kinds of write get
    past that. A byte that RECORD or a PUT writes at that very edge found the memory not full before the edge: it is
    written, and WP is then equal to RP. A PUT whose reply said FULL = 0 before that edge, and whose own edge comes
    later and finds the memory still full, is written all the same (this needs FEED on): WP is then equal to RP
    unless a byte is taken at the PUT's own edge. With WP equal to RP the memory counts as empty while the bytes are
    still in it. After a PUT to a full memory, FULL = 0 in a reply no longer means that the memory has room, and a
    write can make WP equal to RP again, until the host writes WP or RP. A host that writes bytes while a loop plays
    keeps WP + 1 away from BEGIN. In no other case is a byte written to a full memory."

    A loop from 10 to 14 plays to an engine that shows it, a byte every third clock, and WP is 9. The byte at END is
    taken at an edge t, every 15 clocks. A PUT frame has its reply taken 129 clocks before its command edge. With
    the command edge at t or at t + 1 the byte is written, WP is RP, and nothing more leaves. At t + 2 the byte at
    10 is in the head and at t + 3 it is taken: the loop goes round once more and ends when RP comes to WP. At t + 4
    and later the memory is not full: the write comes at the edge at which the macro would read the byte at 11, and
    that round is one clock late from there ("The macro has one port, which is why a write goes first."). A PUT
    whose reply is taken at t, t + 1 or t + 2 says FULL and is refused. With WP at 8 the same PUT is written and the
    loop plays on.

    RECORD: an engine pushes a byte so that it is recorded at t. It is written like the PUT's. One that could be
    recorded at t + 1 to t + 3 finds the memory full and waits in its RX FIFO until t + 4. With FEED off the take is
    a GET's, and the byte recorded at its command edge is written too.

    Then the loop is fed to an engine that pulls one byte for each pulse of an input, so the memory stands still
    between two pulses and the pointers can be read. The take of the byte at END comes behind the latch of a PUT
    and before its command edge: WP is RP behind it, while the byte at 10 waits in the head. The same with one more
    take at the PUT's own edge: WP is not RP, and FULL reads 1. A second PUT with a take in the same place makes
    WP equal to RP again and lands on the first byte of the loop, which then leaves in its place."""
    a, shower = 1, 2
    await fill(b, a, 2)
    await b.run(shower, SHOWER, start=LAST(1))
    begin, end, length = 10, 14, 5

    async def play(wp, route=0):
        """The loop plays from the command edge that is returned: the byte number k is taken at c0 + 1 + 3 * k."""
        await mem(b, ROUTE, 0)
        await mem(b, BEGIN, begin)
        await mem(b, END, end)
        await mem(b, MEM_WP, 0x8000 | wp)
        await mem(b, MEM_RP, 0x8000 | begin)
        await b.push(shower, MARK)
        since = b.n
        return since, (await mem(b, ROUTE, feed(shower) | REPEAT | route)).edge

    def seen(c0, takes, late=None):
        """The bus for that many bytes of the loop; from byte number `late` on they come one clock later."""
        return [(c0 + 3 + 3 * k + (late is not None and k >= late), pattern(begin + k % length))
                for k in range(takes)]

    async def waiting(value):
        """Engine a with a byte that it pushes one edge after input 1 is seen high: it is recorded two edges after
        the edge that b.release() is given."""
        await mem(b, ROUTE, 0)
        b.pin(1, 0)
        await b.run(a, halted([SET(X, value), MOV(ISR, X), WAIT(1, 1), PUSH()]))

    rounds = 14                                                     # the take of END that the PUT meets
    whole = length * (rounds + 1)                                   # bytes that have left with that take
    for x, more, late in ((0, 0, None), (1, 0, None), (2, length, None), (3, length, None), (4, length, whole + 1),
                          (7, length, whole + 2), (8, length, None)):
        since, c0 = await play(begin - 1)
        t = c0 + 1 + 3 * (length * rounds + length - 1)             # the take of the byte at END
        value = b.rng.randrange(1, 256)
        await until_command(b, t + x)
        r = await mem(b, PUT, value)
        assert r.edge == t + x and (t + x - 129 - c0 - 1) // 3 % length in (1, 2, 3)     # RP is not BEGIN at the latch
        expect((r.status, r.head), (0, 0), f"the reply of a PUT with its command edge {x} edges behind that take")
        await b.until(t + 3 * more + 60)
        expect(shows(b, since, b.n), seen(c0, whole + more, late),
               f"the bus: a PUT written {x} edges behind the take of the byte at END")
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin, begin), "WP and RP: equal")
        expect(await state(b, feed(shower) | REPEAT), (0, 0), "MSTAT while FEED is on: not FULL")
        await mem(b, ROUTE, REPEAT)
        expect(await take(b), (0, 0), "a GET: refused, the memory counts as empty")
        await mem(b, MEM_RP, 0x8000 | begin - 1)
        expect(await take(b), (VALID, value), "the byte of the PUT, read back from address 9")
        # FULL = 0, and the byte lands on the first byte of the loop
        other = pattern(begin) ^ 0x55
        r = await mem(b, PUT, other)
        expect(r.status & FULL, 0, "FULL in the reply of one more PUT")
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin + 1, begin), "WP and RP behind it")
        expect(await take(b), (VALID, other), "the byte at address 10: the PUT's, not the loop's")
        # "until the host writes WP or RP": with WP at 9 and RP at 10 the memory is full and says so
        await mem(b, MEM_RP, 0x8000 | begin)
        await mem(b, MEM_WP, 0x8000 | begin)
        r = await mem(b, PUT, pattern(begin))                       # the loop's byte again, for the next case
        expect(r.status & FULL, 0, "FULL in the reply of the PUT that writes the loop's byte again")
        await mem(b, MEM_WP, 0x8000 | begin - 1)
        r = await mem(b, PUT, 0x99)
        expect(r.status & FULL, FULL, "FULL in the reply of a PUT when the host has written WP and RP")
        expect(await ptr(b, MEM_WP), begin - 1, "WP: that PUT was refused")
    # The reply is taken at the take of END or up to two edges behind it: RP is WP + 1, FULL reads 1, and the PUT
    # is refused. One edge earlier and three edges later FULL reads 0.
    for y, full in ((-1, 0), (0, 1), (1, 1), (2, 1), (3, 0)):
        since, c0 = await play(begin - 1)
        t = c0 + 1 + 3 * (length * rounds + length - 1)
        await until_latch(b, t + y)
        r = await mem(b, PUT, 0x66)
        assert r.edge == t + y + 129
        expect(r.status, FULL * full, f"MSTAT in a reply taken {y} edges behind the take of the byte at END")
        last = r.edge + 60
        await b.until(last)
        if full:                                                    # nothing was written: the loop plays on
            expect(shows(b, since, last), seen(c0, (last - 3 - c0) // 3 + 1), "the bus behind a PUT that was refused")
            expect(await ptr(b, MEM_WP), begin - 1, "WP behind a PUT that was refused")
        else:
            expect(await ptr(b, MEM_WP), begin, "WP behind a PUT that was written")
    # WP + 1 away from BEGIN: the PUT at the edge of that take is written at 8, and the loop plays on.
    since, c0 = await play(begin - 2)
    t = c0 + 1 + 3 * (length * rounds + length - 1)
    await until_command(b, t)
    r = await mem(b, PUT, 0x42)
    expect((r.edge, r.status), (t, 0), "the command edge and MSTAT of a PUT with WP at 8")
    last = t + 120
    await b.until(last)
    expect(shows(b, since, last), seen(c0, (last - 3 - c0) // 3 + 1), "the bus: the loop plays on")
    expect(await ptr(b, MEM_WP), begin - 1, "WP behind that PUT")

    # RECORD. The byte is recorded at t + x. At t - 1 it is an ordinary write (it is behind the read of the byte at
    # END), and the take at t brings RP to WP. At t it is the write at that very edge. From t + 1 to t + 3 the
    # memory is full before the edge, so the byte waits and is written at t + 4, where the macro would read the
    # byte at 11: that round is one clock late from there. At t + 5 it costs nothing.
    for x, more, late in ((-1, 0, None), (0, 0, None), (1, length, whole + 1), (3, length, whole + 1),
                          (4, length, whole + 1), (5, length, None)):
        value = b.rng.randrange(1, 100)
        await waiting(value)
        since, c0 = await play(begin - 1, record(a))
        t = c0 + 1 + 3 * (length * rounds + length - 1)
        b.release(1, 1, t + x - 2)
        await b.until(t + 3 * more + 60)
        expect(shows(b, since, b.n), seen(c0, whole + more, late),
               f"the bus: a byte that RECORD can write {x} edges behind the take of the byte at END")
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin, begin), "WP and RP behind a recorded byte")
        await mem(b, ROUTE, REPEAT)
        expect(await take(b), (0, 0), "a GET behind a recorded byte: refused, the memory counts as empty")
        await mem(b, MEM_RP, 0x8000 | begin - 1)
        expect(await take(b), (VALID, value), "the recorded byte, read back from address 9")
    # FEED off: a GET takes the byte at END, and the byte is recorded at its command edge or one edge later. One
    # edge later the memory is full: the byte waits until the next GET has taken a byte.
    for x in (0, 1):
        value = b.rng.randrange(1, 100)
        await waiting(value)
        await mem(b, MEM_WP, 0x8000 | begin - 1)
        await mem(b, MEM_RP, 0x8000 | end)
        await mem(b, ROUTE, record(a) | REPEAT)
        b.release(1, 1, b.next_frame().edge + x - 2)
        expect(await take(b), (VALID | FULL, pattern(end)), "the reply of the GET that takes the byte at END")
        await b.clock(8)
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin if x == 0 else begin - 1, begin),
               f"WP and RP: a byte that RECORD can write {x} edges behind the GET's command edge")
        if x == 0:
            expect(await take(b), (FULL, 0), "the next GET: refused, WP is RP (FULL reads 1 while RECORD is on)")
        else:
            expect(await take(b), (VALID | FULL, pattern(begin)), "the next GET: the first byte of the loop")
            await b.clock(8)
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin, begin + 1),
                   "WP and RP: the byte was recorded when the memory was no longer full")
        await mem(b, ROUTE, REPEAT)
        await mem(b, MEM_RP, 0x8000 | begin - 1)
        expect(await take(b), (VALID, value), "the recorded byte, read back from address 9")

    # An engine that pulls one byte for each pulse of input 1. Its TX FIFO takes 16 bytes at once, the byte number
    # 16 waits in the head. A pulse that is given the edge T: the engine pulls at T - 1, the memory's byte is taken
    # at T, and the byte that was pulled is on the bus after T.
    async def slowly():
        await mem(b, ROUTE, 0)
        b.pin(1, 0)
        await b.run(shower, [WAIT(1, 1), PULL(), SHOW, WAIT(1, 0)], start=LAST(3))
        await mem(b, MEM_WP, 0x8000 | begin - 1)
        await mem(b, MEM_RP, 0x8000 | begin)
        since = b.n
        c0 = (await mem(b, ROUTE, feed(shower) | REPEAT)).edge
        await b.until(c0 + 80)
        return since

    pulses = []

    def pulse(edge):
        pulses.append(edge)
        b.release(1, 1, edge - 2)
        b.at(edge, b.pin, 1, 0)

    async def drain(since, left, what):
        """Pulses until nothing more comes, and the bus against the bytes that have left the memory."""
        for _ in range(len(left) - len(pulses) + 4):
            pulse(b.n + 6)
            await b.clock(16)
        want, before = [], b.bus(since - 1)
        for edge, v in zip(pulses, left):
            if v != before:
                want.append((edge, v))
            before = v
        expect(shows(b, since, b.n), want, what)
        pulses.clear()

    loop = [pattern(begin + k % length) for k in range(2 * length)]
    for again in (0, 1):
        v1, v2 = 0xA5, 0x5A
        since = await slowly()
        for _ in range(3):                                          # the bytes at 11, 12 and 13 leave the head
            pulse(b.n + 6)
            await b.clock(16)
        expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin - 1, end), "WP and RP: the byte at END waits")
        r = b.next_frame()
        pulse(r.edge - 60)                                          # the take of the byte at END
        if again:
            pulse(r.edge)                                           # and the take of the byte at 10
        r = await mem(b, PUT, v1)
        expect((r.status, r.head), (0, 0), "the reply of a PUT taken before the take of the byte at END")
        left = [*loop, *loop, pattern(begin)]                       # what has left the memory so far, or is in the head
        if again:
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin, begin + 1),
                   "WP and RP: a byte was taken at the PUT's own edge")
            expect(await state(b, feed(shower) | REPEAT), (FULL, 0), "MSTAT: FULL")
            left += loop[1:length]                                  # and the loop ends where RP comes to WP
        else:
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin, begin), "WP and RP behind that PUT: equal")
            expect(await state(b, feed(shower) | REPEAT), (0, 0), "MSTAT: not FULL")
            r = b.next_frame()
            pulse(r.edge - 60)                                      # the byte at 10 leaves the head: full again
            r = await mem(b, PUT, v2)
            expect((r.status, r.head), (0, 0), "the reply of a second PUT, taken while WP was RP")
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (begin + 1, begin + 1),
                   "WP and RP behind the second PUT: equal again")
            left += [*loop[1:length], v2]                           # the second PUT's byte is at 10 now
        await drain(since, left, "the bus: every byte that left the memory, and none behind the last"
                    + (" (a take at the PUT's own edge)" if again else " (two PUTs to a full memory)"))
        await mem(b, ROUTE, REPEAT)
        await mem(b, MEM_RP, 0x8000 | begin - 1)
        expect(await take(b), (VALID, v1), "the byte of the PUT, read back from address 9")
        if not again:
            expect(await take(b), (VALID, v2), "the byte of the second PUT, read back from address 10")
            await mem(b, MEM_RP, 0x8000 | begin)
            await mem(b, MEM_WP, 0x8000 | begin)
            r = await mem(b, PUT, pattern(begin))                   # the loop's byte again
            expect(r.status & FULL, 0, "FULL in the reply of the PUT that writes the loop's byte again")


# ================================================================================================= everything at once


def random_word(rng):
    """Any instruction whose meaning the document leaves in no doubt, as in test_spec_only_chip.py, with more PUSH
    and PULL."""
    op = rng.choice([0, 0, 1, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 5, 6, 6, 6, 7, 7, 8, 9, 10, rng.randrange(16)])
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


@promise("K73", "K74", "K15")
async def test_a_recorded_byte_at_the_edge_of_an_rp_write(b):
    """isa-v1, Frame memory: "The writing of a byte makes WP equal to RP in one case more, and that one needs no
    REPEAT: RECORD writes a byte at the command edge of an RP write whose value is WP + 1. WP moves on to the value
    the host gave RP ("A pointer write wins"), and the memory counts as empty."; "RECORD never writes to a full
    memory".

    REPEAT and FEED are off. WP is w and RP is ten below it. The host writes w + 1 to RP, and an engine pushes a
    byte so that RECORD can write it one edge before the command edge of that frame, at it, and one and two edges
    behind it. Before the command edge the memory is not full, so up to that edge the byte is written at w: WP and
    RP are both w + 1, no byte is in the head, a GET is refused, a PUT is accepted, and the recorded byte is read
    back from w. Behind the command edge RP is WP + 1: the memory is full, the byte waits in its RX FIFO, and it is
    written when the host has taken a byte."""
    a = 1
    await fill(b, a, 1)
    for number, x in enumerate((-1, 0, 1, 2)):
        w = 40 + 12 * number
        value, other = b.rng.randrange(1, 100), b.rng.randrange(129, 256)
        await mem(b, ROUTE, 0)
        b.pin(1, 0)
        await b.run(a, halted([SET(X, value), MOV(ISR, X), WAIT(1, 1), PUSH()]))
        await mem(b, MEM_WP, 0x8000 | w)
        await mem(b, MEM_RP, 0x8000 | w - 10)
        await mem(b, ROUTE, record(a))
        b.release(1, 1, b.next_frame().edge + x - 2)               # the byte is recorded two edges behind the release
        r = await mem(b, MEM_RP, 0x8000 | w + 1)
        expect(r.value, w - 10, "the reply of the RP write: RP as it was at the latch")
        await b.clock(8)
        what = f"a byte that RECORD can write {x} edges behind the command edge of an RP write to WP + 1"
        if x <= 0:
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (w + 1, w + 1), f"WP and RP: {what}")
            expect(await state(b, record(a)), (FULL, 0), "MSTAT while RECORD is on: no byte in the head")
            await mem(b, ROUTE, 0)
            expect(await state(b), (0, 0), "MSTAT with RECORD off: the memory counts as empty")
            expect(await take(b), (0, 0), "a GET: refused")
            r = await mem(b, PUT, other)
            expect(r.status & FULL, 0, "FULL in the reply of a PUT")
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (w + 2, w + 1), "WP and RP behind the PUT")
            await mem(b, MEM_RP, 0x8000 | w)
            expect(await take(b), (VALID, value), "the recorded byte, read back from the address WP had")
            expect(await take(b), (VALID, other), "the byte of the PUT, behind it")
        else:
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (w, w + 1), f"WP and RP: {what}")
            expect(await state(b, record(a)), (VALID | FULL, pattern(w + 1)),
                   "MSTAT and the head: the memory is full, and the byte at the new RP is in the head")
            expect(await take(b), (VALID | FULL, pattern(w + 1)), "a GET: the byte at the new RP")
            await b.clock(8)
            expect((await ptr(b, MEM_WP), await ptr(b, MEM_RP)), (w + 1, w + 2),
                   "WP and RP: the byte was recorded when the memory was no longer full")
            await mem(b, ROUTE, 0)
            await mem(b, MEM_RP, 0x8000 | w)
            expect(await take(b), (VALID, value), "the recorded byte, read back from the address WP had")


@promise("K9", "K14", "K16", "K17", "K20", "K22", "K36", "K37", "K38", "K39", "K44", "K45", "K49", "K53", "K57", "K60")
async def test_random_traffic_with_the_frame_memory(b):
    """Four engines with random programs, random pins and a random host that sends MEM frames of every kind among the
    others, compared after every clock with spec_chip.py. All 8,192 bytes are written first, through RECORD, and all
    256 words of each engine, so nothing that is read is undefined. SPEC_ONLY_ROUNDS and SPEC_ONLY_SEED make the run
    longer or another. In a dry run the second model is compared with itself, which shows nothing."""
    rounds, seed = int(os.environ.get("SPEC_ONLY_ROUNDS", "2")), int(os.environ.get("SPEC_ONLY_SEED", "1"))
    rng, twin, log = random.Random(seed + 3000), Chip(), []
    free = [k for k in range(16) if k not in HOST]

    def compare():
        now = b.before[b.n]
        twin.clock(b.rst_n, now & 255, now >> 8)
        got, want = b.trace[b.n], twin.outputs()
        # the document does not say how soon MISO falls after CS rises
        if now >> CS & 1 and not b.before[b.n - 3] >> CS & 1:
            got, want = [(uo & 0x7F, uio, oe) for uo, uio, oe in (got, want)]
        if got != want:
            m = twin.memory
            engines = [(e.pc, e.x, e.y, e.isr, e.osr, e.delay, e.count, e.clkdiv, e.run, e.stalled, e.link, len(e.tx),
                        len(e.rx)) for e in twin.engines]
            raise AssertionError(f"seed {seed}, edge {b.n}: uo, uio, oe are {got}, the second model says {want}. "
                                 f"Last host commands: {log[-6:]}. The second model's memory: WP {m.wp}, RP {m.rp}, "
                                 f"BEGIN {m.begin}, END {m.end}, ROUTE {m.route:03X}, head {m.holds} {m.head}, read "
                                 f"under way {m.reading}; its engines: {engines}")
        for _ in range(3):
            if rng.random() < 0.05:
                b.pin(rng.choice(free), rng.getrandbits(1))

    async def host(cmd, eng, reg, data, **timing):
        log.append(f"{b.n}: cmd {cmd} engine {eng} reg {reg} data {data:04X} {timing or ''}")
        await b.send(cmd, eng, reg, data, check=False, **timing)

    await b.reset()                                                 # both start from here
    b.every = compare
    await b.reset()
    # every byte: 8,191 from an engine, then RP is moved and the one that waited in the RX FIFO goes to address 8191
    await host(MEM, 0, ROUTE, record(0))
    await host(CFG, 0, PTR, 0)
    for w in filler(64):
        await host(PROG, 0, 0, w)
    await host(CFG, 0, CLKDIV, 1)
    await host(CFG, 0, CTRL, RUN | CLR)
    await b.clock(390 * 64 + 20)
    await host(MEM, 0, MEM_RP, 0x8000 | 4096)
    await host(MEM, 0, ROUTE, 0)
    for turn in range(rounds):
        for eng in range(4):
            await host(CFG, eng, CTRL, 0)
            await host(CFG, eng, PTR, rng.randrange(256))
            for _ in range(64 if turn else 256):
                await host(PROG, eng, 0, random_word(rng))
        for _ in range(500):
            eng, m = rng.randrange(4), twin.memory
            timing = {}
            if rng.random() < 0.3:
                timing = dict(high=rng.randrange(4, 8), low=rng.randrange(4, 9), lead=rng.randrange(4, 7),
                              hold=rng.randrange(4, 7),
                              gap=rng.randrange(4, 30))
            pick = rng.random()
            if pick < 0.07:
                await host(MEM, eng, PUT, rng.getrandbits(16), **timing)
            elif pick < 0.14:
                await host(MEM, eng, GET, rng.getrandbits(16), **timing)
            elif pick < 0.19:                                       # a pointer read or written, anywhere or nearby
                near = (rng.choice([m.wp, m.rp]) + rng.randrange(-6, 7)) % 8192
                await host(MEM, eng, rng.choice([MEM_WP, MEM_RP]),
                           rng.choice([rng.getrandbits(16), 0x8000 | near, 0xE000 | near, near]), **timing)
            elif pick < 0.24:                                       # a loop near where RP is, or any
                end = (m.rp + rng.randrange(30)) % 8192
                await host(MEM, eng, END, rng.choice([end, end, rng.getrandbits(16)]), **timing)
                await host(MEM, eng, BEGIN, rng.choice([(end - rng.randrange(30)) % 8192, rng.getrandbits(16)]),
                           **timing)
            elif pick < 0.36:
                way = rng.choice([0, record(eng), feed(eng), record(eng) | feed(rng.randrange(4)),
                                  record(rng.randrange(4)) | feed(eng), rng.getrandbits(16)])
                await host(MEM, eng, ROUTE, way | rng.choice([0, 0, REPEAT]) | rng.choice([0, 0, 0xFE88]), **timing)
            elif pick < 0.41:
                await host(MEM, eng, MEM_PC, rng.getrandbits(16), **timing)
            elif pick < 0.44:                                       # a MEM frame that is cut off
                await host(MEM, eng, rng.randrange(8), rng.getrandbits(16), clocks=rng.randrange(24), **timing)
            elif pick < 0.52:
                await host(HOST_PUSH, eng, 0, rng.getrandbits(8), **timing)
            elif pick < 0.58:
                await host(POP, eng, 0, 0, **timing)
            elif pick < 0.61:
                await host(STATUS, eng, 0, 0, **timing)
            elif pick < 0.73:
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN | CLR, RUN | CLR, RUN | CLR_OVF, rng.randrange(8)]),
                           **timing)
            elif pick < 0.78:                                       # a stop in the middle of whatever it does
                await host(CFG, eng, CTRL, 0, **timing)
                await b.clock(rng.randrange(40))
                await host(CFG, eng, CTRL, RUN, **timing)
            elif pick < 0.84:
                reg, bits = rng.choice([(START, 8), (SHIFT, 2), (JMPPIN, 4), (LINK, 3), (LINK, 3), (POLY, 16),
                                        (PTR, 8)])
                await host(CFG, eng, reg, rng.getrandbits(bits), **timing)
            elif pick < 0.88:                                       # FALLBACK the way a host sets it: stop, write, go
                await host(CFG, 0, CTRL, 0, **timing)
                await host(CFG2, 0, FALLBACK, rng.choice([0, 1, 1, rng.getrandbits(16)]), **timing)
                await host(CFG, 0, CTRL, rng.choice([RUN, RUN, RUN | CLR]), **timing)
            elif pick < 0.93:                                       # another speed, by the document's first recipe
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, CLKDIV, rng.choice([0, 1, 1, 2, 3, 4, 7, 19, rng.randrange(300)]), **timing)
                await host(CFG, eng, CTRL, RUN | CLR, **timing)
            elif pick < 0.97:
                await host(PROG, eng, 0, random_word(rng), **timing)     # nothing happens if it runs
            elif pick < 0.99:                                       # a frame of any command that is cut off
                await host(rng.randrange(8), eng, 0, rng.getrandbits(16), clocks=rng.randrange(24), **timing)
            else:
                await b.reset(rng.choice([1, 2]), 8)
    b.every = None
