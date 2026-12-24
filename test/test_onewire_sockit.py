"""programs/onewire.s on the chip against a 1-Wire device that nobody here
wrote: the slave model of sockit_owm in Verilog (test/sockit_owm/, LGPL 3,
see the README.md there), on the wire of test/tb_onewire.v. Written by
Claude (docs/ai-use.md); the program is Jamie's. While the program is not
written, every test here is skipped. The overdrive CLKDIV and written() come
from tests/test_onewire.py, the host's rounds from test_onewire_chip.py.

The model is a link layer and nothing more. At every falling edge of the
wire it pulls low for its one time, TS, when it has a 0 to send, looks at
the wire TS after the edge, and takes a low that is still there after 8 TS
for a reset pulse, which it answers TS after the wire rises with a presence
pulse of 4 TS. It has no ROM code, no memory and no commands: the bit it
sends is the test's, set on dat_r before each slot, and the test reads the
level it found, which the model shows once the wire is high again. So the
bytes here are plain bytes and not a 1-Wire session, and the model goes to
overdrive when the test sets its ovd input. With TS = 15, 30 and 60 us it is
a device at the early end, in the middle and at the late end of the data
sheets' windows. In overdrive its times are TS / 8 with TS = 16, 30 and 48:
2, 3.75 and 6 us. That scaling is the model's own and not a data sheet's.
The wire of this bench rises at once.

Expected values are the protocol's: the wire is low when anybody pulls, the
host pops what the wire showed when the program looked, and the device has
to find at its own look what the chip wrote. Every test also wants, on every
clock, a wire that is 0 or 1 and a pad that never drives high.

Run from test/:   make UNIT=onewire
"""
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_onewire_chip import QUIET, SKIP, Rounds, brief, program, pulses, stop
from mockingbird import isa
from mockingbird import onewire as ow
from mockingbird.onewire import OVERDRIVE, STANDARD

# The model's instances in test/tb_onewire.v at each speed: the bit of dev_ena, and how long after the falling
# edge it looks at the wire, in ns. The middle one is the same instance at both speeds.
DEVICES = {STANDARD: {"early": (0, 15000), "middle": (1, 30000), "late": (2, 60000)},
           OVERDRIVE: {"early": (3, 2000), "middle": (1, 3750), "late": (4, 6000)}}
NAMES = list(DEVICES[STANDARD])
AFTER = 305                             # ns the test waits after the model's look: that ends between two clock edges
SETTLE = 5                              # ns after a clock edge at which the test reads what that edge changed
WRITTEN = [0x00, 0xFF, 0xA5, 0x3C]      # bytes the chip writes and the device has to find on the wire
GIVEN = [0xC5, 0x3A]                    # bytes the test gives the device and the host has to pop


class Script:
    """Host commands for the link-layer model and what they have to give: .cmds, .rx and .names as in the
    Plan of tests/test_onewire.py, and per slot .send (the bit the test gives the model; with a 1 it only
    listens), .write (the bit the chip writes), .take (the level the model has to find when it looks) and
    .slot (which slot of which command it is). .resets counts the reset commands."""

    def __init__(self):
        self.cmds, self.rx, self.names, self.resets = [], [], [], 0
        self.send, self.write, self.take, self.slot = [], [], [], []

    def reset(self, answered=True):
        self.cmds.append(0)
        self.rx.append(ow.PRESENT if answered else ow.NOBODY)
        self.names.append("0")
        self.resets += 1
        return self

    def slots(self, n, d, sends=0xFF):
        """n slots that write the low n bits of d while the model sends the low n bits of sends. A 0 wins
        on the wire, for the program's look and for the model's."""
        wire = [d >> k & sends >> k & 1 for k in range(n)]
        self.cmds += [n, d]
        self.rx.append(sum(bit << 8 - n + k for k, bit in enumerate(wire)))
        self.names.append(f"{n} {d:02X}")
        self.send += [sends >> k & 1 for k in range(n)]
        self.write += [d >> k & 1 for k in range(n)]
        self.take += wire
        self.slot += [f"slot {k + 1} of command {len(self.names)}, `{n} {d:02X}`" for k in range(n)]
        return self


