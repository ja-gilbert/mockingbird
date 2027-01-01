"""WAIT with a limit, in the model and the assembler: docs/isa-v1.md, "WAIT
with a limit". Written by Claude; see docs/ai-use.md.

What is expected here is written out from the text of that section: with
X = n when the instruction is reached and the input there at its look
number t (the first look is 0), it stalls min(n, t) ticks, X is n less
that afterwards, and it completes on the tick after its last stall. No test
here asks the model what the answer is. The RTL is held to the same by
test/test_engine.py, test/test_wait_limit_chip.py and the two random tests.
"""
import random

import pytest

from mockingbird import asm, isa, model
from mockingbird.player import Player
from test_player import plain, state

LIMIT = isa.WAIT_LIMIT
NOP = asm.assemble("NOP").words[0]
NEVER = None


def wait(idx, pol, limit=True, delay=0, junk=0):
    """A WAIT word. junk goes to bits 5:4."""
    return isa.encode(isa.WAIT, delay, pol << 7 | (LIMIT if limit else 0) | junk << 4 | idx)


def engine(words, x=0, **cfg):
    """A running engine with these words from word 0 on and X = x."""
    e = model.Engine(model.Pins())
    e.mem[:len(words)] = words
    for name, v in cfg.items():
        e.host_cfg(isa.CFG[name], v)
    e.clr()
    e.run, e.x = True, x
    return e


def ticks_until_done(e, level, idx=4, most=600):
    """Clock the engine with input idx at level(look) until PC leaves word 0.
    -> the ticks it stalled. STALLED has to be 1 after every one of them."""
    for look in range(most):
        e.clock(level(look) << idx)
        if e.pc != 0:
            assert not e.stalled, f"look {look}: STALLED is 1 after the wait is over"
            return look
        assert e.stalled, f"look {look}: PC is at the WAIT and STALLED is 0"
    return NEVER


def want(n, t):
    """From the section: the ticks it stalls and X afterwards, with X = n at
    first and the input there at look t, or never."""
    stalls = n if t is NEVER else min(n, t)
    return stalls, n - stalls


# ---- the assembler

def test_the_bit():
    assert isa.WAIT_LIMIT == 0x40


@pytest.mark.parametrize("text, arg", [
    ("WAIT PIN 9, 1, LIMIT", 0x80 | 0x40 | 9), ("WAIT PIN 9, 0, LIMIT", 0x40 | 9), ("WAIT PIN 0, 1, limit", 0x80 | 0x40),
    ("WAIT PIN 15, 0, Limit", 0x40 | 15), ("WAIT PIN 9, 1", 0x80 | 9), ("WAIT PIN 9, 0", 9)])
def test_the_assembler_sets_bit_6_for_the_third_word_and_only_then(text, arg):
    assert asm.assemble(text).words == [isa.encode(isa.WAIT, 0, arg)]


def test_the_assembler_with_a_pin_name_and_a_delay():
    prog = asm.assemble(".pin ECHO 6\nSET X, 100\nWAIT PIN ECHO, 1, LIMIT [3]")
    assert prog.words[1] == isa.encode(isa.WAIT, 3, 0x80 | 0x40 | 6)


@pytest.mark.parametrize("text", ["WAIT PIN 9, 1, 5", "WAIT PIN 9, 1, X", "WAIT PIN 9, 1, LIMIT, LIMIT", "WAIT PIN 9, LIMIT",
                                  "WAIT PIN 9, 2, LIMIT", "WAIT DIR 9, 1, LIMIT", "WAIT PIN 9, 1,", "WAIT LIMIT"])
def test_the_assembler_refuses(text):
    with pytest.raises(asm.AsmError):
        asm.assemble(text)


# ---- one WAIT with LIMIT

@pytest.mark.parametrize("pol", [0, 1])
def test_every_limit_with_every_arrival(pol):
    """X from 0 to 12 and 255, the input there at every look up to two past
    the limit, and never."""
    for n in [*range(13), 255]:
        for t in [*range(n + 3), NEVER]:
            e = engine([wait(4, pol), NOP], x=n)
            stalled = ticks_until_done(e, lambda look: pol if t is not NEVER and look >= t else 1 - pol)
            assert (stalled, e.x) == want(n, t), f"X = {n}, the input at look {t}: stalled {stalled} ticks, X is {e.x}"
            assert e.pc == 1


