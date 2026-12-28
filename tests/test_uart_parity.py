"""Checks for programs/uart_tx_parity.s, the 8E1 transmitter that works out
its own parity bit. The program, mockingbird/uartx.py and these tests were
written by Claude (docs/ai-use.md).

The program runs in the model with a host paced like the real port. Expected
values come from UART itself and from the header of the program: every level
on TX is a whole number of bits of exactly 8 ticks (432 clocks at the CLKDIV
of the file), a frame is start, eight data bits, even parity, stop, and with
a byte waiting the frames are exactly 11 bits apart. The decoder is our own,
so the first tests check it on frames written out by hand.

Run alone:   python -m pytest tests/test_uart_parity.py -q
"""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, uartx

PROGS = Path(__file__).resolve().parents[1] / "programs"
SOURCE = (PROGS / "uart_tx_parity.s").read_text()
TX = 0                          # the output the header gives the line
DIV = 54                        # the CLKDIV of the header
BIT = 8 * DIV                   # 432 clocks: 115,741 baud, 0.47 % above 115200
FRAME = 11 * BIT
# The bytes that tell the two copies of the bit loop apart: no ones, all ones, both alternations, each single
# bit set and each single bit clear, and bytes whose last data bit meets either state of the count.
PATHS = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x81, 0x7F, 0xFE, 0x7E] + [1 << k for k in range(1, 7)] + [0xFF ^ 1 << k for k in range(1, 7)]


