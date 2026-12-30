"""The host's side of programs/bmc_tx.s and programs/bmc_rx.s: biphase mark
code, and two protocols on it, USB Power Delivery's packets and Qi's.
Written by Claude; see docs/ai-use.md."""
import zlib

HALF = 12                       # ticks in half a bit of bmc_tx.s


# ---- the code

def halves(bits, before=1):
    """The line's level in every half bit: an edge at the start of each
    bit, and one in the middle of a 1. before: the level of the half bit
    before the first."""
    out, level = [], before
    for bit in bits:
        level ^= 1
        out.append(level)
        level ^= bit
        out.append(level)
    return out


def ending(bits):
    """What bmc_tx.s puts after the last bit, as (level, ticks)."""
    return [(0, 16)] if halves(bits)[-1] else [(1, 24), (0, 16)]


def push(bits):
    """Bits -> what the host pushes to bmc_tx.s for a frame: bytes less
    one, bits of the first byte less one, and the levels of the second
    halves, bit 0 first."""
    bits = list(bits)
    assert 1 <= len(bits) <= 2048
    seconds = halves(bits)[1::2]
    first = len(bits) % 8 or 8
    parts = [seconds[:first]] + [seconds[k:k + 8] for k in range(first, len(bits), 8)]
    return [len(parts) - 1, first - 1] + [sum(b << k for k, b in enumerate(part)) for part in parts]


def pop(data):
    """The bytes popped from bmc_rx.s for one frame -> its bits after the
    first, whose value cannot be told."""
    *whole, last = data
    assert last, "no mark in the last byte"
    seconds = [(byte >> k) & 1 for byte in whole for k in range(8)]
    at = (last & -last).bit_length()                # the mark is the lowest 1
    seconds += [(last >> k) & 1 for k in range(at, 8)]
    return [int(a == b) for a, b in zip(seconds, seconds[1:])]


# ---- USB Power Delivery: 4b5b symbols, a preamble and a CRC

SYMBOLS = [0b11110, 0b01001, 0b10100, 0b10101, 0b01010, 0b01011, 0b01110, 0b01111,
           0b10010, 0b10011, 0b10110, 0b10111, 0b11010, 0b11011, 0b11100, 0b11101]
SYNC1, SYNC2, RST1, RST2, EOP = 0b11000, 0b10001, 0b00111, 0b11001, 0b01101
SOP, HARD_RESET = [SYNC1, SYNC1, SYNC1, SYNC2], [RST1, RST1, RST1, RST2]
PREAMBLE = [0, 1] * 32


def lsb(value, n):
    return [(value >> k) & 1 for k in range(n)]


def pd_header(kind, objects=0, ident=0, source=1, revision=1):
    """A message header of 16 bits; source: the power and data role."""
    return kind | source << 5 | revision << 6 | source << 8 | ident << 9 | objects << 12


def pd_message(header, objects=()):
    """A packet to the port partner, in bits: preamble, SOP, the header and
    the data objects of 32 bits, their CRC-32, and EOP."""
    assert (header >> 12) & 7 == len(objects)
    data = header.to_bytes(2, "little") + b"".join(o.to_bytes(4, "little") for o in objects)
    data += zlib.crc32(data).to_bytes(4, "little")
    symbols = SOP + [SYMBOLS[n] for byte in data for n in (byte & 15, byte >> 4)] + [EOP]
    return PREAMBLE + [bit for symbol in symbols for bit in lsb(symbol, 5)]


def pd_hard_reset():
    return PREAMBLE + [bit for symbol in HARD_RESET for bit in lsb(symbol, 5)]


def pd_read(bits):
    """Bits from the line -> (header, [objects]), or "hard reset", or None
    where there is no whole packet with a good CRC. The preamble may have
    lost its beginning, and bits after EOP do not matter."""
    def symbols(at):
        return [sum(b << k for k, b in enumerate(bits[i:i + 5])) for i in range(at, len(bits) - 4, 5)]
    for at in range(len(bits) - 19):
        found = symbols(at)
        if found[:4] == HARD_RESET:
            return "hard reset"
        if found[:4] == SOP:
            rest = found[4:]
            if EOP not in rest or any(s not in SYMBOLS for s in rest[:rest.index(EOP)]):
                return None
            nibbles = [SYMBOLS.index(s) for s in rest[:rest.index(EOP)]]
            data = bytes(a | b << 4 for a, b in zip(nibbles[::2], nibbles[1::2]))
            if len(nibbles) % 2 or len(data) < 6 or zlib.crc32(data[:-4]) != int.from_bytes(data[-4:], "little"):
                return None
            header = int.from_bytes(data[:2], "little")
            objects = [int.from_bytes(data[k:k + 4], "little") for k in range(2, len(data) - 4, 4)]
            return (header, objects) if len(objects) == (header >> 12) & 7 else None
    return None


# ---- Qi: the packets of a power receiver to its transmitter

def qi_size(header):
    """The bytes of a packet's message, which its header tells."""
    if header < 0x20:
        return 1 + header // 32
    if header < 0x80:
        return 2 + (header - 0x20) // 16
    if header < 0xE0:
        return 8 + (header - 0x80) // 8
    return 20 + (header - 0xE0) // 4


def qi_packet(header, message, preamble=11):
    """A packet in bits: a preamble of 11 to 25 ones, the header, the
    message and their XOR, each byte with a start bit 0, eight bits, bit 0
    first, odd parity, and a stop bit 1. In front is a 0, which bmc_tx.s
    sends as one bit time of low: on a line that idles low the first edge
    is then the start of the preamble's first bit."""
    assert 11 <= preamble <= 25 and len(message) == qi_size(header)
    data, total = [header, *message], 0
    for byte in data:
        total ^= byte
    bits = [0] + [1] * preamble
    for byte in data + [total]:
        bits += [0] + lsb(byte, 8) + [1 - bin(byte).count("1") % 2, 1]
    return bits


def qi_read(bits):
    """Bits from the line -> (header, [message]), or None where there is no
    whole packet: four ones and a start bit begin it; every parity and stop
    bit and the checksum have to be right. Before it there may be other bits,
    from a line that was not quiet.

    The header's start bit may be missing. In a row of ones an edge can be the
    start of a bit or its middle, and where a preamble's first edge was a
    middle, bmc_rx.s takes all of them for starts. The first 0, which is the
    start bit, puts it right and is not read: the header follows the ones.
    Its low bits may be ones themselves, at most seven of them before a 0, so
    a header is looked for at the 0 that ends a row of ones and up to seven
    bits before it, and nowhere else in the row. Ten ones in a row would also
    read as a header 0xFF with its parity and stop bit, and a long preamble
    has ten ones: a packet with the header 0xFF whose start bit is missing is
    therefore not read."""
    for at in range(4, len(bits)):
        if bits[at - 4:at] == [1, 1, 1, 1]:
            ones = 0
            while ones < 8 and at + ones < len(bits) and bits[at + ones]:
                ones += 1
            packet = ones < 8 and (qi_message(bits[at + ones:]) or qi_message([0] + bits[at:]))
            if packet:
                return packet
    return None


def qi_message(bits):
    """Bits from the header's start bit on -> (header, [message]) or None"""
    data, total = [], 0
    while not data or len(data) < qi_size(data[0]) + 2:
        part, bits = bits[:11], bits[11:]
        if len(part) < 11 or part[0] or not part[10] or sum(part[1:10]) % 2 == 0:
            return None
        data.append(sum(b << k for k, b in enumerate(part[1:9])))
        total ^= data[-1]
    return None if total else (data[0], data[1:-1])
