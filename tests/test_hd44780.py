"""programs/hd44780.s in the model, with a character display as its
device: an HD44780 on its 4-bit interface that checks the bus times and
the waits of its data sheet (mockingbird/lcd.py). Written by Claude; see
docs/ai-use.md."""
import random

import pytest

from bench import Run, source
from mockingbird import asm, isa, lcd, model

SOURCE = source("hd44780")
D4, RS, E = 0, 4, 5
DIV = 60                                # the program's own CLKDIV: a tick of 1.2 us
WRITE, LONG = 57, 4098                  # ticks from write to write, and a long wait


def clocks(data, div=DIV):
    """Enough clocks for these bytes."""
    return sum(WRITE + (byte >> 5) * LONG for byte in data) * div + 196 * len(data) + 2000


def run(data, div=DIV, **display):
    r = Run(SOURCE, CLKDIV=div)
    r.lcd = lcd.Display(D4, RS, E, **display)
    r.send(*data)
    r.clock(clocks(data, div), device=r.lcd)
    return r


QUICK = dict(div=6, quick=10)           # a tenth of every time: for tests of what is written


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 11
    assert prog.cfg == {"SHIFT": 3, "CLKDIV": 60}


def test_the_helpers_by_hand():
    """The four bits in the low half, RS in bit 4, the long waits above;
    an instruction is its high half and then its low half; a clear and a
    home get a long wait; the start is the data sheet's 3, 3, 3, 2 and
    then five instructions."""
    assert lcd.write(0xA, rs=1, waits=2) == 0x5A
    assert lcd.instruction(0x28) == [0x02, 0x08]
    assert lcd.instruction(lcd.CLEAR) == [0x00, 0x21] and lcd.instruction(lcd.HOME) == [0x00, 0x22]
    assert lcd.text("A") == [0x14, 0x11] and lcd.text([0x41]) == lcd.text("A")
    assert lcd.start() == [0x23, 0x23, 0x03, 0x02, 0x02, 0x08, 0x00, 0x08, 0x00, 0x21, 0x00, 0x06, 0x00, 0x0C]
    assert lcd.start(lines=1)[4:6] == [0x02, 0x00]
    assert lcd.goto(0, 0) == [0x08, 0x00] and lcd.goto(1, 5) == [0x0C, 0x05]
    assert lcd.goto(2, 1, columns=20) == lcd.instruction(0x80 | 0x15) and lcd.goto(3, 0, columns=20) == lcd.instruction(0x80 | 0x54)
    assert lcd.glyph(1, [0, 1, 2, 3, 4, 5, 6, 7])[:2] == [0x04, 0x08]


def test_the_display_by_hand():
    """The simulated display alone, fed at its pins without the program:
    it is off and in 8-bit mode after power, takes a byte as two halves
    once it is told to, and notes each broken rule."""
    def feed(d, writes, gap=2000, high=25, setup=5):
        t = getattr(d, "t", 0)
        for four, rs in writes:
            word = four << D4 | rs << RS
            for k in range(setup):
                d(t + k, word, 0)
            for k in range(high):
                d(t + setup + k, word | 1 << E, 0)
            for k in range(gap):
                d(t + setup + high + k, word, 0)
            t += setup + high + gap
        d.t = t
        return d

    up = [(3, 0), (3, 0), (3, 0), (2, 0), (2, 0), (8, 0), (0, 0), (0xC, 0)]
    d = feed(lcd.Display(), up[:2], gap=210000)
    assert d.lines() == ["", ""] and d.eight
    feed(d, up[2:] + [(4, 1), (8, 1), (6, 1), (9, 1)])
    assert d.faults == [] and not d.eight and d.two_lines
    assert d.lines() == ["Hi" + " " * 14, " " * 16]
    assert d.bytes[-3:] == [(0, 0x0C), (1, 0x48), (1, 0x69)]
    for broken, said in ((dict(gap=1800), "before the display was done"), (dict(high=22), "E was high for less than 450 ns"),
                         (dict(setup=2), "RS was there less than 60 ns"), (dict(gap=10, high=25), "E rose again within 1000 ns")):
        d = feed(feed(lcd.Display(), up[:2], gap=210000), up[2:])
        feed(d, [(4, 1), (8, 1), (4, 0)], **broken)
        assert any(said in text for _, text in d.faults), (broken, d.faults)
    d = feed(lcd.Display(), up[:2], gap=5000)
    assert "before the display was done" in d.faults[0][1]             # the first write of a start wants 4.1 ms
    d = feed(feed(lcd.Display(), up[:2], gap=210000), up[2:] + [(4, 1), (2, 0), (0, 0)])
    assert d.mixed == 1 and d.bytes[-1] == (0, 0x42)
    d = feed(feed(lcd.Display(), up[:2], gap=210000), up[2:])
    feed(d, [(0, 0), (1, 0)], gap=80000)
    feed(d, [(4, 1), (1, 1), (0, 0), (2, 0), (4, 1), (2, 1)], gap=77000)
    assert d.faults == [] and d.lines()[0].startswith("B ")
    feed(d, [(0, 0), (1, 0), (4, 1), (1, 1)], gap=70000)
    assert len(d.faults) == 1                           # a clear wants 1.52 ms


