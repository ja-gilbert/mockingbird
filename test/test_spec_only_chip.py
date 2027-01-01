"""Chip tests written from the specification alone.

Written by Claude on 2026-12-28 from docs/isa-v0.md, docs/isa-v1.md and docs/info.md at main c12d17c. The RTL, the
Python model, the existing tests and the proofs were not opened until this file was frozen, so every expected value
here comes from a sentence of the documents and not from what the chip does. Each test names the sentences it
checks by their numbers in promises.md and quotes the ones it leans on.

Everything goes through the pins: host frames in, pads and replies out. Times are edges of the core clock (see
spec_bench.py); "edge 0" is the first one that samples SCK high for a bit, as in isa-v1, "Host port timing".

Changed by Claude on 2026-12-30 for the chip with its program memory in macros (ID byte 0x6D), from docs/isa-v1.md
as it stands on the branch isa/sram, without opening that branch's src/, mockingbird/ or its other tests. With only
the ID changed, 73 of the 81 tests passed on that chip. Ten were rewritten because their sentence had changed, three
of which had passed all the same: the load pointer, config bits without a name, reserved opcodes, the tick and delay
of every instruction, what leaves the CRC register alone, CRC ZEROS and ONES (now with SWAP), host commands 6 and 7,
jumps and pages, START, and the random run against the second model. The eighth test that failed, that of the data
sheet's example, was right: docs/info.md still printed the replies with the old ID, and is corrected. Six are new,
for the sections of 2026-12-29: the last word (two), the far jump, a word loaded where PC stands, PROG frames to a
running engine, and a published CRC of 32 bits. By then the session had read the RTL of the chip before this one
(tag chip-v1), so for the new chip this is the reading of someone who has not seen its RTL, but has seen its
predecessor's. The file as it was frozen on 2026-12-28 is in the history of main.

Not in this file: host command 5 (PEEK) and register 7 of engine 0's second bank (FALLBACK), which the sections of
2026-12-30 added. No test here sends a whole frame with either. test_spec_only_readback.py holds those two
sections, and the second model has them since then.

Changed by Claude on 2026-12-30 for the section "WAIT with a limit", which docs/isa-v1.md gets on 2026-12-31 and
which makes bit 6 of a WAIT word LIMIT. One test changed: test_wait_for_every_input set bits 6:4 of its WAIT words
to show that they are ignored, and now sets bits 5:4, the two that stay ignored. No other test here has a WAIT word
with one of the three bits set. The change was made from the section's text, when no RTL for it existed.

Changed by Claude on 2026-12-31 for the section "Frame memory", which makes host command 7 the MEM frame. Two
places sent a whole frame with command 7 to see that it did nothing: the test of commands 6 and 7, which is now
the test of command 6 alone, and one line of the random run, which now sends command 7 with reg 7, the frame
that returns an engine's program counter and changes nothing. The frame memory's own tests are in
test_spec_only_frame.py. The change was made from the section's text, when no RTL for it existed.
test_spec_only_wait.py holds that section, and the second model has the limit since then.

Changed by Claude on 2026-12-31 for the section "Line unit", which makes opcodes 11, 12 and 13 the instructions
RECV, SEND and CRCB and registers 1 and 2 of engine 0's second bank LINEDIV and LINECFG. Four tests quoted a
sentence that the section rewrites in place, and each now quotes it as it reads: the one on the tick and delay of
every instruction (opcodes 14 and 15 in place of 11 to 15, and a SEND, which without the unit completes at once),
the one on reserved opcodes (14 and 15), the one on command 6 (the sentence alone; it wrote engine 1's bank and
still does), and the one on what leaves the CRC register alone (opcodes 12, 14 and 15). The random run is as it
was: it draws any opcode and writes registers 0 to 6 of engine 0's second bank, so it now meets the three
instructions and turns the unit on with any LINEDIV, which the section allows ("Every value of LINEDIV follows
these rules"). The line unit's own tests are in test_spec_only_line.py. The change was made from the section's
text, without opening the design note or the pack of that change and without a result of any RTL of it.
"""

import os
import random

from spec_bench import *  # noqa: F403  the instructions, the frame driver and the names of the document
from spec_bench import RX_OVF as OVF
from spec_chip import Chip

F = 0xFF

# The registers one after the other on the uio_out bus: OSR, X, Y, ISR, CRCL, CRCH at ticks 0, 2, 4, 6, 8, 10.
DUMP = [SHOW, MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, MOV(OSR, ISR), SHOW, MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW]


def dumped(b, edge, div=1):
    """What DUMP showed when its first word executed at that edge: osr, x, y, isr, crc."""
    osr, x, y, isr, low, high = (b.bus(edge + 2 * k * div) for k in range(6))
    return osr, x, y, isr, low | high << 8


# The same and the upper half of the CRC register: "Compare CRCL and CRCH, `CRC SWAP`, compare again."
SHOW_CRC = [MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW, CRC_SWAP(), MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW]
DUMP32 = [*DUMP[:7], *SHOW_CRC]


def shown_crc(b, edge):
    """What SHOW_CRC showed of the register as it stood before, when its first word executed at that edge."""
    return sum(b.bus(edge + k) << 8 * i for i, k in enumerate((1, 3, 6, 8)))


def dumped32(b, edge):
    """What DUMP32 showed when its first word executed at that edge: osr, x, y, isr, all 32 bits of crc."""
    return *dumped(b, edge)[:4], shown_crc(b, edge + 7)



async def patch(b, eng, old, new):
    """Turn the program of a stopped engine into another of the same length, writing only the words that differ."""
    assert len(old) == len(new)
    for at, (was, word) in enumerate(zip(old, new)):
        if was != word:
            await b.cfg(eng, PTR, at)
            await b.send(PROG, eng, 0, word)


# ============================================================================================================== reset


async def registers_are_reset(b, eng):
    """Every register that a program or the host can see is 0. Starts with RUN alone, because CLR would clear them."""
    r = await b.send(STATUS, eng)
    expect((r.id, r.status, r.head), (0x6D, TX_EMPTY, 0), f"reply for engine {eng} after a reset")
    b.inputs_to(0x0001)                                             # input 0 high: JMPPIN = 0 looks there
    for w in halted([
            # Each register inverted (FF if it was 0) and then the zeros that OUT leaves behind.
            *(w for reg in (OSR, ISR, X, Y, CRCL, CRCH) for w in (MOV(OSR, reg, INVERT), SHOW, SHOW)),
            SETP(eng, 1), SET(X, 1), MOV(OSR, X), OUT(eng, 1),      # 18: OUT_RIGHT = 0 sends OSR[7], a 0
            MOV(ISR, NULL), IN(0, 1), MOV(OSR, ISR), SHOW,          # 22: IN_RIGHT = 0 puts the bit into ISR[0]
            JMP(28, PIN_1), SETP(eng, 1), CRC_ONES(),               # 26: JMPPIN = 0, so word 27 is skipped
            MOV(OSR, CRCL, INVERT), SHOW, MOV(OSR, CRCH, INVERT), SHOW,     # 29: POLY = 0, so ONES loads 0
            SETP(eng, 1), PUSH()]):                                 # 33
        await b.send(PROG, eng, 0, w)                               # PTR is 0: nobody sets it here
    r = await b.ctrl(eng, RUN)
    t = r.edge + 1                                                  # CLKDIV is 0: a tick every clock, the first at once
    await b.until(t + 40)
    for k, name in enumerate(("OSR", "ISR", "X", "Y", "CRC low", "CRC high")):
        expect((b.bus(t + 3 * k + 1), b.bus(t + 3 * k + 2)), (F, 0), f"engine {eng}: ~{name}, then 0, after a reset")
    expect([b.level(eng, t + 18), b.level(eng, t + 21)], [1, 0], "OUT with OUT_RIGHT = 0 after a reset")
    expect(b.bus(t + 25), 1, "IN with IN_RIGHT = 0 after a reset")
    expect(b.level(eng, t + 30), 0, "JMP PIN with JMPPIN = 0 after a reset")
    expect((b.bus(t + 29), b.bus(t + 31)), (F, F), "CRC ONES with POLY = 0 after a reset, inverted")
    expect(b.changes(eng, t + 22), [(t + 32, 1)], "the end of the program")
    r = await b.pop(eng)                                            # not linked: the host sees the byte
    expect(r.status & (RX_VALID | TX_FULL), RX_VALID, "LINK = 0 after a reset")
    r = await b.ctrl(eng, RUN | CLR)                                # START is 0: the same program again
    await b.until(r.edge + 4)
    expect(b.bus(r.edge + 3), F, "START = 0 after a reset")
    await b.ctrl(eng, 0)
    b.inputs_to(0)


@promise("R2", "R7", "P7", "G8", "D1", "C9", "C14", "A2", "X8", "X9", "X16", power_up=True)
async def test_one_reset_clock_from_power_up(b):
    """isa-v1, Reset: "One edge with rst_n low puts everything except program memory into its reset state"; "every pin
    level and direction is 0". info.md: "Send `000000`. The reply is `6D 10 00`"."""
    await b.clock(20)
    await b.reset(clocks=1, after=0)
    edge = b.n
    await b.clock(8)
    expect(b.rows(edge, b.n, miso=True), [(0, 0, 0)] * 9, "outputs from the reset edge on")
    r = await b.frame(0x000000)                                     # CS falls 8 clocks after rst_n went high
    expect((r.id, r.status, r.head), (0x6D, 0x10, 0x00), "the first reply")
    for eng in range(4):
        await registers_are_reset(b, eng)


@promise("R2", "R4", "G8", "G13", "O1", "C15", "X8", "X16", "P7", "S1", "A4")
async def test_one_reset_clock_on_a_busy_chip(b):
    """The same from a chip on which everything is in use: every register of every engine set, FIFOs full or
    overflowing, pads high, engines stalled, links on."""
    busy = [SET(X, 16), MOV(ISR, X, INVERT), PUSH_NOBLOCK(), JMP(41, X_DEC),        # 17 pushes into 16 places
            MOV(OSR, NULL, INVERT), OUT(0, 8), MOV(OSR, NULL, INVERT), SHOW, MOV(OSR, NULL, INVERT), OUT_DIR(8, 8),
            CRC_ONES(), SET(X, 0x55), SET(Y, 0x2A), MOV(ISR, X, INVERT), MOV(OSR, Y, INVERT), WAIT(1, 1, 15)]
    for eng in range(4):
        await b.load(eng, busy, at=40, clkdiv=3, start=40, shift=3, jmppin=9, poly=0xA001)
        await b.go(eng, 3)
        for k in range(3):
            await b.push(eng, 0x81 + k)
    for eng in range(4):
        expect(await b.status(eng), RX_VALID | RUNNING | STALLED | RX_FULL | OVF, f"engine {eng} before the reset")
    for eng in range(4):
        await b.cfg(eng, LINK, LINK_ON | (eng + 1) % 4)
    expect(await b.status(0), TX_FULL | RUNNING | STALLED | OVF, "engine 0 with its links on")
    expect(b.rows(b.n, b.n), [(0x7F, F, F)], "pads before the reset")
    await b.reset(clocks=1, after=0)
    expect(b.rows(b.n, b.n, miso=True), [(0, 0, 0)], "pads at the reset edge")
    await b.clock(8)
    for eng in range(4):
        expect(await b.status(eng), TX_EMPTY, f"status of engine {eng} after the reset")
    for eng in range(4):
        await registers_are_reset(b, eng)


@promise("R1")
async def test_reset_between_two_clock_edges_does_nothing(b):
    """isa-v1, Reset: "Synchronous ... rst_n is sampled at the rising edge of the core clock.\""""
    t = await b.run(0, [SET(X, 77), SETP(0, 1), SETP(0, 0), JMP(1)])
    await b.until(t + 40)
    for e in range(b.n + 1, b.n + 30):
        for ps, level in ((2000, 0), (8000, 1), (12000, 0), (18000, 1)):        # the edge is at 10,000
            b.within(e, ps, lambda level=level: b.reset_to(level))
    await b.clock(40)
    want = [(e, int(e % 3 == (t + 1) % 3)) for e in range(t + 1, b.n + 1) if (e - t) % 3]
    expect(b.changes(0, t + 1), want, "a pad that moves all the time")
    expect(await b.status(0), RUNNING | TX_EMPTY, "status afterwards")


@promise("R3", "P7")
async def test_reset_wins_over_the_instruction_at_its_edge(b):
    """isa-v1, Reset: "Reset wins over everything else at that edge: no instruction completes"."""
    await b.load(0, halted([WAIT(1, 1), SETP(0, 1), SETP_DIR(8, 1), SETP(1, 1)]))
    for early in (0, 1, 2):
        b.pin(1, 0)
        await b.go(0)
        e = b.n + 20                                                # SETP 0 completes at e, SETP DIR at e + 1
        b.release(1, 1, e - 1)
        b.at(e + early - 1, b.reset_to, 0)
        b.at(e + early, b.reset_to, 1)
        await b.until(e + 12)
        done = [(0, 0, 0), (1, 0, 0), (1, 0, 1), (3, 0, 1)]
        want = [done[min(k, 3)] if k <= early else (0, 0, 0) for k in range(1, 12)]
        expect(b.rows(e, e + 10), want, f"pads with the reset {early} edges after the first pin write")


@promise("R3", "R8")
async def test_reset_wins_over_the_command_at_its_edge(b):
    """isa-v1, Reset: "no host command changes a register". The reset clock is edge 3 of the 24th bit, or the one
    before, and the host lets go of CS and SCK together with rst_n."""
    for early, (cmd, reg, data) in enumerate([(CFG, CTRL, RUN), (CFG, CLKDIV, 9), (CFG, START, 9), (CFG, SHIFT, 3),
                                              (CFG, JMPPIN, 3), (CFG, PTR, 9), (CFG, LINK, 5), (CFG, POLY, 0xA001),
                                              (HOST_PUSH, 0, 0x77)]):
        eng, late = early % 4, early % 2
        r = b.next_frame()
        b.at(r.edge - 1 - late, b.reset_to, 0)
        b.at(r.edge - late, b.reset_to, 1)
        await b.send(cmd, eng, reg, data, hold=3 - late, gap=12)
        await registers_are_reset(b, eng)


@promise("R4", "R5", "R8", "C4")
async def test_a_program_word_at_the_reset_edge(b):
    """isa-v1, Reset: "a PROG frame whose command edge (edge 3 above) is the first edge with rst_n low still writes its
    word at the old PTR, and PTR is then 0 like every register"."""
    old, new = SETP(0, 1), SETP(2, 1)
    await b.load(0, [JMP(5), NOP, NOP, NOP, NOP, old, SETP(1, 1), JMP(7), JMP(8)])
    for cmd, reg, running, edge, written in (
            (PROG, 0, False, 3, True), (PROG, 0, False, 2, False), (PROG, 0, False, 4, True),
            (PROG, 0, True, 3, False),                              # "only while the engine's RUN = 0"
            (CFG, POLY, False, 3, False), (CFG, CLKDIV, False, 3, False)):      # other commands with the same data
        for at, w in ((0, JMP(5)), (5, old), (6, SETP(1, 1))):
            await b.cfg(0, PTR, at)
            await b.send(PROG, 0, 0, w)
        await b.cfg(0, PTR, 5)
        await b.cfg(0, START, 8)
        await b.ctrl(0, CLR | running)
        r = b.next_frame()
        b.at(r.last + edge - 1, b.reset_to, 0)                      # low at that edge of the 24th bit and at no other
        b.at(r.last + edge, b.reset_to, 1)
        await b.send(cmd, 0, reg, new, hold=edge, gap=12)
        await b.ctrl(0, RUN)
        await b.clock(8)
        expect(b.rows(b.n, b.n), [(6 if written else 3, 0, 0)],
               f"pads set by words 5 and 6, command {cmd}, RUN = {int(running)}, reset at edge {edge}")
        await b.ctrl(0, 0)
        await b.send(PROG, 0, 0, SETP(3, 1))                        # nobody has set PTR since: word 0
        await b.go(0)
        await b.clock(8)
        expect(b.level(3, b.n), 1, "the word written through PTR = 0")
        await b.reset(clocks=50)


@promise("R6", "S3", "G3", "M16")
async def test_pc_after_reset_is_0_whatever_start_says(b):
    """isa-v1, Reset: "An engine started with RUN alone runs on from where PC stands: from word 0 after a reset,
    whatever START says by then. To start at START, write RUN | CLR.\""""
    await b.load(0, [SETP(0, 1), SETP(0, 0), JMP(2)])
    await b.load(0, [SETP(1, 1), SETP(1, 0), JMP(22)], at=20)
    await b.reset()
    await b.cfg(0, START, 20)
    r = await b.ctrl(0, RUN)
    expect(b.changes(0, r.last), [(r.edge + 1, 1), (r.edge + 2, 0)], "RUN alone after a reset: word 0")
    expect(b.changes(1, r.last), [], "RUN alone after a reset: word 20")
    r = await b.ctrl(0, RUN | CLR)
    expect(b.changes(0, r.last), [], "RUN with CLR: word 0")
    expect(b.changes(1, r.last), [(r.edge + 2, 1), (r.edge + 3, 0)], "RUN with CLR: word 20")


@promise("R8", "R7")
async def test_a_frame_cut_by_a_reset_is_lost(b):
    """isa-v1, Reset: "A frame in progress when rst_n goes low is lost ... and the host starts again from the reset
    state."  "The host holds CS high and SCK low while rst_n is low and for at least 8 core clocks after"."""
    for bits in (1, 7, 8, 9, 16, 23):
        await b.reset()
        await b.load(0, [SETP(0, 1), JMP(1)])
        await b.push(0, 0x5A)
        r = b.next_frame()
        cut = r.last - 8 * (24 - bits) + 1                          # two edges after the one that samples this bit
        b.at(cut, b.reset_to, 0)
        b.at(cut + 1, b.reset_to, 1)
        await b.send(CFG, 0, CTRL, RUN, clocks=bits, hold=2, gap=9)
        r = await b.send(STATUS, 0)
        expect((r.id, r.status, r.head), (0x6D, TX_EMPTY, 0), f"first reply after a reset inside bit {bits}")
        await b.clock(8)
        expect(b.rows(b.n, b.n), [(0, 0, 0)], "the engine has not started")


# =============================================================================================================== pins


