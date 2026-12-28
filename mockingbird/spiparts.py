"""Two parts for the tests of the SPI controller, programs/spi_master.s as
it shipped: a serial NOR flash of the 25 series and an AVR microcontroller
in serial programming mode. Written by Claude; see docs/ai-use.md.

Both take MOSI on the rising edge of SCK and move MISO tpd clocks after
the falling edge: SPI mode 0."""


class Flash:
    """A 25-series flash, as a W25Q80DV answers: cs, sck and mosi are the
    chip's outputs, miso its input. Instructions: 0x9F identification,
    0x05 status (bit 0 busy, bit 1 write enabled), 0x06 and 0x04 write
    enable and disable, 0x03 read, 0x02 page program, 0x20 sector erase of
    4 KiB. A program or an erase happens when CS rises, needs the write
    enable before it, clears it, and keeps the part busy for busy clocks.
    Programming can only turn 1s into 0s. .memory is the content, .log the
    instructions with their addresses, .faults what a real part would not
    have taken: an instruction while it is busy, or a program or an erase
    without the write enable."""

    ID = [0xEF, 0x40, 0x14]

    def __init__(self, cs, sck, mosi, miso, size=1 << 20, busy=0, tpd=1):
        self.cs, self.sck, self.mosi, self.miso, self.busy, self.tpd = cs, sck, mosi, miso, busy, tpd
        self.memory = bytearray([0xFF] * size)
        self.log, self.faults = [], []
        self.wel, self.until = False, -1
        self.was_cs, self.was_sck, self.level, self.plan = 1, 0, 1, []
        self.bits, self.got, self.out = [], [], []

    def status(self, t):
        return (1 if t < self.until else 0) | (2 if self.wel else 0)

    def byte(self, t, value):
        """A byte is in: -> the byte to send during the next one."""
        self.got.append(value)
        op, n = self.got[0], len(self.got)
        address = int.from_bytes(bytes(self.got[1:4]), "big") if n >= 4 else None
        if n == 1 and t < self.until and op != 0x05:
            self.faults.append(f"clock {t}: instruction {op:#04x} while the part is busy")
        if op == 0x9F:
            return self.ID[(n - 1) % 3]
        if op == 0x05:
            return self.status(t)
        if op == 0x03 and n >= 4:
            return self.memory[(address + n - 4) % len(self.memory)]
        return 0xFF

    def done(self, t):
        """CS rose: the instruction is carried out."""
        if not self.got:
            return
        op = self.got[0]
        address = int.from_bytes(bytes(self.got[1:4]), "big") if op in (0x02, 0x03, 0x20) and len(self.got) >= 4 else None
        self.log.append((op,) if address is None else (op, address))
        if op == 0x06:
            self.wel = True
        elif op == 0x04:
            self.wel = False
        elif op in (0x02, 0x20) and address is not None:
            if not self.wel:
                self.faults.append(f"clock {t}: instruction {op:#04x} without the write enable")
                return
            if op == 0x02:
                page = address & ~0xFF
                for k, value in enumerate(self.got[4:][-256:]):
                    self.memory[page | (address + k) & 0xFF] &= value
            else:
                sector = address & ~0xFFF
                self.memory[sector:sector + 0x1000] = b"\xff" * 0x1000
            self.wel, self.until = False, t + self.busy

    def __call__(self, t, out, oe):
        cs, sck, mosi = (out >> self.cs) & 1, (out >> self.sck) & 1, (out >> self.mosi) & 1
        if self.was_cs and not cs:
            self.bits, self.got, self.out = [], [], []
        if not cs and sck and not self.was_sck:
            self.bits.append(mosi)
            if len(self.bits) == 8:
                value = int("".join(map(str, self.bits)), 2)
                self.bits = []
                reply = self.byte(t, value)
                self.out = [(reply >> k) & 1 for k in range(7, -1, -1)]
        if not cs and self.was_sck and not sck and self.out:
            self.plan.append((t + self.tpd, self.out.pop(0)))
        if cs and not self.was_cs:
            self.done(t)
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was_cs, self.was_sck = cs, sck
        return {self.miso: self.level}


