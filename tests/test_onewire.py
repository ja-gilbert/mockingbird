"""Check for programs/onewire.s, the 1-Wire master. The brief is
docs/onewire-brief.md. These tests skip while the program is not written: the
file is missing, or it holds no instruction yet. After that each fails with
one message until the table below is filled in. Written by Claude
(docs/ai-use.md); the program is Jamie's.

The chip tests take written(), the table, the Plan and findings() from this
file, so the overdrive CLKDIV is filled in here and nowhere else. The standard
CLKDIV comes from the program file.

The program runs in the model with a host paced like the real port (one byte
per 196 clocks), on the wire of mockingbird/onewire.py with its devices. No
run has a clock budget: each ends when the engine has waited on a FIFO for
longer than the host can keep it waiting, so a slower program just runs
longer.

Every run is checked the same way, by check(): the bytes the host popped,
what onewire.decode reads on the wire (it knows neither the model nor the
device), the device's own log and errors, a pad that drove high, and a wire
held low while the engine waited for the host. The expected values are
written down here from the brief, command by command, in a Plan.

The bench notes the clock of every IN by wrapping this engine's execution
step: an IN that executes in clock t takes the wire's level of clock t - 2,
the brief's "two clocks before the end of its tick". onewire.measure turns
those and the chip's pulls into the brief's eleven times.

Run alone:   python -m pytest tests/test_onewire.py -q
"""
from itertools import product
from pathlib import Path

import pytest

from mockingbird import asm, isa, model
from mockingbird import onewire as ow
from mockingbird.onewire import OVERDRIVE, SPEEDS, STANDARD, Bits, Byte, Device, Overdrive, Reset, in_us

PROG = Path(__file__).resolve().parents[1] / "programs" / "onewire.s"

NOT_WRITTEN = "programs/onewire.s is not written yet: the file is missing or holds no instruction"


def written():
    """False while programs/onewire.s is missing or holds no instruction: an empty file, or comments,
    labels and directives only. A file that does not assemble counts as written: the tests say why."""
    if not PROG.exists():
        return False
    try:
        return bool(asm.assemble(PROG.read_text()).words)
    except asm.AsmError:
        return True


pytestmark = pytest.mark.skipif(not written(), reason=NOT_WRITTEN)

OVERDRIVE_CLKDIV = 32                          # Jamie: the CLKDIV that makes your program run at overdrive speed

OW = 13                                          # the brief's pad
ROM = ow.rom_code(0x23, 0x0000A1B2C3D4)          # the device of the brief's session
MEMORY = bytes(0x10 + a for a in range(32))      # the byte at address a holds 0x10 + a
CORNERS = ["".join(c) for c in product("el", repeat=4)]      # each of the device's four windows at its early and late end

LONGEST = 16 * isa.DEPTH     # ticks: every word of a program once, each at full delay
GIVE_UP = 32 * LONGEST       # ticks with no byte moving through a FIFO before a run is called stuck
LONG = ow.us(10000)          # and never sooner than 10 ms, ten times a reset at standard speed
IDLE = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY        # waiting in PULL, nothing left to pop


def fail(message):
    pytest.fail(message if len(message) <= 600 else message[:597] + "...", pytrace=False)


def table_gap():
    """-> what is wrong with the table, or None. The chip tests ask this too."""
    if OVERDRIVE_CLKDIV is None:
        return ("fill in OVERDRIVE_CLKDIV at the top of tests/test_onewire.py: the CLKDIV that makes your program run"
                " at overdrive speed")
    if not (isinstance(OVERDRIVE_CLKDIV, int) and 0 < OVERDRIVE_CLKDIV < 1 << 16):
        return f"OVERDRIVE_CLKDIV = {OVERDRIVE_CLKDIV!r}: the brief wants a CLKDIV, a whole number from 1 to 65535"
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
        fail(f"programs/onewire.s does not assemble: {error}")


def clkdiv(speed):
    """The CLKDIV of a speed: the program file's at standard speed, the table's in overdrive."""
    return OVERDRIVE_CLKDIV if speed == OVERDRIVE else program().cfg.get("CLKDIV", 0)


def device(which="mmmm", **more):
    """The device of the brief's session, at a corner of its windows (onewire.corner)."""
    return Device(ROM, MEMORY, **ow.corner(which), **more)


