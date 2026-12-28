"""Model tests for programs/ir_nec_tx.s, an infrared remote control
transmitter for the NEC protocol. Written by Claude, like the program; see
docs/ai-use.md.

The LED pin is read by a reader written here (mockingbird/nec.py), which
is held to a frame built from the protocol's times, and its bursts and
pauses are counted in ticks. Most runs are at CLKDIV 4, where a frame is
60,000 clocks; every time of the program is a number of ticks, so they
are the times of CLKDIV 219 too, 54.75 times as long. One run is at CLKDIV
219, and there sigrok's ir_nec decoder reads a frame and a repeat code
where sigrok-cli is installed.

What is not here: a receiver; any other infrared protocol; and no LED,
transistor or receiver module has been on the pins. The chip test is
test/test_ir_nec_chip.py.
"""
import random
import shutil
import subprocess

import pytest

from bench import Run, readback, source
from mockingbird import asm, isa, model, nec

SOURCE = source("ir_nec_tx")
IR, BIT = 0, 8
DIV = 4
CYCLE = nec.CYCLE * DIV
SIGROK = shutil.which("sigrok-cli")


def ran(data, clocks, div=DIV, delay=2, **kw):
    r = Run(SOURCE, CLKDIV=div, **kw)
    r.send(*data).clock(clocks, device=readback([BIT], delay))
    return r


def read(r, div=DIV):
    """What a receiver makes of the LED pin, with every tick as long as it
    is at CLKDIV 219."""
    return [found[:-1] for found in nec.read(r.out(IR), nec.CYCLE * div, clock_us=0.02 * 219 / div)]


def steps(r, div=DIV):
    """Ticks from the start of every burst to the start of the next."""
    marks = nec.bursts(r.out(IR), nec.CYCLE * div)
    return [(b[0] - a[0]) / div for a, b in zip(marks, marks[1:])]


# ---- the helper, by hand

def ideal(data, pause=nec.PAUSE):
    """The protocol's own times at 1 us a sample: a carrier of 26 us with
    the LED on for 9, bursts of 9000 and 562 us, pauses to the us."""
    def burst(us):
        return ([1] * 9 + [0] * 17) * round(us / 26)

    out = [0] * 100 + burst(nec.LEADER)
    out += [0] * (int(nec.LEADER + pause) - len(out) + 100)
    for byte in data:
        for k in range(8):
            start = len(out)
            out += burst(nec.MARK)
            out += [0] * (int(nec.ONE if (byte >> k) & 1 else nec.ZERO) - (len(out) - start))
    return out + burst(nec.MARK) + [0] * 5000


def test_the_reader_by_hand():
    """A frame built from the protocol's times is read as its four bytes,
    and a leader with the short pause and one burst as a repeat code. A
    frame without its last burst, one with a bit cut off, and one whose
    pause after the leader is 7 ms are errors."""
    data = [0x04, 0xFB, 0x08, 0xF7]
    line = ideal(data)
    assert [f[:2] for f in nec.read(line, 26, clock_us=1)] == [("frame", data)]
    assert len(nec.bursts(line, 26)) == 34 and nec.bursts(line, 26)[0][:2] == (100, 346)
    assert [f[0] for f in nec.read(ideal([], nec.REPEAT), 26, clock_us=1)] == ["repeat"]
    assert [f[0] for f in nec.read(line[:-5000 - 22 * 26], 26, clock_us=1)] == ["error"]
    assert [f[0] for f in nec.read(ideal(data)[:40000] + [0] * 5000, 26, clock_us=1)] == ["error"]
    assert [f[0] for f in nec.read(ideal(data, 7000), 26, clock_us=1)][0] == "error"
    assert nec.frame(0x04, 0x08) == [127, 32, 0x04, 0xFB, 0x08, 0xF7]
    assert nec.extended(0x1234, 0xA5) == [127, 32, 0x34, 0x12, 0xA5, 0x5A]
    assert nec.repeat() == [63, 0]


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 31
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 1, "JMPPIN": BIT, "CLKDIV": 219}


@pytest.mark.parametrize("address, command", [(0x04, 0x08), (0x00, 0xFF), (0xFF, 0x00), (0xA5, 0x3C)])
def test_a_frame_in_ticks(address, command):
    """The leader is 342 carrier cycles. The first bit's burst begins 3085
    ticks after the leader's. Every bit's burst is 21 cycles, and the next
    burst begins 257 ticks after it for a 0 and 514 for a 1, with 2 ticks
    more after the first burst of every byte. Inside a burst the LED is on
    for 2 ticks and off for 4; in the leader it is off for 6 twice, where
    a third of it ends. After the last burst the LED stays off."""
    r = ran(nec.frame(address, command), 80000)
    marks = nec.bursts(r.out(IR), CYCLE)
    assert [count for _, count, _ in marks] == [342] + [21] * 33
    bits = [(byte >> k) & 1 for byte in nec.frame(address, command)[2:] for k in range(8)]
    assert steps(r) == [3085] + [(514 if bit else 257) + (2 if k % 8 == 0 else 0) for k, bit in enumerate(bits)]
    ir = r.out(IR)
    for k, (start, count, end) in enumerate(marks):
        inside = model.runs(ir[start:end])
        longer = [n for level, n in inside if (level, n) not in ((1, 2 * DIV), (0, 4 * DIV))]
        assert longer == ([6 * DIV] * 2 if k == 0 else []), (start, longer)
    assert 1 not in ir[marks[-1][2]:]
    assert read(r) == [("frame", nec.frame(address, command)[2:])]


