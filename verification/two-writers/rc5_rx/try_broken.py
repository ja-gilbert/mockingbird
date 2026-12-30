# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
import random
from try_lib import *
random.seed(7)
F = (1,1,0,5,53); G = (1,0,1,18,44)
good = lambda t: bursts(bits(*G), t)
# a frame cut after n bits (its end silent) gives nothing; the next is read
for f in (F, (1,1,1,31,63), (1,1,0,0,0)):
    for n in range(1, 14):
        rx, _ = run(bursts(bits(*f)[:n], 4) + good(4 + n + 5), 32 + n)
        assert rx == want(*G), (f, n, rx)
print('cut frames ok')
# cut with the burst stuck on for 20 T
rx, _ = run([(4, 24)] + good(28), 46); assert rx == want(*G); print('long burst ok')
# engine started in the middle of a frame
for off in range(1, 27):
    bl = [(a, b) for a, b in bursts(bits(*F), -off / 2) if b > 0]
    rx, _ = run([(max(a, 0), b) for a, b in bl] + good(20), 38); assert rx == want(*G), (off, rx)
print('start inside a frame ok')
# spikes up to 0.18 T at rest, even just before a frame
for gap in (.3, 1, 3):
    rx, _ = run([(4, 4.02), (6, 6.18), (9 - gap, 9 - gap + .15)] + good(9), 26); assert rx == want(*G), gap
print('spikes ok')
# how much silence the next frame needs, counted from the end of the last bit
for last in (0, 1):
    f = (1,1,0,5,52 | last); g = 0.
    while run(bursts(bits(*f), 4) + good(18 + g), 36 + g)[0] != want(*f) + want(*G): g = round(g + .05, 2)
    print(f'last bit {last}: next frame read from a gap of {g:.2f} T')
# NEC: 9 ms burst, 4.5 ms space, 32 bits; and random noise. Next frame must be read.
u = .5625 / 1.778; extra = 0
for _ in range(20):
    t = 4.; bl = [(t, t + 16 * u)]; t += 24 * u
    for _ in range(33): bl.append((t, t + u)); t += u * random.choice((2, 4))
    rx, _ = run(bl + good(t + 5), t + 24); assert rx[-2:] == want(*G); extra += len(rx) // 2 - 1
print('NEC frames 20, false RC-5 frames', extra)
extra = 0
for _ in range(100):
    t, bl = 4., []
    while t < 24: d = random.uniform(.02, 1.2); bl.append((t, t + d)); t += d + random.uniform(.02, 1.2)
    rx, _ = run(bl + good(t + 5), t + 24); assert rx[-2:] == want(*G); extra += len(rx) // 2 - 1
print('random noise 100 x 20 T, false frames', extra)
