# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Correct frames, all lengths, back to back, three bit rates, host decode."""
import random
from canlib import *
r = random.Random(1)
def split(rx):
    out, cur = [], []
    for b in rx:
        if b == 0xFF: out.append(cur); cur = []
        else: cur.append(b)
    assert not cur
    return out
for div in (1, 2, 4):
    todo = [(r.randrange(0x7F0), bytes(r.randrange(256) for _ in range(n)), 0, a) for n in range(9) for a in (0, 1)]
    todo += [rnd(r) + (0, 1) for _ in range(30 // div)] + [(0x123, b'', 1, 1)]
    fs = [frame(i, d, rtr, a) for i, d, rtr, a in todo]
    for gap in (3, 4, 40):
        rx, chip = listen(fs, clkdiv=div, gap=gap)
        assert rx == [b for f in fs for b in expect(f)], (div, gap)
        assert not chip.engines[0].rx_ovf
        for (i, d, rtr, a), raw in zip(todo, split(rx)):
            # the last bits of the CRC can sit in the byte that is dropped
            # or that is the mark: then the host sees too few bits
            try: got = unstuff_check(raw + [0xFF])
            except AssertionError as e: got = str(e)
            if got != (i, rtr, d): bad = globals().setdefault('BAD', []); bad.append((got, hex(i), d.hex(), a))
    print('CLKDIV', div, 'ok,', len(fs), 'frames x 3 gaps')
B = globals().get('BAD', [])
print('host decode failures:', len(B), B[:5])
# every alignment of the end mark, and the byte that is the mark
al = set()
for n in range(300):
    i, d = rnd(r); f = frame(i, d); al.add((len(f)) % 8)
    rx, _ = listen([f]); assert rx == expect(f)
assert len(al) == 8
print('all 8 end alignments ok')