def test_it_looks_at_most_n_plus_1_times():
    """The input is there only at look n + 1, one after the last: the wait
    is over before it."""
    for n in (0, 1, 7):
        e = engine([wait(4, 1), NOP], x=n)
        assert ticks_until_done(e, lambda look: int(look == n + 1)) == n and e.x == 0


def test_x_0_never_stalls():
    e = engine([wait(4, 1), wait(5, 0), NOP])
    e.clock(1 << 5)                         # both inputs wrong
    assert (e.pc, e.stalled, e.x) == (1, False, 0)
    e.clock(1 << 5)
    assert (e.pc, e.stalled, e.x) == (2, False, 0)


def test_the_input_at_the_first_look_leaves_x_alone():
    for n in (0, 1, 200, 255):
        e = engine([wait(4, 1), NOP], x=n)
        e.clock(1 << 4)
        assert (e.pc, e.x, e.stalled) == (1, n, False)


def test_the_input_at_the_last_look_and_a_limit_that_ran_out_both_leave_0():
    """X alone does not tell them apart; JMP PIN does."""
    src = """
        .cfg JMPPIN 4
        SET X, 5
        WAIT PIN 4, 1, LIMIT
        JMP PIN, came
        SETP PIN 8, 1           ; the limit ran out
        came: SETP PIN 9, 1
        done: JMP done
    """
    prog = asm.assemble(src)
    for comes, pin8 in ((True, 0), (False, 1)):
        c = model.Chip()
        c.load(prog)
        c.start()
        for clock in range(20):
            c.set_input(4, int(comes and clock >= 4))     # two clocks of synchronizer: seen at the last look, look 5
            c.clock()
        e = c.engines[0]
        assert e.x == 0 and c.pins.out >> 8 & 3 == 2 | pin8, f"the input {'comes' if comes else 'never comes'}"


@pytest.mark.parametrize("idx", range(16))
def test_every_input_and_both_levels(idx):
    for pol in (0, 1):
        e = engine([wait(idx, pol), NOP], x=9)
        others = 0xFFFF & ~(1 << idx) if pol else 0       # every other input has the level it waits for
        for look in range(4):
            e.clock(others | (1 - pol) << idx)
            assert e.pc == 0 and e.x == 8 - look
        e.clock(others ^ 0xFFFF & ~(1 << idx) | pol << idx)     # now this one has it, and no other
        assert e.pc == 1 and e.x == 5


def test_bits_5_and_4_are_ignored():
    for junk in range(4):
        for limit in (True, False):
            e = engine([wait(4, 1, limit, junk=junk), NOP], x=3)
            stalled = ticks_until_done(e, lambda look: 0, most=10)
            assert (stalled, e.x) == ((3, 0) if limit else (NEVER, 3)), f"bits 5:4 = {junk}, LIMIT {limit}"


def test_a_wait_without_limit_never_writes_x():
    e = engine([wait(4, 1, limit=False, junk=3), NOP], x=77)
    for _ in range(300):
        e.clock(0)
    assert (e.pc, e.x, e.stalled) == (0, 77, True)
    e.clock(1 << 4)
    assert (e.pc, e.x, e.stalled) == (1, 77, False)


def test_only_x_changes_while_it_stalls():
    e = engine([wait(4, 1), NOP], x=50, POLY=0x8408)
    e.y, e.isr, e.osr, e.crc = 0x5A, 0xC3, 0x3C, 0x1234ABCD
    e.tx.extend([1, 2, 3])
    e.rx.extend([4, 5])
    before = (e.y, e.isr, e.osr, e.crc, [*e.tx], [*e.rx], e.rx_ovf, e.pins.out, e.pins.oe, e.delay)
    for look in range(50):
        e.clock(0)
        assert (e.pc, e.x) == (0, 49 - look)
        assert (e.y, e.isr, e.osr, e.crc, [*e.tx], [*e.rx], e.rx_ovf, e.pins.out, e.pins.oe, e.delay) == before
    e.clock(0)
    assert (e.pc, e.x) == (1, 0)
    assert (e.y, e.isr, e.osr, e.crc, [*e.tx], [*e.rx], e.rx_ovf, e.pins.out, e.pins.oe, e.delay) == before


