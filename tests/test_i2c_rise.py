"""The bus timing of the two I2C controller programs when the lines rise slowly.
Written by Claude; see docs/ai-use.md.

NXP's UM10204 (Rev. 7.0, Table 11) measures every time between the 0.3 VDD and
0.7 VDD points of the edges: "All values referred to VIH(min) (0.7VDD) and
VIL(max) (0.3VDD) levels". The programs count from the tick on which the chip
first reads a line high, and nobody knows at which level the real pad's input
switches. So every claim below is held with the inputs switching at 0.3, at 0.5
and at 0.7 VDD.

The line model. A released line rises as 1 - exp(-t / RC) and falls at once.
Its rise time, 0.3 to 0.7 VDD, is RC x ln(7 / 3). The chip's outputs move on a
clock edge and its inputs are read on the next one, so a line let go on one edge
reads high from the first later edge at which it is above the switching level.
The target reads the lines at the same level. A time that needs a line high
counts from its 0.7 VDD point, and a time that needs it still low ends at its
0.3 VDD point. Both points are computed from the clock of the release and fall
between clocks. SDA is either ideal or as slow as SCL.

This is the model at 50 MHz with ideal falls. No RTL runs here and no real bus
was measured. Each figure in the two tables comes from a run of this file and
not from the specification, which is why each is pinned from both sides: the
claim holds up to the figure, and 20 ns further something is short."""
import functools
import math

import pytest

from mockingbird import i2c, model
from test_i2c_read import LIMITS_NS, START, STOP, read, write
from test_probe import I2C_MARGIN_NS, I2C_RISE_NS, load

CLOCK_NS = 20                                        # the model's clock is 50 MHz
STEP_NS = 20                                         # the rise times tried are this far apart
LEVELS = (0.3, 0.5, 0.7)                             # of VDD: where the inputs may switch
TO_30, TO_70 = math.log(1 / 0.7), math.log(1 / 0.3)  # from the release to 0.3 and to 0.7 VDD, in units of RC
STANDARD, FAST = 100_000, 400_000
MODE = {STANDARD: "standard mode", FAST: "fast mode"}
NAMES = dict(low="SCL low", high="SCL high", hd_sta="START hold", su_sta="repeated START set-up",
             su_sto="STOP set-up", su_dat="data set-up", buf="bus free time", period="the SCL period")

CLAIMS = [
    # Program, CLKDIV, mode, the longest rise time in ns up to which every time of
    # the mode is 50 ns inside its limit at all three levels, and the times that
    # are short 20 ns further. "shipped" is the program's own .cfg CLKDIV, read
    # from the file. 1000 and 300 ns are the longest rise times the modes allow.
    ("i2c_master", "shipped", STANDARD, 1000, ()),
    ("i2c_master", 42, STANDARD, 680, ("high", "su_sto")),
    ("i2c_master", 12, FAST, 300, ()),
    ("i2c_pump", "shipped", STANDARD, 1000, ()),
    ("i2c_pump", 36, STANDARD, 680, ("high", "su_sto")),
    ("i2c_pump", 10, FAST, 300, ()),
]

PUMP_START = [
    # CLKDIV, mode, and the longest rise time in ns of both lines up to which data
    # set-up is 50 ns inside its limit at a START made while the chip itself holds
    # SDA low. The program lets SDA go one tick before SCL there.
    ("shipped", STANDARD, 500),
    (10, FAST, 40),
]

SENT = 0xC5                                          # the byte the target sends
PLAYS = {
    # Program: the host's bytes, the transfers they make, the results the program
    # pushes, and the times the program never makes. Each starts with an address
    # alone, so that the START of the second transfer is in the FIFO before the
    # first STOP: that START comes as early as the program can make it, which is
    # the bus free time. Then two bytes written, or an address, a repeated START,
    # an address, one byte read, NACK and STOP.
    "i2c_master": ((0, 0xA0, 2, 0xA0, 0x12, 0x34),
                   [[(0xA0, True)], [(0xA0, True), (0x12, True), (0x34, True)]], [], {"su_sta"}),
    "i2c_pump": ((START, *write(0xA0), STOP, START, *write(0xA0), START, *write(0xA1), *read(False), STOP),
                 [[(0xA0, True)], [(0xA0, True)], [(0xA1, True), (SENT, False)]],
                 [0xA0, 0, 0xA0, 0, 0xA1, 0, SENT, 1], set()),
}
AGAIN = (START, START, *write(0xA0), STOP)           # the pump: the second START finds SDA held low by the chip


def divider(name, clkdiv):
    return load(name)[0].engines[0].clkdiv if clkdiv == "shipped" else clkdiv


def rc_clocks(rise_ns):
    return rise_ns / CLOCK_NS / (TO_70 - TO_30)


def reads_high_after(rise_ns, level):
    """Clocks, as i2c.Bus counts a rise, before an input that switches at this
    level reads high a line with this rise time: the first clock edge at or
    after the line's crossing of the level, less the one edge that an ideal
    line takes as well."""
    return max(0, math.ceil(rc_clocks(rise_ns) * math.log(1 / (1 - level))) - 1)


