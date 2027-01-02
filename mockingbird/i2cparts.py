"""Parts on an I2C bus for the tests of the I2C controller,
programs/i2c_pump.s as it shipped: an LM75 thermometer, a DS1307 clock, a
TCA6408A port expander, an MLX90614 infrared thermometer on SMBus and the
EDID memory of a monitor. Written by Claude; see docs/ai-use.md.

They sit on the open-drain bus of mockingbird/i2c.py: step(sda, scl) takes
the levels of a clock and returns what the part pulls low in the next."""
import datetime


class Part:
    """A target with a 7-bit address and a register pointer. The first byte
    written after the address sets the pointer; take(byte) gets the others
    and give() makes the bytes read, until the controller answers one with
    a NACK. begin(read) and end() are called at the address and at a STOP
    or a repeated START. .log has ("W", bytes) and ("R", bytes) in order."""

    def __init__(self, address):
        self.address, self.log = address, []
        self.sda = self.scl = 1
        self.state, self.bits, self.out, self.low, self.sending = None, [], [], False, False
        self.pointer = 0

    def begin(self, read):
        pass

    def point(self, byte):
        self.pointer = byte
        return True

    def take(self, byte):
        return True

    def give(self):
        return 0xFF

    def end(self):
        pass

    def closed(self):
        if self.state is not None and self.log:
            self.end()
        self.state, self.out, self.low, self.bits = None, [], False, []

    def byte(self, value):
        """A byte is in. -> whether the part acknowledges it."""
        if self.state == "address":
            if value >> 1 != self.address:
                self.state = None
                return False
            read = value & 1
            self.log.append(("R" if read else "W", []))
            self.begin(bool(read))
            self.state = "read" if read else "pointer"
            return True
        self.log[-1][1].append(value)
        if self.state == "pointer":
            self.state = "write"
            return self.point(value)
        return self.take(value)

    def load(self):
        value = self.give()
        self.log[-1][1].append(value)
        self.out = [(value >> k) & 1 for k in range(7, -1, -1)]

    def step(self, sda, scl):
        was_sda, was_scl, self.sda, self.scl = self.sda, self.scl, sda, scl
        if scl and was_scl and sda != was_sda:          # START or STOP
            self.closed()
            if not sda:
                self.state = "address"
        elif self.state is not None and scl and not was_scl:
            self.bits.append(sda)
        elif self.state is not None and was_scl and not scl:
            n = len(self.bits)
            if not self.sending:
                if n == 8:
                    self.low = self.byte(int("".join(map(str, self.bits)), 2))
                    if self.state is None:
                        self.bits, self.low = [], False
                elif n == 9:
                    self.bits, self.low = [], False
                    if self.state == "read":
                        self.sending = True
                        self.load()
                        self.low = not self.out.pop(0)
            elif n < 8:
                self.low = not self.out.pop(0)
            elif n == 8:
                self.low = False                        # the controller's ACK bit
            else:
                more, self.bits = not self.bits[8], []
                if more:
                    self.load()
                    self.low = not self.out.pop(0)
                else:
                    self.state, self.low = None, False
        if self.state != "read":
            self.sending = False
        return self.low, False


class Lm75(Part):
    """The thermometer: pointer 0 the temperature, read only, 1 the
    configuration byte, 2 T_HYST, 3 T_OS. A temperature is a signed
    number of half degrees in the top nine bits of two bytes."""

    def __init__(self, address=0x48, celsius=25.0):
        super().__init__(address)
        self.registers = {0: self.code(celsius), 1: [0], 2: self.code(75), 3: self.code(80)}
        self.at = 0

    @staticmethod
    def code(celsius):
        value = (round(celsius * 2) & 0x1FF) << 7
        return [value >> 8, value & 0xFF]

    @staticmethod
    def celsius(high, low):
        value = (high << 8 | low) >> 7
        return (value - 512 if value & 0x100 else value) / 2

    def begin(self, read):
        self.at = 0

    def point(self, byte):
        self.pointer = byte & 3
        return True

    def take(self, byte):
        register = self.registers[self.pointer]
        if self.pointer == 1:
            register[0] = byte                          # of two, the second counts
        elif self.pointer and self.at < len(register):
            register[self.at] = byte
        self.at += 1
        return True

    def give(self):
        register = self.registers[self.pointer]
        self.at += 1
        return register[(self.at - 1) % len(register)]


