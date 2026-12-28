"""programs/pdm_rx.s in the model, with a PDM microphone as its device
(mockingbird/pdm.py). Written by Claude; see docs/ai-use.md."""
import math
import random

import pytest

from bench import Run, source
from mockingbird import asm, isa, model, pdm

SOURCE = source("pdm_rx")
CLK, DAT = 0, 1
DIV = 6                                 # the program's own CLKDIV: 48 clocks a bit


def stream(n, seed=0):
    rng = random.Random(seed)
    return [rng.randrange(2) for _ in range(n)]


def run(bits, clocks=None, pop=True, div=DIV, **mic):
    r = Run(SOURCE, pop=pop, CLKDIV=div)
    r.mic = pdm.Microphone(CLK, DAT, bits, **mic)
    r.clock(clocks if clocks is not None else len(bits) * 8 * div + 400, device=r.mic)
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 11
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 6}


def test_the_helpers_by_hand():
    """Half scale in gives three 1s in four; the bytes are the bits with
    the first in the top; and a stream of all 1s is full scale after the
    filter."""
    assert pdm.modulate([0.5] * 8) == [1, 0, 1, 1, 1, 0, 1, 1]
    assert pdm.modulate([0.0] * 6) == [1, 0, 1, 0, 1, 0]
    assert pdm.bits([0x80, 0x01]) == [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]
    assert pdm.samples([1] * 640)[-1] == 1.0 and pdm.samples([0] * 640)[-1] == -1.0
    assert abs(pdm.samples([1, 0] * 320)[-1]) < 0.01


@pytest.mark.parametrize("seed", range(4))
def test_the_bits_of_the_microphone(seed):
    """2000 bits from a seed. On the other half of the clock the line is
    the inverse of each bit, as with a second microphone for the other
    channel. The host's bytes are the bits, in order, none lost; the last
    byte or two are still on their way."""
    bits = stream(2000, seed)
    r = run(bits)
    got = pdm.bits(r.rx)
    assert len(got) >= 1984 and got == bits[:len(got)] and not r.e.rx_ovf
    assert r.mic.sent >= 2000


def test_the_clock():
    """Every period is 48 clocks, 1.0417 MHz, and the clock is high for
    half of each, also where a byte is pushed: the microphone wants 1 to
    3.25 MHz and 40 to 60 %."""
    r = run(stream(400))
    clk = r.out(CLK)
    first = clk.index(1)
    runs = model.runs(clk[first:])
    assert set(runs[:-1]) == {(1, 24), (0, 24)} and len(runs) > 780
    assert abs(50e6 / 48 - 1.0417e6) < 100


def test_a_tone():
    """A sine of 1 kHz at half scale through a sigma-delta modulator, the
    program, and the host's filter, which gives a sample for every 64
    bits, 16.3 kHz. The samples are that sine: its size within 2 % and
    what is left over 30 dB below it."""
    n = 40000
    r = run(pdm.modulate(pdm.tone(n, 1000)), pop=True)
    got = pdm.bits(r.rx)
    assert len(got) >= n - 16 and not r.e.rx_ovf
    out = pdm.samples(got)
    w = 2 * math.pi * 1000 * 64 / (50e6 / 48)
    m = len(out) - len(out) % round(2 * math.pi / w * 4)        # whole periods, nearly
    s = sum(v * math.sin(w * k) for k, v in enumerate(out[:m])) * 2 / m
    c = sum(v * math.cos(w * k) for k, v in enumerate(out[:m])) * 2 / m
    size = math.hypot(s, c)
    rest = math.sqrt(sum((v - s * math.sin(w * k) - c * math.cos(w * k)) ** 2 for k, v in enumerate(out[:m])) / m)
    assert abs(size - 0.5) < 0.01, size
    assert rest < size / math.sqrt(2) / 31.6, rest


# ---- the limits, measured and pinned from both sides

@pytest.mark.parametrize("valid, right", [(1, True), (15, True), (16, False)])
def test_how_late_the_bit_may_come(valid, right):
    """The bit has to be on the line 15 clocks, 300 ns, after the clock
    fell on the pad. A data sheet read for this gives 18 ns."""
    bits = stream(400, 5)
    got = pdm.bits(run(bits, valid=valid).rx)
    assert len(got) > 300 and (got == bits[:len(got)]) == right


@pytest.mark.parametrize("gone, right", [(16, True), (15, False)])
def test_how_early_the_bit_may_go(gone, right):
    """And it has to stay until 16 clocks after that edge: the program is
    done with it 8 clocks, 160 ns, before the clock rises. The first byte
    is left out here: the first bit after a start is read with no falling
    edge before it."""
    bits = stream(400, 6)
    got = pdm.bits(run(bits, gone=gone).rx)
    assert len(got) > 300 and (got[8:] == bits[8:len(got)]) == right


# ---- what goes wrong

@pytest.mark.parametrize("div, follows", [(4, True), (3, False)])
def test_the_fastest_clock_that_the_host_port_follows(div, follows):
    """A host that pops as fast as its port goes, a byte in 196 clocks.
    With CLKDIV 4 a byte comes every 256 clocks and none of 900 is lost;
    with CLKDIV 3 one comes every 192, and the FIFO fills."""
    bits = stream(7200, div)
    r = run(bits, clocks=900 * 64 * div, pop=True, div=div)
    got = pdm.bits(r.rx)
    assert (not r.e.rx_ovf and got == bits[:len(got)] and len(r.rx) > 880) == follows
    assert r.e.rx_ovf != follows


def test_a_host_that_does_not_pop():
    """The clock does not stop: 16 bytes are in the FIFO, the rest are
    dropped with RX_OVF set, and the periods are still 48 clocks. When
    the host pops again, the bytes that follow are whole bytes of the
    stream, eight bits each from where a byte began."""
    bits = stream(1200, 7)
    r = run(bits, clocks=600 * 48, pop=False)
    assert list(r.e.rx) == [sum(bit << (7 - k) for k, bit in enumerate(bits[at:at + 8])) for at in range(0, 128, 8)] and r.e.rx_ovf
    r.host.pop = True
    r.clock(500 * 48, device=r.mic)
    got = pdm.bits(r.rx[16:])
    lost = next(k for k in range(128, 1200, 8) if bits[k:k + 40] == got[:40])
    assert lost > 128 and got == bits[lost:lost + len(got)] and len(got) > 300
    clk = r.out(CLK)
    assert set(model.runs(clk[clk.index(1):])[:-1]) == {(1, 24), (0, 24)}


def test_a_clr():
    """CLR in the middle of a byte: the bits of that byte are gone, the
    clock goes on, and bytes begin anew."""
    bits = stream(900, 8)
    r = run(bits, clocks=100 * 48 + 20)
    r.clr()
    r.clock(300 * 48, device=r.mic)
    got = pdm.bits([byte for byte in r.rx if byte is not None])
    assert got[:88] == bits[:88]
    rest = got[len(got) - 240:]
    at = next(k for k in range(96, 900) if bits[k:k + 240] == rest)
    assert at > 96


def test_it_moves_one_pin_and_reads_one():
    r = run(stream(100))
    assert r.moved(but=[CLK]) == ""
    assert r.used() == ["IN"]
    assert {(arg >> 3) & 0x0F for _, name, arg in r.seen if name == "IN"} == {DAT}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 11 words and reads 400 bits: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    bits = stream(400, 9)
    r.clock(400 * 48, device=pdm.Microphone(CLK, DAT, bits))
    got = pdm.bits(r.rx)
    assert len(got) > 350 and got == bits[:len(got)]
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"
