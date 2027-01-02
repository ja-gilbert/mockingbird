"""Program memory in the process's memory macro, 256 words for each engine,
on the chip through the host port: docs/isa-v1.md, "Program memory of 256
words", "The last word", "Far jump" and "CRC of 32 bits". Written by Claude;
see docs/ai-use.md.

What each test leans on that is not the model: the first one reads only that
no pad is unknown; the 256-word program is followed by a list of its words in
the order they run, made here; the last word is read off the period of a
pin; the CRC values are zlib's and the polynomial written by the host; a
PROG frame to a running engine is read off a pin that has to keep its period
of seven clocks on every clock. The model is asked as well where it has an
answer.

What this does not show: the macro itself. The simulation uses IHP's
behavioural model of it (test/sram_model), at RTL and at gate level, with no
timing: that the word arrives in time is the layout's timing report, not a
test here. A word that was never written is x in this simulation and
whatever it is on silicon.

Run from test/:   make COCOTB_TEST_MODULES=test_sram_chip
"""
import zlib

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import reset, runs_after_idle, sample       # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import asm, isa, model

RUN, CLR = isa.CTRL_RUN, isa.CTRL_CLR
QUIET = ~(1 << isa.HOST_MISO) & 0xFF        # uo_out without the host port's own output
NOP = asm.assemble("NOP").words[0]


