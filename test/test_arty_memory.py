"""The memory of the board build, a file of fpga/ that stands in for the
chip's memory macros, and the way to kill it. Written by Claude; see
docs/ai-use.md. The memory is Jamie's, from docs/arty-memory-brief.md, and
every test names the requirement of that brief which it checks.

The chip, the wrapper and the PC are those of test_arty.py. New here is a
watch on each memory block (tb_arty_memory.v): it holds IHP's own model of
the block on the same pins and compares the two in every clock in which the
chip looks at the block's output.

  m1  the memory works: it gives what IHP's model gives
  m2  the kill, which is the push button btn[0]: what does not kill, what the
      button does, what it leaves

The kill works once in a simulation, as it does once on the board, so m2 comes
after m1 and its first test before the others. COCOTB_TEST_FILTER=m1_ picks a
group, and any one test runs alone.

While fpga/ has no module with the macro's name, the blocks are IHP's model
itself: m1 then shows that the bench and its programs are right, and m2 is
skipped.

What this does not show: that Vivado makes the same of the file. The read-back
on the board does (python -m mockingbird.board_memory --port NAME check).

Run from test/:   make UNIT=artymem
"""
import functools
import os
import random
from typing import NoReturn

import cocotb
from cocotb.triggers import FallingEdge, Timer

# test_arty.py looks for the wrapper under cocotb.top when it is imported. Here the board is one level down.
TOP = cocotb.top
cocotb.top = TOP.board
from test_arty import CHIP_NS, HAVE, RECOVER_MS, Bench, PmodHost, Watch, lv, now  # noqa: E402
cocotb.top = TOP
from mockingbird import asm, board_memory, isa  # noqa: E402    (test_arty.py put the repo root on sys.path)
from mockingbird.flash import READ_ID, Flash  # noqa: E402
from mockingbird.host import Host  # noqa: E402

BRIEF = "docs/arty-memory-brief.md"
OWN = os.environ.get("ARTY_OWN", "").split()
WRITTEN = HAVE and "RM_IHPSG13_1P_256x16_c2_bm_bist" in OWN
ENGINES = range(4)
BUTTON = HAVE and hasattr(TOP.board.dut, "btn")     # the wrapper has the push buttons
READS = 2000                # reads of a dead block at a word that was loaded
PRESS = 200                 # clocks that a button is held: short for a finger, long for two flip-flops
DEAD_WITHIN = 1000          # clocks from the button let go until the memory is dead
# For a wrapper that passes the button on as a host frame (the brief, "How the news gets to the memory"): C6DEAD, which
# is CFG2 of engine 0, register 6. The chip ignores that register. 0xDEAD has a reserved opcode: no program holds it.
WORD_REG, WORD = 6, 0xDEAD
STATE = {"killed": False}   # in this simulation
NAMES = {**{f"engine {e}": f"g[{e}].sram" for e in ENGINES}, "frame": "fmem"}


def fail(req, text) -> NoReturn:
    raise AssertionError(("requirement %s of %s: %s" % (req, BRIEF, text))[:700])


def watches():
    found = {f"engine {e}": TOP.engine[e].watch for e in ENGINES}
    if hasattr(TOP, "frame"):
        found["frame"] = TOP.frame
    return found


def count(watch, name):
    """A counter of a watch. Each is an integer in Verilog."""
    return int(getattr(watch, name).value)


async def clear(b):
    """Every watch counts from here."""
    for w in watches().values():
        w.clear.value = 1
    await FallingEdge(b.chip.clk)
    await FallingEdge(b.chip.clk)
    for w in watches().values():
        w.clear.value = 0
    await FallingEdge(b.chip.clk)


def as_ihp(req, what, least=None):
    """No watch has seen a wrong word. least: words that the block of each of these names must have been checked on."""
    for name, w in watches().items():
        if count(w, "faults"):
            fail(req, "%s. The block %s (%s) gave %d wrong words in %d reads. The first, at %d ns: address 0x%X held "
                 "%s, and A_DOUT was %s (bits, x: never given a value)."
                 % (what, NAMES[name], name, count(w, "faults"), count(w, "reads"), int(w.bad_time.value),
                    int(w.bad_at.value), w.bad_want.value, w.bad_got.value))
    for name, n in (least or {}).items():
        got = count(watches()[name], "checked")
        assert got >= n, "the bench, not the memory: %s was checked on %d words, and %d were planned" % (name, got, n)


