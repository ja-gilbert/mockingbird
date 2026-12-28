"""programs/uart_tx_frames.s on the chip. Written by Claude, like the
program; see docs/ai-use.md. The model tests are in
tests/test_uart_tx_frames.py. play.py runs the program on the chip and then
in the model, and compares every pad on every clock.

One test at CLKDIV 25, 250 kbaud, with 15 bytes in the TX FIFO: a DMX512
frame (a break of 25 bit times, the start code and one slot, each with a
count of its own), then a LIN frame (a break of 13 bit times, the sync
byte, a protected identifier, one data byte and the checksum), then the
command that lets the driver-enable pin go low. 250 kbaud is DMX512's
rate; LIN's fastest is 19200 baud, and the frame runs at 250 kbaud here to
keep the run short. The model tests run LIN at its own rate.

Where sigrok-cli is installed, its dmx512 decoder reads the first frame,
and its uart and lin decoders the second. The lin decoder prints a frame
once the line has been idle for two byte times after it, so the run goes
on for that long.

What this test leaves out: Modbus, which is the same bytes with another
CLKDIV and is in the model tests with sigrok's modbus decoder; a receiver;
and any transceiver on the pins.

Run from test/:   make COCOTB_TEST_MODULES=test_uart_tx_frames_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, framed, model

SOURCE = Path(__file__).resolve().parents[1] / "programs" / "uart_tx_frames.s"
TX, DE = 0, 1
DIV = 25
BIT = 8 * DIV
SLOTS = [0x00, 0x55]                            # the start code and one channel
IDENT, DATA = 0x10, [0x4A]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def sigrok(name, levels, decoders):
    vcd = write_vcd(name, tx=levels)
    last = decoders.split(",")[-1].split(":")[0]
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoders, "-A", last], capture_output=True, text=True, timeout=60)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()], run.stderr


@cocotb.test(skip=not SOURCE.exists(), timeout_time=2300, timeout_unit="us")   # three times the passing time
async def a_dmx512_frame_and_a_lin_frame(dut):
    """A break, two slots, a shorter break, four bytes, the driver off;
    every pad as in the model on every clock."""
    fifo, frame = framed.lin(IDENT, DATA)
    data = framed.brk(25) + [x for b in SLOTS for x in (1, b)] + fifo + framed.OFF
    assert len(data) == 15
    p = await play(dut, [(0, asm.assemble(SOURCE.read_text()), {"CLKDIV": DIV}, data)], 28000)

    tx, de = p.out(TX), p.out(DE)
    start = tx.index(1)
    got = framed.read(tx[start:], BIT)
    want = [("break", 25 * BIT + DIV), *(("byte", b) for b in SLOTS), ("break", 13 * BIT + DIV), *(("byte", b) for b in frame)]
    wrong = []
    if [e[:2] for e in got] != want:
        wrong.append(f"the line reads as {[e[:2] for e in got]} and {want} was expected")
    else:
        on = de.index(1)
        last = start + got[-1][2]
        high = model.runs(de[on:])
        if (start + got[0][2] - on, high[0][1], len(high)) != (BIT, last + 9 * BIT + 22 * DIV - on, 2):
            wrong.append(f"the driver-enable pin went high {start + got[0][2] - on} clocks before the first break, stayed high for"
                         f" {high[0][1]} and changed {len(high) - 1} times; expected {BIT}, {last + 9 * BIT + 22 * DIV - on} and once")
    ours = 1 << TX | 1 << DE
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the program does not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if p.rx[0]:
        wrong.append(f"the program pushes nothing, and the host popped {bytes(p.rx[0]).hex(' ')}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("uart_tx_frames on the chip: " + "; ".join(wrong))
    dut._log.info(f"uart_tx_frames: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        cut = start + got[1 + len(SLOTS)][2]        # the clock at which the second break begins
        said, err = sigrok("sigrok_dmx512", tx[start:cut], "dmx512:dmx=tx")
        said = [text for text in said if text not in ("0", "1", "Start bit", "Stop bit")]
        says = ["Break", "MAB", "Start code", "0 / 0x0", "Interframe", "Channel 1", "85 / 0x55"]
        if (said, err) != (says, ""):
            stop(f"sigrok's dmx512 decoder printed {said} and the table says {says}; stderr {err!r}")
        said, err = sigrok("sigrok_lin", tx[cut - BIT:], f"uart:tx=tx:baudrate={50_000_000 // BIT},lin")
        says = ["Break condition", "Sync", f"ID: {IDENT:02X} Parity: {frame[1] >> 6} (ok)", *(f"Data: 0x{b:02X}" for b in DATA), f"Checksum: 0x{frame[-1]:02X}"]
        if (said, err) != (says, ""):
            stop(f"sigrok's lin decoder printed {said} and the table says {says}; stderr {err!r}")
