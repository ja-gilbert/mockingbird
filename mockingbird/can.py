"""CAN 2.0A frames, bit by bit, and a node for the tests. Written by Claude
(docs/ai-use.md). Like uart.py it knows nothing of model.py.

A frame here has an 11-bit identifier. On the bus a 0 is dominant and a 1
recessive. The CRC is CRC-15/CAN, polynomial 0x4599, over the bits from the
start bit to the last data bit; tests/test_can.py holds its check value.
Between the start bit and the last CRC bit a sender puts the other level
after five equal bits, the stuff bit.
"""


def crc15(bits):
    """The 15 CRC bits of these bits, first on the bus first."""
    crc = 0
    for bit in bits:
        top = (crc >> 14) & 1
        crc = (crc << 1) & 0x7FFF
        if bit ^ top:
            crc ^= 0x4599
    return [(crc >> k) & 1 for k in range(14, -1, -1)]


def fields(ident, data, rtr=0):
    """Start bit to the last CRC bit, before stuffing: start, 11 identifier
    bits, RTR, IDE 0, r0 0, four bits of length, the data bytes highest bit
    first, the CRC. A remote frame (rtr=1) carries the length and no data."""
    bits = [0] + [(ident >> k) & 1 for k in range(10, -1, -1)] + [rtr, 0, 0] + [(len(data) >> k) & 1 for k in range(3, -1, -1)]
    if not rtr:
        for byte in data:
            bits += [(byte >> k) & 1 for k in range(7, -1, -1)]
    return bits + crc15(bits)


def stuff(bits):
    """With the stuff bits put in."""
    out, run, last = [], 0, None
    for bit in bits:
        out.append(bit)
        run = run + 1 if bit == last else 1
        last = bit
        if run == 5:
            out.append(1 - bit)
            last, run = 1 - bit, 1
    return out


def on_bus(ident, data, ack=True, rtr=0):
    """Every bit of the frame as it is on the bus: stuffed, then the CRC
    delimiter, the ACK slot, the ACK delimiter and seven bits of end of
    frame."""
    return stuff(fields(ident, data, rtr)) + [1, 0 if ack else 1, 1] + [1] * 7


def for_fifo(ident, data, rtr=0):
    """What the host pushes for programs/can_tx.s: the bits after the start
    bit up to the last CRC bit and the CRC delimiter, seven to a byte from
    bit 7 down with a 1 below them, then 0x00."""
    bits = fields(ident, data, rtr)[1:] + [1]
    out = []
    for k in range(0, len(bits), 7):
        part = bits[k:k + 7] + [1]
        out.append(sum(bit << (7 - i) for i, bit in enumerate(part)))
    return out + [0]


def from_fifo(popped):
    """What programs/can_rx.s pushed -> [[the bits of a frame as they were on
    the bus]]: whole bytes, the first bit highest. 0xFF ends a frame: it
    stands for eight recessive bits in a row, which no frame has inside.
    The bits between the last whole byte and that point, seven at most and
    all 1, are not pushed apart from it, so a frame here ends in eight 1s."""
    frames, bits = [], []
    for byte in popped:
        if byte == 0xFF:
            frames.append(bits + [1] * 8)
            bits = []
        else:
            bits += [(byte >> k) & 1 for k in range(7, -1, -1)]
    return frames


