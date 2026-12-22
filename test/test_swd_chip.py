"""programs/swd.s on the chip. The brief is docs/swd-brief.md and the model
tests are tests/test_swd.py: the two T values, the Plan of expected values
and written() come from that file, so nothing is filled in here. Written by
Claude (docs/ai-use.md); the program is Jamie's. While the program is not
written, every test here is skipped.

swd.DebugPort answers on the pads, stepped once per clock from the pins. The
first test runs the session of the brief with the port 400 ns late, the
slowest the brief asks for, and compares SWCLK, SWDIO and the pad's
direction with the model on the same setup, clock for clock. The second has
SWD on one engine while another sends UART. The third hands the chip's run
to sigrok's swd decoder, where sigrok-cli is installed.

The host pushes with the engine stopped, sixteen bytes at most, starts it,
waits until a status frame shows it waiting for a byte with an empty TX FIFO,
stops it and pops. So the model needs no copy of the host port's timing, and
no run has a clock budget. A run fails on a state only: SWCLK rose more often
than the commands have rising edges, more bytes came than they give, or for
LONGEST ticks no pin moved and no byte came while the engine was not waiting.

What sigrok's decoder (libsigrokdecode 0.5.3) cannot see. It finds a request
by its bit pattern at the end of the bits it has, so a turnaround or idle
cycle too many or too few does not disturb it: it cannot count edges. It
looks at levels at SWCLK edges only, so no time of the brief, and it does not
know who drives. It computes the parity of a request and does not print it.
It checks values and framing; the rest stays with the debug port, the model
and test_swd_opendap.py.

Run from test/:   make COCOTB_TEST_MODULES=test_swd_chip
"""
import subprocess
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, isa, model, swd, uart

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "tests"))
import test_swd as brief                # noqa: E402  the model tests: written(), the T table, Plan, findings()

SKIP = not brief.written()
SWCLK, PAD = brief.SWCLK, brief.SWDIO - 8       # output 6, and pad 12 as a uio bit
DELAY = 20              # clocks: the debug port's level comes 400 ns after SWCLK rises, the brief's slowest target
SIGROK_DELAY = 2        # clocks: sigrok takes a target bit when SWCLK falls, and the brief keeps SWCLK high for 3 or more
FRAME = 408             # clocks in one frame of the host port driver in test.py
LONGEST = 16 * isa.DEPTH    # ticks: every word of a program once, each at full delay
WAITING = isa.ST_STALLED | isa.ST_TX_EMPTY      # in a blocking PULL with nothing to pull
UART_ENG, SWD_ENG = 0, 1    # the engines of the second test
UART_DATA = [0x5A, 0xA3]

# What sigrok's swd decoder prints for the third test's session: a line reset, the JTAG-to-SWD bits, a line reset,
# then a read of DPIDR (its name for the register is IDCODE), a write of 0x50000000 to CTRL/STAT and a read of it.
SAYS = ["LINERESET", "JTAG->SWD", "LINERESET", "IDCODE", "OK", f"0x{brief.ID:08x}",
        "W CTRL/STAT", "OK", "0x50000000", "R CTRL/STAT", "OK", "0xf0000000"]


def stop(message):
    """Fail the test with one message."""
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def program():
    """programs/swd.s assembled. An empty T table or a file that does not assemble is one message."""
    if brief.table_gap():
        stop(brief.table_gap())
    try:
        return asm.assemble(brief.PROG.read_text())
    except asm.AsmError as error:
        stop(f"programs/swd.s does not assemble: {error}")


async def wires(dut, wire, tx=None):
    """The debug port on the chip's pads, for the whole test. Once per clock, at the falling edge, SWCLK and
    the pad go to swd.Wire and the level on the line goes back to the pad. tx collects output 0."""
    while True:
        await FallingEdge(dut.clk)
        out = int(dut.uo_out.value)
        level = wire.clock(out >> SWCLK & 1, int(dut.uio_out.value) >> PAD & 1, int(dut.uio_oe.value) >> PAD & 1)
        dut.uio_in.value = level << PAD
        if tx is not None:
            tx.append(out & 1)


