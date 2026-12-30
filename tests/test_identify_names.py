"""Every name that mockingbird/identify.py can give, on a line made by hand.
Written by Claude; see docs/ai-use.md.

tests/test_identify.py has lines that the transmitter programs make. The
lines here are written down as levels and times from each protocol's own
description, so that a name, a format or a check which no program of the
repository sends is tried as well: the UART formats, the remote controls
without a program, a CAN identifier of 29 bits, CAN high. Each check that
makes a name is also tried with the check wrong, and the name has to go.

The lines go through lines.grab() and identify.search(), as a host would
run them: the tool gets the bytes and the CLKDIV and nothing else.
"""
import random

import pytest

from mockingbird import can, dht, framed, identify, lines, onewire

HZ = 50e6


def line(us, first=1, before=4000):
    """The level first for before microseconds, then the other level for us[0], first again for us[1] and so on;
    after the last length the line is at first and stays there"""
    edges, at = [], before * HZ / 1e6
    for length in us:
        edges.append(round(at))
        at += length * HZ / 1e6
    return lines.Line(first, edges + [round(at)] * (len(us) % 2))


def of_bits(bits, us, first=1):
    """A level for each bit time of us microseconds -> a line; the first and the last bit are the level at rest"""
    assert bits[0] == bits[-1] == first
    runs = lines.nrz(bits, 50 * us, first=first)
    return line([n / 50 for n in runs[1:-1]], first, before=4000 + runs[0] / 50)


def named(wire):
    """The line stays as it is for 80 ms after its last edge, so that the host sees it at rest"""
    return identify.search(lines.grab(wire, wire.edges[-1] + 4000000))


# ---- UART

def uart(form, data, us=8.68, pause=0, idle=1, before=()):
    """Frames of the format form ("7E2": 7 data bits, even parity, 2 stop bits), the low bit first, with pause bit
    times between them; before: bit times of low and of high ahead of the first frame, for a break"""
    size, parity, stops = int(form[0]), form[1], int(form[2])
    bits = [1] * 30 + [0] * (before[0] if before else 0) + [1] * (before[1] if before else 0)
    for byte in data:
        value = [byte >> k & 1 for k in range(size)]
        bits += [0, *value, *[sum(value) % 2 ^ (parity == "O")] * (parity != "N"), *[1] * (stops + pause)]
    return [b ^ 1 ^ idle for b in bits + [1] * 30]


FORMATS = {  # what was sent with no pause between the bytes: what the tool calls it
    "5N1": "5N1", "6N1": "6N1", "7N1": "7N1", "8N1": "8N1", "9N1": "9N1", "7E1": "7E1", "7O1": "7O1", "8E1": "8E1",
    "8O1": "8O1", "7N2": "8N1, or 7N2", "7E2": "7E2, or 8O1", "7O2": "7O2, or 8E1",
    "8N2": "8N2, or 8N1 with a pause after every byte", "8E2": "8E2, or 8E1 with a pause after every byte",
    "8O2": "8O2, or 8O1 with a pause after every byte"}


@pytest.mark.parametrize("form", FORMATS)
def test_a_uart_format(form):
    """Forty random bytes at 115200 baud in each of 15 formats, one after
    the other without a pause. Where two formats give the same line bit
    for bit, the answer has both: a second stop bit is a pause of one bit,
    and 7 data bits with a parity bit and 2 stop bits are 8 data bits with
    the other parity, for bytes that all have that parity. The format that
    was sent is always among those that the answer gives."""
    rng = random.Random(form)
    a = named(of_bits(uart(form, [rng.randrange(1 << int(form[0])) for _ in range(40)]), 8.68))
    assert a.text == "UART 115200 baud, " + FORMATS[form], a.text
    assert form in a.reading.names, a.reading.names
    assert a.bits >= identify.NEED and abs(a.reading.rate / 115200 - 1) < 0.01