@functools.lru_cache(maxsize=None)
def played(name, clkdiv, cmds, rise_sda, rise_scl):
    """The program with these host bytes on a bus whose lines read high that
    many clocks late -> (Bus.moves, the transfers decoded, the results left in
    the RX FIFO). The host pops nothing, so that every frame it sends is a
    push: the results of a run here fit in the FIFO. The run ends as Bench.go
    of test_i2c_read ends one. Many rise times and levels read high on the same
    clock, so the runs are kept."""
    chip, prog = load(name, CLKDIV=clkdiv)
    e, host = chip.engines[0], model.Host(chip)
    bus = i2c.Bus(i2c.Target(0x50, read=[SENT]), rise_scl, rise_sda)
    sda, scl = prog.pins["SDA"], prog.pins["SCL"]
    host.send(*cmds)
    seen, still = None, 0
    while still <= 3 * host.frame + 8:
        if len(bus.sda) > 1000 * clkdiv + 30_000:
            return bus.moves, f"no end after {len(bus.sda)} clocks", list(e.rx)
        low = chip.pins.driving_low()
        s, c = bus.clock((low >> (sda - 8)) & 1, (low >> (scl - 8)) & 1)
        chip.set_input(sda, s)
        chip.set_input(scl, c)
        host.clock()
        chip.clock()
        now = (len(e.tx), len(e.rx), len(host.tx), len(host.rx))
        still = still + 1 if e.stalled and now == seen else 0
        seen = now
    try:
        decoded = i2c.decode(bus.sda, bus.scl)
    except ValueError as err:
        decoded = str(err)
    return bus.moves, decoded, list(e.rx)


def bus_times(moves, rc_sda, rc_scl):
    """The shortest of each bus time in clocks, from the clocks at which the
    lines were pulled low and let go. rc is a line's RC in clocks."""
    sda, scl = moves
    t = {name: [] for name in NAMES}
    falls = [c for c, pulled in scl if pulled]
    t["period"] = [b - a for a, b in zip(falls, falls[1:])]
    for (c, pulled), (then, _) in zip(scl, scl[1:]):
        if pulled:
            t["low"].append(then + rc_scl * TO_30 - c)
        else:
            t["high"].append(then - (c + rc_scl * TO_70))
    last = None                                      # the START or STOP before: (clock, it was a START)
    for c, pulled in sda:
        before, after = [m for m in scl if m[0] <= c], [m for m in scl if m[0] > c]
        if before and before[-1][1]:                 # SCL is held low: data moves, and SCL is let go next
            if after:
                t["su_dat"].append(after[0][0] + rc_scl * TO_30 - (c if pulled else c + rc_sda * TO_70))
        elif pulled:                                 # SDA falls with SCL up: a START
            if after:
                t["hd_sta"].append(after[0][0] - c)
            if last and last[1]:                     # a repeated one
                t["su_sta"].append(c - (before[-1][0] + rc_scl * TO_70))
            elif last:
                t["buf"].append(c - (last[0] + rc_sda * TO_70))
            last = (c, True)
        else:                                        # SDA is let go with SCL up: a STOP
            t["su_sto"].append(c + rc_sda * TO_30 - (before[-1][0] + rc_scl * TO_70))
            last = (c, False)
    return {name: min(v) for name, v in t.items() if v}


def short(name, clkdiv, rate, rise_ns, levels=LEVELS):
    """Everything that is not 50 ns inside its limit at this rise time, as
    (time, its ns, the ns of its limit, level, SDA is slow too). When the bytes
    come out wrong the time is "bytes" and the two numbers are what the bus
    carried and the results the program pushed."""
    cmds, transfers, rx, never = PLAYS[name]
    limits = dict(LIMITS_NS[rate], period=1e9 / rate)
    out = []
    for level in levels:
        late = reads_high_after(rise_ns, level)
        for slow_sda in (False, True) if rise_ns else (False,):
            moves, decoded, got = played(name, clkdiv, cmds, late * slow_sda, late)
            if (decoded, got) != (transfers, rx):
                out.append(("bytes", decoded, got, level, slow_sda))
                continue
            times = bus_times(moves, rc_clocks(rise_ns) * slow_sda, rc_clocks(rise_ns))
            if set(limits) - set(times) != never:
                raise AssertionError(f"{name}.s: measured {sorted(times)}, and every time of {sorted(limits)}"
                                     f" but {sorted(never)} should be there")
            out += [(what, ns * CLOCK_NS, limits[what], level, slow_sda) for what, ns in times.items()
                    if ns * CLOCK_NS < limits[what] + I2C_MARGIN_NS - 1e-6]
    return out


def longest_rise(name, clkdiv, rate, levels=LEVELS):
    """The longest rise time in ns up to which, in steps of 20 ns from none,
    nothing is short at these levels. -20 when something is short with ideal
    edges."""
    rise = 0
    while rise <= I2C_RISE_NS[rate] and not short(name, clkdiv, rate, rise, levels):
        rise += STEP_NS
    return rise - STEP_NS


