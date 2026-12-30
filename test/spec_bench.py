"""Bench of the chip tests that were written from the specification alone (test_spec_only_chip.py).

Written by Claude on 2026-12-28 from docs/isa-v0.md, docs/isa-v1.md and docs/info.md, before opening src/, the
Python model, the existing tests or the proofs. It codes the instructions and the host frames from the documents'
tables itself and takes nothing from mockingbird/, so that a slip shared by the RTL and the project's own tools
would show.

Time is counted in rising edges of the core clock. `b.n` is the number of the last one. Everything the bench does
to a pin it does half a clock after an edge, so a level set while b.n is n is "present before edge n + 1".
b.trace[n] holds the outputs as they stand after edge n.

The same tests run on two things: the chip in a simulator through cocotb, and the second model of spec_chip.py in
plain Python (python spec_dry_run.py), which is how they were tried out before the RTL was opened.

Changed by Claude on 2026-12-30 for the chip with its program memory in macros (ID byte 0x6D), from docs/isa-v1.md
as it stands on the branch isa/sram, without opening that branch's src/, mockingbird/ or its other tests: JMPF,
CRC SWAP, host command 6 and POLYH are new here. By then the session had read the RTL of the chip before it (tag
chip-v1). The file as it was for chip-v1 is in the history of main.
"""

import random
from collections import defaultdict

from spec_chip import (CFG, CFG2, CLKDIV, CS, CTRL, ID, JMPPIN, LINK, MISO, MOSI, POLY, POLYH, POP, PROG, PTR,
                       PUSH as HOST_PUSH, SCK, SHIFT, START, STATUS, Chip)

PERIOD = 20_000                            # ps: 50 MHz
RUN, CLR, CLR_OVF = 1, 2, 4
OUT_RIGHT, IN_RIGHT = 1, 2
LINK_ON = 4
RX_VALID, TX_FULL, RUNNING, STALLED, TX_EMPTY, RX_FULL, RX_OVF = (1 << k for k in range(7))
HOST = (CS, SCK, MOSI)
UO, UIO = range(0, 8), range(8, 16)        # pin indices

# ------------------------------------------------------------------ instructions, from the tables of isa-v0 and v1

ALWAYS, X_ZERO, X_DEC, Y_ZERO, Y_DEC, X_NE_Y, PIN_1, PIN_0 = range(8)
X, Y, ISR, OSR, NULL, RESERVED, CRCL, CRCH = range(8)
COPY, INVERT, REVERSE = range(3)
FROM_OSR, FROM_ISR, FROM_PIN, FROM_CRC = range(4)


def word(op, arg, d=0):
    """[15:12] op | [11:8] delay | [7:0] arg"""
    assert 0 <= op < 16 and 0 <= arg < 256 and 0 <= d < 16
    return op << 12 | d << 8 | arg


def JMP(target, cond=ALWAYS, d=0): return word(0, cond << 5 | target % 32, d)
def WAIT(idx, level, d=0): return word(1, level << 7 | idx, d)
def IN(idx, n, d=0): return word(2, idx << 3 | n % 8, d)
def IN_NULL(n, d=0): return word(2, 0x80 | n % 8, d)
def OUT(idx, n, d=0): return word(3, idx << 3 | n % 8, d)
def OUT_DIR(idx, n, d=0): return word(3, 0x80 | idx << 3 | n % 8, d)
def PUSH(d=0): return word(4, 0x80, d)
def PUSH_NOBLOCK(d=0): return word(4, 0, d)
def PULL(d=0): return word(5, 0x80, d)
def PULL_NOBLOCK(d=0): return word(5, 0, d)
def MOV(dst, src, how=COPY, d=0): return word(6, dst << 5 | how << 3 | src, d)
def SET(reg, imm, d=0): return word(7, reg << 7 | imm, d)
def SETP(idx, level, d=0): return word(8, level << 6 | idx, d)
def SETP_DIR(idx, level, d=0): return word(8, 0x80 | level << 6 | idx, d)
def CRC(source, d=0): return word(9, source, d)
def CRC_ZEROS(d=0): return word(9, 0x80, d)
def CRC_ONES(d=0): return word(9, 0x81, d)
def CRC_SWAP(d=0): return word(9, 0x82, d)


def JMPF(target, cond=ALWAYS):
    """[15:12] 10 | [11:9] cond | [8] ignored | [7:0] target: the one instruction without a delay"""
    assert 0 <= target < 256 and 0 <= cond < 8
    return 10 << 12 | cond << 9 | target


