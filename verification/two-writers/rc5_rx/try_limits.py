# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
import random
from try_lib import *
random.seed(6)
FR = [(1,1,0,5,53), (1,1,1,0,0), (1,1,1,31,63), (1,0,0,21,42), (1,1,0,10,21), (1,0,1,0,63)] + \
     [(1, random.getrandbits(1), random.getrandbits(1), random.getrandbits(5), random.getrandbits(6)) for _ in range(6)]
def ok(speed, st, fast=True, frames=FR):
    return all(run(bursts(bits(*f), 4 + .013 * i, speed, st), 8 + 14 * speed, fast)[0] == want(*f) for i, f in enumerate(frames))
def edge(test, good, step):
    """walk from a good value until the first failure"""
    v = good
    assert test(v)
    while test(round(v + step, 4)): v = round(v + step, 4)
    return v
lo = edge(lambda v: ok(v, 0), 1.0, -.01); hi = edge(lambda v: ok(v, 0), 1.0, .01)
print(f'bit time read, bursts exact: {lo:.2f} T to {hi:.2f} T = {lo*1778:.0f} to {hi*1778:.0f} us')
for sp in (.9, 1.0, 1.1):
    a = edge(lambda v: ok(sp, v), 0.0, -.01); b = edge(lambda v: ok(sp, v), 0.0, .01)
    print(f'bit time {sp:.2f} T: burst change read {a:+.2f} T to {b:+.2f} T = {a*1778:+.0f} to {b*1778:+.0f} us')
# the same limits, one step inside, at the real clock
for sp, st in [(lo + .01, 0), (hi - .01, 0), (1, -.22), (1, .22)]:
    assert ok(sp, st, False, FR[:2]), (sp, st)
print('real clock confirms', lo + .01, hi - .01, 'and burst +-0.22 T')
