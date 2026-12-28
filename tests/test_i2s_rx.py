"""programs/i2s_rx.s in the model, with an I2S microphone as its device
(mockingbird/i2s.py). Written by Claude; see docs/ai-use.md."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, i2s, isa, model

SOURCE = source("i2s_rx")
SCK, WS, SD = 0, 1, 0
DIV = 6
FRAME = 64 * 8                          # ticks
ENDS = [0x7FFFFF, -0x800000, 0x123456, -2, 1, 0x0F0F0F, -0x123457, 0]
SIGROK = shutil.which("sigrok-cli")


def run(values, frames=None, div=DIV, pop=True, **mic):
    r = Run(SOURCE, pop=pop, CLKDIV=div)
    r.mic = i2s.Microphone(SCK, WS, SD, values, **mic)
    r.clock(((frames or len(values)) * FRAME + FRAME // 2 + 40) * div + 400, device=r.mic)
    return r


def whole(r):
    return i2s.samples(r.rx[:len(r.rx) // 3 * 3])


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 28
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 6, "START": 18}


def test_the_helper_by_hand():
    assert i2s.samples([0x7F, 0xFF, 0xFF, 0x80, 0x00, 0x00, 0xFF, 0xFF, 0xFE, 0x00, 0x00, 0x01]) == [0x7FFFFF, -0x800000, -2, 1]


def test_both_ends_of_the_range():
    """Eight samples, the largest and the smallest among them: three
    bytes each, the top byte first, from the first frame on."""
    r = run(ENDS)
    assert whole(r)[:8] == ENDS


@pytest.mark.parametrize("seed", range(4))
def test_random_samples(seed):
    rng = random.Random(seed)
    values = [rng.randrange(-1 << 23, 1 << 23) for _ in range(40)]
    r = run(values)
    assert whole(r)[:40] == values and not r.e.rx_ovf


def test_the_clocks():
    """Measured at CLKDIV 6: a frame is 64 periods of SCK, each low for 4
    ticks and high for 4; WS is low for 32 periods and high for 32, and
    changes one tick after SCK fell."""
    r = run(ENDS)
    assert set(r.mic.periods) == {64} and r.mic.low == {4 * DIV} and r.mic.high == {4 * DIV}
    sck, ws = r.out(SCK), r.out(WS)
    moves = [t for t in range(1, len(ws)) if ws[t] != ws[t - 1]]
    falls = [t for t in range(1, len(sck)) if sck[t - 1] and not sck[t]]
    assert all(t - DIV in falls for t in moves[1:])
    assert {b - a for a, b in zip(moves[1:], moves[2:])} == {32 * 8 * DIV}


@pytest.mark.parametrize("before", [0, 1])
def test_the_first_left_word_is_whole(before):
    """Another program left WS low, or high, and stays there. This one,
    loaded over it, starts with the right word: the microphone sees WS
    fall before the first left word, and the first three bytes are the
    first sample."""
    r = Run(f"       SETP PIN {WS}, {before}\nhold:  JMP  hold", pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    mic = i2s.Microphone(SCK, WS, SD, ENDS)
    r.clock(9 * FRAME * DIV, device=mic)
    assert whole(r)[:8] == ENDS


@pytest.mark.parametrize("div, tpd, right", [(6, 27, True), (6, 28, False), (2, 7, True), (2, 8, False), (1, 2, True), (1, 3, False)])
def test_how_late_the_bit_may_come(div, tpd, right):
    """SD is read one tick after SCK rose, 5 ticks after it fell, less
    the delay of the pads: the microphone's bit may come 27 clocks after
    the falling edge at CLKDIV 6, 540 ns, 7 at CLKDIV 2 and 2 at CLKDIV
    1, and not one later."""
    r = run(ENDS, frames=24, div=div, tpd=tpd)
    assert (whole(r)[:8] == ENDS) == right


def test_a_second_microphone_in_the_right_word():
    """SD is high all through the right word and after the 24 bits of the
    left, as with a second microphone that sends 1s: the samples are the
    left microphone's."""
    r = run(ENDS, other=1)
    assert whole(r)[:8] == ENDS


