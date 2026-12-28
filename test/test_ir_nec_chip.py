"""programs/ir_nec_tx.s on the chip. Written by Claude, like the program;
see docs/ai-use.md. The model tests are in tests/test_ir_nec.py. play.py
runs the program on the chip and then in the model from the inputs the
chip had, and compares every pad on every clock.

One test with two engines at once, each with the program on pins of its
own. Engine 0 sends a frame for address 0x04 and command 0x08; engine 1
sends a repeat code. The second pad of each engine is looped back to its
input by the bench, as a pad does by itself. The reader of
mockingbird/nec.py reads both LED pins, and the bursts and the steps
between them are counted in ticks.

The run is at CLKDIV 2, where the frame takes 0.64 ms, not at the CLKDIV
219 of the protocol, where it takes 68 ms: that would be two and a half
hours at gate level. Every time of the program is a number of ticks, so
the lines are those of CLKDIV 219 with every tick 109.5 times shorter.
Where sigrok-cli is installed, its ir_nec decoder reads the two lines from
a file in which every clock is written 109.5 times as long as it was. It
names the frame's stop bit only when another burst follows, which engine
0's line does not have. The model test runs a frame and then a repeat code
at CLKDIV 219 itself, and there it names that too.

What this test leaves out: more than one frame; and any LED or receiver.

Run from test/:   make COCOTB_TEST_MODULES=test_ir_nec_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, nec

SOURCE = Path(__file__).resolve().parents[1] / "programs" / "ir_nec_tx.s"
DIV = 2
CYCLE = nec.CYCLE * DIV
SCALE = 219 / DIV
PINS = [(0, 8), (1, 9)]                     # the LED pin and the second pad of engines 0 and 1
ADDRESS, COMMAND = 0x04, 0x08


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def program(led, pad):
    text = SOURCE.read_text()
    for old, new in ((".pin IR 0", f".pin IR {led}"), (".pin BIT 8", f".pin BIT {pad}"), (".cfg JMPPIN 8", f".cfg JMPPIN {pad}")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return asm.assemble(text)


def sigrok(name, line):
    """ir_nec on one LED pin, every clock written as SCALE times 20 ns."""
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 ir ir $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{round(t * 20 * SCALE)}", f"{now}ir"]
            was = now
    OUT.mkdir(exist_ok=True)
    vcd = OUT / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{round((len(line) + 2000) * 20 * SCALE)}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ir_nec:ir=ir:polarity=active-high:cd_freq=38000"],
                         capture_output=True, text=True, timeout=60)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines() if text.split(": ", 1)[1] not in ("0", "1")], run.stderr


@cocotb.test(skip=not SOURCE.exists(), timeout_time=3, timeout_unit="ms")         # three times the passing time
async def a_frame_and_a_repeat_code_on_two_engines(dut):
    """Engine 0: the leader, 32 bits and the last burst. Engine 1: the
    leader, the short pause and one burst. Every pad as in the model on
    every clock."""
    def loop(t, out, oe):
        return {pad: (out >> pad) & 1 if (oe >> (pad - 8)) & 1 else 1 for _, pad in PINS}

    data = [nec.frame(ADDRESS, COMMAND), nec.repeat()]
    loads = [(eng, program(led, pad), {"CLKDIV": DIV}, data[eng]) for eng, (led, pad) in enumerate(PINS)]
    p = await play(dut, loads, 32000, device=loop, idle={pad: 1 for _, pad in PINS})

    frame, repeat = p.out(PINS[0][0]), p.out(PINS[1][0])
    wrong = []
    got = [found[:-1] for found in nec.read(frame, CYCLE, clock_us=0.02 * SCALE)]
    want = nec.frame(ADDRESS, COMMAND)[2:]
    if got != [("frame", want)]:
        wrong.append(f"engine 0's LED pin reads as {got}; expected a frame with {bytes(want).hex(' ')}")
    else:
        marks = nec.bursts(frame, CYCLE)
        bits = [(byte >> k) & 1 for byte in want for k in range(8)]
        steps = [(b[0] - a[0]) / DIV for a, b in zip(marks, marks[1:])]
        if [count for _, count, _ in marks] != [342] + [21] * 33:
            wrong.append(f"the frame's bursts have {[count for _, count, _ in marks]} cycles; expected 342 and 33 times 21")
        if steps != [3085] + [(514 if bit else 257) + (2 if k % 8 == 0 else 0) for k, bit in enumerate(bits)]:
            wrong.append(f"from burst to burst the frame has {steps} ticks")
    got = [found[:-1] for found in nec.read(repeat, CYCLE, clock_us=0.02 * SCALE)]
    marks = nec.bursts(repeat, CYCLE)
    if got != [("repeat",)] or [(count, start - marks[0][0]) for start, count, _ in marks] != [(342, 0), (21, 2573 * DIV)]:
        wrong.append(f"engine 1's LED pin reads as {got} with bursts {[(count, start - marks[0][0]) for start, count, _ in marks]}")
    ours = sum(1 << led | 1 << pad for led, pad in PINS)
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(ours >> 8)), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if p.rx[0] or p.rx[1]:
        wrong.append(f"the program pushes nothing, and the host popped {p.rx}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("ir_nec_tx on the chip: " + "; ".join(wrong))
    dut._log.info(f"ir_nec_tx on two engines: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        said, err = sigrok("sigrok_ir_nec_frame", frame)
        says = ["AGC pulse", "Long pause", "Leader code", f"Address: 0x{ADDRESS:02X}", f"Address#: 0x{ADDRESS ^ 0xFF:02X}",
                f"Command: 0x{COMMAND:02X}", f"Command#: 0x{COMMAND ^ 0xFF:02X}"]
        if (said, err) != (says, ""):
            stop(f"sigrok's ir_nec decoder on the frame printed {said} and the table says {says}; stderr {err!r}")
        said, err = sigrok("sigrok_ir_nec_repeat", repeat)
        says = ["AGC pulse", "Short pause", "Stop bit", "Repeat code"]
        if (said, err) != (says, ""):
            stop(f"sigrok's ir_nec decoder on the repeat code printed {said} and the table says {says}; stderr {err!r}")
