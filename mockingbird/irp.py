"""The host's side of programs/ir_pattern_tx.s: patterns of units for
RC-5, RC-6 and Sony's SIRC, and a receiver module for the tests; and of
programs/rc5_rx.s, which reads RC-5 frames. Written by Claude; see
docs/ai-use.md.

A unit is the time that all of a protocol's bursts and pauses are whole
multiples of: 889 us in RC-5, 444 us in RC-6, 600 us in SIRC. A pattern is
a list of units, 1 for a burst of the carrier and 0 for a pause."""

RC5_UNIT, RC6_UNIT, SIRC_UNIT = 889.0, 444.4, 600.0     # us
VARIANTS = {"rc5": (234, 29), "rc6": (236, 13), "sirc": (211, 21)}      # CLKDIV and the loop's count
TICKS = {name: 6 * (loop + 1) + 10 for name, (_, loop) in VARIANTS.items()}     # ticks in a unit


def pattern(units):
    """Units -> what the host pushes: their number less one, then the
    units in bytes, the first in the top bit of the first byte."""
    units = list(units)
    assert 1 <= len(units) <= 256
    padded = units + [0] * (-len(units) % 8)
    return [len(units) - 1] + [sum(u << (7 - k) for k, u in enumerate(padded[at:at + 8])) for at in range(0, len(padded), 8)]


def msb(value, n):
    return [(value >> k) & 1 for k in range(n - 1, -1, -1)]


def rc5_units(address, command, toggle=0):
    """14 bits: two start bits, the toggle bit, five of address, six of
    command, the top bit first. A 1 is a pause and a burst, a 0 a burst
    and a pause. A command of 64 to 127 has its seventh bit, inverted, in
    the place of the second start bit, as the extended protocol does."""
    assert 0 <= address < 32 and 0 <= command < 128
    bits = [1, 0 if command & 64 else 1, toggle] + msb(address, 5) + msb(command & 63, 6)
    return [u for bit in bits for u in ((0, 1) if bit else (1, 0))]


def rc5(address, command, toggle=0, total=128):
    """A frame and the pause to the next: 128 units from start to start,
    113.8 ms."""
    units = rc5_units(address, command, toggle)
    return pattern(units + [0] * (total - len(units)))


def rc5_line(address, command, toggle=0, half=8):
    """The output of a receiver module for one frame, a level per tick:
    low for a burst, half ticks to a unit. The first start bit's pause is
    left out: the line is high before the frame anyway."""
    return [1 - u for u in rc5_units(address, command, toggle)[1:] for _ in range(half)]


def rc5_read(popped):
    """Two bytes popped from programs/rc5_rx.s -> (address, command,
    toggle), or None where they are not a whole frame: the first start
    bit is not a 1, or the two 1s of the second byte are not on top of
    six bits. The bytes hold the bits inverted, eight and then six."""
    first, second = popped
    bits = ~(first << 6 | second & 63) & 0x3FFF
    if second >> 6 != 3 or not bits >> 13:
        return None
    return (bits >> 6) & 31, bits & 63 | (0 if (bits >> 12) & 1 else 64), (bits >> 11) & 1


def rc5_frames(popped):
    """Everything popped from programs/rc5_rx.s -> the whole frames in
    it. A frame's second byte has its two top bits set and its first has
    the top bit clear; anything else is what noise left and is passed
    over."""
    out = []
    for first, second in zip(popped, popped[1:]):
        if first < 0x80 and second >= 0xC0 and rc5_read([first, second]):
            out.append(rc5_read([first, second]))
    return out


def rc6_units(address, command, toggle=0, mode=0):
    """Mode 0: a leader of 6 units of burst and 2 of pause, a start bit, 3
    mode bits, the toggle bit at twice the length, 8 bits of address and 8
    of command. A 1 is a burst and a pause, a 0 a pause and a burst."""
    def bit(b, n=1):
        return [1] * n + [0] * n if b else [0] * n + [1] * n
    units = [1] * 6 + [0] * 2 + bit(1)
    for b in msb(mode, 3):
        units += bit(b)
    units += bit(toggle, 2)
    for b in msb(address, 8) + msb(command, 8):
        units += bit(b)
    return units


def rc6(address, command, toggle=0, free=6):
    """A frame and the 6 units that the line has to be free after it."""
    return pattern(rc6_units(address, command, toggle) + [0] * free)


def sirc_units(command, address, address_bits=5):
    """A start burst of 4 units and a pause of 1; then 7 bits of command
    and 5 of address, the low bit first: a burst of 2 units for a 1 and of
    1 for a 0, each with a pause of 1."""
    units = [1] * 4 + [0]
    for b in [(command >> k) & 1 for k in range(7)] + [(address >> k) & 1 for k in range(address_bits)]:
        units += ([1, 1] if b else [1]) + [0]
    return units


def sirc(command, address, total=75):
    """A frame and the pause to the next: 75 units, 45 ms, from start to
    start."""
    units = sirc_units(command, address)
    return pattern(units + [0] * (total - len(units)))


def module(led, hold):
    """What the LED sends, a level per clock -> the output of a receiver
    module: high, and low from the first pulse of a burst until hold
    clocks after its last. Real modules need some periods of the carrier
    to see a burst and some to see its end."""
    out, last = [], None
    for t, level in enumerate(led):
        if level:
            last = t
        out.append(0 if last is not None and t - last <= hold else 1)
    return out


def envelope(led, hold):
    """-> [(1 for a burst or 0 for a pause, its first clock, clocks)],
    from the first burst to the last: a burst from its first pulse to the
    end of its last, with no gap between pulses of more than hold clocks."""
    on = [t for t, level in enumerate(led) if level]
    out, start, last = [], on[0], on[0]
    for t in on[1:]:
        if t - last > hold:
            out += [(1, start, last + 1 - start), (0, last + 1, t - last - 1)]
            start = t
        last = t
    return out + [(1, start, last + 1 - start)]


def units_of(led, hold, unit):
    """The envelope in whole units of unit clocks -> a pattern."""
    out = []
    for level, _, clocks in envelope(led, hold):
        out += [level] * round(clocks / unit)
    return out
