"""programs/can_tx.s and programs/can_rx.s on the chip. Written by Claude,
like the programs; see docs/ai-use.md. The model tests are in
tests/test_can.py. play.py runs the programs on the chip and then in the
model from the inputs the chip had, and compares every pad on every clock.

One test, three engines and a node on one bus. The bus is made here, as the
transceivers would make it: each transmitter's pad is the TXD of its own
transceiver, and the bus is dominant while a pad is low or the node pulls.
The node is can.Node from mockingbird/can.py, which checks stuffing, form and CRC of
every frame it hears and acknowledges only a frame whose CRC is right.

The node sends first, and the three engines are started while its frame is
on the bus. Engines 0 and 1 run the transmitter, with a frame of identifier
155 and one of 154 in their TX FIFOs, and both wait for the bus. They start
in the same bit. Engine 0 loses at the last identifier bit, stops driving
and gives its host 0x01; engine 1's frame is acknowledged by the node, 0x00.
The second frame in engine 0's FIFO, the same again, goes out when the bus
is free, 0x00. Engine 2 runs the listener and gives its host the bits of
both frames, which the test parses with can.parse.

Where sigrok-cli is installed, its can decoder reads the bus: the three
frames with identifier, length, data and the CRC bits, the ACK slot of each,
and no warning. That decoder takes the stuff bits out and finds the fields;
it does not check the CRC (its is_valid_crc() is a TODO), which the node
does.

What this test leaves out. The CRC comes from the host, here from
can.fields(); the programs do not acknowledge, so the node's own frame is
not acknowledged; and no CAN transceiver or controller has been on these
pins.

Run from test/:   make COCOTB_TEST_MODULES=test_can_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, can, isa

PROGS = Path(__file__).resolve().parents[1] / "programs"
HERE = (PROGS / "can_tx.s").exists() and (PROGS / "can_rx.s").exists()
BIT = 50                                        # clocks: 25 ticks at CLKDIV 2
NODE = (0x2A5, [0xDE, 0xAD, 0xBE, 0xEF])        # the node's frame, on the bus while the engines start
LOSER, WINNER = (0x155, [0x11]), (0x154, [0x34])     # the winner has a stuff bit after its last CRC bit


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def prog(name, eng):
    """The program for engine eng: its TX on pad 8 + eng, its RX on input 1 + eng."""
    text = (PROGS / f"{name}.s").read_text()
    return asm.assemble(text.replace(".pin TX 8", f".pin TX {8 + eng}").replace(".pin RX 1", f".pin RX {1 + eng}")
                        .replace(".cfg JMPPIN 1", f".cfg JMPPIN {1 + eng}"))


@cocotb.test(skip=not HERE, timeout_time=4, timeout_unit="ms")      # three times the passing 1.1 ms, rounded up
async def two_transmitters_a_listener_and_a_node_on_one_bus(dut):
    """Arbitration between two engines, a frame lost and sent again, both
    acknowledged by a node that checks the CRC, and the listener's bytes;
    every pad as in the model on every clock."""
    loser, winner, ear = prog("can_tx", 0), prog("can_tx", 1), prog("can_rx", 2)
    pads, pins = [loser.pins["TX"], winner.pins["TX"]], [loser.pins["RX"], winner.pins["RX"], ear.pins["RX"]]
    node = can.Node(gap=100)
    node.send(*NODE)
    bus, pull = [], [1]

    def device(t, out, oe):
        level = pull[0]
        for pad in pads:
            if (oe >> (pad - 8)) & 1 and not (out >> pad) & 1:
                level = 0
        bus.append(level)
        pull[0] = node.step(level)
        return {pin: level for pin in pins}

    again = can.for_fifo(*LOSER)
    p = await play(dut, [(0, loser, {}, again + again), (1, winner, {}, can.for_fifo(*WINNER)), (2, ear, {}, [])], 11500,
                   device=device, idle={pin: 1 for pin in pins})

    def frame(ident, data):
        return dict(ident=ident, rtr=0, data=data, crc_ok=True, ack=True)

    wrong = []
    if node.frames != [frame(*WINNER), frame(*LOSER)] or node.errors or node.sent != [(*NODE, "not acked")]:
        wrong.append(f"the node heard {node.frames} and saw {node.errors[:2] or 'no error'}; its own frame: {node.sent}")
    if p.rx[0] != [0x01, 0x00] or p.rx[1] != [0x00]:
        wrong.append(f"engine 0 loses and then sends, engine 1 sends: the hosts popped {bytes(p.rx[0]).hex(' ') or 'nothing'}"
                     f" and {bytes(p.rx[1]).hex(' ') or 'nothing'}, expected 01 00 and 00")
    heard = [can.parse(bits) for bits in can.from_fifo(p.rx[2])]
    if heard != [frame(*WINNER), frame(*LOSER)] or p.status[2] & isa.ST_RX_OVF:
        wrong.append(f"the listener's host popped {bytes(p.rx[2]).hex(' ') or 'nothing'}, which reads as {heard}; status"
                     f" {p.status[2]:#04x}")
    low = [[(oe >> (pad - 8)) & 1 and not (out >> pad) & 1 for _, out, oe in p.seen] for pad in pads]
    both = sum(1 for a, b in zip(*low) if a and b)
    if both < 6 * BIT:
        wrong.append(f"the two transmitters start in the same bit and send the same start bit and six equal dominant identifier"
                     f" bits: both pads were low on {both} clocks, expected {6 * BIT} or more")
    ours = sum(1 << pad for pad in pads)
    other = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(ours >> 8)), None)
    if other is not None:
        wrong.append(f"at clock {other} a pad moved that no program names: outputs {p.seen[other][1]:#06x}, enables {p.seen[other][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("CAN on the chip: " + "; ".join(wrong))
    dut._log.info(f"can_tx twice and can_rx: chip and model agree on all pads on {len(p.seen)} clocks; both transmitters"
                  f" pulled the bus on {both} of them")

    if SIGROK:
        vcd = write_vcd("sigrok_can", rx=bus)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "can:can_rx=rx:nominal_bitrate=1000000",
                              "-A", "can=sof:id:rtr:dlc:data:crc-sequence:ack-slot:eof:warnings"],
                             capture_output=True, text=True, timeout=60)
        got = [text.split(": ", 1)[1] for text in run.stdout.splitlines()]
        says = []
        for (ident, data), ack in ((NODE, "NACK"), (WINNER, "ACK"), (LOSER, "ACK")):
            crc = int("".join(map(str, can.fields(ident, data)[-15:])), 2)
            says += ["Start of frame", f"Identifier: {ident} ({ident:#x})", "Remote transmission request: data frame",
                     f"Data length code: {len(data)}", *(f"Data byte {k}: {byte:#04x}" for k, byte in enumerate(data)),
                     f"CRC-15 sequence: {crc:#06x}", f"ACK slot: {ack}", "End of frame"]
        if (got, run.stderr) != (says, ""):
            stop(f"sigrok's can decoder on the bus printed {got} and the table says {says}; stderr {run.stderr!r}")