class Avr:
    """An AVR in serial programming mode, as an ATmega168 answers: reset
    is the chip's output that holds RESET low, on the pin that the program
    calls CS. Instructions are four bytes; the part sends each byte back
    one byte later, and the value read in the fourth byte of an
    instruction that reads. Known here: programming enable, the three
    signature bytes, chip erase, read and load of a program memory byte,
    write of a page of 64 words, the low fuse byte, and ready or busy.
    RESET high ends programming mode. .flash is the program memory, .log
    the instructions, .faults those that came before programming enable
    or while a write was going on."""

    SIGNATURE = [0x1E, 0x94, 0x06]
    PAGE = 64                               # words

    def __init__(self, reset, sck, mosi, miso, busy=0, tpd=1, fuse=0x62):
        self.reset, self.sck, self.mosi, self.miso, self.busy, self.tpd, self.fuse = reset, sck, mosi, miso, busy, tpd, fuse
        self.flash = bytearray([0xFF] * 16384)
        self.buffer = bytearray([0xFF] * (2 * self.PAGE))
        self.log, self.faults = [], []
        self.enabled, self.until = False, -1
        self.was_reset, self.was_sck, self.level, self.plan = 1, 0, 0, []
        self.bits, self.got, self.out = [], [], []

    def byte(self, t, value):
        self.got.append(value)
        if len(self.got) < 3:
            return value                    # sent back one byte later
        a, b, c = self.got[:3]
        if len(self.got) == 3:
            if (a, b) == (0xAC, 0x53):
                self.enabled = True
                return value
            if not self.enabled:
                self.faults.append(f"clock {t}: instruction {a:#04x} before programming enable")
                return value
            if t < self.until and a != 0xF0:
                self.faults.append(f"clock {t}: instruction {a:#04x} while the part writes")
            word = (b << 8 | c) & 0x1FFF
            if a == 0x30:
                return self.SIGNATURE[c & 3] if c & 3 < 3 else 0xFF
            if a in (0x20, 0x28):
                return self.flash[2 * word + (a == 0x28)]
            if (a, b, c) == (0x50, 0x00, 0x00):
                return self.fuse
            if a == 0xF0:
                return 1 if t < self.until else 0
            return value
        d = value
        self.got = []
        self.log.append((a, b, c, d))
        if not self.enabled:
            return d
        word = (b << 8 | c) & 0x1FFF
        if a in (0x40, 0x48):
            self.buffer[2 * (c % self.PAGE) + (a == 0x48)] = d
        elif a == 0x4C:
            start = 2 * (word & ~(self.PAGE - 1))
            self.flash[start:start + 2 * self.PAGE] = self.buffer
            self.buffer = bytearray([0xFF] * (2 * self.PAGE))
            self.until = t + self.busy
        elif a == 0xAC and b & 0x80:
            self.flash = bytearray([0xFF] * len(self.flash))
            self.until = t + self.busy
        return d

    def __call__(self, t, out, oe):
        reset, sck, mosi = (out >> self.reset) & 1, (out >> self.sck) & 1, (out >> self.mosi) & 1
        if reset:
            self.enabled, self.bits, self.got, self.out = False, [], [], []
        elif sck and not self.was_sck:
            self.bits.append(mosi)
            if len(self.bits) == 8:
                value = int("".join(map(str, self.bits)), 2)
                self.bits = []
                reply = self.byte(t, value)
                self.out = [(reply >> k) & 1 for k in range(7, -1, -1)]
        elif self.was_sck and not sck and self.out:
            self.plan.append((t + self.tpd, self.out.pop(0)))
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was_reset, self.was_sck = reset, sck
        return {self.miso: self.level}


def avr_enable():
    return [0xAC, 0x53, 0x00, 0x00]


def avr_signature():
    return [x for k in range(3) for x in (0x30, 0x00, k, 0x00)]


def avr_read(word, count):
    """Instructions that read count words of program memory from word."""
    return [x for w in range(word, word + count) for x in (0x20, w >> 8, w & 0xFF, 0x00, 0x28, w >> 8, w & 0xFF, 0x00)]


def avr_load(word, words):
    """Instructions that load words into the page buffer and write the
    page that word is in."""
    out = []
    for k, value in enumerate(words):
        w = word + k
        out += [0x40, 0x00, w & 0x3F, value & 0xFF, 0x48, 0x00, w & 0x3F, value >> 8]
    return out + [0x4C, word >> 8, word & 0xFF, 0x00]


def replies(popped):
    """What the host popped for a frame of four-byte instructions -> the
    fourth byte of each."""
    return popped[3::4]
