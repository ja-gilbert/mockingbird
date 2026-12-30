# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""No device, no acknowledge, timeouts, stuck wires, CLR, recovery."""
from try_common import *
def go(b=0x5A, **k):
    x = Bench(**k); x.start(); x.run(60); x.host.send(b); return x
def recover(x):
    """The same engine then sends a byte to a healthy device."""
    x.present = x.ack = True; x.stop_after = 99; x.answer = 100; x.low = x.high = 40; x.busy = False; x.sched = []
    x.dclk = x.ddat = 0; x.acking = False; x.unstable = 0
    n = len(x.host.rx); x.host.send(0xF4)
    assert x.run(30000, n + 1) and x.host.rx[n] == 0 and frame_ok(x, 0xF4)
def clow(x): return next(e[0] for e in x.ev if e[1:] == ('C', 0))

x = go(present=False); assert x.run(30000, 1) and x.host.rx == [1]
r = [e for e in x.ev if e[1] in 'CD']
print('no device: Clock pulled again after', round(r[3][0] - clow(x), 1), 'us, result after', round(x.pushes[0] - clow(x), 1))
assert r[3][0] - clow(x) >= 15000 and x.wire == [1, 1]; x.run(500); assert x.wire == [1, 1]; recover(x)

x = go(answer=14880); assert x.run(30000, 1) and x.host.rx == [0] and frame_ok(x, 0x5A)
f = [e[0] for e in x.ev if e[1:] == ('c', 0)][1]; print('first fall', round(f - clow(x), 1), 'us after Clock low: sent')
x = go(answer=15300); assert x.run(30000, 1) and x.host.rx == [1]; x.run(3000); recover(x)
print('first fall 15.4 ms after Clock low: error, then a good byte')

x = go(ack=False); assert x.run(30000, 1) and x.host.rx == [1]; assert frame_ok(x, 0x5A); recover(x); print('no acknowledge: 1')
for n in range(1, 11):
    x = go(stop_after=n); assert x.run(30000, 1) and x.host.rx == [1]
    f = [e[0] for e in x.ev if e[1:] == ('c', 0)][1]
    a = [e[0] for e in x.ev if e[1:] == ('C', 0)][1]
    if n in (1, 5, 10): print(f'clock stops after fall {n}: abort {a - f:.1f} us after the first fall, result {x.pushes[0] - f:.1f}')
    assert 1800 < a - f <= 2000 and x.wire == [1, 1]; recover(x)
last = None
for p in range(80, 110):       # frame length around the 2 ms limit
    x = go(low=p, high=p); x.run(30000, 1)
    f = [e[0] for e in x.ev if e[1:] == ('c', 0)][1]
    if x.host.rx == [0]: last = p
    else: assert x.host.rx == [1]
    if 20 * p > 2000: assert x.host.rx == [1]
print('slowest frame acknowledged: 11th fall', 20 * last, 'us after the first')

for name in ('dclk', 'ddat'):   # a wire held low by somebody for good
    x = Bench(present=False); setattr(x, name, 1); x.start(); x.host.send(1)
    assert x.run(30000, 1) and x.host.rx == [1], name
    x.run(300); assert x.pull == [0, 0]; recover(x)
print('Clock or Data stuck low: 1, wires let go, recovers')

# Data let go late, Clock let go: result is still 0 and the next byte waits
x = go(ack_hold=600); x.host.send(0x33); assert x.run(30000, 2) and x.host.rx == [0, 0] and frame_ok(x, 0x33)
print('late release of Data: next byte waits')

for us in (20, 107, 115, 300, 700):   # CLR in the middle: both wires let go
    x = go(); x.run(us); x.sched = []; x.dclk = x.ddat = 0; x.busy = False; x.chip.start(); x.run(2.2); assert x.pull == [0, 0]; recover(x)
x = Bench(); x.chip.pins.out = 0x300; x.start(); x.run(5); assert x.chip.pins.out >> 8 == 0
print('CLR: both let go')
x = go(present=False); x.host.pop = False; x.run(16000); assert x.pull == [0, 0]
print('nobody pops: wires free')
print('errors: ok')