def test_the_times_at_clkdiv_219():
    """The ticks of the test above as times, with CLKDIV 219 and 20 ns a
    clock, against the protocol's: the carrier 38.05 kHz for 38; the
    leader 9.01 ms for 9; 13.51 ms from its start to the first bit for
    13.5; 1.126 and 2.251 ms from burst to burst for 1.125 and 2.25, and
    1.134 and 2.260 ms after the first burst of a byte; a burst of 21
    cycles, 552 us, for 562.5. All within 2 %."""
    tick = 219 * 0.02
    assert round(1e3 / (6 * tick), 2) == 38.05
    times = {342 * 6 * tick: 9000, 3085 * tick: 13500, 257 * tick: 1125, 514 * tick: 2250, 259 * tick: 1125, 516 * tick: 2250, 21 * 6 * tick: 562.5}
    assert [round(us) for us in times] == [8988, 13512, 1126, 2251, 1134, 2260, 552]
    assert all(abs(us - want) <= 0.02 * want for us, want in times.items())


def test_a_repeat_code():
    """63 and 0: the leader, a burst of 21 cycles that begins 2573 ticks
    after the leader's, 11.27 ms where the protocol has 11.25, and
    nothing more."""
    r = ran(nec.repeat(), 20000)
    assert [count for _, count, _ in nec.bursts(r.out(IR), CYCLE)] == [342, 21]
    assert steps(r) == [2573]
    assert read(r) == [("repeat",)]
    assert round(2573 * 219 * 0.02) == 11270


def test_a_16_bit_address_and_other_lengths():
    """The extended form is the same 32 bits with other bytes. The number
    of bits is the host's: 16 bits are two bytes and a last burst, and 9
    bits take the low bit of a second byte."""
    r = ran(nec.extended(0x1234, 0xA5), 80000)
    assert read(r) == [("frame", [0x34, 0x12, 0xA5, 0x5A])]
    r = ran([127, 16, 0x0F, 0x81], 40000)
    assert read(r) == [("frame", [0x0F, 0x81])]
    r = ran([127, 9, 0x00, 0x01], 30000)
    assert steps(r) == [3085, 259] + [257] * 7 + [516]


@pytest.mark.parametrize("pause", [3, 63, 127, 255])
def test_the_pause_after_the_leader_is_the_hosts(pause):
    """The first byte: the pause is 8 ticks for every 1 in it and 8 more,
    so the first burst after the leader begins 2061 + 8 * (pause + 1)
    ticks after the leader's."""
    r = ran([pause, 0], 30000)
    assert steps(r) == [2061 + 8 * (pause + 1)]


def test_frames_and_a_repeat_code_from_a_paced_host():
    """Three frames and a repeat code, each pushed when the one before is
    over, as a remote control does: all are read."""
    rng = random.Random(4)
    r, want = Run(SOURCE, CLKDIV=DIV), []
    for k in range(4):
        if k == 2:
            data, found = nec.repeat(), ("repeat",)
        else:
            address, command = rng.randrange(256), rng.randrange(256)
            data, found = nec.frame(address, command), ("frame", [address, address ^ 0xFF, command, command ^ 0xFF])
        want.append(found)
        r.send(*data).clock(90000, device=readback([BIT], 2))
    assert read(r) == want