def memory(ms, kill=False):
    """A test of this file, as arty() in test_arty.py makes one of that file. Those of the kill are skipped
    while the memory is not written. In the others every read of every block is judged."""
    def deco(fn):
        @functools.wraps(fn)
        async def run(top):
            b = Bench(top.board, fn.__name__)
            b.watch = Watch(b.tb, b.chip, pins=False)       # the pins are test_arty.py's business
            try:
                if not kill and STATE["killed"]:
                    raise AssertionError("the bench: this test ran after the kill, and the memory is dead")
                await b.start()
                await clear(b)
                await fn(b)
                if not kill:
                    as_ihp(1, "Every read gives the word that was last written there")
                await b.finish()
            except AssertionError:
                bad = b.watch.verdict()
                if bad:
                    raise AssertionError(bad) from None
                raise
        return cocotb.test(skip=not (WRITTEN if kill else HAVE), timeout_time=ms + RECOVER_MS, timeout_unit="ms")(run)
    return deco


class FastHost(PmodHost):
    """The host on Pmod JB at the shortest times that the host port allows: a frame takes 208 clocks, where the bridge
    takes 1,500 for the bytes of one."""
    HALF_NS = 4 * CHIP_NS


async def fast_host(b):
    await b.switch(3)
    host = Host(FastHost(b))
    await b.run(host.reset)
    return host


# ---- m1: the memory works

def long_program(rng):
    """256 random words that run one after the other: NOPs of the reserved opcodes and SETs, any delay, any low bits."""
    words = []
    while len(words) < isa.DEPTH:
        w = rng.choice((0x7, 0xB, 0xC, 0xD, 0xE, 0xF)) << 12 | rng.getrandbits(12)
        if w not in words and w != WORD:
            words.append(w)
    return words


@memory(16)
async def m1_every_word_of_every_engine_is_executed_as_it_was_loaded(b):
    """Each engine gets 256 random words, LAST 255 and CLKDIV 1, and runs while the next one is loaded: reads in every
    clock, writes to one block beside reads of the others, all 1,024 words."""
    host, rng = await fast_host(b), random.Random(16)
    mem = [long_program(rng) for _ in ENGINES]

    def load(eng):
        host.cfg("PTR", 0, eng)
        for w in mem[eng]:
            host.xfer(isa.CMD_PROG, eng, 0, w)
        host.cfg("CLKDIV", 1, eng)
        host.cfg("START", isa.start_value(0, isa.DEPTH - 1), eng)
        host.start(eng)

    for eng in ENGINES:
        await b.run(load, eng)
    await Timer(3 * 8 * isa.DEPTH * CHIP_NS, "ns")      # three rounds of the last engine, were every delay 7
    as_ihp(1, "Each of 1,024 random words is executed as it was loaded", {f"engine {e}": 3 * isa.DEPTH for e in ENGINES})

    def peek(eng, at):
        host.cfg("PTR", at, eng)
        host.xfer(isa.CMD_PEEK, eng)
        r = host.xfer(isa.CMD_PEEK, eng)
        return r[1] << 8 | r[2]

    for eng in ENGINES:
        await b.run(host.stop, eng)
        for at in (0, 255, 1 << eng, 1 << (eng + 4)):
            got = await b.run(peek, eng, at)
            if got != mem[eng][at]:
                fail(1, "a read-back gives the word that was loaded. Engine %d, word %d: loaded %04X, PEEK gave %04X."
                     % (eng, at, mem[eng][at], got))


@memory(8)
async def m1_a_second_load_replaces_the_first_word_for_word(b):
    """One word of eight is loaded again. That one changes, and no other word of its engine or of the next one."""
    host, rng = await fast_host(b), random.Random(61)
    for eng in (1, 2):
        mem = [rng.getrandbits(16) & 0xBFFF for _ in range(8)]      # bit 14 is 0, so none is WORD
        new = mem[5] ^ 0x8421

        def session():
            host.cfg("PTR", 0, eng)
            for w in mem:
                host.xfer(isa.CMD_PROG, eng, 0, w)
            host.cfg("PTR", 5, eng)
            host.xfer(isa.CMD_PROG, eng, 0, new)
            host.cfg("PTR", 0, eng)
            return [r[1] << 8 | r[2] for r in [host.xfer(isa.CMD_PEEK, eng) for _ in range(9)][1:]]

        got, want = await b.run(session), mem[:5] + [new] + mem[6:]
        if got != want:
            fail(1, "engine %d got eight words, and word 5 once more: %s. The read-back gave %s."
                 % (eng, " ".join("%04X" % w for w in want), " ".join("%04X" % w for w in got)))


