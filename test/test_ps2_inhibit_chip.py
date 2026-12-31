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

The third loses each of the eleven edges of a frame in turn, the start
bit's first, in eleven runs, with a byte that is read differently at each
place but the last two. The fourth loses no edge: a frame with a stop bit of
0, and after it good frames at the least gap of the protocol and one after
half the wait, which ps2_rx_parity.s loses until the line has been idle.

In all four, the model is given the same levels and has the same outputs and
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


TEN = dict(high=3 * ps2.US, low=3 * ps2.US, before=75)     # with CLKDIV 5: the fastest device of the protocol and CLKDIV 50, tick by tick
QUIET = 1203 * 5 + 75                                       # an idle line for the wait of ps2_rx_parity.s, and DAT 75 clocks ahead
LOST = 0x55                                                 # on the wire 0 1 0 1 0 1 0 1 0 1 1: each bit but the last differs from the one before
# What ps2_rx.s and ps2_rx_parity.s pop when 55 comes without its edge 0, 1, ... 10, and 35 and 5A after it. Measured.
WITHOUT_EDGE = [("d5 cd", "d5"), ("aa cd", "5a"), ("ab cd", "5a"), ("a9 cd", "5a"), ("ad cd", "5a"), ("a5 cd", "5a"),
                ("b5 cd", "5a"), ("95 cd", "5a"), ("d5 cd", "5a"), ("55 cd", "5a"), ("55 cd", "5a")]


async def on_both(dut, clk, dat):
    """These levels on the two pins of both programs at CLKDIV 5 -> (the run, what ps2_rx.s popped, what ps2_rx_parity.s popped)"""
    progs = [asm.assemble(path.read_text()) for path in PROGRAMS]
    pins = the_same_two_pins(progs)
    p = await play(dut, [(eng, prog, {"CLKDIV": 5}, b"") for eng, prog in enumerate(progs)], len(clk),
                   levels=dict(zip(pins, (clk, dat))), idle=dict.fromkeys(pins, 1))
    assert {(out, oe) for _, out, oe in p.seen} == {(0, 0)}, "a receiver drives no pad"
    assert agree(p) == "", agree(p)
    return (p, *(bytes(p.rx[eng]).hex(" ") for eng in (0, 1)))


@cocotb.test(skip=not all(path.exists() for path in PROGRAMS), timeout_time=20, timeout_unit="ms")    # three times the passing time, rounded up
async def a_lost_clock_edge_at_each_of_the_eleven_places(dut):
    """55 without one of its clock edges, 35 at once after it, and 5A after an
    idle line of 1203 ticks. That is eleven runs, each from a reset, one for
    each edge of 55, the start bit's first. Device and CLKDIV as in the test
    before. The bits of 55 on the wire are 0 1 0 1 0 1 0 1 0 1 1, so what
    ps2_rx.s reads without an edge, and it checks nothing, differs from place
    to place: the test would not pass with another edge left out. Only the
    last two places are alike, the parity bit and the stop bit, both 1. And d5
    is read at two places, the start bit and the last data bit, where
    ps2_rx_parity.s tells them apart.

    At ten places ps2_rx_parity.s pops 5A and nothing else: the eleventh edge
    it counts is the start bit of 35, a 0, and it waits for the idle line. At
    the start bit's place it does worse. The edge of the first data bit comes
    with DAT high and is passed over as a PC's pulse would be, the next bit, a
    0, is taken for the start bit, and what follows fits by chance: d5 is
    pushed with the right parity and a stop bit of 1, which is the first bit
    of 35. It is out of step then, and 5A is lost too. The model tests have
    this at two places of a recording.

    Measured. The model is given the same lines and pops the same."""
    popped = []
    for edge in range(ps2.BITS):
        clk, dat = ps2.wave(ps2.frame(LOST, idle=250, skip=edge, **TEN), ps2.frame(0x35, idle=250, **TEN), ps2.frame(0x5A, idle=QUIET, **TEN), tail=100)
        _, plain, checked = await on_both(dut, clk, dat)
        popped.append((plain, checked))
    assert popped == WITHOUT_EDGE, f"measured before: {WITHOUT_EDGE}. Now the two programs popped {popped}"
    assert len(set(popped)) == ps2.BITS - 1 and popped[9] == popped[10], "ten different results, the last two places alike"
    dut._log.info(f"a lost clock edge at each of the eleven places on the chip: ps2_rx.s and ps2_rx_parity.s popped {popped}, as in the model")


@cocotb.test(skip=not all(path.exists() for path in PROGRAMS), timeout_time=3, timeout_unit="ms")    # three times the passing time, rounded up
async def a_stop_bit_of_0_and_frames_at_the_least_gap(dut):
    """No edge is lost here. 1C, F0 with a stop bit of 0, then 35 and 5A, each
    after the least gap of the protocol, 50 us and here 5, then 1B after an
    idle line of 600 ticks, half the wait, then an idle line of 1203 ticks, C3
    and 77. ps2_rx_parity.s pops 1c c3 77: it drops F0, and it loses the three
    good frames that follow before the line has been idle for its wait, which
    is the price of that wait. ps2_rx.s checks nothing and pops all seven."""
    clk, dat = ps2.wave(ps2.frame(0x1C, idle=250, **TEN), ps2.frame(0xF0, idle=250, stop=0, **TEN), ps2.frame(0x35, idle=250, **TEN),
                        ps2.frame(0x5A, idle=250, **TEN), ps2.frame(0x1B, idle=600 * 5, **TEN), ps2.frame(0xC3, idle=QUIET, **TEN),
                        ps2.frame(0x77, idle=250, **TEN), tail=100)
    p, plain, checked = await on_both(dut, clk, dat)
    assert checked == "1c c3 77", f"ps2_rx_parity.s read {checked or 'nothing'}, expected 1c c3 77"
    assert plain == "1c f0 35 5a 1b c3 77", f"ps2_rx.s read {plain or 'nothing'}, expected 1c f0 35 5a 1b c3 77"
    dut._log.info(f"a stop bit of 0 and frames at the least gap on the chip: ps2_rx_parity.s read {checked} and ps2_rx.s {plain} in {len(clk)} clocks, as in the model")
