"""programs/ps2_rx_parity.s and programs/uart_tx_parity.s on the chip, both at
once on two engines. Written by Claude, like the programs; see
docs/ai-use.md. The model tests are in tests/test_ps2_parity.py and
tests/test_uart_parity.py.

A device from mockingbird/ps2.py sends three frames at the fastest clock of
the protocol, 50 us apart: a good one, one with the wrong parity bit, a good
one. The host pops the two good bytes and nothing else, and the model reads
the same from the same levels. Meanwhile the transmitter sends twelve bytes
that the host pushed before the start. Its line, read on every clock, has the
bit timing of the model, level for level from the first start bit on, and
carries each byte as an 8E1 frame with every bit 432 clocks. No pad is
driven and no output moves but TX and the host port's MISO.

Where sigrok-cli is installed, sigrok's uart decoder, set to even parity,
reads the transmitter's line, and its ps2 decoder reads the wires of the
first two frames: it prints "Parity OK" for the frame the chip pops and
"Parity error" for the one it drops. test_ps2_chip.py says why each frame
goes to that decoder in a file of its own and why the last cannot be read.

What the outside tool does not see: sigrok reads each bit once, in its
middle, at 115200 baud where the chip's bit is 432 clocks (115,741 baud), so
it would pass a bit several clocks off; uartx.fault() compares every clock.
For PS/2 the chip only listens, so sigrok reads the test's device and not
the chip. No real keyboard and no real UART has been on these pins.

Run from test/:   make COCOTB_TEST_MODULES=test_parity_chip
"""
import subprocess
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge

from test import reset, runs_after_idle     # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import SIGROK, decode, write_vcd
from mockingbird import asm, isa, model, ps2, uartx

PROGS = Path(__file__).resolve().parents[1] / "programs"
RX_PROG, TX_PROG = PROGS / "ps2_rx_parity.s", PROGS / "uart_tx_parity.s"
RX_ENG, TX_ENG = 0, 1
US = ps2.US
FRAMES = [(0x1C, True), (0xE0, False), (0x5A, True)]            # the byte and whether its parity bit is right
POPPED = [byte for byte, ok in FRAMES if ok]
SENT = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x81, 0x7F, 0xFE, 0x7E, 0xA5, 0x3C]
QUIET = ~(1 << isa.HOST_MISO) & 0xFF        # uo_out without the host port's own output
BIT = 432                                   # clocks: 8 ticks at the CLKDIV 54 of the transmitter's header