@pytest.mark.parametrize("form, pause, text, names", [
    ("8N1", 1, "8N2, or 8N1 with a pause after every byte", ("8N2", "8N1")),
    ("8N1", 3, "8N with one or more stop bits", ("8N1", "8N2")),
    ("7E1", 1, "7E2, or 8O1", ("7E2", "8O1")),
    ("7O1", 1, "7O2, or 8E1", ("7O2", "8E1")),
    ("8E1", 1, "8E2, or 8E1 with a pause after every byte", ("8E2", "8E1")),
    ("7N1", 1, "8N1, or 7N2", ("8N1", "7N2")),
    ("5N1", 1, "6N1, or 5N2", ("6N1", "5N2"))])
def test_a_pause_after_every_byte_is_a_stop_bit(form, pause, text, names):
    """The same with a pause of whole bits after every byte. One bit of
    pause is a second stop bit, and the tool cannot know which it is: it
    gives both. 7E1 with such a pause is the line of 7E2, and of 8O1. For
    5 and 7 data bits without parity it gives the format with one bit more
    first, whose top bit is then 1 in every byte, and the line's own with
    2 stop bits beside it; 5N1 itself is not in the answer."""
    rng = random.Random(form + str(pause))
    a = named(of_bits(uart(form, [rng.randrange(1 << int(form[0])) for _ in range(40)], pause=pause), 8.68))
    assert a.text == "UART 115200 baud, " + text and a.reading.names == names, (a.text, a.reading.names)


def test_a_parity_that_few_bytes_show_comes_second():
    """Eight different bytes as 7E2: fewer than the ten that put 7 data
    bits first, so 8O1 comes first and 7E2 after it. And 8O1 with bytes
    of both parities is 8O1 alone."""
    a = named(of_bits(uart("7E2", list(b"ABCDEFGH") * 5), 8.68))
    assert a.text == "UART 115200 baud, 8O1, or 7E2" and a.reading.names == ("8O1", "7E2"), a.text
    a = named(of_bits(uart("8O1", b"Hello World!\r\n" * 3), 8.68))
    assert a.text == "UART 115200 baud, 8O1" and a.reading.names == ("8O1",), a.text


def test_a_rate_is_a_usual_one_within_2_percent_only():
    """115200 baud that is 1.5 % fast is printed as 115200; 2.3 % fast it
    is printed as measured, 117850 to half a percent. The tool takes a
    usual rate for the measured one within 2 %, and the page's tables
    count a printed rate as right within 2 % of the line's."""
    rng = random.Random(3)
    data = [rng.randrange(256) for _ in range(40)]
    a = named(of_bits(uart("8N1", data), 8.68 / 1.015))
    assert a.text == "UART 115200 baud, 8N1", a.text
    a = named(of_bits(uart("8N1", data), 8.68 / 1.023))
    assert a.family == "UART" and a.reading.baud is None and abs(a.reading.rate / 117850 - 1) < 0.005, a.text
    assert a.text == f"UART {a.reading.rate:.0f} baud, 8N1", a.text


def test_what_the_bytes_of_a_uart_belong_to():
    """LIN at 19200 baud: a break, 0x55, an identifier with its parity
    and the checksum. Modbus RTU at 9600 baud: two messages with the CRC
    right. DMX512: 250 kbaud, 2 stop bits, a break before each start code.
    MIDI by its rate alone."""
    rng = random.Random(1)
    bits = []
    for ident in (0x10, 0x21, 0x32):
        data = [rng.randrange(256) for _ in range(4)]
        pid = framed.lin_pid(ident)
        bits += uart("8N1", [0x55, pid, *data, framed.lin_checksum(data, pid)], before=(13, 1))
    a = named(of_bits(bits, 1e6 / 19200))
    assert a.text == "UART 19200 baud, 8N1, LIN" and a.bits >= identify.NEED, a.text

    bits = []
    for message in ([0x11, 0x03, 0x00, 0x6B, 0x00, 0x03], [0x11, 0x06, 0x00, 0x01, 0x00, 0x03]):
        crc = framed.crc16_modbus(message)
        bits += uart("8N1", [*message, crc & 255, crc >> 8]) + [1] * 40
        assert framed.crc16_modbus([*message, crc & 255, crc >> 8]) == 0
    a = named(of_bits(bits, 1e6 / 9600))
    assert a.text == "UART 9600 baud, 8N1, Modbus RTU", a.text

    slots = [rng.randrange(256) for _ in range(24)]
    bits = uart("8N2", [0, *slots], before=(25, 2)) + uart("8N2", [0, *slots], before=(25, 2))
    a = named(of_bits(bits, 4))
    assert a.text == "UART 250000 baud, 8N2, or 8N1 with a pause after every byte, DMX512", a.text

    a = named(of_bits(uart("8N1", [x for k in range(12) for x in (0x90, 0x30 + k, 0x40 + 3 * k)]), 32))
    assert a.text == "UART 31250 baud, 8N1, the rate of MIDI", a.text


