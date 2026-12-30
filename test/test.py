"""Chip-level tests through the SPI host port. The reference model is the
oracle for timing; the UART decoder checks the protocol independently.

Run from test/:   make
"""
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mockingbird import asm, i2c, isa, model, spi, uart, ws2812  # noqa: E402

PROGS = Path(__file__).resolve().parents[1] / "programs"
SCK_HALF = 8   # core clocks per SCK half period; the spec minimum is 4


class SpiHost:
    """Mode-0 SPI master on ui_in[5:7], reading MISO on uo_out[7]."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 1 << isa.HOST_CS
        dut.ui_in.value = self.ui

    def pin(self, idx, v):
        """Drive one ui_in bit and keep the rest; tests use it for protocol pins too."""
        self.ui = (self.ui & ~(1 << idx)) | (v << idx)
        self.dut.ui_in.value = self.ui

    async def xfer(self, cmd, eng=0, reg=0, data=0):
        """One 24-bit frame -> (id, status, rx_head)."""
        clk, word, resp = self.dut.clk, isa.host_frame(cmd, eng, reg, data), 0
        self.pin(isa.HOST_CS, 0)
        await ClockCycles(clk, SCK_HALF)
        for i in range(23, -1, -1):
            self.pin(isa.HOST_MOSI, (word >> i) & 1)
            await ClockCycles(clk, SCK_HALF)
            resp = (resp << 1) | ((int(self.dut.uo_out.value) >> isa.HOST_MISO) & 1)
            self.pin(isa.HOST_SCK, 1)
            await ClockCycles(clk, SCK_HALF)
            self.pin(isa.HOST_SCK, 0)
        await ClockCycles(clk, SCK_HALF)
        self.pin(isa.HOST_CS, 1)
        await ClockCycles(clk, SCK_HALF)
        return resp >> 16, (resp >> 8) & 0xFF, resp & 0xFF

    async def status(self, eng=0):
        return (await self.xfer(isa.CMD_STATUS, eng))[1]

    async def cfg(self, name, v, eng=0):
        """A config register by its name, of the first bank (CFG) or the second (CFG2, host command 6)."""
        if name in isa.CFG2:
            await self.xfer(isa.CMD_CFG2, eng, isa.CFG2[name], v)
        else:
            await self.xfer(isa.CMD_CFG, eng, isa.CFG[name], v)

    async def load(self, prog, eng=0, **over):
        await self.cfg("PTR", 0, eng)
        for w in prog.words:
            await self.xfer(isa.CMD_PROG, eng, 0, w)
        values = {**prog.cfg, **prog.cfg2, **over}
        for name in sorted(values, key=lambda n: n in isa.CFG2):    # the second bank last: a write to POLY clears POLYH
            await self.cfg(name, values[name], eng)

    async def peek(self, eng=0):
        """One PEEK frame (host command 5) -> the 16 bits of its reply: the read-back register as it
        stood at this frame's reply latch, so the word of the PEEK before this one."""
        ident, hi, lo = await self.xfer(isa.CMD_PEEK, eng)
        assert ident == isa.HOST_ID, f"a PEEK frame's reply began with {ident:#04x}"
        return hi << 8 | lo

    async def read_back(self, eng, addr, n):
        """n words of a stopped engine's macro from addr on: PTR, then n + 1 PEEK frames. The last frame
        reads word addr + n too, which stays in the register: in simulation it is x if it was never written."""
        await self.cfg("PTR", addr, eng)
        return [await self.peek(eng) for _ in range(n + 1)][1:]

    async def fallback(self, on):
        """Engine 0's FALLBACK bit: register 7 of the second bank. The chip takes it while engine 0 is stopped."""
        await self.xfer(isa.CMD_CFG2, 0, isa.FALLBACK_REG, int(on))

    async def push(self, byte, eng=0):
        """-> accepted"""
        _, st, _ = await self.xfer(isa.CMD_PUSH, eng, 0, byte)
        return not st & isa.ST_TX_FULL

    async def pop(self, eng=0):
        """-> byte, or None when RX was empty"""
        _, st, head = await self.xfer(isa.CMD_POP, eng)
        return head if st & isa.ST_RX_VALID else None


async def reset(dut):
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 1 << isa.HOST_CS
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    return SpiHost(dut)


async def sample(dut, idx, n, out):
    """Output pin idx for each of the next n clocks. Read at the falling edge:
    the value from the last rising edge has settled, and the caller is left
    free to drive pins straight afterwards."""
    for _ in range(n):
        await FallingEdge(dut.clk)
        out.append((int(dut.uo_out.value) >> idx) & 1)


