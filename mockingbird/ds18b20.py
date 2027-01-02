"""A DS18B20 temperature sensor for tests, and what the fourteen bytes of
programs/ds18b20_check.s say about a real one. Written by Claude; see
docs/ai-use.md. The wire, the strict device under it and the CRC are those of
onewire.py.

Sources: the data sheet (Analog Devices, DS18B20) for the session, the slots,
the ROM code and the longest conversion; the study of copies by Chris Petrich
(github.com/cpetrich/counterfeit_DS18B20) for FAMILIES and for the pattern of
a genuine ROM code. The study timed 12-bit conversions at 5 V and room
temperature. The data sheet has no shortest time. So TOO_FAST is a choice made
here, and nobody has measured a genuine part at 3.3 V against it."""
from dataclasses import dataclass

from . import onewire as ow

FAMILY, CONVERT = 0x28, 0x44
LONGEST_MS = 750                                 # the data sheet, 12 bits
FAMILIES = {"D1": (11, 11), "E": (21, 23), "C": (28, 30), "G": (226, 320), "A2": (325, 505), "D2": (460, 525),
            "A1": (580, 615), "A3": (577, 626), "B": (585, 730)}
GENUINE = FAMILIES["A1"]                         # the only one that Maxim makes
MARGIN = 0.05                                    # around those times, in which no time is held against a sensor
TOO_FAST = GENUINE[0] * (1 - MARGIN)             # ms: a conversion that is shorter says "not genuine"
FIRST_US, POLL_US, ROUND_US = 1384, 75, 2        # at ticks of 1 us: slot n begins FIRST + byte 12 + n * POLL + (n >> 8) * ROUND after Convert T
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
    from the end of the command to the first slot with a 1, so up to 77 us too long.
    least: to the slot before, the last with a 0, when it was still at work."""
    after: float
    pulse: float
    rom: bytes
    crc: int
    zero: float
    polls: int
    tick: float = 1

    def slot(self, n):
        return ((FIRST_US - ZERO + POLL_US * n + ROUND_US * (n >> 8)) * self.tick + self.zero) / 1000

    @property
    def ms(self):
        return self.slot(self.polls)

    @property
    def least(self):
        return self.slot(self.polls - 1) if self.polls else 0


def read(data, tick=1):
    """tick: us, which is CLKDIV divided by the clock in MHz: 1 for CLKDIV 50 at 50 MHz."""
    data = bytes(data)
    assert len(data) == 14, f"a run gives 14 bytes, not {len(data)}"
    after, pulse, zero = ((count + more) * tick for count, more in ((data[0], TICKS[0]), (data[1], TICKS[1]), (data[11], ZERO)))
    return Reading(after, pulse, data[2:10], data[10], zero, (data[12] & 63) << 8 | data[13], tick)


def report(data, tick=1):
    """-> lines of text, the verdict last. It never says that a sensor is
    genuine: some copies are as slow as one, and one family has nearly its ROM
    pattern. tick: as for read()."""
    data, r = bytes(data), read(data, tick)
    if data[1] == 255:
        return ["the wire stays low: a short, or no pull-up"]
    if data[1] == 0:
        return ["no sensor answers"]
    if r.crc or r.rom[0] != FAMILY:
        return [f"ROM code {r.rom.hex('-')}: " + ("the CRC is wrong: more than one sensor on the wire, or a bad contact" if r.crc
                                                   else "not a DS18B20, which begins with 28")]
    out, why = [f"ROM code {r.rom.hex('-')}, answers after {r.after:.0f} us for {r.pulse:.0f} us, holds a 0 for {r.zero:.0f} us"], []
    if r.rom[5:7] != b"\0\0":
        why.append("its ROM code is not 28-xx-xx-xx-xx-00-00-xx")
    elif r.rom[4] == 0:
        out.append("bytes 5 to 7 of the ROM code are 0: a genuine part more than 15 years old, or a copy of family A3")
    if r.polls == 0:
        out.append("no time: the sensor says at once that it is done. Check that its supply pin is connected: a part fed from the wire cannot be timed")
    elif r.polls == 0x3FFF:
        out.append("the conversion did not end in 1.2 s")
    else:
        out.append(f"conversion: {r.ms:.1f} ms; the study has {GENUINE[0]} to {GENUINE[1]} ms for genuine parts at 12 bits and 5 V")
        if any(GENUINE[0] / part * (1 - MARGIN) <= r.ms <= GENUINE[1] / part * (1 + MARGIN) for part in (2, 4, 8)):
            out.append("a genuine part that is set to fewer bits is as fast as this")
        elif r.ms < TOO_FAST:
            out.append("this counts only if its supply pin is connected, and if a part known to be genuine is slower on the same bench")
            why.append(f"it converts too fast, in less than {TOO_FAST:.0f} ms")
    if r.polls == 0x3FFF or r.least > LONGEST_MS:
        why.append(f"the data sheet allows {LONGEST_MS} ms")
    if r.polls == 0 and not why:
        return out + ["no verdict: the ROM code has the pattern of a genuine part, and so have some copies"]
    return out + ["not genuine: " + "; ".join(why) if why else "nothing here says that it is a copy, and nothing can say that it is genuine"]
