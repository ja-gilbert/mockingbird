"""How far a sender's bit rate may be from the chip's own before
programs/uart_rx.s loses a byte, and the rate the two UART programs ship with.
Everything runs in the model with the host limited to the real port's byte
rate (model.Host). The sender's line is built here, one sample per clock, so
its bit can be any whole number of clocks.

The windows below are a table. It comes from the tick counts in the header of
programs/uart_rx.s and not from a run of the program. Counted from the tick at
which the WAIT saw the start bit, which is up to one tick after the edge: data
bit k is read at tick 11 + 8k, the stop bit is checked at tick 75 and the WAIT
runs again at tick 77. So a sender whose bit is b clocks long is received
whole, at every alignment of its stream against the tick, when

    back to back:            10 b >= 77 CLKDIV   and   9 b <= 75 CLKDIV
    one idle bit or more:     9 b >= 68 CLKDIV   and   9 b <= 75 CLKDIV

Fast side, back to back: the WAIT must be running again before the next start
bit, or the receiver falls a little further behind with every byte. Fast side
with an idle bit: bit 7 must be read before the stop bit starts. Slow side:
the stop check must not come while bit 7 is still on the line.

"Whole" means every alignment tried received every byte, in order, with
RX_OVF clear. "Lost" means at least one alignment lost or changed a byte.

Run alone:   python -m pytest tests/test_uart_tolerance.py -q
"""
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, uart

PROGS = Path(__file__).resolve().parents[1] / "programs"
RX, TX = PROGS / "uart_rx.s", PROGS / "uart_tx.s"

# What the programs ship with, from the header of uart_tx.s: CLKDIV = clock / (8 x baud), 54 at 50 MHz and
# 115200 baud, 8 ticks per bit. 54 x 8 = 432 clocks per bit is 115,741 baud, 0.47 % above 115200.
SHIPPED = dict(clock_hz=50_000_000, baud=115200, clkdiv=54, bit_clocks=432, within_percent=0.5)

WINDOW = [
    # CLKDIV, idle bits between frames, then the sender's bit in clocks:
    #        fast side: first lost, last whole      slow side: last whole, first lost
    (8, 0, 61, 62, 66, 67),             # 77 x 8 / 10 = 61.6          75 x 8 / 9 = 66.7
    (8, 1, 60, 61, 66, 67),             # 68 x 8 / 9 = 60.4
    (54, 0, 415, 416, 450, 451),        # 77 x 54 / 10 = 415.8        75 x 54 / 9 = 450
]
CASES = [(div, idle, bit, whole) for div, idle, *bits in WINDOW
         for bit, whole in zip(bits, (False, True, True, False))]

# Inside the window: bit 7 set and clear, bits 6 and 7 different both ways, so a stop check or a read of
# bit 7 that lands on a neighbour changes a byte.
MIXED = [0x00, 0xFF, 0x40, 0x80, 0x55, 0xAA, 0x7F, 0xBF]
# Outside it: 24 bytes, because back to back on the fast side the receiver falls behind byte by byte before
# it loses one, and all with bit 7 clear, because elsewhere only such a byte can go wrong (the stop check
# reads bit 7, or the read of bit 7 gets the stop bit).
CLEAR7 = [0x00, 0x55, 0x2A, 0x7F, 0x40, 0x3C] * 4
assert all(byte < 0x80 for byte in CLEAR7) and len(CLEAR7) == 24

# CLKDIV 8: every alignment, 24 bytes each. CLKDIV 54: a "whole" edge at all 54 alignments with 8 bytes
# each, so every byte of MIXED meets every alignment; a "lost" edge at six alignments with 24 bytes each.
WHOLE_STREAM = {8: MIXED * 3, 54: MIXED}
LOST_ALIGNMENTS = {8: range(8), 54: range(0, 54, 9)}


