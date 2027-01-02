"""Check for programs/swd.s, the Serial Wire Debug host. The brief is
docs/swd-brief.md. These tests skip while the program is not written: the
file is missing, or it holds no instruction yet. After that each fails with
one message until the table below is filled in. Written by Claude
(docs/ai-use.md); the program is Jamie's.

The chip tests, test/test_swd_chip.py and test/test_swd_opendap.py, take
written(), the table and the Plan from this file, so the two T values are
filled in here and nowhere else.

The program runs in the model with a host paced like the real port (one byte
per 196 clocks), on a wire with the debug port of mockingbird/swd.py. That
port counts every rising edge of SWCLK and answers nothing after a request it
did not expect. No run has a clock budget: each ends when the engine has
waited on a FIFO for longer than the host can keep it waiting, so a slower
program just runs longer.

Every run is checked the same way, by check(): the bytes the host popped, the
number of rising edges of SWCLK, what swd.decode finds on the wires (it does
not know the model or the port), the port's own log and errors, and that the
chip and the port never drove SWDIO in the same clock. The expected values
are written down here from the brief, command by command, in a Plan.

After a write the brief's command puts the rest of the p byte on the line, so
seven idle cycles follow every write that got OK. A read and a refused packet
are followed by the next start bit at once.

The bench notes the clock of every bit the program puts out and takes in by
wrapping this engine's execution step: an OUT's level is on the pad in the
clock after it executes, and an IN takes the level of two clocks before.
swd.measure turns those and the wires into the brief's times.

Run alone:   python -m pytest tests/test_swd.py -q
"""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, swd
from mockingbird.swd import AP, DP, FAULT, NOBODY, OK, WAIT, Idle, LineReset, Packet

PROG = Path(__file__).resolve().parents[1] / "programs" / "swd.s"

NOT_WRITTEN = "programs/swd.s is not written yet: the file is missing or holds no instruction"


def written():
    """False while programs/swd.s is missing or holds no instruction: an empty file, or comments,
    labels and directives only. A file that does not assemble counts as written: the tests say why."""
    if not PROG.exists():
        return False
    try:
        return bool(asm.assemble(PROG.read_text()).words)
    except asm.AsmError:
        return True


pytestmark = pytest.mark.skipif(not written(), reason=NOT_WRITTEN)

# Jamie: the two T values of your program, from "The host commands" in the brief.
T_READ = 1
T_WRITE = 5

SWCLK, SWDIO = 6, 12                             # the brief's pins
CLOCK_NS = 20
ID = 0x4C013477                                  # the DPIDR of the brief's session
R_DPIDR, W_ABORT, R_CTRL, W_CTRL, W_SELECT, R_RDBUFF = 0xA5, 0x81, 0x8D, 0xA9, 0xB1, 0xBD    # the brief's requests

# The eight times of the brief: the fewest clocks, what the time is, and where the number comes from.
ARM = "Arm's DSTREAM guide 100956 table 2-2, and 50 ns of margin (decisions 11-25-2026)"
OURS = "the brief: 400 ns for the target to answer (Claude's choice) and 3 clocks of margin"
LIMITS = {
    "high": (3, "SWCLK high", ARM + ": 10 ns"),
    "low": (3, "SWCLK low", ARM + ": 10 ns"),
    "setup": (3, "SWDIO steady before the rising edge of a bit the chip sends", ARM + ": 4 ns"),
    "hold": (3, "SWDIO steady and driven after that edge", ARM + ": 1 ns"),
    "release": (3, "the chip stops driving, to edge 8", "the brief: 3 clocks of margin"),
    "regain": (23, "edge 11 or edge 44, to the chip driving again", OURS),
    "sample_after": (23, "the edge before a target bit, to the moment the IN takes it", OURS),
    "sample_before": (3, "the moment the IN takes a target bit, to the bit's own edge", "the brief: 3 clocks of margin"),
}
PERIOD = 50                                      # clocks between two bits of one byte, at most: the brief, 1 MHz or faster
DELAYS = range(21)                               # the debug port's delay in clocks: 0 to 400 ns

LONGEST = 16 * isa.DEPTH     # ticks: every word of a program once, each at full delay
GIVE_UP = 32 * LONGEST       # ticks with no byte moving through a FIFO before a run is called stuck
IDLE = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY        # waiting in PULL, nothing left to pop


