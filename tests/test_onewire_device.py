"""mockingbird/onewire.py checked on waveforms built by hand, with no model and
no program: the numbers, the wire, the device, the decoder and the measuring
function. Written by Claude (docs/ai-use.md).

The master here is a few lines that pull the wire for chosen numbers of
clocks. What a device has to do beside it is written out in this file from
the data-sheet numbers: a presence pulse so long after the wire is high, a 0
held so long from the falling edge. The Device has to put exactly that on the
wire, clock for clock, and the decoder has to read that waveform, so neither
is checked against the other. Then each wrong thing they have to catch: a
reset pulse of 470 us, a low of 300 us, a low of 30 us while the device
listens, a slot inside tRSTH, a recovery of 0.5 us, an overdrive reset pulse
of 90 us, a pad that drives high."""
from functools import lru_cache
from itertools import product

import pytest

from mockingbird import onewire as ow
from mockingbird.onewire import OVERDRIVE, SPEEDS, STANDARD, Bits, Byte, Device, Error, Overdrive, Reset, Wire, us

ROM = ow.rom_code(0x23, 0x0000A1B2C3D4)          # the device of the brief's session
MEMORY = bytes(0x10 + a for a in range(32))
CORNERS = ["".join(c) for c in product("el", repeat=4)]

# A master inside every window of the brief, in clocks. gap is what it waits before a reset pulse.
MASTER = {
    STANDARD: dict(reset_low=us(500), presence=us(69), settled=us(400), reset_high=us(500), one_low=us(6),
                   sample_early=us(6), zero_low=us(65), slot=us(75), gap=us(8)),
    OVERDRIVE: dict(reset_low=us(60), presence=us(8), settled=us(40), reset_high=us(50), one_low=us(1.2),
                    sample_early=us(0.7), zero_low=us(7.5), slot=us(10), gap=us(6)),
}


class Master:
    """A master with chosen times on a Wire, clock by clock. .falls has the clock of every falling
    edge it made and .taken the clock of every look, as measure() wants them."""

    def __init__(self, wire, speed=STANDARD, **times):
        self.wire, self.speed, self.t = wire, speed, {**MASTER[speed], **times}
        self.falls, self.taken = [], []

    def run(self, clocks, pull=False):
        for _ in range(clocks):
            self.wire.clock(0, pull)

    def look(self):
        self.taken.append(len(self.wire.level) - 1)
        return self.wire.level[-1]

    def pulse(self, low, high=0):
        self.falls.append(len(self.wire.level))
        self.run(low, True)
        self.run(high)

    def reset(self):
        """-> the byte of the brief: the first look in bit 6, the second in bit 7."""
        t = self.t
        self.run(t["gap"])
        self.pulse(t["reset_low"], t["presence"])
        first = self.look()
        self.run(t["settled"] - t["presence"])
        second = self.look()
        self.run(t["reset_high"] - t["settled"])
        return first << 6 | second << 7

    def slot(self, bit=1):
        """-> the level it saw."""
        t = self.t
        low, look = t["one_low"] if bit else t["zero_low"], t["one_low"] + t["sample_early"]
        self.falls.append(len(self.wire.level))
        for k in range(t["slot"]):
            self.wire.clock(0, k < low)
            if k == look - 1:
                level = self.look()
        return level

    def write(self, byte, n=8):
        return sum(self.slot(byte >> k & 1) << k for k in range(n))

    def read(self, n=8):
        return self.write(0xFF, n)

    def to(self, speed):
        self.speed, self.t = speed, MASTER[speed]


def on_wire(*devices, speed=STANDARD, rise=0, **times):
    wire = Wire(*devices, rise=rise)
    return Master(wire, speed, **times), wire


def device(which="mmmm", **more):
    return Device(ROM, MEMORY, **ow.corner(which), **more)


def errors(items):
    return [i for i in items if isinstance(i, Error)]


def whats(dev):
    return [what for what, _ in dev.errors]


# ---- the numbers