def runs_after_idle(levels, idle):
    """Run lengths of a per-clock trace from the end of its first idle run, without
    the open-ended last run: the stretch that must match the model clock for clock."""
    r = model.runs(levels)
    i = next(i for i, (lvl, _) in enumerate(r) if lvl == idle)
    return r[i + 1:-1]


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def id_and_idle_status(dut):
    host = await reset(dut)
    ident, st, head = await host.xfer(isa.CMD_STATUS)
    assert ident == isa.HOST_ID, f"ID {ident:#04x}"
    assert st == isa.ST_TX_EMPTY, f"status {st:#04x}"
    assert head == 0
    for eng in range(1, 4):                                 # all four engines exist and idle alike
        ident, st, head = await host.xfer(isa.CMD_STATUS, eng=eng)
        assert ident == isa.HOST_ID and st == isa.ST_TX_EMPTY and head == 0


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def push_acceptance_and_flush(dut):
    host = await reset(dut)
    n = isa.FIFO_DEPTH                                          # one push more than the TX FIFO holds
    accepted = [await host.push(i) for i in range(n + 1)]
    assert accepted == [True] * n + [False], f"accepted: {accepted}"
    assert await host.status() == isa.ST_TX_FULL
    assert await host.pop() is None
    await host.cfg("CTRL", isa.CTRL_CLR)
    assert await host.status() == isa.ST_TX_EMPTY


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def uart_tx_bytes_match_model(dut):
    """Checkpoint: bytes pushed through the host port leave TX with the exact
    bit timing of the reference model, and an independent decoder reads them."""
    div, data = 4, (0x5A, 0xA3)
    host = await reset(dut)
    prog = asm.assemble((PROGS / "uart_tx.s").read_text())
    await host.load(prog, CLKDIV=div)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for b in data:
        assert await host.push(b)
    n = len(data) * 10 * 8 * div + 1200
    trace = []
    sampler = cocotb.start_soon(sample(dut, 0, n, trace))
    await host.cfg("CTRL", isa.CTRL_RUN)
    await sampler
    assert uart.decode(trace, 8 * div) == list(data)

    chip = model.Chip()
    chip.load(prog, CLKDIV=div)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in data:
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(n)

    rtl, ref = runs_after_idle(trace, 1), runs_after_idle(chip.pin_trace(0), 1)
    assert rtl == ref, (rtl, ref)
    assert await host.status() & isa.ST_TX_EMPTY


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def uart_rx_frames_reach_host(dut):
    """A good frame, a frame with a forged bad stop bit and another good frame
    arrive on the RX pin. The host pops exactly the two good bytes, and the
    model fed the same waveform agrees."""
    div = 4
    cpb = 8 * div
    host = await reset(dut)
    prog = asm.assemble((PROGS / "uart_rx.s").read_text())
    rx = prog.pins["RX"]
    host.pin(rx, 1)                                 # the line idles high before the engine runs
    await host.load(prog, CLKDIV=div)
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    wave = (uart.waveform(0x5A, cpb, idle_before=20, idle_after=40)
            + uart.waveform(0x0F, cpb, idle_after=40, stop=0)
            + uart.waveform(0x81, cpb, idle_after=200))
    for level in wave:                              # one sample per core clock
        await FallingEdge(dut.clk)
        host.pin(rx, level)
    assert await host.status() & isa.ST_RX_VALID
    got = [await host.pop() for _ in range(3)]
    assert got == [0x5A, 0x81, None], got
    assert not await host.status() & isa.ST_RX_OVF

    chip = model.Chip()
    chip.set_input(rx, 1)
    chip.clock(4)
    chip.load(prog, CLKDIV=div)
    chip.start()
    for level in wave:
        chip.set_input(rx, level)
        chip.clock()
    e = chip.engines[0]
    assert got == [e.pop() for _ in range(3)]


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def uart_rx_overflow_is_flagged_and_stays_in_frame(dut):
    """Bytes arrive back to back while the host is not listening, and go on
    arriving while it drains the FIFO and for two bytes more. The engine keeps
    the first ones until the RX FIFO is full, drops what does not fit with
    RX_OVF set, and stays in step with the line: everything the host pops,
    during the stream and after it, is a byte that was really sent, in order."""
    div = 4
    cpb = 8 * div
    n = isa.FIFO_DEPTH
    host = await reset(dut)
    prog = asm.assemble((PROGS / "uart_rx.s").read_text())
    rx = prog.pins["RX"]
    host.pin(rx, 1)
    await host.load(prog, CLKDIV=div)
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    # A byte is 10 * cpb = 320 clocks on the line and a host frame is 408. n + 2 bytes come before the host looks.
    # Its status frame and n pops then take (n + 1) * 408 clocks, at 16 bytes 6936, in which 22 more bytes begin.
    # Two more follow, so the stream outlasts the drain: 42 bytes at 16.
    count = n + 2 + -(-(n + 1) * 408 // (10 * cpb)) + 2
    sent = list(range(0x41, 0x41 + count))          # increasing, so "in order" is easy to check
    wave = [1] * 40 + [s for b in sent for s in uart.waveform(b, cpb)] + [1] * 40

    async def line():
        for level in wave:
            await FallingEdge(dut.clk)
            host.pin(rx, level)

    stream = cocotb.start_soon(line())
    await ClockCycles(dut.clk, 40 + (n + 2) * 10 * cpb + 100)   # inside the byte after the first two that did not fit
    st = await host.status()
    assert st & isa.ST_RX_OVF and st & isa.ST_RX_FULL, f"status {st:#04x}"
    got = [await host.pop() for _ in range(n)]      # the stream is still running
    assert not stream.done(), "the stream ended before the host had drained the FIFO"
    await stream
    while len(got) <= len(sent) and (b := await host.pop()) is not None:    # one byte too many ends it
        got.append(b)
    popped = f"the host popped {got}"               # a string: cocotb cuts a list in a message to six items
    assert got[:n] == sent[:n], popped
    assert n < len(got) < len(sent), popped         # more arrived after the drain; some were lost
    assert set(got) <= set(sent) and got == sorted(set(got)), popped    # only real bytes, in order


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def spi_master_loopback_matches_model(dut):
    """MOSI wired back to MISO. The host gets its bytes back, an independent
    decoder reads the frame off the pins, and CS, SCK and MOSI keep the model's
    timing clock for clock."""
    data, n = (0xC3, 0x3C), 800
    host = await reset(dut)
    prog = asm.assemble((PROGS / "spi_master.s").read_text())
    pin = prog.pins
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for b in (len(data) - 1, *data):                # count - 1, then the bytes
        assert await host.push(b)
    trace = []

    async def loopback():
        for _ in range(n):
            await FallingEdge(dut.clk)
            out = int(dut.uo_out.value)
            trace.append(out)
            host.pin(pin["MISO"], (out >> pin["MOSI"]) & 1)

    wire = cocotb.start_soon(loopback())
    await host.cfg("CTRL", isa.CTRL_RUN)
    await wire
    assert [await host.pop() for _ in range(3)] == [*data, None]

    def line(name):
        return [(w >> pin[name]) & 1 for w in trace]
    assert spi.decode(line("CS"), line("SCK"), line("MOSI"), line("MOSI")) == [(list(data),) * 2]

    chip = model.Chip()
    chip.load(prog)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in (len(data) - 1, *data):
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    for _ in range(n):
        chip.set_input(pin["MISO"], (chip.pins.out >> pin["MOSI"]) & 1)
        chip.clock()
    mask, idle = sum(1 << pin[k] for k in ("CS", "SCK", "MOSI")), 1 << pin["CS"]
    rtl = runs_after_idle([w & mask for w in trace], idle)
    ref = runs_after_idle([o & mask for o, _ in chip.trace], idle)
    assert rtl == ref, (rtl, ref)


async def i2c_write(dut, frame, target, div=2, n=4000):
    """Run programs/i2c_master.s on an open-drain bus with an optional target and
    send one write frame. -> (the RTL's bus, the model's bus on an identical setup,
    whatever the host can pop afterwards)."""
    host = await reset(dut)
    prog = asm.assemble((PROGS / "i2c_master.s").read_text())
    sda, scl = prog.pins["SDA"] - 8, prog.pins["SCL"] - 8       # uio bit numbers
    dut.uio_in.value = (1 << sda) | (1 << scl)                  # pull-ups: the bus idles high
    await host.load(prog, CLKDIV=div)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for b in (len(frame) - 1, *frame):
        assert await host.push(b)
    bus = i2c.Bus(target)

    async def wires():      # a line is low while the chip enables that pad with level 0
        for _ in range(n):
            await FallingEdge(dut.clk)
            low = int(dut.uio_oe.value) & ~int(dut.uio_out.value)
            s, c = bus.clock((low >> sda) & 1, (low >> scl) & 1)
            dut.uio_in.value = (s << sda) | (c << scl)

    running = cocotb.start_soon(wires())
    await host.cfg("CTRL", isa.CTRL_RUN)
    await running
    popped = await host.pop()

    chip = model.Chip()
    chip.load(prog, CLKDIV=div)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in (len(frame) - 1, *frame):
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    ref = i2c.Bus(i2c.Target(target.addr, target.stretch) if target else None)
    for _ in range(n):
        low = chip.pins.driving_low()
        s, c = ref.clock((low >> sda) & 1, (low >> scl) & 1)
        chip.set_input(sda + 8, s)
        chip.set_input(scl + 8, c)
        chip.clock()
    return bus, ref, popped


def i2c_runs(bus):
    return runs_after_idle([s | c << 1 for s, c in zip(bus.sda, bus.scl)], 3)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def i2c_write_acked_with_clock_stretching(dut):
    """A target ACKs the address and one data byte and holds SCL low after each
    ACK. The engine waits for it, the target receives the byte, an independent
    decoder reads the bus, and both lines keep the model's timing."""
    target = i2c.Target(0x50, stretch=60)
    bus, ref, popped = await i2c_write(dut, (0xA0, 0x5C), target)
    assert target.data == [0x5C] and popped is None             # no NACK marker
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, True), (0x5C, True)]]
    assert max(n for lvl, n in model.runs(bus.scl) if lvl == 0) >= 60   # the engine waited
    assert i2c_runs(bus) == i2c_runs(ref)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def i2c_write_nack_on_empty_bus(dut):
    """Nobody answers: the address byte is not acknowledged, the engine sends a
    STOP and reports 0xFF to the host."""
    bus, ref, popped = await i2c_write(dut, (0xA0,), None, n=2400)
    assert popped == 0xFF
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, False)]]
    assert i2c_runs(bus) == i2c_runs(ref)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def i2c_write_nack_with_a_byte_left_halts(dut):
    """Nobody answers and the frame has a second byte. The engine reports 0xFF,
    sends one STOP and halts with the bus free: no second START, and the byte
    left over is never sent. STARTs and STOPs are counted here from the lines,
    SDA moving while SCL is high and stays high, and not by the decoder."""
    bus, ref, popped = await i2c_write(dut, (0xA0, 0x12), None, n=2400)
    assert popped == 0xFF
    moves = [bus.sda[i] for i in range(1, len(bus.sda))
             if bus.scl[i] and bus.scl[i - 1] and bus.sda[i] != bus.sda[i - 1]]
    assert (moves.count(0), moves.count(1)) == (1, 1), f"{moves.count(0)} STARTs and {moves.count(1)} STOPs on the bus"
    assert (bus.sda[-1], bus.scl[-1]) == (1, 1), "the bus is not free at the end"
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, False)]]
    assert i2c_runs(bus) == i2c_runs(ref)


