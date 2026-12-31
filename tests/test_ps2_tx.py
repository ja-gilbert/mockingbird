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


def test_the_push_waits_for_room():
    """The header: the PUSH waits for room, so pop one result for each byte
    sent. A host that pops nothing while 18 bytes wait: the device takes 17,
    the RX FIFO holds 16 results and the program stands in its PUSH with the
    seventeenth, which is not dropped. The eighteenth byte stays where it is.
    When the host pops, it gets 18 results and the device the last byte."""
    data = random.Random(2).sample(range(256), 18)
    dev = ps2.Device(**QUICK)
    r = Run(SOURCE, pop=False, idle={CLK: 1, DAT: 1}).send(*data)
    wires = ps2.on_pads(dev, CLK, DAT)
    r.clock(18 * 19200, device=wires)
    took, status = [byte for byte, *_ in dev.got], r.e.status()
    if took != data[:17] or len(r.e.rx) != isa.FIFO_DEPTH or not status & isa.ST_STALLED or status & isa.ST_RX_OVF or dev.errors:
        fail(f"a host that pops nothing: the device took {len(took)} bytes, the RX FIFO holds {len(r.e.rx)}, status {status:#04x},"
             f" the device saw {len(dev.errors)} faults")
    r.host.pop = True
    r.clock(2 * 19200, device=wires)
    check(r, dev, data, "18 bytes and a host that pops after the seventeenth")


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


def test_the_first_bit_over_clkdiv_312():
    """Measured, with a device that starts to clock 100 us after the request
    and the fastest clock, at eight alignments. At CLKDIV 312 the first bit is
    on DAT one to two ticks after the first falling edge, as every data bit
    is. Over that the edge has come before the program looks for it, 17 ticks
    after it let CLK go: at 330 the bit comes more than two ticks after the
    edge and up to 2.9, at 361 more than four and up to 4.2, and the device
    still takes it right."""
    after = {}
    for div in (312, 330, LIMIT):
        clocks = []
        for shift in range(0, div, div // 8 + 1):
            dev = ps2.Device(wait=100 * US + shift, **CORNERS[0])
            r, levels = sent([0x01], 140 * div + 1300 * US, dev, CLKDIV=div)
            check(r, dev, [0x01], f"CLKDIV {div}, the device {shift} clocks later")
            clk, _ = zip(*levels)
            falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]            # the request, then the device's edges
            chip = [0 if (oe >> 1) & 1 else 1 for _, oe in r.chip.trace[-len(clk):]]       # DAT as the chip alone drives it
            clocks.append(next(t for t in range(falls[1], falls[2]) if chip[t] != chip[t - 1]) - falls[1])
        after[div] = min(clocks), max(clocks)
    assert 312 < after[312][0] and after[312][1] <= 2 * 312 + 2, f"CLKDIV 312: one to two ticks, and the two clocks of the input. Now {after[312]} clocks"
    assert 2 * 330 + 2 < after[330][1] <= 2.9 * 330, f"CLKDIV 330: more than two ticks at some alignment, 2.9 at most. Now {after[330]} clocks"
    assert 4 * LIMIT < after[LIMIT][1] <= 4.2 * LIMIT, f"CLKDIV {LIMIT}: more than four ticks at some alignment, 4.2 at most. Now {after[LIMIT]} clocks"


def test_the_smallest_clkdiv():
    """Measured: the request is 115 ticks of CLK low, so CLKDIV 44 holds it
    for 101.2 us and CLKDIV 43 for 98.9 us, which the device names."""
    assert not took_at(SMALLEST, range(0, SMALLEST, 9), **CORNERS[0])
    dev = ps2.Device()
    sent([0x35], 1300 * US, dev, CLKDIV=SMALLEST - 1)
    assert dev.errors and "at least 100 us" in dev.errors[0][1], dev.errors[:1]


def on_one_pair(receiver, byte, clr, answer, later=0, wait=0):
    """This program on engine 0 and a receiver on engine 1, its two inputs on
    the same wires. The host sends a byte, the device acknowledges, and `answer`
    us after the start the device sends 0xFA and 0x1C. clr: the host gives the
    receiver a CLR when this program's result is there. later: the receiver is
    started so many clocks after this program; wait: the device begins so many
    clocks later. -> what the host pops from the receiver"""
    tx, rx = asm.assemble(SOURCE), asm.assemble(source(receiver))
    chip = model.Chip(2)
    for pin in (CLK, DAT, rx.pins["CLK"], rx.pins["DAT"]):
        chip.set_input(pin, 1)
    chip.clock(4)
    chip.load(tx, eng=0)
    chip.load(rx, eng=1)
    chip.start(0)
    chip.clock(later)
    chip.start(1)
    to, back = model.Host(chip, eng=0, pop=True), model.Host(chip, eng=1, pop=True)
    dev = ps2.Device(wait=100 * US + wait)
    wires = ps2.on_pads(dev, CLK, DAT, also=(rx.pins["CLK"], rx.pins["DAT"]))
    to.send(byte)
    cleared = False
    for t in range((answer + 2400) * US):
        if to.rx and clr and not cleared:
            chip.engines[1].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
            cleared = True
        if t == answer * US:
            dev.send(0xFA)
            dev.send(0x1C)
        for pin, level in wires(t, chip.pins.out, chip.pins.oe).items():
            chip.set_input(pin, level)
        to.clock()
        back.clock()
        chip.clock()
    assert (dev.got, dev.errors, to.rx) == ([(byte, True, True)], [], [0]), (dev.got, dev.errors, to.rx)
    assert not dev.queue, "the device has not sent both of its frames"
    return back.rx


