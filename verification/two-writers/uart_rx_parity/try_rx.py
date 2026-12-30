# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Waves from definition.md run on the model. Times in clocks (20 ns), may be fractional."""
import random, sys
from mockingbird import asm, isa, model
PROG = asm.assemble(open('second.s').read())
B = 50e6 / 115200
RX = PROG.pins['RX']

def frame(b, par=None, stop=1):
    d = [b >> i & 1 for i in range(8)]
    p = sum(d) & 1
    return [0] + d + [p if par is None else par, stop]
def good(bs): return [x for b in bs for x in frame(b)]
def badp(b): return frame(b, par=1 - bin(b).count('1') % 2)

def run(segs, phase=0, T=B, pop=True, tail=30, clocks=False, lead=3):
    """segs: list of bit levels or (level, duration in bits)."""
    chip = model.Chip(); chip.load(PROG)
    chip.set_input(RX, 1); chip.clock(10); chip.start()
    host = model.Host(chip, pop=pop)
    t = lead * T + phase; edges = [(0, 1)]
    for s in segs:
        lv, n = s if isinstance(s, tuple) else (s, 1)
        edges.append((t, lv)); t += n * T
    edges.append((t, 1)); end = int(t + tail * B)
    k = 0
    for c in range(end):
        while k < len(edges) and edges[k][0] <= c:
            chip.set_input(RX, edges[k][1]); k += 1
        host.clock(); chip.clock()
    assert not any(o or e for o, e in chip.trace), "drives a pad"
    return host.rx if pop else (list(chip.engines[0].rx), chip.engines[0].rx_ovf)

def eq(name, got, want):
    assert got == want, f"{name}: got {got} want {want}"

PH = range(0, 31, 5)
def tests():
    R = random.Random(1)
    allb = list(range(256)); R.shuffle(allb)
    eq("all bytes back to back", run(good(allb)), allb); print("ok all 256 bytes back to back")
    for ph in range(31): eq("phase", run(good([0x55, 0, 255, 1, 128]), ph), [0x55, 0, 255, 1, 128])
    print("ok every phase of the divider")
    for b in range(256):
        eq("bad parity", run(good([0xA5]) + badp(b) + good([b, 0x3C]), b % 31), [0xA5, b, 0x3C])
    print("ok wrong parity dropped, back to back neighbours kept, 256 bytes")
    for b in range(256):                         # each single bit flip in data or parity
        f = frame(b); i = 1 + b % 9; f[i] ^= 1
        eq("flip", run(f + good([b])), [b])
    print("ok one flipped bit dropped")
    for b in range(256):
        for par in (None, 0, 1):
            eq("stop 0, then high", run(frame(b, par, 0) + [1] + good([0x96, b]), b % 31), [0x96, b])
    print("ok stop 0 dropped, next frame read after one bit of high line")
    for w in (0.02, .1, .2, .3, .4, .42):
        for ph in PH: eq("glitch", run([(0, w), (1, 1.0)] + good([0x81]), ph), [0x81])
    print("ok low pulse up to 0.42 bit: no start")
    # the shortest start pulse accepted / longest refused: low pulse, then 0x7E's bits
    lo = [w for w in range(300, 520, 2) if all(run([(0, w / 1000)] + [1] * 8 + [0, 1], ph) == [255] for ph in range(0, 31, 2))]
    hi = [w for w in range(300, 520, 2) if all(run([(0, w / 1000)] + [1] * 8 + [0, 1], ph) == [] for ph in range(0, 31, 2))]
    print("   start pulse: refused up to", max(hi) / 1000, "accepted from", min(lo) / 1000, "bit")
    for n in (11, 11.4, 12, 15.3, 22, 40.7, 100):
        for ph in PH: eq("break", run([(0, n), (1, 1)] + good([0x42, 0x99]), ph), [0x42, 0x99])
    for b in (0x00, 0xFF, 0x5A): eq("break after byte", run(good([b]) + [(0, 25), 1] + good([b])), [b, b])
    print("ok break of 11 to 100 bits: no byte, next frame read")
    for ph in range(31):                         # a high spike of under one tick does not end a break
        eq("spike", run([(0, 20), (1, 25 / 434), (0, 20), (1, 1)] + good([0x42]), ph), [0x42])
    print("ok spike of 25 clocks in a break")
    # resynchronise: the next start bit falls at or before the stop bit's centre (short stop)
    res = []
    for early in range(0, 100, 5):
        ok = all(run(good([0x31])[:-1] + [(1, early / 100)] + good([0xC5]) + [(1, 12)] + good([0x77]), ph)[-2:] == [0xC5, 0x77] for ph in PH)
        res.append((early / 100, ok))
    print("   frame after a short stop bit of s bits read:", [s for s, ok in res if ok])
    # FIFO full
    rx, ovf = run(good(range(16)), pop=False); eq("16", (rx, ovf), (list(range(16)), False))
    rx, ovf = run(good(range(20)), pop=False); eq("20", (rx, ovf), (list(range(16)), True))
    print("ok FIFO full: 16 kept, rest dropped, RX_OVF")
    # line low when the engine starts
    eq("low at start", run([(0, 5), (1, 2)] + good([0x42]), lead=0), [0x42])
    print("ok low line at the start")

def speed():
    R = random.Random(7)
    seqs = [[0x55] * 60, [0] * 60, [255] * 60, [0x80] * 60, [0x01] * 60, [0x7F] * 60, [0xAA] * 60] + [[R.randrange(256) for _ in range(60)] for _ in range(4)]
    def ok(T): return all(run(good(s), ph, T) == s for s in seqs for ph in (0, 6.3, 15.5, 22.1, 30))
    for name, sign in (("slowest", 1), ("fastest", -1)):
        n = 20
        while ok(B * (1 + sign * n / 1000)): n += 1
        n -= 1; T = B * (1 + sign * n / 1000)
        print(f"{name} sender read: bit {T:.2f} clocks ({sign*n/10:+.1f}% bit time), {50e6/T:.0f} baud ({5e9/T/115200-100:+.2f}%)")
        for m in range(n + 2, n + 8, 2): assert not ok(B * (1 + sign * m / 1000)) or print("   gap", m)
if __name__ == '__main__':
    print("words", len(PROG.words)); tests(); speed(); print("ALL PASS")