class Seen:
    """The bench's watch vector, one entry per clock: .chip (the chip pulls) and .level (the wire), and the
    clocks in .high (the pad drives high) and .unknown (the wire is neither 0 nor 1)."""

    def __init__(self):
        self.chip, self.level, self.high, self.unknown = [], [], [], []


async def watch(dut, seen):
    while True:
        await FallingEdge(dut.clk)
        value = dut.watch.value
        if not value.is_resolvable:
            stop(f"clock {len(seen.chip)}: the pad's level or its direction is X ({value})")
        v, t = int(value), len(seen.chip)
        seen.chip.append(bool(v & 1))
        seen.level.append(v >> 1 & 1)
        if v >> 2 & 1:
            seen.high.append(t)
        if v >> 3 & 1:
            seen.unknown.append(t)


class Served:
    """What the test does for the model above its link layer. send has the bit for each slot to come.
    speed and look, the ns from the falling edge to the model's look, follow the test. .took collects the
    level the model found in each slot, None when that was neither 0 nor 1, and .resets counts the chip's
    pulls that were reset pulses: nearer to the shortest reset pulse of the brief than to its longest 0."""

    def __init__(self, dut, send, speed, look):
        self.dut, self.send, self.speed, self.look, self.took, self.resets = dut, send, speed, look, [], 0
        dut.dat_r.value = send[0] if send else 1

    async def run(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.chip_pulls)
            fell = get_sim_time("ns")
            await Timer(self.look + AFTER, "ns")              # the model has looked
            if int(dut.chip_pulls.value):                     # it shows what it found when the wire is high again
                await FallingEdge(dut.chip_pulls)
            lim, low = ow.TIMES[self.speed], get_sim_time("ns") - fell
            if 2 * low > (lim["zero_low"][1] + lim["reset_low"][0]) * ow.CLOCK_NS:
                self.resets += 1                              # the bit on dat_r stays for the slot after it
                continue
            await Timer(SETTLE, "ns")
            found = str(dut.dat_w.value)
            self.took.append(int(found) if found in ("0", "1") else None)
            n = len(self.took)
            dut.dat_r.value = self.send[n] if n < len(self.send) else 1


async def bench(dut, speed, name, script):
    """The chip reset, the program loaded and stopped with that speed's CLKDIV, and the model's instance of
    that name on the wire at that speed. -> (the host port driver, what is seen, the rounds, what is served)"""
    prog = program()
    host = await reset(dut)
    bit, look = DEVICES[speed][name]
    dut.ovd.value = int(speed == OVERDRIVE)
    dut.dev_ena.value = 1 << bit
    await host.load(prog, **({"CLKDIV": brief.OVERDRIVE_CLKDIV} if speed == OVERDRIVE else {}))
    await host.cfg("CTRL", isa.CTRL_CLR)
    seen, served = Seen(), Served(dut, script.send, speed, look)
    cocotb.start_soon(watch(dut, seen))
    cocotb.start_soon(served.run())
    return host, seen, Rounds(host, (seen.chip, seen.level), pulses(script.cmds), len(script.rx), QUIET[speed]), served


def check(what, seen, link, served, script):
    """One failure for everything a finished run has to show."""
    wrong = [line for line in [brief.popped(link.popped, script)] if line]
    if seen.high:
        wrong.append(f"the pad drove the wire high in {len(seen.high)} clocks, from clock {seen.high[0]}: its level stays 0"
                     " and only its direction changes")
    if seen.unknown:
        wrong.append(f"the wire was neither 0 nor 1 in {len(seen.unknown)} clocks, from clock {seen.unknown[0]}")
    if served.resets != script.resets:
        wrong.append(f"the chip made {served.resets} reset pulses for {script.resets} reset commands")
    k = next((k for k, (got, want) in enumerate(zip(served.took, script.take)) if got != want), None)
    if k is not None:
        found = {0: "low", 1: "high", None: "neither low nor high"}[served.took[k]]
        wrong.append(f"in {script.slot[k]}, the device found the wire {found} when it looked, {served.look / 1000:g} us after"
                     f" the falling edge: the chip writes a {script.write[k]} there and the device sends a {script.send[k]}")
    elif len(served.took) != len(script.take):
        wrong.append(f"the device saw {len(served.took)} slots and the commands have {len(script.take)}")
    if wrong:
        stop(f"{what}: " + "; ".join(wrong))


