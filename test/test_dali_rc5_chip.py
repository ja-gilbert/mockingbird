"""programs/dali_query.s and programs/rc5_rx.s on the chip. Written by
Claude, like the programs; see docs/ai-use.md. The model tests are in
tests/test_dali_query.py and tests/test_rc5_rx.py. play.py runs the
programs on the chip and then in the model from the inputs the chip had,
and compares every pad on every clock.

Engine 0 is the DALI controller, with TX on output 0 and RX on input 1.
The bus and a control gear are simulated (dali.Gear): the gear reads each
forward frame off the bus and answers the first query with 0xa5 and the
second not at all. Engine 1 is the RC-5 receiver with RX moved to input
2, on which a receiver module's output for two frames is played. Both run
with a tick of 4 clocks to keep the run short; every time of a program
is the same number of ticks at any CLKDIV.

What this test leaves out: a control gear at another speed or with a
broken answer, a remote control at another speed, noise, a host that pops
while the engines run, which the model tests have; and any real bus,
control gear, receiver module or remote control.

Run from test/:   make COCOTB_TEST_MODULES=test_dali_rc5_chip
"""
from pathlib import Path

import cocotb

from play import agree, play
from mockingbird import asm, dali, irp, isa

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
QUERY, RC5 = (PROGRAMS / f"{name}.s" for name in ("dali_query", "rc5_rx"))
TX, RX, IR = 0, 1, 2
DIV = 4
HALF = 8 * DIV
FRAMES = [dali.command(dali.short(5), 144), dali.command(dali.short(5), 161)]
KEYS = [(5, 53, 0), (20, 12, 1)]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


@cocotb.test(skip=not all(path.exists() for path in (QUERY, RC5)), timeout_time=1800, timeout_unit="us")     # three times the passing time, rounded up
async def two_queries_of_a_control_gear_and_two_keys_of_a_remote_control(dut):
    """A query that is answered and one that is not on one engine, two
    RC-5 frames on another, every pad as in the model on every clock."""
    gear = dali.Gear(TX, RX, HALF, lambda first, second: 0xA5 if second == 144 else None)
    remote = [1] * 1500
    for key in KEYS:
        remote += [level for level in irp.rc5_line(*key, half=1) for _ in range(HALF)] + [1] * (40 * DIV)

    def device(t, out, oe):
        levels = gear(t, out, oe)
        levels[IR] = remote[len(gear.wire) - 1] if len(gear.wire) <= len(remote) else 1
        return levels

    text = RC5.read_text()
    for old, new in ((".pin RX 1\n", f".pin RX {IR}\n"), (".cfg JMPPIN 1\n", f".cfg JMPPIN {IR}\n")):
        assert text.count(old) == 1
        text = text.replace(old, new)
    loads = [(1, asm.assemble(text), {"CLKDIV": DIV}, []),
             (0, asm.assemble(QUERY.read_text()), {"CLKDIV": DIV}, FRAMES[0] + FRAMES[1])]
    p = await play(dut, loads, (242 + 272 + 88 + 144 + 302 + 272 + 270 + 8) * DIV, device=device, idle={RX: 0, IR: 1})
    wrong = []

    if gear.frames != [tuple(frame) for frame in FRAMES]:
        wrong.append(f"the control gear read the forward frames {gear.frames}; expected {FRAMES}")
    if p.rx[0] != [0xA5, dali.ANSWER, 0, dali.NONE]:
        wrong.append(f"the host popped {bytes(p.rx[0]).hex(' ') or 'nothing'} from the DALI engine; expected a5 00 for the answer and 00 08 for none")
    if irp.rc5_frames(p.rx[1]) != KEYS or len(p.rx[1]) != 4:
        wrong.append(f"the host popped {bytes(p.rx[1]).hex(' ') or 'nothing'} from the RC-5 engine, which reads as {irp.rc5_frames(p.rx[1])}; expected {KEYS}")
    status = [p.status[engine] for engine in (0, 1)]
    if not status[0] & isa.ST_TX_EMPTY or any(byte & isa.ST_RX_OVF for byte in status):
        wrong.append(f"the status bytes are {[f'{byte:#04x}' for byte in status]}; every byte should be taken and none lost")
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~(1 << TX) or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("dali_query and rc5_rx on the chip: " + "; ".join(wrong))
    dut._log.info(f"a DALI query with its answer, one without, and two RC-5 frames: chip and model agree on all pads on {len(p.seen)} clocks")
