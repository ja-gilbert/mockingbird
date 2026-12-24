"""Reach: every bit of CLKDIV, every pin and every link source, on the chip.

Three places where one changed line in src/project.v passed every suite until
2026-12-23. A run of single-line faults found them; the RTL itself had no
fault. No test needed a CLKDIV above 2,047, a fault that kept pin 11, 13, 14
or 15 from ever becoming an output passed the default list, and two links
only ever shared source 0. Written by Claude; see docs/ai-use.md.

Every test reads pins and host replies only, so the gate-level job runs it
too. The expected values are worked out from docs/isa-v0.md and
docs/isa-v1.md in the comments beside them: nothing is taken from a run, and
the model is not used. Each timeout is about three times the passing time.

Run from test/:   make COCOTB_TEST_MODULES=test_reach_chip
"""
import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import ECHO, SCK_HALF, reset      # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import asm, isa

RUN_CLR = isa.CTRL_RUN | isa.CTRL_CLR


class Pins:
    """What the pads show on every clock, read at the falling edge like
    test.sample(): uio_oe << 16 | uio_out << 8 | uo_out[6:0]. Output 7 is the
    host port's MISO and is left out. Only the changes are kept, in `changes`
    as (clock, word); `n` is the number of clocks read so far and `word` the
    last one read. The entry read j clocks after `n` shows what the clock edge
    j edges after the caller's last one registered."""

    def __init__(self, dut):
        self.dut, self.n, self.word, self.changes = dut, 0, 0, []       # every pin and direction is 0 after reset
        cocotb.start_soon(self._run())

    async def _run(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.clk)
            oe, uio, uo = dut.uio_oe.value, dut.uio_out.value, dut.uo_out.value
            try:
                word = int(oe) << 16 | int(uio) << 8 | int(uo) & 0x7F
            except ValueError:      # an x or a z
                raise AssertionError(f"at clock {self.n} the pads read uio_oe {oe}, uio_out {uio}, uo_out {uo}: "
                                     "after reset every pin and direction is 0 or 1") from None
            if word != self.word:
                self.changes.append((self.n, word))
                self.word = word
            self.n += 1


def show(word):
    """A recorder word in words, for a failure message."""
    return f"directions {word >> 16:02x}, uio {word >> 8 & 0xFF:02x}, outputs 6..0 {word & 0x7F:02x}"


def fail(msg):
    raise AssertionError(msg)       # raised, not asserted: cocotb logs the message of an assert three times


async def start(host, pins, eng, ctrl=RUN_CLR):
    """Write CTRL to one engine. -> the recorder clock the frame returned at, which is tick_clock()'s `at`."""
    await host.cfg("CTRL", ctrl, eng=eng)
    return pins.n


def tick_clock(at, div, k=1):
    """Recorder clock that first shows what tick k did (the first tick is k = 1),
    for an engine at CLKDIV div whose CTRL = RUN | CLR frame returned at recorder
    clock `at`. Only for ticks after that return: div of 19 or more.

    docs/isa-v1.md lines 110 and 111: edge 0 of an SCK rising edge is the first
    rising clock edge that samples SCK high. SpiHost.xfer raises SCK just after
    a clock edge, so edge 0 is the next one, and it returns 3 * SCK_HALF edges
    after raising SCK (SCK high, SCK low, CS high), which is edge
    3 * SCK_HALF - 1. Line 140: after RUN | CLR the first tick is the clock
    that ends at edge 4 + CLKDIV. docs/isa-v0.md lines 35 to 37: then one tick
    every CLKDIV clocks. Lines 54 to 57: the pad shows a pin write from the
    edge that completes the instruction. So tick k shows
    (4 + k * CLKDIV) - (3 * SCK_HALF - 1) clocks after `at`."""
    return at + 5 - 3 * SCK_HALF + k * div


def changes_of(pins, bit, at, end):
    """One bit of the recorder's word. -> (its level just before clock `at`, [(clock, level)] of its changes from `at` to `end`)."""
    before, level, out = 0, 0, []
    for n, word in pins.changes:
        if n >= end:
            break
        b = word >> bit & 1
        if n < at:
            before = b
        elif b != level:
            out.append((n, b))
        level = b
    return before, out


# ---- CLKDIV

TOGGLE = """
.pin  P {pin}
loop: SETP PIN P, 1
      SETP PIN P, 0
      JMP  loop
"""
# The divider compares its count with CLKDIV - 1 (docs/isa-v0.md line 36), so a
# value tests bit b of the register, the count and the comparison when
# CLKDIV - 1 has bit b set: 0x8000 would not, because 0x7FFF fits in 15 bits.
# Each value here is one bit plus one, so a count that loses the bit never gets
# there and a comparison that loses it matches at once.
DIVS = (0x1001, 0x2001, 0x4001, 0x8001)     # engines 0 to 3, side by side: bits 12 to 15
BIT11 = 0x0801                              # engine 0 again afterwards
MARGIN = 16                                 # clocks watched after the last change, in which nothing may move


