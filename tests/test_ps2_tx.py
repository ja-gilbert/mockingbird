"""Checks for programs/ps2_tx.s, PS/2 host to device. The program, the
Device of mockingbird/ps2.py and these tests were written by Claude
(docs/ai-use.md).

The program runs in the model with a paced host. The two wires are open
drain: low when the chip or the device pulls. The device clocks, takes the
bits at its rising edges, checks what the host does on the wires and
acknowledges. Expected values come from the protocol as Adam Chapweske
describes it ("The PS/2 Mouse/Keyboard Protocol", host-to-device) and from
the header of the program. Where a number is only what the program does, the
test says "measured". The device is our own, so the first test checks it on
a host written out by hand.

Run alone:   python -m pytest tests/test_ps2_tx.py -q
"""
import random

import pytest

from bench import Run, fail, hexes, source
from mockingbird import asm, isa, model, ps2

SOURCE = source("ps2_tx")
CLK, DAT, US, DIV = 8, 9, ps2.US, 50
CORNERS = [dict(high=high * US, low=low * US) for high in (30, 50) for low in (30, 50)]
NAMES = [f"{c['high'] // US}/{c['low'] // US} us" for c in CORNERS]
QUICK = dict(high=10 * US, low=10 * US, wait=20 * US, before=5 * US)    # six times the fastest clock of the protocol
# Measured 2026-12-27 with a device that starts to clock 100 us after the request, the soonest ours does: the
# program sends at CLKDIV 44 to 361. Below, the request is shorter than 100 us; above, the first bit is late.
SMALLEST, LIMIT = 44, 361


def sent(data, clocks, dev, **more):
    r = Run(SOURCE, pop=True, idle={CLK: 1, DAT: 1}, **more).send(*data)
    wires = ps2.on_pads(dev, CLK, DAT)
    r.clock(clocks, device=wires)
    return r, wires.levels


def check(r, dev, data, what, acked=True):
    took = [byte for byte, *_ in dev.got]
    flags = {(p, s) for _, p, s in dev.got}
    if took != list(data) or flags - {(True, True)} or dev.errors or r.rx != [0 if acked else 1] * len(data) or r.moved((CLK, DAT)):
        fail(f"{what}: the device took {hexes(took)} for {hexes(data)}, (parity right, stop bit 1) were {sorted(flags)}, it saw"
             f" {len(dev.errors)} faults, the first {(dev.errors + ['none'])[0]}; the host popped {hexes(r.rx)};"
             f" {r.moved((CLK, DAT)) or 'no other pad moved'}")


def test_the_device_by_hand():
    """Device against a host written out here: CLK low for 110 us, DAT low,
    CLK let go; then 0x35 (1 0 1 0 1 1 0 0 from bit 0), parity 1 for four
    ones, stop, each put on DAT 3 us after a falling edge. And a host that
    asks after 90 us, and one that moves DAT while CLK is high."""
    def host(inhibit=110, late=3, bits=(1, 0, 1, 0, 1, 1, 0, 0, 1, 1)):
        dev, clk, dat, falls, was, k = ps2.Device(), 0, 1, 0, 1, None
        for t in range(1200 * US):
            if t == (inhibit - 10) * US:
                dat = 0
            if t == inhibit * US:
                clk = 1
            c, d = dev.step(clk, dat)
            if was and not c:
                falls, k = falls + 1, t + late * US
            if t == k and falls <= len(bits):
                dat = bits[falls - 1]
            was = c
        return dev
    assert (host().got, host().errors) == ([(0x35, True, True)], [])
    assert host(bits=(1, 0, 1, 0, 1, 1, 0, 0, 0, 1)).got == [(0x35, False, True)]
    assert host(bits=(1, 0, 1, 0, 1, 1, 0, 0, 1, 0)).got == [(0x35, True, False)]
    assert "at least 100 us" in host(inhibit=90).errors[0][1]
    assert "only while CLK is low" in host(late=40).errors[0][1]


def test_the_file():
    p = asm.assemble(SOURCE)
    assert p.pins == {"CLK": CLK, "DAT": DAT}
    assert (p.cfg["SHIFT"], p.cfg["JMPPIN"], p.cfg["CLKDIV"]) == (isa.SHIFT_OUT_RIGHT, DAT, DIV)
    assert len(p.words) <= 32 and "Written by Claude; see docs/ai-use.md" in SOURCE


def test_all_256_bytes():
    """Every byte, in an order from a seed, to the quick device: it takes
    each with the right parity bit and a stop bit of 1, sees no fault, and
    the host pops 0x00 for each."""
    data = random.Random(1).sample(range(256), 256)
    dev = ps2.Device(**QUICK)
    r, _ = sent(data, 256 * 19200, dev)
    check(r, dev, data, "256 bytes to the quick device")


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
@pytest.mark.parametrize("wait", [100, 1000])
def test_the_corners_of_the_clock(corner, wait):
    """Six bytes to a device at each corner of the clock times, which starts
    to clock 100 us or 1 ms after the request."""
    data = [0xF4, 0x00, 0xFF, 0x55, 0xAA, 0xED]
    dev = ps2.Device(wait=wait * US, **corner)
    r, _ = sent(data, 6 * (140 + wait + 11 * 100 + 60) * US, dev)
    check(r, dev, data, f"six bytes, CLK {corner['high'] // US}/{corner['low'] // US} us, the device {wait} us after the request")


