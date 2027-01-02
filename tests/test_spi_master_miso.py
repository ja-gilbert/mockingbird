"""How long a device may take to answer on MISO before the four SPI master
programs read a bit wrong, in the model with the host limited to the real
port's byte rate. Every other SPI master test answers in zero time: a wire
from MOSI, or the device models of cocotbext-spi in
test/test_spi_master_cocotbext.py. The device here is our own and does one
thing they cannot: it puts each MISO bit on the line T clock periods after
the clock edge that moved SCK (or CS, for the first bit of a CPHA 0 frame).
T = 1 means the level is there before the next clock edge.

The limits are a table. They come from the listings, not from a run. The IN
that reads a bit runs 5 ticks (modes 0 and 2) or 4 ticks (modes 1 and 3) after
the SETP that makes the device change it, and an instruction sees a pin as it
was two clocks earlier (docs/isa-v0.md, "Inputs"). So every bit is read right
for T up to 5 CLKDIV - 2, or 4 CLKDIV - 2, and one clock past that the IN still
finds the bit before on the line. At 50 MHz and the shipped CLKDIV 1 the
limits are 60 ns and 40 ns, before any pad or board delay: the model has
neither.

All outputs are 0 from reset, which reads as CS selected, until a program has
put CS high. The device is put on the bus at the first clock that finds CS
high. Of the time before it one test looks at SCK, and none at MOSI.

Run alone:   python -m pytest tests/test_spi_master_miso.py -q
"""
from pathlib import Path

import pytest

from mockingbird import asm, model

PROGS = Path(__file__).resolve().parents[1] / "programs"
PROGRAMS = {0: "spi_master", 1: "spi_master_mode1", 2: "spi_master_mode2", 3: "spi_master_mode3"}

LIMIT = {
    # mode: {CLKDIV: the longest T in clocks at which every bit is still read right}
    0: {1: 3, 2: 8, 4: 18},         # 5 ticks: SCK falls, JMP, OUT, SCK rises and one tick of delay, IN
    1: {1: 2, 2: 6, 4: 14},         # 4 ticks: SCK rises, OUT and one tick of delay, SCK falls, IN
    2: {1: 3, 2: 8, 4: 18},         # as mode 0 with SCK the other way up
    3: {1: 2, 2: 6, 4: 14},         # as mode 1 with SCK the other way up
}
CASES = [(mode, div) for mode in LIMIT for div in LIMIT[mode]]

SENT = bytes([0x6A, 0xD1, 0x27, 0x8E])      # host to device
ANSWER = bytes([0xA5, 0x5A, 0xC3, 0x3C])    # device to host: neighbouring bits differ in 20 of 31 places
# One clock past the limit every IN finds the bit before still on the line. With CPHA 0 the first bit
# of a byte has been there since the byte before (8 ticks and more), so it is read right and the other
# seven are each the bit before. With CPHA 1 every bit is the bit before, across the bytes, and the very
# first is the level the device idles at, 0.
LATE = {0: bytes([0xD2, 0x2D, 0xE1, 0x1E]), 1: bytes([0x52, 0xAD, 0x61, 0x9E])}     # by CPHA

SCK_ACTIVE_TICKS = 3    # inside a frame SCK is at its active level for exactly this long ("3 ticks high")
SCK_IDLE_TICKS = 3      # and at its idle level for at least this long, between bits and next to the CS edges


class Device:
    """An SPI device that follows CS, SCK and its mode and nothing else. It
    sends answer, most significant bit first: with CPHA 0 the first bit when
    CS falls and the next at every trailing SCK edge, with CPHA 1 a bit at
    every leading edge. Each level reaches MISO delay clocks after the clock
    edge that moved CS or SCK. It reads MOSI at the other SCK edge, into
    .read, and notes in .idle_wrong every CS edge at which SCK is not at the
    mode's idle level."""

    def __init__(self, mode, answer, delay):
        self.cpol, self.cpha, self.delay = mode >> 1, mode & 1, delay
        self.bits = [(byte >> k) & 1 for byte in answer for k in range(7, -1, -1)]
        self.cs, self.sck, self.miso, self.t = 1, self.cpol, 0, 0
        self.due = []           # (the clock from which the level is on the line, level)
        self.read, self.idle_wrong = [], []

    def clock(self, cs, sck, mosi):
        """Call before every clock edge with the chip's outputs as the last
        edge left them. -> the MISO level this edge finds"""
        send = False
        if cs != self.cs:
            if sck != self.cpol:
                self.idle_wrong.append(self.t)
            send = not cs and not self.cpha
        elif not cs and sck != self.sck:
            leading = sck != self.cpol
            if leading == bool(self.cpha):
                send = True
            else:
                self.read.append(mosi)
        if send and self.bits:
            self.due.append((self.t + self.delay - 1, self.bits.pop(0)))
        while self.due and self.due[0][0] <= self.t:
            self.miso = self.due.pop(0)[1]
        self.cs, self.sck, self.t = cs, sck, self.t + 1
        return self.miso


