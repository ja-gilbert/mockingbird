"""Names an unknown signal from what programs/capture.s measured on it.
Written by Claude; see docs/ai-use.md.

capture.s pushes how long a line is low, how long it is then high, and so on.
identify() takes those bytes and the CLKDIV that the engine ran at, and gives
the protocol, its rate and how sure that is, or says that it cannot tell.
search() does it for a line that capture.s can be run on again, and finds the
CLKDIV by itself. docs/naming-a-signal.md has what both were tried on, and
what they got wrong.

How it decides. Every reader below takes the capture for one protocol and
counts the checks of that protocol that came out right and could have failed:
a stop bit, a parity bit, a checksum. A check that a line with something else
on it passes half of the time is one bit of evidence, and a CRC of 15 bits is
15. The same bytes a second time are no news and do not count again. A check
that fails takes WRONG bits off, and what had to be chosen costs some too: a
rare format, an odd rate, another unit of time. A name needs NEED bits, and
MARGIN more than any other reading of the capture has, whether that one has
NEED bits or not; only the code that a protocol is made of, Manchester under
RC-5, is no other reading. Below that the answer is "cannot tell", with the
nearest reading beside it. Where two UART formats give the same line, the
answer has both; formats() says which.

    python -m mockingbird.identify CLKDIV [file]

reads the bytes in hex, a line for every piece that has nothing lost inside.
"""
import copy
import sys
from collections import Counter
from dataclasses import dataclass, field
from math import inf, log2

from mockingbird import bmc, can, capture, framed, onewire, usb

LONG, MOST = capture.LONG, 515          # the byte for a phase that was too long to count: 515 ticks or more
NEED, MARGIN, WRONG = 10, 5, 4          # bits of evidence, see above


@dataclass
class Reading:
    """The capture taken for one protocol. rate is in bits or periods per second; data is what was read."""
    family: str
    text: str
    bits: float
    why: list = field(default_factory=list)
    rate: float = None
    data: list = field(default_factory=list)


@dataclass
class Answer:
    """family is None for "cannot tell", and text says why. found has every reading, the best first; clkdivs the
    CLKDIVs that would show more of this line; grid what bit_time() says of a line without a name; count how many
    lengths there were, and tried the CLKDIVs that search() used."""
    family: str
    text: str
    bits: float = 0.0
    why: list = field(default_factory=list)
    reading: Reading = None
    found: list = field(default_factory=list)
    clkdivs: list = field(default_factory=list)
    grid: tuple = None
    clkdiv: int = 0
    count: int = 0
    tried: list = field(default_factory=list)


