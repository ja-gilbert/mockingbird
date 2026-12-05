"""SPI mode 0 decoder working from per-clock samples of CS, SCK, MOSI and MISO.
Like uart.py it knows nothing about model.py, so the RTL and the model are both
checked against the protocol, not only against each other. Controller is the
other end of the bus for a target program: it makes those samples."""


class Controller:
    """A simulated mode-0 controller: the levels it drives on CS, SCK and MOSI,
    one entry per core clock, and what it reads back from MISO. It never waits
    for the target.

    half is the SCK half period in clocks. A frame starts with CS falling and
    the first MOSI bit on the line, one full SCK period before the first rising
    edge. MOSI changes when SCK falls, or sooner when a frame asks for it. CS
    rises half a period after the last falling edge and stays high for at
    least one period."""

    def __init__(self, half):
        self.half = half
        self.cs, self.sck, self.mosi = [], [], []
        self.rises = []                                    # per frame: the clock of every rising SCK edge
        self.idle(2 * half)

    def _hold(self, clocks, cs, sck, mosi):
        self.cs += [cs] * clocks
        self.sck += [sck] * clocks
        self.mosi += [mosi] * clocks

    def idle(self, clocks):
        """CS high for this many more clocks."""
        self._hold(clocks, 1, 0, 0)
        return self

    def frame(self, data, bits=None, gap=0, extra=None, early=0):
        """One frame that sends these bytes, MSB first. bits cuts the frame off
        after that many clocks. gap is extra SCK-low time before every byte but
        the first. extra(k) -> (low, high) is a clock that pauses: clocks added
        to the low time before rising edge k of the frame and to the high time
        after it. early is a margin test: MOSI lets go of each bit that many
        clocks before SCK falls and carries the opposite level up to the edge,
        so a target that reads MOSI that late gets every bit wrong."""
        h, rises = self.half, []
        assert 0 <= early < h, "MOSI has to hold a bit for at least one clock after the rising edge"
        stream = [(byte >> (7 - k)) & 1 for byte in data for k in range(8)][:bits]
        for k, bit in enumerate(stream):
            low, high = extra(k) if extra else (0, 0)
            self._hold(h + low + (h if k == 0 else gap if k % 8 == 0 else 0), 0, 0, bit)
            rises.append(len(self.cs))
            self._hold(h + high - early, 0, 1, bit)
            self._hold(early, 0, 1, bit ^ 1)
        self._hold(h, 0, 0, stream[-1])                    # the last falling edge, then CS hold
        self.rises.append(rises)
        return self.idle(2 * h)

    def read(self, miso):
        """-> one list of bytes per frame, MSB first, from a MISO trace with the
        same clock numbering: the level on the clock before each rising SCK
        edge, so a bit that only arrives with the edge is not read. Bits after
        a frame's last whole byte are left out."""
        return [[sum(miso[r - 1] << (7 - k) for k, r in enumerate(rises[n:n + 8]))
                 for n in range(0, len(rises) - 7, 8)] for rises in self.rises]


def decode(cs, sck, mosi, miso, mode=0):
    """-> [(mosi_bytes, miso_bytes), ...], one pair per CS-low frame, MSB first.
    mode is the SPI mode 0..3 (CPOL = mode >> 1, CPHA = mode & 1): both data
    lines are sampled at the leading SCK edge when CPHA = 0 and at the trailing
    edge when CPHA = 1. Raises on a partial byte, and when SCK does not idle at
    the level the mode requires."""
    cpol = mode >> 1
    rising = cpol == (mode & 1)                        # modes 0 and 3 sample on the rising edge
    frames, bits = [], None
    for i in range(1, len(cs)):
        if cs[i]:
            if bits is not None:                       # CS rose: the frame is over
                if len(bits) % 8:
                    raise ValueError(f"{len(bits)} bits in the frame ending at clock {i}")
                frames.append(tuple(
                    [sum(b[line] << (7 - k) for k, b in enumerate(bits[n:n + 8]))
                     for n in range(0, len(bits), 8)] for line in (0, 1)))
                bits = None
        elif cs[i - 1]:                                # CS fell: a frame starts
            if sck[i] != cpol:
                raise ValueError(f"SCK is {sck[i]} when CS falls at clock {i}; mode {mode} idles at {cpol}")
            bits = []
        elif bits is not None and sck[i] != sck[i - 1] and bool(sck[i]) == rising:
            bits.append((mosi[i], miso[i]))
    return frames
