"""Check for programs/i2c_pump.s, the host-driven I2C pump. The brief is
docs/i2c-read-brief.md. These tests skip until the program exists.

The program runs in the model on an open-drain bus with a target, fed by a host
paced like the real port (one byte per 196 clocks). No run has a clock budget:
each one ends when the engine has waited on a FIFO or a pin for longer than the
host or the target can keep it waiting, so a slower program just runs longer.
The timing cases take their CLKDIV from the table below."""
from pathlib import Path

import pytest

from mockingbird import i2c, isa, model
from test_probe import I2C_LIMITS_NS, I2C_MARGIN_NS, I2C_RISE_NS, load

PROG = Path(__file__).resolve().parents[1] / "programs" / "i2c_pump.s"

pytestmark = pytest.mark.skipif(not PROG.exists(), reason="programs/i2c_pump.s is not written yet")

# Jamie: your CLKDIV for each clock and mode, from the counting table in the brief.
CLKDIV = {
    (50e6, 100_000): 40,
    (50e6, 400_000): 10,
    (60e6, 100_000): 44,
    (60e6, 400_000): 12,
}

LIMITS_NS = {                                        # the write test's minimums, and the two a read adds
    100_000: dict(I2C_LIMITS_NS[100_000], su_sta=4700, buf=4700),
    400_000: dict(I2C_LIMITS_NS[400_000], su_sta=600, buf=1300),
}

LONGEST = 16 * isa.DEPTH     # ticks: every word of a program once, each at full delay
GIVE_UP = 32 * LONGEST       # ticks with no byte moving through a FIFO before a run is called stuck

START, STOP = 9, 0


def write(byte):
    """Host commands for one byte out. The two results are the echo and the ACK bit."""
    return [8, byte, 1, 0x80]


def read(ack):
    """Host commands for one byte in. The two results are the byte and the ACK bit sent."""
    return [8, 0xFF, 1, 0x00 if ack else 0x80]


SENT = [0xC5, 0x3A]                                  # what the target sends; neither reads the same backwards
READ = [START, *write(0xA0), *write(0x10), START, *write(0xA1), *read(True), *read(False), STOP]
READ_RX = [0xA0, 0, 0x10, 0, 0xA1, 0, 0xC5, 0, 0x3A, 1]
READ_BUS = [[(0xA0, True), (0x10, True)], [(0xA1, True), (0xC5, True), (0x3A, False)]]
IDLE = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY        # waiting in PULL, nothing left to pop


class Bench:
    """The program in the model with the paced host, on a bus with this target.
    clkdiv=None keeps the program's own .cfg CLKDIV. rise is the SCL rise time
    in clocks. The other arguments go to model.Host."""

    def __init__(self, target=None, clkdiv=None, rise=0, **host):
        self.chip, self.prog = load("i2c_pump", **({} if clkdiv is None else {"CLKDIV": clkdiv}))
        self.e = self.chip.engines[0]
        self.host = model.Host(self.chip, **host)
        self.target, self.bus = target, i2c.Bus(target, rise)
        self.queued = []                             # TX FIFO level after every clock

    def go(self, *cmds):
        """Send these commands and run until nothing more can happen: the engine
        has been stalled, with no byte moving, for longer than the host takes to
        offer its next frame or the target to end a stretch."""
        e, host, chip, bus = self.e, self.host, self.chip, self.bus
        sda, scl = self.prog.pins["SDA"], self.prog.pins["SCL"]
        stretch = self.target.stretch if self.target else 0
        host.send(*cmds)
        seen, quiet, stalled = None, 0, 0
        while stalled <= 3 * host.frame + stretch + 8:
            low = chip.pins.driving_low()
            s, c = bus.clock((low >> (sda - 8)) & 1, (low >> (scl - 8)) & 1)
            chip.set_input(sda, s)
            chip.set_input(scl, c)
            host.clock()
            chip.clock()
            self.queued.append(len(e.tx))
            now = (len(e.tx), len(e.rx), len(host.tx), len(host.rx))
            quiet = quiet + 1 if now == seen else 0
            stalled = stalled + 1 if e.stalled and now == seen else 0
            seen = now
            assert quiet <= GIVE_UP * max(e.clkdiv, 1) + 9 * stretch, (
                f"the program ran {GIVE_UP} ticks without taking or returning a byte and without"
                f" stalling: host got {host.rx}, {len(host.tx)} commands not yet pushed")
        return self

    def decoded(self):
        return i2c.decode(self.bus.sda, self.bus.scl)

    def idle(self):
        """Both lines released, every command taken, the engine waiting in PULL."""
        return (self.bus.sda[-1], self.bus.scl[-1], len(self.host.tx), self.e.status()) == (1, 1, 0, IDLE)


