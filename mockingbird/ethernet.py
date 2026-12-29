"""10BASE-T by its definitions: a frame with its check sequence, and the line
that carries it, one level per clock. Written by Claude (docs/ai-use.md).
Like uart.py it knows nothing of model.py.

Where the numbers are from. Preamble, start of frame delimiter, order of the
bits, padding, check sequence and the gap: Wikipedia, "Ethernet frame". The
code, low to high for a 1, and the link pulses, 16 ms +- 8 ms apart: the
10BASE-T tutorial and test suite of the UNH InterOperability Laboratory. The
width of a link pulse, 100 ns and at most 200: Wikipedia, "Autonegotiation".
The end of a frame, high for at least 250 ns: the data sheet of TI's DP83848.
And for 4.5 bits at most, from the last rise on: US patent 6,222,852.
All read 2026-12-28. The standard itself, IEEE 802.3, was not read: it is
behind a login."""
import zlib

from . import manchester

PREAMBLE, DELIMITER = [0x55] * 7, 0xD5      # on the line 10101010, seven times, and 10101011
SHORTEST = 60                               # bytes, before the check sequence
HALF_NS = 50                                # half a bit at 10 Mbit/s
IDLE_NS, GAP_NS = 250, 9600                 # high after the last bit, at least; quiet between two frames, at least
IDLE_MOST_NS = 450                          # high at the end of a frame, at most, its last bit's high half counted in
PULSE_NS, PULSE_MS = (100, 200), (8, 24)    # a link pulse: nominal and longest; the time from one to the next, in ms


def frame(to, source, kind, data):
    """The bytes of a frame from the destination address on: data filled up
    with zeros and the check sequence at the end, its low byte first."""
    body = bytes(to) + bytes(source) + kind.to_bytes(2, "big") + bytes(data)
    body += bytes(max(0, SHORTEST - len(body)))
    return body + zlib.crc32(body).to_bytes(4, "little")


def good(data):
    """Whether the last four bytes are the check sequence of the others."""
    return len(data) > 4 and zlib.crc32(bytes(data[:-4])).to_bytes(4, "little") == bytes(data[-4:])


def line(data, half):
    """The levels of a whole transmission up to the end of its last bit, half
    clocks for each half of a bit: preamble, delimiter and these bytes."""
    return manchester.encode(manchester.bits_of([*PREAMBLE, DELIMITER, *data]), half)


def changes(levels, start=0.0, half=HALF_NS, move=lambda n, level: 0.0, idle=300.0):
    """What a receiver sees of line(data, 1): [(ns, level), ...], one for every
    change of a wire that is low before and after. Half a bit takes half ns,
    and the start of idle, high, idle ns. move(n, level) is added to the time
    of the change to this level that begins half bit n: an edge that comes
    early or late."""
    out, now = [], 0
    for n, level in enumerate([*levels, 1]):
        if level != now:
            out.append((start + n * half + move(n, level), level))
            now = level
    return [*out, (start + len(levels) * half + idle, 0)]


def sampled(line, clocks, period):
    """What a chip takes in of such a list: the level at each of its clocks,
    period ns apart, the first at 0."""
    out, level, k = [], 0, 0
    for n in range(clocks):
        while k < len(line) and line[k][0] <= n * period:
            level = line[k][1]
            k += 1
        out.append(level)
    return out
