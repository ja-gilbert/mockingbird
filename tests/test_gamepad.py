"""programs/gamepad.s in the model, with a pad as its device
(mockingbird/gamepad.py). Written by Claude; see docs/ai-use.md."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, gamepad, isa, model

SOURCE = source("gamepad")
DATA, LATCH, CLK = 0, 2, 3
DIV = 150                               # the program's own CLKDIV: a tick of 3 us
SIGROK = shutil.which("sigrok-cli")


def run(state, *readings, pop=True, div=DIV, clocks=None, **pad):
    """The program, a pad whose register loads state(), and a host that
    pushes these readings (bits less one each)."""
    r = Run(SOURCE, pop=pop, CLKDIV=div)
    r.pad = gamepad.Pad(LATCH, CLK, DATA, state if callable(state) else lambda: state, **pad)
    r.send(*readings)
    r.clock(clocks if clocks is not None else sum((n + 1) * 6 * div + ((n + 8) // 8) * 3 * div + 10 * div + 600 for n in readings), device=r.pad)
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 16
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 150}


def test_the_helpers_by_hand():
    assert gamepad.levels(["A", "Start"]) == [0, 1, 1, 0, 1, 1, 1, 1]
    assert gamepad.levels(["B", "R"], gamepad.SNES) == [0, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 1, 1, 1, 1]
    assert gamepad.bits([0b01101111], 8) == [0, 1, 1, 0, 1, 1, 1, 1]
    assert gamepad.bits([0xFF, 0b101], 11) == [1] * 8 + [1, 0, 1]
    assert gamepad.pressed([0b01101111]) == ["A", "Start"]
    assert gamepad.pressed([0x7F, 0xEF], gamepad.SNES) == ["B", "R"]


@pytest.mark.parametrize("held", [[]] + [[name] for name in gamepad.NES] + [gamepad.NES, ["A", "Start", "Left"], ["Up", "Right", "B"]])
def test_an_nes_pad(held):
    """No button, each of the eight alone, all, and two sets: one byte,
    A in its top bit, a 0 for a button that is held."""
    r = run(gamepad.levels(held), 7)
    assert len(r.rx) == 1 and gamepad.pressed(r.rx) == [name for name in gamepad.NES if name in held]
    assert r.pad.loads == 1 and r.pad.shifts == 8


@pytest.mark.parametrize("seed", range(6))
def test_an_snes_pad(seed):
    """Twelve buttons and four bits of 1: two bytes."""
    rng = random.Random(seed)
    held = [name for name in gamepad.SNES if rng.random() < 0.4]
    r = run(gamepad.levels(held, gamepad.SNES), 15)
    assert len(r.rx) == 2 and gamepad.pressed(r.rx, gamepad.SNES) == held and r.rx[1] & 0x0F == 0x0F


@pytest.mark.parametrize("n", [1, 2, 7, 9, 12, 16, 17, 100, 255, 256])
def test_a_chain_of_registers(n):
    """Readings of 1 to 256 bits: a byte for every eight and one for the
    bits left over, in its low bits."""
    rng = random.Random(n)
    state = [rng.randrange(2) for _ in range(n)]
    r = run(state, n - 1)
    assert gamepad.bits(r.rx, n) == state and r.pad.shifts == n


def test_reading_after_reading():
    """The buttons change between the latch pulses: every reading is the
    state at its own pulse."""
    states = [gamepad.levels(held) for held in (["A"], ["A", "Right"], [], ["Select", "Start"], gamepad.NES)]
    seen = []

    def state():
        return states[min(len(seen), len(states) - 1)]

    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    pad = gamepad.Pad(LATCH, CLK, DATA, state)

    def device(t, out, oe):
        levels = pad(t, out, oe)
        if pad.loads > len(seen) + 1:
            seen.append(t)
        return levels

    r.send(7, 7, 7, 7, 7)
    r.clock(5 * 12000, device=device)
    assert [gamepad.bits([byte], 8) for byte in r.rx] == states and pad.loads == 5


# ---- the times on the pads

def test_the_times():
    """At CLKDIV 150, a tick of 3 us: LATCH is high for 12 us; CLK falls
    12 us after LATCH did, is low for 6 us and high for 12, or for 21
    where a byte is pushed; a reading of 16 bits has 16 rising edges."""
    r = run(gamepad.levels([], gamepad.SNES), 15)
    latch, clk = r.out(LATCH), r.out(CLK)
    assert r.pad.latch_high == [4 * DIV]
    fell = latch.index(1) + 4 * DIV
    assert latch[fell - 1:fell + 1] == [1, 0]
    runs = model.runs(clk[fell:])
    assert runs[0] == (1, 4 * DIV)
    assert [n for level, n in runs if not level] == [2 * DIV] * 16
    assert [n for level, n in runs[2:-1] if level] == [4 * DIV] * 7 + [7 * DIV] + [4 * DIV] * 7


@pytest.mark.parametrize("div, tpd, right", [(150, 447, True), (150, 448, False), (10, 27, True), (10, 28, False), (2, 3, True), (2, 4, False)])
def test_how_slow_the_register_may_be(div, tpd, right):
    """The next bit has to be on DATA 3 ticks less 3 clocks after CLK rose
    on the pad: 8.94 us at CLKDIV 150, 540 ns at CLKDIV 10, 60 ns at
    CLKDIV 2. A clock later and every bit is the one before it."""
    rng = random.Random(div)
    state = [rng.randrange(2) for _ in range(24)]
    r = run(state, 23, div=div, tpd=tpd, clocks=24 * 6 * div + 40 * div + 2000 + 3 * tpd)
    assert (gamepad.bits(r.rx, 24) == state) == right


# ---- what goes wrong

def test_a_host_that_does_not_pop():
    """A reading of 256 bits and no pop: with 16 bytes in the FIFO the
    program waits at the PUSH of the 17th with CLK high and LATCH low, and
    the register keeps its place. When the host pops, the rest comes,
    whole."""
    rng = random.Random(1)
    state = [rng.randrange(2) for _ in range(256)]
    r = run(state, 255, pop=False)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and r.out(CLK)[-1] == 1 and r.out(LATCH)[-1] == 0 and r.pad.shifts == 136
    r.host.pop = True
    r.clock(130 * 6 * DIV + 16 * 400, device=r.pad)
    assert gamepad.bits(r.rx, 256) == state and r.pad.loads == 1


def test_readings_that_end_at_a_full_fifo():
    """Twenty readings of eight bits and no pop: the 17th waits at its
    PUSH, the one that ends a reading, with nothing lost and no overflow.
    When the host pops, all twenty are there."""
    presses = [[(k >> bit) & 1 for bit in range(8)] for k in range(40, 60)]
    r = Run(SOURCE, pop=False, CLKDIV=DIV)
    r.pad = gamepad.Pad(LATCH, CLK, DATA, lambda: presses[r.pad.loads - 1])
    r.send(*[7] * 20)
    r.clock(20 * 70 * DIV, device=r.pad)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and r.pad.loads == 17 and r.out(LATCH)[-1] == 0
    r.host.pop = True
    r.clock(4 * 70 * DIV + 20 * 400, device=r.pad)
    assert len(r.rx) == 20 and not r.e.rx_ovf and r.pad.loads == 20
    assert [gamepad.bits([byte], 8) for byte in r.rx] == presses


def test_a_clr_in_the_middle_of_a_reading():
    """CLR after some bits: LATCH is low and CLK high two ticks later, and
    the next reading is whole."""
    state = gamepad.levels(["B", "Down"])
    r = run(state, 7, clocks=4000)
    assert 0 < r.pad.shifts < 8
    r.clr()
    r.clock(3 * DIV, device=r.pad)
    assert r.out(LATCH)[-1] == 0 and r.out(CLK)[-1] == 1
    r.send(7)
    r.clock(12000, device=r.pad)
    assert gamepad.pressed([byte for byte in r.rx if byte is not None][-1:]) == ["B", "Down"]


def test_a_clr_while_latch_is_high():
    """CLR at a clock where LATCH is high: the pad would stay high and the
    register would follow its inputs and never shift. The program's first
    word puts it low, and the next reading is whole."""
    state = gamepad.levels(["Select", "Up"])
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    pad = gamepad.Pad(LATCH, CLK, DATA, lambda: state)
    r.send(7)
    while not r.out(LATCH) or not r.out(LATCH)[-1]:
        r.clock(1, device=pad)
    r.clock(DIV, device=pad)
    assert r.out(LATCH)[-1] == 1 and not r.host.tx
    r.clr()
    r.clock(2 * DIV, device=pad)
    assert r.out(LATCH)[-1] == 0
    r.send(7)
    r.clock(12000, device=pad)
    assert gamepad.pressed([byte for byte in r.rx if byte is not None][-1:]) == ["Select", "Up"]


def test_it_moves_two_pins_and_reads_one():
    r = run(gamepad.levels(["A"]), 7, 15)
    assert r.moved(but=[LATCH, CLK]) == ""
    assert r.used() == ["IN"]
    assert {(arg >> 3) & 0x0F for _, name, arg in r.seen if name == "IN"} == {DATA}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 16 words and reads pads of 8, 16 and
    11 bits: pin 6 never moves, so no word past the program's last was
    executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    state = gamepad.levels(["Y", "L"], gamepad.SNES)
    pad = gamepad.Pad(LATCH, CLK, DATA, lambda: state)
    r.send(7, 15, 10)
    r.clock(60000, device=pad)
    assert gamepad.bits(r.rx[:1], 8) == state[:8] and gamepad.bits(r.rx[1:3], 16) == state and gamepad.bits(r.rx[3:], 11) == state[:11]
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_names_the_buttons(tmp_path):
    """Three readings of an NES pad, 20 ns a clock. sigrok's spi decoder,
    set as its nes_gamepad decoder asks, reads CLK and DATA, and that
    decoder names the buttons of each reading."""
    helds = [["A", "Start"], [], ["Left", "B", "Up"]]
    seen = []
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    pad = gamepad.Pad(LATCH, CLK, DATA, lambda: gamepad.levels(helds[min(pad.loads - 1, 2)]))
    data = []

    def device(t, out, oe):
        levels = pad(t, out, oe)
        data.append(levels[DATA])
        return levels

    r.send(7, 7, 7)
    r.clock(3 * 12000, device=device)
    assert [gamepad.pressed([byte]) for byte in r.rx] == [[name for name in gamepad.NES if name in held] for held in helds]
    lines = {"clk": r.out(CLK)[-len(data):], "data": [1] + data[:-1]}
    ids = dict(zip(lines, "!#"))
    text, was = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {ids[name]} {name} $end" for name in lines] + ["$upscope $end", "$enddefinitions $end"], {}
    for t in range(len(data)):
        now = {name: line[t] for name, line in lines.items()}
        if now != was:
            text += [f"#{t * 20}"] + [f"{level}{ids[name]}" for name, level in now.items() if was.get(name) != level]
            was = now
    vcd = tmp_path / "pad.vcd"
    vcd.write_text("\n".join(text + [f"#{len(data) * 20}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "spi:clk=clk:miso=data:cpol=1:cpha=0,nes_gamepad", "-A", "nes_gamepad"],
                         capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    said = [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
    assert said == ["A + Start", "No button is pressed", "B + North + West"], said
