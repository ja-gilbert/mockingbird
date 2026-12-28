"""Model tests for programs/i2s_tx.s, an I2S transmitter in the Philips
format. Written by Claude, like the program; see docs/ai-use.md.

The three lines are held on every clock to lines built from the format's
definition (mockingbird/i2s.py), and read back by a reader written there
where a paced host pushes the bytes. Where sigrok-cli is installed, its i2s
decoder reads the words.

What is not here: a receiver; any word length but 16 bits; a master clock
for a DAC that needs one; and no DAC, amplifier or codec has been on the
pins. The chip test is test/test_i2s_chip.py.
"""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, i2s, isa, model

SOURCE = source("i2s_tx")
SCK, WS, SD = 0, 1, 2
DIV = 2
SIGROK = shutil.which("sigrok-cli")
PAIRS = [(0x1234, 0xABCD), (0x8001, 0x7FFE), (0x0000, 0xFFFF), (0x5555, 0xAAAA)]


def three(r):
    return r.out(SCK), r.out(WS), r.out(SD)


def words(r):
    """The whole words on the lines, without the two bits at the start."""
    got = i2s.read(*three(r))
    assert got[0][:3] == ("R", 2, 0), got[0]
    return [word[:3] for word in got[1:]]


def expected(pairs):
    return [(side, 16, value) for pair in pairs for side, value in zip("LR", pair)]


def stream(n, seed):
    rng = random.Random(seed)
    return [(rng.randrange(0x10000), rng.randrange(0x10000)) for _ in range(n)]


# ---- the helper, by hand

def test_the_reader_and_the_lines_by_hand():
    """Ten bits written out as (WS, SD) at each rising edge of SCK: a bit
    with WS still high, the bit in which WS falls, the left word 1010 with
    WS rising in its last bit, and the right word 0111 with WS falling in
    its last. The reader gives the two bits before the first word as a
    right word of 2 bits, and then the two words. lines() for one pair has
    SCK low and high for 8 ticks, WS low for 16 bits, and the two words on
    SD."""
    bits = [(1, 0), (0, 0), (0, 1), (0, 0), (0, 1), (1, 0), (1, 0), (1, 1), (1, 1), (0, 1)]
    sck = [1] + [0, 1] * len(bits)
    ws = [1] + [level for level, _ in bits for _ in range(2)]
    sd = [0] + [level for _, level in bits for _ in range(2)]
    assert [w[:3] for w in i2s.read(sck, ws, sd)] == [("R", 2, 0), ("L", 4, 0b1010), ("R", 4, 0b0111)]
    assert i2s.fifo([(0x1234, 0xABCD)]) == [0x12, 0x34, 0xAB, 0xCD]
    sck, ws, sd = i2s.lines([(0x8001, 0x7FFE)], 1)
    assert model.runs(sck) == [(0, 8), (1, 8)] * 32 + [(0, 8), (1, 1)]
    assert model.runs(ws) == [(1, 1), (0, 16 * 16), (1, 16 * 16), (0, 8)]
    got = i2s.read([0, 1] + sck, [1, 1] + ws, [0, 0] + sd)          # with a rising edge that takes WS high before them
    assert [w[:3] for w in got] == [("R", 2, 0), ("L", 16, 0x8001), ("R", 16, 0x7FFE)]


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 32
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": DIV, "START": 27}


@pytest.mark.parametrize("div", [1, 2, 6])
def test_the_three_lines_on_every_clock(div):
    """Sixteen bytes, four pairs of samples, in the FIFO before the start.
    From the falling edge of SCK in the bit that takes WS low, every clock
    of SCK, WS and SD is that of the format: SCK low and high for 8 ticks
    each, SD and WS changing while SCK is low, WS one bit before the first
    bit of a word."""
    r = Run(SOURCE, CLKDIV=div)
    r.fill(*i2s.fifo(PAIRS)).clock(130 * i2s.TICKS * div + 100)
    sck, ws, sd = three(r)
    at = sck.index(0, sck.index(1))
    want = i2s.lines(PAIRS, div)
    for name, got, line in zip(("SCK", "WS", "SD"), (sck, ws, sd), want):
        got = got[at:at + len(line)]
        wrong = next((t for t, (a, b) in enumerate(zip(got, line)) if a != b), None)
        assert got == line, f"{name} differs from the format's line {wrong} clocks after WS's bit began"
    assert words(r) == expected(PAIRS)
    assert r.moved(but=[SCK, WS, SD]) == "" and r.used() == []


