"""programs/bmc_tx.s in the model: the line of USB Power Delivery packets
and Qi packets. Written by Claude, like the program; see docs/ai-use.md.

The line is held on every clock to one built from biphase mark code's
definition in mockingbird/bmc.py. Where sigrok-cli is installed, its
usb_power_delivery decoder names three packets and checks their CRC, and
its qi decoder two packets and their checksum.

What is not here: the levels and edges of a real CC line, a port partner,
a Qi transmitter. The chip test is test/test_bmc_chip.py."""
import random
import shutil
import subprocess

import pytest

from bench import Run, readback, source
from mockingbird import asm, bmc, isa

SOURCE = source("bmc_tx")
TX = 8
DIV = 7
HALF = bmc.HALF * DIV
SIGROK = shutil.which("sigrok-cli")
ACCEPT = bmc.pd_message(bmc.pd_header(3))
SOURCE_CAP = bmc.pd_message(bmc.pd_header(1, 2, 3), [0x0801912C, 0x0002D12C])        # 5 V 3 A and 9 V 3 A


def expected(bits, div=DIV):
    """The driven part of a frame, a level per clock."""
    return [level for half in bmc.halves(bits) for level in [half] * (bmc.HALF * div)] + [level for level, ticks in bmc.ending(bits) for _ in range(ticks * div)]


def run(frames, div=DIV, clocks=None, delay=1, text=SOURCE):
    r = Run(text, CLKDIV=div)
    for frame in frames:
        r.send(*bmc.push(frame))
    r.clock(clocks or sum((len(f) * 24 + 300) * div + 200 * len(bmc.push(f)) for f in frames) + 400, device=readback([TX], delay))
    return r


def driven(r, start=0):
    """-> [(first clock, levels)] of every time the pad was driven."""
    out, was = [], 0
    for t, (level, drives) in enumerate(zip(r.out(TX), r.oe(TX))):
        if t < start:
            continue
        if drives and not was:
            out.append((t, []))
        if drives:
            out[-1][1].append(level)
        was = drives
    return out


# ---- the helper, by hand

def test_the_code_by_hand():
    """0 1 1 0 after a high line: low low, high low, high low, high high.
    The second halves are 0 0 0 1, and the host pushes one byte with bit 3
    set. Nine bits are a first byte of one bit and then eight."""
    assert bmc.halves([0, 1, 1, 0]) == [0, 0, 1, 0, 1, 0, 1, 1]
    assert bmc.push([0, 1, 1, 0]) == [0, 3, 0b1000]
    assert bmc.push([0, 1, 1, 0, 0, 0, 1, 1, 1]) == [1, 0, 0b0, 0b11110100]
    assert bmc.ending([0]) == [(1, 24), (0, 16)] and bmc.ending([0, 0]) == [(0, 16)]


def test_the_packets_by_hand():
    """Accept is header 0x0163: on the line 64 bits of preamble, Sync-1
    three times and Sync-2, the nibbles 3 6 1 0 as symbols, 40 bits of CRC
    and EOP, 149 bits. A Qi packet with header 0x01 and the byte 0x80 has
    the checksum 0x81: 11 ones and 33 bits, and a 0 in front."""
    assert bmc.pd_header(3) == 0x0163 and len(ACCEPT) == 149
    assert ACCEPT[:4] == [0, 1, 0, 1] and ACCEPT[64:84] == [0, 0, 0, 1, 1] * 3 + [1, 0, 0, 0, 1]
    assert ACCEPT[84:104] == [1, 0, 1, 0, 1, 0, 1, 1, 1, 0, 1, 0, 0, 1, 0, 0, 1, 1, 1, 1] and ACCEPT[-5:] == [1, 0, 1, 1, 0]
    packet = bmc.qi_packet(0x01, [0x80])
    assert packet == [0] + [1] * 11 + [0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 1] + [0, 0, 0, 0, 0, 0, 0, 0, 1, 0, 1] + [0, 1, 0, 0, 0, 0, 0, 0, 1, 1, 1]
    assert [bmc.qi_size(h) for h in (0x01, 0x51, 0x71, 0x81, 0xE2)] == [1, 5, 7, 8, 20]


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 29
    assert prog.cfg == {"SHIFT": 1, "JMPPIN": 8, "CLKDIV": 7}
    assert prog.pins == {"TX": 8}


# ---- frames

@pytest.mark.parametrize("bits", [ACCEPT, SOURCE_CAP, bmc.pd_hard_reset(), bmc.qi_packet(0x01, [0x80]), [0], [1], [1] * 40, [0] * 42],
                         ids=["accept", "source cap", "hard reset", "qi", "0", "1", "ones", "zeros"])
