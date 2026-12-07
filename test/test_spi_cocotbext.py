"""A second opinion on programs/spi_target.s from code this project did not
write. The chip runs the program, and the controller on its pins is SpiMaster
from cocotbext-spi instead of mockingbird/spi.py. Its settings come from
docs/spi-target-brief.md: mode 0, most significant bit first, eight-bit bytes,
CS active low, CS high for one SCK period between frames. Every expected byte
is in the table below. Nothing here is computed with mockingbird/spi.py or the
model; test.py is imported only for its host port driver.

cocotbext-spi reads MISO at the rising SCK edge itself and moves MOSI at the
falling edge itself. So this checks bytes, bit order and framing, not the
50 ns margins or when MISO moves: those stay with tests/test_spi_target.py.

Run from test/:   make COCOTB_TEST_MODULES=test_spi_cocotbext
"""
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge
from cocotbext.spi import SpiBus, SpiConfig, SpiMaster

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import asm, isa

TARGET = Path(__file__).resolve().parents[1] / "programs" / "spi_target.s"

HALF_PERIOD = 7     # clocks: the shortest SCK half period the header of programs/spi_target.s claims
SLOW = 25           # clocks: a 1 MHz SCK at 50 MHz, the slowest claim the brief accepts
CLOCK_NS = 20       # the bench clock that reset() in test.py starts
SENT = bytes([0x6A, 0xD1, 0x27, 0x8E])      # controller to chip; no byte reads the same backwards
BACK = bytes([0x9C, 0xE3, 0x58, 0xB5])      # chip to controller; each byte starts with the opposite of the bit before it


class Pin:
    """One bit of a testbench vector, with the three things cocotbext-spi uses
    on a signal handle: value, value_change and _path. cocotb 2.0 cannot index
    a packed vector and tb.v has no single-bit nets. A write goes through
    SpiHost.pin, which keeps the other bits of ui_in."""

    def __init__(self, vector, bit, host=None):
        self._vector, self._bit, self._host = vector, bit, host
        self._path = f"{vector._path}[{bit}]"

    @property
    def value(self):
        return (int(self._vector.value) >> self._bit) & 1

    @value.setter
    def value(self, level):
        self._host.pin(self._bit, int(level))

    @property
    def value_change(self):
        return self._changed()

    async def _changed(self):
        was = self.value
        while self.value == was:
            await self._vector.value_change


async def watch(dut, bit, levels):
    """The level the chip sees on one input, at every clock edge."""
    while True:
        await RisingEdge(dut.clk)
        levels.append((int(dut.ui_in.value) >> bit) & 1)


@cocotb.test(skip=not TARGET.exists(), timeout_time=2, timeout_unit="ms")
@cocotb.parametrize(half=[HALF_PERIOD, SLOW], word=[8, 16])
async def spi_target_answers_cocotbext_controller(dut, half, word):
    """programs/spi_target.s on the chip with cocotbext-spi's SpiMaster on its
    pins, at the half period the program claims and at 1 MHz. Four bytes wait
    in the TX FIFO at each start. They go out, and four come in, first as one
    frame of four bytes and then as two frames of two with the second straight
    after the first. With 8-bit words the controller pauses SCK between the
    bytes of a frame. With 16-bit words the second byte follows the first with
    no pause. The controller must read the queued bytes and the host must pop
    the sent ones. A tick of several clocks is tried at every alignment against
    the bus. Each start and each last frame is followed by an idle bus for as
    long as every word of the program takes at full delay."""
    host = await reset(dut)
    prog = asm.assemble(TARGET.read_text())
    pin = prog.pins
    ticks = max(prog.cfg.get("CLKDIV", 1), 1)                   # clocks in one tick of the program
    longest = 16 * isa.DEPTH * ticks
    period_ns = 2 * half * CLOCK_NS
    wires = SimpleNamespace(cs=Pin(dut.ui_in, pin["CS"], host), sclk=Pin(dut.ui_in, pin["SCK"], host),
                            mosi=Pin(dut.ui_in, pin["MOSI"], host), miso=Pin(dut.uo_out, pin["MISO"]))
    master = SpiMaster(SpiBus.from_entity(wires, cs_name="cs"), SpiConfig(      # CS idles high from here on
        word_width=word, sclk_freq=1e9 / period_ns, cpol=False, cpha=False, msb_first=True,
        cs_active_low=True, frame_spacing_ns=period_ns))
    await host.load(prog)
    sck, size = [], word // 8
    cocotb.start_soon(watch(dut, pin["SCK"], sck))

    for shift in range(ticks):
        for frames in ([SENT], [SENT[:2], SENT[2:]]):
            what = (f"SCK half period {half} clocks, {word}-bit words, frames of"
                    f" {' and '.join(str(len(f)) for f in frames)} bytes, bus shifted by {shift} clocks")
            await host.cfg("CTRL", isa.CTRL_CLR)
            for byte in BACK:
                assert await host.push(byte)
            await host.cfg("CTRL", isa.CTRL_RUN)
            await ClockCycles(dut.clk, longest + shift)
            await FallingEdge(dut.clk)                          # bus edges between the chip's clock edges
            for data in frames:                                 # write() returns after the CS high time
                await master.write([int.from_bytes(data[k:k + size], "big") for k in range(0, len(data), size)],
                                   burst=True)
            read = b"".join(w.to_bytes(size, "big") for w in await master.read())
            await ClockCycles(dut.clk, longest)
            got = bytearray()
            while len(got) <= len(SENT) and (byte := await host.pop()) is not None:
                got.append(byte)
            assert (read, got) == (BACK, SENT), (
                f"{what}: the controller read {read.hex(' ')} on MISO and {BACK.hex(' ')} was queued;"
                f" the host popped {got.hex(' ')} and {SENT.hex(' ')} was sent")
            assert not await host.status() & isa.ST_RX_OVF, f"{what}: RX_OVF is set"

    high, low = (min(len(list(run)) for level, run in groupby(sck) if level == want) for want in (1, 0))
    assert (high, low) == (half, half), f"SCK ran with {high} clocks high and {low} low, not {half} and {half}"
