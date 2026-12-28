"""Model tests for programs/pulse_width.s, a pulse width meter with a
trigger, as the HC-SR04 ultrasonic distance sensor needs. Written by
Claude, like the program; see docs/ai-use.md.

The sensor is a model written here (mockingbird/pulse.py) from the
sensor's data sheets: after a trigger pulse it holds ECHO high for a time
the test chooses. Most runs are at CLKDIV 2 with times in ticks; one is at
CLKDIV 50, where a tick is 1 us, with a distance of one metre.

What is not here: an outside decoder, since sigrok has none for this
sensor; and no HC-SR04 has been on the pins. The chip test is
test/test_sensors_chip.py.
"""
import random

import pytest

from bench import Run, source
from mockingbird import asm, isa, model, pulse

SOURCE = source("pulse_width")
TRIG, ECHO = 0, 1
DIV = 2


def measured(width, div=DIV, shift=0, delay=40):
    """One measurement of a pulse of width ticks -> (the popped bytes, the
    width the sensor really made, in ticks)."""
    sensor = pulse.Ranger(TRIG, ECHO, [width], us=div, delay=delay)
    r = Run(SOURCE, pop=True, CLKDIV=div)
    r.clock(shift)
    r.send(*pulse.GO).clock(int((width + delay + 60) * div) + 1500, device=sensor)
    return r.rx, (sensor.pulses[0][1] - sensor.pulses[0][0]) / div


def test_the_helper_by_hand():
    """A look every 2 ticks, 2 ticks more after every 256th, and 2 ticks
    for the first. 58 us of echo are a centimetre."""
    assert pulse.looks([1, 0]) == 256
    assert [pulse.ticks(n) for n in (0, 1, 255, 256, 512)] == [2, 4, 512, 516, 1030]
    assert round(pulse.centimetres([11, 72]), 1) == 100.0


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 17
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"JMPPIN": ECHO, "CLKDIV": 50}


def test_the_trigger_pulse():
    """TRIG is high for 16 ticks, 16 us at CLKDIV 50, where the sensor
    needs 10, and low at every other time."""
    sensor = pulse.Ranger(TRIG, ECHO, [100], us=DIV)
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.send(*pulse.GO).clock(2000, device=sensor)
    assert [n for level, n in model.runs(r.out(TRIG)) if level] == [16 * DIV]
    assert len(sensor.pulses) == 1


def test_widths_to_within_two_ticks():
    """300 pulses of 1 to 3000 ticks from a seed, every one of 500 to 530
    ticks, where the count goes past 255, at three alignments to the
    tick: the width worked out from the popped count is from 1 tick below
    the pulse's to 2 ticks above it, and both ends are reached."""
    rng = random.Random(7)
    widths = [rng.randrange(1, 3001) for _ in range(300)] + list(range(500, 531))
    errors = set()
    for k, width in enumerate(widths):
        rx, true = measured(width, shift=k % 3)
        assert len(rx) == 2, (width, rx)
        errors.add(pulse.ticks(pulse.looks(rx)) - true)
    assert sorted(errors) == [-1, 0, 1, 2], sorted(errors)


def test_a_metre_at_the_real_rate():
    """CLKDIV 50, a tick of 1 us: an echo of 5800 us, one metre, reads as
    100.0 cm, and one of 23,200 us, four metres, as 400.0."""
    for us, cm in ((5800, 100.0), (23200, 400.0)):
        sensor = pulse.Ranger(TRIG, ECHO, [us])
        r = Run(SOURCE, pop=True)
        r.send(*pulse.GO).clock((us + 1500) * 50, device=sensor)
        assert round(pulse.centimetres(r.rx), 1) == cm, r.rx


