"""An EM4100 RFID tag's code sent by programs/manchester_tx.s as it shipped.
Written by Claude; see docs/ai-use.md. No program is new here; the 64 bits
are made in mockingbird/rfid.py.

A tag sends its 64 bits over and over, in Manchester code with 64 periods
of the reader's 125 kHz to a bit. A frame of the program is 256 bytes at
most, 32 times the tag without a gap. A bit is 16 ticks, so 512 us is
CLKDIV 1600. Most tests run faster. Where sigrok-cli is installed, its
em4100 decoder reads the line.

What is not here: a coil. A real tag has no clock of its own: it counts the
reader's 125 kHz, and the chip does not, so its bits drift against the
reader's field by the difference of the two clocks. Reading a tag is not
here either. Which half of a 1 loads the coil is drawn in the tag's data
sheet and not written, and the circuit at the pin turns it over too, so the
host can have both: the tag's bits inverted are the other way round on the
line."""
import shutil
import subprocess

import pytest

from bench import Run, readback, source
from mockingbird import manchester, rfid

SOURCE = source("manchester_tx")
TX, DIV = 8, 5
SIGROK = shutil.which("sigrok-cli")
NUMBER = 0x0600AB12CD


def sent(number, times, div=DIV, flip=0):
    data = [byte ^ flip for byte in rfid.packed(rfid.em4100(number) * times)]
    r = Run(SOURCE, CLKDIV=div)
    r.send(len(data) - 1, *data).clock(len(data) * 128 * div + 60 * div + 1000, device=readback([TX]))
    return r


def test_the_64_bits_by_hand():
    """0600AB12CD: the rows 0 6 0 0 A B 1 2 C D with their parities, and the
    parity of the columns, the exclusive or of the ten: 5."""
    want = "111111111" + "00000 01100 00000 00000 10100 10111 00011 00101 11000 11011".replace(" ", "") + "0101" + "0"
    bits = rfid.em4100(NUMBER)
    assert "".join(map(str, bits)) == want
    assert rfid.read_em4100(bits) == NUMBER and rfid.read_em4100(bits[20:] + bits + bits[:10]) == NUMBER


def test_a_wrong_bit_is_no_tag():
    bits = rfid.em4100(NUMBER)
    for at in range(64):
        wrong = list(bits)
        wrong[at] ^= 1
        assert rfid.read_em4100(wrong) is None, at


@pytest.mark.parametrize("number", [0, NUMBER, (1 << 40) - 1])
def test_a_tag_on_the_line(number):
    """Three times the tag in one frame, with no gap: 192 bits."""
    line = sent(number, 3).out(TX)
    (_, bits), = manchester.decode(line, 8 * DIV)
    assert bits == rfid.em4100(number) * 3


def test_the_longest_frame():
    """32 times the tag, 32.8 ms each at the tag's own rate."""
    (_, bits), = manchester.decode(sent(NUMBER, 32).out(TX), 8 * DIV)
    assert bits == rfid.em4100(NUMBER) * 32


def test_at_the_tags_own_rate():
    """CLKDIV 1600: every half bit is 256 us, 12800 clocks."""
    line = sent(NUMBER, 1, 1600).out(TX)
    edges = [t for t in range(1, len(line)) if line[t] != line[t - 1]]
    assert {b - a for a, b in zip(edges, edges[1:])} == {12800, 25600} and 12800 * 20 * 2 == 64 * 8000
    (_, bits), = manchester.decode(line, 12800)
    assert bits == rfid.em4100(NUMBER)


def test_two_frames_and_the_pause_between_them():
    """After the last half bit the line is low for 37 ticks or more, here
    exactly that, since the next frame is waiting; after the second it
    stays low. 37 ticks are 1.2 ms at the tag's own rate."""
    data = rfid.packed(rfid.em4100(NUMBER))
    r = Run(SOURCE, CLKDIV=DIV)
    r.send(7, *data, 7, *data).clock(2 * 64 * 16 * DIV + 200 * DIV + 1000, device=readback([TX]))
    line = r.out(TX)
    (a, first), (b, second) = manchester.decode(line, 8 * DIV)
    assert first == second == rfid.em4100(NUMBER)
    end = a + 64 * 16 * DIV
    assert b - end == 37 * DIV and not any(line[end:b]) and not any(line[b + 64 * 16 * DIV:])


def test_the_other_way_round():
    """The same tag with every byte inverted: between the same two clocks
    the line has the other level, 128 half bits of it."""
    line, other = sent(NUMBER, 1).out(TX), sent(NUMBER, 1, flip=0xFF).out(TX)
    (at, bits), = manchester.decode(line, 8 * DIV)
    assert bits == rfid.em4100(NUMBER)
    start = line.index(1) - 8 * DIV                         # the first half of the first 1 is low
    assert other.index(1) == start
    assert all(a != b for a, b in zip(line[start:start + 1024 * DIV], other[start:start + 1024 * DIV]))


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
@pytest.mark.parametrize("flip, polarity", [(0, "active-low"), (0xFF, "active-high")])
def test_sigrok_reads_the_tag(tmp_path, flip, polarity):
    """The line of CLKDIV 5, written with 1600's times. The decoder takes
    the first tag it can be sure of; its active-low is this program's
    convention, a 1 as low and then high. With the bytes inverted it takes
    active-high."""
    line = sent(NUMBER, 3, flip=flip).out(TX)
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 t data $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{t * 32 // 5}", f"{now}t"]
            was = now
    vcd = tmp_path / "tag.vcd"
    vcd.write_text("\n".join(text + [f"#{len(line) * 32 // 5}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", f"em4100:data=data:polarity={polarity}", "-A", "em4100"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert "Tag: 0600AB12CD" in said, [text for text in said if len(text) > 1]
