"""The chip with memory macros that do not work: docs/isa-v1.md, "Engine 0
without its macro". Written by Claude; see docs/ai-use.md.

test/dead_macro/dead_macro.v stands in the place of all five macros, the
four program memories and the frame memory. Each stores nothing: its output
is a new random word after every clock edge, or x in every clock once a
test sets give_x. Engines 1 to 3 are left stopped, as the spec tells the
host to leave an engine whose macro reads back wrong, and the frame memory
is left alone: no test here sends a MEM frame.

What each test leans on that is not the chip: the host gets its own bytes
back through a wire from MOSI to MISO, a decoder that knows nothing of the
chip reads the SPI frame off the pins, and the pins keep the model's timing
clock for clock. without_fallback_the_macros_of_this_build_are_dead shows
that the build is what it claims to be: without FALLBACK the same program
does not run, and a read-back does not return the words that were loaded.

What this does not show: with x, a simulator takes the else branch of an
`if` and a `case` item only on an exact match, so an RTL that used the
macro's word in a condition could pass the x test by that alone. The test
with random words has no such way out, which is why both are here. It is
RTL only: gates treat x differently. And a macro that fails electrically,
loads the supply or disturbs its neighbours is not a thing a simulation
shows.

Run from test/:   make UNIT=deadmem
"""
import cocotb
from cocotb.triggers import FallingEdge

from test import PROGS, reset, runs_after_idle      # test.py also puts the repo root on sys.path
from test_reach_chip import Pins, fail
from mockingbird import asm, isa, model, spi

SPEC = 'docs/isa-v1.md, "Engine 0 without its macro"'
DATA = (0xC3, 0x3C, 0x81)
N = 1100                                            # clocks watched after the start


async def spi_loopback(dut, host):
    """programs/spi_master.s on engine 0 with MOSI wired to MISO, three bytes. -> (bytes popped, uo_out per clock)"""
    prog = asm.assemble((PROGS / "spi_master.s").read_text())
    pin = prog.pins
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for b in (len(DATA) - 1, *DATA):                # count - 1, then the bytes
        await host.push(b)
    trace = []

    async def loopback():
        for _ in range(N):
            await FallingEdge(dut.clk)
            v = dut.uo_out.value
            if not v.is_resolvable:
                fail(f"uo_out is {v} while engine 0 runs from its copy. {SPEC}")
            trace.append(int(v))
            host.pin(pin["MISO"], (int(v) >> pin["MOSI"]) & 1)

    wire = cocotb.start_soon(loopback())
    await host.cfg("CTRL", isa.CTRL_RUN)
    await wire
    return [await host.pop() for _ in range(len(DATA) + 1)], trace, prog


def as_the_model(trace, prog, what):
    pin = prog.pins

    def line(name):
        return [(w >> pin[name]) & 1 for w in trace]
    frames = spi.decode(line("CS"), line("SCK"), line("MOSI"), line("MOSI"))
    if frames != [(list(DATA),) * 2]:
        fail(f"{what}: the SPI decoder read {frames} off the pins, expected one frame of {list(DATA)}. {SPEC}")
    chip = model.Chip()
    chip.load(prog)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in (len(DATA) - 1, *DATA):
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    for _ in range(N):
        chip.set_input(pin["MISO"], (chip.pins.out >> pin["MOSI"]) & 1)
        chip.clock()
    mask = sum(1 << pin[name] for name in ("CS", "SCK", "MOSI"))
    idle = 1 << pin["CS"]
    rtl = runs_after_idle([w & mask for w in trace], idle)
    ref = runs_after_idle([o & mask for o, _ in chip.trace], idle)
    if rtl != ref or len(rtl) < 40:
        fail(f"{what}: CS, SCK and MOSI do not keep the model's timing ({len(rtl)} runs on the chip, {len(ref)} in the "
             f"model, the first difference at run {next((i for i, (a, b) in enumerate(zip(rtl, ref)) if a != b), '-')}). {SPEC}")


def macros(dut):
    return [dut.user_project.g[i].sram for i in range(4)] + [dut.user_project.fmem]


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def engine_0_runs_from_its_copy_beside_macros_that_give_random_words(dut):
    """FALLBACK = 1, programs/spi_master.s on engine 0, MOSI wired to MISO:
    the host gets its three bytes back, a decoder reads them off the pins,
    and CS, SCK and MOSI keep the model's timing clock for clock, while
    each macro puts out a new random word in every clock."""
    host = await reset(dut)
    Pins(dut)                                       # fails on an x or a z on any pad, at any clock
    await host.fallback(1)
    got, trace, prog = await spi_loopback(dut, host)
    if got != [*DATA, None]:
        fail(f"engine 0 in fallback beside dead macros: the host popped {got}, expected {[*DATA, None]}. {SPEC}")
    as_the_model(trace, prog, "engine 0 in fallback beside macros that give random words")
    for eng in range(4):
        ident, st, head = await host.xfer(isa.CMD_STATUS, eng)
        want = isa.ST_TX_EMPTY | (isa.ST_RUNNING | isa.ST_STALLED if eng == 0 else 0)
        if (ident, st, head) != (isa.HOST_ID, want, 0):
            fail(f"engine {eng} after the run: the STATUS frame returned {ident:#04x} {st:#04x} {head:#04x}, expected "
                 f"{isa.HOST_ID:#04x} {want:#04x} 0x00. {SPEC}")


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def engine_0_runs_from_its_copy_beside_macros_that_give_x(dut):
    """The same with x on every macro's output in every clock, from before
    the reset on: no pad and no reply bit is ever x, the bytes come back and
    the pins keep the model's timing."""
    for m in macros(dut):
        m.give_x.value = 1
    host = await reset(dut)
    Pins(dut)
    await host.fallback(1)
    got, trace, prog = await spi_loopback(dut, host)
    if got != [*DATA, None]:
        fail(f"engine 0 in fallback beside macros that give x: the host popped {got}, expected {[*DATA, None]}. {SPEC}")
    as_the_model(trace, prog, "engine 0 in fallback beside macros that give x")
    for m in macros(dut):
        m.give_x.value = 0


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def without_fallback_the_macros_of_this_build_are_dead(dut):
    """What the two tests above rest on. A read-back of eight loaded words
    does not return them, which is how a host finds a dead macro. And
    without FALLBACK the same program on engine 0 does not send the host's
    bytes back."""
    host = await reset(dut)
    Pins(dut)
    words = [0x1111 * k for k in range(1, 9)]
    await host.cfg("PTR", 0, 0)
    for w in words:
        await host.xfer(isa.CMD_PROG, 0, 0, w)
    got = await host.read_back(0, 0, 8)
    if got == words:
        fail("this build's macro returned the eight words that were loaded: it is not the dead macro of test/dead_macro")
    popped, _, _ = await spi_loopback(dut, host)
    if popped == [*DATA, None]:
        fail("without FALLBACK engine 0 sent the host's bytes back: this build's macros are not dead")


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def the_macros_delay_pin_is_high(dut):
    """IHP's model of the macro says that A_DLY has to be tied to 1. If it is
    not, the model writes an error into the log and calls $stop, and a
    simulator that nobody types into goes on, so no test that reads words
    notices. The pin sets the macro's own timing, which no
    simulation here has, so the test reads the pin."""
    await reset(dut)
    for _ in range(4):
        await FallingEdge(dut.clk)
        for i, m in enumerate(macros(dut)):
            if str(m.A_DLY.value) != "1":
                fail(f"A_DLY of engine {i}'s macro is {m.A_DLY.value}, and test/sram_model says it must be 1")
