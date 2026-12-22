"""programs/swd.s on the chip against a debug port that nobody here wrote:
OpenDAP's serial-wire debug port in Verilog (test/opendap/, CC0, see the
README.md there), on the two wires of test/tb_swd.v. Written by Claude
(docs/ai-use.md); the program is Jamie's. While the program is not written,
every test here is skipped. The T values, the Plan and written() come from
tests/test_swd.py, the host's rounds from test_swd_chip.py.

OpenDAP starts dormant, so every test begins with the wake-up from dormant,
which ends in a line reset, and a read of DPIDR. Each test runs twice: with
OpenDAP's SWDIO at the rising edge of SWCLK, and 400 ns after it. Behind the
debug port the bench has a stand-in for an access port, 64 plain registers,
and ap_rdy, which the test takes low to get WAIT.

Every test wants, on every clock: the two sides never drive SWDIO together,
SWDIO is never X, and once OpenDAP is in its active state (link_state 2,
after the first read of DPIDR) it is never locked out (3). The lockout state
alone is no error: OpenDAP reads the ones of a line reset as a request with
a wrong stop bit, locks out, and leaves that state two idle cycles after the
ones. So the test with a CLR leaves out two stretches: two drivers and X
from the CLR to the last of the 120 ones, and the lockout state from the CLR
to the start bit of the DPIDR that follows.

Expected bytes come from the protocol: what was written is read back, an
access port read returns the result of the one before, RDBUFF the last. What
the first posted read returns is open in the standard, so those four bytes
are taken as they come and only their parity byte is checked. READOK, bit 6
of CTRL/STAT, is 1 when the last access port read or RDBUFF read got OK: the
session of reads and writes ends with a read of CTRL/STAT that shows it. Not
tested either way: whether a write with a wrong parity bit reaches the
access port.

Run from test/:   make UNIT=swd
"""
import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_swd_chip import SKIP, Rounds, brief, program, stop
from mockingbird import isa, swd
from mockingbird.swd import AP, FAULT, WAIT

DELAYS = [0, 400]       # ns from the rising edge of SWCLK to OpenDAP's SWDIO: at once, and the brief's slowest target
DORMANT, RESET, ACTIVE, LOCKED_OUT = range(4)       # OpenDAP's link_state
# Dormant to SWD, as raw bytes: 8 cycles high, the 128-bit selection alert, 4 cycles low, the activation code 0x1A,
# then a line reset of 60 cycles and 8 idle cycles (Arm's ADIv5.2, as pyOCD's swj.py sends it).
ALERT = [0x92, 0xF3, 0x09, 0x62, 0x95, 0x2D, 0x85, 0x86, 0xE9, 0xAF, 0xDD, 0xE3, 0xA2, 0x0E, 0xBC, 0x19]
WAKE = swd.raw(0xFF, *ALERT, 0xA0, 0xF1, *[0xFF] * 7, 0x00)
WAKE_EDGES = 8 * (len(WAKE) - 2)
W_AP, R_AP = (lambda addr: swd.request(AP, 0, addr)), (lambda addr: swd.request(AP, 1, addr))


class Seen:
    """The bench's watch vector, one entry per clock, under the names swd.Wire uses: .swclk, .swdio, .chip
    and .port (who drives), .link (OpenDAP's link_state), and the clocks in .both (both drive) and .unknown
    (SWDIO is X)."""

    def __init__(self):
        self.swclk, self.swdio, self.chip, self.port, self.link, self.both, self.unknown = [], [], [], [], [], [], []


async def watch(dut, seen):
    while True:
        await FallingEdge(dut.clk)
        value = dut.watch.value
        if not value.is_resolvable:
            stop(f"clock {len(seen.swclk)}: SWCLK, a drive enable or OpenDAP's link state is X ({value})")
        v, t = int(value), len(seen.swclk)
        seen.swclk.append(v & 1)
        seen.swdio.append(v >> 1 & 1)
        seen.chip.append(v >> 2 & 1)
        seen.port.append(v >> 3 & 1)
        seen.link.append(v >> 6)
        if v >> 4 & 1:
            seen.both.append(t)
        if v >> 5 & 1:
            seen.unknown.append(t)


