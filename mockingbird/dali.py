"""DALI forward frames for programs/dali_tx.s. Written by Claude; see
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
