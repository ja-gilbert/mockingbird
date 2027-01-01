"""Chip tests of read-back and of engine 0's second copy, written from the specification alone and before any RTL for
them existed.

Written by Claude on 2026-12-30 from two sections of docs/isa-v1.md, "Reading the program memory back" and "Engine 0
without its macro", and from the four sentences that the same change rewrote in place, as the branch isa/sram is to
get them (the text of that date). The RTL of this part was not written yet. The session did not open the stand-in
chip that the brief for this change was tried on, the tests that came with the brief, or the brief; it had read the
RTL of the chip up to the tag chip-v1, and it had seen short notes of the project that give the design in outline
(what PEEK returns, where FALLBACK is, how wide the copy is). docs/promises.md, sections Q and Z, lists the sentences.

The bench (spec_bench.py) and the second model (spec_chip.py) are those of test_spec_only_chip.py. The tests were
tried on the second model alone (python spec_dry_run.py): no chip had run them when they were frozen. A test that
fails on the RTL can be wrong itself; the sentence it quotes decides.

Everything goes through the pins. A PEEK frame is host command 5; its reply is the ID and then 16 bits of the
read-back register, which the bench's Reply gives as status (bits 15:8) and head (bits 7:0).

Changed by Claude on 2026-12-31 for the section "Frame memory", which makes host command 7 the MEM frame: one line
of the random run sent command 7 with any reg as the command that does nothing, and now sends it with reg 7, the
frame that returns an engine's program counter and changes nothing. The frame of command 7 in the first test
(reg 5) writes the frame memory's END now and leaves the read-back register alone as before. Nothing else changed.

Changed by Claude on 2026-12-31 for the section "Line unit", which makes registers 1 and 2 of engine 0's second
bank LINEDIV and LINECFG: the test of FALLBACK wrote registers 1 to 6 of that bank as the reserved ones and now
writes 3 to 6. The random run is as it was (see test_spec_only_chip.py). Nothing else changed.
"""

import os
import random

from spec_bench import *  # noqa: F403  the instructions, the frame driver and the names of the document
from spec_chip import FALLBACK, PEEK, Chip

F = 0xFF
DUMP = [SHOW, MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, MOV(OSR, ISR), SHOW, MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW]
WALK = [SETP(k % 2, k % 4 < 2) for k in range(64)]                  # 0 up, 1 up, 0 down, 1 down: each tick moves a pad


def walked(ticks):
    """Pads 0 and 1 after that many words of WALK, from both low."""
    return (0, 1, 3, 2)[ticks % 4]


def dumped(b, edge):
    """What DUMP showed when its first word executed at that edge: osr, x, y, isr, crc."""
    osr, x, y, isr, low, high = (b.bus(edge + 2 * k) for k in range(6))
    return osr, x, y, isr, low | high << 8


async def peek(b, eng, reg=0, data=0, **timing):
    """One PEEK frame. Returns what its reply carries behind the ID."""
    r = await b.send(PEEK, eng, reg, data, check=False, **timing)
    expect(r.id, 0x6D, "the ID in the reply of a PEEK frame")
    return r.status << 8 | r.head


async def words_back(b, eng, at, n):
    """ "N words take N + 1 frames: write PTR, send N + 1 PEEK frames and drop the first reply." """
    await b.cfg(eng, PTR, at)
    return [await peek(b, eng) for _ in range(n + 1)][1:]


async def place(b, eng, words):
    """Write these words of a stopped engine, each at its address."""
    for at, w in words.items():
        await b.cfg(eng, PTR, at)
        await b.send(PROG, eng, 0, w)


def pads(b):
    """uo_out without MISO, uio_out and uio_oe as they stand, as one number of 24 bits."""
    uo, uio, oe = b.rows(b.n, b.n)[0]
    return uo | uio << 8 | oe << 16


# ========================================================================================================== read-back