def bus_times(sda, scl):
    """Shortest bus times in clocks, over any number of transactions. Only the
    times that occur are returned.
      low, high   SCL low; SCL high around a data bit
      period      one SCL rise to the next
      su_dat      SDA moving while SCL is low, to the SCL rise after it
      hd_sta      a START (SDA falls while SCL is high) to SCL falling
      su_sta      SCL rising to a repeated START
      su_sto      SCL rising to a STOP (SDA rises while SCL is high)
      buf         a STOP to the next START"""
    t = {}

    def note(name, clocks):
        t[name] = min(clocks, t.get(name, clocks))

    rise = fall = move = start = stop = None         # clock of the last one of each
    busy = plain = False                             # inside a transaction; no START or STOP in this SCL high
    for i in range(1, len(sda)):
        moved = sda[i] != sda[i - 1]
        if scl[i] and not scl[i - 1]:                # SCL rose
            if moved:
                move = i                             # SDA moved on the same clock: no set-up time at all
            if move is not None:
                note("su_dat", i - move)
            if fall is not None:
                note("low", i - fall)
            if rise is not None:
                note("period", i - rise)
            rise, move, start, plain = i, None, None, True
        elif scl[i - 1] and not scl[i]:              # SCL fell
            if start is not None:
                note("hd_sta", i - start)
            elif plain:
                note("high", i - rise)
            fall, start, plain = i, None, False
            if moved:
                move = i
        elif moved and not scl[i]:                   # SDA moved while SCL is low
            move = i
        elif moved and sda[i]:                       # STOP
            if rise is not None:
                note("su_sto", i - rise)
            stop, busy, plain = i, False, False
        elif moved:                                  # START
            if busy:
                note("su_sta", i - rise)
            elif stop is not None:
                note("buf", i - stop)
            start, busy, plain = i, True, False
    return t


def stuck_high(sda, scl, limit):
    """Clocks at which, inside a transaction, the bus came to rest with SCL high
    and then stayed like that for more than limit clocks."""
    out, busy, since = [], False, 0
    for i in range(1, len(sda)):
        if (sda[i], scl[i]) != (sda[i - 1], scl[i - 1]):
            if scl[i] and scl[i - 1]:
                busy = not sda[i]                    # a START opens a transaction, a STOP closes it
            since = i
        elif busy and scl[i] and i - since == limit:
            out.append(since)
    return out


def test_program_header():
    prog = load("i2c_pump")[1]
    assert (prog.pins.get("SDA"), prog.pins.get("SCL")) == (8, 9)
    assert prog.cfg.get("SHIFT") == 0 and "CLKDIV" in prog.cfg
    assert len(prog.words) <= 32


def test_read_with_a_repeated_start():
    """START, address + write, a pointer byte, repeated START, address + read, two
    bytes read with ACK then NACK, STOP. Checked at the target, at the host and
    on the bus by the decoder."""
    target = i2c.Target(0x50, read=SENT)
    b = Bench(target, pop=True).go(*READ)
    assert target.data == [0x10]                     # the pointer byte arrived
    assert b.host.rx == READ_RX                      # echo and ACK bit per byte written, byte and ACK echo per byte read
    assert b.decoded() == READ_BUS
    assert b.idle(), f"status {b.e.status():#04x}, SDA {b.bus.sda[-1]}, SCL {b.bus.scl[-1]}"
    pads = 1 << b.prog.pins["SDA"] | 1 << b.prog.pins["SCL"]
    assert not any(out & pads for out, _ in b.chip.trace)       # open drain: the pin levels stay 0


def from_table(clock_hz, rate):
    """This case's CLKDIV, or a failure that says what is missing."""
    if CLKDIV[clock_hz, rate] is None:
        pytest.fail(f"no CLKDIV yet for {rate // 1000} kHz at {clock_hz / 1e6:.0f} MHz:"
                    f" fill in the CLKDIV table at the top of tests/{Path(__file__).name}")
    return CLKDIV[clock_hz, rate]


