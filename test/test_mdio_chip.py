"""programs/mdio_controller.s on the chip. Written by Claude, like the program;
see docs/ai-use.md. The model tests are in tests/test_mdio_controller.py.

mdio.Phy answers on the pads 200 ns after each MDC rise. The test runs the same
setup in the model and compares the length of every level on MDC and MDIO,
clock for clock. Where sigrok-cli is installed, sigrok's mdio decoder reads
the bus back from the chip's run; every line it prints is in the table below.

Run from test/:   make COCOTB_TEST_MODULES=test_mdio_chip
"""
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, isa, mdio, model

PROG = Path(__file__).resolve().parents[1] / "programs" / "mdio_controller.s"
DELAY = 10              # clocks: the PHY's MDIO comes 200 ns after MDC rises
FRAMES = [mdio.read_frame(1, 2), mdio.write_frame(1, 0, 0x1340), mdio.read_frame(1, 0), mdio.read_frame(9, 2)]
REGS = {2: 0x0141}
POPPED = [0x01, 0x41, 0x13, 0x40, 0xFF, 0xFF]      # 0x0141, the 0x1340 written, and 0xFFFF from nobody at address 9
SAYS = ["READ:  0141 PHYAD: 01 REGAD: 02", "WRITE: 1340 PHYAD: 01 REGAD: 00", "READ:  1340 PHYAD: 01 REGAD: 00",
        "TA invalid (bit2)", "READ:  FFFF PHYAD: 09 REGAD: 02 ERROR"]       # nobody drives the second turnaround bit low
RUN = 20_000            # clocks of traffic: the last MDC edge is near clock 10,150 in the model


@cocotb.test(skip=not PROG.exists(), timeout_time=3, timeout_unit="ms")      # three times the passing time, rounded up
async def mdio_frames_match_model(dut):
    """Two reads, a write between them and a read from an address nobody
    answers. The values come back, the PHY took the write, both lines keep the
    model's timing clock for clock, and sigrok reads the same four frames."""
    host = await reset(dut)
    prog = asm.assemble(PROG.read_text())
    mdc, pin = prog.pins["MDC"], prog.pins["MDIO"] - 8
    dut.uio_in.value = 1 << pin                               # the pull-up
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    pushes = [b for f in FRAMES for b in f]
    assert len(pushes) <= isa.FIFO_DEPTH + 18                 # the rest goes in while the program runs
    phy, ref_phy = mdio.Phy(1, REGS, DELAY), mdio.Phy(1, REGS, DELAY)
    bus, ref = mdio.Bus(phy), mdio.Bus(ref_phy)

    async def wires(n):
        for _ in range(n):
            await FallingEdge(dut.clk)
            drives = int(dut.uio_oe.value) >> pin & 1
            level = bus.clock(int(dut.uo_out.value) >> mdc & 1, int(dut.uio_out.value) >> pin & 1 if drives else None)
            dut.uio_in.value = level << pin

    first, rest = pushes[:isa.FIFO_DEPTH], pushes[isa.FIFO_DEPTH:]
    for b in first:
        assert await host.push(b)
    running = cocotb.start_soon(wires(RUN))
    await host.cfg("CTRL", isa.CTRL_RUN)
    for b in rest:                                            # a 408-clock frame per byte: well ahead of MDC
        while not await host.push(b):
            pass
    await running
    await host.cfg("CTRL", 0)
    got = []
    while (b := await host.pop()) is not None:
        got.append(b)
    assert got == POPPED
    assert phy.writes == [(0, 0x1340)] and phy.reads == [2, 0]
    assert int(dut.uo_out.value) >> mdc & 1 == 0 and not int(dut.uio_oe.value) >> pin & 1     # MDC low, MDIO let go

    chip = model.Chip()                                       # the same in the model, with the model's own host
    chip.load(prog)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in first:
        e.push(b)
    m = model.Host(chip, pop=False)
    m.send(*rest)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.set_input(pin + 8, 1)
    for _ in range(RUN):
        drives = chip.pins.oe >> pin & 1
        chip.set_input(pin + 8, ref.clock(chip.pins.out >> mdc & 1, chip.pins.out >> (pin + 8) & 1 if drives else None))
        m.clock()
        chip.clock()
    assert list(e.rx) == POPPED
    assert model.runs(list(zip(bus.mdc, bus.mdio)))[1:-1] == model.runs(list(zip(ref.mdc, ref.mdio)))[1:-1]

    if SIGROK:
        import subprocess
        vcd = write_vcd("sigrok_mdio", mdc=bus.mdc, mdio=bus.mdio)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "mdio", "-A", "mdio=decode:frame-error"],
                             capture_output=True, text=True, timeout=60)
        said = [line.removeprefix("mdio-1: ") for line in run.stdout.splitlines()]
        assert (said, run.stderr) == (SAYS, ""), (said, run.stderr)
