"""programs/onewire.s on the chip. The brief is docs/onewire-brief.md and the
model tests are tests/test_onewire.py: the overdrive CLKDIV, the Plan of
expected values and written() come from that file, so nothing is filled in
here. Written by Claude (docs/ai-use.md); the program is Jamie's. While the
program is not written, every test here is skipped.

The Device of mockingbird/onewire.py answers on pad 13 through its Wire,
stepped once per clock from the pad's level and direction. The first test
runs a session that starts at standard speed and changes to overdrive, with
a device at the late end of three of its windows on the slowest wire the
brief allows, and compares the pad's level, its direction and the wire with
the model on the same setup, clock for clock. It starts with the pad's level
left at 1 by an earlier program. The second has 1-Wire on one
engine while another sends UART. The third hands the wire of the first
test's commands to sigrok's 1-Wire decoders, where sigrok-cli is installed.

The host works in rounds of whole commands, sixteen bytes at most: it pushes
with the engine stopped, starts it, and sends POP frames, which take every
byte as it shows, until one finds the engine waiting for a byte with both
FIFOs empty. Then it stops the engine. The change of speed is the recipe of
docs/isa-v1.md between two rounds: RUN = 0, the new CLKDIV, RUN = 1. So the
model needs no copy of the host port's timing, only the length of each round
and of the stop between two, and no run has a clock budget. A run fails on a
state only: the chip pulled the wire low more often than the commands have
pulses, more bytes came than they give, the engine waits for a command while
the chip pulls the wire low, or no pin moved and no byte came for eight of
the longest reset pulses of the brief's table (5.12 ms at standard speed,
0.64 ms in overdrive) while the engine was not waiting.

What sigrok's decoders (libsigrokdecode 0.5.3) check: the link decoder holds
every low and every gap on the wire to a table of its own (a reset pulse of
480 to 960 us, in overdrive 48 to 80; a presence pulse that starts 15 to 60
us after it and lasts 60 to 240, 2 to 6 and 8 to 24; no other low for 480 us
after it, 48; a low of 1 us or more that is a 1 under 15 us and a 0 under
120, 2 and 16; a slot of 60 us, 6; a recovery of 1 us), and the two decoders
above it turn the bits into the ROM command, the memory command, the address
and the bytes. What they cannot see: who pulls, so none of the four moments
at which the program looks at the wire and no popped byte, a 0 that is too
short for a device that looks late, and a recovery or a slot between their
limits and the brief's. Two of their limits are tighter than the brief's (a
presence pulse that starts exactly 60 us, 6, after the reset pulse is read
as nobody there, and on the slowest wire a legal low of a 0, overdrive reset
pulse or presence pulse passes the table), so the third test is a run of its
own: the first test's commands on a wire that rises at once, with a device
in the middle of its two presence windows.

Run from test/:   make COCOTB_TEST_MODULES=test_onewire_chip
"""
import subprocess
import sys
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from test_swd_chip import first_difference, stop    # where two lists of runs first differ; fail with one message
from mockingbird import asm, isa, model, uart
from mockingbird import onewire as ow
from mockingbird.onewire import OVERDRIVE, STANDARD, in_us

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "tests"))
import test_onewire as brief            # noqa: E402  the model tests: written(), the table, Plan, findings()

SKIP = not brief.written()
PAD = brief.OW - 8                      # pad 13 as a uio bit
FRAME = 408                             # clocks in one frame of the host port driver in test.py
WAITING = isa.ST_STALLED | isa.ST_TX_EMPTY      # in a blocking PULL with nothing to pull
# Clocks with no pin moving and no byte coming before a run is called stuck: eight of the longest reset pulses of the
# brief's table at that speed. A whole reset, with its presence detect and the wait after it, is about two of them.
QUIET = {speed: 8 * ow.TIMES[speed]["reset_low"][1] for speed in ow.SPEEDS}
LATE, EARLY, SIGROK_DEVICE = "lell", "eeee", "elmm"     # the devices of the three tests: corners for onewire.corner()
UART_ENG, OW_ENG = 0, 1                 # the engines of the second test
UART_DATA = [0x5A, 0xA3]
# The earlier program of the first test, two words that are no 1-Wire: it sets the level of the released pad to 1
# and stays in its JMP. Pins keep their state from one program to the next, so the pad's level is 1 at the start.
LEFT_AT_1 = asm.assemble(".pin OW 13\n    SETP PIN OW, 1\nstay:\n    JMP stay\n")