def received(bit, shift, data, idle_bits, **cfg):
    """One stream into programs/uart_rx.s: the line idles for two bit times and
    shift clocks, then the frames follow each other with idle_bits bit times
    between them. -> (the bytes the paced host popped, RX_OVF)"""
    prog = asm.assemble(RX.read_text())
    chip = model.Chip()
    chip.load(prog, **cfg)
    chip.start()
    host = model.Host(chip, pop=True)
    wave = ([1] * (2 * bit + shift)
            + [s for byte in data for s in uart.waveform(byte, bit, idle_after=idle_bits * bit)]
            + [1] * (2 * bit + 3 * host.FRAME))             # the last byte is popped within two host frames
    for level in wave:
        chip.set_input(prog.pins["RX"], level)
        host.clock()
        chip.clock()
    return host.rx, bool(chip.engines[0].status() & isa.ST_RX_OVF)


def check(div, idle, bit, whole, **cfg):
    data = WHOLE_STREAM[div] if whole else CLEAR7
    shifts = range(div) if whole else LOST_ALIGNMENTS[div]
    results = {shift: received(bit, shift, data, idle, **cfg) for shift in shifts}
    lost = [shift for shift, result in results.items() if result != (data, False)]
    what = f"a sender with a bit of {bit} clocks, {idle} idle bits between frames, receiver at CLKDIV {div}"
    if whole:
        got, ovf = results[lost[0]] if lost else (data, False)
        assert not lost, (f"{what}: bytes lost or changed at alignments {lost} of {len(shifts)}. At alignment"
                          f" {lost[0]} the host popped {bytes(got).hex(' ')} of {bytes(data).hex(' ')}, RX_OVF {ovf}")
    else:
        assert lost, f"{what}: every byte arrived at all {len(shifts)} alignments tried, and the header says it cannot"


@pytest.mark.parametrize("div,idle,bit,whole", [c for c in CASES if c[0] != SHIPPED["clkdiv"]])
def test_window_at_clkdiv_8(div, idle, bit, whole):
    """The eight edges of the two windows at CLKDIV 8, where the chip's own bit
    is 64 clocks, at all 8 alignments."""
    check(div, idle, bit, whole, CLKDIV=div)


@pytest.mark.parametrize("div,idle,bit,whole", [c for c in CASES if c[0] == SHIPPED["clkdiv"]])
def test_window_back_to_back_as_shipped(div, idle, bit, whole):
    """The four edges of the back-to-back window with programs/uart_rx.s exactly
    as shipped, CLKDIV from the file: the chip's own bit is 432 clocks."""
    assert asm.assemble(RX.read_text()).cfg["CLKDIV"] == div
    check(div, idle, bit, whole)


def test_shipped_rate_is_115200_baud_at_50_mhz():
    """programs/uart_tx.s with no override puts bits of exactly 432 clocks on TX,
    programs/uart_rx.s carries the same CLKDIV, and 432 clocks at 50 MHz is
    within 0.5 % of 115200 baud."""
    tx, rx = (asm.assemble(path.read_text()) for path in (TX, RX))
    assert tx.cfg["CLKDIV"] == rx.cfg["CLKDIV"] == SHIPPED["clkdiv"]
    data = [0x55, 0xC3]                                     # 0x55: every bit is a run of its own, the stop bit too
    bits = [b for byte in data for b in [0] + [(byte >> k) & 1 for k in range(8)] + [1]]
    chip = model.Chip()
    chip.load(tx)
    chip.start()
    host = model.Host(chip)
    host.send(*data)                                        # both are in the FIFO long before the first stop bit
    for _ in range((len(bits) + 4) * SHIPPED["bit_clocks"]):
        host.clock()
        chip.clock()
    # runs: reset low, idle high, the two frames, and the last stop bit running into the idle line
    got = model.runs(chip.pin_trace(tx.pins["TX"]))[2:-1]
    want = [(level, n * SHIPPED["bit_clocks"]) for level, n in model.runs(bits)[:-1]]
    assert got == want
    rate = SHIPPED["clock_hz"] / SHIPPED["bit_clocks"]
    assert abs(rate / SHIPPED["baud"] - 1) * 100 < SHIPPED["within_percent"], rate
