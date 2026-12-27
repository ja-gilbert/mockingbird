"""programs/i2s_tx.s on the chip. Written by Claude, like the program; see
docs/ai-use.md. The model tests are in tests/test_i2s.py. play.py runs the
program on the chip and then in the model, and compares every pad on every
clock.

One test at the program's own CLKDIV 2, 48.83 kHz: sixteen bytes, four
pairs of samples, in the TX FIFO. From the bit that takes WS low, SCK, WS
and SD are held on every clock to the lines that mockingbird/i2s.py builds
from the format, and the reader there gives the eight words.

Where sigrok-cli is installed, its i2s decoder reads the words. It prints
a word at the falling edge of SCK after it, so not the last.

What this test leaves out: a host that pushes while the engine runs, which
the model tests have; and any DAC on the pins.

Run from test/:   make COCOTB_TEST_MODULES=test_i2s_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, i2s

SOURCE = Path(__file__).resolve().parents[1] / "programs" / "i2s_tx.s"
SCK, WS, SD = 0, 1, 2
DIV = 2
PAIRS = [(0x1234, 0xABCD), (0x8001, 0x7FFE), (0x0000, 0xFFFF), (0x5555, 0xAAAA)]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


@cocotb.test(skip=not SOURCE.exists(), timeout_time=1, timeout_unit="ms")         # three times the passing time, rounded up
async def four_pairs_of_samples(dut):
    """Eight words of 16 bits on three pins, every pad as in the model on
    every clock."""
    p = await play(dut, [(0, asm.assemble(SOURCE.read_text()), {"CLKDIV": DIV}, i2s.fifo(PAIRS))], 4400)
    sck, ws, sd = p.out(SCK), p.out(WS), p.out(SD)
    words = [(side, value) for pair in PAIRS for side, value in zip("LR", pair)]
    wrong = []
    got = [word[:3] for word in i2s.read(sck, ws, sd)]
    if got != [("R", 2, 0)] + [(side, 16, value) for side, value in words]:
        wrong.append(f"the lines read as {got}; expected two bits and then {[(side, hex(value)) for side, value in words]}")
    else:
        at = sck.index(0, sck.index(1))
        for name, line, want in zip(("SCK", "WS", "SD"), (sck, ws, sd), i2s.lines(PAIRS, DIV)):
            line = line[at:at + len(want)]
            if line != want:
                t = next(k for k, (a, b) in enumerate(zip(line, want)) if a != b)
                wrong.append(f"{name} differs from the format's line {t} clocks after the bit in which WS first goes low")
    ours = 1 << SCK | 1 << WS | 1 << SD
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the program does not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if p.rx[0]:
        wrong.append(f"the program pushes nothing, and the host popped {bytes(p.rx[0]).hex(' ')}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("i2s_tx on the chip: " + "; ".join(wrong))
    dut._log.info(f"i2s_tx: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        vcd = write_vcd("sigrok_i2s", sck=sck, ws=ws, sd=sd)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "i2s:sck=sck:ws=ws:sd=sd"], capture_output=True, text=True, timeout=60)
        said = [text.split(": ", 1)[1] for text in run.stdout.splitlines()]
        says = [f"{'Left' if side == 'L' else 'Right'} channel: {value:08x}" for side, value in words[:-1]]
        if (said, run.stderr) != (says, ""):
            stop(f"sigrok's i2s decoder printed {said} and the table says {says}; stderr {run.stderr!r}")
