"""programs/i2c_target.s on the chip. Written by Claude, like the program; see
docs/ai-use.md. The model tests are in tests/test_i2c_target_program.py. Each
timeout is three times the passing time, rounded up.

The controller on the pads is i2c.Controller at the 400 kHz minimums less the
50 ns margin. Every test runs the same setup in the model and compares the
length of every level on both lines, clock for clock, from the first edge on.

Run from test/:   make COCOTB_TEST_MODULES=test_i2c_target_chip
"""
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import asm, i2c, isa, model

PROGS = Path(__file__).resolve().parents[1] / "programs"
TARGET = PROGS / "i2c_target.s"
W, R = 0x84, 0x85
START_AFTER = 1000      # clocks of idle bus before the controller's first START: the engines are running by then
QUIET = 2000            # clocks with no edge on either line that end a run
FAST = dict(low=62, high=27, hd_dat=0, hd_sta=27, su_sta=27, su_sto=27, buf=62)     # 400 kHz minimums less 50 ns, in clocks


def edges_only(sda, scl):
    """Run lengths of both lines together, from the first edge to the last: the stretch that must match."""
    return model.runs(list(zip(sda, scl)))[1:-1]


async def on_the_pads(dut, progs, ops, pushes=None, wire=None):
    """Load progs ({engine: Program}) on the chip and in the model, push the
    bytes of pushes ({engine: bytes}) with every engine stopped, start the
    engines, and play ops on the bus with i2c.Controller (no controller if ops
    is None). wire is the pads joined outside the chip, as (SDA pads, SCL
    pads), uio bit numbers. The controller starts after START_AFTER clocks, by
    which time the engines run. Runs until the bus has not moved for QUIET clocks.
    -> (bus on the chip, bus in the model, bytes popped from each engine, the controller)."""
    host = await reset(dut)
    sda_pads, scl_pads = wire or ([0], [1])                   # uio bit numbers
    dut.uio_in.value = 0xFF
    chip = model.Chip(len(progs))
    for eng, prog in progs.items():
        await host.load(prog, eng)
        await host.cfg("CTRL", isa.CTRL_CLR, eng)
        chip.load(prog, eng)
        chip.engines[eng].host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for eng, data in (pushes or {}).items():
        for b in data:
            assert await host.push(b, eng)
            chip.engines[eng].push(b)
    for pad in range(8):
        chip.set_input(pad + 8, 1)

    def bus_clock(low, ctl, lines):
        sda = int(not any(low >> p & 1 for p in sda_pads) and not (ctl and ctl._sda))
        scl = int(not any(low >> p & 1 for p in scl_pads) and not (ctl and ctl._scl))
        lines[0].append(sda)
        lines[1].append(scl)
        if ctl:
            ctl.step(sda, scl)
        return sda, scl

    def done(lines):                                          # a whole SCL period at 400 kHz is under 100 clocks
        n = len(lines[0])
        return n > QUIET + START_AFTER and all((lines[0][k], lines[1][k]) == (lines[0][-1], lines[1][-1]) for k in range(n - QUIET, n))

    ctl = i2c.Controller([("idle", START_AFTER), *ops], **FAST) if ops is not None else None
    lines = ([], [])

    async def wires():
        while not done(lines):
            await FallingEdge(dut.clk)
            sda, scl = bus_clock(int(dut.uio_oe.value) & ~int(dut.uio_out.value), ctl, lines)
            dut.uio_in.value = 0xFF & ~sum((1 - sda) << p for p in sda_pads) & ~sum((1 - scl) << p for p in scl_pads)

    running = cocotb.start_soon(wires())
    for eng in sorted(progs, reverse=True):                  # engine 1 (a target) before engine 0 (a controller program)
        await host.cfg("CTRL", isa.CTRL_RUN, eng)
    await running
    for eng in progs:                                         # stopped, so that popping cannot let an engine go on
        await host.cfg("CTRL", 0, eng)
    popped = {}
    for eng in progs:
        popped[eng] = []
        while (b := await host.pop(eng)) is not None:
            popped[eng].append(b)

    ref_ctl = i2c.Controller([("idle", START_AFTER), *ops], **FAST) if ops is not None else None
    ref = ([], [])
    for eng in sorted(progs, reverse=True):
        chip.engines[eng].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    while not done(ref):
        sda, scl = bus_clock(chip.pins.driving_low(), ref_ctl, ref)
        for p in sda_pads:
            chip.set_input(p + 8, sda)
        for p in scl_pads:
            chip.set_input(p + 8, scl)
        chip.clock()
    for eng in progs:
        assert [b for b in iter(chip.engines[eng].pop, None)] == popped[eng], f"engine {eng}: the model's bytes differ"
    return lines, ref, popped, ctl


