"""WAIT with a limit, on the chip through its pins: docs/isa-v1.md, "WAIT
with a limit". Written by Claude; see docs/ai-use.md.

Every test here uses the pins alone, so all of them run on the gate-level
netlist too.

What each test leans on that is not the model: a program raises an output
in the tick before its WAIT and lowers it in the tick after, so the clocks
that output is high are 2 ticks and the ticks the WAIT stalled. The test
counts them, and the byte the program pushes afterwards is X. Both are
compared with what the section says for the X the program loaded and the
clock at which the test moved the input: it stalls as many ticks as it
looked in vain, X at most, and X is that much less afterwards. An input
moved at a falling clock edge is seen by an instruction three rising edges
later (the two flip-flops of the synchronizer, docs/isa-v0.md).

Run from test/:   make COCOTB_TEST_MODULES=test_wait_limit_chip
"""
import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import SCK_HALF, reset                    # test.py also puts the repo root on sys.path
from mockingbird import asm, isa

RUN, CLR = isa.CTRL_RUN, isa.CTRL_CLR
SPEC = 'docs/isa-v1.md, "WAIT with a limit"'
SYNC = 3            # rising edges from an input moved at a falling edge to the first instruction that sees it
FRAME = 51 * SCK_HALF   # the clocks of one frame of test.py's host

TIMED = """
    {load}
    SETP PIN {out}, 1
    WAIT PIN {inp}, {pol}{limit}
    SETP PIN {out}, 0
    MOV ISR, X
    PUSH
done: JMP done
"""