@promise("Q2", "Q3", "Q5", "Q8", "Q9", "Q1")
async def test_peek_reads_back_what_was_loaded(b):
    """isa-v1, Reading the program memory back: "A PEEK to a stopped engine reads the word at that engine's PTR from
    its macro at the command edge, and PTR + 1 follows as for a PROG word, wrapping at 256."; "The reg and data fields
    of the frame are ignored."; "ID, then bits 15:8, then bits 7:0"; "N words take N + 1 frames"; "The last frame
    reads word PTR + N as well, and that word stays in the register."

    Four memories of 256 random words. One is read whole from a PTR in its middle, the others in part, with every
    frame at the document's fastest timing and with anything in reg and data."""
    rng = b.rng
    mem = [[rng.getrandbits(16) for _ in range(256)] for _ in range(4)]
    for eng in range(4):
        await b.load(eng, mem[eng])                                 # PTR is 0 again after 256 words
    register = 0                                                    # "0 after reset"
    for eng, n in ((2, 256), (0, 40), (3, 11), (1, 70)):
        at = rng.choice([250, rng.randrange(256)]) if n < 256 else rng.randrange(1, 256)
        await b.cfg(eng, PTR, at)
        got, before = [], None
        for _ in range(n + 1):
            r = await b.send(PEEK, eng, rng.randrange(8), rng.getrandbits(16), check=False)
            expect(r.id, 0x6D, "the ID in the reply of a PEEK frame")
            got.append(r.status << 8 | r.head)
            if before is not None:
                # "leave 67 clocks between one command edge and the next reply latch": edge 3 of the 8th bit
                expect(r.bit8 + 3 - before, 68, "the bench's own sums for the fastest frames")
            before = r.edge
        expect(got[0], register, f"engine {eng}: the first reply, the word that the PEEK before it read")
        expect(got[1:], [mem[eng][(at + k) % 256] for k in range(n)], f"engine {eng}: {n} words from PTR = {at}")
        register = mem[eng][(at + n) % 256]
        # PTR stands behind the last word read: a word written now lands there. A PEEK follows the PROG frame at
        # once, and a PROG frame the last PEEK.
        mark, far = register ^ 0xFFFF, lambda k: (at + n + k) % 256  # noqa: E731
        await b.send(PROG, eng, 0, mark)
        mem[eng][far(1)] = mark
        expect(await peek(b, eng), register, f"engine {eng}: the PEEK right behind a PROG frame")   # reads far(2)
        await b.cfg(eng, PTR, far(0))
        got = [await peek(b, eng) for _ in range(3)]                # reads far(0), far(1), far(2)
        expect(got, [mem[eng][far(2)], register, mark], f"engine {eng}: PTR after {n + 1} frames, and the word written")
        await b.send(PROG, eng, 0, mark ^ 0x00FF)
        mem[eng][far(3)] = mark ^ 0x00FF
        expect(await words_back(b, eng, far(2), 2), [mem[eng][far(2)], mark ^ 0x00FF],
               f"engine {eng}: the word written right behind a PEEK")
        register = mem[eng][far(4)]


@promise("Q1", "Q4", "Q6", "Q10", "C8")
async def test_one_read_back_register_for_the_whole_chip(b):
    """isa-v1: "The read-back register is 16 bits, one for the whole chip, 0 after reset. Nothing but a PEEK and reset
    changes it."; "A PEEK to a running engine reads nothing: PTR and the read-back register stay"; "That goes for
    every frame with command 5, whichever engine it names and whether that engine runs."; "A PEEK frame returns no
    status, and the push and pop flags of its latch are not used." Engine 3 runs with a byte in its RX FIFO, so its
    status and rx_head are not 0, and engine 0 is stopped."""
    await b.load(0, [0x1234, 0xABCD, 0x0F0F, 0x8001])
    await b.load(1, [0x7777])
    program = halted([SET(X, 0x5A), MOV(ISR, X), PUSH()])
    await b.load(3, program)
    await b.cfg(3, PTR, 2)
    t = await b.go(3)
    await b.until(t + 8)
    busy = (RX_VALID | RUNNING | TX_EMPTY, 0x5A)
    r = await b.send(STATUS, 3)
    expect((r.status, r.head), busy, "status and rx_head of the running engine")
    await b.cfg(0, PTR, 0)
    expect(await peek(b, 0), 0, "the register after reset")         # reads word 0 of engine 0
    for k in range(3):
        expect(await peek(b, 3, k, 0xFFFF), 0x1234, "the reply of a PEEK to a running engine: the word of engine 0")
    for cmd, eng, reg, data in ((STATUS, 3, 0, 0), (HOST_PUSH, 1, 0, 0x77), (POP, 2, 0, 0), (CFG, 2, POLY, 0xFFFF),
                                (CFG2, 2, POLYH, 0xFFFF), (PROG, 1, 0, 0xBEEF), (7, 0, 5, 0xFFFF), (CFG, 1, PTR, 0),
                                (CFG, 2, CTRL, CLR)):
        await b.send(cmd, eng, reg, data)
    expect(await peek(b, 3), 0x1234, "the register after a frame of every other command")
    r = await b.send(STATUS, 3)
    expect((r.status, r.head), busy, "the running engine's status after four PEEK frames: nothing popped")
    expect(await peek(b, 0), 0x1234, "the next PEEK to engine 0")   # reads its word 1: its PTR has moved once
    expect(await peek(b, 3), 0xABCD, "word 1 of engine 0, in the reply of a frame to engine 3")
    await b.ctrl(3, 0)
    expect(await peek(b, 3), 0xABCD, "the first PEEK to engine 3 once it is stopped")       # reads at its PTR
    expect(await peek(b, 1), program[2], "word 2 of engine 3: its PTR stayed at 2 while it ran")
    expect(await peek(b, 0), 0x7777, "word 0 of engine 1, which the PROG frame above did not replace: PTR had moved")
    expect(await peek(b, 0), 0x0F0F, "word 2 of engine 0")
    r = await b.pop(3)
    expect((r.status & RX_VALID, r.head), (RX_VALID, 0x5A), "the byte of engine 3 is still there")
    r = await b.send(STATUS, 1)
    expect(r.status & TX_EMPTY, 0, "the byte pushed to engine 1 is still in its TX FIFO")


