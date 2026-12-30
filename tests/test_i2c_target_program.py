"""Checks for programs/i2c_target.s, the I2C target. The program, the Controller
in mockingbird/i2c.py and these tests were written by Claude (docs/ai-use.md).

The program runs in the model on an open-drain bus. The controller on that bus
is i2c.Controller, a second device is the repo's i2c.Target at 0x50, and the
host is model.Host, paced like the real port. The bus is read back by
i2c.decode. No run has a clock budget: a run ends when the controller has
played its list and the host has popped everything.

The controller is set to the shortest times the I2C specification allows for
the mode, less the 50 ns margin of decisions 11-25-2026. Its data set-up time
is that close to its limit in test_bus_timing and in some of the random runs;
elsewhere it moves SDA 0 to 200 ns after SCL falls. So the target is shown to
work with a controller that is 50 ns inside each of its own limits. What the
target itself must keep is in LIMITS_NS below."""
import random
from pathlib import Path

import pytest

from bench import Run
from mockingbird import asm, i2c, isa, model
from test_i2c_read import bus_times
from test_probe import I2C_MARGIN_NS, I2C_RISE_NS

SOURCE = (Path(__file__).resolve().parents[1] / "programs" / "i2c_target.s").read_text()
CLOCK_NS = 20                                        # the program is timed for the 50 MHz clock
ADDR = 0x42
W, R = ADDR << 1, ADDR << 1 | 1

# The controller's side of the I2C timing table, minimum times in ns.
CONTROLLER_NS = {
    100_000: dict(low=4700, high=4000, hd_sta=4000, su_sta=4700, su_sto=4000, buf=4700),
    400_000: dict(low=1300, high=600, hd_sta=600, su_sta=600, su_sto=600, buf=1300),
}
CONTROLLER_SU_DAT_NS = {100_000: 250, 400_000: 100}         # the controller's SDA before SCL rises, a minimum
# The target's side. su_dat: SDA set before SCL rises. vd_dat: SDA valid after SCL falls, a maximum.
# fall and rise: the longest edge the mode allows on a line. The target moves SDA only after SCL has
# had the whole fall time, and when it is the one that lets SCL go, SDA has had its own edge time and
# the set-up time first (notes 2 to 4 of the table in UM10204).
LIMITS_NS = {
    100_000: dict(su_dat=250, vd_dat=3450, fall=300, rise=1000),
    400_000: dict(su_dat=100, vd_dat=900, fall=300, rise=300),
}