# ---- ticks, delays, the last word

@pytest.mark.parametrize("div", [0, 1, 2, 5, 50])
def test_it_counts_ticks_not_clocks(div):
    e = engine([wait(4, 1), NOP], x=3, CLKDIV=div)
    clocks = 0
    while e.pc == 0 and clocks < 1000:
        e.clock(0)
        clocks += 1
    assert clocks == 4 * max(div, 1) and e.x == 0, "three ticks stalled and the tick it completes on"


@pytest.mark.parametrize("comes", [True, False])
def test_the_delay_is_paid_after_it_whichever_way_it_ended(comes):
    e = engine([wait(4, 1, delay=3), isa.encode(isa.SETP, 0, 0x40 | 8), NOP], x=2)
    pcs = []
    for look in range(8):
        e.clock((1 << 4) if comes and look >= 1 else 0)
        pcs.append((e.pc, e.pins.out >> 8 & 1))
    stalls = 1 if comes else 2
    assert pcs[:stalls + 5] == [(0, 0)] * stalls + [(1, 0)] * 4 + [(2, 1)], pcs
    assert e.x == 2 - stalls


def test_no_count_in_the_delay_of_the_instruction_before():
    e = engine([isa.encode(isa.SET, 4, 6), wait(4, 1), NOP])       # SET X, 6 [4]
    for _ in range(5):
        e.clock(0)
        assert (e.pc, e.x) == (1, 6)
    e.clock(0)
    assert (e.pc, e.x) == (1, 5)


@pytest.mark.parametrize("comes", [True, False])
def test_at_the_last_word_it_goes_on_to_word_0(comes):
    e = engine([NOP] * 41, START=isa.start_value(40, 40))
    e.mem[40] = wait(4, 1)
    e.clr()
    e.x = 2
    for look in range(2):
        e.clock(0)
        assert e.pc == 40 and e.stalled
    e.clock((1 << 4) if comes else 0)
    assert (e.pc, e.x, e.stalled) == (0, 0, False)


# ---- RUN, CLR, the copy of engine 0

def test_a_stopped_engine_holds_x_and_counts_on_afterwards():
    e = engine([wait(4, 1), NOP], x=10)
    for _ in range(4):
        e.clock(0)
    e.host_cfg(isa.CFG["CTRL"], 0)
    for _ in range(100):
        e.clock(0)
    assert (e.pc, e.x) == (0, 6)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    for look in range(6):
        e.clock(0)
        assert (e.pc, e.x) == (0, 5 - look)
    e.clock(0)
    assert (e.pc, e.x) == (1, 0)


def test_clr_in_the_middle_sets_x_to_0():
    e = engine([NOP] * 8, START=5)
    e.mem[5] = wait(4, 1)
    e.clr()
    e.x = 10
    for _ in range(4):
        e.clock(0)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    assert (e.pc, e.x, e.stalled) == (5, 0, False)
    e.clock(0)                              # X = 0: the wait is over at once
    assert (e.pc, e.x, e.stalled) == (6, 0, False)


def test_engine_0_from_its_copy_does_the_same():
    prog = asm.assemble("SET X, 9\nWAIT PIN 4, 1, LIMIT\nMOV ISR, X\nPUSH\ndone: JMP done")
    got = []
    for fallback in (0, 1):
        c = model.Chip(nengines=4)
        c.load(prog)
        c.engines[0].host_cfg2(isa.FALLBACK_REG, fallback)
        assert c.engines[0].fallback == bool(fallback)
        c.start()
        for clock in range(16):
            c.set_input(4, int(clock >= 3))
            c.clock()
        got.append((c.trace, [*c.engines[0].rx]))
    assert got[0] == got[1] and got[0][1] == [9 - 4]      # seen at the fifth look: four ticks stalled


# ---- what it is for

