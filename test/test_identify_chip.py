"""mockingbird/identify.py on bytes that came out of the chip: programs/capture.s
on the RTL, popped through the host port while it runs. Written by Claude; see
docs/ai-use.md.

The tool is tried on thousands of lines without the chip (tests/test_identify.py,
docs/naming-a-signal.md): mockingbird/lines.py works out what capture.s pushes
and what a host gets of it. Here a host does it on the chip. The driver below
moves the pins of the host port at its fastest, 196 clocks a frame, and the
line on input 0 in the same clocks, and it uses nothing but the status bytes
and the bytes it pops:

- it starts capture.s with CLKDIV and CTRL and pops in every frame;
- when a status has RX_OVF, a byte was lost since the frame before. The FIFO
  was full then, so the host keeps the next 15 bytes, or 16 if the frame
  before had found the FIFO empty, and starts the program again in the frame
  after: the bytes that it keeps are a piece with nothing lost inside;
- when the line is over and the FIFO empty, it stops, and adds a 255 if no
  byte has come for 520 ticks: the line is at a level that long.

The first test is about the three clock numbers that lines.py counts with: a
push in a clock before LATCH is in a frame's status, one before APPLY comes
before its pop, and the program's first clock is START clocks after the
beginning of the frame that sets RUN. Twelve bursts of edges, each placed
where one of the three numbers, one more or one less, would give other
frames: every status and every popped byte is as lines.py has it, and with
each of the six other numbers it is not. (A scratch run of 196 bursts, each
a clock later than the one before, left only these three numbers: see
docs/naming-a-signal.md.)

The other tests take a line drawn by lines.py: a UART at 921600 baud from
uart_tx_fast.s, a low-speed USB packet from usb_tx.s, CAN at 1 Mbit/s from
can_tx.s and a node that answers, and a line with a code that the tool does
not know. lines.py says which CLKDIVs the search will ask for; the chip
makes the captures; they are compared byte for byte, piece for piece, with
lines.grab(); and the search then runs on the chip's bytes alone and has to
give the name, or for the fourth line no name.

What these tests leave out: lines slower than a few hundred clocks a bit,
which take too long here (their CLKDIVs are the same program at a slower
tick); a host slower than the port allows; and any real device, which the
recordings of tests/test_identify_recordings.py stand for.

Run from test/:   make COCOTB_TEST_MODULES=test_identify_chip
"""
import cocotb
from cocotb.triggers import FallingEdge

from test import PROGS, reset                   # test.py also puts the repo root on sys.path
from test_host_timing_chip import SCK, wave
from mockingbird import asm, capture, identify, isa, lines

SIG = 0
FRAME = len(wave(0))
RUN_CLR = isa.CTRL_RUN | isa.CTRL_CLR
SEEN = isa.ST_RX_VALID | isa.ST_RX_FULL | isa.ST_RX_OVF
WAIT = 9000                                     # clocks that the host goes on after a line's last edge


def stop(message):
    raise AssertionError(message if len(message) <= 900 else message[:897] + "...")


class Host:
    """The host port and the line: a value of ui_in for every clock, put on the pins at the falling edge. .t counts
    the clocks. play() gives the line's level for every clock and says which clock of .t is its first; before that
    clock the input has the first level, after the last one the last."""

    def __init__(self, dut):
        self.dut, self.t, self.levels, self.first = dut, 0, [1], 0

    def play(self, levels, first):
        self.levels, self.first = levels, first

    async def frame(self, cmd, reg=0, data=0):
        """One frame of 196 clocks -> (status, rx_head)"""
        dut, levels, bits, was = self.dut, self.levels, 0, 0
        for pins in wave(isa.host_frame(cmd, 0, reg, data)):
            await FallingEdge(dut.clk)
            if pins & SCK and not was & SCK:
                bits = bits << 1 | int(dut.uo_out.value) >> isa.HOST_MISO & 1
            dut.ui_in.value = pins | levels[min(max(self.t - self.first, 0), len(levels) - 1)] << SIG
            was, self.t = pins, self.t + 1
        if bits >> 16 != isa.HOST_ID:
            stop(f"the frame at clock {self.t - FRAME} was answered with {bits:#08x}, which does not begin with the port's id")
        return bits >> 8 & 0xFF, bits & 0xFF

    async def load(self, prog):
        await self.frame(isa.CMD_CFG, isa.CFG["PTR"], 0)
        for word in prog.words:
            await self.frame(isa.CMD_PROG, 0, word)
        for name, value in prog.cfg.items():
            await self.frame(isa.CMD_CFG, isa.CFG[name], value)


