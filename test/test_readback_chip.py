"""Read-back of the program memory (host command 5, PEEK) and engine 0's
second copy of words 0 to 31 (FALLBACK), on the chip through its pins:
docs/isa-v1.md, "Reading the program memory back" and "Engine 0 without its
macro". Written by Claude; see docs/ai-use.md.

Every test here uses the pins alone, so all of them run on the gate-level
netlist too. The frames are the fastest the port allows, 196 clocks from one
to the next (test_host_timing_chip's host), which leaves the 67 clocks of
the spec between a PEEK's command edge and the next reply latch.

What each test leans on that is not the model: the words read back are
compared with the list of words the test itself sent; which copy engine 0
executes is read off which pin rises, with a different word in the macro
(word 117) than in the copy (word 21, which PC 117 shows in fallback); a
running engine is read off a pin that has to keep its period on every clock.

What this does not show: a macro that does not work. test_dead_macro.py
puts a memory that gives back other words than were written in the macro's
place. No simulation shows a macro that fails electrically.

Run from test/:   make COCOTB_TEST_MODULES=test_readback_chip
"""
import random

import cocotb

from test import PROGS                              # test.py also puts the repo root on sys.path
from test_host_timing_chip import CS, R24, Host, at_reset, moved, setp, up, wave
from test_promises_chip import RUNNING, TX_EMPTY, reply
from test_reach_chip import RUN_CLR, fail
from mockingbird import asm, isa

RUN, CLR = isa.CTRL_RUN, isa.CTRL_CLR
PEEK = isa.CMD_PEEK
SPEC_PEEK = 'docs/isa-v1.md, "Reading the program memory back"'
SPEC_FB = 'docs/isa-v1.md, "Engine 0 without its macro"'
P3, P4, P5, P6 = 0x08, 0x10, 0x20, 0x40             # outputs 3 to 6 in the pad recorder's word


def hang(addr):
    """A word that keeps PC at addr: JMPF addr."""
    return isa.encode_jmpf(0, addr)


async def write_at(host, eng, addr, words):
    await host.cfg("PTR", addr, eng)
    for w in words:
        await host.xfer(isa.CMD_PROG, eng, 0, w)


async def peek(host, eng, what, reg=0, data=0):
    """One PEEK frame -> the 16 bits after the ID byte."""
    ident, hi, lo = await host.xfer(PEEK, eng, reg, data)
    if ident != isa.HOST_ID:
        fail(f"{what}: the PEEK frame's reply began with {ident:#04x}, not the ID {isa.HOST_ID:#04x}. {SPEC_PEEK}")
    return hi << 8 | lo


async def read_back(host, eng, addr, n, what, r=None):
    """n words from addr on: PTR, n + 1 PEEK frames, the first reply dropped. With r the frames carry
    random reg and data fields, which the chip ignores."""
    await host.cfg("PTR", addr, eng)
    got = [await peek(host, eng, what, *((r.randrange(8), r.getrandbits(16)) if r else ())) for _ in range(n + 1)]
    return got[1:]


def same(got, want, what, spec=SPEC_PEEK):
    if got != want:
        i = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
        g = f"{got[i]:#06x}" if i < len(got) else "nothing"
        w = f"{want[i]:#06x}" if i < len(want) else "nothing"
        fail(f"{what}: entry {i} is {g}, expected {w} ({len(got)} entries read, {len(want)} expected). {spec}")


# ---- 1. PEEK