def timing(rate, hd_dat=0):
    """Controller times in clocks: each minimum less the margin, rounded down."""
    t = {k: int((ns - I2C_MARGIN_NS) // CLOCK_NS) for k, ns in CONTROLLER_NS[rate].items()}
    return dict(t, hd_dat=hd_dat)


def at_address(text, addr):
    """The program for another 7-bit address, as its header describes."""
    w, r = addr << 1, addr << 1 | 1
    if addr < 0x40:
        text = text.replace("MOV  X, ~ISR             ; address", "MOV  X, ISR              ; address")
    else:
        w, r = 255 - w, 255 - r
    assert "SET  Y, 123              ; address, write" in text and "SET  Y, 122              ; address, read" in text
    return (text.replace("SET  Y, 123              ; address, write", f"SET  Y, {w}")
                .replace("SET  Y, 122              ; address, read", f"SET  Y, {r}"))


class Bench:
    """The program in the model with a paced host, a controller playing ops and
    optionally a second device, all on one bus. tx is what the host pushes, from
    clock push_from on. The host pops from clock pop_from on. rise is the SCL
    rise time in clocks. clr_at issues CLR at that clock. dirty starts with
    both pads enabled at level 1, as another program might leave them.
    stop_at ends the run at that clock, finished or not."""

    def __init__(self, ops, tx=(), other=None, rise=0, rate=400_000, text=SOURCE, frame=model.Host.FRAME,
                 push_from=0, pop_from=0, clr_at=None, dirty=False, limit=3_000_000, stop_at=None, **times):
        self.prog = asm.assemble(text)
        self.chip = model.Chip()
        self.chip.load(self.prog)
        self.e = self.chip.engines[0]
        self.sda_pin, self.scl_pin = self.prog.pins["SDA"], self.prog.pins["SCL"]
        self.host = model.Host(self.chip, pop=True, frame=frame)
        self.ctl = i2c.Controller([("idle", 2 * rise + 40), *ops], **{**timing(rate), **times})    # the bus is idle first
        self.bus = i2c.Bus(other, rise)
        self.pulls = []                              # what the target pulls low, (SDA, SCL), on every clock
        self.fullest = 0                             # most bytes seen in the RX FIFO
        chip, host, ctl, e = self.chip, self.host, self.ctl, self.e
        mask = 1 << (self.sda_pin - 8) | 1 << (self.scl_pin - 8)
        if dirty:
            chip.pins.oe |= mask
            chip.pins.out |= mask << 8
        for pin in (self.sda_pin, self.scl_pin):
            chip.set_input(pin, 1)
        chip.start()
        pull, t, settled = (False, False), 0, 0
        while settled < 3 * frame and t != stop_at:
            assert t < limit, (f"no end after {limit} clocks: pc {e.pc}, ACKs {ctl.acks}, read {ctl.read},"
                               f" host got {host.rx}, {len(host.tx)} bytes not pushed")
            if t == push_from:
                host.send(*tx)
            low = chip.pins.driving_low()
            assert not chip.pins.oe & (chip.pins.out >> 8) & mask or (dirty and t < 4), f"a pad drives high at clock {t}"
            mine = bool(low >> (self.sda_pin - 8) & 1), bool(low >> (self.scl_pin - 8) & 1)
            self.pulls.append(mine)
            sda, scl = self.bus.clock(mine[0] or pull[0], mine[1] or pull[1])
            pull = ctl.step(sda, scl)
            chip.set_input(self.sda_pin, sda)
            chip.set_input(self.scl_pin, scl)
            if t == clr_at:
                chip.start()
            host.pop = t >= pop_from
            host.clock()
            chip.clock()
            self.fullest = max(self.fullest, len(e.rx))
            t += 1
            settled = settled + 1 if ctl.done and not e.rx and t > pop_from else 0
        self.clocks = t

    def decoded(self):
        return i2c.decode(self.bus.sda, self.bus.scl)

    def target_edges(self):
        """Every clock at which the target changes what it does to SDA ->
        [(clock, pulls, clocks since SCL fell, clocks until SCL rises, target let SCL go last)]."""
        scl, out = self.bus.scl, []
        for t in range(1, len(self.pulls)):
            if self.pulls[t][0] != self.pulls[t - 1][0]:
                assert not scl[t] and not scl[t - 1], f"the target moves SDA at clock {t} with SCL high"
                fall = t
                while not scl[fall - 1]:
                    fall -= 1
                rise = t
                while not scl[rise]:
                    rise += 1
                out.append((t, self.pulls[t][0], t - fall, rise - t, self.pulls[rise - 1 - self.bus.rise][1]))
        return out


def conditions(sda, scl):
    """-> [(clock, "S" or "P")]: SDA falling or rising while SCL stays high."""
    return [(t, "P" if sda[t] else "S") for t in range(1, len(sda)) if scl[t] and scl[t - 1] and sda[t] != sda[t - 1]]


def test_program_header():
    prog = asm.assemble(SOURCE)
    assert prog.pins["SCL"] == prog.pins["SDA"] + 1 == prog.cfg["JMPPIN"]     # IN PIN SDA, 2 reads both
    assert prog.cfg["START"] == prog.labels["init"] and prog.cfg["CLKDIV"] == 1 and prog.cfg["SHIFT"] == 0
    assert 32 < len(prog.words) <= isa.DEPTH                                  # it needs the second page
    assert prog.labels["done"] == 32 and prog.labels["tail"] == 63            # the two ways between the pages
    nop = asm.assemble("NOP").words[0]
    assert sum(w != nop for w in prog.words) == 63


CASES = {
    "write": (["S", W, 0x11, 0x00, 0xFF, 0xC5, "P"], [],
              [[(W, True), (0x11, True), (0x00, True), (0xFF, True), (0xC5, True)]], [W, 0x11, 0x00, 0xFF, 0xC5]),
    "read": (["S", R, "ack", "ack", "nack", "P"], [0xC5, 0x3A, 0x00],
             [[(R, True), (0xC5, True), (0x3A, True), (0x00, False)]], [R]),
    "write, repeated START, read": (["S", W, 0x10, "S", R, "ack", "nack", "P"], [0xDE, 0xAD],
                                    [[(W, True), (0x10, True)], [(R, True), (0xDE, True), (0xAD, False)]], [W, 0x10, R]),
    "read, repeated START, write": (["S", R, "nack", "S", W, 0x77, "P"], [0x81],
                                    [[(R, True), (0x81, False)], [(W, True), (0x77, True)]], [R, W, 0x77]),
    "a write with no data": (["S", W, "P", "S", W, 0x99, "P"], [], [[(W, True)], [(W, True), (0x99, True)]], [W, W, 0x99]),
    "a START with nothing after it": (["S", "P", "S", W, 0x21, "P"], [], [[(W, True), (0x21, True)]], [W, 0x21]),
    "another address, then ours": (["S", 0x66, W, R, "P", "S", W, 0x55, "P"], [],
                                   [[(0x66, False), (W, False), (R, False)], [(W, True), (0x55, True)]], [W, 0x55]),
    "two STARTs in a row": (["S", ("idle", 40), "P", "S", 0x66, "S", W, 0x31, "P"], [],
                            [[(0x66, False)], [(W, True), (0x31, True)]], [W, 0x31]),
}


@pytest.mark.parametrize("rate", [100_000, 400_000])
@pytest.mark.parametrize("name", CASES)
def test_transfers(name, rate):
    """The bytes on the bus, who acknowledged them, and what the host got."""
    ops, tx, on_bus, rx = CASES[name]
    b = Bench(ops, tx, rate=rate)
    assert b.decoded() == on_bus
    assert b.host.rx == rx and not b.e.tx and not b.e.rx_ovf
    assert b.ctl.read == [byte for tr in on_bus if tr[0][0] == R for byte, _ in tr[1:]]
    assert b.ctl.waited == 0, "the target held SCL low with both FIFOs ready"
    assert b.pulls[-1] == (False, False) and b.e.osr in (0, 0xFF)


@pytest.mark.parametrize("addr", [0x08, 0x3F, 0x40, 0x50, 0x77])
def test_other_addresses(addr):
    """The header's recipe for another address, on both sides of 0x40."""
    w, r = addr << 1, addr << 1 | 1
    b = Bench(["S", w, 0xA5, "S", r, "nack", "P", "S", W, 0x01, "P", "S", w ^ 2, "P"], [0x3C], text=at_address(SOURCE, addr))
    assert b.decoded() == [[(w, True), (0xA5, True)], [(r, True), (0x3C, False)], [(W, addr == ADDR), (0x01, addr == ADDR)],
                           [(w ^ 2, False)]]
    assert b.host.rx == [w, 0xA5, r]


def test_a_second_device_on_the_bus():
    """Traffic to the device at 0x50, with our address bytes as its data, is left
    alone: the target pulls nothing until the START of its own transfer. The
    other device's clock stretching does not confuse it."""
    other = i2c.Target(0x50, stretch=90, read=[R, W])
    b = Bench(["S", 0xA0, W, R, W, "S", 0xA1, "ack", "nack", "P", "S", W, 0x42, "P"], other=other)
    assert b.decoded() == [[(0xA0, True), (W, True), (R, True), (W, True)], [(0xA1, True), (R, True), (W, False)],
                           [(W, True), (0x42, True)]]
    assert other.data == [W, R, W] and b.host.rx == [W, 0x42]
    ours = [t for t, kind in conditions(b.bus.sda, b.bus.scl) if kind == "S"][2]
    assert not any(sda or scl for sda, scl in b.pulls[:ours])


def test_holds_scl_low_while_the_rx_fifo_is_full():
    """Forty bytes are written while the host pops nothing. The FIFO fills, the
    target holds SCL low after the next byte, and when the host starts to pop
    every byte arrives, in order, with no overflow."""
    data = [(37 * k + 11) & 0xFF for k in range(40)]
    b = Bench(["S", W, *data, "P"], pop_from=150_000)
    assert b.host.rx == [W, *data] and not b.e.rx_ovf
    assert b.fullest == isa.FIFO_DEPTH and b.ctl.waited > 50_000
    assert b.decoded() == [[(W, True)] + [(d, True) for d in data]]


def test_holds_scl_low_until_the_host_has_a_byte():
    """A read finds the TX FIFO empty. The target holds SCL low before each
    byte until the host has pushed one, and sends exactly the bytes pushed."""
    b = Bench(["S", R, "ack", "ack", "ack", "nack", "P"], [0x80, 0x7F, 0x00, 0xFF], push_from=20_000, frame=4000)
    assert b.ctl.read == [0x80, 0x7F, 0x00, 0xFF] and b.host.rx == [R] and not b.e.tx
    assert b.ctl.waited > 20_000


def test_a_read_does_not_wait_for_room_in_the_rx_fifo():
    """With the RX FIFO full a read is still acknowledged and answered: its
    address byte is dropped and RX_OVF tells the host so."""
    data = list(range(1, isa.FIFO_DEPTH))
    b = Bench(["S", W, *data, "S", R, "ack", "nack", "P"], [0xAA, 0x55], pop_from=60_000)
    assert b.ctl.read == [0xAA, 0x55] and b.ctl.waited == 0
    assert b.host.rx == [W, *data] and b.e.rx_ovf


@pytest.mark.parametrize("rate", [100_000, 400_000])
def test_bus_timing(rate):
    """The target's own times with a controller on its limits, for SCL rise times
    of none, one clock, half and all of the longest the mode allows, and for a
    controller that moves SDA with the falling edge of SCL, 200 ns after it, or
    as late as its own data set-up time allows less the 50 ns margin. Checked on every edge the target puts
    on SDA: SCL is low; SCL fell at least the longest fall time before; SDA is
    set up before SCL is let go; and when the target is the one that lets SCL
    go, SDA had its own edge time plus the set-up time first. Each with the
    50 ns margin. Three hosts: a ready one, where SDA must also be valid within
    the data valid time and the target must not slow the controller by a single
    clock; one that pushes late, so reads are held; and one that pops late, so
    a write is held with the RX FIFO full."""
    lim = LIMITS_NS[rate]
    mixed = ["S", W, 0xA5, 0x00, 0xFF, "S", R, "ack", "ack", "nack", "P", "S", R, "nack", "P"]
    tx, mixed_bus = [0x96, 0x69, 0x7F, 0x80], [[(W, True), (0xA5, True), (0x00, True), (0xFF, True)],
                                                [(R, True), (0x96, True), (0x69, True), (0x7F, False)], [(R, True), (0x80, False)]]
    long = ["S", W, *range(0x70, 0x70 + isa.FIFO_DEPTH + 2), "P"]
    push_from = {100_000: 70_000, 400_000: 16_000}[rate]        # clocks: well after the address byte of the first read
    pop_from = {100_000: 95_000, 400_000: 22_000}[rate]         # and well after the sixteenth byte of the long write
    hosts = {"ready": (mixed, mixed_bus, {}),
             "pushes late": (mixed, mixed_bus, dict(frame=5000, push_from=push_from)),
             "pops late": (long, [[(b, True) for b in long[1:-1]]], dict(pop_from=pop_from))}
    worst = dict(after_fall=10**9, valid=0, su_dat=10**9, su_pull=10**9, su_release=10**9)
    longest = round(I2C_RISE_NS[rate] / CLOCK_NS)
    last = timing(rate)["low"] - int((CONTROLLER_SU_DAT_NS[rate] - I2C_MARGIN_NS) // CLOCK_NS)
    for rise in (0, 1, longest // 2, longest):
        for hd_dat in (0, 10, last):
            for host, (ops, on_bus, how) in hosts.items():
                b = Bench(ops, tx, rate=rate, rise=rise, hd_dat=hd_dat, **how)
                assert b.decoded() == on_bus and not b.e.rx_ovf, (rise, hd_dat, host)
                held = b.ctl.waited - rise * b.ctl.released
                assert held == 0 if host == "ready" else held > 1000, (rise, hd_dat, host, held)
                for t, pulls, after_fall, before_rise, own in b.target_edges():
                    worst["after_fall"] = min(worst["after_fall"], after_fall)
                    worst["su_dat"] = min(worst["su_dat"], before_rise - rise)
                    if host == "ready":
                        worst["valid"] = max(worst["valid"], after_fall)
                    if own:
                        key = "su_pull" if pulls else "su_release"
                        worst[key] = min(worst[key], before_rise - rise)
    ns = {k: v * CLOCK_NS for k, v in worst.items()}
    assert ns["after_fall"] >= lim["fall"] + I2C_MARGIN_NS, ns
    assert ns["valid"] <= lim["vd_dat"] - I2C_MARGIN_NS, ns
    assert ns["su_dat"] >= lim["su_dat"] + I2C_MARGIN_NS, ns
    assert ns["su_pull"] >= lim["fall"] + lim["su_dat"] + I2C_MARGIN_NS, ns
    assert ns["su_release"] >= lim["rise"] + lim["su_dat"] + I2C_MARGIN_NS, ns


def scenario(rng):
    """Random transfers to the target, to a second device at 0x50 and to nobody.
    -> (ops, the bus as it must decode, what the host must get, what it pushes, the other device's bytes)."""
    ops, on_bus, rx, tx = [], [], [], []
    theirs = [rng.randrange(256) for _ in range(3)]
    for _ in range(rng.randint(2, 6)):
        kind = rng.choice(["write", "write", "read", "read", "their write", "their read", "nobody", "empty"])
        ops.append("S")
        if kind in ("write", "empty"):
            data = [rng.choice([rng.randrange(256), W, R, 0x00, 0xFF]) for _ in range(rng.randint(1, 5) if kind == "write" else 0)]
            ops += [W, *data]
            on_bus.append([(W, True)] + [(d, True) for d in data])
            rx += [W, *data]
        elif kind == "read":
            data = [rng.randrange(256) for _ in range(rng.randint(1, 4))]
            ops += [R] + ["ack"] * (len(data) - 1) + ["nack"]
            on_bus.append([(R, True)] + [(d, True) for d in data[:-1]] + [(data[-1], False)])
            rx.append(R)
            tx += data
        elif kind == "their write":
            data = [rng.choice([rng.randrange(256), W, R]) for _ in range(rng.randint(1, 4))]
            ops += [0xA0, *data]
            on_bus.append([(0xA0, True)] + [(d, True) for d in data])
        elif kind == "their read":
            data = (theirs + [0xFF] * 4)[:rng.randint(1, 4)]
            ops += [0xA1] + ["ack"] * (len(data) - 1) + ["nack"]
            on_bus.append([(0xA1, True)] + [(d, True) for d in data[:-1]] + [(data[-1], False)])
        else:
            data = [rng.choice([W, R, rng.randrange(256)]) for _ in range(rng.randint(0, 3))]
            ops += [0x66, *data]
            on_bus.append([(0x66, False)] + [(d, False) for d in data])
        if rng.random() < 0.6:
            ops.append("P")
            if rng.random() < 0.5:
                ops.append(("idle", rng.randint(1, 400)))
    if ops[-1] != "P" and not isinstance(ops[-1], tuple):
        ops.append("P")
    return ops, on_bus, rx, tx, theirs


def random_bench(seed, text=SOURCE, **more):
    rng = random.Random(seed)
    ops, on_bus, rx, tx, theirs = scenario(rng)
    rate = rng.choice([100_000, 400_000, 400_000])
    late = timing(rate)["low"] - int((CONTROLLER_SU_DAT_NS[rate] - I2C_MARGIN_NS) // CLOCK_NS)
    t = timing(rate, hd_dat=rng.choice([rng.randint(0, 10), rng.randint(0, 10), late]))
    slack = {k: v + rng.choice([0, 0, rng.randint(1, 60)]) for k, v in t.items() if k != "hd_dat"}
    other = i2c.Target(0x50, stretch=rng.choice([0, 0, 7, 90]), read=theirs)
    b = Bench(ops + more.pop("then", []), tx + more.pop("filler", []), other=other, rate=rate, text=text,
              rise=rng.randint(0, round(I2C_RISE_NS[rate] / CLOCK_NS)),
              frame=rng.choice([196, 196, 400, 2000]), push_from=rng.choice([0, 0, 3000]), **{**t, **slack}, **more)
    return b, on_bus, rx


@pytest.mark.parametrize("seed", range(40))
def test_random_traffic(seed):
    """Random transfers, bus times, rise times and host pacing. Every byte on
    the bus is the expected one, acknowledged by the right device, the host
    gets exactly the target's bytes, and the target moves SDA only while SCL
    is low."""
    b, on_bus, rx = random_bench(seed)
    assert b.decoded() == on_bus
    assert b.host.rx == rx and not b.e.tx and not b.e.rx_ovf
    b.target_edges()


@pytest.mark.parametrize("seed", range(1000, 1040))
def test_clr_in_the_middle_of_traffic(seed):
    """The host issues CLR at a random clock of random traffic. From that clock
    to the next START the target pulls nothing, whatever is on the bus, and a
    write that follows is taken as usual."""
    clr_at = random.Random(seed).randint(100, 30_000)
    b, _, _ = random_bench(seed, clr_at=clr_at, then=[("idle", 30_000), "S", W, 0x5A, 0xC3, "P"], filler=[0xEE] * 40)
    start = next(t for t, kind in conditions(b.bus.sda, b.bus.scl) if kind == "S" and t > clr_at + 3)
    for t in range(clr_at + 3, start):
        assert b.pulls[t] == (False, False), f"CLR at clock {clr_at}, the target pulls {b.pulls[t]} at clock {t}"
    assert b.host.rx[-3:] == [W, 0x5A, 0xC3] and b.ctl.acks[-3:] == [True] * 3
    assert b.decoded()[-1] == [(W, True), (0x5A, True), (0xC3, True)]


def writes(text, *transfers, pulses=0, half=65, void=False):
    """The program hears these transfers, each a START, bytes and a STOP, from
    a controller that lets SDA go in the ninth clock. Before the second START
    SCL pulses that often, and with void a START and a STOP with SCL high all
    the time come before those pulses. half: clocks SCL is low and high. The
    other six pads are driven high, as another engine may have them. -> the
    Run"""
    sda, scl = [], []

    def put(data, clock):
        sda.extend([data] * half)
        scl.extend([clock] * half)

    for k, transfer in enumerate(transfers):
        if void and k == 1:
            put(1, 1)
            put(0, 1)
            put(1, 1)
        for _ in range(pulses if k == 1 else 0):
            put(1, 0)
            put(1, 1)
        put(1, 1)
        put(0, 1)
        for bit in [bit for byte in transfer for bit in [byte >> n & 1 for n in range(7, -1, -1)] + [1]]:
            put(bit, 0)
            put(bit, 1)
        put(0, 0)
        put(0, 1)
        put(1, 1)
    r = Run(text, pop=True, idle=dict.fromkeys(range(8, 16), 1))
    r.chip.pins.oe |= 0xFC
    r.chip.pins.out |= 0xFC00
    return r.clock(levels={8: sda, 9: scl}).clock(2000)


@pytest.mark.parametrize("half", [65, 250])
@pytest.mark.parametrize("pulses", [0, 1, 2, 9])
def test_clock_pulses_between_a_stop_and_a_start(pulses, half):
    """After a STOP that ends a transfer to it, the target waits for the
    next START, whatever SCL does until then. A recorded controller gives one
    pulse there
    (tests/recordings/ad5258_read_once_bug_stop.sr), and with nine UM10204,
    3.1.16, has a controller free a bus that a device holds."""
    r = writes(SOURCE, [W, 0x11], [W, 0x22], pulses=pulses, half=half)
    assert r.rx == [W, 0x11, W, 0x22] and not r.chip.pins.oe & 3


def test_the_other_pads_are_left_alone():
    """The six pads beside SDA and SCL keep their level and direction, and a 1
    on the pad after SCL is not taken for a level of the bus."""
    r = writes(SOURCE, [W, 0x11], [W, 0x22])
    assert r.rx == [W, 0x11, W, 0x22] and r.chip.pins.oe == 0xFC and r.chip.pins.out >> 8 == 0xFC


def test_the_times_in_the_header():
    """SDA moves 360 to 480 ns after SCL falls. Where the target holds SCL low,
    it sets SDA 600 ns or more before it lets go."""
    transfers = ["S", W, 0xA5, 0x00, "S", R, "ack", "ack", "nack", "P"]
    edges = [e for frame in (model.Host.FRAME, 5000) for e in Bench(transfers, [0x96, 0x69, 0x7F], frame=frame).target_edges()]
    moved = [after * CLOCK_NS for _, _, after, _, held in edges if not held]
    ahead = [before * CLOCK_NS for _, _, _, before, held in edges if held]
    assert min(moved) >= 360 and max(moved) <= 480 and min(ahead) >= 600


def test_known_limit_address_1_answers_the_stop_of_a_write_to_it():
    """The way from a STOP to the wait for the next START leads through the
    address check, with SCL and SDA in ISR, both high: 3, which is what a
    controller sends to read from address 0x01. The target takes that way from
    a STOP that it sees in its byte loop, which is one that ends a write to
    it. So a target set to 0x01 pulls SDA low after such a write and gives its
    host a byte too many. UM10204, table 4, reserves the address, and no I2C
    device may answer it. None of the other 127 addresses does this. And after
    a transfer to another device the target at 0x01 is idle like any other:
    it sees no STOP and pulls nothing."""
    runs = {addr: writes(at_address(SOURCE, addr), [addr << 1]) for addr in range(128)}
    assert [addr for addr, r in runs.items() if r.chip.pins.oe & 3] == [0x01]
    assert [addr for addr, r in runs.items() if r.rx != [addr << 1]] == [0x01] and runs[0x01].rx == [0x02, 0x03]
    for other in ([0xA0, 0x10], [0xA1], [0x84, 0x11], [0x00]):
        r = writes(at_address(SOURCE, 0x01), other, other)
        assert r.rx == [] and not r.chip.pins.oe & 3, other


@pytest.mark.parametrize("pulses", range(12))
def test_known_limit_a_stop_right_after_a_start_is_not_seen(pulses):
    """The third limit the header states, measured. After a write to the
    target a controller sends a START and a STOP with SCL high all the time,
    which UM10204, 3.1.10, note 5, calls a void message and an illegal
    format. The target is waiting for SCL to fall and does not see the STOP.
    With no clock pulse or one before the next START, the next write is
    taken. Two to eight pulses begin an address byte: the bits of the next
    address fill it up, it is not the target's, and that write is missed
    without an ACK. Nine or more are a whole byte of ones, and the write is
    taken again. The write after it is taken in every case, and the target
    pulls nothing at the end. The program was the same here before 12-28."""
    r = writes(SOURCE, [W, 0x11], [W, 0x22], [W, 0x33], pulses=pulses, void=True)
    missed = 2 <= pulses <= 8
    assert r.rx == [W, 0x11, *([] if missed else [W, 0x22]), W, 0x33] and not r.chip.pins.oe & 3


def test_starts_on_pads_another_program_left_driven():
    """CLR runs init first: both pads end up released at level 0, even from
    enabled at level 1, and the first transfer works."""
    b = Bench(["S", W, 0x3C, "P"], dirty=True)
    assert b.decoded() == [[(W, True), (0x3C, True)]] and b.host.rx == [W, 0x3C]
    assert b.chip.pins.out >> 8 & 3 == 0


def two_engines(controller, target_text=SOURCE):
    """One chip: a controller program on engine 0 at pads 8 and 9, the target on
    engine 1 at pads 10 and 11, and outside the chip SDA joined to SDA and SCL
    to SCL. -> (chip, a function that runs n clocks, the bus so far)."""
    text = target_text.replace(".pin SDA 8", ".pin SDA 10").replace(".pin SCL 9", ".pin SCL 11").replace(".cfg JMPPIN 9", ".cfg JMPPIN 11")
    target = asm.assemble(text)
    assert target.pins == {"SDA": 10, "SCL": 11}
    chip = model.Chip(2)
    chip.load(controller, 0)
    chip.load(target, 1)
    for pin in (8, 9, 10, 11):
        chip.set_input(pin, 1)
    chip.start(1)
    chip.start(0)
    bus = ([], [])

    def clock(hosts):
        low = chip.pins.driving_low()
        assert not chip.pins.oe & (chip.pins.out >> 8) & 15
        sda, scl = int(not low & 0b0101), int(not low & 0b1010)
        bus[0].append(sda)
        bus[1].append(scl)
        for pin in (8, 10):
            chip.set_input(pin, sda)
        for pin in (9, 11):
            chip.set_input(pin, scl)
        for h in hosts:
            h.clock()
        chip.clock()

    return chip, clock, bus


@pytest.mark.parametrize("clkdiv", [50, 10])
def test_the_chip_talks_to_itself(clkdiv):
    """programs/i2c_master.s on engine 0 writes to the target on engine 1, at 83
    kHz and at 417 kHz. A frame to another address is not acknowledged. The
    target's host pops nothing at first: the target holds SCL low, the
    controller program waits in its WAIT for SCL, and every byte still arrives."""
    master = asm.assemble((Path(__file__).resolve().parents[1] / "programs" / "i2c_master.s").read_text())
    master.cfg["CLKDIV"] = clkdiv
    chip, clock, bus = two_engines(master)
    to_master, from_master = model.Host(chip, 0, pop=True), model.Host(chip, 1, pop=True)
    frames = [[W, 0x01, 0x02, 0x03], [0xA0], [W, *range(0x30, 0x30 + 40)]]
    for f in frames:
        to_master.send(len(f) - 1, *f)
    quiet, t = 0, 0
    while quiet < 4000:
        from_master.pop = t > 3000 * clkdiv             # nothing is popped until well after the RX FIFO is full
        clock([to_master, from_master])
        t += 1
        idle = not to_master.tx and not chip.engines[0].tx and not chip.engines[1].rx and bus[0][-1] and bus[1][-1]
        quiet = quiet + 1 if idle and chip.engines[0].stalled else 0
        assert t < 2_000_000
    assert from_master.rx == frames[0] + frames[2] and to_master.rx == [0xFF]      # one NACK marker, for 0xA0
    assert i2c.decode(*bus) == [[(b, True) for b in frames[0]], [(0xA0, False)], [(b, True) for b in frames[2]]]
    assert max(n for level, n in model.runs(bus[1]) if not level) > 500 * clkdiv   # SCL was held low
    assert not chip.engines[1].rx_ovf


def test_the_chip_reads_from_itself():
    """programs/i2c_pump.s on engine 0 reads two bytes from the target on engine
    1 after a pointer write and a repeated START: the transfer of
    docs/i2c-read-brief.md with the chip at both ends."""
    pump = asm.assemble((Path(__file__).resolve().parents[1] / "programs" / "i2c_pump.s").read_text())
    pump.cfg["CLKDIV"] = 10
    chip, clock, bus = two_engines(pump)
    to_pump, to_target = model.Host(chip, 0, pop=True), model.Host(chip, 1, pop=True)
    start, stop = 9, 0
    cmds = [start, 8, W, 1, 0x80, 8, 0x10, 1, 0x80, start, 8, R, 1, 0x80, 8, 0xFF, 1, 0x00, 8, 0xFF, 1, 0x80, stop]
    to_pump.send(*cmds)
    to_target.send(0xC5, 0x3A)
    quiet, t = 0, 0
    while quiet < 4000:
        clock([to_pump, to_target])
        t += 1
        idle = not to_pump.tx and not chip.engines[0].tx and not chip.engines[0].rx and not chip.engines[1].rx
        quiet = quiet + 1 if idle and chip.engines[0].stalled and bus[0][-1] and bus[1][-1] else 0
        assert t < 2_000_000
    assert i2c.decode(*bus) == [[(W, True), (0x10, True)], [(R, True), (0xC5, True), (0x3A, False)]]
    assert to_pump.rx == [W, 0, 0x10, 0, R, 0, 0xC5, 0, 0x3A, 1]                  # each byte and its ACK bit
    assert to_target.rx == [W, 0x10, R] and not chip.engines[1].tx


def test_known_limit_a_stop_inside_a_byte_is_not_seen():
    """The first limit the header states, measured. A controller breaks a write off
    three bits into a data byte with a STOP, then starts a new write. The
    target, still counting bits, takes the STOP and the first bits of the new
    address byte for the rest of the old byte, does not answer its address, and
    acknowledges its made-up bytes in the middle of the controller's data:
    each 0xFF arrives on the bus as 0xF7. A CLR while the bus is idle puts it
    right, and the same write is then taken."""
    ops = ["S", W, "110", "P", ("idle", 3000), "S", W, 0xFF, 0xFF, "P"]
    lost = Bench(ops)
    stop = next(t for t, kind in conditions(lost.bus.sda, lost.bus.scl) if kind == "P")
    assert i2c.decode(lost.bus.sda[stop:], lost.bus.scl[stop:]) == [[(W, False), (0xF7, False), (0xF7, False)]]
    assert lost.host.rx[:1] == [W] and lost.host.rx[1:] and lost.host.rx[1:] != [W, 0xFF, 0xFF]
    cleared = Bench(ops, clr_at=stop + 1500)
    assert i2c.decode(cleared.bus.sda[stop:], cleared.bus.scl[stop:]) == [[(W, True), (0xFF, True), (0xFF, True)]]
    assert cleared.host.rx == [W, W, 0xFF, 0xFF]                 # the first address byte, popped before the CLR


def test_known_limit_a_start_or_stop_inside_an_address_is_not_seen():
    """The first limit again, in an address byte. A controller breaks one off
    with a STOP, or with nothing but the next START, and sends two writes to
    the target. The bits before and after the break count as one byte. Where
    that is not the target's address, the target misses the first write and
    takes the second. Where it is the address for a write, the target takes
    wrong bytes. Where it is the one for a read, the target holds SCL low, as
    a read does while the host has no byte to send, and a CLR puts it right."""
    stop, two = ["P", ("idle", 300)], ["S", W, 0x11, "P", "S", W, 0x22, "P"]
    for bits in ("1", "101", "0110011"):
        for how in (stop, []):
            assert Bench(["S", bits, *how, *two]).host.rx == [W, 0x22], (bits, how)
    rx = Bench(["S", "1000", *stop, *two]).host.rx                 # 1000, a 0 from the STOP, 100: 0x84
    assert rx[0] == W and 0x11 not in rx and 0x22 not in rx
    held = Bench(["S", "100001", *stop, *two], stop_at=30_000)     # 100001, a 0 from the STOP, 1: 0x85
    assert held.host.rx == [R] and not held.ctl.done and held.bus.scl[-20_000:] == [0] * 20_000
    assert Bench(["S", "100001", *stop, *two], clr_at=20_000).host.rx == [R, W, 0x22]


def test_known_limit_a_read_ends_only_with_a_nack():
    """The second limit the header states, measured. A controller addresses the
    target for a read and sends a STOP straight away, with no byte read and so
    no NACK. The target, still in its read, takes the STOP's clock and the next
    transfer, a write to the device at 0x50, for the bits of the bytes it is
    sending. Queued 0xFF bytes leave SDA alone, so that write goes through, but
    once they are used up the target waits for the host with SCL held low, and
    the whole bus stops. A CLR lets SCL go: the write to 0x50 ends, and a write
    to the target after it is taken as usual."""
    ops = ["S", R, "P", ("idle", 500), "S", 0xA0, 0x10, "P"]
    stuck = Bench(ops, [0xFF, 0xFF], other=i2c.Target(0x50), stop_at=30_000)
    assert not stuck.ctl.done and stuck.ctl.acks == [True, True]       # its own address, then 0x50's
    assert stuck.bus.scl[-20_000:] == [0] * 20_000 and stuck.pulls[-1] == (False, True)
    assert stuck.e.stalled and stuck.e.pc == stuck.prog.labels["rbyte"] + 3 and not stuck.e.tx   # in the PULL
    other = i2c.Target(0x50)
    cleared = Bench(ops + ["S", W, 0x5A, "P"], [0xFF, 0xFF], other=other, clr_at=20_000)
    assert cleared.decoded() == [[(R, True)], [(0xA0, True), (0x10, True)], [(W, True), (0x5A, True)]]
    assert other.data == [0x10] and cleared.host.rx == [R, W, 0x5A]