def stop(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def pads(dut, what):
    """(uo_out without MISO, uio_out, uio_oe); an x or a z on any of them is a failure that says where."""
    got = []
    for name, sig in (("uo_out", dut.uo_out), ("uio_out", dut.uio_out), ("uio_oe", dut.uio_oe)):
        v = sig.value
        if not v.is_resolvable:
            stop(f"{what}: {name} is {v}")
        got.append(int(v))
    return got[0] & QUIET, got[1], got[2]


async def write_at(host, eng, addr, source):
    """PTR, then the words of a source text (or a list of words) from there on."""
    words = asm.assemble(source).words if isinstance(source, str) else source
    await host.cfg("PTR", addr, eng)
    for w in words:
        await host.xfer(isa.CMD_PROG, eng, 0, w)
    return words


# ---- 1. reset with a memory that was never written

@cocotb.test(timeout_time=2, timeout_unit="ms")
async def nothing_is_unknown_before_a_program_is_loaded(dut):
    """The macro has no reset: its words and its output are x in simulation
    until written and read. Run alone (test/run_all.py runs every module
    alone) this test meets the chip in that state; in a plain make the words
    of earlier tests are still there, and test.py's first test is the one
    that meets it. Stopped engines with unknown words: every pad is known
    and 0, every frame returns the ID, TX_EMPTY and 0, also after a START
    and a PTR write and a CLR. Then engine 2 alone gets two words and runs
    them, beside three engines whose memory is still unknown."""
    host = await reset(dut)
    for _ in range(40):
        await FallingEdge(dut.clk)
        if pads(dut, "after reset, nothing loaded") != (0, 0, 0):
            stop(f"after reset, nothing loaded: pads {pads(dut, '')}")
    for eng in range(4):
        for what, name, value in (("START", "START", 0x0905), ("PTR", "PTR", 0x21), ("CLR", "CTRL", CLR)):
            await host.cfg(name, value, eng)
            ident, st, head = await host.xfer(isa.CMD_STATUS, eng)
            if (ident, st, head) != (isa.HOST_ID, isa.ST_TX_EMPTY, 0):
                stop(f"engine {eng} after a {what} write, nothing loaded: the frame returned {ident:#04x} {st:#04x} {head:#04x}")
            if pads(dut, f"engine {eng} after a {what} write") != (0, 0, 0):
                stop(f"engine {eng} after a {what} write, nothing loaded: pads {pads(dut, '')}")
    await write_at(host, 2, 0, "SETP PIN 4, 1\nhalt: JMP halt")
    await host.cfg("START", 0, 2)
    await host.cfg("CTRL", RUN | CLR, 2)
    for _ in range(50):
        await FallingEdge(dut.clk)
        got = pads(dut, "engine 2 runs two words, the others hold unknown words")
    if got != (1 << 4, 0, 0):
        stop(f"engine 2 ran SETP PIN 4, 1: pads {got}")
    st = await host.status(2)
    if st != isa.ST_RUNNING | isa.ST_TX_EMPTY:
        stop(f"engine 2 running: status {st:#04x}")
    await host.cfg("CTRL", CLR, 2)


# ---- 2. all 256 words

def long_program():
    """256 words for LAST 255. In page p: word 5 raises output 0 and word
    6 + p lowers it, so the pulse of page p is p + 1 ticks long; word 20
    jumps far to word 28 of the same page over seven words that would raise
    output 1; in page 3 that jump is JMPF !PIN on a pin that is low, in page
    5 JMPF X!=Y with X = 1. Page 6 jumps from word 28 on to page 7's word 0
    by a far jump, over three words that would raise output 1.
    -> the words, and the addresses in the order they execute, one round."""
    mem = [NOP] * isa.DEPTH
    one = lambda text: asm.assemble(text).words[0]
    mem[0] = one("SET X, 1")
    order = []
    for p in range(8):
        base = p * isa.PAGE
        mem[base + 5] = one("SETP PIN 0, 1")
        mem[base + 6 + p] = one("SETP PIN 0, 0")
        cond = {3: "!PIN, ", 5: "X!=Y, "}.get(p, "")
        mem[base + 20] = one(f"JMPF {cond}{base + 28}")
        for a in range(base + 21, base + 28):
            mem[a] = one("SETP PIN 1, 1")
        order += [a for a in range(base, base + 32) if not base + 21 <= a < base + 28]
    mem[6 * isa.PAGE + 28] = one(f"JMPF {7 * isa.PAGE}")
    for a in range(6 * isa.PAGE + 29, 7 * isa.PAGE):
        mem[a] = one("SETP PIN 1, 1")
        order.remove(a)
    return mem, order


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def a_program_of_256_words_runs_through_every_page(dut):
    """Engine 3 gets 256 words through PTR 0 and 256 PROG frames, LAST 255,
    CLKDIV 1, and runs three rounds. Output 0 has to show, clock for clock,
    the pulses that the list of executed words gives: one for each page, as
    long as the page's number plus one, with the gaps the far jumps leave.
    Output 1 stays low: every word that would raise it is jumped over. The
    model, loaded the same way, has to give the same runs."""
    eng = 3
    host = await reset(dut)
    mem, order = long_program()
    await write_at(host, eng, 0, mem)
    for name, value in (("CLKDIV", 1), ("JMPPIN", 3), ("START", isa.start_value(0, 255))):
        await host.cfg(name, value, eng)
    level, want = 0, []
    for a in order * 3:
        level = 1 if mem[a] == mem[5] else 0 if mem[a] == mem[6] else level
        want.append(level)
    n = len(want) + 460                                 # the frame that starts the engine takes 400 clocks
    got, bad = [], []
    watch = cocotb.start_soon(sample(dut, 0, n, got))
    watch1 = cocotb.start_soon(sample(dut, 1, n, bad))
    await host.cfg("CTRL", RUN | CLR, eng)
    await watch
    await watch1
    if any(bad):
        stop(f"output 1 rose at sample {bad.index(1)}: a word behind a far jump was executed")
    by_hand = runs_after_idle(want, 0)[:36]
    rtl = runs_after_idle(got, 0)[:36]
    assert len(by_hand) == 36, "three rounds give 48 runs"
    if rtl != by_hand:
        stop(f"output 0, runs of (level, clocks): the chip {rtl}, the list of executed words {by_hand}")
    chip = model.Chip(nengines=4)
    e = chip.engines[eng]
    for w in mem:
        e.host_prog(w)
    for name, value in (("CLKDIV", 1), ("JMPPIN", 3), ("START", isa.start_value(0, 255))):
        e.host_cfg(isa.CFG[name], value)
    e.host_cfg(isa.CFG["CTRL"], RUN | CLR)
    chip.clock(n)
    ref = runs_after_idle(chip.pin_trace(0), 0)[:36]
    if rtl != ref:
        stop(f"output 0, runs of (level, clocks): the chip {rtl}, the model {ref}")
    dut._log.info(f"256 words on engine {eng}: {len(order)} of them execute in a round, 36 runs of output 0 as counted")


# ---- 3. PTR and START are 8 bits, and each engine has its own memory

@cocotb.test(timeout_time=4, timeout_unit="ms")
async def ptr_and_start_reach_every_word_of_each_engine(dut):
    """Four words go in at PTR 254 with one PTR write: they land in words
    254, 255, 0 and 1. Started at 254 with LAST 255 they raise outputs 0, 1
    and 2. Bits 15:8 of a PTR write are not read: 0xAB00 | 200 writes at
    word 200. Each engine then gets a word of its own at an address of its
    own, and after it a word that would raise output 6 at the other
    engines' addresses and at the three addresses that differ from its own
    in bit 6 or bit 7 only: every engine raises its own output and none
    raises 6, so no address bit is dropped and no write reaches another
    engine. After a reset the words are still there."""
    host = await reset(dut)
    await write_at(host, 0, 254, "SETP PIN 0, 1\nSETP PIN 1, 1")
    for w in asm.assemble("SETP PIN 2, 1\nhalt: JMP halt").words:      # no PTR write: PTR + 1 went from 255 to 0
        await host.xfer(isa.CMD_PROG, 0, 0, w)
    await host.cfg("START", isa.start_value(254, 255), 0)
    await host.cfg("CTRL", RUN | CLR, 0)
    await ClockCycles(dut.clk, 20)
    if pads(dut, "started at word 254") != (0b111, 0, 0):
        stop(f"words 254, 255, 0 raise outputs 0, 1, 2: pads {pads(dut, '')}")
    await host.cfg("CTRL", CLR, 0)

    own = {eng: 64 + 48 * eng for eng in range(4)}      # 64, 112, 160, 208: pages 2, 3, 5, 6
    for eng in range(4):
        elsewhere = [a for other, a in own.items() if other != eng] + [own[eng] ^ k for k in (64, 128, 192)]
        for addr in [own[eng]] + elsewhere:             # its own word first: a write that lands on it shows
            pin = 2 + eng if addr == own[eng] else 6
            await host.cfg("PTR", 0xAB00 | addr, eng)
            for w in (asm.assemble(f"SETP PIN {pin}, 1").words[0], isa.encode(isa.JMP, 0, (addr + 1) & 31)):
                await host.xfer(isa.CMD_PROG, eng, 0, w)
    for eng in range(4):
        await host.cfg("START", isa.start_value(own[eng], 255), eng)
        await host.cfg("CTRL", RUN | CLR, eng)
    await ClockCycles(dut.clk, 20)
    if pads(dut, "four engines, a word each") != (0b111 | 0b1111 << 2, 0, 0):
        stop(f"each engine raises its own output, 2 to 5, and none raises 6: pads {pads(dut, '')}")

    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 3)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    if pads(dut, "after the reset") != (0, 0, 0):
        stop(f"after the reset: pads {pads(dut, '')}")
    for eng in range(4):
        await host.cfg("START", isa.start_value(own[eng], 255), eng)
        await host.cfg("CTRL", RUN | CLR, eng)
    await ClockCycles(dut.clk, 20)
    if pads(dut, "after the reset, started again") != (0b1111 << 2, 0, 0):
        stop(f"the words of before the reset raise outputs 2 to 5: pads {pads(dut, '')}")