def test_the_tables_are_the_briefs():
    """The brief's timing table, typed in again here in us, and the device's four windows."""
    brief = {
        "reset_low": ((480, 640), (48, 80)), "presence": ((63, 75), (6.5, 10)), "settled": ((306, None), (31, None)),
        "reset_high": ((480, None), (48, None)), "one_low": ((5, 12), (1, 1.5)), "sample_early": ((3, None), (0.5, None)),
        "sample_late": ((None, 15), (None, 2)), "zero_low": ((60, 120), (6, 15.5)), "slot": ((68, None), (8.5, None)),
        "recovery": ((8, None), (2.5, None)), "before_reset": ((8, None), (5.5, None)),
    }
    for i, speed in enumerate(SPEEDS):
        assert list(ow.TIMES[speed]) == list(brief)
        for name, limits in brief.items():
            assert ow.TIMES[speed][name][:2] == tuple(None if v is None else int(v * 50) for v in limits[i]), (speed, name)
    assert ow.WINDOWS[STANDARD] == dict(sample=(750, 3000), hold=(750, 3000), presence=(750, 3000), length=(3000, 12000))
    assert ow.WINDOWS[OVERDRIVE] == dict(sample=(100, 300), hold=(100, 300), presence=(100, 300), length=(400, 1200))
    assert ow.RISE == {STANDARD: 150, OVERDRIVE: 25} and us(1) == 50 and ow.MARGIN_NS == 50
    assert ow.spare("reset_low", STANDARD, 24003, 24003) == 60 and ow.spare("reset_low", STANDARD, 24002, 31998) == 40
    assert ow.spare("sample_late", OVERDRIVE, 90, 97) == 60 and ow.spare("slot", OVERDRIVE, 420, 900) == -100


def test_crc8_and_rom_code():
    """Maxim's application note 27 has 02 1C B8 01 00 00 00 give A2. The brief's ROM code ends in 17."""
    assert ow.crc8(bytes.fromhex("021CB801000000")) == 0xA2
    assert ow.crc8(bytes.fromhex("021CB801000000A2")) == 0                # a code with its own CRC gives 0
    assert ROM == bytes.fromhex("23D4C3B2A1000017") and ow.crc8(ROM) == 0


def test_corner_gives_the_ends_of_the_windows():
    assert ow.corner("elml") == dict(sample=(750, 100), hold=(3000, 300), presence=(1875, 200), length=(12000, 1200))
    with pytest.raises(AssertionError):
        Device(ROM, hold=(749, 100))
    assert Device(ROM, hold=(749, 100), outside=True).times[STANDARD]["hold"] == 749


# ---- the wire

def test_wire_is_low_while_anybody_pulls_and_for_the_rise_after():
    wire = Wire(rise=3)
    got = [wire.clock(0, pull) for pull in [0, 1, 1, 0, 0, 0, 0, 0]]
    assert got == wire.level == [1, 0, 0, 0, 0, 0, 1, 1] and wire.chip == [False, True, True] + [False] * 5
    wire = Wire()
    assert [wire.clock(0, pull) for pull in [1, 0, 1, 0]] == [0, 1, 0, 1] and wire.driven_high == []
    assert wire.clock(1, 0) == 1 and wire.driven_high == []              # a level of 1 that is not driven: nothing


def test_wire_stuck_low_and_a_pad_that_drives_high():
    wire = Wire()
    wire.stuck = True
    assert [wire.clock(0, 0) for _ in range(3)] == [0, 0, 0]
    wire.stuck = False
    assert [wire.clock(0, 0), wire.clock(1, 1), wire.clock(1, 1), wire.clock(0, 1)] == [1, 1, 1, 0]
    assert wire.driven_high == [4, 5] and wire.chip[-3:] == [False, False, True]


def test_wire_records_which_devices_pull():
    """Two devices whose presence pulses start 15 and 60 us after the wire is high."""
    a, b = device("eeee"), device("llll")
    m, wire = on_wire(a, b)
    assert m.reset() == ow.PRESENT
    high = m.falls[0] + us(500)
    assert ow.spans([p & 1 for p in wire.pulls]) == [(high + us(15), high + us(75))]
    assert ow.spans([p >> 1 for p in wire.pulls]) == [(high + us(60), high + us(300))]
    assert wire.pulls[high + us(60) - 1] == 1 and wire.pulls[high + us(60)] == 3 and wire.pulls[high + us(75)] == 2
    assert ow.spans(wire.level, 0)[1] == (high + us(15), high + us(300))             # one low on the wire


