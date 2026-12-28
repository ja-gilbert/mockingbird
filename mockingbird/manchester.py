"""Manchester coding on a waveform with one level per clock. Written by
Claude (docs/ai-use.md). IEEE 802.3 convention: a 1 is low for half a bit
and then high, a 0 is high and then low. Like uart.py it knows nothing of
model.py."""


def bits_of(data, msb_first=False):
    """The bits of these bytes in the order they go on the line."""
    order = range(7, -1, -1) if msb_first else range(8)
    return [byte >> k & 1 for byte in data for k in order]


def encode(bits, half):
    """-> levels, half clocks for each half of a bit."""
    return [level for bit in bits for level in [1 - bit] * half + [bit] * half]


def decode(levels, half, idle=0):
    """The frames on a line that idles at idle -> [(first clock, [bits])].
    A frame begins at the first level that is not idle. Strict: each half
    bit is read in its middle and the two halves of a bit have to differ;
    a frame ends where they do not, and what follows up to the next idle
    stretch of two bits is skipped."""
    frames, t, n = [], 0, len(levels)
    while t < n:
        if levels[t] == idle:
            t += 1
            continue
        first, bits = t, []
        if idle == 0:                       # the frame began half a bit earlier, with the low half of a 1
            first = t - half
        t = first
        while t + 2 * half <= n:
            a, b = levels[t + half // 2], levels[t + half + half // 2]
            if a == b:
                break
            bits.append(b)
            t += 2 * half
        frames.append((first, bits))
        quiet = 0
        while t < n and quiet < 4 * half:   # to the next idle stretch
            quiet = quiet + 1 if levels[t] == idle else 0
            t += 1
    return frames