class Rounds:
    """The host's side of a run on the chip, as the docstring above describes it. lines are per-clock
    lists that show the program at work, SWCLK first. edges and pops are the rising edges of SWCLK and the
    bytes that everything the test sends can give (edges None: not counted). .popped collects the bytes,
    .spans the first clock and the length of each round."""

    def __init__(self, host, lines, prog, edges, pops, eng=0):
        self.host, self.lines, self.eng, self.edges, self.pops = host, lines, eng, edges, pops
        self.patience = LONGEST * max(prog.cfg.get("CLKDIV", 1), 1) // FRAME + 2        # status frames with no pin moving
        self.popped, self.spans, self.rises, self._at = [], [], 0, 1

    def _moved(self, mark):
        """-> whether a line moved since clock mark. Counts the rising edges of SWCLK on the way."""
        swclk = self.lines[0]
        self.rises += sum(1 for t in range(self._at, len(swclk)) if swclk[t] and not swclk[t - 1])
        self._at = len(swclk)
        return any(len(set(line[max(mark - 1, 0):])) > 1 for line in self.lines)

    def _bounds(self, what):
        if self.edges is not None and self.rises > self.edges:
            stop(f"{what}: SWCLK has risen {self.rises} times, and everything this test sends has {self.edges} rising edges"
                 " (a raw byte 8, a read that got OK 46, a write 46 and 7 idle, a refused packet 13)")
        if len(self.popped) > self.pops:
            stop(f"{what}: the host popped {brief.hexs(self.popped)}, more than the {self.pops} bytes these commands give")

    async def wait(self, what, done=lambda st: st & WAITING == WAITING, drain=False):
        """Status frames until done(status). drain: the frames are POP frames, every byte is taken as it
        shows, and the wait is over only with the RX FIFO empty."""
        still = 0
        while True:
            mark = len(self.lines[0])
            _, st, head = await self.host.xfer(isa.CMD_POP if drain else isa.CMD_STATUS, self.eng)
            took = bool(drain and st & isa.ST_RX_VALID)
            if took:
                self.popped.append(head)
            elif done(st):
                return
            still = 0 if self._moved(mark) or took else still + 1   # a byte popped is progress too
            self._bounds(what)
            if still > self.patience:
                stop(f"{what}: for {LONGEST} ticks no pin moved and no byte came, and the engine is not waiting where it should: status"
                     f" 0x{st:02X} (STALLED {int(bool(st & isa.ST_STALLED))}, TX_EMPTY {int(bool(st & isa.ST_TX_EMPTY))},"
                     f" RX_FULL {int(bool(st & isa.ST_RX_FULL))}), SWCLK rose {self.rises} times, the host popped"
                     f" {brief.hexs(self.popped)}")

    async def send(self, cmds, what, pop=True, **how):
        """Rounds of FIFO_DEPTH bytes: push with the engine stopped, start it, wait(), and with pop stop it
        and pop what is there. Without pop the engine is left running where wait() found it."""
        for k in range(0, len(cmds), isa.FIFO_DEPTH):
            for byte in cmds[k:k + isa.FIFO_DEPTH]:
                if not await self.host.push(byte, self.eng):
                    stop(f"{what}: the TX FIFO of the stopped engine refused a byte: an earlier command left bytes behind")
            t0 = len(self.lines[0])
            await self.host.cfg("CTRL", isa.CTRL_RUN, self.eng)
            await self.wait(f"{what}, round {k // isa.FIFO_DEPTH}", **how)
            self.spans.append((t0, len(self.lines[0]) - t0))
            if pop:
                await self.host.cfg("CTRL", 0, self.eng)
                some = []
                while len(some) <= isa.FIFO_DEPTH and (byte := await self.host.pop(self.eng)) is not None:
                    some.append(byte)
                self.popped += some
                if len(some) > isa.FIFO_DEPTH:
                    stop(f"{what}: the stopped engine gave more bytes than its RX FIFO holds: {brief.hexs(some)}")
                self._bounds(what)


