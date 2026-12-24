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
    of it. SDA is not slowed, unless rise_sda gives it clocks of its own.

    .moves has, for SDA and then for SCL, (clock, pulled) for every clock on
    which somebody began to pull the line low or the last one let go of it.
    A test that puts an analog rise between two clocks counts from these."""

    def __init__(self, target=None, rise=0, rise_sda=0):
        self.target, self.sda, self.scl = target, [], []
        self.rise, self._released = rise, 0      # clocks since SCL was last pulled low
        self.rise_sda, self._sda_released = rise_sda, rise_sda   # the same for SDA, which starts high
        self._pull = (False, False)
        self.moves = ([], [])

    def clock(self, sda_low, scl_low):
        pulled = (sda_low or self._pull[0], scl_low or self._pull[1])
        for line, moves in zip(pulled, self.moves):
            if line != (bool(moves) and moves[-1][1]):
                moves.append((len(self.sda), line))
        self._released = 0 if pulled[1] else self._released + 1
        self._sda_released = 0 if pulled[0] else self._sda_released + 1
        sda = int(self._sda_released > self.rise_sda)
        scl = int(self._released > self.rise)
        self.sda.append(sda)
        self.scl.append(scl)
        if self.target:
            self._pull = self.target.step(sda, scl)
        return sda, scl


class Controller:
    """I2C controller (the master) for tests of a target, written by Claude for
    programs/i2c_target.s. It plays a list of operations: "S" a START, or a
    repeated START inside a transfer; "P" a STOP; a number a byte written, with
    SDA released for the ACK bit; "ack" and "nack" a byte read and the answer
    to it; ("idle", n) n clocks of nothing; a string of 0s and 1s those bits and
    no ACK clock, for a transfer that is broken off inside a byte.

    Every time is in clocks. low and high are the SCL times. The controller
    moves SDA hd_dat clocks after it pulls SCL low, and reads SDA on the clock
    that first shows it SCL high. hd_sta, su_sta, su_sto and buf are the times
    around START and STOP that the I2C specification names. After it lets go
    of SCL it waits until the line is high before it counts the high time, so
    a target may hold SCL low (clock stretching). .waited counts the clocks it
    waited like that and .released the times it let go of SCL, so on a bus
    whose SCL takes r clocks to rise, nobody held SCL when waited == r * released.

    .acks has one entry per byte written, True for an ACK. .read is the bytes
    read. .done turns True when the list is played and both lines are released."""

    def __init__(self, ops, low=235, high=200, hd_dat=1, hd_sta=200, su_sta=235, su_sto=200, buf=235):
        self.low, self.high, self.hd_dat = low, high, hd_dat
        self.hd_sta, self.su_sta, self.su_sto, self.buf = hd_sta, su_sta, su_sto, buf
        self.acks, self.read, self.waited, self.released, self.done = [], [], 0, 0, False
        self._sda = self._scl = False                # what it pulls low
        self._bus = (1, 1)
        self._play = self._run(ops)

    def step(self, sda, scl):
        """One clock: bus levels in -> (pull_sda_low, pull_scl_low) for the next clock."""
        self._bus = (sda, scl)
        if not self.done:
            try:
                next(self._play)
            except StopIteration:
                self.done = True
        return self._sda, self._scl

    def _hold(self, clocks):
        for _ in range(clocks):
            yield

    def _release_scl(self):
        """Let go of SCL and wait for the line to be high. -> SDA on that clock."""
        self._scl = False
        self.released += 1
        yield
        while not self._bus[1]:
            self.waited += 1
            yield
        return self._bus[0]

    def _clock(self, pull):
        """One SCL period with SDA pulled low or released. -> SDA as read."""
        yield from self._hold(self.hd_dat)
        self._sda = pull
        yield from self._hold(self.low - self.hd_dat)
        level = yield from self._release_scl()
        yield from self._hold(self.high - 1)
        self._scl = True
        return level

    def _run(self, ops):
        for op in ops:
            if op == "S":
                if self._scl:                        # repeated: SDA and SCL up first
                    yield from self._hold(self.hd_dat)
                    self._sda = False
                    yield from self._hold(self.low - self.hd_dat)
                    yield from self._release_scl()
                    yield from self._hold(self.su_sta - 1)
                self._sda = True
                yield from self._hold(self.hd_sta)
                self._scl = True
            elif op == "P":
                yield from self._hold(self.hd_dat)
                self._sda = True
                yield from self._hold(self.low - self.hd_dat)
                yield from self._release_scl()
                yield from self._hold(self.su_sto - 1)
                self._sda = False
                yield from self._hold(self.buf)
            elif op in ("ack", "nack"):
                byte = 0
                for _ in range(8):
                    byte = byte << 1 | (yield from self._clock(False))
                yield from self._clock(op == "ack")
                self.read.append(byte)
            elif isinstance(op, tuple):
                yield from self._hold(op[1])
            elif isinstance(op, str):
                for bit in op:
                    yield from self._clock(bit == "0")
            else:
                for k in range(7, -1, -1):
                    yield from self._clock(not (op >> k) & 1)
                self.acks.append(not (yield from self._clock(False)))
        self._sda = self._scl = False
