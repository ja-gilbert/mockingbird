"""The host's side of programs/microwire.s for the 93C46 family of serial
EEPROMs, and such an EEPROM for the tests. Written by Claude; see
docs/ai-use.md.

A Microwire instruction is a start bit, two bits of opcode and an address:
7 bits where the part holds 128 bytes, 6 where it holds 64 words of 16
bits. The start bit is the first bit of the frame."""

READ, WRITE, ERASE, OTHER = 0b10, 0b01, 0b11, 0b00
EWDS, WRAL, ERAL, EWEN = 0b00, 0b01, 0b10, 0b11          # the top two address bits with OTHER


def frame(bits, more=0):
    """Instruction bits, the start bit first, and more bits of 0 for what
    the part sends -> what the host pushes: the number of bits less one,
    then the bits in bytes, the first in the top of the first byte."""
    bits = list(bits) + [0] * more
    assert 1 <= len(bits) <= 256
    padded = bits + [0] * (-len(bits) % 8)
    return [len(bits) - 1] + [sum(bit << (7 - k) for k, bit in enumerate(padded[at:at + 8])) for at in range(0, len(padded), 8)]


def received(popped, bits):
    """The bytes that the host popped for a frame of bits bits -> the
    levels of DO, one for every bit of the frame."""
    assert len(popped) == (bits + 7) // 8
    out = [(byte >> k) & 1 for byte in popped[:bits // 8] for k in range(7, -1, -1)]
    return out + [(popped[-1] >> k) & 1 for k in range(bits % 8 - 1, -1, -1)]


def instruction(opcode, address, address_bits=7, data=None, word=8):
    bits = [1, opcode >> 1, opcode & 1] + [(address >> k) & 1 for k in range(address_bits - 1, -1, -1)]
    if data is not None:
        bits += [(data >> k) & 1 for k in range(word - 1, -1, -1)]
    return bits


def read(address, count=1, address_bits=7, word=8):
    """Read count words from address on."""
    return frame(instruction(READ, address, address_bits), count * word)


def data(popped, count=1, address_bits=7, word=8):
    """What the host popped for read() -> the words. The part's 0 comes
    with the last address bit and the data after it."""
    bits = received(popped, 3 + address_bits + count * word)[3 + address_bits:]
    return [sum(bit << (word - 1 - k) for k, bit in enumerate(bits[at:at + word])) for at in range(0, len(bits), word)]


def write(address, value, address_bits=7, word=8):
    return frame(instruction(WRITE, address, address_bits, value, word))


def erase(address, address_bits=7):
    return frame(instruction(ERASE, address, address_bits))


def ewen(address_bits=7):
    """Writing allowed; after power-up it is not."""
    return frame(instruction(OTHER, EWEN << (address_bits - 2), address_bits))


def ewds(address_bits=7):
    return frame(instruction(OTHER, EWDS << (address_bits - 2), address_bits))


STATUS = [0, 0]             # a frame of one bit of 0: pops 0 while the part writes, 1 when it is done


class Eeprom:
    """A 93C46 as a device for clock() or play(): cs, sk and di are output
    pins of the chip, do an input pin. It takes DI on the rising edge of
    SK and puts its next bit on DO tpd clocks after that edge; a write or
    an erase begins when CS falls and lasts busy clocks. With CS low DO is
    not driven and reads as float. .log lists what it was told."""

    def __init__(self, cs, sk, di, do, address_bits=7, word=8, tpd=1, busy=2000, float=1):
        self.cs, self.sk, self.di, self.do = cs, sk, di, do
        self.address_bits, self.word, self.tpd, self.busy, self.float = address_bits, word, tpd, busy, float
        self.memory = [(1 << word) - 1] * (1 << address_bits)
        self.enabled, self.log = False, []
        self.was_cs = self.was_sk = self.was_di = 0
        self.bits, self.sending, self.pending, self.until, self.status = None, [], None, 0, False
        self.level, self.plan = float, []

    def drive(self, t, level):
        self.plan.append((t + self.tpd, level))

    def __call__(self, t, out, oe):
        cs, sk, di = (out >> self.cs) & 1, (out >> self.sk) & 1, (out >> self.di) & 1
        if cs and not self.was_cs:                      # a frame begins
            self.bits, self.sending = None, []
            if self.status:
                self.drive(t, 0 if t < self.until else 1)
        if not cs and self.was_cs:                      # and ends
            if self.pending and self.enabled:
                kind, address, value = self.pending
                self.memory[address] = value
                self.until, self.status = t + self.busy, True
            self.pending, self.plan, self.level = None, [], self.float
        if cs and self.status and not self.plan and self.level == 0 and t >= self.until:
            self.level = 1                              # the write is done while CS is high
        if cs and sk and not self.was_sk:               # a rising edge of SK: DI as it was before the edge
            self.clocked(t, self.was_di)
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was_cs, self.was_sk, self.was_di = cs, sk, di
        return {self.do: self.level if cs else self.float}

    def clocked(self, t, di):
        if self.sending:
            self.drive(t, self.sending.pop(0))
            if not self.sending and self.reading is not None:
                self.reading = (self.reading + 1) % len(self.memory)
                self.sending = [(self.memory[self.reading] >> k) & 1 for k in range(self.word - 1, -1, -1)]
            return
        if self.bits is None:
            if di:
                self.bits, self.status = [], False      # the start bit; it also ends the status
            return
        self.bits.append(di)
        n = len(self.bits)
        if n < 2 + self.address_bits:
            return
        opcode = self.bits[0] << 1 | self.bits[1]
        address = sum(bit << (self.address_bits - 1 - k) for k, bit in enumerate(self.bits[2:2 + self.address_bits]))
        if n == 2 + self.address_bits:
            self.reading = None
            if opcode == READ:
                self.log.append(("read", address))
                self.reading = address
                self.sending = [(self.memory[address] >> k) & 1 for k in range(self.word - 1, -1, -1)]
                self.drive(t, 0)                        # the 0 before the data
            elif opcode == ERASE:
                self.log.append(("erase", address))
                self.pending = ("erase", address, (1 << self.word) - 1)
            elif opcode == OTHER:
                kind = address >> (self.address_bits - 2)
                self.log.append(({EWEN: "ewen", EWDS: "ewds", ERAL: "eral", WRAL: "wral"}[kind],))
                if kind in (EWEN, EWDS):
                    self.enabled = kind == EWEN
        elif opcode == WRITE and n == 2 + self.address_bits + self.word:
            value = sum(bit << (self.word - 1 - k) for k, bit in enumerate(self.bits[2 + self.address_bits:]))
            self.log.append(("write", address, value))
            self.pending = ("write", address, value)