class Ds1307(Part):
    """The clock: seconds, minutes, hours, day, date, month and year in
    BCD at 0 to 6, control at 7, RAM from 8 to 0x3F; the pointer moves on
    and comes back to 0 after 0x3F. A read gets the time as it was at its
    START. second() lets one second pass, unless CH, bit 7 of the seconds,
    stops the clock, as it does when the part first gets power. It knows
    the 24-hour mode only."""

    def __init__(self):
        super().__init__(0x68)
        self.memory = bytearray([0x80, 0, 0, 1, 1, 1, 0, 3]) + bytearray(56)
        self.seen = bytes(self.memory)

    def begin(self, read):
        self.seen = bytes(self.memory)

    def point(self, byte):
        self.pointer = byte & 0x3F
        return True

    def take(self, byte):
        self.memory[self.pointer] = byte
        self.pointer = (self.pointer + 1) & 0x3F
        return True

    def give(self):
        value = self.seen[self.pointer]
        self.pointer = (self.pointer + 1) & 0x3F
        return value

    def second(self):
        m = self.memory
        if m[0] & 0x80:
            return
        assert not m[2] & 0x40, "the 12-hour mode is not simulated"
        plain = [(b >> 4) * 10 + (b & 15) for b in m[:7]]
        now = datetime.datetime(2000 + plain[6], plain[5], plain[4], plain[2], plain[1], plain[0]) + datetime.timedelta(seconds=1)
        day = plain[3] % 7 + 1 if now.hour == now.minute == now.second == 0 else plain[3]
        for k, value in enumerate((now.second, now.minute, now.hour, day, now.day, now.month, now.year % 100)):
            m[k] = value // 10 << 4 | value % 10


class Tca6408a(Part):
    """The port expander: 0 the pins, 1 the output latch, 2 the polarity,
    which turns over what 0 says of the pins that are inputs, 3 the
    configuration, where a 1 makes a pin an input. .outside is what the
    board puts on the pins."""

    def __init__(self, address=0x20, outside=0xFF):
        super().__init__(address)
        self.latch, self.polarity, self.config, self.outside = 0xFF, 0x00, 0xFF, outside

    @property
    def pins(self):
        return self.latch & ~self.config & 0xFF | self.outside & self.config

    def take(self, byte):
        if self.pointer == 1:
            self.latch = byte
        elif self.pointer == 2:
            self.polarity = byte
        elif self.pointer == 3:
            self.config = byte
        return True

    def give(self):
        return [self.pins ^ self.polarity & self.config, self.latch, self.polarity, self.config][self.pointer & 3]


def pec(data):
    """SMBus's packet error code of the bytes on the bus, addresses
    included: CRC-8 with x^8 + x^2 + x + 1."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc << 1 ^ 0x07) & 0xFF if crc & 0x80 else crc << 1
    return crc


class Mlx90614(Part):
    """The infrared thermometer. A read word is the command, a repeated
    START and three bytes: low, high and the PEC of all five before it.
    0x06 is the ambient and 0x07 the object's temperature, in 0.02 K."""

    def __init__(self, ambient=298.15, target=310.15):
        super().__init__(0x5A)
        self.ram = {0x06: round(ambient / 0.02), 0x07: round(target / 0.02)}
        self.at = 0

    def begin(self, read):
        self.at = 0

    def give(self):
        word = self.ram.get(self.pointer, 0)
        data = [word & 0xFF, word >> 8]
        data.append(pec([self.address << 1, self.pointer, self.address << 1 | 1] + data))
        self.at += 1
        return data[self.at - 1] if self.at <= 3 else 0xFF


class Edid(Part):
    """A monitor's 128 bytes on the DDC lines of VGA, DVI and HDMI: a
    memory at address 0x50 whose pointer moves on with every byte read. It
    is write protected: a byte written is acknowledged, as Microchip's
    AT24C02C does it, and changes nothing. Other makers may not
    acknowledge."""

    def __init__(self, data):
        super().__init__(0x50)
        self.data = bytes(data)

    def give(self):
        value = self.data[self.pointer % len(self.data)]
        self.pointer += 1
        return value