# ---- 4. the last word

LAST_LOOP = (
    "      SETP PIN 0, 1\n"             # word 0
    + "      SETP PIN 0, 0\n"           # word 1
    + "      NOP\n" * 62                # words 2 to 63
)


async def period(dut, pin, clocks):
    """Clocks from one rise of an output to the next, over `clocks` clocks: one number, or a failure."""
    trace = []
    await sample(dut, pin, clocks, trace)
    rises = [c for c in range(1, len(trace)) if trace[c] and not trace[c - 1]]
    gaps = {b - a for a, b in zip(rises, rises[1:])}
    if len(gaps) != 1:
        stop(f"output {pin} rose at samples {rises[:12]}: not one period")
    return gaps.pop()


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def word_0_follows_the_last_word_on_the_chip(dut):
    """64 words at CLKDIV 1, of which word 0 raises output 0 and word 1
    lowers it: the period of the output is the number of words in a round.
    START written as the 64-word chip took it, LAST bits 0: 64. LAST 63: 64.
    LAST 9: 10. LAST 6 by the assembler's .cfg LAST: 7. Then LAST goes from
    6 to 40 while the engine runs, with no CLR: 41. And a reset puts LAST
    back: 64."""
    eng = 1
    host = await reset(dut)
    await host.load(asm.assemble(LAST_LOOP), eng, CLKDIV=1)
    for start, want, what in ((0x0000, 64, "START 0x0000"), (0x3F00, 64, "LAST 63"), (0x0900, 10, "LAST 9")):
        await host.cfg("START", start, eng)
        await host.cfg("CTRL", RUN | CLR, eng)
        got = await period(dut, 0, 4 * want + 8)
        if got != want:
            stop(f"{what}: output 0 has a period of {got} clocks, not {want}")
    prog = asm.assemble(".cfg LAST 6\n" + LAST_LOOP)
    assert prog.cfg == {"START": 0x0600} and prog.words == asm.assemble(LAST_LOOP).words
    await host.cfg("CTRL", 0, eng)
    await host.cfg("START", prog.cfg["START"], eng)
    await host.cfg("CTRL", RUN | CLR, eng)
    got = await period(dut, 0, 40)
    if got != 7:
        stop(f".cfg LAST 6: output 0 has a period of {got} clocks, not 7")
    await host.cfg("START", 0x2800, eng)                # the engine runs: pc is 6 or less, below the new last word
    got = await period(dut, 0, 4 * 41 + 8)
    if got != 41:
        stop(f"LAST 40 written while the engine runs: output 0 has a period of {got} clocks, not 41")
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 2)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    await host.cfg("CLKDIV", 1, eng)
    await host.cfg("CTRL", RUN, eng)
    got = await period(dut, 0, 4 * 64 + 8)
    if got != 64:
        stop(f"after a reset: output 0 has a period of {got} clocks, not 64")


