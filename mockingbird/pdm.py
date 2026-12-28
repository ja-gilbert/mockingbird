"""The host's side of programs/pdm_rx.s, and a PDM microphone for the
tests. Written by Claude; see docs/ai-use.md.

A PDM microphone is a one-bit sigma-delta converter: at every clock it
puts out a 1 or a 0, and the share of 1s over some hundred clocks is the
sound pressure. With its select pin at ground it drives its bit while the
clock is low and lets the line go while the clock is high."""

import math


def modulate(samples):
    """Levels from -1 to 1, one for every clock -> the bits of a
    first-order sigma-delta modulator."""
    bits, total = [], 0.0
    for level in samples:
        bit = 1 if total >= 0 else 0
        total += level - (1.0 if bit else -1.0)
        bits.append(bit)
    return bits


def tone(n, hertz, clock_hz=50e6 / 48, level=0.5):
    """n clocks of a sine at the program's clock of 1.0417 MHz."""
    return [level * math.sin(2 * math.pi * hertz * k / clock_hz) for k in range(n)]


def bits(popped):
    """Popped bytes -> the bits in the order the microphone sent them."""
    return [(byte >> k) & 1 for byte in popped for k in range(7, -1, -1)]


def samples(stream, down=64):
    """The host's part: the bits through three running sums and three
    differences down bits apart (a CIC filter of the third order), one
    sample out for every down bits, scaled to -1..1."""
    a = b = c = 0
    sums = []
    for k, bit in enumerate(stream):
        a += 2 * bit - 1
        b += a
        c += b
        if k % down == down - 1:
            sums.append(c)
    out, d1, d2, d3 = [], 0, 0, 0
    for value in sums:
        e1 = value - d1
        e2 = e1 - d2
        e3 = e2 - d3
        d1, d2, d3 = value, e1, e2
        out.append(e3 / down ** 3)
    return out[3:]


class Microphone:
    """A device for clock() or play(): clk is an output pin of the chip,
    dat an input pin. After every falling edge of the clock it puts the
    next of bits on dat, from valid clocks after that edge until the
    clock rises, or until gone clocks after the falling edge if that is
    given. For the rest of the time dat is the inverse of the bit, as a
    second microphone on the other half of the clock would make it.
    .sent counts the bits given out."""

    def __init__(self, clk, dat, bits, valid=1, gone=None):
        self.clk, self.dat, self.bits, self.valid, self.gone = clk, dat, list(bits), valid, gone
        self.was, self.sent, self.bit, self.fell = 1, 0, 0, None

    def __call__(self, t, out, oe):
        clk = (out >> self.clk) & 1
        if self.was and not clk:
            self.bit = self.bits[self.sent] if self.sent < len(self.bits) else 0
            self.sent += 1
            self.fell = t
        self.was = clk
        since = None if self.fell is None else t - self.fell
        on = since is not None and since >= self.valid and (not clk if self.gone is None else since < self.gone)
        return {self.dat: self.bit if on else 1 - self.bit}