# What sigrok prints for the session of session() below with the three decoders stacked and the link decoder's bits
# left out. A reset pulse with its presence pulse is four lines.
LINK, NET, DS = "onewire_link-1: ", "onewire_network-1: ", "ds243x-1: "
RESET_SAYS = [LINK + "Reset", LINK + "Presence: true", NET + "Reset/presence: true", DS + "Reset/presence: true"]
SAYS = [*RESET_SAYS, NET + "ROM command: 0x3c 'Overdrive skip ROM'", LINK + "Entering overdrive mode",
        *RESET_SAYS, NET + "ROM command: 0xcc 'Skip ROM'",
        NET + "Data: 0xf0", DS + "Function command: Read memory (0xf0)",
        NET + "Data: 0x0a", NET + "Data: 0x00", DS + "Target address: 0x000a",
        NET + "Data: 0x1a", DS + "Data: 0x1a"]
DECODERS = ["-P", "onewire_link:owr=owr,onewire_network,ds243x",
            "-A", "onewire_link=warnings:overdrive:reset:presence,onewire_network,ds243x"]


def program():
    """programs/onewire.s assembled. An empty table or a file that does not assemble is one message."""
    if brief.table_gap():
        stop(brief.table_gap())
    try:
        return asm.assemble(brief.PROG.read_text())
    except asm.AsmError as error:
        stop(f"programs/onewire.s does not assemble: {error}")


class Pad:
    """A Wire of mockingbird/onewire.py and, per clock, the pad's level and direction that went into it."""

    def __init__(self, *devices, rise=0):
        self.wire, self.out, self.oe = ow.Wire(*devices, rise=rise), [], []

    def clock(self, out, oe):
        self.out.append(out)
        self.oe.append(oe)
        return self.wire.clock(out, oe)

    def runs(self, t0, n):
        """Runs of (the pad's level, its direction, the wire) in n clocks from clock t0."""
        return model.runs(list(zip(self.out[t0:t0 + n], self.oe[t0:t0 + n], self.wire.level[t0:t0 + n])))


async def wires(dut, pad, tx=None):
    """The wire on pad 13, for the whole test. Once per clock, at the falling edge, the pad's level and
    direction go to the Wire and the wire's level goes back to the pad. tx collects output 0."""
    while True:
        await FallingEdge(dut.clk)
        level = pad.clock(int(dut.uio_out.value) >> PAD & 1, int(dut.uio_oe.value) >> PAD & 1)
        dut.uio_in.value = level << PAD
        if tx is not None:
            tx.append(int(dut.uo_out.value) & 1)


def commands(cmds):
    """Host bytes -> the commands they are: [0] for a reset, [n, d] for n slots."""
    out = []
    while cmds:
        out.append(cmds[:2 if cmds[0] else 1])
        cmds = cmds[len(out[-1]):]
    return out


def rounds(cmds):
    """Host bytes -> rounds of whole commands, each as many bytes as the TX FIFO holds at most."""
    out = [[]]
    for cmd in commands(cmds):
        if len(out[-1]) + len(cmd) > isa.FIFO_DEPTH:
            out.append([])
        out[-1] += cmd
    return out


def pulses(cmds):
    """How often the chip pulls the wire low for these host bytes: once for a reset, once for each slot."""
    return sum(cmd[0] or 1 for cmd in commands(cmds))