@cocotb.test(timeout_time=12, timeout_unit="ms")
async def every_word_of_every_engine_reads_back(dut):
    """Each engine is loaded with 256 words of its own, and each is read back
    whole with 257 PEEK frames whose reg and data fields are random. Then 12
    words from word 250 on, across the wrap at 256, which also shows that no
    PEEK wrote anything. After those 13 frames PTR stands at 7: a PROG word
    sent without a PTR write is read back from word 7."""
    host, pins = await up(dut)
    r = random.Random(1229)
    mem = [[r.getrandbits(16) for _ in range(256)] for _ in range(4)]
    for eng in range(4):
        await write_at(host, eng, 0, mem[eng])
    for eng in (2, 0, 3, 1):
        same(await read_back(host, eng, 0, 256, f"engine {eng}, 256 words from word 0", r), mem[eng],
             f"engine {eng}, 256 words loaded and read back from word 0")
    for eng in range(4):
        same(await read_back(host, eng, 250, 12, f"engine {eng}, 12 words from word 250"),
             mem[eng][250:] + mem[eng][:6], f"engine {eng}, 12 words read back from word 250 on, across word 255")
        await host.xfer(isa.CMD_PROG, eng, 0, 0xC3A5 + eng)
        same(await read_back(host, eng, 7, 1, f"engine {eng}, word 7"), [0xC3A5 + eng],
             f"engine {eng}: PTR 250, 13 PEEK frames, then a PROG word with no PTR write: word 7")
        same(await read_back(host, eng, 6, 3, f"engine {eng}, words 6 to 8"), [mem[eng][6], 0xC3A5 + eng, mem[eng][8]],
             f"engine {eng}: the words beside word 7")
    moved(pins, 0, [], "2,400 frames of PROG, PTR and PEEK to stopped engines", SPEC_PEEK)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_peek_frame_returns_the_register_and_other_frames_the_status(dut):
    """After reset the register is 0. The word a PEEK reads is in the reply
    of the next command 5 frame and of no other frame: a STATUS frame, a CFG
    frame, a PUSH, a POP, a MEM frame (command 7) and a CFG2 frame in between
    do not return it and do not disturb the register. The MEM frame is an END
    frame, whose reply after a reset is MSTAT = 0 and a head byte of 0
    (docs/isa-v1.md, "Frame memory"); until the frame memory command 7 was
    reserved and this frame returned the status. A PEEK frame cut off after 16 bits returns the register's
    upper byte and reads nothing. There is one register for the chip: a PEEK
    to engine 2 returns the word read from engine 1."""
    host, _ = await up(dut)
    await write_at(host, 1, 0, [0x8001, 0x7FFE, 0x1234, 0x00FF])
    await write_at(host, 2, 0, [0xA55A, 0x0F0F])
    await host.cfg("PTR", 0, 1)
    await host.cfg("PTR", 0, 2)
    got = await peek(host, 1, "the first PEEK after reset")              # reads word 0 of engine 1
    same([got], [0], "the first PEEK frame after a reset returns the register's reset value")
    await reply(host, "a STATUS frame after a PEEK", 1, TX_EMPTY, spec=SPEC_PEEK)
    await host.cfg("CLKDIV", 0x8001, 1)
    await reply(host, "a PUSH frame after a PEEK", 3, TX_EMPTY, cmd=isa.CMD_PUSH, data=0x80, spec=SPEC_PEEK)
    await reply(host, "a POP frame after a PEEK", 2, TX_EMPTY, cmd=isa.CMD_POP, spec=SPEC_PEEK)
    got = await host.xfer(isa.CMD_MEM, 2, isa.MEM["END"], 0xFFFF)
    same(list(got), [isa.HOST_ID, 0, 0], "the three bytes of a MEM frame (END) after a PEEK, which are the ID, MSTAT and the head byte",
         'docs/isa-v1.md, "Frame memory" and "Reading the program memory back".')
    await reply(host, "a CFG2 frame after a PEEK", 2, TX_EMPTY, cmd=isa.CMD_CFG2, reg=3, data=0xFFFF, spec=SPEC_PEEK)
    got = await peek(host, 2, "a PEEK to engine 2 after one to engine 1")    # reads word 0 of engine 2
    same([got], [0x8001], "the PEEK after engine 1's word 0 was read, with six other frames in between, sent to engine 2")
    bits = await host.play(wave(isa.host_frame(PEEK, 1, 0, 0))[:R24 - 7 * 8 - 2] + [CS] * 4)   # 16 SCK rises, then CS up
    cut = 0
    for b in bits:
        cut = cut << 1 | b
    same([cut], [isa.HOST_ID << 8 | 0xA5], "a PEEK frame cut off after 16 bits: the ID and the register's upper byte")
    got = await peek(host, 1, "a PEEK after a cut frame")                    # reads word 1 of engine 1: the cut frame read nothing
    same([got], [0xA55A], "the PEEK after engine 2's word 0 was read and a PEEK frame was cut off")
    got = await peek(host, 2, "the last PEEK")
    same([got], [0x7FFE], "engine 1's word 1: the cut frame did not move PTR")
    got = await peek(host, 3, "a PEEK to engine 3")
    same([got], [0x0F0F], "engine 2's word 1")


