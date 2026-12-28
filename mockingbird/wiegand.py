"""Wiegand frames for programs/wiegand_tx.s and programs/wiegand_rx.s.
Written by Claude; see docs/ai-use.md.

The common frame has 26 bits: an even parity bit over the 12 bits that
follow it, 8 bits of facility code, 16 bits of card number, and an odd
parity bit over the 12 bits before it.
"""


def frame26(facility, card):
    """-> the 26 bits as a string of 0s and 1s."""
    assert 0 <= facility <= 255 and 0 <= card <= 65535
    data = f"{facility:08b}{card:016b}"
    return str(data[:12].count("1") % 2) + data + str(1 - data[12:].count("1") % 2)


def parse26(bits):
    """-> (facility, card, both parity bits right)"""
    assert len(bits) == 26
    data = bits[1:25]
    right = int(bits[0]) == data[:12].count("1") % 2 and int(bits[25]) == 1 - data[12:].count("1") % 2
    return int(data[:8], 2), int(data[8:], 2), right


def fifo(bits):
    """What the host pushes into wiegand_tx.s for these bits: their
    number - 1 and the bytes, the last one filled up with 0s."""
    assert 1 <= len(bits) <= 256
    padded = bits + "0" * (-len(bits) % 8)
    return [len(bits) - 1] + [int(padded[k:k + 8], 2) for k in range(0, len(padded), 8)]


def bits(popped):
    """The bits of the bytes that wiegand_rx.s pushed; a 3, both lines low
    at once, is a '?'."""
    return "".join({1: "0", 2: "1"}.get(byte, "?") for byte in popped)


def read(d0, d1):
    """The two lines, a level per clock -> [(clock, bit, clocks low)], one
    entry for every pulse. Both lines low at once is an error."""
    got, low = [], None
    for t, (a, b) in enumerate(zip(d0, d1)):
        assert a or b, f"both lines are low at clock {t}"
        if low is None and not (a and b):
            low = (t, "1" if a else "0")
        elif low is not None and a and b:
            got.append((low[0], low[1], t - low[0]))
            low = None
    return got


def lines(bits, low, period, lead=0, tail=0):
    """A sender for the receiver's tests: every bit is a pulse of low
    clocks on its line at the start of a period -> (d0, d1)"""
    d0, d1 = [1] * lead, [1] * lead
    for bit in bits:
        d0 += ([1] if bit == "1" else [0]) * low + [1] * (period - low)
        d1 += ([0] if bit == "1" else [1]) * low + [1] * (period - low)
    return d0 + [1] * tail, d1 + [1] * tail