async def up(dut):
    await reset(dut)
    host = Host(dut)
    await host.load(asm.assemble((PROGS / "capture.s").read_text()))
    return host


# ---- the three clock numbers

# a burst: 26 edges, 39 to 54 clocks apart; a start every 11 frames; CLKDIV 3
GAPS, EDGES, EVERY, DIV = (42, 39, 45, 48, 51, 54), 26, 11, 3
OTHERS = ([dict(start=lines.START + d) for d in (-1, 1)] + [dict(latch=lines.LATCH + d) for d in (-1, 1)]
          + [dict(apply=lines.APPLY + d) for d in (-1, 1)])


def burst(begin, shift, gap):
    """The edges of a burst for the program that the frame at clock begin starts"""
    return [begin + FRAME + 300 + shift + k * gap for k in range(EDGES)]


def frames(line, begin, start=lines.START, latch=lines.LATCH, apply=lines.APPLY):
    """The frames after the one at clock begin, which sets RUN, as lines.py counts: the FIFO of 16, the pushes of
    capture.s, a status at clock latch of a frame and its pop at clock apply -> [(RX_VALID, RX_FULL and RX_OVF of the
    status, the byte that the frame shows or None)]"""
    pushed = lines.pushes(line, DIV, begin + start, begin + EVERY * FRAME)
    fifo, lost, k, out = [], 0, 0, []

    def push(until):
        nonlocal k, lost
        while k < len(pushed) and pushed[k][0] < until:
            if len(fifo) == isa.FIFO_DEPTH:
                lost = isa.ST_RX_OVF
            else:
                fifo.append(pushed[k][1])
            k += 1

    for at in range(begin + FRAME, begin + EVERY * FRAME, FRAME):
        push(at + latch)
        valid = bool(fifo)
        out.append((isa.ST_RX_VALID * valid | isa.ST_RX_FULL * (len(fifo) == isa.FIFO_DEPTH) | lost, fifo[0] if valid else None))
        push(at + apply)
        del fifo[:valid]
    return out


@cocotb.test(timeout_time=2, timeout_unit="ms")         # three times the passing time, rounded up
async def the_frames_are_where_lines_py_counts_them(dut):
    """Every status and every popped byte of 120 frames, as lines.py has
    them; and not as it would have them with START, LATCH or APPLY one
    more or one less."""
    host = await up(dut)
    await host.frame(isa.CMD_CFG, isa.CFG["CLKDIV"], DIV)
    bursts, begin = [], host.t
    for other in OTHERS:                        # two bursts for each: the first two that would come out differently
        found = []
        for gap in GAPS:
            for shift in range(FRAME):
                at = begin + len(bursts + found) * EVERY * FRAME
                line = lines.Line(1, burst(at, shift, gap))
                if len(found) < 2 and frames(line, at) != frames(line, at, **other):
                    found.append((shift, gap))
        assert len(found) == 2, other
        bursts += found
    begins = [begin + k * EVERY * FRAME for k in range(len(bursts))]
    line = lines.Line(1, [edge for at, (shift, gap) in zip(begins, bursts) for edge in burst(at, shift, gap)])
    host.play(line.levels(line.edges[-1] + 1), 0)
    got = []
    for at in begins:
        assert host.t == at, (host.t, at)
        await host.frame(isa.CMD_CFG, isa.CFG["CTRL"], RUN_CLR)
        rows = []
        for _ in range(EVERY - 1):
            status, head = await host.frame(isa.CMD_POP)
            rows.append((status & SEEN, head if status & isa.ST_RX_VALID else None))
        got.append(rows)
    want = [frames(line, at) for at in begins]
    for k, (ours, theirs) in enumerate(zip(want, got)):
        if ours != theirs:
            stop(f"burst {k}, (clocks on, clocks apart) {bursts[k]}: the host's frames had (status, byte) {theirs}; lines.py has {ours}")
    lost = sum(1 for rows in got if any(status & isa.ST_RX_OVF for status, _ in rows))
    for other in OTHERS:
        if [frames(line, at, **other) for at in begins] == got:
            stop(f"with {other} lines.py would have the same frames: these bursts do not tell")
    dut._log.info(f"{sum(map(len, got))} frames after {len(got)} starts, {lost} with a lost byte, are as lines.py counts "
                  f"them: START {lines.START}, LATCH {lines.LATCH}, APPLY {lines.APPLY} and none of them one more or less. "
                  f"The bursts, as (clocks on, clocks apart): {bursts}")


# ---- a host that captures

