"""Any program on the chip and in the model, compared on every pad and every
clock. Written by Claude; see docs/ai-use.md. Not a test module: the chip
tests of the programs added from 12-27 on import it.

play() resets the chip, loads programs on up to four engines, pushes the
bytes each should find in its TX FIFO, starts the engines one after the
other and then, clock by clock, records the pads and drives the inputs:
from a list of levels per pin, or from a device, a function that is given
the outputs of the last clock and returns the input levels for the next,
which is how an open-drain bus or a wire back to the chip is made.

in_model() runs the same in mockingbird/model.py: the same words, the same
bytes, each engine started at the same clock, and the inputs that play()
recorded, replayed clock by clock. agree() then compares uo_out, uio_out and
uio_oe of all clocks and what each engine pushed. The model starts an engine
LAG clocks before play() sees the host's RUN frame end; test_play_chip.py
holds that number.

Limits: every byte for a TX FIFO is pushed before the start, so 16 at most
for an engine, and the host pops only after the run, so an engine can push
16. Longer streams are the model tests' business, with a paced host.
"""
from cocotb.triggers import FallingEdge

import cocotb

import test as bench                    # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import isa, model

LAG = 7                                 # measured: see test_play_chip.py, which holds it from both sides
MISO = 1 << isa.HOST_MISO


class Played:
    """What play() saw. .seen has, for every clock, (inputs, outputs, enables):
    16 input bits as the engines number them (0..7 ui_in, 8..15 uio_in), 16
    output bits (uo_out without the host port's MISO, then uio_out), and
    uio_oe. .starts and .stops are the clocks at which the frames that set
    and cleared RUN ended, .status the status bytes read after the stop and
    .rx the bytes the host then popped from each engine."""

    def __init__(self, loads):
        self.loads, self.seen, self.starts, self.stops, self.rx, self.status = loads, [], [], [], {}, {}

    def out(self, pin):
        return [(out >> pin) & 1 for _, out, _ in self.seen]

    def oe(self, pin):
        return [(oe >> (pin - 8)) & 1 for _, _, oe in self.seen]

    def inp(self, pin):
        return [(inp >> pin) & 1 for inp, _, _ in self.seen]

    def wire(self, pin, pull=1):
        """The level of an open-drain wire on a uio pad: low while the chip
        drives it low, else what the device put on the input."""
        return [0 if (oe >> (pin - 8)) & 1 and not (out >> pin) & 1 else (inp >> pin) & 1 for inp, out, oe in self.seen]


async def play(dut, loads, clocks, levels=None, device=None, idle=None, lead=64, gap=0):
    """loads: [(engine, program, {cfg overrides}, bytes for its TX FIFO)].
    levels: {pin: [level per clock]}, counted from lead clocks after the last
    engine started; a pin keeps its last level afterwards. device(t, out,
    oe) -> {pin: level} is called after every recorded clock t, from before
    the first engine starts until the last has stopped, with what the chip
    drives, and may change inputs for the next clock. idle: {pin: level}
    before all that. gap: clocks to wait after each engine's start, for a
    program that has to be running before the next one begins. -> Played"""
    was, bench.SCK_HALF = bench.SCK_HALF, 4         # the port's fastest legal timing: half the time to load a program
    try:
        return await _play(dut, loads, clocks, levels, device, idle, lead, gap)
    finally:
        bench.SCK_HALF = was


async def _play(dut, loads, clocks, levels, device, idle, lead, gap):
    host = await bench.reset(dut)
    uio = 0

    def drive(pin, level):
        nonlocal uio
        if pin < 8:
            host.pin(pin, level)
        else:
            uio = (uio & ~(1 << (pin - 8))) | (level << (pin - 8))
            dut.uio_in.value = uio

    for pin, level in (idle or {}).items():
        drive(pin, level)
    for eng, prog, cfg, tx in loads:
        await host.load(prog, eng=eng, **cfg)
        await host.cfg("CTRL", isa.CTRL_CLR, eng=eng)
        for byte in tx:
            assert await host.push(byte, eng=eng), f"engine {eng}: the push of byte {byte:#04x} was refused"
    p = Played(loads)
    t0 = None

    async def pads():
        while True:
            await FallingEdge(dut.clk)
            out = (int(dut.uo_out.value) & ~MISO) | int(dut.uio_out.value) << 8
            oe = int(dut.uio_oe.value)
            p.seen.append((host.ui | uio << 8, out, oe))
            if t0 is not None:
                t = len(p.seen) - t0
                for pin, line in (levels or {}).items():
                    if 0 <= t < len(line):
                        drive(pin, line[t])
            if device:
                for pin, level in device(len(p.seen) - 1, out, oe).items():
                    drive(pin, level)

    watching = cocotb.start_soon(pads())
    for eng, *_ in loads:
        await host.cfg("CTRL", isa.CTRL_RUN, eng=eng)
        p.starts.append(len(p.seen))
        for _ in range(gap):
            await FallingEdge(dut.clk)
    t0 = len(p.seen) + lead
    while len(p.seen) < t0 + clocks:
        await FallingEdge(dut.clk)
    t0 = None                                       # the inputs stay as they are
    for eng, *_ in loads:                           # RUN = 0: the FIFOs keep what they hold while the host pops
        await host.cfg("CTRL", 0, eng=eng)
        p.stops.append(len(p.seen))
    for _ in range(4):
        await FallingEdge(dut.clk)
    watching.cancel()
    for eng, *_ in loads:
        p.status[eng] = await host.status(eng=eng)
        got = []
        while len(got) <= isa.FIFO_DEPTH:
            byte = await host.pop(eng=eng)
            if byte is None:
                break
            got.append(byte)
        p.rx[eng] = got
    return p


def in_model(p, lag=None):
    """The run that play() recorded, in the model -> the model's Chip."""
    lag = LAG if lag is None else lag
    chip = model.Chip(4)
    for eng, prog, cfg, tx in p.loads:
        chip.load(prog, eng=eng, **cfg)
        chip.engines[eng].host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
        for byte in tx:
            chip.engines[eng].push(byte)
    run = {start - lag: eng for start, (eng, *_) in zip(p.starts, p.loads)}
    halt = {stop - lag: eng for stop, (eng, *_) in zip(p.stops, p.loads)}
    for t, (inp, _, _) in enumerate(p.seen):
        if t in run:
            chip.engines[run[t]].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        if t in halt:
            chip.engines[halt[t]].host_cfg(isa.CFG["CTRL"], 0)
        chip.pins.inp = inp
        chip.clock()
    return chip


def agree(p, lag=None):
    """'' when the chip and the model had the same outputs and enables on
    every clock and every engine pushed the same bytes; else the first
    difference, in one string."""
    chip = in_model(p, lag)
    for t, ((_, out, oe), (m_out, m_oe)) in enumerate(zip(p.seen, chip.trace)):
        if (out, oe) != (m_out & ~MISO, m_oe):
            return (f"clock {t} of {len(p.seen)}: the chip has outputs {out:#06x} and enables {oe:#04x}, the model"
                    f" {m_out & ~MISO:#06x} and {m_oe:#04x}; the engines started at {p.starts}")
    for eng, *_ in p.loads:
        if p.rx[eng] != list(chip.engines[eng].rx):
            return (f"engine {eng}: the host popped {bytes(p.rx[eng]).hex(' ') or 'nothing'} and the model's RX FIFO holds"
                    f" {bytes(chip.engines[eng].rx).hex(' ') or 'nothing'}")
    return ""
