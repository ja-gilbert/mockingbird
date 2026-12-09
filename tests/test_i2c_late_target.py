"""Both I2C programs against a target that answers late, in the model with the
host limited to the real port's byte rate. The target of every other I2C test
puts each level on SDA one clock after it saw SCL fall, so a program finds the
right level whenever it looks, also before it has let SCL go. The target here
takes its time: i2c.Target with a delay puts every ACK, every data bit and
every release on SDA 1 + delay clocks after the SCL fall. In some of the
tests SCL is also slow to rise, which on this bus is the same as a device
that holds SCL low on every bit.

The contract is three rules of the I2C specification (UM10204 rev. 7) and one
of the project's:
  - section 3.1.3: SDA is stable while SCL is high and changes only while SCL
    is low. So a target may put its level on SDA at any time while SCL is low,
    and a controller may look at SDA only while SCL is high;
  - table 11, tVD;DAT and tVD;ACK: a device that does not hold SCL low has its
    level on SDA at most 3.45 us (100 kHz) or 0.9 us (400 kHz) after SCL
    falls, a data bit and an ACK alike;
  - section 3.1.9 and note 3 of table 11: a device may hold SCL low, after a
    byte or on every bit, and then its level only has to be on SDA by the data
    set-up time before it lets SCL go;
  - docs/decisions.md, 11-25-2026: 50 ns inside every window.

Three kinds of test, for programs/i2c_pump.s and for programs/i2c_master.s:
  - the longest data valid time, at the dividers the programs ship with. The
    delay is the specification's time plus the 50 ns, rounded up to whole
    clocks, and the level is on SDA one clock after that. The same run
    requires the data set-up time, with the 50 ns, on every SDA edge of the
    bus, the target's included: the late target is a legal device on a legal
    bus;
  - any time before SCL is high. At CLKDIV 4, with an SCL rise time of 0 and
    of 32 clocks, every delay from 0 up to the one that puts the level on SDA
    one clock before SCL is high;
  - the end of a long SCL low. At CLKDIV 4, with SCL 512 clocks slow to rise,
    that last delay alone.
The first is the specification's own number. It catches a look at SDA up to 4
ticks after the tick that pulls SCL low, at 400 kHz for the pump 5. The second
catches a look that comes before the program has seen SCL high: a look k
ticks after the tick that pulls SCL low goes wrong from a delay of
k CLKDIV - 3 clocks on, and the slow rise keeps SCL low long enough for that
delay to be reached by a look that comes after the program let SCL go. A rise
of 32 clocks does that for a look up to 8 ticks after the tick that lets SCL
go. The third does it for a look up to 128 ticks after.

A look that comes too late, after the program has pulled SCL low again, is
wrong only for the first delays of a sweep and right for every later one: a
late target hides a late look. The prompt target of the other tests and this
one each catch what the other misses.

Where the numbers come from. The two data valid times and the set-up times
are the specification's. The SCL low times are counted in the listings: from
the SETP that pulls SCL low to the SETP that lets it go is 7 ticks in the
pump's bit loop and 6 in the write program, for a data bit and for the ACK
bit. The read and what it returns are the table in docs/i2c-read-brief.md, by
way of tests/test_i2c_read.py. The write frame is a table below. Nothing is
taken from what a program did.

Not covered: every edge is ideal and only comes late. SDA has no rise time of
its own. One delay holds for every edge of a run. A delay as long as the SCL
low time is the device's fault (see i2c.Target) and no test goes there. A
program that looks at SDA without waiting for SCL, more than 128 ticks after
it let SCL go, passes. A program with another SCL low time needs the table
changed.

Run alone:   python -m pytest tests/test_i2c_late_target.py -q
"""
import pytest

from mockingbird import i2c, model
from test_i2c_read import CLKDIV, READ, READ_BUS, READ_RX, SENT, Bench, bus_times, from_table
from test_probe import I2C_DIVIDERS, I2C_LIMITS_NS, I2C_MARGIN_NS, load

VALID_NS = {100_000: 3450, 400_000: 900}        # tVD;DAT and tVD;ACK, the longest: UM10204 rev. 7, table 11