class Rounds:
    """The host's side of a run on the chip, as the docstring above describes it. lines are per-clock lists
    that show the program at work, the chip's pulls first. pulls and pops are the pulses and the bytes that
    everything the test sends can give (pulls None: not counted), quiet the QUIET of the speed the engine
    runs at. .popped collects the bytes, .spans the first clock and the length of each round."""

    def __init__(self, host, lines, pulls, pops, quiet, eng=0):
        self.host, self.lines, self.pulls, self.pops, self.quiet, self.eng = host, lines, pulls, pops, quiet, eng
        self.popped, self.spans, self.fell, self._at = [], [], 0, 1

    def _moved(self, mark):
        """-> whether a line moved since clock mark. Counts the chip's pulls on the way."""
        chip = self.lines[0]
        self.fell += sum(1 for t in range(self._at, len(chip)) if chip[t] and not chip[t - 1])
        self._at = max(len(chip), 1)
        return any(len(set(line[max(mark - 1, 0):])) > 1 for line in self.lines)

    async def wait(self, what):
        """POP frames until one finds the engine waiting in a blocking PULL with both FIFOs empty. Every
        byte is taken as it shows. A program that waits there while the chip pulls the wire low fails: the
        brief has it let go first, and a device would see a low as long as the host takes."""
        still = 0
        while True:
            mark = len(self.lines[0])
            _, st, head = await self.host.xfer(isa.CMD_POP, self.eng)
            took = bool(st & isa.ST_RX_VALID)
            if took:
                self.popped.append(head)
            still = 0 if self._moved(mark) or took else still + 1
            if self.pulls is not None and self.fell > self.pulls:
                stop(f"{what}: the chip has pulled the wire low {self.fell} times, and everything this test sends has"
                     f" {self.pulls} pulses: one for a reset and one for each slot")
            if len(self.popped) > self.pops:
                stop(f"{what}: the host popped {brief.hexs(self.popped)}, more than the {self.pops} bytes these commands"
                     " give: one for each")
            if not took and st & WAITING == WAITING:
                if self.pulls is not None and self.lines[0][-1]:
                    stop(f"{what}: the engine is waiting for a command in a blocking PULL and the chip is pulling the wire"
                         " low. The program waits for the host only while it has let go of the wire")
                return
            if still * FRAME > self.quiet:
                stop(f"{what}: for {in_us(self.quiet)} us no pin moved and no byte came, and the engine is not waiting for a"
                     f" command in a blocking PULL: status 0x{st:02X} (STALLED {int(bool(st & isa.ST_STALLED))}, TX_EMPTY"
                     f" {int(bool(st & isa.ST_TX_EMPTY))}, RX_FULL {int(bool(st & isa.ST_RX_FULL))}), the chip pulled the"
                     f" wire low {self.fell} times, the host popped {brief.hexs(self.popped)}")

    async def send(self, cmds, what):
        """One round: push with the engine stopped, start it, wait() and stop it. A round that wait() ends
        with a failure has its span too, as far as it went."""
        for byte in cmds:
            if not await self.host.push(byte, self.eng):
                stop(f"{what}: the TX FIFO of the stopped engine refused a byte: an earlier command left bytes behind")
        t0 = len(self.lines[0])
        await self.host.cfg("CTRL", isa.CTRL_RUN, self.eng)
        try:
            await self.wait(what)
        finally:
            self.spans.append((t0, len(self.lines[0]) - t0))
        await self.host.cfg("CTRL", 0, self.eng)


def session():
    """A reset and Overdrive Skip ROM at standard speed. Then in overdrive: a reset, Skip ROM, read memory
    from address 0x000A, the byte there (the byte at address a holds 0x10 + a), and three slots that read
    the low bits of the next, 0x1B: 1, 1, 0. One memory byte and not more: the first two tests also run at
    gate level and may take 4 ms of simulated time together, with Jamie's program as it is.
    -> (the Plan, its rounds: the first at standard speed)"""
    plan = brief.Plan().reset().write(ow.OD_SKIP_ROM)
    standard = len(plan.cmds)
    plan.reset().write(ow.SKIP_ROM, ow.READ_MEMORY, 0x0A, 0x00).read(0x1A).bits(3, 0x07, 1, 1, 0)
    assert plan.cmds == [0, 8, 0x3C, 0, 8, 0xCC, 8, 0xF0, 8, 0x0A, 8, 0x00, 8, 0xFF, 3, 0x07]
    assert plan.rx == [0x80, 0x3C, 0x80, 0xCC, 0xF0, 0x0A, 0x00, 0x1A, 0x60]
    return plan, [plan.cmds[:standard], *rounds(plan.cmds[standard:])]


