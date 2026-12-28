"""What the host pushes for programs/pwm.s, programs/servo.s and
programs/stepper.s, and what the pins then do. Written by Claude; see
docs/ai-use.md.
"""

PWM_PERIOD = 267                # ticks


def pwm_high(level):
    """Ticks of a period for which pwm.s holds its pin high."""
    assert 0 <= level <= 255
    return 0 if level == 0 else PWM_PERIOD if level == 255 else level + 3


def pwm_level(duty):
    """The level whose duty cycle is nearest to duty, 0.0 to 1.0."""
    return min(range(256), key=lambda level: abs(pwm_high(level) / PWM_PERIOD - duty))


SERVO_LOW = 4621                # ticks between two pulses


def servo_ticks(position):
    """Ticks for which servo.s holds its pin high: 4 us each at CLKDIV 200."""
    assert 0 <= position <= 255
    return 125 + 2 * position


def servo_position(us, tick_us=4.0):
    """The position whose pulse is nearest to us microseconds."""
    return min(range(256), key=lambda position: abs(servo_ticks(position) * tick_us - us))


def stepper_run(steps, forward, s):
    """The two bytes of a run: 0 to 127 steps with DIR high for forward,
    STEP high and low for s + 5 ticks each."""
    assert 0 <= steps <= 127 and 0 <= s <= 255
    return [(0x80 if forward else 0) | steps, s]


def stepper_ticks(s):
    """Ticks from one step to the next inside a run."""
    return 2 * s + 10


def stepper_s(steps_per_second, clkdiv=50, clock=50e6):
    """The speed byte whose rate is nearest to steps_per_second."""
    return min(range(256), key=lambda s: abs(clock / clkdiv / stepper_ticks(s) - steps_per_second))