PUMP = PROGS / "i2c_pump.s"
GIVE_UP = 16384     # ticks per command byte before a round is called stuck: half of GIVE_UP in tests/test_i2c_read.py


async def pump_read(dut, div, delay=0, give_up=GIVE_UP):
    """The read of docs/i2c-read-brief.md by programs/i2c_pump.s, on the chip and
    in the model, from a target that answers delay clocks late. give_up is the
    ticks per command byte before a round is called stuck."""
    cmds = [9, 8, 0xA0, 1, 0x80, 8, 0x10, 1, 0x80,                         # START, address + write, pointer
            9, 8, 0xA1, 1, 0x80, 8, 0xFF, 1, 0x00, 8, 0xFF, 1, 0x80, 0]    # again, address + read, two bytes, STOP
    host = await reset(dut)
    prog = asm.assemble(PUMP.read_text())
    sda, scl = prog.pins["SDA"] - 8, prog.pins["SCL"] - 8       # uio bit numbers
    dut.uio_in.value = (1 << sda) | (1 << scl)                  # pull-ups: the bus idles high
    await host.load(prog, CLKDIV=div)
    await host.cfg("CTRL", isa.CTRL_CLR)
    chip = model.Chip()
    chip.load(prog, CLKDIV=div)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    target = i2c.Target(0x50, read=[0xC5, 0x3A], delay=delay)
    bus, ref = i2c.Bus(target), i2c.Bus(i2c.Target(0x50, read=[0xC5, 0x3A], delay=delay))

    async def wires():      # the bus on the chip's pads, for the whole test
        while True:
            await FallingEdge(dut.clk)
            low = int(dut.uio_oe.value) & ~int(dut.uio_out.value)
            s, c = bus.clock((low >> sda) & 1, (low >> scl) & 1)
            dut.uio_in.value = (s << sda) | (c << scl)

    def model_clock():
        low = chip.pins.driving_low()
        s, c = ref.clock((low >> sda) & 1, (low >> scl) & 1)
        chip.set_input(sda + 8, s)
        chip.set_input(scl + 8, c)
        chip.clock()

    def levels(b, t0, n):   # one round's run lengths, without the open-ended first and last
        return model.runs(list(zip(b.sda[t0:t0 + n], b.scl[t0:t0 + n])))[1:-1]

    running = cocotb.start_soon(wires())
    got, want, on_chip, in_model = [], [], [], []
    for k in range(0, len(cmds), isa.FIFO_DEPTH):
        for byte in cmds[k:k + isa.FIFO_DEPTH]:                 # both engines are stopped here
            assert await host.push(byte)
            e.push(byte)
        t0 = len(bus.sda)
        await host.cfg("CTRL", isa.CTRL_RUN)
        for _ in range(isa.FIFO_DEPTH * give_up * div // 408 + 1):      # a status frame is 408 clocks
            mark = len(bus.sda)
            st = await host.status()
            if st & isa.ST_STALLED and st & isa.ST_TX_EMPTY and len(set(zip(bus.sda[mark:], bus.scl[mark:]))) == 1:
                break
        else:
            assert False, f"round {k // isa.FIFO_DEPTH}: the engine never came back to wait for a command"
        n = len(bus.sda) - t0
        await host.cfg("CTRL", 0)
        popped = []
        while len(popped) <= isa.FIFO_DEPTH and (byte := await host.pop()) is not None:
            popped.append(byte)
        assert len(popped) <= isa.FIFO_DEPTH, (
            f"round {k // isa.FIFO_DEPTH}: the stopped engine gave more bytes than its RX FIFO holds: {popped}")
        got += popped
        on_chip += levels(bus, t0, n)

        m0 = len(ref.sda)
        model_clock()                                           # one stopped clock restarts the divider, as on the chip
        e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        for _ in range(n):
            model_clock()
        e.host_cfg(isa.CFG["CTRL"], 0)
        while (byte := e.pop()) is not None:
            want.append(byte)
        in_model += levels(ref, m0, n + 1)
    running.cancel()

    assert got == want == [0xA0, 0, 0x10, 0, 0xA1, 0, 0xC5, 0, 0x3A, 1], f"the chip gave {got}, the model {want}"
    assert target.data == [0x10]                                # the pointer byte reached the target
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, True), (0x10, True)],
                                            [(0xA1, True), (0xC5, True), (0x3A, False)]]
    assert on_chip == in_model, (on_chip, in_model)


# The timeout outlasts the test's own message for a stuck round. pump_read gives a round up after
# FIFO_DEPTH * GIVE_UP * div // 408 + 1 status frames: at 16 bytes 1286 frames, 10.49 ms, and the last round
# starts under 0.7 ms into the test. 10.49 ms is computed from that loop bound, not run with a stuck pump.
@cocotb.test(skip=not PUMP.exists(), timeout_time=12, timeout_unit="ms")
async def i2c_read_with_repeated_start_matches_model(dut):
    """programs/i2c_pump.s on the chip: a pointer write, a repeated START and two
    bytes read from a target, ACK then NACK. The read takes 23 command bytes and
    the TX FIFO holds sixteen, so the host refills it in rounds with the engine
    stopped, which holds the bus as it is. A round has no clock budget: it ends
    when a status frame shows the engine waiting on an empty TX FIFO and the bus
    did not move during that frame. The results, the decoded bus and the length
    of every level on both lines match the model."""
    await pump_read(dut, div=2)


PUMP_400K = 10      # the pump's CLKDIV for 400 kHz at the bench's 50 MHz clock, from the table in tests/test_i2c_read.py
LATE = 48           # clocks of 20 ns: the longest data valid time at 400 kHz, 900 ns, and the 50 ns of the margin rule
LONGEST = 16 * isa.DEPTH    # ticks: every word of a program once, each at full delay


# The timeout outlasts the test's own message for a stuck round, as above: FIFO_DEPTH * LONGEST * PUMP_400K // 408 + 1
# status frames, at 16 bytes 402 frames, 3.28 ms, and the last round starts under 0.8 ms into the test. 3.28 ms is
# computed from that loop bound, not run with a stuck pump.
@cocotb.test(skip=not PUMP.exists(), timeout_time=5, timeout_unit="ms")
async def i2c_read_from_a_late_target_matches_model(dut):
    """The same read at the pump's 400 kHz divider from a target that answers
    late: every level it puts on SDA, an ACK, a data bit or a release, comes
    1 + LATE clocks after the SCL fall, where the target of the test above
    takes one. A pump that looks at SDA before that time is over reads the bit
    before. tests/test_i2c_late_target.py has the contract and every other
    delay, in the model. The checks are those of the test above, and the model
    has a target with the same delay.

    A round is called stuck after LONGEST ticks per command byte, 0.82 ms, and
    not after the 13 ms that the bound of the test above comes to at this
    CLKDIV: a stuck pump fails with the round's message, inside the timeout."""
    await pump_read(dut, div=PUMP_400K, delay=LATE, give_up=LONGEST)


