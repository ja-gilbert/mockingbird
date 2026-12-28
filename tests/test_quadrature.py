"""Model tests for programs/quadrature.s, which keeps the position of an
incremental encoder. Written by Claude, like the program; see
docs/ai-use.md.

The encoder is built from its definition (mockingbird/quad.py): two
square waves a quarter of a period apart, with the place known on every
clock, so that the bytes the program pushes can be held to the count of
A's edges at every step. Most runs are at CLKDIV 1, 2 or 4 with an
encoder that many times as fast; every time of the program is a number
of ticks. In those runs the test takes every byte out of the RX FIFO on
the clock it is pushed, which no host can do: they test the count. The
runs with a host are slower. Where sigrok-cli is installed, its
rotary encoder decoder counts the same two lines.

What is not here: an index pulse; a filter; counting the edges of B; and
no encoder has been on the pins. The chip test is
test/test_ir_nec_rx_chip.py.
"""
import itertools
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, isa, quad

SOURCE = source("quadrature")
A, B = 0, 1
SIGROK = shutil.which("sigrok-cli")


def walk(n, seed, turn=0.15):
    """n steps of a quarter, turning round now and then."""
    rng, steps, way = random.Random(seed), [], 1
    for _ in range(n):
        if rng.random() < turn:
            way = -way
        steps.append(way)
    return steps


def counted(a, b, div=1, idle=None, source_text=SOURCE):
    """-> (every byte pushed, the run). The FIFO is emptied on every
    clock."""
    r = Run(source_text, pop=False, idle=idle or {}, CLKDIV=div)
    got = []

    def empty(t, out, oe):
        got.extend(r.e.rx)
        r.e.rx.clear()
        return {}

    r.clock(levels={A: a, B: b}, device=empty)
    got.extend(r.e.rx)
    r.e.rx.clear()
    return got, r


# ---- the helper, by hand

def test_the_encoder_by_hand():
    """Forward from place 0: A rises, B rises, A falls, B falls. The
    position counts the edges of A: 1 at place 1, 2 at place 3."""
    assert [quad.levels(q) for q in range(5)] == [(0, 0), (1, 0), (1, 1), (0, 1), (0, 0)]
    assert [quad.position(q) for q in range(-4, 6)] == [-2, -1, -1, 0, 0, 1, 1, 2, 2, 3]
    a, b, places = quad.lines([1, 1, 1, -1, -1, -1, -1], 2, lead=1, tail=1)
    assert a == [0, 1, 1, 1, 1, 0, 0, 1, 1, 1, 1, 0, 0, 0, 0, 0]
    assert b == [0, 0, 0, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 1, 1, 1]
    assert places == [0, 1, 1, 2, 2, 3, 3, 2, 2, 1, 1, 0, 0, -1, -1, -1]
    assert quad.reports(places) == [1, 2, 1, 0]
    assert quad.reports([0, -1, -2, -3, -4]) == [255, 254]
    assert quad.follow([1, 2, 1, 0, 255, 254]) == (-2, 254) and quad.follow([3, 5], 300, 255) == (306, 5)


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 22
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"JMPPIN": B, "CLKDIV": 25}


def test_forward_and_backward():
    """Twenty quarters forward: ten edges of A, the bytes 1 to 10. Then
    twenty back: 9 down to 0."""
    a, b, places = quad.lines([1] * 20 + [-1] * 20, 40)
    got, _ = counted(a, b)
    assert got == list(range(1, 11)) + list(range(9, -1, -1))


def test_backward_from_the_start_and_round_the_byte():
    """Backward from the start: 255, 254. 600 quarters forward pass 255
    and go on at 0; back again they pass 0 and go on at 255."""
    a, b, places = quad.lines([-1] * 4 + [1] * 600 + [-1] * 600, 20)
    got, _ = counted(a, b)
    assert got[:2] == [255, 254] and got == quad.reports(places)
    assert got[2:302] == [(k - 1) % 256 for k in range(300)]
    assert 255 in got[2:302] and got[258:261] == [255, 0, 1]
    assert quad.follow(got) == (-2, 254)


@pytest.mark.parametrize("seed", range(6))
def test_a_walk_that_turns_round_at_every_place(seed):
    """600 quarters with a turn at about every seventh, 20 ticks a
    quarter: every byte is the count of A's edges, wherever the turn
    falls among the four places of a period."""
    steps = walk(600, seed)
    a, b, places = quad.lines(steps, 20, lead=100 + seed)
    got, _ = counted(a, b)
    assert got == quad.reports(places)
    turns = {places[20 * k + 100 + seed + 19] % 4 for k in range(1, 599) if steps[k] != steps[k - 1]}
    assert turns == {0, 1, 2, 3}


