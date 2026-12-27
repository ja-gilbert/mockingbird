"""programs/bmc_tx.s and programs/bmc_rx.s on the chip. Written by Claude,
like the programs; see docs/ai-use.md. The model tests are in
tests/test_bmc_tx.py and tests/test_bmc_rx.py. play.py runs the programs
on the chip and then in the model from the inputs the chip had, and
compares every pad on every clock.

All four engines run. Engine 0 sends USB Power Delivery's hard reset, 84
bits, on pad 8, at its speed of 300 kbit/s; engine 1 is a receiver on the
same pad. Engine 2 sends a Qi signal strength packet on pad 9 and engine
3 receives it, at the same speed and not at Qi's 2 kbit/s, to keep the run
short: every time of a program is the same number of ticks at any CLKDIV.
A pad that is not driven reads low, as with a pull-down.

What this test leaves out: a packet with data, which is more than a FIFO
holds, senders at other speeds and edges that are moved, which the model
tests have; and any real CC line, port partner or Qi coil.

Run from test/:   make COCOTB_TEST_MODULES=test_bmc_chip
"""
from pathlib import Path

import cocotb

from play import agree, play
from mockingbird import asm, bmc, isa

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
SENDER, RECEIVER = (PROGRAMS / f"{name}.s" for name in ("bmc_tx", "bmc_rx"))
PD, QI = 8, 9
RESET, STRENGTH = bmc.pd_hard_reset(), bmc.qi_packet(0x01, [0x80])


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def moved(path, name, was, pin):
    """The program with its pin and its JMPPIN on another pad."""
    text = path.read_text()
    for old, new in ((f".pin {name} {was}", f".pin {name} {pin}"), (f".cfg JMPPIN {was}\n", f".cfg JMPPIN {pin}\n")):
        assert text.count(old) == 1
        text = text.replace(old, new)
    return asm.assemble(text)


@cocotb.test(skip=not all(path.exists() for path in (SENDER, RECEIVER)), timeout_time=3300, timeout_unit="us")     # three times the passing time, rounded up
async def a_power_delivery_hard_reset_and_a_qi_packet_sent_and_received(dut):
    """Two senders and two receivers at once, every pad as in the model on
    every clock and on the lines every half bit at its clock."""
    def device(t, out, oe):
        return {pin: (out >> pin) & (oe >> (pin - 8)) & 1 for pin in (PD, QI)}

    loads = [(1, moved(RECEIVER, "RX", 1, PD), {}, []),
             (3, moved(RECEIVER, "RX", 1, QI), {}, []),
             (0, moved(SENDER, "TX", 8, PD), {}, bmc.push(RESET)),
             (2, moved(SENDER, "TX", 8, QI), {}, bmc.push(STRENGTH))]
    p = await play(dut, loads, (len(RESET) * 24 + 40) * 7 + 500, device=device, idle={PD: 0, QI: 0})
    wrong = []

    for pin, bits, name in ((PD, RESET, "hard reset"), (QI, STRENGTH, "Qi packet")):
        line = [level for level, drives in zip(p.out(pin), p.oe(pin)) if drives]
        want = [level for half in bmc.halves(bits) for level in [half] * (bmc.HALF * 7)] + [level for level, ticks in bmc.ending(bits) for _ in range(ticks * 7)]
        if line != want:
            at = next((t for t, (a, b) in enumerate(zip(line, want)) if a != b), min(len(line), len(want)))
            wrong.append(f"the {name} is driven for {len(line)} clocks, expected {len(want)}, and is first wrong at clock {at}")
    if any(not byte & isa.ST_TX_EMPTY or byte & isa.ST_RX_OVF for byte in p.status.values()):
        wrong.append(f"the status bytes are { {eng: f'{byte:#04x}' for eng, byte in p.status.items()} }; every byte should be taken and none lost")
    for engine, read, says in ((1, bmc.pd_read, "hard reset"), (3, bmc.qi_read, (0x01, [0x80]))):
        got = read(bmc.pop(p.rx[engine])) if p.rx[engine] and p.rx[engine][-1] else None
        if got != says:
            wrong.append(f"the host popped {bytes(p.rx[engine]).hex(' ') or 'nothing'} from engine {engine}, which reads as {got}; expected {says}")
    other = next((t for t, (_, out, oe) in enumerate(p.seen) if (out | oe << 8) & ~(1 << PD | 1 << QI)), None)
    if other is not None:
        wrong.append(f"at clock {other} a pad moved that the programs do not name: outputs {p.seen[other][1]:#06x}, enables {p.seen[other][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("bmc_tx and bmc_rx on the chip: " + "; ".join(wrong))
    dut._log.info(f"a hard reset and a Qi packet, sent and received: chip and model agree on all pads on {len(p.seen)} clocks")