def test_how_long_an_input_took():
    """X afterwards is the ticks that were left: the same instruction
    measures."""
    prog = asm.assemble("MOV X, ~NULL\nWAIT PIN 4, 1, LIMIT\nMOV ISR, X\nPUSH\ndone: JMP done")
    for took in (0, 1, 2, 100, 254, 255, 256, 400):
        c = model.Chip()
        c.load(prog)
        c.start()
        c.pins.s1 = c.pins.s2 = 0
        for clock in range(420):
            c.set_input(4, int(clock >= took))
            c.clock()
        # the WAIT's first look is the second clock, and the input is two clocks late
        looks_before = max(0, took + 2 - 1)
        assert [*c.engines[0].rx] == [255 - min(255, looks_before)], f"the input after {took} clocks"


LONG = """
    .cfg JMPPIN 4
    SET Y, {rounds}
again:
    MOV X, ~NULL
    WAIT PIN 4, 1, LIMIT
    JMP PIN, came
    JMP Y--, again
    SETP PIN 8, 1               ; never came
came:
    SETP PIN 9, 1
done: JMP done
"""


def test_a_longer_limit_is_a_loop_around_it():
    """Y counts rounds of a WAIT with X = 255. A round without the input is
    259 ticks: MOV, 255 stalled, the tick the WAIT completes on, two JMPs."""
    rounds = 3
    prog = asm.assemble(LONG.format(rounds=rounds - 1))
    c = model.Chip()
    c.load(prog)
    c.start()
    gave_up = None
    for clock in range(1, 1200):
        c.clock()
        if c.pins.out >> 8 & 1:
            gave_up = clock
            break
    assert gave_up == 1 + rounds * 259 + 1, "SET, three rounds, SETP"
    for comes in (0, 300, 700):
        c = model.Chip()
        c.load(prog)
        c.start()
        for clock in range(1200):
            c.set_input(4, int(clock >= comes))
            c.clock()
            if c.pins.out >> 9 & 1:
                break
        assert c.pins.out >> 8 & 3 == 2 and clock <= comes + 6, f"the input at clock {comes}: out {c.pins.out:#06x} at clock {clock}"


# ---- the other two stalls, and the player

@pytest.mark.parametrize("op", [isa.PULL, isa.PUSH])
def test_a_pull_or_push_that_stalls_with_bit_6_set_does_not_count(op):
    """Bits 6:0 of PUSH and PULL are ignored (docs/isa-v0.md)."""
    e = engine([isa.encode(op, 0, 0x80 | LIMIT | 9), NOP], x=33)
    e.rx.extend(range(isa.FIFO_DEPTH))
    for _ in range(40):
        e.clock(0)
    assert (e.pc, e.x, e.stalled) == (0, 33, True)


def words(rng):
    """Random words, a third of them a WAIT with LIMIT after something that
    loads X, and jumps back so that the waits come again."""
    out = []
    for at in range(isa.DEPTH):
        kind = rng.random()
        if kind < 0.2:
            out.append(isa.JMP << 12 | rng.choice([0, 0, 1]) << 8 | rng.randrange(8) << 5 | max(0, at % 32 - rng.randrange(6)))
        elif kind < 0.4:
            out.append(isa.encode(isa.SET, rng.choice([0, 0, 2]), rng.choice([0, 1, 2, 5, 40, 127])))
        elif kind < 0.75:
            out.append(wait(rng.randrange(16), rng.getrandbits(1), rng.random() < 0.8, rng.randrange(3), rng.getrandbits(2)))
        else:
            out.append(rng.getrandbits(16))
    return out


@pytest.mark.parametrize("seed", range(4))
def test_the_player_passes_over_no_tick_of_a_wait_that_counts(seed):
    """mockingbird/player.py skips the clocks in which nothing can happen. A
    WAIT with LIMIT that stalls is not such a time."""
    rng = random.Random(1000 + seed)
    clocks, limited = 3000, 0
    for case in range(40):
        program = asm.Program(words(rng), dict(CLKDIV=rng.choice([0, 1, 2, 7, 50]), JMPPIN=rng.getrandbits(4), START=rng.getrandbits(6)))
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
        assert p.rx == pops and p.pads == pads and state(p.chip) == end, f"case {case} of seed {1000 + seed}"
        e = p.chip.engines[0]
        limited += isa.decode(e.mem[e.pc])[0] == isa.WAIT and bool(e.mem[e.pc] & LIMIT)
    assert limited, "no case ended at a WAIT with LIMIT"
