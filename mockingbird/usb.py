"""Low-speed USB packets, for programs/usb_tx.s and programs/usb_rx.s and
their tests. Written by Claude; see docs/ai-use.md.

A packet here is a list of bytes from the SYNC, 0x80, to its last byte. On
the lines a bit time is J (D+ low, D- high, which is also the idle state of
low speed), K (D+ high, D- low) or SE0 (both low). Bytes go bit 0 first, a 0
swaps the lines and a 1 leaves them (NRZI), a 0 is stuffed after six 1s, and
a packet ends with SE0 for two bit times and J for one.

The engine has no XOR, so the CRCs are computed here, on the host's side:
CRC5 over the 11 bits of a token, CRC16 over the data bytes. The listener
gives levels, and parse() turns them back into bytes."""

J, K, SE0 = "J", "K", "0"
BIT = 100 / 3                           # clocks of 20 ns in a bit of 1.5 Mbit/s
PID = {"OUT": 0x1, "IN": 0x9, "SOF": 0x5, "SETUP": 0xD, "DATA0": 0x3, "DATA1": 0xB, "ACK": 0x2, "NAK": 0xA, "STALL": 0xE}


def crc5(value):
    """CRC5 (x^5 + x^2 + 1) of the 11 bits of a token, bit 0 first -> the
    five bits as they follow bit 10 of the token, the first on the line in
    bit 0."""
    crc = 0x1F
    for k in range(11):
        top = (crc >> 4) & 1
        crc = (crc << 1) & 0x1F
        if ((value >> k) & 1) ^ top:
            crc ^= 0x05
    return int(f"{crc ^ 0x1F:05b}"[::-1], 2)


def crc16(data):
    """CRC16 (x^16 + x^15 + x^2 + 1) of data bytes -> 16 bits, to be sent
    low byte first."""
    crc = 0xFFFF
    for byte in data:
        for k in range(8):
            top = (crc >> 15) & 1
            crc = (crc << 1) & 0xFFFF
            if ((byte >> k) & 1) ^ top:
                crc ^= 0x8005
    return int(f"{crc ^ 0xFFFF:016b}"[::-1], 2)


def pid(name):
    """The PID byte: four bits and the same four inverted above them."""
    return PID[name] | (PID[name] ^ 0xF) << 4


def token(name, addr, endp):
    v = addr | endp << 7
    v |= crc5(v) << 11
    return [0x80, pid(name), v & 0xFF, v >> 8]


def data(name, payload=()):
    c = crc16(payload)
    return [0x80, pid(name), *payload, c & 0xFF, c >> 8]


def handshake(name):
    return [0x80, pid(name)]


def bits_of(packet):
    return [(byte >> k) & 1 for byte in packet for k in range(8)]


def symbols(packet):
    """The line state in each bit time, from the first K of the SYNC to the
    J that ends the end of packet."""
    out, state, ones = [], J, 0
    for bit in bits_of(packet):
        if bit:
            ones += 1
        else:
            state, ones = (K if state == J else J), 0
        out.append(state)
        if ones == 6:                   # a stuffed 0, also after the last bit
            state, ones = (K if state == J else J), 0
            out.append(state)
    return out + [SE0, SE0, J]


def for_fifo(packet):
    """The bytes the host pushes for usb_tx.s: the packet's bits seven to a
    byte, the first in bit 0, a 1 above the last of the byte, then 0x00."""
    bits = bits_of(packet)
    parts = [bits[k:k + 7] for k in range(0, len(bits), 7)]
    return [sum(b << i for i, b in enumerate(part)) | 1 << len(part) for part in parts] + [0]


def wire(packets, bit=BIT, gap=2, lead=400, shift=0.0, tail=600):
    """Packets from a sender whose bit is bit clocks long, as (D+, D-), a
    level per clock each: lead clocks of idle, then each packet and gap bit
    times of idle after it (two is the least the standard allows between
    packets), then tail clocks of idle. Edges fall on whole clocks."""
    states = [s for p in packets for s in symbols(p) + [J] * gap]
    dp, dm, t = [0] * lead, [1] * lead, lead + shift
    for s in states:
        n = round(t + bit) - round(t)
        t += bit
        dp += [1 if s == K else 0] * n
        dm += [1 if s == J else 0] * n
    return dp + [0] * tail, dm + [1] * tail


def from_fifo(popped):
    """What the host popped from usb_rx.s -> for each packet the levels of
    D+ per bit time, from the first K. A 0x00 ends a packet; eight 0s stand
    for it here, since D+ is low from the end of a packet on."""
    out, now = [], []
    for byte in popped:
        if byte:
            now += [(byte >> k) & 1 for k in range(8)]
        elif now:
            out.append(now + [0] * 8)
            now = []
    return out


def parse(levels):
    """The levels of D+ per bit time, from the first K -> the packet's bytes,
    or None. The NRZI coding and the stuffing are undone here.

    D+ is low in J and in SE0, so the levels do not show where the end of
    packet begins. A packet is whole bytes, and that settles it. After its
    last bit the levels read as 1s, up to a seventh 1 in a row, which no
    packet has; or, when the packet ended in K, as one 0 and then those. So
    there are one to seven bits too many, and never eight."""
    bits, was, ones = [], 0, 0
    for level in levels:
        bit = 1 if level == was else 0
        was = level
        if ones == 6:
            if bit:
                break                   # a seventh 1: past the end
            ones = 0                    # a stuffed 0
            continue
        bits.append(bit)
        ones = ones + 1 if bit else 0
    else:
        return None
    if len(bits) % 8 == 0 or len(bits) < 16:
        return None
    bits = bits[:len(bits) - len(bits) % 8]
    return [sum(b << i for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8)]


def check(packet):
    """'' for a packet with a SYNC, a PID with its inverted bits, the length
    of its kind and a right CRC; else what is wrong with it."""
    if not packet or len(packet) < 2 or packet[0] != 0x80:
        return "no SYNC"
    if (packet[1] & 0xF) ^ (packet[1] >> 4) != 0xF:
        return "the PID's inverted bits"
    name = next((n for n, v in PID.items() if v == packet[1] & 0xF), None)
    if name in ("ACK", "NAK", "STALL"):
        return "" if len(packet) == 2 else "length"
    if name in ("OUT", "IN", "SOF", "SETUP"):
        v = packet[2] | packet[3] << 8 if len(packet) == 4 else None
        return "length" if v is None else "" if crc5(v & 0x7FF) == v >> 11 else "CRC5"
    if name in ("DATA0", "DATA1"):
        if len(packet) < 4:
            return "length"
        return "" if crc16(packet[2:-2]) == packet[-2] | packet[-1] << 8 else "CRC16"
    return "an unknown PID"
