"""programs/ir_nec_rx.s and programs/quadrature.s on the chip. Written by
Claude, like the programs; see docs/ai-use.md. The model tests are in
tests/test_ir_nec_rx.py and tests/test_quadrature.py. play.py runs the
programs on the chip and then in the model from the inputs the chip had,
and compares every pad on every clock.

One test, three engines at once. Engine 0 runs programs/ir_nec_tx.s and
sends a frame for address 0x04 and command 0x08 and a repeat code. The
bench stands in for a receiver module: pin 0 is low from the first
carrier cycle of a burst until the LED has been off for one cycle. Engine
1 reads that pin with programs/ir_nec_rx.s. Engine 2 follows an encoder
on pins 2 and 3 with programs/quadrature.s.

play() pushes all of the transmitter's bytes before the start, so the
repeat code follows the frame at once and its leader runs on from the
frame's last burst. The receiver takes that long burst for what it is,
through the path of a frame that broke off, which has nothing left to
fill here: the frame's four bytes and then the repeat code's.

The run is at CLKDIV 2 for the transmitter and 16 for the receiver, where
the protocol's 80 ms take 0.73 ms: every time of the two programs is a
number of ticks. The encoder turns a quarter of a period every 40 clocks
with the decoder at CLKDIV 1, and makes sixteen edges of A, as many bytes
as the FIFO holds, since play() pops only after the run.

Where sigrok-cli is installed, its ir_nec decoder reads the receiver's
pin and its rotary encoder decoder counts the encoder's two lines.

What this test leaves out: a host that pops while the engines run, the
limits of the receiver and the decoder and a frame that breaks off, which
the model tests have; and any receiver module or encoder.

Run from test/:   make COCOTB_TEST_MODULES=test_ir_nec_rx_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, nec, quad

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
TX, RX, QUAD = PROGRAMS / "ir_nec_tx.s", PROGRAMS / "ir_nec_rx.s", PROGRAMS / "quadrature.s"
LED, BIT, IR, A, B = 0, 8, 0, 2, 3
TX_DIV, RX_DIV = 2, 16
CYCLE = nec.CYCLE * TX_DIV
ADDRESS, COMMAND = 0x04, 0x08
STEPS = [-1] * 4 + [1] * 20 + [-1] * 8                  # sixteen edges of A, below 0 and back
QUARTER = 40


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def quadrature_program():
    text = QUAD.read_text()
    for old, new in ((".pin A 0 ", f".pin A {A} "), (".cfg JMPPIN 1", f".cfg JMPPIN {B}")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return asm.assemble(text)


def sigrok(name, decoder, us, **lines):
    """One decoder on these lines, every clock written as so many us."""
    text, was = ["$timescale 1 us $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in lines] + ["$upscope $end", "$enddefinitions $end"], None
    clocks = list(zip(*lines.values()))
    for t, now in enumerate(clocks):
        if now != was:
            text += [f"#{round(t * us)}"] + [f"{level}{n}" for level, n in zip(now, lines)]
            was = now
    OUT.mkdir(exist_ok=True)
    vcd = OUT / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{round((len(clocks) + 400) * us)}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder[0]] + (["-A", decoder[1]] if decoder[1] else []),
                         capture_output=True, text=True, timeout=60)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()], run.stderr


@cocotb.test(skip=not (TX.exists() and RX.exists() and QUAD.exists()), timeout_time=5, timeout_unit="ms")      # three times the passing time, rounded up
async def a_frame_and_a_repeat_code_from_engine_to_engine_and_an_encoder(dut):
    """The transmitter's frame and repeat code through a receiver module
    into the receiver, and an encoder into the decoder, every pad as in
    the model on every clock."""
    a, b, places = quad.lines(STEPS, QUARTER)
    seen = {"on": -10 * CYCLE}

    def device(t, out, oe):
        if (out >> LED) & 1:
            seen["on"] = t
        return {BIT: (out >> BIT) & 1 if (oe >> (BIT - 8)) & 1 else 1, IR: int(t - seen["on"] > CYCLE)}

    loads = [(1, asm.assemble(RX.read_text()), {"CLKDIV": RX_DIV}, []),
             (2, quadrature_program(), {"CLKDIV": 1}, []),
             (0, asm.assemble(TX.read_text()), {"CLKDIV": TX_DIV}, nec.frame(ADDRESS, COMMAND) + nec.repeat())]
    p = await play(dut, loads, 38000, levels={A: a, B: b}, device=device, idle={BIT: 1, IR: 1, A: 0, B: 0})
    wrong = []

    found = nec.groups(p.rx[1])
    if len(p.rx[1]) != 8 or found[:1] != [("frame", ADDRESS, COMMAND)] or found[1][0] != "repeat":
        wrong.append(f"ir_nec_rx: the host popped {bytes(p.rx[1]).hex(' ') or 'nothing'}, which is {found}; sent were a frame for {ADDRESS:#04x} and {COMMAND:#04x} and a repeat code")

    line_a, line_b = p.inp(A), p.inp(B)
    edges = [t for t in range(1, len(line_a)) if line_a[t] != line_a[t - 1]]
    want = quad.reports(places)
    if len(edges) != 16 or len(want) != 16 or 255 not in want:
        wrong.append(f"the encoder made {len(edges)} edges of A and the definition gives {want}; the test wants sixteen that pass 0")
    if p.rx[2] != want:
        wrong.append(f"quadrature: the host popped {p.rx[2]}; the edges of A count {want}")

    ours = 1 << LED | 1 << BIT
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(ours >> 8)), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if p.rx[0]:
        wrong.append(f"the transmitter pushes nothing, and the host popped {p.rx[0]}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("ir_nec_rx and quadrature on the chip: " + "; ".join(wrong))
    dut._log.info(f"ir_nec_tx into ir_nec_rx, and quadrature: chip and model agree on all pads on {len(p.seen)} clocks; "
                  f"the repeat code's byte is {p.rx[1][7]}")

    if SIGROK:
        said, err = sigrok("sigrok_ir_nec_rx", ("ir_nec:ir=ir", ""), 0.02 * 219 / TX_DIV, ir=p.inp(IR))
        says = ["AGC pulse", "Long pause", "Leader code", "Address: 0x04", "Address#: 0xFB", "Command: 0x08", "Command#: 0xF7"]
        if ([text for text in said if text not in ("0", "1")][:7], err) != (says, ""):
            stop(f"sigrok's ir_nec decoder printed {said} and the table says {says} first; stderr {err!r}")
        said, err = sigrok("sigrok_quadrature", ("graycode:d0=a:d1=b", "graycode=count"), 1, a=line_a, b=line_b)
        counts = [int(text) for text in said]
        if err or quad.reports(counts) != want[:len(quad.reports(counts))] or len(quad.reports(counts)) < 15:
            stop(f"sigrok's rotary encoder decoder counted {counts}; the popped bytes are {want}; stderr {err!r}")
