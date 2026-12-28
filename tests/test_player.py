"""Checks for mockingbird/player.py: it is the model on every clock. Written
by Claude; see docs/ai-use.md.

Player passes over the clocks in which nothing can happen. The first test
runs random programs on random lines once in Player and once in the plain
model with the same host, and compares every pop, every change of a pad and
the state at the end. The second does the same with the recording of a
sensor.
"""
import random

import pytest

from bench import source
from mockingbird import asm, isa, model
from mockingbird.player import Player, clock, line
from mockingbird.recording import read
from test_recording import FOLDER


def state(chip):
    e = chip.engines[0]
    return [e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.delay, e.cnt, e.stalled, e.rx_ovf, [*e.tx], [*e.rx], chip.pins.out, chip.pins.oe]


def plain(program, lines, clocks, push, **cfg):
    """Every clock executed, with Player's host -> (pops, changes of the pads, state)"""
    chip = model.Chip()
    chip.load(program, **cfg)
    chip.start()
    e, push = chip.engines[0], [*push]
    while push and e.push(push[0]):
        push.pop(0)
    at = {}
    for pin, changes in lines.items():
        for t, level in changes:
            at.setdefault(t, []).append((pin, level))
    pops, pads, free = [], [(0, 0, 0)], 0
    for t in range(clocks):
        for pin, level in at.get(t, ()):
            chip.set_input(pin, level)
        if t >= free and (e.rx or push and len(e.tx) < isa.FIFO_DEPTH):
            if e.rx:
                pops.append((t, e.rx.popleft()))
            else:
                e.push(push.pop(0))
            free = t + model.Host.FRAME
        chip.clock()
        if chip.trace[-1] != pads[-1][1:]:
            pads.append((t + 1, *chip.trace[-1]))
    return pops, pads, state(chip)


def words(rng):
    """64 random instructions, many of them a short jump back or a WAIT, so
    that there are loops and stalls."""
    out = []
    for at in range(isa.DEPTH):
        kind = rng.random()
        if kind < 0.35:
            out.append(isa.JMP << 12 | rng.choice([0, 0, 0, 1, 2]) << 8 | rng.randrange(8) << 5 | max(0, at % 32 - rng.randrange(6)))
        elif kind < 0.5:
            out.append(isa.WAIT << 12 | rng.randrange(3) << 8 | rng.getrandbits(1) << 7 | rng.randrange(16))
        else:
            out.append(rng.getrandbits(16))
    return out


@pytest.mark.parametrize("seed", range(4))
def test_random_programs_on_random_lines(seed):
    """Lines that move every few clocks and lines that rest, a host that has
    more to push than the FIFO holds, dividers from 1 to 50."""
    rng = random.Random(seed)
    clocks, executed = 4000, 0
    for case in range(60):
        program = asm.Program(words(rng), dict(CLKDIV=rng.choice([0, 1, 2, 7, 50]), SHIFT=rng.getrandbits(2), JMPPIN=rng.getrandbits(4),
                                               POLY=rng.getrandbits(16), START=rng.getrandbits(6)))
        lines = {}
        for pin in rng.sample(range(16), rng.randint(0, 6)):
            t, level, pause = 0, rng.getrandbits(1), rng.choice([3, 30, 300, 1500])
            lines[pin] = []
            while t < clocks:
                lines[pin].append((t, level))
                t, level = t + rng.randint(1, pause), 1 - level
        push = [rng.getrandbits(8) for _ in range(rng.randint(0, 24))]
        p = Player(program, push).play(lines, clocks)
        pops, pads, end = plain(program, lines, clocks, push)
        assert p.rx == pops and p.pads == pads and state(p.chip) == end, f"case {case} of seed {seed}"
        executed += len(p.chip.trace)
    assert executed < 60 * clocks * 3 // 4, "Player passed over less than a quarter of the clocks"


def test_a_sensor_on_every_clock():
    """programs/dht22.s and the answer of an AM2302, 6.4 ms: the recording
    from the end of its start pulse on is put behind the program's own."""
    r = read(FOLDER / "am2302_1mhz.sr", "SDA")
    answer = line(r, "SDA", since=clock(r, r.lines["SDA"][1][1]))
    program, push, clocks = asm.assemble(source("dht22")), [0], 320_000
    let_go = Player(program, push).play({8: [(0, 1)]}, 100_000).pads[-1][0]
    lines = {8: [(0, 1), *((let_go + t, level) for t, level in answer)]}
    p = Player(program, push).play(lines, clocks)
    assert (p.rx, p.pads, state(p.chip)) == plain(program, lines, clocks, push)
    assert len(p.bytes) == 5 and len(p.chip.trace) < clocks // 20