TARGET = PROGS / "spi_target.s"


async def spi_target_frames(dut, frames, back):
    """programs/spi_target.s on the chip, with a bench controller on its pins.
    back waits in the TX FIFO when the engine starts, and these frames come in
    at 1 MHz with nobody pushing or popping. The controller and an independent
    decoder read the queued bytes off MISO, the host pops the bytes that came
    in, and MISO has the model's level on every clock. The bus is idle before
    the first frame and after the last for as long as every word of the
    program takes at full delay, so the test does not depend on how fast the
    program starts or finishes. -> the status before the start and after the
    last frame, before the host pops."""
    sent = [byte for frame in frames for byte in frame]
    cuts = [sum(len(f) for f in frames[:k]) for k in range(len(frames) + 1)]
    answers = [back[a:b] for a, b in zip(cuts, cuts[1:])]       # what the controller must read, frame by frame
    host = await reset(dut)
    prog = asm.assemble(TARGET.read_text())
    pin = prog.pins
    longest = 16 * isa.DEPTH * max(prog.cfg.get("CLKDIV", 1), 1)
    ctl = spi.Controller(25).idle(longest)
    for frame in frames:
        ctl.frame(frame)
    ctl.idle(longest)
    wires = list(zip(ctl.cs, ctl.sck, ctl.mosi))

    host.pin(pin["CS"], 1)                                      # no frame is under way when the engine starts
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for byte in back:
        assert await host.push(byte)
    before = await host.status()
    await host.cfg("CTRL", isa.CTRL_RUN)
    miso = []
    for levels in wires:
        await FallingEdge(dut.clk)
        miso.append((int(dut.uo_out.value) >> pin["MISO"]) & 1)
        for name, level in zip(("CS", "SCK", "MOSI"), levels):
            host.pin(pin[name], level)
    after = await host.status()
    got = [await host.pop() for _ in range(len(sent) + 1)]
    assert got == [*sent, None], f"the host popped {got}"
    assert not after & isa.ST_RX_OVF, f"status {after:#04x}"
    assert ctl.read(miso) == answers, f"the controller read {ctl.read(miso)}"
    assert spi.decode(ctl.cs, ctl.sck, ctl.mosi, miso) == list(zip(frames, answers))

    chip = model.Chip()
    chip.set_input(pin["CS"], 1)
    chip.clock(4)
    chip.load(prog)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for byte in back:
        e.push(byte)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    # The engine's first clock with RUN set is the fifth after the last SCK edge
    # of the host's frame: synchronizer, edge detect, command, RUN. cfg() returns
    # 3 * SCK_HALF clocks after that edge and the first sample above is taken
    # before the next one, so the model is this far along when the wires start.
    chip.clock(3 * SCK_HALF - 4)
    ref = []
    for levels in wires:
        for name, level in zip(("CS", "SCK", "MOSI"), levels):
            chip.set_input(pin[name], level)
        ref.append((chip.pins.out >> pin["MISO"]) & 1)
        chip.clock()
    differ = [t for t in range(len(wires)) if miso[t] != ref[t]]
    assert not differ, f"MISO differs from the model on {len(differ)} clocks, first at clock {differ[0]}"
    assert [e.pop() for _ in range(len(sent) + 1)] == got
    return before, after


@cocotb.test(skip=not TARGET.exists(), timeout_time=1, timeout_unit="ms")
async def spi_target_frames_match_model(dut):
    """Four bytes wait in the TX FIFO when the engine starts, and two frames,
    of one byte and of three, carry four bytes each way."""
    sent, back = [0xC5, 0x3A, 0x96, 0x0F], [0x1E, 0xD2, 0x47, 0xA9]
    await spi_target_frames(dut, [sent[:1], sent[1:]], back)


@cocotb.test(skip=not TARGET.exists(), timeout_time=2, timeout_unit="ms")
async def spi_target_takes_a_burst_as_long_as_a_fifo(dut):
    """One frame carries as many bytes each way as a FIFO holds, and the host
    neither pushes nor pops while it runs. The TX FIFO is full when the engine
    starts and empty after the frame, and the RX FIFO is then full with
    RX_OVF clear: the whole burst went through both FIFOs and nothing was
    dropped. The bytes are those of the burst in tests/test_spi_target.py."""
    sent = [(37 * k + 11) & 0xFF for k in range(isa.FIFO_DEPTH)]
    back = [(149 * k + 7) & 0xFF for k in range(isa.FIFO_DEPTH)]
    before, after = await spi_target_frames(dut, [sent], back)
    assert before & isa.ST_TX_FULL, f"status {before:#04x} before the start: the TX FIFO is not full"
    assert after & isa.ST_RX_FULL and after & isa.ST_TX_EMPTY, f"status {after:#04x} after the frame"


def frames_of(levels, reset=2500):
    """Split a per-clock WS2812 trace at its reset gaps (2500 clocks is 50 us):
    -> one run-length list per frame, without the idle time around it."""
    frames, current = [], []
    for level, n in model.runs(levels):
        if not level and (n >= reset or not current):
            if current:
                frames.append(current)
            current = []
        else:
            current.append((level, n))
    return frames


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def ws2812_frames_match_model(dut):
    """programs/ws2812.s on the chip. Two frames pushed through the host port
    leave the pin inside the WS2812B datasheet windows, an independent decoder
    reads them back, and every pulse and gap has the model's length to the
    clock. The host here needs 408 clocks per byte; the program takes 486."""
    frames = [[0x10, 0x80, 0x01, 0xFF, 0x00, 0xA5], [0x55, 0xAA, 0x0F]]
    host = await reset(dut)
    prog = asm.assemble((PROGS / "ws2812.s").read_text())
    din = prog.pins["DIN"]
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    trace = []
    sampler = cocotb.start_soon(sample(dut, din, 13000, trace))
    await host.cfg("CTRL", isa.CTRL_RUN)
    for data in frames:
        for byte in data:
            assert await host.push(byte)
        await ClockCycles(dut.clk, 4000)             # the rest of the frame, then a reset gap over 50 us
    await sampler
    assert ws2812.decode(trace, 50_000_000) == frames
    idle = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY
    assert await host.status() == idle               # frame out: the engine waits in PULL

    chip = model.Chip()
    chip.load(prog)
    chip.start()
    paced = model.Host(chip)
    for data in frames:
        paced.send(*data)
        for _ in range(8000):
            paced.clock()
            chip.clock()
    on_chip, in_model = frames_of(trace), frames_of(chip.pin_trace(din))
    assert len(on_chip) == len(frames) and on_chip == in_model

    
# ---- four engines

def alone(prog, pushes, n, wires=None, **cfg):
    """The model running this one program on engine 0 with nothing else loaded:
    the pushes go in while stopped, then n clocks. -> the Chip, for its traces."""
    chip = model.Chip()
    chip.load(prog, **cfg)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in pushes:
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    for _ in range(n):
        if wires:
            wires(chip)
        chip.clock()
    return chip


