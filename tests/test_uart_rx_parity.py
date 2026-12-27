"""Checks for programs/uart_rx_parity.s, the 8E1 receiver that checks the
parity bit, alone and behind programs/uart_tx_parity.s. The program and
these tests were written by Claude (docs/ai-use.md).

The sender is uartx.waveform(): ideal edges, a bit of a whole number of
clocks. Expected values come from UART and from the header of the program: a
frame with even parity and a stop bit of 1 pushes its byte, any other frame
pushes nothing and the frame after it is read. WINDOW is measured, and one
test holds it from both sides.

Run alone:   python -m pytest tests/test_uart_rx_parity.py -q
"""
import random

import pytest

from bench import Run, fail, hexes, source
from mockingbird import asm, isa, model, uartx

SOURCE = source("uart_rx_parity")
RX, DIV, BIT = 1, 54, 432
GOOD, PARITY, STOP = {}, dict(parity_ok=False), dict(stop_level=0)
# Measured 2026-12-27: with frames back to back at CLKDIV 54 the receiver reads a sender whose bit is 418 to 448
# clocks at every alignment against the tick, 3.24 % fast to 3.70 % slow of the chip's own 432.
WINDOW = (418, 448)


def line(spec, bit=BIT, gap=0, lead=700):
    """spec: [(byte, GOOD or PARITY or STOP)] as 8E1 frames with gap clocks
    of idle line between them -> (levels, the bytes of the good frames). A
    frame with a stop bit of 0 is followed by one idle bit more: with the
    next start bit straight after it, no receiver can tell where that frame
    begins."""
    out = [1] * lead
    for byte, how in spec:
        out += uartx.waveform(byte, bit, "E", **how) + [1] * (gap + (bit if how is STOP else 0))
    return out + [1] * (3 * bit + 800), [byte for byte, how in spec if not how]


def received(levels, **more):
    return Run(SOURCE, pop=True, idle={RX: 1}, **more).clock(levels={RX: levels})


def check(r, want, what, ovf=False):
    if r.rx != list(want) or bool(r.e.status() & isa.ST_RX_OVF) != ovf or r.moved():
        k = next((k for k, pair in enumerate(zip(r.rx, want)) if pair[0] != pair[1]), min(len(r.rx), len(want)))
        fail(f"{what}: the host popped {len(r.rx)} bytes for {len(want)} good frames, from frame {k} on {hexes(r.rx[k:k + 10])}"
             f" where {hexes(want[k:k + 10])} was sent; RX_OVF is {'set' if r.e.status() & isa.ST_RX_OVF else 'clear'};"
             f" {r.moved() or 'no pad driven'}")


def test_the_file():
    p = asm.assemble(SOURCE)
    assert p.pins == {"RX": RX} and (p.cfg["SHIFT"], p.cfg["JMPPIN"], p.cfg["CLKDIV"]) == (isa.SHIFT_IN_RIGHT, RX, DIV)
    assert len(p.words) <= 32 and "Written by Claude; see docs/ai-use.md" in SOURCE


def test_all_256_bytes_right_and_wrong():
    """Every byte three times, in an order from a seed, back to back: with
    the right parity bit, the wrong one, and the right one and a stop bit of
    0. Exactly the 256 good frames are popped, in order."""
    spec = [(byte, how) for byte in range(256) for how in (GOOD, PARITY, STOP)]
    random.Random(1).shuffle(spec)
    levels, want = line(spec)
    check(received(levels), want, "256 bytes, each sent good, with the wrong parity bit and with a stop bit of 0")


@pytest.mark.parametrize("shift", range(0, DIV, 6))
def test_every_alignment_against_the_tick(shift):
    """Forty frames from a seed, six in ten good, starting at nine places in
    the tick, with one, two or no idle bits between them."""
    rng = random.Random(shift)
    spec = [(rng.randrange(256), GOOD if rng.random() < 0.6 else rng.choice((PARITY, STOP))) for _ in range(40)]
    levels, want = line(spec, gap=rng.choice((0, BIT, 2 * BIT + 17)), lead=700 + shift)
    check(received(levels), want, f"forty frames, the first {shift} clocks into a tick")