async def bench(dut, delay, edges, pops):
    """The chip reset with the program loaded and stopped, OpenDAP reset and dormant, its SWDIO delay ns
    late. edges and pops bound the run, as in Rounds. -> (the host port driver, what is seen, the rounds)"""
    prog = program()
    host = await reset(dut)
    dut.dp_delay.value = delay
    dut.ap_rdy.value = 1
    dut.dp_rst_n.value = 1                                    # a falling edge on the reset, with SWCLK known
    await ClockCycles(dut.clk, 1)
    dut.dp_rst_n.value = 0
    await ClockCycles(dut.clk, 2)
    dut.dp_rst_n.value = 1
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    seen = Seen()
    cocotb.start_soon(watch(dut, seen))
    return host, seen, Rounds(host, (seen.swclk, seen.swdio, seen.chip), prog, WAKE_EDGES + edges, pops)


def settled(want, got, opens):
    """want with, for each open read (the place of its first data byte), the four data bytes that came and
    the parity byte they need."""
    want = list(want)
    for i in opens:
        if len(got) >= i + 4:
            want[i:i + 5] = [*got[i:i + 4], swd.parity(int.from_bytes(bytes(got[i:i + 4]), "little")) << 7]
    return want


def check(what, delay, seen, got, want, opens=(), fight=None, locked_out=None):
    """One failure for everything a finished run has to show. fight and locked_out are (first, last) clocks
    left out: of the checks on two drivers and X, and of the check on the lockout state."""
    wrong = []
    want = settled(want, got, opens)
    if got != want:
        wrong.append(brief.differ("the host popped", got, want, lambda v: f"{v:02X}", " "))
    both, unknown = ([t for t in clocks if fight is None or not fight[0] <= t <= fight[1]] for clocks in (seen.both, seen.unknown))
    out = (lambda t: locked_out is None or not locked_out[0] <= t <= locked_out[1])
    if both:
        wrong.append(f"the chip and OpenDAP both drove SWDIO in {len(both)} clocks, from clock {both[0]}")
    if unknown:
        wrong.append(f"SWDIO was X in {len(unknown)} clocks, from clock {unknown[0]}")
    if ACTIVE not in seen.link:
        wrong.append("OpenDAP never reached its active state: it took no read of DPIDR after the wake-up and the line reset")
    else:
        first = seen.link.index(ACTIVE)
        locked = [t for t in range(first, len(seen.link)) if seen.link[t] == LOCKED_OUT and out(t)]
        if locked:
            wrong.append(f"OpenDAP locked itself out at clock {locked[0]}, after it had been active: it saw a request it"
                         " could not accept")
        if seen.link[-1] != ACTIVE:
            wrong.append(f"at the end OpenDAP's link state is {seen.link[-1]}, not 2 (active)")
    if wrong:
        stop(f"{what}, OpenDAP's SWDIO {delay} ns after the rising edge: " + "; ".join(wrong))


