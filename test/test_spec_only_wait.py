"""Chip tests of the WAIT with a limit, written from the specification alone and before any RTL for it existed.

Written by Claude on 2026-12-30 from the section "WAIT with a limit" as docs/isa-v1.md is to get it on 2026-12-31
(the draft of that day, 46 lines, and the diff that puts it into the page). The RTL of this change was not written
yet. The session did not open the brief for the change, the pack that comes with it, a scratch chip or any test of
it; it had read the RTL of the chip up to the tag chip-v1 and nothing of the Verilog since. docs/promises.md, rows
F18 to F38, lists the sentences.

The bench (spec_bench.py) and the second model (spec_chip.py) are those of test_spec_only_chip.py. The tests were
tried on the second model alone (python spec_dry_run.py): no chip had run them when they were frozen. A test that
fails on the RTL can be wrong itself; the sentence it quotes decides.

Everything goes through the pins. X is seen by what a program does with it: the pad behind the WAIT says at which
tick the WAIT completed, and the uio_out bus shows X afterwards.
"""

import os
import random

from spec_bench import *  # noqa: F403  the instructions, the frame driver and the names of the document
from spec_chip import FALLBACK, LIMIT, PEEK, Chip


def WAIT_LIMIT(idx, level, d=0, spare=0):
    """A WAIT word with bit 6, LIMIT. spare goes into bits 5:4, which stay ignored."""
    return WAIT(idx, level, d) | LIMIT | spare << 4


def program(n, wait):
    """Pad 0 low, X = n, 15 ticks in which the bench sets its pins, the WAIT, then pad 0 high and X on the bus."""
    first, second = byte(X, n)
    return [SETP(0, 0), first, second | 15 << 8, wait, SETP(0, 1), MOV(OSR, X), SHOW, JMP(7)]


def look(t, k, div=1):
    """The edge of the WAIT's k-th look at its input in program(), whose first tick is at edge t: three words and
    15 ticks of delay come first."""
    return t + (17 + k) * div


def outcome(n, seen):
    """The look at which a WAIT with LIMIT completes, and X behind it. n is X when the WAIT is reached; seen is the
    first look that finds the input at its level, or None.

    "it looks at the input on at most n + 1 ticks in a row and completes on the last of them whatever the input
    shows"; "If the input came, the ticks that were left: n less the ticks it stalled."; "If the limit ran out, 0."
    """
    if seen is not None and seen <= n + 1:
        return seen, n - (seen - 1)
    return n + 1, 0


async def start(b, eng, n, wait, div=1):
    """Put X's two words and the WAIT into program(), which is loaded, and start it. Returns the first tick."""
    await b.ctrl(eng, 0)
    await b.cfg(eng, PTR, 1)
    for w in program(n, wait)[1:4]:
        await b.send(PROG, eng, 0, w)
    return await b.go(eng, div)


async def shown(b, t, k, x, what, div=1, wait_for=0):
    """The WAIT completed at its k-th look and left x: pad 0 rises one tick later and at no other time, and the bus
    has x two ticks after that."""
    await b.until(max(look(t, k, div) + 3 * div + 4, wait_for))
    expect(b.changes(0, t + 1), [(look(t, k, div) + div, 1)], f"pad 0 behind the WAIT, {what}")
    expect(b.bus(look(t, k, div) + 3 * div), x, f"X behind the WAIT, {what}")


async def place(b, eng, words):
    """Write these words of a stopped engine, each at its address."""
    for at, w in words.items():
        await b.cfg(eng, PTR, at)
        await b.send(PROG, eng, 0, w)


# ====================================================================================================== the limit