# ---- 5. a word loaded where PC stands

@cocotb.test(timeout_time=3, timeout_unit="ms")
async def a_word_loaded_where_pc_stands_is_the_one_executed(dut):
    """The memory reads the word at PC while the engine is stopped, and a
    load takes the memory's one port for a clock. A stopped engine stands at
    word 2. The host loads a new word 2, and the next frame sets RUN: the
    new word executes, not the one that was read before. The same when the
    last word loaded is the one after PC, when the load was somewhere else,
    and for an engine that was stopped in a stalled PULL and gets another
    word in its place. A CLR leaves the outputs as they are, so each step
    raises an output that was low until then, and a step that ran the old
    word shows as an output that stayed low."""
    eng = 2
    host = await reset(dut)
    await write_at(host, eng, 0, "SETP PIN 0, 1\nSETP PIN 1, 1\nSETP PIN 2, 1\nhalt: JMP halt")
    await host.cfg("CLKDIV", 1, eng)
    await host.cfg("START", 2, eng)

    async def from_word_2(what, want):
        await host.cfg("CTRL", RUN, eng)
        await ClockCycles(dut.clk, 12)
        got = pads(dut, what)
        if got != (want, 0, 0):
            stop(f"{what}: outputs {got[0]:#04x}, not {want:#04x}")
        await host.cfg("CTRL", CLR, eng)                # stopped again, PC back at word 2; the outputs stay

    await host.cfg("CTRL", CLR, eng)
    await from_word_2("words as loaded, started at word 2", 1 << 2)
    await write_at(host, eng, 2, "SETP PIN 3, 1")
    await from_word_2("a new word 2, then RUN in the next frame", 0b11 << 2)
    await write_at(host, eng, 2, "SETP PIN 4, 1\nJMP 3")                   # the last word written is word 3
    await from_word_2("new words 2 and 3, then RUN", 0b111 << 2)
    await write_at(host, eng, 0, "SETP PIN 5, 1\nSETP PIN 5, 1")           # PC stands at word 2, the load is elsewhere
    await from_word_2("words 0 and 1 loaded while PC stands at 2", 0b111 << 2)

    await write_at(host, eng, 2, "PULL\nSETP PIN 6, 1\nJMP 4")
    await host.cfg("CTRL", RUN, eng)
    st = await host.status(eng)
    if not st & isa.ST_STALLED:
        stop(f"a PULL on an empty FIFO at word 2: status {st:#04x}, not stalled")
    await host.cfg("CTRL", 0, eng)                      # stopped with no CLR: PC stays on the PULL
    await write_at(host, eng, 2, "SETP PIN 1, 1")
    await host.cfg("CTRL", RUN, eng)
    await ClockCycles(dut.clk, 12)
    got = pads(dut, "a word in place of the stalled PULL")
    if got != (0b1011110, 0, 0):
        stop(f"a word in place of the stalled PULL, then RUN: outputs {got[0]:#04x}, not 0x5e")


