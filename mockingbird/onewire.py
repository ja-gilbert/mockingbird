"""1-Wire pieces for tests of programs/onewire.s, working from one level per
clock: the numbers of docs/onewire-brief.md, the host's bytes, a wire with its
pull-up, a strict device, a decoder that knows neither, and a function that
measures the brief's eleven times. Written by Claude; see docs/ai-use.md. Like
swd.py and i2c.py, nothing here knows about model.py.

Clocks. Entry t of a list is the level during clock t. The wire falls "at
clock f" when f is the first clock that shows it low, and is high again "at
clock h" when h is the first that shows it high: that low lasts h - f clocks.
Whoever looks at the wire n clocks after the falling edge takes the level of
clock f + n. A device decides on the level it sees, so its pull starts in the
clock after: a 0 it holds for n clocks keeps the wire low from f to f + n - 1.
A look "takes the wire" at the end of its clock, so from an edge at clock a to
a look at clock s it is s + 1 - a clocks.

The rise. When the last one lets go the wire stays low for the rise time and
is high after that: a dead time, not a curve. A low on the wire is therefore
as long as somebody pulls, plus the rise. Where the data sheet puts an upper
limit on a pull, the device and the decoder allow the slowest rise of the
brief on top. The low of a 1 is the exception: its limit is on the wire, which
is why the brief takes the rise off one_low.

Sources: the data sheets of the DS2431 (both speeds) and the DS18B20, Analog
Devices' application note 126 for the master's side and 27 for the CRC, and
docs/onewire-brief.md for the two rise times and the 50 ns.
Not here: parts powered from the wire and the strong pull-up, the alarm
search, writing to the memory, any function command but the read."""
from bisect import bisect_left
from dataclasses import dataclass, field, replace
from types import SimpleNamespace

CLOCK_NS = 20
MARGIN_NS = 50                                   # docs/decisions.md, 11-25-2026: the tests ask for it on every limit
STANDARD, OVERDRIVE = "standard", "overdrive"
SPEEDS = (STANDARD, OVERDRIVE)


def us(time):
    """Microseconds -> clocks."""
    return round(time * 1000 / CLOCK_NS)


def in_us(clocks):
    """Clocks -> microseconds, as text."""
    return f"{clocks * CLOCK_NS / 1000:g}"


# ---- the numbers

# The eleven times of the brief's table: from and to, the least and the most in us at standard speed and in
# overdrive (None: no limit on that side), and the brief's column "Data sheet".
_BRIEF = {
    "reset_low": ("pulling low for a reset, to letting go", (480, 640), (48, 80), "tRSTL"),
    "presence": ("letting go after the reset pulse, to the moment the first IN takes the wire", (63, 75), (6.5, 10),
                 "tMSP, 60 to 75 and 6 to 10, and the rise"),
    "settled": ("letting go after the reset pulse, to the moment the second IN takes the wire", (306, None), (31, None),
                "the latest end of a presence pulse, 300 and 30, and the rise twice: before the pulse and after it"),
    "reset_high": ("letting go after the reset pulse, to pulling low again for anything", (480, None), (48, None), "tRSTH"),
    "one_low": ("slot of a 1: pulling low, to letting go", (5, 12), (1, 1.5),
                "tRL from 5 and from 1; tW1L up to 15 and 2, less the rise"),
    "sample_early": ("slot of a 1: letting go, to the moment the IN takes the wire", (3, None), (0.5, None), "the rise"),
    "sample_late": ("pulling low, to the moment the IN takes the wire", (None, 15), (None, 2), "tMSR"),
    "zero_low": ("slot of a 0: pulling low, to letting go", (60, 120), (6, 15.5), "tW0L"),
    "slot": ("pulling low for a slot, to pulling low for the next", (68, None), (8.5, None),
             "a device's 0 lasts up to 60 and 6, then the rise, then tREC"),
    "recovery": ("letting go at the end of a slot of a 0, to pulling low again", (8, None), (2.5, None),
                 "tREC, 5 and 2, and the rise"),
    "before_reset": ("letting go at the end of any slot, to pulling low for a reset", (8, None), (5.5, None),
                     "tREC before a reset, 5 and 5, and the rise"),
}


