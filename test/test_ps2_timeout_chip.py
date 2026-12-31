"""programs/ps2_rx_timeout.s on the chip: a recording of a real keyboard, a
lost clock edge at each place of a frame, and wrong frames with a frame that
the host cuts short. Written by Claude, like the program; see docs/ai-use.md.
The recording is from the sigrok project, see tests/recordings/README.md. The
model tests are in tests/test_ps2_timeout.py.

The first test is the first key of the recording with a PC, A pressed and let
go: three frames, and after each one the PC holds CLK low, which is one more
falling edge, 0.7 us after CLK rose. All times are as recorded, each edge at
the next clock of the chip, but for the pauses with both lines high, which are
cut to 100 us: the program begins with a wait for an idle line of 86 us. The
run ends 10 us into the third pulse. The host pops 1c f0 1c. Where sigrok-cli
is installed, its ps2 decoder reads the pins as the chip saw them and prints
the same three bytes, each with the right parity. The chip only listens, so
sigrok reads the keyboard and not the chip.

The other two are no recordings. A device of ours, ten times faster than the
fastest of the protocol, with CLKDIV 5: that is CLKDIV 50 and the protocol's
device tick by tick.

In all three the model is given the same levels and has the same outputs and
enables on every clock and the same bytes, and no pad is driven.

Run from test/:   make COCOTB_TEST_MODULES=test_ps2_timeout_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play                # play.py imports test.py, which puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, ps2, recording

REPO = Path(__file__).resolve().parents[1]
RECORDING = REPO / "tests" / "recordings" / "ps2_keyboard_asdfgh.sr"
PROGRAM = REPO / "programs" / "ps2_rx_timeout.s"
KEY = [0x1C, 0xF0, 0x1C]                    # A pressed and let go
DIV = 5                                     # for the device of ours: a tick of 0.1 us
TEN = dict(high=3 * ps2.US, low=3 * ps2.US, before=75)      # the fastest clock of the protocol, ten times faster
IDLE, LATE = 86 * DIV, 160 * DIV            # the idle line after a fault, and after one found at the end of a frame


async def on_the_chip(dut, clk, dat, **cfg):
    prog = asm.assemble(PROGRAM.read_text())
    pins = prog.pins["CLK"], prog.pins["DAT"]
    p = await play(dut, [(0, prog, cfg, b"")], len(clk), levels=dict(zip(pins, (clk, dat))), idle=dict.fromkeys(pins, 1))
    assert {(out, oe) for _, out, oe in p.seen} == {(0, 0)}, "a receiver drives no pad"
    assert agree(p) == "", agree(p)
    return p, pins


@cocotb.test(skip=not (RECORDING.exists() and PROGRAM.exists()), timeout_time=12, timeout_unit="ms")    # three times the passing time, rounded up
async def a_recorded_key_with_the_pulls_of_a_pc(dut):
    """Three frames with a pull on CLK after each: the program pushes the
    three bytes, as it does in the model."""
    clk, dat = recording.play(recording.read(RECORDING, "Clock", "Data"), "Clock", "Data", pause=100 * ps2.US)
    falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]
    end = falls[len(KEY) * (ps2.BITS + 1) - 1] + 10 * ps2.US
    p, pins = await on_the_chip(dut, clk[:end], dat[:end])
    assert p.rx[0] == KEY, f"read {bytes(p.rx[0]).hex(' ') or 'nothing'}, the keyboard sent {bytes(KEY).hex(' ')}"
    if SIGROK:
        vcd = write_vcd("sigrok_ps2_timeout", clk=p.inp(pins[0]), data=p.inp(pins[1]))
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ps2:clk=clk:data=data", "-A", "ps2=word:parity-ok:parity-err"],
                             capture_output=True, text=True, timeout=60)
        says = [text for byte in KEY for text in (f"ps2-1: Data: {byte:02x}", "ps2-1: Parity OK")]
        assert (run.stdout.splitlines(), run.stderr) == (says, ""), f"sigrok's ps2 decoder printed {run.stdout!r} and {run.stderr!r}"
    dut._log.info(f"a recorded key on the chip: the program read {bytes(KEY).hex(' ')} in {end} clocks, as in the model"
                  + (" and as sigrok reads the pins" if SIGROK else "; sigrok-cli is not installed"))


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=6, timeout_unit="ms")    # three times the passing time, rounded up
async def a_lost_clock_edge_at_each_of_the_eleven_places(dut):
    """Eleven times: e0 without one of its falling edges, the start bit's
    first and the stop bit's last, and a good frame when CLK has been high for
    160 ticks. Each e0 is lost alone: the host pops the eleven good bytes, 40
    to 4a, and nothing else.

    The program does the same at every place, so what it pops cannot show
    that the edge was left out where the test says. The pins show it: the
    clocks at which CLK fell on the chip's input are compared with the places
    of the edges worked out here, eleven to a frame, one slot of high and low
    apart, without edge k of the k-th e0."""
    made, want = [], [0x40 + k for k in range(ps2.BITS)]
    for k, byte in enumerate(want):
        made += [ps2.frame(0xE0, idle=LATE, skip=k, **TEN), ps2.frame(byte, idle=LATE, **TEN)]
    clk, dat = ps2.wave(*made, tail=100)
    p, pins = await on_the_chip(dut, clk, dat, CLKDIV=DIV)
    assert p.rx[0] == want, f"read {bytes(p.rx[0]).hex(' ') or 'nothing'}, expected {bytes(want).hex(' ')}"
    slot, places, begin = TEN["high"] + TEN["low"], [], 0
    for k in range(ps2.BITS):
        for without in (k, None):                           # e0 without edge k, then the good frame
            places += [begin + LATE + bit * slot for bit in range(ps2.BITS) if bit != without]
            begin += LATE + (ps2.BITS - 1) * slot + TEN["low"]
    line = p.inp(pins[0])
    fell = [t for t in range(1, len(line)) if line[t - 1] and not line[t]]
    assert [t - fell[0] for t in fell] == [t - places[0] for t in places], "CLK fell on the pin at other clocks than the eleven places ask for"
    dut._log.info(f"a lost clock edge at each of eleven places on the chip: that frame alone is lost, in {len(clk)} clocks, as in the model")


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=2, timeout_unit="ms")    # three times the passing time, rounded up
async def wrong_frames_and_a_frame_that_the_host_cuts_short(dut):
    """55, aa with the wrong parity bit, 00 when CLK has been high for 86
    ticks, ff with a stop bit of 0, 1c after 86 ticks again, then 5a up to
    its fifth bit, where the host holds CLK low for 10 us, ten times faster
    as all else, and 5a once more 5 us after the host let go. The host pops
    55 00 1c 5a."""
    cut = ps2.frame(0x5A, idle=250, **TEN)
    end = 250 + 4 * (TEN["high"] + TEN["low"]) + TEN["low"]
    held = cut[0][:end] + [0] * 350, cut[1][:end] + [cut[1][end - 1]] * 250 + [1] * 100
    made = [ps2.frame(0x55, idle=IDLE, **TEN), ps2.frame(0xAA, idle=250, parity_ok=False, **TEN), ps2.frame(0x00, idle=IDLE, **TEN),
            ps2.frame(0xFF, idle=250, stop=0, **TEN), ps2.frame(0x1C, idle=IDLE, **TEN), held, ps2.frame(0x5A, idle=250, **TEN)]
    clk, dat = ps2.wave(*made, tail=100)
    p, _ = await on_the_chip(dut, clk, dat, CLKDIV=DIV)
    read = bytes(p.rx[0]).hex(" ")
    assert read == "55 00 1c 5a", f"read {read or 'nothing'}, expected 55 00 1c 5a"
    dut._log.info(f"wrong frames and a frame cut short on the chip: the program read {read} in {len(clk)} clocks, as in the model")
