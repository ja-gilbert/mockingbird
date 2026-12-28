"""Four devices on the SPI controller of programs/spi_master.s as it
shipped: the MAX7219 LED display driver, the 74HC595 shift register, a
WS2801 LED string and an APA102 LED string. Written by Claude; see
docs/ai-use.md. No program is new here.

spi_master.s takes a count and that many bytes, holds CS low around them
and lets it go high after the last. The MAX7219 takes 16 bits and loads
them on the rising edge of CS; the 74HC595 copies its shift register to
its outputs on the same edge; the two LED strings need no CS. The runs are
at CLKDIV 3, where SCK is 2.78 MHz and every time of the program is 60 ns
or more. Where sigrok-cli is installed, its max7219 decoder names the
registers written and its rgb_led_spi decoder the colours of the WS2801
string, both on top of its spi decoder.

What is not here: none of the four devices has been on the pins, and the
74HC595 and the APA102 are read by a few lines written in this file, not
by an outside decoder.
"""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import model

SOURCE = source("spi_master")
MISO, CS, SCK, MOSI = 0, 2, 3, 4
DIV = 3
SIGROK = shutil.which("sigrok-cli")


def ran(frames, pop=True, clocks=None):
    """The frames, each a list of bytes, pushed with their counts by a
    paced host that also pops what the program received."""
    r = Run(SOURCE, pop=pop, CLKDIV=DIV)
    for frame in frames:
        r.send(len(frame) - 1, *frame)
    r.clock(clocks or sum(len(frame) + 1 for frame in frames) * 400 + 2000)
    return r


def on_the_wire(r):
    """-> [[bytes of one CS low time]], MOSI taken on the rising edges of SCK."""
    cs, sck, mosi = r.out(CS), r.out(SCK), r.out(MOSI)
    frames, bits = [], None
    for t in range(1, len(cs)):
        if cs[t - 1] and not cs[t]:
            bits = []
        if bits is not None and sck[t] and not sck[t - 1]:
            bits.append(mosi[t])
        if cs[t] and not cs[t - 1] and bits is not None:
            assert len(bits) % 8 == 0, len(bits)
            frames.append([int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, len(bits), 8)])
            bits = None
    return frames


def sigrok(tmp_path, r, decoder):
    names = ("cs", "sck", "mosi")
    text = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in names] + ["$upscope $end", "$enddefinitions $end"]
    was = None
    for t, now in enumerate(zip(r.out(CS), r.out(SCK), r.out(MOSI))):
        if now != was:
            text += [f"#{t * 20}"] + [f"{level}{n}" for level, n in zip(now, names)]
            was = now
    vcd = tmp_path / "spi.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.out(CS)) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", f"spi:clk=sck:mosi=mosi:cs=cs,{decoder}", "-A", decoder],
                         capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    return [line.split(": ", 1)[1] for line in run.stdout.splitlines()]


# ---- MAX7219

MAX7219 = [(0x0F, 0x00), (0x0C, 0x01), (0x0B, 0x07), (0x0A, 0x08), (0x09, 0xFF)] + [(digit, digit + 2) for digit in range(1, 9)]


def test_max7219_frames_and_times():
    """Thirteen writes of a register number and a value, each its own
    frame: display test off, shutdown off, scan limit, intensity, decode
    mode and eight digits. CS is low around exactly 16 bits each time.
    Against the MAX7219 data sheet's times: CS low 25 ns or more before
    the first rising edge of SCK (here 360 or more, since the program
    takes CS low and then waits for the byte), data set up 25 ns or more
    before a rising edge (here 60), SCK high and low 50 ns or more (here
    180 each), and CS high 50 ns or more between frames."""
    r = ran([list(pair) for pair in MAX7219])
    assert on_the_wire(r) == [list(pair) for pair in MAX7219]
    assert len(r.rx) == 2 * len(MAX7219)
    cs, sck, mosi = r.out(CS), r.out(SCK), r.out(MOSI)
    rises = [t for t in range(1, len(sck)) if sck[t] and not sck[t - 1]]
    falls = [t for t in range(1, len(cs)) if cs[t - 1] and not cs[t]]
    assert min(min(e for e in rises if e > t) - t for t in falls) >= 18                      # 360 ns
    changes = [t for t in range(1, len(mosi)) if mosi[t] != mosi[t - 1]]
    assert min(min(e for e in rises if e >= t) - t for t in changes) == 3                    # 60 ns
    assert {n for level, n in model.runs(sck)[1:-1] if n < 50} == {9}                        # 180 ns
    assert min(n for level, n in model.runs(cs)[2:-1] if level) >= 3


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_max7219_is_read_by_sigrok(tmp_path):
    said = sigrok(tmp_path, ran([list(pair) for pair in MAX7219]), "max7219")
    assert said == ["Display test: off", "Shutdown: off", "Scan limit: 8", "Intensity: 8", "Decode: 0b11111111"] + [
        f"Digit {digit}: {digit + 2:02X}" for digit in range(1, 9)], said