# ---- 6. a PROG frame while an engine runs

SEVEN = """
loop: SETP PIN 0, 1
      SETP PIN 0, 0
      SETP PIN 0, 1
      NOP
      SETP PIN 0, 0
      NOP
      JMP  loop
"""
SEVEN_LEVELS = [1, 0, 1, 1, 0, 0, 0]                    # output 0 after each of the seven words


def steady(trace, what):
    """Every sample equals the one seven clocks before, and a round is SEVEN's."""
    for c in range(7, len(trace)):
        if trace[c] != trace[c - 7]:
            stop(f"{what}: output 0 broke its period of seven clocks at sample {c}: {trace[c - 14:c + 1]}")
    rounds = [trace[k:k + 7] for k in range(7)]
    if not any(r == SEVEN_LEVELS for r in rounds):
        stop(f"{what}: a round of output 0 is {trace[:7]}, no turn of {SEVEN_LEVELS}")


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def a_prog_frame_to_a_running_engine_changes_nothing(dut):
    """Engine 1 runs a loop of seven words at CLKDIV 1, an instruction on
    every clock, so a clock in which the memory gave it another word, or
    none, breaks the period of output 0. While it runs: PTR written to
    word 0 and eight PROG frames to engine 1 itself, which are ignored;
    then twelve PROG frames to engine 0, which is stopped and takes them.
    Output 0 keeps its period on every clock of all that. Stopped and
    started again from a CLR, engine 1 still runs the same loop, so no
    ignored word was written; and engine 0 runs what it was given."""
    host = await reset(dut)
    await host.load(asm.assemble(SEVEN), 1, CLKDIV=1)
    await host.cfg("CTRL", RUN | CLR, 1)

    async def watched(what, frames):
        trace = []
        watch = cocotb.start_soon(sample(dut, 0, 430 * len(frames) + 30, trace))    # a frame is 400 clocks
        for frame in frames:
            await host.xfer(*frame)
        await watch
        steady(trace, what)

    other = asm.assemble("SETP PIN 0, 1").words[0]
    await watched("PTR and eight PROG frames to the running engine",
                  [(isa.CMD_CFG, 1, isa.CFG["PTR"], 0)] + [(isa.CMD_PROG, 1, 0, other)] * 8)
    theirs = asm.assemble("SETP PIN 3, 1\n" + "NOP\n" * 9 + "SETP PIN 4, 1\nhalt: JMP halt").words
    await watched("PTR and twelve PROG frames to a stopped engine beside it",
                  [(isa.CMD_CFG, 0, isa.CFG["PTR"], 0)] + [(isa.CMD_PROG, 0, 0, w) for w in theirs])
    st = await host.status(1)
    if st != isa.ST_RUNNING | isa.ST_TX_EMPTY:
        stop(f"engine 1 after the frames: status {st:#04x}")
    await host.cfg("CTRL", 0, 1)
    await host.cfg("CTRL", RUN | CLR, 1)
    await watched("started again from a CLR", [(isa.CMD_STATUS, 1)])
    await host.cfg("CLKDIV", 1, 0)
    await host.cfg("CTRL", RUN | CLR, 0)
    await ClockCycles(dut.clk, 20)
    got = pads(dut, "engine 0 runs what it was given")
    if got[0] & 0b11000 != 0b11000:
        stop(f"engine 0 raises outputs 3 and 4 with the words loaded beside a running engine: outputs {got[0]:#04x}")


# ---- 7. CRC of 32 bits: POLYH, host command 6