async def captured(host, line, clkdiv, end):
    """capture.s with this CLKDIV on the line, from its clock 0 to its clock end, and a host as the docstring of this
    file has it -> the pieces"""
    await host.frame(isa.CMD_CFG, isa.CFG["CLKDIV"], clkdiv)
    first = host.t + lines.START                # the program's first clock is the line's clock 0
    host.play(line.levels(end), first)
    await host.frame(isa.CMD_CFG, isa.CFG["CTRL"], RUN_CLR)
    pieces, piece, before, more, quiet = [], [], False, None, 0
    while True:
        began = host.t
        status, head = await host.frame(isa.CMD_POP)
        valid = bool(status & isa.ST_RX_VALID)
        if valid:
            piece.append(head)
        quiet = 0 if valid else quiet + 1
        if more is None and status & isa.ST_RX_OVF:
            more = 15 if before else 16         # bytes to keep, with the one of this frame
        before = valid
        if more is not None:
            more -= 1
            if more == 0:                       # all that was pushed before the lost byte is here: start again
                pieces.append(piece)
                piece, before, more = [], False, None
                if host.t + lines.START - first >= end:
                    return pieces
                await host.frame(isa.CMD_CFG, isa.CFG["CTRL"], RUN_CLR)
        elif not valid and began - first >= end:
            break                               # the line is over and the FIFO is empty
    if piece:
        pieces.append(piece + [capture.LONG] * (quiet * FRAME >= 520 * clkdiv))
    return pieces


async def named(dut, draw, k, family, text):
    """Line k of lines.draw("chip", ...) on the chip. family and text: what the search has to say of the chip's bytes"""
    line, truth = lines.draw("chip", draw, k)
    end = line.edges[-1] + WAIT
    grab = lines.grab(line, end)
    tried = identify.search(grab).tried         # the CLKDIVs that the search will ask for
    host, chip = await up(dut), {}
    for clkdiv in tried:
        chip[clkdiv] = await captured(host, line, clkdiv, end)
        want = grab(clkdiv)
        if chip[clkdiv] != want:
            where = next((k for k, (a, b) in enumerate(zip(chip[clkdiv], want)) if a != b), min(len(chip[clkdiv]), len(want)))
            here = bytes(chip[clkdiv][where]).hex(" ") if where < len(chip[clkdiv]) else "missing"
            there = bytes(want[where]).hex(" ") if where < len(want) else "missing"
            stop(f"CLKDIV {clkdiv}: the host got {len(chip[clkdiv])} pieces of {list(map(len, chip[clkdiv]))} bytes from the "
                 f"chip, lines.grab() has {len(want)} of {list(map(len, want))}; piece {where} is {here} on the chip and "
                 f"{there} there")
    a = identify.search(lambda clkdiv: chip[clkdiv])
    if (a.family, a.text[:len(text)]) != (family, text) or a.tried != tried:
        stop(f"the search on the chip's bytes says {a.text!r} after CLKDIV {a.tried}; expected {text!r} after CLKDIV "
             f"{tried}. The line: {truth}")
    pieces = {clkdiv: len(parts) for clkdiv, parts in chip.items()}
    dut._log.info(f"{draw} {k}: {sum(len(piece) for parts in chip.values() for piece in parts)} bytes in pieces {pieces} by "
                  f"CLKDIV, as in lines.grab(); the search says: {a.text}")
    return chip


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def a_uart_is_named_from_the_bytes_of_the_chip(dut):
    """921600 baud from uart_tx_fast.s: faster than the port follows, so
    the host gets it in five pieces, at CLKDIV 1 and again at CLKDIV 3."""
    chip = await named(dut, "uart", 28, "UART", "UART 921600 baud, 8N1")
    pieces = {clkdiv: len(parts) for clkdiv, parts in chip.items()}
    assert pieces == {1: 5, 3: 5}, pieces


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def low_speed_usb_is_named_from_the_bytes_of_the_chip(dut):
    """One packet from usb_tx.s on D+."""
    await named(dut, "usb_", 43, "USB low speed", "USB low speed 1.5 Mbit/s, D+")


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def can_is_named_from_the_bytes_of_the_chip(dut):
    """Frames from can_tx.s with the acknowledge of a second node, at
    1 Mbit/s, in three pieces."""
    chip = await named(dut, "can_", 47, "CAN", "CAN 1 Mbit/s")
    assert len(chip[1]) == 3, len(chip[1])


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def a_code_that_the_tool_does_not_know_gets_no_name(dut):
    """Random bits in groups of ten with no more than five alike in a row,
    as 8b/10b has them: no name, and the bit time as a hint."""
    await named(dut, "other_codes", 36, None, "cannot tell; 100 % of the lengths are multiples of 1.28 us")
