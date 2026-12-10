"""I2C pieces working from per-clock samples of the SDA and SCL lines: a decoder,
and an open-drain bus with an optional target device for tests. Like uart.py,
nothing here knows about model.py."""


def _byte(bits):
    return sum(b << (7 - k) for k, b in enumerate(bits))


def decode(sda, scl):
    """-> [[(byte, acked), ...], ...], one list per START..STOP transaction (a
    repeated START also ends one). SDA is sampled at each SCL rising edge, MSB
    first; every ninth bit is the ACK (low = acked). Raises on a partial byte,
    and when the trace ends with a START still open: no STOP came after it."""
    out, bits, fresh = [], None, False

    def close(i):
        if len(bits) % 9:
            raise ValueError(f"transaction ends after {len(bits)} bits at clock {i}")
        if bits:
            out.append([(_byte(bits[n:n + 8]), not bits[n + 8]) for n in range(0, len(bits), 9)])

    for i in range(1, len(sda)):
        if not scl[i]:
            fresh = False
        elif not scl[i - 1]:                           # SCL rose: a data bit, unless...
            if bits is not None:
                bits.append(sda[i])
                fresh = True
        elif sda[i] != sda[i - 1]:                     # ...SDA moves while SCL stays high
            if fresh:
                bits.pop()                             # that rise set up this START or STOP
                fresh = False
            if bits is not None:
                close(i)
            bits = None if sda[i] else []              # rising = STOP, falling = START
    if bits is not None:
        raise ValueError(f"the trace ends {len(bits)} bits into a transaction: a START with no STOP after it")
    return out


class Target:
    """Minimal I2C target (the slave device) for tests. It ACKs a write to its
    7-bit address and every data byte after it, collecting those in .data. With
    stretch > 0 it also holds SCL low for that many clocks after each ACK, which
    is clock stretching.

    Given read bytes, it also ACKs its address with the read bit set and then
    sends them, first byte first on every read, most significant bit first. It
    moves SDA only while SCL is low and releases it for the controller's ACK
    bit. After an ACK it sends the next byte (0xFF once the list is used up)
    and stretches as above; after a NACK it sends nothing more. With no read
    bytes it stays silent when addressed for a read.

    With delay > 0 it answers late. Every level it puts on SDA, an ACK, a data
    bit or a release, reaches the bus that many clocks later: 1 + delay clocks
    after the clock that showed it SCL low, where it is 1 with no delay. The
    stretch is not delayed: a device that holds SCL low has to do that at
    once. The limit is the SCL low time. A delay as long as that puts the
    target's own edge into SCL high, where every device on the bus, this
    target included, takes it for a START or a STOP. That is the device's
    fault and not a rule for a controller."""

    def __init__(self, addr, stretch=0, read=(), delay=0):
        self.addr, self.stretch, self.data, self.read = addr, stretch, [], list(read)
        self.delay = delay
        self._late = [False] * delay   # SDA pulls decided and not yet on the bus, oldest first
        self._sda = self._scl = 1
        self._bits = None          # bits of the current byte; None = not addressed
        self._nbytes = 0
        self._ack = False          # pulling SDA low
        self._hold = 0             # clocks left pulling SCL low
        self._out = None           # read: SDA levels still to come in this byte; None = not sending
        self._next = 0             # read: index of the next byte to send
        self._low = False          # read: pulling SDA low for a 0 bit
        self._more = False         # read: the controller acknowledged the last byte

    def _load(self):
        byte = self.read[self._next] if self._next < len(self.read) else 0xFF
        self._next += 1
        self._out = [(byte >> k) & 1 for k in range(7, -1, -1)] + [1]   # then released for the ACK bit
        self._low = not self._out.pop(0)

    def step(self, sda, scl):
        """One clock: bus levels in -> (pull_sda_low, pull_scl_low) for the next clock."""
        psda, pscl, self._sda, self._scl = self._sda, self._scl, sda, scl
        if self._hold:
            self._hold -= 1
        if scl and pscl and sda != psda:               # START (SDA fell) or STOP (SDA rose)
            self._bits = None if sda else []
            self._nbytes, self._ack = 0, False
            self._out, self._low = None, False
        elif self._bits is not None and scl and not pscl:
            if self._out is not None:                  # SCL rose while sending: only the ACK bit matters
                if not self._out:
                    self._more = not sda
            elif len(self._bits) < 8:                  # SCL rose: a data bit (not the ACK clock)
                self._bits.append(sda)
        elif self._bits is not None and pscl and not scl:
            if self._ack:                              # SCL fell after the ACK clock
                self._ack, self._bits = False, []
                self._hold = self.stretch
                if self._out is not None:              # a read: the first byte follows
                    self._load()
            elif self._out:                            # sending: the next bit, or the release for the ACK bit
                self._low = not self._out.pop(0)
            elif self._out is not None:                # SCL fell after the controller's ACK bit
                if self._more:
                    self._load()
                    self._hold = self.stretch
                else:
                    self._bits = self._out = None      # NACK: nothing more until the next START
            elif len(self._bits) == 8:                 # SCL fell after the eighth data bit
                byte = _byte(self._bits)
                if self._nbytes == 0 and self.read and byte == self.addr << 1 | 1:
                    self._ack, self._out, self._next = True, [], 0     # a read: ACK, then send
                elif self._nbytes == 0 and byte != self.addr << 1:
                    self._bits = None                  # another address, or a read: stay silent
                else:
                    if self._nbytes:
                        self.data.append(byte)
                    self._nbytes += 1
                    self._ack = True
        self._late.append(self._ack or self._low)
        return self._late.pop(0), self._hold > 0


class Bus:
    """Open-drain SDA and SCL with pull-ups and an optional Target. Call clock()
    once per core clock with what the controller drives low; the resolved line
    levels are returned and appended to .sda and .scl. With rise > 0 the
    pull-up takes that many clocks to bring SCL up once everybody has let go
    of it. SDA is not slowed."""

    def __init__(self, target=None, rise=0):
        self.target, self.sda, self.scl = target, [], []
        self.rise, self._released = rise, 0      # clocks since SCL was last pulled low
        self._pull = (False, False)

    def clock(self, sda_low, scl_low):
        self._released = 0 if scl_low or self._pull[1] else self._released + 1
        sda = int(not (sda_low or self._pull[0]))
        scl = int(self._released > self.rise)
        self.sda.append(sda)
        self.scl.append(scl)
        if self.target:
            self._pull = self.target.step(sda, scl)
        return sda, scl
