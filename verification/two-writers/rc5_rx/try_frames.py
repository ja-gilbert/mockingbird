# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
import random
from try_lib import *
random.seed(5)
# the sheet's example and the four edge cases of data, at the real clock
for f in [(1,1,0,5,53), (1,1,1,0,0), (1,0,1,31,63)]:
    rx, _ = run(bursts(bits(*f), 4), 22, fast=False)
    assert rx == want(*f), (f, rx)
    print('real clock', f, [hex(b) for b in rx])
assert want(1,1,0,5,53) == [0x3A, 0xCA]
# every address and every command, scaled clock
for i in range(64):
    f = (1, i >> 4 & 1, i & 1, i & 31, i * 37 & 63)
    rx, _ = run(bursts(bits(*f), 4), 20); assert rx == want(*f), (f, rx)
print('64 scaled frames ok')
# held key: repeats every 64 T, then a new press with the toggle changed
bl, exp = [], []
for i in range(5):
    f = (1, 1, i // 3, 5, 53); bl += bursts(bits(*f), 4 + 64 * i); exp += want(*f)
assert run(bl, 4 + 64 * 5)[0] == exp; print('repeats ok')
# FIFO full: 9 frames unread, 16 bytes kept, overflow set
bl = [b for i in range(9) for b in bursts(bits(1,1,0,i,i), 4 + 64 * i)]
_, ch = run(bl, 4 + 64 * 9, pop=False)
assert list(ch.engines[0].rx) == sum((want(1,1,0,i,i) for i in range(8)), []) and ch.engines[0].rx_ovf
print('overflow ok')
