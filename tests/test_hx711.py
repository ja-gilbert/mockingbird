"""programs/hx711.s in the model, with an HX711 as its device
(mockingbird/hx711.py). Written by Claude; see docs/ai-use.md."""
import random

import pytest

from bench import Run, source
from mockingbird import asm, hx711, isa

SOURCE = source("hx711")
SCK, DOUT = 0, 1
DIV = 25                                # the program's own CLKDIV: a tick of 0.5 us
ENDS = [0x7FFFFF, -0x800000, 0, -1, 1, 0x555555, -0x555556, 0x000100, 0x010000]


def numbers(n, seed=0):
    rng = random.Random(seed)
    return [rng.randrange(-0x800000, 0x800000) for _ in range(n)]


def run(values, push=(), pop=True, div=DIV, clocks=None, **part):
    r = Run(SOURCE, pop=pop, CLKDIV=div, idle={DOUT: 1})
    r.part = hx711.Converter(SCK, DOUT, values, **part)
    for byte in push:
        r.e.push(byte)
    r.clock(clocks if clocks is not None else (len(values) + 1) * (r.part.period + 27 * 4 * div + 900), device=r.part)
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 17
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 25}


def test_the_helpers_by_hand():
    assert hx711.value([0x7F, 0xFF, 0xFF]) == 8388607 and hx711.value([0x80, 0x00, 0x00]) == -8388608
    assert hx711.value([0xFF, 0xFF, 0xFF]) == -1 and hx711.value([0x00, 0x01, 0x02]) == 258
    assert hx711.values([0, 0, 1, 0xFF, 0xFF, 0xFE, 9]) == [1, -2]


def test_the_conversions():
    """The two ends of the range, 0, -1, 1, both patterns of alternate
    bits and twelve numbers from a seed: three bytes each, the top byte
    first. Every read has 25 pulses, so the next conversion is input A
    with a gain of 128, and the part finds no fault."""
    want = ENDS + numbers(12)
    r = run(want)
    assert hx711.values(r.rx) == want and len(r.rx) == 3 * len(want)
    assert r.part.reads == [25] * (len(want) - 1) and r.part.faults == []


@pytest.mark.parametrize("byte, pulses", [(0, 25), (1, 26), (2, 27)])
def test_the_gain(byte, pulses):
    """One byte from the host before the first conversion: that read and
    all after it have 25, 26 or 27 pulses."""
    want = numbers(5, byte)
    r = run(want, push=[byte])
    assert hx711.values(r.rx) == want
    assert r.part.reads == [pulses] * 4 and set(r.part.gains) == {hx711.PULSES[pulses]} and r.part.faults == []


def test_the_gain_changed_while_it_runs():
    """A byte pushed while conversions come: the read that begins next
    has the new number of pulses and those before it the old."""
    want = numbers(9, 4)
    r = Run(SOURCE, pop=True, CLKDIV=DIV, idle={DOUT: 1})
    part = hx711.Converter(SCK, DOUT, want)
    step = part.period + 27 * 4 * DIV + 300
    r.clock(3 * step - 500, device=part)
    r.e.push(hx711.GAIN[("A", 64)])
    r.clock(3 * step, device=part)
    r.e.push(hx711.GAIN[("B", 32)])
    r.clock(4 * step, device=part)
    assert hx711.values(r.rx) == want
    assert part.reads == [25, 25, 25, 27, 27, 27, 26, 26] and part.faults == []


def test_the_pulses():
    """At CLKDIV 25 SCK is high for 0.5 us at a time, where the HX711
    wants 0.2 to 50, and low for 1.5 us or more between two pulses of the
    24 bits and 1 us between those that set the gain, where it wants
    0.2."""
    r = run(numbers(4, 2))
    assert r.part.high == {25} and r.part.low == 75
    r = run(numbers(4, 2), push=[2])
    assert r.part.high == {25} and r.part.low == 50


@pytest.mark.parametrize("div, t2, right", [(25, 47, True), (25, 48, False), (10, 17, True), (10, 18, False)])
def test_how_late_the_bit_may_come(div, t2, right):
    """The bit has to be on DOUT 2 ticks less 3 clocks after SCK rose on
    the pad: 0.94 us at CLKDIV 25 and 0.34 us at CLKDIV 10, where the
    HX711 needs 0.1."""
    want = ENDS + numbers(4, 3)
    r = run(want, div=div, t2=t2)
    assert (hx711.values(r.rx) == want) == right


def test_the_fastest_clkdiv():
    """CLKDIV 10: SCK is high for 0.2 us, the least the HX711 takes."""
    want = ENDS
    r = run(want, div=10)
    assert hx711.values(r.rx) == want and r.part.high == {10} and r.part.low == 30 and r.part.faults == []


# ---- what goes wrong

def test_a_host_that_does_not_pop():
    """Seven conversions and no pop: 16 bytes fill the FIFO and the
    program waits at its PUSH with SCK low, in the middle of the sixth.
    SCK is never high for more than a tick, so the part does not power
    down. When the host pops, the bytes still come in threes."""
    want = numbers(9, 5)
    r = run(want, pop=False, clocks=8 * 6000)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and r.out(SCK)[-1] == 0
    assert hx711.values(list(r.e.rx)) == want[:5] and r.part.high == {25} and r.part.faults == []
    r.host.pop = True
    r.clock(5 * 6000, device=r.part)
    got = hx711.values(r.rx)
    assert got[:6] == want[:6] and len(r.rx) % 3 == 0 and got[-2:] == want[-2:] and r.part.faults == []


def test_a_clr_while_sck_is_high():
    """CLR at a clock where SCK is high: the pad would stay high, and
    after 60 us the part would power down. The program's first word puts
    it low a tick later. The read that was cut is lost with the one
    after it; then the numbers are right again."""
    want = numbers(8, 6)
    r = Run(SOURCE, pop=True, CLKDIV=DIV, idle={DOUT: 1})
    part = hx711.Converter(SCK, DOUT, want)
    r.clock(2000 + 2700 + 2000 + 9 * 100 + 10, device=part)
    assert r.out(SCK)[-1] == 1
    r.clr()
    r.clock(2 * DIV, device=part)
    assert r.out(SCK)[-1] == 0
    r.clock(7 * 5000, device=part)
    got = hx711.values([byte for byte in r.rx if byte is not None][-9:])
    assert got == want[-3:] and max(part.high) <= 2 * DIV + 1 and not any("powers down" in fault for fault in part.faults)


def test_it_moves_one_pin_and_reads_one():
    r = run(numbers(3))
    assert r.moved(but=[SCK]) == ""
    assert r.used() == ["IN", "WAIT"]
    assert {(arg >> 3) & 0x0F for _, name, arg in r.seen if name == "IN"} == {DOUT}
    assert {arg & 0x0F for _, name, arg in r.seen if name == "WAIT"} == {DOUT}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 17 words and reads conversions with
    all three gains: pin 3 never moves, so no word past the program's
    last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={DOUT: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    want = numbers(6, 8)
    part = hx711.Converter(SCK, DOUT, want)
    r.clock(2 * 5000, device=part)
    r.e.push(1)
    r.clock(2 * 5000, device=part)
    r.e.push(2)
    r.clock(3 * 5000, device=part)
    assert hx711.values(r.rx) == want and set(part.reads) == {25, 26, 27}
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"
