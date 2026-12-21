"""MDIO (IEEE 802.3 clause 22 management interface) pieces for tests of
programs/mdio_controller.s: frames as the host sends them, and a PHY that
answers on the bus. Written by Claude, like the program; see docs/ai-use.md.
Like i2c.py, nothing here knows about model.py.

A clause 22 frame after its preamble is 32 bits, most significant first:
start 01, opcode (01 write, 10 read), PHY address (5 bits), register address
(5 bits), turnaround, 16 data bits. In a write the controller drives all of it
and the turnaround is 10. In a read it lets go of MDIO after the register
address, the PHY drives the second turnaround bit low and then the data."""

READ, WRITE = 0b10, 0b01


def header(op, phy, reg):
    """The 14 bits from start to register address."""
    assert 0 <= phy < 32 and 0 <= reg < 32
    return 0b01 << 12 | op << 10 | phy << 5 | reg


def write_frame(phy, reg, value):
    """Host bytes for a write: N - 1, then 32 ones of preamble and the 32-bit frame, then 0 (nothing to read)."""
    bits = (0xFFFFFFFF << 32) | header(WRITE, phy, reg) << 18 | 0b10 << 16 | value & 0xFFFF
    return [7, *bits.to_bytes(8, "big"), 0]


def read_frame(phy, reg):
    """Host bytes for a read: N - 1, then 48 bits driven, 34 ones of preamble (the two
    extra make the driven part whole bytes) and the 14 header bits, then 2: two bytes to read."""
    bits = ((1 << 34) - 1) << 14 | header(READ, phy, reg)
    return [5, *bits.to_bytes(6, "big"), 2]


class Phy:
    """A PHY with registers, at a 5-bit address. It reads MDIO at each rising
    edge of MDC. After 32 or more ones and a start, it takes a frame: a write
    to its address sets the register (kept in .writes too), a read from its
    address makes it drive the second turnaround bit low and the 16 bits of
    the register, each one after a rising edge, and let go after the edge that
    samples the last bit (.reads lists the registers read). A frame for
    another address, or one with a bad start or opcode, it ignores until the
    next preamble.

    delay is the PHY's clock to output time in clocks: a level decided at the
    clock that shows MDC rising reaches the bus 1 + delay clocks later."""

    def __init__(self, addr, regs=None, delay=0):
        self.addr, self.regs, self.delay = addr, dict(regs or {}), delay
        self.writes, self.reads = [], []
        self._mdc, self._ones, self._bits = 1, 0, None
        self._send, self._sending = [], False      # levels still to drive in this read
        self._late = []                            # [clocks to go, level] on their way to the bus
        self.drive = None                          # what it drives on MDIO now: None, 0 or 1

    def step(self, mdc, mdio):
        """One clock: the bus levels in. Updates .drive for the next clock."""
        rise = mdc and not self._mdc
        self._mdc = mdc
        for item in self._late:
            item[0] -= 1
        while self._late and self._late[0][0] < 0:
            self.drive = self._late.pop(0)[1]
        if not rise:
            return
        if self._send:
            self._late.append([self.delay, self._send.pop(0)])
            self._sending = True
        elif self._sending:
            self._late.append([self.delay, None])  # the edge that samples the last bit: let go
            self._sending = False
        if self._bits is None:                     # preamble: count ones, then a 0 starts a frame
            if mdio:
                self._ones += 1
            else:
                self._bits = [0] if self._ones >= 32 else None
                self._ones = 0
            return
        self._bits.append(mdio)
        b, n = self._bits, len(self._bits)
        if n == 14:
            word = int("".join(map(str, b)), 2)
            op, phy, reg = word >> 10 & 3, word >> 5 & 31, word & 31
            self._reg = reg
            if word >> 12 != 0b01 or op not in (READ, WRITE) or phy != self.addr:
                self._bits = None                  # not for us: wait for the next preamble
            elif op == READ:
                value = self.regs.get(reg, 0)
                self.reads.append(reg)
                self._send = [0] + [value >> (15 - k) & 1 for k in range(16)]
                self._bits = None
        elif n == 32:
            if b[14:16] == [1, 0]:
                value = int("".join(map(str, b[16:])), 2)
                self.regs[self._reg] = value
                self.writes.append((self._reg, value))
            self._bits = None


class Bus:
    """MDC from the controller, MDIO with a pull-up, a controller that drives it
    or not, and a PHY. clock() once per core clock -> the MDIO level, which
    is appended to .mdio (and MDC to .mdc). Two drivers at once raise."""

    def __init__(self, phy=None):
        self.phy, self.mdc, self.mdio = phy, [], []

    def clock(self, mdc, drive):
        theirs = self.phy.drive if self.phy else None
        assert drive is None or theirs is None, f"controller and PHY both drive MDIO at clock {len(self.mdio)}"
        level = drive if drive is not None else theirs if theirs is not None else 1
        self.mdc.append(mdc)
        self.mdio.append(level)
        if self.phy:
            self.phy.step(mdc, level)
        return level
