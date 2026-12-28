"""The host's side of programs/dht22.s, and a sensor for the tests. Written
by Claude; see docs/ai-use.md.

The AM2302 (DHT22) as Aosong's data sheet describes it. One open-drain
wire with a pull-up. The host pulls it low for at least 1 ms and lets go;
20 to 40 us later the sensor pulls low for 80 us, lets go for 80 us, and
sends 40 bits, each 50 us low and then high for 26 to 28 us for a 0 or 70
us for a 1; after the last bit it pulls low for 50 us more. The bytes are
the humidity and the temperature, each 16 bits in tenths with the high
byte first, bit 15 of the temperature set for below zero, and the low
byte of the sum of those four."""

GO = [0]            # what the host pushes for one reading: any byte


def frame(humidity, temperature):
    """Percent and degrees Celsius -> the five bytes the sensor sends."""
    h, t = round(humidity * 10), round(abs(temperature) * 10) | (0x8000 if temperature < 0 else 0)
    four = [h >> 8, h & 0xFF, t >> 8, t & 0xFF]
    return four + [sum(four) & 0xFF]


def parse(data):
    """Five bytes -> (humidity, temperature, checksum right)."""
    assert len(data) == 5
    h, t = data[0] << 8 | data[1], data[2] << 8 | data[3]
    return h / 10, (-1 if t & 0x8000 else 1) * (t & 0x7FFF) / 10, sum(data[:4]) & 0xFF == data[4]


class Sensor:
    """A device for clock() or play(): the sensor on the wire of one uio
    pad. us: clocks per microsecond. The times are in us and are the data
    sheet's typical ones unless given: the start it accepts, the wait
    before its answer, the answer's low and high, a bit's low, the high of
    a 0 and of a 1, and how long the wire takes to read high after it is
    let go. .wire is the wire's level after every clock; .readings counts
    the answers it began."""

    def __init__(self, pin, data, us=50, start=800, wait=30, answer=(80, 80), low=50, zero=26, one=70, rise=0):
        self.pin, self.data, self.us, self.start, self.rise = pin, list(data), us, start, rise
        self.times = (wait, answer, low, zero, one)
        self.wire, self.readings = [], 0
        self.held, self.plan, self.released = 0, [], 0

    def schedule(self):
        wait, answer, low, zero, one = self.times
        plan = [(1, wait), (0, answer[0]), (1, answer[1])]
        for byte in self.data:
            for k in range(7, -1, -1):
                plan += [(0, low), (1, one if (byte >> k) & 1 else zero)]
        return [(level, round(us * self.us)) for level, us in plan + [(0, low)]]

    def __call__(self, t, out, oe):
        host_low = bool((oe >> (self.pin - 8)) & 1) and not (out >> self.pin) & 1
        if host_low:
            self.held, self.released = self.held + 1, 0
        else:
            if self.held >= self.start * self.us and not self.plan:
                self.plan, self.readings = self.schedule(), self.readings + 1
            self.held, self.released = 0, self.released + 1
        level = 1
        if self.plan and not host_low:
            level, left = self.plan[0]
            self.plan[0] = (level, left - 1)
            if left <= 1:
                self.plan.pop(0)
        if host_low or self.released <= self.rise * self.us:
            level = 0
        self.wire.append(level)
        return {self.pin: level}
