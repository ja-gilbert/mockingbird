"""A second opinion on programs/i2c_target.s from code this project did not
write, as for the other protocol programs. The program and this file were
written by Claude; see docs/ai-use.md.

The chip runs the program as shipped. The controller on its pads is I2cMaster
from cocotbext-i2c instead of mockingbird/i2c.py, and sigrok's i2c decoder reads
the bus back. Every expected byte and every annotation is in the tables below;
nothing here is computed with the model or with mockingbird/i2c.py.

I2cMaster has no timing settings except its speed. At speed 400e3 it holds SCL
low and high for 2.5 us each, moves SDA 1.25 us after SCL falls and reads SDA
1.25 us before it lets SCL go, so this checks bytes, ACKs and framing, not the
target's margins: those stay with tests/test_i2c_target_program.py. It writes
its own SCL and SDA levels at any time; the lines are resolved once per clock,
at the falling edge, so the chip sees every change within a clock.

Run from test/:   make COCOTB_TEST_MODULES=test_i2c_target_outside
"""
import shutil
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotbext.i2c import I2cMaster

from test import reset                              # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import decode, write_vcd           # sigrok-cli on a VCD of per-clock levels
from mockingbird import asm, isa

SIGROK = shutil.which("sigrok-cli")
TARGET = Path(__file__).resolve().parents[1] / "programs" / "i2c_target.s"

ADDR = 0x42
WRITTEN = bytes([0x5C, 0x00, 0xFF])                 # controller to target
QUEUED = bytes([0x3A, 0xC5])                        # waiting in the TX FIFO, sent on the read
POPPED = bytes([0x84, 0x5C, 0x00, 0xFF, 0x85])      # the write's address byte and data, then the read's address byte

# sigrok's i2c decoder prints the bits of a byte last bit first, then the byte.
SAYS = ["Start", *"00100001", "Write", "Address write: 42", "ACK",
        *"00111010", "Data write: 5C", "ACK", *"00000000", "Data write: 00", "ACK", *"11111111", "Data write: FF", "ACK",
        "Start repeat", *"10100001", "Read", "Address read: 42", "ACK",
        *"01011100", "Data read: 3A", "ACK", *"10100011", "Data read: C5", "NACK", "Stop",
        "Start", *"00000101", "Write", "Address write: 50", "NACK", *"10011001", "Data write: 99", "NACK", "Stop"]


class Line:
    """What I2cMaster drives on one line: its sda_o or scl_o. cocotbext-i2c only
    sets .value, and setimmediatevalue once; 1 releases the line, 0 pulls it low."""

    def __init__(self):
        self.value = 1

    def setimmediatevalue(self, level):
        self.value = level


async def bus(dut, sda_o, scl_o, sda, scl, seen):
    """Resolve both open-drain lines at every falling edge of the clock, forever:
    the chip's pads, the controller's outputs and the pull-ups. The levels go to
    the chip's uio_in, to tb.i2c_sda and tb.i2c_scl, and onto seen."""
    while True:
        await FallingEdge(dut.clk)
        low = int(dut.uio_oe.value) & ~int(dut.uio_out.value)
        s = int(not (low >> sda & 1) and sda_o.value)
        c = int(not (low >> scl & 1) and scl_o.value)
        dut.uio_in.value = (s << sda) | (c << scl)
        dut.i2c_sda.value = s
        dut.i2c_scl.value = c
        seen.append((s, c))


async def transfers(dut):
    """The target on the chip; I2cMaster writes three bytes, reads two after a
    repeated START, then addresses 0x50. -> (host, what it read, per-clock bus)."""
    host = await reset(dut)
    prog = asm.assemble(TARGET.read_text())
    sda, scl = prog.pins["SDA"] - 8, prog.pins["SCL"] - 8       # uio bit numbers
    dut.uio_in.value = (1 << sda) | (1 << scl)
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for byte in QUEUED:
        assert await host.push(byte)
    await host.cfg("CTRL", isa.CTRL_RUN)
    sda_o, scl_o, seen = Line(), Line(), []
    wires = cocotb.start_soon(bus(dut, sda_o, scl_o, sda, scl, seen))
    await ClockCycles(dut.clk, 100)                 # an idle bus first, so that the recording shows the first START
    master = I2cMaster(sda=dut.i2c_sda, sda_o=sda_o, scl=dut.i2c_scl, scl_o=scl_o, speed=400e3)
    await master.write(ADDR, WRITTEN)
    got = await master.read(ADDR, len(QUEUED))      # a START with the bus busy: a repeated START
    await master.send_stop()
    await master.write(0x50, b"\x99")               # nobody there: NACK, and I2cMaster sends the byte anyway
    await master.send_stop()
    await FallingEdge(dut.clk)
    wires.cancel()
    return host, bytes(got), seen


async def popped(host):
    got = bytearray()
    while len(got) <= len(POPPED) and (byte := await host.pop()) is not None:
        got.append(byte)
    return bytes(got)


@cocotb.test(skip=not TARGET.exists(), timeout_time=4, timeout_unit="ms")
async def i2c_target_answers_cocotbext_i2c_and_sigrok_reads_it(dut):
    """cocotbext-i2c's controller reads the queued bytes and the host pops the
    written ones, each address byte first. Where sigrok-cli is installed, its
    i2c decoder must then read every byte, START, repeated START, STOP, ACK and
    NACK in the table, including the byte that I2cMaster clocks out to 0x50
    after nobody acknowledged the address, and that the target leaves alone.
    The gate-level job has no sigrok-cli and runs the first half only."""
    host, got, seen = await transfers(dut)
    assert got == QUEUED, f"I2cMaster read {got.hex(' ')} and the TX FIFO held {QUEUED.hex(' ')}"
    assert await popped(host) == POPPED
    if SIGROK:
        vcd = write_vcd("sigrok_i2c_target", sda=[s for s, _ in seen], scl=[c for _, c in seen])
        decode(vcd, "i2c:sda=sda:scl=scl", SAYS)