class Plan:
    """Host commands, and what they have to give: .cmds the bytes to push, .rx the bytes popped,
    .names the command each popped byte answers, .wire what is on the wire, .log what the device
    understood. speed is the speed the wire is at when the plan begins. It goes to overdrive after
    a ROM command 0x3C the way the device does. device=False is a wire with nobody on it."""

    def __init__(self, speed=STANDARD, device=True):
        table()
        self.speed, self.device, self._rom = speed, device, False
        self.cmds, self.rx, self.names = [], [], []
        self._wire, self._log, self._loose, self._sent = [], [], [], []

    @property
    def wire(self):
        return self._wire + ([Bits(tuple(self._loose))] if self._loose else [])

    @property
    def log(self):
        return self._log + ([("sent bits", tuple(self._sent))] if self._sent else [])

    def _add(self, cmd, popped, name, whole=True):
        if whole:                                # slots that fill no byte stay one group until something else comes
            self._wire, self._log, self._loose, self._sent = self.wire, self.log, [], []
        self.cmds += cmd
        self.rx.append(popped)
        self.names.append(name)

    def reset(self, speed=None):
        """A reset command. With a speed: the host has changed the CLKDIV to that speed before it."""
        self._add(ow.RESET, ow.PRESENT if self.device else ow.NOBODY, "0")
        self.speed, self._rom = speed or self.speed, True
        self._wire.append(Reset(self.speed, self.device))
        self._log.append(("reset", self.speed))
        return self

    def write(self, *data):
        """Eight slots for each byte. The first byte after a reset is the ROM command."""
        for byte in data:
            self._add([8, byte], byte, f"8 {byte:02X}")
            self._wire.append(Byte(byte))
            self._log.append(("rom" if self._rom else "taken", byte))
            if self._rom and byte in (ow.OD_SKIP_ROM, ow.OD_MATCH_ROM):
                self._wire.append(Overdrive())
                self.speed = OVERDRIVE
            self._rom = False
        return self

    def read(self, *data):
        """Eight slots of ones for each of these bytes, which the device sends."""
        for byte in data:
            self._add(ow.READ, byte, "8 FF")
            self._wire.append(Byte(byte))
            self._log.append(("sent", byte))
        return self

    def bits(self, n, d, *sent):
        """n slots that write the low bits of d while the device sends these n bits of a byte."""
        looks = [d >> k & 1 & bit for k, bit in enumerate(sent)]
        self._add([n, d], sum(bit << 8 - n + k for k, bit in enumerate(looks)), f"{n} {d:02X}", whole=False)
        self._loose += looks
        self._sent += list(sent)
        return self


class Bench:
    """The program in the model with the paced host, on a wire with these devices. speed is the
    speed it starts at: in overdrive the chip is loaded with the table's CLKDIV. rise is the wire's
    rise time in clocks, left the level an earlier program left on the released pad (0 after a chip
    reset), and the other arguments go to model.Host. .taken has the clock whose level
    each IN took, .held the clocks in which the chip pulled the wire low while the engine waited on
    a FIFO, .low the clocks the chip has been pulling for, and .odd the INs that did not shift in
    the level the bench says they took: none, or the bench is wrong."""

    def __init__(self, *devices, rise=0, speed=STANDARD, pop=True, left=0, **host):
        self.prog = program()
        self.chip = model.Chip()
        self.chip.load(self.prog, **({"CLKDIV": OVERDRIVE_CLKDIV} if speed == OVERDRIVE else {}))
        self.e = self.chip.engines[0]
        self.chip.pins.write(False, OW, left)    # pins keep their state from one program to the next
        self.chip.set_input(OW, 1)
        self.chip.start()
        self.host = model.Host(self.chip, pop=pop, **host)
        self.devices, self.wire, self.start = devices, ow.Wire(*devices, rise=rise), speed
        self.taken, self.held, self.odd, self.t, self.low = [], [], [], 0, 0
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
        if op == isa.IN and not arg & 0x80 and first <= OW < first + count:
            self.taken.append(self.t - 2)
            bit = self.e.isr >> 7 if self.e.in_right else self.e.isr & 1
            if count == 1 and self.t >= 2 and bit != self.wire.level[self.t - 2]:
                self.odd.append(self.t)
        elif op == isa.JMP and arg >> 5 >= 6 and self.e.jmppin == OW:
            self.taken.append(self.t - 2)

    def _clock(self):
        pins, wire = self.chip.pins, self.wire
        self.chip.set_input(OW, wire.clock(pins.out >> OW & 1, pins.oe >> (OW - 8) & 1))
        if wire.chip[-1]:
            self.low += 1
            if self.e.stalled:
                self.held.append(self.t)
        else:
            self.low = 0
        self.host.clock()
        self.chip.clock()
        self.chip.trace.clear()
        self.t += 1

    def idle(self, clocks):
        for _ in range(clocks):
            self._clock()
        return self

    def go(self, *cmds, until=None):
        """Send these commands and run until nothing more can happen: the engine has been stalled,
        with no byte moving, for longer than the host takes to offer its next frame. until(bench)
        ends the run earlier."""
        e, host = self.e, self.host
        host.send(*cmds)
        seen, quiet, stalled = None, 0, 0
        while stalled <= 3 * host.frame + 8 and not (until and until(self)):
            self._clock()
            now = (len(e.tx), len(e.rx), len(host.tx), len(host.rx))
            quiet = quiet + 1 if now == seen else 0
            stalled = stalled + 1 if e.stalled and now == seen else 0
            seen = now
            if quiet > max(GIVE_UP * max(e.clkdiv, 1), LONG):
                fail(f"the program ran {quiet} clocks ({quiet // max(e.clkdiv, 1)} ticks) without taking or returning a byte"
                     f" and without waiting in a blocking PULL or PUSH: pc {e.pc}, the host popped {hexs(host.rx)},"
                     f" {len(host.tx)} bytes not yet pushed")
        return self

    def to(self, speed):
        """The host's change of speed while the engine waits in its PULL, as docs/isa-v1.md gives
        it: RUN = 0, the CLKDIV of that speed, RUN = 1, one host frame apart."""
        if self.e.status() != IDLE:
            fail(f"before the change of speed the engine is not waiting for a command with empty FIFOs: status"
                 f" 0x{self.e.status():02X}, pc {self.e.pc}")
        for reg, value in (("CTRL", 0), ("CLKDIV", clkdiv(speed)), ("CTRL", isa.CTRL_RUN)):
            self.idle(model.Host.FRAME)
            self.e.host_cfg(isa.CFG[reg], value)
        return self

    def times(self, speed):
        return ow.measure(self.wire.chip, self.taken, speed)


