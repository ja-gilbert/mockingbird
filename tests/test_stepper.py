"""Model tests for programs/stepper.s, step and direction pulses for a
stepper motor driver. Written by Claude, like the program; see
docs/ai-use.md.

Steps are counted and their high and low times measured in ticks, mostly
with a tick of 1 or 2 clocks. Where sigrok-cli is installed, its
stepper_motor decoder counts the position and measures the speed at the
program's CLKDIV 50.

What is not here: no driver or motor has been on the pins, and whether a
motor follows a ramp is not a thing this can show. The chip test is
test/test_motion_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, isa, model, motion

SOURCE = source("stepper")
STEP, DIR = 0, 1
DIV = 2
SIGROK = shutil.which("sigrok-cli")


def steps(r, div=DIV):
    """-> [(tick of the rising edge, DIR level then, ticks high)]"""
    step, direction = r.out(STEP), r.out(DIR)
    rises = [t for t in range(1, len(step)) if step[t] and not step[t - 1]]
    falls = [t for t in range(1, len(step)) if step[t - 1] and not step[t]]
    return [(a / div, direction[a], (b - a) / div) for a, b in zip(rises, falls)]


# ---- the helper, by hand

def test_the_bytes_by_hand():
    """100 steps forward at s = 20: 0x80 + 100 = 0xe4, then 20; a step is
    then 50 ticks, 20,000 steps a second with a tick of 1 us. Backward
    leaves bit 7 clear."""
    assert motion.stepper_run(100, True, 20) == [0xE4, 20]
    assert motion.stepper_run(100, False, 20) == [100, 20]
    assert motion.stepper_ticks(20) == 50 and motion.stepper_ticks(0) == 10 and motion.stepper_ticks(255) == 520
    assert motion.stepper_s(20_000) == 20 and motion.stepper_s(1_000_000) == 0 and motion.stepper_s(100) == 255


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 15
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 50}


def test_every_number_of_steps_both_ways():
    """0 to 127 steps, forward and backward, at s = 0 with a tick of one
    clock: STEP makes exactly that many pulses, DIR has the level of bit 7
    at every one of them, and each is high for 5 ticks."""
    for forward in (True, False):
        for n in range(128):
            r = Run(SOURCE, CLKDIV=1)
            r.send(*motion.stepper_run(127, not forward, 0)[:1], 0)     # a run the other way first, so that DIR has to move
            r.send(*motion.stepper_run(n, forward, 0)).clock(600 + 127 * 10 + n * 10 + 60)
            got = steps(r, 1)[127:]
            assert len(got) == n, (forward, n, len(got))
            assert all(level == forward and high == 5 for _, level, high in got), (forward, n)


@pytest.mark.parametrize("s", [0, 1, 7, 100, 255])
def test_high_and_low_times(s):
    """STEP is high for s + 5 ticks and low for s + 5 ticks."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*motion.stepper_run(6, True, s)).clock(500 + 7 * motion.stepper_ticks(s) * DIV)
    runs = [(level, n / DIV) for level, n in model.runs(r.out(STEP))[1:-1]]
    assert runs == [(1, s + 5), (0, s + 5)] * 5 + [(1, s + 5)], runs
    assert motion.stepper_ticks(s) == 2 * (s + 5)


def test_dir_is_set_four_ticks_before_the_first_step_and_holds():
    """DIR moves once for a run, 4 ticks before the first rising edge of
    STEP, and not again before the next run's first byte is taken."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(*motion.stepper_run(3, True, 2), *motion.stepper_run(3, False, 2), *motion.stepper_run(2, True, 2)).clock(600)
    got = steps(r)
    assert [level for _, level, _ in got] == [1, 1, 1, 0, 0, 0, 1, 1]
    direction = r.out(DIR)
    moves = [t / DIV for t in range(1, len(direction)) if direction[t] != direction[t - 1]]
    firsts = [got[0][0], got[3][0], got[6][0]]
    assert [a - b for a, b in zip(firsts, moves)] == [4, 4, 4]


def test_between_two_runs_the_low_time_is_six_ticks_longer():
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(*motion.stepper_run(4, True, 3), *motion.stepper_run(4, True, 3)).clock(700)
    lows = [n / DIV for level, n in model.runs(r.out(STEP))[1:-1] if not level]
    assert lows == [8, 8, 8, 14, 8, 8, 8]


def test_a_ramp():
    """Fourteen bytes in the FIFO: seven runs of 10 steps with s from 60
    down to 0 and up again. 70 steps come out, and inside each run every
    step takes 2 s + 10 ticks."""
    speeds = [60, 30, 10, 0, 10, 30, 60]
    r = Run(SOURCE, CLKDIV=1)
    r.fill(*[byte for s in speeds for byte in motion.stepper_run(10, True, s)]).clock(10 * sum(2 * s + 16 for s in speeds) + 200)
    got = steps(r, 1)
    assert len(got) == 70
    for k, s in enumerate(speeds):
        run = got[10 * k:10 * k + 10]
        assert {b[0] - a[0] for a, b in zip(run, run[1:])} == {2 * s + 10}, (k, s)


def test_a_run_of_no_steps_only_sets_dir():
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*motion.stepper_run(0, True, 9)).clock(600)
    assert 1 not in r.out(STEP) and r.out(DIR)[-1] == 1
    r.send(*motion.stepper_run(0, False, 9)).clock(600)
    assert 1 not in r.out(STEP) and r.out(DIR)[-1] == 0


def test_a_first_byte_alone_moves_dir_and_waits():
    """The first byte of a run without its second: DIR has its new level
    and STEP stays low until the speed comes."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(0x80 | 5).clock(2000)
    assert r.out(DIR)[-1] == 1 and 1 not in r.out(STEP)
    r.send(1).clock(400)
    assert len(steps(r)) == 5