# ---- 74HC595

def outputs_595(r, chips):
    """What a chain of 74HC595s shows after every rising edge of CS on
    their RCLK: SCK's rising edge shifts MOSI in, and the first chip's
    last bit goes on to the next chip."""
    cs, sck, mosi = r.out(CS), r.out(SCK), r.out(MOSI)
    shift, shown = 0, []
    for t in range(1, len(cs)):
        if sck[t] and not sck[t - 1]:
            shift = ((shift << 1) | mosi[t]) & ((1 << 8 * chips) - 1)
        if cs[t] and not cs[t - 1] and t > 10:
            shown.append(shift)
    return shown


def test_74hc595_one_and_two_in_a_chain():
    """CS is the register clock: its rising edge after the last bit puts
    the byte on the outputs. One chip takes one byte a frame; two in a
    chain take two, and the first byte sent ends in the second chip."""
    values = [0xA5, 0x00, 0xFF, 0x01, 0x80]
    assert outputs_595(ran([[value] for value in values]), 1) == values
    pairs = [(0x12, 0x34), (0xFF, 0x00), (0x80, 0x01)]
    assert outputs_595(ran([list(pair) for pair in pairs]), 2) == [a << 8 | b for a, b in pairs]


# ---- LED strings

LEDS = [(255, 128, 0), (0, 255, 0), (1, 2, 3), (255, 255, 255), (0, 0, 0), (16, 32, 64)]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_ws2801_is_read_by_sigrok(tmp_path):
    """A WS2801 string takes three bytes for every LED, red first, and
    shows them when SCK has been low for 500 us, which is the host's wait.
    sigrok's rgb_led_spi decoder names the six colours."""
    r = ran([[level for led in LEDS for level in led]])
    assert sigrok(tmp_path, r, "rgb_led_spi") == [f"#{red:02x}{green:02x}{blue:02x}" for red, green, blue in LEDS]


def test_apa102_frames():
    """An APA102 string takes 32 bits of 0, then for every LED three 1s,
    five bits of brightness, blue, green and red, and then 32 bits of 1.
    The bytes on MOSI are those, in one frame of 32 bytes."""
    data = [0] * 4 + [byte for red, green, blue in LEDS for byte in (0xE0 | 31, blue, green, red)] + [0xFF] * 4
    got = on_the_wire(ran([data]))
    assert got == [data]
    leds = [tuple(got[0][k + 3:k:-1]) for k in range(4, 4 + 4 * len(LEDS), 4)]
    assert leds == LEDS and all(byte >> 5 == 7 for byte in got[0][4:-4:4])


def test_the_host_has_to_pop_what_it_does_not_want():
    """The program pushes a received byte for every byte it sends, also
    to a device that sends nothing. A host that does not pop: after 16
    bytes the RX FIFO is full, and the program sends the 17th and stops
    there with SCK low until the host pops."""
    r = ran([list(range(24))], pop=False, clocks=24 * 400 + 2000)
    sck = r.out(SCK)
    assert sum(1 for t in range(1, len(sck)) if sck[t] and not sck[t - 1]) == 17 * 8
    assert sck[-1] == 0 and r.out(CS)[-1] == 0
    r.host.pop = True
    r.clock(24 * 400)
    assert on_the_wire(r) == [list(range(24))] and len(r.rx) == 24
