"""Model tests for programs/pwm.s, PWM with 256 levels on one pin. Written
by Claude, like the program; see docs/ai-use.md.

The pin's high and low times are counted in ticks for every level and
held to the header's numbers. Where sigrok-cli is installed, its pwm
decoder measures duty cycle and period at the program's CLKDIV 9.

What is not here: no LED or motor driver has been on the pin. The chip
test is test/test_motion_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, isa, model, motion

SOURCE = source("pwm")
P = 0
DIV = 2
PERIOD = motion.PWM_PERIOD * DIV
SIGROK = shutil.which("sigrok-cli")


def ticks(line, div=DIV):
    """-> [(level, ticks)] without the first and the last run, which the
    start and the end of the test cut."""
    runs = model.runs(line)[1:-1]
    assert all(n % div == 0 for _, n in runs), runs
    return [(level, n // div) for level, n in runs]


# ---- the helper, by hand

def test_the_numbers_by_hand():
    """Level 100: high for 103 of 267 ticks, 38.6 %. The ends: level 1 is
    4 of 267, 1.5 %, and level 254 is 257 of 267, 96.3 %. 0 and 255 are
    all low and all high. Half lies between two levels: 130 is 133 of 267
    and 131 is 134."""
    assert motion.PWM_PERIOD == 267
    assert [motion.pwm_high(level) for level in (0, 1, 100, 254, 255)] == [0, 4, 103, 257, 267]
    assert round(100 * 4 / 267, 1) == 1.5 and round(100 * 257 / 267, 1) == 96.3
    assert motion.pwm_level(0.5) == 130 and motion.pwm_level(0.502) == 131 and motion.pwm_level(0.0) == 0 and motion.pwm_level(1.0) == 255


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 13
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"CLKDIV": 9}


def test_every_level():
    """All 256 levels, four periods each: the pin is high for n + 3 ticks
    and low for the rest of 267, every period; level 0 is never high and
    level 255 never low again."""
    for level in range(256):
        r = Run(SOURCE, CLKDIV=DIV)
        r.send(level).clock(PERIOD * 5)
        got = ticks(r.out(P))
        if level == 0:
            assert 1 not in r.out(P)
        elif level == 255:
            assert got == [] and r.out(P)[-1] == 1 and 0 not in r.out(P)[r.out(P).index(1):]
        else:
            high = motion.pwm_high(level)
            assert len(got) >= 6 and set(got) == {(1, high), (0, 267 - high)}, (level, got)


def test_before_the_first_byte_the_pin_is_low():
    r = Run(SOURCE, CLKDIV=DIV)
    r.clock(PERIOD * 3)
    assert set(r.out(P)) == {0}


def test_a_new_level_begins_with_a_period():
    """Levels from a paced host, each some periods after the last: every
    high time on the pin is one of the levels' own, in their order, and
    between two rises there are always 267 ticks. No pulse is cut short
    or stretched by the change."""
    levels = [10, 200, 11, 254, 1, 128]
    r = Run(SOURCE, CLKDIV=DIV)
    for k, level in enumerate(levels):
        r.send(level).clock(PERIOD * 3 + 97 * k)
    got = ticks(r.out(P))
    highs = [n for level, n in got if level]
    assert set(highs) == {motion.pwm_high(level) for level in levels}
    order = [n for k, n in enumerate(highs) if k == 0 or highs[k - 1] != n]
    assert order == [motion.pwm_high(level) for level in levels]
    line = r.out(P)
    rises = [t for t in range(1, len(line)) if line[t] and not line[t - 1]]
    assert {b - a for a, b in zip(rises, rises[1:])} == {PERIOD}


def test_bytes_that_come_faster_than_the_periods():
    """Six levels in the FIFO at the start: each is used for exactly one
    period, in order, and the last one stays."""
    levels = [50, 60, 70, 80, 90, 100]
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(*levels).clock(PERIOD * 9)
    highs = [n for level, n in ticks(r.out(P)) if level]
    assert highs[:8] == [motion.pwm_high(level) for level in levels] + [103, 103]


def test_all_low_and_all_high_and_back():
    """0, then 255, then 0, then 100: the pin is low, goes high once and
    stays high for the periods of 255, goes low once, and then makes
    pulses of 103 ticks."""
    r = Run(SOURCE, CLKDIV=DIV)
    for level in (0, 255, 0, 100):
        r.send(level).clock(PERIOD * 4)
    runs = model.runs(r.out(P))
    assert [level for level, _ in runs[:4]] == [0, 1, 0, 1]
    assert runs[1][1] > PERIOD * 3 and runs[2][1] > PERIOD * 3
    assert {n // DIV for level, n in runs[3:-1] if level} == {103}


def test_a_clr_turns_the_pin_off():
    """A CLR in the middle of a high time: the pin is low a tick later
    and stays low, level 0, until the next byte."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(200).clock(PERIOD * 2 + 300)
    assert r.out(P)[-1] == 1
    at = len(r.out(P))
    r.clr()
    r.clock(PERIOD * 3)
    assert 1 not in r.out(P)[at + DIV + 1:]
    r.send(100).clock(PERIOD * 4)
    assert {n // DIV for level, n in model.runs(r.out(P)[at:])[1:-1] if level} == {103}


def test_a_start_from_a_pin_left_high():
    r = Run("       SETP PIN 0, 1\nhold:  JMP  hold\n", CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(PERIOD * 2)
    assert 1 not in r.out(P)[at + DIV + 1:]


def test_it_moves_one_pin_and_reads_none():
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(77).clock(PERIOD * 3)
    assert r.moved(but=[P]) == ""
    assert r.used() == []


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 13 words and runs four levels: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    for level in (0, 1, 255, 100):
        r.send(level).clock(PERIOD * 3)
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


def test_the_rates_of_the_header():
    """267 ticks a period: 20.8 kHz at CLKDIV 9, 1 kHz at CLKDIV 187 and
    187 kHz at CLKDIV 1."""
    assert round(50e6 / 267 / 9 / 1000, 1) == 20.8
    assert round(50e6 / 267 / 187) == 1001
    assert round(50e6 / 267 / 1000) == 187


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_duty_cycle_and_period_measured_by_sigrok(tmp_path):
    """sigrok's pwm decoder on the pin at CLKDIV 9, three levels: it
    measures 38.58 %, 1.50 % and 96.25 %, and prints the period of 48.06
    us as 48.1."""
    for level in (100, 1, 254):
        r = Run(SOURCE)
        r.send(level).clock(267 * 9 * 5)
        text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 p p $end", "$upscope $end", "$enddefinitions $end"], None
        for t, now in enumerate(r.out(P)):
            if now != was:
                text += [f"#{t * 20}", f"{now}p"]
                was = now
        vcd = tmp_path / f"pwm{level}.vcd"
        vcd.write_text("\n".join(text + [f"#{len(r.out(P)) * 20}"]) + "\n")
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "pwm:data=p"], capture_output=True, text=True, timeout=120)
        assert run.stderr == "", run.stderr
        said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
        duty = {text for text in said if text.endswith("%")}
        period = {text for text in said if not text.endswith("%")}
        assert duty == {f"{100 * motion.pwm_high(level) / 267:f}%"}, (level, duty)
        assert period == {"48.1 μs"}, said