@pytest.mark.parametrize("clr,answer,want", [(True, 2000, "fa 1c"), (False, 2000, ""), (False, 2200, "fa 1c")],
                         ids=["with a CLR", "shortfall: without", "without, the answer 0.2 ms later"])
def test_both_directions_on_one_pair_of_wires(clr, answer, want):
    """This program on engine 0 and programs/ps2_rx_parity.s on engine 1,
    its two inputs on the same wires. The host sends 0xF4. The device
    acknowledges and lets DAT go 0.85 ms after the start, and at 2 ms or at
    2.2 ms it sends 0xFA and 0x1C. The receiver hears the host's frame too. It
    passes over the request, CLK low with DAT high, as over an inhibit pulse,
    and reads the eleven clocks as a frame, which it drops: the acknowledge is
    a 0 where the stop bit is. Then it waits until DAT has been high for
    1.2 ms, as its header says.

    With a CLR of the receiver after the host's byte, which the header of this
    program asks for, it pops fa 1c. Shortfall: without the CLR it pops nothing
    when the answer's start bit comes 1.18 ms after the acknowledge, and fa 1c
    when it comes 1.38 ms after it. The receiver has not lost its place here:
    it counted the edges right and is waiting. The next test has a byte with
    which it does lose its place."""
    got = on_one_pair("ps2_rx_parity", 0xF4, clr, answer)
    assert got == list(bytes.fromhex(want)), (
        f"{'with' if clr else 'measured before: without'} a CLR after the host's byte and the answer at {answer} us the receiver"
        f" pops {want or 'nothing'}. Now it popped {hexes(got) or 'nothing'}{'' if clr else ': correct this text and the headers'}")


@pytest.mark.parametrize("receiver,byte,clr,later,want", [
    ("ps2_rx_parity", 0xED, False, False, "fa 1c"), ("ps2_rx_parity", 0xED, False, True, ""), ("ps2_rx_parity", 0xED, True, True, "fa 1c"),
    ("ps2_rx", 0xED, False, False, "ed fa 1c"), ("ps2_rx", 0xED, False, True, "fb fd"), ("ps2_rx", 0xED, True, True, "fa 1c"),
    ("ps2_rx", 0xF4, False, True, "fa fa 1c")])
def test_shortfall_a_receiver_that_looks_while_dat_moves(receiver, byte, clr, later, want):
    """Shortfall: with a receiver on the same wires, a byte from this program
    can cost the receiver its place, so the CLR after each byte sent is still
    needed. This program puts bit 0 on DAT one to two ticks after the first
    falling edge of the device's clock, 52 clocks after it at the earliest
    (test_what_the_host_does_on_the_wires), and both receivers look for the
    start bit one to two ticks after that edge. A look that comes after bit 0
    is there sees a 1 when bit 0 is a 1, as in 0xED, and a 1 is no start bit.
    The receiver then takes bit 1, a 0, for the start bit and is one edge
    behind from there on.

    Which comes first is a matter of where the edge falls in the two programs'
    ticks. With both started in the same clock the look comes first: 0xED is
    read as a frame, and the answer, fa 1c at 2.4 ms, is read too.
    programs/ps2_rx.s pushes ed fa 1c, and programs/ps2_rx_parity.s drops the
    host's byte at the acknowledge and pushes fa 1c. With the receiver started
    10 clocks later and the device 30 clocks later, the edge falls between a
    tick of the receiver and the next tick of this program, and bit 0 comes
    first. programs/ps2_rx_parity.s is one edge short of a frame when the
    host's byte ends, takes the first edge of fa for the eleventh, with a 0
    for the stop bit, and waits for an idle line through 1c, which follows
    50 us later: it pops nothing, however late the answer comes, because it
    counts edges and not time. programs/ps2_rx.s checks nothing and pushes two
    wrong bytes, fb fd. With a CLR after the host's byte both pop fa 1c.

    With a 0 for bit 0, as in 0xF4, the receiver stays in step, and reads
    every bit a clock early when bit 0 comes first: programs/ps2_rx.s pushes
    fa for the host's f4, and then the answer as it is.

    Measured in a scratch run and not held here: of 25 places of the edge, the
    receiver started 0, 10, 20, 30 or 40 clocks after this program and the
    device 0, 10, 20, 30 or 40 clocks later, 10 cost the receiver its place."""
    got = on_one_pair(receiver, byte, clr, 2400, later=10 * later, wait=30 * later)
    assert got == list(bytes.fromhex(want)), (
        f"measured before: {byte:02x} sent, {'with' if clr else 'without'} a CLR and {'bit 0' if later else 'the look'} first, the receiver pops"
        f" {want or 'nothing'}. Now it popped {hexes(got) or 'nothing'}: correct this text and the headers")