ECHO = """
loop: PULL
      MOV  ISR, OSR
      PUSH
      JMP  loop
"""


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def engines_are_addressed_separately(dut):
    """Host commands reach the engine they name and no other. Stopped: pushes
    fill one TX FIFO and a clear empties one. Then all four engines get the same
    echo program, and one word is patched on engines 1 and 3 only, so that those
    two return each byte inverted. Every engine gives back its own bytes its own
    way, so program words, config, pushes and pops are all per engine."""
    host = await reset(dut)
    for eng in range(4):
        for i in range(isa.FIFO_DEPTH if eng == 3 else eng + 1):    # one, two and three bytes; engine 3 a full FIFO
            assert await host.push(i, eng=eng)
    assert [await host.status(eng) for eng in range(4)] == [0, 0, 0, isa.ST_TX_FULL]
    await host.cfg("CTRL", isa.CTRL_CLR, eng=1)
    assert [await host.status(eng) for eng in range(4)] == [0, isa.ST_TX_EMPTY, 0, isa.ST_TX_FULL]

    echo = asm.assemble(ECHO)
    inverted = asm.assemble(ECHO.replace("OSR", "~OSR")).words[1]
    for eng in range(4):
        await host.load(echo, eng=eng, CLKDIV=1)
    for eng in range(4):
        await host.cfg("PTR", 1, eng=eng)                       # every write pointer on the MOV
    for eng in (1, 3):
        await host.xfer(isa.CMD_PROG, eng, 0, inverted)         # must change this engine only
    for eng in range(4):
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    for eng in range(4):
        for i in range(3):
            assert await host.push(0x10 * eng + i, eng=eng)
    for eng in range(4):
        flip = 0xFF if eng % 2 else 0x00
        got = [await host.pop(eng) for _ in range(4)]
        assert got == [(0x10 * eng + i) ^ flip for i in range(3)] + [None], (eng, got)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def higher_engine_wins_a_pin_conflict(dut):
    """Three engines write the same output on every clock: engine 0 writes 1,
    engine 1 writes 0, engine 2 writes 1. The pin always shows the value from
    the highest-numbered engine that is running, as the spec says."""
    pin, n = 5, 40
    host = await reset(dut)
    for eng, level in enumerate((1, 0, 1)):
        prog = asm.assemble(f"SETP PIN {pin}, {level}\n" * 64)          # no JMP: writes every tick; word 0 follows word 63
        await host.load(prog, eng=eng, CLKDIV=1)

    async def levels_after(eng, ctrl):
        await host.cfg("CTRL", ctrl, eng=eng)
        seen = []
        await sample(dut, pin, n, seen)
        return set(seen)

    assert await levels_after(0, isa.CTRL_RUN) == {1}
    assert await levels_after(1, isa.CTRL_RUN) == {0}           # engine 1 outranks engine 0
    assert await levels_after(2, isa.CTRL_RUN) == {1}           # engine 2 outranks both
    assert await levels_after(2, 0) == {0}                      # engine 2 stopped: engine 1 decides
    assert await levels_after(1, 0) == {1}


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def four_protocols_run_at_once(dut):
    """UART transmit, UART receive, an SPI controller and an I2C controller, one
    per engine, all busy at the same time. The UART bytes cross from engine 0 to
    engine 1 over a wire, SPI loops MOSI back to MISO and I2C writes to a target
    that stretches the clock. Independent decoders read all three buses, the
    three frames overlap in time, and every engine keeps, clock for clock, the
    timing the model gives that program running alone."""
    udiv, sdiv, idiv, n = 8, 40, 10, 6000
    uart_data, spi_data, i2c_frame = (0x5A, 0xA3, 0x00, 0xFF), (0xC3, 0x3C), (0xA0, 0x5C)
    host = await reset(dut)
    tx, rx, sp, ic = (asm.assemble((PROGS / f"{name}.s").read_text())
                      for name in ("uart_tx", "uart_rx", "spi_master", "i2c_master"))
    sda, scl = ic.pins["SDA"] - 8, ic.pins["SCL"] - 8           # uio bit numbers
    dut.uio_in.value = (1 << sda) | (1 << scl)                  # I2C pull-ups
    host.pin(rx.pins["RX"], 1)                                  # the UART line idles high
    for eng, (prog, div) in enumerate(((tx, udiv), (rx, udiv), (sp, sdiv), (ic, idiv))):
        await host.load(prog, eng=eng, CLKDIV=div)
        await host.cfg("CTRL", isa.CTRL_CLR, eng=eng)
    for b in (len(spi_data) - 1, *spi_data):
        assert await host.push(b, eng=2)
    for b in (len(i2c_frame) - 1, *i2c_frame):
        assert await host.push(b, eng=3)
    await host.cfg("CTRL", isa.CTRL_RUN, eng=0)                 # TX goes high and waits for a byte
    target = i2c.Target(0x50, stretch=60)
    bus, outs = i2c.Bus(target), []

    async def bench():      # the wires between pins, and every output sampled once per clock
        for _ in range(n):
            await FallingEdge(dut.clk)
            out = int(dut.uo_out.value)
            outs.append(out)
            host.pin(rx.pins["RX"], (out >> tx.pins["TX"]) & 1)         # UART TX -> UART RX
            host.pin(sp.pins["MISO"], (out >> sp.pins["MOSI"]) & 1)     # SPI MOSI -> MISO
            low = int(dut.uio_oe.value) & ~int(dut.uio_out.value)
            s, c = bus.clock((low >> sda) & 1, (low >> scl) & 1)
            dut.uio_in.value = (s << sda) | (c << scl)

    wires = cocotb.start_soon(bench())
    for eng in (1, 2, 3):
        await host.cfg("CTRL", isa.CTRL_RUN, eng=eng)
    for b in uart_data:                                         # pushed while the other three run
        assert await host.push(b, eng=0)
    await wires

    def line(idx):
        return [(o >> idx) & 1 for o in outs]
    tx_line, sck = line(tx.pins["TX"]), line(sp.pins["SCK"])
    busy = [[i for i, v in enumerate(trace) if v == active]
            for trace, active in ((tx_line, 0), (sck, 1), (bus.scl, 0))]
    assert max(b[0] for b in busy) < min(b[-1] for b in busy)   # the three frames overlap in time

    assert uart.decode(tx_line, 8 * udiv) == list(uart_data)
    assert [await host.pop(1) for _ in range(5)] == [*uart_data, None]
    mosi = line(sp.pins["MOSI"])
    assert spi.decode(line(sp.pins["CS"]), sck, mosi, mosi) == [(list(spi_data),) * 2]
    assert [await host.pop(2) for _ in range(3)] == [*spi_data, None]
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, True), (0x5C, True)]]
    assert target.data == [0x5C] and await host.pop(3) is None
    assert not any([await host.status(eng) & isa.ST_RX_OVF for eng in range(4)])

    ref = alone(tx, uart_data, n, CLKDIV=udiv)
    assert runs_after_idle(tx_line, 1) == runs_after_idle(ref.pin_trace(tx.pins["TX"]), 1)

    def loop(chip):
        chip.set_input(sp.pins["MISO"], (chip.pins.out >> sp.pins["MOSI"]) & 1)
    ref = alone(sp, (len(spi_data) - 1, *spi_data), n, loop, CLKDIV=sdiv)
    mask, idle = sum(1 << sp.pins[k] for k in ("CS", "SCK", "MOSI")), 1 << sp.pins["CS"]
    assert (runs_after_idle([o & mask for o in outs], idle)
            == runs_after_idle([o & mask for o, _ in ref.trace], idle))

    ref_bus = i2c.Bus(i2c.Target(0x50, stretch=60))

    def pulled(chip):
        low = chip.pins.driving_low()
        s, c = ref_bus.clock((low >> sda) & 1, (low >> scl) & 1)
        chip.set_input(sda + 8, s)
        chip.set_input(scl + 8, c)
    alone(ic, (len(i2c_frame) - 1, *i2c_frame), n, pulled, CLKDIV=idiv)
    assert i2c_runs(bus) == i2c_runs(ref_bus)