def test_two_frames_with_no_pause_between_them_run_together():
    """The program does not keep frames apart. With the next frame already
    in the FIFO its leader begins 12 ticks, two carrier cycles, after the
    last cycle of the last burst: a receiver sees one long burst and reads
    neither frame's end. The host has to push the next frame later."""
    r = ran(nec.frame(0x04, 0x08) + nec.frame(0x04, 0x09), 140000)
    ir = r.out(IR)
    rises = [t for t in range(1, len(ir)) if ir[t] and not ir[t - 1]]
    gaps = sorted({(b - a) // DIV for a, b in zip(rises, rises[1:]) if 6 * DIV < b - a < 100 * DIV})
    assert gaps == [8, 12], gaps                # 8: the leader's three parts; 12: from one frame to the next
    assert [found[0] for found in nec.read(ir, CYCLE, clock_us=0.02 * 219 / DIV)] != ["frame", "frame"]


def test_a_late_host_leaves_the_led_off():
    """The program blocks for a byte with the LED off. Bytes pushed 20,000
    clocks apart: the LED is never on for more than 2 ticks, and the frame
    is whole, with its pauses too long for a receiver."""
    r = Run(SOURCE, CLKDIV=DIV)
    for byte in nec.frame(0x04, 0x08):
        r.send(byte).clock(20000, device=readback([BIT], 2))
    r.clock(60000, device=readback([BIT], 2))
    ir = r.out(IR)
    assert max(n for level, n in model.runs(ir) if level) == 2 * DIV
    assert [count for _, count, _ in nec.bursts(ir, CYCLE)] == [342] + [21] * 33
    assert read(r) != [("frame", [0x04, 0xFB, 0x08, 0xF7])]


def test_a_clr_inside_a_burst_turns_the_led_off():
    """A CLR at a clock where the LED is on, in the leader: a tick later
    the LED is off and stays off, and the next frame is whole."""
    r = ran(nec.frame(0x04, 0x08), 3000)
    while not r.out(IR)[-1]:
        r.clock(1, device=readback([BIT], 2))
    at = len(r.out(IR))
    r.clr()
    r.clock(5000, device=readback([BIT], 2))
    after = r.out(IR)[at:]
    assert 1 not in after[DIV + 2:], model.runs(after)[:4]
    r.send(*nec.frame(0x11, 0x22)).clock(80000, device=readback([BIT], 2))
    assert nec.read(r.out(IR)[at:], CYCLE, clock_us=0.02 * 219 / DIV)[0][:2] == ("frame", [0x11, 0xEE, 0x22, 0xDD])


def test_the_start():
    """An earlier program left the LED pin high and the second pad not
    driven; a CLR does not touch pins. This program turns the LED off in
    its first tick and drives the second pad from its second."""
    r = Run("       SETP PIN 0, 1\nhold:  JMP  hold\n")
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(100)
    ir, oe = r.out(IR)[at:], r.oe(BIT)[at:]
    assert (ir.index(0), oe.index(1)) == (3, 3 + DIV), (ir.index(0), oe.index(1))
    assert 1 not in ir[3:] and 0 not in oe[3 + DIV:]


@pytest.mark.parametrize("div, delay, right", [(1, 1, True), (1, 2, True), (1, 3, False), (2, 6, True), (2, 7, False)])
def test_how_late_the_second_pad_may_read_back(div, delay, right):
    """JMP PIN looks 4 ticks after the OUT. The bit is right when the
    pad's level is back at its input up to 2 clocks later at CLKDIV 1 and
    up to 6 at CLKDIV 2, and wrong one clock later than that. At CLKDIV
    219 there are 876 clocks."""
    r = ran(nec.frame(0x04, 0x08), 16000 * div + 2000, div=div, delay=delay)
    assert (read(r, div) == [("frame", [0x04, 0xFB, 0x08, 0xF7])]) == right


def test_it_moves_two_pads_and_reads_one():
    r = ran(nec.frame(0x5A, 0xC3), 80000)
    assert r.moved(but=[IR, BIT]) == ""
    assert r.used() == ["JMP"]
    assert {arg >> 5 for _, name, arg in r.seen if name == "JMP"} <= {0, 2, 4, 6}        # always, X--, Y--, PIN


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 31 words and sends a frame and a
    repeat code: pin 3 never moves, so no word past the program's last
    was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63))
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    r.send(*nec.frame(0x04, 0x08)).clock(80000, device=readback([BIT], 2))
    r.send(*nec.repeat()).clock(20000, device=readback([BIT], 2))
    assert read(r) == [("frame", [0x04, 0xFB, 0x08, 0xF7]), ("repeat",)]
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok, at the real rate

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_a_frame_and_a_repeat_code_are_read_by_sigrok(tmp_path):
    """CLKDIV 219, 4.3 million clocks: a frame for address 0x04 and
    command 0x08 and, 72 ms after its start, a repeat code. sigrok's
    ir_nec decoder, told that the LED pin is high for on and carries a
    carrier of 38 kHz, names the leader, the four bytes, the stop bit and
    the repeat code. It checks each byte against its inverse and accepts
    5 % on every time."""
    r = Run(SOURCE)
    r.send(*nec.frame(0x04, 0x08)).clock(3_600_000, device=readback([BIT], 2))
    r.send(*nec.repeat()).clock(700_000, device=readback([BIT], 2))
    ir = r.out(IR)
    assert [found[0] for found in nec.read(ir, nec.CYCLE * 219)] == ["frame", "repeat"]
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 ir ir $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(ir):
        if now != was:
            text += [f"#{t * 20}", f"{now}ir"]
            was = now
    vcd = tmp_path / "ir.vcd"
    vcd.write_text("\n".join(text + [f"#{len(ir) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ir_nec:ir=ir:polarity=active-high:cd_freq=38000"],
                         capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert [text for text in said if text not in ("0", "1")] == [
        "AGC pulse", "Long pause", "Leader code", "Address: 0x04", "Address#: 0xFB", "Command: 0x08", "Command#: 0xF7", "Stop bit",
        "Unknown device: Unknown", "AGC pulse", "Short pause", "Stop bit", "Repeat code"], said
    assert [text for text in said if text in ("0", "1")] == [str((byte >> k) & 1) for byte in (0x04, 0xFB, 0x08, 0xF7) for k in range(8)]