def parse(bits):
    """The bits of a frame as they were on the bus, from the start bit on,
    as the host of a listener reads them -> dict(ident, rtr, data, crc_ok,
    ack), or None when they are no whole frame: a stuff error, a dominant
    IDE bit, a dominant CRC delimiter, or too few bits. ack is True when
    the ACK slot is there and dominant."""
    plain, run, last, need = [], 0, None, None
    for k, bit in enumerate(bits):
        if run == 5:
            if bit == last:
                return None
            last, run = bit, 1
        else:
            plain.append(bit)
            run = run + 1 if bit == last else 1
            last = bit
            if len(plain) == 19:
                if plain[0] or plain[13]:
                    return None
                dlc = min(8, sum(b << (3 - i) for i, b in enumerate(plain[15:19])))
                need = 19 + (0 if plain[12] else 8 * dlc) + 15
        if len(plain) == need and run != 5:
            rest = bits[k + 1:]
            if rest[0:1] != [1]:
                return None
            body, crc = plain[:-15], plain[-15:]
            data = [sum(b << (7 - i) for i, b in enumerate(body[19 + 8 * j:27 + 8 * j])) for j in range((len(body) - 19) // 8)]
            return dict(ident=sum(b << (10 - i) for i, b in enumerate(plain[1:12])), rtr=plain[12], data=data,
                        crc_ok=crc15(body) == crc, ack=rest[1:2] == [0])
    return None


class Node:
    """A CAN node for the tests, one step a clock. It hears every frame on
    the bus, checks stuffing, form and CRC, and acknowledges a frame only
    when its CRC is right. It can send frames of its own, with arbitration.
    It syncs on every edge from recessive to dominant and reads a bit at
    sample (0.75 of the bit unless said). It sends no error frames.

    step(bus) takes the level of the bus in this clock and returns what the
    node drives in the next: 1 lets the bus go, 0 pulls it dominant.
    .frames lists what it heard: dict(ident, rtr, data, crc_ok, ack), where
    ack says that somebody, this node included, pulled the ACK slot.
    .sent lists (ident, data, "acked" or "not acked") and .lost the frames
    it gave up as (ident, bit index); a lost frame is sent again when the bus
    is free. .errors lists (clock, text)."""

    def __init__(self, bit=50, sample=0.75, ack=True, gap=None):
        self.bit, self.at, self.ack = bit, int(bit * sample), ack
        self.gap = 11 * bit if gap is None else gap     # clocks of free bus before it sends
        self.frames, self.sent, self.lost, self.errors, self.queue = [], [], [], [], []
        self.clock, self.rec, self.was, self.state, self.t, self.out = 0, 0, 1, "idle", 0, 1
        self.pull = None

    def send(self, ident, data):
        self.queue.append((ident, data))

    def step(self, bus):
        self.clock += 1
        fell = self.was == 1 and bus == 0
        if self.state == "idle":
            if fell and self.rec >= 6 * self.bit:
                self.state, self.t = "rx", 0
                self.plain, self.run, self.last, self.need, self.phase, self.n = [], 0, None, 19, "data", 0
            elif self.queue and self.rec >= self.gap and bus:
                self.state, self.t, self.k = "tx", 0, 0
                self.bits = on_bus(*self.queue[0], ack=False)
                self.slot = len(stuff(fields(*self.queue[0]))) + 1
                self.out, self.acked = self.bits[0], False
                self.rec, self.was = 0, bus
                return self.out
        elif self.state == "rx":
            if fell:
                self.t = 0
            if self.t == self.at:
                self._bit(bus)
            self.t += 1
            if self.t >= self.bit:
                self.t = 0
                if self.pull is not None:
                    self.out, self.pull = self.pull, 1 if self.pull == 0 else None
        elif self.state == "tx":
            if self.t == self.at and self.bits[self.k] == 1 and bus == 0:
                if self.k == self.slot:
                    self.acked = True
                else:
                    self.lost.append((self.queue[0][0], self.k))
                    self.state, self.out = "idle", 1
            self.t += 1
            if self.state == "tx" and self.t >= self.bit:
                self.t, self.k = 0, self.k + 1
                if self.k == len(self.bits):
                    self.sent.append((*self.queue.pop(0), "acked" if self.acked else "not acked"))
                    self.state, self.out = "idle", 1
                else:
                    self.out = self.bits[self.k]
        self.rec = self.rec + 1 if bus else 0
        self.was = bus
        return self.out

    def _fail(self, text):
        self.errors.append((self.clock, text))
        self.state, self.out, self.pull = "idle", 1, None

    def _bit(self, b):
        if self.phase == "data":
            if self.run == 5:
                if b == self.last:
                    return self._fail(f"six equal bits after {len(self.plain)} bits of the frame: a stuff error")
                self.last, self.run = b, 1
            else:
                self.plain.append(b)
                self.run = self.run + 1 if b == self.last else 1
                self.last = b
                if len(self.plain) == 19:
                    dlc = min(8, sum(x << (3 - i) for i, x in enumerate(self.plain[15:19])))
                    self.need = 19 + (0 if self.plain[12] else 8 * dlc) + 15
            if len(self.plain) == self.need and self.run != 5:
                self.phase = "delim"
        elif self.phase == "delim":
            if not b:
                return self._fail("the CRC delimiter is dominant: a form error")
            body, crc = self.plain[:-15], self.plain[-15:]
            self.crc_ok = crc15(body) == crc
            self.phase = "ack"
            if self.crc_ok and self.ack:
                self.pull = 0
        elif self.phase == "ack":
            self.seen, self.phase, self.n = b == 0, "eof", 0
        elif self.phase == "eof":
            if not b:
                return self._fail(f"bit {self.n} after the ACK slot is dominant: a form error")
            self.n += 1
            if self.n == 8:
                p = self.plain
                dlc = min(8, sum(x << (3 - i) for i, x in enumerate(p[15:19])))
                data = [] if p[12] else [sum(x << (7 - i) for i, x in enumerate(p[19 + 8 * j:27 + 8 * j])) for j in range(dlc)]
                self.frames.append(dict(ident=sum(x << (10 - i) for i, x in enumerate(p[1:12])), rtr=p[12], data=data,
                                        crc_ok=self.crc_ok, ack=self.seen))
                self.state = "idle"