# ---- links between engines, and the RX_OVF clear

@cocotb.test(timeout_time=4, timeout_unit="ms")
async def link_carries_bytes_between_engines(dut):
    """Engines 0 and 1 both echo. Engine 1's TX FIFO is linked to engine 0's RX
    FIFO, so a byte pushed to engine 0 comes back from engine 1 with no host
    command in between. The host is refused on both linked FIFOs, and when
    nobody pops, every stage fills, the chain stops and no byte is lost."""
    host = await reset(dut)
    echo = asm.assemble(ECHO)
    for eng in (0, 1):
        await host.load(echo, eng=eng, CLKDIV=1)
    await host.cfg("LINK", isa.LINK_EN | 0, eng=1)              # engine 1 TX <- engine 0 RX
    for eng in (0, 1):
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    st = await host.status(1)
    assert st & isa.ST_TX_FULL and st & isa.ST_TX_EMPTY         # reads full to the host, yet is empty
    assert not await host.push(0xEE, eng=1)                     # and it refuses the host's byte
    most = 4 * isa.FIFO_DEPTH + 2                               # 4 full FIFOs, one byte in each engine
    sent = []
    for b in range(1, most + 2):                                # push until the whole chain is full: at most one too many
        if not await host.push(b, eng=0):
            break
        sent.append(b)
    assert len(sent) == most, f"the chain took {len(sent)} bytes, not {most}: {sent}"
    _, st, head = await host.xfer(isa.CMD_POP, eng=0)           # engine 0's RX FIFO is full
    assert not st & isa.ST_RX_VALID and head == 0               # a linked RX FIFO reads empty: refused
    assert st & isa.ST_RX_FULL                                  # RX_FULL still shows the backlog
    got = []
    while len(got) <= len(sent) and (b := await host.pop(1)) is not None:
        got.append(b)
    assert got == sent, f"the host pushed {sent} and popped {got}"


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def higher_engine_wins_a_shared_link_source(dut):
    """Engines 1 and 2 both link to engine 0's RX FIFO. Engine 2, the higher
    number, gets every byte, also while its own TX FIFO is full: nothing is
    ever split between them or copied to both. When engine 2's link is
    switched off, engine 1 takes over."""
    host = await reset(dut)
    echo = asm.assemble(ECHO)
    for eng in range(3):
        await host.load(echo, eng=eng, CLKDIV=1)
    for eng in (1, 2):
        await host.cfg("LINK", isa.LINK_EN | 0, eng=eng)
    for eng in (0, 1):                                          # engine 2 stays stopped for now
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    most = 3 * isa.FIFO_DEPTH + 1                               # 3 full FIFOs, one byte in engine 0
    sent = []
    for b in range(1, most + 2):                                # until every stage is full: at most one push too many
        if not await host.push(b, eng=0):
            break
        sent.append(b)
    assert len(sent) == most, f"the stages took {len(sent)} bytes, not {most}: {sent}"
    assert await host.pop(1) is None                            # nothing went to the lower engine
    await host.cfg("CTRL", isa.CTRL_RUN, eng=2)                 # no CLR: its TX FIFO is full
    got = []
    while len(got) <= len(sent) and (b := await host.pop(2)) is not None:
        got.append(b)
    assert got == sent, f"the host pushed {sent} and popped {got}"
    assert await host.pop(1) is None

    await host.cfg("LINK", 0, eng=2)                            # engine 1's link is the only one left
    assert not await host.status(2) & isa.ST_TX_FULL            # engine 2's TX FIFO is the host's again
    for b in (0x71, 0x72):
        assert await host.push(b, eng=0)
    assert [await host.pop(1) for _ in range(3)] == [0x71, 0x72, None]
    assert await host.pop(2) is None


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def uart_bytes_cross_a_link_without_the_host(dut):
    """uart_rx on engine 3, uart_tx on engine 0, linked: a higher engine feeds a
    lower one. Frames arriving on the RX pin leave on the TX pin with no host
    traffic at all, and the TX line keeps the model's timing clock for clock."""
    div, data = 8, (0x5A, 0xA3, 0x00, 0xFF, 0x3C)
    cpb = 8 * div
    host = await reset(dut)
    tx, rx = (asm.assemble((PROGS / f"{name}.s").read_text()) for name in ("uart_tx", "uart_rx"))
    host.pin(rx.pins["RX"], 1)
    await host.load(rx, eng=3, CLKDIV=div)
    await host.load(tx, eng=0, CLKDIV=div)
    await host.cfg("LINK", isa.LINK_EN | 3, eng=0)              # engine 0 TX <- engine 3 RX
    for eng in (0, 3):
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    wave = [1] * cpb                                            # every gap is a whole number of ticks
    for b in data:
        wave += uart.waveform(b, cpb, idle_after=2 * cpb)
    wave += [1] * 12 * cpb
    trace = []
    for level in wave:
        await FallingEdge(dut.clk)
        trace.append((int(dut.uo_out.value) >> tx.pins["TX"]) & 1)
        host.pin(rx.pins["RX"], level)
    assert uart.decode(trace, cpb) == list(data)
    assert not await host.status(3) & isa.ST_RX_OVF             # nothing was dropped on the way

    chip = model.Chip(nengines=4)
    chip.set_input(rx.pins["RX"], 1)
    chip.clock(4)
    chip.load(rx, eng=3, CLKDIV=div)
    chip.load(tx, eng=0, CLKDIV=div)
    chip.engines[0].host_cfg(isa.CFG["LINK"], isa.LINK_EN | 3)
    chip.start(0)
    chip.start(3)
    t0 = len(chip.trace)
    for level in wave:
        chip.set_input(rx.pins["RX"], level)
        chip.clock()
    assert runs_after_idle(trace, 1) == runs_after_idle(chip.pin_trace(tx.pins["TX"])[t0:], 1)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def uart_to_spi_bridge(dut):
    """uart_rx on engine 1 feeds spi_master on engine 2 through a link. The
    bytes count - 1, 0xC3, 0x3C arrive as UART frames and leave as one SPI
    frame, framed by the count byte, with no host traffic in between."""
    div, n = 8, 4200
    cpb = 8 * div
    host = await reset(dut)
    rx, sp = (asm.assemble((PROGS / f"{name}.s").read_text()) for name in ("uart_rx", "spi_master"))
    host.pin(rx.pins["RX"], 1)
    await host.load(rx, eng=1, CLKDIV=div)
    await host.load(sp, eng=2, CLKDIV=4)
    await host.cfg("LINK", isa.LINK_EN | 1, eng=2)              # engine 2 TX <- engine 1 RX
    for eng in (2, 1):
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    wave = [1] * cpb
    for b in (1, 0xC3, 0x3C):
        wave += uart.waveform(b, cpb, idle_after=cpb)
    wave += [1] * (n - len(wave))
    outs = []
    for level in wave:
        await FallingEdge(dut.clk)
        out = int(dut.uo_out.value)
        outs.append(out)
        host.pin(rx.pins["RX"], level)
        host.pin(sp.pins["MISO"], (out >> sp.pins["MOSI"]) & 1)

    def line(name):
        return [(o >> sp.pins[name]) & 1 for o in outs]
    assert spi.decode(line("CS"), line("SCK"), line("MOSI"), line("MOSI")) == [([0xC3, 0x3C],) * 2]
    assert [await host.pop(2) for _ in range(3)] == [0xC3, 0x3C, None]


