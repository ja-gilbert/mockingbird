"""Two network parts for the tests of the SPI controller,
programs/spi_master.s as it shipped: an nRF24L01+ 2.4 GHz radio and an
ENC28J60 Ethernet controller. Written by Claude; see docs/ai-use.md.

Both take MOSI on the rising edge of SCK and move MISO tpd clocks after
the falling edge: SPI mode 0."""
import zlib


class SpiPart:
    """The bytes of one part: cs, sck and mosi are the chip's outputs, miso
    its input. first(t) gives the byte that goes out while the first one
    comes in, byte(t, got) the one to send while the next comes in, given
    all bytes of the instruction so far; done(t, got) is called when CS
    rises after whole bytes. .faults lists what a real part would not have
    taken."""

    def __init__(self, cs, sck, mosi, miso, tpd=1):
        self.pins, self.miso, self.tpd = (cs, sck, mosi), miso, tpd
        self.faults, self.plan, self.level = [], [], 1
        self.was_cs, self.was_sck, self.bits, self.got, self.out = 1, 0, [], [], []

    def first(self, t):
        return 0xFF

    def __call__(self, t, out, oe):
        cs, sck, mosi = ((out >> pin) & 1 for pin in self.pins)
        if self.was_cs and not cs:
            self.bits, self.got = [], []
            self.out = [(self.first(t) >> k) & 1 for k in range(7, -1, -1)]
            self.plan.append((t + self.tpd, self.out.pop(0)))
        if not cs and sck and not self.was_sck:
            self.bits.append(mosi)
            if len(self.bits) == 8:
                self.got.append(int("".join(map(str, self.bits)), 2))
                self.bits = []
                reply = self.byte(t, self.got)
                self.out = [(reply >> k) & 1 for k in range(7, -1, -1)]
        if not cs and self.was_sck and not sck and self.out:
            self.plan.append((t + self.tpd, self.out.pop(0)))
        if cs and not self.was_cs and self.got:
            if self.bits:
                self.faults.append(f"clock {t}: CS rose inside a byte")
            self.done(t, self.got)
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was_cs, self.was_sck = cs, sck
        return {self.miso: self.level}


class Radio(SpiPart):
    """An nRF24L01+. Its registers, a FIFO of three payloads each way and
    the flags of STATUS. .ce is the level of its CE pin, which is not on
    the SPI port. With .ce high, powered up and set to send, it sends a
    payload airtime clocks after it is written: .peer, another Radio, gets
    it if its channel, its address of pipe 0 or 1 and its payload width
    fit, and TX_DS is set; else MAX_RT, as after the last try without an
    acknowledgement. Then it is in standby until the flag is cleared and CE
    has been low. A write to a register while it sends or listens is a
    fault: the data sheet allows one in power down and standby only."""

    WIDE = {0x0A: 5, 0x0B: 5, 0x10: 5}
    RESET = {0x00: 0x08, 0x01: 0x3F, 0x02: 0x03, 0x03: 0x03, 0x04: 0x03, 0x05: 0x02, 0x06: 0x0E, 0x08: 0, 0x09: 0, 0x0C: 0xC3, 0x0D: 0xC4,
             0x0E: 0xC5, 0x0F: 0xC6, 0x11: 0, 0x12: 0, 0x13: 0, 0x14: 0, 0x15: 0, 0x16: 0, 0x1C: 0, 0x1D: 0}

    def __init__(self, *pins, peer=None, airtime=0, **kw):
        super().__init__(*pins, **kw)
        self.r = {n: [v] for n, v in self.RESET.items()} | {0x0A: [0xE7] * 5, 0x0B: [0xC2] * 5, 0x10: [0xE7] * 5}
        self.flags, self.tx, self.rx, self.ce = 0, [], [], 0
        self.peer, self.airtime, self.until, self.gave_up = peer, airtime, None, False

    @property
    def status(self):
        return self.flags | (self.rx[0][0] if self.rx else 7) << 1 | (len(self.tx) == 3)

    @property
    def on(self):
        return bool(self.r[0][0] & 2)

    @property
    def listens(self):
        return bool(self.on and self.ce and self.r[0][0] & 1)

    def first(self, t):
        return self.status

    def read(self, n):
        if n == 0x07:
            return [self.status]
        if n == 0x17:
            return [(len(self.tx) == 3) << 5 | (not self.tx) << 4 | (len(self.rx) == 3) << 1 | (not self.rx)]
        return self.r.get(n, [0])

    def byte(self, t, got):
        op, k = got[0], len(got) - 1
        if op < 0x20:
            data = self.read(op)
        elif op == 0x61:
            data = self.rx[0][1] if self.rx else []
        else:
            data = []
        return data[k] if k < len(data) else 0

    def done(self, t, got):
        op, data = got[0], got[1:]
        if 0x20 <= op < 0x40 and data:
            n = op & 0x1F
            if self.listens or self.until is not None:
                self.faults.append(f"clock {t}: register {n:#04x} written while the radio is on the air")
            if n == 0x07:
                self.flags &= ~(data[0] & 0x70)
            else:
                self.r[n] = data[:self.WIDE.get(n, 1)]
        elif op == 0xA0:
            if len(self.tx) < 3:
                self.tx.append(data[:32])
        elif op == 0x61 and self.rx:
            self.rx.pop(0)
        elif op == 0xE1:
            self.tx = []
        elif op == 0xE2:
            self.rx = []

    def hears(self, channel, address, payload):
        if not self.listens or self.r[0x05] != [channel] or len(self.rx) == 3:
            return False
        for pipe in (0, 1):
            if self.r[0x02][0] >> pipe & 1 and self.r[0x0A + pipe] == address and self.r[0x11 + pipe] == [len(payload)]:
                self.rx.append((pipe, payload))
                self.flags |= 0x40
                return True
        return False

    def __call__(self, t, out, oe):
        levels = super().__call__(t, out, oe)
        self.gave_up = self.gave_up and bool(self.ce)
        sends = self.on and self.ce and not self.r[0][0] & 1 and self.tx and not self.flags & 0x10 and not self.gave_up
        if sends and self.until is None:
            self.until = t + self.airtime
        if self.until is not None and t >= self.until:
            self.until = None
            heard = self.peer is not None and self.r[0x0A] == self.r[0x10] and self.peer.hears(self.r[0x05][0], self.r[0x10], self.tx[0])
            self.flags |= 0x20 if heard else 0x10
            self.gave_up = not heard
            if heard:
                self.tx.pop(0)
        return levels


