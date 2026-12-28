"""programs/pwm.s, programs/servo.s and programs/stepper.s on the chip.
Written by Claude, like the programs; see docs/ai-use.md. The model tests
are in tests/test_pwm.py, tests/test_servo.py and tests/test_stepper.py.
play.py runs the programs on the chip and then in the model, and compares
every pad on every clock.

One test, three engines at once, each on its own pins: PWM on pin 0 with
seven levels, one period each; servo pulses on pin 2 for two positions;
and a stepper ramp of five runs on pins 3 and 4. All run with short ticks
so that the test stays cheap at gate level; every time of the three
programs is a number of ticks.

Where sigrok-cli is installed, its stepper_motor decoder counts the
position on pins 3 and 4.

What this test leaves out: bytes from a host while the engines run, the
programs' own CLKDIV and the other levels and positions, which the model
tests have; and anything on the pins.

Run from test/:   make COCOTB_TEST_MODULES=test_motion_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, model, motion

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
PWM, SERVO, STEPPER = PROGRAMS / "pwm.s", PROGRAMS / "servo.s", PROGRAMS / "stepper.s"
PWM_PIN, SERVO_PIN, STEP, DIR = 0, 2, 3, 4
PWM_DIV, SERVO_DIV, STEP_DIV = 4, 1, 2
LEVELS = [1, 100, 254, 255, 0, 37, 200]
POSITIONS = [125, 255]
RUNS = [(6, True, 9), (10, True, 2), (12, True, 0), (10, False, 2), (6, False, 9)]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def program(path, **pins):
    text = path.read_text()
    for name, (old, new) in pins.items():
        line = f".pin {name}{' ' * (5 - len(name)) if path == STEPPER else ' '}{old}"
        assert text.count(line) == 1, line
        text = text.replace(line, f".pin {name} {new}")
    return asm.assemble(text)


@cocotb.test(skip=not (PWM.exists() and SERVO.exists() and STEPPER.exists()), timeout_time=2, timeout_unit="ms")      # three times the passing time, rounded up
async def three_programs_on_three_engines(dut):
    """Seven PWM levels, two servo positions and a ramp of 44 steps, every
    pad as in the model on every clock."""
    loads = [(0, program(PWM), {"CLKDIV": PWM_DIV}, LEVELS),
             (1, program(SERVO, P=(0, SERVO_PIN)), {"CLKDIV": SERVO_DIV}, POSITIONS),
             (2, program(STEPPER, STEP=(0, STEP), DIR=(1, DIR)), {"CLKDIV": STEP_DIV}, [byte for run in RUNS for byte in motion.stepper_run(*run)])]
    p = await play(dut, loads, 11500)
    wrong = []

    line = p.out(PWM_PIN)
    highs = [n / PWM_DIV for level, n in model.runs(line)[1:-1] if level]
    rises = [t for t in range(1, len(line)) if line[t] and not line[t - 1]]
    want = [4, 103, 257, 265, 40, 203, 203]             # 255 is high until level 0 takes the pin low, and 0 makes no pulse; 200 stays
    if highs[:7] != want:
        wrong.append(f"pwm: the pin was high for {highs[:7]} ticks; the levels {LEVELS} make {want}")
    gaps = {(b - a) / PWM_DIV for a, b in zip(rises[:2], rises[1:3])} | {(b - a) / PWM_DIV for a, b in zip(rises[4:], rises[5:])}
    if gaps != {267.0}:
        wrong.append(f"pwm: the rising edges are {sorted(gaps)} ticks apart; expected 267")

    line = p.out(SERVO_PIN)
    runs = [(level, n / SERVO_DIV) for level, n in model.runs(line)[1:-1]]
    want = [(1, motion.servo_ticks(125)), (0, motion.SERVO_LOW), (1, motion.servo_ticks(255)), (0, motion.SERVO_LOW)]
    if runs[:4] != want:
        wrong.append(f"servo: the pin made {runs[:4]}; the positions {POSITIONS} make {want}")

    step, direction = p.out(STEP), p.out(DIR)
    rises = [t for t in range(1, len(step)) if step[t] and not step[t - 1]]
    made = [direction[t] for t in rises]
    want = [int(forward) for n, forward, s in RUNS for _ in range(n)]
    if made != want:
        wrong.append(f"stepper: {len(made)} steps with DIR {made}; the runs make {len(want)} with {want}")
    else:
        at = 0
        for n, forward, s in RUNS:
            took = {(b - a) / STEP_DIV for a, b in zip(rises[at:at + n], rises[at + 1:at + n])}
            if took != {float(motion.stepper_ticks(s))}:
                wrong.append(f"stepper: in the run with s = {s} the steps are {sorted(took)} ticks apart; expected {motion.stepper_ticks(s)}")
            at += n

    ours = 1 << PWM_PIN | 1 << SERVO_PIN | 1 << STEP | 1 << DIR
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if any(p.rx.values()):
        wrong.append(f"the programs push nothing, and the host popped {p.rx}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("pwm, servo and stepper on the chip: " + "; ".join(wrong))
    dut._log.info(f"pwm, servo and stepper: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        vcd = write_vcd("sigrok_stepper", step=step, dir=direction)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "stepper_motor:step=step:dir=dir"], capture_output=True, text=True, timeout=60)
        said = [text.split(": ", 1)[1] for text in run.stdout.splitlines() if not text.endswith("/s")]
        says = [f"{k} steps" for k in list(range(1, 29)) + list(range(27, 12, -1))]
        if (said, run.stderr) != (says, ""):
            stop(f"sigrok's stepper_motor decoder printed {said} and the table says {says}; stderr {run.stderr!r}")
