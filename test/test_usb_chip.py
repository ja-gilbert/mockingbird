"""programs/usb_tx.s and programs/usb_rx.s on the chip. Written by Claude,
like the programs; see docs/ai-use.md. The model tests are in
tests/test_usb.py. play.py runs the programs on the chip and then in the
model from the inputs the chip had, and compares every pad on every clock.

One test: the status stage of a control transfer, as a host ends one.
Engine 0 runs the transmitter with two packets in its TX FIFO: an OUT token
to address 126, endpoint 1, whose address has six 1s in a row, so that a 0
is stuffed, and an empty DATA1. Another sender, made here at 1.5 Mbit/s,
33.3 clocks a bit where the engine's bit is 33, answers ACK four bit times
after the DATA1. Engine 1 runs the listener on the same two pads. It is
started 320 clocks before the transmitter, because it first waits for idle
lines, and gives its host the three packets in 16 bytes, which is all the
RX FIFO holds: play() pops only after the run.

The lines are made here as a bus makes them: what the transmitter drives,
else what the other sender drives, else idle, D+ low and D- high.

Where sigrok-cli is installed, its usb_signalling and usb_packet decoders,
set to low speed, read the lines: the three packets with their fields.
usb_packet computes CRC5 and CRC16 itself and names a wrong one.

What this test leaves out. The CRCs come from the host, here from
mockingbird/usb.py; no program answers a packet, so the ACK is the test's;
and no USB device, host, transceiver or resistor has been on these pins.

Run from test/:   make COCOTB_TEST_MODULES=test_usb_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, isa, model, usb

PROGS = Path(__file__).resolve().parents[1] / "programs"
HERE = (PROGS / "usb_tx.s").exists() and (PROGS / "usb_rx.s").exists()
DP, DM = 8, 9
TICKS = 33                                      # clocks in the transmitter's bit
TOKEN, DATA, ANSWER = usb.token("OUT", 126, 1), usb.data("DATA1"), usb.handshake("ACK")
WAIT = 4 * TICKS                                # clocks from the end of the DATA1 to the answer


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


@cocotb.test(skip=not HERE, timeout_time=3, timeout_unit="ms")      # three times the passing time, rounded up
async def a_status_stage_with_an_answer_on_two_pads(dut):
    """Two packets out of the transmitter, an ACK from another sender, all
    three read by the listener; every pad as in the model on every clock."""
    tx, rx = asm.assemble((PROGS / "usb_tx.s").read_text()), asm.assemble((PROGS / "usb_rx.s").read_text())
    lines, other, ends = [], {}, [0]

    def device(t, out, oe):
        now = ((out >> DP) & 1, (out >> DM) & 1) if oe & 3 == 3 else other.get(len(lines), (0, 1))
        if lines and lines[-1] == (0, 0) and now != (0, 0):
            ends[0] += 1
            if ends[0] == 2:                    # the DATA1 is over: J for a bit time, then the answer
                dp, dm = usb.wire([ANSWER], lead=0, tail=0)
                other.update({len(lines) + TICKS + WAIT + k: pair for k, pair in enumerate(zip(dp, dm))})
        lines.append(now)
        return {DP: now[0], DM: now[1]}

    p = await play(dut, [(1, rx, {}, []), (0, tx, {}, usb.for_fifo(TOKEN) + usb.for_fifo(DATA))], 3700,
                   device=device, idle={DP: 0, DM: 1}, gap=320)

    wrong = []
    heard = [usb.parse(levels) for levels in usb.from_fifo(p.rx[1])]
    if heard != [TOKEN, DATA, ANSWER] or any(usb.check(packet) for packet in heard if packet) or p.status[1] & isa.ST_RX_OVF:
        wrong.append(f"the listener's host popped {bytes(p.rx[1]).hex(' ') or 'nothing'}, which reads as"
                     f" {[bytes(packet).hex(' ') if packet else None for packet in heard]}; status {p.status[1]:#04x}")
    if p.rx[0]:
        wrong.append(f"the transmitter pushes nothing, and its host popped {bytes(p.rx[0]).hex(' ')}")
    drove = model.runs(["-" if oe & 3 != 3 else {(0, 1): "J", (1, 0): "K", (0, 0): "0", (1, 1): "1"}[(out >> DP) & 1, (out >> DM) & 1]
                        for _, out, oe in p.seen])
    want = [run for packet in (TOKEN, DATA)
            for run in model.runs([usb.J] * TICKS + [s for s in usb.symbols(packet) for _ in range(TICKS)]) + [("-", 10)]][:-1]
    if drove[1:-1] != want or any(oe & 3 in (1, 2) for _, _, oe in p.seen):
        d = next(i for i, pair in enumerate(zip(drove[1:-1] + [None], want + [None])) if pair[0] != pair[1])
        wrong.append(f"the two pads: run {d} of what they drove is {drove[1:-1][d:d + 1]} and {want[d:d + 1]} was expected"
                     f" (line state, clocks); clocks with one pad driving: {sum(oe & 3 in (1, 2) for _, _, oe in p.seen)}")
    ours = 1 << DP | 1 << DM
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(ours >> 8)), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that no program names: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("USB on the chip: " + "; ".join(wrong))
    dut._log.info(f"usb_tx and usb_rx: chip and model agree on all pads on {len(p.seen)} clocks; the listener's host popped"
                  f" {len(p.rx[1])} bytes for three packets")

    if SIGROK:
        vcd = write_vcd("sigrok_usb", dp=[pair[0] for pair in lines], dm=[pair[1] for pair in lines])
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P",
                              "usb_signalling:dp=dp:dm=dm:signalling=low-speed,usb_packet:signalling=low-speed", "-A", "usb_packet"],
                             capture_output=True, text=True, timeout=60)
        got = [text.split(": ", 1)[1] for text in run.stdout.splitlines()]
        crc5 = (TOKEN[2] | TOKEN[3] << 8) >> 11
        says = ["SYNC: 00000001", "PID: OUT", "Address: 126", "Endpoint: 1", f"CRC5: 0x{crc5:02X}", "OUT ADDR 126 EP 1",
                "SYNC: 00000001", "PID: DATA1", "CRC16: 0x0000", "DATA1 [ ]", "SYNC: 00000001", "PID: ACK", "ACK"]
        if (got, run.stderr) != (says, ""):
            stop(f"sigrok's usb decoders on the lines printed {got} and the table says {says}; stderr {run.stderr!r}")
