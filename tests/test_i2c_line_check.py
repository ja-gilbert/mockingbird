"""programs/i2c_line_check.s in the model, on two wires with a fault, or on
good ones with targets. Written by Claude, like the program; see
docs/ai-use.md.

The wires are those of mockingbird/i2c_line.py: a voltage that rises as
1 - exp(-t / RC), which is the line of NXP's UM10204 section 7.1, and a chip
input that switches at 0.3, 0.5 or 0.7 VDD. What a count has to be is worked
out here from that formula. The targets are i2c.Target, and the times of the
calls are measured by bus_times() of test_i2c_rise.py and held to UM10204
table 11, both written before this program.

What no test here can show is that a real wire with a real resistor rises like
that. That is for the bench."""
import math
from collections import Counter
from functools import lru_cache

import pytest

from bench import Run, hexes, source
from mockingbird import i2c, i2c_line
from mockingbird.i2c_line import FINE, HELD, HIGH, OPEN, SCL_FINE, SDA_FINE, UNPOWERED, Wires
from test_i2c_read import LIMITS_NS
from test_i2c_rise import I2C_MARGIN_NS, LEVELS, bus_times, rc_clocks

NAME = "i2c_line_check"
SDA, SCL = 8, 9
ALL = 119 << 1                                  # what the host pushes to have every address called
RC = 25                                         # clocks: 0.5 us, 10 kohm and 50 pF
CALL = 6150                                     # clocks, more than one call takes on a wire with this RC


def go(wires, *first, clocks=3200, **how):
    """The program on these wires, with these bytes from the host -> the Run."""
    run = Run(source(NAME), **{"pop": True, "idle": {SDA: 1, SCL: 1}, **how})
    run.chip.pins.out = 3 << SDA                # outputs left high by the program before
    run.send(*first)
    return more(run, wires, clocks)


def more(run, wires, clocks):
    def device(t, out, oe):
        sda, scl = wires.clock(*((out >> pin & 1) if oe >> pin - 8 & 1 else None for pin in (SDA, SCL)))
        return {SDA: sda, SCL: scl}
    return run.clock(clocks, device=device)


def rises_after(rc, at):
    """Clocks from the release to the first clock edge at which the wire is at the level where the input switches."""
    return max(1, math.ceil(rc * math.log(1 / (1 - at)) - 1e-9))


# ---- the wires

