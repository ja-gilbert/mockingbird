"""Checks for programs/mdio_controller.s, the MDIO controller. The program,
mockingbird/mdio.py and these tests were written by Claude (docs/ai-use.md).

The program runs in the model with a host paced like the real port, on a bus
with mdio.Phy. No run has a clock budget: a run ends when every frame is sent,
every byte popped and the engine waits for the next frame.

Timing limits are those of clause 22 as commonly quoted (the standard itself
was not read for this): MDC period at least 400 ns, high and low at least
160 ns; MDIO from the controller set up 10 ns before MDC rises and held 10 ns
after; MDIO from the PHY valid 0 to 300 ns after MDC rises. Every time keeps
the 50 ns margin of decisions 11-25-2026. A second source confirmed all of
these but the 160 ns. The PHY is Claude's own mdio.Phy."""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, mdio, model
from test_probe import I2C_MARGIN_NS as MARGIN_NS

SOURCE = (Path(__file__).resolve().parents[1] / "programs" / "mdio_controller.s").read_text()
CLOCK_NS = 20
LIMITS_NS = dict(period=400, high=160, low=160, su=10, hd=10, phy_out=300)
IDLE = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY


class Bench:
    """The program in the model, a paced host and a bus with this PHY (or none)."""

    def __init__(self, frames, phy=None, frame=model.Host.FRAME, push_from=0, pop_from=0, dirty=False, text=SOURCE,
                 limit=2_000_000, **cfg):
        self.prog = asm.assemble(text)
        self.chip = model.Chip()
        self.chip.load(self.prog, **cfg)
        self.e = self.chip.engines[0]
        mdc, pin = self.prog.pins["MDC"], self.prog.pins["MDIO"]
        self.chip.set_input(pin, 1)
        if dirty:                                    # as another program might leave them: MDC high, MDIO driven high
            self.chip.pins.out |= 1 << mdc | 1 << pin
            self.chip.pins.oe |= 1 << (pin - 8)
        self.chip.start()
        self.host = model.Host(self.chip, pop=True, frame=frame)
        self.bus, self.phy = mdio.Bus(phy), phy
        self.driven = []                             # the controller drives MDIO on this clock
        chip, host, e = self.chip, self.host, self.e
        quiet, t = 0, 0
        while quiet < 3 * frame:
            assert t < limit, f"no end after {limit} clocks: pc {e.pc}, host got {host.rx}"
            if t == push_from:
                host.send(*[b for f in frames for b in f])
            drives = bool(chip.pins.oe >> (pin - 8) & 1)
            self.driven.append(drives)
            level = self.bus.clock(chip.pins.out >> mdc & 1, chip.pins.out >> pin & 1 if drives else None)
            chip.set_input(pin, level)
            host.pop = t >= pop_from
            host.clock()
            chip.clock()
            self.fullest = max(getattr(self, "fullest", 0), len(e.rx))
            t += 1
            quiet = quiet + 1 if t > max(push_from, pop_from) and not host.tx and e.status() == IDLE else 0
        self.clocks = t

    def words(self):
        """The 16-bit values read, from the popped bytes."""
        rx = self.host.rx
        return [rx[k] << 8 | rx[k + 1] for k in range(0, len(rx), 2)]


def test_program_header():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) <= 32 and prog.cfg == {"SHIFT": 0, "CLKDIV": 6}
    assert prog.pins == {"MDC": 2, "MDIO": 8}


def test_reads_and_writes():
    """Reads of two registers, a write, the same register read back, and a read
    from an address nobody answers, which gives 0xFFFF."""
    phy = mdio.Phy(1, {2: 0x0141, 3: 0x0E40})
    b = Bench([mdio.read_frame(1, 2), mdio.read_frame(1, 3), mdio.write_frame(1, 0, 0x1340),
               mdio.read_frame(1, 0), mdio.read_frame(7, 2)], phy)
    assert b.words() == [0x0141, 0x0E40, 0x1340, 0xFFFF]
    assert phy.writes == [(0, 0x1340)] and phy.reads == [2, 3, 0]


