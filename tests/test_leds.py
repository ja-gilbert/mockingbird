"""mockingbird/leds.py, four LEDs and a memory that dies, against the simulated
bridge with the memory of tests/test_board_memory.py that the button kills.
Written by Claude; see docs/ai-use.md. The same steps run on the RTL and on
Jamie's own memory in test/test_arty_memory.py."""
import random

import pytest
from test_board_memory import Mortal, on

from mockingbird import isa, leds, load
from mockingbird.host import SerialLink

FAST = (2, 3, 4, 5)                 # CLKDIV in place of 30,000 and more: a blink then takes 534 clocks and more
TICKS, HIGH = 267, leds.LEVEL + 3   # of pwm.s, by its header


def wave(port, pin, clocks=6000):
    """Runs of an output from now on, the first and the last left out: [(level, clocks)]"""
    at = len(port.chip.trace)
    port.sleep(clocks / 50e6)
    line = port.chip.pin_trace(pin)[at:]
    edges = [t for t in range(1, len(line)) if line[t] != line[t - 1]]
    return [(line[a], b - a) for a, b in zip(edges, edges[1:])]


def blinks(port, pin, div):
    """The output is the square wave of pwm.s at this CLKDIV, and nothing else."""
    runs = wave(port, pin)
    return len(runs) >= 7 and set(runs) == {(1, HIGH * div), (0, (TICKS - HIGH) * div)}


def test_four_leds_blink_at_four_speeds():
    port = Mortal()
    ok, data, _ = leds.blink(on(port), FAST)
    assert ok and len(data) == 4
    assert all(blinks(port, pin, div) for pin, div in enumerate(FAST))


def test_the_speeds_on_the_board_can_be_told_apart_by_eye():
    per_second = [50e6 / (TICKS * div) for div in leds.DIVIDERS]
    assert [round(f, 1) for f in per_second] == [6.2, 4.7, 3.7, 2.9] and max(leds.DIVIDERS) <= 0xFFFF


@pytest.mark.parametrize("seed", range(6))
def test_engine_0_blinks_again_from_its_copy_and_nothing_is_loaded(seed):
    """Between the button and the rescue the four engines run on noise: they move all pins and all registers."""
    port = Mortal()
    host = on(port)
    assert leds.blink(host, FAST)[0]
    port.press()
    for eng, e in enumerate(port.chip.engines):
        e.mem.rng = random.Random(10 * seed + eng)
    port.sleep(0.0005)
    assert not blinks(port, 0, FAST[0]), "the blinking goes wrong"
    sent = len(port.written)
    ok, data, verdict = leds.rescue(host)
    assert ok and data[0] <= 1 and verdict.startswith("engine 0 runs from its own copy, and nothing was loaded")
    assert blinks(port, 0, FAST[0]) and port.chip.engines[0].fallback
    assert [e.status() & isa.ST_RUNNING for e in port.chip.engines] == [isa.ST_RUNNING, 0, 0, 0]
    frames = [int.from_bytes(w[i:i + 3], "big") for w in port.written[sent:] for i in range(0, len(w), 3)]
    assert isa.CMD_PROG not in {f >> 21 for f in frames} and port.breaks == 1, "no word is loaded and nothing resets"


def test_rescue_says_when_the_button_was_not_pressed():
    port = Mortal()
    host = on(port)
    leds.blink(host, FAST)
    ok, data, verdict = leds.rescue(host)
    words = len(leds.program(0).words)
    assert not ok and data == bytes([words]) and verdict.endswith("so it is not dead: was btn[0] pressed?")


def test_rescue_says_when_the_chip_was_reset_in_between():
    """A reset stops the engines and clears CLKDIV and FALLBACK. So it does not start engine 0 as if all were well."""
    port = Mortal()
    host = on(port)
    leds.blink(host, FAST)
    port.press()
    port.send_break(0.02)
    port.sleep(0.001)
    ok, _, verdict = leds.rescue(host)
    assert not ok and "the chip was reset" in verdict
    assert not any(e.status() & isa.ST_RUNNING for e in port.chip.engines)


# ---- the command line

@pytest.fixture
def cli(monkeypatch, capsys):
    """cli(port, *args, enter=[...]) -> (exit code, the lines printed). enter: what happens at each Enter."""
    def run(port, *args, enter=()):
        todo = list(enter)

        def pressed(prompt=""):
            print(prompt)
            if not todo:
                raise EOFError
            todo.pop(0)()
            return ""
        monkeypatch.setattr("builtins.input", pressed)
        monkeypatch.setattr(load, "open_serial", lambda name: port)
        monkeypatch.setattr(load, "SerialLink", lambda p: SerialLink(p, sleep=p.sleep))
        rc = leds.main(["--port", "fake", *args])
        assert not todo
        return rc, capsys.readouterr().out.splitlines()
    return run


def test_the_scene_from_end_to_end(cli):
    """Setting the LEDs up, the button while the command waits, and the rescue with one Enter, on one open port."""
    port, seen = Mortal(), []

    def button():
        seen.append([e.status() & isa.ST_RUNNING for e in port.chip.engines])
        port.press()
        port.sleep(0.0002)
    rc, out = cli(port, "scene", enter=[lambda: None, button])
    assert rc == 0 and seen == [[isa.ST_RUNNING] * 4] and port.breaks == 1
    assert out[0] == leds.NEEDS and out[3] == leds.KILL and out[5].startswith("engine 0 runs from its own copy")
    assert [port.chip.engines[0].clkdiv, port.chip.engines[0].fallback] == [30000, True]


def test_blink_and_rescue_as_two_commands(cli):
    port = Mortal()
    assert cli(port, "--yes", "blink")[0] == 0
    port.press()
    rc, out = cli(port, "rescue")
    assert rc == 0 and len(out) == 1 and port.breaks == 1


def test_the_command_without_a_button_or_a_keyboard(cli):
    rc, out = cli(Mortal(), "--yes", "scene", enter=[lambda: None])
    assert rc == 1 and out[-1].startswith("NOT as expected: ")
    rc, out = cli(Mortal(), "scene")
    assert rc == 2 and "--yes" in out[-1]