# One frame for the write program: address 0x50 and two data bytes. 0x35 ends in 1 and the other two
# in 0. A look at the ACK bit that still finds the program's own last data bit on SDA takes a byte
# that ends in 0 for acknowledged, whatever the target does, and only the byte that ends in 1 shows it.
FRAME = [0xA0, 0x35, 0xCA]
FRAME_BUS = [[(0xA0, True), (0x35, True), (0xCA, True)]]

LOW_TICKS = {"pump": 7, "write": 6}             # shortest SCL low, from the listings (see above)
# CLKDIV for the sweeps. Not 2: an input is seen two clocks late, and at CLKDIV 2 that is a whole
# tick. A look one tick after the program let go of SDA then still finds its own last data bit
# there, and after a byte that ends in 0 it reads an ACK at every delay.
SWEEP_DIV = 4
# SCL rise times for the sweeps, in clocks. 32 clocks are 8 ticks. That outlasts the time from the
# tick that lets SCL go to the look at SDA, 6 ticks in the pump and 4 in the write program, so a
# program that looks without waiting for SCL would still find SCL low, and SDA not yet answered.
RISES = (0, 32)
# One more rise time, for a single run per program: 128 ticks. It has to stay under the three host
# frames, 588 clocks, after which Bench.go takes a stalled engine for finished.
HOLD = 512