def fail(message):
    pytest.fail(message if len(message) <= 600 else message[:597] + "...", pytrace=False)


def table_gap():
    """-> what is wrong with the table, or None. The chip tests ask this too."""
    if T_READ is None or T_WRITE is None:
        return "fill in T_READ and T_WRITE in the table at the top of tests/test_swd.py: the two T values of your program"
    if not (0 < T_READ < 256 and 0 < T_WRITE < 256 and T_READ != T_WRITE):
        return f"T_READ = {T_READ} and T_WRITE = {T_WRITE}: the brief wants two different values from 1 to 255"
    return None


def table():
    """Called first by everything a test starts with, so an empty table is one failure a test."""
    if table_gap():
        fail(table_gap())


def program():
    table()
    try:
        return asm.assemble(PROG.read_text())
    except asm.AsmError as error:
        fail(f"programs/swd.s does not assemble: {error}")


class Plan:
    """Host commands, and what they have to give: .cmds the bytes to push,
    .rx the bytes popped, .wires what is on the wires, .log the debug port's
    packets, .script the answers the port is told to give (None: by its
    rules)."""

    def __init__(self):
        table()
        self.cmds, self.rx, self.wires, self.log, self.script = [], [], [], [], []

    def _idle(self, cycles):
        if self.wires and isinstance(self.wires[-1], Idle):
            cycles += self.wires.pop().cycles
        self.wires.append(Idle(cycles))

    def reset(self, high=7):
        """A line reset of 8 * high cycles, then 8 idle cycles."""
        self.cmds += swd.raw(*[0xFF] * high, 0x00)
        self.wires.append(LineReset(8 * high))
        self._idle(8)
        return self

    def idle(self):
        self.cmds += swd.raw(0x00)
        self._idle(8)
        return self

    def _packet(self, req, ack, value, good, rule):
        apndp, rnw, addr = req >> 1 & 1, req >> 2 & 1, (req >> 3 & 3) << 2
        packet = Packet(apndp, rnw, addr, ack, *((value, good) if ack == OK else ()))
        self.wires.append(packet)
        self.log.append(packet)
        self.script.append(None if rule or ack == OK else ack)

    def read(self, req, value=None, ack=OK, rule=False):
        """A read that gives value, or one refused with ack. rule: the port refuses by its own rules, not because it is told to."""
        self.cmds += swd.read(req, T_READ)
        self.rx += swd.popped(ack, value if ack == OK else None)
        self._packet(req, ack, value, True, rule)
        return self

    def write(self, req, value, ack=OK, par=None, rule=False):
        """A write. par sets the parity bit the host sends."""
        self.cmds += swd.write(req, value, T_WRITE, par)
        self.rx += swd.popped(ack)
        self._packet(req, ack, value, par in (None, swd.parity(value)), rule)
        if ack == OK:
            self._idle(7)                        # the rest of the p byte
        return self

    def edges(self):
        """The rising edges of SWCLK all of this takes."""
        return sum(swd.EDGES[i.ack == OK] if isinstance(i, Packet) else i.cycles for i in self.wires)


