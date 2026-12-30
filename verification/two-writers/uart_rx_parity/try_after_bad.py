# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""After a stop bit of 0: at what sender speeds is the next frame read, and what happens with no high in between."""
from try_rx import *
def ok(T): return all(run(frame(b, p, 0) + [1] + good([0x96, b]), ph, T) == [0x96, b]
                      for b in (0, 1, 0x5A, 0x80, 255) for p in (0, 1) for ph in range(0, 31, 3))
print("stop 0, one high bit, next frame: read at bit-time offsets %",
      [n / 10 for n in range(-40, 45, 5) if ok(B * (1 + n / 1000))])
# short stop: the frame itself is dropped, the frame that starts early is read
for s in (0.25, 0.3, 0.4):
    for v in (0x31, 0x5A): 
        for ph in range(0, 31, 3):
            eq("resync", run(good([v])[:-1] + [(1, s)] + good([0xC5]) + [(1, 12)] + good([0x77]), ph), [0xC5, 0x77])
print("ok resynchronise on a start bit that comes 0.25 to 0.4 bit after the parity bit")
n = extra = lost = 0
for b in range(0, 256, 5):
    for nx in (0x00, 0x42, 0x96, 0xFF):
        g = run(frame(b, None, 0) + good([nx]) + [(1, 12)] + good([0x77]), b % 31); n += 1
        assert g[-1] == 0x77
        lost += g[:-1] != [nx]; extra += any(x != nx for x in g[:-1])
print(f"stop 0 and the next frame with no high bit: {n} cases, next frame not read {lost}, wrong byte pushed {extra}; the frame after 12 high bits always read")