@pytest.mark.parametrize("clock_hz,rate", list(CLKDIV))
def test_bus_timing(clock_hz, rate):
    """Every I2C minimum for the mode with 50 ns to spare, the SCL period
    included, so the bus is never as fast as the mode's rate. The read gives
    all the times but one. Bus free time needs a STOP followed at once by a
    START, so two short writes are sent back to back to a host that does not
    pop: their four results wait in the RX FIFO."""
    clkdiv = from_table(clock_hz, rate)
    b = Bench(i2c.Target(0x50, read=SENT), clkdiv, pop=True).go(*READ)
    assert b.host.rx == READ_RX and b.decoded() == READ_BUS     # the times below are those of a correct read
    t = bus_times(b.bus.sda, b.bus.scl)

    pair = Bench(i2c.Target(0x50), clkdiv).go(*2 * [START, *write(0xA0), STOP])
    assert pair.decoded() == 2 * [[(0xA0, True)]]
    sda, scl = pair.bus.sda, pair.bus.scl
    stop = next(i for i in range(1, len(sda)) if sda[i] and not sda[i - 1] and scl[i] and scl[i - 1])
    assert pair.queued[stop - 1] > 0                 # the second START was already waiting: this time is the program's
    t["buf"] = bus_times(sda, scl)["buf"]

    limits = LIMITS_NS[rate]
    assert set(t) == set(limits) | {"period"}        # every time was measured
    for name, limit in limits.items():
        ns = t[name] * 1e9 / clock_hz
        assert ns >= limit + I2C_MARGIN_NS - 1e-6, (
            f"{name} is {ns:.0f} ns ({t[name]} clocks), the minimum is {limit} ns plus {I2C_MARGIN_NS} ns of margin")
    period_ns = t["period"] * 1e9 / clock_hz
    assert period_ns >= 1e9 / rate + I2C_MARGIN_NS - 1e-6, (
        f"the SCL period is {period_ns:.0f} ns ({clock_hz / t['period']:.0f} Hz),"
        f" the minimum is {1e9 / rate:.0f} ns plus {I2C_MARGIN_NS} ns of margin")


@pytest.mark.parametrize("clock_hz,rate", list(CLKDIV))
def test_bus_timing_with_a_slow_scl_rise(clock_hz, rate):
    """A real pull-up takes time to bring SCL up. SCL high, repeated START set-up
    and STOP set-up count from the moment SCL gets there, not from the tick
    that released it. Every rise time from none to the longest the mode allows
    is tried, one clock apart, on a byte, a repeated START, a byte and a STOP:
    the same steps as in the read. The shortest that each time gets over all
    of them is still 50 ns inside its minimum."""
    clkdiv = from_table(clock_hz, rate)
    worst = {}                                       # name -> (clocks, the rise time that gave them)
    for rise in range(round(I2C_RISE_NS[rate] * clock_hz / 1e9) + 1):
        b = Bench(i2c.Target(0x50), clkdiv, rise).go(START, *write(0xA0), START, *write(0xA0), STOP)
        assert list(b.e.rx) == [0xA0, 0, 0xA0, 0], f"SCL rise of {rise} clocks"      # no pops: four results fit
        assert b.decoded() == 2 * [[(0xA0, True)]], f"SCL rise of {rise} clocks"
        for name, clocks in bus_times(b.bus.sda, b.bus.scl).items():
            worst[name] = min(worst.get(name, (clocks, rise)), (clocks, rise))
    limits = {name: limit for name, limit in LIMITS_NS[rate].items() if name != "buf"}   # one transaction: no bus free time
    assert set(worst) == set(limits) | {"period"}    # every time was measured
    for name, limit in limits.items():
        clocks, rise = worst[name]
        ns = clocks * 1e9 / clock_hz
        assert ns >= limit + I2C_MARGIN_NS - 1e-6, (
            f"{name} is {ns:.0f} ns ({clocks} clocks) when SCL takes {rise * 1e9 / clock_hz:.0f} ns to rise,"
            f" the minimum is {limit} ns plus {I2C_MARGIN_NS} ns of margin")


