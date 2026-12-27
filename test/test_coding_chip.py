"""Five programs that code or check a line themselves, on the chip:
programs/ps2_tx.s, uart_rx_parity.s, link_pulse.s, manchester_tx.s and
manchester_rx.s. Written by Claude, like the programs; see docs/ai-use.md.
The model tests are tests/test_ps2_tx.py, test_uart_rx_parity.py,
test_link_pulse.py and test_manchester.py. play.py runs the programs on the
chip and then in the model from the inputs the chip had, and compares every
pad on every clock.

The first test runs three engines at once. Engine 0 sends two bytes to a
PS/2 device from mockingbird/ps2.py on two open-drain pads; the device
acknowledges the first and not the second. Engine 1 reads six 8E1 frames,
of which one has the wrong parity bit and one a stop bit of 0, and pushes
the four good bytes. Engine 2 sends its first link pulse. The second test
sends two Manchester frames at CLKDIV 1, 3.125 Mbit/s, from engine 0 over a
wire to the receiver on engine 1.

Where sigrok-cli is installed, three of its decoders read the lines. uart,
set to even parity, reads the line into the receiver and names the two
frames the chip drops. ps2 reads the first byte the chip sends, with "Parity
OK"; it prints "Stop bit" where the device's acknowledge is, since it does
not look at that level, and it needs a clock edge after a frame to print
it, so the second byte is not read. ook, set to Manchester and inverted,
because it reads the other convention, prints the 55 bits after the first
of the first frame; it knows no frames and loses its place at the gap, so
the test reads no further.

What these tests leave out, to keep the time at gate level down. The PS/2
device clocks at 10 us high and 10 us low, three times faster than the
protocol allows, and starts 20 us after the request; the model tests run the
protocol's own times. Of the 16 ms between two link pulses the chip runs
the first 0.7 ms; the model test runs three pulses. No real keyboard, UART
or Ethernet port has been on these pins.

Run from test/:   make COCOTB_TEST_MODULES=test_coding_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import SIGROK, decode, write_vcd
from mockingbird import asm, isa, manchester, model, ps2, uartx

PROGS = Path(__file__).resolve().parents[1] / "programs"
NAMES = ["ps2_tx", "uart_rx_parity", "link_pulse", "manchester_tx", "manchester_rx"]
HERE = all((PROGS / f"{name}.s").exists() for name in NAMES)
US = ps2.US
TO_DEVICE = [0xF4, 0xED]                    # five ones: parity bit 0; six ones: parity bit 1
BIT = 432                                   # clocks: 8 ticks at the CLKDIV 54 of uart_rx_parity.s
GOOD, PARITY, STOP = {}, {"parity_ok": False}, {"stop_level": 0}
FRAMES = [(0x35, GOOD), (0xCA, PARITY), (0x00, GOOD), (0x5A, STOP), (0xFF, GOOD), (0x81, GOOD)]
POPPED = [byte for byte, how in FRAMES if not how]
FIRST, SECOND = [0x35, 0x00, 0xFF, 0xAA, 0x55, 0xCA, 0x80], [0x01, 0xFE, 0x7F, 0x0F, 0xF0, 0x3C, 0xC3]
HALF = 8                                    # clocks: a half bit at CLKDIV 1


def stop(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def prog(name):
    return asm.assemble((PROGS / f"{name}.s").read_text())


def said(vcd, decoder, *more):
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder, *more], capture_output=True, text=True, timeout=60)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()], run.stderr


@cocotb.test(skip=not HERE, timeout_time=4, timeout_unit="ms")      # three times the passing 1.10 ms, rounded up
async def ps2_to_a_device_uart_parity_and_a_link_pulse(dut):
    """Three engines at once: two bytes to a PS/2 device with the parity bit
    made in the engine, six 8E1 frames checked in the engine, and the first
    link pulse; every pad as in the model on every clock."""
    tx, rx, pulse = prog("ps2_tx"), prog("uart_rx_parity"), prog("link_pulse")
    clk, dat, line_pin, tp = tx.pins["CLK"], tx.pins["DAT"], rx.pins["RX"], pulse.pins["TP"]
    dev = ps2.Device(high=10 * US, low=10 * US, wait=20 * US, before=5 * US)
    wires = ps2.on_pads(dev, clk, dat)

    def device(t, out, oe):
        dev.ack = not dev.got                               # the first byte is acknowledged, the second is not
        return wires(t, out, oe)

    line = [1] * 300
    for byte, how in FRAMES:
        line += uartx.waveform(byte, BIT, "E", **how) + [1] * (BIT if how is STOP else 0)
    p = await play(dut, [(0, tx, {}, TO_DEVICE), (1, rx, {}, []), (2, pulse, {}, [])], 37000,
                   levels={line_pin: line}, device=device, idle={clk: 1, dat: 1, line_pin: 1})

    wrong = []
    if dev.got != [(byte, True, True) for byte in TO_DEVICE] or dev.errors:
        wrong.append(f"the device took {dev.got} (byte, parity right, stop bit 1) for f4 and ed and saw {dev.errors[:2] or 'no fault'}")
    if p.rx[0] != [0x00, 0x01]:
        wrong.append(f"the first byte was acknowledged and the second not: the host popped {bytes(p.rx[0]).hex(' ') or 'nothing'},"
                     f" expected 00 01")
    if p.rx[1] != POPPED or p.status[1] & isa.ST_RX_OVF:
        wrong.append(f"of six 8E1 frames, the second with a wrong parity bit and the fourth with a stop bit of 0, the host popped"
                     f" {bytes(p.rx[1]).hex(' ') or 'nothing'}, expected {bytes(POPPED).hex(' ')}; status {p.status[1]:#04x}")
    runs = model.runs(p.out(tp))
    if [n for level, n in runs if level] != [5] or len(runs) != 3:
        wrong.append(f"one link pulse of 5 clocks and then a low line for the rest of the run: TP has (level, clocks) {runs[:6]}")
    ours = 1 << tp | 1 << clk | 1 << dat
    other = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(ours >> 8)), None)
    if other is not None:
        wrong.append(f"at clock {other} a pad moved that no program names: outputs {p.seen[other][1]:#06x}, enables {p.seen[other][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("three programs on the chip: " + "; ".join(wrong))
    dut._log.info(f"ps2_tx, uart_rx_parity and link_pulse: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        vcd = write_vcd("sigrok_uart_rx_parity", rx=p.inp(line_pin))
        got, err = said(vcd, "uart:rx=rx:baudrate=115200:parity=even", "-A", "uart=rx-data:rx-parity-err:rx-warnings")
        says = [text for byte, how in FRAMES for text in ([f"{byte:02X}"] + (["Parity error"] if how is PARITY else [])
                                                           + (["Frame error"] if how is STOP else []))]
        if (got, err) != (says, ""):
            stop(f"sigrok's uart decoder on the line into the receiver printed {got} and the table says {says}; stderr {err!r}")
        c, d = p.wire(clk), p.wire(dat)
        fall = [t for t in range(1, len(c)) if c[t - 1] and not c[t]]
        # the eleven clocks of the first byte and, for the decoder to finish the frame, the request of the second
        vcd = write_vcd("sigrok_ps2_tx", clk=c[fall[1] - 200:fall[12] + 200], data=d[fall[1] - 200:fall[12] + 200])
        got, err = said(vcd, "ps2:clk=clk:data=data", "-A", "ps2=start-bit:stop-bit:parity-ok:parity-err:word")
        says = ["Start bit", f"Data: {TO_DEVICE[0]:02x}", "Parity OK", "Stop bit"]
        if (got, err) != (says, ""):
            stop(f"sigrok's ps2 decoder on the first byte to the device printed {got} and the table says {says}; stderr {err!r}")


@cocotb.test(skip=not HERE, timeout_time=2, timeout_unit="ms")      # three times the passing 0.39 ms, rounded up
async def manchester_from_one_engine_to_another(dut):
    """Two frames of seven bytes at CLKDIV 1 from the transmitter's pad over
    a wire to the receiver: the line is the Manchester code of the bytes,
    half bits of 8 clocks, and the host pops all fourteen."""
    tx, rx = prog("manchester_tx"), prog("manchester_rx")
    pad, pin = tx.pins["TX"], rx.pins["RX"]

    def wire(t, out, oe):                                   # a line that is low while nobody drives it
        level = (out >> pad) & 1 if (oe >> (pad - 8)) & 1 else 0
        return {pad: level, pin: level}

    p = await play(dut, [(1, rx, {"CLKDIV": 1}, []), (0, tx, {"CLKDIV": 1}, [6, *FIRST, 6, *SECOND])], 2400,
                   device=wire, idle={pad: 0, pin: 0})
    wrong = []
    frames = [bits for _, bits in manchester.decode(p.out(pad), HALF)]
    if frames != [manchester.bits_of(FIRST), manchester.bits_of(SECOND)]:
        wrong.append(f"the line carries {len(frames)} frames of {[len(bits) for bits in frames]} bits; expected two of 56 bits:"
                     f" {bytes(FIRST).hex(' ')} and {bytes(SECOND).hex(' ')}, least significant bit first")
    if p.rx[1] != FIRST + SECOND or p.status[1] & isa.ST_RX_OVF:
        wrong.append(f"the host popped {bytes(p.rx[1]).hex(' ') or 'nothing'} from the receiver; status {p.status[1]:#04x}")
    other = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~(1 << pad) or oe & ~(1 << (pad - 8))), None)
    if other is not None:
        wrong.append(f"at clock {other} a pad other than TX moved: outputs {p.seen[other][1]:#06x}, enables {p.seen[other][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("Manchester on the chip: " + "; ".join(wrong))
    dut._log.info(f"manchester_tx and manchester_rx: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        got, err = said(write_vcd("sigrok_manchester", data=p.out(pad)), "ook:data=data:decodeas=Manchester:invert=yes:preamlen=3")
        says = [str(bit) for bit in manchester.bits_of(FIRST)[1:]]
        if (got[:len(says)], err) != (says, ""):
            stop(f"sigrok's ook decoder on the line printed {''.join(got[:len(says)])} first and the 55 bits after the first of the"
                 f" first frame are {''.join(says)}; stderr {err!r}")