@pytest.mark.parametrize("bit", WINDOW)
def test_the_window_of_senders(bit):
    """Measured: a sender with a bit of 418 to 448 clocks is read back to
    back at all 54 alignments. Thirty frames, good ones and wrong ones."""
    rng = random.Random(bit)
    spec = [(rng.randrange(256), GOOD if rng.random() < 0.7 else PARITY) for _ in range(30)]
    for shift in range(0, DIV, 9):
        levels, want = line(spec, bit=bit, lead=700 + shift)
        check(received(levels), want, f"a sender with a bit of {bit} clocks, {shift} clocks into a tick")


@pytest.mark.parametrize("bit", [WINDOW[0] - 1, WINDOW[1] + 1])
def test_outside_the_window_bytes_are_lost(bit):
    """Measured: one clock a bit outside the window, some alignment loses or
    changes a byte in sixty frames back to back."""
    rng = random.Random(bit)
    spec = [(rng.randrange(256), GOOD) for _ in range(60)]
    for shift in range(DIV):
        levels, want = line(spec, bit=bit, lead=700 + shift)
        if received(levels).rx != want:
            return
    fail(f"measured before: a sender with a bit of {bit} clocks loses bytes at some alignment. Now all 54 are read: the window"
         f" has moved, measure it again")


def test_a_full_rx_fifo_drops_the_byte_and_sets_rx_ovf():
    data = [0x40 + k for k in range(isa.FIFO_DEPTH + 4)]
    levels, _ = line([(byte, GOOD) for byte in data[:isa.FIFO_DEPTH + 1]])
    r = Run(SOURCE, pop=False, idle={RX: 1}).clock(levels={RX: levels})
    assert list(r.e.rx) == data[:isa.FIFO_DEPTH] and r.e.status() & isa.ST_RX_OVF, (hexes(r.e.rx), r.e.status())
    r.host.pop = True
    r.clock(levels={RX: line([(byte, GOOD) for byte in data[isa.FIFO_DEPTH + 1:]])[0]})
    check(r, data[:isa.FIFO_DEPTH] + data[isa.FIFO_DEPTH + 1:], "16 bytes kept, one dropped, three more frames", ovf=True)


def test_a_clr_in_the_middle_of_a_frame():
    """A CLR while a frame is on the line: the rest of that frame is read as
    whatever it looks like, and after one idle frame time the next frame is
    read from its start bit."""
    levels, _ = line([(0x55, GOOD)])
    r = Run(SOURCE, pop=True, idle={RX: 1}).clock(levels={RX: levels[:700 + 4 * BIT]})
    r.clr()
    r.clock(levels={RX: levels[700 + 4 * BIT:] + [1] * 11 * BIT})
    before = list(r.rx)
    r.clock(levels={RX: line([(0xC3, GOOD), (0x3C, GOOD)])[0]})
    assert r.rx[len(before):] == [0xC3, 0x3C], f"after a CLR in a frame and an idle line the host popped {hexes(r.rx[len(before):])}"


def test_behind_the_transmitter_on_two_engines():
    """programs/uart_tx_parity.s on engine 0 with its TX wired to RX of this
    program on engine 1: sixty bytes from the host go round and come back,
    with the host pushing and popping as fast as the port allows."""
    tx, rx = asm.assemble(source("uart_tx_parity")), asm.assemble(SOURCE)
    chip = model.Chip(2)
    chip.set_input(RX, 1)
    chip.load(tx, eng=0)
    chip.load(rx, eng=1)
    chip.start(0)
    chip.start(1)
    to, back = model.Host(chip, eng=0), model.Host(chip, eng=1, pop=True)
    data = random.Random(4).sample(range(256), 60)
    to.send(*data)
    for _ in range(62 * 11 * BIT):
        chip.set_input(RX, (chip.pins.out >> tx.pins["TX"]) & 1)
        to.clock()
        back.clock()
        chip.clock()
    assert back.rx == data, f"sixty bytes sent through both programs: {len(back.rx)} came back, the first {hexes(back.rx[:12])}"
    assert not chip.engines[1].status() & isa.ST_RX_OVF
