"""The host's side of programs/hx711.s, and an HX711 for the tests.
Written by Claude; see docs/ai-use.md.

The HX711 as its data sheet describes it: DOUT falls when a conversion is
ready; every rising edge of PD_SCK then puts out the next of 24 bits, the
top bit first, at most 0.1 us after the edge; the 25th pulse lets DOUT go
high, and the number of pulses, 25, 26 or 27, sets the input and the gain
of the next conversion. PD_SCK high for 60 us powers the part down."""

GAIN = {("A", 128): 0, ("B", 32): 1, ("A", 64): 2}      # what the host pushes
PULSES = {25: ("A", 128), 26: ("B", 32), 27: ("A", 64)}


def value(popped):
    """Three popped bytes -> the conversion, -8388608 to 8388607."""
    assert len(popped) == 3
    raw = popped[0] << 16 | popped[1] << 8 | popped[2]
    return raw - (1 << 24) if raw & 0x800000 else raw


def values(popped):
    return [value(popped[at:at + 3]) for at in range(0, len(popped) - len(popped) % 3, 3)]


class Converter:
    """A device for clock() or play(): sck is an output pin of the chip,
    dout an input pin. us: clocks in a microsecond. A conversion, the next
    of values, is ready period clocks after the start and after the last
    pulse of the read before; t2 clocks after a rising edge of SCK the
    next bit is on DOUT. .reads lists the pulses of every read that is
    over, .gains what each set for the conversion after it, .high every
    length of SCK high in clocks, .low the shortest low between two
    pulses of a read, .faults what a real part would not take."""

    def __init__(self, sck, dout, values, period=2000, t2=5, us=50):
        self.sck, self.dout, self.todo, self.period, self.t2, self.us = sck, dout, list(values), period, t2, us
        self.reads, self.gains, self.high, self.low, self.faults = [], [], set(), None, []
        self.was, self.level, self.plan = 0, 1, []
        self.due, self.word, self.n, self.rose, self.fell, self.off = period, None, 0, None, None, False

    def __call__(self, t, out, oe):
        sck = (out >> self.sck) & 1
        if self.word is None and t >= self.due and self.todo and not sck:
            if self.n:                                  # the read before is over
                self.reads.append(self.n)
                self.gains.append(PULSES.get(self.n, "not 25, 26 or 27 pulses"))
            self.word, self.n, self.level, self.fell = self.todo.pop(0) & 0xFFFFFF, 0, 0, None
        if sck and not self.was:
            self.rose = t
            if self.fell is not None:
                self.low = t - self.fell if self.low is None else min(self.low, t - self.fell)
            if self.word is None and not self.n:
                self.faults.append(f"a pulse at clock {t} with no conversion ready")
            else:
                self.n += 1
                if self.n <= 24:
                    self.plan.append((t + self.t2, (self.word >> (24 - self.n)) & 1))
                elif self.n == 25:
                    self.plan.append((t + self.t2, 1))
                    self.word = None
                self.due = t + self.period
        if self.was and not sck:
            self.high.add(t - self.rose)
            self.fell = t
        if sck and self.rose is not None and t - self.rose == 60 * self.us and not self.off:
            self.off = True
            self.faults.append(f"SCK high for 60 us at clock {t}: the part powers down")
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was = sck
        return {self.dout: self.level}