def hexs(data):
    return " ".join(f"{b:02X}" for b in data) or "nothing"


def tell(entry):
    """One entry of a device's log."""
    what, value = entry
    return f"{what} " + (" ".join(map(str, value)) if isinstance(value, tuple) else
                         f"{value:02X}" if type(value) is int else str(value))


def differ(name, got, want, one, sep):
    """A short line on two lists that differ: both when they are short, the first difference when they are long."""
    if max(len(got), len(want)) <= 12:
        return f"{name} {sep.join(map(one, got)) or 'nothing'}, expected {sep.join(map(one, want)) or 'nothing'}"
    i = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
    g = one(got[i]) if i < len(got) else "nothing"
    w = one(want[i]) if i < len(want) else "nothing more"
    before = f", after {sep.join(map(one, want[max(0, i - 3):i]))}" if i else ""
    return f"{name}: number {i + 1} is {g}, expected {w}{before} ({len(got)} in all, expected {len(want)})"


def popped(rx, plan):
    """-> a line on the bytes the host popped when they are not the plan's, or None. Every command pops one byte."""
    if rx == plan.rx:
        return None
    i = next((i for i, (g, w) in enumerate(zip(rx, plan.rx)) if g != w), min(len(rx), len(plan.rx)))
    if i == len(plan.rx):
        return f"the host popped {len(rx)} bytes for {len(plan.rx)} commands: number {i + 1} is {rx[i]:02X}"
    name = f"command {i + 1}, `{plan.names[i]}`"
    if i == len(rx):
        return f"{name}, popped nothing ({i} bytes came for {len(plan.rx)} commands) and has to pop {plan.rx[i]:02X}"
    return f"{name}, popped {rx[i]:02X} and has to pop {plan.rx[i]:02X}" + (f" (before it: {hexs(rx[max(0, i - 3):i])})" if i else "")


def findings(rx, wire, devices, plan, speed=STANDARD):
    """What is wrong with the bytes the host popped, the wire and the devices' logs, the most
    telling first. speed is the speed the run began at. -> a list of short lines. The chip tests
    use it for a run on the RTL."""
    wrong = [line for line in [popped(rx, plan)] if line]
    if wire.driven_high:
        wrong.append(f"the pad drove the wire high in {len(wire.driven_high)} clocks, from clock {wire.driven_high[0]}:"
                     " its level stays 0 and only its direction changes")
    for dev in devices:
        if dev.errors:
            more = f" (and {len(dev.errors) - 1} more)" if len(dev.errors) > 1 else ""
            wrong.append(f"the device at clock {dev.errors[0][1]}: {dev.errors[0][0]}{more}")
    seen = ow.decode(wire.level, speed)
    if seen != plan.wire:
        wrong.append(differ("on the wire", seen, plan.wire, str, ", "))
    for dev in devices:
        if dev.seen() != plan.log:
            wrong.append(differ("the device understood", dev.seen(), plan.log, tell, ", "))
    return wrong