@pytest.mark.parametrize("div", [1, 2, 4])
@pytest.mark.parametrize("quarter, right", [(6, True), (5, False)])
def test_the_fastest_encoder(div, quarter, right):
    """A quarter of a period of 6 ticks is followed, at every place of the
    edges against the tick and with turns: 3 us at CLKDIV 25, 83,000
    periods a second. With 5 ticks a turn is lost."""
    wrong = 0
    for seed in range(12):
        a, b, places = quad.lines(walk(600, seed), quarter * div, lead=100 + seed)
        got, _ = counted(a, b, div)
        wrong += got != quad.reports(places)
    assert (wrong == 0) == right


def test_b_may_change_two_ticks_after_a():
    """B is looked at one tick after the edge of A is seen. An encoder
    whose B follows A after 2 ticks is still counted right, forward and
    backward; with 1 tick it is not."""
    def skewed(gap, div=4):
        a, b, places = quad.lines([1] * 40 + [-1] * 40, 12 * div)
        # B's edges moved to `gap` ticks after the A edge before them
        late = list(b)
        for t in range(1, len(a)):
            if a[t] != a[t - 1]:
                nxt = next((u for u in range(t, len(b)) if b[u] != b[t]), None)
                if nxt is not None:
                    for u in range(t + gap * div, nxt):
                        late[u] = b[nxt]
        got, _ = counted(a, late, div)
        return got == quad.reports(places)

    assert skewed(2) and not skewed(1)


def test_the_position_is_even_while_a_is_low():
    """The program waits for A high and A low in turn, whatever A does
    between its looks, so its bytes are odd and even in turn: odd after a
    rise of A, even after a fall. That is why 255 + 1 can only come at a
    fall and 0 - 1 at a rise, and the program has no words for the other
    two. A walk of 4000 quarters over both ends of the byte, and the same
    with a contact that bounces faster than the program looks."""
    a, b, places = quad.lines([-1] * 700 + walk(2600, 7, turn=0.02) + [1] * 700, 12)
    rough = list(a)
    for t in range(1, len(a)):
        if a[t] != a[t - 1] and t % 5 == 0:
            rough[t + 2:t + 4] = [a[t - 1]] * 2
    for line in (a, rough):
        got, _ = counted(line, b)
        assert len(got) > 1500 and {0, 1, 254, 255} <= set(got)
        assert all(byte % 2 == (k + 1) % 2 for k, byte in enumerate(got))
    assert counted(a, b)[0] == quad.reports(places)


def test_the_fastest_encoder_over_both_ends_of_the_byte():
    """6 ticks a quarter, to and fro over 0 and 255: the two words that
    only run there cost a tick each and still fit."""
    for seed in range(4):
        a, b, places = quad.lines(([-1] * 10 + [1] * 10) * 20 + [-1] * 4 + walk(300, seed), 6, lead=100 + seed)
        assert counted(a, b)[0] == quad.reports(places)


def few_turns(n, seed, most):
    """n steps from place 0 with as many turns as fit, but at most `most`
    in any six quarters. They stay near place 0, where the byte goes round."""
    rng, steps = random.Random(seed), [-1] * (1 + seed % 5)
    for _ in range(n):
        last = steps[-5:]
        turns = sum(x != y for x, y in zip(last, last[1:]))
        steps.append(-steps[-1] if turns < most and rng.random() < 0.6 else steps[-1])
    return steps


def test_at_8_ticks_every_walk_is_followed():
    """8 ticks a quarter, 4 us at CLKDIV 25. Every walk of six quarters,
    begun at each place around 0, and an encoder that rocks over one edge
    or two for 200 quarters: every byte is right."""
    walks = [[-1] * k + list(steps) for k in range(5) for steps in itertools.product((1, -1), repeat=6)]
    walks += [[-1] * k + steps * 100 for k in range(5) for steps in ([1, -1], [-1, 1])]
    for n, steps in enumerate(walks):
        a, b, places = quad.lines(steps, 16, lead=100 + n % 2)
        assert counted(a, b, 2)[0] == quad.reports(places), steps


@pytest.mark.parametrize("most, right", [(2, True), (3, False)])
def test_at_6_ticks_two_turns_in_six_quarters_are_followed(most, right):
    """6 ticks a quarter, 3 us at CLKDIV 25: right with at most two turns in
    any six quarters. With three, some walks lose bytes."""
    wrong = 0
    for seed in range(40):
        a, b, places = quad.lines(few_turns(400, seed, most), 12, lead=100 + seed % 2)
        wrong += counted(a, b, 2)[0] != quad.reports(places)
    assert (wrong == 0) == right


def test_a_contact_that_bounces_on_a():
    """At every edge of A the contact opens and closes five more times, 9
    ticks each way: the count goes up and down with it and ends right.
    With bounces of 2 clocks, shorter than the program can follow, it
    ends right too: it goes by A's level, not by its edges."""
    for bounce in (9, 2):
        a, b, places = quad.lines([1] * 12 + [-1] * 6, 300)
        rough = list(a)
        for t in range(1, len(a)):
            if a[t] != a[t - 1]:
                for k in range(10):
                    rough[t + k * bounce:t + (k + 1) * bounce] = [a[t] if k % 2 == 0 else a[t - 1]] * bounce
        got, _ = counted(rough, b)
        want = quad.reports(places)
        assert got[-1] == want[-1] == 3
        assert quad.follow(got)[0] == 3
        if bounce == 9:
            assert len(got) == 9 * 11 and got[:11] == [1, 0] * 5 + [1]