def test_the_data_line_of_a_ps2_device():
    """Twenty scan codes, 8 bits with odd parity, 80 us a bit and some
    idle time after each: at 12.5 kbit/s, which is no usual UART rate, the
    name is PS/2. The same frames at 14400 baud are a UART, with PS/2
    beside it. With even parity neither says PS/2."""
    rng = random.Random(2)
    codes = [rng.randrange(256) for _ in range(20)]
    a = named(of_bits(uart("8O1", codes, pause=6), 80))
    assert a.family == "PS/2 data" and a.text == "PS/2 data the data line of a PS/2 device, 12.5 kbit/s (8O1)", a.text
    a = named(of_bits(uart("8O1", codes, pause=6), 1e6 / 14400))
    assert a.text == "UART 14400 baud, 8O with one or more stop bits, or the data line of a PS/2 device", a.text
    a = named(of_bits(uart("8E1", codes, pause=6), 80))
    assert a.family == "UART" and "PS/2" not in a.text, a.text


# ---- CAN

def can_29(ident, data):
    """A frame with a 29-bit identifier as it is on the bus: start, 11 bits, SRR 1, IDE 1, 18 bits, RTR, r1, r0, the
    length, the data, the CRC; stuffed; CRC delimiter, ACK, ACK delimiter, end of frame"""
    plain = ([0] + [ident >> k & 1 for k in range(28, 17, -1)] + [1, 1] + [ident >> k & 1 for k in range(17, -1, -1)]
             + [0, 0, 0] + [len(data) >> k & 1 for k in range(3, -1, -1)]
             + [byte >> k & 1 for byte in data for k in range(7, -1, -1)])
    return can.stuff(plain + can.crc15(plain)) + [1, 0, 1] + [1] * 7


def test_can_with_11_and_29_bits_and_upside_down():
    """Three frames at 500 kbit/s with the stuffing and the CRC right:
    with identifiers of 11 bits, of 29 bits, and of 29 bits on a line that
    rests low as CAN high does. One frame with a CRC bit turned is not
    CAN."""
    frames = [(0x123, [1, 2, 3]), (0x456, [0xDE, 0xAD, 0xBE, 0xEF]), (0x7FF, [])]
    short = [1] * 20 + [b for ident, data in frames for b in can.on_bus(ident, data) + [1] * 12]
    a = named(of_bits(short, 2))
    assert a.text == "CAN 500 kbit/s" and a.reading.data == [(0x123, False), (0x456, False), (0x7FF, False)], a.text
    long = [1] * 20 + [b for ident, data in frames for b in can_29(ident << 18 | 0x2ABCD, data) + [1] * 12]
    a = named(of_bits(long, 2))
    assert a.text == "CAN 500 kbit/s", a.text
    assert a.reading.data == sorted((ident << 18 | 0x2ABCD, True) for ident, _ in frames), a.reading.data
    a = named(of_bits([1 - b for b in long], 2, first=0))
    assert a.text == "CAN 500 kbit/s, inverted (as CAN high is)", a.text
    one = can.fields(0x123, [1, 2, 3])
    one[-3] ^= 1
    a = named(of_bits([1] * 20 + can.stuff(one) + [1, 0, 1] + [1] * 19, 2))
    assert a.family != "CAN", a.text


# ---- remote controls where the bit is the pause after a burst, as a receiver module gives them: low for a burst