class Lengths:
    """A capture in microseconds: pieces of [(level, us), ...], with us = inf for a phase that was too long to count.
    capture.s finds every edge 0 to 2 ticks late and loses no time between two, so the sum of any row of lengths is
    right to err, 2 ticks."""

    def __init__(self, pieces, clkdiv, hz):
        self.clkdiv, self.clock = clkdiv, 1e6 / hz
        self.tick = clkdiv * self.clock
        self.err, self.most = 2 * self.tick, MOST * self.tick
        self.pieces = [[(k & 1, inf if n == LONG else (2 * n + 5 + (k > 0 and piece[k - 1] == LONG)) * self.tick)
                        for k, n in enumerate(piece)] for piece in pieces if len(piece)]

    def like(self, pieces):
        """The same capture with other lengths in it"""
        new = copy.copy(self)
        new.pieces = [piece for piece in pieces if piece]
        return new

    def every(self, level=None):
        """All lengths that were counted"""
        return [t for piece in self.pieces for lv, t in piece if t < inf and level in (None, lv)]

    def pairs(self, level):
        """[(us at this level, us at the other after it), ...] of every piece"""
        return [[(a, b) for (lv, a), (_, b) in zip(piece, piece[1:]) if lv == level] for piece in self.pieces]

    def low_end(self):
        """The length that one of twenty is shorter than, as one of twenty may be a spike"""
        return sorted(t for piece in self.pieces for _, t in piece)[sum(map(len, self.pieces)) // 20]

    def near(self, t, want, part=0.15):
        """Is t the time want? One too long to count is, if want would have been."""
        return want > 0.95 * self.most if t == inf else abs(t - want) <= part * want + self.err


# ---- the unit of time in the lengths

def shortest(c):
    """The middle of the shortest lengths that come often: 2 % of all or more, within a quarter of each other"""
    lengths = sorted(c.every())
    need = max(2, len(lengths) // 50)
    for k in range(len(lengths) - need + 1):
        top = lengths[k] * 1.25 + c.err
        if lengths[k + need - 1] <= top:
            group = [t for t in lengths[k:] if t <= top]
            return sum(group) / len(group)
    return None


def unit(c, guess, top, level=None):
    """The unit near guess that the lengths up to top units are multiples of, and by how much the low ones are longer
    and the high ones shorter than that: a wire that falls faster than it rises does this. Least squares."""
    T, d = guess, 0.0
    for _ in range(4):
        points = [(max(1, round((t - s * d) / T)), s, t) for lv, s in ((0, 1), (1, -1)) if level in (None, lv)
                  for t in c.every(lv) if t < (top + 0.5) * T]
        if len(points) < 3:
            break
        n, kk, ks = len(points), sum(k * k for k, _, _ in points), sum(k * s for k, s, _ in points)
        kt, st = sum(k * t for k, _, t in points), sum(s * t for _, s, t in points)
        det = kk * n - ks * ks
        a, b = ((kt * n - st * ks) / det, (kk * st - ks * kt) / det) if det > 0.02 * kk * n else (kt / kk, 0.0)
        if not 0.8 * T < a < 1.25 * T or abs(b) > 0.35 * a:
            a, b = sum(t for _, _, t in points) / sum(k for k, _, _ in points), 0.0
        T, d = a, b
    return T, d


def in_units(c, piece, T, d, loose=0.25):
    """[(level, how many units)]: 0 for a length that is no multiple, inf for one too long to count"""
    out = []
    for lv, t in piece:
        x = (t - (d if lv == 0 else -d)) / T
        out.append((lv, x if x == inf else round(x) if x > 12 or abs(x - round(x)) <= loose + c.err / T else 0))
    return out


def nearest(rate, table, part=0.02):
    """The usual rate that a measured one is taken for and printed as: within 2 %"""
    best = min(table, key=lambda r: abs(log2(r / rate)))
    return best if abs(best / rate - 1) <= part else None


def si(rate, what):
    size, name = (1e6, "M") if rate > 999900 else (1e3, "k") if rate > 999.9 else (1, "")
    return f"{rate / size:.4g} {name}{what}"


def number(bits):
    """Bits, the lowest first -> a number"""
    return sum(b << k for k, b in enumerate(bits))


def octets(bits, top_first=False):
    """Bits in the order they came -> bytes; a rest is dropped"""
    return [number(bits[at:at + 8][::-1] if top_first else bits[at:at + 8]) for at in range(0, len(bits) - 7, 8)]


# ---- UART, and what its bytes belong to: LIN, Modbus RTU, DMX512, MIDI

BAUDS = [300, 600, 1200, 2400, 4800, 9600, 10400, 14400, 19200, 28800, 31250, 38400, 57600, 74880, 76800, 115200,
         128000, 153600, 230400, 256000, 460800, 576000, 921600]
ROUND = [62500, 100e3, 125e3, 250e3, 500e3, 1e6, 1.5e6, 2e6]            # other buses have these rates as well
FORMATS = {                             # data bits, parity, stop bits, and what the choice costs
    "8N1": (8, "", 1, 1), "8N2": (8, "", 2, 2), "7N1": (7, "", 1, 3), "8E1": (8, "E", 1, 3), "8O1": (8, "O", 1, 3),
    "7E1": (7, "E", 1, 3), "7O1": (7, "O", 1, 3), "9N1": (9, "", 1, 4), "6N1": (6, "", 1, 4), "5N1": (5, "", 1, 4)}


@dataclass
class Uart(Reading):
    format: str = ""                    # data bits, parity and stop bits, as far as they were seen
    names: tuple = ()                   # every format that gives this same line, as "8N1"; the first is format's
    form: str = ""                      # the one of FORMATS that the frames were read as
    baud: float = None                  # the usual rate that this is, if it is one
    idle: int = 1                       # the level of the line at rest
    ps2: bool = False                   # it may be the data line of a PS/2 device too
    each: tuple = ()                    # the frames of every piece
    use: str = ""                       # LIN, DMX512, ...


@dataclass
class Frame:
    begin: float                        # us from the start of the piece
    byte: object                        # a number, None for a wrong frame, "break" for a line that never idles in it
    gap: float                          # bits from its end to the next edge like the one that began it
    late: bool                          # was the last edge in it as late as it can be?
    falls: list                         # (bits, us) from the start bit's edge to each later edge like it


def uart(c):
    found, m = [], shortest(c)
    for idle in (1, 0):
        starts = c.every(1 - idle)
        for part in (1, 2, 3):          # the shortest length is one bit, or two or three
            if m is None or len(starts) < 4 or m / part < 4 * c.err:
                continue
            T, d = unit(c, m / part, 9.1, level=1 - idle)
            d = d if idle else -d       # by how much the line is longer away from idle than whole bits
            whole = [round((t - d) / T) for t in starts if t < 9.6 * T]
            if part == 1 or sum(k % part > 0 for k in whole) >= 0.1 * len(whole):       # or a longer unit does as well
                found += [r for name in FORMATS for r in [uart_reading(c, idle, T, d, name, part - 1)] if r]
    if not found:
        return None
    r = max(found, key=lambda r: r.bits)
    other = max((x for x in found if x.idle != r.idle and x.bits > r.bits - MARGIN), key=lambda x: x.bits, default=None)
    if other:                           # nothing shows the level at rest: then the usual one, high, is given
        r = r if r.idle else other
        r.why.append("no pause is long enough to show the level at rest: inverted it could be read as well")
    if r.form[0] == "8":
        bus(r)
    if r.ps2 and not r.baud:
        r.family, r.text = "PS/2 data", f"the data line of a PS/2 device, {si(r.rate, 'bit/s')} (8O1)"
    else:
        rest = ", or inverted: no pause shows the level at rest" if other else "" if r.idle else ", inverted (idle low)"
        r.text = (f"{r.baud or r.rate:.0f} baud, {r.format}" + rest
                  + (f", {r.use}" if r.use else "") + (", or the data line of a PS/2 device" if r.ps2 else ""))
    return r


def uart_reading(c, idle, T, d, name, price):
    data, parity, stops, rare = form = FORMATS[name]
    each, passed = zip(*(in_step(c, piece, idle, T, d, form) for piece in c.pieces))
    got = [f for part in each for f in part]
    good = [f for f in got if isinstance(f.byte, int)]
    wrong, breaks = sum(f.byte is None for f in got), sum(f.byte == "break" for f in got)
    if len(good) < 3 or breaks > len(good) or wrong > 1 + len(good) // 32:
        return None
    falls = [x for f in good for x in f.falls]
    if sum(k for k, _ in falls) > 20:   # the unit once more, over whole frames
        T = sum(k * t for k, t in falls) / sum(k * k for k, _ in falls)
    kinds, checks = len({f.byte for f in good}), (parity != "")
    sure, some = stop_bits_right(good, data)
    # a check counts once for every byte, and never more often than the frames where a piece's start was chosen allow
    bits = min(sure + checks * kinds, some + checks * len(good) - 2 * sum(passed)) - other_words(good, form)
    rate, seen = 1e6 / T, stop_bits_seen(each, T, 2 + data + (parity != ""))
    baud, ps2 = nearest(rate, BAUDS + ROUND), name == "8O1" and idle and 9500 < rate < 17000
    price += rare + 3 * (1 - idle) - (3 if ps2 else -6 if not baud else 1 if baud in ROUND
                                      else 5 if abs(baud / rate - 1) < 0.005 else 3)
    text, names = formats(name, seen, {f.byte for f in good})
    return Uart("UART", "", bits - WRONG * wrong - 2 * breaks - price,
                [f"{len(good)} frames with the stop bit{' and the parity' if parity else ''} right, {kinds} different "
                 f"bytes; {wrong} wrong"], rate, [f.byte for f in good], text, names, name, baud, idle, ps2, each)


def formats(name, seen, kinds):
    """What to call the format -> (the text, every format that gives this same line). Some formats cannot be told
    apart on the line. A second stop bit is a pause of one bit after every byte. A parity bit that is 1 in every frame
    may be a stop bit: then there are 7 data bits and the 8th is their parity, of the other kind. A top bit that is 1
    in every byte may be a stop bit too, and a frame with a parity bit may have 8 data bits and no parity, if all its
    bytes happen to have that parity. Both readings are given then. Of two readings with and without a parity bit, the
    one with 7 data bits comes first when NEED different bytes show it, because 8 data bits would do that by chance
    once in two to the power of their number."""
    data, parity, _, _ = FORMATS[name]
    own = [name[:2] + stops for stops in {"1": "1", "2": "21"}.get(seen, "12")]
    text = name[:2] + seen + (f", or {name[:2]}1 with a pause after every byte" if seen == "2" else "")
    ones = {bin(byte).count("1") % 2 for byte in kinds}
    if data == 7 and parity and len(kinds) < NEED:
        return (f"{text}, or 8N{seen} with {'an even' if parity == 'E' else 'an odd'} number of ones in each of these "
                f"bytes", (*own, *("8N" + name[2] for name in own)))
    if data == 8 and parity and ones == {int(parity == "E")}:
        seven = "7" + "EO"[parity == "E"] + "2"
        return (f"{seven}, or {text}", (seven, *own)) if len(kinds) >= NEED else (f"{text}, or {seven}", (*own, seven))
    if not parity and data < 8 and seen[0] != "1":
        text, own = f"{data}N1, or {data + 1}N1 with a top bit that is always 1", [*own, f"{data + 1}N1"]
    if not parity and data > 5 and all(byte >> data - 1 for byte in kinds):
        text, own = f"{text}, or {data - 1}N2", [*own, f"{data - 1}N2"]
    return text, tuple(own)


def in_step(c, piece, idle, T, d, form):
    """The frames of a piece, and whether its beginning was passed over: a piece may begin inside a frame, and then the
    edges in the rest of that frame are no start bits. The best start within one frame's length is taken."""
    first, best, passed = int(piece[0][0] == idle), (-inf, 0), 0.0
    for k in range(first, len(piece), 2):
        some = frames(c, piece, k, idle, T, d, form, 14)
        worth = sum(-WRONG if f.byte is None else 1 for f in some)
        best = max(best, (worth, -k))
        passed += sum(t for _, t in piece[k:k + 2])
        if worth == len(some) or passed > (form[0] + 3) * T:
            break
    return frames(c, piece, -best[1], idle, T, d, form), -best[1] > first


def frames(c, piece, k, idle, T, d, form, most=inf):
    """The UART frames from length k on. d: by how much the line is longer away from idle than whole bits."""
    data, parity, stops, _ = form
    n = 1 + data + (parity != "") + stops
    out, bad, begin = [], 0, sum(t for _, t in piece[:k] if t < inf)
    while k < len(piece) and len(out) < most and bad <= 8 + len(out) // 8:      # past that it is no UART
        t, bits, fits, falls, j = 0.0, [], True, [], k
        while len(bits) < n and j < len(piece):
            lv, length = piece[j]
            t += length
            x = n if t == inf else (t - (d if lv != idle else 0)) / T
            upto = round(x)
            if upto < n:
                fits &= abs(x - upto) <= 0.27 + c.err / T and upto > len(bits)
                falls += [(upto, t)] * (lv == idle)
            bits += [int(lv == idle)] * (min(n, upto) - len(bits))
            j += 1
        if len(bits) < n:
            break                       # the piece ends inside this frame
        good = fits and all(bits[-stops:]) and (not parity or sum(bits[1:-stops]) % 2 == (parity == "O"))
        byte = "break" if not any(bits) else number(bits[1:1 + data]) if good else None
        out.append(Frame(begin, byte, t / T - n, not bits[-stops - 1], falls))
        if byte is None:
            bad, j = bad + 1, k + 2     # try again at the next edge like the first
        else:
            j += (j - k) % 2
        begin += sum(x if x < inf else c.most for _, x in piece[k:j])
        k = j
    return out


def stop_bits_right(good, data):
    """Evidence from the stop bits: for the different bytes, and the frames that may count. One that the next frame
    follows at once counts in full, if the pauses are whole bits: the data wire of a clocked bus has bytes with a pause
    of any length between. Where the line idles after a frame, every burst that is not longer than a frame looks right,
    and bursts of 8 bits are common. The last edge says more: in random bursts it comes as late as it can in one of
    four, in frames in one of two."""
    soon = sorted(f.gap for f in good if f.gap < 0.6)
    most = 0.6 if soon and soon[len(soon) // 2] < 0.15 else -1
    following = {f.byte for f in good if f.gap < most}
    late, early = ({f.byte for f in good if f.gap >= most and f.late == x} for x in (True, False))
    late, early = len(late - following), len(early - late - following)
    return (len(following) + (max(min(8, late), late - 0.6 * early) if data > 7 else min(3, late)),
            sum(f.gap < most or f.late for f in good))


def stop_bits_seen(each, T, n):
    """How many, from how soon a frame follows another. n: the bits of a frame with one of them"""
    steps = [(b.begin - a.begin) / T for part in each for a, b in zip(part, part[1:]) if isinstance(a.byte, int)]
    one, two = sum(s < n + 0.8 for s in steps), sum(n + 0.8 <= s < n + 1.4 for s in steps)
    return "2" if two >= 3 and one <= two / 50 else "1" if one else " with one or more stop bits"


def other_words(good, form):
    """The bits of evidence that the frames are words of a shorter code. A frame of such a code always looks like one;
    of a UART's bytes about half do when they are text, and fewer of others."""
    data, parity, stops, _ = form
    rows = [[0, *(byte >> k & 1 for k in range(data)), *[None] * (parity != ""), *[1] * stops]
            for byte in {f.byte for f in good}]
    n = len(rows[0])
    tests = [lambda row, lv=lv: (lv, lv) not in zip(row, row[1:data + 1]) for lv in (0, 1)]     # single pulses
    tests += [lambda row, size=size: all(row[at - 1:at + 1] == [1, 0] for at in range(size, n, size))
              for size in range(3, n) if n % size == 0]         # a stop and a start bit inside of the frame too
    like = max(sum(map(test, rows)) for test in tests)
    return max(0.0, like - 2.5 * (len(rows) - like))


def bus(r):
    """What the bytes of a UART belong to, if their own checks say so"""
    messages = []                       # (after a break, bytes)
    for part in r.each:
        now, broke, last = [], False, 0.0
        for f in [*part, Frame(inf, "end", inf, False, [])]:
            if now and (not isinstance(f.byte, int) or (f.begin - last) * r.rate > 25e6):   # silence for 1.4 bytes
                messages.append((broke, now))
                now, broke = [], False
            if isinstance(f.byte, int):
                now.append(f.byte)
            else:
                broke = f.byte == "break"
            last = f.begin
    lin = {tuple(m) for broke, m in messages
           if broke and len(m) > 1 and m[0] == 0x55 and framed.lin_pid(m[1] & 63) == m[1]}
    sums = [m for m in lin
            if len(m) > 3 and m[-1] in (framed.lin_checksum(m[2:-1]), framed.lin_checksum(m[2:-1], m[1]))]
    rtu = {tuple(m) for _, m in messages if len(m) > 3 and framed.crc16_modbus(m) == 0}
    slots = Counter(len(m) for broke, m in messages[:-1] if broke and m[0] == 0)
    breaks = sum(f.byte == "break" for part in r.each for f in part)
    if lin and r.rate < 21000:
        r.use = "LIN"
        r.bits += 2 * breaks + 5 + 2 * len(lin) + 6 * len(sums)
        r.why.append(f"LIN: a break, 0x55 and an identifier with its parity right in {len(lin)} different frames, "
                     f"{len(sums)} with the checksum right")
    elif rtu:
        r.use = "Modbus RTU"
        r.bits += 15 * len(rtu)
        r.why.append(f"Modbus RTU: {len(rtu)} different messages with the CRC right")
    elif slots and nearest(r.rate, [250e3]):
        size = slots.most_common(1)[0][0]
        r.use, r.baud = "DMX512", 250000
        r.bits += 2 * breaks + 4 + 5 * (size == 513)
        r.why.append(f"DMX512: 250 kbaud and a break before every 0x00; {size} bytes from break to break")
    elif r.baud == 31250 and r.form[:2] == "8N":
        r.use = "the rate of MIDI"


# ---- CAN and low-speed USB: bits as they are, with stuffing and a CRC

CAN_RATES = [10e3, 20e3, 33333, 40e3, 50e3, 62500, 80e3, 83333, 95238, 100e3, 125e3, 200e3, 250e3, 400e3, 500e3,
             666667, 800e3, 1e6]


def can_bus(c):
    found, m = [], shortest(c)
    if m is None or m < 1.6 * c.err:
        return None
    T, d = unit(c, m, 5)
    rate = 1e6 / T
    standard = nearest(rate, CAN_RATES)
    for idle in (1, 0):
        good, wrong = set(), 0
        for piece in c.pieces:
            bits, free, first = [], True, True          # free: the bus was idle for seven bits or more before this one
            for lv, k in in_units(c, piece, T, d):
                if k >= 7:
                    if len(bits) > 18 and lv == idle:
                        got = can_frame(bits + [1] * 7)
                        good |= {got} if got else set()
                        wrong += not (got or first)     # a piece may begin inside a frame
                    bits, free, first = [], lv == idle, False
                elif free and (bits or lv != idle):
                    bits += [int(lv == idle)] * k if k else [2]
        if good:
            r = Reading("CAN", si(standard or rate, "bit/s") + ("" if idle else ", inverted (as CAN high is)"),
                        15 * len(good) - WRONG * wrong - 3 - 2 * (1 - idle) + (2 if standard else -2),
                        [f"{len(good)} different frames with the stuffing and the CRC right; {wrong} wrong"], rate)
            r.baud = standard           # the rate that is printed, as for a UART
            r.data = sorted((number(p[31:13:-1]) | number(p[11:0:-1]) << 18, True) if p[13]
                            else (number(p[11:0:-1]), False) for p in good)     # (identifier, is it a 29-bit one)
            found.append(r)
    return max(found, key=lambda r: r.bits, default=None)


def can_frame(bits):
    """The bits from a start bit on -> the frame without its stuff bits, if the CRC and its delimiter are right"""
    plain, run, last, need = [], 0, None, inf
    for k, bit in enumerate(bits):
        if run == 5:
            if bit == last:
                return None
            last, run = bit, 1
        else:
            plain.append(bit)
            run, last = run + 1 if bit == last else 1, bit
            if len(plain) == 19 and not plain[13]:
                need = 34 + (0 if plain[12] else 8 * min(8, number(plain[18:14:-1])))
            elif len(plain) == 39 and plain[13]:
                need = 54 + (0 if plain[32] else 8 * min(8, number(plain[38:34:-1])))
        if len(plain) == need and run != 5:
            return tuple(plain) if not any(can.crc15(plain)) and bits[k + 1:k + 2] == [1] else None
    return None


def usb_low(c):
    """D+ or D- of low-speed USB. Of a packet that goes on where the piece ends the beginning counts."""
    T, found = 2 / 3, []
    if c.err > 0.3 * T:
        return None
    names = {v: name for name, v in usb.PID.items()}
    for k_level in (1, 0):              # the level of a K on this line: high on D+, low on D-
        whole, begun, wrong = set(), set(), 0
        for piece in c.pieces:
            levels, first = [1] if piece[0][0] != k_level else [], True     # D+ rises first: that K is before the piece
            for lv, k in [*in_units(c, piece, T, 0.0), (None, None)]:
                over = lv is not None and lv != k_level and k > 7
                if over or lv is None:
                    pid, packet = usb_packet(levels, over, k_level)
                    whole |= {packet} if packet else set()
                    begun |= {pid} if pid and not packet else set()
                    wrong += not (pid or first) and len(levels) > 17        # a piece may begin inside a packet
                    levels, first = [], False
                elif levels or lv == k_level:
                    levels += [int(lv == k_level)] * min(k, 8)
        begun -= {packet[0] for packet in whole}
        if whole or begun:
            kinds = Counter(names[p[0] & 15] for p in whole) + Counter(names[pid & 15] for pid in begun)
            bits = 6 + sum(5 if len(p) == 1 else 10 if len(p) == 3 else 16 for p in whole) + 5 * len(begun)
            found.append(Reading("USB low speed", "1.5 Mbit/s, " + ("D+" if k_level else "D-"), bits - WRONG * wrong,
                                 [f"{len(whole)} different whole packets with SYNC, PID and CRC right and the beginning "
                                  f"of {len(begun)} more ({', '.join(kinds)}); {wrong} wrong"], 1.5e6, sorted(whole)))
    return max(found, key=lambda r: r.bits, default=None)


def usb_packet(levels, over, k_level):
    """A level per bit time from the first K on, 1 for K -> (PID, the whole packet), None for what is not right"""
    if over and not k_level:
        if levels[-2:] != [1, 1]:
            return None, None
        levels = levels[:-2]            # the end of the packet, both lines low, looks like a K on D-
    bits, was, ones = [], 0, 0
    for lv in levels + ([0] * 8 if over and k_level else []):
        bit, was = int(lv == was), lv
        if ones == 6:
            if bit:
                break                   # seven 1s: past the end, on D+
            ones = 0
        else:
            bits.append(bit)
            ones = ones + 1 if bit else 0
    data = octets(bits)
    if len(data) < 2 or data[0] != 0x80 or data[1] & 15 ^ data[1] >> 4 != 15 or data[1] & 15 not in usb.PID.values():
        return None, None
    return data[1], tuple(data[1:]) if over and usb.check(data) == "" else None


# ---- codes with an edge in every bit: Manchester and biphase mark, DALI on it, and Qi and USB Power Delivery

def biphase(c):
    """Every length is one half bit or two, and between two double ones the single ones are even in number. That is so in
    Manchester code and in biphase mark code, and the line does not say which of them it is."""
    m = shortest(c)
    if m is None or m < 1.6 * c.err:
        return None
    T, d = unit(c, m, 2)
    rows, scraps, idles, strange = [], set(), Counter(), 0
    for piece in c.pieces:
        now = []
        for lv, k in [*in_units(c, piece, T, d), (None, None)]:
            if k in (1, 2):
                now.append((lv, k))
                continue
            if len(now) >= 6:
                rows.append(now)
                idles[lv] += 1
            elif lv is not None:
                scraps.add((*(k for _, k in now), min(k, 3)))
            strange += k == 0
            now = []
    # that a length is 1 or 2 is 0.4 bits, an even number of single ones 0.6, where the eight lengths before are new
    seen, odd, bits, checks, doubles = set(), set(), 0.0, 0, []
    for row in rows:
        ones, twos = None, 0
        for at, (_, k) in enumerate(row):
            key = tuple(k for _, k in row[max(0, at - 8):at + 1])
            new = key not in seen
            seen.add(key)
            bits += 0.4 * new
            if k == 1:
                ones = None if ones is None else ones + 1
                continue
            if ones is not None:
                checks += 1
                odd |= {key} if ones % 2 else set()
                bits += 0.6 * new * (ones % 2 == 0)
            if ones:
                doubles.append(twos)
                twos = 0
            ones, twos = 0, twos + 1
    if not rows or len(odd) > checks / 20 or len(doubles) >= 6 and not any(n % 2 for n in doubles):
        return None                     # the double ones in pairs too: a bit is two equal halves, another code
    different = {tuple(row) for row in rows}
    r = Reading("Manchester", f"or biphase mark code, {si(5e5 / T, 'bit/s')}",
                bits - WRONG * len(odd) - 1.5 * len(scraps) - len(different) - 7 - 2 * strange,
                [f"every length is one or two half bits of {T:.4g} us; {checks} times the single ones between two double "
                 f"ones were even in number, {len(odd)} different ones odd"], 5e5 / T)
    dali(r, [[lv for lv, k in row for _ in range(k)] for row in different], T, idles.most_common(1)[0][0])
    return r


def differ(line):
    """Half bits: is each bit two different ones?"""
    return all(a != b for a, b in zip(line[::2], line[1::2]))


def dali(r, lines, T, idle):
    for level in (1, 0) if idle is None else (idle,):
        sizes = []
        for line in lines if 370 < T < 460 else ():
            line = [int(lv == level) for lv in line]
            line += [1] * (len(line) % 2)
            sizes += [len(line) // 2 - 1] * (line[:2] == [0, 1] and len(line) // 2 in (9, 17, 25) and differ(line))
        if len(sizes) < max(1, 0.6 * len(lines)):
            continue
        r.why.append(f"DALI: 1200 bit/s and {len(sizes)} different frames of 8, 16 or 24 bits after a start bit")
        if max(sizes) == 8:
            r.why[-1] = "frames of 8 bits at 1200 bit/s: the answers of DALI devices, or DSI"
            return
        r.family, r.text = "DALI", si(r.rate, "bit/s") + ("" if level else ", inverted (idle low)")
        r.bits += 9 + min(9, 3 * len(sizes))
        return


def half_bits(c, guess):
    """The unit near guess, and the levels in units of it of every stretch of 12 or more lengths that are all one or
    two: what is on the line between packets does not matter"""
    single = [sorted(t for t in c.every(lv) if abs(t - guess) <= 0.25 * guess + c.err) for lv in (0, 1)]
    if c.err > 0.3 * guess or min(map(len, single)) < 6:
        return guess, []
    low, high = (x[len(x) // 2] for x in single)
    T, lines, time, units = (low + high) / 2, [], 0.0, 0
    for piece in c.pieces:
        now, took = [], 0.0
        for (_, t), (lv, k) in zip([*piece, (None, None)], [*in_units(c, piece, T, (low - high) / 2), (None, None)]):
            if k in (1, 2):
                now += [lv] * k
                took += t
                continue
            if len(now) > 12:
                lines.append(now + [1 - now[-1]])           # the last half bit may be a part of a longer length
                time, units = time + took, units + len(now)
            now, took = [], 0.0
    return time / units if units else T, lines


def marks(line, at):
    """Half bits -> the bits of biphase mark code, from half bit at"""
    return [int(a != b) for a, b in zip(line[at::2], line[at + 1::2])]


def qi(c):
    T, lines = half_bits(c, 250)
    good, wrong = set(), 0
    for line in lines if 220 < T < 280 else ():
        both = [marks(line, at) for at in (0, 1)]
        got = {str(x) for x in map(bmc.qi_read, both) if x}
        good |= got
        wrong += not got and any("1" * 11 + "0" in "".join(map(str, bits[:-22])) for bits in both)
    if not good:
        return None
    return Reading("Qi", f"a wireless power receiver's packets, {si(5e5 / T, 'bit/s')}", 15 * len(good) - WRONG * wrong,
                   [f"Qi: {len(good)} different packets with every parity bit and the checksum right; {wrong} wrong"],
                   5e5 / T, sorted(good))


def usb_pd(c):
    T, lines = half_bits(c, 1.667)
    good = {str(x) for line in lines for at in (0, 1) for x in [bmc.pd_read(marks(line, at))] if x}
    row, longest = 0, 0                 # the preamble, 0 1 0 1: a double length and two single ones again and again
    for line in lines:
        runs = [len(run) for run in "".join(map(str, line)).replace("01", "0 1").replace("10", "1 0").split()]
        for k in range(3, len(runs)):
            row = row + 1 if runs[k] == runs[k - 3] and sorted(runs[k - 2:k + 1]) == [1, 1, 2] else 0
            longest = max(longest, row)
    if not 1.48 < T < 1.87 or not good and longest < 18:
        return None
    return Reading("USB PD", f"USB Power Delivery, {si(5e5 / T, 'bit/s')}", 12 * (longest >= 18) + 30 * len(good),
                   [f"USB PD: 300 kbit/s, a preamble of 0 1 0 1 and {len(good)} different packets with the CRC right"],
                   5e5 / T, sorted(good))


# ---- infrared remote controls

PULSES = {  # the bit is the pause after a burst: unit in us, burst and pause of the leader in units, number of bits
    "NEC": (562.5, 16, 8, 32), "Samsung": (562.5, 8, 8, 32), "Sanyo": (562.5, 16, 8, 42), "JVC": (525, 16, 8, 16)}


def infrared(c):
    found = []
    for burst in (0, 1):                # a receiver module gives low for a burst, and an LED is on when high
        if c.most > 730 and c.err < 135:            # or pauses of one unit and of three could not be told apart
            found += [distance(c, burst, name, *code) for name, code in PULSES.items()] + [sirc(c, burst)]
        if c.most > 930 and c.err < 180:
            found += [two_phase(c, burst, *code) for code in (RC5, *RC6)]
    return max((r for r in found if r), key=lambda r: r.bits, default=None)


def distance(c, burst, name, u, lead, pause, size):
    good, wrong, repeats = set(), 0, 0
    for piece in c.pieces:
        k = int(piece[0][0] != burst)
        while k + 2 < len(piece):
            t = [x for _, x in piece[k:k + 2 * size + 8]]
            if t[0] == inf or not c.near(t[0], lead * u, 0.12):
                k += 2
                continue
            bits = []                   # after the leader's burst and pause: a burst and a pause for every bit
            while 2 * len(bits) + 4 < len(t) and c.near(t[2 * len(bits) + 2], u, 0.4):
                both = (t[2 * len(bits) + 2] + t[2 * len(bits) + 3]) / (2 * u)
                bit = 1 if both == inf else round(both) - 1
                if bit not in (0, 1) or both < inf and abs(both - round(both)) > 0.15 + c.err / u / 2:
                    break
                bits.append(bit)
            n = 2 * len(bits) + 2       # the last burst, if it is one
            last = n < len(t) and t[n] < inf and c.near(t[n], u, 0.4)
            if len(bits) > size:        # a gap too long to count after the last burst looks like a 1
                bits, last = bits[:size], bits[size] and t[2 * size + 3] == inf
            if name == "NEC" and not bits and last and c.near(t[1], 4 * u, 0.12) and n + 1 < len(t) and t[n + 1] > 10000:
                repeats += 1
            elif len(bits) == size and last and c.near(t[1], pause * u):
                good.add(tuple(octets(bits)))
            elif len(bits) > 1 and k + n + 1 < len(piece):
                wrong += 1
            k += n
    inverse = sum(len(g) == 4 and g[2] ^ g[3] == 0xFF for g in good)
    if good:
        return Reading(name, "infrared remote control", 8 + 5 * len(good) + 5 * inverse - WRONG * wrong,
                       [f"{name}: a leader of {lead * u / 1000:g} and {pause * u / 1000:g} ms and {size} bits; "
                        f"{len(good)} different messages, in {inverse} the fourth byte is the third inverted; {wrong} "
                        "wrong"], None, sorted(good))
    if repeats > 1:
        return Reading(name, "infrared remote control, only its repeat code", 10 - WRONG * wrong,
                       [f"{repeats} repeat codes: 9 ms, 2.25 ms and 0.56 ms"])
    return None


def sirc(c, burst):
    """Sony: the bit is the length of the burst"""
    good, wrong = set(), 0
    for piece in c.pieces:
        now, whole = [], False
        for lv, t in [*piece, (None, 0)]:
            if lv is None or lv != burst and t >= 5000:                         # the gap after a message
                bits = [1 if c.near(x, 1200, 0.2) else 0 if c.near(x, 600, 0.35) else None for x in now[2::2]]
                if (len(bits) in (12, 15, 20) and None not in bits and inf not in now and c.near(now[0], 2400)
                        and all(c.near(x, 600, 0.35) for x in now[1::2])):
                    good.add(tuple(bits))
                else:
                    wrong += len(now) > 4 and whole and lv is not None
                now, whole = [], True
            elif now or lv == burst:
                now.append(t)
    if not good:
        return None
    sizes = " and ".join(str(n) for n in sorted({len(g) for g in good}))
    return Reading("SIRC", f"Sony infrared remote control, {sizes} bits", 8 + 5 * len(good) - WRONG * wrong,
                   [f"SIRC: a leader of 2.4 ms, pauses of 0.6 ms and bursts of 0.6 and 1.2 ms; {len(good)} different "
                    f"messages; {wrong} wrong"], None, sorted(good))


def rc6(x):
    """A leader of 6 units on and 2 off, a 1, three bits, one of twice the length, 16 bits or, in mode 6, more"""
    return x[:9] == [1] * 6 + [0, 0, 1] and differ(x[8:16] + x[20:]) and x[16] == x[17] != x[18] == x[19]


# Manchester code on a carrier, a message of a fixed length between two gaps: name, unit in us, units in a message, the
# units before the first burst, what a message has to be, bits for one message, and the text
RC5 = ("RC-5", 889, 28, [0], differ, 4, "14 bits with half bits of 889 us")
RC6 = [("RC-6", 444.4, 20 + 2 * n, [], rc6, 10, f"a leader of 2.67 and 0.89 ms, a start bit, four bits, the fourth at "
        f"twice the length, and {n} more, with half bits of 444 us") for n in (16, 20, 24, 28, 32)]


def two_phase(c, burst, name, u, size, before, valid, worth, text):
    good, wrong = set(), 0
    for piece in c.pieces:
        def gap(k):
            return k >= len(piece) or not piece[k][1] < 3.9 * u
        k = int(piece[0][0] != burst)
        while k < len(piece):
            line, used = fill(c, [x for _, x in piece[k:k + size + 1]], u, size, before)
            if line and valid(line) and gap(k + used - 1 + used % 2):
                good.add(tuple(line))
                k += used + used % 2
                continue
            begin = k
            while not gap(k + 1):
                k += 2
            if begin and k + 1 < len(piece) and (piece[begin - 1][1] < inf or c.most > 3.9 * u):
                wrong += 1              # not one that the piece begins or ends in, or that may begin inside a message
            k += 2
    if good:
        return Reading(name, "infrared remote control", 11 + worth * len(good) - WRONG * wrong,
                       [f"{name}: {text}; {len(good)} different messages; {wrong} wrong"], None, sorted(good))
    return None


def fill(c, t, u, size, before):
    """Lengths from a burst on -> (a list of size units, 1 for a burst, how many lengths it took), or None where they do
    not fill one. A pause too long to count is the gap after the message or, inside it, the fewest units that are."""
    line = list(before)
    for k, x in enumerate(t):
        if k % 2 and len(line) >= size - 2 and not x < 2.5 * u:
            line += [0] * (size - len(line))
        else:
            n = round(x / u) if x < inf else int(c.most / u) + 1 if k % 2 else 0
            if not 0 < n < 7 or x < inf and abs(x - n * u) > 0.1 * n * u + 0.25 * u + c.err:
                break
            line += [1 - k % 2] * n
        if len(line) >= size:
            return line if len(line) == size else None, k + 1
    if len(line) >= size - 2 and len(t) % 2:
        return line + [0] * (size - len(line)), len(t)
    return None, 1


def carrier(c):
    """The bursts of a carrier of 25 to 65 kHz as one length each -> (kHz, the capture without the carrier), or None"""
    for on in (1, 0):
        both = [a + b for piece in c.pairs(on) for a, b in piece]
        P = sorted(both)[len(both) // 2] if len(both) > 20 else inf
        same = [t for t in both if abs(t - P) <= 0.1 * P + c.err]
        if not 15 <= P <= 40 or len(same) < 0.7 * len(both):
            return None
        pieces = []
        for piece in c.pieces:
            now, burst = [], 0.0
            for lv, t in piece[1:]:
                if lv != on and t > 2.2 * P:
                    now += [(1, burst), (0, t)]
                    burst = 0.0
                else:
                    burst += t
            pieces.append(now + [(1, burst)] * (0 < burst < inf))
        if sum(len(p) for p in pieces) > 4 and all(t < inf for p in pieces for lv, t in p if lv):
            return 1e3 * len(same) / sum(same), c.like(pieces)
    return None


# ---- sensors and buses on one wire

def dht(c):
    good, wrong = set(), 0
    for piece in c.pieces if c.err < 8 else ():
        times, k = [x for _, x in piece], piece[0][0]
        while k + 82 <= len(times):
            t = times[k:k + 82]
            if (45 <= t[0] <= 95 and c.near(t[1], 80, 0.2) and all(c.near(x, 54, 0.3) for x in t[2::2])
                    and all(c.near(x, 26, 0.35) or c.near(x, 71, 0.2) for x in t[3::2])):
                data = octets([int(x > 48) for x in t[3::2]], top_first=True)
                if sum(data[:4]) & 255 == data[4] and any(data):
                    good.add(tuple(data))
                else:
                    wrong += 1
                k += 80
            k += 2
    if not good:
        return None
    kind = "DHT11" if all(g[1] == 0 and g[3] < 10 for g in good) else "DHT22 (AM2302)"
    return Reading("DHT", f"humidity sensor, {kind} by its values", 8 + 8 * len(good) - WRONG * wrong,
                   [f"DHT: an answer of 80 and 80 us and 40 bits, 50 us low and 26 or 70 us high; {len(good)} different "
                    f"readings with the checksum right; {wrong} wrong"], None, sorted(good))


ROM = {0x33: "read ROM", 0x55: "match ROM", 0xCC: "skip ROM", 0xF0: "search ROM", 0xEC: "alarm search", 0xA5: "resume"}


def one_wire(c):
    good, wrong, codes = set(), 0, set()
    for piece in c.pieces if c.err < 6 else ():
        times, k = [x for _, x in piece], piece[0][0]
        while k + 20 < len(times):
            low, high, presence = times[k:k + 3]
            if (not (430 <= low <= 1000 or low == inf and c.most > 130) or not 8 <= high <= 90
                    or not (50 <= presence <= 320 or presence == inf and c.most < 240)):
                k += 2
                continue
            k, bits = k + 4, []
            while k < len(times) and times[k] < 170:
                bits.append(int(times[k] < 16))
                k += 2
            data = octets(bits)
            if data and data[0] in ROM:
                good.add(tuple(data[:12]))
                if data[0] in (0x33, 0x55) and len(data) > 8 and any(data[1:9]) and onewire.crc8(data[1:9]) == 0:
                    codes.add(tuple(data[1:9]))
            else:
                wrong += len(data) > 0
    if not good:
        return None
    names = sorted({ROM[g[0]] for g in good})
    return Reading("1-Wire", "", 5 + 5 * len(names) + min(5, len(good)) + 8 * len(codes) - WRONG * wrong,
                   [f"1-Wire: a reset, a presence pulse and a ROM command ({', '.join(names)}) in {len(good)} different "
                    f"exchanges; {len(codes)} ROM codes with the CRC right; {wrong} wrong"], None, sorted(good))


def cec(c):
    good, wrong = set(), 0
    for piece in c.pieces if c.err < 180 else ():
        times, k = [x for _, x in piece], piece[0][0]
        while k + 21 < len(times):
            if not 3400 <= times[k] <= 4000 or not 4200 <= times[k] + times[k + 1] <= 4800:
                k += 2
                continue
            bits, k = [], k + 2
            while k < len(times):
                bits.append(1 if 300 <= times[k] <= 900 else 0 if 1200 <= times[k] <= 1800 else None)
                k += 2
                if k > len(times) or not 1950 <= times[k - 2] + times[k - 1] <= 2850:
                    break
            blocks = [bits[at:at + 10] for at in range(0, len(bits), 10)]       # eight bits, end of message, acknowledge
            if None not in bits and len(blocks[-1]) == 10 and [b[8] for b in blocks] == [0] * (len(blocks) - 1) + [1]:
                good.add(tuple(bits))
            else:
                wrong += k < len(times)
    if not good:
        return None
    return Reading("CEC", "the control wire of HDMI", 8 + sum(3 + len(g) // 10 for g in good) - WRONG * wrong,
                   [f"CEC: a start bit of 3.7 of 4.5 ms, bits of 2.4 ms and the end-of-message bit in the last block "
                    f"only; {len(good)} different messages; {wrong} wrong"], None, sorted(good))


def leds(c):
    """WS2812 and its relatives: a bit of 1.25 us that is high for a third of it or two"""
    cells = [x for piece in c.pairs(1) for x in piece]
    whole = sorted(a + b for a, b in cells if a + b < 2)
    if c.err > 0.12 or len(whole) < 8:
        return None
    P = whole[len(whole) // 2]
    short, long = [a for a, _ in cells if 0.18 <= a <= 0.52], [a for a, _ in cells if 0.55 <= a <= 1.05]
    if len(short) < 2 or len(long) < 2 or not 1.05 <= P <= 1.45:
        return None
    wrong = len(cells) - len(short) - len(long)
    wrong += sum(not (-0.08 * P - c.err <= a + b - P <= 0.3 * P + c.err or b > 6) for a, b in cells)
    wrong += sum(max(x) - min(x) > 0.3 + c.err for x in (short, long))      # the data sheet allows 150 ns either way
    P = sum(whole) / len(whole)
    return Reading("WS2812", f"addressable LEDs, {si(1e6 / P, 'bit/s')}", 8 + min(8, len(cells) / 4) - WRONG * wrong,
                   [f"WS2812: {len(cells)} bits of {P:.3g} us, high for {sum(short) / len(short):.2g} us or for "
                    f"{sum(long) / len(long):.2g} us; {wrong} wrong"], 1e6 / P)


def sent(c):
    """SENT: after a pulse of 56 ticks a status nibble, one to six of data and a checksum, each 12 ticks and its value"""
    good, whole = {}, 0
    for piece in c.pairs(0):
        t = [a + b for a, b in piece]
        for k in range(len(t) - 4):
            tick, nibbles = t[k] / 56, []
            for x in t[k + 1:] if 2.4 < tick < 95 else ():
                n = x / tick - 12
                if x == inf or abs(n - round(n)) > 0.25 + c.err / tick or not 0 <= round(n) <= 15:
                    break
                nibbles.append(round(n))
            if 3 <= len(nibbles) <= 8 and k + 1 + len(nibbles) < len(t):
                crc = capture.sent_crc(nibbles[1:-1])
                whole += 1
                for older, right in enumerate((crc, capture.CRC.index(crc))):   # the recommended checksum, or the older
                    if nibbles[-1] == right:
                        good.setdefault((len(nibbles), older), []).append(tuple(nibbles))
    if not good:
        return None
    (size, _), best = max(good.items(), key=lambda x: len(x[1]))
    wrong, best = whole - len(best), set(best)
    return Reading("SENT", f"a sensor's messages of {size - 2} data nibbles", 4 * len(best) - 2 - WRONG * wrong,
                   [f"SENT: {len(best)} different messages after a pulse of 56 ticks, each nibble of 12 to 27 ticks and "
                    f"the checksum right; {wrong} wrong"], None, sorted(best))


# ---- a line that only repeats, or one that carries bits and no more is known of it

SAME = 0.02                             # the periods of a clock differ by 2 % at most


def steady(c):
    """A clock or PWM: the time from an edge to the next one like it is always the same"""
    found = []
    if c.clkdiv == 1 and c.low_end() < 10 * c.tick:
        return None                     # a clock faster than capture.s can follow gives lengths like these too
    for level in (0, 1):
        cells = [x for piece in c.pairs(level) for x in piece[:-1] + [x for x in piece[-1:] if x[1] < inf]]
        whole = sorted(a + b for a, b in cells if a + b < inf)
        if len(whole) < 6 or whole[len(whole) // 2] < 60 * c.tick and c.clkdiv > 1:
            continue                    # a smaller CLKDIV would say more
        P = whole[len(whole) // 2]
        same = [abs(a + b - P) <= SAME * P + c.err for a, b in cells]
        n, most = len(same), sum(same)
        P = sum(a + b for (a, b), s in zip(cells, same) if s) / most
        on, near = [a for (a, _), s in zip(cells, same) if s], SAME * P + c.err
        steps = sorted(on)
        low, middle, high = [100 * (t if level else P - t) / P for t in (steps[0], steps[most // 2], steps[-1])]
        bits = min(30, most * min(3, log2(max(1, P / (2 * c.err + 2 * SAME * P)))))     # 3 or less for a period
        name, text = "", si(1e6 / P, "Hz")
        if sum(abs(a - steps[most // 2]) <= near for a in on) >= 0.98 * most:
            many = bursts(cells, same, P) if most < 0.98 * n else ""
            if many == "" or many and 15 < middle < 85:         # what is not even nearly half on is no clock with pauses
                name, text = "clock", f"{text}, high for {middle:.0f} % of the time{many}"
                bits -= 4 * (many != "")
        elif most >= 0.98 * n:
            kinds = 1 + sum(b - a > near for a, b in zip(steps, steps[1:]))
            changes = sum(abs(a - b) > near for a, b in zip(on, on[1:]))
            if kinds > 4 or changes <= most / 10:       # two or three lengths in turn are a code
                name, text = "PWM", f"{text}, high for {min(low, high):.0f} to {max(low, high):.0f} % of the time"
        if name:
            found.append(Reading(name, text, bits, [f"{most} of {n} periods are of {P:.4g} us"], 1e6 / P))
    return max(found, key=lambda r: r.bits, default=None)


def bursts(cells, same, P):
    """What to say of the bursts, or None if the other periods are no gaps between bursts: always as many periods in one,
    or never less than eight"""
    other = [a + b for (a, b), s in zip(cells, same) if not s]
    row = "".join("x" if s else " " for s in same)
    runs = [len(run) + 1 for run in row.split()]
    whole = runs[1:-1] or runs          # the first and the last may be cut
    size, often = Counter(whole).most_common(1)[0]
    if sum(same) < 12 or sum(t < P for t in other) > len(row) // 50:
        return None
    if size > 7 and often >= 0.8 * len(whole) and len(whole) > 2:
        return f", in bursts of {size}"
    return ", in bursts" if min(whole) > 7 and min(other) > 1.2 * P and row.count("  ") <= len(row) // 50 else None


def servo(c):
    high, whole = c.every(1), [a + b for piece in c.pairs(1) for a, b in piece]
    if (len(whole) < 6 or not high or min(high) < 400 or max(high) > 2650 or min(whole) < 3000
            or max(whole) > min(26000, 1.25 * min(whole))):
        return None
    P = sum(whole) / len(whole)
    return Reading("servo", f"pulses of {min(high) / 1000:.2f} to {max(high) / 1000:.2f} ms, about every {P / 1000:.3g} "
                   "ms", 31, [f"{len(high)} pulses, all from 0.4 to 2.65 ms and {min(whole) / 1000:.3g} to "
                              f"{max(whole) / 1000:.3g} ms apart"], 1e6 / P)


def bit_time(c):
    """The time in us that the lengths are multiples of, and the share of them that are, or None. The wires of a bus with
    a clock look like this, the data wire most of all."""
    m = shortest(c)
    for part in (1, 2, 3):
        if m is None or m / part < 5 * c.err:
            return None
        T, d = unit(c, m / part, 9)
        chance = 0.3 + 2 * c.err / T    # that a length which has nothing to do with T fits
        units = [k for piece in c.pieces for _, k in in_units(c, piece, T, d, 0.15) if k <= 12]
        fit = sum(k > 0 for k in units)
        if len(set(units) - {0}) > 2 and -log2(chance) * fit - WRONG * (len(units) - fit) >= NEED:
            return T, fit / len(units)
    return None


# ---- the answer

READERS = (uart, can_bus, usb_low, biphase, qi, usb_pd, infrared, dht, one_wire, cec, leds, sent)
ON_CARRIER = (infrared, biphase)
ON_MANCHESTER = ("RC-5", "RC-6", "DALI", "Qi", "USB PD")
STEADY = ("clock", "PWM", "servo")


def identify(pieces, clkdiv, hz=50e6, least=None):
    """The bytes popped from capture.s, or a list of pieces of them, each from a fall of the line on and with nothing
    lost inside -> an Answer. least: the shortest length in us, if a capture with a smaller CLKDIV has shown it."""
    pieces = [pieces] if len(pieces) and isinstance(pieces[0], int) else pieces
    c = Lengths(pieces, clkdiv, hz)
    n, clkdivs = sum(map(len, c.pieces)), others(c)

    def cannot(why, found=(), grid=None):
        return Answer(None, "cannot tell" + why, found=list(found), clkdivs=clkdivs, grid=grid, clkdiv=clkdiv,
                      count=n)

    if n < 8:
        return cannot(f": {n} lengths are too few")
    if len(c.every()) < 0.4 * n:
        return cannot(f": most lengths are {c.most:.4g} us or longer, too long to count at this CLKDIV")
    wave, short = carrier(c), c.low_end()
    exact = short > 6 * c.tick if least is None else least > 4.5 * c.tick       # or phases may be missing
    if not exact and not (wave and (least or short) > 3 * c.tick):              # and in a carrier some may
        return cannot(f": lengths of {short:.3g} us are too short for "
                      + ("capture.s" if clkdiv == 1 else "this CLKDIV"))
    found = [r for r in (read(c) for read in READERS) if r] if exact else []
    for r in [r for r in (read(wave[1]) for read in ON_CARRIER) if r] if wave else ():
        r.text += f", with its carrier of {wave[0]:.1f} kHz"
        found.append(r)
    good = [r for r in found if r.bits >= NEED]
    if any(r.family in ON_MANCHESTER for r in good):
        under = max([r.bits for r in good if r.family == "Manchester"], default=0)
        good = [r for r in good if r.family != "Manchester"]                    # the code under it, and no rival
        for r in good:
            r.bits += under * (r.family in ("Qi", "USB PD"))                    # which is evidence for these two as well
    plain = None if good or not exact else servo(c) or steady(c)
    if plain:
        found.append(plain)
        good = [plain] if plain.bits >= NEED else []
    found.sort(key=lambda r: -r.bits)
    good.sort(key=lambda r: -r.bits)
    if not good and found and found[0].bits > 3:
        return cannot(f"; the nearest is {found[0].family} {found[0].text}, with {int(found[0].bits)} of the {NEED} bits "
                      "of evidence that a name takes", found)
    if not good:
        grid = bit_time(c)
        return cannot(f"; {100 * grid[1]:.0f} % of the lengths are multiples of {grid[0]:.4g} us, as on the wires of a "
                      "bus with a clock" if grid else "", found, grid)
    best = good[0]
    under = "Manchester" if best.family in ON_MANCHESTER else None              # the code under it, as above
    rival = next((r for r in found if r.family not in (best.family, under)), None)
    if rival and rival.bits > best.bits - MARGIN:
        return cannot(f": {best.family} or {rival.family}", found)
    return Answer(best.family, f"{best.family} {best.text}".strip(), best.bits, best.why, best, found, clkdivs,
                  clkdiv=clkdiv, count=n)


def others(c):
    """The CLKDIVs worth a capture after this one, the best first"""
    short, n = shortest(c), sum(map(len, c.pieces))
    if short is None or len(c.every()) < 0.3 * n:
        return [min(65535, 64 * c.clkdiv)]                                      # nearly all is too long to count
    out = [short / 18]                                                          # 18 ticks for the shortest length
    if short > 10 * c.tick:
        out += [950 / MOST] if carrier(c) else []                               # the pauses of a remote control
        out += [short / 4.8] if len(c.every()) < n else []                      # the longest that can be had beside it
        out += [short / 45]                                                     # lengths that differ little
    return [max(1, min(65535, int(tick / c.clock))) for tick in out]


def search(grab, hz=50e6, tries=7):
    """Names the signal on a line that can be captured again. grab(clkdiv) runs capture.s with that CLKDIV and gives
    the pieces. -> the best Answer, with the CLKDIV it came from and all that were tried"""
    best, first, todo, tried, least = None, (), [1], [], None
    while todo and len(tried) < tries:
        clkdiv = todo.pop(0)
        if any(0.9 < clkdiv / k < 1.1 for k in tried):
            continue
        tried.append(clkdiv)
        pieces = grab(clkdiv)
        a = identify(pieces, clkdiv, hz, least)
        named = a.family is not None and a.family not in STEADY
        nearest_one = max(3, a.found[0].bits if a.found else 0)
        rank = named, a.family is not None, a.bits, nearest_one, a.grid is not None, len(a.found), a.count
        if rank > first or best is None:
            best, first = a, rank
        if first[0] and (a.clkdivs[0] in tried or a is best and 0.4 < a.clkdivs[0] / clkdiv < 2.5):
            break                       # a protocol, and no other CLKDIV would show this line better
        if a.count:
            c = Lengths(pieces, clkdiv, hz)
            if 7 * c.tick < c.low_end() < inf:
                least = min(c.low_end() + c.err, least or inf)
        todo += a.clkdivs
    best.tried = tried
    return best


def main(argv):
    if len(argv) not in (1, 2):
        sys.exit(__doc__)
    with open(argv[1]) if len(argv) == 2 else sys.stdin as lines:
        pieces = [list(bytes.fromhex(line.split("#")[0])) for line in lines]
    a = identify([piece for piece in pieces if piece], int(argv[0]))
    print(a.text)
    if a.family:
        print(f"{a.bits:.0f} bits of evidence, where a name takes {NEED}")
    for why in a.why:
        print("  " + why)
    if a.family is None or a.family in STEADY:
        print("another capture may say more, at CLKDIV", " or ".join(map(str, dict.fromkeys(a.clkdivs))))


if __name__ == "__main__":
    main(sys.argv[1:])