@memory(8)
async def m1_the_check_of_the_pc_passes_over_the_bridge(b):
    """The step a user runs first on the board, with four words an engine in the place of 256."""
    ok, _, verdict = await b.run(board_memory.check, Host(b.button_link), 4)
    if not ok:
        fail(1, "python -m mockingbird.board_memory check says: %s." % verdict)


def blinks(line, div):
    """programs/pwm.s at level 128, by its header: periods of 267 ticks, high for 131 of them."""
    period = line[:267 * div]
    rises = sum(a < b for a, b in zip(period, period[1:] + period[:1]))     # more: a shorter period
    return steady(line, 267 * div) and period.count("1") == 131 * div and rises == 1


@memory(8)
async def m1_four_leds_blink(b):
    """The first half of the PC's scene with the four LEDs, at CLKDIV 1 to 4 in the place of 30,000 and more."""
    from mockingbird import leds
    ok, _, verdict = await b.run(leds.blink, Host(b.button_link), (1, 2, 3, 4))
    lines = await outputs(b, 2200)
    wrong = [eng for eng in ENGINES if not blinks(lines[eng], eng + 1)]
    if not ok or wrong:
        fail(1, "python -m mockingbird.leds blink makes a square wave on each of jd[3:0]. Wrong: %s. It says: %s." % (wrong, verdict))


if hasattr(TOP, "frame"):
    @memory(8)
    async def m1_the_frame_memory_keeps_each_half_of_a_word(b):
        """Two bytes at the ends of the 8,192 and at each power of two, each written alone with the other half of its
        word masked, then one half written over. What a GET returns is the chip's business: the watch judges each read."""
        host, rng = await fast_host(b), random.Random(4096)
        mem, put, get, wp, rp = 7, 0, 1, 2, 3               # host command 7, and its registers: docs/isa-v1.md, "Frame memory"
        at = [0] + [2 << k for k in range(12)] + [8190]
        want = {}

        def pointers(w, r):
            host.xfer(mem, 0, rp, 0x8000 | r)
            host.xfer(mem, 0, wp, 0x8000 | w % 8192)

        def session():
            for a in at:
                pointers(a, a)
                for i in (0, 1):
                    want[a + i] = rng.getrandbits(8)
                    host.xfer(mem, 0, put, want[a + i])
            for a in (0, 8191):
                pointers(a, a)
                want[a] ^= 0xFF
                host.xfer(mem, 0, put, want[a])
            got = {}
            for a in at:
                pointers(a + 2, a)
                for i in (0, 1):
                    host.xfer(isa.CMD_STATUS, 0)
                    got[a + i] = host.xfer(mem, 0, get)[2]
            return got

        got = await b.run(session)
        as_ihp(4, "Every read of the frame memory gives both bytes as they were last written", {"frame": 2 * len(at)})
        if got != want:
            a = next(a for a in want if got[a] != want[a])
            fail(4, "byte %d was written as %02X, and a GET gave %02X." % (a, want[a], got[a]))


# ---- m2: the kill

def wave(eng):
    """Three words on output eng, high for 3 + eng clocks and low for 5: a period of its own for every engine."""
    return asm.assemble(f"a: SETP PIN {eng}, 1 [{2 + eng}]\nSETP PIN {eng}, 0 [3]\nJMP a")


def period(eng):
    return 8 + eng


async def outputs(b, clocks):
    """jd[3:0] in every clock, one list for each output."""
    lines = [[] for _ in ENGINES]
    for _ in range(clocks):
        await FallingEdge(b.chip.clk)
        for eng in ENGINES:
            lines[eng].append(lv(b.tb.jd, eng))
    return lines


def steady(line, n):
    """Whether a line repeats itself every n clocks, and moves."""
    return len(set(line)) == 2 and all(x == y for x, y in zip(line, line[n:]))


async def four_waves(b, host):
    def session():
        for eng in ENGINES:
            host.load(wave(eng), eng, CLKDIV=1)
            host.start(eng)
    await b.run(session)


async def press(b, buttons):
    """Holds these of btn[3:0] for a moment that has nothing to do with the chip's clock, and waits."""
    if not BUTTON:
        fail(2, "arty_top has the port input wire [3:0] btn, and btn[0] kills. This arty_top has no such port")
    await b.off_edge()
    b.tb.btn.value = buttons
    await Timer(PRESS * CHIP_NS, "ns")
    b.tb.btn.value = 0
    await Timer(DEAD_WITHIN * CHIP_NS, "ns")


async def dead(b):
    """The kill. Done again when a test before this one did it: that changes nothing."""
    STATE["killed"] = True
    await press(b, 1)