def in_the_model(cmds, delay):
    """The bytes the host pops for these commands in the model, against the simulated debug port with the
    same delay (in clocks of 20 ns there)."""
    try:
        return brief.Bench(swd.DebugPort(brief.ID, delay=delay // 20)).go(*cmds).host.rx
    except BaseException as failed:                           # tests/test_swd.py fails with pytest's own exception
        stop(f"the same session in the model, against the simulated debug port: {failed}")


@cocotb.test(skip=SKIP, timeout_time=4, timeout_unit="ms")
@cocotb.parametrize(delay=DELAYS)
async def wake_up_from_dormant_and_read_dpidr(dut, delay):
    """OpenDAP is dormant after its reset. The wake-up and its line reset take it to its reset state, and
    the read of DPIDR to active, with the DPIDR the bench gave it."""
    plan = brief.Plan().read(brief.R_DPIDR, brief.ID).idle()
    host, seen, link = await bench(dut, delay, plan.edges(), len(plan.rx))
    await ClockCycles(dut.clk, 4)
    if set(seen.link) != {DORMANT}:
        stop(f"before the wake-up OpenDAP's link state is {seen.link[-1]}, not 0 (dormant)")
    await link.send(WAKE + plan.cmds, "the wake-up and DPIDR", drain=True)
    check("the wake-up from dormant and a read of DPIDR", delay, seen, link.popped, plan.rx)
    dut._log.info(f"OpenDAP woke up and gave DPIDR: {link.rises} rising edges of SWCLK, SWDIO {delay} ns late")


def session():
    """Reads and writes back to back: CTRL/STAT, then four access port registers written with words of both
    parities, read back posted, RDBUFF, and CTRL/STAT again, now with READOK. -> (the Plan, the places of
    the open data bytes in its .rx)"""
    words = {0x0: 0x00000001, 0x4: 0xFFFFFFFF, 0x8: 0x80000000, 0xC: 0x5A5A5A5A}
    plan = brief.Plan().read(brief.R_DPIDR, brief.ID).write(brief.W_CTRL, 0x50000000).read(brief.R_CTRL, 0xF0000000)
    for addr, word in words.items():
        plan.write(W_AP(addr), word)
    opens = [len(plan.rx) + 1]
    plan.read(R_AP(0x0), 0)                                   # the first posted read: its data is open
    for addr, before in ((0x4, 0x0), (0x8, 0x4), (0xC, 0x8)):
        plan.read(R_AP(addr), words[before])
    return plan.read(brief.R_RDBUFF, words[0xC]).read(brief.R_CTRL, 0xF0000000 | swd.READOK).idle(), opens


@cocotb.test(skip=SKIP, timeout_time=7, timeout_unit="ms")
@cocotb.parametrize(delay=DELAYS)
async def reads_and_writes_back_to_back(dut, delay):
    """The session above, pushed sixteen bytes at a time so that packets follow each other with no pause
    inside a round. The bytes are what the protocol says, and the same as the model pops against the
    simulated debug port of mockingbird/swd.py, the open bytes apart."""
    plan, opens = session()
    host, seen, link = await bench(dut, delay, plan.edges(), len(plan.rx))
    await link.send(WAKE + plan.cmds, "reads and writes back to back", drain=True)
    check("reads and writes back to back", delay, seen, link.popped, plan.rx, opens)
    ours = in_the_model(brief.Plan().reset().cmds + plan.cmds, delay)
    if settled(ours, link.popped, opens) != link.popped:
        stop("OpenDAP and the simulated debug port differ: " + brief.differ(
            "against OpenDAP the host popped", link.popped, settled(ours, link.popped, opens), lambda v: f"{v:02X}", " ")
            + " (expected: what the model popped against the simulated port)")
    dut._log.info(f"back to back against OpenDAP: {len(link.popped)} bytes as against the simulated port, SWDIO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=6, timeout_unit="ms")
@cocotb.parametrize(delay=DELAYS)
async def wait_to_a_read_and_to_a_write(dut, delay):
    """With ap_rdy low OpenDAP answers WAIT to an access port read and to an access port write, and still
    answers a read of CTRL/STAT. With ap_rdy high again the same two packets are accepted. RDBUFF then shows
    the first write, so the write that got WAIT was not performed, and the next read shows the second."""
    before = brief.Plan().read(brief.R_DPIDR, brief.ID).write(W_AP(0x4), 0x12345678)
    waits = brief.Plan().read(R_AP(0x4), ack=WAIT).write(W_AP(0x4), 0x0BADF00D, ack=WAIT).read(brief.R_CTRL, 0)
    after = brief.Plan().read(R_AP(0x4), 0)                   # the first posted read: its data is open
    opens = [len(before.rx) + len(waits.rx) + 1]
    after.write(W_AP(0x4), 0x0BADF00D).read(brief.R_RDBUFF, 0x12345678).read(R_AP(0x4), 0x12345678)
    after.read(brief.R_RDBUFF, 0x0BADF00D).idle()
    parts = (before, waits, after)
    host, seen, link = await bench(dut, delay, sum(p.edges() for p in parts), sum(len(p.rx) for p in parts))
    await link.send(WAKE + before.cmds, "before WAIT", drain=True)
    dut.ap_rdy.value = 0
    await link.send(waits.cmds, "a read and a write that get WAIT", drain=True)
    dut.ap_rdy.value = 1
    await link.send(after.cmds, "the same packets accepted", drain=True)
    check("WAIT to a read and to a write, then both accepted", delay, seen, link.popped, before.rx + waits.rx + after.rx, opens)
    dut._log.info(f"WAIT from OpenDAP to a read and to a write, then both accepted, SWDIO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=6, timeout_unit="ms")
@cocotb.parametrize(delay=DELAYS)
async def fault_after_a_wrong_parity_bit_then_abort(dut, delay):
    """A write of 0xFFFFFFFF with a parity bit of 1 gets OK and sets WDATAERR. The next access port read
    and write get FAULT, CTRL/STAT reads 0x00000080, a write of 0x08 to ABORT clears it, and an access
    port register can be written and read again."""
    plan = (brief.Plan().read(brief.R_DPIDR, brief.ID).write(W_AP(0x4), 0x12345678).write(W_AP(0x4), 0xFFFFFFFF, par=1)
            .read(R_AP(0x4), ack=FAULT).write(W_AP(0x4), 0x0BADF00D, ack=FAULT)
            .read(brief.R_CTRL, 0x00000080).write(brief.W_ABORT, 0x00000008).read(brief.R_CTRL, 0)
            .write(W_AP(0x8), 0x80000000))
    opens = [len(plan.rx) + 1]
    plan.read(R_AP(0x8), 0).read(brief.R_RDBUFF, 0x80000000).idle()      # the first posted read: its data is open
    host, seen, link = await bench(dut, delay, plan.edges(), len(plan.rx))
    await link.send(WAKE + plan.cmds, "a wrong parity bit, FAULT, ABORT", drain=True)
    check("a write with a wrong parity bit, FAULT, then ABORT", delay, seen, link.popped, plan.rx, opens)
    dut._log.info(f"FAULT from OpenDAP after a wrong parity bit, cleared through ABORT, SWDIO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=6, timeout_unit="ms")
@cocotb.parametrize(delay=DELAYS)
async def clr_in_the_middle_of_a_read(dut, delay):
    """Three reads of RDBUFF with nobody popping: 18 bytes for an RX FIFO of 16, so the engine stops in
    the third read with the data taken and OpenDAP still driving. Then a CLR, a line reset of 120
    cycles, idle cycles and a read of DPIDR, which OpenDAP answers. RDBUFF holds 0x80000000, so the bits
    OpenDAP still has to send are ones, like the line reset: a fight over SWDIO then never shows X at a
    rising edge, which in simulation would leave OpenDAP's state unknown for good."""
    before = brief.Plan().read(brief.R_DPIDR, brief.ID).write(W_AP(0x0), 0x80000000)
    opens = [len(before.rx) + 1]
    before.read(R_AP(0x0), 0).read(R_AP(0x0), 0x80000000)     # the first posted read: its data is open
    cut = brief.Plan().read(brief.R_RDBUFF, 0x80000000).read(brief.R_RDBUFF, 0x80000000).read(brief.R_RDBUFF, 0x80000000)
    after = brief.Plan().reset(high=15).read(brief.R_DPIDR, brief.ID).idle()
    host, seen, link = await bench(dut, delay, before.edges() + cut.edges() + after.edges(), len(before.rx) + len(after.rx))
    await link.send(WAKE + before.cmds, "before the CLR", drain=True)
    await link.send(cut.cmds, "three reads with nobody popping", pop=False,
                    done=lambda st: st & isa.ST_STALLED and st & isa.ST_RX_FULL)
    clr = len(seen.swclk)
    await host.cfg("CTRL", isa.CTRL_CLR)
    await link.send(after.cmds, "after the CLR", drain=True)
    ups = [t for t in swd.rises(seen.swclk) if t >= clr] + [len(seen.swclk)] * 129
    check("a CLR in the middle of a read, a line reset of 120 cycles, a read of DPIDR", delay, seen, link.popped,
          before.rx + after.rx, opens, fight=(clr, ups[119]), locked_out=(clr, ups[128]))
    dut._log.info(f"a CLR in the middle of a read, then a line reset and DPIDR from OpenDAP, SWDIO {delay} ns late")