def test_two_lines_of_text():
    """The start and two lines on a 16 x 2 display: the glass shows them
    and the display found no fault with any write."""
    data = lcd.start() + lcd.text("Hello, world") + lcd.goto(1, 3) + lcd.text("mockingbird")
    r = run(data)
    assert r.lcd.faults == []
    assert r.lcd.lines() == ["Hello, world    ", "   mockingbird  "]
    assert len(r.lcd.writes) == len(data) and not r.lcd.eight and r.lcd.two_lines


@pytest.mark.parametrize("seed", range(3))
def test_random_text_at_random_places(seed):
    """Forty pieces of text at random places of a 20 x 4 display, with a
    clear and a home among them: the glass holds what a list of four
    strings holds after the same steps."""
    rng = random.Random(seed)
    glass = [[" "] * 20 for _ in range(4)]
    data = lcd.start()
    for _ in range(40):
        kind = rng.randrange(12)
        if kind == 0:
            glass = [[" "] * 20 for _ in range(4)]
            data += lcd.instruction(lcd.CLEAR)
        row, column = rng.randrange(4), rng.randrange(20)
        if kind == 1:
            row, column = 0, 0
            data += lcd.instruction(lcd.HOME)
        else:
            data += lcd.goto(row, column, columns=20)
        piece = "".join(chr(rng.randrange(0x20, 0x7F)) for _ in range(rng.randrange(1, 20 - column + 1)))
        glass[row][column:column + len(piece)] = piece
        data += lcd.text(piece)
    r = run(data, columns=20, rows=4, **QUICK)
    assert r.lcd.faults == []
    assert r.lcd.lines() == ["".join(row) for row in glass]