def toggles(level, at, div, end):
    """[(clock, level)] of every change TOGGLE makes to its pin before clock `end`, from `level`:
    ticks 1, 4, 7 ... set the pin, ticks 2, 5, 8 ... clear it, and every third tick is the JMP."""
    out, k = [], 1
    while tick_clock(at, div, k) < end:
        new = (1, 0, level)[(k - 1) % 3]
        if new != level:
            out.append((tick_clock(at, div, k), new))
            level = new
        k += 1
    return out


def check_ticks(pins, eng, div, at, end):
    """Output `eng` moved on exactly the clocks the ticks of CLKDIV div give, from the frame's return at `at` to `end`. -> changes checked."""
    level, got = changes_of(pins, eng, at, end)
    want = toggles(level, at, div, end)
    if got != want:
        def rel(evs):
            return [(n - at, lvl) for n, lvl in evs[:6]]
        fail(f"engine {eng} at CLKDIV {div:#06x}: output {eng} changed {len(got)} times, first at (clock, level) {rel(got)}, "
             f"counted from the return of its CTRL = RUN | CLR frame. The ticks give {len(want)} changes, at {rel(want)}: "
             f"the first tick at edge 4 + CLKDIV (docs/isa-v1.md line 140), then one every CLKDIV clocks (docs/isa-v0.md line 36)")
    return len(want)


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def clkdiv_counts_with_all_sixteen_bits(dut):
    """CLKDIV is 16 bits wide (docs/isa-v0.md line 120) and a tick comes when
    the count reaches CLKDIV - 1 (lines 35 to 37). The four engines run a
    three-word program that moves one output on two ticks out of three, at
    0x1001, 0x2001, 0x4001 and 0x8001, and engine 0 then runs it again at
    0x0801 by the stop, write, CLR recipe of docs/isa-v1.md lines 38 to 43.
    Every change of the four outputs is on the clock that the first tick at
    edge 4 + CLKDIV (docs/isa-v1.md line 140) and one tick every CLKDIV clocks
    give, and on no other clock: not one earlier and not one later. The
    engines are started slowest last, so that 0x4001 shows two ticks, 0x2001
    four and 0x1001 eight before 0x8001 shows its first."""
    host = await reset(dut)
    pins = Pins(dut)
    for eng, div in enumerate(DIVS):
        await host.load(asm.assemble(TOGGLE.format(pin=eng)), eng=eng, CLKDIV=div)
    at = [await start(host, pins, eng) for eng in range(4)]
    end = tick_clock(at[3], DIVS[3]) + MARGIN
    await ClockCycles(dut.clk, end - pins.n + 1)
    checked = sum(check_ticks(pins, eng, div, at[eng], end) for eng, div in enumerate(DIVS))

    await host.cfg("CTRL", 0, eng=0)                # stopped: the count is held at zero and the pin keeps its level
    await host.cfg("CLKDIV", BIT11, eng=0)
    again = await start(host, pins, 0)
    end = tick_clock(again, BIT11, 2) + MARGIN       # two ticks: one of them moves the pin whatever its level was
    await ClockCycles(dut.clk, end - pins.n + 1)
    checked += check_ticks(pins, 0, BIT11, again, end)
    dut._log.info(f"CLKDIV {', '.join(f'{d:#06x}' for d in (*DIVS, BIT11))}: {checked} output changes, each on its clock")


# ---- pins

WALK = """
.pin  U 8
.pin  O 0
.cfg  CLKDIV 1
      SET  X, 1
      MOV  ISR, X       ; the bit that walks: 0x01, 0x02 ... 0x80
loop: MOV  OSR, ISR
      OUT  DIR U, 8     ; the directions of pins 8..15 take the bit
      OUT  DIR U, 8     ; eight bits left OSR, so this writes eight zeros
      MOV  OSR, ISR
      OUT  PIN U, 8     ; the levels of pins 8..15
      OUT  PIN U, 8
      MOV  OSR, ISR
      OUT  PIN O, 7     ; outputs 0..6, MSB first: they take OSR[7:1]
      MOV  OSR, NULL
      OUT  PIN O, 7
      IN   NULL, 1      ; ISR <<= 1
      MOV  X, ISR
      JMP  X--, loop    ; until the bit has left ISR
halt: JMP  halt
"""
WALK_CLOCKS = 8 * 13 + 2    # eight passes of thirteen words and the two words before them, a tick a clock; the test
                            # waits this long from the frame's return, 18 clocks more than the walk still needs then