def transfer(mode, div, delay):
    """One frame of SENT against a Device that answers ANSWER, delay clocks
    late. -> (the bytes the paced host popped, the device, the chip, its pins)"""
    prog = asm.assemble((PROGS / f"{PROGRAMS[mode]}.s").read_text())
    pin = prog.pins
    chip = model.Chip()
    chip.load(prog, CLKDIV=div)
    chip.start()
    host = model.Host(chip, pop=True)
    host.send(len(SENT) - 1, *SENT)                         # count - 1, then the bytes
    device, there = Device(mode, ANSWER, delay), False
    for _ in range(24 * host.FRAME):                        # five pushes and four pops take eleven host frames
        out = chip.pins.out
        there = there or bool((out >> pin["CS"]) & 1)       # on the bus once the program has put CS high
        if there:
            chip.set_input(pin["MISO"], device.clock((out >> pin["CS"]) & 1, (out >> pin["SCK"]) & 1, (out >> pin["MOSI"]) & 1))
        host.clock()
        chip.clock()
    return bytes(host.rx), device, chip, pin


@pytest.mark.parametrize("mode,div", CASES)
def test_miso_is_read_right_up_to_the_limit_and_wrong_one_clock_later(mode, div):
    limit = LIMIT[mode][div]
    for delay in range(1, limit + 2):
        got, device, _, _ = transfer(mode, div, delay)
        what = f"mode {mode}, CLKDIV {div}, MISO {delay} clocks after the edge (limit {limit})"
        assert not device.idle_wrong, f"{what}: SCK is not at its idle level at a CS edge"
        sent = bytes(sum(bit << (7 - k) for k, bit in enumerate(device.read[n:n + 8])) for n in range(0, len(device.read), 8))
        assert sent == SENT, f"{what}: the device read {sent.hex(' ')} on MOSI"
        want = ANSWER if delay <= limit else LATE[mode & 1]
        assert got == want, f"{what}: the host popped {got.hex(' ')}, not {want.hex(' ')}"


@pytest.mark.parametrize("mode,div", CASES)
def test_sck_is_active_for_three_ticks_and_idle_for_at_least_three(mode, div):
    _, _, chip, pin = transfer(mode, div, 1)
    cs, sck = chip.pin_trace(pin["CS"]), chip.pin_trace(pin["SCK"])
    start = cs.index(0, cs.index(1))                        # outputs are 0 from reset: the frame is the second low
    end = cs.index(1, start)
    levels = model.runs(sck[start:end])
    idle = mode >> 1
    active = [n for level, n in levels if level != idle]
    assert active == [SCK_ACTIVE_TICKS * div] * (8 * len(SENT)), active
    shortest = min(n for level, n in levels if level == idle)
    assert shortest >= SCK_IDLE_TICKS * div, shortest


@pytest.mark.parametrize("mode", PROGRAMS)
def test_from_reset_sck_moves_only_with_cs_high(mode):
    """All outputs are 0 from reset, so a device is selected before the
    program has run. CS goes high before SCK goes to its idle level: the
    device sees no clock edge. The other tests put the device on the bus
    only then."""
    prog = asm.assemble((PROGS / f"{PROGRAMS[mode]}.s").read_text())
    chip = model.Chip()
    chip.load(prog)
    chip.start()
    chip.clock(50)
    cs, sck = ([0, *chip.pin_trace(prog.pins[pin])] for pin in ("CS", "SCK"))      # 0 from reset
    moved = [t for t in range(1, 51) if sck[t] != sck[t - 1]]
    assert cs[-1] and sck[-1] == mode >> 1 and all(cs[t - 1] and cs[t] for t in moved)