def levels(wire, t0, n):
    """One round's runs of (SWCLK, SWDIO, the pad drives), without the open-ended first and last."""
    return model.runs(list(zip(wire.swclk[t0:t0 + n], wire.swdio[t0:t0 + n], wire.chip[t0:t0 + n])))[1:-1]


def first_difference(on_chip, in_model):
    """Two lists of runs -> None, or (clocks after the round's first edge, the chip's levels, the model's)."""
    a = [level for level, n in on_chip for _ in range(n)]
    b = [level for level, n in in_model for _ in range(n)]
    for t, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return t, x, y
    if len(a) != len(b):
        t = min(len(a), len(b))
        return t, a[t] if t < len(a) else None, b[t] if t < len(b) else None
    return None


def pins(level):
    return "no more edges" if level is None else f"SWCLK {level[0]}, SWDIO {level[1]}, the pad {'driving' if level[2] else 'let go'}"


# The timeout outlasts the message for a stuck round, which comes LONGEST ticks and two status frames after the last
# pin moved: 0.53 ms at CLKDIV 25, the largest that can give 1 MHz. That figure is computed, not run.
@cocotb.test(skip=SKIP, timeout_time=4, timeout_unit="ms")
async def swd_session_matches_model(dut):
    """The session of the brief: a line reset, DPIDR read, 0x50000000 written to CTRL/STAT and read back
    as 0xF0000000, eight idle cycles. The host's bytes, the wires as swd.decode reads them and the debug
    port's log are the brief's, the port has no error, nobody drives against the other, and in every
    round the three pins keep the model's lengths clock for clock."""
    prog, plan = program(), brief.session()
    host = await reset(dut)
    dut.uio_in.value = 1 << PAD                               # the pull-up
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    port = swd.DebugPort(brief.ID, DELAY)
    wire = swd.Wire(port)
    running = cocotb.start_soon(wires(dut, wire))
    link = Rounds(host, (wire.swclk, wire.swdio, wire.chip), prog, plan.edges(), len(plan.rx))
    await link.send(plan.cmds, "the session of the brief")
    running.cancel()

    chip = model.Chip()                                       # the same in the model: the same rounds, as long
    chip.load(prog)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    chip.set_input(brief.SWDIO, 1)
    ref = swd.Wire(swd.DebugPort(brief.ID, DELAY))

    def clock():
        out, oe = chip.pins.out, chip.pins.oe
        chip.set_input(brief.SWDIO, ref.clock(out >> SWCLK & 1, out >> brief.SWDIO & 1, oe >> PAD & 1))
        chip.clock()

    want, differs, stray = [], None, None
    for k, (t0, n) in enumerate(link.spans):
        for byte in plan.cmds[k * isa.FIFO_DEPTH:(k + 1) * isa.FIFO_DEPTH]:
            e.push(byte)
        m0 = len(ref.swclk)
        clock()                                               # one stopped clock restarts the divider, as on the chip
        e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        for _ in range(n):
            clock()
            if stray is None and e.pc >= len(prog.words):
                stray = e.pc
        e.host_cfg(isa.CFG["CTRL"], 0)
        want += list(iter(e.pop, None))
        found = first_difference(levels(wire, t0, n), levels(ref, m0, n + 1))
        if found and not differs:
            first = t0 + model.runs(list(zip(wire.swclk[t0:t0 + n], wire.swdio[t0:t0 + n], wire.chip[t0:t0 + n])))[0][1]
            differs = (f"round {k} of the session: {found[0]} clocks after the round's first edge (clock {first + found[0]}"
                       f" of the test's record) the chip has {pins(found[1])}; the model has {pins(found[2])}")

    if stray is not None:                                     # the model's memory is zeros there, the chip's is not
        stop(f"the program runs into word {stray}, and programs/swd.s loads {len(prog.words)} words: in the model an"
             " unloaded word is a JMP to the start of its page, on the chip it is whatever was loaded before")
    if differs or want != link.popped:
        stop("the RTL and the model disagree: " + (differs or f"the model popped {brief.hexs(want)} and the chip"
                                                             f" {brief.hexs(link.popped)}"))
    wrong = brief.findings(link.popped, wire, port, plan)
    if wrong:
        stop(f"the session of the brief on the chip, the debug port {DELAY} clocks late: " + "; ".join(wrong))
    dut._log.info(f"the session of the brief: {link.rises} rising edges of SWCLK in {len(link.spans)} rounds, the debug"
                  f" port {DELAY} clocks late, {len(link.popped)} bytes popped, pins equal to the model's")


