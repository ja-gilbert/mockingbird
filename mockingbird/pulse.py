"""The host's side of programs/pulse_width.s, and an HC-SR04 for the
tests. Written by Claude; see docs/ai-use.md.

The HC-SR04 as its data sheets describe it: a pulse of at least 10 us on
TRIG; the sensor sends eight cycles of 40 kHz and then holds ECHO high
for the time the sound took there and back. The distance in centimetres is
that time in us divided by 58, and the range is 2 to 400 cm: 116 us to
23.2 ms. How long ECHO is with nothing in range is not in them."""

GO = [0]            # what the host pushes for one measurement: any byte


def looks(popped):
    """The two popped bytes -> how many times the program found ECHO high."""
    assert len(popped) == 2
    return popped[0] << 8 | popped[1]


def ticks(n):
    """Looks -> the pulse's width in ticks, from 2 ticks too many to 1
    too few: the program looks every 2 ticks, 2 ticks later than that
    after every 256th look, and its first look is 3 ticks after it saw
    the pulse begin."""
    return 2 * n + 2 * (n // 256) + 2


def centimetres(popped, tick_us=1.0):
    return ticks(looks(popped)) * tick_us / 58


class Ranger:
    """A device for clock() or play(): TRIG is an output pin of the chip,
    ECHO an input pin. us: clocks per microsecond. After a TRIG pulse of
    at least 10 us it waits delay us and holds ECHO high for the width of
    the next entry of widths, in us. .pulses lists the clocks at which
    ECHO rose and fell."""

    def __init__(self, trig, echo, widths, us=50, delay=450):
        self.trig, self.echo, self.widths, self.us, self.delay = trig, echo, list(widths), us, delay
        self.high, self.plan, self.pulses = 0, [], []

    def __call__(self, t, out, oe):
        if (out >> self.trig) & 1:
            self.high += 1
        else:
            if self.high >= 10 * self.us and not self.plan and self.widths:
                self.plan = [(0, round(self.delay * self.us)), (1, round(self.widths.pop(0) * self.us))]
            self.high = 0
        level = 0
        if self.plan:
            level, left = self.plan[0]
            if level and (not self.pulses or len(self.pulses[-1]) == 2):
                self.pulses.append([t])
            self.plan[0] = (level, left - 1)
            if left <= 1:
                self.plan.pop(0)
                if level:
                    self.pulses[-1].append(t + 1)
        return {self.echo: level}