class Bench:
    """The program in the model with the paced host, on a wire with this debug
    port (None: nobody there). The other arguments go to model.Host. .sent and
    .taken are what swd.measure wants: per byte, the clocks of the bits the
    program put on SWDIO and of the bits it took from it."""

    def __init__(self, port=None, pop=True, **host):
        self.prog = program()
        self.chip = model.Chip()
        self.chip.load(self.prog)
        self.e = self.chip.engines[0]
        self.chip.set_input(SWDIO, 1)
        self.chip.start()
        self.host = model.Host(self.chip, pop=pop, **host)
        self.port, self.wire = port, swd.Wire(port)
        self.sent, self.taken, self.fullest, self.t = [[]], [[]], 0, 0
        execute = self.e._exec

        def watched(word, inp):
            done = execute(word, inp)
            if done:
                self._note(word)
            return done
        self.e._exec = watched

    def _note(self, word):
        """One instruction has completed in clock self.t."""
        op, _, arg = isa.decode(word)
        first, count = arg >> 3 & 15, isa.cnt_value(arg & 7)
        on_swdio = not arg & 0x80 and first <= SWDIO < first + count
        if op == isa.PULL:
            self.sent.append([])
        elif op == isa.PUSH:
            self.taken.append([])
        elif op == isa.OUT and on_swdio:
            self.sent[-1].append(self.t + 1)
        elif (op == isa.IN and on_swdio) or (op == isa.JMP and arg >> 5 >= 6 and self.e.jmppin == SWDIO):
            self.taken[-1].append(self.t - 2)

    def go(self, *cmds, until=None):
        """Send these commands and run until nothing more can happen: the engine
        has been stalled, with no byte moving, for longer than the host takes
        to offer its next frame. until(bench) ends the run earlier."""
        e, host, chip, wire = self.e, self.host, self.chip, self.wire
        host.send(*cmds)
        seen, quiet, stalled = None, 0, 0
        while stalled <= 3 * host.frame + 8 and not (until and until(self)):
            out, oe = chip.pins.out, chip.pins.oe
            chip.set_input(SWDIO, wire.clock(out >> SWCLK & 1, out >> SWDIO & 1, oe >> (SWDIO - 8) & 1))
            host.clock()
            chip.clock()
            chip.trace.clear()
            self.t += 1
            self.fullest = max(self.fullest, len(e.rx))
            now = (len(e.tx), len(e.rx), len(host.tx), len(host.rx))
            quiet = quiet + 1 if now == seen else 0
            stalled = stalled + 1 if e.stalled and now == seen else 0
            seen = now
            if quiet > GIVE_UP * max(e.clkdiv, 1):
                fail(f"the program ran {GIVE_UP} ticks without taking or returning a byte and without waiting in a"
                     f" blocking PULL or PUSH: pc {e.pc}, the host popped {hexs(host.rx)}, {len(host.tx)} bytes not yet pushed")
        return self

    def times(self):
        w = self.wire
        return swd.measure(w.swclk, w.swdio, w.chip, self.sent, self.taken)


def hexs(data):
    return " ".join(f"{b:02X}" for b in data) or "nothing"


def differ(name, got, want, one, sep):
    """A short line on two lists that differ: both when they are short, the first difference when they are long."""
    if max(len(got), len(want)) <= 14:
        return f"{name} {sep.join(map(one, got)) or 'nothing'}, expected {sep.join(map(one, want)) or 'nothing'}"
    i = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
    g = one(got[i]) if i < len(got) else "nothing"
    w = one(want[i]) if i < len(want) else "nothing more"
    before = f", after {sep.join(map(one, want[max(0, i - 3):i]))}" if i else ""
    return f"{name}: number {i + 1} is {g}, expected {w}{before} ({len(got)} in all, expected {len(want)})"


def findings(rx, wire, port, plan):
    """What is wrong with the bytes the host popped, the wires and the debug port's log, the most telling
    first. -> a list of short lines. The chip tests use it for a run on the RTL."""
    wrong = []
    if rx != plan.rx:
        wrong.append(differ("the host popped", rx, plan.rx, lambda v: f"{v:02X}", " "))
    edges = len(swd.rises(wire.swclk))
    if edges != plan.edges():
        wrong.append(f"SWCLK rose {edges} times and these commands take {plan.edges()} (a raw byte 8, a read that got OK 46,"
                     " a write 46 and 7 idle, a refused packet 13)")
    if port and port.errors:
        wrong.append(f"the debug port at clock {port.errors[0][1]}: {port.errors[0][0]}")
    if wire.both:
        wrong.append(f"the chip and the debug port both drove SWDIO in {len(wire.both)} clocks, from clock {wire.both[0]}")
    seen = swd.decode(wire.swclk, wire.swdio)
    if seen != plan.wires:
        wrong.append(differ("on the wires", seen, plan.wires, str, ", "))
    if port and port.packets != plan.log:
        wrong.append(differ("the debug port saw", port.packets, plan.log, str, ", "))
    if port and port.loose_end():
        wrong.append(port.loose_end())
    return wrong


def problems(b, plan):
    """Everything that is wrong with a finished run in the model. -> a list of short lines"""
    wrong = findings(b.host.rx, b.wire, b.port, plan)
    if b.e.status() != IDLE or b.host.tx:
        wrong.append(f"at the end the engine is not waiting for a command with empty FIFOs: status 0x{b.e.status():02X},"
                     f" pc {b.e.pc}, {len(b.host.tx)} bytes not pushed")
    return wrong


