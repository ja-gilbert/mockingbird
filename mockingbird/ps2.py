"""PS/2 from a device to the host, working from one level per clock: the
numbers of the protocol, a device that makes frames, a decoder that reads
them back and a measure of where a receiver looks. Written by Claude, like
programs/ps2_rx.s, the program that tests/test_ps2.py and
test/test_ps2_chip.py check with it; see docs/ai-use.md.

Source: Adam Chapweske, "The PS/2 Mouse/Keyboard Protocol" (1999), read on
2026-12-22 in the copy at https://www.burtonsys.com/ps2_chapweske.htm. It is a
hobbyist's description and not IBM's specification; every number in TABLE is
a sentence of it.

The device drives both lines. A frame is eleven bits, each read by the host at
a falling edge of CLK: a start bit of 0, eight data bits least significant
first, an odd parity bit and a stop bit of 1. The host can stop a device by
holding CLK low and can send to it; nothing here does either.

frame() and decode() share TABLE and parity() and nothing else, so each
checks the other. Neither depends on model.py."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field

US = 50     # clocks in a microsecond: one level per clock of the chip's 50 MHz
LOOKS = 2   # an IN takes the level a pad had this many clocks before it: the chip's input synchroniser

# name: (at least, at most, where it comes from), in microseconds. None: the source gives no limit.
TABLE = {
    "high": (30, 50, 'General Description: "clock must be high for 30 - 50 microseconds"'),
    "low": (30, 50, 'the same sentence: "and low for 30 - 50 microseconds"'),
    "period": (60, 100, '"The clock frequency must be in the range 10 - 16.7 kHz"; 60 us is 16.67 kHz'),
    "after_rise": (5, None, 'Device-to-Host: "The time from the rising edge of a clock pulse to a Data transition must be'
                            ' at least 5 microseconds"'),
    "before_fall": (5, 25, '"The time from a data transition to the falling edge of a clock pulse must be at least'
                           ' 5 microseconds and no greater than 25 microseconds"'),
    # Our reading: counted to the first falling edge of CLK, the shortest gap the sentence allows between two frames.
    "idle": (50, None, '"The Clock line must be continuously high for at least 50 microseconds before the device can'
                       ' begin to transmit its data"'),
}
BITS = 11   # start, eight data bits, parity, stop


def parity(byte):
    """The parity bit of a byte: the nine bits together hold an odd number of ones."""
    return 1 - bin(byte).count("1") % 2


def frame(byte, high=30 * US, low=30 * US, before=15 * US, idle=50 * US, parity_ok=True, stop=1, skip=None, pulse=None):
    """One frame as a device drives it -> (clk, dat), one level per clock.

    Times are in clocks. CLK is high for idle before the first falling edge
    and for high before each of the other ten, and low for low after every
    one. DAT takes the level of a bit before clocks ahead of the bit's falling
    edge and keeps it until the next bit's turn. The frame ends where CLK
    rises after the stop bit: what follows, the idle time of the next frame
    or a line left high, is the caller's.

    Outside the protocol, on purpose: parity_ok False sends the other parity
    bit and stop 0 a stop bit of 0. skip k leaves out the falling edge of bit
    k (0 is the start bit, 10 the stop bit): CLK stays high through its low
    time. pulse (k, at, width) puts one more low pulse of width clocks on
    CLK, at clocks into the high time before bit k."""
    bits = [0] + [byte >> k & 1 for k in range(8)] + [parity(byte) ^ (not parity_ok), stop]
    clk, dat, level = [], [], 1
    for k, bit in enumerate(bits):
        up = idle if k == 0 else high
        assert 0 < before <= up, f"DAT cannot move {before} clocks before an edge that follows {up} clocks of CLK high"
        if pulse and pulse[0] == k:
            _, at, width = pulse
            assert 0 < at and at + width < up, "the pulse has to lie inside the high time"
            clk += [1] * at + [0] * width + [1] * (up - at - width)
        else:
            clk += [1] * up
        clk += [int(k == skip)] * low
        dat += [level] * (up - before) + [bit] * (before + low)
        level = bit
    return clk, dat


def wave(*frames, tail=0):
    """Frames one after the other, then both lines high for tail clocks -> (clk, dat)"""
    clk = [level for c, _ in frames for level in c] + [1] * tail
    dat = [level for _, d in frames for level in d] + [1] * tail
    return clk, dat


@dataclass
class Frame:
    """What decode() read between an idle line and the eleventh falling edge.
    byte is None when the frame was cut short. times has, for each name of
    TABLE seen in the frame, the smallest and the largest value in clocks.
    errors lists (clock, text) for everything outside TABLE."""
    clock: int                      # of the first falling edge
    bits: list = field(default_factory=list)
    byte: int | None = None
    parity_ok: bool | None = None
    stop_ok: bool | None = None
    times: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)


def _runs(levels):
    """-> [(level, first clock, clocks)]"""
    out, first = [], 0
    for t in range(1, len(levels) + 1):
        if t == len(levels) or levels[t] != levels[first]:
            out.append((levels[first], first, t - first))
            first = t
    return out


def decode(clk, dat, us=US):
    """Read the two lines as a host would -> [Frame]. It knows TABLE and the
    layout of a frame and nothing of frame(): a frame is the eleven falling
    edges of CLK after an idle line, and DAT is taken at each. Every time of
    TABLE is measured and anything outside it is an error with its clock: a
    high or low time, a change of DAT while CLK is low, too soon after the
    rising edge or too close to or too far from the falling edge, an idle time
    under 50 us, a start bit of 1. CLK high for longer than a bit allows ends
    a frame early: its byte is None and the next falling edge starts a new
    one. The parity and the stop bit are reported, not judged."""
    limits = {name: (lo * us, None if hi is None else hi * us) for name, (lo, hi, _) in TABLE.items()}
    moves = [t for t in range(1, len(dat)) if dat[t] != dat[t - 1]]
    frames, f, runs, last = [], None, _runs(clk), 0

    def note(f, name, clocks, at, what):
        lo, hi = limits[name]
        old = f.times.get(name, (clocks, clocks))
        f.times[name] = (min(old[0], clocks), max(old[1], clocks))
        if clocks < lo or hi is not None and clocks > hi:
            allowed = f"at least {lo / us:g}" if hi is None else f"{lo / us:g} to {hi / us:g}"
            f.errors.append((at, f"{what} {clocks / us:g} us, the table has {allowed}"))

    for i, (level, fall, low) in enumerate(runs):
        if level or i == 0:                                 # only a low time that follows a high time has an edge
            continue
        rise, high = runs[i - 1][1:]
        if f and high > limits["high"][1]:
            f.errors.append((rise, f"CLK is high for {high / us:g} us after bit {len(f.bits) - 1}: the frame ends with"
                                   f" {len(f.bits)} of {BITS} bits"))
            frames.append(f)
            f = None
        if f is None:
            f = Frame(fall)
            note(f, "idle", high, rise, "CLK is high before the frame for")
        else:
            note(f, "high", high, rise, f"CLK is high before bit {len(f.bits)} for")
            note(f, "period", fall - last, last, f"from the falling edge of bit {len(f.bits) - 1} to the next it is")
        k = len(f.bits)
        for t in moves[bisect_left(moves, rise):bisect_left(moves, fall)]:
            if rise:                                        # the capture did not start in this high time
                note(f, "after_rise", t - rise, t, f"DAT moves before bit {k}, after the rising edge of CLK by")
            note(f, "before_fall", fall - t, t, f"DAT moves before the falling edge of bit {k} by")
        for t in moves[bisect_left(moves, fall):bisect_left(moves, fall + low)]:
            f.errors.append((t, f"DAT moves while CLK is low in bit {k}, {(t - fall) / us:g} us after the falling edge"))
        f.bits.append(dat[fall])
        if fall + low < len(clk):                           # not cut by the end of the capture
            note(f, "low", low, fall, f"CLK is low in bit {k} for")
        last = fall
        if len(f.bits) == BITS:
            start, *data, par, stop = f.bits
            f.byte = sum(bit << n for n, bit in enumerate(data))
            f.parity_ok, f.stop_ok = par == parity(f.byte), stop == 1
            if start:
                f.errors.append((f.clock, "the start bit is 1"))
            frames.append(f)
            f = None
    if f:
        f.errors.append((last, f"the capture ends after {len(f.bits)} of {BITS} bits"))
        frames.append(f)
    return frames


def measure(clk, ins, looks=LOOKS):
    """Where a receiver looks. ins are the clocks at which its INs ran; each
    took the level DAT had looks clocks before. -> {"after_fall": ((smallest,
    clock of the IN), (largest, clock of the IN)), "before_rise": the same}:
    the clocks from the last falling edge of CLK to the level taken, and from
    that level to the next rising edge of CLK. before_rise is 0 or less when
    CLK was high again where the IN looked."""
    falls = [t for t in range(1, len(clk)) if clk[t - 1] and not clk[t]]
    rises = [t for t in range(1, len(clk)) if clk[t] and not clk[t - 1]]
    after, before = [], []
    for t in ins:
        seen = t - looks
        i, j = bisect_right(falls, seen), bisect_right(rises, seen)
        if not i:
            continue                                        # before the first falling edge
        after.append((seen - falls[i - 1], t))
        if j and rises[j - 1] > falls[i - 1]:
            before.append((rises[j - 1] - seen, t))
        elif j < len(rises):
            before.append((rises[j] - seen, t))
    return {"after_fall": (min(after), max(after)), "before_rise": (min(before), max(before))}


class Device:
    """A keyboard or mouse on two open-drain wires, for a host that sends to
    it (added 12-27 for programs/ps2_tx.s; written by Claude). It takes bytes
    from the host as Chapweske describes host-to-device, and it can send
    frames of its own with frame().

    step(clk, dat) is called once a clock with the two wires as the host
    drives them and returns (clk, dat) as the device drives them: 0 pulls
    the wire low, 1 lets it go. A wire is low when either end pulls; on_pads()
    makes the wires for the benches.

    Host to device: the host holds CLK low for at least 100 us, pulls DAT
    low and lets CLK go. After wait clocks the device clocks eleven times,
    low for low and high for high clocks. The host puts a bit on DAT while
    CLK is low and the device takes it at the rising edge: eight data bits,
    the parity bit, the stop bit. Before the eleventh falling edge it pulls
    DAT low, the acknowledge, and lets go at the eleventh rising edge;
    ack=False leaves that out.

    .got lists (byte, parity right, stop bit 1) for every frame taken.
    .errors lists (clock, text): a request after less than 100 us of CLK
    low, DAT moving while CLK is high inside a frame, CLK pulled by the host
    inside a frame."""

    def __init__(self, high=30 * US, low=30 * US, wait=100 * US, before=15 * US, ack=True):
        self.high, self.low, self.wait, self.before, self.ack = high, low, wait, before, ack
        self.got, self.errors, self.t = [], [], 0
        self.state, self.n, self.held, self.bits, self.edge, self.last_dat = "idle", 0, 0, [], 0, 1
        self.queue = []                             # levels (clk, dat) of frames the device still has to send

    def send(self, byte, idle=50 * US, **more):
        """Queue a device-to-host frame, after idle clocks of both wires high."""
        clk, dat = frame(byte, self.high, self.low, self.before, idle, **more)
        self.queue += list(zip(clk, dat)) + [(1, 1)]

    def step(self, clk, dat):
        self.t += 1
        out = (1, 1)
        if self.state == "idle":
            if not clk:                             # the host holds CLK low: nothing of ours goes on
                self.held += 1
            else:
                if self.held and not dat:
                    if self.held < TABLE_HOST["inhibit"] * US:
                        self.errors.append((self.t, f"request to send after {self.held} clocks of CLK low; at least 100 us"))
                    self.state, self.n, self.bits, self.edge = "wait", self.wait, [], 0
                elif self.queue and not self.held:
                    out = self.queue.pop(0)
                self.held = 0
        elif self.state == "wait":
            self.n -= 1
            if self.n <= 0:
                self.state, self.n = "low", self.low
        elif self.state == "low":
            out = (0, 0 if self.edge == 10 and self.ack else 1)
            self.n -= 1
            if self.n <= 0:
                self.edge += 1
                if self.edge <= 10:
                    self.bits.append(dat)           # taken at the rising edge
                if self.edge == 11:
                    byte = sum(bit << k for k, bit in enumerate(self.bits[:8]))
                    self.got.append((byte, self.bits[8] == parity(byte), self.bits[9] == 1))
                    self.state = "idle"
                else:
                    self.state, self.n = "high", self.high
        elif self.state == "high":
            pull = self.edge == 10 and self.ack and self.n <= self.before
            out = (1, 0 if pull else 1)
            if not clk:
                self.errors.append((self.t, f"CLK is low in the high time after bit {self.edge}: the host pulled it inside a frame"))
                self.state = "idle"
            elif dat != self.last_dat and not pull and self.n < self.high:
                self.errors.append((self.t, f"DAT moved {self.high - self.n} clocks after rising edge {self.edge}: only while CLK is low"))
            self.n -= 1
            if self.n <= 0:
                self.state, self.n = "low", self.low
        self.last_dat = dat
        return out


TABLE_HOST = {"inhibit": 100}   # us the host holds CLK low before a request to send (Chapweske, Host-to-Device, step 1)


def on_pads(dev, clk=8, dat=9, also=()):
    """The two wires between a Device and the chip's open-drain pads clk and
    dat, as a device function for the benches: called with the chip's
    outputs and enables after a clock, it returns the level of each wire
    for the chip's inputs. also: two more inputs that see the same wires,
    for a receiver on another engine. .levels lists (clk, dat) per clock."""
    def device(t, out, oe):
        host = [0 if (oe >> (pin - 8)) & 1 and not (out >> pin) & 1 else 1 for pin in (clk, dat)]
        mine = dev.step(*host)
        wire = [h & m for h, m in zip(host, mine)]
        device.levels.append(tuple(wire))
        return dict(zip((clk, dat, *also), wire + wire))
    device.levels = []
    return device