SELF_LINK = """
.pin DONE 0
.cfg CLKDIV 1
       SET  X, 42
       MOV  ISR, X
       PUSH                    ; the byte goes into this engine's own RX FIFO
       PULL                    ; and comes back through its TX FIFO, or this stalls for ever
       MOV  Y, OSR
       JMP  X!=Y, halt
       SETP PIN DONE, 1        ; the same byte came back
halt:  JMP  halt
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def an_engine_can_link_to_itself(dut):
    """Engine 2's TX FIFO is linked to its own RX FIFO. Its program pushes a
    byte and pulls the same byte back with no host frame in between. Without
    the link the PULL would stall for ever."""
    host = await reset(dut)
    prog = asm.assemble(SELF_LINK)
    await host.load(prog, eng=2)
    await host.cfg("LINK", isa.LINK_EN | 2, eng=2)
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=2)
    st = await host.status(2)                                   # no wait needed: a frame is ~200 clocks
    assert not st & isa.ST_STALLED, f"status {st:#04x}"
    assert (int(dut.uo_out.value) >> prog.pins["DONE"]) & 1


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def rx_ovf_clears_without_clearing_the_engine(dut):
    """Two UART frames more than the RX FIFO holds arrive and nobody pops: the
    FIFO fills, two are dropped and RX_OVF is set. CTRL bit 2 clears the flag
    and nothing else: the engine keeps running, the bytes stay in the full
    FIFO, and the next frame is received as usual."""
    div = 4
    cpb = 8 * div
    n = isa.FIFO_DEPTH
    sent = list(range(0x41, 0x41 + n + 3))          # n are kept, two are dropped, one comes later: all different
    host = await reset(dut)
    prog = asm.assemble((PROGS / "uart_rx.s").read_text())
    rx = prog.pins["RX"]
    host.pin(rx, 1)
    await host.load(prog, CLKDIV=div)
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)

    async def frames(*data):
        wave = [1] * cpb + [s for b in data for s in uart.waveform(b, cpb)] + [1] * 2 * cpb
        for level in wave:
            await FallingEdge(dut.clk)
            host.pin(rx, level)

    await frames(*sent[:n + 2])
    st = await host.status()
    assert st & isa.ST_RX_OVF and st & isa.ST_RX_FULL, f"status {st:#04x}"
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR_OVF)
    st = await host.status()
    assert not st & isa.ST_RX_OVF, f"status {st:#04x}"
    assert st & isa.ST_RUNNING and st & isa.ST_RX_FULL, f"status {st:#04x}"
    got = [await host.pop() for _ in range(n + 1)]
    assert got == sent[:n] + [None], f"the host popped {got}"
    await frames(sent[-1])
    assert await host.pop() == sent[-1]
    assert not await host.status() & isa.ST_RX_OVF


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def a_drop_beats_the_rx_ovf_clear_in_the_same_clock(dut):
    """A memory full of PUSH NOBLOCK at CLKDIV 1: once the RX FIFO is full, a byte is dropped
    on every clock. A CTRL write that stops the engine and clears RX_OVF lands
    in a clock where the engine still runs and still drops a byte, so the flag
    stays set: a drop is never lost to the clear. Once the engine has stopped,
    the same write clears it."""
    host = await reset(dut)
    await host.load(asm.assemble("PUSH NOBLOCK\n" * 64), CLKDIV=1)     # word 0 follows word 63
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    assert await host.status() & isa.ST_RX_OVF
    await host.cfg("CTRL", isa.CTRL_CLR_OVF)                    # RUN = 0: its last clock drops a byte
    st = await host.status()
    assert st & isa.ST_RX_OVF and not st & isa.ST_RUNNING, f"status {st:#04x}"
    await host.cfg("CTRL", isa.CTRL_CLR_OVF)                    # stopped: nothing is dropped any more
    assert not await host.status() & isa.ST_RX_OVF


# ---- two pages of program memory

TWO_PROGRAMS = (
    ".pin FIRST 1\n"
    + ".pin OTHER 2\n"
    + "      SETP PIN FIRST, 1\n"       # word 0
    + "      NOP\n" * 30                # words 1 to 30
    + "halt: JMP  halt\n"               # word 31, the last of page 0
    + "      SETP PIN OTHER, 1\n" * 8   # words 32 to 39, where uart_tx.s goes afterwards
)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def two_programs_share_one_memory(dut):
    """Engine 3 holds two programs at the same time, one in each 32-word
    page of its memory. The first load starts at PTR 0 and runs on over word 31
    with no other PTR write, so it leaves eight words in page 1 that raise
    output OTHER. A second load at PTR 32 replaces them with programs/uart_tx.s
    as shipped. Started at START 0, the engine raises output FIRST and nothing
    else. Stopped, then started again with START 32 and CLR, it sends two
    bytes: an independent decoder reads them, and TX keeps the timing of the
    model, loaded and started the same way."""
    eng, div, data = 3, 4, (0x5A, 0xA3)
    host = await reset(dut)
    first = asm.assemble(TWO_PROGRAMS)
    tx = asm.assemble((PROGS / "uart_tx.s").read_text())
    assert len(first.words) == 32 + len(tx.words) and first.labels == {"halt": 31}
    cfg = {**tx.cfg, "CLKDIV": div}
    only_first = (1 << first.pins["FIRST"], 0)                  # output levels, directions

    await host.load(first, eng=eng)                             # PTR 0, then 40 words: PTR + 1 goes from 31 on to 32
    await host.cfg("PTR", 32, eng=eng)
    for w in tx.words:
        await host.xfer(isa.CMD_PROG, eng, 0, w)
    for name, v in cfg.items():
        await host.cfg(name, v, eng=eng)

    await host.cfg("START", 0, eng=eng)
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    st = await host.status(eng)                                 # 408 clocks: the 32 words of page 0 take 128
    out = (int(dut.uo_out.value) & 0x7F) | (int(dut.uio_out.value) << 8)    # output 7 is the host port's MISO
    oe = int(dut.uio_oe.value)
    assert (out, oe) == only_first, f"started at 0: outputs {out:#06x}, directions {oe:#04x}, status {st:#04x}"
    await host.cfg("CTRL", 0, eng=eng)

    await host.cfg("START", 32, eng=eng)
    await host.cfg("CTRL", isa.CTRL_CLR, eng=eng)               # still stopped: pc <= START, both FIFOs emptied
    for b in data:
        assert await host.push(b, eng=eng)
    n = len(data) * 10 * 8 * div + 1200
    trace = []
    sampler = cocotb.start_soon(sample(dut, tx.pins["TX"], n, trace))
    await host.cfg("CTRL", isa.CTRL_RUN, eng=eng)
    await sampler
    got = uart.decode(trace, 8 * div)
    assert got == list(data), f"started at 32: the decoder read {got}"
    assert await host.status(eng) & isa.ST_TX_EMPTY

    chip = model.Chip(nengines=4)
    e = chip.engines[eng]
    chip.load(first, eng=eng)
    e.host_cfg(isa.CFG["PTR"], 32)
    for w in tx.words:
        e.host_prog(w)
    for name, v in cfg.items():
        e.host_cfg(isa.CFG[name], v)
    e.host_cfg(isa.CFG["START"], 0)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    chip.clock(408)
    assert (chip.pins.out, chip.pins.oe) == only_first, f"the model started at 0: {chip.pins.out:#06x}, {chip.pins.oe:#04x}"
    e.host_cfg(isa.CFG["CTRL"], 0)
    e.host_cfg(isa.CFG["START"], 32)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in data:
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(n)
    rtl, ref = runs_after_idle(trace, 1), runs_after_idle(chip.pin_trace(tx.pins["TX"]), 1)
    assert rtl == ref, f"TX runs on the chip {rtl} and in the model {ref}"


# ---- 16-byte FIFOs

@cocotb.test(timeout_time=3, timeout_unit="ms")
async def sixteen_bytes_go_through_both_fifos(dut):
    """The echo program on engine 2, in three rounds of 5, 16 and 16
    bytes with no CLR in between, so that the later rounds start in the middle
    of the storage and the pointers of both FIFOs go once around. In a round of
    16 the stopped engine takes sixteen pushes and refuses a seventeenth with
    TX_FULL set. Running, it moves them all to the RX FIFO, which shows RX_FULL
    without RX_OVF. The host then pops every byte in order, and one more pop
    gives nothing."""
    eng = 2
    host = await reset(dut)
    await host.load(asm.assemble(ECHO), eng=eng, CLKDIV=1)
    moved = isa.ST_RX_VALID | isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY     # all echoed, waiting in PULL
    first = 0x31
    for count in (5, 16, 16):
        data = list(range(first, first + count))                # no byte comes twice in the whole test
        first += count
        for k, b in enumerate(data):                            # the engine is stopped
            assert await host.push(b, eng=eng), f"round of {count}: push {k + 1} was refused"
        if count == 16:                                         # refused: TX_FULL is set in its status byte
            assert not await host.push(0xEE, eng=eng), "a seventeenth push was accepted"
        await host.cfg("CTRL", isa.CTRL_RUN, eng=eng)           # no CLR: it would empty both FIFOs
        st = await host.status(eng)                             # 16 bytes take 64 clocks, the frame 408
        assert st == moved | (isa.ST_RX_FULL if count == 16 else 0), f"round of {count}: status {st:#04x}"
        await host.cfg("CTRL", 0, eng=eng)
        got = [await host.pop(eng) for _ in range(count + 1)]
        assert got == data + [None], f"round of {count}: the host popped {got}"


# ---- the CRC instruction and POLY, config register 7 (docs/isa-v1.md, "CRC register")

async def pop_crc(host, eng):
    """The two bytes a program pushed, CRCL then CRCH, as one number."""
    low, high = await host.pop(eng), await host.pop(eng)
    assert low is not None and high is not None, f"engine {eng} pushed {low}, {high}"
    return high << 8 | low


POLY_BACK = """
      CRC  ONES         ; POLY is 1 here, so the register is 1
      PULL              ; the host writes the POLY under test, then pushes a 0
      CRC  OSR          ; bit 0 of the register is 1 and the bit taken is 0: the register becomes POLY
      MOV  ISR, CRCL
      PUSH
      MOV  ISR, CRCH
      PUSH