def clocks(ns, clock_hz):
    """This many ns in whole clocks, rounded up."""
    return -(-ns * int(clock_hz) // 10**9)


class WriteBench(Bench):
    """Bench with programs/i2c_master.s in place of the pump. The host pops,
    so a NACK marker would show in what it got."""

    def __init__(self, target, clkdiv, rise=0):
        self.chip, self.prog = load("i2c_master", CLKDIV=clkdiv)
        self.e = self.chip.engines[0]
        self.host = model.Host(self.chip, pop=True)
        self.target, self.bus = target, i2c.Bus(target, rise)
        self.queued = []


def read(clkdiv, delay, rise=0):
    """The read of the brief by the pump, from a target that answers delay clocks late."""
    return Bench(i2c.Target(0x50, read=SENT, delay=delay), clkdiv, rise, pop=True).go(*READ)


def write(clkdiv, delay, rise=0):
    """FRAME by the write program, to a target that answers delay clocks late.
    The bench runs with nothing to send first: a Bus with a rise time starts
    with SCL low, and this program's START does not wait for SCL."""
    return WriteBench(i2c.Target(0x50, delay=delay), clkdiv, rise).go().go(len(FRAME) - 1, *FRAME)


def settled(transfer, what, *args):
    """The bench after this transfer. Bench.go gives up on a program that never
    comes to rest, as the write program does when it halts behind a NACK. That
    failure gets the case in its message as well."""
    try:
        return transfer(*args)
    except AssertionError as gave_up:
        raise AssertionError(f"{what}: {gave_up}") from None


def on_the_bus(b):
    try:
        return b.decoded()
    except ValueError as error:                 # a broken transfer is a failed comparison, with the case in its message
        return f"not decodable: {error}"


def check_read(b, what):
    assert b.host.rx == READ_RX, f"{what}: the host popped {b.host.rx}"
    assert on_the_bus(b) == READ_BUS, f"{what}: on the bus {on_the_bus(b)}"
    assert b.target.data == [0x10], f"{what}: the target got {b.target.data}"       # the pointer byte
    assert b.idle(), f"{what}: status {b.e.status():#04x}, SDA {b.bus.sda[-1]}, SCL {b.bus.scl[-1]} at the end"


def check_write(b, what):
    assert b.host.rx == [], f"{what}: the host popped {b.host.rx}"                  # no NACK marker
    assert on_the_bus(b) == FRAME_BUS, f"{what}: on the bus {on_the_bus(b)}"
    assert b.target.data == FRAME[1:], f"{what}: the target got {b.target.data}"
    assert b.idle(), f"{what}: status {b.e.status():#04x}, SDA {b.bus.sda[-1]}, SCL {b.bus.scl[-1]} at the end"


def check_set_up(b, clock_hz, rate, what):
    """Every SDA edge that comes while SCL is low, the target's included, is
    the mode's data set-up time and 50 ns before the SCL rise after it."""
    clks = bus_times(b.bus.sda, b.bus.scl)["su_dat"]
    ns, limit = clks * 1e9 / clock_hz, I2C_LIMITS_NS[rate]["su_dat"]
    assert ns >= limit + I2C_MARGIN_NS - 1e-6, (
        f"{what}: data set-up is {ns:.0f} ns ({clks} clocks), the minimum is {limit} ns plus {I2C_MARGIN_NS} ns of margin")


# ---- the longest data valid time, at the dividers the programs ship with

@pytest.mark.parametrize("clock_hz,rate", list(CLKDIV))
def test_pump_reads_a_target_at_the_longest_data_valid_time(clock_hz, rate):
    """175 clocks at 100 kHz and 48 at 400 kHz with a 50 MHz clock, 210 and 57
    with 60 MHz."""
    delay = clocks(VALID_NS[rate] + I2C_MARGIN_NS, clock_hz)
    what = f"{rate // 1000} kHz at {clock_hz / 1e6:.0f} MHz, the target {delay} clocks late"
    b = settled(read, what, from_table(clock_hz, rate), delay)
    check_read(b, what)
    check_set_up(b, clock_hz, rate, what)


@pytest.mark.parametrize("clock_hz,rate,clkdiv", I2C_DIVIDERS)
def test_write_program_takes_the_acks_of_a_target_at_the_longest_data_valid_time(clock_hz, rate, clkdiv):
    delay = clocks(VALID_NS[rate] + I2C_MARGIN_NS, clock_hz)
    what = f"{rate // 1000} kHz at {clock_hz / 1e6:.0f} MHz, the target {delay} clocks late"
    b = settled(write, what, clkdiv, delay)
    check_write(b, what)
    check_set_up(b, clock_hz, rate, what)


# ---- any time before SCL is high

def scl_low(name, rise):
    """The shortest SCL low in clocks at SWEEP_DIV: the listing's count and the rise time."""
    return LOW_TICKS[name] * SWEEP_DIV + rise


def check_low(b, name, rise):
    """The bus shows exactly that SCL low."""
    shortest = bus_times(b.bus.sda, b.bus.scl).get("low")       # between a fall and a rise: not the bus's first clocks
    assert shortest == scl_low(name, rise), (
        f"SCL rise of {rise} clocks: the shortest SCL low is {shortest} clocks,"
        f" and {LOW_TICKS[name]} ticks at CLKDIV {SWEEP_DIV} with that rise are {scl_low(name, rise)}")


def sweep(name, transfer, check, rise):
    """Every delay from none to the one that puts the level on SDA one clock
    before SCL is high. The bus has to show the table's SCL low before the
    sweep starts."""
    what = f"SCL rise of {rise} clocks, the target 0 clocks late"
    b = settled(transfer, what, SWEEP_DIV, 0, rise)
    check(b, what)
    check_low(b, name, rise)
    for delay in range(1, scl_low(name, rise) - 1):             # the last one is two clocks short of the SCL low
        what = f"SCL rise of {rise} clocks, the target {delay} clocks late"
        check(settled(transfer, what, SWEEP_DIV, delay, rise), what)


def long_low(name, transfer, check):
    """SCL takes HOLD clocks to rise on every bit, and the level is on SDA one
    clock before SCL is high."""
    delay = scl_low(name, HOLD) - 2
    what = f"SCL rise of {HOLD} clocks, the target {delay} clocks late"
    b = settled(transfer, what, SWEEP_DIV, delay, HOLD)
    check(b, what)
    check_low(b, name, HOLD)


@pytest.mark.parametrize("rise", RISES)
def test_pump_reads_a_target_that_answers_at_any_time_before_scl_is_high(rise):
    sweep("pump", read, check_read, rise)


@pytest.mark.parametrize("rise", RISES)
def test_write_program_takes_the_acks_of_a_target_that_answers_at_any_time_before_scl_is_high(rise):
    sweep("write", write, check_write, rise)


# ---- the end of a long SCL low

def test_pump_reads_a_target_that_answers_at_the_end_of_a_long_scl_low():
    long_low("pump", read, check_read)


def test_write_program_takes_the_acks_of_a_target_that_answers_at_the_end_of_a_long_scl_low():
    long_low("write", write, check_write)