@cocotb.test(skip=not TARGET.exists(), timeout_time=3, timeout_unit="ms")
async def i2c_target_write_and_read_match_model(dut):
    """A write, a repeated START and a read, a write to another address, and
    a write with no data. The bus decodes as it should, the host gets the
    address bytes and the written bytes, and both lines keep the model's
    timing clock for clock."""
    prog = asm.assemble(TARGET.read_text())
    ops = ["S", W, 0x5A, 0x00, "S", R, "ack", "ack", "nack", "P", "S", 0xA0, W, "P", "S", W, "P"]
    bus, ref, popped, ctl = await on_the_pads(dut, {0: prog}, ops, {0: [0xC3, 0x81, 0x7E]})
    assert i2c.decode(*bus) == [[(W, True), (0x5A, True), (0x00, True)],
                                [(R, True), (0xC3, True), (0x81, True), (0x7E, False)],
                                [(0xA0, False), (W, False)], [(W, True)]]
    assert popped[0] == [W, 0x5A, 0x00, R, W] and ctl.read == [0xC3, 0x81, 0x7E]
    assert ctl.waited == 0                                    # with both FIFOs ready the target never holds SCL
    assert edges_only(*bus) == edges_only(*ref)


@cocotb.test(skip=not TARGET.exists(), timeout_time=4, timeout_unit="ms")
async def i2c_target_holds_scl_while_the_rx_fifo_is_full(dut):
    """Twenty bytes written with nobody popping. After FIFO_DEPTH bytes the
    target holds SCL low after the next one, and the bus stays like that,
    exactly as in the model. The host then pops the sixteen bytes."""
    prog = asm.assemble(TARGET.read_text())
    data = [(29 * k + 3) & 0xFF for k in range(20)]
    bus, ref, popped, ctl = await on_the_pads(dut, {0: prog}, ["S", W, *data, "P"])
    assert popped[0] == [W, *data[:isa.FIFO_DEPTH - 1]]
    assert (bus[0][-1], bus[1][-1]) == (0, 0)                # SCL held low, the ACK of the next byte on SDA
    assert edges_only(*bus) == edges_only(*ref)


@cocotb.test(skip=not TARGET.exists(), timeout_time=4, timeout_unit="ms")
async def i2c_chip_talks_to_itself(dut):
    """programs/i2c_master.s on engine 0 at pads 8 and 9 writes to the target on
    engine 1 at pads 10 and 11, the pads joined outside the chip. Both on the
    chip and in the model, clock for clock."""
    master = asm.assemble((PROGS / "i2c_master.s").read_text())
    text = TARGET.read_text().replace(".pin SDA 8", ".pin SDA 10").replace(".pin SCL 9", ".pin SCL 11")
    target = asm.assemble(text.replace(".cfg JMPPIN 9", ".cfg JMPPIN 11"))
    master.cfg["CLKDIV"] = 10
    frames = [[W, 0x11, 0x22, 0x33], [0xA0]]
    pushes = [b for f in frames for b in (len(f) - 1, *f)]
    bus, ref, popped, _ = await on_the_pads(dut, {0: master, 1: target}, None, {0: pushes}, wire=([0, 2], [1, 3]))
    assert i2c.decode(*bus) == [[(b, True) for b in frames[0]], [(0xA0, False)]]
    assert popped[1] == frames[0] and popped[0] == [0xFF]   # one NACK marker, for 0xA0
    assert edges_only(*bus) == edges_only(*ref)