async def on_the_chip(dut, prog, pad, plan, steps, what, left=0):
    """The rounds of session() on the chip, with pad's wire on pad 13. The first round runs at the program's
    CLKDIV and the others at the overdrive CLKDIV. A wire that has a rise time takes the brief's longest in
    overdrive from there on. left=1: LEFT_AT_1 runs first, for one host frame, and leaves the pad's level
    at 1. -> (the Rounds, the message of a round that ended the run early or None)"""
    host = await reset(dut)
    dut.uio_in.value = 1 << PAD                               # the pull-up
    if left:
        await host.load(LEFT_AT_1)
        await host.cfg("CTRL", isa.CTRL_RUN)
        await host.cfg("CTRL", 0)
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    running = cocotb.start_soon(wires(dut, pad))
    link, ended = Rounds(host, (pad.wire.chip, pad.out, pad.oe), pulses(plan.cmds), len(plan.rx), QUIET[STANDARD]), None
    try:
        for k, cmds in enumerate(steps):
            if k == 1:                                        # the change of speed, with the engine stopped
                link.quiet, pad.wire.rise = QUIET[OVERDRIVE], pad.wire.rise and ow.RISE[OVERDRIVE]
                await host.cfg("CLKDIV", brief.OVERDRIVE_CLKDIV)
            await link.send(cmds, f"{what}, round {k}")
    except AssertionError as early:
        ended = str(early)
    running.cancel()
    return link, ended


def in_the_model(prog, steps, spans, pad, left=0):
    """The same rounds in the model, each as long as on the chip and as far apart, with pad's wire and
    device: a device goes on by itself while the engine is stopped. left is the level an earlier program
    left on the released pad, as in tests/test_onewire.py.
    -> (the clock each round begins at, the bytes popped, a word past the program that it ran into or None)"""
    chip = model.Chip()
    chip.load(prog)
    chip.pins.write(False, brief.OW, left)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    chip.set_input(brief.OW, 1)

    def clock():
        chip.set_input(brief.OW, pad.clock(chip.pins.out >> brief.OW & 1, chip.pins.oe >> PAD & 1))
        chip.clock()
        chip.trace.clear()

    starts, popped, stray = [], [], None
    for k, (cmds, (t0, n)) in enumerate(zip(steps, spans)):
        if k == 1:
            e.host_cfg(isa.CFG["CLKDIV"], brief.OVERDRIVE_CLKDIV)
            pad.wire.rise = pad.wire.rise and ow.RISE[OVERDRIVE]
        for byte in cmds:
            e.push(byte)
        for _ in range(t0 - sum(spans[k - 1]) - 1 if k else 0):
            clock()                                           # stopped between two rounds for as long as on the chip
        starts.append(len(pad.out))
        clock()                                               # one stopped clock restarts the divider, as on the chip
        e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        for _ in range(n):
            clock()
            if stray is None and e.pc >= len(prog.words):
                stray = e.pc
        e.host_cfg(isa.CFG["CTRL"], 0)
        popped += list(iter(e.pop, None))
    return starts, popped, stray


def pins(level):
    return "no more edges" if level is None else (f"the pad's level {level[0]}, the pad {'driving' if level[1] else 'let go'},"
                                                  f" the wire {'high' if level[2] else 'low'}")


