"""programs/ws2812.s read by a decoder that nobody on this project wrote:
the rgb_led_ws281x decoder of sigrok. The program runs as shipped in the
model, with a host paced like the real port; the level of DIN on every clock
is the recording, which goes into a small VCD file that sigrok-cli decodes.
This file was written by Claude; see docs/ai-use.md.

What has to come out is typed here from Worldsemi's first WS2812B data sheet
and not computed with mockingbird/ws2812.py: 24 bits for an LED, "follow the
order of GRB", the high bit of each color first, and the times

    T0H 0.4 us   T1H 0.8 us   T0L 0.85 us   T1L 0.45 us   each +-150 ns
    RES above 50 us

The color decoder checks the last of these times, since it prints RESET only
after more than 50 us, and not the first four. It calls a bit a 1 when the
line is high for more than half of the bit, and the last bit of a frame when
it is high for 625 ns or more. So for three of the LEDs sigrok's timing
decoder measures every pulse and every gap too, and those are held to the
windows above.

Without sigrok-cli on the PATH these tests are skipped. The same recording
is made on the RTL in test/test_sigrok.py.

Run alone:   python -m pytest tests/test_ws2812_sigrok.py -q
"""
import re
import shutil
import subprocess

import pytest

from bench import Run, source

SIGROK = shutil.which("sigrok-cli")
pytestmark = pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")

CLOCK_NS = 20
DIN = 0                                     # the output that the docs wire to the LEDs, not asked of the program
BYTE = 486                                  # clocks the program takes for a byte, docs/flexibility-probe.md note 14.
#                                             A slower program fails on the strip: its recording ends too early
RESET = 3000                                # 60 us in clocks: the data sheet wants a low above 50 us
HIGH = {"0": (250, 550), "1": (650, 950)}   # ns, T0H and T1H
LOW = {"0": (700, 1000), "1": (300, 600)}   # ns, T0L and T1L

# An LED: what the host pushes, the bits on the wire, the color as sigrok writes it, red first. No byte but
# 0x00 and 0xFF reads the same backwards, and no LED has two equal bytes.
ORANGE = [0x60, 0xFF, 0x00], "01100000" "11111111" "00000000", "#ff6000"
BLUE = [0x90, 0x1E, 0xFF], "10010000" "00011110" "11111111", "#1e90ff"
VIOLET = [0x2B, 0x8A, 0xE2], "00101011" "10001010" "11100010", "#8a2be2"


def record(*frames):
    """-> the level of DIN on every clock, each frame followed by a low that is long enough to latch it."""
    run = Run(source("ws2812"))
    for data in frames:
        run.send(*data).clock(len(data) * BYTE + 2 * run.host.frame + RESET)
    assert not run.host.tx, "the host still has bytes to push"
    return run.out(DIN)


def sigrok(path, line, decoder, row, clock_ns=CLOCK_NS):
    """What one row of a sigrok decoder says about a line, given as its level on every clock."""
    text = ["$timescale 10 ns $end", "$scope module pins $end", "$var wire 1 ! din $end", "$upscope $end", "$enddefinitions $end"]
    step = clock_ns // 10
    text += [f"#{t * step}\n{level}!" for t, level in enumerate(line) if t == 0 or line[t - 1] != level]
    vcd = path / "ws2812.vcd"
    vcd.write_text("\n".join([*text, f"#{len(line) * step}"]) + "\n")
    said = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder, "-A", f"{decoder.split(':')[0]}={row}"],
                          capture_output=True, text=True, timeout=120)
    assert said.stderr == "", said.stderr
    return [says.split(": ", 1)[1] for says in said.stdout.splitlines()]


def leds(path, line, row, **kw):
    return sigrok(path, line, "rgb_led_ws281x:din=din", row, **kw)


def test_the_decoder_on_the_data_sheets_own_line(tmp_path):
    """No program here: the line of one LED drawn from the data sheet's
    middle times, 10 ns a step. It shows that sigrok and the table above mean
    the same order of colors and bits."""
    line = [0] * 100
    for bit in VIOLET[1]:
        line += [1] * (80 if bit == "1" else 40) + [0] * (45 if bit == "1" else 85)
    line += [0] * 5100
    assert leds(tmp_path, line, "rgb", clock_ns=10) == ["#8a2be2"]
    assert leds(tmp_path, line, "bit:reset", clock_ns=10) == [*VIOLET[1], "RESET"]


def test_sigrok_reads_the_colors_that_were_pushed(tmp_path):
    """Two LEDs, a reset, one LED. The decoder has to read the three colors,
    every bit in its place, and a RESET after each frame and nowhere else."""
    line = record(ORANGE[0] + BLUE[0], VIOLET[0])
    assert leds(tmp_path, line, "rgb") == ["#ff6000", "#1e90ff", "#8a2be2"]
    assert leds(tmp_path, line, "bit:reset") == [*ORANGE[1], *BLUE[1], "RESET", *VIOLET[1], "RESET"]


def test_sigrok_reads_every_value_of_every_color(tmp_path):
    """A strip of 256 LEDs in one frame, in which green, red and blue each
    take all 256 values. The TX FIFO is full for most of it."""
    colors = [(k, (k + 85) % 256, 255 - k) for k in range(256)]         # green, red, blue
    line = record([value for color in colors for value in color])
    assert leds(tmp_path, line, "rgb") == [f"#{red:02x}{green:02x}{blue:02x}" for green, red, blue in colors]
    assert leds(tmp_path, line, "bit:reset").count("RESET") == 1


def test_the_times_that_sigrok_measures(tmp_path):
    """sigrok's timing decoder gives the time between every two edges: the
    high and the low of each bit in turn. Which window holds is known from the
    bit that was pushed, not guessed from the pulse. The low after the last
    bit of a frame is the reset."""
    frames = ORANGE[1] + BLUE[1], VIOLET[1]
    line = record(ORANGE[0] + BLUE[0], VIOLET[0])
    unit = {"ns": 1, "μs": 1000, "ms": 1_000_000}
    said = [re.match(r"([\d.]+) (\S+) \(", text) for text in sigrok(tmp_path, line, "timing:data=din:avg_period=0", "time")]
    times = [float(found[1]) * unit[found[2]] for found in said]
    bits = "".join(frames)
    assert len(times) == 2 * len(bits) - 1                              # no edge ends the last low
    for k, bit in enumerate(bits):
        high, low = times[2 * k], times[2 * k + 1:2 * k + 2]
        assert HIGH[bit][0] <= high <= HIGH[bit][1], f"bit {k} is a {bit} and high for {high} ns"
        if k == len(frames[0]) - 1:
            assert low[0] > 50_000, f"the reset between the frames is {low[0]} ns"
        elif low:
            assert LOW[bit][0] <= low[0] <= LOW[bit][1], f"bit {k} is a {bit} and low for {low[0]} ns"
