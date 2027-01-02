"""programs/i2c_line_check.s on the chip: a right bus and one whose wires are
exchanged, with a target on each, and the faults of a wire. Written by Claude,
like the program; see docs/ai-use.md. The model tests are in
tests/test_i2c_line_check.py, and the wires are those of
mockingbird/i2c_line.py.

The bytes that the host has to pop are typed in here: the four looks at both
wires, SCL before SDA, for a pair of wires that rise with an RC of 25 and 40
clocks, and the count, which is the clocks to the middle, RC times 0.693 rounded
up, and one more: 19 on SDA and 29 on SCL. Where sigrok-cli is installed its
i2c decoder reads the wires of the right bus as the chip saw them: two calls,
of which the second is answered. It prints nothing for the START with a STOP
right after it that the check of SDA makes.

In every run the model is given the same levels and has the same outputs and
enables on every clock and the same bytes.

Run from test/:   make COCOTB_TEST_MODULES=test_i2c_line_check_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play                # play.py imports test.py, which puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, i2c
from mockingbird.i2c_line import FINE, HELD, HIGH, OPEN, UNPOWERED, Wires

PROGRAM = Path(__file__).resolve().parents[1] / "programs" / "i2c_line_check.s"
SDA, SCL = 8, 9
RC = (25, 40)                               # clocks, SDA and SCL
GOOD = [0b11_01_11_11, 29, 0b11_10_11_11, 19]
CALLS = 27_500                              # clocks: two addresses in both orders, after the check
SAYS = ["Start", "Write", "Address write: 09", "NACK", "Stop", "Start", "Write", "Address write: 08", "ACK", "Stop"]


async def on_the_chip(dut, wires, clocks, *tx):
    prog = asm.assemble(PROGRAM.read_text())

    def device(t, out, oe):
        levels = wires.clock(*((out >> pin & 1) if oe >> pin - 8 & 1 else None for pin in (SDA, SCL)))
        return dict(zip((SDA, SCL), levels))

    p = await play(dut, [(0, prog, {}, bytes(tx))], clocks, device=device, idle={SDA: 1, SCL: 1})
    assert agree(p) == "", agree(p)
    assert all(not out & ~(3 << SDA) and not oe & ~3 for _, out, oe in p.seen), "another pad moved"
    return p


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=8, timeout_unit="ms")    # three times the passing time, rounded up
async def a_right_bus_and_one_with_the_wires_exchanged(dut):
    """Addresses 9 and 8 are called in both orders, and the target at 8 answers in the order that is right for it."""
    for crossed, calls in ((False, [0x10, 0, 0]), (True, [0, 0x10, 0])):
        wires = Wires(i2c.Target(0x08), rc=RC, crossed=crossed)
        p = await on_the_chip(dut, wires, CALLS, 0x12, 0x12)
        assert p.rx[0] == GOOD + calls, f"exchanged {crossed}: popped {p.rx[0]}, expected {GOOD + calls}"
        assert wires.driven_high == [], "the test pulse came on a right bus"
        if SIGROK and not crossed:
            sda, scl = p.inp(SDA), p.inp(SCL)
            stops = [t for t in range(1, len(sda)) if scl[t] and scl[t - 1] and sda[t] and not sda[t - 1]]
            end = stops[2] + 100            # of the check of SDA and of the two calls: the first list and no more
            vcd = write_vcd("sigrok_i2c_line_check", sda=sda[:end], scl=scl[:end])
            run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "i2c:sda=sda:scl=scl", "-A", "i2c=start:stop:ack:nack:address-write"],
                                 capture_output=True, text=True, timeout=60)
            said = [line.removeprefix("i2c-1: ") for line in run.stdout.splitlines()]
            assert (said, run.stderr) == (SAYS, ""), f"sigrok's i2c decoder printed {said} and {run.stderr!r}"
    dut._log.info("two addresses called in both orders on the chip: the target at 8 answers once in each, as in the model"
                  + (" and as sigrok reads the wires" if SIGROK else "; sigrok-cli is not installed"))


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=12, timeout_unit="ms")    # three times the passing time, rounded up
async def each_fault_of_a_wire(dut):
    """Nobody pulls up, held low, a pull-up without power, stuck high, and two wires that touch: the bytes, and the
    sixteen clocks of the test pulse on the wire that stayed low and on no other. Nothing is called."""
    for faults, want, pulses in (
            ((FINE, OPEN), [0b01_01_01_11, 255, 0b11_10_11_11, 19], [0, 16]),
            ((OPEN, FINE), [0b10_00_10_10, 29, 0b10_10_10_11, 255], [16, 0]),
            ((FINE, HELD), [0b01_01_01_01, 255, 0b01_00_01_01, 19], [0, 16]),
            ((UNPOWERED, FINE), [0b10_00_10_10, 29, 0b10_10_10_10, 255], [16, 0]),
            ((HIGH, FINE), [0b11_01_11_11, 29, 0b11_11_11_11, 0], [0, 0]),
            ("together", [0b11_00_11_11, 29, 0b11_00_11_11, 29], [0, 0])):
        touch = faults == "together"
        wires = Wires(rc=RC, together=touch, **({} if touch else {"faults": faults}))
        p = await on_the_chip(dut, wires, 3000)
        assert p.rx[0] == want, f"{faults}: popped {[f'{b:08b}' for b in p.rx[0]]}, expected {[f'{b:08b}' for b in want]}"
        assert [sum(w == wire for w, _ in wires.driven_high) for wire in (0, 1)] == pulses, f"{faults}: the test pulse"
    dut._log.info("six faults of the two wires on the chip: each has its own bytes, as in the model")