# The timeout outlasts the message for a round that is stuck at standard speed, which comes 5.12 ms after the last
# pin moved, 1.7 ms into the test at the latest for a program with the brief's shortest times. That is computed;
# the message itself was tried once, in a copy of this file in which no round counts as finished.
@cocotb.test(skip=SKIP, timeout_time=9, timeout_unit="ms")
async def onewire_session_matches_model(dut):
    """The session of session() against a device that takes a bit and starts its presence pulse at the late
    end of its windows, holds a 0 for the shortest time and keeps its presence pulse for the longest, on a
    wire that takes 3 us to rise and 0.5 us in overdrive. It starts with the pad let go and its level left
    at 1 by an earlier program, as test_a_pad_whose_level_an_earlier_program_left_at_1 does in the model.
    The host's bytes, the wire as onewire.decode reads it and the device's log are the brief's, the device
    has no error, the pad never drives high, and in every round the pad's level, its direction and the
    wire keep the model's lengths clock for clock."""
    prog = program()
    plan, steps = session()
    dev = brief.device(LATE)
    pad = Pad(dev, rise=ow.RISE[STANDARD])
    link, ended = await on_the_chip(dut, prog, pad, plan, steps, "the session", left=1)
    assert (pad.out[0], pad.oe[0]) == (1, 0), "the test's own start is wrong: LEFT_AT_1 did not leave the pad let go at level 1"

    ref = Pad(brief.device(LATE), rise=ow.RISE[STANDARD])     # the same in the model: the same rounds, as long
    starts, want, stray = in_the_model(prog, steps, link.spans, ref, left=1)      # a round that ended early is the last
    if stray is not None:                                     # the model's memory is zeros there, the chip's is not
        stop(f"the program runs into word {stray}, and programs/onewire.s loads {len(prog.words)} words. The brief: \"The"
             " program never runs into a word that it does not load. What stands there was left by an earlier program.\""
             " In the model an unloaded word is a JMP to the start of its page" + (f". On the chip: {ended}" if ended else ""))
    if ended:
        stop(ended)
    differs = None
    for k, ((t0, n), m0) in enumerate(zip(link.spans, starts)):
        on_chip = pad.runs(t0, n)
        found = first_difference(on_chip[1:-1], ref.runs(m0, n + 1)[1:-1])      # without the open-ended first and last
        if found and not differs:
            differs = (f"round {k} of the session: {found[0]} clocks after the round's first edge (clock"
                       f" {t0 + on_chip[0][1] + found[0]} of the test's record) the chip has {pins(found[1])}; the model has"
                       f" {pins(found[2])}")
    if differs or want != link.popped:
        stop("the RTL and the model disagree: " + (differs or f"the model popped {brief.hexs(want)} and the chip"
                                                             f" {brief.hexs(link.popped)}"))
    wrong = brief.findings(link.popped, pad.wire, [dev], plan)
    if wrong:
        stop("standard speed, 0x3C, the change of CLKDIV and a memory read in overdrive, on the chip with a late device"
             " and a slow wire: " + "; ".join(wrong))
    dut._log.info(f"a session at both speeds: {link.fell} pulses in {len(link.spans)} rounds, a late device on a slow wire,"
                  f" {len(link.popped)} bytes popped, pad and wire equal to the model's")