def test_a_microphone_in_the_right_word_only():
    """The microphone's select pin is high: it sends in the right word,
    and the program reads the pull-down, 0."""
    r = run(ENDS, right=True)
    assert whole(r)[:8] == [0] * 8


@pytest.mark.parametrize("div, keeps_up", [(2, True), (1, False)])
def test_the_fastest_clock_that_the_host_port_follows(div, keeps_up):
    """A frame is 512 ticks and brings three bytes, which the host port
    takes in 588 clocks. At CLKDIV 2, 3.125 MHz and 48.83 kHz, a host
    that pops as fast as the port goes never stops the clock; at CLKDIV 1
    it does, and the samples are still whole."""
    rng = random.Random(5)
    values = [rng.randrange(-1 << 23, 1 << 23) for _ in range(60)]
    r = run(values, frames=90, div=div)
    assert (r.mic.high == {4 * div}) == keeps_up
    assert whole(r)[:60] == values


def test_a_host_that_does_not_pop():
    """With 16 bytes in the FIFO the program waits at its PUSH with SCK
    high: the clock has stopped in the sixth frame. When the host pops,
    it goes on, and every sample is whole and in its place."""
    rng = random.Random(9)
    values = [rng.randrange(-1 << 23, 1 << 23) for _ in range(12)]
    r = run(values, frames=8, pop=False)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and r.out(SCK)[-1] == 1 and r.mic.frames == 6
    assert r.e.status() & isa.ST_STALLED
    r.host.pop = True
    r.clock(8 * FRAME * DIV, device=r.mic)
    assert whole(r)[:12] == values and not r.e.rx_ovf


def test_a_clr_in_the_middle_of_a_word():
    """CLR after some bits of a left word: the program starts again with
    the right word, and the samples after it are whole. The one that was
    cut is lost."""
    values = list(range(1000, 1012))
    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    mic = i2s.Microphone(SCK, WS, SD, values)
    r.clock((2 * FRAME + FRAME // 2 + 10 * 8) * DIV, device=mic)
    assert whole(r) == values[:2]
    r.clr()
    r.clock(5 * FRAME * DIV, device=mic)
    got = [byte for byte in r.rx if byte is not None]
    assert i2s.samples(got[:len(got) // 3 * 3])[:6] == values[:2] + values[3:7]


def test_it_moves_two_pins_and_reads_one():
    r = run(ENDS)
    assert r.moved(but=[SCK, WS]) == ""
    assert r.used() == ["IN"]
    assert {(arg >> 3) & 0x0F for _, name, arg in r.seen if name == "IN"} == {SD}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 28 words and reads eight samples:
    pin 6 never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    mic = i2s.Microphone(SCK, WS, SD, ENDS)
    r.clock(9 * FRAME * DIV, device=mic)
    assert whole(r)[:8] == ENDS
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_the_words_are_read_by_sigrok(tmp_path):
    """sigrok's i2s decoder on the two clocks and the microphone's line:
    it names each left word, 32 bits with the sample in its top 24, and
    warns of no word length."""
    sd = []
    mic = i2s.Microphone(SCK, WS, SD, ENDS)

    def device(t, out, oe):
        levels = mic(t, out, oe)
        sd.append(levels[SD])
        return levels

    r = Run(SOURCE, pop=True, CLKDIV=DIV)
    r.clock(9 * FRAME * DIV, device=device)
    names = ("sck", "ws", "sd")
    text = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in names] + ["$upscope $end", "$enddefinitions $end"]
    was = None
    for t, now in enumerate(zip(r.out(SCK)[-len(sd):], r.out(WS)[-len(sd):], [0] + sd[:-1])):
        if now != was:
            text += [f"#{t * 20}"] + [f"{level}{n}" for level, n in zip(now, names)]
            was = now
    vcd = tmp_path / "mic.vcd"
    vcd.write_text("\n".join(text + [f"#{len(sd) * 20}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "i2s:sck=sck:ws=ws:sd=sd"], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    said = [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
    left = [text for text in said if text.startswith("Left")]
    assert left[:8] == [f"Left channel: {(value & 0xFFFFFF) << 8:08x}" for value in ENDS] and not any("expected" in text for text in said), said