def near_misses():
    """Frames of the PC that change nothing in four running engines: WORD with one bit wrong, in its register; and WORD
    in the middle of a frame, and across two. The chip shifts a frame through the register whose lower half is the
    macros' A_DIN, so there WORD stands on A_DIN for one bit of SCK."""
    frames = [isa.host_frame(isa.CMD_CFG2, 0, WORD_REG, WORD ^ 1 << i) for i in range(16)]
    frames += [isa.host_frame(isa.CMD_CFG2, 0, WORD_REG, d) for d in (0, 0xFFFF, 0xADDE, 0x2152)]
    harmless = {isa.CMD_STATUS, isa.CMD_PROG, isa.CMD_PUSH, isa.CMD_PEEK}       # PROG and PEEK: the engines run
    for k in range(1, 9):
        for head in range(1 << 8 - k):
            word = head << 16 + k | WORD << k | (0x55 & (1 << k) - 1)
            if word >> 21 in harmless or word >> 21 == isa.CMD_CFG2 and word >> 16 & 7 in (3, 4, 5, 6):
                frames.append(word)
                break
        else:
            raise AssertionError("the bench: no harmless frame has WORD %d bits early" % k)
    frames += [isa.host_frame(isa.CMD_STATUS, 0, 0, 0x00DE), isa.host_frame(isa.CMD_PEEK, 1, 5, 0)]
    assert frames[-1] >> 16 == 0xAD and isa.host_frame(isa.CMD_CFG2, 0, WORD_REG, WORD) not in frames
    return frames


@memory(10, kill=True)
async def m2_only_btn_0_kills_and_it_does_while_four_engines_run(b):
    """The one test that sees the memory die, so it has both halves. Four engines make four waves. After the RESET
    button, a break, btn[3:1] and 30 frames the waves go on and every read is right. After btn[0] no wave goes on, and
    the reads are noise."""
    if STATE["killed"]:
        raise AssertionError("the bench: the kill came before this test, which has to see the memory alive")
    await b.run(Host(b.link).reset)
    host = Host(b.button_link)
    await four_waves(b, host)
    as_ihp(2, "The memory is alive from the start, and neither the RESET button nor a break kills it")
    await press(b, 0b1110)
    as_ihp(2, "Only btn[0] kills: btn[1], btn[2] and btn[3] were pressed")
    await b.frames(near_misses())
    await Timer(DEAD_WITHIN * CHIP_NS, "ns")
    as_ihp(2, "No frame of the PC kills: %d frames were sent" % len(near_misses()))
    lines = await outputs(b, 400)
    for eng in ENGINES:
        assert steady(lines[eng], period(eng)), "the bench: output %d is no wave of %d clocks" % (eng, period(eng))

    await dead(b)
    await clear(b)
    lines = await outputs(b, 4000)
    noise(2, 0)
    for eng in ENGINES:
        if steady(lines[eng], period(eng)):
            fail(2, "after the kill engine %d still runs its program: output %d kept its period of %d clocks."
                 % (eng, eng, period(eng)))

    await b.run(host.reset)                             # the engines stop, and every block is read at word 0: a wave's first
    await clear(b)
    await Timer(READS * CHIP_NS, "ns")
    noise(2, READS)


def noise(req, least):
    """Since the last clear() the four program memories were dead: wrong words, new ones all the time, never an x.
    A block is read in every clock that does not write, but only a word that was loaded can be compared. A running
    engine on noise soon leaves those, so then the number compared is chance and least is 0. A stopped one stays at its
    word. By chance a word is right once in 65,536 reads."""
    for eng in ENGINES:
        w = TOP.engine[eng].watch
        clocks, reads, faults = (count(w, n) for n in ("clocks", "checked", "faults"))
        assert count(w, "reads") > clocks * 9 // 10, "the bench: engine %d's block was not read" % eng
        assert reads >= least, "the bench: engine %d's block was compared on %d words, not %d" % (eng, reads, least)
        if reads - faults > 3:
            fail(req, "a dead memory has forgotten its words. After the kill engine %d's block still gave the "
                 "right one in %d of %d reads." % (eng, reads - faults, reads))
        if count(w, "unknown"):
            fail(req, "a dead memory gives a level on every bit. A_DOUT of engine %d had an x in %d of %d clocks: does "
                 "its noise start from a value, and does it stay dead when the button is let go?"
                 % (eng, count(w, "unknown"), clocks))
        if count(w, "news") < clocks * 9 // 10:
            fail(req, "a dead memory gives a new word in every clock. A_DOUT of engine %d changed in %d of %d clocks."
                 % (eng, count(w, "news"), clocks))


