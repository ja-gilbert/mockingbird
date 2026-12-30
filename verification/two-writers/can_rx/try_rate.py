# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Slowest and fastest sender, frames with runs of five, all phases."""
from canlib import *
r = random.Random(2)
def ok(err, sets, div=1):
    for k, fs in enumerate(sets):
        for ph in ((0, .5) if k else (0, .13, .25, .37, .5, .63, .75, .87)):
            rx, _ = listen(fs, err, div, phase=ph)
            if rx != [b for f in fs for b in expect(f)]: return False
    return True
sets = [LONG] + [[frame(*rnd(r)) for _ in range(8)] for _ in range(6)]
for div in (1, 2, 4):
    for sign in (-1, 1):
        good = 0
        for m in range(5, 121, 1 if div == 1 else 5):
            if not ok(sign * m / 1000, sets if div == 1 else sets[:1], div): break
            good = m
        print(f'CLKDIV {div}: reads up to {sign*good/10:+.1f} % rate error, fails at {sign*m/10:+.1f} %')
        assert good >= 20