# The timeout outlasts the message for a stuck UART engine, LONGEST ticks at its CLKDIV of 54 after the last
# pin moved: 1.12 ms, computed and not run.
@cocotb.test(skip=SKIP, timeout_time=4, timeout_unit="ms")
async def swd_reads_dpidr_while_another_engine_sends_uart(dut):
    """programs/swd.s on engine 1 sends a line reset and reads DPIDR while programs/uart_tx.s on engine 0
    sends two bytes at 115200 baud. The UART engine is started at the first rising edge of SWCLK, so its
    start bit falls while SWD is busy: by the brief's times the 109 edges that follow take 1374 clocks or
    more. The SWD side is checked as in the test above, the TX line by the decoder of mockingbird/uart.py."""
    prog, plan = program(), brief.Plan().reset().read(brief.R_DPIDR, brief.ID)
    tx_prog = asm.assemble((ROOT / "programs" / "uart_tx.s").read_text())
    bit = 8 * tx_prog.cfg["CLKDIV"]                           # clocks per UART bit: 8 ticks, as the program's header says
    host = await reset(dut)
    dut.uio_in.value = 1 << PAD
    for eng, loaded in ((UART_ENG, tx_prog), (SWD_ENG, prog)):
        await host.load(loaded, eng)
        await host.cfg("CTRL", isa.CTRL_CLR, eng)
    for eng, data in ((UART_ENG, UART_DATA), (SWD_ENG, plan.cmds)):
        for byte in data:
            assert await host.push(byte, eng)
    port = swd.DebugPort(brief.ID, DELAY)
    wire, tx = swd.Wire(port), []
    running = cocotb.start_soon(wires(dut, wire, tx))
    link = Rounds(host, (wire.swclk, wire.swdio, wire.chip, tx), prog, plan.edges(), len(plan.rx), SWD_ENG)
    await host.cfg("CTRL", isa.CTRL_RUN, SWD_ENG)
    for _ in range(LONGEST * max(prog.cfg.get("CLKDIV", 1), 1) // 8 + 1):
        if 1 in wire.swclk:
            break
        await ClockCycles(dut.clk, 8)
    else:
        stop(f"SWCLK did not rise in the {LONGEST} ticks after the start, with a line reset waiting in the TX FIFO")
    await host.cfg("CTRL", isa.CTRL_RUN, UART_ENG)
    await link.wait("SWD beside UART")
    await Rounds(host, (tx,), tx_prog, None, 0, UART_ENG).wait("the UART engine beside SWD")
    await ClockCycles(dut.clk, 2 * bit)                       # the last stop bit, and idle line for the decoder
    for eng in (UART_ENG, SWD_ENG):
        await host.cfg("CTRL", 0, eng)
    running.cancel()
    while len(link.popped) <= len(plan.rx) and (byte := await host.pop(SWD_ENG)) is not None:
        link.popped.append(byte)

    wrong = brief.findings(link.popped, wire, port, plan)
    if wrong:
        stop("a line reset and a read of DPIDR while engine 0 sends UART: " + "; ".join(wrong))
    high = tx.index(1)                                        # outputs are 0 from reset: the line idles from here
    sent = uart.decode(tx[high:], bit)
    if sent != UART_DATA:
        stop(f"the UART line beside SWD carried {brief.hexs(sent)}, expected {brief.hexs(UART_DATA)}")
    ups, start = swd.rises(wire.swclk), tx.index(0, high)
    if not ups[0] < start < ups[-1]:
        stop(f"the two did not run at the same time: the UART start bit fell at clock {start}, and SWCLK rose from clock"
             f" {ups[0]} to {ups[-1]}. That is the test's doing unless the last 109 edges took under 1374 clocks")
    dut._log.info(f"SWD beside UART: DPIDR read in {len(ups)} rising edges of SWCLK from clock {ups[0]} to {ups[-1]},"
                  f" the UART start bit at clock {start}, both right")


@cocotb.test(skip=SKIP or SIGROK is None, timeout_time=4, timeout_unit="ms")
async def sigrok_reads_the_swd_session(dut):
    """A debug port that also speaks JTAG: a line reset, the sixteen bits 0xE79E and a line reset, then
    DPIDR, a write and a read. The port answers 40 ns after the rising edge, because sigrok takes a target
    bit at the falling edge. Every line sigrok prints for the two wires is in SAYS, with an empty stderr.
    The host's bytes and the port's log are checked too, and a failure says which of the two it was: a
    wrong run that the decoder reads as right, or a right run that it does not."""
    prog = program()
    plan = brief.Plan().read(brief.R_DPIDR, brief.ID).write(brief.W_CTRL, 0x50000000).read(brief.R_CTRL, 0xF0000000).idle()
    cmds, edges = swd.JTAG_TO_SWD + plan.cmds, 8 * (len(swd.JTAG_TO_SWD) - 2) + plan.edges()
    host = await reset(dut)
    dut.uio_in.value = 1 << PAD
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    port = swd.DebugPort(brief.ID, SIGROK_DELAY, start="jtag")
    wire = swd.Wire(port)
    running = cocotb.start_soon(wires(dut, wire))
    link = Rounds(host, (wire.swclk, wire.swdio, wire.chip), prog, edges, len(plan.rx))
    wrong = []
    try:
        await link.send(cmds, "the session for sigrok")
    except AssertionError as ended:                           # sigrok still gets the wires as far as the run went
        wrong.append(str(ended))
    running.cancel()
    if not wrong and link.popped != plan.rx:
        wrong.append(brief.differ("the host popped", link.popped, plan.rx, lambda v: f"{v:02X}", " "))
    if port.errors:
        wrong.append(f"the debug port at clock {port.errors[0][1]}: {port.errors[0][0]}")
    if not wrong and port.packets != plan.log:
        wrong.append(brief.differ("the debug port saw", port.packets, plan.log, str, ", "))
    if wire.both:
        wrong.append(f"the chip and the debug port both drove SWDIO in {len(wire.both)} clocks, from clock {wire.both[0]}")

    vcd = write_vcd("sigrok_swd", swclk=wire.swclk, swdio=wire.swdio)
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "swd:swclk=swclk:swdio=swdio"],
                         capture_output=True, text=True, timeout=60)
    said = [line.removeprefix("swd-1: ") for line in run.stdout.splitlines()]
    agrees = (said, run.stderr) == (SAYS, "")
    if wrong:
        stop("JTAG to SWD, DPIDR, a write and a read: " + "; ".join(wrong)[:330] + ". "
             + ("sigrok printed the lines of its table all the same" if agrees else f"sigrok printed [{'|'.join(said)}]"))
    if not agrees:
        stop("JTAG to SWD, DPIDR, a write and a read: the host's bytes and the debug port's log are right, and sigrok"
             f" printed [{'|'.join(said)}] where the table says [{'|'.join(SAYS)}]; its stderr: {run.stderr!r}")
    dut._log.info(f"sigrok's swd decoder printed the {len(SAYS)} lines of the table for {link.rises} rising edges of SWCLK")