def fail(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def timed(n, out, inp, pol=1, limit=True):
    return asm.assemble(TIMED.format(load="MOV X, ~NULL" if n == 255 else f"SET X, {n}", out=out, inp=inp, pol=pol,
                                     limit=", LIMIT" if limit else ""))


def set_input(host, dut, idx, level):
    """Inputs 0 to 7 are ui_in, 8 to 15 uio_in."""
    if idx < 8:
        host.pin(idx, level)
    else:
        dut.uio_in.value = int(dut.uio_in.value) & ~(1 << (idx - 8)) | level << (idx - 8)


async def watch(dut, host, clocks, moves=()):
    """uo_out at every falling edge for `clocks` clocks -> the list. moves:
    (out, after, inp, level): `after` clocks after output `out` was first
    seen high, input `inp` goes to `level`, at that falling edge."""
    seen, due = [], {}
    for clock in range(clocks):
        await FallingEdge(dut.clk)
        v = dut.uo_out.value
        if not v.is_resolvable:
            fail(f"uo_out is {v}")
        seen.append(int(v))
        for out, after, inp, level in moves:
            if (out, inp) not in due and seen[-1] >> out & 1:
                due[out, inp] = clock + after
            if due.get((out, inp)) == clock:
                set_input(host, dut, inp, level)
    return seen


def high(seen, out, what):
    """The clocks output `out` was high: one stretch, begun and ended inside the trace."""
    bits = [w >> out & 1 for w in seen]
    rises = [c for c in range(1, len(bits)) if bits[c] and not bits[c - 1]]
    falls = [c for c in range(1, len(bits)) if not bits[c] and bits[c - 1]]
    if bits[0] or len(rises) != 1 or len(falls) != 1:
        fail(f"{what}: output {out} rose at samples {rises[:6]} and fell at {falls[:6]} of {len(bits)}: "
             f"expected to rise once before the WAIT and fall once after it. {SPEC}")
    return falls[0] - rises[0]


def looks_in_vain(after, div, n):
    """The ticks a WAIT stalls when its input moves `after` clocks after the
    output of the SETP before it was seen high (None: never), with X = n. The
    SETP executed at rising edge 0 and was seen at the falling edge after
    it. The WAIT's look k is at rising edge (k + 1) * div; the input counts
    from rising edge after + SYNC on."""
    if after is None:
        return n
    first = max(0, -(-(after + SYNC) // div) - 1)       # the first look that sees it
    return min(n, first)


async def one(dut, host, eng, n, div, after, out, inp, pol=1, what=""):
    """Start engine `eng` (already loaded) and watch one wait. -> nothing; fails with the case."""
    stalls = looks_in_vain(after, div, n)
    set_input(host, dut, inp, 1 - pol)
    clocks = FRAME + (4 + stalls + 3) * div + 40
    watcher = cocotb.start_soon(watch(dut, host, clocks, [(out, after, inp, pol)] if after is not None else []))
    await host.cfg("CTRL", RUN | CLR, eng)
    seen = await watcher
    case = (f"{what}engine {eng}, X = {n}, CLKDIV {div}, input {inp} goes to {pol} "
            f"{'never' if after is None else f'{after} clocks after output {out} rose'}")
    got = high(seen, out, case)
    if got != (2 + stalls) * div:
        fail(f"{case}: output {out} was high for {got} clocks, which is {got / div - 2:g} ticks stalled, not {stalls}. {SPEC}")
    byte = await host.pop(eng)
    if byte != n - stalls:
        fail(f"{case}: X after the wait was {byte}, not {n - stalls}. {SPEC}")
    more = await host.pop(eng)
    if more is not None:
        fail(f"{case}: a second byte, {more:#04x}, was pushed")
    await host.cfg("CTRL", 0, eng)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def the_limit_runs_out_on_every_engine(dut):
    """The input never comes. Each engine with its own X, CLKDIV, input and
    level, all four at once: each output is high for X + 2 ticks, and X is 0
    afterwards. Engine 3 has the longest limit, 255."""
    host = await reset(dut)
    plan = ((0, 0, 3, 0, 1), (1, 5, 1, 9, 0), (2, 100, 7, 2, 1), (3, 255, 2, 12, 0))    # engine, X, CLKDIV, input, level
    for eng, n, div, inp, pol in plan:
        set_input(host, dut, inp, 1 - pol)
        await host.load(timed(n, eng, inp, pol), eng, CLKDIV=div)
    for eng, *_ in plan:
        await host.cfg("CTRL", CLR, eng)
    watcher = cocotb.start_soon(watch(dut, host, 4 * FRAME + 104 * 7 + 40))
    for eng, *_ in plan:
        await host.cfg("CTRL", RUN, eng)
    seen = await watcher
    for eng, n, div, inp, pol in plan:
        case = f"engine {eng}, X = {n}, CLKDIV {div}, input {inp} stays at {1 - pol}"
        got = high(seen, eng, case)
        if got != (2 + n) * div:
            fail(f"{case}: output {eng} was high for {got} clocks, which is {got / div - 2:g} ticks stalled, not {n}. {SPEC}")
        byte = await host.pop(eng)
        if byte != 0:
            fail(f"{case}: X after the wait was {byte}, not 0. {SPEC}")


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def the_input_ends_it_and_x_is_what_was_left(dut):
    """X = 6, at CLKDIV 1 and at CLKDIV 4. The input goes to its level 0 to
    11 clocks after the output rose (at CLKDIV 4: 0 to 39 in steps of 3):
    in time for the first look, for every later one and for the last, and
    after the limit. Both levels, an input of ui_in and one of uio_in."""
    host = await reset(dut)
    ticks = {1: set(), 4: set()}
    for eng, inp, pol, div, afters in ((1, 3, 1, 1, range(12)), (2, 11, 0, 4, range(0, 41, 3))):
        await host.load(timed(6, eng, inp, pol), eng, CLKDIV=div)
        for after in afters:
            await one(dut, host, eng, 6, div, after, eng, inp, pol)
            ticks[div].add(looks_in_vain(after, div, 6))
    # at CLKDIV 1 the synchronizer alone takes two looks; at CLKDIV 4 the input can be there at the first
    assert ticks == {1: set(range(2, 7)), 4: set(range(7))}, f"the cases stalled {ticks} ticks: not every number is among them"


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def the_input_at_the_first_look_leaves_x_alone(dut):
    """The input has its level before the program starts: no tick stalled,
    X as loaded, 0 and 77 and 255."""
    host = await reset(dut)
    for n in (0, 77, 255):
        await host.load(timed(n, 2, 4), 1, CLKDIV=3)
        set_input(host, dut, 4, 1)
        watcher = cocotb.start_soon(watch(dut, host, FRAME + 60))
        await host.cfg("CTRL", RUN | CLR, 1)
        got = high(await watcher, 2, f"X = {n}, the input there from the start")
        byte = await host.pop(1)
        if got != 2 * 3 or byte != n:
            fail(f"X = {n}, the input there from the start: output 2 was high for {got} clocks, not 6, and X afterwards was {byte}. {SPEC}")
        await host.cfg("CTRL", 0, 1)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def a_wait_without_limit_waits_on_and_keeps_x(dut):
    """Bit 6 = 0, bits 5:4 set: 3,000 clocks with the input away and the
    engine is still at its WAIT, STALLED. Then the input comes: X is the 9
    that was loaded."""
    host = await reset(dut)
    prog = timed(9, 0, 3, limit=False)
    prog.words[2] |= 0x30
    await host.load(prog, 3, CLKDIV=1)
    watcher = cocotb.start_soon(watch(dut, host, FRAME + 3200, [(0, 3000, 3, 1)]))
    await host.cfg("CTRL", RUN | CLR, 3)
    await ClockCycles(dut.clk, 2000)
    status = await host.status(3)
    if status != isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY:
        fail(f"a WAIT without LIMIT, 2,000 clocks in: status {status:#04x}, not running and stalled. {SPEC}")
    got = high(await watcher, 0, "a WAIT without LIMIT")
    byte = await host.pop(3)
    if got != 3000 + SYNC + 1 or byte != 9:
        fail(f"a WAIT without LIMIT whose input came 3,000 clocks after output 0 rose: high for {got} clocks, not {3000 + SYNC + 1}, "
             f"and X afterwards was {byte}, not 9. {SPEC}")


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def a_stopped_engine_holds_its_count(dut):
    """X = 100 at CLKDIV 20. In the middle RUN goes to 0 for 4,000 clocks,
    longer than the whole limit: nothing ends. With RUN = 1 again it counts
    on: the output is high for 102 ticks and the 4,000 clocks, and up to one
    tick more, because a stopped engine's divider starts again at 0."""
    host = await reset(dut)
    n, div, stopped = 100, 20, 4000
    await host.load(timed(n, 1, 2), 0, CLKDIV=div)
    watcher = cocotb.start_soon(watch(dut, host, FRAME + (n + 6) * div + stopped))
    await host.cfg("CTRL", RUN | CLR, 0)
    await ClockCycles(dut.clk, 40 * div)
    await host.cfg("CTRL", 0, 0)                        # the two frames are alike: their command edges are `stopped` clocks apart
    status = await host.status(0)
    if status & isa.ST_RUNNING:
        fail(f"after CTRL = 0 the status is {status:#04x}: still running")
    frames = 2 * FRAME                                  # the clocks of the two frames above
    await ClockCycles(dut.clk, stopped - frames)
    await host.cfg("CTRL", RUN, 0)
    seen = await watcher
    got = high(seen, 1, "RUN = 0 in the middle of a wait")
    byte = await host.pop(0)
    least = (n + 2) * div + stopped
    if not least <= got < least + div or byte != 0:
        fail(f"RUN = 0 for {stopped} clocks in the middle of a wait of {n} ticks at CLKDIV {div}: output 1 was high for {got} clocks, "
             f"expected {least} to {least + div - 1}, and X afterwards was {byte}, not 0. {SPEC}")


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def engine_0_from_its_copy_does_the_same(dut):
    """FALLBACK = 1: engine 0 executes the flip-flop copy of its first page.
    The same waits, the limit running out and the input ending it."""
    host = await reset(dut)
    await host.load(timed(6, 0, 3), 0, CLKDIV=2)
    await host.fallback(1)
    for after in (None, 0, 5, 9, 30):
        await one(dut, host, 0, 6, 2, after, 0, 3, what="FALLBACK = 1, ")


LONG = """
    .cfg JMPPIN 3
    SET Y, 2                ; three rounds
    SETP PIN 0, 1
again:
    MOV X, ~NULL
    WAIT PIN 3, 1, LIMIT
    JMP PIN, came
    JMP Y--, again
    SETP PIN 1, 1           ; it never came
came:
    SETP PIN 0, 0
done: JMP done
"""


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def a_longer_limit_is_a_loop_around_it(dut):
    """The section's own recipe: Y counts rounds of a WAIT with X = 255.
    A round in vain is 259 ticks (MOV, 255 stalled, the tick the WAIT
    completes on, two JMPs), so three rounds give up after 777 ticks and
    raise output 1. With the input in the second round the program is out
    within a few ticks of it and output 1 stays low."""
    host = await reset(dut)
    await host.load(asm.assemble(LONG), 2, CLKDIV=2)
    watcher = cocotb.start_soon(watch(dut, host, FRAME + 782 * 2 + 40))
    await host.cfg("CTRL", RUN | CLR, 2)
    seen = await watcher
    got = high(seen, 0, "three rounds in vain")
    if got != (777 + 2) * 2 or not seen[-1] >> 1 & 1:
        fail(f"three rounds of 255 in vain at CLKDIV 2: output 0 was high for {got} clocks, not {779 * 2}, and output 1 is "
             f"{seen[-1] >> 1 & 1} at the end, expected 1. {SPEC}")
    await host.cfg("CTRL", 0, 2)
    await host.load(asm.assemble(LONG.replace("PIN 1, 1", "PIN 2, 1")), 2, CLKDIV=2)     # output 1 is still high: use 2
    watcher = cocotb.start_soon(watch(dut, host, FRAME + 782 * 2 + 40, [(0, 700, 3, 1)]))
    await host.cfg("CTRL", RUN | CLR, 2)
    seen = await watcher
    got = high(seen, 0, "the input in the second round")
    if not 700 < got <= 700 + SYNC + 4 * 2 or seen[-1] >> 2 & 1:
        fail(f"the input 700 clocks in, in the second round: output 0 was high for {got} clocks, expected 701 to {700 + SYNC + 8}, "
             f"and output 2 is {seen[-1] >> 2 & 1} at the end, expected 0. {SPEC}")
