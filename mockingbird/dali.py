"""DALI frames for programs/dali_tx.s and programs/dali_query.s, and a
simulated control gear for the tests. Written by Claude; see
docs/ai-use.md.

A forward frame is two bytes. The address byte: 0AAAAAAS for a short
address 0 to 63, 100AAAAS for a group 0 to 15, 1111111S for a broadcast.
S = 0: the second byte is a light level, 0 to 254 (direct arc power). S =
1: the second byte is the number of a command.
"""

HALF = 8                        # ticks in half a bit


def short(address):
    assert 0 <= address <= 63
    return address << 1


def group(number):
    assert 0 <= number <= 15
    return 0x80 | number << 1


BROADCAST = 0xFE


def level(address_byte, value):
    """Direct arc power: the light level for these control gears."""
    assert 0 <= value <= 254
    return [address_byte & 0xFE, value]


def command(address_byte, number):
    assert 0 <= number <= 255
    return [address_byte | 1, number]


def halves(frame):
    """The line of one frame as a list of half-bit levels: the start bit,
    a 1, then sixteen bits, top bit first; a 1 is low then high."""
    first, second = frame
    out = [0, 1]
    for k in range(15, -1, -1):
        out += [0, 1] if ((first << 8 | second) >> k) & 1 else [1, 0]
    return out


def line(frame, half):
    """-> a level per clock for one frame, half clocks to a half bit."""
    return [level for level in halves(frame) for _ in range(half)]


def read(tx, half):
    """A line, a level per clock -> [(first byte, second byte)]. The line
    is looked at in the middle of every half bit from each start bit's
    falling edge; a bit whose two halves are equal is an error."""
    frames, t = [], 0
    while True:
        try:
            t = tx.index(0, t)
        except ValueError:
            return frames
        if t + 34 * half > len(tx):
            return frames
        levels = [tx[t + k * half + half // 2] for k in range(34)]
        assert levels[:2] == [0, 1], f"no start bit at clock {t}"
        value = 0
        for k in range(1, 17):
            a, b = levels[2 * k], levels[2 * k + 1]
            assert a != b, f"bit {k} of the frame at clock {t} has no edge in its middle"
            value = value << 1 | b
        frames.append((value >> 8, value & 0xFF))
        t += 34 * half
        assert all(tx[t + half // 2:t + 4 * half]), f"the line is not high for two bit times after the frame at clock {t}"


# ---- the answers, for programs/dali_query.s

ANSWER, NONE, BROKEN = 0, 8, 9  # the mark that follows each answer byte


def answers(popped):
    """The bytes popped from programs/dali_query.s -> for each frame the
    answer byte, None for no answer, or "broken"."""
    assert len(popped) % 2 == 0, "an answer is two bytes"
    out = []
    for value, mark in zip(popped[0::2], popped[1::2]):
        assert mark in (ANSWER, NONE, BROKEN), f"mark {mark}"
        out.append(value if mark == ANSWER else None if mark == NONE else "broken")
    return out


def backward(value):
    """The half-bit levels of a backward frame: a start bit and eight
    bits, top bit first."""
    out = [0, 1]
    for k in range(7, -1, -1):
        out += [0, 1] if (value >> k) & 1 else [1, 0]
    return out


class Gear:
    """A bus with control gear on it, as a device for bench.Run.clock and
    test/play.py. The bus is low while the controller's TX is low or the
    gear pulls it low, and the controller's RX is the bus.

    The gear reads every forward frame off the bus by itself, in the
    middle of each half bit, half clocks long. answer(first, second) says
    what follows: None for nothing, a byte for a backward frame, or a
    list of half-bit levels put on the bus as they are. The answer begins
    settle clocks after the forward frame's last bit and its half bits
    are gear_half clocks long. RX is the bus delay clocks ago.

    .wire is the bus on every clock, .frames the forward frames read and
    .sent the clock at which each answer began."""

    def __init__(self, tx, rx, half, answer, settle=None, gear_half=None, delay=0):
        self.tx, self.rx, self.half, self.answer, self.delay = tx, rx, half, answer, delay
        self.settle = 11 * half if settle is None else settle
        self.gear_half = gear_half or half
        self.wire, self.frames, self.sent, self.high = [], [], [], 0
        self.begin = None       # the clock of a forward frame's first edge
        self.pull = {}          # clock -> the level the gear puts on the bus

    def __call__(self, t, out, oe):
        own = self.pull.get(len(self.wire), 1)
        level = (out >> self.tx) & 1 & own
        self.wire.append(level)
        now = len(self.wire) - 1
        if self.begin is None:
            if level == 0 and own == 1 and self.high >= 4 * self.half:
                self.begin = now
        elif now == self.begin + 34 * self.half:
            middle = self.begin + self.half // 2
            levels = [self.wire[middle + k * self.half] for k in range(34)]
            value, good = 0, levels[:2] == [0, 1]
            for k in range(1, 17):
                good = good and levels[2 * k] != levels[2 * k + 1]
                value = value << 1 | levels[2 * k + 1]
            self.begin = None
            if good:
                self.frames.append((value >> 8, value & 0xFF))
                reply = self.answer(value >> 8, value & 0xFF)
                if reply is not None:
                    halves = reply if isinstance(reply, list) else backward(reply)
                    start = now + self.settle
                    self.sent.append(start)
                    for k, bit in enumerate(halves):
                        for c in range(self.gear_half):
                            self.pull[start + k * self.gear_half + c] = bit
        self.high = self.high + 1 if level else 0
        return {self.rx: self.wire[-1 - self.delay] if len(self.wire) > self.delay else 1}