def smallest_clkdiv(name, rate):
    """The smallest CLKDIV whose claim reaches the longest rise time of the mode."""
    return next(d for d in range(1, 1 << 16) if longest_rise(name, d, rate) == I2C_RISE_NS[rate])


def say(name, clkdiv, rate, rise_ns, bad):
    what, ns, limit, level, slow_sda = bad[0]
    where = (f"{name}.s at CLKDIV {clkdiv}, {MODE[rate]}, SCL rise time {rise_ns} ns,"
             f" SDA {'as slow' if slow_sda else 'ideal'}, inputs switching at {level} VDD")
    more = f" ({len(bad) - 1} more short at this rise time.)" if len(bad) > 1 else ""
    if what == "bytes":
        return f"{where}: the bus carried {ns} and the program pushed {limit}.{more}"
    return f"{where}: {NAMES[what]} is {ns:.0f} ns and has to be {limit:.0f} + {I2C_MARGIN_NS} ns.{more}"


@pytest.mark.parametrize("name,clkdiv,rate,longest,then_short", CLAIMS)
def test_every_time_holds_up_to_the_claimed_rise_time(name, clkdiv, rate, longest, then_short):
    clkdiv = divider(name, clkdiv)
    for rise in range(0, longest + 1, STEP_NS):
        bad = short(name, clkdiv, rate, rise)
        if bad:
            raise AssertionError(say(name, clkdiv, rate, rise, bad))
    print(f"{name}.s at CLKDIV {clkdiv}, {MODE[rate]}: every time is {I2C_MARGIN_NS} ns inside its limit at every"
          f" rise time from 0 to {longest} ns, with the inputs switching at {LEVELS} VDD")


@pytest.mark.parametrize("name,clkdiv,rate,longest,then_short", [c for c in CLAIMS if c[3] < I2C_RISE_NS[c[2]]])
def test_the_claim_ends_at_its_rise_time(name, clkdiv, rate, longest, then_short):
    clkdiv = divider(name, clkdiv)
    bad = short(name, clkdiv, rate, longest + STEP_NS)
    found = tuple(sorted({b[0] for b in bad}))
    if found != then_short:
        raise AssertionError(f"{name}.s at CLKDIV {clkdiv}, {MODE[rate]}: at a rise time of {longest + STEP_NS} ns the"
                             f" table says {then_short} are short, and the run gives {found}."
                             + (f" The first: {say(name, clkdiv, rate, longest + STEP_NS, bad)}" if bad else ""))
    print(say(name, clkdiv, rate, longest + STEP_NS, bad))


@pytest.mark.parametrize("clkdiv,rate,longest", PUMP_START)
def test_pump_start_lets_sda_go_one_tick_before_scl(clkdiv, rate, longest):
    """A START that finds SDA held low by the chip itself, here a START straight
    after a START: SDA is let go one tick before SCL, so with both lines equally
    slow SDA has that tick less the rise time to be high before SCL leaves low.
    A measured limit of the program, not a claim that it meets the mode."""
    clkdiv = divider("i2c_pump", clkdiv)
    need = LIMITS_NS[rate]["su_dat"] + I2C_MARGIN_NS
    for rise in range(0, longest + 2 * STEP_NS, STEP_NS):
        for level in LEVELS:
            late = reads_high_after(rise, level)
            (sda, scl), decoded, got = played("i2c_pump", clkdiv, AGAIN, late, late)
            where = f"i2c_pump.s at CLKDIV {clkdiv}, both lines with a rise time of {rise} ns, inputs switching at {level} VDD"
            if (sda[1][1], scl[1][1], scl[1][0] - sda[1][0]) != (False, False, clkdiv):
                raise AssertionError(f"{where}: before the second START SDA moved at {sda[1]} and SCL at {scl[1]}"
                                     f" (clock, pulled low), and the program lets SDA go one tick before SCL")
            ns = bus_times((sda, scl), rc_clocks(rise), rc_clocks(rise))["su_dat"] * CLOCK_NS
            if rise <= longest and (decoded, got, ns >= need - 1e-6) != ([[(0xA0, True)]], [0xA0, 0], True):
                raise AssertionError(f"{where}: data set-up is {ns:.0f} ns and has to be {need} ns up to a rise time of"
                                     f" {longest} ns; the bus carried {decoded} and the program pushed {got}")
            if rise > longest and ns >= need - 1e-6:
                raise AssertionError(f"{where}: data set-up is {ns:.0f} ns, and the table says it is under {need} ns"
                                     f" from {longest + STEP_NS} ns up")
    print(f"i2c_pump.s at CLKDIV {clkdiv}, {MODE[rate]}: SDA is let go {clkdiv * CLOCK_NS} ns before SCL at a START"
          f" after its own low SDA; data set-up is {need} ns or more up to a rise time of {longest} ns")