def _clocks(pair):
    return tuple(None if time is None else us(time) for time in pair)


# One table for each speed: name -> (the fewest clocks, the most, from and to, where the numbers come from).
TIMES = {speed: {name: (*_clocks(row[1 + i]), row[0], row[3]) for name, row in _BRIEF.items()}
         for i, speed in enumerate(SPEEDS)}

# The four windows the simulated device moves in, in clocks: where it takes a written bit and how long it
# holds a 0 it sends, both from the falling edge; when its presence pulse starts, from the clock the wire
# is high after the reset pulse; and how long that pulse lasts.
WINDOWS = {
    STANDARD: {"sample": (us(15), us(60)), "hold": (us(15), us(60)), "presence": (us(15), us(60)), "length": (us(60), us(240))},
    OVERDRIVE: {"sample": (us(2), us(6)), "hold": (us(2), us(6)), "presence": (us(2), us(6)), "length": (us(8), us(24))},
}
RISE = {STANDARD: us(3), OVERDRIVE: us(0.5)}     # the slowest wire the brief allows

# What the device and the decoder hold a waveform to, in clocks, from the DS2431's data sheet: the reset
# pulse tRSTL, the low of a 1 tW1L and of a 0 tW0L, the shortest low of a read slot tRL, the recovery
# tREC between slots and before a reset pulse, the slot tSLOT, and tRSTH after a reset pulse.
SHEET = {
    STANDARD: SimpleNamespace(reset=(us(480), None), w1l=(us(1), us(15)), w0l=(us(60), us(120)), rl=us(5),
                              rec=us(5), rec_reset=us(5), slot=us(65), rsth=us(480)),
    OVERDRIVE: SimpleNamespace(reset=(us(48), us(80)), w1l=(us(1), us(2)), w0l=(us(6), us(15.5)), rl=us(1),
                               rec=us(2), rec_reset=us(5), slot=us(8), rsth=us(48)),
}


def spare(name, speed, least, most):
    """How far inside the table's limits a time is that was measured from least to most clocks, in ns.
    Negative: outside. The tests ask for MARGIN_NS."""
    lo, hi = TIMES[speed][name][:2]
    return min(([] if lo is None else [least - lo]) + ([] if hi is None else [hi - most])) * CLOCK_NS


