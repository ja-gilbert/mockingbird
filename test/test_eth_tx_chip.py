"""programs/eth_tx.s on the chip, clocked at 60 MHz: 10BASE-T frames through
the SPI host port. Written by Claude, like the program; see docs/ai-use.md.
The model tests are tests/test_eth_tx.py.

One host does what the program's header says, with the port at its fastest:
it loads the four engines, lets engine 3 send a link pulse and gives it the
second halves, fills the chip while engine 2 is stopped, starts it and pushes
the rest. The two pins are compared on every clock with the line that
mockingbird/ethernet.py builds from the definition. replay() then gives the
model the same commands on the clocks on which the chip took them, and every
pad has to be the same on every clock.

Where sigrok-cli is installed, its ook decoder reads both frames, set to
Manchester and inverted, because it reads the other convention. It prints the
bits from the second one on. It does not know the start of idle, which is no
Manchester code, so it is given the line up to the end of the last bit.

A clock is 16,666 ps here, where the other benches have 20 ns. The simulated
chip has no delays, so that is only a name. The real one is constrained and
signed off at 50 MHz, and nothing here shows that it runs at 60. Of the 16 ms
before a link pulse nothing runs here; the model tests have them.

Run from test/:   make COCOTB_TEST_MODULES=test_eth_tx_chip
"""
import random
import subprocess
import tempfile
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

from test import SpiHost                                # test.py also puts the repo root on sys.path
from test_host_timing_chip import CS, MOSI, SCK, wave
from test_sigrok import SIGROK
from mockingbird import asm, ethernet, isa, manchester, model

SOURCE = Path(__file__).resolve().parents[1] / "programs" / "eth_tx.s"
PERIOD_PS = 16_666
RUN_CLR = isa.CTRL_RUN | isa.CTRL_CLR
HOST_PINS = CS | SCK | MOSI
MISO = 1 << isa.HOST_MISO
TAKES = 188 + 1 + 4                                     # clocks from a frame's first to the one that first sees its command: SCK
                                                        # rises for the 24th time in entry 188 of wave(), and isa-v1.md has edge 4


class Bench(SpiHost):
    """The chip after a reset, and a host whose frames take 196 clocks, the
    least docs/isa-v0.md allows. The pins move and the pads are read at the
    falling clock edge. .seen has the pads after every rising edge as (outputs
    without MISO, enables), .inputs the levels that edge took, .did what the
    host did, as (clock that first sees it, engine, command, register, data)."""

    def __init__(self, dut):
        super().__init__(dut)
        self.seen, self.inputs, self.did = [], [], []

    async def reset(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.clk, PERIOD_PS, "ps").start())
        dut.ena.value, dut.uio_in.value, dut.rst_n.value = 1, 0, 0
        for _ in range(5):
            await FallingEdge(dut.clk)
        dut.rst_n.value = 1
        await self.wait(8)
        return self

    async def clock(self):
        dut, was = self.dut, self.ui
        await FallingEdge(dut.clk)
        self.seen.append((int(dut.uo_out.value) & ~MISO | int(dut.uio_out.value) << 8, int(dut.uio_oe.value)))
        self.inputs.append(was)

    async def wait(self, clocks):
        for _ in range(clocks):
            await self.clock()

    async def xfer(self, cmd, eng=0, reg=0, data=0):
        """One frame -> (id, status, rx_head), as SpiHost.xfer."""
        reply, begin = 0, len(self.seen)
        for pins in wave(isa.host_frame(cmd, eng, reg, data)):
            await self.clock()
            if pins & SCK and not self.ui & SCK:
                reply = reply << 1 | int(self.dut.uo_out.value) >> isa.HOST_MISO & 1
            self.ui = self.ui & ~HOST_PINS | pins
            self.dut.ui_in.value = self.ui
        self.did.append((begin + TAKES, eng, cmd, reg, data, reply >> 8 & 0xFF))
        return reply >> 16, reply >> 8 & 0xFF, reply & 0xFF

    def out(self, pin):
        return [levels >> pin & 1 for levels, _ in self.seen]


def replay(bench, shift=0):
    """The model, given the commands of the host on the clocks on which the
    chip took them (shift clocks later: only to show that this counts)."""
    chip, due = model.Chip(4), {}
    for t, eng, cmd, reg, data, status in bench.did:
        e = chip.engines[eng]
        if cmd == isa.CMD_PROG:
            act = [(t, e.host_prog, (data,))]
        elif cmd == isa.CMD_CFG and reg == isa.CFG["CTRL"] and data & isa.CTRL_CLR:     # RUN counts from edge 3, CLR from edge 4
            act = [(t, e.host_cfg, (reg, 0)), (t + 1, e.host_cfg, (reg, data))]
        elif cmd == isa.CMD_CFG:
            act = [(t, e.host_cfg, (reg, data))]
        elif cmd == isa.CMD_PUSH and not status & isa.ST_TX_FULL:
            act = [(t, e.push, (data,))]
        elif cmd == isa.CMD_POP and status & isa.ST_RX_VALID:
            act = [(t, e.pop, ())]
        else:
            act = []
        for clock, what, args in act:
            due.setdefault(clock + shift, []).append((what, args))
    for t, pins in enumerate(bench.inputs):
        for what, args in due.get(t, ()):
            assert what(*args) is not False, f"the chip took the byte {args[0]:#04x} before clock {t} and the model has no room for it"
        chip.pins.inp = pins
        chip.clock()
    return chip