def fail(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


class Bench:
    """The program in the model with a paced host. .line is the level of TX
    after every clock; .ops counts the instructions executed, by name, and
    .seen lists (clock, name, arg) of each. The engine's _exec is wrapped for
    that, as tests/test_ps2.py does, and model.py stays as it is."""

    def __init__(self, text=SOURCE, frame=model.Host.FRAME, **cfg):
        self.prog = asm.assemble(text)
        self.chip = model.Chip()
        self.chip.load(self.prog, **cfg)
        self.chip.start()
        self.e, self.host = self.chip.engines[0], model.Host(self.chip, frame=frame)
        self.seen = []
        execute = self.e._exec

        def watched(word, inp):
            done = execute(word, inp)
            if done:
                op, _, arg = isa.decode(word)
                self.seen.append((len(self.chip.trace), isa.OPNAME[op] if op < len(isa.OPNAME) else "NOP", arg))
            return done

        self.e._exec = watched

    def run(self, clocks):
        for _ in range(clocks):
            self.host.clock()
            self.chip.clock()
        return self

    def send(self, *data):
        self.host.send(*data)
        return self

    @property
    def line(self):
        return self.chip.pin_trace(TX)

    def others(self):
        """'' when no output but TX ever moved and no pad was ever driven; else what was."""
        for t, (out, oe) in enumerate(self.chip.trace):
            if out & ~(1 << TX) or oe:
                return f"at clock {t} the outputs are {out:#06x} and the enables {oe:#04x}: the program writes TX and nothing else"
        return ""


def sent(data, div=DIV, frame=model.Host.FRAME, **more):
    """The line while the host hands over these bytes, as fast as frame allows."""
    bit = 8 * div
    return Bench(CLKDIV=div, frame=frame, **more).send(*data).run(frame + len(data) * max(frame, 11 * bit) + 4 * bit)


# ---- the decoder, by hand

def test_the_frames_by_hand():
    """uartx against levels written out here. 0x35 is 1 0 1 0 1 1 0 0 from
    the least significant bit, four ones: even parity sends 0, odd sends 1."""
    assert uartx.bits(0x35, "E") == [0, 1, 0, 1, 0, 1, 1, 0, 0, 0, 1]
    assert uartx.bits(0x35, "O") == [0, 1, 0, 1, 0, 1, 1, 0, 0, 1, 1]
    assert uartx.bits(0x34, "E") == [0, 0, 0, 1, 0, 1, 1, 0, 0, 1, 1]
    assert uartx.bits(0x35) == [0, 1, 0, 1, 0, 1, 1, 0, 0, 1]
    assert uartx.bits(0x35, "E", stop=2) == [0, 1, 0, 1, 0, 1, 1, 0, 0, 0, 1, 1]
    assert uartx.bits(0x35, "E", parity_ok=False)[9] == 1 and uartx.bits(0x35, "E", stop_level=0)[10] == 0
    assert uartx.waveform(0x01, 3, "E") == [0] * 3 + [1] * 3 + [0] * 21 + [1] * 6
    line = [1] * 7 + uartx.waveform(0x35, 5, "E") + [1] * 9 + uartx.waveform(0x34, 5, "E", parity_ok=False) + [1] * 30
    frames = uartx.decode(line, 5, "E")
    assert [(f.clock, f.byte, f.parity_ok, f.stop_ok) for f in frames] == [(7, 0x35, True, True), (71, 0x34, False, True)]
    assert [f.parity_ok for f in uartx.decode(line, 5, "O")] == [False, True]
    assert uartx.fault(line, 5, [0x35, 0x34], "E") is not None                  # the gap, and then the parity bit
    assert "parity bit" in uartx.fault(line, 5, [0x35, 0x34], "E", gaps=True)
    good = [0] * 4 + [1] * 7 + uartx.waveform(0x35, 5, "E") + uartx.waveform(0xFF, 5, "E") + [1] * 30
    assert uartx.fault(good, 5, [0x35, 0xFF], "E") is None
    assert "data bit 3" in uartx.fault(good[:31] + [1 - good[31]] + good[32:], 5, [0x35, 0xFF], "E")
    assert "11 bits" in uartx.fault(good[:66] + [1] + good[66:], 5, [0x35, 0xFF], "E")


# ---- the program

def test_the_file():
    """What the header says of the file: TX on output 0, CLKDIV 54 for 115200
    baud at 8 ticks a bit, least significant bit first, one page."""
    p = asm.assemble(SOURCE)
    assert p.pins == {"TX": TX} and p.cfg["CLKDIV"] == DIV and p.cfg["SHIFT"] == isa.SHIFT_OUT_RIGHT
    assert len(p.words) <= 32, f"{len(p.words)} words: the program has to fit in one page"
    assert isa.clkdiv_for(50_000_000, 115200, 8)[0] == DIV
    assert "Written by Claude; see docs/ai-use.md" in SOURCE


def test_all_256_bytes_back_to_back():
    """Every byte, in an order from a seed, with the host as fast as the port
    allows: every sample of every frame is the 8E1 frame of its byte with
    bits of exactly 432 clocks, and each start bit follows the stop bit
    before it directly, so a frame is 4752 clocks."""
    data = random.Random(1).sample(range(256), 256)
    b = sent(data)
    wrong = uartx.fault(b.line, BIT, data, "E") or b.others()
    if wrong:
        fail(f"256 bytes back to back at CLKDIV {DIV}: {wrong}")
    frames = uartx.decode(b.line, BIT, "E")
    assert [f.byte for f in frames] == data and all(f.parity_ok and f.stop_ok for f in frames)
    assert {later.clock - f.clock for f, later in zip(frames, frames[1:])} == {FRAME}


@pytest.mark.parametrize("div", [DIV // 2, 2 * DIV])
def test_at_other_rates(div):
    """CLKDIV 27, 231,481 baud, and CLKDIV 108, 57,870 baud: the same frames
    with bits of 216 and 864 clocks."""
    data = PATHS + random.Random(2).sample(range(256), 18)
    b = sent(data, div)
    wrong = uartx.fault(b.line, 8 * div, data, "E") or b.others()
    if wrong:
        fail(f"{len(data)} bytes back to back at CLKDIV {div}: {wrong}")


@pytest.mark.parametrize("byte", PATHS, ids=lambda byte: f"{byte:02x}")
def test_one_byte_alone(byte):
    """One byte after an idle line, for each byte that takes its own way
    through the two copies of the bit loop: the line is high before, carries
    one whole frame with the even parity bit, and is high after."""
    b = Bench().run(3 * BIT).send(byte).run(model.Host.FRAME + 13 * BIT)
    wrong = uartx.fault(b.line, BIT, [byte], "E") or b.others()
    if wrong:
        fail(f"0x{byte:02x} alone: {wrong}")
    first = b.line.index(0, b.line.index(1))
    if first < 3 * BIT or 0 in b.line[first + FRAME:]:
        fail(f"0x{byte:02x} alone: the start bit is at clock {first}, pushed at {3 * BIT}, and the line after the frame is"
             f" {'not ' * (0 in b.line[first + FRAME:])}high to the end")


def test_a_host_slower_than_the_line():
    """A host with one frame every 6000 clocks, where a frame on the line is
    4752: every gap is a longer stop bit and never a short one."""
    data = PATHS[:10] + [0x35, 0xCA]
    b = sent(data, frame=6000)
    wrong = uartx.fault(b.line, BIT, data, "E", gaps=True) or b.others()
    if wrong:
        fail(f"{len(data)} bytes from a host with a frame every 6000 clocks: {wrong}")
    starts = [f.clock for f in uartx.decode(b.line, BIT, "E")]
    assert all(later - at > FRAME for at, later in zip(starts, starts[1:])), "the host was slower, so there are gaps"


def test_the_program_reads_no_pin():
    """The header: the program writes TX and no other pin, and reads none.
    No WAIT, no IN from a pin and no JMP on the pin is executed in 40 frames,
    and the line is the same whatever the 16 inputs are."""
    data = PATHS + random.Random(3).sample(range(256), 18)
    b = sent(data)
    used = sorted({name for _, name, arg in b.seen
                   if name == "WAIT" or (name == "IN" and not arg & 0x80) or (name == "JMP" and arg >> 5 in (6, 7))})
    if used:
        fail(f"the program executed {used}, which look at a pin; the header says it reads none")
    other = Bench()
    for pin in range(isa.NPINS):
        other.chip.set_input(pin, 1)
    other.send(*data).run(len(b.line))
    assert other.line == b.line, "the line differs when every input is 1"


def test_what_the_bit_test_costs():
    """The header: the test costs four words and four ticks for a bit. Counted
    here: a frame executes 6 instructions for each data bit where
    programs/uart_tx.s executes 2 (OUT and JMP), both in 8 ticks."""
    plain = (PROGS / "uart_tx.s").read_text()
    counts = {}
    for name, text in (("parity", SOURCE), ("plain", plain)):
        b = Bench(text).send(0xA5, 0x5A).run(model.Host.FRAME * 2 + 24 * BIT)
        outs = [t for t, op, arg in b.seen if op == "OUT"]
        between = [sum(1 for t, _, _ in b.seen if a <= t < z) for a, z in zip(outs, outs[1:]) if z - a == BIT]
        assert len(outs) == 16 and len(between) == 14 and len(set(between)) == 1, (name, outs, between)
        counts[name] = between[0]
    assert counts == {"parity": 6, "plain": 2}, counts


def test_a_clr_in_the_middle_of_a_frame():
    """The host's CLR while data bit 3 is on the line: the program starts
    again, the line is high within two ticks, the bytes that waited are gone,
    and a byte pushed afterwards leaves as a whole frame."""
    b = Bench().send(0x00, 0x11, 0x22).run(model.Host.FRAME * 3 + 4 * BIT + 100)
    assert b.line[-1] == 0, "0x00 has data bit 3 low: the CLR should come while the line is low"
    b.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    at = len(b.line)
    b.run(2 * DIV + 2)
    if not b.line[-1]:
        fail(f"{2 * DIV + 2} clocks after a CLR in the middle of a frame the line is still low")
    b.run(2 * FRAME).send(0xC3).run(model.Host.FRAME + 13 * BIT)
    wrong = uartx.fault(b.line, BIT, [0xC3], "E", start=at + 2 * DIV + 2) or b.others()
    if wrong:
        fail(f"a CLR in the middle of a frame, then 0xc3: {wrong}")