def test_a_frame_clock_for_clock(bits):
    """The pad is driven once, and its level is the definition's on every
    clock from the first half bit to the end of the low after the last."""
    r = run([bits])
    times = driven(r)
    assert len(times) == 1
    assert times[0][1] == expected(bits)


def test_a_qi_packet_at_its_own_rate():
    """CLKDIV 1042: 25008 clocks a bit, where 2 kbit/s has 25000."""
    bits = bmc.qi_packet(0x01, [0x80])
    r = run([bits], div=1042, clocks=len(bits) * 25008 + 60000)
    assert [levels for _, levels in driven(r)] == [expected(bits, 1042)]


def test_every_length():
    """Frames of 1 to 40 random bits, and one of 2048, at a CLKDIV at which
    the host port keeps up with a first byte of one bit too."""
    rng = random.Random(16)
    for n in range(1, 41):
        bits = [rng.randrange(2) for _ in range(n)]
        assert [levels for _, levels in driven(run([bits], div=10))] == [expected(bits, 10)], bits
    bits = [rng.randrange(2) for _ in range(2048)]
    assert [levels for _, levels in driven(run([bits], div=9))] == [expected(bits, 9)]


def test_the_times_against_the_standard():
    """USB Power Delivery: 270 to 330 kbit/s; after the last bit at least
    1 us of low and the line let go within 23 us; 25 us or more from the
    last bit to the next frame. Qi: 2 kbit/s within 4 %."""
    assert 270 <= 50000 / (24 * 7) <= 330 and abs(50e6 / (24 * 1042) / 2000 - 1) < 0.001
    for bits in ([0, 1, 0, 0], [0, 1, 0]):
        r = run([bits, bits])
        (first, levels), (second, _) = driven(r)
        after = len(levels) - len(bits) * 2 * HALF
        low = levels[::-1].index(1)
        assert 1 <= min(low, 16 * DIV) * 0.02 and after * 0.02 <= 23
        assert second - (first + len(levels)) >= 232 * DIV and 232 * DIV * 0.02 >= 25
    assert {len(bmc.ending(bits)) for bits in ([0, 1, 0, 0], [0, 1, 0])} == {1, 2}


def test_frame_after_frame():
    """Five packets pushed one after the other are five frames, whole, 232
    ticks apart."""
    frames = [ACCEPT, bmc.pd_hard_reset(), SOURCE_CAP, bmc.qi_packet(0x03, [0xFE], 25), ACCEPT]
    r = run(frames)
    times = driven(r)
    assert [levels for _, levels in times] == [expected(bits) for bits in frames]
    assert all(b - (a + len(levels)) == 232 * DIV for (a, levels), (b, _) in zip(times, times[1:]))


def test_the_first_byte_and_the_host_port():
    """At CLKDIV 7 and the port's 196 clocks a byte, a frame of 10 bits is
    whole and one of 9, whose first byte is one bit, has a half bit too
    long. A packet of USB Power Delivery starts with 5 bits, a hard reset
    with 4."""
    for bits, whole in (([0, 1] * 5, True), ([0, 1] * 4 + [0], False)):
        assert ([levels for _, levels in driven(run([bits]))] == [expected(bits)]) is whole
    assert {len(bmc.pd_message(bmc.pd_header(1, n), [0] * n)) % 8 for n in range(8)} == {5} and len(bmc.pd_hard_reset()) % 8 == 4


def test_a_byte_that_comes_late():
    """The third byte comes 2000 clocks late: the half bit before it is
    that much longer and nothing else changes."""
    bits = [1, 0] * 12
    data = bmc.push(bits)
    r = Run(SOURCE, CLKDIV=DIV)
    device = readback([TX])
    r.send(*data[:-1]).clock(5000, device=device)
    r.send(data[-1]).clock(4000, device=device)
    (_, levels), = driven(r)
    want = expected(bits)
    extra = len(levels) - len(want)
    at = 16 * 2 * HALF
    assert extra > 0 and levels[:at] == want[:at] and levels[at + extra:] == want[at:]
    assert set(levels[at:at + extra]) == {want[at - 1]}


# ---- starting, stopping and the pad

def test_a_clr_inside_a_frame():
    """CLR in a frame lets the line go within 2 ticks, and the next frame
    is whole."""
    r = Run(SOURCE, CLKDIV=DIV)
    device = readback([TX])
    r.send(*bmc.push(ACCEPT)).clock(8000, device=device)
    assert r.oe(TX)[-1] == 1
    r.clr()
    at = len(r.chip.trace)
    r.send(*bmc.push(ACCEPT)).clock(35000, device=device)
    assert not any(r.oe(TX)[at + 2 * DIV + 2:at + 5 * DIV])
    assert driven(r, at + 3 * DIV)[-1][1] == expected(ACCEPT)