def remote(unit, lead, pause, data, size):
    bits = [byte >> k & 1 for byte in data for k in range(8)][:size]
    return [lead * unit, pause * unit] + [x for bit in bits for x in (unit, (3 if bit else 1) * unit)] + [unit]


@pytest.mark.parametrize("name, unit, lead, pause, size", [
    ("NEC", 562.5, 16, 8, 32), ("Samsung", 562.5, 8, 8, 32), ("Sanyo", 562.5, 16, 8, 42), ("JVC", 525, 16, 8, 16)])
def test_a_remote_control(name, unit, lead, pause, size):
    """The four codes by their leader and their number of bits: NEC 9 and
    4.5 ms and 32 bits, Samsung 4.5 and 4.5 ms and 32, Sanyo 9 and 4.5 ms
    and 42, JVC 8.4 and 4.2 ms and 16. Two different messages each. None
    of the four has a check that the tool needs for the name, and JVC has
    none at all: docs/naming-a-signal.md says what follows from that."""
    us = []
    for data in ([0x04, 0xFB, 0x08, 0xF7, 0x15, 0x02], [0x45, 0xBA, 0x1A, 0xE5, 0x2A, 0x01]):
        us += remote(unit, lead, pause, data, size) + [40000]
    a = named(line(us[:-1], before=20000))
    assert a.family == name and a.text == name + " infrared remote control" and a.bits >= identify.NEED, a.text
    assert len(a.reading.data) == 2, a.reading.data


def test_the_repeat_code_of_nec_alone():
    """A key that is held, when the frame itself was before the capture:
    only the repeat code comes, 9 ms, 2.25 ms and a burst. The tool names
    it when the pause to the next one can be counted in the same capture
    as the burst of 0.56 ms, as here with 12 ms. A real remote control
    repeats every 108 ms, a pause of 96 ms: that is too long to count at
    any CLKDIV that shows the burst, and such a line is not named."""
    def held(pause):
        return line([x for _ in range(4) for x in (9000, 2250, 562.5, pause)][:-1], before=20000)
    a = named(held(12000))
    assert a.text == "NEC infrared remote control, only its repeat code", a.text
    a = named(held(96187.5))
    assert a.family is None, a.text


# ---- sensors and buses with one wire

def dht_line(data):
    """The host pulls low for 1 ms; the sensor answers 80 us low and 80 us high, then 40 bits, 50 us low and 26 or 70
    us high, the top bit of each byte first, and 50 us low at the end"""
    bits = [byte >> k & 1 for byte in data for k in range(7, -1, -1)]
    return [1000, 30, 80, 80] + [x for bit in bits for x in (50, 70 if bit else 26)] + [50]


def test_a_dht_sensor_and_its_checksum():
    """55.5 % and 21.5 degrees with the checksum right is a DHT22; the
    same 40 bits with the checksum one higher are not named."""
    data = dht.frame(55.5, 21.5)
    a = named(line(dht_line(data), before=200))
    assert a.text == "DHT humidity sensor, DHT22 (AM2302) by its values" and a.reading.data == [tuple(data)], a.text
    a = named(line(dht_line(data[:4] + [data[4] + 1]), before=200))
    assert a.family is None, a.text


def onewire_line(*data):
    """A reset of 480 us, a presence pulse of 120 us, then the bytes, the low bit first: a slot of 70 us begins with 6 us
    low for a 1 and 60 us low for a 0"""
    bits = [byte >> k & 1 for byte in data for k in range(8)]
    return [480, 30, 120, 330] + [x for bit in bits for x in ((6, 64) if bit else (60, 10))]


def test_one_wire_and_the_crc_of_a_rom_code():
    """Read ROM and the eight bytes of a ROM code. With the CRC
    right the code is 8 bits of evidence; with a wrong CRC the reset, the
    presence pulse and the command still give the name, with 8 bits less
    and no ROM code counted."""
    rom = list(onewire.rom_code(0x28, 0x0123456789AB))
    good = named(line(onewire_line(0x33, *rom), before=300))
    assert good.family == "1-Wire" and "1 ROM codes with the CRC right" in good.why[0], (good.text, good.why)
    bad = named(line(onewire_line(0x33, *rom[:7], rom[7] ^ 1), before=300))
    assert bad.family == "1-Wire" and "0 ROM codes with the CRC right" in bad.why[0], (bad.text, bad.why)
    assert good.bits - bad.bits == 8, (good.bits, bad.bits)


