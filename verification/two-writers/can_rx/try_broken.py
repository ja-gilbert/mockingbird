# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Start in mid frame, false start of frame, long dominant, full FIFO."""
from canlib import *
r = random.Random(3)
# started at every kind of place inside a frame: only the next frame comes
for k in range(400):
    f, g = frame(*rnd(r)), frame(*rnd(r))
    cut = r.uniform(0.02, len(f) - 1) * 50       # clocks of f already gone
    err = r.uniform(-.03, .03); bit = 50 / (1 + err)
    ev = edges(f + [1] * (3 + r.randint(0, 9)) + g, bit, -cut)
    now = [l for t, l in ev if t <= 0][-1]
    rx, _ = run([x for x in ev if x[0] > 0], int(-cut + (len(f) + len(g) + 60) * 52), level=now)
    late = cut > (len(f) - 8) * bit              # less than eight recessive bits were left
    assert rx == expect(g) or (late and rx == []), (k, cut / bit, len(f), rx)
print('start in mid frame: nothing of it')
# cleared while it runs, in mid frame
for k in range(60):
    f, g = frame(*rnd(r)), frame(*rnd(r))
    ev = dict(edges(f + [1] * 3 + g, 50, 500)); at = 500 + r.randrange(60, (len(f) - 8) * 50)
    chip = model.Chip(); chip.load(PROG); chip.set_input(RX, 1); chip.start()
    host = model.Host(chip, pop=True); seen = None
    for t in range(500 + 50 * (len(f) + len(g) + 40)):
        if t in ev: chip.set_input(RX, ev[t])
        if t == at: chip.start(); n = len(host.rx)
        host.clock(); chip.clock()
    rest = [b for b in host.rx[n:] if b is not None]   # None: the CLR hit between a POP's latch and its pop
    assert rest == expect(g), (at, n, host.rx, expect(g))
print('cleared in mid frame: nothing of it')
# a dominant spike shorter than the sample time in bus idle is no frame
f = LONG[0]
for w in range(1, 29):
    rx, _ = run([(500, 0), (500 + w, 1)] + edges(f, 50, 700), 700 + 50 * len(f) + 2000)
    assert rx == expect(f), w
print('spikes of 1..28 clocks in bus idle: no byte, next frame whole')
# error flag in the middle of a frame: 6..12 dominant, 8 recessive delimiter
for n in range(6, 13):
    h = LONG[2][:43]; bits = h + [0] * n + [1] * 8
    rx, _ = listen([bits, f]); assert rx == expect(bits) + expect(f), n
print('error flag and delimiter: bits as they are, one mark, next frame whole')
# bus stuck dominant, then free
bits = [0] * 100 + [1] * 8
rx, _ = listen([bits, f]); assert rx == expect(bits) + expect(f)
# host that does not pop: 16 bytes kept, the rest dropped, RX_OVF, in step after
rx, chip = listen([f, LONG[1]], pop=False)
e = chip.engines[0]
assert e.rx_ovf and list(e.rx) == (expect(f) + expect(LONG[1]))[:16]
print('full FIFO: first 16 bytes kept, rest dropped, RX_OVF set')