def test_a_clr_in_a_run_ends_it():
    """A CLR while STEP is high: STEP is low a tick later and the rest of
    the run is not made. DIR keeps its level. The next run is whole."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*motion.stepper_run(100, True, 50)).clock(420 + 3 * 120 * DIV + 20)
    assert r.out(STEP)[-1] == 1 and len(steps(r)) == 3
    at = len(r.out(STEP))
    r.clr()
    r.clock(3000)
    assert 1 not in r.out(STEP)[at + DIV + 1:] and set(r.out(DIR)[at:]) == {1}
    r.send(*motion.stepper_run(7, False, 0)).clock(700)
    assert len([1 for t in range(at + DIV + 1, len(r.out(STEP))) if r.out(STEP)[t] and not r.out(STEP)[t - 1]]) == 7


def test_a_start_from_pins_left_high():
    """An earlier program left STEP and DIR high: STEP is low after the
    first tick, without a rising edge, and DIR is the host's first
    byte's."""
    r = Run("       SETP PIN 0, 1\n       SETP PIN 1, 1\nhold:  JMP  hold\n", CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(300)
    assert 1 not in r.out(STEP)[at + DIV + 1:] and r.out(DIR)[-1] == 1
    r.send(*motion.stepper_run(2, False, 0)).clock(600)
    assert r.out(DIR)[-1] == 0


def test_at_the_programs_own_rate_against_a_drivers_times():
    """CLKDIV 50, a tick of 1 us, s = 0, the fastest: STEP is high for 5
    us and low for 5 us, and DIR is set 4 us before the first step. An
    A4988 asks for 1 us, 1 us and 200 ns; a DRV8825 for 1.9 us, 1.9 us
    and 650 ns."""
    r = Run(SOURCE)
    r.fill(*motion.stepper_run(4, True, 0)).clock(3000)
    runs = model.runs(r.out(STEP))[1:-1]
    assert {n * 20 for _, n in runs} == {5000}
    direction, step = r.out(DIR), r.out(STEP)
    assert (step.index(1) - direction.index(1)) * 20 == 4000


def test_it_moves_two_pins_and_reads_none():
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*motion.stepper_run(9, True, 1)).clock(900)
    assert r.moved(but=[STEP, DIR]) == ""
    assert r.used() == []


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 15 words and makes two runs: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    r.send(*motion.stepper_run(5, True, 0), *motion.stepper_run(0, False, 3)).clock(1200)
    assert len(steps(r)) == 5
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_speed_and_position_measured_by_sigrok(tmp_path):
    """sigrok's stepper_motor decoder on the two pins at CLKDIV 50: five
    steps forward at s = 20, then three back at s = 45. It measures 20,000
    and 10,000 steps a second, and counts the position up to 5 and back
    down to 2."""
    r = Run(SOURCE)
    r.send(*motion.stepper_run(5, True, 20), *motion.stepper_run(3, False, 45)).clock(60_000)
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 step step $end", "$var wire 1 dir dir $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(zip(r.out(STEP), r.out(DIR))):
        if now != was:
            text += [f"#{t * 20}", f"{now[0]}step", f"{now[1]}dir"]
            was = now
    vcd = tmp_path / "stepper.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.out(STEP)) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "stepper_motor:step=step:dir=dir"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    speeds = [text for text in said if text.endswith("/s")]
    places = [text for text in said if not text.endswith("/s")]
    assert speeds[:4] == ["20000 steps/s"] * 4 and speeds[5:] == ["10000 steps/s"] * 2, said
    assert places == ["1 steps", "2 steps", "3 steps", "4 steps", "5 steps", "4 steps", "3 steps"], said
