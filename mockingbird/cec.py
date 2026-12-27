"""The host's side of programs/cec_tx.s, and a CEC bus with a follower
for the tests. Written by Claude; see docs/ai-use.md.

Times in ms, as the HDMI specification's CEC supplement gives them: a
start bit is low for 3.5 to 3.9 of 4.3 to 4.7; a bit lasts 2.05 to 2.75
and is low for 0.4 to 0.8 if it is a 1 and for 1.3 to 1.7 if it is a 0;
the line is looked at 0.85 to 1.25 after the bit began."""

START_LOW, START, ONE_LOW, ZERO_LOW, BIT = (3.5, 3.9), (4.3, 4.7), (0.4, 0.8), (1.3, 1.7), (2.05, 2.75)
BROADCAST = 15


LAST, MORE, MORE_TO_ALL = 0x00, 0xFF, 0xFE      # the control byte of a block


def message(initiator, destination, *data):
    """-> what the host pushes: for every block a control byte and its
    byte. The first block is the header, the two addresses."""
    blocks = [initiator << 4 | destination, *data]
    more = MORE_TO_ALL if destination == BROADCAST else MORE
    return [x for k, byte in enumerate(blocks) for x in (LAST if k == len(blocks) - 1 else more, byte)]


def sent(popped, pushed):
    """The bytes popped for a message and the bytes pushed for it -> True
    if every block was sent and taken: each acknowledge bit 0 in a message
    to one follower, 1 in a message to all. False with fewer bytes popped
    than blocks pushed means that the program has stopped and waits for a
    clear."""
    want = 1 if pushed[1] & 15 == BROADCAST else 0
    return len(popped) == len(pushed) // 2 and all(byte == want for byte in popped)


class Bus:
    """The CEC line as a device for clock() or play(): pin is the chip's
    bidirectional pad. The line is low while the chip drives its pad low,
    while the follower acknowledges, or where other, a list of levels by
    clock, is 0. ms: clocks in a millisecond. The follower has the logical
    address address: it reads every message by the bus's times, and for a
    message to its address it holds the line low in the acknowledge bit
    until hold ms after that bit began; with refuse it does that in a
    message to all, from the block of that number on, and in no other.
    .messages lists the blocks' bytes of every message, whole or not, .cuts the number of bits of each that
    stopped before its last block, .faults every time outside the bus's
    limits, .starts the clock of every start bit and .line the levels."""

    def __init__(self, pin, address, ms, hold=1.5, other=(), refuse=None):
        self.pin, self.address, self.ms, self.hold, self.other, self.refuse = pin, address, ms, hold, other, refuse
        self.messages, self.faults, self.starts, self.line, self.cuts = [], [], [], [], []
        self.was, self.fell, self.until, self.bits, self.mine = 1, None, -1, None, False

    def refused(self):
        return self.refuse is not None and self.messages[-1][0] & 15 == BROADCAST and len(self.bits) // 10 >= self.refuse

    def within(self, clocks, limits):
        return limits[0] * self.ms <= clocks <= limits[1] * self.ms

    def __call__(self, t, out, oe):
        chip = (oe >> (self.pin - 8)) & 1 and not (out >> self.pin) & 1
        other = t < len(self.other) and not self.other[t]
        line = 0 if chip or other or t < self.until else 1
        if self.was and not line:                               # a bit begins
            if self.fell is not None and self.bits is not None:
                first = self.bits == []
                if not first and t - self.fell > BIT[1] * self.ms:
                    self.cuts.append(len(self.bits))            # the message stopped before its last block
                    self.bits = None
                elif not self.within(t - self.fell, START if first else BIT):
                    self.faults.append(f"clock {t}: a {'start bit' if first else 'bit'} of {(t - self.fell) / self.ms:.3f} ms")
            self.fell = t
            if self.bits is not None and len(self.bits) % 10 == 9 and (self.mine or self.refused()):
                self.until = t + round(self.hold * self.ms)     # the acknowledge bit of a block for this follower
        if line and not self.was and self.fell is not None:     # and its low time is over
            low = t - self.fell
            if self.within(low, START_LOW):
                self.starts.append(self.fell)
                self.bits, self.mine = [], False
                self.messages.append([])
            elif self.bits is None:
                self.faults.append(f"clock {t}: low for {low / self.ms:.3f} ms with no start bit before it")
            elif self.within(low, ONE_LOW) or self.within(low, ZERO_LOW):
                self.bits.append(1 if self.within(low, ONE_LOW) else 0)
                n = len(self.bits)
                if n % 10 == 8:
                    byte = sum(b << (7 - k) for k, b in enumerate(self.bits[-8:]))
                    self.messages[-1].append(byte)
                    if n == 8:
                        self.mine = byte & 15 == self.address
                if n % 10 == 0 and self.bits[-2]:               # the block with EOM is over
                    self.bits = None
            else:
                self.faults.append(f"clock {t}: low for {low / self.ms:.3f} ms, which is no bit")
                self.bits = None
        self.was = line
        self.line.append(line)
        return {self.pin: line}