@promise("F19", "F21", "F22", "F23", "F24", "F26", "F32", "F18", "F38")
async def test_the_limit_ends_the_wait_after_x_ticks(b):
    """isa-v1, WAIT with a limit: "limit = 1: stall until `in[idx] == pol` or X == 0, and `X <= X - 1` on every tick
    it stalls."; "If not, and X is 0, it completes too: the limit has run out. If not, and X is not 0, it stalls and X
    goes down by one."; "With X = n when the instruction is reached, it looks at the input on at most n + 1 ticks in
    a row and completes on the last of them whatever the input shows. With X = 0 it never stalls: it looks once and
    the program goes on."; "If the limit ran out, 0."; "a WAIT with LIMIT whose condition is false stalls only while
    X is not 0".

    Every X from 0 to 255 with the input never at the level asked for, both levels in turn, anything in bits 5:4.
    The 15 ticks of delay in front of the WAIT are ticks at which PC is at the WAIT already: X does not count in
    them. Then some X with a tick every 3 and every 7 clocks."""
    await b.load(0, program(0, NOP))
    for n in range(256):
        level = n % 2
        b.pin(1, 1 - level)
        t = await start(b, 0, n, WAIT_LIMIT(1, level, spare=n // 2 % 4))
        await shown(b, t, n + 1, 0, f"X = {n}, input 1 never {level}")
    for div in (3, 7):
        await b.load(0, program(0, NOP), clkdiv=div)
        for n in (0, 1, 2, 9, 130):
            b.pin(1, n % 2)
            t = await start(b, 0, n, WAIT_LIMIT(1, 1 - n % 2), div)
            await shown(b, t, n + 1, 0, f"X = {n}, a tick every {div} clocks", div)


@promise("F20", "F22", "F25", "F26", "F27", "F30", "T10")
async def test_the_input_ends_the_wait_and_x_holds_the_ticks_left(b):
    """isa-v1: "If `in[idx] == pol`, it completes and X is left alone."; "If the input came, the ticks that were
    left: n less the ticks it stalled. So the same instruction measures how long an input took."; "An input that
    comes at the last look leaves 0 as well."; "loads X one higher than the longest time it accepts"; "The input is
    the synchronized one."

    The input comes so that the k-th look is the first to see it: at the first look, in the middle, at the last look
    but one, at the last, and one and three ticks too late. A pin level set two edges before a look is seen by it and
    not by the look before, also with a tick every 3 clocks."""
    for div, sizes in ((1, (0, 1, 2, 3, 7, 40, 127, 128, 255)), (3, (0, 1, 2, 7, 40))):
        await b.load(0, program(0, NOP), clkdiv=div)
        for n in sizes:
            for seen in sorted({1, 2, 3, n // 2, n - 1, n, n + 1, n + 2, n + 4} - {0, -1}):
                level = (n + seen) % 2
                b.pin(1, 1 - level)
                t = await start(b, 0, n, WAIT_LIMIT(1, level, spare=seen % 4), div)
                b.release(1, level, look(t, seen, div))
                k, x = outcome(n, seen)
                # X one higher than the longest stall accepted: not 0 if and only if the input came in time
                expect(x != 0, seen <= n, "the bench's own sums")
                await shown(b, t, k, x, f"X = {n}, input 1 is {level} at look {seen}, a tick every {div} clocks", div,
                            wait_for=look(t, seen, div) + 2)


@promise("F19", "F20", "F18", "P1", "P6")
async def test_a_limited_wait_on_every_input(b):
    """isa-v1: "`[7] pol, [6] limit, [5:4] ignored, [3:0] idx`"; "stall until `in[idx] == pol` or X == 0".

    Each of the 16 inputs at both levels, X = 6. Once the input comes at the third look while all the others stand
    at the wrong level: X is left at 4. Once it stays wrong while the others, the host's pins apart, go to the level
    asked for at the second look: the limit runs out."""
    await b.load(0, program(0, NOP))
    free = 0xFFFF & ~(1 << CS | 1 << SCK | 1 << MOSI)
    for i in range(16):
        for level in (1, 0):
            for comes in (True, False):
                others = 0 if level else 0xFFFF
                if i != CS or not level:                            # CS stays high, or it is the input looked for
                    others |= 1 << CS
                if i == CS:
                    others &= ~(1 << SCK)                           # CS moves with SCK low
                wrong = others & ~(1 << i) | (1 - level) << i
                t = await start(b, 0, 6, WAIT_LIMIT(i, level, spare=(i + level) % 4))
                b.inputs_to(wrong, 0xFFFF)                          # 15 ticks before the first look
                if comes:
                    b.release(i, level, look(t, 3))
                    await shown(b, t, 3, 4, f"input {i} is {level} at the third look, the others never")
                else:
                    b.at(look(t, 2) - 3, b.inputs_to, (wrong ^ free) & ~(1 << i) | (1 - level) << i, free)
                    await shown(b, t, 7, 0, f"input {i} is never {level}, the others are from the second look")
                b.inputs_to(1 << CS, 0xFFFF)
                await b.clock(4)


@promise("F35", "F19", "F18", "F4")
async def test_a_wait_without_the_bit_is_unchanged(b):
    """isa-v1: "limit = 0: stall until `in[idx] == pol`, as before."; "A WAIT with bit 6 = 0 is unchanged and never
    writes X."

    X = 0, 1, 3 and 200, anything in bits 5:4. The WAIT stalls far longer than X ticks, until its input comes, and X
    is what it was."""
    await b.load(0, program(0, NOP))
    for n in (0, 1, 3, 200):
        for spare in range(4):
            level, seen = (n + spare) % 2, n + 5 + 9 * spare
            b.pin(1, 1 - level)
            t = await start(b, 0, n, WAIT(1, level) | spare << 4)
            b.release(1, level, look(t, seen))
            await shown(b, t, seen, n, f"no LIMIT, X = {n}, bits 5:4 = {spare}, input 1 is {level} at look {seen}")


# ============================================================================================ what it leaves alone


@promise("F29", "F32", "T8")
async def test_stalled_while_a_limited_wait_stalls(b):
    """isa-v1: "STALLED is 1 while it stalls."; Sentences made exact: "The bit is the outcome of the last execution
    attempt."

    A tick every 400 clocks and X = 3: three looks stall, the fourth completes because X is 0. The status is read
    as the chip stands after the edge of a look and after the edge before it."""
    idle, stalled = RUNNING | TX_EMPTY, RUNNING | TX_EMPTY | STALLED

    async def at(edge):                                             # the status as the chip stands after that edge
        await b.until(edge - 63)
        r = await b.send(STATUS, 0)
        expect(r.taken, edge, "the bench's own sums")
        return r.status

    await b.load(0, [SET(X, 3), WAIT_LIMIT(1, 1, 2), SETP(0, 1), JMP(3)], clkdiv=400)
    b.pin(1, 0)
    for before in (1, 0):
        t = await b.go(0, 400)                                      # SET at t, the looks at t + 400, 800, 1200, 1600
        expect(await at(t + 400 - before), idle if before else stalled,
               f"{before} edges before the first look is over")
        expect(await at(t + 1200 - before), stalled, "at the third look, which leaves X at 0")
        expect(await at(t + 1600 - before), stalled if before else idle,
               f"{before} edges before the fourth look is over: the limit has run out")
        expect(await at(t + 2400), idle, "in the delay behind the WAIT")
        await b.until(t + 2810)
        expect(b.changes(0, t), [(t + 2800, 1)], "pad 0: the WAIT, two ticks of delay, then the SETP")
        await b.reset()
        await b.cfg(0, CLKDIV, 400)


@promise("F31", "F32", "T5")
async def test_a_limited_wait_touches_nothing_but_x(b):
    """isa-v1: "Y, ISR, OSR, the CRC register, the FIFOs and the pins are not touched."; "Everything but X holds here
    too."

    Registers, pads, a byte in the RX FIFO and two in the TX FIFO, then a WAIT with X = 53 at a tick every 30 clocks.
    Once the limit runs out, once the input comes at the 20th look."""
    div = 30
    load = [SET(X, 0x6D), MOV(ISR, X, INVERT), CRC_ONES(), CRC(FROM_ISR), CRC(FROM_CRC), SET(X, 0x13),
            MOV(OSR, X, REVERSE), SET(X, 0x35), SET(Y, 0x4E)]
    dump = [SHOW, MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, MOV(OSR, ISR), SHOW, MOV(OSR, CRCL), SHOW, MOV(OSR, CRCH),
            SHOW]
    crc = 0xFFFF
    crc = crc >> 1 if (crc ^ 0x92) & 1 == 0 else crc >> 1 ^ 0xA001  # IN_RIGHT = 0: CRC ISR takes ISR[0], a 0
    crc >>= 1
    words = [SETP(2, 1), SETP_DIR(9, 1), SET(X, 0x5A), MOV(ISR, X), PUSH(), *load, WAIT_LIMIT(1, 1), *dump,
             PULL(), SHOW, PULL(), SHOW]
    reached = len(words) - 16                                       # the tick of the first look: the WAIT's address
    await b.load(0, halted(words), clkdiv=div, poly=0xA001)
    for seen in (None, 20):
        b.pin(1, 0)
        t = await b.go(0, div)
        await b.push(0, 0xA1)
        await b.push(0, 0xA2)
        first = t + reached * div
        expect(b.n < first, True, "the bench's own sums")
        if seen:
            b.release(1, 1, first + (seen - 1) * div)
        k, x = outcome(0x35, seen)
        done = first + (k - 1) * div                                # the edge at which the WAIT completes
        await b.until(done + 16 * div + 4)
        expect(len(set(b.rows(first - 1, done + div - 1))), 1,
               "the pads from the first look to the tick behind the WAIT")
        got = tuple(b.bus(done + (1 + 2 * j) * div) for j in range(6))
        expect((*got[:4], got[4] | got[5] << 8), (0xC8, x, 0x4E, 0x92, crc), "OSR, X, Y, ISR and CRC behind the WAIT")
        expect((b.bus(done + 13 * div), b.bus(done + 15 * div)), (0xA1, 0xA2), "the two bytes of the TX FIFO")
        expect(await b.pop_all(0), [0x5A], "the byte in the RX FIFO")


@promise("F28", "K1", "T9")
async def test_the_last_word_and_the_delay_behind_a_limited_wait(b):
    """isa-v1: "It completes like any instruction."; "the delay field is paid after it, whichever way it ended";
    The last word: "An instruction that completes at word LAST and is not a taken JMP or JMPF is followed by word
    0."

    The WAIT is the last word, word 5, with X = 5. Word 0 raises pad 0 and word 6 pad 1. With delays of 0, 1, 6 and
    15 ticks: the limit runs out, the input comes at the third look, and X is 0 from the start."""
    for d in (0, 1, 6, 15):
        for n, seen in ((5, None), (5, 3), (0, None)):
            await b.reset()                                         # pads low
            await place(b, 0, {4: SET(X, n, 15), 5: WAIT_LIMIT(1, 1, d), 0: SETP(0, 1), 1: JMP(1), 6: SETP(1, 1),
                               7: JMP(7)})
            await b.cfg(0, START, LAST(5, 4))
            b.pin(1, 0)
            t = await b.go(0)                                       # SET at t, 15 ticks, the first look at t + 16
            if seen:
                b.release(1, 1, t + 15 + seen)
            k, _ = outcome(n, seen)
            await b.until(t + 15 + k + d + 12)
            expect((b.changes(0, t), b.changes(1, t)), ([(t + 15 + k + d + 1, 1)], []),
                   f"word 0 behind the WAIT in word LAST, delay {d}, X = {n}, input at look {seen}")


@promise("F33", "F34", "T14", "S3")
async def test_a_stop_and_a_clr_in_the_middle_of_a_limited_wait(b):
    """isa-v1: "A stopped engine has no ticks, so X holds in the middle of a wait and counts on when RUN is 1 again.
    CLR sets X to 0, as always."

    X = 40 and a tick every 50 clocks. The engine is stopped between its 10th and 11th look, and while it is
    stopped its input comes and goes. Started again without CLR it has 30 ticks left. Then a WAIT with X = 200 and
    a CLR in the middle of it, to a START where the program shows X."""
    div = 50
    await b.load(0, program(0, NOP), clkdiv=div)
    for seen in (None, 13):                                         # counted from the first look after the stop
        b.pin(1, 0)
        t = await start(b, 0, 40, WAIT_LIMIT(1, 1), div)
        await b.until(look(t, 10, div) + 25 - 192)
        r = await b.ctrl(0, 0)
        expect(r.edge, look(t, 10, div) + 25, "the bench's own sums")
        b.pin(1, 1)
        await b.clock(300)
        b.pin(1, 0)
        await b.clock(100)
        expect(await b.status(0), TX_EMPTY | STALLED, "stopped in the middle of the WAIT")
        r = await b.ctrl(0, RUN)
        again = r.edge + div                                        # the first tick, CLKDIV clocks on: the 11th look
        if seen:
            b.release(1, 1, again + (seen - 1) * div)
        k, x = outcome(30, seen)
        done = again + (k - 1) * div
        await b.until(done + 3 * div + 4)
        expect(b.changes(0, t + 1), [(done + div, 1)], f"pad 0 behind the WAIT that was stopped, input at look {seen}")
        expect(b.bus(done + 3 * div), x, f"X behind the WAIT that was stopped, input at look {seen}")
    await b.reset()
    since, div = b.n, 20
    words = [*byte(X, 200), MOV(OSR, X), SHOW, WAIT_LIMIT(1, 1), SETP(0, 1), JMP(6), NOP, MOV(OSR, X), SHOW, JMP(10)]
    await b.load(0, words, clkdiv=div)
    b.pin(1, 0)
    t = await b.go(0, div)
    await b.until(t + 34 * div)                                     # 30 looks
    expect((b.bus(b.n), b.level(0, b.n)), (200, 0), "X on the bus before the WAIT, pad 0 low in it")
    await b.cfg(0, START, 8)
    t = await b.go(0, div)                                          # RUN | CLR: word 8 at t, word 9 at t + 20
    await b.until(t + 60)
    expect((b.bus(t + div - 1), b.bus(t + div), b.changes(0, since + 1)), (200, 0, []),
           "X after a CLR in the WAIT, pad 0")


# ======================================================================================== programs that use it


@promise("F36", "F27", "F26", "F25")
async def test_longer_limits_with_y_and_jmp_pin(b):
    """isa-v1: "Y counts rounds of a WAIT with X = 255, which `MOV X, ~NULL` loads."; "X alone does not tell these
    two apart; a program that has to know looks at the input again, with JMP PIN".

    Three rounds of 255 ticks with Y = 2. The input never comes; it comes at the 100th look of the second round; it
    comes at the last look of the first round, where X is 0 and only JMP PIN says that it came."""
    words = [SET(Y, 2), MOV(X, NULL, INVERT), WAIT_LIMIT(1, 1), JMP(5, PIN_1), JMP(1, Y_DEC), SETP(0, 1),
             MOV(OSR, X), SHOW, MOV(OSR, Y), SHOW, JMP(10)]
    # a round: MOV, 256 looks, JMP PIN, JMP Y--: 259 ticks. Round r has its m-th look at tick 1 + 259 r + m.
    for r, m, x, y in ((None, None, 0, 0), (1, 100, 156, 1), (0, 256, 0, 2)):
        await b.reset()
        await b.load(0, words, jmppin=1)
        b.pin(1, 0)
        t = await b.go(0)
        if r is None:
            up = t + 1 + 3 * 259                                    # the third JMP Y-- is not taken: word 5
        else:
            b.release(1, 1, t + 1 + 259 * r + m)
            up = t + 1 + 259 * r + m + 2                            # the look, JMP PIN, word 5
        await b.until(up + 12)
        what = "the input never comes" if r is None else f"the input comes at look {m} of round {r}"
        expect(b.changes(0, t), [(up, 1)], f"pad 0, {what}")
        expect((b.bus(up + 2), b.bus(up + 4)), (x, y), f"X and Y, {what}")


@promise("F37", "F23", "F25", "Z6")
async def test_fallback_and_the_other_engines(b):
    """isa-v1: "Engine 0 in fallback does the same: the engine does not know where its word came from."

    Engine 0 executes the program from its second copy, then engines 1 to 3 each run it from their macro, and at the
    end all four wait at once with limits of their own: X is each engine's."""
    cases = ((0, None), (1, None), (9, None), (9, 4), (9, 10), (9, 11), (200, 150), (255, None))
    await b.load(0, program(0, NOP))
    await b.cfg2(0, FALLBACK, 1)
    for n, seen in cases:
        b.pin(1, 0)
        t = await start(b, 0, n, WAIT_LIMIT(1, 1))
        if seen:
            b.release(1, 1, look(t, seen))
        k, x = outcome(n, seen)
        await shown(b, t, k, x, f"engine 0 with FALLBACK, X = {n}, input at look {seen}",
                    wait_for=look(t, seen or 1) + 2)
    for eng in (1, 2, 3):
        await b.reset()
        await b.load(eng, program(0, NOP))
        for n, seen in cases[2:7]:
            b.pin(1, 0)
            t = await start(b, eng, n, WAIT_LIMIT(1, 1))
            if seen:
                b.release(1, 1, look(t, seen))
            k, x = outcome(n, seen)
            await shown(b, t, k, x, f"engine {eng}, X = {n}, input at look {seen}", wait_for=look(t, seen or 1) + 2)
    await b.reset()
    b.pin(1, 0)
    since, limits, first = b.n, (3, 50, 7, 120), []
    for eng, n in enumerate(limits):
        await b.load(eng, [*byte(X, n), WAIT_LIMIT(1, 1), SETP(eng, 1), JMP(4)])
    for eng in range(4):
        first.append(await b.go(eng))                               # two words, n + 1 looks, the SETP
    await b.until(first[3] + 140)
    expect([b.changes(eng, since + 1) for eng in range(4)], [[(first[eng] + 3 + n, 1)] for eng, n in enumerate(limits)],
           "pads 0 to 3 of four engines that wait with limits of 3, 50, 7 and 120 ticks")


# ================================================================================================= everything at once


def random_word(rng):
    """Any instruction whose meaning the document leaves in no doubt, as in test_spec_only_chip.py, but a WAIT has
    anything in bits 6:4, and there are more of them."""
    op = rng.choice([0, 0, 1, 1, 1, 2, 2, 3, 3, 3, 4, 5, 5, 6, 6, 6, 7, 7, 8, 9, 9, 10, rng.randrange(16)])
    arg = rng.getrandbits(8)
    if op == 10:
        return 10 << 12 | rng.getrandbits(12)                       # JMPF: any condition, any word, bit 8 as it comes
    if op == 1 and arg & 15 in HOST:
        arg |= 8                                                    # not the host's pins, which rest for long
    if op == 2 and not arg & 0x80:
        n = arg & 7 or 8
        arg = arg & 0x87 | min(arg >> 3 & 15, 16 - n) << 3          # no pin beyond 15
    if op in (4, 5) and rng.random() < 0.7:
        arg &= 0x7F                                                 # NOBLOCK
    return word(op, arg, rng.choice([0, 0, 0, 0, 1, 2, rng.randrange(16)]))


@promise("F19", "F20", "F21", "F22", "F28", "F29", "F33", "F34", "F35", "F37")
async def test_random_programs_with_limited_waits(b):
    """Four engines with random programs in which a WAIT has any of its bits set, random pins and a random host,
    compared after every clock with spec_chip.py. The host also stops and starts engines in the middle of what
    they do, and turns FALLBACK on and off. SPEC_ONLY_ROUNDS and SPEC_ONLY_SEED make the run longer or another. All
    256 words of each engine are written first, so no word that is executed is undefined."""
    rounds, seed = int(os.environ.get("SPEC_ONLY_ROUNDS", "2")), int(os.environ.get("SPEC_ONLY_SEED", "1"))
    rng, twin, log = random.Random(seed + 2000), Chip(), []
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
                                 f"{twin.engines[0].fallback}")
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
            elif pick < 0.54:
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN | CLR, RUN | CLR, RUN | CLR_OVF, rng.randrange(8)]),
                           **timing)
            elif pick < 0.62:                                       # a stop in the middle of whatever it does
                await host(CFG, eng, CTRL, 0, **timing)
                await b.clock(rng.randrange(40))
                await host(CFG, eng, CTRL, RUN, **timing)
            elif pick < 0.68:
                reg, bits = rng.choice([(START, 8), (SHIFT, 2), (JMPPIN, 4), (LINK, 3), (POLY, 16), (PTR, 8)])
                await host(CFG, eng, reg, rng.getrandbits(bits), **timing)
            elif pick < 0.72:                                       # LAST: near where the engine may be, or any
                end = rng.choice([0, 31, 255, rng.randrange(256), twin.engines[eng].pc])
                await host(CFG, eng, START, LAST(end, rng.randrange(256)), **timing)
            elif pick < 0.78:                                       # FALLBACK the way a host sets it: stop, write, go
                await host(CFG, 0, CTRL, 0, **timing)
                await host(CFG2, 0, FALLBACK, rng.choice([0, 1, 1, rng.getrandbits(16)]), **timing)
                await host(CFG, 0, CTRL, rng.choice([RUN, RUN, RUN | CLR]), **timing)
            elif pick < 0.82:                                       # a word read back: stop, some frames, go on
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, PTR, rng.randrange(256), **timing)
                for _ in range(rng.randrange(1, 4)):
                    await host(PEEK, eng, rng.randrange(8), rng.getrandbits(16), **timing)
                await host(CFG, eng, CTRL, rng.choice([RUN, RUN, RUN | CLR]), **timing)
            elif pick < 0.88:                                       # another speed, by the document's first recipe
                await host(CFG, eng, CTRL, 0, **timing)
                await host(CFG, eng, CLKDIV, rng.choice([0, 1, 2, 3, 4, 7, 19, rng.randrange(300)]), **timing)
                await host(CFG, eng, CTRL, RUN | CLR, **timing)
            elif pick < 0.95:
                await host(PROG, eng, 0, random_word(rng), **timing)     # nothing happens if it runs
            elif pick < 0.98:                                       # a frame of any command that is cut off
                await host(rng.randrange(8), eng, 0, rng.getrandbits(16), clocks=rng.randrange(24), **timing)
            else:
                await b.reset(rng.choice([1, 2]), 8)
    b.every = None