def loose(b):
    """What is wrong with a bench whatever the commands were. -> a list of short lines"""
    wrong = []
    if b.held:
        wrong.append(f"the chip held the wire low while the engine waited for the host in a blocking PULL or PUSH:"
                     f" {len(b.held)} clocks from clock {b.held[0]}")
    if b.odd:
        wrong.append(f"the bench is wrong about the clock of the IN at clock {b.odd[0]}: that is Claude's to fix")
    if b.e.status() != IDLE or b.host.tx:
        wrong.append(f"at the end the engine is not waiting for a command with empty FIFOs: status 0x{b.e.status():02X},"
                     f" pc {b.e.pc}, {len(b.host.tx)} bytes not pushed")
    return wrong


def problems(b, plan):
    """Everything that is wrong with a finished run in the model. -> a list of short lines. A wire held
    low while the engine waited comes first: what the host popped and the device saw follows from it."""
    rest = loose(b)
    held = rest[:1] if b.held else []
    return held + findings(b.host.rx, b.wire, b.devices, plan, b.start) + rest[len(held):]


def check(b, plan, what):
    """Everything a finished run has to show, as one failure that names what is wrong."""
    wrong = problems(b, plan)
    if wrong:
        fail(f"{what}: " + "; ".join(wrong))


def test_program_header():
    """The file against the brief's requirements: .pin OW 13, .cfg SHIFT 3, a CLKDIV for standard speed
    that is not the overdrive one, 32 words or fewer, no WAIT."""
    prog = program()
    wrong = []
    if prog.pins.get("OW") != OW:
        wrong.append(f".pin OW 13 is needed, the file has {prog.pins}")
    if prog.cfg.get("SHIFT") != 3:
        wrong.append(f".cfg SHIFT 3 is needed (least significant bit first both ways), the file has {prog.cfg.get('SHIFT')}")
    if "CLKDIV" not in prog.cfg:
        wrong.append("no .cfg CLKDIV for standard speed")
    elif prog.cfg["CLKDIV"] == OVERDRIVE_CLKDIV:
        wrong.append(f"the file's CLKDIV and OVERDRIVE_CLKDIV are both {OVERDRIVE_CLKDIV}: the two speeds need two")
    if len(prog.words) > 32:
        wrong.append(f"{len(prog.words)} words, and the brief asks for one page: 32 or fewer")
    waits = [addr for addr, word in enumerate(prog.words) if isa.decode(word)[0] == isa.WAIT]
    if waits:
        wrong.append(f"word {waits[0]} is a WAIT: the program never waits for the wire")
    if wrong:
        fail("programs/onewire.s: " + "; ".join(wrong))


def test_before_the_first_command_the_wire_is_released():
    """After a chip reset and a start: nobody pulls, the pad's level is 0, the engine waits in its PULL."""
    b = Bench(device()).go()
    wrong = [f"the chip pulled the wire low at clock {b.wire.chip.index(True)}"] if any(b.wire.chip) else []
    if b.chip.pins.out >> OW & 1:
        wrong.append("the pad's level is 1: it stays 0")
    wrong += loose(b)
    if wrong:
        fail("after a start, before any command: " + "; ".join(wrong))


def test_a_pad_whose_level_an_earlier_program_left_at_1():
    """Pins keep their state from one program to the next, and a CLR does not touch them. A start with
    the pad released and its level left at 1, in overdrive: the pad is never driven high, so the
    program has set the level to 0 before it first pulled, and a reset, a byte written and a byte
    read come out right."""
    plan = Plan(OVERDRIVE).reset().write(0x33).read(0x23)
    b = Bench(device(speed=OVERDRIVE), speed=OVERDRIVE, left=1).go(*plan.cmds)
    check(b, plan, "a start with the pad released and its level left at 1 by an earlier program (the program sets the"
                   " level to 0 before it first pulls)")


def session(plan):
    """The session of the brief's table, added to a plan."""
    plan.reset().write(0x33).read(*ROM).reset().write(0xCC, 0xF0, 0x05, 0x00).read(0x15, 0x16)
    return plan.bits(3, 0x07, 1, 1, 1).bits(3, 0x07, 0, 1, 0)


