"""programs/jtag.s on the chip against a TAP that nobody here wrote: the JTAG
debug transport module of Hazard3 (test/hazard3/, Apache-2.0, see the
README.md there), on the four wires of test/tb_jtag.v. Written by Claude, like
the program; see docs/ai-use.md. The sessions are built with jtag.Session.

The module is the TAP of a RISC-V debug transport: instruction 0x01 is IDCODE,
0x10 DTMCS and 0x11 DMI, and every other one is BYPASS. Behind its bus port
the bench has a stand-in for a debug module, sixteen registers that count
their reads and writes. Expected values come from IEEE 1149.1 (the states,
IDCODE after a reset, BYPASS), from the RISC-V External Debug Support
specification, version 0.13.2 (riscv-debug-spec, branch release,
xml/jtag_registers.xml: the fields of dtmcs and dmi), and in one place from
the module's own source: in Capture-IR it loads the instruction it holds,
where the standard asks for a fixed pattern that ends in 01. So an
instruction scan returns the instruction before it, and 0x01 after a reset.
After a write the specification leaves the data of the next scan open, so
only its status is checked there.

Every test runs at the program's CLKDIV 1 and at CLKDIV 2, with the module's
TDO at the falling edge of TCK and late: 30 ns at CLKDIV 1 and 110 ns at
CLKDIV 2, each inside what tests/test_jtag.py measures (less than 40 and less
than 120 ns). One more test has TDO 50 ns late at CLKDIV 1, outside, and wants
exactly the wrong bits the model gives there. The host pushes a byte and pops
a byte in turn. On every clock TDO on the wire has to be 0 or 1, from the
module's reset on, and at every rising edge of TCK the module's own TAP state
has to be the one the session means.

Where sigrok-cli is installed, sigrok's jtag decoder reads the wires of the
DTMCS test, and the two bit strings it prints for each of the four scans are
in a table below: a decoder from outside finds 0x4071 in what a TAP from
outside sends, clocked by the program. It takes the wires at the rising edge
of TCK and checks no time.

Run from test/:   make UNIT=jtag
"""
import subprocess
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, isa, jtag

PROG = Path(__file__).resolve().parents[1] / "programs" / "jtag.s"
SKIP = not PROG.exists()
IDCODE = 0xDEADBEEF                     # the parameter test/tb_jtag.v gives the module
IR_IDCODE, IR_DTMCS, IR_DMI, IR_BYPASS = 0x01, 0x10, 0x11, 0x1F
DTMCS = 0x00004071                      # version 1, abits 7, dmistat 0, idle 4: see dtmcs_field_by_field
VARIANTS = [(1, 0), (1, 30), (2, 0), (2, 110)]      # (CLKDIV, ns from the falling edge of TCK to TDO on the wire)
STATES = list(jtag.NEXT)                # the module numbers its states in this order: 0 Test-Logic-Reset, 15 Update-IR
NOP, READ, WRITE = 0, 1, 2              # dmi.op as the debugger writes it; read back, 0 is success
RESTS = 8                               # idle cycles after a scan that starts a DMI operation; the module's hint in dtmcs is 4
STATUS, DATA = 3, (1 << 34) - 1         # which bits of a DMI scan are checked: the status is bits 1:0, the data 33:2
PATTERN = 0b1011001110001011
# What sigrok prints for the scans of dtmcs_field_by_field: the bits most significant first, as hex, and the length.
SAYS = ["IR TDI: 10000 (0x10), 5 bits", "IR TDO: 00001 (0x1), 5 bits",
        "DR TDI: " + 32 * "0" + " (0x0), 32 bits", "DR TDO: 00000000000000000100000001110001 (0x4071), 32 bits",
        "IR TDI: 10001 (0x11), 5 bits", "IR TDO: 10000 (0x10), 5 bits",
        "DR TDI: " + 48 * "0" + "1 (0x1), 49 bits", "DR TDO: 00000001" + 41 * "0" + " (0x20000000000), 49 bits"]


