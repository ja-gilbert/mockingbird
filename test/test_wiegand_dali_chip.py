"""programs/wiegand_tx.s, programs/wiegand_rx.s and programs/dali_tx.s on
the chip. Written by Claude, like the programs; see docs/ai-use.md. The
model tests are in tests/test_wiegand_tx.py, tests/test_wiegand_rx.py and
tests/test_dali.py. play.py runs the programs on the chip and then in the
model, and compares every pad on every clock.

One test, three engines at once. Engine 0 sends sixteen Wiegand bits on
pads 8 and 9; the test wires those pads to pins 0 and 1, where engine 1
receives them. Engine 2 sends two DALI frames on pad 10. All run with
short ticks so that the test stays cheap at gate level; every time of the
three programs is a number of ticks.

Sixteen bits and not a card's 26, because play() pops only after the run
and the receiver pushes a byte for every bit.

Where sigrok-cli is installed, its wiegand decoder reads the two lines
and its dali decoder names the two frames, from files in which every
clock is written as long as it is at the programs' own CLKDIV.

What this test leaves out: a host that pushes and pops while the engines
run, the programs' own CLKDIV and the limits of the receiver, which the
model tests have; and anything on the pins.

Run from test/:   make COCOTB_TEST_MODULES=test_wiegand_dali_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, dali, wiegand

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
W_TX, W_RX, DALI = PROGRAMS / "wiegand_tx.s", PROGRAMS / "wiegand_rx.s", PROGRAMS / "dali_tx.s"
D0, D1, RX0, RX1, BUS = 8, 9, 0, 1, 10
W_DIV, RX_DIV, DALI_DIV = 4, 1, 2
BITS = "1011001110001010"
FRAMES = [dali.level(dali.short(5), 128), dali.command(dali.BROADCAST, 0)]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def wire(p, pad):
    """A pad as the line sees it: its level while it drives, else high."""
    return [(out >> pad) & 1 if (oe >> (pad - 8)) & 1 else 1 for _, out, oe in p.seen]


def dali_program():
    text = DALI.read_text()
    for old, new in ((".pin TX 8 ", ".pin TX 10 "), (".cfg JMPPIN 8", ".cfg JMPPIN 10")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return asm.assemble(text)


def sigrok(name, decoder, scale, **lines):
    """One decoder on these lines, every clock written as scale times 20
    ns, in steps of 1 us."""
    text, was = ["$timescale 1 us $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in lines] + ["$upscope $end", "$enddefinitions $end"], None
    clocks = list(zip(*lines.values()))
    for t, now in enumerate(clocks):
        if now != was:
            text += [f"#{round(t * 0.02 * scale)}"] + [f"{level}{n}" for level, n in zip(now, lines)]
            was = now
    OUT.mkdir(exist_ok=True)
    vcd = OUT / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{round((len(clocks) + 400) * 0.02 * scale)}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder[0], "-A", decoder[1]], capture_output=True, text=True, timeout=60)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()], run.stderr


@cocotb.test(skip=not (W_TX.exists() and W_RX.exists() and DALI.exists()), timeout_time=2, timeout_unit="ms")      # three times the passing time, rounded up
async def sixteen_bits_from_engine_to_engine_and_two_dali_frames(dut):
    """Wiegand from one engine to another and DALI on a third, every pad
    as in the model on every clock."""
    def device(t, out, oe):
        pads = {pad: (out >> pad) & 1 if (oe >> (pad - 8)) & 1 else 1 for pad in (D0, D1, BUS)}
        return {**pads, RX0: pads[D0], RX1: pads[D1]}

    loads = [(1, asm.assemble(W_RX.read_text()), {"CLKDIV": RX_DIV}, []),
             (0, asm.assemble(W_TX.read_text()), {"CLKDIV": W_DIV}, wiegand.fifo(BITS)),
             (2, dali_program(), {"CLKDIV": DALI_DIV}, FRAMES[0] + FRAMES[1])]
    p = await play(dut, loads, 17 * 80 * W_DIV, device=device, idle={RX0: 1, RX1: 1, D0: 1, D1: 1, BUS: 1})
    wrong = []

    d0, d1 = wire(p, D0), wire(p, D1)
    try:
        got = wiegand.read(d0, d1)
    except AssertionError as error:
        got = []
        wrong.append(f"wiegand_tx: {error}")
    if "".join(bit for _, bit, _ in got) != BITS or {low for _, _, low in got} != {3 * W_DIV}:
        wrong.append(f"wiegand_tx: the lines carry {''.join(bit for _, bit, _ in got)} with pulses of {sorted({low for _, _, low in got})} clocks; expected {BITS} and {3 * W_DIV}")
    if wiegand.bits(p.rx[1]) != BITS:
        wrong.append(f"wiegand_rx: the host popped {bytes(p.rx[1]).hex(' ') or 'nothing'}, which is {wiegand.bits(p.rx[1])}; sent was {BITS}")

    bus = wire(p, BUS)
    try:
        frames = dali.read(bus, dali.HALF * DALI_DIV)
    except AssertionError as error:
        frames = []
        wrong.append(f"dali_tx: {error}")
    if frames != [tuple(frame) for frame in FRAMES]:
        wrong.append(f"dali_tx: the line reads as {frames}; expected {FRAMES}")

    ours = 1 << D0 | 1 << D1 | 1 << BUS
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(ours >> 8)), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if p.rx[0] or p.rx[2]:
        wrong.append(f"the two transmitters push nothing, and the host popped {p.rx[0]} and {p.rx[2]}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("wiegand and dali on the chip: " + "; ".join(wrong))
    dut._log.info(f"wiegand_tx, wiegand_rx and dali_tx: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        said, err = sigrok("sigrok_wiegand", ("wiegand:d0=d0:d1=d1", "wiegand=state"), 1250 / W_DIV, d0=d0, d1=d1)
        if (said, err) != ([f"16 bits {BITS}"], ""):
            stop(f"sigrok's wiegand decoder printed {said}; expected 16 bits {BITS}; stderr {err!r}")
        said, err = sigrok("sigrok_dali", ("dali:dali=dali", "dali=address:command:raw"), 2604 / DALI_DIV, dali=bus)
        says = ["Startbit: 1", "Raw data: 0A", "Raw data: 80", "Short address: 5", "Arc Power Level: 128",
                "Startbit: 1", "Raw data: FF", "Raw data: 00", "BROADCAST", "Command: 0 (Immediate Off)"]
        if (said, err) != (says, ""):
            stop(f"sigrok's dali decoder printed {said} and the table says {says}; stderr {err!r}")
