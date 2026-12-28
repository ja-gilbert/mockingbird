"""The host's side of programs/uart_tx_frames.s: what to push for a DMX512
frame, a Modbus RTU frame and a LIN frame, with the checksums those need,
and a reader of a UART line for the tests. Written by Claude; see
docs/ai-use.md."""

TICKS = 8                               # ticks in a bit of uart_tx_frames.s


def chunks(data):
    """Bytes as the program takes them: a count, 1 to 255, before each run."""
    data, out = list(data), []
    for k in range(0, len(data), 255):
        part = data[k:k + 255]
        out += [len(part), *part]
    return out


def brk(bits):
    """A break of bits bit times (and a tick), 2 to 256."""
    assert 2 <= bits <= 256
    return [0, bits - 1]


OFF = [0, 0]                            # lets the driver-enable pin go low


def dmx(slots, start_code=0, break_bits=25):
    """A DMX512 frame: break, mark, start code and up to 512 slots. 25 bit
    times at 250 kbaud are 100 us, where a transmitter's break is 92 us or
    more."""
    assert len(slots) <= 512
    return brk(break_bits) + chunks([start_code, *slots])


def crc16_modbus(data):
    """CRC-16/MODBUS: x^16 + x^15 + x^2 + 1 reflected, start 0xFFFF. It
    goes out low byte first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def modbus(address, function, payload):
    """A Modbus RTU frame, then the driver off -> (FIFO bytes, the frame)."""
    frame = [address, function, *payload]
    crc = crc16_modbus(frame)
    frame += [crc & 0xFF, crc >> 8]
    return chunks(frame) + OFF, frame


def lin_pid(ident):
    """A LIN identifier, 0 to 63, with its two parity bits above it."""
    bit = lambda k: (ident >> k) & 1
    p0 = bit(0) ^ bit(1) ^ bit(2) ^ bit(4)
    p1 = 1 ^ bit(1) ^ bit(3) ^ bit(4) ^ bit(5)
    return ident | p0 << 6 | p1 << 7


def lin_checksum(data, pid=None):
    """The inverted sum with the carry added back: over the data alone
    (classic) or with the protected identifier (enhanced, LIN 2)."""
    total = 0
    for byte in ([pid] if pid is not None else []) + list(data):
        total += byte
        if total > 0xFF:
            total -= 0xFF
    return total ^ 0xFF


def lin(ident, data, enhanced=True, break_bits=13):
    """A LIN frame as its master sends all of it: break, sync, protected
    identifier, data and checksum -> (FIFO bytes, the bytes on the line)."""
    pid = lin_pid(ident)
    frame = [0x55, pid, *data, lin_checksum(data, pid if enhanced else None)]
    return brk(break_bits) + chunks(frame), frame


def read(levels, bit):
    """A UART line, a level per clock, bit clocks a bit -> a list of
    ("byte", value, clock of its start bit), ("break", clocks low, clock)
    and ("error", what, clock). A byte is a start bit, eight bits read in
    their middle, bit 0 first, and a stop bit; a line that is low at the
    stop bit and stays low for 11 bit times or more is a break."""
    out, t = [], 0
    while t < len(levels):
        if levels[t]:
            t += 1
            continue
        mid = [levels[int(t + (k + 0.5) * bit)] if int(t + (k + 0.5) * bit) < len(levels) else 1 for k in range(10)]
        if mid[0]:
            out.append(("error", "a start bit shorter than half a bit", t))
            t += 1
        elif mid[9]:
            out.append(("byte", sum(b << i for i, b in enumerate(mid[1:9])), t))
            t = int(t + 9.5 * bit)
        else:
            end = next((k for k in range(t, len(levels)) if levels[k]), len(levels))
            out.append(("break", end - t, t) if end - t >= 11 * bit and not any(mid) else ("error", "no stop bit", t))
            t = end
    return out


# ---- the receiving side: programs/dmx512_rx.s

GO = [1, 1]                             # what the host pushes for one frame: two bytes, any values


def line(parts, bit, stop=2):
    """A UART line, a level per clock, bit clocks a bit. parts: ("high",
    clocks), ("low", clocks) and ("bytes", data[, clocks of mark after
    each]): a start bit, eight bits, bit 0 first, and stop stop bits."""
    out = []
    for kind, what, *more in parts:
        if kind == "bytes":
            for byte in what:
                out += [0] * bit
                for k in range(8):
                    out += [(byte >> k) & 1] * bit
                out += [1] * (stop * bit + (more[0] if more else 0))
        else:
            out += [1 if kind == "high" else 0] * int(what)
    return out


def dmx_line(slots, bit, start_code=0, break_bits=22, mark_bits=2, between=0):
    """The parts of a DMX512 frame for line(): a break of 88 us, the
    shortest a receiver has to take, a mark of 8 us, the start code and the
    slots, with between clocks of mark after each."""
    return [("low", break_bits * bit), ("high", mark_bits * bit), ("bytes", [start_code, *slots], between)]
