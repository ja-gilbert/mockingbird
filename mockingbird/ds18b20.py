"""A DS18B20 temperature sensor for tests, and what the fourteen bytes of
programs/ds18b20_check.s say about a real one. Written by Claude; see
docs/ai-use.md. The wire, the strict device under it and the CRC are those of
onewire.py.

Sources: the data sheet (Analog Devices, DS18B20) for the session, the slots,
the ROM code and the longest conversion; the study of copies by Chris Petrich
(github.com/cpetrich/counterfeit_DS18B20) for FAMILIES and for the pattern of
a genuine ROM code. The study timed 12-bit conversions at room temperature."""
from dataclasses import dataclass

from . import onewire as ow

FAMILY, CONVERT = 0x28, 0x44
LONGEST_MS = 750                                 # the data sheet, 12 bits
FAMILIES = {"D1": (11, 11), "E": (21, 23), "C": (28, 30), "G": (226, 320), "A2": (325, 505), "D2": (460, 525),
            "A1": (580, 615), "A3": (577, 626), "B": (585, 730)}
GENUINE = FAMILIES["A1"]                         # the only one that Maxim makes
FIRST_US, POLL_US, ROUND_US = 1384, 75, 2        # slot n begins FIRST + byte 12 + n * POLL + (n >> 8) * ROUND after Convert T
TICKS = (11, 4)                                  # what bytes 1 and 2 leave out, see the program's header
ZERO = 8                                         # and byte 12


class Sensor(ow.Device):
    """An ow.Device that knows Read ROM, Skip ROM and Convert T. After Convert
    T each read slot that begins before convert clocks are over sends a 0, and
    the later ones a 1. blind: clocks after Convert T in which it sends ones
    whatever it does, as the study's family A3."""

    def __init__(self, rom, convert, blind=0, **more):
        super().__init__(rom, overdrive=False, **more)
        self.convert, self.blind, self.began = convert, blind, None

    def _fell(self, t):
        if self.began is not None:
            self._want = int(not self.blind <= t - self.began < self.convert)
        super()._fell(t)

    def _reset(self, *args):
        self.began = None
        super()._reset(*args)

    def _session(self):
        command = yield from self._byte("rom")
        if command == ow.READ_ROM:
            for byte in self.rom:
                yield from self._byte("sent", byte)
        elif command != ow.SKIP_ROM:
            return self._error(f"unknown ROM command 0x{command:02X}")
        command = yield from self._byte("taken")
        if command != CONVERT:
            return self._error(f"unknown function command 0x{command:02X}")
        self.began = self._t
        while True:
            yield 1


@dataclass(frozen=True)
class Reading:
    """The fourteen bytes, in units. after, pulse, zero: us. ms: the conversion,
    from the end of the command to the first slot with a 1, so up to 77 us too long."""
    after: int
    pulse: int
    rom: bytes
    crc: int
    zero: int
    polls: int

    @property
    def ms(self):
        return (FIRST_US + self.zero - ZERO + POLL_US * self.polls + ROUND_US * (self.polls >> 8)) / 1000


def read(data):
    data = bytes(data)
    assert len(data) == 14, f"a run gives 14 bytes, not {len(data)}"
    return Reading(data[0] + TICKS[0], data[1] + TICKS[1], data[2:10], data[10], data[11] + ZERO, (data[12] & 63) << 8 | data[13])


def report(data):
    """-> lines of text. It never says that a sensor is genuine: some copies
    are as slow as one, and one family has nearly its ROM pattern."""
    data, r = bytes(data), read(data)
    if data[1] == 255:
        return ["the wire stays low: a short, or no pull-up"]
    if data[1] == 0:
        return ["no sensor answers"]
    if r.crc or r.rom[0] != FAMILY:
        return [f"ROM code {r.rom.hex('-')}: " + ("the CRC is wrong: more than one sensor on the wire, or a bad contact" if r.crc
                                                   else "not a DS18B20, which begins with 28")]
    out, why = [f"ROM code {r.rom.hex('-')}, answers after {r.after} us for {r.pulse} us, holds a 0 for {r.zero} us"], []
    if r.rom[5:7] != b"\0\0":
        why.append("its ROM code is not 28-xx-xx-xx-xx-00-00-xx")
    elif r.rom[4] == 0:
        out.append("bytes 5 to 7 of the ROM code are 0: a genuine part more than 15 years old, or a copy of family A3")
    if r.polls == 0:
        why.append("it says at once that the conversion is over")
    elif r.polls == 0x3FFF:
        out.append("the conversion did not end in 1.2 s")
    else:
        out.append(f"conversion: {r.ms:.1f} ms; the study has {GENUINE[0]} to {GENUINE[1]} ms for genuine parts at 12 bits")
        if any(GENUINE[0] / part * 0.95 <= r.ms <= GENUINE[1] / part * 1.05 for part in (2, 4, 8)):
            out.append("a genuine part that is set to fewer bits is as fast as this")
        elif r.ms < GENUINE[0] * 0.95:
            why.append("it converts too fast")
    if r.polls == 0x3FFF or r.ms > LONGEST_MS:
        why.append(f"the data sheet allows {LONGEST_MS} ms")
    return out + ["not genuine: " + "; ".join(why) if why else "nothing here says that it is a copy, and nothing can say that it is genuine"]
