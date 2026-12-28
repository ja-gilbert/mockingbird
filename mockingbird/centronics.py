"""A Centronics printer for the tests of programs/centronics.s. Written by
Claude; see docs/ai-use.md.

The host's side needs no code: it pushes the bytes."""


class Printer:
    """A printer as a device for clock() or play(). strobe: the chip's
    output for STROBE; busy: the chip's input for BUSY; the data lines
    are the pads first to first + 7. The printer takes the byte on the
    lines when STROBE falls, raises BUSY delay clocks later and holds it
    for work clocks (work may be a list, one per byte). .bytes lists what
    it took, .setup, .low and .hold the clocks that the lines were still
    before each strobe, that STROBE was low, and that the lines stayed
    after it rose, .faults every strobe that came while BUSY was high and
    every change of the lines while STROBE was low. STROBE low before
    the program has raised it once is not a strobe."""

    def __init__(self, strobe, busy, first=8, delay=0, work=0, setup=1, low=1, hold=1):
        self.strobe, self.busy, self.first, self.delay, self.work = strobe, busy, first, delay, work
        self.need = (setup, low, hold)
        self.bytes, self.setup, self.low, self.hold, self.faults = [], [], [], [], []
        self.was, self.lines, self.since, self.fell, self.rose, self.high = None, None, 0, None, None, (0, 0)

    def __call__(self, t, out, oe):
        lines = (out >> self.first) & 0xFF if (oe >> (self.first - 8)) & 0xFF == 0xFF else None
        strobe = (out >> self.strobe) & 1
        busy = self.high[0] <= t < self.high[1]
        if lines != self.lines:
            if self.was == 0 and self.fell is not None:
                self.faults.append(f"clock {t}: the lines changed while STROBE was low")
            if self.rose is not None:
                self.hold.append(t - self.rose)
                self.rose = None
            self.lines, self.since = lines, t
        if self.was and not strobe:
            if busy:
                self.faults.append(f"clock {t}: a strobe while BUSY was high")
            if lines is None:
                self.faults.append(f"clock {t}: a strobe with the lines not driven")
            self.bytes.append(lines)
            self.setup.append(t - self.since)
            work = self.work[len(self.bytes) - 1] if isinstance(self.work, (list, tuple)) else self.work
            self.high = (t + self.delay, t + self.delay + work)
            self.fell = t
        if strobe and not self.was and self.fell is not None:
            self.low.append(t - self.fell)
            self.rose = t
        self.was = strobe
        return {self.busy: 1 if busy else 0}

    def short(self):
        """-> the strobes that were shorter than the printer needs."""
        setup, low, hold = self.need
        return [k for k in range(len(self.low)) if self.setup[k] < setup or self.low[k] < low or (k < len(self.hold) and self.hold[k] < hold)]