def test_clock_stretching():
    """The target holds SCL low after every ACK, for longer than the host and the
    program need to get to the next SCL release. A data bit, a repeated START
    and a STOP each come straight after such a stretch, and each has to wait."""
    stretch = 6 * model.Host.FRAME + LONGEST * load("i2c_pump")[1].cfg["CLKDIV"]
    target = i2c.Target(0x50, stretch=stretch, read=SENT)
    b = Bench(target, pop=True).go(*READ, START, *write(0xA0), STOP)    # this STOP follows an ACK, so a stretch
    assert target.data == [0x10]
    assert b.host.rx == READ_RX + [0xA0, 0]
    assert b.decoded() == READ_BUS + [[(0xA0, True)]]
    assert b.idle()
    assert max(n for level, n in model.runs(b.bus.scl) if level == 0) >= stretch


def test_an_address_nobody_answers():
    target = i2c.Target(0x50, read=SENT)
    b = Bench(target, pop=True).go(START, *write(0xA2), STOP)   # address 0x51
    assert b.host.rx == [0xA2, 1]                    # the echo, then ACK bit 1: not acknowledged
    assert b.decoded() == [[(0xA2, False)]]
    assert target.data == [] and b.idle()


def test_fifo_waits_leave_scl_low():
    """A slow host that does not pop at first, and a read built the way READ is
    but long enough to give six results more than the RX FIFO holds, as READ
    did when the FIFO held four. The engine runs out of commands before every
    PULL, and the first result that does not fit finds the RX FIFO full, in
    the middle of the transaction. It may wait as long as it likes, but inside
    a transaction only with SCL low, and it must not lose or invent a byte
    while it waits."""
    clkdiv = 2
    limit = LONGEST * clkdiv                         # no command keeps the bus still for longer by itself
    count = isa.FIFO_DEPTH // 2                      # bytes to read: two results each, and six for the three bytes written
    sent = [(0xC5 + 0x79 * k) & 0xFF for k in range(count)]     # all different, none reads the same backwards (to 32 bytes)
    last = count - 1                                 # every byte read is acknowledged but this one
    cmds = [START, *write(0xA0), *write(0x10), START, *write(0xA1),
            *(cmd for k in range(count) for cmd in read(k < last)), STOP]
    results = [0xA0, 0, 0x10, 0, 0xA1, 0, *(r for k, byte in enumerate(sent) for r in (byte, int(k == last)))]
    on_bus = [[(0xA0, True), (0x10, True)], [(0xA1, True), *((byte, k < last) for k, byte in enumerate(sent))]]
    assert len(results) == isa.FIFO_DEPTH + 6
    b = Bench(i2c.Target(0x50, read=sent), clkdiv, frame=3 * limit).go(*cmds)
    assert len(b.e.rx) == isa.FIFO_DEPTH and b.host.rx == []    # stopped on the full RX FIFO, mid-transaction
    assert list(b.e.rx) == results[:isa.FIFO_DEPTH] and b.bus.scl[-1] == 0
    b.host.pop = True                                # now the host starts to pop
    b.go()
    assert b.host.rx == results
    assert not b.e.status() & isa.ST_RX_OVF
    assert b.decoded() == on_bus and b.idle()
    assert max(n for level, n in model.runs(b.bus.scl) if level == 0) > limit   # it did wait, SCL low
    assert stuck_high(b.bus.sda, b.bus.scl, limit) == []


def test_start_with_both_lines_low():
    """START twice in a row. The second one begins where the first one ended,
    with SDA and SCL both low, and must still produce a START on the bus."""
    b = Bench(i2c.Target(0x50), pop=True).go(START, START, *write(0xA0), STOP)
    assert b.host.rx == [0xA0, 0]
    assert b.decoded() == [[(0xA0, True)]] and b.idle()


def test_clr_releases_the_bus():
    """CLR in the middle of a transaction, with both lines low. The program lets
    go of both and waits, and the next read works."""
    b = Bench(i2c.Target(0x50, read=SENT), pop=True).go(START)
    assert (b.bus.sda[-1], b.bus.scl[-1]) == (0, 0)
    b.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    b.go()
    assert b.idle(), f"status {b.e.status():#04x}, SDA {b.bus.sda[-1]}, SCL {b.bus.scl[-1]}"
    b.go(*READ)
    assert b.host.rx == READ_RX and b.decoded() == READ_BUS and b.idle()