def test_frames_for_another_phy_are_left_alone():
    phy = mdio.Phy(5, {4: 0xBEEF})
    b = Bench([mdio.write_frame(4, 4, 0x1111), mdio.read_frame(4, 4), mdio.read_frame(5, 4)], phy)
    assert b.words() == [0xFFFF, 0xBEEF] and phy.writes == [] and phy.reads == [4]


def test_every_bit_pattern_survives():
    """Values with every bit alone set and alone clear, written and read back."""
    values = [1 << k for k in range(16)] + [0xFFFF ^ 1 << k for k in range(16)] + [0x0000, 0xFFFF, 0xA5C3]
    phy = mdio.Phy(0x1F)
    frames = [f for k, v in enumerate(values) for f in (mdio.write_frame(0x1F, k % 32, v), mdio.read_frame(0x1F, k % 32))]
    assert Bench(frames, phy).words() == values


def edges(levels):
    return [t for t in range(1, len(levels)) if levels[t] != levels[t - 1]]


@pytest.mark.parametrize("delay_ns", [0, 100, 200, 300, 300 + MARGIN_NS])
def test_bus_timing(delay_ns):
    """MDC high, low and period; MDIO set-up and hold where the controller
    drives it; and reads from a PHY whose output comes any time up to 300 ns
    after MDC rises, and 50 ns later than that. mdio.Bus fails the run if the
    controller and the PHY ever drive MDIO in the same clock, so the turnaround
    and the hand-back after a read are checked too."""
    delay = round(delay_ns / CLOCK_NS)
    values = [0xA5C3, 0x5A3C, 0x0001, 0x8000]
    phy = mdio.Phy(3, delay=delay)
    frames = [f for k, v in enumerate(values) for f in (mdio.write_frame(3, k, v), mdio.read_frame(3, k))]
    b = Bench(frames, phy)
    assert b.words() == values
    mdc, line = b.bus.mdc, b.bus.mdio
    rises = [t for t in edges(mdc) if mdc[t]]
    falls = [t for t in edges(mdc) if not mdc[t]]
    high = min(f - r for r, f in zip(rises, [f for f in falls if f > rises[0]]))
    low = min(r - f for f, r in zip(falls, [r for r in rises if r > falls[0]]))
    period = min(b2 - b1 for b1, b2 in zip(rises, rises[1:]))
    assert period * CLOCK_NS >= LIMITS_NS["period"] + MARGIN_NS, period
    assert high * CLOCK_NS >= LIMITS_NS["high"] + MARGIN_NS, high
    assert low * CLOCK_NS >= LIMITS_NS["low"] + MARGIN_NS, low
    moves = [t for t in edges(line) if b.driven[t]]  # edges the controller made
    for r in rises:
        if b.driven[r]:
            before, after = [t for t in moves if t <= r], [t for t in moves if t > r]
            if before:
                assert (r - before[-1]) * CLOCK_NS >= LIMITS_NS["su"] + MARGIN_NS, r
            if after:
                assert (after[0] - r) * CLOCK_NS >= LIMITS_NS["hd"] + MARGIN_NS, r


def test_a_slow_host():
    """The host offers a byte only every 4000 clocks, so the TX FIFO runs dry
    in the middle of frames. MDC stops low while the program waits, which a
    clause 22 PHY allows, and every value still comes back."""
    phy = mdio.Phy(2, {1: 0x796D})
    b = Bench([mdio.write_frame(2, 9, 0x0C01), mdio.read_frame(2, 9), mdio.read_frame(2, 1)], phy, frame=4000)
    assert b.words() == [0x0C01, 0x796D]