def check(b, plan, what):
    """Everything a finished run has to show, as one failure that names what is wrong."""
    wrong = problems(b, plan)
    if wrong:
        fail(f"{what}: " + "; ".join(wrong))


def test_program_header():
    """The file against the brief's requirements: the two pins, SHIFT 3, a CLKDIV and a START, 64 words or fewer."""
    prog = program()
    wrong = []
    if (prog.pins.get("SWCLK"), prog.pins.get("SWDIO")) != (SWCLK, SWDIO):
        wrong.append(f".pin SWCLK 6 and .pin SWDIO 12 are needed, the file has {prog.pins}")
    if prog.cfg.get("SHIFT") != 3:
        wrong.append(f".cfg SHIFT 3 is needed (least significant bit first both ways), the file has {prog.cfg.get('SHIFT')}")
    wrong += [f"no .cfg {name}" for name in ("CLKDIV", "START") if name not in prog.cfg]
    if len(prog.words) > isa.DEPTH:
        wrong.append(f"{len(prog.words)} words, and memory holds {isa.DEPTH}")
    if wrong:
        fail("programs/swd.s: " + "; ".join(wrong))


def test_after_a_clr_swclk_is_still_and_swdio_is_driven():
    """No command yet. SWCLK may go low once, since a target acts on rising edges only, but it does not rise."""
    b = Bench(swd.DebugPort(ID)).go()
    ups = swd.rises(b.wire.swclk)
    if ups or not b.wire.chip[-1] or b.e.status() != IDLE:
        fail("after a CLR, before any command: " + "; ".join(
            ([f"SWCLK rose at clock {ups[0]}"] if ups else [])
            + ([] if b.wire.chip[-1] else ["SWDIO is not driven while the engine waits"])
            + ([] if b.e.status() == IDLE else [f"the engine is not waiting in a PULL: status 0x{b.e.status():02X}"])))


def session():
    """The session of the brief's table."""
    return Plan().reset().read(R_DPIDR, ID).write(W_CTRL, 0x50000000).read(R_CTRL, 0xF0000000).idle()


def test_the_session_of_the_brief():
    plan = session()
    assert plan.cmds == [7, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0, 0, 0xA5, T_READ,     # the brief's table
                         0, 0xA9, T_WRITE, 0x00, 0x00, 0x00, 0x50, 0x00, 0, 0, 0x8D, T_READ, 0, 0x00, 0]
    assert plan.rx == [0x20, 0x77, 0x34, 0x01, 0x4C, 0x80, 0x20, 0x20, 0x00, 0x00, 0x00, 0xF0, 0x00]
    check(Bench(swd.DebugPort(ID)).go(*plan.cmds), plan, "the session of the brief")


def after_dpidr():
    return Plan().reset().read(R_DPIDR, ID)


@pytest.mark.parametrize("kind", ["read", "write", "refused"])
def test_edge_counts(kind):
    """The first table of "Count before you run": the rising edges of SWCLK that one command took,
    counted on the wire. The line reset first, then the read of DPIDR, and after it a write that
    gets OK or a read that gets WAIT."""
    port = swd.DebugPort(ID)
    b = Bench(port)

    def took(*cmds):
        before = len(swd.rises(b.wire.swclk))
        b.go(*cmds)
        return len(swd.rises(b.wire.swclk)) - before

    got = took(*swd.LINE_RESET)
    if got != 64:
        fail(f"the 8 raw bytes of a line reset took {got} rising edges of SWCLK: a raw byte is 8, one per bit")
    name, got, want = "the read of DPIDR, which gets OK,", took(*swd.read(R_DPIDR, T_READ)), 46
    if kind != "read" and got != want:
        fail(f"{name} took {got} rising edges of SWCLK and has 46, so the packet after it was not counted: see the read")
    if kind == "write":
        name, got = "a write that gets OK", took(*swd.write(W_CTRL, 0x50000000, T_WRITE)) - 7
    elif kind == "refused":
        port.script = [WAIT]
        name, got, want = "a read that gets WAIT", took(*swd.read(R_CTRL, T_READ)), 13
    if got != want:
        counted = "its start bit to its parity bit, the 7 idle cycles of the p byte not counted" if kind == "write" else \
            "its start bit to its last turnaround"
        fail(f"{name} has {want} rising edges of SWCLK from {counted}. This one has {got}")


