# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Right frames at the limits, times on the wires, sweep of device clocks."""
from try_common import *
def one(b=0xA5, **k):
    x = Bench(**k); x.start(); x.run(60); assert x.wire == [1, 1]; x.host.send(b)
    return x, x.run(25000, 1)
def good(b=0xA5, **k):
    x, done = one(b, **k); return done and x.host.rx == [0] and frame_ok(x, b)

for lo, hi in ((30, 30), (30, 50), (50, 30), (50, 50), (40, 40)):
    for rise in (0, 5):
        for lead, hold in ((25, 5), (5, 0), (5, -5)):
            assert good(0xED, low=lo, high=hi, rise=rise, ack_lead=lead, ack_hold=hold), (lo, hi, rise, lead, hold)
print('limits of the clock: ok')
x = Bench(low=30, high=30, answer=20); x.start(); x.host.send(*range(256))
assert x.run(400000, 256) and x.host.rx == [0] * 256 and not x.unstable
assert x.frames == [expect(b) for b in range(256)]
print('all 256 bytes back to back: ok')

m = {}
def lim(n, v): a, b = m.get(n, (1e9, -1e9)); m[n] = (min(a, v), max(b, v))
for i in range(60):
    b = (i * 89 + 7) & 255
    x, d = one(b, low=30 + i % 21, high=50 - i % 21 + .02 * i, answer=30 + 13.37 * i)
    assert d and x.host.rx == [0] and frame_ok(x, b)
    x.run(300); t = x.ev
    C0 = next(e[0] for e in t if e[1:] == ('C', 0)); C1 = next(e[0] for e in t if e[1:] == ('C', 1))
    D0 = next(e[0] for e in t if e[1:] == ('D', 0))
    lim('Clock held low by host', C1 - C0); lim('Clock low to Data low', D0 - C0); lim('Data low to Clock release', C1 - D0)
    falls = [e[0] for e in t if e[1:] == ('c', 0)][1:]; rises = [e[0] for e in t if e[1:] == ('c', 1)][1:]
    assert len(falls) == len(rises) == 11
    for e in t:
        if e[1] == 'D' and e[0] > C1:
            k = max(j for j in range(11) if falls[j] <= e[0]); assert e[0] < rises[k]
            lim('fall to Data change', e[0] - falls[k]); lim('Data change to rise', rises[k] - e[0])
    lim('11th fall to result', x.pushes[0] - falls[10])
for k, (a, b) in m.items(): print(f'{k:28s} {a:8.2f} .. {b:8.2f} us')
assert m['Clock held low by host'][0] >= 100

def all_phases(**k): return all(good(b, answer=100 + j * .9, **k) for j, b in enumerate((0x55, 0xAA, 0x00, 0xFF, 0x01, 0x80, 0xA5, 0xED, 0x3C, 0xF4)))
f = next(p for p in range(5, 40) if all(all_phases(low=q, high=q) for q in (p, p + 1, p + 2)))
s = f
for p in range(60, 130, 2):
    if not all_phases(low=p, high=p): break
    s = p
print(f'equal phases: works from {f} us ({500/f:.1f} kHz) to {s} us ({500/s:.1f} kHz)')
f = next(p for p in range(2, 40) if all_phases(low=p, high=40)); print('shortest low, high 40:', f)
f = next(p for p in range(2, 40) if all_phases(low=40, high=p)); print('shortest high, low 40:', f)
