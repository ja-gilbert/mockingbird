"""programs/lin_slave.s and lin_listen.s on the chip, with
programs/uart_tx_frames.s as the bus's master: a LIN bus of three
engines. Written by Claude, like the programs; see docs/ai-use.md. The
model tests are in tests/test_lin_slave.py and tests/test_lin_listen.py.
play.py runs the programs on the chip and then in the model from the
inputs the chip had, and compares every pad on every clock.

Engine 0 is the master, uart_tx_frames.s, with TX on output 0. Engine 1 is
the slave, lin_slave.s, with its TX moved to output 2. Engine 2 is the
listener, lin_listen.s. The bus is low while either TX is low, and all
three read it on input 1, as behind a transceiver. All run at CLKDIV 8 to
keep the run short; every time of a program is the same number of ticks
at any CLKDIV.

The master sends two headers. The first is for an identifier that nobody
has, and the slave and the listener let it pass. The second is for the
slave's identifier: the slave answers it with four data bytes and the
checksum, and the listener pushes them. A pad is low from reset, so the
bus is low from the start of the first engine until the master's program
has started; the slave and the listener, which are started first, wait
that out.

Where sigrok-cli is installed, its uart and lin decoders read the bus,
with the clock written as the time it stands for at CLKDIV 326.

What this test leaves out: a master at another rate, other slaves, a
host that pops or pushes while the engines run, the limits of each
program and what goes wrong, which the model tests have; and any real
transceiver.

Run from test/:   make COCOTB_TEST_MODULES=test_lin_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, framed, isa, lin

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
MASTER, SLAVE, LISTEN = (PROGRAMS / f"{name}.s" for name in ("uart_tx_frames", "lin_slave", "lin_listen"))
MASTER_TX, DE, SLAVE_TX, RX = 0, 1, 2, 1        # three outputs and the input all read
DIV, BIT = 8, 64
NOBODY, IDENT, DATA = 0x3F, 0x10, [0x4A, 0x55, 0x93, 0xE5]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


@cocotb.test(skip=not all(path.exists() for path in (MASTER, SLAVE, LISTEN)), timeout_time=2200, timeout_unit="us")     # three times the passing time, rounded up
async def a_master_a_slave_and_a_listener(dut):
    """Two headers from one engine, the response of another and what a
    third reads, every pad as in the model on every clock."""
    wire = []

    def bus(t, out, oe):
        wire.append((out >> MASTER_TX) & (out >> SLAVE_TX) & 1)
        return {RX: wire[-1]}

    text = SLAVE.read_text()
    assert text.count(".pin TX 0\n") == 1
    text = text.replace(".pin TX 0\n", ".pin TX 2\n")
    pushed, sent = lin.response(IDENT, DATA)
    headers = [byte for ident in (NOBODY, IDENT) for byte in framed.brk(13) + framed.chunks([0x55, framed.lin_pid(ident)])]
    loads = [(2, asm.assemble(LISTEN.read_text()), {"CLKDIV": DIV}, lin.request(IDENT, len(sent))),
             (1, asm.assemble(text), {"CLKDIV": DIV}, pushed),
             (0, asm.assemble(MASTER.read_text()), {"CLKDIV": DIV}, headers)]
    p = await play(dut, loads, 2 * 40 * BIT + 62 * BIT, device=bus, idle={RX: 0})
    wrong = []

    start = wire.index(1)               # the bus is low from reset until the master's program has started
    events = framed.read(wire[start:], BIT)
    want = [("break",), ("byte", 0x55), ("byte", framed.lin_pid(NOBODY)), ("break",), ("byte", 0x55), ("byte", framed.lin_pid(IDENT))] + [("byte", b) for b in sent]
    if [e[:len(w)] for e, w in zip(events, want)] != want or len(events) != len(want):
        wrong.append(f"the bus held {[e[:2] for e in events]}; expected two headers, for {NOBODY:#04x} and {IDENT:#04x}, and after the second the bytes"
                     f" {bytes(sent).hex(' ')}")
    if p.rx[2] != sent or p.rx[1] or p.rx[0]:
        wrong.append(f"the host popped {bytes(p.rx[2]).hex(' ') or 'nothing'} from the listener, {p.rx[1]} from the slave and {p.rx[0]} from the master;"
                     f" the listener should have {bytes(sent).hex(' ')} and the others nothing")
    status = [p.status[engine] for engine in (0, 1, 2)]
    if not all(byte & isa.ST_TX_EMPTY for byte in status) or any(byte & isa.ST_RX_OVF for byte in status):
        wrong.append(f"the status bytes are {[f'{byte:#04x}' for byte in status]}; every byte should be taken and none lost")
    ours = 1 << MASTER_TX | 1 << DE | 1 << SLAVE_TX
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("uart_tx_frames, lin_slave and lin_listen on the chip: " + "; ".join(wrong))
    dut._log.info(f"a LIN bus of three engines: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        step = 20 * 326 // DIV                          # a clock as the ns it stands for at CLKDIV 326
        text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 t tx $end", "$upscope $end", "$enddefinitions $end"], None
        for t, now in enumerate([1] * (10 * BIT) + wire[start:]):
            if now != was:
                text += [f"#{t * step}", f"{now}t"]
                was = now
        OUT.mkdir(exist_ok=True)
        vcd = OUT / "sigrok_lin_bus.vcd"
        vcd.write_text("\n".join(text + [f"#{(len(wire) - start + 20 * BIT) * step}"]) + "\n")
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "uart:tx=tx:baudrate=19200,lin", "-A", "lin"], capture_output=True, text=True, timeout=120)
        said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
        says = ["Break condition", "Sync", "ID: 10 Parity: 1 (ok)", "Data: 0x4A", "Data: 0x55", "Data: 0x93", "Data: 0xE5", "Checksum: 0x96"]
        if (said[-len(says):], run.stderr) != (says, ""):
            stop(f"sigrok's lin decoder printed {said} and the table says it ends with {says}; stderr {run.stderr!r}")