# ---- the table's waveform: a reset pulse, Read ROM and the first two bytes of the code

@lru_cache(maxsize=None)
def read_rom(speed, which, rise):
    """-> the master after the run, the wire, the device, and beside them what the data sheet has a
    device at this corner do against this master: (who pulls, the wire's level), per clock."""
    dev = device(which, speed=speed)
    m, wire = on_wire(dev, speed=speed, rise=rise)
    got = [m.reset(), m.write(ow.READ_ROM), m.read(), m.read()]
    times = {name: pair[SPEEDS.index(speed)] for name, pair in ow.corner(which).items()}
    pulls = [False] * len(wire.level)
    start = m.falls[0] + m.t["reset_low"] + rise + times["presence"]     # the wire is high rise clocks after the master lets go
    pulls[start:start + times["length"]] = [True] * times["length"]
    for k in range(16):
        if not ROM[k // 8] >> k % 8 & 1:
            fall = m.falls[9 + k]
            pulls[fall + 1:fall + times["hold"]] = [True] * (times["hold"] - 1)
    level, up = [], rise + 1
    for chip, theirs in zip(wire.chip, pulls):
        up = 0 if chip or theirs else up + 1
        level.append(int(up > rise))
    return m, wire, dev, got, pulls, level


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("slow", [False, True], ids=["at once", "slow rise"])
def test_device_puts_the_table_on_the_wire_at_every_corner(speed, slow):
    for which in CORNERS:
        m, wire, dev, got, pulls, level = read_rom(speed, which, ow.RISE[speed] if slow else 0)
        assert [bool(p) for p in wire.pulls] == pulls, which
        assert wire.level == level, which
        assert got == [ow.PRESENT, ow.READ_ROM, *ROM[:2]], which
        assert dev.errors == [] and dev.seen() == [("reset", speed), ("rom", 0x33), ("sent", 0x23), ("sent", 0xD4)], which


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("slow", [False, True], ids=["at once", "slow rise"])
def test_decoder_reads_the_table_at_every_corner(speed, slow):
    for which in CORNERS:
        m, wire, dev, got, pulls, level = read_rom(speed, which, ow.RISE[speed] if slow else 0)
        seen = ow.decode(level, speed)
        assert seen == [Reset(speed, True), Byte(0x33), Byte(0x23), Byte(0xD4)], (which, ow.show(seen))
        assert seen[0].clock == m.falls[0] and seen[0].low == m.t["reset_low"] + (ow.RISE[speed] if slow else 0)
        assert seen[1].clock == m.falls[1] and seen[2].clock == m.falls[9]
        assert seen[1].lows[:2] == (m.t["one_low"] + (ow.RISE[speed] if slow else 0),) * 2      # 0x33 begins with two ones


def test_device_takes_the_level_at_its_sampling_point():
    """The wire is high again exactly at the sampling point, clock f + n: a 1. One clock later: a 0.
    At the early end that low is longer than tW1L, at the late end it is as long as the shortest 0."""
    for which, edge, wrong in (("emmm", us(15), 1), ("lmmm", us(60), 0)):
        for low, bit in ((edge, 1), (edge + 1, 0)):
            dev = device(which)
            m, wire = on_wire(dev, one_low=low, zero_low=low, slot=us(75) + low)
            m.reset()
            m.slot(0)
            assert dev.seen()[-1] == ("rom bits", (bit,)), (which, low)
            assert len(dev.errors) == (wrong if not bit else 0)


def test_device_holds_a_0_for_its_hold_time():
    """A master that looks n clocks after the falling edge still reads the 0, one clock later it does not."""
    for which, hold in (("memm", us(15)), ("mlmm", us(60))):
        for late, level in ((hold, 0), (hold + 1, 1)):
            dev = device(which)
            m, wire = on_wire(dev, sample_early=late - us(6))
            m.reset()
            m.write(ow.READ_ROM)
            m.read(2)                                                    # 0x23: two ones first
            assert m.slot() == level and dev.errors == []


def test_nobody_on_the_wire_and_a_wire_stuck_low():
    m, wire = on_wire()
    assert [m.reset(), m.write(0xA5)] == [ow.NOBODY, 0xA5]
    assert ow.decode(wire.level) == [Reset(STANDARD, False), Byte(0xA5)]
    m, wire = on_wire()
    wire.stuck = True
    assert [m.reset(), m.write(0xA5)] == [ow.STUCK, 0x00]
    assert ow.decode(wire.level) == [Error("the list ends with the wire low")]


# ---- ROM commands, the memory, the speed

def test_the_session_of_the_brief():
    """The brief's table at the master, in the device's log and at the decoder. The last six slots are the bits of 0x17."""
    dev = device()
    m, wire = on_wire(dev, rise=us(3))
    got = [m.reset(), m.write(0x33), *(m.read() for _ in range(8)), m.reset(), m.write(0xCC), m.write(0xF0), m.write(0x05),
           m.write(0x00), m.read(), m.read(), m.read(3), m.read(3)]
    assert got == [0x80, 0x33, 0x23, 0xD4, 0xC3, 0xB2, 0xA1, 0x00, 0x00, 0x17, 0x80, 0xCC, 0xF0, 0x05, 0x00, 0x15, 0x16, 7, 2]
    log = ([("reset", STANDARD), ("rom", 0x33)] + [("sent", b) for b in ROM] + [("reset", STANDARD), ("rom", 0xCC),
           ("taken", 0xF0), ("taken", 0x05), ("taken", 0x00), ("sent", 0x15), ("sent", 0x16), ("sent bits", (1, 1, 1, 0, 1, 0))])
    assert dev.seen() == log and dev.errors == []
    assert [(low, speed) for _, low, speed in dev.resets] == [(us(503), STANDARD)] * 2       # the pulse and the rise
    assert ow.decode(wire.level) == ([Reset(STANDARD, True), Byte(0x33)] + [Byte(b) for b in ROM] + [
        Reset(STANDARD, True), Byte(0xCC), Byte(0xF0), Byte(0x05), Byte(0x00), Byte(0x15), Byte(0x16), Bits((1, 1, 1, 0, 1, 0))])
    assert ow.slot_bits(ow.decode(wire.level))[-6:] == [1, 1, 1, 0, 1, 0]


def test_memory_sends_ones_after_its_end():
    dev = device()
    m, wire = on_wire(dev)
    m.reset()
    assert [m.write(b) for b in (0xCC, 0xF0, 0x1E, 0x00)] and [m.read() for _ in range(4)] == [0x2E, 0x2F, 0xFF, 0xFF]


def test_match_rom_selects_one_device():
    other = Device(ow.rom_code(0x23, 0x0000A1B2C3D5), bytes([0x77] * 8))
    mine = device()
    m, wire = on_wire(mine, other)
    m.reset()
    for byte in (ow.MATCH_ROM, *ROM, ow.READ_MEMORY, 0x02, 0x00):
        m.write(byte)
    assert [m.read(), m.read()] == [0x12, 0x13]
    assert ("selected", True) in mine.log and other.seen()[-1] == ("selected", False)
    assert mine.errors == [] and other.errors == [] and not any(p & 2 for p in wire.pulls[m.falls[1]:])


def search(m):
    """Every ROM code on the wire, by the search of Maxim's application note 187: two slots read a
    bit and its complement, a third writes the bit the master goes on with."""
    found, fork, rom = [], -1, [0] * 64
    while True:
        assert m.reset() == ow.PRESENT
        m.write(ow.SEARCH_ROM)
        last, fork = fork, -1
        for k in range(64):
            pair = m.read(2)
            assert pair != 3, "nobody answers in the search"
            if pair in (1, 2):
                rom[k] = pair & 1                                        # they all have this bit
            else:
                rom[k] = rom[k] if k < last else int(k == last)          # they differ: 0 first, 1 the next time round
                if not rom[k]:
                    fork = k
            m.slot(rom[k])
        found.append(bytes(sum(rom[8 * i + k] << k for k in range(8)) for i in range(8)))
        if fork < 0:
            return found


@pytest.mark.parametrize("speed", SPEEDS)
def test_search_finds_three_devices(speed):
    """Two serial numbers differ in one bit, bit 40 of the code. The third is another family."""
    roms = [ROM, ow.rom_code(0x23, 0x0001A1B2C3D4), ow.rom_code(0x28, 0x00000054A3F1)]
    devs = [Device(rom, speed=speed, **ow.corner(which)) for rom, which in zip(roms, ("elel", "lele", "mmmm"))]
    m, wire = on_wire(*devs, speed=speed, rise=ow.RISE[speed])
    found = search(m)
    assert sorted(found) == sorted(roms) and all(ow.crc8(rom) == 0 for rom in found)
    for dev in devs:
        assert dev.errors == [] and dev.log.count(("rom", ow.SEARCH_ROM)) == 3
        assert [what for what in dev.log if what[0] == "selected"].count(("selected", True)) == 1
    assert errors(ow.decode(wire.level, speed)) == []


def test_overdrive_and_back():
    """0x3C at standard speed switches the device at once. A reset pulse of 60 us leaves it in
    overdrive, one of 500 us brings it back. The decoder follows on its own."""
    dev = device()
    m, wire = on_wire(dev)
    got = [m.reset(), m.write(ow.OD_SKIP_ROM)]
    assert dev.speed == OVERDRIVE
    m.to(OVERDRIVE)
    got += [m.reset(), m.write(ow.READ_ROM), m.read(), m.reset(), m.write(ow.SKIP_ROM)]
    assert dev.speed == OVERDRIVE
    m.to(STANDARD)
    got += [m.reset(), m.write(ow.READ_ROM), m.read()]
    assert got == [0x80, 0x3C, 0x80, 0x33, 0x23, 0x80, 0xCC, 0x80, 0x33, 0x23] and dev.speed == STANDARD and dev.errors == []
    assert [speed for _, _, speed in dev.resets] == [STANDARD, OVERDRIVE, OVERDRIVE, STANDARD]
    assert ow.decode(wire.level) == [
        Reset(STANDARD, True), Byte(0x3C), Overdrive(), Reset(OVERDRIVE, True), Byte(0x33), Byte(0x23),
        Reset(OVERDRIVE, True), Byte(0xCC), Reset(STANDARD, True), Byte(0x33), Byte(0x23)]


def test_overdrive_match_rom_and_a_part_without_overdrive():
    """0x69 is followed by the ROM code at overdrive speed. The part that knows standard speed only
    takes neither command, says nothing in overdrive, and answers the next standard reset pulse."""
    fast, plain = device(), Device(ow.rom_code(0x28, 0x00000054A3F1), overdrive=False)
    m, wire = on_wire(fast, plain)
    m.reset()
    m.write(ow.OD_MATCH_ROM)
    m.to(OVERDRIVE)
    for byte in (*ROM, ow.READ_MEMORY, 0x00, 0x00):
        m.write(byte)
    assert m.read() == 0x10 and ("selected", True) in fast.log and fast.speed == OVERDRIVE
    start = len(wire.level)
    assert m.reset() == ow.PRESENT and plain.speed == STANDARD and not any(p & 2 for p in wire.pulls[start:])
    m.to(STANDARD)
    start = len(wire.level)
    assert m.reset() == ow.PRESENT and any(p & 2 for p in wire.pulls[start:]) and fast.speed == STANDARD
    assert plain.log == [("reset", STANDARD), ("rom", 0x69), ("reset", STANDARD)] and fast.errors == plain.errors == []


# ---- the wrong things

def test_a_reset_pulse_of_470_us_is_no_reset():
    dev = device()
    m, wire = on_wire(dev, reset_low=us(470))
    assert m.reset() == ow.NOBODY and dev.log == [] and dev.resets == [] and len(dev.errors) == 1
    assert "neither a slot nor a reset pulse" in ow.decode(wire.level)[0].what
    dev = device()
    m, wire = on_wire(dev)
    m.reset()
    m.pulse(us(470), us(500))                                            # and once the device is listening
    assert whats(dev) == ["a low of 470 us at standard speed: neither a slot nor a reset pulse"]
    assert dev.errors[0][1] == m.falls[1] + us(470)
    m.write(ow.READ_ROM)
    assert m.read() == 0xFF and m.reset() == ow.PRESENT                  # nothing until the next reset pulse


def test_a_low_of_300_us():
    dev = device()
    m, wire = on_wire(dev)
    m.reset()
    m.write(0x33, 3)
    m.pulse(us(300), us(100))
    m.write(0x33)
    assert whats(dev) == ["a low of 300 us at standard speed: neither a slot nor a reset pulse"]
    seen = ow.decode(wire.level)
    assert seen[:3] == [Reset(STANDARD, True), Bits((1, 1, 0)), Error("a low of 300 us at standard speed: neither a slot nor a reset pulse")]
    assert seen[2].clock == m.falls[4] and len(seen) == 3                # and nothing is decoded after it


def test_a_low_of_30_us_while_the_device_listens():
    """Too long for a 1 and too short for a 0. A device that looks early takes it as a 0 and one that
    looks late as a 1. The decoder cannot tell it from a 0 that a device holds."""
    for which, bit in (("emmm", 0), ("lmmm", 1)):
        dev = device(which)
        m, wire = on_wire(dev, zero_low=us(30))
        m.reset()
        m.slot(0)
        assert whats(dev) == ["a low of 30 us while the device listens: a 1 is low for 15 us at most and a 0 for 60 at least"]
        assert dev.seen()[-1] == ("rom bits", (bit,)) and ow.decode(wire.level) == [Reset(STANDARD, True), Bits((0,))]
    dev = device("mlmm")                                                 # the same low while the device sends a 0: no error
    m, wire = on_wire(dev, one_low=us(30))
    m.reset()
    m.write(ow.READ_ROM)
    m.read(8)
    assert dev.errors == [("a low of 30 us while the device listens: a 1 is low for 15 us at most and a 0 for 60 at least", t)
                          for _, t in dev.errors] and len(dev.errors) == 4       # the four ones of 0x33, none of the read


def test_a_slot_inside_trsth():
    """A slot 200 us after the reset pulse, where the device's presence pulse is over: the device and
    the decoder see it. One that begins and ends inside the presence pulse is on nobody's wire: the
    master's own times show it, as a reset_high of 80 us."""
    dev = device("mmee")                                                 # presence pulse from 15 to 75 us
    m, wire = on_wire(dev, reset_high=us(200), settled=us(150))
    m.reset()
    m.write(0x33)
    assert whats(dev)[0] == ("a falling edge 200 us after a reset pulse: the next may come after tRSTH, 480 us, and a presence"
                             " pulse starts 15 to 60 us after it")
    assert dev.errors[0][1] == m.falls[1]
    seen = errors(ow.decode(wire.level))
    assert seen[0].what == "a low 200 us after a reset pulse: only a presence pulse comes before tRSTH is over, 480 us"
    dev = device("mmll")                                                 # presence pulse from 60 to 300 us
    m, wire = on_wire(dev, reset_high=us(80), settled=us(75))
    m.reset()
    m.slot(1)
    m.run(us(500))
    assert dev.errors == [] and errors(ow.decode(wire.level)) == []
    assert ow.measure(wire.chip, m.taken, STANDARD)["reset_high"][0] == (us(80), m.falls[0] + us(500))


def test_a_recovery_of_half_a_microsecond():
    dev = device()
    m, wire = on_wire(dev, slot=us(65.5))
    m.reset()
    m.write(0x00, 2)
    assert whats(dev) == ["a falling edge 0.5 us after the wire went high: the recovery time is 5 us"]
    assert dev.errors[0][1] == m.falls[2]
    assert [e.what for e in errors(ow.decode(wire.level))] == ["a recovery of 0.5 us: tREC is 5 us"]
    assert ow.measure(wire.chip, m.taken, STANDARD)["recovery"][0] == (us(0.5), m.falls[1] + us(65))
    m, wire = on_wire(device(), slot=us(60), zero_low=us(6))             # and slots of ones that follow too closely
    m.reset()
    m.write(0xFF, 2)
    assert [e.what for e in errors(ow.decode(wire.level))] == ["a slot of 60 us: tSLOT is 65 us"]


def test_an_overdrive_reset_pulse_of_90_us():
    dev = device(speed=OVERDRIVE)
    m, wire = on_wire(dev, speed=OVERDRIVE, reset_low=us(90))
    assert m.reset() == ow.NOBODY
    assert whats(dev) == ["a low of 90 us at overdrive speed: neither a slot nor a reset pulse"]
    assert ow.decode(wire.level, OVERDRIVE) == [Error("a low of 90 us at overdrive speed: neither a slot nor a reset pulse")]
    for low, rise in ((us(80), us(0.5)), (us(48), 0)):                   # 80 us and the slowest rise still is one, and 48 us
        dev = device(speed=OVERDRIVE)
        m, wire = on_wire(dev, speed=OVERDRIVE, reset_low=low, rise=rise)
        assert m.reset() == ow.PRESENT and dev.errors == [] and ow.decode(wire.level, OVERDRIVE) == [Reset(OVERDRIVE, True)]


def test_an_overdrive_reset_pulse_needs_5_us_of_recovery():
    dev = device(speed=OVERDRIVE)
    m, wire = on_wire(dev, speed=OVERDRIVE, gap=us(0.5))
    m.reset()
    m.write(ow.READ_ROM)                                                 # its last 0 ends 2.5 us before the slot does
    m.reset()
    assert whats(dev) == ["a reset pulse 3 us after the wire went high: in overdrive the recovery time before one is 5 us"]
    assert [e.what for e in errors(ow.decode(wire.level, OVERDRIVE))] == [
        "a reset pulse 3 us after the wire went high: the recovery time before one is 5 us"]


def test_other_things_the_device_and_the_decoder_refuse():
    dev = device()
    m, wire = on_wire(dev)
    m.reset()
    m.write(0x99)
    assert whats(dev) == ["unknown ROM command 0x99"] and m.read() == 0xFF
    m.reset()
    m.write(ow.SKIP_ROM)
    m.write(0x55)
    assert whats(dev)[1:] == ["unknown function command 0x55"]
    dev = device()
    m, wire = on_wire(dev, one_low=us(0.5))                              # a low shorter than 1 us
    m.reset()
    m.slot(1)
    assert whats(dev) == ["a low of 0.5 us: shorter than 1 us"]
    assert [e.what for e in errors(ow.decode(wire.level))] == ["a low of 0.5 us: shorter than 1 us"]
    dev = device()
    m, wire = on_wire(dev, one_low=us(3))                                # 3 us is enough to write a 1 and too short to read one
    m.reset()
    m.write(ow.READ_ROM)
    assert dev.errors == [] and m.slot() == 1
    assert whats(dev) == ["a low of 3 us in a slot in which the device sends a 1: tRL is 5 us or more"]


def test_decoder_holds_the_presence_pulse_to_its_windows():
    for which, fits in (("mmee", True), ("mmll", True)):
        m, wire = on_wire(device(which), rise=us(3))
        m.reset()
        assert errors(ow.decode(wire.level)) == [] or not fits
    for times, what in ((dict(presence=(us(10), 100)), "from 10 to 160 us"), (dict(length=(us(50), 400)), "from 37.5 to 87.5 us"),
                        (dict(presence=(us(60), 100), length=(us(250), 400)), "from 60 to 310 us")):
        m, wire = on_wire(Device(ROM, outside=True, **times))
        m.reset()
        seen = ow.decode(wire.level)
        assert seen[0] == Reset(STANDARD, True) and what in seen[1].what, ow.show(seen)


# ---- the measuring function

def measured(speed=STANDARD, **times):
    """A reset, a reset, the byte 0x33, three slots of ones, a reset. -> what measure() finds, the master"""
    m, wire = on_wire(speed=speed, **times)
    m.reset()
    m.reset()
    m.write(0x33)
    m.read(3)
    m.reset()
    return ow.measure(wire.chip, m.taken, speed), m


def test_measure_finds_the_eleven_times_and_where():
    for speed in SPEEDS:
        found, m = measured(speed)
        t = m.t
        assert list(found) == ["reset_low", "presence", "settled", "reset_high", "one_low", "sample_late", "sample_early",
                               "slot", "zero_low", "recovery", "before_reset"]
        expect = dict(t, sample_late=t["one_low"] + t["sample_early"], recovery=t["slot"] - t["zero_low"],
                      before_reset=t["slot"] - t["one_low"] + t["gap"])
        for name in found:
            assert found[name][0][0] == expect[name], (speed, name)
            assert found[name][1][0] == expect[name] + (t["gap"] if name == "reset_high" else 0), (speed, name)
        f = m.falls                                                      # two resets, eight slots, three, a reset
        assert found["reset_high"][1][1] == f[0] + t["reset_low"]          # before a reset pulse the master waits gap more
        assert found["reset_low"][0][1] == f[0] and found["reset_low"][1][1] == f[13]
        assert found["presence"][0][1] == f[0] + t["reset_low"] + t["presence"] - 1 == m.taken[0]
        assert found["settled"][0][1] == m.taken[1] and found["reset_high"][0][1] == f[1] + t["reset_low"]
        assert found["one_low"][0][1] == f[2] and found["zero_low"][0][1] == f[4] and found["slot"][1][1] == f[11]
        assert found["sample_late"][0][1] == found["sample_early"][0][1] == m.taken[4]
        assert found["recovery"][0][1] == f[4] + t["zero_low"] and found["before_reset"][0][1] == f[12] + t["one_low"]


def test_measure_follows_each_time():
    def one(name, speed=STANDARD, **times):
        return measured(speed, **times)[0][name][0][0]
    assert [one("reset_low", reset_low=us(k)) for k in (470, 480, 640)] == [us(470), us(480), us(640)]
    assert one("reset_low", OVERDRIVE, reset_low=us(47)) == us(47)       # one pass short is still a reset pulse
    assert [one("presence", presence=us(k)) for k in (60, 76)] == [us(60), us(76)]
    assert one("settled", settled=us(290)) == us(290) and one("reset_high", reset_high=us(470)) == us(470)
    assert [one("one_low", one_low=us(k)) for k in (4, 13)] == [us(4), us(13)]
    assert one("one_low", OVERDRIVE, one_low=us(1.8)) == us(1.8)         # too long for overdrive, and still the low of a 1
    assert [one("sample_early", sample_early=us(k)) for k in (2, 9)] == [us(2), us(9)]
    assert one("sample_late", sample_early=us(10)) == us(16) and one("zero_low", zero_low=us(50)) == us(50)
    assert one("slot", slot=us(66)) == us(66) and one("recovery", slot=us(70)) == us(5)
    assert one("before_reset", gap=us(1)) == us(70)                      # from the end of the low of a 1: 75 - 6 + 1


def test_measure_takes_the_least_and_the_most():
    """Slots of different lengths in one run, and a zero as the last slot before a reset."""
    m, wire = on_wire()
    m.reset()
    m.slot(1)
    m.t = dict(m.t, one_low=us(9), slot=us(90), zero_low=us(70))
    m.slot(1)
    m.slot(0)
    m.reset()
    found = ow.measure(wire.chip, m.taken, STANDARD)
    assert found["one_low"] == ((us(6), m.falls[1]), (us(9), m.falls[2]))
    assert found["slot"] == ((us(75), m.falls[1]), (us(90), m.falls[2]))
    assert found["before_reset"][0] == (us(28), m.falls[3] + us(70)) and "recovery" not in found
    assert ow.measure(wire.chip, [], STANDARD).keys() == {"reset_low", "reset_high", "one_low", "zero_low", "slot", "before_reset"}