def differs(bench, chip):
    """'' when chip and model had the same pads on every clock, else where not."""
    for t, (mine, theirs) in enumerate(zip(bench.seen, chip.trace)):
        if mine != (theirs[0] & ~MISO, theirs[1]):
            return f"clock {t} of {len(bench.seen)}: the chip has outputs and enables {mine}, the model {theirs}"
    return ""


async def set_up(bench, prog, three="half"):
    """The table in the program's header. three: the part of engine 3."""
    for eng, part, link in ((0, "fifo", 0), (1, "fifo", 4), (2, "send", 5), (3, three, 6)):
        await bench.load(prog, eng=eng, START=prog.labels[part], LINK=link)
        await bench.cfg("CTRL", RUN_CLR, eng=eng)


async def send(bench, data):
    """One frame by the header's recipe -> how many bytes waited in the chip
    when engine 2 started."""
    assert await bench.status(eng=2) & isa.ST_STALLED
    await bench.cfg("CTRL", 0, eng=2)
    left = [len(data), *data]
    while left and await bench.push(left[0]):
        del left[0]
    waited = 1 + len(data) - len(left)
    await bench.cfg("CTRL", isa.CTRL_RUN, eng=2)
    while left:
        if await bench.push(left[0]):
            del left[0]
    while not await bench.status(eng=2) & isa.ST_STALLED:
        pass
    return waited


def carried(bench, frames, t):
    """'' when the pins carry these frames from clock t on as they are defined,
    each with 18 clocks of start of idle, and are low otherwise; else what is
    wrong."""
    td, en = bench.out(0), bench.out(1)
    for k, data in enumerate(frames):
        want = [0] + [2 | level for level in ethernet.line(data, 3) + [1] * 18]
        at = en.index(1, t) - 1 if 1 in en[t:] else len(en)
        seen = [d | e << 1 for d, e in zip(td[at:at + len(want)], en[at:])]
        if seen != want or 1 in td[t:at]:
            d = next((i for i, pair in enumerate(zip(seen, want)) if pair[0] != pair[1]), len(seen))
            return f"frame {k} of {len(data)} bytes begins at clock {at} and is wrong {d - 1} clocks into {len(want) - 1}"
        t = at + len(want) + 1
    return "a pin moves after the last frame" if 1 in td[t:] + en[t - 1:] else ""


def by_sigrok(levels):
    """What sigrok's ook decoder prints for a line of one level per clock."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "line.bin"
        path.write_bytes(bytes(levels))
        run = subprocess.run([SIGROK, "-i", str(path), "-I", "binary:numchannels=1:samplerate=60000000", "-A", "ook",
                              "-P", "ook:data=0:decodeas=Manchester:invert=yes:preamlen=3"], capture_output=True, text=True, timeout=60)
    assert not run.stderr, run.stderr
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()]


def a_frame(length):
    rng = random.Random(f"eth_tx on the chip, {length}")
    return ethernet.frame(rng.randbytes(6), rng.randbytes(6), 0x0800, rng.randbytes(length - 18))


@cocotb.test(skip=not SOURCE.exists(), timeout_time=5, timeout_unit="ms")      # three times the passing 1.47 ms, rounded up
async def a_link_pulse_and_frames_of_64_and_108_bytes(dut):
    """The shortest frame there is and the longest one the program sends."""
    prog, frames = asm.assemble(SOURCE.read_text()), [a_frame(64), a_frame(108)]
    bench = await Bench(dut).reset()
    await set_up(bench, prog, three="pulse")                    # label link is where the header starts it, 16 ms before the pulse
    await bench.wait(20)
    pulse = [model.runs(bench.out(pin))[:3] for pin in (0, 1)]
    assert [runs[1] for runs in pulse] == [(1, 8), (1, 6)] and [len(runs) for runs in pulse] == [3, 3], (
        f"(level, clocks) of TD and EN around one link pulse: {pulse}")
    await bench.cfg("START", prog.labels["half"], eng=3)
    await bench.cfg("CTRL", RUN_CLR, eng=3)
    begin = len(bench.seen)
    waited = [await send(bench, data) for data in frames]
    await bench.wait(200)

    found = carried(bench, frames, begin)
    assert not found, found
    assert waited == [65, 82], f"{waited} bytes waited in the chip when the frames began"
    found = differs(bench, replay(bench))
    assert not found, found
    for shift in (-1, 1):
        assert differs(bench, replay(bench, shift)), f"the model agrees {shift} clocks off as well: the comparison is not sharp"
    dut._log.info(f"frames of 64 and 108 bytes: the line is the definition's, and chip and model agree on {len(bench.seen)} clocks")

    if SIGROK:
        td, en = bench.out(0), bench.out(1)
        for data in frames:
            first = en.index(1, begin)
            begin = en.index(0, first)
            bits = [str(bit) for bit in manchester.bits_of([*ethernet.PREAMBLE, ethernet.DELIMITER, *data])][1:]
            read = by_sigrok([0] * 40 + td[first:begin - 18] + [0] * 400)
            assert read[:len(bits)] == bits, f"sigrok reads {''.join(read)} and not {''.join(bits)}"
            dut._log.info(f"sigrok reads the same {len(bits)} bits after the first")