def test_the_session_of_the_brief():
    plan = session(Plan())
    assert plan.cmds == [0, 8, 0x33, *[8, 0xFF] * 8, 0, 8, 0xCC, 8, 0xF0, 8, 0x05, 8, 0x00, 8, 0xFF, 8, 0xFF,       # the brief's table
                         3, 0x07, 3, 0x07]
    assert plan.rx == [0x80, 0x33, 0x23, 0xD4, 0xC3, 0xB2, 0xA1, 0x00, 0x00, 0x17, 0x80, 0xCC, 0xF0, 0x05, 0x00, 0x15, 0x16, 0xE0, 0x40]
    check(Bench(device()).go(*plan.cmds), plan, "the session of the brief at standard speed")


def test_overdrive_and_back():
    """A reset and 0x3C at standard speed, the change of speed with the engine waiting, and the
    brief's session in overdrive. Then the standard CLKDIV again and a reset, which is of standard
    length and brings the device back: it sends its ROM code at standard speed."""
    plan = Plan().reset().write(0x3C)
    fast = len(plan.cmds)
    slow = len(session(plan).cmds)
    plan.reset(STANDARD).write(0x33).read(*ROM[:2])
    dev = device()
    b = Bench(dev).go(*plan.cmds[:fast]).to(OVERDRIVE).go(*plan.cmds[fast:slow])
    if b.host.rx == plan.rx[:len(b.host.rx)] and not dev.errors:
        b.to(STANDARD).go(*plan.cmds[slow:])
    check(b, plan, "to overdrive with 0x3C, the session in overdrive, and back with a standard reset")
    if dev.speed != STANDARD:
        fail("after the reset at the standard CLKDIV the device is still in overdrive")


def timed(speed):
    """A run with every kind of stretch: a reset followed by a reset and by a slot, ones and zeros
    inside one command, commands back to back, slots in which the device sends ones and zeros, a
    slot followed by a reset, and a reset after the 0 that ends 0x33. The host pushes ahead, so
    each command is waiting when the one before it ends."""
    return Plan(speed).reset().reset().write(0xCC, 0xF0, 0x05, 0x00).read(0x15, 0x16).reset().write(0x33).reset()


def off(name, speed, least, most):
    """-> a line on a time that does not keep the table's limits with 50 ns to spare, or None."""
    lo, hi, what, _ = ow.TIMES[speed][name]
    if ow.spare(name, speed, least[0], most[0]) >= ow.MARGIN_NS:
        return None
    clocks, at = least if lo is not None and (least[0] - lo) * ow.CLOCK_NS < ow.MARGIN_NS else most
    needs = f"{in_us(lo)} us or more" if hi is None else f"{in_us(hi)} us or less" if lo is None else f"{in_us(lo)} to {in_us(hi)} us"
    return f"{name} at {speed} speed is {in_us(clocks)} us at clock {at} and needs {needs} with 50 ns to spare ({what})"


@pytest.mark.parametrize("speed", SPEEDS)
def test_the_eleven_times(speed):
    """The brief's timing table, measured on the chip's pulls and the clocks its INs took: the
    least and the most of each time, against the limits of onewire.TIMES with 50 ns to spare.
    The run has to be right as well. In overdrive the chip and the device start at that speed."""
    plan = timed(speed)
    b = Bench(device(speed=speed), speed=speed).go(*plan.cmds)
    wrong, found = problems(b, plan), b.times(speed)
    missing = [name for name in ow.TIMES[speed] if name not in found]
    lines = [line for line in (off(name, speed, *found[name]) for name in ow.TIMES[speed] if name in found) if line]
    if missing:
        lines.append(f"nothing to measure {', '.join(missing)} on at {speed} speed: no pull or no IN there")
    if lines or wrong:
        fail("; ".join(lines[:3] + ([f"and {len(lines) - 3} more times"] if len(lines) > 3 else []) + wrong[:1]))