@pytest.mark.parametrize("t", [2, 3, 255])
def test_every_t_but_0_and_1_writes(monkeypatch, t):
    """The program's header: T = 0 ends the command, T = 1 reads, any other
    T writes. The other tests write with T = 5."""
    monkeypatch.setitem(globals(), "T_WRITE", t)
    plan = after_dpidr().write(W_CTRL, 0x50000000).read(R_RDBUFF, 0)
    b = Bench(swd.DebugPort(ID)).go(*plan.cmds)
    assert not problems(b, plan)


PAIRS = {
    "read then read": lambda p: p.read(R_CTRL, 0).read(R_DPIDR, ID),
    "read then write": lambda p: p.read(R_CTRL, 0).write(W_CTRL, 0x10000000).read(R_CTRL, 0x30000000),
    "write then read": lambda p: p.write(W_CTRL, 0x50000000).read(R_CTRL, 0xF0000000),
    "write then write": lambda p: p.write(W_CTRL, 0x50000000).write(W_SELECT, 0x00000001).read(R_CTRL, 0xF0000000),
}


@pytest.mark.parametrize("order", list(PAIRS))
def test_two_packets_back_to_back(order):
    """No idle command between them: the second start bit is the edge after the first packet's last
    turnaround, or after the seven idle cycles a write always ends with. One write has data with an
    odd number of ones, the others an even number. The read at the end shows that the writes took effect."""
    plan = PAIRS[order](after_dpidr())
    check(Bench(swd.DebugPort(ID)).go(*plan.cmds), plan, order)


@pytest.mark.parametrize("seed", range(6))
def test_a_long_run_back_to_back(seed):
    """Writes and reads of access port registers with no idle command anywhere: the four words
    that are all zeros, all ones, bit 0 and bit 31, and random ones, so both parities. A read
    returns what the access port read before it found (0 for the first, the simulated port's
    choice where the standard leaves it open) and RDBUFF returns the last. The port's delay and
    the host's pace are random too."""
    rng = random.Random(seed)
    words = [0x00000000, 0xFFFFFFFF, 0x00000001, 0x80000000] + [rng.getrandbits(32) for _ in range(6)]
    rng.shuffle(words)
    plan, regs, posted = after_dpidr(), {}, 0
    for word in words:
        addr = rng.choice([0x0, 0x4, 0x8, 0xC])
        plan.write(swd.request(AP, 0, addr), word)
        regs[addr] = word
        for _ in range(rng.randint(0, 3)):
            addr = rng.choice(list(regs))
            plan.read(swd.request(AP, 1, addr), posted)
            posted = regs[addr]
        if rng.random() < 0.3:
            plan.read(R_RDBUFF, posted)
    delay, frame = rng.choice(DELAYS), rng.choice([196, 196, 500])
    b = Bench(swd.DebugPort(ID, delay), frame=frame).go(*plan.cmds)
    check(b, plan, f"seed {seed}, the debug port {delay} clocks late, a host frame every {frame} clocks")


@pytest.mark.parametrize("ack", [WAIT, FAULT, NOBODY], ids=["WAIT", "FAULT", "no answer"])
@pytest.mark.parametrize("kind", ["read", "write"])
def test_a_refused_packet(kind, ack):
    """The acknowledge byte, exactly 13 edges, the six bytes of a refused write gone from the TX
    FIFO, and the next packet, which follows at once, answered. It reads CTRL/STAT as 0: the
    refused write was not performed."""
    plan = after_dpidr()
    if kind == "read":
        plan.read(R_CTRL, ack=ack)
    else:
        plan.write(W_CTRL, 0x50000000, ack=ack)
    plan.read(R_CTRL, 0).idle()
    port = swd.DebugPort(ID)
    port.script = list(plan.script)
    check(Bench(port).go(*plan.cmds), plan, f"a {kind} that gets {swd.ACK_NAME[ack]}, then a read")


def test_nobody_on_the_wire():
    """No debug port at all: the pull-up answers 1 1 1 to a read and to a write, and each packet is 13 edges."""
    plan = Plan().reset().read(R_DPIDR, ack=NOBODY).write(W_CTRL, 0x50000000, ack=NOBODY).read(R_DPIDR, ack=NOBODY).idle()
    check(Bench(None).go(*plan.cmds), plan, "nobody on the wire")