def LAST(n, start=0):
    """A value for the START register: [15:8] LAST | [7:0] START"""
    assert 0 <= n < 256 and 0 <= start < 256
    return n << 8 | start


NOP = MOV(Y, Y)
SHOW = OUT(8, 8)                           # OSR on the eight uio_out bits, which the bench reads as a bus


def byte(reg, v):
    """Two words that load any byte into X or Y: SET reaches 0 to 127 only."""
    return [SET(reg, v), NOP] if v < 128 else [SET(reg, v ^ 255), MOV(reg, reg, INVERT)]


def halted(words):
    """The program with a jump to itself behind it."""
    return [*words, JMP(len(words))]


def reverse(v):
    return int(f"{v:08b}"[::-1], 2)


# ------------------------------------------------------------------------------------------------ the two things


class Rtl:
    """The chip in the simulator."""

    def __init__(self, dut):
        self.dut = dut

    def drive(self, rst_n, ui, uio):
        self.dut.rst_n.value, self.dut.ui_in.value, self.dut.uio_in.value = rst_n, ui, uio

    def read(self):
        return int(self.dut.uo_out.value), int(self.dut.uio_out.value), int(self.dut.uio_oe.value)

    async def period(self, events):
        """From one falling edge to the next. events: (ps after the first, function), in order."""
        from cocotb.triggers import FallingEdge, Timer
        now = 0
        for t, fn in events:
            if t > now:
                await Timer(t - now, "ps")
            now = t
            fn()
        await FallingEdge(self.dut.clk)