def where(which, speed):
    """A corner of the device's windows in the brief's words."""
    t = {name: in_us(pair[SPEEDS.index(speed)]) for name, pair in ow.corner(which).items()}
    return (f"takes a bit {t['sample']} us after the falling edge, holds a 0 for {t['hold']} us, starts its presence pulse"
            f" {t['presence']} us after the wire is high and keeps it for {t['length']} us")


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("slow", [False, True], ids=["at once", "slow rise"])
def test_the_device_at_every_corner(speed, slow):
    """A reset, a byte written and a byte read with the device at each of the 16 corners of its four
    windows, on a wire that rises at once or as slowly as the brief allows: 3 us, 0.5 us in overdrive."""
    rise, bad = ow.RISE[speed] if slow else 0, []
    for which in CORNERS:
        plan = Plan(speed).reset().write(0x33).read(0x23)
        b = Bench(device(which, speed=speed), rise=rise, speed=speed).go(*plan.cmds)
        wrong = problems(b, plan)
        if wrong:
            bad.append(f"a device that {where(which, speed)}: " + "; ".join(wrong[:2]))
    if bad:
        fail(f"at {speed} speed with the wire rising in {in_us(rise)} us, {len(bad)} of the 16 corners fail. The first is {bad[0]}")


def test_commands_of_1_to_8_slots():
    """Nobody on the wire, in overdrive. For every n four data bytes: ones in the low n bits only,
    ones above them only, 0xA5 and 0x5A. The n looks land in the top n bits, the first lowest, and
    exactly the low n bits of the data byte reach the wire."""
    cmds, rx, bits = [], [], []
    for n in range(1, 9):
        keep = (1 << n) - 1
        for d in (keep, 0xFF & ~keep, 0xA5, 0x5A):
            cmds.append((n, d))
            rx.append((d & keep) << 8 - n)
            bits += [d >> k & 1 for k in range(n)]
    b = Bench(speed=OVERDRIVE).go(*[byte for cmd in cmds for byte in cmd])
    got, wrong = b.host.rx, []
    i = next((i for i, (g, w) in enumerate(zip(got, rx)) if g != w), None)
    if i is not None:
        n, d = cmds[i]
        wrong.append(f"`{n} {d:02X}` popped {got[i]:02X} and has to pop {rx[i]:02X}: the {n} looks go into the top {n} bits,"
                     " the first look lowest, and the rest is 0")
    elif len(got) != len(rx):
        wrong.append(f"{len(got)} bytes popped for {len(rx)} commands")
    seen = ow.decode(b.wire.level, OVERDRIVE)
    on_wire = ow.slot_bits(seen)
    faults = [str(item) for item in seen if isinstance(item, ow.Error)]
    if faults:
        wrong.append(faults[0])
    elif on_wire != bits:
        k = next((k for k, (g, w) in enumerate(zip(on_wire, bits)) if g != w), min(len(on_wire), len(bits)))
        wrong.append(f"{len(on_wire)} slots on the wire and the commands have {len(bits)}; slot {k + 1} is"
                     f" {'missing' if k >= len(on_wire) else 'a ' + str(on_wire[k])}"
                     + (f" and has to be a {bits[k]}" if k < len(bits) else " and one too many"))
    wrong += loose(b)
    if wrong:
        fail("commands of 1 to 8 slots with nobody on the wire, in overdrive: " + "; ".join(wrong))


def ask(b, *cmd):
    """One command, and the byte it pops."""
    n = len(b.host.rx)
    b.go(*cmd, until=lambda b: len(b.host.rx) > n)
    if len(b.host.rx) == n:
        fail(f"in the search, command `{hexs(cmd)}` popped nothing: {len(b.host.rx)} bytes so far, pc {b.e.pc}")
    return b.host.rx[-1]


def search(b):
    """Every ROM code on the wire, by the search of Maxim's application note 187, with the brief's
    commands: `2 03` for the bit the devices send and its complement, `1 b` for the bit the host
    goes on with. Where they differ it takes the 0 first and the 1 the next time round."""
    found, fork, rom = [], -1, [0] * 64
    while len(found) < 8:
        got = [ask(b, 0), ask(b, 8, ow.SEARCH_ROM)]
        if got != [ow.PRESENT, ow.SEARCH_ROM]:
            fail(f"a search begins with `0` and `8 F0`, which pop 80 F0: they popped {hexs(got)}")
        last, fork = fork, -1
        for k in range(64):
            pair = ask(b, 2, 0x03) >> 6
            if pair == 3:
                fail(f"in the search for device {len(found) + 1}, `2 03` popped C0 at bit {k} of the ROM code: no device sent it")
            if pair in (1, 2):
                rom[k] = pair & 1
            else:
                rom[k] = rom[k] if k < last else int(k == last)
                if not rom[k]:
                    fork = k
            ask(b, 1, rom[k])
        found.append(bytes(sum(rom[8 * i + k] << k for k in range(8)) for i in range(8)))
        if fork < 0:
            break
    return found