def corner(which):
    """Device arguments for one corner of its four windows. which has four letters, for sample, hold,
    presence and length in that order: e the early or short end of the window, l the late or long end,
    m the middle."""
    def at(name, letter):
        return tuple({"e": lo, "l": hi, "m": (lo + hi) // 2}[letter] for lo, hi in (WINDOWS[s][name] for s in SPEEDS))
    return {name: at(name, letter) for name, letter in zip(("sample", "hold", "presence", "length"), which)}


def reset_speed(low, speed):
    """-> the speed of the reset pulse that a low of this many clocks is, for a listener at this speed,
    or None when it is no reset pulse. A pulse of standard length is one at either speed."""
    if low >= SHEET[STANDARD].reset[0]:
        return STANDARD
    lo, hi = SHEET[OVERDRIVE].reset
    return OVERDRIVE if speed == OVERDRIVE and lo <= low <= hi + RISE[OVERDRIVE] else None


def spans(values, on=1):
    """-> [(the first clock, the clock after the last)] of every run of on in a list of 0s and 1s or of
    booleans. The last end is None when the list ends inside a run."""
    out, t = [], 0
    while True:
        try:
            a = values.index(on, t)
        except ValueError:
            return out
        try:
            t = values.index(1 - on, a)
        except ValueError:
            return out + [(a, None)]
        out.append((a, t))


# ---- the host's side: bytes for the TX FIFO and what comes back, as the brief's commands

RESET = [0]                                      # the reset command
READ = [8, 0xFF]                                 # eight slots that write ones: a byte read
PRESENT, NOBODY, STUCK = 0x80, 0xC0, 0x00        # what a reset pops
READ_ROM, MATCH_ROM, SKIP_ROM, SEARCH_ROM, OD_SKIP_ROM, OD_MATCH_ROM = 0x33, 0x55, 0xCC, 0xF0, 0x3C, 0x69
READ_MEMORY = 0xF0                               # the function command, then the address, low byte first


def crc8(data):
    """The CRC-8 of a ROM code: x^8 + x^5 + x^4 + 1, least significant bit first."""
    crc = 0
    for byte in data:
        for _ in range(8):
            crc = crc >> 1 ^ (0x8C if (crc ^ byte) & 1 else 0)
            byte >>= 1
    return crc


def rom_code(family, serial):
    """The eight bytes in the order they go over the wire: the family code, the 48-bit serial number
    least significant byte first, the CRC-8 of those seven."""
    body = bytes([family]) + serial.to_bytes(6, "little")
    return body + bytes([crc8(body)])


# ---- what is on the wire

@dataclass(frozen=True)
class Reset:
    """A reset pulse. low is its length on the wire in clocks, clock its falling edge. Neither takes part in a comparison."""
    speed: str
    presence: bool
    low: int | None = field(default=None, compare=False)
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return f"{self.speed} reset, " + ("answered" if self.presence else "no presence pulse")


@dataclass(frozen=True)
class Byte:
    """Eight slots, the first bit lowest. lows has the low time of each slot in clocks."""
    value: int
    lows: tuple = field(default=(), compare=False)
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return f"{self.value:02X}"


@dataclass(frozen=True)
class Bits:
    """Slots that do not fill a byte, before a reset pulse or at the end."""
    bits: tuple
    lows: tuple = field(default=(), compare=False)
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return "bits " + " ".join(map(str, self.bits))


@dataclass(frozen=True)
class Overdrive:
    """The ROM command before it was 0x3C or 0x69: overdrive speed from here on."""
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return "to overdrive"


@dataclass(frozen=True)
class Error:
    what: str
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return f"ERROR at clock {self.clock}: {self.what}"


def show(items):
    return ", ".join(map(str, items)) or "nothing"


def slot_bits(items):
    """The bit of every slot in a decoded list, in order."""
    return [b for i in items for b in (i.bits if isinstance(i, Bits) else [i.value >> k & 1 for k in range(8)]
                                       if isinstance(i, Byte) else ())]


def decode(levels, speed=STANDARD):
    """-> everything on the wire, in order: Reset, Byte, Bits, Overdrive and Error. levels has the
    wire's level per clock, and speed is the speed the wire is at when the list begins.

    Every low is accounted for by its length alone. A reset pulse is 480 us or longer, and in
    overdrive also 48 to 80 us. A low that begins 15 to 60 us (2 to 6) after a reset pulse is its
    presence pulse. Any other low up to the longest 0 is a slot, a 1 when it is shorter than tW1L,
    15 us (2), and a 0 from there on, so a 0 that a device holds reads the same as one the master
    writes. Eight slots are a byte. The speed changes the way the protocol says: to overdrive after
    the ROM command 0x3C or 0x69, the first byte after a reset pulse, and back with a reset pulse of
    standard length.

    An Error is a low between a slot and a reset pulse, after which nothing is decoded until the
    next reset pulse; a low shorter than 1 us; a recovery shorter than tREC or a slot shorter than
    tSLOT; a presence pulse outside its windows; a low after a reset pulse before tRSTH is over; and
    a list that ends with the wire low. It knows nothing of who pulls, of the model or of the Device."""
    out, bits, held, first = [], [], [], None
    high = after = last = None                   # clocks: the wire high again, that after a reset pulse, the last slot
    at = 0                                       # where the last Reset is in out
    rom = lost = False

    def flush():
        nonlocal bits, held
        if bits:
            out.append(Bits(tuple(bits), tuple(held), first))
        bits, held = [], []

    for fall, up in spans(levels, 0):
        if up is None:
            out.append(Error("the list ends with the wire low", fall))
            break
        low, gap, s = up - fall, None if high is None else fall - high, SHEET[speed]
        early = after is not None and fall - after < s.rsth - RISE[speed]
        high, pulse = up, reset_speed(low, speed)
        if pulse:
            flush()
            if early:
                out.append(Error(f"a reset pulse {in_us(fall - after)} us after the last one: tRSTH is {in_us(s.rsth)} us", fall))
            elif gap is not None and gap < s.rec_reset:
                out.append(Error(f"a reset pulse {in_us(gap)} us after the wire went high: the recovery time before one"
                                 f" is {in_us(s.rec_reset)} us", fall))
            speed = STANDARD if pulse == STANDARD else speed
            at, after, rom, lost, last = len(out), up, True, False, None
            out.append(Reset(speed, False, low, fall))
            continue
        if early:
            (pd0, pd1), (pl0, pl1) = WINDOWS[speed]["presence"], WINDOWS[speed]["length"]
            if not out[at].presence and fall - after <= pd1:
                out[at] = replace(out[at], presence=True)
                if fall - after < pd0 or low < pl0 or up - after > pd1 + pl1 + RISE[speed]:
                    out.append(Error(f"a presence pulse from {in_us(fall - after)} to {in_us(up - after)} us after the reset"
                                     f" pulse: it starts {in_us(pd0)} to {in_us(pd1)} us after it and lasts {in_us(pl0)} to"
                                     f" {in_us(pl1)}", fall))
                continue
            out.append(Error(f"a low {in_us(fall - after)} us after a reset pulse: only a presence pulse comes before"
                             f" tRSTH is over, {in_us(s.rsth)} us", fall))
        if lost:
            continue
        if low > s.w0l[1] + RISE[speed]:
            flush()
            out.append(Error(f"a low of {in_us(low)} us at {speed} speed: neither a slot nor a reset pulse", fall))
            lost = True
            continue
        if low < s.w1l[0]:
            out.append(Error(f"a low of {in_us(low)} us: shorter than {in_us(s.w1l[0])} us", fall))
        if gap is not None and gap < s.rec:
            out.append(Error(f"a recovery of {in_us(gap)} us: tREC is {in_us(s.rec)} us", fall))
        if last is not None and fall - last < s.slot:
            out.append(Error(f"a slot of {in_us(fall - last)} us: tSLOT is {in_us(s.slot)} us", last))
        last = fall
        if not bits:
            first = fall
        bits.append(int(low < s.w1l[1]))
        held.append(low)
        if len(bits) == 8:
            value = sum(b << k for k, b in enumerate(bits))
            out.append(Byte(value, tuple(held), first))
            bits, held = [], []
            if rom and value in (OD_SKIP_ROM, OD_MATCH_ROM):
                speed = OVERDRIVE
                out.append(Overdrive(up))
            rom = False
    flush()
    return out


# ---- the device

class Device:
    """A 1-Wire device with a ROM code and a memory that can be read, strict about every low on the
    wire. step() is called once per clock with the wire's level.

    rom is the eight bytes of rom_code(), memory the bytes it holds. sample, hold, presence and
    length are its four times, each a pair of clocks (at standard speed, in overdrive): where it
    takes a written bit and how long it holds a 0 it sends, counted from the falling edge; when its
    presence pulse starts, counted from the clock the wire is high after the reset pulse; and how
    long that pulse lasts. None is the middle of the window in WINDOWS, corner() gives the ends, and
    a value outside a window needs outside=True. overdrive=False is a part that knows standard
    speed only. speed is the speed it starts at.

    It measures every low from its falling edge. A low of reset length is a reset pulse: 480 us or
    more, which also puts it back to standard speed, or in overdrive 48 to 80 us. It answers with its
    presence pulse and then takes a ROM command: Read ROM, Skip ROM, Match ROM, Search ROM with its
    three slots per bit, and Overdrive Skip and Overdrive Match, which switch it at once. A part
    without overdrive takes those two as not meant for it. After that comes the one function command,
    0xF0 with two address bytes, and then it sends its memory from that address on, and ones after
    the end. A device that was not addressed, or that dropped out of a search, does nothing until
    the next reset pulse. Any other low is a slot: it pulls from the clock after the falling edge
    when it sends a 0, and otherwise takes the level at its sampling point.

    Where a real part would be undefined it goes on as well as it can and notes an error in
    .errors as (what, clock):
      - a low that is neither a slot nor a reset pulse at its speed; it then waits for a reset pulse
      - while it listens, a low that ends later than tW1L allows and earlier than tW0L asks
      - a low shorter than 1 us, and a low shorter than tRL in a slot in which it sends a 1
      - a falling edge sooner after the wire went high than the recovery time, 5 us (2), and a reset
        pulse in overdrive sooner than 5 us
      - a falling edge after a reset pulse before tRSTH is over, unless it comes when a presence
        pulse may start. Its own presence pulse hides an edge inside it: measure() shows that one
      - an unknown ROM command or function command; it then waits for a reset pulse

    .log is what it understood: ("reset", speed), ("rom", byte), ("taken", byte), ("sent", byte),
    ("selected", True or False) after a Match ROM or a search. seen() adds the bits of a byte that
    is not whole yet. .resets has (the falling edge, the length, the speed) of every reset pulse."""

    def __init__(self, rom, memory=(), sample=None, hold=None, presence=None, length=None,
                 overdrive=True, speed=STANDARD, outside=False):
        self.rom, self.memory, self.overdrive, self.speed = bytes(rom), bytes(memory), overdrive, speed
        self.times = {s: {} for s in SPEEDS}
        for name, given in (("sample", sample), ("hold", hold), ("presence", presence), ("length", length)):
            for i, s in enumerate(SPEEDS):
                lo, hi = WINDOWS[s][name]
                clocks = (lo + hi) // 2 if given is None else given[i]
                assert outside or lo <= clocks <= hi, f"{name} of {clocks} clocks is outside the brief's window at {s} speed"
                self.times[s][name] = clocks
        self.log, self.errors, self.resets = [], [], []
        self._t, self._level, self._ignore = -1, 1, False
        self._fall = self._high = None           # clocks: the last falling edge, the wire high again
        self._after = 0                          # that after the last reset pulse
        self._from = self._to = self._quiet = 0          # it pulls in clocks _from to _to - 1; tRSTH is over at _quiet
        self._talk = self._want = self._part = None      # the session, what its next slot is (None: listen), the byte in the making

    def seen(self):
        """The log, and after it the bits of a byte that is not whole yet."""
        part = self._part
        return self.log + ([(part[0] + " bits", tuple(part[1]))] if part and part[1] else [])

    def step(self, level):
        """One clock: the wire's level in -> whether it pulls low in the next clock."""
        t = self._t = self._t + 1
        if level != self._level:
            self._level = level
            (self._rose if level else self._fell)(t)
        return self._from <= t + 1 < self._to

    def _error(self, what):
        self.errors.append((what, self._t))

    def _fell(self, t):
        self._fall, self._ignore, s = t, t < self._quiet, SHEET[self.speed]
        if self._ignore:
            lo, hi = WINDOWS[self.speed]["presence"]
            if not (self._from <= t < self._to or lo <= t - self._after <= hi):
                self._error(f"a falling edge {in_us(t - self._after)} us after a reset pulse: the next may come after"
                            f" tRSTH, {in_us(s.rsth)} us, and a presence pulse starts {in_us(lo)} to {in_us(hi)} us after it")
        elif self._talk:
            if self._high is not None and t - self._high < s.rec:
                self._error(f"a falling edge {in_us(t - self._high)} us after the wire went high: the recovery time"
                            f" is {in_us(s.rec)} us")
            if self._want == 0:
                self._from, self._to = t + 1, t + self.times[self.speed]["hold"]

    def _rose(self, t):
        low, before, s = t - self._fall, None if self._high is None else self._fall - self._high, SHEET[self.speed]
        self._high = t
        pulse = reset_speed(low, self.speed)
        if pulse:
            return self._reset(t, low, before, pulse)
        if self._ignore:
            return
        if low > s.w0l[1] + RISE[self.speed]:
            self._error(f"a low of {in_us(low)} us at {self.speed} speed: neither a slot nor a reset pulse")
            self._talk = None
        if not self._talk:
            return
        if low < s.w1l[0]:
            self._error(f"a low of {in_us(low)} us: shorter than {in_us(s.w1l[0])} us")
        bit = self._want
        if bit is None:
            if s.w1l[1] < low < s.w0l[0]:
                self._error(f"a low of {in_us(low)} us while the device listens: a 1 is low for {in_us(s.w1l[1])} us"
                            f" at most and a 0 for {in_us(s.w0l[0])} at least")
            bit = int(low <= self.times[self.speed]["sample"])
        elif bit and low < s.rl:
            self._error(f"a low of {in_us(low)} us in a slot in which the device sends a 1: tRL is {in_us(s.rl)} us or more")
        try:
            self._want = self._talk.send(bit)
        except StopIteration:
            self._talk = None

    def _reset(self, t, low, before, pulse):
        if self.speed == OVERDRIVE and before is not None and before < SHEET[OVERDRIVE].rec_reset:
            self._error(f"a reset pulse {in_us(before)} us after the wire went high: in overdrive the recovery time"
                        f" before one is {in_us(SHEET[OVERDRIVE].rec_reset)} us")
        if pulse == STANDARD:
            self.speed = STANDARD
        self.log = self.seen() + [("reset", self.speed)]
        self.resets.append((self._fall, low, self.speed))
        times = self.times[self.speed]
        self._from = t + times["presence"]
        self._to = self._from + times["length"]
        self._after, self._quiet = t, t + SHEET[self.speed].rsth - RISE[self.speed]
        self._talk = self._session()
        self._want = next(self._talk)

    def _byte(self, what, value=None):
        """Eight slots: a byte taken, or with a value sent. The log gets it when it is whole. Each
        yield is one slot, None to listen or the bit to send, and gives back the slot's bit."""
        self._part, got = (what, []), 0
        for k in range(8):
            bit = yield None if value is None else value >> k & 1
            self._part[1].append(bit)
            got |= bit << k
        self.log.append((what, got))
        self._part = None
        return got

    def _session(self):
        """From a reset pulse to the next. Returning means: nothing more until a reset pulse."""
        command = yield from self._byte("rom")
        if command in (OD_SKIP_ROM, OD_MATCH_ROM):
            if not self.overdrive:
                return
            self.speed = OVERDRIVE
        if command == READ_ROM:
            for byte in self.rom:
                yield from self._byte("sent", byte)
        elif command in (MATCH_ROM, OD_MATCH_ROM):
            same = True
            for byte in self.rom:
                same &= (yield from self._byte("taken")) == byte
            self.log.append(("selected", same))
            if not same:
                return
        elif command == SEARCH_ROM:
            for k in range(64):
                bit = self.rom[k // 8] >> k % 8 & 1
                yield bit
                yield 1 - bit
                if (yield None) != bit:
                    self.log.append(("selected", False))
                    return
            self.log.append(("selected", True))
        elif command not in (SKIP_ROM, OD_SKIP_ROM):
            return self._error(f"unknown ROM command 0x{command:02X}")
        command = yield from self._byte("taken")
        if command != READ_MEMORY:
            return self._error(f"unknown function command 0x{command:02X}")
        address = (yield from self._byte("taken")) | (yield from self._byte("taken")) << 8
        while True:
            yield from self._byte("sent", self.memory[address] if address < len(self.memory) else 0xFF)
            address += 1


# ---- the wire

class Wire:
    """The wire with its pull-up, between the chip's pad and any number of devices. clock() once per
    core clock with the pad's level and direction -> the wire's level in that clock, which is what
    the pad reads. It is low in every clock in which somebody pulls, stays low for rise clocks after
    the last one lets go, and is high after that. stuck = True holds it low.

    One entry per clock goes to .level, to .chip (the pad pulls low) and to .pulls (the devices that
    pull, one bit each, the first device in bit 0). .driven_high lists the clocks in which the pad
    drove a 1: the wire is then high whoever pulls, and no 1-Wire master does that."""

    def __init__(self, *devices, rise=0):
        self.devices, self.rise, self.stuck = devices, rise, False
        self.level, self.chip, self.pulls, self.driven_high = [], [], [], []
        self._up, self._next = rise + 1, 0       # clocks since anybody pulled; who pulls in the coming clock

    def clock(self, level, drives):
        chip = bool(drives) and not level
        self._up = 0 if chip or self._next or self.stuck else self._up + 1
        line = int(self._up > self.rise)
        if drives and level:
            self.driven_high.append(len(self.level))
            line = 1
        self.level.append(line)
        self.chip.append(chip)
        self.pulls.append(self._next)
        self._next = sum(1 << k for k, device in enumerate(self.devices) if device.step(line))
        return line


# ---- the times of the brief

def measure(chip, taken, speed):
    """The brief's eleven times at one speed, in clocks, from one run.

    chip is a Wire's list of the clocks in which the chip pulled. taken has the clock whose level
    each IN took, in order. A pull is taken for what its length is nearer to: a reset pulse, the low
    of a 0 or the low of a 1. The INs between the start of one pull and the start of the next belong
    to the first: after a reset pulse the first gives presence and the second settled, in a slot the
    first gives sample_late and, when the slot is a 1, sample_early.

    -> {name: ((the least, its clock), (the most, its clock))} under the names of TIMES. The clock
    is the one the time was counted from, or the IN's. A name is missing when the run has nothing
    to measure it on."""
    lim, found = TIMES[speed], {}
    reset_from = lim["zero_low"][1] + lim["reset_low"][0]        # twice the length halfway between the two
    zero_from = lim["one_low"][1] + lim["zero_low"][0]

    def note(name, clocks, at):
        lo, hi = found.get(name, ((clocks, at), (clocks, at)))
        found[name] = (min(lo, (clocks, at)), max(hi, (clocks, at)))

    pulls = [span for span in spans(chip) if span[1] is not None]
    for (fall, up), (nxt, end) in zip(pulls, pulls[1:] + [(None, None)]):
        looks = taken[bisect_left(taken, fall):len(taken) if nxt is None else bisect_left(taken, nxt)]
        low = up - fall
        if 2 * low > reset_from:
            note("reset_low", low, fall)
            for name, look in zip(("presence", "settled"), looks):
                note(name, look + 1 - up, look)
            if nxt is not None:
                note("reset_high", nxt - up, up)
            continue
        zero = 2 * low > zero_from
        note("zero_low" if zero else "one_low", low, fall)
        if looks:
            note("sample_late", looks[0] + 1 - fall, looks[0])
            if not zero:
                note("sample_early", looks[0] + 1 - up, looks[0])
        if nxt is None:
            continue
        if 2 * (end - nxt) > reset_from:
            note("before_reset", nxt - up, up)
        else:
            note("slot", nxt - fall, fall)
            if zero:
                note("recovery", nxt - up, up)
    return found