def test_what_the_host_does_on_the_wires():
    """Measured at CLKDIV 50, over all 50 alignments of the device against
    the tick: the program holds CLK low for 5750 clocks, 115 us, with DAT low
    for the last 50 of them, and every later change of DAT comes 52 to 151
    clocks after a falling edge of CLK, so at least 26.98 us before the
    rising edge at which the fastest device takes the bit."""
    held, after = set(), set()
    for shift in range(DIV):
        dev = ps2.Device(wait=100 * US + shift)
        r, levels = sent([0x35, 0xCA], 2 * 1100 * US, dev)
        check(r, dev, [0x35, 0xCA], f"two bytes, the device {shift} clocks later")
        clk, dat = zip(*levels)
        falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]
        rises = [t for t in range(1, len(clk)) if clk[t] and not clk[t - 1]]
        held |= {rises[0] - falls[0], rises[0] - next(t for t in range(falls[0], rises[0]) if not dat[t])}
        chip = [0 if (oe >> 1) & 1 else 1 for _, oe in r.chip.trace[-len(clk):]]           # DAT as the chip alone drives it
        moves = [t for t in range(rises[0] + 1, falls[11]) if chip[t] != chip[t - 1]]
        after |= {t - max(f for f in falls if f <= t) for t in moves}
    if (sorted(held), min(after), max(after)) != ([50, 5750], 52, 151):
        fail(f"measured before: CLK held low for 5750 clocks with DAT low for the last 50, and DAT moved 52 to 151 clocks after a"
             f" falling edge. Now (held, DAT low before) are {sorted(held)} and DAT moves {min(after)} to {max(after)} clocks after")


def test_a_device_that_does_not_acknowledge():
    """The device takes the byte and leaves DAT alone at the eleventh edge:
    the host pops 0x01."""
    dev = ps2.Device(ack=False)
    r, _ = sent([0xF4, 0x35], 2 * 1100 * US, dev)
    check(r, dev, [0xF4, 0x35], "two bytes to a device that does not acknowledge", acked=False)


def test_no_device_and_a_clr():
    """With no device the program asks and waits for a clock that does not
    come: CLK let go, DAT held low, the engine stalled, nothing pushed. That
    is the limit the header names. A CLR lets both wires go, and with a
    device on the wires the next byte is sent."""
    r = Run(SOURCE, pop=True, idle={CLK: 1, DAT: 1}).send(0xF4)
    r.clock(600 * US)
    pulls = [(oe >> k) & 1 for k in (0, 1) for _, oe in [r.chip.trace[-1]]]
    assert pulls == [0, 1] and r.e.status() & isa.ST_STALLED and not r.rx, (pulls, r.e.status(), r.rx)
    r.clr()
    r.clock(10 * DIV)
    assert r.chip.trace[-1][1] == 0, f"after a CLR the enables are {r.chip.trace[-1][1]:#04x}: both wires should be free"
    dev = ps2.Device()
    r.send(0xED).clock(1100 * US, device=ps2.on_pads(dev, CLK, DAT))
    check(r, dev, [0xED], "a CLR with no device on the wires, then a device and 0xed")


def test_a_clr_in_the_request_lets_clk_go():
    """A CLR while the program holds CLK low for the request: it starts
    again and lets both wires go, as the header says."""
    r = Run(SOURCE, pop=True, idle={CLK: 1, DAT: 1}).send(0xF4)
    r.clock(60 * US)
    assert r.chip.trace[-1][1] & 3 == 1, f"60 us into the request the enables are {r.chip.trace[-1][1]:#04x}: CLK pulled, DAT free"
    r.clr()
    r.clock(10 * DIV)
    assert r.chip.trace[-1][1] == 0, f"after a CLR in the request the enables are {r.chip.trace[-1][1]:#04x}: both wires should be free"


def test_pads_left_high_by_an_earlier_program():
    """Pins keep their state across a CLR, so the levels of the two pads
    can be 1 when the program starts: it sets them to 0 before it pulls a
    wire, and no pad ever drives a wire high."""
    r = Run(SOURCE, pop=True, idle={CLK: 1, DAT: 1})
    r.chip.pins.out |= 1 << CLK | 1 << DAT
    dev = ps2.Device()
    r.send(0xF4).clock(1100 * US, device=ps2.on_pads(dev, CLK, DAT))
    high = [t for t, (out, oe) in enumerate(r.chip.trace) if oe & (out >> 8) & 3]
    assert not high, f"a pad drives a wire high on {len(high)} clocks, the first clock {high[0]}"
    took = [byte for byte, *_ in dev.got]
    assert took == [0xF4] and not dev.errors and r.rx == [0], (hexes(took), dev.errors[:1], r.rx)


