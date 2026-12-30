# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Waves from the definition. Times are in bit times T; fast=True runs the
same program with CLKDIV 8 and T scaled by 8/347, so sweeps are affordable."""
from mockingbird import asm, model
PROG = asm.assemble(open('second.s').read())
T = 88900                       # 1.778 ms at 50 MHz

def bits(s1, s2, tog, addr, cmd):
    return [s1, s2, tog] + [addr >> i & 1 for i in range(4, -1, -1)] + [cmd >> i & 1 for i in range(5, -1, -1)]

def want(s1, s2, tog, addr, cmd):
    v = ~int(''.join(map(str, bits(s1, s2, tog, addr, cmd))), 2)
    return [v >> 6 & 255, 0xC0 | v & 63]

def bursts(bs, t0=0.0, speed=1.0, stretch=0.0):
    """[(on, off)] of the bursts: 1 = space, burst; 0 = burst, space.
    speed: length of the sender's bit in T. stretch: added to each burst's end."""
    out = []
    for i, b in enumerate(bs):
        a = t0 + (i + (.5 if b else 0)) * speed
        if out and abs(out[-1][1] - a) < 1e-9: out[-1][1] = a + .5 * speed
        else: out.append([a, a + .5 * speed])
    return [(a, b + stretch) for a, b in out]

def run(bl, end, fast=True, chip=None, pop=True):
    if chip is None:
        chip = model.Chip(); chip.load(PROG, **({'CLKDIV': 8} if fast else {}))
        chip.set_input(1, 1); chip.start()
    host = model.Host(chip, pop=pop)
    unit = T * 8 / 347 if fast else T
    ev = sorted([(round(a * unit), 0) for a, b in bl] + [(round(b * unit), 1) for a, b in bl])
    k = 0
    for c in range(round(end * unit)):
        while k < len(ev) and ev[k][0] <= c:
            chip.set_input(1, ev[k][1]); k += 1
        host.clock(); chip.clock()
        if len(chip.trace) > 9999: chip.trace.clear()
    chip.rxd = host.rx
    return host.rx, chip