def test_the_times_of_the_format():
    """The I2S specification's times, with T the clock period, here 16
    ticks: SCK low and high for 0.35 T or more each (here 0.5); a
    transmitter's SD and WS held after a rising edge (here for 9 ticks,
    until a tick after SCK fell) and settled 0.8 T after it at the latest
    (here 10 ticks, 0.625 T, which leaves a receiver 6 ticks before the
    next rising edge, where it needs 0.2 T, 3.2 ticks)."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(*i2s.fifo(PAIRS)).clock(130 * i2s.TICKS * DIV + 100)
    sck, ws, sd = three(r)
    at = sck.index(0, sck.index(1))
    rises = [t for t in range(at, len(sck)) if sck[t] and not sck[t - 1]]
    period = i2s.TICKS * DIV
    after = []
    for line in (ws, sd):
        for t in range(at, rises[-1]):
            if line[t] != line[t - 1]:
                after.append(t - (max(edge for edge in rises if edge <= t) if t >= rises[0] else rises[0] - period))
    assert (min(after), max(after)) == (9 * DIV, 10 * DIV), (min(after), max(after))
    assert max(after) <= 0.8 * period and period - max(after) >= 0.2 * period


def test_the_host_port_keeps_ahead_at_48_khz():
    """A paced host pushing 300 pairs while the engine runs at CLKDIV 2: a
    byte lasts 256 clocks here and the port pushes one in 196. Every word
    is right, and from the first byte on SCK is low and high for 16 clocks
    each time: the clock never waits. A pair takes 1024 clocks, 48.83 kHz."""
    pairs = stream(300, 1)
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*i2s.fifo(pairs)).clock(301 * 1024 + 2000)
    assert words(r) == expected(pairs)
    sck = model.runs(r.out(SCK))
    assert set(sck[4:-1]) == {(0, 16), (1, 16)}, set(sck[4:-1])
    assert round(50e6 / 1024) == 48828


def test_at_clkdiv_1_the_clock_waits_for_the_port():
    """At CLKDIV 1 a byte lasts 128 clocks and the port needs 196. The
    words are still right: SCK stays high until the byte is there, in the
    last bit of every byte, and SD and WS stay as they are meanwhile."""
    pairs = stream(40, 2)
    r = Run(SOURCE, CLKDIV=1)
    r.send(*i2s.fifo(pairs)).clock(41 * 4 * 200 + 2000)
    assert words(r) == expected(pairs)
    sck = model.runs(r.out(SCK))[4:-1]
    assert {n for level, n in sck if not level} == {8}
    assert max(n for level, n in sck if level) > 8


def test_a_late_host_stops_the_clock_and_nothing_else():
    """One byte every 3000 clocks: every word is whole, and between two
    bytes SCK is high and the other two lines do not move."""
    pairs = stream(3, 3)
    r = Run(SOURCE, CLKDIV=DIV)
    for byte in i2s.fifo(pairs):
        r.send(byte).clock(3000)
    assert words(r) == expected(pairs)
    sck, ws, sd = three(r)
    long_highs = [(t, n) for t, n in zip(_starts(sck), [n for _, n in model.runs(sck)]) if sck[t] and n > 1000]
    assert len(long_highs) == 12, len(long_highs)
    for t, n in long_highs:
        assert len(set(ws[t + 1:t + n])) == 1 and len(set(sd[t + 1:t + n])) == 1


def _starts(line):
    at, out = 0, []
    for _, n in model.runs(line):
        out.append(at)
        at += n
    return out


def test_the_start():
    """An earlier program left SCK high, WS low and SD high; a CLR does
    not touch pins. This program takes SCK low in its first tick and WS
    high in its second, sends one bit with WS high and one in which WS
    goes low, each SCK low for 8 ticks and high for 8, and then waits for
    the first byte with SCK high. So a receiver takes WS high at one
    rising edge and low at the next, whatever the pins were, and the
    first word begins one bit later, as every word does."""
    r = Run("       SETP PIN 0, 1\n       SETP PIN 2, 1\nhold:  JMP  hold\n")
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(400)
    sck, ws, sd = [line[at:] for line in three(r)]
    assert model.runs(sck) == [(1, 1), (0, 8 * DIV), (1, 8 * DIV), (0, 8 * DIV), (1, 351)], model.runs(sck)
    assert model.runs(ws) == [(0, 1 + DIV), (1, 16 * DIV), (0, 365)], model.runs(ws)
    r.send(*i2s.fifo(PAIRS[:1])).clock(2000)
    got = [word[:3] for word in i2s.read(*[line[at:] for line in three(r)])]
    assert got == [("R", 2, 0b10), ("L", 16, PAIRS[0][0]), ("R", 16, PAIRS[0][1])], got


def test_a_clr_inside_a_word():
    """A CLR in the middle of a word: the program starts again, WS goes
    high and then low, and the words pushed after it are whole. The word
    that was cut reads short, and a receiver drops it."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*i2s.fifo(PAIRS[:1])).clock(1000)
    r.clr()
    r.send(*i2s.fifo(PAIRS[2:])).clock(4000)
    got = [word[:3] for word in i2s.read(*three(r))]
    assert got[:2] == [("R", 2, 0), ("L", 16, PAIRS[0][0])], got
    assert got[2][0] == "R" and got[2][1] < 16, got
    assert got[3:] == expected(PAIRS[2:]), got


def test_the_last_word_is_whole_when_the_bytes_run_out():
    """WS changes in the last bit of a word, before the program waits for
    the next byte: a receiver has the whole right word when the host
    stops."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*i2s.fifo(PAIRS[:1])).clock(3000)
    assert words(r) == expected(PAIRS[:1])
    assert r.out(WS)[-1] == 0 and r.out(SCK)[-1] == 1


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 32 words and sends three pairs: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63))
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    r.send(*i2s.fifo(PAIRS[:3])).clock(5000)
    assert words(r) == expected(PAIRS[:3])
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_the_words_are_read_by_sigrok(tmp_path):
    """sigrok's i2s decoder on the three lines: the words of four pairs,
    each named left or right, and no warning about a word length. That
    decoder prints a word at the falling edge of SCK after it, so the last
    word, after which the clock stops, is not printed."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(*i2s.fifo(PAIRS)).clock(6000)
    text = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in ("sck", "ws", "sd")]
    text += ["$upscope $end", "$enddefinitions $end"]
    was = None
    for t, now in enumerate(zip(*three(r))):
        if now != was:
            text += [f"#{t * 20}"] + [f"{level}{n}" for level, n in zip(now, ("sck", "ws", "sd"))]
            was = now
    vcd = tmp_path / "i2s.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.out(SCK)) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "i2s:sck=sck:ws=ws:sd=sd"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert said == [f"{'Left' if side == 'L' else 'Right'} channel: {value:08x}" for side, _, value in expected(PAIRS)[:-1]], said
