"""A recording of a real keyboard on the chip: programs/ps2_rx.s and
programs/ps2_rx_parity.s on two engines at once, both on the same two pins.
Written by Claude, like the programs; see docs/ai-use.md. The recording is
from the sigrok project, see tests/recordings/README.md. The model tests are
in tests/test_ps2_inhibit.py.

The first test is the first key of the recording with a PC, A pressed and let
go: three frames, and after each one the PC holds CLK low, the inhibit. That is
one more falling edge, 0.7 us after CLK rose. All times are as recorded, each
edge at the next clock of the chip, but for the pauses with both lines high,
which are cut to 50 us. The run ends 10 us into the third pulse. The host pops
1c f0 1c from each engine. Where sigrok-cli is installed, its ps2 decoder reads
the pins as the chip saw them and prints the same three bytes, each with the
right parity. The chip only listens, so sigrok reads the keyboard and not the
chip. The other 15 bytes of the recording are in the model tests.

The second is no recording. A device of ours sends five frames and leaves out
one clock edge of the second, and ps2_rx_parity.s gets its place back at the
idle line after the third, where ps2_rx.s stays out of step.

In both, the model is given the same levels and has the same outputs and
enables on every clock and the same bytes, and no pad is driven.

Run from test/:   make COCOTB_TEST_MODULES=test_ps2_inhibit_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play                # play.py imports test.py, which puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, ps2, recording

REPO = Path(__file__).resolve().parents[1]
RECORDING = REPO / "tests" / "recordings" / "ps2_keyboard_asdfgh.sr"
PROGRAMS = [REPO / "programs" / f"{name}.s" for name in ("ps2_rx", "ps2_rx_parity")]
KEY = [0x1C, 0xF0, 0x1C]                    # A pressed and let go


def the_same_two_pins(progs):
    """-> (CLK, DAT), the inputs that both programs listen on"""
    (pins,) = {(prog.pins["CLK"], prog.pins["DAT"]) for prog in progs}
    return pins


def first_key():
    """-> (clk, dat) of the recording until 10 us into the third inhibit pulse"""
    clk, dat = recording.play(recording.read(RECORDING, "Clock", "Data"), "Clock", "Data", pause=50 * ps2.US)
    falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]
    end = falls[len(KEY) * (ps2.BITS + 1) - 1] + 10 * ps2.US
    return clk[:end], dat[:end]


@cocotb.test(skip=not all(path.exists() for path in (RECORDING, *PROGRAMS)), timeout_time=12, timeout_unit="ms")    # three times the passing time, rounded up
async def a_recorded_key_with_the_inhibit_pulses_of_a_pc(dut):
    """Three frames with a pulse after each: both programs push the three
    bytes, as they do in the model."""
    clk, dat = first_key()
    progs = [asm.assemble(path.read_text()) for path in PROGRAMS]
    pins = the_same_two_pins(progs)
    p = await play(dut, [(eng, prog, {}, b"") for eng, prog in enumerate(progs)], len(clk),
                   levels=dict(zip(pins, (clk, dat))), idle=dict.fromkeys(pins, 1))
    for eng, path in enumerate(PROGRAMS):
        assert p.rx[eng] == KEY, f"{path.name} read {bytes(p.rx[eng]).hex(' ') or 'nothing'}, the keyboard sent {bytes(KEY).hex(' ')}"
    assert {(out, oe) for _, out, oe in p.seen} == {(0, 0)}, "a receiver drives no pad"
    assert agree(p) == "", agree(p)
    if SIGROK:
        vcd = write_vcd("sigrok_ps2_inhibit", clk=p.inp(pins[0]), data=p.inp(pins[1]))
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ps2:clk=clk:data=data", "-A", "ps2=word:parity-ok:parity-err"],
                             capture_output=True, text=True, timeout=60)
        says = [text for byte in KEY for text in (f"ps2-1: Data: {byte:02x}", "ps2-1: Parity OK")]
        assert (run.stdout.splitlines(), run.stderr) == (says, ""), f"sigrok's ps2 decoder printed {run.stdout!r} and {run.stderr!r}"
    dut._log.info(f"a recorded key on the chip: both programs read {bytes(KEY).hex(' ')} in {len(clk)} clocks, as in the model"
                  + (" and as sigrok reads the pins" if SIGROK else "; sigrok-cli is not installed"))


@cocotb.test(skip=not all(path.exists() for path in PROGRAMS), timeout_time=3, timeout_unit="ms")    # three times the passing time, rounded up
async def a_lost_clock_edge_and_an_idle_line(dut):
    """1C, E0 without its sixth clock edge, 35, an idle line of 1203 ticks, 5A
    and C3, with CLKDIV 5 and a device ten times faster than the fastest of the
    protocol, which is CLKDIV 50 and that device tick by tick. For both programs
    the eleventh edge of the second frame is the start bit of the third.
    ps2_rx_parity.s sees a stop bit of 0, waits for the idle line and reads 5A
    and C3. ps2_rx.s checks nothing and pushes a wrong byte for each frame."""
    div, times = 5, dict(high=3 * ps2.US, low=3 * ps2.US, before=75)
    clk, dat = ps2.wave(ps2.frame(0x1C, idle=250, **times), ps2.frame(0xE0, idle=250, skip=5, **times), ps2.frame(0x35, idle=250, **times),
                        ps2.frame(0x5A, idle=1203 * div + 75, **times), ps2.frame(0xC3, idle=250, **times), tail=100)
    progs = [asm.assemble(path.read_text()) for path in PROGRAMS]
    pins = the_same_two_pins(progs)
    p = await play(dut, [(eng, prog, {"CLKDIV": div}, b"") for eng, prog in enumerate(progs)], len(clk),
                   levels=dict(zip(pins, (clk, dat))), idle=dict.fromkeys(pins, 1))
    plain, checked = (bytes(p.rx[eng]).hex(" ") for eng in (0, 1))
    assert checked == "1c 5a c3", f"ps2_rx_parity.s read {checked or 'nothing'}, expected 1c 5a c3"
    assert plain == "1c 70 cd 6b", f"measured before: ps2_rx.s reads 1c 70 cd 6b, one right byte and three wrong ones. Now it read {plain or 'nothing'}"
    assert {(out, oe) for _, out, oe in p.seen} == {(0, 0)}, "a receiver drives no pad"
    assert agree(p) == "", agree(p)
    dut._log.info(f"a lost clock edge on the chip: ps2_rx_parity.s read {checked} and ps2_rx.s {plain} in {len(clk)} clocks, as in the model")