def stop(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def uart_says(data):
    """What sigrok's uart decoder prints for these bytes as 8E1 frames."""
    return [text for byte in data
            for text in ("Start bit", *f"{byte:08b}"[::-1], f"{byte:02X}", "Parity bit", "Stop bit")]


@cocotb.test(skip=not (RX_PROG.exists() and TX_PROG.exists()), timeout_time=9, timeout_unit="ms")   # three times the passing 2.67 ms, rounded up
async def parity_is_checked_and_made_on_the_chip(dut):
    """The PS/2 receiver drops the frame with the wrong parity bit and pops
    the two good ones, as the model does, while the UART transmitter on a
    second engine sends twelve bytes as 8E1 frames with the model's timing."""
    host = await reset(dut)
    rx, tx = asm.assemble(RX_PROG.read_text()), asm.assemble(TX_PROG.read_text())
    clk_pin, dat_pin, tx_pin = rx.pins["CLK"], rx.pins["DAT"], tx.pins["TX"]
    host.pin(clk_pin, 1)                                    # an idle line: both high
    host.pin(dat_pin, 1)
    await host.load(rx, eng=RX_ENG)
    await host.load(tx, eng=TX_ENG)
    await host.cfg("CTRL", isa.CTRL_CLR, eng=TX_ENG)
    for byte in SENT:
        assert await host.push(byte, eng=TX_ENG), f"the push of {byte:#04x} was refused with fewer than 16 bytes in the TX FIFO"
    clk, dat = ps2.wave(*(ps2.frame(byte, 30 * US, 30 * US, 15 * US, ps2.TABLE["idle"][0] * US, parity_ok=ok)
                          for byte, ok in FRAMES), tail=10)
    assert len(clk) > (11 * len(SENT) + 4) * BIT, "the PS/2 frames have to outlast the UART frames"
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=RX_ENG)
    await host.cfg("CTRL", isa.CTRL_RUN, eng=TX_ENG)
    line, driven = [], []
    for t, (c, d) in enumerate(zip(clk, dat)):
        await FallingEdge(dut.clk)
        out, oe = int(dut.uo_out.value), int(dut.uio_oe.value)
        line.append(out >> tx_pin & 1)
        if (out & QUIET & ~(1 << tx_pin), oe) != (0, 0) and not driven:
            driven.append(f"clock {t}: uo_out is {out:#04x} and uio_oe {oe:#04x}")
        host.pin(clk_pin, c)
        host.pin(dat_pin, d)
    got = [await host.pop(eng=RX_ENG) for _ in POPPED]
    more, status = await host.pop(eng=RX_ENG), await host.status(eng=RX_ENG)
    tx_status = await host.status(eng=TX_ENG)

    chip = model.Chip(2)                                    # the same in the model
    chip.load(rx, eng=RX_ENG)
    chip.load(tx, eng=TX_ENG)
    for byte in SENT:
        chip.engines[TX_ENG].push(byte)
    chip.start(RX_ENG)
    chip.engines[TX_ENG].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)        # as the host did: RUN without CLR, the bytes stay
    for c, d in zip(clk, dat):
        chip.set_input(clk_pin, c)
        chip.set_input(dat_pin, d)
        chip.clock()
    in_model = list(chip.engines[RX_ENG].rx)

    wrong = []
    if got != POPPED or in_model != POPPED:
        wrong.append(f"of the frames 1c, e0 with the wrong parity bit, 5a the host popped"
                     f" {' '.join('none' if b is None else f'{b:02x}' for b in got)} and the model read {bytes(in_model).hex(' ')};"
                     f" expected 1c 5a from both")
    if more is not None or status & isa.ST_RX_OVF:
        wrong.append(f"after the two bytes the host popped {more} and the status is {status:#04x}: one more byte or RX_OVF")
    if driven:
        wrong.append(f"only TX moves, and at {driven[0]}")
    rtl, ref = ([n for _, n in runs_after_idle(levels, 1)] for levels in (line, chip.pin_trace(tx_pin)))
    if rtl != ref:
        k = next((k for k, pair in enumerate(zip(rtl, ref)) if pair[0] != pair[1]), min(len(rtl), len(ref)))
        wrong.append(f"the chip and the model differ on TX: level {k} after the first start bit lasts {rtl[k:k + 1]} clocks on"
                     f" the chip and {ref[k:k + 1]} in the model, of {len(rtl)} and {len(ref)} levels")
    fault = uartx.fault(line, BIT, SENT, "E")
    if fault:
        wrong.append(f"twelve bytes as 8E1 frames with bits of {BIT} clocks: {fault}")
    if not tx_status & isa.ST_TX_EMPTY:
        wrong.append(f"the transmitter's status is {tx_status:#04x} after its twelve bytes: the TX FIFO is not empty")
    if wrong:
        stop("parity on the chip: " + "; ".join(wrong))

    if SIGROK:
        decode(write_vcd("sigrok_uart_parity", tx=line), "uart:rx=tx:baudrate=115200:parity=even", uart_says(SENT))
        frames = ps2.decode(clk, dat)
        for k, (byte, ok) in enumerate(FRAMES[:-1]):
            first, last = frames[k].clock - 40 * US, frames[k + 1].clock + US
            vcd = write_vcd(f"sigrok_ps2_parity_{k}", clk=clk[first:last], data=dat[first:last])
            run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ps2:clk=clk:data=data",
                                  "-A", "ps2=start-bit:stop-bit:parity-ok:parity-err:word"], capture_output=True, text=True, timeout=60)
            said = [text.removeprefix("ps2-1: ") for text in run.stdout.splitlines()]
            says = ["Start bit", f"Data: {byte:02x}", "Parity OK" if ok else "Parity error", "Stop bit"]
            if (said, run.stderr) != (says, ""):
                stop(f"sigrok's ps2 decoder on frame {k}, the byte {byte:02x} with a {'right' if ok else 'wrong'} parity bit:"
                     f" it printed {said} and the table says {says}; its stderr: {run.stderr!r}")
    dut._log.info("parity on the chip: 1c and 5a popped and e0 dropped as in the model, twelve 8E1 frames with the model's timing"
                  + (", both read by sigrok" if SIGROK else ", sigrok-cli is not installed"))