def cec_line(*blocks, last=None):
    """A start bit of 3.7 ms low and 0.8 ms high; a 1 is 0.6 ms low, a 0 is 1.5 ms low, in 2.4 ms; each block is 8
    bits, the top one first, the end-of-message bit and the acknowledge bit, which a follower pulls to 0.
    last: the block whose end-of-message bit is 1, the last one if nothing is said"""
    us = [3700, 800]
    for k, block in enumerate(blocks):
        end = k == (len(blocks) - 1 if last is None else last)
        for bit in [block >> n & 1 for n in range(7, -1, -1)] + [int(end), 0]:
            us += [600, 1800] if bit else [1500, 900]
    return us


def test_cec_and_its_end_of_message_bit():
    """Two messages of three and two blocks with the end-of-message bit
    in the last block only are CEC. With that bit in the first block of
    each, and not in the last, the line is not named."""
    def both(last):
        first, second = cec_line(0x40, 0x82, 0x10, last=last), cec_line(0x04, 0x36, last=last)
        return line(first[:-1] + [first[-1] + 20000] + second, before=20000)        # 20 ms of rest between the two
    a = named(both(None))
    assert a.text == "CEC the control wire of HDMI" and a.bits >= identify.NEED, a.text
    a = named(both(0))
    assert a.family is None, a.text


# ---- what has no name

def test_a_clock_too_fast_to_follow_is_refused():
    """A clock of 10 MHz, five clocks of the chip to a period. capture.s
    with CLKDIV 1 looks every two clocks and gets lengths that repeat, of
    a slower clock that is not there. The tool refuses lengths of fewer
    than ten ticks at CLKDIV 1 as a clock. A clock of 100 kHz is named."""
    fast = lines.Line(1, [2000 + (5 * k + 1) // 2 for k in range(4000)])
    a = named(fast)
    assert a.family is None, a.text
    slow = lines.Line(1, [2000 + 250 * k for k in range(4000)])
    a = named(slow)
    assert a.family == "clock" and a.text == "clock 100 kHz, high for 50 % of the time", a.text


class Fixed:
    """A reader that gives a reading with so many bits, whatever the capture is"""
    def __init__(self, family, bits):
        self.family, self.bits = family, bits

    def __call__(self, c):
        return identify.Reading(self.family, "", self.bits)


@pytest.mark.parametrize("readings, name", [
    ([("CAN", 12), ("SENT", 9.5)], None),           # 2.5 bits apart: the other one need not have 10 itself
    ([("CAN", 14), ("SENT", 9.5)], None),
    ([("CAN", 14.5), ("SENT", 9.5)], "CAN"),        # 5 more are enough
    ([("CAN", 30), ("UART", 26)], None),
    ([("RC-5", 23), ("Manchester", 24)], "RC-5"),   # the code that RC-5 is made of is no other reading of the line
    ([("Manchester", 24), ("SENT", 12)], "Manchester")])
def test_a_name_needs_ten_bits_and_five_more_than_any_other_reading(monkeypatch, readings, name):
    """The rule by itself, with readers that give fixed numbers of bits
    for a capture of a hundred lengths."""
    monkeypatch.setattr(identify, "READERS", tuple(Fixed(family, bits) for family, bits in readings))
    a = identify.identify([40, 60] * 50, 16)
    assert a.family == name, a.text
    if name is None:
        assert a.text == f"cannot tell: {readings[0][0]} or {readings[1][0]}", a.text
    monkeypatch.setattr(identify, "READERS", (Fixed("CAN", 9.9),))
    a = identify.identify([40, 60, 30, 70, 50, 20] * 20, 16)                # with 9.9 bits and no other reading
    assert a.family is None and a.text.startswith("cannot tell; the nearest is CAN"), a.text