done: JMP  done
"""


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def poly_is_sixteen_bits_for_each_engine(dut):
    """POLY read back through the CRC register: with the register at 1, one
    CRC step with a 0 bit leaves POLY itself there. Every engine gets its own
    value, with every bit both ways across the four, so a write that reaches
    another engine, a register of fewer than 16 bits or two bits swapped
    shows. CLR keeps POLY and clears the CRC register; a reset clears both."""
    host = await reset(dut)
    prog = asm.assemble(POLY_BACK)
    values = (0xFFFF, 0x5A3C, 0xA5C3, 0x8001)
    for eng in range(4):
        await host.load(prog, eng=eng, SHIFT=isa.SHIFT_OUT_RIGHT, POLY=1)
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    for eng in range(4):                                    # all four are written before any is used
        await host.cfg("POLY", values[eng], eng=eng)
    for eng in range(4):
        assert await host.push(0, eng=eng)
    got = [await pop_crc(host, eng) for eng in range(4)]
    assert got == list(values), [hex(v) for v in got]

    # CLR: the program starts again. CRC ONES now loads ones up to the top bit of the POLY that CLR kept,
    # and the same step turns that into (ones >> 1) xor POLY.
    for eng in range(4):
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    for eng in range(4):
        assert await host.push(0, eng=eng)
    got = [await pop_crc(host, eng) for eng in range(4)]
    want = [(isa.crc_ones(v) >> 1) ^ v for v in values]
    assert want == [0x8000, 0x65C3, 0xDA3C, 0xFFFE]
    assert got == want, [hex(v) for v in got]

    # CLR clears the CRC register: without a load, a step with a 0 bit leaves 0
    no_load = asm.assemble(POLY_BACK.replace("CRC  ONES ", "NOP       "))
    assert no_load.words[1:] == prog.words[1:]
    for eng in range(4):
        await host.cfg("CTRL", 0, eng=eng)                  # the register holds the value just popped
        await host.cfg("PTR", 0, eng=eng)
        await host.xfer(isa.CMD_PROG, eng, 0, no_load.words[0])
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
        assert await host.push(0, eng=eng)
    got = [await pop_crc(host, eng) for eng in range(4)]
    assert got == [0, 0, 0, 0], [hex(v) for v in got]

    # a reset clears POLY: CRC ONES loads nothing and the step leaves 0. Program memory keeps its words
    # through a reset, and the first word goes in again as it was.
    for eng in range(4):
        await host.cfg("CTRL", 0, eng=eng)
        await host.cfg("PTR", 0, eng=eng)
        await host.xfer(isa.CMD_PROG, eng, 0, prog.words[0])
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 8)
    for eng in range(4):
        await host.cfg("SHIFT", isa.SHIFT_OUT_RIGHT, eng=eng)
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
        assert await host.push(0, eng=eng)
    got = [await pop_crc(host, eng) for eng in range(4)]
    assert got == [0, 0, 0, 0], [hex(v) for v in got]


CRC_BYTES = """
      {first}
      SET  Y, 8
byte: PULL
      SET  X, 7
bit:  CRC  OSR
      OUT  PIN 8, 1
      JMP  X--, bit
      JMP  Y--, byte
      MOV  ISR, CRCL
      PUSH
      MOV  ISR, CRCH
      PUSH
done: JMP  done
"""


@cocotb.test(timeout_time=6, timeout_unit="ms")
async def four_engines_compute_four_crcs(dut):
    """The CRC of "123456789", pushed by the host, on four engines at once,
    each with its own polynomial, start value and bit order: CRC-16/ARC is
    0xBB3D, CRC-16/MODBUS 0x4B37, CRC-16/XMODEM 0x31C3 and CRC-8/MAXIM-DOW
    0xA1 (the catalogue at reveng.sourceforge.io/crc-catalogue). XMODEM goes
    most significant bit first, so its register holds the value bit-reversed.
    Then the same again after a CLR, with the polynomials moved round by one
    engine, and each result must have moved with its polynomial."""
    host = await reset(dut)
    message = b"123456789"
    # POLY, the first word, SHIFT, and the register after the message
    kinds = ((0xA001, "NOP", isa.SHIFT_OUT_RIGHT, 0xBB3D), (0xA001, "CRC  ONES", isa.SHIFT_OUT_RIGHT, 0x4B37),
             (0x8408, "NOP", 0, int(f"{0x31C3:016b}"[::-1], 2)), (0x008C, "NOP", isa.SHIFT_OUT_RIGHT, 0x00A1))
    for turn in (0, 1):
        for eng in range(4):
            poly, first, shift, _ = kinds[(eng + turn) % 4]
            await host.cfg("CTRL", 0, eng=eng)
            await host.load(asm.assemble(CRC_BYTES.format(first=first)), eng=eng, SHIFT=shift, POLY=poly)
            await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
        for byte in message:                                # the four engines work through the bytes side by side
            for eng in range(4):
                assert await host.push(byte, eng=eng)
        got = [await pop_crc(host, eng) for eng in range(4)]
        want = [kinds[(eng + turn) % 4][3] for eng in range(4)]
        assert got == want, f"turn {turn}: {[hex(v) for v in got]}, not {[hex(v) for v in want]}"
        assert [await host.pop(eng) for eng in range(4)] == [None] * 4
