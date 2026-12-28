"""programs/rc5_rx.s in the model: the frames of a Philips remote control
read from a receiver module's output. Written by Claude, like the
program; see docs/ai-use.md.

The lines are built from RC-5's definition in mockingbird/irp.py. Most
tests run with a tick of 4 clocks, a half bit of 32, to be short: every
time of the program is the same number of ticks at any CLKDIV. One test
has programs/ir_pattern_tx.s send the frames through a simulated receiver
module. Where sigrok-cli is installed, its ir_rc5 decoder reads the same
line as the program.

What is not here: a real receiver module and a real remote control. The
chip test is test/test_dali_rc5_chip.py."""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, irp, isa

SOURCE = source("rc5_rx")
RX = 1
DIV = 4
HALF = 8 * DIV
SIGROK = shutil.which("sigrok-cli")
FRAMES = [(5, 53, 0), (0, 0, 1), (31, 63, 1), (20, 100, 0), (1, 1, 0), (21, 42, 1), (10, 85, 0)]


def burst_longer(levels, longer):
    """The line with every burst, a time of low, that many clocks longer
    at its end, or shorter where the number is negative."""
    out = list(levels) + [1] * (abs(longer) + 1)
    ends = [t for t in range(1, len(levels) + 1) if levels[t - 1] == 0 and (t == len(levels) or levels[t] == 1)]
    for t in ends:
        for k in range(abs(longer)):
            if longer > 0:
                out[t + k] = 0
            else:
                out[t - 1 - k] = 1
    return out


def line(frames, half=HALF, longer=0, gap=40 * DIV, lead=50):
    """A module's output for these frames, a level per clock: half clocks
    to a half bit, gap clocks of high after each."""
    out = [1] * lead
    for frame in frames:
        out += burst_longer([level for level in irp.rc5_line(*frame, half=1) for _ in range(half)], longer) + [1] * gap
    return out


def run(levels, div=DIV, pop=True, more=600):
    r = Run(SOURCE, pop=pop, idle={RX: 1}, CLKDIV=div)
    r.clock(levels={RX: levels + [1] * more})
    return r


# ---- the helpers, by hand

def test_the_bytes_by_hand():
    """Address 5, command 53, toggle 0 is 1 1 0 00101 110101. The line
    after the first start bit's pause: low; high, low; low, high; then
    for 0 0 1 0 1 low-high twice, high-low, low-high, high-low. The
    program pushes the bits inverted: 0011 1010 and, under two 1s, 00
    1010."""
    assert irp.rc5_line(5, 53, half=1)[:15] == [0, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0]
    assert irp.rc5_read([0b00111010, 0b11001010]) == (5, 53, 0)
    assert irp.rc5_read([0b00011010, 0b11001010]) == (5, 53, 1)
    assert irp.rc5_read([0b01111010, 0b11001010]) == (5, 64 + 53, 0)         # the extended protocol's seventh bit
    assert irp.rc5_read([0b10111010, 0b11001010]) is None                   # no first start bit
    assert irp.rc5_read([0b00111010, 0b01100101]) is None                   # five bits after the first eight
    assert irp.rc5_frames([0x00, 0b00111010, 0b11001010, 0x03, 0b00111010, 0b11001010]) == [(5, 53, 0), (5, 53, 0)]


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 20
    assert prog.cfg == {"SHIFT": 0, "JMPPIN": 1, "CLKDIV": 5556}
    assert prog.pins == {"RX": 1}


# ---- frames

def test_a_frame():
    r = run(line([(5, 53, 0)]))
    assert r.rx == [0b00111010, 0b11001010]


