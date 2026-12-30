"""Lines for the tests of identify.py: capture.s and its host on a line, and
signals to try the tool on. Written by Claude; see docs/ai-use.md.

A Line is a level and the clocks at which it changes. pushes() is capture.s on
it, clock for clock as the chip does it, without running the model for every
clock: tests/test_identify.py compares the two. host() is the FIFO and a host
that pops through the host port, and grab() what such a host hands to
identify.search(): pieces of bytes, each from a fall of the line on and with
nothing lost inside.

KNOWN and NOTHING are lists of functions that draw a line at random and give
the answer beside it. The lines of KNOWN are made by the transmitter programs
of this repository on the model, with a device beside them where the protocol
needs one. Those of NOTHING have to be refused: the data wires of buses with a
clock, noise, random bits, codes that nobody uses and protocols that the tool
does not know. The tool is never told which of them a line is.

    python -m mockingbird.lines SEED EACH known|nothing [file] [frame=CLOCKS]

draws EACH lines of every function, names them, and prints how many answers
were right, not named and wrong; the file gets every answer. frame=1500 is a
host that takes 1,500 clocks for a byte in place of the port's 196.
docs/naming-a-signal.md has the tables and how an answer is judged.
"""
import json
import random
import sys
import time
from bisect import bisect_right
from collections import Counter, deque
from math import inf
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mockingbird import (asm, bmc, can, capture, cec, centronics, dali, dht, framed, gamepad, hx711, i2c, i2s, identify,
                         irp, jtag, lcd, mdio, microwire, model, nec, onewire, pdm, ps2, usb, wiegand)

PROGRAMS = Path(__file__).resolve().parent.parent / "programs"
HZ = 50e6
LONG = capture.LONG
FRAME, LATCH, APPLY = model.Host.FRAME, model.Host.LATCH, model.Host.APPLY
START = APPLY + 1                       # an engine's first clock, counted from the beginning of the frame that sets RUN


# ---- a line, and capture.s on it

class Line:
    """The first level and the clocks at which it changes."""
    def __init__(self, first, edges):
        self.first, self.edges = first, list(edges)

    @classmethod
    def of(cls, levels):
        return cls(levels[0], [k for k in range(1, len(levels)) if levels[k] != levels[k - 1]])

    def levels(self, n):
        """Its level in each of the first n clocks"""
        out, lv, at = [], self.first, 0
        for e in self.edges:
            if e >= n:
                break
            out += [lv] * (e - at)
            at, lv = e, lv ^ 1
        return out + [lv] * (n - at)