async def quality(b, req):
    """READS clocks of each block's output: each of the 16 bits is 1 in a quarter to three quarters of them, and more
    than half of the words are different. A counter, or two words in turn, is not noise: half of its bits stand still.
    The engines are stopped at a word that was loaded, and it never comes out."""
    await clear(b)
    seen = [[] for _ in ENGINES]
    blocks = [b.chip.g[e].sram.A_DOUT for e in ENGINES]
    for _ in range(READS):
        await FallingEdge(b.chip.clk)
        for eng in ENGINES:
            seen[eng].append(str(blocks[eng].value))
    for eng, words in enumerate(seen):
        for bit in range(16):
            ones = sum(w[15 - bit] == "1" for w in words)
            if not READS // 4 <= ones <= READS * 3 // 4:
                fail(req, "every bit of the noise is 1 about half of the time. Bit %d of engine %d's A_DOUT was 1 in %d "
                     "of %d clocks." % (bit, eng, ones, READS))
        if len(set(words)) <= READS // 2:
            fail(req, "the noise does not repeat itself soon. Engine %d's A_DOUT had %d different words in %d clocks."
                 % (eng, len(set(words)), READS))
    noise(req, READS)


@memory(6, kill=True)
async def m2_the_noise_has_every_bit_and_few_words_twice(b):
    """With one word loaded after the kill."""
    host = Host(b.button_link)
    await dead(b)
    await b.run(host.reset)
    for eng in ENGINES:
        await b.run(host.cfg, "PTR", 0, eng)
        await b.run(host.xfer, isa.CMD_PROG, eng, 0, 0xA53C ^ 0x1111 * eng)
    await quality(b, 3)


@memory(14, kill=True)
async def m2_neither_reset_nor_a_break_brings_it_back(b):
    """The PC's own step: it resets the chip, writes and reads back. Once with the button, once with a break. Words that
    read back wrong are not enough: a memory that gives only zeros after a break has no noise either."""
    await dead(b)
    for how, link in (("the RESET button", b.button_link), ("a break", b.link)):
        ok, _, verdict = await b.run(board_memory.dead, Host(link), 4)
        if not ok:
            fail(3, "a dead memory stays dead until the FPGA is configured again, and keeps nothing that is written to "
                 "it. After %s, %s." % (how, verdict))
        try:
            await quality(b, 3)
        except AssertionError as e:
            raise AssertionError("after %s: %s" % (how, e)) from None


@memory(10, kill=True)
async def m2_engine_0_reads_the_flash_from_its_own_copy(b):
    """The step a user runs on the board to show that engine 0 goes on: spi_master.s, FALLBACK = 1, the flash's ID."""
    host, tb = Host(b.button_link), b.tb
    await dead(b)
    ident = bytes.fromhex("20BA18")
    flash = Flash(ident)

    def spi():
        miso = flash.step(*(int(lv(s) == "1") for s in (tb.qspi_cs, tb.qspi_sck, tb.qspi_mosi)))
        b.put(qspi_miso=1 if miso is None else miso)

    await b.button()                                    # no engine runs: nothing random reaches the flash
    await b.switch(1)
    cocotb.start_soon(b.each_clock(spi))
    ok, data, verdict = await b.run(board_memory.flash, host, req=5)
    if not ok or data != ident:
        fail(5, "engine 0 goes on from its flip-flop copy while all four blocks are dead. The flash step says: %s."
             % verdict)
    if flash.commands != [READ_ID]:
        fail(5, "the flash was sent the commands %s, and the program sends 9F alone." % bytes(flash.commands).hex(" "))


@memory(8, kill=True)
async def m2_an_led_blinks_again_from_engine_0s_copy(b):
    """The second half of the PC's scene: four engines run on dead memories and move every pin, then the command stops
    them, sets FALLBACK and starts engine 0. It loads nothing. The words that engine 0 needs went into its copy when
    the LEDs were set up."""
    from mockingbird import leds
    host = Host(b.button_link)
    await dead(b)
    await b.run(leds.blink, host, (1, 2, 3, 4))
    await Timer(READS * CHIP_NS, "ns")
    lines = await outputs(b, 1100)
    if blinks(lines[0], 1):
        fail(2, "engine 0 blinks its LED from a memory that the button killed")
    ok, _, verdict = await b.run(leds.rescue, host)
    lines = await outputs(b, 1100)
    if not ok or not blinks(lines[0], 1):
        fail(5, "engine 0 blinks the LED on jd[0] again from its copy. python -m mockingbird.leds rescue says: %s." % verdict)
    if any(len(set(line)) != 1 for line in lines[1:]):
        fail(5, "engines 1 to 3 are stopped and no other LED moves")
