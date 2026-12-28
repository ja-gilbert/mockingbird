"""The host's side of programs/gamepad.s, and a pad for the tests. Written
by Claude; see docs/ai-use.md.

A pad is a shift register with its parallel inputs on the buttons: a pulse
on LATCH loads them, DATA shows the first, and every rising edge of CLK
shifts the next one out. A pressed button reads 0."""

NES = ["A", "B", "Select", "Start", "Up", "Down", "Left", "Right"]
SNES = ["B", "Y", "Select", "Start", "Up", "Down", "Left", "Right", "A", "X", "L", "R"]


def bits(popped, n):
    """What the host popped for a reading of n bits -> the bits in the
    order they came."""
    assert len(popped) == (n + 7) // 8
    out = [(byte >> k) & 1 for byte in popped[:n // 8] for k in range(7, -1, -1)]
    return out + [(popped[-1] >> k) & 1 for k in range(n % 8 - 1, -1, -1)]


def pressed(popped, names=NES):
    """Popped bytes -> the names of the buttons that are held down."""
    levels = bits(popped, 8 * len(popped))
    return [name for name, level in zip(names, levels) if not level]


def levels(held, names=NES, after=1):
    """Held buttons -> the register's bits; after is what it shifts in."""
    return [0 if name in held else 1 for name in names] + [after] * (-len(names) % 8)


class Pad:
    """A device for clock() or play(): latch and clk are output pins of the
    chip, data an input pin. .state() gives the bits that the next latch
    pulse loads; the register shifts after in behind them. tpd: clocks
    from an edge to the new level on data. .loads counts the latch pulses,
    .latch_high lists their lengths in clocks and .shifts the rising edges
    of clk since the last load."""

    def __init__(self, latch, clk, data, state, after=1, tpd=1):
        self.latch, self.clk, self.data, self.state, self.after, self.tpd = latch, clk, data, state, after, tpd
        self.reg, self.level, self.plan = [], 1, []
        self.was_latch = self.was_clk = 0
        self.loads, self.latch_high, self.shifts, self.rose = 0, [], 0, None

    def __call__(self, t, out, oe):
        latch, clk = (out >> self.latch) & 1, (out >> self.clk) & 1
        if latch:                                       # the register follows its inputs while LATCH is high
            if not self.was_latch:
                self.loads, self.rose, self.shifts = self.loads + 1, t, 0
            self.reg = list(self.state())
            self.plan.append((t + self.tpd, self.reg[0]))
        elif self.was_latch:
            self.latch_high.append(t - self.rose)
        if clk and not self.was_clk and not latch:
            self.reg = self.reg[1:] + [self.after]
            self.shifts += 1
            self.plan.append((t + self.tpd, self.reg[0]))
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was_latch, self.was_clk = latch, clk
        return {self.data: self.level}
