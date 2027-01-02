"""The two wires of an I2C bus with their faults, and what the bytes of
programs/i2c_line_check.s say about them. Written by Claude; see
docs/ai-use.md. Like i2c.py, nothing here knows about model.py.

Wires holds a voltage for each wire, as a part of VDD. A wire that somebody
pulls low is at 0 at once. Let go, it goes up as 1 - exp(-t / RC), the line of
UM10204 section 7.1. A wire without a pull-up stays where it was left, and one
whose pull-up hangs on a module without power goes down with the same RC. The
inputs switch at one level, which a real pad's data sheet gives as a range, 0.3
to 0.7 VDD (UM10204 table 10)."""
import math

CLOCK_NS = 20
FINE, OPEN, HELD, HIGH, UNPOWERED = "fine", "nobody pulls up", "held low", "stuck high", "pulled down"
SCL_FINE, SDA_FINE = 0xDF, 0xEF                  # the four looks at a right bus, two bits each: SCL, SDA
LIMIT = 255                                      # the count when the wire never came up


class Wires:
    """clock() once per core clock, with what the chip drives on SDA and on
    SCL: 0 low, 1 high, None let go -> the levels (sda, scl) that the chip
    reads. rc: clocks, for both wires or as (sda, scl). faults: one of the
    names above for each. together: the wires touch and are one, with the slower RC. crossed: the targets have
    the two exchanged. Each target has step(sda, scl) -> (pulls SDA, pulls
    SCL), as i2c.Target.

    .sda and .scl list the levels, .moves what bus_times() of
    tests/test_i2c_rise.py takes: for SDA and SCL, (clock, pulled low) at every
    change. .driven_high lists (wire, clock) for every clock in which the chip
    drove a wire high, .fights those in which somebody held it low then."""

    def __init__(self, *targets, rc=0, at=0.5, faults=(FINE, FINE), together=False, crossed=False):
        self.targets, self.at, self.faults, self.together, self.crossed = targets, at, faults, together, crossed
        self.keep = [math.exp(-1 / r) if r else 0.0 for r in (rc if isinstance(rc, tuple) else (rc, rc))]
        if together:
            self.keep = [max(self.keep)] * 2
        self.volts = [0.0 if fault in (HELD, OPEN, UNPOWERED) else 1.0 for fault in faults]
        self.sda, self.scl, self.moves, self.driven_high, self.fights = [], [], ([], []), [], []
        self._pulls = [(False, False)] * len(targets)

    def clock(self, sda, scl):
        now = len(self.sda)
        pulls = [any(p[wire ^ self.crossed] for p in self._pulls) for wire in (0, 1)]
        low = [drive == 0 or pull or fault == HELD for drive, pull, fault in zip((sda, scl), pulls, self.faults)]
        high = [drive == 1 or fault == HIGH for drive, fault in zip((sda, scl), self.faults)]
        self.driven_high += [(wire, now) for wire, drive in enumerate((sda, scl)) if drive == 1]
        if self.together:
            low, high = [any(low)] * 2, [any(high)] * 2
        for wire, fault in enumerate(self.faults):
            if low[wire] and high[wire]:
                self.volts[wire] = 1.0 if fault == HIGH else 0.0     # the short wins against a pad
                self.fights.append((wire, now))
            elif low[wire] or high[wire]:
                self.volts[wire] = float(high[wire])
            elif fault != OPEN:
                end = 0.0 if fault == UNPOWERED else 1.0
                self.volts[wire] = end + (self.volts[wire] - end) * self.keep[wire]
            if low[wire] != (bool(self.moves[wire]) and self.moves[wire][-1][1]):
                self.moves[wire].append((now, low[wire]))
        levels = tuple(int(v >= self.at) for v in self.volts)
        self.sda.append(levels[0])
        self.scl.append(levels[1])
        self._pulls = [target.step(*(levels[::-1] if self.crossed else levels)) for target in self.targets]
        return levels


def looks(byte):
    """The four looks of one byte -> [(scl, sda)]: at rest, with the wire
    pulled low, when it was let go, after the test pulse."""
    return [(byte >> k + 1 & 1, byte >> k & 1) for k in (6, 4, 2, 0)]


def wire(name, byte, count):
    """One wire's two bytes -> what they say, in words. name: "SCL" or "SDA"."""
    mine, other = (0, 1) if name == "SCL" else (1, 0)
    rest, pulled, let_go, pulsed = [(look[mine], look[other]) for look in looks(byte)]
    if pulled[0]:
        return f"{name} stays high when the chip pulls it low: a short to the supply"
    if let_go[0]:
        if not pulled[1] and let_go[1]:
            return f"{name} takes the other wire low with it: the two touch"
        return (f"{name} is high {count - 1} clocks ({(count - 1) * CLOCK_NS} ns) after it is let go"
                + (": too fast for a pull-up; a short to the supply looks like this behind a resistor in series" if count <= 2 else ""))
    if pulsed[0]:
        return f"{name} stays where it is put: no pull-up, or one too weak to lift it in 5 us"
    return f"{name} is pulled low: a short to ground, a device that holds it, or a pull-up on a module without power"


def calls(data):
    """The bytes after the first four -> the 7-bit addresses that answered
    with the wires as they are named, and with the wires exchanged, or None
    for these when the host did not ask for the second list."""
    first = data.index(0)
    assert data[-1] == 0 and data.count(0) in (1, 2), "a 0 ends each list"
    exchanged = [byte >> 1 for byte in data[first + 1:-1]] if data.count(0) == 2 else None
    return [byte >> 1 for byte in data[:first]], exchanged


def first_byte(address=119):
    """What the host pushes to have a list begin at this 7-bit address and go
    down to 8. From an odd byte, or from one below 16, the list never ends."""
    if not 8 <= address <= 119:
        raise ValueError(f"address {address:#04x} is reserved: a list begins at 0x08 to 0x77")
    return address << 1


def report(data):
    """All bytes of one run, or the first four -> lines of text."""
    data = list(data)
    out = [wire("SCL", *data[:2]), wire("SDA", *data[2:4])]
    if (data[0], data[2]) != (SCL_FINE, SDA_FINE):
        return out + ["a wire has a fault: do not call any address"]
    if len(data) > 4:
        named, exchanged = calls(data[4:])
        out.append("answers: " + (" ".join(f"{a:#04x}" for a in named) or "none"))
        if exchanged:
            out.append("answers with the two wires exchanged: " + " ".join(f"{a:#04x}" for a in exchanged))
    return out