@promise("Q4", "Q6")
async def test_a_peek_frame_does_not_disturb_a_running_engine(b):
    """isa-v1: "A PEEK to a running engine reads nothing: PTR and the read-back register stay, and the engine goes on
    executing its program word for word, at its speed." The engine moves a pad at every tick, so a word read late,
    lost or taken from PTR would show. Between the frames to it, another engine's memory is read."""
    other = [b.rng.getrandbits(16) for _ in range(32)]
    for div in (1, 2, 3):
        await b.reset()
        await b.load(1, other)
        await b.cfg(1, PTR, 0)
        await b.load(0, WALK, clkdiv=div)
        await b.cfg(0, PTR, 5)
        t = await b.go(0, div)
        register = 0
        for k in range(24):
            expect(await peek(b, 0, gap=4 + k % 7), register, f"CLKDIV {div}: reply of PEEK {k} to the running engine")
            expect(await peek(b, 1, gap=4 + k % 5), register, f"CLKDIV {div}: reply of PEEK {k} to the stopped one")
            register = other[k]
        await b.clock(64 * div + 8)                                 # once round after the last of them
        for e in range(t, b.n + 1):
            expect(b.trace[e][0] & 3, walked(1 + (e - t) // div), f"CLKDIV {div}: pads at edge {e - t} of the run")
        await b.ctrl(0, 0)
        expect(await words_back(b, 1, 0, 3), other[:3], "the other engine's memory afterwards")
        expect(await peek(b, 0), other[3], "the first PEEK to the engine once it is stopped")
        expect(await peek(b, 0), WALK[5], "its PTR stayed at 5 while it ran")
        expect(await peek(b, 0), WALK[6], "and goes on from there")


@promise("Q11", "Q10", "Q2", "B4")
async def test_a_peek_changes_nothing_in_a_stopped_engine(b):
    """isa-v1: "A PEEK changes nothing in the memory and nothing in the engine. The rule of "Program memory of 256
    words" holds after it: an engine started by the next frame executes the word at PC."

    The program of test_a_stop_at_any_tick_changes_nothing is stopped at each of its ticks. Two words are read back
    from somewhere else, and the next frame sets RUN: the run goes on as if nothing had happened."""
    words = halted([WAIT(1, 1), SET(X, 0x2B), MOV(ISR, X, INVERT), SET(Y, 0x4E), CRC_ONES(), CRC(FROM_ISR), PULL(3),
                    PUSH(), MOV(ISR, OSR, INVERT, 2), CRC(FROM_ISR, 1), OUT(8, 3), SETP(0, 1, 4), IN(8, 3),
                    JMP(15, X_DEC, 1), NOP, SETP(0, 0), JMP(18, Y_DEC), NOP, *DUMP, SETP(1, 1), SETP(1, 0)])
    await b.load(0, words, poly=0xA001)
    b.inputs_to(0x0500)
    b.pin(1, 0)
    await b.go(0)
    await b.clock(4)
    await b.ctrl(0, 0)                                              # stopped in its WAIT
    before = await b.send(STATUS, 0)
    expect(before.status, STALLED | TX_EMPTY, "the status of the engine stopped in its WAIT")
    expect(await words_back(b, 0, 4, 2), words[4:6], "two words read back from it")
    after = await b.send(STATUS, 0)
    expect((after.status, after.head), (before.status, before.head), "its status after three PEEK frames")
    length, reference = 44, None
    for stop in (None, None, *range(length)):                       # the first time only leaves the pads as the last
        b.pin(1, 0)
        await b.go(0)
        await b.push(0, 0x9C)
        e = b.n + 220
        b.release(1, 1, e)                                          # word 0 completes at edge e
        if stop is None:
            await b.until(e + length + 1)
            reference = b.rows(e, e + length)
            expect(dumped(b, e + 27), (0xE0, 0x2A, 0x4D, 0x1D, 0xCFFE), "the registers of the run without a stop")
        else:
            at = (7 * stop + 3) % 30
            await b.until(e + stop - 192)
            r = await b.ctrl(0, 0)
            expect(r.edge, e + stop, "the bench's own sums")
            await b.cfg(0, PTR, at)
            got = [await peek(b, 0, b.rng.randrange(8), 0x9C00 | b.rng.getrandbits(8)) for _ in range(3)]
            again = await b.ctrl(0, RUN)                            # the frame after the last PEEK
            await b.until(again.edge + length)
            expect(got[1:], words[at:at + 2], f"the two words read back at tick {stop}")
            expect(b.rows(e, e + stop), reference[:stop + 1], f"up to a stop at tick {stop}")
            expect(set(b.rows(e + stop, again.edge)), {reference[stop]}, f"while stopped at tick {stop}")
            expect(b.rows(again.edge, again.edge + length - stop), reference[stop:], f"after the PEEKs at tick {stop}")
        r = await b.pop(0)
        expect((r.status & RX_VALID, r.head), (RX_VALID, 0xD4), "the byte pushed")
        r = await b.send(STATUS, 0)
        expect(r.status & (RX_VALID | TX_EMPTY), TX_EMPTY, "the FIFOs after the run")


@promise("Q7", "Q5", "C18")
async def test_a_peek_frame_that_is_cut_off(b):
    """isa-v1: "A frame that is cut off after its 8th bit still returns it, and reads nothing." A frame with more than
    24 clocks reads one word, as "clocks beyond 24 are ignored" says of every frame."""
    words = [0xA5C3, 0x1234, 0x0FF0, 0x8001, 0x5A5A, 0x3C3C]
    await b.load(1, words)
    await b.cfg(1, PTR, 0)
    expect(await peek(b, 1), 0, "the register after reset")         # reads word 0
    whole = [0x6DA5C3 >> 23 - k & 1 for k in range(24)]
    for clocks in range(24):
        for eng in (1, 2):
            r = await b.frame(PEEK << 21 | eng << 19 | b.rng.getrandbits(19), clocks=clocks, check=False)
            expect(r.bits, whole[:clocks], f"MISO in a PEEK frame to engine {eng} of {clocks} clocks")
    expect(await peek(b, 1), words[0], "the register after the frames that were cut off")   # reads word 1
    expect(await peek(b, 1), words[1], "PTR did not move in them")                          # reads word 2
    r = await b.frame(PEEK << 21 | 1 << 19, clocks=31, tail=[1] * 7, check=False)           # reads word 3, once
    expect((r.id, r.status << 8 | r.head), (0x6D, words[2]), "the reply of a PEEK frame of 31 clocks")
    expect(await peek(b, 1), words[3], "the word that the frame of 31 clocks read")         # reads word 4
    expect(await peek(b, 1), words[4], "and it read one word, not two")


@promise("Q12", "Q1", "R2", "R4")
async def test_reset_clears_the_read_back_register(b):
    """isa-v1: "Reset clears the register, also when it comes in the clocks between a PEEK's command edge and the
    word's arrival."; the word is there "no later than four clocks after the command edge". The reset clock is the
    command edge of a PEEK or one of the five edges after it. Program memory keeps its words."""
    words = [0x1111, 0x2222, 0x4444, 0x8888]
    await b.load(2, words)
    for after in range(6):
        await b.cfg(2, PTR, 2)
        await peek(b, 2)                                            # the register holds word 2
        r = b.next_frame()
        b.at(r.edge + after - 1, b.reset_to, 0)                     # low at that edge and at no other
        b.at(r.edge + after, b.reset_to, 1)
        await b.send(PEEK, 2, 0, 0, check=False, hold=4 if after else 3, gap=12 + after)    # would read word 3
        got = [await peek(b, 2) for _ in range(3)]                  # PTR is 0 after a reset
        expect(got, [0, words[0], words[1]], f"replies after a reset {after} clocks after a PEEK's command edge")


# ======================================================================================================= the fallback


@promise("Z6", "Z10", "Z3", "Z1", "G3", "K1")
async def test_fallback_shows_the_copy_in_all_eight_pages(b):
    """isa-v1, Engine 0 without its macro: "With FALLBACK = 1 the word engine 0 executes at PC is the word of the copy
    at PC bits 4:0. PC, START, LAST, PTR and the target of JMPF are 8 bits as always, so each of the seven pages above
    the first shows the copy once more."; "PEEK reads the macro, whatever FALLBACK is."

    Each of the 256 words raises one of 22 pads. No word above the first page raises the pad of the word of the copy
    that takes its place, and no two neighbours occur twice in the same order. From every START the pads that go up
    name the first three words that ran: with FALLBACK those of the copy, without it those of the macro. For every
    other START the second word is the last word, so that word 0 follows it."""
    all_pads = [*range(7), *range(8, 23)]                           # bits of uo_out, then uio_out, then uio_oe
    table, marks, used = random.Random(5), [0], set()
    for k in range(1, 256):
        marks.append(table.choice([m for m in range(22) if m != marks[-1] and (m, marks[-1]) not in used
                                   and (k < 32 or m != marks[k % 32])]))
        used.add((marks[-1], marks[-2]))
    assert all(marks[k] != marks[k % 32] for k in range(32, 256)) and marks[31] != marks[0], "two places look the same"
    program = [SETP_DIR(all_pads[k] - 8, 1) if all_pads[k] > 15 else SETP(all_pads[k], 1) for k in marks]
    await b.load(0, program)

    def raised(start, last, size):
        """The pads after no word, one, two and three from that START, in a memory of that size."""
        pc, rows = start, [0]
        for _ in range(3):
            rows.append(rows[-1] | 1 << all_pads[marks[pc % size]])
            pc = 0 if pc == (last or 63) else (pc + 1) % 256        # PC has 8 bits with FALLBACK too
        return rows

    order = b.rng.sample(range(256), 256)
    for start in order:
        await b.reset()                                             # pads low, FALLBACK 0; both memories stay
        last = (start + 1) % 256 if start % 2 else 255              # the last word is the second, or far away
        await b.cfg(0, START, LAST(last, start))
        await b.cfg2(0, FALLBACK, 1)
        t = await b.go(0)
        up = [uo | uio << 8 | oe << 16 for uo, uio, oe in b.rows(t - 1, t + 2)]
        expect(up, raised(start, last, 32), f"pads up to the third word from START = {start}, with FALLBACK")
    for start in [31, 32, 63, 255, *order[:28]]:
        await b.reset()
        last = (start + 1) % 256 if start % 2 else 255
        await b.cfg(0, START, LAST(last, start))
        t = await b.go(0)
        up = [uo | uio << 8 | oe << 16 for uo, uio, oe in b.rows(t - 1, t + 2)]
        expect(up, raised(start, last, 256), f"pads up to the third word from START = {start}, after a reset")
    await b.reset()
    await b.cfg2(0, FALLBACK, 1)
    for at in (0, 30, 40, 200, 254):
        expect(await words_back(b, 0, at, 3), [program[(at + k) % 256] for k in range(3)],
               f"words {at} to {at + 2} of the macro read back with FALLBACK = 1")


def shows(v, at=0):
    """Four words that put v on the uio_out bus and stay. The jump is good in every page."""
    return [SET(X, v), MOV(OSR, X), SHOW, JMP((at + 3) % 32)]


@promise("Z3", "Z4", "Z5", "Z2", "W7")
async def test_fallback_is_taken_only_while_engine_0_is_stopped(b):
    """isa-v1: "FALLBACK is bit 0 of register 7 of engine 0's second bank (host command 6, CFG2). It is 0 after reset
    and unchanged by CLR. A write takes effect only while engine 0 is stopped (RUN = 0 at the command edge); a write to
    a running engine 0 is ignored. Bits 15:1 are ignored. Engines 1 to 3 have no copy and no such bit."; "Like the
    macro, the copy has no reset".

    Every engine has one program at word 0 and another at word 32, and starts at word 32. An engine that executes its
    macro shows the second, engine 0 from its copy the first."""
    low, high = (0x51, 0x52, 0x53, 0x54), (0x61, 0x62, 0x63, 0x64)

    async def setup():
        for eng in range(4):
            await b.cfg(eng, START, 32)

    async def shown(eng):
        """Start the engine anew, stop it, and say which program ran."""
        t = await b.go(eng)
        await b.until(t + 4)
        await b.ctrl(eng, 0)
        return b.bus(t + 2)

    for eng in range(4):
        await b.load(eng, shows(low[eng]))
        await b.load(eng, shows(high[eng]), at=32)
    await setup()
    expect(await shown(0), high[0], "engine 0 after reset: FALLBACK is 0")
    await b.ctrl(0, RUN)
    await b.cfg2(0, FALLBACK, 1)                                    # RUN = 1 at this command edge
    expect(await shown(0), high[0], "after a write of 1 to a running engine 0")
    await b.cfg2(0, FALLBACK, 1)
    expect(await shown(0), low[0], "after a write of 1 to the stopped engine 0")
    await b.ctrl(0, RUN)
    await b.cfg2(0, FALLBACK, 0)
    expect(await shown(0), low[0], "after a write of 0 to a running engine 0")
    await b.ctrl(0, CLR)
    expect(await shown(0), low[0], "after CLR")
    await b.cfg2(0, FALLBACK, 0xFFFE)
    expect(await shown(0), high[0], "after a write of FFFE: bit 0 is 0")
    await b.cfg2(0, FALLBACK, 0xFFFF)
    expect(await shown(0), low[0], "after a write of FFFF")
    for reg in range(3, 7):                                         # FALLBACK is 1: nothing else clears it
        await b.cfg2(0, reg, 0)                                     # (1 and 2 are the line unit's since 2026-12-31)
    for eng in (1, 2, 3):
        await b.cfg2(eng, FALLBACK, 0)
    expect(await shown(0), low[0], "after writes of 0 to the reserved registers and to the other engines")
    for eng in (1, 2, 3):
        expect(await shown(eng), high[eng], f"engine {eng} while FALLBACK is 1 for engine 0")
    await b.cfg2(0, FALLBACK, 0)
    for reg in range(3, 7):                                         # FALLBACK is 0: nothing else sets it
        await b.cfg2(0, reg, 1)
    for eng in (1, 2, 3):
        await b.cfg2(eng, FALLBACK, 1)
    expect(await shown(0), high[0], "after writes of 1 to the reserved registers and to the other engines")
    for eng in (1, 2, 3):
        expect(await shown(eng), high[eng], f"engine {eng} after a write of 1 to register 7 of its second bank")
    await b.cfg2(0, FALLBACK, 1)
    expect(await shown(0), low[0], "after a write of 1 again")
    await b.reset()
    await setup()
    expect(await shown(0), high[0], "after a reset: FALLBACK is 0, and the macro has its words")
    await b.cfg2(0, FALLBACK, 1)
    expect(await shown(0), low[0], "after a reset and a write of 1: the copy has its words")


@promise("Z4", "Z6")
async def test_fallback_changed_in_the_middle_of_a_program(b):
    """isa-v1: "A write takes effect only while engine 0 is stopped"; "the word engine 0 executes at PC is the word of
    the copy at PC bits 4:0". The document does not say that such a write leaves PC, the delay counter and the status
    alone; this test reads it so, since it names nothing that the write changes but FALLBACK. Engine 0 is stopped
    while it waits at word 33, or in the delay behind word 32, and goes on without CLR."""
    for back in (False, True):
        await b.reset()
        b.pin(1, 0)
        await place(b, 0, {0: SETP(4, 1), 1: WAIT(1, 1), 2: SETP(3, 1), 3: JMP(3),
                           32: SETP(0, 1), 33: WAIT(1, 1), 34: SETP(2, 1), 35: JMP(3)})
        await b.cfg(0, START, 32)
        if back:
            await b.cfg2(0, FALLBACK, 1)
        t = await b.go(0)
        await b.until(t + 6)
        expect(pads(b), 1 << 4 if back else 1 << 0, "the first word, and then the wait")
        await b.ctrl(0, 0)
        before = await b.send(STATUS, 0)
        expect(before.status, STALLED | TX_EMPTY, "the status of the engine stopped in its WAIT")
        await b.cfg2(0, FALLBACK, 0 if back else 1)
        after = await b.send(STATUS, 0)
        expect(after.status, before.status, "its status after the write to FALLBACK")
        b.pin(1, 1)
        await b.ctrl(0, RUN)
        await b.clock(8)
        expect(pads(b), 1 << 4 | 1 << 2 if back else 1 << 0 | 1 << 3,
               "the word after the wait comes from the memory that FALLBACK names now")
    # In a delay. The four runs have the same frames, so the second word comes at the same clock in all of them.
    times = []
    for back, change in ((0, 0), (0, 1), (1, 0), (1, 1)):
        await b.reset()
        await place(b, 0, {0: SETP(4, 1, 5), 1: SETP(3, 1), 2: JMP(2), 32: SETP(0, 1, 5), 33: SETP(2, 1), 34: JMP(2)})
        await b.cfg(0, START, 32)
        await b.cfg(0, CLKDIV, 40)
        await b.cfg2(0, FALLBACK, back)
        t = await b.go(0, 40)                                       # the second word is due 240 clocks after t
        r = await b.ctrl(0, 0)
        assert t + 80 < r.edge < t + 200, "the bench's own sums: the stop is to come inside the delay"
        await b.cfg2(0, FALLBACK, back ^ change)
        await b.ctrl(0, RUN)
        await b.clock(400)
        first, second = (4 if back else 0), (3 if back ^ change else 2)
        ups = {k: b.changes(k, t - 1) for k in (0, 2, 3, 4) if b.changes(k, t - 1)}
        expect(sorted(ups), sorted([first, second]), f"the pads that went up, FALLBACK {back} and then {back ^ change}")
        expect(ups[first], [(t, 1)], "the first word")
        times.append(ups[second][0][0] - t)
    expect(times, [times[0]] * 4, "the clock of the second word after the delay, in the four runs")


@promise("Z1", "Z2", "Z9", "R5", "B4")
async def test_a_word_goes_into_both_memories(b):
    """isa-v1: "A PROG word to engine 0 with PTR below 32 is written to the macro and to the flip-flop copy, whatever
    FALLBACK is. With PTR at 32 or above it is written to the macro alone."; "a PROG word at the first reset edge is
    still written to both"; "A word loaded where PC stands is the one executed, as with the macro." """
    async def raised(start, back):
        """Pads low, then run from that word with or without FALLBACK. The pads that went up."""
        await b.reset()
        await b.cfg(0, START, start)
        await b.cfg2(0, FALLBACK, int(back))
        await b.go(0)
        await b.clock(6)
        return pads(b)

    for loaded_with in (0, 1):                                      # FALLBACK while the words go in
        await b.reset()
        await place(b, 0, {5: SETP(0, 1), 6: JMP(6), 37: SETP(1, 1), 38: JMP(6)})
        await b.cfg2(0, FALLBACK, loaded_with)
        await place(b, 0, {5: SETP(2, 1), 37: SETP(3, 1)})
        what = f"loaded with FALLBACK = {loaded_with}"
        expect(await raised(5, True), 1 << 2, f"the copy's word 5, {what}")
        expect(await raised(5, False), 1 << 2, f"the macro's word 5, {what}")
        expect(await raised(37, True), 1 << 2, f"word 37 with FALLBACK is the copy's word 5, {what}")
        expect(await raised(37, False), 1 << 3, f"the macro's word 37, {what}")
    # A word loaded where PC stands, with FALLBACK: PC, and the word of the copy that it shows.
    for pc, at in ((1, 1), (31, 31), (40, 8), (255, 31)):
        await b.reset()
        await place(b, 0, {at: JMP(at), (at + 1) % 32: JMP((at + 1) % 32)})
        await b.cfg(0, START, pc)
        await b.cfg2(0, FALLBACK, 1)
        t = await b.go(0)
        await b.until(t + 5)                                        # it turns in that word
        await b.ctrl(0, 0)
        await b.cfg(0, PTR, at)
        await b.send(PROG, 0, 0, SETP(1, 1))
        r = await b.ctrl(0, RUN)                                    # the next frame; no CLR, so PC is where it was
        await b.clock(6)
        expect(b.changes(1, t), [(r.edge + 1, 1)], f"PC = {pc}, word {at} of the copy loaded: the first tick after RUN")
    # A PROG word at the first reset edge, as in the test of that sentence, and then executed from the copy.
    for edge, written in ((3, True), (2, False)):
        await b.reset()
        await b.load(0, [JMP(5), NOP, NOP, NOP, NOP, SETP(0, 1), SETP(1, 1), JMP(7)])
        await b.cfg(0, PTR, 5)
        r = b.next_frame()
        b.at(r.last + edge - 1, b.reset_to, 0)                      # low at that edge of the 24th bit and at no other
        b.at(r.last + edge, b.reset_to, 1)
        await b.send(PROG, 0, 0, SETP(2, 1), hold=edge, gap=12)
        await b.cfg2(0, FALLBACK, 1)
        await b.ctrl(0, RUN)
        await b.clock(8)
        expect(pads(b), 6 if written else 3, f"pads set by words 5 and 6 of the copy, reset at edge {edge}")


@promise("Z7", "Z8", "K1", "K3")
async def test_a_program_in_the_first_page_runs_the_same(b):
    """isa-v1: "A program whose PC stays in the first page runs clock for clock as it runs from the macro. One that
    runs on past word 31 does not: from the macro it goes on to word 32, from the copy it is at the copy's first word
    again. LAST = 31 makes both go back to word 0." """
    words = halted([WAIT(1, 1), SET(X, 0x2B), MOV(ISR, X, INVERT), SET(Y, 0x4E), CRC_ONES(), CRC(FROM_ISR), PULL(3),
                    PUSH(), MOV(ISR, OSR, INVERT, 2), CRC(FROM_ISR, 1), OUT(8, 3), SETP(0, 1, 4), IN(8, 3),
                    JMP(15, X_DEC, 1), NOP, SETP(0, 0), JMP(18, Y_DEC), NOP, *DUMP, SETP(1, 1), SETP(1, 0)])
    assert len(words) == 32
    await b.load(0, words, poly=0xA001)
    b.inputs_to(0x0500)
    length, runs = 44, []
    for back in (0, 0, 1, 0, 1):                                    # the first time only leaves the pads as the others
        await b.ctrl(0, 0)
        await b.cfg2(0, FALLBACK, back)
        b.pin(1, 0)
        await b.go(0)
        await b.push(0, 0x9C)
        e = b.n + 220
        b.release(1, 1, e)
        await b.until(e + length + 1)
        waiting = await b.send(STATUS, 0)
        r = await b.pop(0)
        runs.append((b.rows(e, e + length), dumped(b, e + 27), waiting.status, r.status, r.head))
    expect(runs[1][1:], ((0xE0, 0x2A, 0x4D, 0x1D, 0xCFFE), RX_VALID | RUNNING | TX_EMPTY, RX_VALID | RUNNING | TX_EMPTY,
                         0xD4), "registers, status and the byte of the run from the macro")
    for k in (2, 3, 4):
        expect(runs[k], runs[1], f"run {k}, FALLBACK = {k % 2}: every clock, the registers, the status and the byte")
    # A program that runs on past word 31.
    await b.reset()
    await b.load(0, [SETP(0, 1), SETP(0, 0), *[NOP] * 30, SETP(1, 1), *[NOP] * 31])
    pulse = lambda t, ticks: [(t + k + d, 1 - d) for k in ticks for d in (0, 1)]    # noqa: E731
    for back, last, pad0, pad1 in ((0, 0, (0, 64), [32]), (1, 0, (0, 32, 64), []),
                                   (0, 31, (0, 32, 64), []), (1, 31, (0, 32, 64), [])):
        await b.reset()
        await b.cfg(0, START, LAST(last))
        await b.cfg2(0, FALLBACK, back)
        t = await b.go(0)
        await b.until(t + 70)
        await b.ctrl(0, 0)
        what = f"FALLBACK = {back}, LAST = {last or 63}"
        expect(b.changes(0, t, t + 70), pulse(t, pad0), f"pad 0, which word 0 raises and word 1 lowers, {what}")
        expect(b.changes(1, t, t + 70), [(t + k, 1) for k in pad1], f"pad 1, which word 32 of the macro raises, {what}")


# ================================================================================================= everything at once


def random_word(rng):
    """Any instruction whose meaning the document leaves in no doubt, with fewer stalls and jumps than pure chance
    has. As in test_spec_only_chip.py."""
    op = rng.choice([0, 0, 1, 2, 2, 3, 3, 3, 4, 5, 5, 6, 6, 6, 7, 7, 8, 9, 9, 10, rng.randrange(16)])
    arg = rng.getrandbits(8)
    if op == 10:
        return 10 << 12 | rng.getrandbits(12)                       # JMPF: any condition, any word, bit 8 as it comes
    if op == 1:
        arg &= 0x8F
        if arg & 15 in HOST:
            arg |= 8                                                # not the host's pins, which rest for long
    if op == 2 and not arg & 0x80:
        n = arg & 7 or 8
        arg = arg & 0x87 | min(arg >> 3 & 15, 16 - n) << 3          # no pin beyond 15
    if op in (4, 5) and rng.random() < 0.7:
        arg &= 0x7F                                                 # NOBLOCK
    return word(op, arg, rng.choice([0, 0, 0, 0, 1, 2, rng.randrange(16)]))


@promise("Q1", "Q2", "Q4", "Q5", "Q6", "Q7", "Q10", "Q11", "Z1", "Z3", "Z4", "Z5", "Z6", "Z10")
async def test_random_programs_with_read_back_and_fallback(b):
    """Four engines with random programs, random pins and a random host that also reads memory back and turns
    FALLBACK on and off, compared after every clock with spec_chip.py. SPEC_ONLY_ROUNDS and SPEC_ONLY_SEED make the
    run longer or another. All 256 words of each engine are written first, so no word that is read back or executed
    is undefined."""
    rounds, seed = int(os.environ.get("SPEC_ONLY_ROUNDS", "2")), int(os.environ.get("SPEC_ONLY_SEED", "1"))
    rng, twin, log = random.Random(seed + 1000), Chip(), []
    free = [k for k in range(16) if k not in HOST]

    def compare():
        now = b.before[b.n]
        twin.clock(b.rst_n, now & 255, now >> 8)
        got, want = b.trace[b.n], twin.outputs()
        # the document does not say how soon MISO falls after CS rises
        if now >> CS & 1 and not b.before[b.n - 3] >> CS & 1:
            got, want = [(uo & 0x7F, uio, oe) for uo, uio, oe in (got, want)]
        if got != want:
            engines = [(e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.delay, e.count, e.clkdiv, e.run,
                        e.stalled) for e in twin.engines]
            raise AssertionError(f"seed {seed}, edge {b.n}: uo, uio, oe are {got}, the second model says {want}. "
                                 f"Last host commands: {log[-6:]}. The second model's engines: {engines}; FALLBACK "
                                 f"{twin.engines[0].fallback}, read-back register {twin.readback:04X}")
        for _ in range(3):
            if rng.random() < 0.05:
                b.pin(rng.choice(free), rng.getrandbits(1))

    async def host(cmd, eng, reg, data, **timing):
        log.append(f"{b.n}: cmd {cmd} engine {eng} reg {reg} data {data:04X} {timing or ''}")
        await b.send(cmd, eng, reg, data, check=False, **timing)

    await b.reset()                                                 # both start from here
    b.every = compare
    await b.reset()
    for turn in range(rounds):
        for eng in range(4):
            await host(CFG, eng, CTRL, 0)
            await host(CFG, eng, PTR, rng.randrange(256))
            for _ in range(64 if turn else 256):
                await host(PROG, eng, 0, random_word(rng))
        for _ in range(400):
            eng = rng.randrange(4)
            timing = {}
            if rng.random() < 0.3:
                timing = dict(high=rng.randrange(4, 8), low=rng.randrange(4, 9), lead=rng.randrange(4, 7),
                              hold=rng.randrange(4, 7),
                              gap=rng.randrange(4, 30))
            pick = rng.random()
            if pick < 0.20:
                await host(HOST_PUSH, eng, 0, rng.getrandbits(8), **timing)
            elif pick < 0.34:
                await host(POP, eng, 0, 0, **timing)
            elif pick < 0.40:
                await host(STATUS, eng, 0, 0, **timing)
            elif pick < 0.52:
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN | CLR, RUN | CLR, RUN | CLR_OVF, rng.randrange(8)]),
                           **timing)
            elif pick < 0.57:
                reg, bits = rng.choice([(START, 8), (SHIFT, 2), (JMPPIN, 4), (LINK, 3), (POLY, 16), (PTR, 8)])
                await host(CFG, eng, reg, rng.getrandbits(bits), **timing)
            elif pick < 0.60:                                       # LAST: near where the engine may be, or any
                end = rng.choice([0, 31, 255, rng.randrange(256), twin.engines[eng].pc])
                await host(CFG, eng, START, LAST(end, rng.randrange(256)), **timing)
            elif pick < 0.66:                                       # the second bank, to an engine as it is
                await host(CFG2, eng, rng.choice([POLYH, FALLBACK, FALLBACK, rng.randrange(8)]),
                           rng.choice([0, 1, 1, 1 << rng.randrange(16), rng.getrandbits(16)]), **timing)
            elif pick < 0.72:                                       # FALLBACK the way a host sets it: stop, write, go
                await host(CFG, 0, CTRL, 0, **timing)
                await host(CFG2, 0, FALLBACK, rng.choice([0, 1, 1, rng.getrandbits(16)]), **timing)
                await host(CFG, 0, CTRL, rng.choice([RUN, RUN, RUN | CLR]), **timing)
            elif pick < 0.82:                                       # read back: stop, some frames, go on
                await host(CFG, eng, CTRL, 0, **timing)
                if rng.random() < 0.7:
                    await host(CFG, eng, PTR, rng.randrange(256), **timing)
                for _ in range(rng.randrange(1, 5)):
                    await host(PEEK, rng.choice([eng, eng, eng, rng.randrange(4)]), rng.randrange(8),
                               rng.getrandbits(16), **timing)
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN, RUN | CLR]), **timing)
            elif pick < 0.88:                                       # a PEEK to an engine as it is
                await host(PEEK, eng, rng.randrange(8), rng.getrandbits(16), **timing)
            elif pick < 0.91:                                       # another speed, by the document's first recipe
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, CLKDIV, rng.choice([0, 1, 2, 3, 4, 7, 19, rng.randrange(300)]), **timing)
                await host(CFG, eng, CTRL, RUN | CLR, **timing)
            elif pick < 0.95:
                await host(PROG, eng, 0, random_word(rng), **timing)     # nothing happens if it runs
            elif pick < 0.98:                                       # a frame of any command that is cut off
                await host(rng.choice([PEEK, PEEK, rng.randrange(8)]), eng, 0, rng.getrandbits(16),
                           clocks=rng.randrange(24), **timing)
            elif pick < 0.99:                                       # command 7 with reg 7: a PC frame changes nothing
                rng.randrange(8)                                    # (until 2026-12-31 it was reserved, with any reg)
                await host(7, eng, 7, rng.getrandbits(16), **timing)
            else:
                await b.reset(rng.choice([1, 2]), 8)
    b.every = None
