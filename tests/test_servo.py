"""Model tests for programs/servo.s, the pulses of a hobby servo. Written
by Claude, like the program; see docs/ai-use.md.

The pulse and the time between two pulses are counted in ticks for
positions over the whole range, with a tick of 2 clocks, and once at the
program's own CLKDIV 200, a tick of 4 us. Where sigrok-cli is installed,
its pwm decoder measures the pulse and the period there.

What is not here: no servo has been on the pin. The chip test is
test/test_motion_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, isa, model, motion

SOURCE = source("servo")
P = 0
DIV = 2
LOW = motion.SERVO_LOW
SIGROK = shutil.which("sigrok-cli")


def pulses(line, div=DIV):
    """-> [(level, ticks)] from the first rise, without the last run."""
    runs = model.runs(line)[1:-1]
    assert all(n % div == 0 for _, n in runs), runs
    return [(level, n // div) for level, n in runs]


# ---- the helper, by hand

def test_the_numbers_by_hand():
    """A tick is 4 us. Position 0: 125 ticks, 0.5 ms. Position 125: 375
    ticks, 1.5 ms, the middle. Position 255: 635 ticks, 2.54 ms. The 1 to
    2 ms that most servos take are positions 63 to 187: 1.004 and 1.996
    ms. The time between pulses is 4621 ticks, 18.484 ms."""
    assert [motion.servo_ticks(n) * 4 for n in (0, 125, 255)] == [500, 1500, 2540]
    assert [motion.servo_ticks(n) * 4 for n in (63, 187)] == [1004, 1996]
    assert [motion.servo_position(us) for us in (1000, 1500, 2000, 400, 3000)] == [62, 125, 187, 0, 255]
    assert motion.SERVO_LOW * 4 == 18484


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 18
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"CLKDIV": 200}


@pytest.mark.parametrize("position", [0, 1, 2, 62, 63, 124, 125, 126, 187, 188, 253, 254, 255])
def test_a_position(position):
    """Three pulses of 125 + 2 n ticks, and 4621 ticks low between them."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(position).clock((LOW + 700) * DIV * 3)
    got = pulses(r.out(P))
    high = motion.servo_ticks(position)
    assert got[:5] == [(1, high), (0, LOW), (1, high), (0, LOW), (1, high)], got


def test_before_the_first_byte_there_is_no_pulse():
    r = Run(SOURCE, CLKDIV=DIV)
    r.clock((LOW + 700) * DIV * 2)
    assert set(r.out(P)) == {0}


def test_a_new_position_is_used_from_the_next_pulse():
    """Positions from a paced host at odd times, also in the middle of a
    pulse: every pulse on the pin has the length of one of the positions,
    in their order, and every low time is 4621 ticks."""
    positions = [125, 0, 255, 63, 187]
    r = Run(SOURCE, CLKDIV=DIV)
    for k, position in enumerate(positions):
        r.send(position).clock((LOW + 400) * DIV * 2 + 331 * k)
    got = pulses(r.out(P))
    highs = [n for level, n in got if level]
    order = [n for k, n in enumerate(highs) if k == 0 or highs[k - 1] != n]
    assert order == [motion.servo_ticks(position) for position in positions], highs
    assert {n for level, n in got if not level} == {LOW}


def test_two_positions_at_once_are_one_pulse_each():
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(10, 20, 30).clock((LOW + 300) * DIV * 5)
    highs = [n for level, n in pulses(r.out(P)) if level]
    assert highs[:5] == [145, 165, 185, 185, 185]


def test_at_the_programs_own_rate():
    """CLKDIV 200: position 125 is a pulse of 75,000 clocks, 1.5 ms, every
    999,200 clocks, 19.984 ms: 50.04 Hz."""
    r = Run(SOURCE)
    r.send(125).clock(2_200_000)
    runs = model.runs(r.out(P))[1:-1]
    assert runs[:3] == [(1, 75_000), (0, 924_200), (1, 75_000)]
    assert round(50e6 / 999_200, 2) == 50.04


def test_a_clr_ends_the_pulses():
    """A CLR in the middle of a pulse: the pin is low a tick later, and no
    pulse comes until the next byte."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(255).clock((LOW + 700) * DIV + 500)
    assert r.out(P)[-1] == 1
    at = len(r.out(P))
    r.clr()
    r.clock((LOW + 700) * DIV * 2)
    assert 1 not in r.out(P)[at + DIV + 1:]
    r.send(125).clock((LOW + 700) * DIV * 2)
    assert [n // DIV for level, n in model.runs(r.out(P)[at:])[1:-1] if level][0] == 375


def test_a_start_from_a_pin_left_high():
    r = Run("       SETP PIN 0, 1\nhold:  JMP  hold\n", CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(3000)
    assert 1 not in r.out(P)[at + DIV + 1:]


def test_it_moves_one_pin_and_reads_none():
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(77).clock((LOW + 700) * DIV * 2)
    assert r.moved(but=[P]) == ""
    assert r.used() == []


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 18 words and makes pulses for two
    positions: pin 3 never moves, so no word past the program's last was
    executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    for position in (0, 255):
        r.send(position).clock((LOW + 700) * DIV * 2)
    assert 1 in r.out(P)
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_pulse_and_period_measured_by_sigrok(tmp_path):
    """sigrok's pwm decoder on the pin at CLKDIV 200, position 125: a duty
    cycle of 7.506005 %, which is 1.5 ms of 19.984, and a period that it
    prints as 20.0 ms."""
    r = Run(SOURCE)
    r.send(125).clock(3_200_000)
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 p p $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(r.out(P)):
        if now != was:
            text += [f"#{t * 20}", f"{now}p"]
            was = now
    vcd = tmp_path / "servo.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.out(P)) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "pwm:data=p"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert said[:4] == [f"{100 * 75_000 / 999_200:f}%", "20.0 ms"] * 2, said