POLY_BACK = """
      CRC  ONES         ; POLY is 1 and POLYH 0 here, so the register is 1
      PULL              ; the host writes the polynomial under test, then pushes a 0
      CRC  OSR          ; bit 0 of the register is 1 and the bit taken is 0: the register becomes the polynomial
      MOV  ISR, CRCL
      PUSH
      MOV  ISR, CRCH
      PUSH
      CRC  SWAP
      MOV  ISR, CRCL
      PUSH
      MOV  ISR, CRCH
      PUSH
done: JMP  done
"""


async def pop_crc32(host, eng):
    """The four bytes a program pushed, CRCL, CRCH and after a SWAP the same again, as one number."""
    got = [await host.pop(eng) for _ in range(4)]
    if None in got:
        stop(f"engine {eng} pushed {got}")
    return int.from_bytes(bytes(got), "little")


def ones_step(old, new):
    """The register after CRC ONES with the polynomial `old` and one step that takes a 0 with the polynomial
    `new`: worked out here. The program loads its ones right after the CLR, before the host's next write."""
    ones = (1 << old.bit_length()) - 1
    return (ones >> 1) ^ (new if ones & 1 else 0)


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def poly_is_32_bits_for_each_engine(dut):
    """The polynomial read back through the CRC register, as test.py does
    for 16 bits: with the register at 1, one step with a 0 bit leaves the
    polynomial itself there, all 32 bits, popped as four bytes. Every engine
    has its own value, with every bit both ways across the four. Then, one
    after the other: CLR keeps POLY and POLYH; a write to registers 1 to 7 of
    the second bank changes nothing; a write to POLYH leaves POLY alone; a
    write to POLY clears POLYH; a reset clears both."""
    host = await reset(dut)
    prog = asm.assemble(POLY_BACK)
    values = (0xFFFFFFFF, 0x5A3CC3A5, 0xA5C33C5A, 0x80000001)

    async def run_all(what, want, before=None):
        for eng in range(4):
            await host.cfg("CTRL", RUN | CLR, eng)
        if before:
            await before()
        for eng in range(4):
            assert await host.push(0, eng)
        got = [await pop_crc32(host, eng) for eng in range(4)]
        if got != list(want):
            stop(f"{what}: the registers read {[hex(v) for v in got]}, not {[hex(v) for v in want]}")

    for eng in range(4):
        await host.load(prog, eng, SHIFT=isa.SHIFT_OUT_RIGHT, POLY=1)

    async def write_all():                                  # all four are written before any is used
        for eng in range(4):
            await host.cfg("POLY", values[eng] & 0xFFFF, eng)
        for eng in range(4):
            await host.cfg("POLYH", values[eng] >> 16, eng)
    await run_all("POLY, then POLYH, written under the waiting program", values, write_all)
    kept = [ones_step(v, v) for v in values]
    await run_all("after a CLR: ONES to the top bit of the 32 that CLR kept, and one step", kept)

    async def others():
        for eng in range(4):
            for reg in range(1, 8):
                await host.xfer(isa.CMD_CFG2, eng, reg, 0xFFFF ^ (values[eng] >> 16))
    await run_all("after writes to registers 1 to 7 of the second bank", kept, others)

    async def high_only():
        for eng in range(4):
            await host.cfg("POLYH", values[3 - eng] >> 16, eng)
    mixed = [values[3 - eng] & 0xFFFF0000 | values[eng] & 0xFFFF for eng in range(4)]
    await run_all("after a write to POLYH alone: POLY is as it was", [ones_step(v, m) for v, m in zip(values, mixed)],
                  high_only)

    async def low_only():
        for eng in range(4):
            await host.cfg("POLY", values[eng] & 0xFFFF, eng)
    await run_all("after a write to POLY: POLYH is 0", [ones_step(m, v & 0xFFFF) for v, m in zip(values, mixed)],
                  low_only)

    for eng in range(4):
        await host.cfg("POLYH", 0x8000, eng)
        await host.cfg("CTRL", 0, eng)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    for eng in range(4):
        await host.cfg("SHIFT", isa.SHIFT_OUT_RIGHT, eng)
    await run_all("after a reset: no polynomial, ONES loads nothing", [0, 0, 0, 0])