def stop(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def dmi(op, addr=0, data=0):
    """A value for the 41-bit DMI register: address in bits 40:34, data in 33:2, op in 1:0."""
    return addr << 34 | data << 2 | op


class Seen:
    """Per clock: .tck, .tdi, .tms and .tdo on the wires and .state, the module's TAP state. .unknown lists
    the clocks with TDO neither 0 nor 1."""

    def __init__(self):
        self.tck, self.tdi, self.tms, self.tdo, self.state, self.unknown = [], [], [], [], [], []


async def watch(dut, seen):
    while True:
        await FallingEdge(dut.clk)
        value = dut.watch.value
        if not value.is_resolvable:
            stop(f"clock {len(seen.tck)}: TCK, TMS, TDI or the module's TAP state is X ({value})")
        v = int(value)
        if v >> 4 & 1:
            seen.unknown.append(len(seen.tck))
        for bit, line in enumerate((seen.tck, seen.tdi, seen.tms, seen.tdo)):
            line.append(v >> bit & 1)
        seen.state.append(v >> 5)


async def trst(dut):
    """A falling edge on trst_n, two clocks low."""
    dut.trst_n.value = 0
    await ClockCycles(dut.clk, 2)
    dut.trst_n.value = 1
    await ClockCycles(dut.clk, 2)


async def bench(dut, div, delay):
    """The chip reset, the module reset through trst_n with its TDO delay ns late, the program loaded with
    this CLKDIV and running. -> (the host port driver, what is seen from here on)"""
    host = await reset(dut)
    dut.tdo_delay.value = delay
    dut.trst_n.value = 1
    await ClockCycles(dut.clk, 1)
    await trst(dut)
    await host.load(asm.assemble(PROG.read_text()), CLKDIV=div)
    seen = Seen()
    cocotb.start_soon(watch(dut, seen))
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    return host, seen


async def send(host, s, what):
    """Push the bytes of a Session and pop one for each, in turn. -> the TDO samples"""
    got = []
    for k, byte in enumerate(s.bytes()):
        if not await host.push(byte):
            stop(f"{what}: the host port refused byte {k}: the TX FIFO is full, the engine does not take bytes")
        got.append(await host.pop())
        if got[-1] is None:
            stop(f"{what}: no byte came back for byte {k} of {len(s.pairs) // 4}, one host frame after it was pushed")
    return jtag.unpack(got)


def check(what, div, delay, seen, sent, want):
    """One failure for everything a finished run has to show. sent: (Session, its TDO samples) in order.
    want: for every scan in order (its name, what it shifts out, the bits of that which are checked)."""
    wrong = []
    scans = [(kind, n, value) for s, tdo in sent for (kind, _, n), value in zip(s.scans, s.read(tdo))]
    assert len(scans) == len(want), f"{len(scans)} scans and {len(want)} expected values"
    for (kind, n, got), (name, value, mask) in zip(scans, want):
        if got & mask != value & mask:
            wrong.append(f"{name} ({kind} scan, {n} bits) returned {got & mask:#x}, not {value & mask:#x}")
    states = [seen.state[t] for t in jtag.edges(seen.tck, 1)]
    meant = [STATES.index(state) for s, _ in sent for state in s.states]
    if states != meant:
        k = next((k for k, pair in enumerate(zip(states, meant)) if pair[0] != pair[1]), min(len(states), len(meant)))
        wrong.append(f"the module saw {len(states)} rising edges of TCK for {len(meant)} cycles; after cycle {k} it is in"
                     f" {STATES[(states + [0])[k]]} and the session means {STATES[(meant + [0])[k]]}")
    if seen.unknown:
        wrong.append(f"TDO was X in {len(seen.unknown)} clocks, from clock {seen.unknown[0]}")
    if wrong:
        stop(f"{what}, CLKDIV {div}, TDO {delay} ns after TCK falls: " + "; ".join(wrong))


@cocotb.test(skip=SKIP, timeout_time=4, timeout_unit="ms")
@cocotb.parametrize((("div", "delay"), VARIANTS))
async def idcode_after_a_reset_through_tms_and_through_trst_n(dut, div, delay):
    """IDCODE is the data register after five cycles with TMS high. With DTMCS selected a data scan
    returns DTMCS; five cycles with TMS high make it IDCODE again, and so does a pulse on trst_n."""
    host, seen = await bench(dut, div, delay)
    one = jtag.Session().reset().idle().dr(0, 32).ir(IR_DTMCS).dr(0, 32).reset().idle().dr(0, 32).ir(IR_DTMCS).dr(0, 32)
    first = await send(host, one, "IDCODE after a TMS reset")
    await trst(dut)
    two = jtag.Session(jtag.RESET).idle().dr(0, 32)
    second = await send(host, two, "IDCODE after trst_n")
    full = (1 << 32) - 1
    check("IDCODE after each reset", div, delay, seen, [(one, first), (two, second)], [
        ("IDCODE after the TMS reset", IDCODE, full), ("the first instruction scan", IR_IDCODE, 31), ("DTMCS", DTMCS, full),
        ("IDCODE after the second TMS reset", IDCODE, full), ("the instruction scan after it", IR_IDCODE, 31),
        ("DTMCS again", DTMCS, full), ("IDCODE after trst_n", IDCODE, full)])
    dut._log.info(f"Hazard3 gave its IDCODE after both kinds of reset, CLKDIV {div}, TDO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=2, timeout_unit="ms")
@cocotb.parametrize((("div", "delay"), VARIANTS))
async def instruction_scans_return_the_instruction_before(dut, div, delay):
    """Six instruction scans. The module captures the instruction it holds, so the first returns 0x01,
    the IDCODE instruction a reset leaves, and each later one the instruction of the scan before."""
    host, seen = await bench(dut, div, delay)
    sent = [IR_DTMCS, IR_DMI, IR_BYPASS, IR_IDCODE, 0x05, IR_DTMCS]
    s = jtag.Session().reset().idle()
    for instruction in sent:
        s.ir(instruction)
    tdo = await send(host, s, "six instruction scans")
    check("six instruction scans", div, delay, seen, [(s, tdo)],
          [(f"the instruction scan that loads {new:#04x}", old, 31) for old, new in zip([IR_IDCODE] + sent, sent)])
    dut._log.info(f"Hazard3 returned the instruction before in six instruction scans, CLKDIV {div}, TDO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=2, timeout_unit="ms")
@cocotb.parametrize((("div", "delay"), VARIANTS))
async def dtmcs_field_by_field(dut, div, delay):
    """dtmcs as the debug specification 0.13.2 lays it out: version (bits 3:0) is 1, abits (9:4) is 7,
    dmistat (11:10) is 0, idle (14:12) is 4, and every other bit reads 0. abits is then checked on the
    wire: the DMI register has abits + 34 bits, so a single 1 pushed into it comes out 41 cycles later."""
    host, seen = await bench(dut, div, delay)
    s = jtag.Session().reset().idle().ir(IR_DTMCS).dr(0, 32).ir(IR_DMI).dr(1, 41 + 8)
    tdo = await send(host, s, "DTMCS")
    value = s.read(tdo)[1]
    fields = dict(version=(value & 15, 1), abits=(value >> 4 & 63, 7), dmistat=(value >> 10 & 3, 0), idle=(value >> 12 & 7, 4),
                  others=(value & ~0x7FFF, 0))
    wrong = [f"{name} is {got}, not {want}" for name, (got, want) in fields.items() if got != want]
    if wrong:
        stop(f"dtmcs reads {value:#010x}, CLKDIV {div}, TDO {delay} ns after TCK falls: " + "; ".join(wrong))
    check("DTMCS and the length of DMI", div, delay, seen, [(s, tdo)], [
        ("the instruction scan to DTMCS", IR_IDCODE, 31), ("DTMCS", DTMCS, (1 << 32) - 1),
        ("the instruction scan to DMI", IR_DTMCS, 31), ("the 1 pushed through DMI, in bit 41", 1 << 41, 0xFF << 41 | STATUS)])
    if SIGROK:
        vcd = write_vcd(f"sigrok_jtag_hazard3_{div}_{delay}", tck=seen.tck, tms=seen.tms, tdi=seen.tdi, tdo=seen.tdo)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms",
                              "-A", "jtag=bitstring-tdi:bitstring-tdo"], capture_output=True, text=True, timeout=60)
        said = [line.removeprefix("jtag-1: ") for line in run.stdout.splitlines()]
        if (said, run.stderr) != (SAYS, ""):
            k = next((k for k, pair in enumerate(zip(said, SAYS)) if pair[0] != pair[1]), min(len(said), len(SAYS)))
            stop(f"sigrok's jtag decoder printed {len(said)} lines for DTMCS at CLKDIV {div}, TDO {delay} ns late, and the table"
                 f" has {len(SAYS)}; line {k} is {(said + ['nothing'])[k]!r}, not {(SAYS + ['nothing'])[k]!r}; stderr: {run.stderr!r}")
    dut._log.info(f"Hazard3's dtmcs is {value:#010x} and its DMI register has 41 bits, CLKDIV {div}, TDO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=6, timeout_unit="ms")
@cocotb.parametrize((("div", "delay"), VARIANTS))
async def dmi_writes_and_reads(dut, div, delay):
    """Through the debug module interface: 0xCAFEF00D written to register 4 and read back, with status 0
    for every operation and exactly one write taken by the stand-in. Then two more registers written
    and read in the other order. A read's data comes in the scan after it."""
    host, seen = await bench(dut, div, delay)
    one = jtag.Session().reset().idle().ir(IR_DMI)
    for value in (dmi(WRITE, 4, 0xCAFEF00D), dmi(READ, 4), dmi(NOP)):
        one.dr(value, 41).idle(RESTS)
    first = await send(host, one, "a DMI write and a read")
    taken = (int(dut.dm_writes.value), int(dut.dm_reads.value))
    two = jtag.Session(jtag.IDLE)
    for value in (dmi(WRITE, 9, 0x12345678), dmi(WRITE, 14, 0x87654321), dmi(READ, 14), dmi(READ, 9), dmi(NOP)):
        two.dr(value, 41).idle(RESTS)
    second = await send(host, two, "two more registers")
    check("DMI writes and reads", div, delay, seen, [(one, first), (two, second)], [
        ("the instruction scan to DMI", IR_IDCODE, 31), ("the status before any operation", 0, STATUS),
        ("the status of the write to register 4", 0, STATUS), ("register 4 and the status of its read", dmi(0, 0, 0xCAFEF00D), DATA),
        ("the status after a scan with no operation", 0, STATUS), ("the status of the write to register 9", 0, STATUS),
        ("the status of the write to register 14", 0, STATUS), ("register 14 and the status of its read", dmi(0, 0, 0x87654321), DATA),
        ("register 9 and the status of its read", dmi(0, 0, 0x12345678), DATA)])
    total = (int(dut.dm_writes.value), int(dut.dm_reads.value))
    if (taken, total) != ((1, 1), (3, 3)):
        stop(f"the stand-in took {taken} (writes, reads) after one write and one read, and {total} after three of each;"
             f" CLKDIV {div}, TDO {delay} ns after TCK falls")
    dut._log.info(f"three registers written and read back through Hazard3's DMI, CLKDIV {div}, TDO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=2, timeout_unit="ms")
@cocotb.parametrize((("div", "delay"), VARIANTS))
async def bypass_returns_the_bits_one_cycle_late(dut, div, delay):
    """16 bits through BYPASS come back one cycle late behind a 0, with instruction 0x1F and with 0x0A,
    one of the instructions the module does not know."""
    host, seen = await bench(dut, div, delay)
    s = jtag.Session().reset().idle().ir(IR_BYPASS).dr(PATTERN, 17).ir(0x0A).dr(PATTERN ^ 0xFFFF, 17)
    tdo = await send(host, s, "BYPASS")
    check("BYPASS", div, delay, seen, [(s, tdo)], [
        ("the instruction scan to BYPASS", IR_IDCODE, 31), ("16 bits through BYPASS", PATTERN << 1, (1 << 17) - 1),
        ("the instruction scan to 0x0A", IR_BYPASS, 31), ("16 bits through instruction 0x0A", (PATTERN ^ 0xFFFF) << 1, (1 << 17) - 1)])
    dut._log.info(f"Hazard3 passed 16 bits through BYPASS one cycle late, CLKDIV {div}, TDO {delay} ns late")


@cocotb.test(skip=SKIP, timeout_time=1, timeout_unit="ms")
async def tdo_50_ns_late_is_outside_the_limit(dut):
    """The bench can fail. At CLKDIV 1 the program takes TDO less than 40 ns after TCK falls, so with TDO
    50 ns late it reads the level of the cycle before in the second, third and fourth cycle of every byte,
    and the right one only in the first, where TCK has rested since the byte before. That is what
    tests/test_jtag.py has for a target one clock too late. So IDCODE comes back as 0xBDDBFDDE and not as
    0xDEADBEEF, while the module still follows every state: only the reading of TDO is late."""
    host, seen = await bench(dut, 1, 50)
    s = jtag.Session().reset().idle().dr(0, 32)
    tdo = await send(host, s, "IDCODE with TDO too late")
    right = [0] * len(s.pairs)
    right[s.scans[0][1]:s.scans[0][1] + 32] = [IDCODE >> k & 1 for k in range(32)]     # the module drives 0 outside a scan
    late = [right[k] if k % 4 == 0 else right[k - 1] for k in range(len(right))]
    if tdo != late or s.read(tdo) != [0xBDDBFDDE]:
        stop(f"with TDO 50 ns late at CLKDIV 1 the IDCODE scan read {s.read(tdo)[0]:#010x}: expected 0xbddbfdde, every bit but"
             f" the first of a byte one cycle late; {sum(a != b for a, b in zip(tdo, late))} of {len(tdo)} samples differ"
             f" from that and {sum(a != b for a, b in zip(tdo, right))} from a run that is read right")
    check("IDCODE with TDO too late", 1, 50, seen, [(s, tdo)], [("IDCODE, read late", 0xBDDBFDDE, (1 << 32) - 1)])
    dut._log.info("with TDO 50 ns late at CLKDIV 1 the IDCODE scan reads 0xbddbfdde, as the model has it")
