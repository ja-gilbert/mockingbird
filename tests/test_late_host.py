"""Hosts that come late: the RX FIFO is full, or a frame's last byte is not
pushed yet. Written by Claude; see docs/ai-use.md.

Many programs have such a test in their own file. These are the ones where
a wrong version passed every test (verification/wrong-programs): a PUSH
that waits could have dropped bytes, or one that drops could have waited.

Their names, because verification/wrong-programs/run.py takes the test files
that name a program: i2c_master, spi_master, spi_master_mode1,
spi_master_mode2, spi_master_mode3, can_tx, swd and mdio_controller."""
import pytest

import test_can
import test_spi_master_miso as spi
import test_swd
from bench import Run, source
from mockingbird import asm, can, i2c, isa, mdio, model, swd


def test_i2c_master_waits_with_its_marker():
    """Twenty frames that nobody answers and a host that pops nothing at
    first: the program stops with SCL low when the FIFO is full, and in the
    end the host has all twenty markers."""
    chip, bus = model.Chip(), i2c.Bus()
    chip.load(asm.assemble(source("i2c_master")), CLKDIV=2)
    chip.start()
    e, todo, markers = chip.engines[0], [0, 0xA0] * 20, []
    for t in range(60000):
        if todo and e.push(todo[0]):
            todo.pop(0)
        low = chip.pins.driving_low()
        for pin, level in zip((8, 9), bus.clock(low & 1, low >> 1 & 1)):
            chip.set_input(pin, level)
        chip.clock()
        if t == 30000:
            assert len(e.rx) == isa.FIFO_DEPTH and not bus.scl[-1]
        if t > 30000 and e.rx:
            markers.append(e.pop())
    assert markers == [0xFF] * 20 and not e.rx_ovf and len(i2c.decode(bus.sda, bus.scl)) == 20


@pytest.mark.parametrize("mode", spi.PROGRAMS)
def test_an_spi_master_stops_its_clock(mode):
    """Five frames of four bytes and a host that pops nothing at first: the
    program stops the clock when the FIFO is full, and the host gets all
    twenty bytes."""
    chip = model.Chip()
    prog = asm.assemble(source(spi.PROGRAMS[mode]))
    chip.load(prog, CLKDIV=2)
    chip.start()
    host, device = model.Host(chip), None
    host.send(*[len(spi.SENT) - 1, *spi.SENT] * 5)
    for t in range(160 * host.FRAME):
        cs, sck, mosi = (chip.pins.out >> prog.pins[pin] & 1 for pin in ("CS", "SCK", "MOSI"))
        if cs and (device is None or device.read):  # a new one for every frame, from the first clock with CS high
            device = spi.Device(mode, spi.ANSWER, 1)
        if device:
            chip.set_input(prog.pins["MISO"], device.clock(cs, sck, mosi))
        host.pop = t > 60 * host.FRAME
        host.clock()
        chip.clock()
        if t == 60 * host.FRAME:
            assert len(chip.engines[0].rx) == isa.FIFO_DEPTH
    assert bytes(host.rx) == spi.ANSWER * 5 and not chip.engines[0].rx_ovf


def test_can_tx_goes_on_and_sets_rx_ovf():
    """Twenty frames and a host that never pops: all twenty go out, the
    first sixteen results are in the FIFO and RX_OVF says that some are
    lost, as docs/flexibility-probe.md says in row 11 of what each row needs
    from the chip. A transmitter that waited would keep its frames from the
    bus."""
    node = can.Node()
    b = test_can.Bus([test_can.TX_SOURCE], [node])
    b.hosts[0].tx.extend(byte for k in range(20) for byte in can.for_fifo(0x100 + k, []))
    e = b.chip.engines[0]
    e.pop = lambda: None                            # the host's POP frames find nothing
    b.clock(20 * 60 * test_can.BIT)
    assert [frame["ident"] for frame in node.frames] == list(range(0x100, 0x114))
    assert list(e.rx) == [0] * isa.FIFO_DEPTH and e.rx_ovf


def test_swd_waits_with_an_ack():
    """A read and sixteen writes, whose ACKs fill the FIFO, and a host that
    pops only when nothing moves any more: every byte is there."""
    plan = test_swd.after_dpidr()
    for _ in range(16):
        plan.write(test_swd.W_ABORT, 0x1E)
    b = test_swd.Bench(swd.DebugPort(test_swd.ID), pop=False).go(*plan.cmds)
    assert b.fullest == isa.FIFO_DEPTH and b.host.rx == []
    b.host.pop = True
    b.go()
    assert b.host.rx == plan.rx


def test_mdio_controller_lets_go_before_the_last_byte_of_a_frame():
    """The host pushes a write's last byte, which says that nothing is to be
    read, more than 10000 clocks late. While the program waits MDIO is not
    driven and MDC is still. Then the frame is over: MDC has risen 64 times,
    MDIO stays let go, and the next write has its 64 bits."""
    frame, mdc, mdio_pad = mdio.write_frame(3, 1, 0xA5C3), 2, 8
    r = Run(source("mdio_controller"), idle={mdio_pad: 1}).send(*frame[:-1])
    r.clock(20000)
    assert r.e.stalled and 1 in r.oe(mdio_pad) and not any(r.oe(mdio_pad)[-10000:]) and len(set(r.out(mdc)[-10000:])) == 1
    r.send(frame[-1]).clock(5000)
    rises = [level for level, _ in model.runs(r.out(mdc))].count(1)
    assert r.e.stalled and rises == 64 and not any(r.oe(mdio_pad)[-14000:])
    r.send(*frame).clock(20000)
    assert [level for level, _ in model.runs(r.out(mdc))].count(1) == 128 and not r.rx