@pytest.mark.parametrize("at", LEVELS)
def test_the_count_is_the_rise_of_the_wire(at):
    """RC from 0 to 3 us, other on SCL than on SDA. The count is the clocks to the switching level and one more."""
    for rc in (0, 7, RC, 60, 150):
        pair = (rc, rc // 2 + 3)                            # SDA, SCL
        if max(rises_after(r, at) for r in pair) > 250:
            continue
        wires = Wires(rc=pair, at=at)
        run = go(wires)
        assert run.rx == [SCL_FINE, rises_after(pair[1], at) + 1, SDA_FINE, rises_after(pair[0], at) + 1], (rc, hexes(run.rx))
        assert wires.driven_high == [] and wires.fights == [] and run.moved(but=[SDA, SCL]) == ""


def test_the_longest_rise_that_counts():
    """253 clocks are the last that count as a rise: 254, and no test pulse. At 254 the count is 255, which is also
    what a wire gives that never comes up, and the test pulse follows."""
    for clocks, count, pulses in ((253, 254, 0), (254, 255, 32)):
        rc = (clocks - 0.5) / math.log(2)
        assert rises_after(rc, 0.5) == clocks
        wires = Wires(rc=rc)
        run = go(wires, clocks=6000)
        assert run.rx[1::2] == [count, count] and len(wires.driven_high) == pulses, (clocks, hexes(run.rx))


FAULTS = [
    # what is wrong with (SDA, SCL), and the four looks of each check in the header's order: the wire that is checked
    # and then the other one, at rest, pulled low, let go, after the test pulse. x: not looked at here.
    ((FINE, OPEN), "x1 01 01 11", None, "SCL stays where it is put"),
    ((OPEN, FINE), None, "x1 01 01 11", "SDA stays where it is put"),
    ((FINE, HELD), "01 01 01 01", None, "SCL is pulled low"),
    ((HELD, FINE), None, "01 01 01 01", "SDA is pulled low"),
    ((FINE, UNPOWERED), "01 01 01 01", None, "SCL is pulled low"),
    ((UNPOWERED, FINE), None, "01 01 01 01", "SDA is pulled low"),
    ((FINE, HIGH), "11 11 11 11", None, "SCL stays high"),
    ((HIGH, FINE), None, "11 11 11 11", "SDA stays high"),
    ((HELD, HELD), "00 00 00 00", "00 00 00 00", "SCL is pulled low"),
    ((UNPOWERED, UNPOWERED), "00 00 00 00", "00 00 00 00", "SDA is pulled low"),
]


def four(byte, wire):
    """The looks of one byte, the wire that is checked first."""
    return [f"{scl}{sda}" if wire == SCL else f"{sda}{scl}" for scl, sda in i2c_line.looks(byte)]


@pytest.mark.parametrize("faults,scl,sda,words", FAULTS)
def test_each_fault_of_a_wire_has_its_own_looks(faults, scl, sda, words):
    wires = Wires(rc=RC, faults=faults)
    run = go(wires)
    got = run.rx
    assert len(got) == 4, hexes(got)
    for wire, byte, want in ((SCL, got[0], scl), (SDA, got[2], sda)):
        if want:
            assert all(w in ("x", g) for look, say in zip(four(byte, wire), want.split()) for g, w in zip(look, say)), (four(byte, wire), want)
    assert got[1] == (rises_after(RC, 0.5) + 1 if faults[1] == FINE else 0 if faults[1] == HIGH else 255)
    assert got[3] == (rises_after(RC, 0.5) + 1 if faults[0] == FINE else 0 if faults[0] == HIGH else 255)
    text = i2c_line.report(got)
    assert any(line.startswith(words) for line in text) and "do not call" in text[-1], text
    # the test pulse: 16 clocks, and only on a wire that stayed low
    lengths = [len([t for w, t in wires.driven_high if w == wire]) for wire in (0, 1)]
    assert lengths == [16 if fault in (OPEN, HELD, UNPOWERED) else 0 for fault in faults]


def test_two_wires_that_touch():
    run = go(Wires(rc=RC, together=True))
    assert four(run.rx[0], SCL) == four(run.rx[2], SDA) == ["11", "00", "11", "11"]
    assert i2c_line.report(run.rx)[:2] == ["SCL takes the other wire low with it: the two touch", "SDA takes the other wire low with it: the two touch"]


@pytest.mark.parametrize("at,falls,floats", [(0.3, 205, 220), (0.5, 360, 380), (0.7, 700, 740)])
def test_how_slowly_a_wire_may_fall_after_the_test_pulse(at, falls, floats):
    """Let go of, a wire that somebody pulls down has 5 us to fall: with an RC of 4 us it is seen low at every input level.
    One that falls more slowly passes for a wire that nobody pulls."""
    for wire, faults in ((1, (FINE, UNPOWERED)), (0, (UNPOWERED, FINE))):
        for rc, words in ((falls, "is pulled low"), (floats, "stays where it is put")):
            run = go(Wires(rc=(RC, rc) if wire else (rc, RC), at=at, faults=faults), clocks=4000)
            assert words in i2c_line.report(run.rx)[1 - wire], (rc, hexes(run.rx))


def test_a_short_to_the_supply_behind_a_resistor():
    """200 ohm in series, as on JA of the Arty: the chip pulls its pad low and the pad is high at once when it lets go,
    which is a wire with no rise at all. The looks are those of a right bus and the count is 2. At 4.7 kohm and 30 pF,
    an RC of 7 clocks, the report has nothing to add."""
    for rc, odd in ((0, True), (7, False)):
        run = go(Wires(rc=(RC, rc)))
        assert run.rx[0] == SCL_FINE and (run.rx[1] == 2) == odd and ("short to the supply" in i2c_line.report(run.rx)[0]) == odd


def test_wires_that_the_program_before_left_low():
    """Both pads still pull low at the start: the program lets go and gives the wires 5 us before it looks at them at
    rest, enough for an RC of 3 us."""
    wires = Wires(rc=150)
    run = Run(source(NAME), idle={SDA: 0, SCL: 0}, pop=True)
    run.chip.pins.out, run.chip.pins.oe = 0, 3
    wires.volts = [0.0, 0.0]
    more(run, wires, 4000)
    assert run.rx[0::2] == [SCL_FINE, SDA_FINE]


def test_a_clr_in_the_middle():
    """In the middle of a call, with SCL pulled low or SDA, a CLR begins again and the bytes are those of a fresh start."""
    seen = set()
    for clocks in (3500, 3700, 3900, 4100):
        wires = Wires(i2c.Target(0x08), rc=RC)
        run = go(wires, ALL, clocks=clocks)
        seen |= {wire for wire in (0, 1) if wires.moves[wire][-1][1]}
        before = len(run.rx)
        run.clr()
        wires = Wires(i2c.Target(0x08), rc=RC)
        more(run, wires, 3200)
        more(run.send(0x12, 0x10), wires, 4 * CALL)
        assert run.rx[before:] == [SCL_FINE, rises_after(RC, 0.5) + 1, SDA_FINE, rises_after(RC, 0.5) + 1, 0x10, 0, 0], clocks
    assert seen == {0, 1}


def test_a_good_bus_sees_one_pulse_of_each_wire():
    """SCL low for 260 clocks with SDA high, then SDA low for 260 with SCL high: a clock pulse, and a START with a STOP
    after it and nothing between. And then nothing until the host pushes."""
    wires = Wires()
    run = go(wires, clocks=20_000)
    (sda, scl), (low, high) = wires.moves, (260, 270)
    assert [pulled for _, pulled in sda] == [pulled for _, pulled in scl] == [True, False]
    assert sda[1][0] - sda[0][0] == scl[1][0] - scl[0][0] == low and sda[0][0] - scl[1][0] >= high - 2
    assert run.rx == [SCL_FINE, 2, SDA_FINE, 2] and run.e.stalled


# ---- the calls

def lists(run, wires):
    """The clocks of the wires at which the first list of calls begins, the second one, and the end."""
    first, second = [t - 4 for t, name, _ in run.seen if name == "PULL"]     # the chip ran four clocks before the wires did
    return first, second, len(wires.sda)


@lru_cache(maxsize=None)
def every_address(crossed):
    """All 112 addresses on both orders of the wires, with targets at five -> (bytes, wires,
    the clocks of the lists). 1.3 million clocks."""
    wires = Wires(*(i2c.Target(a) for a in (0x08, 0x31, 0x50, 0x76, 0x77)), rc=RC, crossed=crossed)
    run = go(wires, ALL, ALL, clocks=224 * CALL + 6000)
    return run.rx, wires, lists(run, wires)


def test_every_address_is_called_once_and_the_reserved_ones_never():
    """Read from the wire by i2c.decode: 119 down to 8, each with a 0 for write and a STOP after the answer."""
    got, wires, (first, second, _) = every_address(False)
    assert got[4:] == [0xEE, 0xEC, 0xA0, 0x62, 0x10, 0, 0]
    assert i2c_line.report(got)[2:] == ["answers: 0x77 0x76 0x50 0x31 0x08"]
    called = i2c.decode(wires.sda[first:second + 200], wires.scl[first:second + 200])    # the last STOP is still rising at second
    assert called == [[(a << 1, a in (0x08, 0x31, 0x50, 0x76, 0x77))] for a in range(119, 7, -1)]


def formats(sda, scl):
    """-> what a target sees, counted: {(START or STOP, clock pulses, the START or STOP that comes next): how often}."""
    seen, last, count = Counter(), None, 0
    for was, now in zip(zip(sda, scl), zip(sda[1:], scl[1:])):
        if was[1] and now[1] and was[0] != now[0]:
            mark = "STOP" if now[0] else "START"
            seen[last, count, mark] += last is not None
            last, count = mark, 0
        elif now[1] and not was[1]:
            count += 1
    return +seen


def bits_between_start_and_stop(sda, scl):
    """-> the most clock pulses that a target counts after a START and before the next START or STOP."""
    return max(bits for (mark, bits, _) in formats(sda, scl) if mark == "START")


def test_the_calls_with_the_wires_exchanged_reach_nobody_on_a_right_bus():
    """The second list calls with SDA as the clock. A target on a right bus then never counts more than two bits between
    a START and the next START or STOP, whichever address is called, so it is never addressed. The same for the first
    list on a bus whose wires are exchanged."""
    got, wires, (first, second, end) = every_address(True)
    assert got[4:] == [0, 0xEE, 0xEC, 0xA0, 0x62, 0x10, 0]
    assert i2c_line.report(got)[2:] == ["answers: none", "answers with the two wires exchanged: 0x77 0x76 0x50 0x31 0x08"]
    assert bits_between_start_and_stop(wires.scl[first:second], wires.sda[first:second]) == 2     # as a target has them
    _, wires, (first, second, end) = every_address(False)
    begin = second + 200                                                # after the last STOP of the first list
    assert bits_between_start_and_stop(wires.sda[begin:end], wires.scl[begin:end]) == 2
    seen = formats(wires.sda[begin:end], wires.scl[begin:end])
    assert {bits: n for (mark, bits, _), n in seen.items() if mark == "START"} == {0: 156, 1: 236, 2: 111}
    assert {bits: n for (mark, bits, _), n in seen.items() if mark == "STOP"} == {0: 504}
    # by turns, and a STOP is the first: so 504 STOPs and 504 STARTs, and the last START has no STOP after it
    assert all(mark != after for mark, _, after in seen)


@pytest.mark.parametrize("byte", [5, 14])
def test_a_first_byte_that_the_header_forbids(byte):
    """From an odd byte and from one below 16 the list goes on to address 0 and does not end. first_byte() makes neither."""
    wires = Wires(rc=0)
    run = go(wires, byte, clocks=12 * CALL)
    begin, end = [t - 4 for t, name, _ in run.seen if name == "PULL"][0], len(wires.sda)
    stops = [t for t in range(begin + 1, end) if wires.scl[t] and wires.scl[t - 1] and wires.sda[t] and not wires.sda[t - 1]]
    called = [frame[0][0] for frame in i2c.decode(wires.sda[begin:stops[-1] + 9], wires.scl[begin:stops[-1] + 9])]
    assert len(called) >= 11 and called[-2:] == [0, 0] and run.rx[4:] == []
    assert byte not in [i2c_line.first_byte(a) for a in range(8, 120)]


def test_the_bytes_that_the_host_pushes():
    assert [i2c_line.first_byte(), i2c_line.first_byte(8), i2c_line.first_byte(0x50)] == [238, 16, 0xA0]
    for address in (0, 7, 120, 127):
        with pytest.raises(ValueError):
            i2c_line.first_byte(address)


def test_the_report_after_the_first_list_alone():
    """The second list is the host's choice: without it the bytes end with the first 0."""
    wires = Wires(i2c.Target(0x50), rc=RC)
    got = go(wires, i2c_line.first_byte(0x51), clocks=75 * CALL).rx
    assert got[4:] == [0xA0, 0] and i2c_line.report(got)[2:] == ["answers: 0x50"]
    assert i2c_line.report([*got, 0])[2:] == ["answers: 0x50"] and i2c_line.calls([0]) == ([], None)


def test_the_host_says_where_to_begin_and_when():
    """Nothing is called before the host pushes a byte, and the second list waits for a second byte."""
    wires = Wires(i2c.Target(0x09), rc=RC)
    run = go(wires, clocks=9000)
    assert len(run.rx) == 4 and [len(moves) for moves in wires.moves] == [2, 2]
    more(run.send(0x14), wires, 4 * CALL)
    assert run.rx[4:] == [0x12, 0]
    still = len(wires.moves[0])
    more(run, wires, 9000)
    assert len(wires.moves[0]) == still and run.e.stalled
    more(run.send(0x10), wires, 2 * CALL)
    assert run.rx[4:] == [0x12, 0, 0]
    still = len(wires.moves[0]), len(wires.moves[1])
    more(run, wires, 9000)
    assert (len(wires.moves[0]), len(wires.moves[1])) == still and wires.sda[-1] == wires.scl[-1] == 1


@pytest.mark.parametrize("crossed,targets", [(False, 18), (False, 12), (True, 18), (True, 11)])
def test_the_host_that_comes_late(crossed, targets):
    """More bytes than the FIFO holds: the program waits in its PUSH with the bus free, and loses none. In each order of
    the wires once with an address as the byte that has to wait, and once with the 0 at the end."""
    wires = Wires(*(i2c.Target(8 + k) for k in range(targets)), rc=0, crossed=crossed)
    answers = [8 + k << 1 for k in reversed(range(targets))]
    first = (0x10, answers[0]) if crossed else (answers[0],)
    run = go(wires, *first, clocks=17 * CALL, pop=False)
    assert run.e.stalled and len(run.e.rx) == 16 and wires.sda[-1] == wires.scl[-1] == 1
    run.host.pop = True
    more(run, wires, 8 * CALL)
    assert run.rx[4:] == [0] * crossed + answers + [0]


@pytest.mark.parametrize("crossed", [False, True])
@pytest.mark.parametrize("rise_ns", [0, 300, 1000])
def test_the_calls_keep_every_time_of_the_standard(crossed, rise_ns):
    """Standard mode, at no rise time, at 300 ns and at the longest that the mode allows, with the input switching at
    three levels: each time of table 11 with 50 ns to spare, for both lists. The list that is measured is the
    one that reaches the targets."""
    limits = {name: ns for name, ns in LIMITS_NS[100_000].items() if name != "su_sta"}
    for at in LEVELS:
        wires = Wires(i2c.Target(0x08), rc=rc_clocks(rise_ns), at=at, crossed=crossed)
        run = go(wires, *([0x12, 0x10] if not crossed else [0x10, 0x12]), clocks=3 * CALL + 6000)
        assert run.rx[4:] == ([0x10, 0, 0] if not crossed else [0, 0x10, 0]), hexes(run.rx)
        begin, end = lists(run, wires)[crossed:][:2]
        mine = [[move for move in moves if begin <= move[0] < end] for moves in wires.moves]
        times = bus_times(tuple(reversed(mine) if crossed else mine), rc_clocks(rise_ns), rc_clocks(rise_ns))
        assert set(limits) < set(times) and "su_sta" not in times
        for name, limit in limits.items():
            assert times[name] * 20 >= limit + I2C_MARGIN_NS, (name, times[name] * 20, limit, at)
        assert times["period"] * 20 >= 10_000 + I2C_MARGIN_NS


@pytest.mark.parametrize("crossed", [False, True])
def test_the_calls_have_the_times_of_the_header(crossed):
    """On wires that rise at once, in us: SCL low 5.5 and high 5.2 or more, START and STOP held for 5.1 or more, 6.2
    between them, and no call longer than 125."""
    wires = Wires(i2c.Target(0x08), crossed=crossed)
    run = go(wires, *([0x12, 0x10] if not crossed else [0x10, 0x12]), clocks=3 * CALL + 6000)
    begin, end = lists(run, wires)[crossed:][:2]
    mine = [[move for move in moves if begin <= move[0] < end] for moves in wires.moves]
    times = {name: clocks / 50 for name, clocks in bus_times(tuple(reversed(mine) if crossed else mine), 0, 0).items()}
    least = dict(low=5.5, high=5.2, hd_sta=5.1, su_sto=5.1, buf=6.2)
    assert all(least[name] <= times[name] < least[name] + 0.13 for name in least), times
    assert crossed or end - begin <= 2 * 125 * 50


def test_a_wire_that_is_repaired_before_the_calls():
    """Nobody pulls up either wire, the test pulse comes on both, and then the resistors are put in and the host pushes:
    the calls are right, and no wire is driven high a second time."""
    wires = Wires(i2c.Target(0x08), rc=RC, faults=(OPEN, OPEN))
    run = go(wires, clocks=4000)
    assert [run.rx[0] & 2, run.rx[2] & 1, run.rx[1], run.rx[3], len(wires.driven_high)] == [2, 1, 255, 255, 32]
    wires.faults = (FINE, FINE)
    more(run.send(0x12, 0x10), wires, 4 * CALL)
    assert run.rx[4:] == [0x10, 0, 0] and len(wires.driven_high) == 32


@pytest.mark.parametrize("crossed", [False, True])
def test_a_target_that_holds_the_clock(crossed):
    """The clock held low for 200 us after the address, in either order of the wires: the program waits and goes on."""
    wires = Wires(i2c.Target(0x08, stretch=10_000), rc=RC, crossed=crossed)
    run = go(wires, 0x10, 0x10, clocks=30_000)
    assert run.rx[4:] == ([0, 0x10, 0] if crossed else [0x10, 0, 0])
    begin, end = lists(run, wires)[crossed:][:2]
    clock, data = (wires.sda, wires.scl) if crossed else (wires.scl, wires.sda)
    assert i2c.decode(data[begin:end + 200], clock[begin:end + 200]) == [[(0x10, True)]]