def test_a_search_finds_three_devices():
    """Three devices at different corners on one slow wire, in overdrive. Two serial numbers differ
    in one bit, bit 40 of the ROM code, and the third is another family. The host code above has
    to come back with the three codes, and each device has to be the one left once."""
    roms = [ROM, ow.rom_code(0x23, 0x0001A1B2C3D4), ow.rom_code(0x28, 0x00000054A3F1)]
    devs = [Device(rom, speed=OVERDRIVE, **ow.corner(which)) for rom, which in zip(roms, ("elel", "lele", "mmmm"))]
    b = Bench(*devs, rise=ow.RISE[OVERDRIVE], speed=OVERDRIVE)
    found = search(b)
    b.go()
    wrong = []
    if sorted(found) != sorted(roms):
        wrong.append(f"it found {', '.join(rom.hex().upper() for rom in found)} and the wire has"
                     f" {', '.join(rom.hex().upper() for rom in roms)}")
    wrong += [f"the device at clock {dev.errors[0][1]}: {dev.errors[0][0]}" for dev in devs if dev.errors][:1]
    left = [dev.log.count(("selected", True)) for dev in devs]
    if left != [1, 1, 1]:
        wrong.append(f"each device has to be the one left by a search once: they were {left} times")
    if b.wire.driven_high:
        wrong.append(f"the pad drove the wire high at clock {b.wire.driven_high[0]}")
    wrong += loose(b)
    if wrong:
        fail("a search over three devices in overdrive: " + "; ".join(wrong))


@pytest.mark.parametrize("speed", SPEEDS)
def test_nobody_on_the_wire(speed):
    """A reset pops C0 and `8 A5` pops A5. The program does not wait for anybody."""
    plan = Plan(speed, device=False).reset().write(0xA5).reset()
    check(Bench(speed=speed).go(*plan.cmds), plan, f"nobody on the wire, at {speed} speed")


@pytest.mark.parametrize("speed", SPEEDS)
def test_the_wire_stuck_low(speed):
    """A reset pops 00 and every slot reads 0. The chip still makes every pulse: two reset pulses
    and eleven slots, with the times it always has."""
    cmds, rx = [0, 8, 0xA5, 3, 0x07, 0], [0x00, 0x00, 0x00, 0x00]
    b = Bench(speed=speed)
    b.wire.stuck = True
    b.go(*cmds)
    wrong = [] if b.host.rx == rx else [f"`0`, `8 A5`, `3 07`, `0` popped {hexs(b.host.rx)} and have to pop {hexs(rx)}"]
    free = Bench(speed=speed).go(*cmds)
    pulls, same = ow.spans(b.wire.chip), ow.spans(free.wire.chip)
    if pulls != same:
        wrong.append(f"the chip pulled {len(pulls)} times and on a free wire {len(same)} times, or not for the same clocks:"
                     " the program never waits for the wire")
    wrong += loose(b)
    if wrong:
        fail(f"the wire stuck low, at {speed} speed: " + "; ".join(wrong))


def lows(b, speed):
    """The chip's three low times in a run, each as (the least, the most) in clocks."""
    return {name: (least[0], most[0]) for name, (least, most) in b.times(speed).items()
            if name in ("reset_low", "one_low", "zero_low")}


def same_lows(b, plan, what):
    """A run's low times against those of the same commands with the host keeping up."""
    usual = Bench(device(speed=OVERDRIVE), speed=OVERDRIVE).go(*plan.cmds)
    got, want = lows(b, OVERDRIVE), lows(usual, OVERDRIVE)
    if got != want:
        name = next(name for name in want if got.get(name) != want[name])
        fail(f"{what}: {name} is {' to '.join(map(in_us, got.get(name, ())))} us, and with the host keeping up"
             f" {' to '.join(map(in_us, want[name]))} us. No low time may change with the host")


def test_a_host_that_is_late_with_every_byte():
    """A host frame every 8000 clocks, 160 us, in overdrive: the engine waits before every byte.
    Nothing is lost, the wire is released while it waits, and no low time changes."""
    plan = timed(OVERDRIVE)
    b = Bench(device(speed=OVERDRIVE), speed=OVERDRIVE, frame=8000).go(*plan.cmds)
    check(b, plan, "a host with a frame every 8000 clocks, in overdrive")
    same_lows(b, plan, "a host with a frame every 8000 clocks")


