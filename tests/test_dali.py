"""Model tests for programs/dali_tx.s, the forward frames of a DALI
lighting controller. Written by Claude, like the program; see
docs/ai-use.md.

The line is held on every clock to a line built from the frame's
definition (mockingbird/dali.py), with a tick of 4 clocks, and one frame
is run at the program's own CLKDIV 2604. Where sigrok-cli is installed,
its dali decoder names the address and the command of six frames; the
file it reads has every clock written 651 times as long, which makes the
half bit the 416.64 us of CLKDIV 2604.

What is not here: backward frames, the answers of a control gear; the
bus itself, which is 16 V through an interface circuit; no control gear
has been on the line. The chip test is test/test_wiegand_dali_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, readback, source
from mockingbird import asm, dali, isa, model

SOURCE = source("dali_tx")
TX = 8
DIV = 4
HALF = dali.HALF * DIV
FRAME = 34 * HALF
IDLE = 264 * DIV
SIGROK = shutil.which("sigrok-cli")
FRAMES = [dali.level(dali.short(5), 128), dali.command(dali.BROADCAST, 0), dali.command(dali.group(3), 5),
          dali.command(dali.short(5), 144), [0xA1, 0x00], [0xB7, 0x05]]


def sent(frames, clocks=None):
    r = Run(SOURCE, CLKDIV=DIV)
    for frame in frames:
        r.send(*frame)
    r.clock(clocks or len(frames) * (FRAME + IDLE + 40) + 400, device=readback([TX]))
    return r


def wire(r, start=0):
    """The line as the bus interface sees it: high while the pad does not
    drive."""
    return [level if drives else 1 for level, drives in zip(r.out(TX)[start:], r.oe(TX)[start:])]


# ---- the helper, by hand

def test_the_frames_by_hand():
    """Short address 5 is 0 000101 S: 0x0a for a level and 0x0b for a
    command. Group 3 is 100 0011 S: 0x87 with S = 1. A broadcast command
    is 0xff. On the line a frame begins low then high, the start bit, and
    0x0a goes on high-low four times, then low-high, high-low, low-high,
    high-low."""
    assert dali.level(dali.short(5), 128) == [0x0A, 0x80]
    assert dali.command(dali.short(5), 144) == [0x0B, 0x90]
    assert dali.command(dali.group(3), 5) == [0x87, 0x05]
    assert dali.command(dali.BROADCAST, 0) == [0xFF, 0x00]
    assert dali.halves([0x0A, 0x80])[:18] == [0, 1] + [1, 0] * 4 + [0, 1, 1, 0, 0, 1, 1, 0]
    assert len(dali.halves([0x0A, 0x80])) == 34


def test_the_reader_reads_a_line_built_from_the_definition():
    line = [1] * 50
    for frame in FRAMES:
        line += dali.line(frame, HALF) + [1] * (4 * HALF + 20)
    assert dali.read(line, HALF) == [tuple(frame) for frame in FRAMES]
    with pytest.raises(AssertionError):
        dali.read([1] * 50 + dali.line(FRAMES[0], HALF)[:20 * HALF] + [1] * 40 * HALF, HALF)


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 23
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 0, "JMPPIN": 8, "CLKDIV": 2604}


@pytest.mark.parametrize("frame", FRAMES + [[0x00, 0x00], [0xFF, 0xFF], [0x55, 0xAA], [0xAA, 0x55]])
def test_a_frame_clock_for_clock(frame):
    """From the falling edge of the start bit the line is the
    definition's on every clock: 34 half bits of 8 ticks. Then it is high
    for 264 ticks before the next start bit."""
    r = sent([frame, frame])
    line = wire(r)
    at = line.index(0)
    assert line[at:at + FRAME] == dali.line(frame, HALF)
    again = line.index(0, at + FRAME)
    assert again - (at + FRAME) == IDLE + (0 if frame[1] & 1 else HALF) - (0 if frame[1] & 1 else HALF)
    assert set(line[at + FRAME:again]) == {1}
    assert line[again:again + FRAME] == dali.line(frame, HALF)


def test_six_frames_from_a_paced_host():
    r = sent(FRAMES)
    assert dali.read(wire(r), HALF) == [tuple(frame) for frame in FRAMES]


def test_the_times_against_the_standard():
    """A half bit of 8 ticks at CLKDIV 2604 is 416.64 us; the standard
    has 416.67 us and allows 10 %. The idle time of 264 ticks is 13.75
    ms. The first edition asks for two stop bits, 1.67 ms, and 9.17 ms
    between two forward frames. The second edition, DALI-2, asks for 13.5
    to 14.7 ms from the last rising edge of a frame to the next start
    bit: that edge is at the end of a frame whose last bit is a 0 and a
    half bit earlier where it is a 1, so 13.75 or 14.17 ms. A command sent
    twice has to be repeated within 100 ms: two frames and the idle time
    between them take 42.1 ms."""
    half_us = 8 * 2604 / 50
    assert round(half_us, 2) == 416.64 and abs(half_us / (1e6 / 2400) - 1) < 0.001
    idle_ms = IDLE // DIV * 2604 / 50 / 1000
    assert round(idle_ms, 2) == 13.75 and idle_ms > 4 * 0.41667 + 9.17
    assert 13.5 < idle_ms and round(idle_ms + half_us / 1000, 2) == 14.17 and idle_ms + half_us / 1000 < 14.7
    assert round((2 * 34 * 8 + IDLE // DIV) * 2604 / 50 / 1000, 1) == 42.1


@pytest.mark.parametrize("last, ticks", [(0x00, 264), (0x01, 272)])
def test_the_idle_time_from_the_last_rising_edge(last, ticks):
    """Measured on the line: from the last rising edge of a frame to the
    falling edge of the next start bit."""
    line = wire(sent([[0x0A, last], [0x0A, last]]))
    second = line.index(0, line.index(0) + FRAME)
    rise = max(i for i in range(1, second) if line[i] and not line[i - 1])
    assert second - rise == ticks * DIV


def test_one_frame_at_the_programs_own_rate():
    """CLKDIV 2604: every half bit of the frame is 20,832 clocks."""
    r = Run(SOURCE)
    r.send(0x55, 0xAA).clock(36 * 8 * 2604 + 30_000, device=readback([TX]))
    line = wire(r)
    runs = model.runs(line)[1:-1]
    assert {n for _, n in runs} <= {20_832, 2 * 20_832}
    assert dali.read(line, 20_832) == [(0x55, 0xAA)]


def test_a_late_second_byte_stretches_a_half_bit():
    """The address byte alone: the program sends the start bit and the
    address and then waits, with the line at the level of the address's
    last half bit, until the command byte comes. The frame's bits are
    then all there; a control gear would not take the stretched bit."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(0x0B).clock(FRAME, device=readback([TX]))
    assert len([s for s in r.seen if s[1] == "PULL"]) == 1
    r.send(0x90).clock(FRAME + IDLE, device=readback([TX]))
    runs = [n for _, n in model.runs(wire(r))[1:-1]]
    assert max(runs) > 4 * HALF and len([s for s in r.seen if s[1] == "PULL"]) == 2