def pushes(line, clkdiv, begin=0, end=None):
    """capture.s, started so that its first clock is begin -> [(clock of the PUSH, byte)], with no limit of the FIFO.
    Tick k is at clock begin + clkdiv * (k + 1) - 1 and sees the line as it was 2 clocks before."""
    edges, first, n = line.edges, line.first, len(line.edges)
    base = begin + clkdiv - 3
    i = bisect_right(edges, base)

    def find(level, k, step):
        nonlocal i
        while True:
            t = base + clkdiv * k
            while i < n and edges[i] <= t:
                i += 1
            if first ^ (i & 1) == level:
                return k
            if i >= n:
                return None
            span = clkdiv * step
            k += step * -(-(edges[i] - t) // span)

    out = []
    k = find(1, 0, 1)
    k = None if k is None else find(0, k + 1, 1)
    if k is None:
        return out
    k += 5
    level = 1
    while True:
        saved = i
        d = find(level, k, 2)
        if d is not None and d <= k + 510:
            looks, push, nxt = (d - k) // 2, d + 2, d + 5
        else:
            i = saved
            z = find(level, k + 512, 1)
            if z is None:
                return out
            looks, push, nxt = LONG, z + 3, z + 6
        clock = begin + clkdiv * (push + 1) - 1
        if end is not None and clock >= end:
            return out
        out.append((clock, looks))
        k, level = nxt, level ^ 1


def host(pushed, begin=0, frame=FRAME):
    """The FIFO of 16 and a host that pops as fast as its port allows, a frame every 196 clocks, the first at clock
    begin -> (how many bytes the host keeps, the clock at which it begins the frame that starts the program again; None
    when no byte was lost).

    A frame brings the status as it was at its clock LATCH and pops, if the FIFO had a byte then, at its clock APPLY; a
    push in one of those clocks comes after it. A push that finds 16 bytes is lost and sets RX_OVF, which the host sees
    in the status of the next frame. The FIFO was full at the loss, so the host knows this much: counted from the last
    frame whose status was clean, the byte of that frame and the 15 after it were pushed before the loss, or the 16
    after it when that frame had found the FIFO empty. It pops those and keeps them, and writes CTRL in the frame after.
    When the clean frame's pop came before the loss, the next byte is good too. The host cannot know that, and the byte
    is not kept."""
    fifo, k, ok, n, t = 0, 0, False, len(pushed), begin
    while k < n:
        for at, what in ((t + LATCH, "latch"), (t + APPLY, "apply"), (t + frame, "next")):
            while k < n and pushed[k][0] < at:
                if fifo == 16:
                    clean = t - frame if what == "latch" else t         # the last frame with a clean status
                    before = ok and what != "apply"                     # its pop came before the loss
                    return k - before, clean + frame * (16 if ok else 17)
                fifo += 1
                k += 1
            if what == "latch":
                ok = fifo > 0
            elif what == "apply" and ok:
                fifo -= 1
        t += frame
        if fifo == 0 and k < n and pushed[k][0] > t + frame:            # nothing to do for a while: whole frames on
            t, ok = t + (pushed[k][0] - t) // frame * frame, False
    return n, None


def segment(line, clkdiv, begin=0, end=None, frame=FRAME):
    """capture.s with its first clock at begin, popped until a byte is lost or the line ends -> (the bytes that the host
    keeps, the first clock of the program once the host has started it again; None when nothing was lost). The program's
    first clock is START clocks after the beginning of the frame that sets RUN, and the host's next frame follows."""
    window = 200_000 * max(1, clkdiv // 16)         # the pushes up to some clock do not depend on what comes later
    while True:
        stop = begin + window if end is None else min(end, begin + window)
        last = end is not None and stop == end or end is None and (not line.edges or stop > line.edges[-1] + 600 * clkdiv)
        p = pushes(line, clkdiv, begin, None if last and end is None else stop)
        m, again = host(p, begin + frame - START, frame)
        if again is not None or last:
            return [b for _, b in p[:m]], (None if again is None else again + START)
        window *= 8


def grab(line, end, most=4000, pieces=32, seconds=10, closing=True, frame=FRAME):
    """What a host gets from capture.s on this line -> a function from CLKDIV to pieces, for identify.search(). The line
    is played again for every call, up to clock end: the first seconds of it, 4000 bytes and 32 pieces at most. A piece
    ends where a byte was lost; the host starts the program again for the next one. closing: when nothing has come for
    515 ticks after the last byte, the host adds a LONG for the level that the line is still at; here that is read off
    the line, which has not moved in the last 520 ticks. frame: the clocks from one frame of the host to the next."""
    def take(c):
        parts, at, n, stop = [], 0, 0, min(end, int(seconds * 50e6))
        while at is not None and at < stop and n < most and len(parts) < pieces:
            got, at = segment(line, c, begin=at, end=stop, frame=frame)
            if got:
                parts.append(got[:most - n])
                n += len(parts[-1])
                if closing and at is None and n < most:
                    seen = bisect_right(line.edges, stop - 1)
                    if stop - line.edges[seen - 1] >= 520 * c:
                        parts[-1].append(LONG)
        return parts
    return take


# ---- signals of protocols that the tool knows, made by the programs on the model

_cache = {}


def program(name):
    if name not in _cache:
        _cache[name] = asm.assemble((PROGRAMS / f"{name}.s").read_text())
    return _cache[name]


def run(name, feed, ticks, device=None, idle=0, until=None, pop=True, **cfg):
    """The program with every clock a tick. feed: bytes, or (tick, byte) for one that comes no earlier. device(t, out,
    oe) -> the 16 inputs. -> [(tick, out, oe)] at every change"""
    chip = model.Chip()
    chip.load(program(name), **cfg)
    e, pins = chip.engines[0], chip.pins
    e.clkdiv = 1
    chip.start()
    queue = deque(x if isinstance(x, tuple) else (0, x) for x in feed)
    trace, was, inp, stall = [(0, 0, 0)], (0, 0), idle, 0
    for t in range(ticks):
        while queue and queue[0][0] <= t and e.push(queue[0][1]):
            queue.popleft()
        if device:
            inp = device(t, pins.out, pins.oe)
        e.clock(inp)
        if pop and e.rx:
            e.rx.popleft()
        if (pins.out, pins.oe) != was:
            was = (pins.out, pins.oe)
            trace.append((t, *was))
        stall = stall + 1 if e.stalled and not queue else 0
        if until is not None and stall >= until:
            break
    trace.append((t + 1, *was))
    return trace


def wire(trace, pin, pull=1):
    """-> Line in ticks of one pin; a pad that is not driven reads pull"""
    first, edges, lv = None, [], None
    for t, out, oe in trace:
        now = (out >> pin) & 1 if pin < 8 or (oe >> (pin - 8)) & 1 else pull
        if lv is None:
            first = lv = now
        elif now != lv:
            edges.append(t)
            lv = now
    return Line(first, edges)


def back(pins, pull=1, extra=0):
    """uio pads read back"""
    def device(t, out, oe):
        inp = extra
        for p in pins:
            if (out >> p) & 1 if (oe >> (p - 8)) & 1 else pull:
                inp |= 1 << p
        return inp
    return device


def scale(line, c, rng=random):
    """ticks -> clocks, with a random offset"""
    at = rng.randrange(c) if c > 1 else 0
    return Line(line.first, [e * c + at + 40 for e in line.edges])


def text(rng, n):
    kind = rng.randrange(4)
    if kind == 0:
        words = ("hello world the quick brown fox jumps over lazy dog OK ERROR AT+GMR ready boot v1.2 temp=23.5 hum=48 "
                 "$GPGGA,123519,4807.038,N").split()
        s = ""
        while len(s) < n:
            s += rng.choice(words) + rng.choice([" ", "\r\n", ",", " "])
        return list(s.encode())[:n]
    if kind == 1:
        return [rng.randrange(256) for _ in range(n)]
    if kind == 2:
        return [rng.randrange(32, 127) for _ in range(n)]
    base = [rng.randrange(256) for _ in range(rng.randint(3, 12))]     # a message that comes again and again with a count in it
    out, k = [], 0
    while len(out) < n:
        out += base + [k & 255]
        k += 1
    return out[:n]


def gaps(rng, data, frame):
    """bytes with idle time here and there, in ticks"""
    kind, t, out = rng.randrange(3), 0, []
    for b in data:
        if kind == 1 and rng.random() < 0.2 or kind == 2:
            t += rng.randrange(1, 20 * frame)
        t += frame
        out.append((t, b))
    return out


BAUDS = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 31250, 14400, 74880, 100000, 250000]


def uart(rng):
    kind = rng.choice(["uart_tx", "uart_tx", "uart_tx_parity", "uart_tx_fast"])
    n = rng.randint(4, 120)
    if kind == "uart_tx_fast":
        c, per = rng.choice([(6, 9), (12, 9)]), 9
        c = c[0]
    else:
        per = 8
        c = max(1, round(HZ / 8 / rng.choice(BAUDS)))
    bits = 11 if kind == "uart_tx_parity" else 10
    data = text(rng, n)
    tr = run(kind, gaps(rng, data, bits * per), 60 * bits * per * n, until=6 * bits * per)
    return scale(wire(tr, 0), c, rng), dict(family="UART", rate=HZ / per / c, format="8E1" if bits == 11 else "8N1", program=kind)


def frames(rng):
    what = rng.choice(["DMX512", "Modbus", "LIN"])
    feed, t = [], 0
    if what == "DMX512":
        c, fmt = 25, "8N2"
        slots = [rng.randrange(256) if rng.random() < 0.6 else 0 for _ in range(rng.choice([24, 48, 100]))]
        for _ in range(2):
            feed += framed.dmx(slots)
    elif what == "Modbus":
        c, fmt = rng.choice([326, 651, 54, 163]), "8N2"
        for _ in range(rng.randint(2, 5)):
            f, frame = framed.modbus(rng.randrange(1, 248), rng.choice([3, 4, 6, 16]),
                                     [rng.randrange(256) for _ in range(rng.randint(4, 20))])
            feed += [(t, b) for b in f]
            t += 88 * (len(frame) + rng.randint(5, 30))
    else:
        c, fmt = rng.choice([326, 651, 600]), "8N2"
        for _ in range(rng.randint(3, 8)):
            f, frame = framed.lin(rng.randrange(60), [rng.randrange(256) for _ in range(rng.choice([2, 4, 8]))], rng.random() < 0.7)
            feed += [(t, b) for b in f]
            t += 88 * (len(frame) + rng.randint(4, 20)) + 200
    tr = run("uart_tx_frames", feed, 400000, until=2000)
    return scale(wire(tr, 0), c, rng), dict(family="UART", rate=HZ / 8 / c, format=fmt, same=("8N1",), use=what,
                                            program="uart_tx_frames")


ANY = ["5N1", "6N1", "7N1", "7N2", "7E1", "7O1", "7E2", "7O2", "8N1", "8N2", "8E1", "8O1", "8E2", "8O2", "9N1"]


def uart_any(rng):
    """A UART in any of 15 formats, drawn by hand: no program of the repository sends most of them. same: the format
    with the other number of stop bits, where that is this same line (a second stop bit is a pause of one bit)."""
    form = rng.choice(ANY)
    data, parity, stops = int(form[0]), form[1], int(form[2])
    T, n = round(HZ / rng.choice(BAUDS)), rng.randint(4, 120)
    pause = rng.choice([lambda: 0, lambda: 0, lambda: 1, lambda: rng.randint(0, 3), lambda: rng.randint(1, 29),
                        lambda: rng.randint(0, 200) if rng.random() < 0.2 else 0])
    bytes_ = [rng.randrange(512) for _ in range(n)] if data == 9 else [b & (1 << data) - 1 for b in text(rng, n)]
    bits, least = [1] * 40, inf
    for byte in bytes_:
        idle = pause()
        least = min(least, idle)
        value = [byte >> k & 1 for k in range(data)]
        bits += [0, *value, *[sum(value) % 2 ^ (parity == "O")] * (parity != "N"), *[1] * (stops + idle)]
    at, edges = rng.randrange(T), []
    for length in nrz(bits + [1] * 40 + [0], T):
        at += length
        edges.append(at)
    same = (form[:2] + "1",) if stops == 2 else (form[:2] + "2",) if least else ()
    return Line(1, edges[:-1]), dict(family="UART", rate=HZ / T, format=form, same=same, program="none: drawn by hand")


def ir_nec(rng):
    feed, t = [], 0
    for _ in range(rng.randint(1, 3)):
        feed += [(t, b) for b in (nec.frame(rng.randrange(256), rng.randrange(256)) if rng.random() < 0.6
                                  else nec.extended(rng.randrange(65536), rng.randrange(256)))]
        t += round(108000 / 4.38)
        for _ in range(rng.randrange(3)):
            feed += [(t, b) for b in nec.repeat()]
            t += round(108000 / 4.38)
    tr = run("ir_nec_tx", feed, 700000, device=back([8]), until=9000)
    led = wire(tr, 0)
    raw = rng.random() < 0.3
    if raw:
        return scale(led, 219, rng), dict(family="NEC", rate=None, raw=True, program="ir_nec_tx")
    return scale(module(led, 6, rng), 219, rng), dict(family="NEC", rate=None, program="ir_nec_tx and a receiver module")


def module(led, cycle, rng):
    """a receiver module: low from a burst's start until a few periods after its last pulse"""
    on, off = rng.uniform(1, 6) * cycle, rng.uniform(2, 8) * cycle
    ups = [e for k, e in enumerate(led.edges) if led.first ^ ((k + 1) & 1)]
    edges, start, last = [], None, None
    for u in ups:
        if start is None or u - last > 9 * cycle:
            if start is not None:
                edges += [round(start + on), round(last + off)]
            start = u
        last = u
    if start is not None:
        edges += [round(start + on), round(last + off)]
    return Line(1, edges)


def ir_pattern(rng):
    name = rng.choice(["rc5", "rc6", "sirc"])
    c, loop = irp.VARIANTS[name]
    feed = []
    toggle = rng.randrange(2)
    for key in range(rng.randint(1, 3)):
        a, b = rng.randrange(256), rng.randrange(256)
        for _ in range(rng.randint(1, 3)):
            if name == "rc5":
                feed += irp.rc5(a & 31, b & 127, toggle)
            elif name == "rc6":
                feed += irp.pattern(irp.rc6_units(a, b, toggle) + [0] * 180)
            else:
                feed += irp.sirc(b & 127, a & 31)
        toggle ^= 1
    source = (PROGRAMS / "ir_pattern_tx.s").read_text().replace("SET  X, 29 ", f"SET  X, {loop} ")
    _cache["ir_" + name] = asm.assemble(source)
    tr = run("ir_" + name, feed, 900000, device=back([8], 0), until=9000)
    led = wire(tr, 8, 0)
    fam = {"rc5": "RC-5", "rc6": "RC-6", "sirc": "SIRC"}[name]
    if rng.random() < 0.3:
        return scale(led, c, rng), dict(family=fam, rate=None, raw=True, program="ir_pattern_tx")
    return scale(module(led, 6, rng), c, rng), dict(family=fam, rate=None, program="ir_pattern_tx and a receiver module")


def manch(rng):
    c = rng.choice([1, 2, 5, 10, 31, 100, 325])
    feed, t = [], 0
    for _ in range(rng.randint(2, 6)):
        n = rng.randint(2, 14)
        feed += [(t, b) for b in [n - 1, 0x55, *[rng.randrange(256) for _ in range(n - 1)]]]
        t += n * 128 + rng.randrange(40, 900)
    tr = run("manchester_tx", feed, 60000, device=back([8]), until=400)
    return scale(wire(tr, 8), c, rng), dict(family="Manchester", rate=HZ / 16 / c, program="manchester_tx")


def dali_(rng):
    feed = []
    for _ in range(rng.randint(2, 8)):
        if rng.random() < 0.5:
            to = rng.choice([dali.short(rng.randrange(64)), dali.group(rng.randrange(16)), dali.BROADCAST])
            feed += dali.command(to, rng.randrange(256))
        else:
            feed += dali.level(dali.short(rng.randrange(64)), rng.randrange(255))
    if rng.random() < 0.5:
        tr = run("dali_tx", feed, 60000, device=back([8]), until=400)
        return scale(wire(tr, 8), 2604, rng), dict(family="DALI", rate=1200, program="dali_tx")
    gear = dali.Gear(0, 1, 8, lambda a, b: rng.randrange(256) if a & 1 and rng.random() < 0.7 else None, settle=rng.randrange(70, 180))
    def device(t, out, oe):
        lv = gear(t, out, oe)
        return lv[1] << 1
    run("dali_query", feed, 60000, device=device, until=600)
    return scale(Line.of(gear.wire), 2604, rng), dict(family="DALI", rate=1200, program="dali_query and a control gear")


def cec_(rng):
    bus = cec.Bus(8, 4, 1000 / 150)             # the follower has address 4; a tick of cec_tx.s is 150 us
    feed, t = [], 0
    for _ in range(rng.randint(1, 4)):
        to = rng.choice([4, 4, 15])
        data = [rng.randrange(256) for _ in range(rng.randrange(0, 5))]
        feed += [(t, b) for b in cec.message(rng.randrange(1, 4), to, *data)]
        t += (len(data) + 2) * 170 + 400

    def device(t, out, oe):
        return bus(t, out, oe)[8] << 8
    run("cec_tx", feed, 30000, device=device, until=300)
    return scale(Line.of(bus.line), 7500, rng), dict(family="CEC", rate=None, program="cec_tx and a follower")


def can_(rng):
    c = rng.choice([2, 4, 8, 16, 20])
    node = can.Node(bit=25)
    feed, t = [], 0
    for _ in range(rng.randint(2, 6)):
        data = [rng.randrange(256) for _ in range(rng.randrange(9))]
        feed += [(t, b) for b in can.for_fifo(rng.randrange(2048), data, 0)]
        t += rng.randrange(200, 6000)
    line = []

    def device(t, out, oe):
        chip = (out >> 8) & 1 if oe & 1 else 1
        lv = chip & node.out
        line.append(lv)
        node.step(lv)
        return lv << 1
    run("can_tx", feed, 60000, device=device, until=600, CLKDIV=1)
    return scale(Line.of(line), c, rng), dict(family="CAN", rate=HZ / 25 / c, program="can_tx and a node")


def usb_(rng):
    feed, t = [], 0
    for _ in range(rng.randint(2, 5)):
        addr, endp = rng.randrange(128), rng.randrange(3)
        kind = rng.randrange(3)
        p = (usb.token(rng.choice(["IN", "OUT", "SETUP"]), addr, endp) if kind == 0
             else usb.handshake(rng.choice(["ACK", "NAK"])) if kind == 1
             else usb.data(rng.choice(["DATA0", "DATA1"]), [rng.randrange(256) for _ in range(rng.randrange(9))]))
        feed += [(t, b) for b in usb.for_fifo(p)]
        t += rng.randrange(700, 8000)
    dminus = rng.randrange(2)
    tr = run("usb_tx", feed, 60000, until=600,
             device=lambda t, out, oe: (((out >> 8) & 1 if oe & 1 else 0) << 8) | (((out >> 9) & 1 if oe & 2 else 1) << 9))
    return (scale(wire(tr, 9, 1) if dminus else wire(tr, 8, 0), 1, rng),
            dict(family="USB low speed", rate=1.5e6, program="usb_tx", line="D-" if dminus else "D+"))


def pd(rng):
    feed, t = [], 0
    if rng.random() < 0.5:
        for k in range(rng.randint(1, 4)):
            objs = [rng.randrange(1 << 32) for _ in range(rng.randrange(4))]
            m = bmc.pd_message(bmc.pd_header(rng.randrange(1, 16), len(objs), k), objs)
            feed += [(t, b) for b in bmc.push(m)]
            t += len(m) * 24 + rng.randrange(300, 3000)
        c, fam, rate = 7, "USB PD", 300e3
    else:
        for k in range(rng.randint(1, 5)):
            h = rng.choice([1, 2, 3, 4, 5, 0x51, 0x71])
            m = bmc.qi_packet(h, [rng.randrange(256) for _ in range(bmc.qi_size(h))], rng.randint(11, 25))
            feed += [(t, b) for b in bmc.push(m)]
            t += len(m) * 24 + rng.randrange(300, 3000)
        c, fam, rate = 1042, "Qi", 2000
    tr = run("bmc_tx", feed, 100000, device=back([8], 0), until=400)
    return scale(wire(tr, 8, 0), c, rng), dict(family=fam, rate=rate, program="bmc_tx")


def ws(rng):
    leds = rng.randint(2, 40)
    data = [rng.choice([0, 255, rng.randrange(256), rng.randrange(256)]) for _ in range(3 * leds)]
    feed, t = [], 0
    for _ in range(3):
        feed += [(t, b) for b in data]
        t += len(data) * 240 + rng.randrange(2500, 9000)
    tr = run("ws2812", feed, 200000, until=2000)
    return scale(wire(tr, 0), 2, rng), dict(family="WS2812", rate=HZ / 60, program="ws2812")


def dht_(rng):
    rng.randrange(1000), rng.randrange(-400, 800)       # two numbers that nothing uses; without them the lines of a seed change
    feed = [(k * 3000, 0) for k in range(rng.randint(1, 3))]
    sensor = dht.Sensor(8, dht.frame(rng.randrange(1000) / 10, rng.randrange(-400, 800) / 10), us=1)
    # the sensor in steps of 1 us and the program in ticks of 5 us
    chip = model.Chip()
    chip.load(program("dht22"))
    e, pins = chip.engines[0], chip.pins
    e.clkdiv = 5
    chip.start()
    for t in range(len(feed) * 15000):
        if t % 15000 == 100:
            e.push(0)
        lv = sensor(t, pins.out, pins.oe)[8]
        e.clock(lv << 8)
        if e.rx:
            e.rx.popleft()
    return scale(Line.of(sensor.wire), 50, rng), dict(family="DHT", rate=None, program="dht22 and a sensor")


def servo_(rng):
    n, feed, t = rng.randint(1, 6), [], 0
    for _ in range(n):
        feed.append((t, rng.randrange(20, 240)))
        t += rng.randrange(4000, 20000)
    tr = run("servo", feed, 5000 * rng.randint(8, 25))
    return scale(wire(tr, 0), 200, rng), dict(family="servo", rate=None, program="servo")


def pwm_(rng):
    c, n = rng.choice([1, 2, 9, 40, 187, 1000]), rng.randint(1, 20)
    feed = [(k * 267 * rng.randint(1, 5), rng.randrange(6, 250)) for k in range(n)]
    tr = run("pwm", sorted(feed), 267 * 80)
    return scale(wire(tr, 0), c, rng), dict(family="PWM", rate=HZ / 267 / c, program="pwm", levels=n)


def stepper_(rng):
    s = rng.randrange(256)
    tr = run("stepper", [0x80 | 60, s] + [0x80 | 60, s] * 3, 200000, until=700)
    c = rng.choice([5, 50, 100])
    return scale(wire(tr, 0), c, rng), dict(family="clock", rate=HZ / c / (2 * s + 10), program="stepper, STEP")


def as_bits(device):
    """a device that returns {pin: level} -> one that returns the 16 inputs"""
    def step(t, out, oe):
        return sum(lv << pin for pin, lv in device(t, out, oe).items())
    return step


def onewire_(rng):
    """onewire.s and a DS18B20-like device, clock by clock"""
    rom = onewire.rom_code(0x28, rng.randrange(1 << 48))
    dev = onewire.Device(rom, [rng.randrange(256) for _ in range(9)])
    bus = onewire.Wire(dev, rise=rng.choice([0, 20, 60]))
    whole = lambda *data: [x for b in data for x in (8, b)]
    cmds = []
    for _ in range(rng.randint(1, 3)):
        cmds += [0] + rng.choice([whole(0x33, *[255] * 8),
                                  whole(0xCC, 0xF0, rng.randrange(6), 0, *[255] * rng.randint(1, 6)),
                                  whole(0x55, *rom, 0xF0, 0, 0, *[255] * rng.randint(1, 4))])
    chip = model.Chip()
    chip.load(program("onewire"))
    e, pins = chip.engines[0], chip.pins
    chip.start()
    queue, quiet, t = deque(cmds), 0, 0
    while quiet < 20000 and t < 3000000:
        if queue and e.push(queue[0]):
            queue.popleft()
        lv = bus.clock((pins.out >> 13) & 1, (pins.oe >> 5) & 1)
        e.clock(lv << 13)
        if e.rx:
            e.rx.popleft()
        quiet = quiet + 1 if e.stalled and not queue else 0
        t += 1
    return scale(Line.of(bus.level), 1, rng), dict(family="1-Wire", rate=None, program="onewire and a device")


def sent_(rng):
    us, low = rng.choice([3, 3, 5, 10, 30, 90]), rng.choice([4, 5, 6])
    n, pulses = rng.choice([6, 6, 6, 4, 3]), []
    pause = rng.random() < 0.5
    for k in range(rng.randint(3, 30)):
        pulses += capture.sent_pulses(rng.randrange(16), [rng.randrange(16) for _ in range(n)])
        if pause:
            pulses.append(rng.randint(30, 300))
    out, t = [], 400
    for p in pulses:
        out += [t, t + low]
        t += p
    line = Line(1, out + [t, t + low])
    return scale(line, us * 50, rng), dict(family="SENT", rate=None, program="none: capture.sent_pulses")


def ps2_(rng):
    high, low = rng.randint(30, 50), rng.randint(30, 50)
    frames_ = [ps2.frame(rng.choice([0x1C, 0xF0, 0xE0, 0xAA, 0xFA, rng.randrange(256)]), high, low, 15, rng.randint(50, 3000))
               for _ in range(rng.randint(3, 30))]
    clk, dat = ps2.wave(*frames_, tail=100)
    if rng.random() < 0.5:
        return scale(Line.of(clk), 50, rng), dict(family="clock", rate=1e6 / (high + low), program="none: ps2.frame, CLK")
    return scale(Line.of(dat), 50, rng), dict(family="PS/2 data", rate=1e6 / (high + low), program="none: ps2.frame, DAT")


# ---- the wires of clocked buses: a data wire has to be refused, a clock wire is a clock

def lcd_(rng):
    feed = lcd.start() + [b for _ in range(rng.randint(1, 3))
                          for b in lcd.goto(rng.randrange(2), rng.randrange(8))
                          + lcd.text("".join(chr(rng.randrange(32, 127)) for _ in range(rng.randint(4, 16))))]
    return "hd44780", feed, 200000, None, {**{f"D{4 + k}": k for k in range(4)}, "RS": 4, "E": 5}, [60, 40], ("E",)


def bus_line(rng, only=None):
    data = lambda n: text(rng, n)
    kind = only or rng.choice(["spi", "spi", "i2c", "i2c", "i2s", "jtag", "mdio", "microwire", "lcd", "centronics", "wiegand",
                               "gamepad", "hx711", "pdm", "swd"])
    if kind == "spi":
        feed, t = [], 0
        for _ in range(rng.randint(2, 12)):
            n = rng.choice([1, 2, 3, 4, 8, 16, 32])
            feed += [(t, b) for b in [n - 1, *data(n)]]
            t += n * 60 + rng.randrange(40, 2000)
        name = "spi_master" + rng.choice(["", "_mode1", "_mode2", "_mode3"])
        job = name, feed, 60000, None, {"MOSI": 4, "SCK": 3, "CS": 2}, [2, 3, 5, 9, 25, 90, 400], ("SCK",)
    elif kind == "i2c":
        target = i2c.Target(0x42)
        bus = i2c.Bus(target)
        def device(t, out, oe):
            sda, scl = bus.clock(bool(oe & 1), bool(oe & 2))
            return sda << 8 | scl << 9
        feed, t = [], 0
        for _ in range(rng.randint(2, 10)):
            n = rng.randint(1, 8)
            feed += [(t, b) for b in [n, 0x84, *data(n)]]
            t += (n + 1) * 130 + rng.randrange(60, 3000)
        run("i2c_master", feed, 60000, device=device, until=800)
        pick = rng.choice(["SDA", "SDA", "SCL"])
        return finish(rng, Line.of(bus.sda if pick == "SDA" else bus.scl), [12, 42, 50], "i2c_master", pick, pick == "SCL")
    elif kind == "i2s":
        n = rng.randint(20, 150)
        loud = rng.choice([200, 3000, 32767])
        sound = i2s.fifo([(rng.randrange(-loud, loud) & 0xFFFF, rng.randrange(-loud, loud) & 0xFFFF) for _ in range(n)])
        job = "i2s_tx", sound, 90000, None, {"SCK": 0, "WS": 1, "SD": 2}, [2, 6, 12], ("SCK", "WS")
    elif kind == "jtag":
        s = jtag.Session().reset().idle(2)
        for _ in range(rng.randint(3, 20)):
            s.ir(rng.randrange(32), 5)
            s.dr(rng.randrange(1 << 32), 32)
        job = "jtag", s.bytes(), 60000, None, {"TCK": 2, "TDI": 3, "TMS": 4}, [2, 5, 10, 50], ("TCK",)
    elif kind == "mdio":
        phy = mdio.Phy(1)
        bus = mdio.Bus(phy)
        def device(t, out, oe):
            return bus.clock((out >> 2) & 1, (out >> 8) & 1 if oe & 1 else None) << 8
        feed = []
        for _ in range(rng.randint(3, 20)):
            reg = rng.randrange(32)
            feed += mdio.read_frame(1, reg) if rng.random() < 0.6 else mdio.write_frame(1, reg, rng.randrange(65536))
        run("mdio_controller", feed, 60000, device=device, until=800)
        pick = rng.choice(["MDIO", "MDIO", "MDC"])
        return finish(rng, Line.of(bus.mdio if pick == "MDIO" else bus.mdc), [6, 10, 25], "mdio_controller", pick, pick == "MDC")
    elif kind == "microwire":
        part = microwire.Eeprom(2, 3, 4, 0, busy=600)
        feed = microwire.ewen()
        for _ in range(rng.randint(5, 25)):
            feed += (microwire.write(rng.randrange(128), rng.randrange(256)) if rng.random() < 0.6
                     else microwire.read(rng.randrange(128), rng.randint(1, 4)))
        job = "microwire", feed, 60000, as_bits(part), {"DI": 4, "SK": 3, "CS": 2}, [10, 15, 50], ("SK",)
    elif kind == "lcd":
        job = lcd_(rng)
    elif kind == "centronics":
        feed, printer = data(rng.randint(60, 400)), as_bits(centronics.Printer(0, 0, work=rng.choice([0, 20, 90])))
        job = "centronics", feed, 30000, printer, {**{f"D{k}": 8 + k for k in range(8)}, "STROBE": 0}, [25, 50], ("STROBE",)
    elif kind == "wiegand":
        feed = [b for _ in range(rng.randint(2, 8)) for b in wiegand.fifo(wiegand.frame26(rng.randrange(256), rng.randrange(65536)))]
        job = "wiegand_tx", feed, 40000, back([8]), {"D0": 8, "D1": 9}, [1250], ()
    elif kind == "gamepad":
        pad = gamepad.Pad(2, 3, 0, lambda: [rng.randrange(2) for _ in range(16)])
        feed = [(k * rng.choice([200, 5500]), rng.choice([7, 15])) for k in range(rng.randint(8, 30))]
        job = "gamepad", sorted(feed), 160000, as_bits(pad), {"LATCH": 2, "CLK": 3}, [150], ("CLK",)
    elif kind == "hx711":
        part = hx711.Converter(0, 1, [rng.randrange(1 << 24) for _ in range(rng.randint(4, 20))], period=4000, t2=1, us=2)
        line = []
        def device(t, out, oe):
            lv = part(t, out, oe)[1]
            line.append(lv)
            return lv << 1
        tr = run("hx711", [], 90000, device=device)
        pick = rng.choice(["SCK", "DOUT"])
        return finish(rng, wire(tr, 0) if pick == "SCK" else Line.of(line), [25, 10], "hx711", pick, pick == "SCK")
    elif kind == "pdm":
        mic = pdm.Microphone(0, 1, pdm.modulate(pdm.tone(4000, rng.choice([300, 1000, 3000]))))
        line = []
        def device(t, out, oe):
            lv = mic(t, out, oe)[1]
            line.append(lv)
            return lv << 1
        tr = run("pdm_rx", [], 30000, device=device)
        pick = rng.choice(["CLK", "DAT", "DAT"])
        return finish(rng, wire(tr, 0) if pick == "CLK" else Line.of(line), [4, 5, 6], "pdm_rx", pick, pick == "CLK")
    else:                       # SWD with nobody there: line resets, requests, writes of raw bytes
        feed = []
        for _ in range(rng.randint(3, 12)):
            n = rng.randint(1, 8)
            feed += [n - 1, *[rng.choice([255, rng.randrange(256)]) for _ in range(n)], 0]
        job = "swd", feed, 60000, back([12]), {"SWDIO": 12, "SWCLK": 6}, [3, 5, 10, 50], ("SWCLK",)
    name, feed, ticks, device, pins, cs, clocks = job
    tr = run(name, feed, ticks, device=device, until=6000)
    pick = rng.choice(list(pins))
    return finish(rng, wire(tr, pins[pick]), cs, name, pick, pick in clocks)


def finish(rng, line, cs, name, pick, clock):
    c = rng.choice(cs)
    if clock:
        ups = [e for k, e in enumerate(line.edges) if line.first ^ ((k + 1) & 1)]
        gaps_ = sorted(b - a for a, b in zip(ups, ups[1:]))
        return scale(line, c, rng), dict(family="clock", rate=HZ / c / gaps_[len(gaps_) // 2] if gaps_ else None, program=name, pin=pick)
    return scale(line, c, rng), dict(family=None, program=name, pin=pick)


# ---- lines that are nothing it knows

def from_lengths(first, lengths):
    out, t = [], 500
    for x in lengths:
        out.append(t)
        t += max(6, round(x))
    return Line(first, out + [t])


def nrz(bits, T, first=1):
    """levels per bit -> lengths"""
    was, run_ = first, 0
    lengths = []
    for b in bits:
        if b == was:
            run_ += 1
        else:
            lengths.append(run_ * T)
            was, run_ = b, 1
    lengths.append(run_ * T)
    return lengths[1:] if bits[0] != first else lengths


def noise(rng):
    """random lengths, of three kinds"""
    n, first = rng.randint(30, 2500), rng.randrange(2)
    mean = 10 ** rng.uniform(1.5, 5) * 5
    kind = rng.choice(["telegraph", "telegraph, two means", "uniform", "clock with jitter"])
    if kind == "telegraph":
        x = [rng.expovariate(1 / mean) for _ in range(n)]
    elif kind == "telegraph, two means":
        r = rng.uniform(1.5, 20)
        x = [rng.expovariate(1 / (mean * (r if k % 2 else 1))) for k in range(n)]
    elif kind == "uniform":
        low, high = mean, mean * rng.uniform(1.3, 12)
        x = [rng.uniform(low, high) for _ in range(n)]
    else:
        s, d = rng.uniform(0.08, 0.3), rng.uniform(0.2, 0.8)
        x = [max(0.1, rng.gauss(1, s)) * mean * (d if k % 2 else 1 - d) for k in range(n)]
    return from_lengths(first, x), dict(family=None, what=kind, n=n)


def random_bits(rng):
    """a stream of random bits with no clock, no frame, or with frames that nothing here has"""
    T = 10 ** rng.uniform(1.6, 5)
    kind = rng.choice(["stream", "bursts", "async frames", "packets"])
    first = rng.randrange(2)
    if kind == "stream":
        p = rng.choice([0.5, 0.5, 0.3, 0.7])
        bits = [int(rng.random() < p) for _ in range(rng.randint(60, 4000))]
        return from_lengths(1 - first, nrz(bits, T, first)), dict(family=None, what="random bits, a stream", T=round(T))
    bits = []
    if kind == "bursts":
        size, idle = rng.choice([8, 9, 12, 16, 24, 32]), rng.randrange(2)
        gap = lambda: rng.choice([2, 3, rng.randint(4, 60)])
        for _ in range(rng.randint(5, 200)):
            bits += [rng.randrange(2) for _ in range(size)] + [idle] * gap()
        what = f"bursts of {size} random bits"
    elif kind == "async frames":
        size, idle = rng.choice([4, 10, 11, 12, 16]), rng.randrange(2)
        for _ in range(rng.randint(5, 200)):
            bits += [1 - idle] + [rng.randrange(2) for _ in range(size)] + [idle] * rng.choice([1, 1, 2, rng.randint(1, 40)])
        what = f"start bit, {size} random bits, stop bit"
    else:
        for _ in range(rng.randint(3, 40)):
            bits += ([k % 2 for k in range(rng.choice([16, 32]))] + [rng.randrange(2) for _ in range(rng.choice([64, 128, 200]))]
                     + [0] * rng.randint(20, 90))
        what = "a preamble of 0101 and random bits"
    return from_lengths(1 - first, nrz(bits, T, first)), dict(family=None, what=what, T=round(T))


def pulse_code(rng):
    """a code of pulses that nobody uses: a random leader, bits as pauses or as pulses"""
    u = 10 ** rng.uniform(2.3, 4.7)
    lead = [rng.randint(2, 20), rng.randint(1, 12)] if rng.random() < 0.7 else []
    zero, one = rng.sample([1, 2, 3, 4, 5], 2)
    on, size = rng.choice([1, 1, 2]), rng.choice([8, 12, 16, 24, 32, 37, 48])
    by = rng.choice(["pause", "pulse", "both"])
    x = []
    for _ in range(rng.randint(2, 12)):
        x += lead
        for _ in range(size):
            b = rng.randrange(2)
            x += ([on, one if b else zero] if by == "pause" else [one if b else zero, on] if by == "pulse"
                  else [one, zero] if b else [zero, one])
        x += [on, rng.randint(20, 90)]
    what = f"a made-up {by} code, leader {lead}, {zero} and {one} units, {size} bits"
    return from_lengths(rng.randrange(2), [t * u for t in x]), dict(family=None, what=what, u=round(u))


def other_codes(rng):
    """line codes and protocols that the tool does not know"""
    kind = rng.choice(["MFM", "Miller", "DCC", "J1850 VPW", "8b10b-like", "PT2262", "RZ", "CAN with a wrong CRC", "Morse"])
    first = rng.randrange(2)
    bits = [rng.randrange(2) for _ in range(rng.randint(60, 1500))]
    if kind in ("MFM", "Miller"):
        # an edge in the middle of a 1; between two 0s an edge at the border
        T, x, run_, was = 10 ** rng.uniform(1.9, 4), [], 0.0, 1
        for b in bits:
            if b:
                run_ += 0.5
                x.append(run_)
                run_ = 0.5
            else:
                if was == 0:
                    x.append(run_)
                    run_ = 0.0
                run_ += 1
            was = b
        x = [t * T for t in x if t > 0]
    elif kind == "DCC":
        x = []
        for _ in range(rng.randint(2, 10)):
            packet = [1] * 14 + [0] + [b for _ in range(3) for b in [rng.randrange(2) for _ in range(8)] + [0]][:-1] + [1]
            for b in packet:
                x += [58 * 50] * 2 if b else [100 * 50] * 2
    elif kind == "J1850 VPW":
        x = []
        for _ in range(rng.randint(3, 15)):
            x += [200 * 50]
            for k in range(8 * rng.randint(4, 11)):
                b, dominant = rng.randrange(2), k % 2
                x += [(128 if b != dominant else 64) * 50]
            x += [64 * 50] * (len(x) % 2 == 0) + [rng.randint(300, 9000) * 50]
    elif kind == "8b10b-like":
        T, stream = 10 ** rng.uniform(1.6, 3.5), []
        for _ in range(len(bits) // 8 + 10):
            while True:
                s = [rng.randrange(2) for _ in range(10)]
                rows = "".join(map(str, (stream[-5:] + s))).replace("01", "0 1").replace("10", "1 0").split()
                if sum(s) in (4, 5, 6) and max(len(r) for r in rows) <= 5:
                    break
            stream += s
        x = nrz(stream, T, 1 - stream[0])
    elif kind == "PT2262":
        u, code = rng.uniform(100, 500) * 50, [rng.randrange(3) for _ in range(12)]
        x = []
        for _ in range(rng.randint(3, 20)):
            for c in code:
                x += {0: [1, 3, 1, 3], 1: [3, 1, 3, 1], 2: [1, 3, 3, 1]}[c]
            x += [1, 31]
        x, first = [t * u for t in x], 0
    elif kind == "RZ":
        T = 10 ** rng.uniform(2, 4)
        x, gap = [], 0.5
        for b in bits:
            if b:
                x += [gap * T, 0.5 * T]
                gap = 0.5
            else:
                gap += 1
    elif kind == "Morse":
        dot, x = rng.uniform(1000, 5000) * 50, []
        for _ in range(rng.randint(8, 60)):
            for _ in range(rng.randint(1, 5)):
                x += [rng.choice([1, 3]), 1]
            x[-1] = rng.choice([3, 3, 3, 7])
        x, first = [t * dot * rng.uniform(0.93, 1.07) for t in x], 0
    else:
        T, stream = rng.choice([50, 100, 200, 400]), [1] * 12
        for _ in range(rng.randint(3, 12)):
            frame = [0] + [rng.randrange(2) for _ in range(rng.choice([42, 60, 90]))]
            sent_, run_, last = [], 0, None
            for b in frame:
                if run_ == 5:
                    sent_.append(1 - last)
                    last, run_ = 1 - last, 1
                sent_.append(b)
                run_, last = run_ + 1 if b == last else 1, b
            stream += sent_ + [1] * rng.randint(11, 80)
        x = nrz(stream, T, 1)
        return from_lengths(1, x[1:]), dict(family=None, what=kind, T=T)
    return from_lengths(first, x), dict(family=None, what=kind)


# The names of these functions are part of the seed of a line: a new name gives other lines.
KNOWN = [uart, uart, frames, ir_nec, ir_pattern, ir_pattern, manch, dali_, cec_, can_, usb_, pd, ws, dht_, servo_, pwm_,
         stepper_, onewire_, sent_, ps2_, uart_any]
NOTHING = [bus_line, noise, random_bits, pulse_code, other_codes]


# ---- is an answer right?

def repeats(line):
    """The rate of a line that only repeats: 9 of 10 periods within 2 % of the middle one; None for another"""
    ups = [e for k, e in enumerate(line.edges) if line.first ^ ((k + 1) & 1)]
    gaps = sorted(b - a for a, b in zip(ups, ups[1:]))
    if len(gaps) < 4:
        return None
    P = gaps[len(gaps) // 2]
    return 50e6 / P if sum(abs(g - P) <= 0.02 * P + 1 for g in gaps) >= 0.9 * len(gaps) else None


def format_right(names, truth):
    """Is the format that was sent, or one that is this same line with the other number of stop bits, among those that
    the tool gave? Another number of data bits or another parity is not taken for it."""
    return any(name in names for name in (truth["format"], *truth.get("same", ())))


def shown(a):
    """The rate that the answer prints: for a UART and for CAN the usual rate that it took the measured one for, if
    it took one"""
    return getattr(a.reading, "baud", None) or a.reading.rate


def verdict(line, truth, a):
    """Is the Answer a right for this line? -> right, not named or wrong, and a note. Wrong is another family, a
    printed rate that is off by more than 2 %, or a UART whose formats do not include the line's. A line that is no
    protocol and only repeats may be called a clock, if the rate is right. A clock, a PWM signal and a servo signal are
    taken for each other, and the note says so: the tool calls a PWM signal of 50 % a clock. For a PS/2 data line
    "UART 8O1, or the data line of a PS/2 device" is right, and the note says so."""
    want, got = truth["family"], a.family
    rate = truth.get("rate")
    if got is None:
        return ("right", "refused") if want is None else ("not named", "")
    if got in ("clock", "PWM", "servo") and want not in ("clock", "PWM", "servo"):
        true = repeats(line)
        if true and abs(a.reading.rate / true - 1) < 0.02:
            return ("right" if want is None else "not named"), "it only repeats"
        return "wrong", f"called a {got}"
    if want in ("clock", "PWM", "servo") and got in ("clock", "PWM", "servo"):
        if rate and abs(a.reading.rate / rate - 1) > 0.02:
            return "wrong", f"rate {a.reading.rate:.5g} for {rate:.5g}"
        return "right", "" if want == got else f"{want} called {got}"
    if want is None:
        return "wrong", f"called {got}"
    either = want == "PS/2 data" and got == "UART" and "PS/2" in a.text
    if want != got and not either:
        return "wrong", f"{want} called {got}"
    if rate and a.reading.rate and abs(shown(a) / rate - 1) > 0.02:
        return "wrong", f"rate {shown(a):.5g} for {rate:.5g}"
    if either:
        return "right", "UART or PS/2 data"
    if truth.get("format") and not format_right(a.reading.names, truth):
        return "wrong", f"{truth['format']} called {a.reading.format}"
    return "right", "" if len(getattr(a.reading, "names", ())) < 2 else "more than one format"


def draw(seed, name, k):
    """Line k of the function with this name -> (Line, what it is)"""
    return globals()[name](random.Random(f"{seed} {name} {k}"))


def one(job):
    seed, name, k, frame = (*job, FRAME)[:4]
    line, truth = draw(seed, name, k)
    row = dict(draw=name, k=k, truth={key: x for key, x in truth.items() if isinstance(x, (str, int, float, type(None)))})
    if len(line.edges) < 3:
        return dict(row, verdict="right", note="nothing moves", text="", bits=0, found=[])
    a = identify.search(grab(line, line.edges[-1] + 200000, frame=frame))
    right, note = verdict(line, truth, a)
    return dict(row, verdict=right, note=note, family=a.family, text=a.text, bits=round(a.bits, 1), clkdiv=a.clkdiv,
                found=[(r.family, round(r.bits, 1)) for r in a.found[:3]])


def table(rows):
    """{what the lines were: Counter of right, not named and wrong}"""
    out = {}
    for row in rows:
        truth = row["truth"]
        key = truth["family"] or "to refuse: " + (truth.get("what") or f"{truth['program']} {truth['pin']}").split(",")[0]
        if row["draw"] in [f.__name__ for f in NOTHING] and truth["family"]:
            key = "only repeats: " + truth["family"]
        out.setdefault(key, Counter())[row["verdict"]] += 1
    return out


def main(argv):
    frame = next((int(x[6:]) for x in argv if x.startswith("frame=")), FRAME)
    argv = [x for x in argv if not x.startswith("frame=")]
    if len(argv) not in (3, 4) or argv[2] not in ("known", "nothing"):
        sys.exit(__doc__)
    names = [f.__name__ for f in dict.fromkeys(KNOWN if argv[2] == "known" else NOTHING)]
    jobs, began = [(argv[0], name, k, frame) for name in names for k in range(int(argv[1]))], time.time()
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(one, jobs, chunksize=4))
    if len(argv) == 4:
        with open(argv[3], "w") as out:
            out.writelines(json.dumps(row) + "\n" for row in rows)
    total = Counter()
    for key, counts in sorted(table(rows).items()):
        total += counts
        print(key.ljust(44), *(f"{counts[x]:5}" for x in ("right", "not named", "wrong")))
    print("all".ljust(44), *(f"{total[x]:5}" for x in ("right", "not named", "wrong")), f"  {time.time() - began:.0f} s")


if __name__ == "__main__":
    main(sys.argv[1:])