CRC32_BYTES = """
      CRC  ONES
      SET  Y, {last}
byte: PULL
      SET  X, 7
bit:  CRC  OSR
      OUT  PIN 8, 1
      JMP  X--, bit
      JMP  Y--, byte
      MOV  ISR, CRCL
      PUSH
      MOV  ISR, CRCH
      PUSH
      CRC  SWAP
      MOV  ISR, CRCL
      PUSH
      MOV  ISR, CRCH
      PUSH
done: JMP  done
"""


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def the_chip_computes_and_checks_ethernets_crc(dut):
    """Engine 0 takes "123456789" from the host and leaves the inverse of
    0xCBF43926 in its register: Ethernet's CRC, which zlib works out as
    well. Engine 2, with the same polynomial through its own POLY and POLYH,
    takes the message and the four bytes of the check sequence after it and
    is left with 0xDEBB20E3, as every good frame leaves it. Engine 1 has
    POLY alone, the same low half: its register stays below 16 bits and
    holds the 16-bit CRC that the same bits give."""
    message = b"123456789"
    host = await reset(dut)
    fcs = zlib.crc32(message)
    assert fcs == 0xCBF43926
    jobs = ((0, message, {"POLY": 0x8320, "POLYH": 0xEDB8}, fcs ^ 0xFFFFFFFF, "the CRC of the message"),
            (2, message + fcs.to_bytes(4, "little"), {"POLY": 0x8320, "POLYH": 0xEDB8}, 0xDEBB20E3,
             "the residue after message and check sequence"),
            (1, message, {"POLY": 0x8320}, None, "the 16-bit CRC with POLY alone"))
    for eng, data, cfg, _, _ in jobs:
        prog = asm.assemble(CRC32_BYTES.format(last=len(data) - 1))
        await host.load(prog, eng, SHIFT=isa.SHIFT_OUT_RIGHT, CLKDIV=1, **cfg)
        await host.cfg("CTRL", RUN | CLR, eng)
    for eng, data, _, _, _ in jobs:
        for b in data:
            assert await host.push(b, eng)
    crc16 = 0xFFFF                                          # by hand: start ones, least significant bit first
    for b in message:
        for k in range(8):
            crc16 = (crc16 >> 1) ^ (0x8320 if (crc16 ^ b >> k) & 1 else 0)
    for eng, data, _, want, what in jobs:
        got = await pop_crc32(host, eng)
        want = crc16 if want is None else want
        if got != want:
            stop(f"engine {eng}, {what}: the register read {got:#010x}, not {want:#010x}")


# ---- 8. which bits of START are LAST

@cocotb.test(timeout_time=2, timeout_unit="ms")
async def last_is_bits_15_to_8_of_start_and_only_0_means_63(dut):
    """docs/isa-v1.md, "The last word": bits 15:8 of START are LAST, and
    written as 0 they mean 63. Three values at the edges of that field.
    START 200 with LAST 0, where bit 7 is 1 and is no part of LAST: word 0
    follows word 63. LAST 1: word 0 follows word 1. LAST 128, bit 15 alone:
    word 64 follows word 63. Each word that has to run raises an output of
    its own, and so does the one that must not, output 2."""
    first, second, never = "SETP PIN 0, 1", "SETP PIN 1, 1", "SETP PIN 2, 1"
    for start, words, what in ((0x00C8, {200: "JMPF 62", 62: "NOP", 63: first, 0: second, 1: "JMPF 1", 64: never}, "START 200, LAST 0"),
                               (0x0100, {0: first, 1: second, 2: never}, "START 0, LAST 1"),
                               (0x803F, {63: first, 64: second, 65: "JMPF 65", 0: never}, "START 63, LAST 128")):
        host = await reset(dut)
        for addr, word in words.items():
            await write_at(host, 0, addr, word)
        await host.cfg("CLKDIV", 1)
        await host.cfg("START", start)
        await host.cfg("CTRL", RUN | CLR)
        await ClockCycles(dut.clk, 12)
        got = pads(dut, what)
        if got != (0b011, 0, 0):
            stop(f"{what}: outputs {got[0]:#04x}, not 0x03")