def bank(n):
    """The ENC28J60's two instructions that choose a register bank."""
    return [[0xBF, 0x03]] + ([[0x9F, n]] if n else [])


def about(frame):
    """Bits 16 to 31 of the status of a frame that went well, out or in:
    bit 23 says so, 22 that the type field is above 1500, 24 and 25 that it
    is for a group or for all."""
    return bytes([0x80 | (int.from_bytes(frame[12:14], "big") > 1500) << 6, 2 if frame[:6] == b"\xff" * 6 else frame[0] & 1])


class Ethernet(SpiPart):
    """An ENC28J60: four banks of control registers, 8 KiB of buffer with a
    read and a write pointer that move on, the PHY behind the MII
    registers, and packets out and in. A register of the MAC or the MII
    comes one byte late, after a dummy. .sent has the frames that went out
    on the line, with the padding and the CRC that the part adds;
    arrives(frame) puts one in the receive buffer if it is for the part's
    address or for all, as the filters are after a reset. .phy has the PHY's
    registers. busy is the clocks that a read or a write of one takes; to
    touch the MII registers meanwhile is a fault.

    Two entries of Microchip's errata, which the silicon of revision B7 has
    too, are here: an even number in ERXRDPT may spoil the receive buffer,
    so it is a fault, and the end of a reset of the transmit logic sets
    TXERIF, which the host has to clear."""

    PHY = {0x00: 0x0000, 0x01: 0x1800, 0x02: 0x0083, 0x03: 0x1400}

    def __init__(self, *pins, busy=512, **kw):
        super().__init__(*pins, **kw)
        self.memory, self.r, self.sent, self.busy, self.phy = bytearray(8192), {}, [], busy, dict(self.PHY)
        self.reset()

    def reset(self):
        self.r = {(0, 0x00): 0xFA, (0, 0x01): 0x05, (0, 0x08): 0xFA, (0, 0x09): 0x05, (0, 0x0A): 0xFF, (0, 0x0B): 0x1F,
                  (0, 0x0C): 0xFA, (0, 0x0D): 0x05, (1, 0x18): 0xA1, (2, 0x0A): 0x00, (2, 0x0B): 0x06, (3, 0x12): 0x06, 0x1D: 0x01, 0x1E: 0x80, 0x1F: 0}
        self.until, self.mii, self.write_at = -1, 0, 0

    def key(self, a):
        return a if a >= 0x1B else (self.r[0x1F] & 3, a)

    def slow(self, a):
        """Whether the register is one of the MAC's or the MII's."""
        b = self.r[0x1F] & 3
        return a < 0x1B and (b == 2 or b == 3 and (a < 6 or a == 0x0A))

    def pair(self, b, a):
        return self.r.get((b, a), 0) | self.r.get((b, a + 1), 0) << 8

    def put(self, b, a, value):
        self.r[b, a], self.r[b, a + 1] = value & 0xFF, value >> 8

    def next_read(self, at):
        return self.pair(0, 0x08) if at == self.pair(0, 0x0A) else (at + 1) & 0x1FFF

    def value(self, t, a):
        key = self.key(a)
        if key == (3, 0x0A):
            return int(t < self.until)
        if key in ((2, 0x18), (2, 0x19)):
            return self.mii >> (8 if key[1] == 0x19 else 0) & 0xFF if t >= self.until else 0
        return self.r.get(key, 0)

    def byte(self, t, got):
        op, k = got[0], len(got)
        if op < 0x20:
            return self.value(t, op) if k == 1 + self.slow(op) else 0
        if op == 0x3A:
            at = self.pair(0, 0x00)
            self.put(0, 0x00, self.next_read(at))
            return self.memory[at]
        if op == 0x7A and k > 1:
            at = self.pair(0, 0x02)
            self.memory[at] = got[-1]
            self.put(0, 0x02, (at + 1) & 0x1FFF)
        return 0

    def done(self, t, got):
        op, a = got[0] >> 5, got[0] & 0x1F
        if got[0] == 0x3A:                              # the byte made ready and not clocked out
            at = self.pair(0, 0x00)
            self.put(0, 0x00, self.pair(0, 0x0A) if at == self.pair(0, 0x08) else (at - 1) & 0x1FFF)
        elif got == [0xFF]:
            self.reset()
        elif op in (2, 4, 5) and len(got) == 2:
            if op != 2 and self.slow(a):
                self.faults.append(f"clock {t}: a bit instruction on MAC or MII register {a:#04x}")
                return
            old, key = self.r.get(self.key(a), 0), self.key(a)
            self.r[key] = {2: got[1], 4: old | got[1], 5: old & ~got[1]}[op]
            if key == (0, 0x0D) and not self.pair(0, 0x0C) & 1:     # the low byte counts once the high one is written
                self.faults.append(f"clock {t}: ERXRDPT set to {self.pair(0, 0x0C):#06x}, an even number")
            if key == 0x1F and old & ~self.r[key] & 0x80:           # TXRST ends
                self.r[0x1C] = self.r.get(0x1C, 0) | 0x02
            if key in ((2, 0x12), (2, 0x14), (2, 0x16), (2, 0x17)) and t < self.until:
                self.faults.append(f"clock {t}: MII register {a:#04x} written while the PHY is busy")
            if key == (2, 0x12) and got[1] & 1:
                self.until, self.mii = t + self.busy, self.phy.get(self.r.get((2, 0x14), 0), 0)
            if key == (2, 0x17):                        # MIWRH: the word goes to the PHY
                self.until, self.phy[self.r.get((2, 0x14), 0)] = t + self.busy, self.pair(2, 0x16)
            if key == 0x1E and self.r[key] & 0x40:      # PKTDEC
                self.r[key] &= ~0x40
                self.r[1, 0x19] = max(self.r.get((1, 0x19), 0) - 1, 0)
            if key == 0x1F and self.r[key] & 0x08:      # TXRTS
                start, end = self.pair(0, 0x04), self.pair(0, 0x06)
                frame = bytes(self.memory[start + 1:end + 1])
                if self.r.get((2, 0x02), 0) & 0x30 == 0x30:
                    frame = frame.ljust(60, b"\0")
                    frame += zlib.crc32(frame).to_bytes(4, "little")
                self.sent.append(frame)
                self.memory[end + 1:end + 8] = len(frame).to_bytes(2, "little") + about(frame) + len(frame).to_bytes(2, "little") + b"\0"
                self.r[key] &= ~0x08
                self.r[0x1C] = self.r.get(0x1C, 0) | 0x08

    def arrives(self, frame):
        """A frame of the line, without its CRC. -> whether it was taken."""
        address = bytes(self.r.get((3, a), 0) for a in (4, 5, 2, 3, 0, 1))      # MAADR1 to MAADR6
        filters = self.r[1, 0x18]                                               # unicast in bit 7, broadcast in bit 0
        wanted = filters & 0x80 and frame[:6] == address or filters & 0x01 and frame[:6] == b"\xff" * 6
        if not self.r[0x1F] & 0x04 or not self.r.get((2, 0x00), 0) & 1 or not wanted:
            return False
        frame = frame.ljust(60, b"\0")
        frame += zlib.crc32(frame).to_bytes(4, "little")
        at = self.write_at
        after = at + 6 + len(frame) + len(frame) % 2
        data = after.to_bytes(2, "little") + len(frame).to_bytes(2, "little") + about(frame) + frame
        self.memory[at:at + len(data)] = data
        self.write_at = after
        self.r[1, 0x19] = self.r.get((1, 0x19), 0) + 1
        return True