def test_fault_after_a_write_with_a_wrong_parity_bit():
    """The host sends 0xFFFFFFFF with a parity bit of 1. The port answers OK, does not perform the
    write and sets WDATAERR, which gives FAULT to the next access port packets until ABORT clears
    it. So bit 0 of the p byte reaches the wire as the host gave it."""
    w_ap, r_ap = swd.request(AP, 0, 0x4), swd.request(AP, 1, 0x4)
    plan = (after_dpidr().write(w_ap, 0x12345678).write(w_ap, 0xFFFFFFFF, par=1)
            .read(r_ap, ack=FAULT, rule=True).write(w_ap, 0x0BADF00D, ack=FAULT, rule=True)
            .read(R_CTRL, 0x00000080).write(W_ABORT, 0x00000008).read(R_CTRL, 0)
            .read(r_ap, 0).read(R_RDBUFF, 0x12345678))
    check(Bench(swd.DebugPort(ID)).go(*plan.cmds), plan, "a write with a wrong parity bit, FAULT, then ABORT")


def timed():
    """All three kinds of packet back to back: reads and a write that get OK, a read that gets WAIT, a write that gets FAULT."""
    return (after_dpidr().write(W_CTRL, 0x50000000).read(R_CTRL, 0xF0000000).read(R_CTRL, ack=WAIT)
            .write(W_SELECT, 0x000000F0, ack=FAULT).read(R_DPIDR, ID).idle())


def timed_run(delay):
    """-> (the bench after the run, what is wrong with it)"""
    plan = timed()
    port = swd.DebugPort(ID, delay)
    port.script = list(plan.script)
    b = Bench(port).go(*plan.cmds)
    return b, problems(b, plan)


def test_the_eight_times():
    """The two tables of the brief, measured on the wires with the debug port answering at once
    and at every delay up to 400 ns, one clock apart. The smallest value of each time over all
    runs has to reach the brief's number, and every run has to be right. When the run with no
    delay is right, a time that is too short is reported before a run that went wrong."""
    worst, first = {}, None                      # name -> (clocks, the clock, the delay); the first run that went wrong
    for delay in DELAYS:
        b, wrong = timed_run(delay)
        if wrong and first is None:
            first = f"with the debug port {delay} clocks ({delay * CLOCK_NS} ns) late: " + "; ".join(wrong)
            if delay == 0:
                fail(first)
        for name, (clocks, at) in b.times().items():
            worst[name] = min(worst.get(name, (clocks, at, delay)), (clocks, at, delay))
    missing = sorted(set(LIMITS) - set(worst))
    if missing:
        fail(f"nothing to measure {', '.join(missing)} on: the program put out or took in no bit there")
    short = [f"{name} is {clocks} clocks ({clocks * CLOCK_NS} ns) and needs {LIMITS[name][0]} or more: {LIMITS[name][1]}"
             f" (at clock {at}, the debug port {delay} clocks late)"
             for name, (clocks, at, delay) in worst.items() if name in LIMITS and clocks < LIMITS[name][0]]
    if short or first:
        fail("; ".join(short[:3] + ([f"and {len(short) - 3} more times"] if len(short) > 3 else []) + ([first] if first else [])))


def test_swclk_is_1_mhz_or_faster_inside_a_byte():
    """The largest SWCLK period between two bits of one byte, sent and read. Between bytes the program may wait for the host."""
    b, wrong = timed_run(0)
    if wrong:
        fail("the debug port answering at once: " + "; ".join(wrong))
    times = b.times()
    slow = [f"{what}, the SWCLK period is {times[name][0]} clocks ({1e6 / (times[name][0] * CLOCK_NS):.0f} kHz) at clock"
            f" {times[name][1]}" for name, what in (("period_sent", "between two bits of a byte the chip sends"),
                                                    ("period_read", "between two bits of a byte it reads"))
            if times[name][0] > PERIOD]
    if slow:
        fail("; ".join(slow) + f": the brief wants {PERIOD} clocks or less, 1 MHz or faster")


def test_a_host_that_is_late_with_every_byte():
    """A frame every 4000 clocks, so the engine waits before every byte, in the middle of
    requests and of write data. SWCLK cannot move while it waits in a PULL, and nothing is lost."""
    plan = timed()
    port = swd.DebugPort(ID)
    port.script = list(plan.script)
    check(Bench(port, frame=4000).go(*plan.cmds), plan, "a host with a frame every 4000 clocks")


