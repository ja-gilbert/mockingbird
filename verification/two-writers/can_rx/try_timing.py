# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Where the program samples, tick by tick, against the definition's rules."""
from canlib import *
smp = PROG.labels['smp']
def samples(events, clocks):
    """Clocks, on the pin's own time scale, at which the sample was taken."""
    chip = model.Chip(); chip.load(PROG); chip.set_input(RX, 1); chip.clock(4); chip.start()
    e = chip.engines[0]; ev = dict(events); out = []; idle = PROG.labels['idle']
    for t in range(clocks):
        if t in ev: chip.set_input(RX, ev[t])
        go = e.delay == 0 and (e.pc == smp or e.pc == idle + 2)
        chip.clock()
        if go: out.append(t - 2)
    return out
T = 500
# nominal sender, alternating and long runs: every sample at 30 or 31 of 50
for f in LONG:
    s = samples(edges(f, 50, T), T + 50 * len(f) - 100)
    off = [(x - T) - 50 * i for i, x in enumerate(s)]
    assert set(off) <= {30, 31}, off
    assert len(s) >= len(f) - 3
print('nominal: samples at tick 30..31 of 50')
# one edge displaced: SOF 0, 1 recessive bit, then the edge at phase error e
got = {}
for e in range(-19, 31):     # an edge at -20 or before is before the sample
    ev = [(T, 0), (T + 50, 1), (T + 100 + e, 0)]
    s = samples(ev, T + 400)
    first = next(x for x in s if x >= T + 100 + e)   # first dominant sample
    after = [x for x in s if x > first + 25][0]      # dominant follows dominant
    got[e] = after - 50 - (T + 100)                  # sample point after the correction
print('phase error -> shift of the sample point:', {e: v - 30 for e, v in got.items()})
for e, v in got.items():
    want = max(-20, min(20, e))
    assert abs(v - 30 - want) <= 2, (e, v)
print('resynchronization follows the error, within 2 ticks, and stops at the jump width of 20')
# rule 2: recessive glitch between two dominant samples does not synchronize
a = samples([(T, 0)], T + 400); b = samples([(T, 0), (T + 40, 1), (T + 60, 0)], T + 400)
assert a == b
print('an edge after a dominant sample is not used')