def test_the_host_pops_nothing_until_the_rx_fifo_is_full():
    """19 commands in overdrive, so 19 bytes for an RX FIFO of 16. The engine waits in the PUSH of
    the seventeenth with the wire released. That command is `8 33`, whose last slot writes a 0: a
    program that lets go only after its PUSH is still pulling there. When the host starts to pop,
    every byte arrives."""
    plan = Plan(OVERDRIVE).reset().write(0xCC, 0xF0, 0x00, 0x00).read(*MEMORY[:10]).reset().write(0x33).read(*ROM[:2])
    assert len(plan.rx) == isa.FIFO_DEPTH + 3 and plan.names[isa.FIFO_DEPTH] == "8 33"      # the seventeenth command
    b = Bench(device(speed=OVERDRIVE), speed=OVERDRIVE, pop=False).go(*plan.cmds)
    held = list(b.e.rx)
    if held != plan.rx[:isa.FIFO_DEPTH] or b.e.status() & isa.ST_RX_OVF or not b.e.stalled:
        fail(f"the host pops nothing: the RX FIFO should hold the first {isa.FIFO_DEPTH} bytes and the engine wait in a PUSH."
             f" It holds {hexs(held)}, RX_OVF is {int(bool(b.e.status() & isa.ST_RX_OVF))}, status 0x{b.e.status():02X}")
    b.host.pop = True
    b.go()
    check(b, plan, "19 commands, the host popping only after the RX FIFO was full")
    same_lows(b, plan, "the host popping only after the RX FIFO was full")


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("cut", ["a reset pulse", "the low of a 0"])
def test_a_clr_in_the_middle_of(cut, speed):
    """A CLR when the chip has pulled for half the shortest reset pulse, or half the shortest low of
    a 0. Four ticks later the wire is released and stays so, the engine waits for a command, and a
    reset and a read of the ROM code work. What the device makes of the pulse that was cut off
    does not count: its errors count again from the end of the next reset pulse."""
    dev = device(speed=speed)
    b = Bench(dev, speed=speed)
    first = Plan(speed).reset()
    check(b.go(*first.cmds), first, "before the CLR")
    cmd, deep = (ow.RESET, ow.TIMES[speed]["reset_low"][0] // 2) if cut == "a reset pulse" else ([8, 0x00], ow.TIMES[speed]["zero_low"][0] // 2)
    b.go(*cmd, until=lambda b: b.low >= deep)
    what = f"a CLR {in_us(deep)} us into {cut} at {speed} speed"
    if b.low < deep:
        fail(f"{what}: the chip never pulled that long after `{hexs(cmd)}`")
    clr, ticks, got = b.t, 4 * max(clkdiv(speed), 1), len(b.host.rx)
    b.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    b.idle(ticks + 1).go()
    wrong = []
    if any(b.wire.chip[clr + ticks:]):
        still = len(b.wire.chip) - 1 - b.wire.chip[::-1].index(True) - clr
        wrong.append(f"the chip still pulled the wire low {still} clocks after the CLR: 4 ticks are {ticks} clocks")
    if b.e.status() != IDLE:
        wrong.append(f"after the CLR the engine is not waiting for a command: status 0x{b.e.status():02X}, pc {b.e.pc}")
    after = Plan(speed).reset().write(0x33).read(*ROM[:2])
    b.go(*after.cmds)
    rx = b.host.rx[got:]
    wrong += [line for line in [popped(rx, after)] if line]
    again = next((fall for fall, _, _ in dev.resets if fall >= clr), None)
    if again is None:
        wrong.append("the device saw no reset pulse after the CLR")
    else:
        end = again + next(low for fall, low, _ in dev.resets if fall == again)
        counted = [(text, t) for text, t in dev.errors if not clr <= t <= end]
        if counted:
            wrong.append(f"the device at clock {counted[0][1]}: {counted[0][0]}")
        seen = ow.decode(b.wire.level[again - 1:], speed)
        if seen != after.wire:
            wrong.append(differ("on the wire from the reset on", seen, after.wire, str, ", "))
        if dev.seen()[-len(after.log):] != after.log:
            wrong.append(differ("the device understood", dev.seen()[-len(after.log):], after.log, tell, ", "))
    if b.wire.driven_high:
        wrong.append(f"the pad drove the wire high at clock {b.wire.driven_high[0]}")
    if b.odd or b.e.status() != IDLE or b.host.tx:
        wrong += loose(b)[-1:]
    if wrong:
        fail(f"{what} (clock {clr}), then `0`, `8 33`, `8 FF`, `8 FF`: " + "; ".join(wrong))
