# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Waves from definition.md, and what the sheet says the host must get."""
import math, random
from mockingbird import asm, model, isa
PROG = asm.assemble(open('second.s').read())
RX = PROG.pins['RX']

def crc15(bits):                       # CAN polynomial 0x4599
    c = 0
    for b in bits:
        n = b ^ (c >> 14)
        c = (c << 1) & 0x7FFF
        if n: c ^= 0x4599
    return [(c >> i) & 1 for i in range(14, -1, -1)]

def num(v, n): return [(v >> i) & 1 for i in range(n - 1, -1, -1)]

def stuff(bits):
    out, last, run = [], None, 0
    for b in bits:
        out.append(b)
        run = run + 1 if b == last else 1
        last = b
        if run == 5:
            last = 1 - b; run = 1; out.append(last)
    return out

def frame(ident, data=b'', rtr=0, ack=1, dlc=None, res=0):
    """Bus bits, start of frame to the end of End of Frame."""
    b = [0] + num(ident, 11) + [rtr] + num(res, 2) + num(len(data) if dlc is None else dlc, 4)
    for d in data: b += num(d, 8)
    return stuff(b + crc15(b)) + [1, 0 if ack else 1, 1] + [1] * 7

def expect(bits):
    """Bytes for one frame, by the sheet. The mark comes once, so a full byte
    that is the eight recessive bits is the mark itself."""
    out, run, sr = [], 0, []
    for b in bits:
        sr.append(b); run = run + 1 if b else 0
        if run == 8: return out + [0xFF]
        if len(sr) == 8:
            out.append(int(''.join(map(str, sr)), 2)); sr = []
    raise AssertionError('no end of frame')

def unstuff_check(raw):
    """What the host does: raw bytes -> (ident, rtr, data), CRC checked."""
    bits = [x for by in raw for x in num(by, 8)]
    out, last, run, skip = [], None, 0, False
    need = 19
    for b in bits:
        if skip:
            assert b != last, 'stuff error'
            skip = False; last = b; run = 1; continue
        out.append(b)
        run = run + 1 if b == last else 1
        last = b; skip = run == 5
        if len(out) == 19:
            n = 0 if out[12] else min(8, int(''.join(map(str, out[15:19])), 2))
            need = 19 + 8 * n + 15
        if len(out) == need and need > 19: break
    v = lambda x: int(''.join(map(str, x)), 2)
    assert crc15(out[:-15]) == out[-15:], 'CRC'
    d = out[19:-15]
    return v(out[1:12]), out[12], bytes(v(d[i:i + 8]) for i in range(0, len(d), 8))

def edges(bits, bit, t0):
    """[(clock, level)] for bits of `bit` clocks (a float) from time t0."""
    return [(math.ceil(t0 + i * bit), b) for i, b in enumerate(bits)]

def run(events, clocks, clkdiv=1, pop=True, level=1, prog=PROG):
    chip = model.Chip(); chip.load(prog, CLKDIV=clkdiv)
    chip.set_input(RX, level); chip.clock(4); chip.start()
    host = model.Host(chip, pop=pop)
    ev = {}
    for t, l in events: ev[t] = l
    for t in range(clocks):
        if t in ev: chip.set_input(RX, ev[t])
        host.clock(); chip.clock()
    assert not any(o or e for o, e in chip.trace), 'a pad moved'
    return host.rx, chip

def listen(frames, err=0.0, clkdiv=1, gap=3, phase=0.0, **kw):
    """Frames from a sender whose rate is off by err (+ = fast)."""
    bit = 50 * clkdiv / (1 + err)
    bits = []
    for f in frames: bits += f + [1] * gap
    t0 = 500 * clkdiv + phase
    n = int(t0 + len(bits) * bit) + 2000 * clkdiv + 1000
    return run(edges(bits, bit, t0), n, clkdiv, **kw)

LONG = [frame(0x0F0, bytes([p] * 8)) for p in (0xF0, 0x0F, 0x1E, 0x3C, 0x78, 0x87, 0xC3, 0xE1)] + \
       [frame(0x000, bytes(8)), frame(0x3FF, b'\xff' * 8), frame(0x000, b'\xff' * 8), frame(0x41F, bytes(8))]
def rnd(r):
    n = r.randint(0, 8)
    return r.randrange(0x7F0), bytes(r.choice((0, 255, 0xF0, 0x0F, r.randrange(256))) for _ in range(n))