async def a_session(dut, speed, name):
    """A reset that the device answers; 0x00, 0xFF, 0xA5 and 0x3C written; 0xC5 and 0x3A read; three slots
    that write 1, 1, 0 while the device sends 0, 1, 1, so the wire shows 0, 1, 0; a second reset. Those are
    sixteen bytes, one round. Then the device is taken off the wire and a reset finds nobody."""
    script = Script().reset()
    for byte in WRITTEN:
        script.slots(8, byte)
    for byte in GIVEN:
        script.slots(8, 0xFF, byte)
    script.slots(3, 0x03, 0x06).reset()
    with_device = len(script.cmds)
    script.reset(answered=False)
    assert script.rx == [0x80, 0x00, 0xFF, 0xA5, 0x3C, 0xC5, 0x3A, 0x40, 0x80, 0xC0] and with_device == isa.FIFO_DEPTH
    what = f"the {name} device at {speed} speed, which looks at the wire {DEVICES[speed][name][1] / 1000:g} us after the falling edge"
    host, seen, link, served = await bench(dut, speed, name, script)
    await link.send(script.cmds[:with_device], f"{what}, the session")
    dut.dev_ena.value = 0
    await link.send(script.cmds[with_device:], f"{what}, a reset with no device on the wire")
    check(what, seen, link, served, script)
    dut._log.info(f"{what}: {len(script.take)} slots and {script.resets} resets right, {len(link.popped)} bytes popped")


# The timeouts outlast the message for a stuck round, which comes 5.12 ms after the last pin moved at standard
# speed and 0.64 ms in overdrive.
@cocotb.test(skip=SKIP, timeout_time=24, timeout_unit="ms")
@cocotb.parametrize(device=NAMES)
async def a_session_at_standard_speed(dut, device):
    """a_session() with the model at TS = 15, 30 and 60 us."""
    await a_session(dut, STANDARD, device)


@cocotb.test(skip=SKIP, timeout_time=5, timeout_unit="ms")
@cocotb.parametrize(device=NAMES)
async def a_session_in_overdrive(dut, device):
    """a_session() with the overdrive CLKDIV and the model at 2, 3.75 and 6 us."""
    await a_session(dut, OVERDRIVE, device)


@cocotb.test(skip=SKIP, timeout_time=8, timeout_unit="ms")
async def from_standard_speed_to_overdrive_in_one_run(dut):
    """A reset and 0x3C at standard speed with the middle device. Then the engine stopped, the overdrive
    CLKDIV, the model's ovd input set, and in overdrive a reset, 0xA5 written and 0x3A read."""
    script = Script().reset().slots(8, ow.OD_SKIP_ROM)
    standard = len(script.cmds)
    script.reset().slots(8, 0xA5).slots(8, 0xFF, 0x3A)
    assert script.rx == [0x80, 0x3C, 0x80, 0xA5, 0x3A]
    what = "the middle device, standard speed and then overdrive"
    host, seen, link, served = await bench(dut, STANDARD, "middle", script)
    await link.send(script.cmds[:standard], f"{what}, a reset and 0x3C at standard speed")
    await host.cfg("CLKDIV", brief.OVERDRIVE_CLKDIV)          # the engine is stopped: this is the recipe of docs/isa-v1.md
    dut.ovd.value = 1
    link.quiet, served.speed, served.look = QUIET[OVERDRIVE], OVERDRIVE, DEVICES[OVERDRIVE]["middle"][1]
    await link.send(script.cmds[standard:], f"{what}, a reset and two bytes in overdrive")
    check(what, seen, link, served, script)
    dut._log.info(f"{what}: {len(script.take)} slots and {script.resets} resets right, {len(link.popped)} bytes popped")