def test_a_start_from_a_pad_left_driving_high():
    """Another program left the pad driven high. This one lets it go
    before it changes its level: the line is never driven low before the
    frame."""
    r = Run("       SETP PIN 8, 1\n       SETP DIR 8, 1\nhold:  JMP  hold\n", CLKDIV=DIV)
    r.clock(60)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    at = len(r.chip.trace)
    r.send(*bmc.push([0, 1, 1])).clock(4000, device=readback([TX]))
    times = driven(r, at)
    assert set(times[0][1]) == {1} and len(times[0][1]) <= 2 * DIV
    assert times[1][1] == expected([0, 1, 1])


def test_the_slowest_pad():
    """The level is read back 11 ticks after it was put on the pad. At
    CLKDIV 1 an input that follows the pad 9 clocks later is in time, and
    10 clocks later is not."""
    bits = [1, 0, 0, 1, 1, 0, 1, 0]

    def whole(delay):
        r = Run(SOURCE, CLKDIV=1)
        r.fill(*bmc.push(bits))
        r.clock(600, device=readback([TX], delay))
        return [levels for _, levels in driven(r)] == [expected(bits, 1)]
    assert whole(1) and whole(9) and not whole(10)


def test_it_moves_one_pad_and_reads_it():
    r = run([ACCEPT])
    assert r.moved(but=[TX]) == ""
    assert r.used() == ["JMP"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 29 words and sends two frames, one
    with each ending: pin 3 never moves, so no word past the program's
    last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), CLKDIV=DIV)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    frames = [[0, 1] * 6 + [0], [0, 1] * 6]
    for frame in frames:
        r.send(*bmc.push(frame))
    r.clock(12000, device=readback([TX]))
    assert [levels for _, levels in driven(r)] == [expected(frame) for frame in frames]
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

def decode(tmp_path, line, step, pin, decoder):
    """One sigrok decoder on a line, every clock written as step ns -> the
    texts of its annotations."""
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", f"$var wire 1 t {pin} $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{t * step}", f"{now}t"]
            was = now
    vcd = tmp_path / "line.vcd"
    vcd.write_text("\n".join(text + [f"#{len(line) * step}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder, "-A", decoder.split(":")[0]], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    return [line.split(": ", 1)[1] for line in out.stdout.splitlines()]


def wire(r):
    """The line with a pull-down: low while the pad is not driven."""
    return [level & drives for level, drives in zip(r.out(TX), r.oe(TX))]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_power_delivery(tmp_path):
    """Accept, a hard reset and a source's two offers. The decoder makes
    the CRC itself and warns where it is wrong; with one bit of a data
    object turned over it does."""
    line = wire(run([ACCEPT, bmc.pd_hard_reset(), SOURCE_CAP])) + [0] * 60000
    said = decode(tmp_path, line, 20, "cc1", "usb_power_delivery:cc1=cc1:fulltext=yes")
    packets = [text.split("): ", 1)[1] for text in said if text.startswith("#")]
    assert packets == ["(r2) SRC[0]: ACCEPT", "HRST",
                       "(r2) SRC[3]: SOURCE CAP - [1] [Fixed] 5V 3A (15W) [unconstrained] - [2] [Fixed] 9V 3A (27W)"], packets
    assert not [text for text in said if "ad CRC" in text], said
    symbol = 64 + 20 + 20
    wrong = list(SOURCE_CAP)
    wrong[symbol:symbol + 5] = bmc.lsb(bmc.SYMBOLS[0xD], 5)
    said = decode(tmp_path, wire(run([wrong])) + [0] * 60000, 20, "cc1", "usb_power_delivery:cc1=cc1:fulltext=yes")
    assert [text for text in said if "ad CRC" in text], said


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_qi(tmp_path):
    """Two packets of a power receiver, written with CLKDIV 1042's 20.84
    us a tick: a signal strength of 128 and a control error of -2."""
    line = [0] * 3000 + wire(run([bmc.qi_packet(0x01, [0x80]), bmc.qi_packet(0x03, [0xFE], 25)])) + [0] * 6000
    said = decode(tmp_path, line, round(20 * 1042 / DIV), "qi", "qi:qi=qi")
    assert [text for text in said if ":" in text or "hecksum" in text] == ["Signal Strength: 128", "Checksum OK", "Control Error: -2", "Checksum OK"], said
    assert not [text for text in said if "error" in text.lower() and "Control" not in text], said