@cocotb.test(skip=SKIP, timeout_time=3, timeout_unit="ms")
async def onewire_reads_a_rom_code_while_another_engine_sends_uart(dut):
    """programs/onewire.s on engine 1 does a reset and a Read ROM in overdrive, as far as the family code,
    while programs/uart_tx.s on engine 0 sends two bytes at 115200 baud. The UART engine is started when
    the chip first pulls the wire low, so its start bit falls inside the reset pulse and its two bytes,
    174 us, are over before the 16 slots are: by the brief's times a reset takes 96 us or more and each
    slot 8.5. The device is at the early, short end of all four windows and the wire takes 0.5 us to
    rise. The 1-Wire side is checked as in the test above, the TX line by the decoder of
    mockingbird/uart.py. The run is this short because it also runs at gate level."""
    prog = program()
    plan = brief.Plan(OVERDRIVE).reset().write(ow.READ_ROM).read(brief.ROM[0])
    assert plan.cmds == [0, 8, 0x33, 8, 0xFF] and plan.rx == [0x80, 0x33, 0x23]
    tx_prog = asm.assemble((ROOT / "programs" / "uart_tx.s").read_text())
    bit = 8 * tx_prog.cfg["CLKDIV"]                           # clocks per UART bit: 8 ticks, as the program's header says
    host = await reset(dut)
    dut.uio_in.value = 1 << PAD
    await host.load(tx_prog, UART_ENG)
    await host.load(prog, OW_ENG, CLKDIV=brief.OVERDRIVE_CLKDIV)
    for eng, data in ((UART_ENG, UART_DATA), (OW_ENG, plan.cmds)):
        await host.cfg("CTRL", isa.CTRL_CLR, eng)
        for byte in data:
            assert await host.push(byte, eng)
    dev = brief.device(EARLY, speed=OVERDRIVE)
    pad, tx = Pad(dev, rise=ow.RISE[OVERDRIVE]), []
    running = cocotb.start_soon(wires(dut, pad, tx))
    chip, quiet = pad.wire.chip, QUIET[OVERDRIVE]
    link = Rounds(host, (chip, pad.out, pad.oe, tx), pulses(plan.cmds), len(plan.rx), quiet, OW_ENG)
    await host.cfg("CTRL", isa.CTRL_RUN, OW_ENG)
    for _ in range(quiet // 8 + 1):
        if True in chip:
            break
        await ClockCycles(dut.clk, 8)
    else:
        stop(f"the chip did not pull the wire low in the {in_us(quiet)} us after the start, with a reset command waiting"
             " in the TX FIFO")
    await host.cfg("CTRL", isa.CTRL_RUN, UART_ENG)
    await link.wait("1-Wire beside UART")
    await Rounds(host, (tx,), None, 0, quiet, UART_ENG).wait("the UART engine beside 1-Wire")
    running.cancel()

    wrong = brief.findings(link.popped, pad.wire, [dev], plan, OVERDRIVE)
    if wrong:
        stop("a reset and a Read ROM in overdrive while engine 0 sends UART: " + "; ".join(wrong))
    high = tx.index(1)                                        # outputs are 0 from reset: the line idles from here
    sent = uart.decode(tx[high:], bit)
    if sent != UART_DATA:
        stop(f"the UART line beside 1-Wire carried {brief.hexs(sent)}, expected {brief.hexs(UART_DATA)}")
    first, last, start = chip.index(True), len(chip) - chip[::-1].index(True), tx.index(0, high)
    if not first < start < start + 20 * bit < last:
        stop(f"the two did not run at the same time: the UART's two bytes took clocks {start} to {start + 20 * bit}, and the"
             f" chip pulled the wire from clock {first} to {last}. That is the test's doing unless the reset and the 16"
             " slots took under 232 us")
    dut._log.info(f"1-Wire beside UART: a reset and two bytes in overdrive from clock {first} to {last}, the UART's two"
                  f" bytes from clock {start} to {start + 20 * bit}, both right")


@cocotb.test(skip=SKIP or SIGROK is None, timeout_time=9, timeout_unit="ms")
async def sigrok_reads_the_onewire_session(dut):
    """The commands of the first test on a wire that rises at once, with a device that takes a bit early,
    holds a 0 for the longest time and is in the middle of its two presence windows: the module's
    docstring says why this is a run of its own. Every line sigrok prints for the wire is in SAYS, none is
    a warning, and its stderr is empty. The host's bytes, the wire and the device's log are checked too,
    and a failure says which of the two it was: a wrong run that the decoders read as right, or a right
    run that they do not."""
    prog = program()
    plan, steps = session()
    dev = brief.device(SIGROK_DEVICE)
    pad = Pad(dev)
    link, ended = await on_the_chip(dut, prog, pad, plan, steps, "the session for sigrok")
    wrong = [ended] if ended else brief.findings(link.popped, pad.wire, [dev], plan)

    vcd = write_vcd("sigrok_onewire", owr=pad.wire.level)
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", *DECODERS], capture_output=True, text=True, timeout=60)
    said = run.stdout.splitlines()
    agrees = (said, run.stderr) == (SAYS, "")
    printed = brief.differ("sigrok printed", said, SAYS, str, " | ") + (f"; its stderr: {run.stderr!r}" if run.stderr else "")
    if wrong:
        stop((ended or "the session for sigrok: " + "; ".join(wrong))[:330] + ". "
             + ("sigrok printed the lines of its table all the same" if agrees else printed))
    if not agrees:
        stop("the session for sigrok: the host's bytes, the wire and the device's log are right, and " + printed)
    dut._log.info(f"sigrok's 1-Wire decoders printed the {len(SAYS)} lines of the table for {link.fell} pulses, no warning")