class Model:
    """The second model of spec_chip.py behind the same four functions."""

    def __init__(self, chip=None):
        self.chip = chip or Chip()
        self.pins = (1, 1 << CS, 0)

    def drive(self, *pins):
        self.pins = pins

    def read(self):
        return self.chip.outputs()

    async def period(self, events):
        late = [fn for t, fn in events if t > PERIOD // 2]
        for t, fn in events:
            if t < PERIOD // 2:
                fn()
        self.chip.clock(*self.pins)
        for fn in late:
            fn()


# ------------------------------------------------------------------------------------------------------ the bench


class Reply:
    """What the host read, and edge 0 of the 8th and of the last bit of its frame."""

    def __init__(self, bits, edges):
        self.bits = bits
        v = int("".join(map(str, bits)) or "0", 2)
        self.id, self.status, self.head = v >> 16, v >> 8 & 255, v & 255
        self.bit8 = edges[7] if len(edges) > 7 else None
        self.last = edges[-1] if edges else None
        self.taken = self.bit8 and self.bit8 + 2          # the reply shows the chip as it stands after this edge
        self.edge = self.last and self.last + 3           # the command takes effect at this one


class Bench:
    def __init__(self, chip, seed=0):
        self.chip = chip
        self.rng = random.Random(seed)
        self.n = 0
        self.rst_n, self.ui, self.uio = 1, 1 << CS, 0
        self.loop = 0                      # uio pads that read the chip's own level while it drives them
        self.known = False                 # nothing is read before the first reset
        self.trace = [(0, 0, 0)]
        self.before = [0]                  # before[n]: the 16 input levels present before edge n
        self.due = defaultdict(list)
        self.part = defaultdict(list)
        self.every = None                  # called half a clock after every edge
        self.drive()

    # ---- pins and time

    def drive(self):
        uio = self.uio
        if self.loop and self.known:
            _, out, oe = self.trace[-1]
            uio = uio & ~(oe & self.loop) | out & oe & self.loop
        self.inputs = self.ui | uio << 8
        self.chip.drive(self.rst_n, self.ui, uio)

    def pin(self, idx, level):
        """Drive one of the 16 inputs."""
        if idx < 8:
            self.ui = self.ui & ~(1 << idx) | level << idx
        else:
            self.uio = self.uio & ~(1 << idx - 8) | level << idx - 8
        self.drive()

    def inputs_to(self, levels, mask=0xFFFF & ~(1 << CS | 1 << SCK | 1 << MOSI)):
        """Drive many inputs at once: those in mask, by default all but the host's."""
        now = (self.ui | self.uio << 8) & ~mask | levels & mask
        self.ui, self.uio = now & 255, now >> 8
        self.drive()

    def reset_to(self, level):
        self.rst_n = level
        self.drive()

    def at(self, edge, fn, *args):
        """Do this half a clock after that edge."""
        assert edge > self.n, f"edge {edge} is over, it is {self.n}"
        self.due[edge].append(lambda: fn(*args))

    def within(self, edge, ps, fn):
        """Do this in the clock that ends with that edge plus half a clock, ps after its start (half a clock before
        the edge)."""
        self.part[edge].append((ps, fn))

    def release(self, idx, level, edge):
        """Make a WAIT for that level, tried every clock, complete at that edge."""
        self.at(edge - 3, self.pin, idx, level)

    async def clock(self, k=1):
        for _ in range(k):
            self.before.append(self.inputs)
            events = self.part.pop(self.n + 1, None)
            if events:
                events = sorted([*events, (PERIOD // 2 - 1, self.note_inputs)], key=lambda e: e[0])
            await self.chip.period(events or ())
            self.n += 1
            self.trace.append(self.chip.read() if self.known else (0, 0, 0))
            if self.loop:
                self.drive()
            for fn in self.due.pop(self.n, ()):
                fn()
            if self.every:
                self.every()

    def note_inputs(self):
        self.before[-1] = self.inputs

    async def until(self, edge):
        await self.clock(max(0, edge - self.n))

    async def reset(self, clocks=2, after=8):
        """CS high and SCK low through the reset and for 8 clocks after it, as the document asks."""
        self.pin(CS, 1)
        self.pin(SCK, 0)
        self.reset_to(0)
        await self.clock()
        self.known = True
        self.trace[-1] = self.chip.read()
        await self.clock(clocks - 1)
        self.reset_to(1)
        await self.clock(after)

    # ---- what the outputs did

    def level(self, idx, edge):
        """Output pin idx (0 to 15) after that edge."""
        uo, uio, _ = self.trace[edge]
        return (uo | uio << 8) >> idx & 1

    def bus(self, edge):
        return self.trace[edge][1]

    def changes(self, idx, first, last=None):
        """[(edge, new level)] of output idx from edge first on."""
        last = self.n if last is None else last
        return [(e, self.level(idx, e)) for e in range(first, last + 1) if self.level(idx, e) != self.level(idx, e - 1)]

    def rows(self, first, last, miso=False):
        """The outputs after each edge from first to last, without MISO unless asked for."""
        keep = 0xFF if miso else 0x7F
        return [(uo & keep, uio, oe) for uo, uio, oe in self.trace[first:last + 1]]

    # ---- the host

    async def frame(self, value, clocks=24, high=4, low=4, lead=4, hold=4, gap=4, check=True, late_fall=0, tail=()):
        """One frame at the document's limits: SCK 4 high and 4 low, CS 4 before, 4 after and 4 between.

        value is sent from bit 23 down; clocks beyond 24 go on with the bits of tail. The host reads MISO at the
        moment it raises SCK. SCK falls for the last time together with the rise of CS, or late_fall clocks later ("the
        final SCK falling edge is optional")."""
        bits, edges = [], []
        sent = [*(value >> 23 - i & 1 for i in range(24)), *tail][:clocks]
        self.pin(CS, 0)
        for i, m in enumerate(sent):
            self.pin(MOSI, m)
            await self.clock(low if i else lead)
            bits.append(self.trace[self.n][0] >> MISO & 1)
            self.pin(SCK, 1)
            edges.append(self.n + 1)
            await self.clock(high if i < clocks - 1 else hold)
            if i < clocks - 1:
                self.pin(SCK, 0)
        if not sent:
            await self.clock(lead)
        self.pin(CS, 1)
        await self.clock(late_fall)
        self.pin(SCK, 0)
        await self.clock(gap - late_fall)
        reply = Reply(bits[:24], edges)
        if check and clocks >= 24:
            assert reply.id == ID, f"the ID reads {reply.id:02X}"
            assert not reply.status & 0x80, "bit 7 of the status is not zero"
            assert reply.status & RX_VALID or reply.head == 0, "rx_head is not 0 while RX_VALID is 0"
        return reply

    async def free_frame(self, value, slack=50_000):
        """A frame from a host with a clock of its own: every time is at least the document's limit (4 core clocks, 80
        ns) and up to slack ps more, at any phase of the core clock. MOSI has the right level only as long as it has
        to, from one core clock before SCK rises to one core clock and a flip-flop's hold time after it."""
        rng, bits, limit, clk = self.rng, [], 4 * PERIOD, PERIOD
        # the time of the falling edge just past, and a phase
        t = self.n * PERIOD + rng.randrange(1, PERIOD)

        def do(when, fn, *args):
            when += when % PERIOD == PERIOD // 2                    # not on the clock edge itself
            self.within(when // PERIOD + 1, when % PERIOD, lambda: fn(*args))

        do(t, self.pin, CS, 0)
        for i in range(24):
            # CS before the first rise, SCK low before the others
            t += limit + rng.randrange(slack + 1)
            m = value >> 23 - i & 1
            do(t - clk - 1, self.pin, MOSI, m)
            do(t, lambda: bits.append(self.chip.read()[0] >> MISO & 1))
            do(t, self.pin, SCK, 1)
            do(t + clk + 500, self.pin, MOSI, rng.getrandbits(1))
            t += limit + rng.randrange(slack + 1)
            if i < 23:
                do(t, self.pin, SCK, 0)
        do(t, self.pin, CS, 1)                                      # 4 clocks after the 24th rise
        gap = limit + rng.randrange(slack + 1)
        do(t + rng.randrange(gap - 2 * clk), self.pin, SCK, 0)      # and low for 2 clocks before CS falls again
        await self.until((t + gap) // PERIOD + 1)
        return Reply(bits, [])

    def next_frame(self):
        """The Reply edges of a frame that starts now, before it is sent."""
        first = self.n + 5
        return Reply([], [first + 8 * k for k in range(24)])

    async def send(self, cmd, eng=0, reg=0, data=0, **timing):
        """[23:21] cmd | [20:19] eng | [18:16] reg | [15:0] data"""
        return await self.frame(cmd << 21 | eng << 19 | reg << 16 | data, **timing)

    async def status(self, eng=0):
        return (await self.send(STATUS, eng)).status

    async def cfg(self, eng, reg, value):
        return await self.send(CFG, eng, reg, value)

    async def cfg2(self, eng, reg, value):
        """Host command 6: the second bank."""
        return await self.send(CFG2, eng, reg, value)

    async def ctrl(self, eng, value):
        return await self.send(CFG, eng, CTRL, value)

    async def push(self, eng, value):
        return await self.send(HOST_PUSH, eng, 0, value)

    async def pop(self, eng):
        return await self.send(POP, eng)

    async def pop_all(self, eng, limit=40):
        """Every byte the RX FIFO holds."""
        got = []
        while len(got) < limit:
            r = await self.pop(eng)
            if not r.status & RX_VALID:
                break
            got.append(r.head)
        return got

    async def load(self, eng, words, at=0, **config):
        """Stop the engine, write the words from that address on, then the registers named. poly can have 32 bits:
        POLY is written first and POLYH after it, as the document asks."""
        await self.ctrl(eng, 0)
        await self.cfg(eng, PTR, at)
        for w in words:
            await self.send(PROG, eng, 0, w)
        for name, v in config.items():
            await self.cfg(eng, dict(clkdiv=CLKDIV, start=START, shift=SHIFT, jmppin=JMPPIN, link=LINK,
                                     poly=POLY)[name], v & 0xFFFF)
            if name == "poly" and v >> 16:
                await self.cfg2(eng, POLYH, v >> 16)

    async def go(self, eng, clkdiv=1):
        """RUN | CLR. Returns the edge of the first tick: 4 + CLKDIV after edge 0 of the last bit."""
        r = await self.ctrl(eng, RUN | CLR)
        return r.last + 4 + max(clkdiv, 1)

    async def run(self, eng, words, clkdiv=1, **config):
        await self.load(eng, words, clkdiv=clkdiv, **config)
        return await self.go(eng, clkdiv)


def expect(got, want, what):
    if got != want:
        raise AssertionError(f"{what}: got {got}, the specification gives {want}")


# ------------------------------------------------------------------------------------------- registering the tests

CASES = []


def promise(*ids, power_up=False):
    """A chip test and the numbers of the sentences (promises.md) it checks. fn gets a Bench on a freshly reset chip,
    or with power_up on a chip that has had no reset."""
    def wrap(fn):
        fn.promises, fn.power_up = ids, power_up
        CASES.append(fn)
        try:
            import cocotb
            from cocotb.clock import Clock
        except ImportError:
            return fn

        async def on_the_chip(dut):
            dut.ena.value = 1
            dut.clk.value = 0
            b = Bench(Rtl(dut))
            Clock(dut.clk, PERIOD, "ps").start()
            await b.chip.period([])
            if not power_up:
                await b.reset()
            await fn(b)

        on_the_chip.__name__ = on_the_chip.__qualname__ = fn.__name__
        on_the_chip.__doc__, on_the_chip.__module__ = fn.__doc__, fn.__module__
        return cocotb.test(on_the_chip)
    return wrap