def test_every_character_code_and_a_glyph():
    """All 256 codes as characters, 16 a row over and over, arrive at
    the display as written; and eight rows of dots for character 3 land
    in the display's own memory."""
    data = lcd.start()
    for first in range(0, 256, 16):
        data += lcd.goto(first // 16 % 2, 0) + lcd.text(list(range(first, first + 16)))
    data += lcd.glyph(3, [0x04, 0x0E, 0x1F, 0x04, 0x04, 0x04, 0x04, 0x00]) + lcd.goto(0, 0) + lcd.text([3])
    r = run(data, **QUICK)
    assert r.lcd.faults == []
    assert [byte for rs, byte in r.lcd.bytes if rs][:256] == list(range(256))
    assert r.lcd.cgram[24:32] == [0x04, 0x0E, 0x1F, 0x04, 0x04, 0x04, 0x04, 0x00]
    assert r.lcd.lines()[0].startswith("{3}")


def test_the_times_on_the_pins():
    """With CLKDIV 60: RS and the data change 1.2 us before E rises, E is
    high for 1.2 us, and the lines then hold for 66 us, until the next
    write, 68.4 us after this one. E is low while the program waits for
    a byte."""
    data = lcd.text("timing")
    r = Run(SOURCE)
    r.clock(500).send(*data).clock(clocks(data))
    e = r.out(E)
    lines = [out & 31 for out, _ in r.chip.trace]
    rises = [t for t in range(1, len(e)) if e[t] and not e[t - 1]]
    falls = [t for t in range(1, len(e)) if not e[t] and e[t - 1]]
    assert len(rises) == len(data) and e[0] == 0 and e[-1] == 0
    assert {b - a for a, b in zip(rises, falls)} == {DIV}
    assert {b - a for a, b in zip(rises, rises[1:])} == {WRITE * DIV}
    changes = [t for t in range(1, len(e)) if lines[t] != lines[t - 1]]
    for t in changes:
        after = min(rise for rise in rises if rise > t)
        assert after - t == DIV, (t, after)
    assert [lines[t] for t in falls] == [byte & 31 for byte in data]
    assert round(WRITE * DIV / 50, 1) == 68.4 and DIV / 50 == 1.2


@pytest.mark.parametrize("waits", range(8))
def test_the_long_waits(waits):
    """A byte with n in its top three bits: the next write begins 57
    ticks and n times 4098 later, 4.92 ms each with CLKDIV 60."""
    r = Run(SOURCE)
    r.send(lcd.write(5, waits=waits), lcd.write(9)).clock((WRITE + waits * LONG) * DIV + 2000)
    rises = [t for t, (a, b) in enumerate(zip(r.out(E), r.out(E)[1:])) if b and not a]
    assert len(rises) == 2 and rises[1] - rises[0] == (WRITE + waits * LONG) * DIV
    assert round(LONG * DIV / 50000, 2) == 4.92


def test_a_clear_without_its_long_wait():
    """The display's side of the waits: the same bytes with the long
    wait after a clear taken out bring a fault, the next write coming
    1.4 ms early, and the text after it is lost."""
    good = lcd.start() + lcd.text("one") + lcd.instruction(lcd.CLEAR) + lcd.text("two")
    r = run(good)
    assert r.lcd.faults == [] and r.lcd.lines()[0].startswith("two ")
    bad = lcd.start() + lcd.text("one") + [0x00, 0x01] + lcd.text("two")
    r = run(bad)
    assert r.lcd.faults and "before the display was done" in r.lcd.faults[0][1]
    assert not r.lcd.lines()[0].startswith("two ")


def test_the_start_without_its_long_waits():
    """The first write of the start wants 4.1 ms and the second 100 us:
    with the 68 us of a plain write after them the display notes two
    faults."""
    r = run([byte & 0x1F for byte in lcd.start()[:4]] + lcd.start()[4:])
    assert len(r.lcd.faults) >= 2


@pytest.mark.parametrize("fosc, div, well", [(270e3, 33, True), (270e3, 32, False), (190e3, 47, True), (190e3, 46, False),
                                             (350e3, 26, True), (350e3, 25, False)])
def test_the_fastest_clock_for_a_display(fosc, div, well):
    """How low CLKDIV can go: a write has to take the display's 37 us,
    which is 52.6 us with the slowest oscillator of the data sheet and
    28.6 us with the fastest. CLKDIV 33, 47 and 26 do, one less does
    not. The first write of the start is given two long waits, since
    they are shorter too."""
    up = lcd.start()
    data = [up[0] | 0x40] + up[1:] + lcd.text("fast") + lcd.instruction(lcd.CLEAR) + lcd.text("ok")
    r = run(data, div=div, fosc=fosc)
    assert (r.lcd.faults == []) is well, r.lcd.faults[:3]
    if well:
        assert r.lcd.lines()[0].startswith("ok ")


def test_e_is_too_short_below_clkdiv_23():
    """E is high for one tick: 460 ns with CLKDIV 23, and 440 ns with
    22, which the display refuses whatever its oscillator."""
    fast = dict(fosc=2e6)
    up = lcd.start()
    up = [up[0] | 0x60] + up[1:]
    assert run(up + lcd.text("x"), div=23, **fast).lcd.faults == []
    faults = run(up + lcd.text("x"), div=22, **fast).lcd.faults
    assert faults and all("E was high for less than 450 ns" in text for _, text in faults)


def test_more_bytes_than_the_fifo_holds():
    """Eighty characters after the start, 174 bytes, pushed as fast as
    the port takes them: the program takes a byte every 68 us, none is
    lost and the four rows of a 20 x 4 display are full."""
    rows = ["%-20s" % text for text in ("The quick brown fox", "jumps over the lazy", "dog, twice a day at", "noon. 0123456789 +-*")]
    data = lcd.start()
    for row, chars in enumerate(rows):
        data += lcd.goto(row, 0, columns=20) + lcd.text(chars)
    r = run(data, columns=20, rows=4, **QUICK)
    assert r.lcd.faults == [] and r.lcd.lines() == rows


def test_a_clr_in_the_middle_of_a_write_and_a_new_start():
    """A CLR while E is high, in the first half of a character: E falls
    a tick later, so the display has taken half a byte. The start that
    follows brings it back in step, as the data sheet says it does from
    any state, and the text after it is whole."""
    r = Run(SOURCE)
    r.lcd = lcd.Display(D4, RS, E)
    first = lcd.start() + lcd.text("abc")
    r.send(*first).clock(clocks(first), device=r.lcd)
    r.send(lcd.write(4, rs=1))
    while not r.chip.trace[-1][0] >> E & 1:
        r.clock(1, device=r.lcd)
    r.clock(7, device=r.lcd)
    r.clr()
    r.clock(3000, device=r.lcd)
    assert 1 not in r.out(E)[-2800:]
    again = lcd.start() + lcd.text("whole")
    r.send(*again).clock(clocks(again), device=r.lcd)
    assert r.lcd.faults == [] and r.lcd.mixed == 1
    assert r.lcd.lines() == ["whole" + " " * 11, " " * 16]


@pytest.mark.parametrize("left", [0x00, 0x3F, 0x25, 0x1A])
def test_a_start_after_a_program_that_left_the_pins_anywhere(left):
    """An earlier program left the six pins at some levels and the
    display has seen an odd number of writes. This program lowers E
    first, which the display may take as one more write, and the start
    brings it in step."""
    r = Run("       SETP PIN 0, %d\n       SETP PIN 1, %d\n       SETP PIN 2, %d\n       SETP PIN 3, %d\n       SETP PIN 4, %d\n"
            "       SETP PIN 5, 1\n       SETP PIN 5, 0 [15]\n       SETP PIN 5, %d\nhold:  JMP  hold\n"
            % tuple((left >> k) & 1 for k in range(6)), CLKDIV=6)
    r.lcd = lcd.Display(D4, RS, E, quick=10)
    r.clock(500, device=r.lcd)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=6)
    r.chip.start()
    r.clock(30000, device=r.lcd)
    data = lcd.start() + lcd.text("in step")
    r.send(*data).clock(clocks(data, 6), device=r.lcd)
    assert r.lcd.faults == []
    assert r.lcd.lines()[0] == "in step" + " " * 9


def test_it_moves_six_pins_and_reads_none():
    data = lcd.start() + lcd.text("pins")
    r = run(data, **QUICK)
    assert r.moved(but=[0, 1, 2, 3, RS, E]) == ""
    assert r.used() == []


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 11 words and writes a start and a
    text: pin 6 never moves, so no word past the program's last was
    executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63))
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=6)
    r.chip.start()
    r.lcd = lcd.Display(D4, RS, E, quick=10)
    data = lcd.start() + lcd.text("words")
    r.send(*data).clock(clocks(data, 6), device=r.lcd)
    assert r.lcd.lines()[0].startswith("words ")
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"
