"""programs/spi_target.s against a controller with a clock of its own, in
nanoseconds. Written by Claude; see docs/ai-use.md.

In the other tests of this program SCK moves with the chip's clock, and times
are counted in clocks. Here it moves between two clocks: the half period is
140 ns, 7 clocks, the shortest that the program's header gives, and the pause
after each byte is 1.25 ns longer than that, so the 16 bytes of the frame meet
the chip's clock at 16 places, 1.25 ns apart. The table in note 6 of
docs/flexibility-probe.md says what has to come out at every place:

- MISO changes 60 to 80 ns after SCK falls, so it stands for at least 60 ns
  before the rise that reads it;
- MOSI is read less than 40 ns after SCK rises. The controller turns the bit
  over after 40 ns, so a later look would read it wrong.

Left out: the setup time of the first flip-flop and the delays of the pads and
the board. The 50 ns that the note asks for are there for those.

Run from test/:   make COCOTB_TEST_MODULES=test_spi_phase_chip
"""
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, Edge, RisingEdge, Timer
from cocotb.utils import get_sim_time

import test as bench                    # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import asm, isa

PROG = Path(__file__).resolve().parents[1] / "programs" / "spi_target.s"
CS, SCK, MOSI, MISO = 2, 3, 4, 5
HALF, STEP, HOLD = 140_000, 1_250, 40_000       # ps
BACK = [0x55] * 16                              # a new level on MISO at every bit, also from byte to byte
SENT = [(37 * k + 11) & 0xFF for k in range(16)]


@cocotb.test(skip=not PROG.exists(), timeout_time=2, timeout_unit="ms")     # three times the passing time, rounded up
async def an_spi_controller_with_a_clock_of_its_own(dut):
    """One frame of 16 bytes both ways at 3.571 MHz, at 16 phases."""
    host = await bench.reset(dut)
    for pin, level in ((CS, 1), (SCK, 0), (MOSI, 0)):
        host.pin(pin, level)
    await host.load(asm.assemble(PROG.read_text()))
    await host.cfg("CTRL", isa.CTRL_CLR)
    for byte in BACK:
        assert await host.push(byte)
    await host.cfg("CTRL", isa.CTRL_RUN)

    changes, miso = [], lambda: (int(dut.uo_out.value) >> MISO) & 1

    async def watch():
        was = miso()
        while True:
            await Edge(dut.uo_out)
            if miso() != was:
                was = miso()
                changes.append(get_sim_time("ps"))

    watching = cocotb.start_soon(watch())
    await RisingEdge(dut.clk)
    await Timer(STEP // 2, "ps")                # never at a clock: which level a flip-flop takes there is chance
    host.pin(CS, 0)
    await Timer(20 * HALF, "ps")
    falls, rises, read = [], [], []
    for byte in SENT:
        for k in range(7, -1, -1):
            host.pin(MOSI, byte >> k & 1)
            await Timer(HALF, "ps")
            read.append(miso())
            rises.append(get_sim_time("ps"))
            host.pin(SCK, 1)
            await Timer(HOLD, "ps")
            host.pin(MOSI, ~byte >> k & 1)
            await Timer(HALF - HOLD, "ps")
            falls.append(get_sim_time("ps"))
            host.pin(SCK, 0)
        await Timer(STEP, "ps")
    await ClockCycles(dut.clk, 20)
    host.pin(CS, 1)
    watching.cancel()

    assert [int("".join(map(str, read[k:k + 8])), 2) for k in range(0, 128, 8)] == BACK
    got = [await host.pop() for _ in SENT]
    assert got == SENT, got
    after = [min(t - fall for t in changes if t > fall) for fall in falls[:-1]]
    before = [rise - fall - t for fall, rise, t in zip(falls, rises[1:], after)]
    dut._log.info(f"MISO changes {min(after) / 1000} to {max(after) / 1000} ns after the fall, {min(before) / 1000} to {max(before) / 1000} ns before the rise")
    assert 60_000 <= min(after) < 60_000 + STEP and 80_000 - STEP < max(after) <= 80_000, after
    assert 60_000 <= min(before) < 60_000 + STEP, before
