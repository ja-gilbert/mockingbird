"""A USB line as the chip's line unit meets it, for the tests of the unit and
of programs that use it: docs/isa-v1.md, "Line unit". Written by Claude; see
docs/ai-use.md.

Not the unit: model.Line is that. This is the far end of the cable and the
listener beside it. wave() turns packets into the levels of D+ and D- for
each clock, as a sender of any bit length puts them on the line, and read()
turns levels back into packets with the place of every edge, by the rules
of the standard alone: NRZI, a 0 stuffed after six 1s, both lines low for
the end. Neither uses model.py. The packets, PIDs and CRCs are those of
mockingbird/usb.py, which does not depend on the speed.

J is the idle level: D+ high and D- low at full speed, D+ low and D- high
at low speed. A packet is a list of bytes from the SYNC, 0x80, to its last
byte."""
from . import usb

FULL, LOW = 12_000_000, 1_500_000       # bits a second


def j_level(low=False):
    """-> (D+, D-) of J."""
    return (0, 1) if low else (1, 0)


def bit_levels(packet, low=False, stuff=True):
    """The line in each bit time of a packet -> [(D+, D-)], from the first
    bit of the SYNC to the J that ends the end of the packet. stuff=False
    leaves the stuffed bits out, which no sender may do."""
    j = j_level(low)
    k = (j[1], j[0])
    out, now, ones = [], j, 0
    for byte in packet:
        for n in range(8):
            if byte >> n & 1:
                ones += 1
            else:
                now, ones = (k if now == j else j), 0
            out.append(now)
            if ones == 6 and stuff:     # a stuffed 0, also after the last bit
                now, ones = (k if now == j else j), 0
                out.append(now)
    return out + [(0, 0), (0, 0), j]


def wave(packets, per, low=False, lead=8, gap=4, tail=8, shift=0.0, jitter=None):
    """Packets from a sender whose bit lasts per clocks -> (D+ levels, D-
    levels), one a clock. lead, gap and tail are bit times of idle before
    the first packet, between two, and after the last. Edges fall on whole
    clocks: an edge due at time t is at round(t + shift). jitter(n) -> the
    clocks, not whole ones, by which edge number n comes late (negative:
    early) before it is put on a whole clock, for a sender or a cable that
    moves single edges. A packet may also be a list of
    (D+, D-) levels, one a bit time, for a line that breaks the rules."""
    j = j_level(low)
    states = [j] * lead
    for p in packets:
        states += (p if p and isinstance(p[0], tuple) else bit_levels(p, low)) + [j] * gap
    states += [j] * tail
    dp, dn, t, edge = [], [], shift, 0
    for i, s in enumerate(states):
        t += per
        end = round(t)
        if jitter and i + 1 < len(states) and states[i + 1] != s:
            end = round(t + jitter(edge))
            edge += 1
        n = max(1, end - len(dp))
        dp += [s[0]] * n
        dn += [s[1]] * n
    return dp, dn


def apart(dp, dn, low_for=0, high_for=0, early=0):
    """The levels of wave() with the two lines crossing apart. Where J and K
    follow each other, both lines are low for low_for clocks: the one that
    rises waits so long. Or both are high for high_for clocks: the one that
    falls waits. Or both are high for `early` clocks before: the one that
    rises comes so much too soon. The end of a packet is left as it is."""
    out = (list(dp), list(dn))
    for c in range(1, len(dp)):
        was, now = (dp[c - 1], dn[c - 1]), (dp[c], dn[c])
        if was != now and was[0] != was[1] and now[0] != now[1]:
            for w in (0, 1):
                for k in range(c, min(c + (low_for if now[w] else high_for), len(dp))):
                    out[w][k] = was[w]
                if now[w]:
                    for k in range(max(c - early, 0), c):
                        out[w][k] = 1
    return out


def short_end(dp, dn, clocks, early=0, low=False):
    """The levels of wave() for one packet, with both lines low for `clocks`
    clocks in place of its end, beginning `early` clocks before its place."""
    j = j_level(low)
    at = next(c for c in range(len(dp)) if not dp[c] and not dn[c])
    n = next(k for k in range(len(dp) - at) if dp[at + k] or dn[at + k])
    out = (list(dp), list(dn))
    for c in range(at - early, at + n):
        for w in (0, 1):
            out[w][c] = 0 if c < at - early + clocks else j[w]
    return out


def read(dp, dn, per, low=False):
    """Levels of D+ and D-, one a clock -> [(packet, start, edges, eop)] for
    each packet on them: its bytes from the SYNC on, or None if it is not
    whole bytes or breaks the stuffing; the clock of its first edge; the
    clocks of all its edges, the two of the end included; and the clocks
    both lines were low. per is the nominal bit length in clocks: an edge
    that comes n bit lengths after the one before, to the nearest whole
    number, is n bit times."""
    j = j_level(low)
    out, t, n = [], 0, len(dp)
    while t < n:
        if (dp[t], dn[t]) == j:
            t += 1
            continue
        start, edges, bits, was, ok = t, [t], [], j, True
        level, since = (dp[t], dn[t]), t
        t += 1
        while t < n and level != (0, 0):
            if level == j and t - since > 8 * per:
                break                   # idle with no end: the packet was cut off
            if (dp[t], dn[t]) != level:
                run = round((t - since) / per)
                ok = ok and run >= 1
                bits += [0] + [1] * (run - 1)   # an edge is a 0, the bit times after it without one are 1s
                level, since = (dp[t], dn[t]), t
                edges.append(t)
            t += 1
        while t < n and (dp[t], dn[t]) == (0, 0):
            t += 1
        edges.append(t)
        whole = ok and level == (0, 0)
        out.append((_bytes(bits) if whole else None, start, edges, t - since if level == (0, 0) else 0))
    return out


def _bytes(bits):
    """The bits of a packet as the line carried them, stuffed bits included,
    -> its bytes, or None."""
    data, ones = [], 0
    for b in bits:
        if ones == 6:
            if b:
                return None             # a seventh 1
            ones = 0
            continue
        data.append(b)
        ones = ones + 1 if b else 0
    if len(data) % 8:
        return None
    return [sum(b << i for i, b in enumerate(data[k:k + 8])) for k in range(0, len(data), 8)]


def crc16_left(data):
    """What the engine's CRC register holds after the bytes of a data packet
    and its two CRC bytes went through it bit 0 first, with POLY 0xA001 and
    loaded with ones: 0xB001 for a packet whose CRC is right."""
    crc = 0xFFFF
    for byte in data:
        for k in range(8):
            crc = (crc >> 1) ^ (0xA001 if (crc ^ byte >> k) & 1 else 0)
    return crc


def setup_stage(addr=0, request=(0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00)):
    """The three packets of a SETUP stage as a host and a device send them:
    the token, DATA0 with the eight bytes of the request, and the device's
    ACK. The default request is GET_DESCRIPTOR for the device descriptor,
    the first thing a host asks of a device at address 0."""
    return [usb.token("SETUP", addr, 0), usb.data("DATA0", list(request)), usb.handshake("ACK")]