def test_three_reads_while_the_host_pops_nothing():
    """18 bytes for an RX FIFO of 16. The engine waits in the PUSH of the seventeenth, inside the
    third read, with SWCLK still. When the host starts to pop, every byte arrives."""
    plan = after_dpidr().read(R_DPIDR, ID).read(R_DPIDR, ID)
    b = Bench(swd.DebugPort(ID), pop=False).go(*plan.cmds)
    held = list(b.e.rx)
    if held != plan.rx[:isa.FIFO_DEPTH] or b.e.status() & isa.ST_RX_OVF:
        fail(f"the host pops nothing: the RX FIFO should hold the first {isa.FIFO_DEPTH} bytes and the engine wait. It holds"
             f" {hexs(held)}, RX_OVF is {int(bool(b.e.status() & isa.ST_RX_OVF))}")
    waited = b.wire.swclk[-3 * b.host.frame:]
    b.host.pop = True
    b.go()
    if len(set(waited)) != 1 or b.e.status() & isa.ST_RX_OVF:
        fail("SWCLK moved while the engine waited on the full RX FIFO, or a byte was dropped (RX_OVF)")
    check(b, plan, "three reads, the host popping only after the RX FIFO was full")


def test_the_host_stops_in_the_middle_of_a_write():
    """The host pushes the request, T_WRITE and three of the six bytes, then nothing for a while,
    then the rest. SWCLK stands still in between and the write arrives whole."""
    plan = after_dpidr().write(W_CTRL, 0x50000000).read(R_CTRL, 0xF0000000).idle()
    cut = len(after_dpidr().cmds) + 6
    b = Bench(swd.DebugPort(ID)).go(*plan.cmds[:cut]).go()
    waited = b.wire.swclk[-3 * b.host.frame:]
    b.go(*plan.cmds[cut:])
    if len(set(waited)) != 1:
        fail("SWCLK moved while the engine waited for the rest of a write's six bytes")
    check(b, plan, "a write whose last three bytes came late")


@pytest.mark.parametrize("kind", ["read", "write"])
def test_a_clr_in_the_middle_of_a_packet(kind):
    """A CLR while the data of a read or of a write is on the line, then a line reset and a read
    of DPIDR. The debug port ends the packet it was in before it sees the line reset, so this one
    is 120 cycles long. Clocks in which both drive SWDIO do not count between the CLR and the
    start bit of that DPIDR."""
    port = swd.DebugPort(ID)
    plan = after_dpidr()
    b = Bench(port).go(*plan.cmds)
    check(b, plan, "before the CLR")
    b.host.pop = False
    if kind == "read":
        b.go(*swd.read(R_DPIDR, T_READ), until=lambda b: (port.edge or 0) >= 25)
    else:
        b.go(*swd.write(W_CTRL, 0, T_WRITE)[:5])             # up to d1: the engine waits for d2 with 16 data bits out
    if not 13 <= (port.edge or 0) <= 44:
        fail(f"a {kind} was to be cut off in its data and is not there: {port.loose_end() or 'the debug port is between packets'}")
    clr, popped = len(b.wire.swclk), len(b.host.rx)
    b.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    b.host.pop = True
    after = Plan().reset(high=15).read(R_DPIDR, ID)
    b.go(*after.cmds)
    wrong = []
    if b.host.rx[popped:] != after.rx:
        wrong.append(f"the host popped {hexs(b.host.rx[popped:])}, expected {hexs(after.rx)}")
    if port.packets[-1] != after.log[-1] or port.packets[-1].clock < clr:
        wrong.append(f"the debug port's last packet is {port.packets[-1]}, not a read of DPIDR after the CLR")
    else:
        stray = [t for t in b.wire.both if t < clr or t >= port.packets[-1].clock]
        if stray:
            wrong.append(f"the chip and the debug port both drove SWDIO at clock {stray[0]}, outside the clocks from the CLR"
                         " to the new start bit")
    if port.errors:
        wrong.append(f"the debug port at clock {port.errors[0][1]}: {port.errors[0][0]}")
    if b.e.status() != IDLE:
        wrong.append(f"the engine is not waiting for a command at the end: status 0x{b.e.status():02X}")
    if wrong:
        fail(f"a CLR in the middle of a {kind} (at clock {clr}), a line reset of 120 cycles, a read of DPIDR: " + "; ".join(wrong))