@promise("P1", "P4", "P6", "T10", "E2", "F5", "H5", "N1", "C18")
async def test_every_input_reaches_every_engine_two_clocks_late(b):
    """isa-v0, Inputs: "a pin level present before clock edge t is seen by an instruction executing at edge t + 2 or
    later". Pins: input 0..7 is ui_in, 8..15 is uio_in; "Engine reads of inputs 5..7 return the live pin."

    One engine reads the 16 inputs one at a time, the others eight at a time, while the levels change on every clock
    and the host begins frames and gives them up."""
    one = [w for i in range(16) for w in (IN(i, 1), MOV(OSR, ISR), OUT(0, 1), NOP)]        # 64 words, back to word 0
    eight = [IN(0, 8), MOV(OSR, ISR), SHOW, IN(8, 8), MOV(OSR, ISR), SHOW, JMP(0)]
    eight_dir = [w if w != SHOW else OUT_DIR(8, 8) for w in eight]
    for a, c, d in ((0, 1, 2), (3, 2, 1)):
        starts = [await b.run(eng, words, shift=OUT_RIGHT) for eng, words in ((a, one), (c, eight), (d, eight_dir))]
        first = b.n
        b.every = lambda: b.inputs_to(b.rng.getrandbits(16))
        while b.n < first + 1300:
            high, low = b.rng.randint(4, 7), b.rng.randint(4, 7)
            await b.frame(b.rng.getrandbits(24), clocks=b.rng.randint(0, 23), high=high, low=low, check=False)
        b.every = None
        for eng, t, period in zip("abc", starts, (64, 7, 7)):
            for e in range(first + 4, b.n - 8):                      # e: the edge at which the IN completes
                k = (e - t) % period
                if eng == "a" and k % 4 == 0:
                    expect(b.level(0, e + 2), b.before[e - 2] >> k // 4 & 1, f"input {k // 4} read at edge {e}")
                if eng != "a" and k in (0, 3):
                    shown = b.trace[e + 2][1 if eng == "b" else 2]
                    expect(shown, b.before[e - 2] >> (8 if k else 0) & F, f"inputs {'8 to 15' if k else '0 to 7'}")
        for eng in (a, c, d):
            await b.ctrl(eng, 0)


@promise("P2", "P3", "P5", "F13", "F15", "T11", "T12", "A3")
async def test_setp_moves_one_pin_and_no_other(b):
    """isa-v0: "dir = 0: `out[idx] <= val`. dir = 1: `oe[idx] <= val`."; "Engine writes to output 7 are masked."; no
    direction for 0..7 ("writes ignored"); SETP [5:4] "are ignored when set". All 256 arguments, one a clock."""
    level = direction = 0
    for eng in range(4):                                            # and a different value of bits 5:4 on each engine
        args = [space << 7 | v << 6 | eng << 4 | i for space in (0, 1) for v in (1, 0) for i in range(16)]
        if eng % 2:
            args = args[::-1]                                       # clear first: then the pads stay high at the end
        t = await b.run(eng, [word(8, arg) for arg in args])
        await b.until(t + 63)
        for k, arg in enumerate(args):
            i, v = arg & 15, arg >> 6 & 1
            if arg >> 7 and i >= 8:
                direction = direction & ~(1 << i - 8) | v << i - 8
            elif not arg >> 7 and i != MISO:
                level = level & ~(1 << i) | v << i
            expect(b.rows(t + k, t + k), [(level & F, level >> 8, direction)],
                   f"pads after SETP with argument {arg:02X}")
        # it has gone round: every word runs once in 64 clocks
        r = await b.ctrl(eng, 0)
        k = (r.edge - t) % 64
        for arg in args[:k + 1]:
            i, v = arg & 15, arg >> 6 & 1
            if arg >> 7 and i >= 8:
                direction = direction & ~(1 << i - 8) | v << i - 8
            elif not arg >> 7 and i != MISO:
                level = level & ~(1 << i) | v << i
        expect(b.rows(b.n, b.n), [(level & F, level >> 8, direction)], "pads after the stop")


@promise("P5", "M17")
async def test_miso_belongs_to_the_host_port(b):
    """isa-v0: "Engine writes to output 7 are masked."  isa-v1: MISO "reads 0 while CS is high" (reading 5(b): from
    three clocks after CS rises)."""
    for eng in range(4):
        await b.run(eng, [MOV(OSR, NULL, INVERT), OUT(4 + eng, 8), SETP(7, 1), SETP(7, 0), SETP(7, 1), JMP(0)])
    for k in range(12):
        r = await b.send(STATUS, k % 4, gap=10 + k)
        expect((r.id, r.status, r.head), (0x6D, RUNNING | TX_EMPTY, 0), "a reply while four engines write output 7")
        quiet = [b.trace[e][0] >> 7 for e in range(r.last + 3 + 3, b.n + 1)]
        expect(set(quiet), {0}, "MISO between two frames")


@promise("P8", "S3", "E1")
async def test_clr_leaves_the_pins_alone(b):
    """isa-v0: "Engine CLR does not touch pins.\""""
    t = await b.run(1, halted([*byte(X, 0xB5), MOV(OSR, X), OUT(0, 8), MOV(OSR, X), SHOW, MOV(OSR, X, INVERT),
                               OUT_DIR(8, 8)]))
    await b.until(t + 12)
    want = [(0x35, 0xB5, 0x4A)]
    expect(b.rows(b.n, b.n), want, "the pads as the program left them")
    await b.cfg(1, START, 8)                                        # the word that jumps to itself
    first = b.n
    for value in (CLR, RUN | CLR, CLR, 0, RUN):
        for eng in (1, 0):
            await b.ctrl(eng, value if eng else CLR)
    expect(b.rows(first, b.n), want * (b.n - first + 1), "the pads through five CTRL writes")


@promise("T13")
async def test_a_pad_reads_back_three_edges_later(b):
    """isa-v0, Outputs: "The pad shows the new level from that edge on. A later instruction reads it back only after the
    synchronizer delay above."  info.md: open drain "is level 0 with the direction bit toggled"."""
    b.loop = F                                                      # each uio pad reads itself while it is driven
    b.inputs_to(0xFF00)                                             # and is pulled up while it is not
    see = [IN(8, 1), IN(8, 1), IN(8, 1)]
    t = await b.run(0, halted([SETP_DIR(8, 1), NOP, NOP, SETP(8, 1), *see, SETP(8, 0), *see,       # driven: 1, then 0
                               MOV(OSR, ISR), SHOW, MOV(ISR, NULL), SETP(8, 0), NOP, NOP,
                               # open drain: up, down
                               SETP_DIR(8, 0), *see, SETP_DIR(8, 1), *see, MOV(OSR, ISR), SHOW]))
    await b.until(t + 40)
    expect(b.bus(t + 12) & 0x3F, 0b001110, "reads 1, 2 and 3 edges after the pad went high, and after it went low")
    expect(b.bus(t + 26) & 0x3F, 0b001110, "the same with the direction bit toggled")


@promise("T12", "C23", "T11")
async def test_outputs_move_only_at_a_clock_edge(b):
    """isa-v0: "The pad shows the new level from that edge on."; "MISO is a registered output.\""""
    for eng in range(3):
        await b.run(eng, [MOV(OSR, X, INVERT), OUT([0, 8, 8][eng], 8) | (0x80 if eng == 2 else 0), JMP(0, X_DEC),
                          SET(X, 90 + eng),
                          JMP(0, PIN_1), JMP(0)], jmppin=5 + eng)
    seen = {}

    def look(e, ps):
        seen[e, ps] = b.chip.read()

    for e in range(b.n + 1, b.n + 380):
        for ps in (100, 9_900, 10_100, 19_900):                     # the clock edge is at 10,000, the pins move at 0
            b.within(e, ps, lambda e=e, ps=ps: look(e, ps))
        b.within(e, 5_000, lambda: b.inputs_to(b.rng.getrandbits(16)))
        b.within(e, 15_000, lambda: b.inputs_to(b.rng.getrandbits(16)))
    first = b.n
    await b.status(1)
    await b.status(2)
    for (e, ps), out in seen.items():
        if e <= b.n:
            expect(out, b.trace[e - 1 if ps < 10_000 else e], f"outputs {ps} ps into the clock of edge {e}")
    expect(len({b.trace[e] for e in range(first, b.n)}) > 50, True, "the pads were busy")


# ============================================================================================================= timing

WALK = [SETP(k % 2, k % 4 < 2) for k in range(64)]                  # 0 up, 1 up, 0 down, 1 down: each tick moves a pad


def walked(ticks):
    """Pads 0 and 1 after that many words of WALK, from both low."""
    return (0, 1, 3, 2)[ticks % 4]


@promise("T1", "T2", "G1", "E1", "M16", "F1")
async def test_a_tick_every_clkdiv_clocks(b):
    """isa-v0, Tick: "counts core clocks while RUN = 1 and asserts a tick when it reaches CLKDIV - 1, then resets to
    0. CLKDIV values 0 and 1 both mean a tick every clock."  Four engines at four speeds at the same time."""
    for eng in range(4):
        await b.load(eng, [SETP(eng, 1), SETP(eng, 0), JMP(0)])
    for group in ((0, 1, 2, 3), (4, 5, 7, 8), (16, 31, 32, 64), (127, 128, 255, 256), (257, 512, 1000, 1024)):
        await b.reset()                                             # pads low, programs kept
        for eng in range(4):
            await b.cfg(eng, CLKDIV, group[eng])
        first = b.n
        starts = [await b.go(eng, div) for eng, div in enumerate(group)]
        await b.until(max(starts) + 4 * max(group))
        for eng, t in enumerate(starts):
            div = max(group[eng], 1)
            want = [(t + k * div, int(k % 3 == 0)) for k in range((b.n - t) // div + 1) if k % 3 != 2]
            expect(b.changes(eng, first), want, f"pad of an engine with CLKDIV {div}")


@promise("T1", "T3", "G1", "G9", "G11")
async def test_long_ticks_and_the_wrap_of_the_divider(b):
    """isa-v0: "Each engine has a 16-bit CLKDIV."  isa-v1: a new CLKDIV that is not greater than the running count
    "is already past the new value and the engine gets no tick until the 16-bit count has wrapped"."""
    div = {0: 65_535, 1: 32_768, 2: 1000, 3: 1000}
    starts = {eng: await b.run(eng, [SETP(eng, 1), SETP(eng, 0), JMP(0)], clkdiv=div[eng]) for eng in range(4)}
    # Engines 2 and 3: the count is c after the command edge. A new CLKDIV of c is not greater than the count.
    for eng, c in ((2, 300), (3, 420)):
        while starts[eng] + c - b.n < 200:
            starts[eng] += 3000                                     # a tick with SETP 1, so the next one is SETP 0
        await b.until(starts[eng] + c - 192)
        r = await b.cfg(eng, CLKDIV, c if eng == 2 else 0)
        expect(r.edge, starts[eng] + c, "the bench's own sums")
    await b.until(max(starts[0], starts[1] + 32_768, starts[2] + 65_836, starts[3] + 65_537) + 20)
    expect(b.changes(0, 1), [(starts[0], 1)], "first tick with CLKDIV 65,535")
    expect(b.changes(1, 1), [(starts[1], 1), (starts[1] + 32_768, 0)], "ticks with CLKDIV 32,768")
    # After the wrap the count runs from 0 again: the next tick is the new CLKDIV after that, 65,536 later in all.
    for eng, new in ((2, 300), (3, 1)):
        expect(b.changes(eng, starts[eng] + 1)[0], (starts[eng] + 65_536 + new, 0), f"first tick after CLKDIV {new}")


@promise("G9", "G10")
async def test_a_new_clkdiv_on_a_running_engine_counts_at_once(b):
    """isa-v1, Config registers: "if it is greater than the count (0 counting as 1), the period that is running ends at
    the new length."  c is the count after the command edge."""
    await b.load(0, WALK)
    for old, c, new in ((1000, 230, 231), (1000, 230, 232), (1000, 230, 600), (1000, 230, 999), (1000, 230, 5000),
                        (300, 299, 300), (300, 299, 301), (300, 0, 1), (300, 0, 0), (300, 0, 2), (300, 1, 2), (1, 0, 7),
                        (0, 0, 300), (2, 1, 9), (2, 0, 1)):
        await b.reset()                                             # pads low: then every word of WALK moves one
        await b.cfg(0, CLKDIV, old)
        last = await b.go(0, old)
        old = max(old, 1)
        # a tick so far ahead that a frame can end c after it
        while last + c - 192 < b.n:
            last += old
        await b.until(last + c - 192)
        r = await b.cfg(0, CLKDIV, new)
        expect(r.edge, last + c, "the bench's own sums")
        n = max(new, 1)
        await b.until(last + 3 * n + 2)
        moves = [e for e in range(last - old + 1, b.n + 1) if (b.trace[e][0] ^ b.trace[e - 1][0]) & 3]
        expect(moves[:4], [last, last + n, last + 2 * n, last + 3 * n],
               f"ticks around CLKDIV {old} -> {new} at a count of {c}")


@promise("G12", "T14", "T15", "S3")
async def test_the_two_ways_to_change_speed(b):
    """isa-v1: "write RUN = 0, the new CLKDIV and RUN = 1, which keeps the engine's state, or write the new CLKDIV and
    then CLR, which restarts the program at START with empty FIFOs"; "RUN = 0 and CLR put the count back to zero"."""
    for old, new in ((700, 5), (5, 700)):
        t = await b.run(0, WALK, clkdiv=old)
        r = await b.ctrl(0, 0)
        ticks = (r.edge - t) // old + 1 if r.edge >= t else 0
        await b.cfg(0, CLKDIV, new)
        expect(b.trace[b.n][0] & 3, walked(ticks), "pads of the stopped engine")
        r = await b.ctrl(0, RUN)
        await b.until(r.edge + 3 * new)
        want = [walked(ticks + (e - r.edge) // new) for e in range(r.last, b.n + 1)]
        expect([b.trace[e][0] & 3 for e in range(r.last, b.n + 1)], [walked(ticks)] * 3 + want[3:],
               "going on at the new speed")
        # The other way, on the running engine.
        await b.push(0, 1)
        await b.cfg(0, CLKDIV, old)
        r = await b.ctrl(0, RUN | CLR)
        await b.until(r.edge + 1 + 2 * old)
        ticks = [e for e in range(r.edge + 1, b.n + 1) if (b.trace[e][0] ^ b.trace[e - 1][0]) & 3]
        expect(all((e - r.edge - 1) % old == 0 for e in ticks), True, "ticks after CLKDIV and CLR")
        expect(b.trace[b.n][0] & 3, 3, "two words from START on")
        expect(await b.status(0), RUNNING | TX_EMPTY, "the FIFO is empty again")
        await b.reset()


@promise("T3", "T15", "M16", "M11", "T14", "G2")
async def test_the_first_tick_after_a_stop(b):
    """isa-v0, Tick: "the first tick after RUN rises comes exactly CLKDIV clocks later (one clock for 0 or 1), however
    the engine was stopped."  isa-v1: after RUN alone "it ends at edge 3 + CLKDIV (edge 4 for 0 and 1)"; "an engine that
    the command stops can complete one more instruction at that edge"."""
    await b.load(0, WALK)
    for div in (0, 1, 2, 3, 7):
        await b.ctrl(0, 0)
        await b.cfg(0, CLKDIV, div)
        await b.reset()
        await b.cfg(0, CLKDIV, div)
        step, ticks, on = max(div, 1), 0, None
        for idle in range(step + 1):
            r = await b.ctrl(0, RUN)
            on = r.edge
            await b.clock(idle)
            r = await b.ctrl(0, 0)
            for e in range(on, r.edge + 1):
                expect(b.trace[e][0] & 3, walked(ticks + (e - on) // step),
                       f"CLKDIV {div}: pads {e - on} edges after RUN")
            ticks += (r.edge - on) // step
            await b.clock(3 * step)
            for e in range(r.edge, b.n + 1):
                expect(b.trace[e][0] & 3, walked(ticks), f"CLKDIV {div}: pads {e - r.edge} edges after the stop")


@promise("T4", "T9", "T6", "F1", "D5")
async def test_all_sixteen_delays(b):
    """isa-v0: "Delay is 0..15 extra ticks after the instruction completes"; "if the delay counter is nonzero it
    decrements and nothing else happens"."""
    delays = [d for k in range(16) for d in (k, 15 - k)]
    for eng, div in ((0, 1), (1, 3)):
        t = await b.run(eng, halted([SETP(eng, 1 - k % 2, d) for k, d in enumerate(delays)]), clkdiv=div)
        want = []
        for k, d in enumerate(delays):
            want.append((t, 1 - k % 2))
            t += (1 + d) * div
        await b.until(t + 20)
        expect(b.changes(eng, want[0][0]), want, f"a pad with delays from 0 to 15 at CLKDIV {div}")


@promise("T6", "T7", "T9", "X15", "D5", "F14", "F17", "F15", "V3")
async def test_every_other_instruction_takes_one_tick_and_its_delay(b):
    """isa-v0: "Only three things stall"; info.md: "Everything else takes exactly one tick, but CRCB, which takes eight,
    so a program's timing can be counted by hand."; isa-v1, Far jump: "The delay counter is 0 after it, taken or
    not, so the next instruction executes at the next tick."  With the TX FIFO empty and the RX FIFO full, and then
    the other way round. Since 2026-12-31 (Line unit) five things stall and CRCB takes eight ticks: opcodes 11 and
    13 have left this list, and SEND (12) is in it, because "SEND completes and its byte goes nowhere" while the
    unit is in its reset state, as it is here."""
    def kinds(a, d):
        """One of each kind that cannot stall here, as the word at address a with delay d."""
        return [*(JMP(a + 1, cond, d) for cond in range(8)), WAIT(3, 0, d), IN(8, 3, d), IN_NULL(2, d), OUT(8, 4, d),
                OUT_DIR(8, 8, d), PUSH_NOBLOCK(d), PULL_NOBLOCK(d), MOV(Y, X, d=d), MOV(ISR, OSR, REVERSE, d),
                MOV(NULL, X, d=d), MOV(X, RESERVED, d=d), MOV(CRCL, X, d=d), SET(Y, 5, d), SETP(9, 1, d),
                SETP_DIR(9, 1, d), *(CRC(source, d) for source in range(4)), CRC_ONES(d), CRC_ZEROS(d), CRC_SWAP(d),
                # "JMPF is the one instruction without a delay field ... Bit 8 is ignored"
                *(JMPF(a + 1, cond) | (d & 1) << 8 for cond in range(8)),
                *(word(op, b.rng.getrandbits(8), d) for op in (12, 14, 15))]

    for full_rx, half in ((True, 0), (True, 1), (False, 0), (False, 1)):
        fill = [SET(X, 15), PUSH(), JMP(1, X_DEC)] if full_rx else [PUSH(), PULL(), NOP]
        words, delays = [*fill, SET(X, 2), SETP(0, 1)], []
        for k in range(len(kinds(0, 0)) // 2 + half):
            d = 0 if full_rx else 1 + k % 15
            w = kinds(len(words), d)[2 * k + 1 - half]
            delays.append(0 if w >> 12 == 10 else d)
            words += [w, SETP(0, k % 2)]
        await b.load(0, halted(words))
        await b.ctrl(0, CLR)
        for k in range(0 if full_rx else 16):
            await b.push(0, k)
        r = await b.ctrl(0, RUN)
        t = r.edge + 1 + (1 + 16 * 2 if full_rx else 3) + 1         # the first SETP
        want = [(t, 1)]
        for k, d in enumerate(delays):
            t += 2 + d
            want.append((t, k % 2))
        await b.until(t + 5)
        expect(b.changes(0, r.edge), [w for k, w in enumerate(want) if not k or w[1] != want[k - 1][1]],
               f"a pad moved after each instruction, RX FIFO {'full' if full_rx else 'not full'}")
        await b.reset()


@promise("T5", "T7", "T9", "F4", "F7", "F8", "M9", "M12")
async def test_the_three_stalls_and_the_delay_behind_them(b):
    """isa-v0: "If it stalls, PC and all state hold and the delay is not started."; the delay is counted "after the
    instruction completes, including after a stall resolves"."""
    for d in (0, 6, 15):
        # WAIT: the pin comes up a long time later.
        await b.run(0, halted([WAIT(1, 1, d), SETP(0, 1), WAIT(1, 0, d), SETP(0, 0)]))
        first, up = b.n, b.n + 137
        b.release(1, 1, up)
        b.release(1, 0, up + 60)
        await b.until(up + 100)
        expect(b.changes(0, first), [(up + 1 + d, 1), (up + 61 + d, 0)], f"WAIT [{d}]")
        # PULL: a PUSH frame's byte is there after its command edge, so the PULL one edge later gets it.
        await b.run(0, halted([PULL(d), SHOW]))
        expect(await b.status(0), RUNNING | STALLED | TX_EMPTY, "status while PULL stalls")
        r = await b.push(0, 0xC3 ^ b.bus(b.n))
        await b.clock(25)
        e = r.edge + 1 + 1 + d
        expect((b.bus(e - 1) ^ b.bus(e), len({b.bus(k) for k in range(r.last, b.n + 1)})), (0xC3, 2), f"PULL [{d}]")
        # PUSH on a full FIFO: a POP frame makes room, and the 17th byte goes in one edge later.
        t = await b.run(0, halted([SET(X, 16), MOV(ISR, X), PUSH(d), JMP(1, X_DEC), SETP(1, 1)]))
        await b.until(t + 17 * (3 + d) + 30)
        expect(await b.status(0), RUNNING | STALLED | TX_EMPTY | RX_FULL | RX_VALID, "status while PUSH stalls")
        first = b.n
        r = await b.pop(0)
        await b.clock(25)
        expect(b.changes(1, first), [(r.edge + 1 + 1 + d + 1, 1)], f"PUSH [{d}]")       # PUSH, delay, JMP, SETP
        expect([r.head, *await b.pop_all(0)], [*range(16, -1, -1)], "bytes pushed")
        await b.reset()


@promise("T5", "X16", "F8")
async def test_a_stall_holds_every_register(b):
    """isa-v0: "If it stalls, PC and all state hold". Registers loaded, then a long stall of each kind."""
    load = [SET(X, 0x6D), MOV(ISR, X, INVERT), CRC_ONES(), CRC(FROM_ISR), CRC(FROM_CRC), SET(X, 0x13),
            MOV(OSR, X, REVERSE),
            SET(X, 0x35), SET(Y, 0x4E)]
    crc = 0xFFFF
    crc = crc >> 1 if (crc ^ 0x92) & 1 == 0 else crc >> 1 ^ 0xA001  # IN_RIGHT = 0: CRC ISR takes ISR[0], a 0
    crc >>= 1
    want = [0xC8, 0x35, 0x4E, 0x92, crc]
    t = await b.run(0, halted([*load, WAIT(1, 1), *DUMP]), poly=0xA001)
    await b.clock(700)
    up = b.n + 20
    b.release(1, 1, up)
    await b.until(up + 20)
    expect(dumped(b, up + 1), tuple(want), "OSR, X, Y, ISR and CRC after a WAIT")
    t = await b.run(0, halted([*load, PULL(), *DUMP]), poly=0xA001)
    await b.clock(700)
    r = await b.push(0, 0xE7)
    await b.clock(20)
    expect(dumped(b, r.edge + 2), (0xE7, *want[1:]), "OSR, X, Y, ISR and CRC after a PULL")
    t = await b.run(0, halted([SET(X, 15), PUSH(), JMP(1, X_DEC), *load, PUSH(), *DUMP]), poly=0xA001)
    await b.until(t + 700)
    r = await b.pop(0)
    await b.clock(20)
    expect(dumped(b, r.edge + 2), (*want[:3], 0, want[4]), "OSR, X, Y, ISR and CRC after a PUSH")
    expect((await b.pop_all(0))[-1], 0x92, "the byte that waited")


@promise("T8", "C15", "C14", "M8")
async def test_stalled_is_the_outcome_of_the_last_attempt(b):
    """isa-v0: "STALLED is the outcome of the engine's most recent execution attempt; it holds while RUN = 0 and is
    cleared by CLR and by reset."  An engine with a tick every 400 clocks."""
    idle, stalled = RUNNING | TX_EMPTY, RUNNING | TX_EMPTY | STALLED

    async def at(edge):                                             # the status as the chip stands after that edge
        await b.until(edge - 63)
        r = await b.send(STATUS, 0)
        expect(r.taken, edge, "the bench's own sums")
        return r.status

    await b.load(0, [WAIT(1, 1, 2), WAIT(1, 0), JMP(0)], clkdiv=400)
    for before, want in ((1, stalled), (0, idle)):
        b.pin(1, 0)
        t = await b.go(0, 400)
        expect(await at(t - 1), idle, "before the first tick")
        expect(await at(t + 400 - 1), stalled, "after the first tick, with the pin low")
        b.pin(1, 1)
        expect(await at(t + 800 - before), want, f"the pin is high, {before} edges before the next tick has ended")
        expect(await at(t + 1200 - before), idle, "in the delay behind the WAIT")
        expect(await at(t + 2000 - 1), idle, "the last clock before the next attempt")
        expect(await at(t + 2400 - 1), stalled, "the second WAIT")
    # Stopped, the flag holds, although what the engine waits for has come.
    await b.ctrl(0, 0)
    b.pin(1, 0)
    await b.clock(900)
    expect(await b.status(0), TX_EMPTY | STALLED, "stopped in a stall")
    r = await b.ctrl(0, RUN)
    expect(await at(r.edge + 399), stalled, "running again, before the first tick")
    expect(await at(r.edge + 800), idle, "after it")
    b.pin(1, 0)
    await b.clock(1200)
    expect(await b.status(0), stalled, "the first WAIT again")
    await b.ctrl(0, CLR)
    expect(await b.status(0), TX_EMPTY, "after CLR")


@promise("T10", "F4")
async def test_a_level_is_seen_two_edges_later_and_not_one(b):
    """isa-v0, Inputs: "a pin level present before clock edge t is seen by an instruction executing at edge t + 2 or
    later". Pulses of one clock and more into an engine that looks on every clock."""
    await b.run(0, [WAIT(1, 1), SETP(0, 1), WAIT(1, 0), SETP(0, 0), JMP(0)])
    for width in (1, 2, 3, 4, 9):
        t = b.n + 10                                                # present before edge t, gone before edge t + width
        b.at(t - 1, b.pin, 1, 1)
        b.at(t + width - 1, b.pin, 1, 0)
        await b.until(t + 30)
        # WAIT at t + 2, SETP at t + 3, the next WAIT at t + 4
        want = [(t + 3, 1), (max(t + 4, t + width + 2) + 1, 0)]
        expect(b.changes(0, t - 5), want, f"a pulse of {width} clocks")


@promise("T14", "T15", "M11", "S3")
async def test_a_stop_at_any_tick_changes_nothing(b):
    """isa-v0: "RUN = 0 freezes the engine: pc, delay counter, X, Y, ISR, OSR, FIFOs, pins and the STALLED flag all hold
    their values."  The same program is stopped at each of its ticks and runs on later."""
    words = [WAIT(1, 1), SET(X, 0x2B), MOV(ISR, X, INVERT), SET(Y, 0x4E), CRC_ONES(), CRC(FROM_ISR), PULL(3), PUSH(),
             MOV(ISR, OSR, INVERT, 2), CRC(FROM_ISR, 1), OUT(8, 3), SETP(0, 1, 4), IN(8, 3), JMP(15, X_DEC, 1), NOP,
             SETP(0, 0),
             JMP(18, Y_DEC), NOP, *DUMP, SETP(1, 1), SETP(1, 0)]
    await b.load(0, halted(words), poly=0xA001)
    b.inputs_to(0x0500)
    length, reference = 44, None
    # the first time only leaves the pads as the last does
    for stop in (None, None, *range(length)):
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
            await b.until(e + stop - 192)
            r = await b.ctrl(0, 0)
            expect(r.edge, e + stop, "the bench's own sums")
            await b.clock(stop)
            again = await b.ctrl(0, RUN)
            await b.until(again.edge + length)
            expect(b.rows(e, e + stop), reference[:stop + 1], f"up to a stop at tick {stop}")
            expect(set(b.rows(e + stop, again.edge)), {reference[stop]}, f"while stopped at tick {stop}")
            expect(b.rows(again.edge, again.edge + length - stop), reference[stop:], f"after a stop at tick {stop}")
        r = await b.pop(0)
        expect((r.status & RX_VALID, r.head), (RX_VALID, 0xD4), "the byte pushed")


# ======================================================================================================= instructions


@promise("J0", "J1", "J2", "J3", "J4", "J5", "F3", "A1")
async def test_jump_conditions_on_x_and_y(b):
    """isa-v0, JMP conditions: always, X == 0, X != 0 with "X <= X - 1 (only when it holds)", the same for Y, X != Y."""
    pairs = [(0, 0), (0, 7), (1, 0), (1, 1), (128, 255), (0, 128), (255, 254), (16, 16)]
    await b.load(0, [PULL(), MOV(X, OSR), PULL(), MOV(Y, OSR), SETP(0, 0), JMP(7), SETP(0, 1),
                     MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, JMP(0)])
    for cond in (ALWAYS, X_ZERO, X_DEC, Y_ZERO, Y_DEC, X_NE_Y):
        await b.ctrl(0, 0)
        await b.cfg(0, PTR, 5)
        await b.send(PROG, 0, 0, JMP(7, cond))
        await b.ctrl(0, CLR)
        for v in (v for pair in pairs for v in pair):
            await b.push(0, v)
        r = await b.ctrl(0, RUN)
        t = r.edge + 1
        await b.until(t + 12 * len(pairs))
        for x, y in pairs:
            holds = [True, x == 0, x != 0, y == 0, y != 0, x != y][cond]
            skipped = 0 if holds else 1                             # word 6 runs only when the jump is not taken
            expect(b.level(0, t + 6), skipped, f"condition {cond} with X = {x} and Y = {y}: word after the jump ran")
            after = (x - (cond == X_DEC and holds), y - (cond == Y_DEC and holds))
            expect((b.bus(t + 7 + skipped), b.bus(t + 9 + skipped)), after,
                   f"X and Y after condition {cond} on {x} and {y}")
            t += 11 + skipped


@promise("J6", "J7", "G5", "C17", "E2", "P6")
async def test_jump_on_every_input(b):
    """isa-v0: PIN holds when "`in[JMPPIN] == 1`", !PIN when "`in[JMPPIN] == 0`"; "CFG writes are accepted at any time
    and take effect immediately.\""""
    follow = [JMP(3, PIN_1), SETP(0, 0), JMP(0), SETP(0, 1), JMP(0)]
    against = [JMP(3, PIN_0), SETP(1, 0), JMP(0), SETP(1, 1), JMP(0)]
    await b.run(2, follow)
    await b.run(3, against)
    for j in range(16):
        await b.cfg(2, JMPPIN, j)
        await b.cfg(3, JMPPIN, j)
        for only in (1, 0):                                         # input j alone high, then alone low
            levels = 1 << j if only else 0xFFFF ^ 1 << j
            if j == CS and not only:
                levels &= ~(1 << SCK)                               # CS falls with SCK low, as the host's rules ask
            b.inputs_to(levels | (1 << CS if j != CS else 0), 0xFFFF)
            await b.clock(12)
            expect((b.level(0, b.n), b.level(1, b.n)), (only, 1 - only),
                   f"JMP PIN and JMP !PIN with input {j} {'high' if only else 'low'}")
        b.inputs_to(1 << CS, 0xFFFF)
        await b.clock(4)


@promise("F3", "N2", "N1", "N3", "A3", "V4", "K3", "K6")
async def test_a_jump_stays_in_its_page(b):
    """isa-v1, Program memory in two pages: "eight pages of 32 words"; "A taken JMP stays in its page, `PC <=
    {PC[7:5], target}`"; PC + 1 runs "from word 31 on to word 32, and from the last word back to word 0. The last word
    is 63 unless LAST moves it." A chain of jumps through all the words of a page, in each of the eight, then the
    words at the borders."""
    order = [0, 11, 4, 15, 8, 1, 12, 5, 14, 9, 2, 13, 6, 3, 10, 7]
    for odd in (0, 1):                                              # pairs at even addresses, then at odd ones
        chain = [k for k in order if not (odd and k == 15)]         # the pair 31, 32 would lie in both pages
        page = [NOP] * 32
        for place, k in enumerate(chain):
            page[2 * k + odd] = SETP(0, 1 - place % 2, k)           # the delay tells which pair it was
            page[2 * k + odd + 1] = JMP(2 * chain[(place + 1) % len(chain)] + odd)
        await b.load(0, page * 8)
        for start in range(0, 256, 32):
            await b.reset()
            await b.cfg(0, START, start + odd)
            t = await b.go(0)
            want, places = [], len(chain) - len(chain) % 2
            for place, k in enumerate(chain[:places]):
                want.append((t, 1 - place % 2))
                t += 2 + k
            await b.until(t + 2)
            expect(b.changes(0, want[0][0], t - 1), want, f"the chain of jumps from word {start + odd}")
    # The borders. Each case: where it starts, the words that matter, the pads that go up one after the other.
    x1 = SET(X, 1)
    cases = [(30, {30: NOP, 31: JMP(3), 3: SETP(0, 1), 35: SETP(1, 1)}, [0], "a taken jump in word 31"),
             (30, {30: x1, 31: JMP(3, X_ZERO), 3: SETP(0, 1), 32: SETP(1, 1), 0: SETP(2, 1)}, [1],
              "a jump not taken in word 31"),
             (30, {30: NOP, 31: SETP(0, 1), 32: SETP(1, 1), 0: SETP(2, 1)}, [0, 1], "running from word 31 to word 32"),
             (62, {62: NOP, 63: JMP(3), 3: SETP(0, 1), 35: SETP(1, 1)}, [1], "a taken jump in word 63"),
             (62, {62: x1, 63: JMP(3, X_ZERO), 0: SETP(0, 1), 32: SETP(1, 1), 35: SETP(2, 1)}, [0],
              "a jump not taken in word 63"),
             (62, {62: NOP, 63: SETP(0, 1), 0: SETP(1, 1), 32: SETP(2, 1)}, [0, 1], "running from word 63 to word 0"),
             (32, {32: JMP(7), 7: SETP(0, 1), 39: SETP(1, 1)}, [1], "a taken jump in word 32"),
             (0, {0: JMP(7), 7: SETP(0, 1), 39: SETP(1, 1)}, [0], "a taken jump in word 0"),
             (31, {31: JMP(31, d=3), 63: SETP(0, 1), 32: SETP(1, 1)}, [], "word 31 jumping to itself"),
             (63, {63: JMP(63, d=3), 31: SETP(0, 1), 0: SETP(1, 1)}, [], "word 63 jumping to itself"),
             # the six pages that came on 2026-12-29: "PC above LAST is no error"
             (94, {94: NOP, 95: JMP(3), 67: SETP(0, 1), 3: SETP(1, 1), 35: SETP(2, 1), 99: SETP(3, 1)}, [0],
              "a taken jump in word 95"),
             (94, {94: NOP, 95: SETP(0, 1), 96: SETP(1, 1), 64: SETP(2, 1), 0: SETP(3, 1)}, [0, 1],
              "running from word 95 to word 96"),
             (160, {160: JMP(31), 191: JMP(0), 31: SETP(0, 1), 0: SETP(1, 1), 128: SETP(2, 1), 192: SETP(3, 1),
                    161: SETP(4, 1)}, [], "jumps from word 160 to 191 and back, for ever"),
             (254, {254: NOP, 255: JMP(9), 233: SETP(0, 1), 9: SETP(1, 1), 0: SETP(2, 1)}, [0],
              "a taken jump in word 255"),
             (254, {254: NOP, 255: SETP(0, 1), 0: SETP(1, 1), 224: SETP(2, 1), 64: SETP(3, 1)}, [0, 1],
              "running from word 255 to word 0 with LAST = 0"),
             (255, {255: JMP(31, d=3), 31: SETP(0, 1), 0: SETP(1, 1), 223: SETP(2, 1)}, [],
              "word 255 jumping to itself")]
    for start, words, pads, what in cases:
        await b.reset()
        behind = {(a + 1) % 256 if a != 63 else 0 for a in words if w_moves(words[a])} - {*words}   # stay after a SETP
        for at, w in {**{a: JMP(a) for a in behind}, **words}.items():
            await b.cfg(0, PTR, at)
            await b.send(PROG, 0, 0, w)
        await b.cfg(0, START, start)
        t = await b.go(0)
        await b.until(t + 12)
        went_up = sorted((b.changes(k, t)[0][0], k) for k in range(7) if b.changes(k, t))
        expect([k for _, k in went_up], pads, what)


def w_moves(w):
    """Is it a SETP? Behind each of them in the border cases stands a jump to itself."""
    return w >> 12 == 8


@promise("G3", "N1", "N3", "A3", "S3", "R4", "F13", "C4", "G6", "B1", "K1")
async def test_start_reaches_all_256_words(b):
    """isa-v1, START: "Can point into any page"; the register's bits "7:0 START". Each word raises one of 22 pads, and
    no two neighbours in the same order occur twice, so the first two pads that go up name the word that ran first.
    LAST is 255 for the first half of the words, so word 0 follows word 255, and 0 for the other half, where it
    follows word 63."""
    pads = [*range(7), *range(8, 23)]                               # bits of uo_out, then uio_out, then uio_oe
    table, marks, used = random.Random(2), [0], set()               # this seed makes the pairs 63, 0 and 255, 0 new too
    for k in range(1, 256):
        marks.append(table.choice([m for m in range(22) if m != marks[-1] and (m, marks[-1]) not in used]))
        used.add((marks[-1], marks[-2]))
    pairs = [(marks[k + 1], marks[k]) for k in range(255)] + [(marks[0], marks[63]), (marks[0], marks[255])]
    assert len({*pairs}) == 257 and all(a != z for a, z in pairs), "two places look the same"
    await b.load(1, [SETP_DIR(pads[k] - 8, 1) if pads[k] > 15 else SETP(pads[k], 1) for k in marks])
    for start in b.rng.sample(range(256), 256):
        await b.reset()                                             # pads low; the program stays
        end = 255 if start % 2 else 63
        await b.cfg(1, START, LAST(end if end == 255 else 0, start))
        t = await b.go(1)
        up = [uo | uio << 8 | oe << 16 for uo, uio, oe in b.rows(t - 1, t + 1)]
        one, two = (1 << pads[marks[k]] for k in (start, 0 if start == end else (start + 1) % 256))
        want = [0, one, one | two]
        expect(up, want, f"pads up to the second word from START = {start}, last word {end}")


@promise("G6", "N4", "C4", "C16", "R4", "S2", "K7", "B3")
async def test_the_load_pointer(b):
    """isa-v0: PROG writes "`mem[eng][PTR] <= data; PTR <= PTR + 1`, only while the engine's RUN = 0; ignored otherwise,
    PTR unchanged".  isa-v1: PTR + 1 "wraps at 256"; "PTR takes no notice of LAST"."""
    show = lambda v: [SET(X, v), MOV(OSR, X), SHOW]                 # noqa: E731
    await b.load(0, [*show(0x11), *show(0x22), *show(0x33), JMP(9)])
    await b.load(1, halted(show(0x7E)))
    await b.cfg(0, START, LAST(1))                                  # LAST is 1 while the words go in
    await b.cfg(0, PTR, 254)
    for w in (SET(X, 0x44), MOV(OSR, X), SHOW, SET(X, 0x55), MOV(OSR, X)):      # words 254, 255, 0, 1, 2
        await b.send(PROG, 0, 0, w)
    await b.cfg(0, START, LAST(255, 254))                           # "For a memory used to its end, LAST is 255."
    t = await b.go(0)
    await b.until(t + 20)
    expect([b.bus(t + 2), b.bus(t + 3), b.bus(t + 7), b.bus(t + 10)], [0x44, 0x44, 0x22, 0x33],
           "words 254, 255 and 0 to 8")
    expect(b.bus(t + 5), 0x44, "word 3 still shows X = 0x55 only at word 5")
    # While the engine runs, PROG is ignored, the reply says so, and PTR (now 3) stays.
    for _ in range(3):
        r = await b.send(PROG, 0, 0, SETP(0, 1))
        expect(r.status & RUNNING, RUNNING, "RUNNING in the reply of a PROG frame")
    await b.ctrl(0, 0)
    r = await b.send(PROG, 0, 0, SET(X, 0x66))                      # word 3
    expect(r.status & RUNNING, 0, "RUNNING in the reply of a PROG frame to a stopped engine")
    t = await b.go(0)
    await b.until(t + 20)
    expect([b.bus(t + 2), b.bus(t + 7)], [0x44, 0x66], "word 3 written after the ignored frames")
    expect(b.level(0, b.n), 0, "the words sent while the engine ran")
    # The other engine's memory has not moved.
    t = await b.go(1)
    await b.until(t + 4)
    expect(b.bus(t + 2), 0x7E, "engine 1's own program")


@promise("F4", "F15", "F18", "P1", "T10", "P6")
async def test_wait_for_every_input(b):
    """isa-v0: WAIT stalls "until `in[idx] == pol`". Of the argument bits [6:4] that version 0 calls ignored, isa-v1
    has since 2026-12-31: "bits 5:4 stay ignored". Bit 6 is LIMIT and is 0 here. For each input all the others stand
    at the wrong level for it."""
    words = [w for i in range(16) for w in (WAIT(i, 1) | i % 4 << 4, SETP(0, 1), WAIT(i, 0) | (15 - i) % 4 << 4,
                                            SETP(0, 0, 15))]
    await b.load(0, words)
    b.inputs_to(0)
    await b.go(0)
    await b.clock(4)
    for i in range(16):
        quiet = 1 << CS
        for level in (1, 0):
            others = 0 if level else 0xFFFF
            if i != CS or not level:                                # CS cannot be moved freely: it stays high, or
                others = others | quiet                             # input 5 is the one looked for
            if i == CS and not level:
                others &= ~(1 << SCK)                               # CS falls with SCK low
            b.inputs_to(others & ~(1 << i) | (1 - level) << i, 0xFFFF)
            await b.clock(30)
            expect(b.level(0, b.n), 1 - level, f"stalled in WAIT for input {i} at {level}, the others not at {level}")
            b.pin(i, level)
            t = b.n + 1
            await b.clock(6)
            expect(b.changes(0, t - 10), [(t + 3, level)], f"WAIT for input {i} at {level}")
        b.inputs_to(quiet, 0xFFFF)                                  # the next WAIT asks for 1 of the next input
        await b.clock(4)


def shifted_in(isr, data, n, right):
    return isr >> n | data << 8 - n if right else (isr << n | data) & F


@promise("F5", "F2", "H3", "H4", "H5", "G4", "P1", "A1")
async def test_in_takes_every_group_of_pins(b):
    """isa-v0: "`ISR = (ISR >> n) | (data << (8-n))`" with IN_RIGHT = 1, "`ISR = (ISR << n) | data`" with 0; "bit k of
    data pairs with pin index idx + k"; "Count fields use 0 to mean 8."  Every index and count that stays within 16
    pins."""
    groups = [(i, n) for n in range(1, 9) for i in range(17 - n)]
    b.rng.shuffle(groups)
    for at in range(0, len(groups), 15):
        part = groups[at:at + 15]
        x = b.rng.getrandbits(7) | 1
        words = [SET(X, x), MOV(X, X, INVERT) if at % 2 else NOP]
        x ^= F if at % 2 else 0
        for i, n in part:
            words += [MOV(ISR, X), IN(i, n), MOV(OSR, ISR), SHOW]
        await b.load(0, halted(words))
        for right in (0, 1):
            await b.ctrl(0, 0)
            # and OUT the other way: 8 bits are 8 bits
            await b.cfg(0, SHIFT, IN_RIGHT * right | OUT_RIGHT * (1 - right))
            t = await b.go(0)
            b.inputs_to(b.rng.getrandbits(16))
            await b.until(t + 64)
            for k, (i, n) in enumerate(part):
                e = t + 2 + 4 * k + 1
                data = b.before[e - 2] >> i & (1 << n) - 1
                expect(b.bus(e + 2), shifted_in(x, data, n, right),
                       f"ISR {x:02X} after IN of {n} pins from {i}, IN_RIGHT = {right}, inputs {b.before[e - 2]:04X}")


@promise("H6")
async def test_in_beyond_the_last_pin(b):
    """isa-v0: "Indices beyond 15 are ignored."  Reading 2(a) of promises.md: n bits come in all the same, and the ones
    without a pin are 0. A failure here says only that the chip takes another reading."""
    groups = [(i, n) for n in range(2, 9) for i in range(17 - n, 16)]
    b.inputs_to(0xFFFF)
    for at in range(0, len(groups), 15):
        part = groups[at:at + 15]
        await b.load(0, halted([SET(X, 0x35), NOP,
                                *(w for i, n in part for w in (MOV(ISR, X), IN(i, n), MOV(OSR, ISR), SHOW))]))
        for right in (0, 1):
            await b.ctrl(0, 0)
            await b.cfg(0, SHIFT, IN_RIGHT * right)
            t = await b.go(0)
            await b.until(t + 64)
            for k, (i, n) in enumerate(part):
                data = 0xFFFF >> i & (1 << n) - 1
                expect(b.bus(t + 2 + 4 * k + 3), shifted_in(0x35, data, n, right),
                       f"ISR after IN of {n} pins from {i}, IN_RIGHT = {right}")


@promise("F5", "H3", "H4", "F2")
async def test_in_null_shifts_zeros_in(b):
    """isa-v0: IN shifts "zeros if null = 1". All pins are high and the index field holds something."""
    b.inputs_to(0xFFFF)
    for right in (0, 1):
        t = await b.run(0, halted([SET(X, 0), MOV(X, X, INVERT),
                                   *(w for n in range(1, 9) for w in (MOV(ISR, X), IN_NULL(n) | n % 8 << 3,
                                                                      MOV(OSR, ISR), SHOW))]),
                        shift=IN_RIGHT * right)
        await b.until(t + 40)
        got = [b.bus(t + 2 + 4 * k + 3) for k in range(8)]
        expect(got, [shifted_in(F, 0, n, right) for n in range(1, 9)],
               f"ISR after IN NULL of 1 to 8, IN_RIGHT = {right}")


@promise("F6", "F2", "H1", "H2", "H5", "H6", "P3", "P5", "G4", "P2")
async def test_out_reaches_every_group_of_pins(b):
    """isa-v0: OUT_RIGHT = 1 sends "`OSR[n-1:0]`, then `OSR >>= n` (zero fill)", OUT_RIGHT = 0 "`OSR[7:8-n]`, then
    `OSR <<= n`"; bit k goes to pin idx + k; "Indices beyond 15 are ignored."; output 7 is masked and 0..7 have no
    direction. All 256 arguments; the rest of OSR is shown on the other bus."""
    args = [space << 7 | k for k in b.rng.sample(range(128), 128) for space in (0, 1)]
    words = [PULL(), MOV(X, OSR), PULL(), MOV(Y, OSR)]
    # what is left goes to the directions after an OUT PIN
    for k in range(18):
        # and to the levels after an OUT DIR
        words += [MOV(OSR, [X, Y][k % 2]), NOP, [OUT_DIR(8, 8), OUT(8, 8)][k % 2]]
    await b.load(0, halted(words))
    for at in range(0, 256, 18):
        part = args[at:at + 18]
        await b.ctrl(0, 0)
        for k, arg in enumerate(part):
            await b.cfg(0, PTR, 4 + 3 * k + 1)
            await b.send(PROG, 0, 0, word(3, arg))
        for right in (0, 1):
            await b.reset()
            await b.cfg(0, SHIFT, OUT_RIGHT * right | IN_RIGHT * (1 - right))
            data = [b.rng.getrandbits(8), b.rng.getrandbits(8)]
            for v in data:
                await b.push(0, v)
            t = (await b.ctrl(0, RUN)).edge + 1
            await b.until(t + 64)
            level = direction = 0
            for k, arg in enumerate(part):
                osr, n, i = data[k % 2], arg & 7 or 8, arg >> 3 & 15
                bits = osr & (1 << n) - 1 if right else osr >> 8 - n
                rest = osr >> n if right else osr << n & F
                pins = ((1 << n) - 1 << i) & (0xFF00 if arg >> 7 else 0xFF7F)
                e = t + 4 + 3 * k + 1
                what = f"OUT argument {arg:02X}, OSR {osr:02X}, OUT_RIGHT = {right}"
                if arg >> 7:
                    direction = direction & ~pins | bits << i & pins
                    expect(b.rows(e, e), [(level & F, level >> 8, direction >> 8)], f"pads after {what}")
                    level = level & F | rest << 8
                else:
                    level = level & ~pins | bits << i & pins
                    expect(b.rows(e, e), [(level & F, level >> 8, direction >> 8)], f"pads after {what}")
                    direction = rest << 8
                expect(b.rows(e + 1, e + 1), [(level & F, level >> 8, direction >> 8)], f"the rest of OSR after {what}")


@promise("F7", "F8", "F15", "S1", "O1", "A1")
async def test_push_and_pull(b):
    """isa-v0: PUSH is "RX FIFO <= ISR, then ISR <= 0 ... blk = 0: if full, drop, set RX_OVF, still clear ISR."; PULL is
    "OSR <= TX FIFO head, pop ... blk = 0: if empty, OSR <= X."; argument bits [6:0] of both "are ignored when set"."""
    t = await b.run(0, halted([
        SET(X, 0x5B), SET(Y, 0x26), MOV(ISR, Y, INVERT), PUSH() | 0x7F, MOV(OSR, ISR), SHOW,        # 5: ISR is 0
        MOV(OSR, Y), SHOW, MOV(ISR, X), PUSH_NOBLOCK() | 0x7F, MOV(OSR, ISR), SHOW,                 # 7: Y, 11: ISR is 0
        MOV(OSR, Y), PULL_NOBLOCK(), SHOW, MOV(OSR, Y), SHOW, PULL_NOBLOCK() | 0x7F, SHOW,          # 14, 18: X, 16: Y
        MOV(OSR, X, INVERT), SHOW]))                                                                # 20: X is as it was
    await b.until(t + 22)
    expect([b.bus(t + k) for k in (5, 7, 11, 14, 16, 18, 20)], [0, 0x26, 0, 0x5B, 0x26, 0x5B, 0xA4],
           "ISR after PUSH, Y, ISR after PUSH NOBLOCK, OSR after PULL NOBLOCK, Y, the same again, ~X")
    expect(await b.pop_all(0), [0xD9, 0x5B], "bytes pushed")
    # PULL with bytes there: both kinds take them in order, and NOBLOCK does not touch X.
    await b.load(0, halted([SET(X, 0x11), PULL(), SHOW, PULL_NOBLOCK(), SHOW, PULL() | 0x7F, SHOW,
                            PULL_NOBLOCK() | 0x7F, SHOW,
                            PULL_NOBLOCK(), SHOW, MOV(OSR, X), SHOW]))
    await b.ctrl(0, CLR)
    for v in (0xA5, 0x3C, 0xFF, 0x80):
        await b.push(0, v)
    t = (await b.ctrl(0, RUN)).edge + 1
    await b.until(t + 14)
    expect([b.bus(t + k) for k in (2, 4, 6, 8, 10, 12)], [0xA5, 0x3C, 0xFF, 0x80, 0x11, 0x11],
           "four bytes, then X, then X")
    # A full RX FIFO: NOBLOCK drops the byte, clears ISR all the same and sets the flag; the 16 bytes stay.
    for ignored in (0, 0x7F):
        t = await b.run(0, halted([
            SET(X, 15), MOV(ISR, X), PUSH(), JMP(1, X_DEC), SET(Y, 0x77), MOV(ISR, Y), SETP(0, 0), SETP(0, 1),
            PUSH_NOBLOCK() | ignored, MOV(OSR, ISR, INVERT), SHOW, MOV(OSR, Y), SHOW]))
        await b.until(t + 60)
        e = b.changes(0, t)[-1][0]
        expect((b.bus(e + 3), b.bus(e + 5)), (F, 0x77), f"~ISR and Y after a dropped byte, argument {ignored:02X}")
    expect(await b.status(0), RX_VALID | RUNNING | TX_EMPTY | RX_FULL | OVF, "status after a dropped byte")
    expect(await b.pop_all(0), [*range(15, -1, -1)], "the bytes in the full FIFO")
    expect(await b.status(0), RUNNING | TX_EMPTY | OVF, "RX_OVF is sticky")


@promise("F9", "F10", "F11", "F16", "X11", "X16", "N5")
async def test_mov_with_every_argument(b):
    """isa-v0: "dst <= op(src). Codes 0 X, 1 Y, 2 ISR, 3 OSR, 4 NULL. op: 0 copy, 1 bitwise invert, 2 bit reverse."; the
    rest "is a NOP"; isa-v1: sources "6, CRCL, is CRC[7:0] and 7, CRCH, is CRC[15:8]"."""
    crc = 0xFFFF
    head = [CRC_ONES(), CRC(FROM_PIN), CRC(FROM_PIN), CRC(FROM_PIN)]
    for _ in range(3):                                              # input 0 is low
        crc = crc >> 1 ^ (0xA6C9 if crc & 1 else 0)
    blocks, values = 4, b.rng.sample(range(1, 127), 16)
    for first in range(0, 256, blocks):
        await b.ctrl(0, 0)
        want, spots = [], []
        words = list(head)
        for k in range(blocks):
            p, q, x, y = values[4 * k:4 * k + 4]
            words += [SET(X, p), MOV(ISR, X, INVERT), SET(X, q), MOV(OSR, X, INVERT), SET(X, x), SET(Y, y)]
            spots.append(len(words))
            words += [word(6, first + k), *DUMP[:7]]
            regs = [x, y, p ^ F, q ^ F, 0, None, crc & F, crc >> 8]
            dst, how, src = first + k >> 5, first + k >> 3 & 3, first + k & 7
            if dst < 4 and how < 3 and src != 5:
                v = regs[src]
                regs[dst] = [v, v ^ F, reverse(v)][how]
            want.append((regs[OSR], regs[X], regs[Y], regs[ISR]))
        words += DUMP[7:]                                           # the CRC register at the end: 64 words in all
        assert len(words) == 64, len(words)
        if first == 0:
            await b.load(0, words, poly=0xA6C9)
            program = words
        await patch(b, 0, program, words)
        program = words
        t = await b.go(0)
        await b.until(t + 63)
        for k, at in enumerate(spots):
            got = tuple(b.bus(t + at + 1 + 2 * j) for j in range(4))
            expect(got, want[k], f"OSR, X, Y and ISR after MOV with argument {first + k:02X}")
        expect((b.bus(t + 61), b.bus(t + 63)), (crc & F, crc >> 8), "the CRC register after four MOVs")


@promise("F12", "F10")
async def test_set(b):
    """isa-v0: "reg 0: X <= imm. reg 1: Y <= imm. Range 0..127.\""""
    values = [0x7F, 0x00, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x55]
    words, want, x, y = [SET(X, 0), SET(Y, 0)], [], 0, 0
    for k, v in enumerate(values):
        if k % 2:
            x = v
            words += [SET(X, v)]
        else:
            y = v
            words += [SET(Y, v)]
        words += [MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW]
        want += [x, y]
    for _ in range(2):                                              # then with X and Y changed about
        t = await b.run(0, halted(words))
        await b.until(t + len(words) + 1)
        got = [b.bus(t + 2 + 5 * k + j) for k in range(len(values)) for j in (2, 4)]
        expect(got, want, "X and Y after each SET")
        other = {MOV(OSR, X): MOV(OSR, Y), MOV(OSR, Y): MOV(OSR, X), SHOW: SHOW}
        words = [other.get(w, w ^ 0x80) for w in words]             # SET X is SET Y with bit 7


@promise("F14", "F17", "F16", "X16", "F11")
async def test_reserved_opcodes_do_nothing(b):
    """isa-v1: "Opcodes 14 and 15 stay reserved and execute as NOPs."; isa-v0: "`NOP` is the assembler alias for
    `MOV Y, Y`". Until 2026-12-31 the sentence and the test said 11 to 15."""
    assert NOP == 0x6021
    load = [SET(X, 0x6D), MOV(ISR, X, INVERT), CRC_ONES(), CRC(FROM_CRC), SET(X, 0x13), MOV(OSR, X, REVERSE),
            SET(X, 0x35), SET(Y, 0x4E)]
    b.inputs_to(0xFFFF)
    for turn in range(3):
        idle = [word(op, b.rng.getrandbits(8)) for op in (14, 15) for _ in range(15)] + [NOP] * 4
        b.rng.shuffle(idle)
        t = await b.run(0, halted([*load, *idle, *DUMP]), poly=0xA001, shift=turn, jmppin=1)
        await b.until(t + 64)
        e = t + len(load) + len(idle)
        expect(dumped(b, e), (0xC8, 0x35, 0x4E, 0x92, 0x7FFF),
               "OSR, X, Y, ISR and CRC after 34 reserved words and NOPs")
        expect(set(b.rows(t if not turn else t + 1, e - 1)), set(b.rows(e - 1, e - 1)), "the pads meanwhile")
        expect(await b.status(0), RUNNING | TX_EMPTY, "no FIFO moved")


# ================================================================================================================ CLR


@promise("S3", "C15", "O1", "X16", "G2", "M14")
async def test_clr_empties_the_engine(b):
    """isa-v0: "CLR: PC <= START, X = Y = ISR = OSR = 0, delay = 0, both FIFOs emptied, RX_OVF = 0, any stall cleared."
    isa-v1: "reset and CLR set it to 0" (CRC)."""
    fill = [SET(X, 16), MOV(ISR, X, INVERT), PUSH_NOBLOCK(), JMP(1, X_DEC), CRC_ONES(), SET(X, 0x55), SET(Y, 0x2A),
            MOV(ISR, X, INVERT), MOV(OSR, Y, INVERT), WAIT(1, 1)]
    zeros = [w for reg in (OSR, ISR, X, Y, CRCL, CRCH) for w in (MOV(OSR, reg, INVERT), SHOW, SHOW)]
    await b.load(3, fill, poly=0x8408, start=32)
    await b.load(3, halted(zeros), at=32)
    for value in (CLR, RUN | CLR):
        await b.cfg(3, START, 0)
        await b.go(3)
        for v in range(5):
            await b.push(3, 0x80 + v)
        expect(await b.status(3), RX_VALID | RUNNING | STALLED | RX_FULL | OVF, "before the CLR")
        await b.cfg(3, START, 32)
        r = await b.ctrl(3, value)
        t = r.edge + 2
        if value == CLR:
            expect(await b.status(3), TX_EMPTY, "after CLR alone: stopped, empty, no flag left")
            t = (await b.ctrl(3, RUN)).edge + 1                     # PC stands at START
        await b.until(t + 20)
        for k, name in enumerate(("OSR", "ISR", "X", "Y", "CRC low", "CRC high")):
            expect((b.bus(t + 3 * k + 1), b.bus(t + 3 * k + 2)), (F, 0), f"~{name}, then 0, after CTRL = {value}")
        expect(await b.status(3), TX_EMPTY | RUNNING, "afterwards")
        expect(await b.pop_all(3), [], "bytes left in the RX FIFO")


@promise("S3", "T4", "M16")
async def test_clr_ends_a_delay(b):
    """isa-v0: CLR sets "delay = 0": the first tick after it executes the word at START."""
    await b.run(0, halted([SETP(0, 0, 15), SETP(0, 1, 15), SETP(0, 0, 15)]), clkdiv=60)
    await b.clock(60 * 20)                                          # inside the second delay
    expect(b.level(0, b.n), 1, "the pad in the delay")
    first = b.n
    r = await b.ctrl(0, RUN | CLR)
    await b.until(r.edge + 1 + 60)
    expect(b.changes(0, first), [(r.edge + 1 + 60, 0)], "the word at START, CLKDIV after the CLR")


@promise("S4", "G13", "X8", "G4", "G5", "G6", "G1", "G3", "L10")
async def test_clr_keeps_the_configuration(b):
    """isa-v0: "CLKDIV, START, SHIFT, JMPPIN, PTR and the program memory are unchanged."  isa-v1, LINK: "Engine CLR
    does not change it"; POLY: "CLR does not change it"."""
    words = halted([SETP(0, 1), SETP(0, 0),                         # 33: ticks CLKDIV apart
                    SET(X, 1), MOV(OSR, X), OUT(1, 1),              # 35: OUT_RIGHT = 1 sends OSR[0]
                    IN(11, 1), MOV(OSR, ISR), SHOW,                 # 38: IN_RIGHT = 0 puts the bit into ISR[0]
                    JMP(43, PIN_1), SETP(2, 1),                     # 41: JMPPIN = 11 is high, so word 42 is skipped
                    CRC_ONES(), MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW])        # 43: 15 ones for a POLY of 15 bits
    await b.load(2, words, at=33, clkdiv=5, start=33, shift=OUT_RIGHT, jmppin=11, poly=0x4CD1, link=LINK_ON | 1)
    await b.cfg(2, PTR, 51)
    b.pin(11, 1)
    for turn in range(3):
        await b.ctrl(2, CLR)
        t = await b.go(2, 5)
        await b.until(t + 5 * 15)
        if not turn:
            expect(b.changes(1, 1), [(t + 5 * 4, 1)], "OUT_RIGHT after a CLR")
        expect(b.changes(0, t), [(t, 1), (t + 5, 0)], "START and CLKDIV after a CLR")
        expect(b.bus(t + 5 * 7), 1, "IN_RIGHT after a CLR")
        expect(b.level(2, b.n), 0, "JMPPIN after a CLR")
        expect((b.bus(t + 5 * 11), b.bus(t + 5 * 13)), (0xFF, 0x7F), "POLY after a CLR")
        expect(await b.status(2) & TX_FULL, TX_FULL, "LINK after a CLR")
    await b.ctrl(2, 0)
    for w in halted([SETP(4, 1)]):                                  # PTR is still 51
        await b.send(PROG, 2, 0, (w & 0xFF00) | (w & 0xFF if w >> 12 else 52 % 32))
    await b.cfg(2, START, 51)
    t = await b.go(2, 5)
    await b.until(t + 12)
    expect(b.level(4, b.n), 1, "PTR after three CLRs")


# ============================================================================================================== FIFOs


@promise("A4", "C6", "C7", "C12", "C13", "D4", "R9", "C11", "C14", "F7", "F8", "A1", "A2")
async def test_sixteen_bytes_fit_and_come_out_in_order(b):
    """isa-v1, Parameters: 16 "bytes in each TX and each RX FIFO".  isa-v0: "TX_FULL = 0 in a PUSH frame means that
    byte was accepted; RX_VALID = 1 in a POP frame means rx_head is exactly the byte removed"."""
    for eng in range(4):
        await b.load(eng, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
        await b.ctrl(eng, CLR)
        data = [b.rng.getrandbits(8) for _ in range(19)]
        for k, v in enumerate(data):                                # the reply describes the state before the push
            r = await b.push(eng, v)
            expect(r.status, TX_EMPTY if k == 0 else 0 if k < 16 else TX_FULL, f"status in the reply of push {k + 1}")
        await b.ctrl(eng, RUN)
        await b.clock(70)
        expect(await b.status(eng), RX_VALID | RX_FULL | TX_EMPTY | RUNNING | STALLED,
               "status after 16 bytes went through")
        for k in range(18):
            r = await b.pop(eng)
            want = (RX_VALID if k < 16 else 0) | (RX_FULL if k == 0 else 0) | TX_EMPTY | RUNNING | STALLED
            expect((r.status, r.head), (want, data[k] if k < 16 else 0), f"reply of pop {k + 1} of engine {eng}")


@promise("C14", "R9", "C9")
async def test_each_status_bit_by_itself(b):
    """isa-v0: "bit 0 RX_VALID, 1 TX_FULL, 2 RUNNING, 3 STALLED, 4 TX_EMPTY, 5 RX_FULL, 6 RX_OVF ... 7 zero".  isa-v1:
    "rx_head reads 0 while RX_VALID is 0"."""
    async def is_now(status, head, what):
        r = await b.send(STATUS, 2)
        expect((r.id, r.status, r.head), (0x6D, status, head), what)

    await b.load(2, [JMP(0)])
    await is_now(0x10, 0, "stopped and empty")
    await b.ctrl(2, RUN)
    await is_now(0x14, 0, "running")
    await b.push(2, 1)
    await is_now(0x04, 0, "running with a byte to send")
    for k in range(15):
        await b.push(2, k)
    await is_now(0x06, 0, "running with 16 bytes to send")
    await b.ctrl(2, 0)
    await is_now(0x02, 0, "stopped with 16 bytes to send")
    t = await b.run(2, halted([SET(X, 0x5E), MOV(ISR, X, INVERT), PUSH()]))
    await b.until(t + 5)
    await is_now(0x15, 0xA1, "one byte received")
    t = await b.run(2, halted([SET(X, 15), MOV(ISR, X, REVERSE), PUSH(), JMP(1, X_DEC)]))
    await b.until(t + 70)
    await is_now(0x35, 0xF0, "16 bytes received")
    await b.pop(2)
    await is_now(0x15, 0x70, "15 bytes received")
    t = await b.run(2, halted([SET(X, 16), PUSH_NOBLOCK(), JMP(1, X_DEC), PULL()]))
    await b.until(t + 70)
    await is_now(0x7D, 0, "16 bytes received, one lost, and stalled in a PULL")


@promise("C12", "C13", "M8", "C6", "C7", "C11")
async def test_the_acknowledge_is_decided_at_the_8th_bit(b):
    """isa-v0: "PUSH executes only if `accept_push`; POP only if `accept_pop`", both latched "after the 8th rising
    edge": what happens in the rest of the frame does not change it."""
    # A full TX FIFO from which the engine takes a byte in the middle of the frame: still refused.
    await b.load(0, halted([WAIT(1, 1), PULL(), SHOW]))
    await b.ctrl(0, CLR)
    for k in range(16):
        await b.push(0, 0x40 + k)
    await b.ctrl(0, RUN)
    b.release(1, 1, b.next_frame().bit8 + 40)
    r = await b.push(0, 0xEE)
    expect(r.status & TX_FULL, TX_FULL, "TX_FULL at the 8th bit")
    r = await b.push(0, 0xDD)
    expect(r.status & TX_FULL, 0, "TX_FULL in the next frame")
    await b.load(0, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
    # PC is at the last word, a jump to itself: word 3 now
    await b.ctrl(0, RUN)
    await b.clock(80)
    expect(await b.pop_all(0), [*range(0x41, 0x50), 0xDD], "bytes that were accepted")
    # An empty RX FIFO into which the engine puts a byte in the middle of the frame: not popped.
    b.pin(1, 0)
    await b.run(0, halted([SET(X, 0x2F), MOV(ISR, X), WAIT(1, 1), PUSH()]))
    b.release(1, 1, b.next_frame().bit8 + 40)
    r = await b.pop(0)
    expect((r.status & RX_VALID, r.head), (0, 0), "the reply of a POP frame that finds nothing at the 8th bit")
    expect(await b.pop_all(0), [0x2F], "the byte is still there")


@promise("C13", "M10", "L2", "C6", "C7", "E1", "M6")
async def test_no_byte_is_lost_under_load(b):
    """isa-v0: "the latched status is an exact acknowledgement". Four engines pass bytes on at different speeds while
    the host pushes and pops without a pause."""
    speeds = (1, 7, 40, 100)
    for eng, div in enumerate(speeds):
        await b.run(eng, [PULL(), MOV(ISR, OSR, INVERT), PUSH(), JMP(0)], clkdiv=div)
    sent, got = [[] for _ in range(4)], [[] for _ in range(4)]
    for k in range(260):
        eng = b.rng.randrange(4)
        if b.rng.random() < (0.8 if k // 40 % 2 == 0 else 0.2) and k < 240:
            v = b.rng.getrandbits(8)
            if not (await b.push(eng, v)).status & TX_FULL:
                sent[eng].append(v ^ F)
        else:
            r = await b.pop(eng)
            if r.status & RX_VALID:
                got[eng].append(r.head)
    for _ in range(3):
        await b.clock(16 * 4 * speeds[-1])
        for eng in range(4):
            got[eng] += await b.pop_all(eng)
    expect(got, sent, "the bytes through the four engines")


# ====================================================================================================== the host port


@promise("C2", "C5", "A2", "E1", "S2", "C1", "C3")
async def test_every_field_of_the_frame(b):
    """isa-v0: "`[23:21] cmd | [20:19] eng | [18:16] reg | [15:0] data`". Four engines, each with a program, a speed
    and a register set of its own, loaded turn and turn about."""
    values = [0x91, 0x62, 0xA4, 0x5D]
    programs = [halted([*byte(X, v), MOV(OSR, X), [OUT(0, 4), OUT(8, 8), OUT_DIR(8, 8), OUT(4, 3)][eng],
                        PUSH_NOBLOCK()])
                for eng, v in enumerate(values)]
    for eng in range(4):
        await b.cfg(eng, PTR, 10 * eng)
        await b.cfg(eng, START, 10 * eng)
        await b.cfg(eng, CLKDIV, 3 * eng + 1)
        await b.cfg(eng, SHIFT, OUT_RIGHT if eng % 2 else 0)
    for k in range(6):
        for eng in (2, 0, 3, 1):
            w = programs[eng][k]
            await b.send(PROG, eng, 0, w & 0xFFE0 | (w + 10 * eng) % 32 if w >> 12 == 0 else w)
    starts = [await b.go(eng, 3 * eng + 1) for eng in range(4)]
    await b.clock(100)
    # OUT(0, 4) with OUT_RIGHT = 0 sends the top four bits, OUT(4, 3) with 1 the lowest three.
    expect(b.rows(b.n, b.n), [(0x9 | (0x5D & 7) << 4, 0x62, 0xA4)], "pads written by the four engines")
    for eng, pads in enumerate((0, 9, None, 6)):
        if pads is not None:
            want = starts[eng] + 3 * (3 * eng + 1)
            expect(b.changes(pads, 1)[0][0], want, f"the edge at which engine {eng} writes")
    for eng in range(4):
        expect([await b.status(eng), await b.pop_all(eng)], [RX_VALID | RUNNING | TX_EMPTY, [0]], f"engine {eng}")


@promise("C2", "C3", "C6", "C7", "C4")
async def test_fields_a_command_does_not_use(b):
    """isa-v0 names for each command what it does with eng, reg and data. Reading 10(a) of promises.md: the fields
    that it does not name are ignored. STATUS does "none"."""
    await b.load(1, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
    await b.cfg(1, PTR, 1)
    for reg in range(8):                                            # STATUS with every register number and any data
        r = await b.send(STATUS, 1, reg, [0xFFFF, 0x0001, 0x0003, b.rng.getrandbits(16)][reg % 4])
        expect(r.status, TX_EMPTY, "the engine has not started")
    await b.send(PROG, 1, 7, MOV(ISR, OSR, INVERT))                 # word 1, whatever reg says
    await b.ctrl(1, RUN | CLR)
    for reg in range(8):
        await b.send(HOST_PUSH, 1, reg, 0xFF00 ^ reg << 13 | 0x30 + reg)
    await b.clock(40)
    for reg in range(8):
        r = await b.send(POP, 1, reg, 0xFFFF)
        expect((r.status & RX_VALID, r.head), (RX_VALID, 0xCF - reg), "a byte pushed and popped with odd fields")
    expect(await b.status(1), RUNNING | STALLED | TX_EMPTY, "afterwards")


@promise("G14", "C5", "G3", "G4", "G5", "G6")
async def test_config_bits_without_a_name(b):
    """isa-v0, Config registers, column "Bits". Reading 9(a) of promises.md: bits of the data that a register does not
    have are ignored. START is not among them since 2026-12-29: its bits 15:8 are LAST, here 0 for word 63."""
    await b.load(0, [WAIT(1, 1), OUT(0, 1), MOV(OSR, ISR), SHOW, JMP(46, PIN_1), SETP(1, 1), JMP(46), JMP(47)], at=40)
    await b.cfg(0, START, 40)
    await b.cfg(0, SHIFT, 0xFFFC | OUT_RIGHT)
    await b.cfg(0, JMPPIN, 0xFFF0 | 2)
    await b.cfg(0, LINK, 0xFFF8 | 3)                                # EN is 0
    await b.cfg(0, PTR, 0xFF00 | 46)
    await b.send(PROG, 0, 0, SETP(2, 1))                            # word 46 in place of what was there
    await b.ctrl(0, 0xFFF8 | RUN | CLR)
    b.pin(2, 1)
    b.pin(1, 1)
    await b.clock(10)
    expect(b.rows(b.n, b.n), [(0b100, 0, 0)], "pads: OUT of a 0, JMP on input 2 taken, word 46 has run")
    expect(await b.status(0) & (TX_FULL | RUNNING), RUNNING, "status: not linked, running")
    await b.ctrl(0, 0xFFF8)
    expect(await b.status(0) & RUNNING, 0, "status after a CTRL write with bits 2 to 0 at 0")


@promise("C8", "C4", "W3", "W7")
async def test_command_6_is_the_second_bank_and_its_reserved_registers_do_nothing(b):
    """isa-v1: "6 is CFG2, see "CRC of 32 bits", and 7 is MEM, see "Frame memory". Every frame but a PEEK frame and a
    MEM frame still returns ID, status and rx_head."; CRC of 32 bits: "Register 0 of it is POLYH ... Registers 3 to 6,
    and registers 1, 2 and 7 of the other engines, are reserved and a write to them is ignored." Engine 1 shows its
    registers and what ONES loads, before and after. Host commands 5 and 7 and registers 1, 2 and 7 of engine 0 are
    not sent here (until 2026-12-31 the sentence called registers 1 to 6 of every engine reserved).
    Until 2026-12-31 this test also sent command 7 with every register and saw that it did nothing: command 7 is
    the frame memory's since, and test_spec_only_frame.py has its tests."""
    words = [SET(X, 0x5A), MOV(ISR, X), PUSH(), SETP(0, 1), SET(Y, 0x33), WAIT(1, 1), CRC_ONES(), *DUMP32]
    for eng in (0, 2, 3):
        await b.run(eng, halted([SETP(eng + 3, 1)]))
    t = await b.run(1, halted(words), poly=0x0021, shift=OUT_RIGHT, jmppin=2)
    await b.cfg(1, LINK, 3)                                         # EN is 0
    await b.until(t + 8)
    idle = (1 | 1 << 3 | 1 << 5 | 1 << 6, 0, 0)                     # this engine's pad 0 and one of each other
    for running in (1, 0):
        await b.ctrl(1, running)
        await b.push(1, 0x77)
        await b.cfg(1, PTR, 3)
        for reg in range(1, 8):
            for data in (0xFFFF, b.rng.getrandbits(16), 0):
                r = await b.send(CFG2, 1, reg, data)
                expect((r.id, r.status, r.head), (0x6D, RX_VALID | STALLED | (RUNNING if running else 0), 0x5A),
                       f"reply of command 6, register {reg}")
        expect(b.rows(b.n, b.n), [idle], "pads")
    for w in (SETP(1, 1), JMP(4)):                                  # PTR is still 3
        await b.send(PROG, 1, 0, w)
    expect(await b.pop_all(1), [0x5A], "the RX FIFO")
    await b.push(1, 0x77)                                           # the byte that the stopped engine was given stays
    await b.ctrl(1, RUN)                                            # no CLR: it goes on in its WAIT
    e = b.n + 8
    b.release(1, 1, e)
    await b.until(e + len(DUMP32) + 2)
    expect(dumped32(b, e + 2), (0, 0x5A, 0x33, 0, 0x3F), "OSR, X, Y, ISR, and ONES with POLY = 0021 and POLYH = 0")
    expect(await b.status(1), RUNNING, "status: the pushed byte is still in the TX FIFO, CLKDIV and LINK as written")
    expect(b.rows(b.n, b.n)[0][0], idle[0], "pads of the other engines, and of this one without its word 3")
    t = await b.go(1)
    await b.until(t + 8)
    expect(b.rows(b.n, b.n)[0][0], idle[0] | 2, "pads after word 3 has been replaced: START and JMPPIN as written")
    # Register 0 of the second bank is this engine's POLYH and nothing else.
    await b.ctrl(1, 0)
    await b.cfg(1, PTR, 3)
    for w in words[3:5]:
        await b.send(PROG, 1, 0, w)
    for eng, high in ((1, 0x0400), (2, 0x8000)):
        await b.cfg2(eng, POLYH, high)
    b.pin(1, 0)
    await b.ctrl(1, CLR)
    await b.ctrl(1, RUN)                                            # "unchanged by CLR"
    e = b.n + 8
    b.release(1, 1, e)
    await b.until(e + len(DUMP32) + 2)
    expect(dumped32(b, e + 2)[4], 0x07FFFFFF, "ONES with POLY = 0021 and POLYH = 0400")


async def broken_off(b, value, late):
    """23 bits of a frame. CS rises, and SCK rises for the 24th time that many clocks later."""
    b.pin(CS, 0)
    for i in range(24):
        b.pin(MOSI, value >> 23 - i & 1)
        await b.clock(4)
        if i == 23:
            b.pin(CS, 1)
            await b.clock(late)
        b.pin(SCK, 1)
        await b.clock(4)
        b.pin(SCK, 0)
    await b.clock(4)


@promise("C18", "C10", "U4", "C1")
async def test_frames_shorter_and_longer_than_24_clocks(b):
    """isa-v0: "CS high resets the bit counter, so frames shorter than 24 clocks are discarded and clocks beyond 24
    are ignored."; the ID "is valid on clocks 1..8".  isa-v1: a frame broken off after 23 bits, with SCK rising 1
    clock after CS."""
    await b.load(0, halted([SETP(0, 1)]))
    await b.push(0, 0x99)
    right = [int(c) for c in f"{0x6D0000:024b}"]                    # status 00: stopped, a byte in the TX FIFO
    for clocks in range(24):
        r = await b.frame(CFG << 21 | CTRL << 16 | RUN, clocks=clocks)
        expect(r.bits, right[:clocks], f"the reply of a frame of {clocks} clocks")
    r = await b.send(STATUS, 0)
    expect((r.id, r.status, r.head), (0x6D, 0, 0), "a whole frame after the short ones")
    for late in (1, 2, 3):                                          # SCK rises for the 24th time when CS is high again
        await broken_off(b, CFG << 21 | CTRL << 16 | RUN, late)
        expect(await b.status(0), 0, f"status after 23 bits and an SCK pulse {late} clocks behind CS")
    expect(b.rows(b.n, b.n), [(0, 0, 0)], "the engine never ran")
    # Longer ones: the bits behind the 24th are a second PUSH, and a CTRL write that would start the engine.
    more = [int(c) for v in (HOST_PUSH << 21 | 0xEE, CFG << 21 | CTRL << 16 | RUN) for c in f"{v:024b}"]
    lengths = (25, 31, 32, 33, 47, 48, 49, 56, 72)
    for k, clocks in enumerate(lengths):
        r = await b.frame(HOST_PUSH << 21 | 0xA0 + k, clocks=clocks, tail=more)
        expect((r.id, r.status, r.head), (0x6D, 0, 0), f"reply of a frame of {clocks} clocks")
    await b.load(0, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
    expect(b.rows(b.n, b.n), [(0, 0, 0)], "the engine has still not run")
    await b.ctrl(0, RUN)
    await b.clock(60)
    expect(await b.pop_all(0), [0x99, *(0xA0 + k for k in range(len(lengths)))],
           "one byte from each of the long frames")


@promise("M1", "M3", "M6", "C19", "C20", "C21", "C22", "U2", "U1", "C13")
async def test_frames_at_the_limits_and_slower(b):
    """isa-v1: "SCK is high for at least 4 core clocks and low for at least 4."; "Commands are carried out correctly
    at any timing within the limit above".  isa-v0: CS low 4 before the first rise, 4 after the 24th, high 4 between
    frames; "the final SCK falling edge is optional".  isa-v1: SCK low 2 clocks before CS falls. And the reply "is
    right from 2 high and 3 low on"."""
    await b.run(0, [PULL(), MOV(ISR, OSR, INVERT), PUSH(), JMP(0)])
    idle = RUNNING | STALLED | TX_EMPTY
    slow = lambda: b.rng.choice((4, 4, 5, 6, 7, 11))                # noqa: E731
    shapes = [dict(late_fall=k) for k in (0, 1, 2)]                 # SCK low 4, 3 and 2 clocks before CS falls
    shapes += [dict(high=high, low=low) for high, low in ((2, 3), (2, 4), (3, 3), (4, 3), (2, 9), (9, 3))]
    shapes += [dict(high=slow(), low=slow(), lead=slow(), hold=slow(), gap=slow()) for _ in range(12)]
    for shape in shapes:
        v = b.rng.getrandbits(8)
        for _ in range(2):                                          # twice, so that each shape also follows itself
            r = await b.send(HOST_PUSH, 0, 0, v, **shape)
            expect((r.id, r.status, r.head), (0x6D, idle, 0), f"reply of a PUSH with {shape}")
            r = await b.send(POP, 0, 0, 0, **shape)
            expect((r.id, r.status, r.head), (0x6D, idle | RX_VALID, v ^ F), f"reply of a POP with {shape}")


@promise("U1", "M1", "M6", "U5", "U2", "C19", "C20", "C21", "C22")
async def test_a_host_with_a_clock_of_its_own(b):
    """isa-v1, Rules for the host's pins: "Under these rules and the earlier ones, and with no pin delays, every frame
    works, at any phase between the host's edges and the core clock."  MOSI is right only while it has to be."""
    await b.run(2, [PULL(), MOV(ISR, OSR, INVERT), PUSH(), JMP(0)])
    idle = RUNNING | STALLED | TX_EMPTY
    for k in range(40):
        v, slack = b.rng.getrandbits(8), (0, 0, 25_000, 90_000)[k % 4]
        r = await b.free_frame(HOST_PUSH << 21 | 2 << 19 | v, slack)
        expect((r.id, r.status, r.head), (0x6D, idle, 0), f"reply of PUSH {k}")
        r = await b.free_frame(POP << 21 | 2 << 19, slack)
        expect((r.id, r.status, r.head), (0x6D, idle | RX_VALID, v ^ F), f"reply of POP {k}")


@promise("M2")
async def test_the_reply_is_late_when_sck_is_too_fast(b):
    """isa-v1: "In RTL simulation, with no pin delays, the reply comes out one bit late when SCK is high for 1 clock
    or low for 2". Outside the limits, so this holds the document's description, not a promise to a host. Reading 7(b)
    of promises.md: with SCK high for 1 clock the ID is right and what follows it is late."""
    await b.run(0, halted([SET(X, 0x65), MOV(ISR, X, INVERT), PUSH()]))
    right = [int(c) for c in f"{0x6D159A:024b}"]
    r = await b.send(STATUS, 0)
    expect(r.bits, right, "the reply at the limits")
    for high in (4, 6, 9):
        r = await b.send(STATUS, 0, high=high, low=2, check=False)
        expect(r.bits, [0, *right[:23]], f"SCK {high} high and 2 low")
    for low in (3, 4, 9):
        r = await b.send(STATUS, 0, high=1, low=low, check=False)
        expect((r.bits[:8], r.bits[9:]), (right[:8], right[8:23]), f"SCK 1 high and {low} low")


@promise("M4", "M5", "C1", "C9", "C11", "C10")
async def test_miso_moves_two_clocks_after_sck_is_seen_low(b):
    """isa-v1: "MISO changes two clocks after the edge that samples SCK low"; "the new bit is on MISO within 3 core
    clocks ... of SCK falling at the pin"."""
    for v in (0xAA, 0x55, 0xFF, 0x00):
        await b.run(0, halted([*byte(X, v), MOV(ISR, X), PUSH()]))
        for high, low in ((4, 4), (5, 8)):
            n = b.n
            r = await b.send(STATUS, 0, high=high, low=low)
            expect((r.id, r.status, r.head), (0x6D, 0x15, v), "the reply")
            # the k-th fall of SCK comes half a clock after this edge
            for k in range(1, 24):
                fall = n + 4 + k * high + (k - 1) * low
                shown = [b.trace[e][0] >> MISO for e in range(fall + 1, fall + 4)]
                expect(shown, [r.bits[k - 1]] * 2 + [r.bits[k]], f"MISO 1, 2 and 3 edges after fall {k}")
                steady = {b.trace[e][0] >> MISO for e in range(fall + 3, fall + low + high + 1)}
                expect(steady, {r.bits[k]}, f"MISO between falls {k} and {k + 1}")


async def frame_with_short_mosi(b, value, before, after):
    """MOSI has the right level from so many clocks before SCK rises until half a clock after edge `after`."""
    b.pin(CS, 0)
    for i in range(24):
        m = value >> 23 - i & 1
        b.pin(MOSI, 1 - m)
        await b.clock(4 - before)
        b.pin(MOSI, m)
        await b.clock(before)
        b.pin(SCK, 1)
        await b.clock(1 + after)
        b.pin(MOSI, 1 - m)
        await b.clock(3 - after)
        if i < 23:
            b.pin(SCK, 0)
    b.pin(CS, 1)
    b.pin(SCK, 0)
    await b.clock(4)


@promise("M7", "U5")
async def test_mosi_counts_at_edge_0_only(b):
    """isa-v1: "A bit is counted at edge 2, with the MOSI level sampled at edge 0."; "MOSI is stable until the port has
    sampled the SCK rise"."""
    await b.run(3, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
    for before, after in ((1, 0), (0, 0), (0, 1), (3, 0)):
        for v in (0x5A, 0xA5, 0x00, 0xFF, b.rng.getrandbits(8)):
            await frame_with_short_mosi(b, HOST_PUSH << 21 | 3 << 19 | v, before, after)
            r = await b.pop(3)
            expect((r.status & RX_VALID, r.head), (RX_VALID, v),
                   f"a byte pushed with MOSI right {before} clocks before SCK")


@promise("M8", "C12", "C13", "C11")
async def test_the_moment_the_status_is_taken(b):
    """isa-v1: "status, rx_head and the two accept flags are taken at edge 3 and show the chip as it stands after edge
    2: an instruction that completes at edge 2 is in them, one that completes at edge 3 is not."  Edges of the 8th
    bit."""
    fill = [SET(X, 15), MOV(ISR, X), PUSH(), JMP(1, X_DEC)]
    base = RUNNING | TX_EMPTY
    for k in (0, 1, 2, 3, 4):                                       # the instruction completes at edge k of the 8th bit
        seen, wait = k <= 2, STALLED if k - 1 > 2 else 0            # wait: the WAIT one edge earlier is still stalled

        async def aligned(words, cmd, data=0, bytes_waiting=0, ahead=1, k=k):
            """Word n - ahead of the program is a WAIT; the instruction so many words behind it completes at edge k."""
            b.pin(1, 0)
            await b.load(0, halted(words))
            await b.ctrl(0, CLR)
            for v in range(bytes_waiting):
                await b.push(0, 0x20 + v)
            await b.ctrl(0, RUN)
            await b.clock(70)
            b.release(1, 1, b.next_frame().bit8 + k - ahead)
            r = await b.send(cmd, 0, 0, data)
            return r.status, r.head

        got = await aligned([SET(X, 0x6B), MOV(ISR, X), WAIT(1, 1), PUSH()], POP)
        expect(got, (base | RX_VALID, 0x6B) if seen else (base | wait, 0), f"a PUSH at edge {k}, in the reply of a POP")
        expect(await b.pop_all(0), [] if seen else [0x6B], f"what a POP leaves of a byte pushed at edge {k}")
        got = await aligned([WAIT(1, 1), PULL()], STATUS, bytes_waiting=1)
        expect(got, (base if seen else RUNNING | wait, 0), f"a PULL of the last byte at edge {k}")
        got = await aligned([WAIT(1, 1), PULL(15), WAIT(1, 0), PULL(), MOV(ISR, OSR), PUSH(), JMP(3)], HOST_PUSH, 0xE1,
                            bytes_waiting=16)
        expect(got, (RUNNING if seen else RUNNING | TX_FULL | wait, 0), f"a PULL from a full FIFO at edge {k}")
        b.pin(1, 0)
        await b.clock(80)
        expect(await b.pop_all(0), [*range(0x21, 0x30), *([0xE1] if seen else [])],
               f"a PUSH frame around a PULL at edge {k}")
        got = await aligned([WAIT(1, 1)], STATUS, ahead=0)
        expect(got, (base if seen else base | STALLED, 0), f"a WAIT that completes at edge {k}")
        got = await aligned([WAIT(1, 1), NOP, NOP, WAIT(2, 1)], STATUS, ahead=3)
        expect(got, (base | STALLED if seen else base, 0), f"a WAIT that begins to stall at edge {k}")
        got = await aligned([*fill, WAIT(1, 1), PUSH_NOBLOCK()], STATUS)
        expect(got, (base | RX_VALID | RX_FULL | (OVF if seen else wait), 15), f"a byte dropped at edge {k}")
        got = await aligned([SET(X, 14), *fill[1:], WAIT(1, 1), PUSH()], STATUS)
        expect(got, (base | RX_VALID | (RX_FULL if seen else wait), 14), f"the 16th byte at edge {k}")


async def at_command(b, words, k, cmd, reg, data, eng=0, before=(), **config):
    """Run words, which begin with a WAIT for input 1, so that the instruction after the WAIT completes k edges after
    the command edge of this frame. Returns its edge and the reply."""
    b.pin(1, 0)
    await b.load(eng, halted(words), **{"start": 0, **config})
    await b.ctrl(eng, CLR)
    for v in before:
        await b.push(eng, v)
    await b.ctrl(eng, RUN)
    await b.clock(60)
    e = b.next_frame().edge + k
    b.release(1, 1, e - 1)
    r = await b.send(cmd, eng, reg, data)
    expect(r.edge + k, e, "the bench's own sums")
    await b.clock(30)
    return e, r


@promise("M9", "M10", "M11", "M12", "M13", "X17", "G5", "G4", "C17", "X6", "G3")
async def test_the_moment_a_command_takes_effect(b):
    """isa-v1: "For the 24th bit, the command takes effect at edge 3."; "An instruction at the same edge still sees
    the chip as it was before the command ... It executes under the old RUN, SHIFT and JMPPIN". k = 0 is that edge."""
    for k in (-1, 0, 1):
        new = k > 0
        e, _ = await at_command(b, [WAIT(1, 1), PULL_NOBLOCK(), SHOW], k, HOST_PUSH, 0, 0xB7)
        expect(b.bus(e + 1), 0xB7 if new else 0, f"PULL NOBLOCK {k} edges after the command edge of a PUSH")
        e, r = await at_command(b, [SET(X, 15), MOV(ISR, X), PUSH(), JMP(1, X_DEC), WAIT(1, 1), PUSH_NOBLOCK()], k, POP,
                                0, 0)
        expect(r.head, 15, "the byte popped")
        expect(await b.status(0) & (OVF | RX_FULL), RX_FULL if new else OVF,
               f"PUSH NOBLOCK {k} edges after that of a POP")
        expect(await b.pop_all(0), [*range(14, -1, -1), *([0] if new else [])], "the bytes left")
        b.inputs_to(0x0008)                                         # input 3 is high, input 2 is low
        e, _ = await at_command(b, [WAIT(1, 1), JMP(3, PIN_1), SETP(0, 1), SETP(0, 0)], k, CFG, JMPPIN, 3, jmppin=2)
        expect(b.changes(0, e - 3), [] if new else [(e + 1, 1), (e + 2, 0)], f"JMP PIN {k} edges after that of JMPPIN")
        e, _ = await at_command(b, [SET(X, 1), MOV(OSR, X), WAIT(1, 1), OUT(8, 1)], k, CFG, SHIFT, OUT_RIGHT, shift=0)
        expect(b.bus(e) & 1, 1 if new else 0, f"OUT {k} edges after that of OUT_RIGHT")
        e, _ = await at_command(b, [MOV(ISR, NULL), WAIT(1, 1), IN(3, 1), MOV(OSR, ISR), SHOW], k, CFG, SHIFT, IN_RIGHT,
                                shift=0)
        expect(b.bus(e + 2), 0x80 if new else 1, f"IN {k} edges after that of IN_RIGHT")
        e, _ = await at_command(b, [WAIT(1, 1), CRC_ONES(), MOV(OSR, CRCL), SHOW], k, CFG, POLY, 0x0090, poly=0x0004)
        expect(b.bus(e + 2), F if new else 7, f"CRC ONES {k} edges after that of POLY")
        e, _ = await at_command(b, [CRC_ONES(), WAIT(1, 1), CRC(FROM_PIN), MOV(OSR, CRCL), SHOW], k, CFG, POLY, 0x0030,
                                poly=0x000C,
                                jmppin=0)
        expect(b.bus(e + 2), 0x7 ^ (0x30 if new else 0x0C), f"CRC PIN {k} edges after that of POLY")
        e, _ = await at_command(b, [CRC_ONES(), WAIT(1, 1), CRC(FROM_PIN), MOV(OSR, CRCL), SHOW], k, CFG, JMPPIN, 3,
                                poly=0x000C,
                                jmppin=2)
        expect(b.bus(e + 2), 0x7 if new else 0x7 ^ 0x0C, f"CRC PIN {k} edges after that of JMPPIN")
        e, _ = await at_command(b, [WAIT(1, 1), NOP, SETP(1, 1), SETP(1, 0), JMP(6), SETP(2, 1), JMP(6)], k, CFG, START,
                                5)
        expect((b.changes(1, e), b.changes(2, e)), ([(e + 1, 1), (e + 2, 0)], []),
               "START does nothing to a running program")


@promise("M14", "M15", "M16", "S3", "T1", "G2", "M11")
async def test_ctrl_works_in_two_steps(b):
    """isa-v1: "A CTRL write sets RUN and does CLR_OVF at edge 3, and does CLR at edge 4. At edge 4 the cleared engine
    executes nothing, whatever its divider says ... After RUN | CLR the first tick is the clock that ends at edge 4 +
    CLKDIV (edge 5 for CLKDIV 0 and 1)"."""
    def run_from(start, pads, ticks):
        """Pads 0 and 1 after so many words of WALK from that one on."""
        for k in range(start, start + ticks):
            w = WALK[k % 64]
            pads = pads & ~(1 << (w & 15)) | (w >> 6 & 1) << (w & 15)
        return pads

    await b.load(0, WALK)
    for div in (0, 1, 2, 3, 6):
        await b.ctrl(0, 0)
        await b.cfg(0, CLKDIV, div)
        step = max(div, 1)
        for start in (0, 1, 2, 3, 33):
            await b.cfg(0, START, start)                            # the engine is running, except the first time
            before = b.n - 1
            r = await b.ctrl(0, RUN | CLR)
            await b.until(r.edge + 1 + 6 * step)
            moves = [e for e in range(before, r.edge + 1) if (b.trace[e][0] ^ b.trace[e - 1][0]) & 3]
            if moves:                                               # up to edge 3 the old program goes on, tick by tick
                expect(all((e - moves[0]) % step == 0 for e in moves), True, "the ticks before the CLR")
                if step == 1:
                    expect(moves[-1], r.edge, "an engine with a tick every clock still executes at edge 3")
            pads = b.trace[r.edge][0] & 3
            want = [run_from(start, pads, max(0, (e - r.edge - 1) // step)) for e in range(r.edge + 1, b.n + 1)]
            expect([b.trace[e][0] & 3 for e in range(r.edge + 1, b.n + 1)], want,
                   f"CLKDIV {div}, START {start}: pads from edge 4 on")
    # CLR without RUN: one more instruction at edge 3, nothing at edge 4 or later, and PC is START.
    await b.cfg(0, CLKDIV, 1)
    await b.cfg(0, START, 6)
    r = await b.ctrl(0, CLR)
    await b.clock(20)
    expect(len({b.trace[e][0] & 3 for e in range(r.edge, b.n + 1)}), 1, "pads after CLR alone")
    pads = b.trace[b.n][0] & 3
    r = await b.ctrl(0, RUN)
    want = [run_from(6, pads, max(0, e - r.edge)) for e in range(r.last, b.n + 1)]
    expect([b.trace[e][0] & 3 for e in range(r.last, b.n + 1)], want,
           "pads after RUN: from START on, the first tick at edge 4")


@promise("M17", "C22", "C1")
async def test_miso_is_low_between_frames(b):
    """isa-v1: "MISO is driven at all times and reads 0 while CS is high". Reading 5(b) of promises.md: from 3 clocks
    after the rise of CS. SCK and MOSI may move meanwhile, for another device on the same wires."""
    await b.run(0, halted([MOV(ISR, NULL, INVERT), PUSH()]))
    for clocks in (24, 16, 5, 24):                                  # frames that end while MISO is 1
        await b.frame(STATUS, clocks=clocks, gap=0)
        rise = b.n                                                  # CS rises half a clock after this edge
        expect(b.trace[rise][0] >> MISO, 1, "MISO at the end of the frame")
        await b.clock(4)
        for _ in range(30):
            b.pin(MOSI, b.rng.getrandbits(1))
            b.pin(SCK, 1)
            await b.clock(4)
            b.pin(SCK, 0)
            await b.clock(4)
        expect({b.trace[e][0] >> MISO for e in range(rise + 3, b.n + 1)}, {0}, "MISO while CS is high")
        expect(await b.status(0), RX_VALID | RUNNING | TX_EMPTY, "the next frame")


async def frame_with_sck_high(b, value, first_fall, end_high):
    """A frame that begins with SCK high; it falls so many clocks after CS. end_high: SCK stays high at the end, too."""
    b.pin(SCK, 1)
    await b.clock(8)
    b.at(b.n + first_fall, b.pin, SCK, 0)
    r = await b.frame(value, lead=first_fall + 4, check=False, late_fall=0 if not end_high else 8,
                      gap=4 if not end_high else 12)
    return r


@promise("M18", "Y1", "Y2")
async def test_a_mode_3_host(b):
    """isa-v1: "The port is SPI mode 0 only. A mode 3 host reads the ID byte one bit early (0xDA in place of 0x6D),
    although its commands are carried out.\""""
    await b.load(0, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
    for value in (CFG << 21 | CTRL << 16 | RUN | CLR, HOST_PUSH << 21 | 0xC6, HOST_PUSH << 21 | 0x39):
        r = await frame_with_sck_high(b, value, 4, True)
        expect(r.id, 0xDA, "the ID as a mode 3 host reads it")
    expect(await b.pop_all(0), [0xC6, 0x39], "two bytes pushed in mode 3 through a program started in mode 3")


@promise("U3", "U2", "Y2")
async def test_sck_falling_inside_the_frame(b):
    """isa-v1: an SCK fall that reaches the port inside the new frame: "the host reads the ID byte one bit early (0xDA
    in place of 0x6D), like a mode 3 host. Status, rx_head and the command are still right.\""""
    await b.run(0, [PULL(), MOV(ISR, OSR), PUSH(), JMP(0)])
    idle = RUNNING | STALLED | TX_EMPTY
    for fall in (1, 2, 3, 5):                                       # clocks after CS has fallen
        v = 0x80 | b.rng.getrandbits(7)
        r = await frame_with_sck_high(b, HOST_PUSH << 21 | v, fall, False)
        expect((r.id, r.status, r.head), (0xDA, idle, 0), f"reply of a PUSH, SCK falls {fall} clocks after CS")
        r = await frame_with_sck_high(b, POP << 21, fall, False)
        expect((r.id, r.status, r.head), (0xDA, idle | RX_VALID, v),
               f"reply of a POP, SCK falls {fall} clocks after CS")
        r = await b.send(STATUS, 0)
        expect((r.id, r.status, r.head), (0x6D, idle, 0), "the next frame, by the rules")


# ============================================================================================================= RX_OVF


@promise("O2", "O1", "O3", "S1", "G2", "M14")
async def test_clr_ovf_clears_the_flag_and_nothing_else(b):
    """isa-v1: "CLR_OVF clears that engine's RX_OVF flag and nothing else: the program, the registers and both FIFOs
    carry on. RUN is still taken from bit 0 of the same write"."""
    words = [SET(X, 16), MOV(ISR, X), PUSH_NOBLOCK(), JMP(1, X_DEC), SET(X, 100), SET(Y, 90), CRC_ONES(),
             CRC(FROM_CRC, 1), MOV(OSR, X), SHOW, PULL_NOBLOCK(), OUT_DIR(8, 8), MOV(OSR, CRCL), OUT(0, 6),
             JMP(7, X_DEC, 2), JMP(7, Y_DEC)]
    await b.load(1, words, clkdiv=7, poly=0xB400)
    runs = []
    for value in (None, RUN | CLR_OVF):
        await b.reset()
        await b.cfg(1, CLKDIV, 7)
        await b.cfg(1, POLY, 0xB400)
        for v in range(12):
            await b.push(1, 0x90 + v)
        t = (await b.ctrl(1, RUN)).edge + 7
        await b.until(t + 7 * 70)
        expect(await b.status(1), RX_VALID | RUNNING | RX_FULL | OVF, "17 pushes into 16 places")
        await (b.status(1) if value is None else b.ctrl(1, value))
        r = await b.send(STATUS, 1)
        expect(r.status, RX_VALID | RUNNING | RX_FULL | (OVF if value is None else 0), f"status after CTRL = {value}")
        await b.until(t + 7 * 1000)
        runs.append(b.rows(t, t + 7 * 1000))
        expect(await b.pop_all(1), [*range(16, 0, -1)], "the bytes received")
        expect(await b.status(1) & OVF, OVF if value is None else 0, "RX_OVF after the FIFO has been emptied")
    expect(next((k for k, (one, two) in enumerate(zip(*runs)) if one != two), None), None,
           "first clock at which the program noticed")
    # A CTRL write without bit 2 leaves the flag alone, and without bit 0 the one that clears it stops the engine.
    t = await b.run(1, halted(words[:4]))
    await b.until(t + 70)
    for value in (RUN, 0, RUN, CLR_OVF):
        await b.ctrl(1, value)
        want = RX_VALID | RX_FULL | TX_EMPTY | (RUNNING if value & RUN else 0) | (0 if value & CLR_OVF else OVF)
        expect(await b.status(1), want, f"status after CTRL = {value}")


@promise("O4", "M14", "M10")
async def test_a_drop_in_the_clock_of_the_clear_is_kept(b):
    """isa-v1: "If the engine drops a byte in the same clock as the clear, the flag stays set: a drop is never
    lost.\""""
    fill = [SET(X, 15), PUSH(), JMP(1, X_DEC), WAIT(1, 1)]
    for k in (-2, -1, 0, 1, 2):
        await at_command(b, [*fill, PUSH_NOBLOCK()], k, CFG, CTRL, RUN | CLR_OVF)
        expect(await b.status(0) & OVF, 0 if k < 0 else OVF, f"RX_OVF after a drop {k} edges after the clear")
        # A flag that was there before goes, whether or not another byte is dropped an edge earlier.
        await at_command(b, [*fill[:1], PUSH(), JMP(1, X_DEC), PUSH_NOBLOCK(), WAIT(1, 1), PUSH_NOBLOCK()], k, CFG,
                         CTRL, RUN | CLR_OVF)
        expect(await b.status(0) & OVF, 0 if k < 0 else OVF,
               f"RX_OVF after two drops, the second {k} edges after the clear")


# ============================================================================================================== links



def echo(at=0):
    """A program that sends every byte of its TX FIFO back, for loading at word `at`."""
    return [PULL(), MOV(ISR, OSR), PUSH(), JMP(at)]


async def contents(b, eng, pc=0):
    """What is in the TX FIFO of a stopped engine, brought out through its RX FIFO, which must be empty and not
    linked. CLR would empty the TX FIFO too, so the engine goes on from the word it stands at, `pc`."""
    await b.load(eng, echo(pc), at=pc)
    await b.ctrl(eng, RUN)
    await b.clock(80)
    got = await b.pop_all(eng)
    await b.ctrl(eng, 0)
    return got


@promise("G7", "L1", "L3", "L10", "L11", "L13", "E1", "G13", "C5")
async def test_a_link_between_every_two_engines(b):
    """isa-v1, LINK: "while EN = 1, this engine's TX FIFO is fed from engine SRC's RX FIFO"; "with no host frame in
    between"."""
    for eng in range(4):
        await b.run(eng, [PULL(), MOV(ISR, OSR, INVERT if eng % 2 else REVERSE), PUSH(), JMP(0)])
    change = lambda eng, v: v ^ F if eng % 2 else reverse(v)        # noqa: E731
    for dst in range(4):
        for src in range(4):
            if src == dst:
                continue
            await b.cfg(dst, LINK, LINK_ON | src)
            v = b.rng.getrandbits(8)
            await b.push(src, v)
            for eng in range(4):
                r = await b.pop(eng) if eng != src else await b.send(STATUS, eng)
                want = RUNNING | STALLED | TX_EMPTY | (TX_FULL | RX_VALID if eng == dst else 0)
                expect((r.status, r.head), (want, change(dst, change(src, v)) if eng == dst else 0),
                       f"engine {eng} after a byte went from {src} to {dst}")
            await b.cfg(dst, LINK, src)                             # EN = 0
            await b.push(src, v)
            expect(await b.pop_all(dst), [], f"bytes for engine {dst} after its link was switched off")
            expect(await b.pop_all(src), [change(src, v)], f"engine {src} is open to the host again")


@promise("L1", "L2", "L3", "M9", "M10", "C17")
async def test_a_link_moves_one_byte_every_clock(b):
    """isa-v1: "On every core clock, for each enabled link: if the source RX FIFO is not empty and the destination TX
    FIFO is not full, one byte moves". The link is switched on at a command edge E: bytes cross at E + 1 to E + 16."""
    data = [*range(15, -1, -1)]
    await b.load(1, halted([SET(X, 15), MOV(ISR, X), PUSH(), JMP(1, X_DEC)]))
    # the edge of the first PULL after E, how many follow on it
    for first, pulls in ((1, 17), (1, 1), (2, 1), (1, 2)):
        b.pin(1, 0)
        await b.load(2, halted([SET(X, 0x77), WAIT(1, 1), *[PULL_NOBLOCK()] * pulls, SHOW]))
        await b.go(1)
        await b.clock(70)
        await b.ctrl(1, 0)                                          # the source is stopped: "RUN plays no part"
        await b.go(2)
        e = b.next_frame().edge
        b.release(1, 1, e + first - 1)
        await b.cfg(2, LINK, LINK_ON | 1)
        await b.clock(30)
        got = pulls - (first == 1)                                  # all but a PULL at E + 1 find a byte
        expect(b.bus(e + first + pulls), [0x77, *data][got], f"OSR after {pulls} PULLs from E + {first} on")
        await b.cfg(2, LINK, 0)
        expect(await b.status(1), TX_EMPTY, "the source is empty")
        await b.ctrl(2, 0)
        expect(await contents(b, 2, pulls + 3), data[got:], "bytes that crossed and were not pulled")


@promise("L2", "M10", "L1", "L12")
async def test_a_byte_crosses_one_clock_after_its_push(b):
    """isa-v1: "The decision uses the FIFO flags as they stand at the start of the clock, like every other FIFO user,
    so a byte the source engine pushes at one clock edge crosses at the next."  So it can be pulled two edges after
    the push."""
    await b.load(0, halted([SET(X, 0x4B), MOV(ISR, X), WAIT(1, 1), PUSH()]))
    await b.load(3, halted([SET(X, 0x70), WAIT(2, 1), PULL_NOBLOCK(), SHOW]), link=LINK_ON | 0)
    for k in (0, 1, 2, 3):
        b.inputs_to(0)
        await b.go(0)
        await b.go(3)
        e = b.n + 20
        b.release(1, 1, e - 1)                                      # PUSH at e
        b.release(2, 1, e + k - 1)                                  # PULL NOBLOCK at e + k
        await b.until(e + 20)
        expect(b.bus(e + k + 1), 0x4B if k >= 2 else 0x70, f"PULL NOBLOCK {k} edges after the PUSH at the other end")
    # Everything full: 16 bytes at the far end, 16 on this side, one that waits. A PULL there at e lets a byte cross at
    # e + 1, and that lets the waiting PUSH complete at e + 2.
    b.inputs_to(0)
    await b.load(3, halted([WAIT(2, 1), PULL()]))
    await b.ctrl(3, RUN | CLR)
    t = await b.run(0, halted([SET(X, 32), MOV(ISR, X), PUSH(), JMP(1, X_DEC), SETP(0, 1)]))
    await b.until(t + 110)
    expect(await b.status(0), RUNNING | STALLED | TX_EMPTY | RX_FULL,
           "the source: full, stalled and closed to the host")
    expect(await b.status(3), RUNNING | STALLED | TX_FULL, "the destination: full, stalled in its WAIT")
    e = b.n + 20
    b.release(2, 1, e - 1)
    await b.until(e + 20)
    expect(b.changes(0, t), [(e + 4, 1)], "PUSH at e + 2, JMP at e + 3, SETP at e + 4")


@promise("L4", "L5", "L6", "L1", "L3")
async def test_three_links_from_one_source(b):
    """isa-v1: "only the highest-numbered destination engine is served ... This holds even while that engine's TX FIFO
    is full: the lower engines get nothing until the higher link is switched off. A byte is never copied to two
    engines.\""""
    for eng in (1, 2, 3):
        await b.cfg(eng, LINK, LINK_ON | 0)
    await b.run(0, echo())
    data = [b.rng.getrandbits(8) for _ in range(22)]
    for v in data[:20]:
        await b.push(0, v)
    expect([await b.status(eng) for eng in range(4)],
           [RUNNING | STALLED | TX_EMPTY, TX_FULL | TX_EMPTY, TX_FULL | TX_EMPTY, TX_FULL],
           "status of the source and the three destinations with 16 bytes at the highest and 4 waiting")
    await b.cfg(3, LINK, 0)                                         # now engine 2 is the highest
    expect([await b.status(eng) for eng in (1, 2, 3)], [TX_FULL | TX_EMPTY, TX_FULL, TX_FULL],
           "after engine 3's link is off")
    await b.push(0, data[20])
    await b.cfg(2, LINK, 0)
    await b.push(0, data[21])
    await b.cfg(1, LINK, 0)
    expect([await contents(b, eng) for eng in (3, 2, 1)], [data[:16], data[16:21], data[21:]], "what went where")


@promise("L7", "L2", "L10", "L11", "L13", "L12", "A4")
async def test_an_engine_linked_to_itself(b):
    """isa-v1: "SRC may be the engine's own number. Its TX FIFO is then fed from its own RX FIFO, and both of its
    FIFOs are closed to the host. There is no special case.\""""
    for eng in (0, 3):
        t = await b.run(eng, halted([SET(X, 0x36), MOV(ISR, X, INVERT), PUSH(), PULL_NOBLOCK(), PULL_NOBLOCK(), SHOW,
                                     PUSH(), PULL_NOBLOCK(), SHOW]), link=LINK_ON | eng)
        await b.until(t + 12)
        expect((b.bus(t + 5), b.bus(t + 8)), (0xC9, 0x36),
               "a byte pulled two edges after its push, and none one edge after")
        r = await b.push(eng, 0x11)
        expect(r.status, RUNNING | TX_FULL, "a PUSH frame is refused (one byte, a 0, is in the TX FIFO)")
        # It has room for 32 bytes; the 33rd PUSH stalls.
        t = await b.run(eng, halted([SET(X, 40), MOV(ISR, X), PUSH(), JMP(1, X_DEC)]))
        await b.until(t + 150)
        r = await b.pop(eng)
        expect((r.status, r.head), (RUNNING | STALLED | TX_FULL | RX_FULL, 0),
               "32 bytes inside, all closed to the host")
        await b.ctrl(eng, 0)
        await b.cfg(eng, LINK, 0)
        r = await b.send(STATUS, eng)
        expect((r.status, r.head), (RX_VALID | STALLED | TX_FULL | RX_FULL, 24),
               "opened again, with 40 to 25 at the TX end")
        expect(await b.pop_all(eng), [*range(24, 8, -1)], "the 16 bytes on the RX side")
        expect(await contents(b, eng, 2), [*range(40, 24, -1)], "the 16 bytes on the TX side")
        await b.ctrl(eng, CLR)


@promise("L8", "L9", "S3", "M14", "M15")
async def test_a_link_in_the_clock_of_a_clr(b):
    """isa-v1: "a byte that crosses a link in the clock of the destination's CLR is discarded with the rest of that TX
    FIFO", and "in the clock of the source engine's CLR the byte at the head of its RX FIFO still crosses the link,
    once, while the rest of that FIFO is emptied"."""
    # The destination's CLR (edge 4). The source pushes at edge 3 + k, so the byte crosses at edge 4 + k.
    await b.load(1, halted([SET(X, 0x59), MOV(ISR, X), WAIT(1, 1), PUSH()]))
    await b.cfg(0, LINK, LINK_ON | 1)
    for k in (-1, 0, 1):
        b.pin(1, 0)
        await b.go(1)
        b.release(1, 1, b.next_frame().edge + k - 1)
        await b.ctrl(0, CLR)
        await b.clock(8)
        expect(await b.status(0), TX_FULL if k > 0 else TX_FULL | TX_EMPTY,
               f"a byte that crosses at edge {4 + k} of the CLR")
        await b.cfg(0, LINK, 0)
        expect(await b.status(1), RUNNING | TX_EMPTY, "the source is empty")
        await b.cfg(0, LINK, LINK_ON | 1)
    # The source's CLR. The byte pushed at edge 3 is the only one in its FIFO and crosses at edge 4.
    for k in (-1, 0, 1):
        await b.ctrl(0, CLR)
        b.pin(1, 0)
        await b.go(1)
        b.release(1, 1, b.next_frame().edge + k - 1)
        await b.ctrl(1, CLR)
        await b.clock(8)
        expect(await b.status(0), TX_FULL | TX_EMPTY if k > 0 else TX_FULL,
               f"a byte pushed at edge {3 + k} of its engine's CLR")
        expect(await b.status(1), TX_EMPTY, "the source after its CLR")
    # Both ends full. The destination makes room by a PULL at edge 3 + k, so the head may cross at edge 4 + k.
    await b.load(1, halted([SET(X, 30), MOV(ISR, X), PUSH(), JMP(1, X_DEC)]))
    for k, arrive in ((-1, [14]), (0, [14]), (1, []), (None, [])):  # None: it makes no room
        b.pin(2, 0)
        await b.load(0, halted([WAIT(2, 1), PULL()]), link=LINK_ON | 1)
        await b.go(0)
        t = await b.go(1)
        await b.until(t + 100)
        expect([await b.status(eng) for eng in (0, 1)], [RUNNING | STALLED | TX_FULL, RUNNING | TX_EMPTY],
               "30 to 15 there, 14 to 0 here")
        if k is not None:
            b.release(2, 1, b.next_frame().edge + k - 1)
        await b.ctrl(1, CLR)
        await b.clock(8)
        expect(await b.status(1), TX_EMPTY, "the source after its CLR")
        await b.cfg(0, LINK, 0)
        await b.ctrl(0, 0)
        there = [*range(30 if k is None else 29, 14, -1), *arrive]
        expect(await contents(b, 0, 0 if k is None else 2), there,
               f"the far end, room made {k} edges after the CLR frame's")


@promise("L10", "L11", "L12", "L13", "O1", "G13", "C12")
async def test_status_on_linked_fifos(b):
    """isa-v1: with its link on an engine's TX_FULL reads 1; an engine named by an enabled link reads RX_VALID = 0 and
    rx_head = 0; "TX_EMPTY, RX_FULL and RX_OVF keep showing the real FIFO state"; PUSH and POP there "are never
    executed"."""
    # Engine 2 is fed from engine 0. Three bytes of the host come first.
    for v in (1, 2, 3):
        await b.push(2, v)
    await b.cfg(2, LINK, LINK_ON | 0)
    expect((await b.push(2, 0xEE)).status, TX_FULL, "a PUSH to a linked FIFO with 3 bytes in it")
    t = await b.run(0, halted([SET(X, 28), MOV(ISR, X), PUSH_NOBLOCK(), JMP(1, X_DEC)]))      # 13 cross, 16 stay
    await b.until(t + 100)
    r = await b.pop(0)
    expect((r.status, r.head), (RUNNING | TX_EMPTY | RX_FULL, 0), "a POP from a linked FIFO with 16 bytes in it")
    expect(await b.status(0), RUNNING | TX_EMPTY | RX_FULL, "it was not executed")
    # again: 16 stay, 13 are lost
    t = await b.run(0, halted([SET(X, 28), MOV(ISR, X), PUSH_NOBLOCK(), JMP(1, X_DEC)]))
    await b.until(t + 100)
    expect(await b.status(0), RUNNING | TX_EMPTY | RX_FULL | OVF, "overflow on a linked FIFO")
    await b.ctrl(0, RUN | CLR_OVF)
    expect(await b.status(0), RUNNING | TX_EMPTY | RX_FULL, "the flag cleared on a linked FIFO")
    await b.cfg(2, LINK, 0)
    r = await b.send(STATUS, 0)
    expect((r.status, r.head), (RX_VALID | RUNNING | TX_EMPTY | RX_FULL, 28), "open again")
    expect(await contents(b, 2), [1, 2, 3, *range(28, 15, -1)],
           "the host's bytes, then the link's; nothing pushed meanwhile")
    expect(await b.pop_all(0), [*range(28, 12, -1)], "nothing popped meanwhile")
    # A link that names an engine closes it whichever engine holds the link, and EN = 0 does not.
    await b.run(3, halted([MOV(ISR, NULL, INVERT), PUSH(), PUSH(), PUSH()]))
    for eng in (0, 1, 2):
        await b.cfg(eng, LINK, 3)
        expect((await b.status(3)) & RX_VALID, RX_VALID, "named by a link that is off")


@promise("G13", "C17", "M9", "M10", "L3")
async def test_link_can_be_written_at_any_time(b):
    """isa-v1, LINK: "It can be written at any time, running or stopped. Engine CLR does not change it; only chip
    reset or a new write does."  A byte pushed one edge before the write that switches the link off still crosses at
    that edge."""
    await b.load(1, halted([SET(X, 0x2D), MOV(ISR, X), WAIT(1, 1), PUSH()]))
    for k in (-2, -1, 0, 1):
        await b.ctrl(3, CLR)
        await b.cfg(3, LINK, LINK_ON | 1)
        b.pin(1, 0)
        await b.go(1)
        b.release(1, 1, b.next_frame().edge + k - 1)
        # with the source running and the destination stopped
        await b.cfg(3, LINK, 0)
        await b.clock(8)
        r = await b.pop(1)
        crossed = k < 0
        expect((r.status & RX_VALID, r.head), (0, 0) if crossed else (RX_VALID, 0x2D),
               f"a byte pushed {k} edges after the write")
        expect(await b.status(3), 0 if crossed else TX_EMPTY, "the other end")
    await b.cfg(3, LINK, LINK_ON | 1)
    for eng, value in ((3, CLR), (3, RUN | CLR), (3, 0), (1, CLR), (1, 0)):
        if value & RUN:
            await b.load(3, [JMP(0)])
        await b.ctrl(eng, value)
        expect(await b.status(3) & TX_FULL, TX_FULL, f"the link after CTRL = {value} on engine {eng}")
    await b.reset()
    expect(await b.status(3) & TX_FULL, 0, "the link after a reset")


# ================================================================================================================ CRC

# The published catalogue of CRCs (reveng.sourceforge.io/crc-catalogue) gives each one's value for the nine bytes
# "123456789". Name, width, polynomial as usually written, start all ones, low bit of a byte first, sent inverted,
# value.
PUBLISHED = [
    ("CRC-16/ARC", 16, 0x8005, 0, 1, 0, 0xBB3D),
    ("CRC-16/MODBUS", 16, 0x8005, 1, 1, 0, 0x4B37),
    ("CRC-16/USB", 16, 0x8005, 1, 1, 1, 0xB4C8),
    ("CRC-16/KERMIT", 16, 0x1021, 0, 1, 0, 0x2189),
    ("CRC-16/IBM-SDLC", 16, 0x1021, 1, 1, 1, 0x906E),
    ("CRC-16/XMODEM", 16, 0x1021, 0, 0, 0, 0x31C3),
    ("CRC-16/IBM-3740", 16, 0x1021, 1, 0, 0, 0x29B1),
    ("CRC-15/CAN", 15, 0x4599, 0, 0, 0, 0x059E),
    ("CRC-8/SMBUS", 8, 0x07, 0, 0, 0, 0xF4),
    ("CRC-8/MAXIM-DOW", 8, 0x31, 0, 1, 0, 0xA1),
    ("CRC-7/MMC", 7, 0x09, 0, 0, 0, 0x75),
    ("CRC-5/USB", 5, 0x05, 1, 1, 1, 0x19),
]
RESIDUE = {"CRC-16/USB": 0xB001, "CRC-5/USB": 0x06, "CRC-16/IBM-SDLC": 0xF0B8}      # the first two stand in isa-v1


def mirrored(v, width):
    return int(f"{v:0{width}b}"[::-1], 2)


def crc_program(role, width, ones, lsb_first, inverted, as_data):
    """Engine 0 sends nine bytes and their CRC on pad 8, engines 1 and 2 take the bits in from there, one from ISR and
    one from PIN. All three have the same shape and take three ticks for a bit, so they stay in step."""
    how = INVERT if inverted else COPY if lsb_first else REVERSE

    def bits(at, crc):                                              # X + 1 bits, 3 ticks for each
        if role == 0 and crc and not as_data:
            return [OUT(8, 1), CRC(FROM_CRC), JMP(at, X_DEC)]       # "OUT of one bit and `CRC SHIFT`"
        return [*[(CRC(FROM_OSR), OUT(8, 1)), (IN(8, 1), CRC(FROM_ISR)), (CRC(FROM_PIN), NOP)][role], JMP(at, X_DEC)]

    show = [MOV(ISR, CRCL), PUSH(), MOV(ISR, CRCH), PUSH()]
    crc_byte = MOV(OSR, CRCL, how) if role == 0 else NOP
    return [WAIT(1, 1, 5 if role else 0), CRC_ONES() if ones else CRC_ZEROS(), SET(Y, 8),
            [PULL(), NOP, NOP][role], SET(X, 7), *bits(5, False), JMP(3, Y_DEC), *show,
            crc_byte, SET(X, min(width, 8) - 1), *bits(15, True),
            crc_byte if width > 8 else JMP(23), SET(X, max(width, 9) - 9), *bits(20, True), *show, JMP(27)]


@promise("X1", "X3", "X4", "X5", "X6", "X7", "X8", "X9", "X10", "X11", "X12", "X13", "X14", "E1", "F6", "F5", "W1")
async def test_crc_against_published_values(b):
    """isa-v1: "The register takes the bits of a message in the order they are on the line, whichever end of a byte goes
    first. After the last one, CRC[0] is the first bit of the CRC to send"; "A CRC sent as it is leaves 0 in the
    register. One that is sent inverted leaves a fixed value: 0xB001 for USB's CRC16, 0x06 for its CRC5.\""""
    b.loop = 1                                                      # pad 8 is a wire from engine 0 to the others
    at = [[0] * 28 for _ in range(3)]
    for eng in range(3):
        await b.load(eng, at[eng], jmppin=8)
    await b.load(3, [SETP_DIR(8, 1), JMP(1)])
    await b.go(3)
    for k, (name, width, poly, ones, lsb_first, inverted, value) in enumerate(PUBLISHED):
        for as_data in (0, 1) if name in ("CRC-16/ARC", "CRC-15/CAN") else (0,):
            b.pin(1, 0)
            for eng in range(3):
                await b.ctrl(eng, 0)
                words = crc_program(eng, width, ones, lsb_first, inverted, as_data)
                await patch(b, eng, at[eng], words)
                at[eng] = words
                await b.cfg(eng, POLY, mirrored(poly, width))
                await b.cfg(eng, SHIFT, [lsb_first * OUT_RIGHT, k % 2 * IN_RIGHT, 0][eng])
                await b.go(eng)
            for v in b"123456789":
                await b.push(0, v if name else 0)
            e = b.n + 10
            b.release(1, 1, e)
            await b.until(e + 340)
            sent = value if lsb_first else mirrored(value, width)   # bit 0 is the first on the line
            first = e + 252 + as_data                               # the OUT of the first bit of the CRC
            line = [b.level(8, first + 3 * j + 2 * (j > 7)) for j in range(width)]
            expect(line, [sent >> j & 1 for j in range(width)], f"{name}: the CRC on the line, as data = {as_data}")
            register = sent ^ (1 << width) - 1 if inverted else sent
            for eng in range(3):
                left = RESIDUE[name] if inverted and eng else 0
                want = [register & F, register >> 8, left & F, left >> 8]
                expect(await b.pop_all(eng), want,
                       f"{name}: engine {eng}'s register after the message and after the CRC")


@promise("X3", "X6", "X8", "E1", "C17", "X1")
async def test_crc_one_bit_at_a_time(b):
    """isa-v1: "if `CRC[0] xor d` is 1, `CRC <= (CRC >> 1) xor POLY`; if it is 0, `CRC <= CRC >> 1`. A 0 comes in at the
    top bit, bit 31."; with a polynomial of 16 bits "a program and a host that use 16 bits or less see no difference";
    POLY is "16 bits for each engine, 0 after reset, written at any time like LINK. CLR does not change it.\""""
    loop = [CRC(FROM_PIN), MOV(OSR, CRCL), OUT(8, 8), MOV(OSR, CRCH), OUT_DIR(8, 8), JMP(0)]
    for eng in range(4):
        await b.load(eng, loop, clkdiv=1, jmppin=8 + eng)
    for eng in range(4):
        polys = [b.rng.getrandbits(16), 1 << b.rng.randrange(16), 0x5500, 0xFFFF, 0, b.rng.getrandbits(16), 0x8000,
                 0x0001]
        poly = b.rng.getrandbits(16) | 1 << b.rng.randrange(16)
        await b.cfg(eng, POLY, poly)
        for other in range(4):
            if other != eng:
                await b.cfg(other, POLY, poly ^ F << b.rng.randrange(9))
        for e in range(b.n + 1, b.n + 196 * (len(polys) + 1)):
            b.at(e, b.pin, 8 + eng, b.rng.getrandbits(1))
        t = await b.go(eng)
        writes = [((await b.cfg(eng, POLY, v)).edge, v) for v in polys]     # under the running program
        crc = 0
        for e in range(t, b.n - 4, 6):
            if writes and e > writes[0][0]:                         # "the instruction at that edge uses the old value"
                poly = writes.pop(0)[1]
            d = b.before[e - 2] >> 8 + eng & 1
            crc = crc >> 1 ^ (poly if (crc ^ d) & 1 else 0)
            _, low, high = b.trace[e + 4]
            expect(low | high << 8, crc, f"engine {eng}: the register after it took in a {d}, POLY = {poly:04X}")
        await b.ctrl(eng, CLR)


@promise("X1", "X2", "X4", "X5", "X6", "X7", "F2")
async def test_crc_sources(b):
    """isa-v1: "0 OSR, 1 ISR, 2 PIN, 3 SHIFT. The other bits of arg are ignored"; "OSR[0] with OUT_RIGHT = 1, OSR[7]
    with 0"; "ISR[7] with IN_RIGHT = 1, ISR[0] with 0". With POLY = 0x8000 the register takes in 15 bits like a plain
    shift register, so one run shows which bit each of 15 instructions took."""
    args = b.rng.sample(range(128), 128)
    tail = [MOV(X, OSR), MOV(Y, ISR), MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH), SHOW, MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW]
    for part in range(9):
        eng = part % 4
        some = args[15 * part:][:15]
        words = [PULL(), MOV(ISR, OSR), PULL(), CRC_ZEROS(), *(word(9, a) for a in some), *tail]
        jmppin = 8 + part % 8
        await b.load(eng, halted(words), poly=0x8000, jmppin=jmppin)
        for shift in range(4):
            await b.cfg(eng, SHIFT, shift)
            for osr, isr, pin in ((0x7F, 0x80, 1), (0x80, 0x7F, 1), (0x81, 0x7E, 0), (0x7E, 0x81, 0)):
                b.inputs_to(pin << jmppin)
                await b.ctrl(eng, CLR)
                await b.push(eng, isr)
                await b.push(eng, osr)
                t = (await b.ctrl(eng, RUN)).edge + 1
                await b.until(t + len(words))
                bits = [osr & 1 if shift & 1 else osr >> 7, isr >> 7 if shift & 2 else isr & 1, pin, 0]
                want = 0
                for a in some:
                    want = want >> 1 | bits[a & 3] << 15
                last = t + len(words) - 1
                got = [b.bus(last - k) for k in (6, 4, 2, 0)]
                expect(got, [want & F, want >> 8, osr, isr],
                       f"CRCL, CRCH, OSR and ISR after the arguments {some}, SHIFT = {shift}")


@promise("X1", "X2", "X9", "X8", "W1", "W2", "W3", "W4", "W5", "W6", "W8", "W9")
async def test_crc_zeros_ones_and_swap(b):
    """isa-v1: "ZEROS makes the register 0. ONES puts a 1 into every bit from bit 0 up to the highest set bit of POLY
    and a 0 into the bits above it ... With POLY = 0, ONES loads 0."; "The other bits of arg are ignored". CRC of 32
    bits: "ONES fills from bit 0 up to the highest set bit of the 32-bit polynomial."; "A write to POLY clears POLYH
    ... A write to POLYH leaves POLY alone."; SWAP: "CRC[31:16] and CRC[15:0] change places ... Bit 0 is ignored when
    bit 1 is set. CRCL and CRCH then read what was CRC[23:16] and CRC[31:24].\""""
    # From a register full of something else each time. POLY and POLYH are written while the program runs.
    loop = [MOV(OSR, NULL, INVERT), CRC_ZEROS(), CRC(FROM_OSR), CRC_ONES(), *SHOW_CRC,
            MOV(OSR, NULL, INVERT), CRC(FROM_OSR), CRC(FROM_OSR), CRC_ZEROS(), *SHOW_CRC, JMP(0)]
    t = await b.run(1, loop)

    async def loaded(what):
        """What ONES and ZEROS load in the next turn of the loop that begins after now."""
        e = t + -(-(b.n - t) // len(loop)) * len(loop)
        await b.until(e + len(loop))
        expect(shown_crc(b, e + 17), 0, f"ZEROS with {what}")
        return shown_crc(b, e + 4)

    wide = False
    for width in b.rng.sample(range(33), 33):
        top = 1 << width >> 1
        for poly in {top, (1 << width) - 1, top | b.rng.getrandbits(32) & (1 << width) - 1}:
            await b.cfg(1, POLY, poly & 0xFFFF)                     # clears POLYH
            if poly >> 16 or not wide:
                await b.cfg2(1, POLYH, poly >> 16)
            wide = poly >> 16
            expect(await loaded(f"the polynomial {poly:08X}"), (1 << width) - 1, f"ONES with the polynomial {poly:08X}")
    for reg, value, ones in ((POLY, 0x0100, 0x1FF), (POLYH, 0x0001, 0x1FFFF), (POLYH, 0, 0x1FF),
                             (POLYH, 0x8000, 0xFFFFFFFF), (POLY, 0x0004, 7), (POLYH, 0x0010, 0x1FFFFF), (POLY, 0, 0)):
        await (b.cfg2 if reg == POLYH else b.cfg)(1, reg, value)
        expect(await loaded("POLY and POLYH written one at a time"), ones,
               f"ONES after {'POLYH' if reg == POLYH else 'POLY'} = {value:04X}")
    # All 128 arguments with bit 7 set, each after ONES and after ZEROS. The polynomial has 20 bits.
    program = halted([CRC_ONES(), NOP, *SHOW_CRC, CRC_ZEROS(), NOP, *SHOW_CRC])
    await b.load(1, program, poly=0x00081234)
    for arg in b.rng.sample(range(128), 128):
        await b.ctrl(1, 0)
        for spot in (1, 12):
            await b.cfg(1, PTR, spot)
            await b.send(PROG, 1, 0, word(9, 0x80 | arg))
        t = await b.go(1)
        await b.until(t + len(program))
        got = [shown_crc(b, t + 2), shown_crc(b, t + 13)]
        want = [0xFFFF000F, 0] if arg & 2 else [0xFFFFF, 0xFFFFF] if arg & 1 else [0, 0]
        expect(got, want, f"CRC with argument {0x80 | arg:02X}, after ONES and after ZEROS")
    # "a second SWAP puts them back", and SWAP is not a load: the register goes on from where it was.
    words = [CRC_ONES(), CRC(FROM_CRC), CRC_SWAP(), CRC(FROM_CRC), CRC_SWAP(1), CRC_SWAP(), *SHOW_CRC]
    t = await b.run(1, halted(words), poly=0x80000000)
    await b.until(t + len(words) + 2)
    expect(shown_crc(b, t + 7), 0x7FFFBFFF, "ONES of 32 bits, a step, SWAP, a step, SWAP and SWAP")


@promise("X16", "E1", "X4", "X5", "A1")
async def test_nothing_else_changes_the_crc_register(b):
    """isa-v1: "The register changes in that clock and in no other, except that reset and CLR set it to 0."  And a CRC
    instruction changes nothing but the register."""
    quiet = [w for w in (IN(0, 8), IN_NULL(3), OUT(0, 5), OUT_DIR(0, 8), PUSH(), PUSH_NOBLOCK(), PULL(), PULL_NOBLOCK(),
                         SET(X, 0x55), SET(Y, 0x2A), SETP(3, 1), SETP_DIR(9, 1), WAIT(0, 0), MOV(RESERVED, CRCH),
                         MOV(CRCL, X), MOV(CRCH, Y), MOV(OSR, CRCL), MOV(ISR, CRCH),
                         # 14 and 15 are reserved; SEND (12) completes on an engine without the line unit and
                         # changes nothing. Until 2026-12-31 these were the opcodes 11 to 15.
                         *(word(op, b.rng.getrandbits(8)) for op in (12, 14, 15)))]
    crc = [CRC_ONES(), CRC(FROM_PIN), CRC(FROM_PIN)]
    want = 0xFFFFFFFF
    for _ in range(2):
        want = want >> 1 ^ (0x9C41A5E3 if want & 1 else 0)
    jumps = [JMP(len(crc) + 1 + cond, cond) for cond in range(8)]
    jumps += [JMPF(len(crc) + 9 + cond, cond) for cond in range(8)]
    words = [*crc, *jumps, *quiet, *DUMP32]
    await b.load(2, halted(words), poly=0x9C41A5E3)
    await b.ctrl(2, CLR)
    await b.push(2, 0x11)
    t = (await b.ctrl(2, RUN)).edge + 1
    await b.until(t + len(words) + 1)
    expect(dumped32(b, t + len(words) - len(DUMP32))[4], want,
           f"the CRC register after {len(jumps) + len(quiet)} other instructions")
    # Six CRC instructions, and the four registers behind them.
    words = [SET(X, 0x5A), MOV(OSR, X, INVERT), SET(X, 0x3C), MOV(ISR, X), SET(X, 0x71), SET(Y, 0x0E), CRC_ONES(),
             CRC(FROM_OSR),
             CRC(FROM_ISR), CRC(FROM_PIN), CRC(FROM_CRC), *DUMP]
    before = b.rows(b.n, b.n)
    t = await b.run(2, halted(words), shift=OUT_RIGHT | IN_RIGHT)
    await b.until(t + len(words) + 1)
    expect(b.rows(t + 10, t + 10), before, "the pads after CRC instructions")
    expect(dumped(b, t + 11)[:4], (0xA5, 0x71, 0x0E, 0x3C), "OSR, X, Y and ISR after CRC instructions")
    # Four engines, four registers.
    for eng in range(4):
        await b.load(eng, halted([CRC_ONES(), *[CRC(FROM_CRC)] * eng, WAIT(1, 1), *DUMP[1:], WAIT(1, 0)]), clkdiv=1,
                     poly=0x8000 >> 2 * eng)
        await b.ctrl(eng, CLR)
    for eng in range(4):
        b.pin(1, 0)
        for one in range(4):
            await b.go(one)
        for one in range(4):
            if one != eng:
                await b.ctrl(one, 0)                                # only one of them shows, the others keep theirs
        e = b.n + 8
        b.release(1, 1, e)
        await b.until(e + 14)
        expect(dumped(b, e)[4], 0xFFFF >> 3 * eng, f"engine {eng}'s register")


# ====================================================================================== four engines, one set of pins


@promise("E3", "P5", "H2", "H6", "T12", "P3", "E1")
async def test_the_higher_engine_wins_a_pin(b):
    """isa-v0: "if two engines write the same output or direction bit in the same clock, the higher-numbered engine
    wins". Bit by bit: where two groups of an OUT overlap only the shared bits go to the higher one. Four programs run
    in step; at every second tick each engine writes something or nothing."""
    pairs = [(low, high) for high in range(4) for low in range(high)]
    slots = []                                                      # slot -> what each engine does there
    for space in (0, 1):
        for low, high in pairs:
            # the higher one writes v, the lower one the opposite
            for v in (0, 1):
                what = [NOP] * 4
                p = b.rng.choice([8, 9, 12, 15] if space else [0, 3, 6, 8, 15])
                what[low], what[high] = (word(8, space << 7 | level << 6 | p) for level in (1 - v, v))
                slots.append(what)
    while len(slots) < 58:
        slots.append([b.rng.choice([
            NOP, word(8, b.rng.getrandbits(8) & 0xCF | b.rng.choice([8, 9]) & 15), word(3, 0x40 | b.rng.getrandbits(5)),
            word(3, 0x40 | b.rng.getrandbits(5)), word(3, 0xC0 | b.rng.getrandbits(5)),
            word(3, b.rng.getrandbits(8))]) for _ in range(4)])
    for half in (slots[:29], slots[29:]):
        for eng in range(4):
            words = [PULL(), MOV(Y, OSR), PULL(), MOV(X, OSR), WAIT(1, 1)]
            for k, what in enumerate(half):
                words += [MOV(OSR, [X, Y][k % 2], k % 3), what[eng]]
            await b.load(eng, [*words, JMP(31)], shift=eng & 1)     # 64 words; the end goes round in the second page
        for _ in range(3):
            b.inputs_to(0)
            await b.reset()
            data = [(b.rng.getrandbits(8), b.rng.getrandbits(8)) for _ in range(4)]
            for eng in range(4):
                await b.cfg(eng, SHIFT, eng & 1)
                for v in data[eng]:
                    await b.push(eng, v)
                await b.ctrl(eng, RUN)
            e = b.n + 10
            b.release(1, 1, e)
            await b.until(e + 60)
            level = direction = 0
            for k, what in enumerate(half):
                for eng in range(4):
                    op, arg = what[eng] >> 12, what[eng] & 255
                    v = data[eng][1 - k % 2]                        # X got the second byte, Y the first
                    osr = [v, v ^ F, reverse(v)][k % 3]
                    if op == 8:
                        n, i, bits = 1, arg & 15, arg >> 6 & 1
                    elif op == 3:
                        n, i = arg & 7 or 8, arg >> 3 & 15
                        bits = osr & (1 << n) - 1 if eng & 1 else osr >> 8 - n
                    else:
                        continue
                    pins = ((1 << n) - 1 << i) & (0xFF00 if arg >> 7 else 0xFF7F)
                    if arg >> 7:
                        direction = direction & ~pins | bits << i & pins
                    else:
                        level = level & ~pins | bits << i & pins
                at = e + 2 + 2 * k
                expect(b.rows(at, at), [(level & F, level >> 8, direction >> 8)],
                       f"the pads after {[f'{w:04X}' for w in what]} in one clock, OSR from {data}")


# ====================================================================================== the example of the data sheet


@promise("D1", "D2", "D3", "D4", "F6", "C9", "Y1")
async def test_the_example_of_the_data_sheet(b):
    """info.md: "Send `000000`. The reply is `6D 10 00`"; "These frames load `programs/uart_tx.s`, queue the byte
    `0x55` and start the engine. The byte leaves on `uo[0]` as 8N1 at 115200 baud."; "A later `000000` frame replies
    `6D 1C 00` ... Push more bytes at any time." The frames are typed in as they stand in the table."""
    async def reply(value):
        r = await b.frame(value)
        return f"{r.id:02X} {r.status:02X} {r.head:02X}"

    async def characters(count, since):
        """What a receiver at 115200 baud reads on uo[0]: a start bit, eight bits with the low one first, a stop bit."""
        bit, got, e = 50e6 / 115200, [], since
        for _ in range(count):
            while not (b.level(0, e - 1) and not b.level(0, e)):    # the falling edge of the start bit
                e += 1
                if e > b.n:
                    await b.clock(1)
                    assert e - since < 12 * bit * count, "no start bit"
            await b.until(int(e + 10 * bit) + 1)
            bits = [b.level(0, int(e + (k + 0.5) * bit)) for k in range(10)]
            expect((bits[0], bits[9]), (0, 1), "start and stop bit")
            got.append(sum(v << k for k, v in enumerate(bits[1:9])))
            # Every bit is as long as eight ticks of 54 clocks: 0.5 % shorter than at 115200 baud.
            edges = [at - e for at, _ in b.changes(0, e, int(e + 9.5 * bit))]
            expect([x % 432 for x in edges], [0] * len(edges), "edges of the character in clocks, modulo 432")
            e = int(e + 9.5 * bit)
        return got

    expect(await reply(0x000000), "6D 10 00", "the reply to 000000")
    for value in "450000 208040 205080 208600 207007 203001 200644 208540 200001 430001 400036 410002 600055".split():
        await reply(int(value, 16))
    r = await b.frame(0x410001)
    expect(await characters(1, r.edge + 1), [0x55], "the byte on uo[0]")
    await b.clock(1000)
    expect(b.level(0, b.n), 1, "the idle line")
    expect(await reply(0x000000), "6D 1C 00", "the reply to a later 000000")
    since, more = b.n, [0x00, 0xFF, 0xA3, 0x31]
    for v in more:
        r = await b.frame(0x600000 | v)
        expect(r.status & TX_FULL, 0, "bit 1 of the reply to a push")
    expect(await characters(4, since), more, "four more bytes")
    expect(await reply(0x000000), "6D 1C 00", "the reply to a later 000000")


# ======================================================================================= the sections of 2026-12-29


async def place(b, eng, words, last_word=63):
    """Write these words, each at its address, and behind every SETP that none of them follows a jump to itself, so
    that the pads show how far the engine came."""
    behind = {0 if a == last_word else (a + 1) % 256 for a in words if w_moves(words[a])} - {*words}
    for at, w in {**{a: JMP(a) for a in behind}, **words}.items():
        await b.cfg(eng, PTR, at)
        await b.send(PROG, eng, 0, w)


def went_up(b, t):
    """The pads 0 to 6 that went up from edge t on, in that order."""
    return [k for _, k in sorted((b.changes(k, t)[0][0], k) for k in range(7) if b.changes(k, t))]


@promise("K1", "K2", "K3", "K5", "K6", "V1", "B1")
async def test_the_last_word(b):
    """isa-v1, The last word: "An instruction that completes at word LAST and is not a taken JMP or JMPF is followed by
    word 0. At every other word PC + 1 is the next word, and word 0 follows word 255."; "A JMP or JMPF at word LAST
    that is taken goes to its target; one that is not taken is followed by word 0."; "With bits 15:8 written as 0, the
    last word is 63. Reset leaves the register at 0."; "PC + 1 runs on, through word 255 to word 0."; "CLR loads bits
    7:0 into PC and leaves LAST alone." Each case: START, LAST as written, the words that matter, the pads that go up
    one after the other."""
    x1, up = SET(X, 1), lambda k: SETP(k, 1)                        # noqa: E731
    cases = [(4, 5, {4: NOP, 5: up(0), 0: up(1), 6: up(2)}, [0, 1], "PC + 1 from the last word"),
             (4, 5, {4: NOP, 5: JMP(9), 9: up(0), 0: up(1), 6: up(2)}, [0], "a taken JMP in the last word"),
             (4, 5, {4: x1, 5: JMP(9, X_ZERO), 9: up(0), 0: up(1), 6: up(2)}, [1], "a JMP not taken in the last word"),
             (4, 5, {4: NOP, 5: JMPF(200), 200: up(0), 0: up(1), 6: up(2)}, [0], "a taken JMPF in the last word"),
             (4, 5, {4: x1, 5: JMPF(200, X_ZERO), 200: up(0), 0: up(1), 6: up(2)}, [1],
              "a JMPF not taken in the last word"),
             (5, 5, {5: up(0), 0: up(1), 6: up(2)}, [0, 1], "START on the last word"),
             (0, 1, {0: up(0), 1: up(1), 2: up(2)}, [0, 1], "LAST = 1: two words in turn"),
             (99, 100, {99: NOP, 100: up(0), 0: up(1), 101: up(2)}, [0, 1], "LAST = 100, in the fourth page"),
             (99, 100, {99: NOP, 100: JMP(7), 103: up(0), 0: up(1), 7: up(2)}, [0], "a taken JMP in word 100 = LAST"),
             (254, 255, {254: NOP, 255: up(0), 0: up(1)}, [0, 1], "LAST = 255"),
             (62, 255, {62: NOP, 63: up(0), 64: up(1), 0: up(2)}, [0, 1], "word 63 with LAST = 255"),
             (62, 63, {62: NOP, 63: up(0), 0: up(1), 64: up(2)}, [0, 1], "word 63 with LAST = 63"),
             (62, 0, {62: NOP, 63: up(0), 0: up(1), 64: up(2)}, [0, 1], "word 63 with LAST = 0, which means 63"),
             (6, 5, {6: up(0), 7: up(1), 0: up(2)}, [0, 1], "PC above LAST runs on"),
             (254, 5, {254: up(0), 255: up(1), 0: up(2), 1: up(3), 6: up(4)}, [0, 1, 2, 3],
              "PC above LAST, through word 255 to word 0"),
             (4, 5, {4: up(0), 5: up(1), 0: up(2), 1: NOP, 2: NOP, 3: up(3), 6: up(5)}, [0, 1, 2, 3],
              "round again: words 4, 5, 0 to 3, and 4 and 5 once more")]
    for start, end, words, pads, what in cases:
        await b.reset()
        await place(b, 0, words, end or 63)
        await b.cfg(0, START, LAST(end, start))
        t = await b.go(0)
        await b.until(t + 12)
        expect(went_up(b, t), pads, what)
    # An instruction that stalls at the last word completes there, and word 0 follows when it does.
    await b.reset()
    b.pin(1, 0)
    await place(b, 0, {4: NOP, 5: WAIT(1, 1), 0: up(0), 6: up(1)}, 5)
    await b.cfg(0, START, LAST(5, 4))
    t = await b.go(0)
    e = b.n + 9
    b.release(1, 1, e)
    await b.until(e + 4)
    expect((b.changes(0, t), b.changes(1, t)), ([(e + 1, 1)], []), "a WAIT in the last word, then word 0")
    # "Reset leaves the register at 0": LAST = 5 is gone after it, and START with it.
    await b.reset()
    await place(b, 0, {**{a: NOP for a in range(5)}, 5: up(0), 6: up(1)})
    await b.cfg(0, START, LAST(5, 3))
    await b.reset()
    t = await b.go(0)
    await b.until(t + 12)
    expect((b.changes(0, t), b.changes(1, t)), ([(t + 5, 1)], [(t + 6, 1)]), "words 0 to 6 after a reset")
    # CLR, three times: from START, through the last word, to word 0.
    await b.reset()
    await place(b, 0, {4: SETP(0, 1), 5: SETP(0, 0), 0: SETP(1, 1), 1: SETP(1, 0), 2: JMP(2), 6: SETP(2, 1)}, 5)
    await b.cfg(0, START, LAST(5, 4))
    for way in ("RUN | CLR", "RUN | CLR again", "CLR, then RUN"):
        if way[0] == "C":
            await b.ctrl(0, CLR)
            t = (await b.ctrl(0, RUN)).edge + 1
        else:
            t = await b.go(0)
        await b.until(t + 8)
        expect([b.changes(k, t - 2) for k in range(3)], [[(t, 1), (t + 1, 0)], [(t + 2, 1), (t + 3, 0)], []],
               f"{way}: words 4, 5, 0 and 1")


@promise("K4", "M10")
async def test_the_moment_last_changes(b):
    """isa-v1, The last word: "LAST is read in the clock an instruction executes. A START write changes it at the
    command edge, and the instruction at that edge uses the old value." Word 1 completes k edges after the command
    edge."""
    for k in (-1, 0, 1):
        # LAST goes from 63 to 1: with the old value word 2 follows word 1, with the new one word 0
        e, _ = await at_command(b, [WAIT(1, 1), NOP, SETP(1, 1)], k, CFG, START, LAST(1))
        expect(b.changes(1, e - 2), [(e + 1, 1)] if k < 1 else [], f"word 1, {k} edges after LAST became 1")
        await b.reset()
        # LAST goes from 1 to 63: with the old value word 0 follows, and word 2 only the next time round
        e, _ = await at_command(b, [WAIT(1, 1), NOP, SETP(1, 1)], k, CFG, START, 0, start=LAST(1))
        expect(b.changes(1, e - 2), [(e + 3 if k < 1 else e + 1, 1)], f"word 1, {k} edges after LAST became 63")
        await b.reset()


@promise("V1", "V2", "V5", "K6", "B1")
async def test_far_jump(b):
    """isa-v1, Far jump: "If cond holds, `PC <= target`, any of the 256 words. Else PC + 1"; "The conditions are the
    eight of JMP with the same numbers, and X-- and Y-- count down on a far jump as on a JMP, only when it is taken.";
    "PIN and !PIN read the synchronized input that JMPPIN selects, as JMP does." The test of JMP's conditions again,
    with the word behind the jump in another page each time."""
    pairs = [(0, 0), (0, 7), (1, 0), (1, 1), (128, 255), (0, 128), (255, 254), (16, 16)]
    far = [167, 250, 33, 64, 129, 219]
    await b.load(0, [PULL(), MOV(X, OSR), PULL(), MOV(Y, OSR), SETP(0, 0)])
    for at in far:
        await b.load(0, [MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, JMPF(0)], at=at)
    for cond in (ALWAYS, X_ZERO, X_DEC, Y_ZERO, Y_DEC, X_NE_Y):
        await b.ctrl(0, 0)
        await b.cfg(0, PTR, 5)
        for w in (JMPF(far[cond], cond), SETP(0, 1), JMPF(far[cond])):
            await b.send(PROG, 0, 0, w)
        await b.ctrl(0, CLR)
        for v in (v for pair in pairs for v in pair):
            await b.push(0, v)
        r = await b.ctrl(0, RUN)
        t = r.edge + 1
        await b.until(t + 14 * len(pairs))
        for x, y in pairs:
            holds = [True, x == 0, x != 0, y == 0, y != 0, x != y][cond]
            more = 0 if holds else 2                                # words 6 and 7 run only when the jump is not taken
            expect(b.level(0, t + 6), more // 2, f"JMPF {cond} with X = {x} and Y = {y}: word after the jump ran")
            after = (x - (cond == X_DEC and holds), y - (cond == Y_DEC and holds))
            expect((b.bus(t + 7 + more), b.bus(t + 9 + more)), after, f"X and Y after JMPF {cond} on {x} and {y}")
            t += 11 + more
    # PIN and !PIN on every input, as in the test of JMP.
    await b.reset()
    for eng, cond in ((2, PIN_1), (3, PIN_0)):
        pad = eng - 2
        await b.load(eng, [SETP(pad, 1), JMPF(0)], at=131 + 40 * pad)
        await b.run(eng, [JMPF(131 + 40 * pad, cond), SETP(pad, 0), JMPF(0)])
    for j in range(16):
        await b.cfg(2, JMPPIN, j)
        await b.cfg(3, JMPPIN, j)
        for only in (1, 0):                                         # input j alone high, then alone low
            levels = 1 << j if only else 0xFFFF ^ 1 << j
            if j == CS and not only:
                levels &= ~(1 << SCK)                               # CS falls with SCK low, as the host's rules ask
            b.inputs_to(levels | (1 << CS if j != CS else 0), 0xFFFF)
            await b.clock(12)
            expect((b.level(0, b.n), b.level(1, b.n)), (only, 1 - only),
                   f"JMPF PIN and JMPF !PIN with input {j} {'high' if only else 'low'}")
        b.inputs_to(1 << CS, 0xFFFF)
        await b.clock(4)


@promise("B4", "B1", "C4")
async def test_a_word_loaded_where_pc_stands(b):
    """isa-v1, Program memory of 256 words: "A stopped engine executes, at its first tick after RUN is set, the word
    that is in memory at PC then. That holds also for a word the host has just loaded at that very address, when the
    frame that sets RUN is the next one.\""""
    for at in (1, 63, 64, 131, 255):
        after = 0 if at == 63 else (at + 1) % 256                   # LAST is 0
        await b.reset()
        await place(b, 0, {at: JMP(at), after: JMP(after)})
        await b.cfg(0, START, at)
        t = await b.go(0)
        await b.until(t + 5)                                        # it turns in that word
        await b.ctrl(0, 0)
        await b.cfg(0, PTR, at)
        await b.send(PROG, 0, 0, SETP(1, 1))
        r = await b.ctrl(0, RUN)                                    # the next frame; no CLR, so PC is where it was
        await b.clock(6)
        expect(b.changes(1, t), [(r.edge + 1, 1)], f"word {at}, loaded where PC stood: the first tick after RUN")
        await b.ctrl(0, 0)                                          # and with CLR, which puts PC there
        await b.cfg(0, PTR, at)
        await b.send(PROG, 0, 0, SETP(2, 1))
        first = await b.go(0)
        await b.clock(6)
        expect(b.changes(2, t), [(first, 1)], f"word {at}, loaded at START: the first tick after RUN | CLR")


@promise("B3", "B2", "C4")
async def test_a_prog_frame_does_not_disturb_a_running_engine(b):
    """isa-v1, Program memory of 256 words: "A PROG frame to a running engine is ignored and disturbs nothing: the
    engine goes on executing its program word for word, at its speed." The engine moves a pad at every tick, so a
    word read late, lost or overwritten would show."""
    for div in (1, 2, 3):
        await b.reset()
        await b.load(0, WALK, clkdiv=div)
        t = await b.go(0, div)
        for k in range(24):
            await b.cfg(0, PTR, b.rng.randrange(64))                # any of the words that run
            await b.send(PROG, 0, 0, b.rng.getrandbits(16), gap=4 + k % 7)
        await b.clock(64 * div + 8)                                 # once round after the last of them
        for e in range(t, b.n + 1):
            expect(b.trace[e][0] & 3, walked(1 + (e - t) // div), f"CLKDIV {div}: pads at edge {e - t} of the run")


PUSH_CRC = [MOV(ISR, CRCL), PUSH(), MOV(ISR, CRCH), PUSH(), CRC_SWAP(), MOV(ISR, CRCL), PUSH(), MOV(ISR, CRCH), PUSH()]


@promise("W1", "W2", "W5", "W8", "W10", "W11", "W12", "X10", "X11", "X12")
async def test_crc_32_against_published_values(b):
    """isa-v1, CRC of 32 bits: "0xEDB88320 is the 32-bit polynomial usually written 0x04C11DB7, of Ethernet: POLY
    0x8320, POLYH 0xEDB8."; "A step shifts all 32 bits, with a 0 into bit 31."; "`MOV OSR, CRCL` brings the next
    eight bits each time, four times for 32 bits."; "An Ethernet frame taken in with its check sequence leaves
    0xDEBB20E3." The published check value of this CRC (CRC-32/ISO-HDLC: all ones at the start, the low bit of a byte
    first, sent inverted) for the nine bytes 123456789 is 0xCBF43926."""
    check = 0xCBF43926
    send = [WAIT(1, 1), CRC_ONES(), SET(Y, 8), PULL(), SET(X, 7), CRC(FROM_OSR), OUT(8, 1), JMP(5, X_DEC),
            JMP(3, Y_DEC),
            *PUSH_CRC, CRC_SWAP(),                                  # words 9 to 18: "a second SWAP puts them back"
            SET(Y, 3), MOV(OSR, CRCL, INVERT), SET(X, 7), OUT(8, 1), CRC(FROM_CRC), JMP(22, X_DEC), JMP(20, Y_DEC),
            *PUSH_CRC]
    take = [CRC_ONES(), SET(Y, 12), PULL(), SET(X, 7), CRC(FROM_OSR), OUT(9, 1), JMP(4, X_DEC), JMP(2, Y_DEC),
            *PUSH_CRC]
    b.pin(1, 0)
    for eng, words in ((0, send), (1, take)):
        await b.load(eng, halted(words), shift=OUT_RIGHT, poly=0xEDB88320)
        await b.ctrl(eng, CLR)
    for v in b"123456789":
        await b.push(0, v)
        await b.push(1, v)
    for k in range(4):
        await b.push(1, check >> 8 * k & F)                         # the check sequence, as it goes over the line
    await b.ctrl(1, RUN)
    await b.ctrl(0, RUN)
    e = b.n + 8
    b.release(1, 1, e)
    await b.until(e + 400)
    # WAIT at e, two words, nine bytes of 27 ticks, eleven words, then the OUT of bit k of byte j of the CRC
    line = [b.level(8, e + 259 + 27 * j + 3 * k) for j in range(4) for k in range(8)]
    expect(line, [check >> i & 1 for i in range(32)], "the CRC on the line, bit 0 first")
    register = check ^ 0xFFFFFFFF
    expect(await b.pop_all(0), [register >> 8 * k & F for k in range(4)] + [0] * 4,
           "the sender's register after the message, and after it has sent the CRC")
    expect(await b.pop_all(1), [0xE3, 0x20, 0xBB, 0xDE], "the register after the message and its check sequence")


# ================================================================================================= everything at once


def random_word(rng):
    """Any instruction whose meaning the document leaves in no doubt, with fewer stalls and jumps than pure chance
    has."""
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
        # no pin beyond 15: that sentence has a test of its own
        arg = arg & 0x87 | min(arg >> 3 & 15, 16 - n) << 3
    if op in (4, 5) and rng.random() < 0.7:
        arg &= 0x7F                                                 # NOBLOCK
    return word(op, arg, rng.choice([0, 0, 0, 0, 1, 2, rng.randrange(16)]))


@promise("A1", "A2", "A4", "P3", "P5", "P6", "T1", "T4", "T5", "T8", "T10", "T11", "F1", "F2", "F13", "F16", "S1", "C3",
         "C15", "C17",
         "E1", "E2", "E3", "G2", "G4", "G5", "G7", "L1", "L2", "L5", "L10", "L12", "M1", "M10", "M14", "X3", "X16",
         "R2")
async def test_random_programs_against_the_second_model(b):
    """Four engines with random programs, random pins and a random host, compared after every clock with spec_chip.py,
    which says for each clock what the two documents say. SPEC_ONLY_ROUNDS and SPEC_ONLY_SEED make the run longer or
    another. All 256 words of each engine are written first, from a PTR that wraps on the way, so a far jump, a START
    or a LAST can lead anywhere; later rounds write 64 words anew."""
    rounds, seed = int(os.environ.get("SPEC_ONLY_ROUNDS", "2")), int(os.environ.get("SPEC_ONLY_SEED", "1"))
    rng, twin, log = random.Random(seed), Chip(), []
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
                                 f"Last host commands: {log[-6:]}. The second model's engines: {engines}")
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
            if pick < 0.30:
                await host(HOST_PUSH, eng, 0, rng.getrandbits(8), **timing)
            elif pick < 0.50:
                await host(POP, eng, 0, 0, **timing)
            elif pick < 0.60:
                await host(STATUS, eng, 0, 0, **timing)
            elif pick < 0.75:
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN | CLR, RUN | CLR, RUN | CLR_OVF, rng.randrange(8)]),
                           **timing)
            elif pick < 0.82:
                reg, bits = rng.choice([(START, 8), (SHIFT, 2), (JMPPIN, 4), (LINK, 3), (POLY, 16), (PTR, 8)])
                await host(CFG, eng, reg, rng.getrandbits(bits), **timing)
            elif pick < 0.86:                                       # LAST: near where the engine may be, or any
                end = rng.choice([0, 255, rng.randrange(256), twin.engines[eng].pc, (twin.engines[eng].pc + 2) % 256])
                await host(CFG, eng, START, LAST(end, rng.randrange(256)), **timing)
            elif pick < 0.90:                                       # the second bank: POLYH and the reserved ones
                await host(CFG2, eng, rng.choice([POLYH, POLYH, POLYH, rng.randrange(8 if eng else 7)]),
                           rng.choice([0, 1 << rng.randrange(16), rng.getrandbits(16)]), **timing)
            elif pick < 0.94:                                       # another speed, by the document's first recipe
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, CLKDIV, rng.choice([0, 1, 2, 3, 4, 7, 19, rng.randrange(300)]), **timing)
                await host(CFG, eng, CTRL, RUN | CLR, **timing)
            elif pick < 0.97:
                await host(PROG, eng, 0, random_word(rng), **timing)     # nothing happens if it runs
            elif pick < 0.98:
                await host(rng.choice([0, 1, 2, 3, 4, 6, 7]), eng, 0, 0, clocks=rng.randrange(24), **timing)
            elif pick < 0.99:                                       # command 7 with reg 7: a PC frame changes nothing
                rng.randrange(8)                                    # (until 2026-12-31 it was reserved, with any reg)
                await host(7, eng, 7, rng.getrandbits(16), **timing)
            else:
                await b.reset(rng.choice([1, 2]), 8)
    b.every = None