def test_b_alone_is_not_counted():
    """B changes forty times with A low, and forty times with A high: no
    byte but the one for A's edge, which comes with B low."""
    a = [0] * 2000 + [1] * 2000
    b = ([0] * 50 + [1] * 50) * 40
    got, _ = counted(a, b)
    assert got == [1]


def test_it_starts_counting_once_a_is_low():
    """Started with A high at place 2, an encoder that goes forward: the
    fall of A is where the program begins, and is not counted. From there
    it counts. Started with A low, the first edge counts."""
    a, b, places = quad.lines([1] * 9, 40, start=2)
    got, _ = counted(a, b, idle={A: 1, B: 1})
    assert got == [1, 2, 3, 4]
    assert quad.reports(places) == [1, 2, 3, 4, 5]
    a, b, places = quad.lines([1] * 9, 40, start=4)
    assert counted(a, b)[0] == [1, 2, 3, 4, 5]


def test_with_a_host():
    """A real host, which pops a byte in 196 clocks: a walk at 300 clocks
    a quarter. Every byte arrives; the host's longer count is the
    encoder's."""
    steps = walk(700, 3)
    a, b, places = quad.lines(steps, 300)
    r = Run(SOURCE, pop=True)
    r.clock(levels={A: a, B: b})
    r.clock(2000)
    assert r.rx == quad.reports(places) and not r.e.rx_ovf
    assert quad.follow(r.rx)[0] == quad.position(places[-1])


def test_a_host_that_does_not_pop_still_gets_the_position():
    """Thirty edges of A and a host that does not pop: sixteen bytes are
    in the FIFO, fourteen are dropped and RX_OVF is set. The count has
    gone on: when the host has popped the sixteen, the byte for the next
    edge is the position, 31, not a step from the last byte it has."""
    a, b, places = quad.lines([1] * 60, 300)
    r = Run(SOURCE, pop=False)
    r.clock(levels={A: a, B: b})
    assert r.e.rx_ovf and r.rx == []
    r.host.pop = True
    r.clock(16 * 400, levels={A: [a[-1]], B: [b[-1]]})
    assert r.rx == list(range(1, 17))
    a2, b2, _ = quad.lines([1] * 2, 300, start=places[-1])
    r.clock(levels={A: a2, B: b2})
    r.clock(1000)
    assert r.rx == list(range(1, 17)) + [31]


def test_a_clr_sets_the_position_to_0():
    a, b, places = quad.lines([1] * 20, 300)
    r = Run(SOURCE, pop=True)
    r.clock(levels={A: a, B: b})
    r.clock(1000)
    assert r.rx[-1] == 10
    r.clr()
    a2, b2, _ = quad.lines([1] * 4, 300, start=places[-1])
    r.clock(levels={A: a2, B: b2})
    r.clock(1000)
    assert r.rx[10:] == [1, 2]


def test_it_moves_no_pin_and_reads_two():
    a, b, _ = quad.lines(walk(200, 1), 40)
    got, r = counted(a, b)
    assert r.moved() == ""
    assert r.used() == ["JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 22 words and follows a walk that
    takes every path: pin 3 never moves, so no word past the program's
    last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE))
    r.chip.start()
    a, b, places = quad.lines([-1] * 4 + walk(700, 5), 300)
    r.clock(levels={A: a, B: b})
    r.clock(1000)
    assert r.rx == quad.reports(places)
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok, on the same two lines

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_counts_the_same_lines(tmp_path):
    """A walk of 300 quarters, a clock 1 us in the file. sigrok's rotary
    encoder decoder counts every change of the two lines, four for a
    period: its count is the encoder's place at every step, and half of
    it, rounded as the edges of A fall, is every byte the program
    pushed. It does not print the last change, which has nothing after
    it in the file."""
    steps = walk(300, 2)
    a, b, places = quad.lines(steps, 40)
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 a a $end", "$var wire 1 b b $end", "$upscope $end",
                 "$enddefinitions $end"], (None, None)
    for t, now in enumerate(zip(a, b)):
        if now != was:
            text += [f"#{t}"] + [f"{level}{name}" for level, old, name in zip(now, was, "ab") if level != old]
            was = now
    vcd = tmp_path / "ab.vcd"
    vcd.write_text("\n".join(text + [f"#{len(a)}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "graycode:d0=a:d1=b", "-A", "graycode=count"],
                         capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    counts = [int(line.split(": ", 1)[1]) for line in run.stdout.splitlines()]
    assert counts == [0] + [sum(steps[:k + 1]) for k in range(299)]
    got, _ = counted(a, b)
    assert got == quad.reports(counts + [sum(steps)])