LOOP = """
loop: SETP PIN 0, 1
      SETP PIN 0, 0
      JMP  loop
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_peek_to_a_running_engine_reads_nothing(dut):
    """Engine 0 runs a loop of three words that raises output 0 for one clock
    in three. Eight PEEK frames go to it. Output 0 keeps its period on every
    clock, each of the eight replies is the word an earlier PEEK left in the
    register, and after a stop the next PEEK reads the word at the PTR that
    was set before the start: none of the eight moved it."""
    host, pins = await up(dut)
    loop = asm.assemble(LOOP).words
    await write_at(host, 0, 0, loop + [0x1357, 0x2468])
    await write_at(host, 3, 0, [0xBEEF, 0xBEEF])
    await host.cfg("PTR", 0, 3)
    await peek(host, 3, "a PEEK to engine 3")                               # the register holds 0xBEEF
    await host.cfg("PTR", 3, 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    k, n0 = len(pins.changes), pins.n
    got = [await peek(host, 0, "a PEEK to engine 0, running", reg, data)
           for reg, data in ((0, 0), (1, RUN_CLR), (5, 0), (7, 0xFFFF), (2, 9), (0, 0), (1, 0), (6, 5))]
    same(got, [0xBEEF] * 8, "eight PEEK frames to a running engine: each returns what the register held before")
    await reply(host, "engine 0 after eight PEEK frames", 0, RUNNING | TX_EMPTY, spec=SPEC_PEEK)
    seen = pins.changes[k:]
    if len(seen) < 1000 or seen[0][0] > n0 + 4:
        fail(f"engine 0's loop made {len(seen)} pad changes during nine frames, the first at clock {seen[0][0] if seen else '-'} "
             f"(started at {n0}): expected about 1,170, from the start on")
    for (c0, w0), (c1, w1) in zip(seen, seen[1:]):
        if (w0, w1, c1 - c0) not in ((1, 0, 1), (0, 1, 2)):
            fail(f"output 0 of the running engine 0 lost its period during PEEK frames: {w0} at clock {c0}, {w1} at clock {c1} "
                 f"(high for one clock and low for two is the loop). {SPEC_PEEK}")
    await host.cfg("CTRL", 0, 0)
    await peek(host, 0, "a PEEK to engine 0, stopped")                      # reads the word at PTR
    got = await peek(host, 0, "a second PEEK to engine 0, stopped")
    same([got], [0x1357], "PTR was 3 before the start; after eight PEEK frames to the running engine and a stop, a PEEK reads word 3")


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def an_engine_started_right_after_a_peek_executes_the_word_at_pc(dut):
    """Engine 2 holds SETP PIN 4, 1 at word 0, where PC stands after reset,
    and SETP PIN 5, 1 at word 9. PTR is set to 9, a PEEK reads that word, and
    the very next frame sets RUN: output 4 rises, and nothing else. The same
    on engine 3 with RUN | CLR and START = 3, outputs 6 and 5."""
    host, pins = await up(dut)
    await write_at(host, 2, 0, [setp(4), hang(1)])
    await write_at(host, 2, 9, [setp(5), hang(10)])
    await write_at(host, 3, 3, [setp(6), hang(4)])
    await write_at(host, 3, 9, [setp(5), hang(10)])
    await host.cfg("START", 3, 3)
    await host.cfg("PTR", 9, 2)
    await host.cfg("PTR", 9, 3)
    await peek(host, 2, "a PEEK to engine 2")
    await host.cfg("CTRL", RUN, 2)
    await peek(host, 3, "a PEEK to engine 3")
    await host.cfg("CTRL", RUN_CLR, 3)
    got = await peek(host, 0, "a PEEK to engine 0")
    same([got], [setp(5)], "the word the PEEK to engine 3 read")
    moved(pins, 0, [P4, P4 | P6], "engine 2 started with RUN and engine 3 with RUN | CLR, each in the frame after a PEEK at word 9: "
          "outputs 4 and 6 rise (the words at PC), and output 5 does not (the word read back)", SPEC_PEEK)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def reset_clears_the_read_back_register(dut):
    """The register holds 0xFFFF. A PEEK frame for another word 0xFFFF has a
    reset of one clock on its command's clock, or one, two or three clocks
    later, when the word is on its way. After each reset the chip is in its
    reset state and the first PEEK frame returns 0."""
    host, pins = await up(dut)
    await write_at(host, 1, 0, [0xFFFF] * 4)
    for later in (0, 1, 2, 3):
        await host.cfg("PTR", 0, 1)
        await peek(host, 1, "a PEEK")
        got = await peek(host, 1, "a second PEEK")
        same([got], [0xFFFF], "before the reset: the register holds the word read")
        k = len(pins.changes)
        host.rst = R24 + 3 + later
        await host.xfer(PEEK, 1, 0, 0)
        what = f"a reset of one clock {later} clocks after the command edge of a PEEK frame"
        await at_reset(host, pins, k, what, SPEC_PEEK)
        got = await peek(host, 1, "the first PEEK after the reset")
        same([got], [0], what + ": the first PEEK frame after it")


# ---- 2. FALLBACK

async def two_copies(host):
    """Engine 0 with a different program in the copy than in the macro's upper words: word 21 raises output 4 and
    word 22 hangs (both copies hold them), word 117 raises output 5 and word 118 hangs (the macro alone). START is
    117 and LAST 255, so after RUN | CLR output 5 rises from the macro, and output 4 from the copy, where PC 117
    shows word 21 and PC 118 word 22, which jumps to 22. Words 5 and 53 raise output 6: that is where a copy that
    is addressed with four or with six bits of PC would be."""
    await write_at(host, 0, 21, [setp(4), hang(22)])
    await write_at(host, 0, 5, [setp(6), hang(6)])
    await write_at(host, 0, 53, [setp(6), hang(54)])
    await write_at(host, 0, 117, [setp(5), hang(118)])
    await write_at(host, 0, 0, [hang(0)])
    await host.cfg("START", isa.start_value(117, 255), 0)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def engine_0_executes_its_copy_in_fallback_and_peek_still_reads_the_macro(dut):
    """Without FALLBACK engine 0 started at word 117 raises output 5: the
    macro's word. With FALLBACK it raises output 4: word 21 of the copy. A
    read-back of words 116 to 118 returns the macro's words in both cases,
    also a word that was loaded while FALLBACK was set. A read-back of word
    21 with random data fields leaves the copy as it was."""
    host, pins = await up(dut)
    await two_copies(host)
    await write_at(host, 0, 116, [0x4E71])
    await write_at(host, 0, 119, [hang(119)])               # the last PEEK of a read-back reads one word more
    upper = [0x4E71, setp(5), hang(118)]
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.cfg("CTRL", 0, 0)
    moved(pins, 0, [P5], "engine 0 started at word 117 without FALLBACK: output 5 rises, the macro's word", SPEC_FB)
    same(await read_back(host, 0, 116, 3, "words 116 to 118 without FALLBACK"), upper, "words 116 to 118 read back without FALLBACK")
    await host.fallback(1)
    same(await read_back(host, 0, 116, 3, "words 116 to 118 with FALLBACK"), upper,
         "words 116 to 118 read back with FALLBACK = 1: PEEK reads the macro", SPEC_FB)
    await write_at(host, 0, 116, [0x2B67])                  # a PROG in fallback still reaches the macro
    same(await read_back(host, 0, 116, 3, "words 116 to 118 after a PROG in fallback"), [0x2B67] + upper[1:],
         "word 116 loaded with FALLBACK = 1 and read back: the macro holds the new word", SPEC_FB)
    same(await read_back(host, 0, 21, 1, "word 21 with FALLBACK", random.Random(37)), [setp(4)],
         "word 21 read back with FALLBACK = 1 and random data fields", SPEC_FB)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, 0, [P5, P5 | P4], "engine 0 started at word 117 with FALLBACK = 1: output 4 rises, word 21 of the copy", SPEC_FB)
    await reply(host, "engine 0 running from its copy", 0, RUNNING | TX_EMPTY, spec=SPEC_FB)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def fallback_is_taken_only_while_engine_0_is_stopped(dut):
    """Engine 0 runs a word that hangs. A write of FALLBACK = 1 is ignored:
    stopped and started at word 117, the engine raises output 5, the macro's
    word. Then FALLBACK = 1 is written to the stopped engine, with ones in
    bits 15:1 of a first write of 0 that must not set it. The engine runs
    again, a write of FALLBACK = 0 is ignored, and started at word 117 once
    more it raises output 4, the copy's word."""
    host, pins = await up(dut)
    await two_copies(host)
    await host.cfg("START", 0, 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.fallback(1)                                                  # running: ignored
    await host.cfg("CTRL", 0, 0)
    await host.cfg("START", isa.start_value(117, 255), 0)
    await host.xfer(isa.CMD_CFG2, 0, isa.FALLBACK_REG, 0xFFFE)             # bit 0 is 0
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.cfg("CTRL", 0, 0)
    moved(pins, 0, [P5], "FALLBACK = 1 written while engine 0 ran, then 0xFFFE while it was stopped: started at word 117 it "
          "raises output 5, the macro's word", SPEC_FB)
    await host.xfer(isa.CMD_CFG2, 0, isa.FALLBACK_REG, 0x8001)             # stopped: taken
    await host.cfg("START", 0, 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.fallback(0)                                                  # running: ignored
    await host.cfg("CTRL", 0, 0)
    await host.cfg("START", isa.start_value(117, 255), 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, 0, [P5, P5 | P4], "FALLBACK = 1 written to the stopped engine 0 and 0 while it ran: started at word 117 it raises "
          "output 4, the copy's word", SPEC_FB)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_write_of_0_to_the_stopped_engine_0_ends_fallback(dut):
    """Engine 0 runs from its copy: started at word 117, output 4. It is
    stopped, FALLBACK = 0 is written, then 0xFFFF to registers 0 to 6 of
    the second bank and to POLY, none of which may set it again. Started at
    word 133, which the macro alone holds, output 3 rises. From the copy, PC
    133 would show word 5 and raise output 6."""
    host, pins = await up(dut)
    await two_copies(host)
    await write_at(host, 0, 133, [setp(3), hang(134)])
    await host.fallback(1)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.cfg("CTRL", 0, 0)
    await host.fallback(0)
    for reg in range(7):                                    # no other register sets it again
        await host.xfer(isa.CMD_CFG2, 0, reg, 0xFFFF)
    await host.cfg("POLY", 0xFFFF, 0)
    await host.cfg("START", isa.start_value(133, 255), 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, 0, [P4, P4 | P3], "FALLBACK = 1, a run from the copy at word 117, a stop, FALLBACK = 0, ones to eight other registers and a start at word 133: "
          "output 4 from the copy, then output 3, the macro's word", SPEC_FB)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def engines_1_to_3_have_no_fallback_and_their_writes_do_not_reach_engine_0(dut):
    """Register 7 of the second bank is written with 1 on engines 1, 2 and
    3. Each of them, started at word 117, executes its macro's word there
    and raises its own output. Engine 0, started at word 117 after those
    writes, raises output 5: the macro's word, so it is not in fallback."""
    host, pins = await up(dut)
    await two_copies(host)
    want, word = [], 0
    for eng in (1, 2, 3):
        await write_at(host, eng, 21, [setp(6), hang(22)])                  # what a copy would hold
        await write_at(host, eng, 117, [setp(eng), hang(118)])
        await host.cfg("START", isa.start_value(117, 255), eng)
        await host.xfer(isa.CMD_CFG2, eng, isa.FALLBACK_REG, 1)
        await host.cfg("CTRL", RUN_CLR, eng)
        word |= 1 << eng
        want.append(word)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, 0, want + [word | P5], "register 7 of the second bank written with 1 on engines 1 to 3, each started at word 117, "
          "then engine 0: outputs 1, 2, 3 and 5 rise in that order, each the macro's word", SPEC_FB)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def clr_keeps_fallback_and_reset_clears_it(dut):
    """FALLBACK = 1, then a CLR, a write to every other register of the
    second bank and a start at word 117: output 4, the copy. Then a reset of
    one clock. Both copies keep their words; started at word 117 again,
    engine 0 raises output 5, the macro's word."""
    host, pins = await up(dut)
    await two_copies(host)
    await host.fallback(1)
    await host.cfg("CTRL", CLR, 0)
    for reg in range(7):
        await host.xfer(isa.CMD_CFG2, 0, reg, 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, 0, [P4], "FALLBACK = 1, a CLR, writes of 0 to registers 0 to 6 of the second bank, then a start at word 117: "
          "output 4, the copy's word", SPEC_FB)
    k = len(pins.changes)
    host.rst = 20
    await host.xfer(isa.CMD_STATUS, 0)
    moved(pins, k, [0], "a reset of one clock", SPEC_FB)
    await host.cfg("START", isa.start_value(117, 255), 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, k, [0, P5], "after a reset, engine 0 started at word 117: output 5, the macro's word, so FALLBACK is 0", SPEC_FB)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_word_loaded_at_the_reset_edge_is_in_both_copies(dut):
    """Word 5 of engine 0 raises output 6. A PROG frame for word 5 with SETP
    PIN 4, 1 has a reset of one clock on its command's clock: the word is
    still written. Started at word 5, engine 0 raises output 4: the macro
    has it. After another reset, in fallback and started at word 69, it
    raises output 4 again: the copy has it too."""
    host, pins = await up(dut)
    await write_at(host, 0, 5, [setp(6), hang(6)])
    await host.cfg("PTR", 5, 0)
    k = len(pins.changes)
    host.rst = R24 + 3
    await host.xfer(isa.CMD_PROG, 0, 0, setp(4))
    what = "a PROG frame for word 5 of engine 0 with a reset of one clock on its command's clock"
    await at_reset(host, pins, k, what, SPEC_FB)
    k = len(pins.changes)
    await host.cfg("START", isa.start_value(5, 255), 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, k, [P4], what + ". Engine 0 started at word 5 without FALLBACK: output 4 rises, the macro holds the word", SPEC_FB)
    k = len(pins.changes)
    host.rst = 20
    await host.xfer(isa.CMD_STATUS, 0)
    moved(pins, k, [0], "a reset of one clock", SPEC_FB)
    await host.fallback(1)
    await host.cfg("START", isa.start_value(69, 255), 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, k, [0, P4], what + ". Engine 0 in fallback started at word 69: output 4 rises, the copy holds the word too", SPEC_FB)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def the_copy_holds_words_0_to_31_and_no_word_above(dut):
    """Word 0 raises output 3 and word 31 raises output 4. Then word 32 is
    loaded, the first one the copy does not take, and word 63: both raise
    output 6 from the macro. In fallback, started at word 63, engine 0
    executes word 31 of the copy and then, at PC 64, its word 0: output 4,
    then output 3. Output 6 would be word 63 in a larger copy, or word 32
    written over word 0 of the copy."""
    host, pins = await up(dut)
    await write_at(host, 0, 0, [setp(3), hang(1)])
    await write_at(host, 0, 31, [setp(4)])
    await write_at(host, 0, 32, [setp(6), hang(33)])
    await write_at(host, 0, 63, [setp(6), hang(64)])
    await write_at(host, 0, 64, [hang(64)])
    await host.fallback(1)
    await host.cfg("START", isa.start_value(63, 255), 0)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    moved(pins, 0, [P4, P4 | P3], "words 0, 31, 32 and 63 loaded, FALLBACK = 1 and a start at word 63: output 4 from word 31 of "
          "the copy, then output 3 from its word 0", SPEC_FB)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def in_fallback_a_word_loaded_where_pc_stands_is_the_one_executed(dut):
    """Engine 0 is in fallback and has never run, so PC is 0. Word 0 is
    loaded as SETP PIN 4, 1, then loaded again as SETP PIN 5, 1, and the
    next frame sets RUN: output 5 rises, and output 4 never does."""
    host, pins = await up(dut)
    await host.fallback(1)
    await write_at(host, 0, 0, [setp(4), hang(1)])
    await write_at(host, 0, 0, [setp(5)])
    await host.cfg("CTRL", RUN, 0)
    await host.idle(40)
    moved(pins, 0, [P5], "in fallback, word 0 loaded twice and RUN set by the next frame: the second word executes", SPEC_FB)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def a_program_runs_from_the_copy_clock_for_clock_as_from_the_macro(dut):
    """programs/uart_tx.s sends two bytes from engine 0, once from the macro
    and, after a reset, once from the copy. Counted from the frame that
    starts the engine, every pad change comes at the same clock."""
    div, data, runs = 3, (0x5A, 0xA3), []
    prog = asm.assemble((PROGS / "uart_tx.s").read_text())
    host, pins = await up(dut)
    for fb in (0, 1):
        if fb:
            host.rst = 20                               # a reset of one clock between the two runs
            await host.xfer(isa.CMD_STATUS, 0)
            await host.fallback(1)
        for name, v in {**prog.cfg, "CLKDIV": div}.items():
            await host.cfg(name, v, 0)
        await write_at(host, 0, 0, prog.words)
        await host.cfg("CTRL", CLR, 0)                  # PC to START; a CLR with the start would empty the FIFO
        for b in data:
            await host.xfer(isa.CMD_PUSH, 0, 0, b)
        k, n0 = len(pins.changes), pins.n
        await host.cfg("CTRL", RUN, 0)
        await host.idle(len(data) * 10 * 8 * div + 300)
        runs.append([(c - n0, w) for c, w in pins.changes[k:]])
    if len(runs[0]) < 12:
        fail(f"uart_tx.s from the macro made {len(runs[0])} pad changes for two bytes: the test has nothing to compare")
    if runs[0] != runs[1]:
        i = next((i for i, (a, b) in enumerate(zip(*runs)) if a != b), min(map(len, runs)))
        fail(f"uart_tx.s from the copy differs from the macro's run at pad change {i}: macro {runs[0][i:i + 2]}, "
             f"copy {runs[1][i:i + 2]} (clock after the start, pad word). {SPEC_FB}")
