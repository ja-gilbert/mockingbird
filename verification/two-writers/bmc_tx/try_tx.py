# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Waves built from the definition, compared clock by clock with the model."""
import random
from mockingbird import asm, model
P = asm.assemble(open('second.s').read())
NS, PAD = 20, P.pins["TX"]
UI, HALF = 168, 84
stats = {}

def note(k, v):
    a = stats.get(k, (v, v)); stats[k] = (min(a[0], v), max(a[1], v))

def frame(levels):
    """line levels -> pushed bytes"""
    n = (len(levels) + 7) // 8
    k = len(levels) - 8 * (n - 1)
    parts = [levels[:k]] + [levels[i:i+8] for i in range(k, len(levels), 8)]
    rnd = random.getrandbits(8) >> k << k          # junk above bit K must not go out
    b = [sum(v << i for i, v in enumerate(p)) for p in parts]
    b[0] |= rnd & 255
    return [n - 1, k - 1] + b

def bmc(data):
    """data bits -> (levels in second halves); first half of first bit is low"""
    out, last = [], 1                # the half before: idle counts as high
    for d in data:
        first = last ^ 1
        last = first ^ d
        out.append(last)
    return out

def run(frames, prefill=False, mid=None):
    chip = model.Chip(); chip.load(P); chip.start()
    host = model.Host(chip)
    allb = [b for f in frames for b in frame(f)]
    if prefill:
        for b in allb[:16]: assert chip.engines[0].push(b)
        allb = allb[16:]
    host.send(*allb)
    total = sum(len(f) * UI + 3000 for f in frames) + 6000
    for _ in range(total):
        host.clock(); chip.clock()
    return chip.pin_trace(PAD), chip.oe_trace(PAD)

def check(frames, **kw):
    pin, oe = run(frames, **kw)
    starts = [i for i in range(1, len(oe)) if oe[i] and not oe[i-1]]
    ends = [i for i in range(1, len(oe)) if not oe[i] and oe[i-1]]
    assert len(starts) == len(ends) == len(frames), (len(starts), len(ends), len(frames))
    assert oe[0] == 0 and oe[-1] == 0
    prev_trail = None
    for f, s, e in zip(frames, starts, ends):
        want, last = [], 1
        for n, v in enumerate(f):
            want += [last ^ 1] * HALF + [v] * HALF
            last = v
        assert pin[s:s+len(want)] == want
        assert pin[s] == 0
        t = s + len(want)                                 # trailing edge
        assert pin[t] == last ^ 1 and pin[t-1] == last
        tail = pin[t:e]
        if last == 0:                                     # trailing edge goes high
            assert tail[:UI] == [1] * UI and tail[UI] == 0
            low = tail[UI:]; note("high after trailing edge ns", UI * NS)
        else:
            low = tail
        assert set(low) == {0}
        kind = "low hold (edge up)" if last == 0 else "low hold (edge down)"
        assert len(low) * NS >= 1000; note(kind + " ns", len(low) * NS)
        assert (e - t) * NS <= 23000; note("trailing edge to release ns", (e - t) * NS)
        if prev_trail is not None:
            assert (s - prev_trail) * NS >= 25000
            note("gap ns", (s - prev_trail) * NS)
        prev_trail = t
        # independent decode: edges only
        d = pin[s:t+1]; ed = [i for i in range(1, len(d)) if d[i] != d[i-1]]
        bits, p, i = [], 0, 0
        while i < len(ed):
            if ed[i] - p == UI: bits.append(0); p = ed[i]; i += 1
            else:
                assert ed[i] - p == HALF and ed[i+1] - p == UI
                bits.append(1); p = ed[i+1]; i += 2
        assert bmc(bits) == f, "edge decode"
        assert len(bits) == len(f)
        for a, b in zip([0] + ed, ed): note("edge spacing ns", (b - a) * NS)
    return starts

random.seed(1)
assert 3030 <= UI * NS <= 3700 and 270e3 <= 50e6 / UI <= 330e3
# every length 1..40, both final levels, data-coded
for n in range(1, 41):
    for _ in range(4):
        check([bmc([random.getrandbits(1) for _ in range(n)])])
for n in (1, 2, 3):                                       # every short frame
    for v in range(1 << n): check([[v >> i & 1 for i in range(n)]])
# a preamble, 0 first, then random symbols; host at full port speed
for n in (100, 101, 2041, 2047, 2048):
    check([bmc([i & 1 for i in range(64)] + [random.getrandbits(1) for _ in range(n - 64)])])
check([[0] * 80]); check([[1] * 80])
# back to back frames waiting in the FIFO
s = check([bmc([random.getrandbits(1) for _ in range(random.randint(1, 30))]) for _ in range(12)], prefill=True)
check([[1], [0], [1], [0]], prefill=True)
# CLR in the middle of a frame lets go of the pad and the next frame is whole
for stop in (4000, 4084, 4300):
    chip = model.Chip(); chip.load(P); chip.start()
    for b in frame([1, 0] * 30): chip.engines[0].push(b)
    for _ in range(stop): chip.clock()
    assert chip.pins.oe & 1
    chip.start(); chip.clock(13); assert not chip.pins.oe & 1
    n0 = len(chip.trace)
    for b in frame([0, 1, 1]): chip.engines[0].push(b)
    chip.clock(4000)
    oe, pin = chip.oe_trace(PAD)[n0:], chip.pin_trace(PAD)[n0:]
    a = oe.index(1)
    assert pin[a:a+3*UI] == [0]*UI + [1]*UI + [0]*HALF + [1]*HALF
# only a count waiting: nothing is driven
chip = model.Chip(); chip.load(P); chip.start()
chip.engines[0].push(0); chip.engines[0].push(3); chip.clock(20000)
assert not any(chip.oe_trace(PAD))
print("words", len(P.words), "bit ns", UI * NS, "rate", 50e6 / UI)
for k, v in stats.items(): print(k, v)
print("PASS")