def test_reads_no_pin_but_its_two():
    """Every other input held high changes nothing: the host still pops
    0x00 for an acknowledged byte."""
    idle = {pin: 1 for pin in range(16) if pin not in (5, 6, 7)}
    r = Run(SOURCE, pop=True, idle=idle)
    dev = ps2.Device()
    r.send(0xF4, 0x00).clock(2 * 1100 * US, device=ps2.on_pads(dev, CLK, DAT))
    assert [byte for byte, *_ in dev.got] == [0xF4, 0x00] and not dev.errors and r.rx == [0, 0], (dev.got, dev.errors[:1], r.rx)


def took_at(div, shifts, **corner):
    """The alignments at which a device does not take 0x35 and 0xCA right at this CLKDIV."""
    out = []
    for shift in shifts:
        dev = ps2.Device(wait=100 * US + shift, **corner)
        r, _ = sent([0x35, 0xCA], 2 * (140 * div + 1300 * US), dev, CLKDIV=div)
        if [g for g in dev.got] != [(0x35, True, True), (0xCA, True, True)] or dev.errors or r.rx != [0, 0]:
            out.append(shift)
    return out


@pytest.mark.parametrize("corner", CORNERS, ids=NAMES)
def test_the_largest_clkdiv(corner):
    """Measured: CLKDIV 361, a tick of 7.22 us, still sends to every corner
    when the device starts to clock 100 us after the request. From letting
    CLK go to the first bit on DAT the program takes 18 ticks, and the bit
    has to be there before the first rising edge, 130 us after the request
    at the soonest: 18 ticks of 362 clocks are 130.32 us."""
    lost = took_at(LIMIT, range(0, LIMIT, 31), **corner)
    if lost:
        fail(f"measured before: CLKDIV {LIMIT} sends to every corner. Now CLK {corner['high'] // US}/{corner['low'] // US} us"
             f" fails when the device starts {lost} clocks later, of 12 alignments")


def test_one_more_than_the_largest_clkdiv_fails():
    lost = took_at(LIMIT + 1, range(0, LIMIT + 1, 40), **CORNERS[0])
    if not lost:
        fail(f"measured before: CLKDIV {LIMIT + 1} fails at the fastest clock at some alignments. Now none of 10 does: the"
             f" largest CLKDIV has moved, measure it again")


def test_the_smallest_clkdiv():
    """Measured: the request is 115 ticks of CLK low, so CLKDIV 44 holds it
    for 101.2 us and CLKDIV 43 for 98.9 us, which the device names."""
    assert not took_at(SMALLEST, range(0, SMALLEST, 9), **CORNERS[0])
    dev = ps2.Device()
    sent([0x35], 1300 * US, dev, CLKDIV=SMALLEST - 1)
    assert dev.errors and "at least 100 us" in dev.errors[0][1], dev.errors[:1]


@pytest.mark.parametrize("clr", [True, False], ids=["with a CLR", "shortfall: without"])
def test_both_directions_on_one_pair_of_wires(clr):
    """This program on engine 0 and programs/ps2_rx_parity.s on engine 1,
    its two inputs on the same wires. The host sends 0xF4 and the device
    acknowledges; 1.2 ms later the device sends 0xFA and 0x1C. The receiver
    hears the host's frame too, as twelve falling edges of CLK: the request
    and the eleven clocks. It takes eleven as a frame, which it drops, and
    the twelfth as the start of the next, so it has lost its place. With a
    CLR of the receiver after the host's byte, as the header says, it pops
    fa 1c. Shortfall: without the CLR it does not."""
    tx, rx = asm.assemble(SOURCE), asm.assemble(source("ps2_rx_parity"))
    chip = model.Chip(2)
    for pin in (CLK, DAT, rx.pins["CLK"], rx.pins["DAT"]):
        chip.set_input(pin, 1)
    chip.clock(4)
    chip.load(tx, eng=0)
    chip.load(rx, eng=1)
    chip.start(0)
    chip.start(1)
    to, back = model.Host(chip, eng=0, pop=True), model.Host(chip, eng=1, pop=True)
    dev = ps2.Device()
    wires = ps2.on_pads(dev, CLK, DAT, also=(rx.pins["CLK"], rx.pins["DAT"]))
    to.send(0xF4)
    cleared = False
    for t in range(4400 * US):
        if to.rx and clr and not cleared:
            chip.engines[1].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
            cleared = True
        if t == 2000 * US:
            dev.send(0xFA)
            dev.send(0x1C)
        for pin, level in wires(t, chip.pins.out, chip.pins.oe).items():
            chip.set_input(pin, level)
        to.clock()
        back.clock()
        chip.clock()
    assert (dev.got, dev.errors, to.rx) == ([(0xF4, True, True)], [], [0]), (dev.got, dev.errors, to.rx)
    assert not dev.queue, "the device has not sent both of its frames"
    if clr:
        assert back.rx == [0xFA, 0x1C], f"with a CLR after the host's byte the receiver popped {hexes(back.rx)}, expected fa 1c"
    else:
        assert back.rx != [0xFA, 0x1C], "measured before: without a CLR the receiver has lost its place. Now it pops fa 1c: correct the header"