def test_starts_from_any_pin_state():
    """CLR runs init first: MDC low and MDIO let go, even when another program
    left MDC high and MDIO driven high, and nothing moves until a frame comes.
    The first frame then works."""
    b = Bench([], None, push_from=10**9 // 10**4, dirty=True, limit=200_000)
    assert b.chip.pins.out >> 2 & 1 == 0 and not b.chip.pins.oe & 1
    assert not any(b.driven[3 * 6:]) and set(b.bus.mdc[3 * 6:]) == {0}     # from the end of init, two ticks of 6 clocks
    phy = mdio.Phy(4, {6: 0x0F0F})
    assert Bench([mdio.read_frame(4, 6)], phy, dirty=True).words() == [0x0F0F]


def test_mdc_is_low_between_frames():
    """After a write as after a read: MDC rises once for every bit of the
    frame and then stays low until the next one. A write has 64 bits. A read
    has 66: 48 driven, two of turnaround and 16 read."""
    for frame, bits in ((mdio.write_frame(3, 1, 0xA5C3), 64), (mdio.read_frame(3, 1), 66)):
        b = Bench([frame], mdio.Phy(3))
        mdc = [0, *b.bus.mdc]
        rises = [t for t in edges(mdc) if mdc[t]]
        last = max(t for t, level in enumerate(mdc) if level)
        assert len(rises) == bits and len(mdc) - last > 2 * model.Host.FRAME


def test_waits_while_the_rx_fifo_is_full():
    """Ten reads, twenty bytes, while the host pops nothing until well after
    the RX FIFO is full. The program waits with MDC still, a clause 22 PHY does
    not mind, and every value arrives with no overflow."""
    values = [0x1000 + 0x111 * k for k in range(10)]
    phy = mdio.Phy(6, dict(enumerate(values)))
    b = Bench([mdio.read_frame(6, k) for k in range(10)], phy, pop_from=150_000)
    assert b.words() == values and not b.e.rx_ovf and b.fullest == isa.FIFO_DEPTH


@pytest.mark.parametrize("seed", range(20))
def test_random_traffic(seed):
    """Random reads and writes to two PHYs and to nobody, random PHY delays up
    to 300 ns and random host pacing. Every read gives what was last written,
    or the register's first value, or 0xFFFF where nobody answers."""
    rng = random.Random(seed)
    addr = rng.randrange(32)
    regs = {r: rng.randrange(1 << 16) for r in range(32)}
    phy = mdio.Phy(addr, dict(regs), delay=rng.randint(0, 15))
    frames, want = [], []
    for _ in range(rng.randint(3, 12)):
        reg, who = rng.randrange(32), rng.choice([addr, addr, addr, (addr + 1) % 32])
        if rng.random() < 0.5:
            value = rng.randrange(1 << 16)
            frames.append(mdio.write_frame(who, reg, value))
            if who == addr:
                regs[reg] = value
        else:
            frames.append(mdio.read_frame(who, reg))
            want.append(regs[reg] if who == addr else 0xFFFF)
    b = Bench(frames, phy, frame=rng.choice([196, 196, 1000, 3000]))
    assert b.words() == want


def test_two_controllers_at_once():
    """Two engines of one chip, each with its own MDC and MDIO, each to its own
    PHY: the program runs on both without the other noticing."""
    text = [SOURCE, SOURCE.replace(".pin MDC  2", ".pin MDC  3").replace(".pin MDIO 8", ".pin MDIO 9")]
    progs = [asm.assemble(t) for t in text]
    chip = model.Chip(2)
    phys, buses, hosts = [mdio.Phy(1, {0: 0x1111}), mdio.Phy(1, {0: 0x2222})], [], []
    for eng, prog in enumerate(progs):
        chip.load(prog, eng)
        chip.set_input(prog.pins["MDIO"], 1)
        chip.start(eng)
        buses.append(mdio.Bus(phys[eng]))
        hosts.append(model.Host(chip, eng, pop=True))
        hosts[eng].send(*mdio.write_frame(1, 5, 0xAB00 + eng), *mdio.read_frame(1, 5), *mdio.read_frame(1, 0))
    for _ in range(60_000):
        for eng, prog in enumerate(progs):
            pin = prog.pins["MDIO"]
            drive = chip.pins.out >> pin & 1 if chip.pins.oe >> (pin - 8) & 1 else None
            chip.set_input(pin, buses[eng].clock(chip.pins.out >> prog.pins["MDC"] & 1, drive))
            hosts[eng].clock()
        chip.clock()
    assert [h.rx for h in hosts] == [[0xAB, 0x00, 0x11, 0x11], [0xAB, 0x01, 0x22, 0x22]]