def test_every_command_and_address():
    """256 frames: every command of the extended protocol, 0 to 127, with
    each toggle bit, and the addresses in turn. Two bytes for each, and
    the host reads every frame back."""
    frames = [(k % 32, k // 2, k % 2) for k in range(256)]
    r = run(line(frames))
    assert len(r.rx) == 512
    assert irp.rc5_frames(r.rx) == frames
    assert [irp.rc5_read(r.rx[k:k + 2]) for k in range(0, 512, 2)] == frames


def test_a_frame_at_the_programs_own_rate():
    """CLKDIV 5556: a half bit of 44448 clocks, 888.96 us, where RC-5
    has 888.9, from 64 periods of 36 kHz to a bit."""
    half = 8 * 5556
    assert abs(half * 0.02 - 1e6 / 36000 * 32) < 0.1
    r = run(line([(20, 12, 1)], half=half, gap=30 * 5556, lead=20000), div=5556, more=0)
    assert irp.rc5_frames(r.rx) == [(20, 12, 1)] and len(r.rx) == 2


def wrong(**how):
    """The places against the program's ticks at which seven frames on
    such a line are not all read."""
    return [lead for lead in range(50, 58) if irp.rc5_frames(run(line(FRAMES, lead=lead, **how)).rx) != FRAMES]


def test_how_fast_and_slow_a_remote_control_may_be():
    """Seven frames with a half bit of 26 to 44 clocks where the
    program's is 32, 81 to 137 %, each begun at eight places against the
    program's ticks: all read. At 25 and at 45 clocks some are not."""
    for half in range(26, 45):
        assert wrong(half=half) == [], half
    assert wrong(half=25) and wrong(half=45)


def test_bursts_that_a_module_makes_longer_or_shorter():
    """A receiver module's output is low a little longer or shorter than
    the burst. With every burst up to 12 clocks, 3 ticks or 333 us,
    shorter or longer, seven frames are read at every place against the
    program's ticks; at 13 clocks some are not."""
    for longer in range(-12, 13):
        assert wrong(longer=longer) == [], longer
    assert wrong(longer=-13) and wrong(longer=13)


def test_a_slow_and_a_fast_remote_control_with_such_a_module():
    """Both at once: half bits of 29 to 38 clocks, 91 to 119 %, with every
    burst 6 clocks, 167 us, shorter or longer. At 28 and at 39 clocks
    some frames are not read. The first version looked at the line a
    tick earlier and read 109 % only with bursts not much shorter."""
    for half in range(29, 39):
        for longer in (-6, 6):
            assert wrong(half=half, longer=longer) == [], (half, longer)
    assert wrong(half=28, longer=6) and wrong(half=39, longer=-6)


def test_when_a_frame_is_over():
    """The second byte is pushed 27 to 29 ticks after the last edge, 3.0
    to 3.2 ms, whether the last bit is a 1 or a 0. Frames that follow 22
    ticks after the last bit, 2.4 ms, are read, and at 21 ticks some are
    not; a remote control leaves 89 ms."""
    for command in (53, 52):
        for lead in range(50, 58):
            levels = line([(5, command, 0)], lead=lead)
            r = run(levels)
            assert irp.rc5_frames(r.rx) == [(5, command, 0)]
            last = max(t for t in range(1, len(levels)) if levels[t] != levels[t - 1] and (t - lead) % (2 * HALF) == 0)
            pushes = [t for t, name, _ in r.seen if name == "PUSH"]
            assert len(pushes) == 2 and 27 * DIV <= pushes[1] - last <= 29 * DIV, (pushes[1] - last) / DIV
    assert wrong(gap=22 * DIV) == [] and wrong(gap=21 * DIV)


# ---- what is not a frame

def test_a_burst_of_noise():
    """One burst alone: one byte, with no second byte after it. The
    frames before and after it are read, and the host's reader passes
    over the byte."""
    noise = [0] * (3 * DIV) + [1] * (60 * DIV)
    r = run(line(FRAMES[:1]) + noise + line(FRAMES[1:2]))
    assert len(r.rx) == 5 and r.rx[2] < 0x80
    assert irp.rc5_frames(r.rx) == FRAMES[:2]


@pytest.mark.parametrize("bits", range(1, 14))
def test_a_frame_cut_short(bits):
    """A frame of fewer than 14 bits: up to eight give one byte, more
    give a second whose two 1s stand lower than its top, and the reader
    takes neither for a frame. The frame after it is read."""
    cut = irp.rc5_line(5, 53, half=1)[:2 * bits - 1]
    while cut[-1] == 1:
        cut.pop()
    levels = [1] * 50 + [level for level in cut for _ in range(HALF)] + [1] * (60 * DIV) + line(FRAMES[1:2])
    r = run(levels)
    assert irp.rc5_frames(r.rx) == FRAMES[1:2]
    assert len(r.rx) in (3, 4)
    if len(r.rx) == 4:
        assert r.rx[1] >> 6 != 3


def test_a_line_that_stays_low():
    """A burst longer than a bit and a half is no frame: the program
    pushes what it has and waits for the line to be high again. The
    frame after it is read."""
    levels = [1] * 50 + [0] * (200 * DIV) + [1] * (60 * DIV) + line(FRAMES[:1])
    r = run(levels)
    assert irp.rc5_frames(r.rx) == FRAMES[:1] and len(r.rx) == 3


def test_the_longest_burst():
    """A burst of 23 ticks, 2.6 ms, still counts as part of a frame: the
    program goes on and pushes two bits. One of 24 ticks never does, and
    it pushes the one bit it had. Tried from every clock of a tick."""
    for lead in range(50, 50 + DIV):
        for ticks, pushed in ((23, 0b01), (24, 0b0)):
            assert run([1] * lead + [0] * (ticks * DIV) + [1] * (60 * DIV)).rx == [pushed], (lead, ticks)


def test_a_burst_too_long_inside_a_frame():
    """A frame whose second burst lasts 40 ticks, 4.4 ms, is not a frame,
    though 14 bits with their edges are there: the host's reader finds
    none in what is pushed, and reads the frame after it."""
    for command in (0, 53):
        good = [level for level in irp.rc5_line(5, command, half=1) for _ in range(HALF)]
        at = good.index(0, 2 * HALF)
        levels = [1] * 50 + good[:at] + [0] * (40 * DIV) + good[at:] + [1] * (60 * DIV) + line(FRAMES[1:2])
        assert irp.rc5_frames(run(levels).rx) == FRAMES[1:2], command


def test_a_start_while_the_line_is_low():
    """The program starts in the middle of a frame. It waits for the line
    to be high, reads the rest as far as it goes, and reads the next
    frame whole."""
    for at in range(3 * HALF, 26 * HALF, 37):
        levels = line(FRAMES[:1], lead=0)[at:] + line(FRAMES[1:3])
        r = run(levels)
        assert irp.rc5_frames(r.rx)[-2:] == FRAMES[1:3], at


# ---- the host

def test_a_host_that_does_not_pop():
    """Ten frames and nobody pops: the RX FIFO holds the first eight
    frames, RX_OVF is set, and after the host has popped them the next
    frame is read, with no byte of the lost ones before it."""
    frames = [(k, 3 * k, k % 2) for k in range(10)]
    r = run(line(frames), pop=False)
    assert r.e.rx_ovf
    assert irp.rc5_frames(list(r.e.rx)) == frames[:8]
    r.e.rx.clear()
    r.clock(levels={RX: line([(7, 7, 1)]) + [1] * 400})
    assert irp.rc5_frames(list(r.e.rx)) == [(7, 7, 1)] and len(r.e.rx) == 2


def test_a_clr_inside_a_frame():
    """CLR in the middle of a frame: the bits before it are gone, the
    rest is not taken for a frame, and the next frame is read."""
    levels = line(FRAMES[:1], lead=0)
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.clock(levels={RX: levels[:11 * HALF]})
    r.clr()
    r.clock(levels={RX: levels[11 * HALF:] + line(FRAMES[1:2]) + [1] * 600})
    assert irp.rc5_frames(r.rx) == FRAMES[1:2]


def test_it_moves_no_pin_and_reads_one():
    r = run(line(FRAMES[:2]))
    assert r.moved() == ""
    assert r.used() == ["IN", "JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 20 words and reads two frames and a
    burst of noise: pin 6 never moves, so no word past the program's
    last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    r.clock(levels={RX: line(FRAMES[:1]) + [0] * 12 + [1] * 240 + line(FRAMES[1:2]) + [1] * 600})
    assert irp.rc5_frames(r.rx) == FRAMES[:2]
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- the chip's own sender

def test_frames_from_ir_pattern_tx_through_a_receiver_module():
    """programs/ir_pattern_tx.s sends three frames with a unit of 760
    clocks; a simulated module's output is low from a burst's first
    pulse until four periods of the carrier after its last. This program,
    with a tick of 95 clocks, reads the three frames."""
    frames = [(5, 53, 0), (20, 12, 1), (31, 127, 0)]
    tx = Run(source("ir_pattern_tx"), CLKDIV=4)
    for frame in frames:
        tx.send(*irp.rc5(*frame, total=60))
    tx.clock(3 * 61 * 191 * 4 + 2000)
    led = [o & e for o, e in zip(tx.out(8), tx.oe(8))]
    r = run([1] * 500 + irp.module(led, 96), div=95, more=0)
    assert irp.rc5_frames(r.rx) == frames and len(r.rx) == 6


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_same_line(tmp_path):
    """Two frames at the program's own 111.12 us a tick: sigrok's ir_rc5
    decoder names the toggle bit, the address and the command that the
    host reads from the program's bytes."""
    levels = [1] * 400 + line([(5, 53, 0), (20, 12, 1)], gap=300 * DIV)
    r = run(levels)
    assert irp.rc5_frames(r.rx) == [(5, 53, 0), (20, 12, 1)]
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 ir ir $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(levels):
        if now != was:
            text += [f"#{round(t * 111.12 / DIV)}", f"{now}ir"]
            was = now
    vcd = tmp_path / "rc5.vcd"
    vcd.write_text("\n".join(text + [f"#{round(len(levels) * 111.12 / DIV)}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ir_rc5:ir=ir:polarity=active-low", "-A", "ir_rc5"], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    fields = [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
    fields = [text for text in fields if not text.isdigit()]
    assert fields == ["Startbit1: 1", "Startbit2: 1", "Togglebit: 0", "Address: 5 (Video cassette recorder 1)", "Command: 53 (Play)",
                      "Startbit1: 1", "Startbit2: 1", "Togglebit: 1", "Address: 20 (Compact disc player)", "Command: 12 (Standby)"], fields