def test_the_longest_pulse():
    """65,535 looks are the most the two bytes hold: ff ff, for a pulse
    of 131,582 or 131,583 ticks. A pulse one tick longer is high at one
    look more, which ends the count, and it and every longer one read as
    ff 00."""
    longest = pulse.ticks(65535)
    assert longest == 131582
    assert measured(longest - 1, div=1)[0] == [0xFF, 0xFE]
    assert measured(longest, div=1)[0] == [0xFF, 0xFF]
    assert measured(longest + 1, div=1)[0] == [0xFF, 0xFF]
    assert measured(longest + 2, div=1)[0] == [0xFF, 0x00]
    assert measured(longest + 5000, div=1)[0] == [0xFF, 0x00]


def test_three_measurements_one_after_the_other():
    sensor = pulse.Ranger(TRIG, ECHO, [100, 2000, 37], us=DIV)
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.send(*pulse.GO * 3).clock(8000, device=sensor)
    assert len(r.rx) == 6
    got = [pulse.ticks(pulse.looks(r.rx[k:k + 2])) for k in (0, 2, 4)]
    assert all(abs(a - b) <= 2 for a, b in zip(got, [100, 2000, 37])), got


def test_a_host_that_pops_late_loses_nothing():
    """Nine measurements with a host that does not pop: 18 bytes for a
    FIFO of 16. The program waits at its PUSH with the ninth count, and
    when the host pops, all nine are there."""
    widths = [100 + 37 * k for k in range(9)]
    sensor = pulse.Ranger(TRIG, ECHO, widths, us=DIV)
    r = Run(SOURCE, pop=False, CLKDIV=DIV)
    r.send(*pulse.GO * 9).clock(20000, device=sensor)
    assert len(sensor.pulses) == 9 and r.rx == []
    r.host.pop = True
    r.clock(20 * 400, device=sensor)
    got = [pulse.ticks(pulse.looks(r.rx[k:k + 2])) for k in range(0, 18, 2)]
    assert len(r.rx) == 18 and all(-1 <= a - b <= 2 for a, b in zip(got, widths)), (r.rx, got)


def test_no_pulse_parks_the_program_until_a_clr():
    """WAIT has no time limit. With nothing on ECHO the program stays at
    the WAIT and takes no further byte; after a CLR the next measurement
    is right."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.send(*pulse.GO * 2).clock(20000)
    assert r.rx == [] and r.seen[-1][1] == "SETP" and len([s for s in r.seen if s[1] == "PULL"]) == 1
    r.clr()
    sensor = pulse.Ranger(TRIG, ECHO, [444], us=DIV)
    r.send(*pulse.GO).clock(3000, device=sensor)
    assert abs(pulse.ticks(pulse.looks(r.rx)) - 444) <= 2, r.rx


def test_a_clr_inside_the_trigger_pulse_and_the_start():
    """A CLR while TRIG is high: a tick later it is low. And an earlier
    program that left TRIG high: this program takes it low in its first
    tick."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.send(*pulse.GO)
    while not r.out(TRIG)[-1]:
        r.clock(1)
    at = len(r.out(TRIG))
    r.clr()
    r.clock(100)
    assert 1 not in r.out(TRIG)[at + DIV + 2:]
    r = Run("       SETP PIN 0, 1\nhold:  JMP  hold\n")
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(100)
    first = r.out(TRIG)[at:].index(0)
    assert first <= DIV + 2 and 1 not in r.out(TRIG)[at + first:]


def test_it_moves_one_pin_and_reads_one():
    sensor = pulse.Ranger(TRIG, ECHO, [700], us=DIV)
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.send(*pulse.GO).clock(4000, device=sensor)
    assert r.moved(but=[TRIG]) == ""
    assert r.used() == ["JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 17 words and measures a pulse that
    takes the count past 255 twice: pin 3 never moves, so no word past the
    program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    sensor = pulse.Ranger(TRIG, ECHO, [1200], us=DIV)
    r.send(*pulse.GO).clock(5000, device=sensor)
    assert abs(pulse.ticks(pulse.looks(r.rx)) - 1200) <= 2, r.rx
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"