def test_a_clr_inside_a_frame():
    """A CLR while the line is low: two ticks later it is high, and the
    next frame is whole."""
    r = Run(SOURCE, CLKDIV=DIV)
    r.fill(0x00, 0x00).clock(1, device=readback([TX]))
    while wire(r)[-1]:
        r.clock(1, device=readback([TX]))
    r.clock(HALF // 2, device=readback([TX]))           # in the low half of the start bit
    assert wire(r)[-1] == 0
    at = len(r.out(TX))
    r.clr()
    r.clock(IDLE, device=readback([TX]))
    assert set(wire(r, at + 2 * DIV + 1)) == {1}
    r.send(*FRAMES[2]).clock(FRAME + IDLE, device=readback([TX]))
    assert dali.read(wire(r, at + 2 * DIV + 1), HALF) == [tuple(FRAMES[2])]


def test_a_start_from_a_pad_left_driving_low():
    """An earlier program left the pad driving low: this program sets the
    level high in its first tick, and the first frame is whole."""
    r = Run("       SETP PIN 8, 0\n       SETP DIR 8, 1\nhold:  JMP  hold\n", CLKDIV=DIV)
    r.clock(60)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(300, device=readback([TX]))
    assert set(wire(r, at + DIV + 1)) == {1}
    r.send(*FRAMES[0]).clock(FRAME + IDLE, device=readback([TX]))
    assert dali.read(wire(r, at + DIV + 1), HALF) == [tuple(FRAMES[0])]


def test_the_slowest_pad():
    """JMP PIN looks at the pad 5 ticks after the OUT, 20 clocks with a
    tick of 4: a pad that takes 18 clocks to show its level is read
    right, one that takes 19 is not. With a tick of 2 clocks it may take
    8 clocks and not 9."""
    def right(div, delay):
        r = Run(SOURCE, CLKDIV=div)
        r.send(0x55, 0xAA).clock(36 * 8 * div + 300, device=readback([TX], delay=delay))
        try:
            return dali.read(wire(r), 8 * div) == [(0x55, 0xAA)]
        except AssertionError:
            return False
    assert right(4, 18) and not right(4, 19)
    assert right(2, 8) and not right(2, 9)


def test_it_moves_one_pad_and_reads_it():
    r = sent(FRAMES[:2])
    assert r.moved(but=[TX]) == ""
    assert r.used() == ["JMP"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 23 words and sends two frames: pin
    3 never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.send(*FRAMES[0], *FRAMES[1]).clock(2 * (FRAME + IDLE) + 400, device=readback([TX]))
    assert dali.read(wire(r, at + DIV + 1), HALF) == [tuple(FRAMES[0]), tuple(FRAMES[1])]
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_six_frames_are_named_by_sigrok(tmp_path):
    """sigrok's dali decoder on the line of six frames, every clock
    written 651 times as long: a level for short address 5, a broadcast
    off, a group command, a query and two special commands."""
    r = sent(FRAMES)
    scale = 2604 / DIV
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 dali dali $end", "$upscope $end", "$enddefinitions $end"], None
    line = wire(r)
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{round(t * 0.02 * scale)}", f"{now}dali"]
            was = now
    vcd = tmp_path / "dali.vcd"
    vcd.write_text("\n".join(text + [f"#{round(len(line) * 0.02 * scale)}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "dali:dali=dali", "-A", "dali=address:command:raw"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] if ": " in line else line for line in run.stdout.splitlines()]
    assert said == ["Startbit: 1", "Raw data: 0A", "Raw data: 80", "Short address: 5", "Arc Power Level: 128",
                    "Startbit: 1", "Raw data: FF", "Raw data: 00", "BROADCAST", "Command: 0 (Immediate Off)",
                    "Startbit: 1", "Raw data: 87", "Raw data: 05", "Group address: 3", "Command: 5 (Recall Maximum Level)",
                    "Startbit: 1", "Raw data: 0B", "Raw data: 90", "Short address: 5", "Command: 144 (Query Status)",
                    "Startbit: 1", "Raw data: A1", "Raw data: 00", "Extended Command: A1 (Terminate special processes)", "Data: 0",
                    "Startbit: 1", "Raw data: B7", "Raw data: 05", "Extended Command: B7 (Program Short Address)", "Data: 5"], said