def walk_states():
    """Every state of the pads that WALK makes, in order, as recorder words.

    SHIFT is 0 after reset, so OUT is MSB first (docs/isa-v0.md line 109): data
    = OSR[7:8-n], then OSR <<= n, and bit k of data goes to pin idx + k (line
    112). With n = 8 the data is OSR itself, pin 8 + k takes bit k, and OSR is
    0 afterwards, so the second OUT of each pair writes zeros. With n = 7 the
    data is OSR[7:1], so output k takes bit k + 1: the walking bit 0x01 moves
    no output and 0x02 to 0x80 raise outputs 0 to 6. Output 7 is the host
    port's MISO and directions 0 to 7 do not exist (lines 23 to 27), so the
    program writes neither."""
    states = []
    for k in range(8):
        bit = 1 << k
        states += [bit << 16, 0, bit << 8, 0]       # direction 8 + k alone, all low, level of pin 8 + k alone, all low
        if bit >> 1:
            states += [bit >> 1, 0]                 # output k - 1 alone, all low
    return states


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def every_pin_can_be_driven_alone(dut):
    """Each of the 23 bits an engine can write is high once with the other 22
    low: the direction of pins 8 to 15, the level of pins 8 to 15 and the level
    of outputs 0 to 6 (docs/isa-v0.md lines 21 to 31, and line 82 for OUT).
    Output 7 is the host port's MISO and pins 0 to 7 have no direction, so
    those are not written. The pads go through exactly the states of
    walk_states(), in that order and with no other state between them, from
    the lowest engine and again from the highest."""
    want = walk_states()
    alone = {w for w in want if w}
    if alone != {1 << b for b in (*range(7), *range(8, 24))} or len(want) != 2 * len(alone):
        fail("walk_states() does not list each of the 23 bits once, alone: the test's own table is wrong")
    host = await reset(dut)
    pins = Pins(dut)
    walk = asm.assemble(WALK)
    for eng in (0, 3):
        await host.load(walk, eng=eng)
        first = len(pins.changes)
        await start(host, pins, eng)
        await ClockCycles(dut.clk, WALK_CLOCKS)
        got = pins.changes[first:]
        for i in range(max(len(got), len(want))):
            n, word = got[i] if i < len(got) else (pins.n, None)
            if i >= len(want) or word != want[i]:
                came = "nothing more came" if word is None else f"the pads showed {show(word)} at clock {n}"
                fail(f"engine {eng}, walking one bit through every direction, uio level and output: as change {i + 1} "
                     f"of {len(want)} {came}. The program makes "
                     f"{show(want[i]) if i < len(want) else 'no further change'} there: one bit high alone, then all "
                     f"low (docs/isa-v0.md lines 82 and 108 to 112)")
    dut._log.info(f"engines 0 and 3 each drove {len(alone)} pin and direction bits high alone")


# ---- links

@cocotb.test(timeout_time=2, timeout_unit="ms")
async def links_take_every_engine_as_a_source(dut):
    """docs/isa-v1.md lines 63 to 67: when two enabled links name the same
    source, only the higher-numbered destination is served and no byte is
    copied to both. Held here for sources 1, 2 and 3; test.py holds it for
    source 0. Lines 52 to 62: links with different sources each carry their
    own bytes. Held for three links at once, twice, so that every engine is a
    source and a destination, a source's number is above its destination's
    and below it, and both pairs of sources that differ in one bit of their
    number (0 and 1, 0 and 2, 1 and 3, 2 and 3) are linked at the same time.
    All four engines run the echo program, so a byte pushed into the first
    engine of a chain has crossed every link when it is popped from the last."""
    host = await reset(dut)
    echo = asm.assemble(ECHO)
    for eng in range(4):
        await host.load(echo, eng=eng, CLKDIV=1)
    for eng in range(4):
        await host.cfg("CTRL", RUN_CLR, eng=eng)
    written = [0] * 4                               # LINK of each engine: 0 after reset
    byte = iter(range(0x31, 0x100))

    async def link(want):
        """Make `want`, {destination: source}, the enabled links; only the registers that change are written."""
        for eng in range(4):
            v = isa.LINK_EN | want[eng] if eng in want else 0
            if v != written[eng]:
                await host.cfg("LINK", v, eng=eng)
                written[eng] = v

    async def through(first, last):
        """Push two bytes into engine `first`. -> (the bytes, three pops from engine `last`)."""
        sent = [next(byte), next(byte)]
        for b in sent:
            if not await host.push(b, eng=first):
                fail(f"engine {first} refused byte {b:#04x} from the host with links {written}: its TX FIFO is not linked and not full")
        return sent, [await host.pop(last) for _ in range(len(sent) + 1)]

    for src, low, high in ((3, 1, 2), (2, 1, 3), (1, 0, 2)):
        await link({low: src, high: src})
        sent, got = await through(src, high)
        stray = await host.pop(low)
        if got != sent + [None] or stray is not None:
            fail(f"engines {low} and {high} both link to source {src}: the host pushed {sent} into engine {src} and popped "
                 f"{got} from engine {high} and {stray} from engine {low}. Engine {high} alone is served, so it returns "
                 f"both bytes and then nothing, and engine {low} nothing (docs/isa-v1.md lines 63 to 67)")

    for chain in ((1, 3, 2, 0), (0, 2, 1, 3)):
        await link({dst: src for src, dst in zip(chain, chain[1:])})
        sent, got = await through(chain[0], chain[-1])
        if got != sent + [None]:
            fail(f"links from engine {' to '.join(map(str, chain))}, three at once with three different sources: the host "
                 f"pushed {sent} into engine {chain[0]} and popped {got} from engine {chain[-1]}. Every link carries its "
                 f"own bytes, so both arrive, once and in order (docs/isa-v1.md lines 52 to 62)")
    dut._log.info("shared sources 1, 2 and 3 served the higher engine only; two chains of three links carried their bytes")
