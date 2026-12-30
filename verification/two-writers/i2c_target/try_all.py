# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
import random
from try_bus import *
MODES = dict(FAST=FAST, FAST400=FAST400, STD=STD, STD100=STD100)
tot = {}
def note(b):
    for k, v in b.measure().items(): tot.setdefault(k, []).extend(v)
def check(name, ok, info=''):
    print('ok  ' if ok else 'FAIL', name, info); assert ok, name

for mn, t in MODES.items():
    for hd in (0, 'late'):
        for rise in (0, 15 if 'F' in mn else 50):
            for ph in range(9):
                # hddat for the controller: at SCL's fall, or as late as set-up allows
                T = dict(t); T['low'] += rise * (hd == 'late'); T['hddat'] = 0
                b = Bench(T, rise, phase=ph)
                if hd == 'late': b.t['hddat'] = T['low'] - T['sudat'] - rise
                assert b.write(0x84, [0x00, 0xFF, 0x85, 0x84, 0xA5]) == [True] * 6
                b.host.send(0x00, 0xFF, 0x81, 0x7E, 0x55)
                assert b.read(5) == [0, 0xFF, 0x81, 0x7E, 0x55]
                # combined: write, Sr, read, Sr, write
                b.host.send(0x3C, 0xC3)
                assert b.write(0x84, [0x10], stop=False) == [True] * 2
                assert b.read(2, stop=False) == [0x3C, 0xC3]
                assert b.write(0x84, [0x99]) == [True] * 2
                exp = [0x84, 0, 0xFF, 0x85, 0x84, 0xA5, 0x85, 0x84, 0x10, 0x85, 0x84, 0x99]
                assert b.drain() == exp, b.host.rx
                assert not b.chip.engines[0].tx
                note(b)
print('ok   write, read, combined at the limits of', list(MODES))

b = Bench(FAST)
for a in range(256):
    if a >> 1 != 0x42:
        assert not any(b.write(a, [0x84, 0x85])), hex(a)
assert not any(x[2] or x[3] for x in b.w)
b.write(0x84, [1]); check('all other addresses: no ACK, no stretch, no byte', b.drain() == [0x84, 1])

b = Bench(FAST); b.write(0x84, []); b.write(0x84, []); b.write(0x86, [], stop=False)
r = b.write(0x84, [7], stop=False); b.write(0x20, [0x84, 0x84], stop=False); b.write(0x84, [8])
check('address only; Sr after another address and back', b.drain() == [0x84, 0x84, 0x84, 7, 0x84, 8] and all(r))

for t in (FAST, STD):                       # START / STOP after k bits of any byte
    for v in (0x00, 0xFF, 0x84, 0x55):
        for k in range(8):
            for how in ('sr', 'stop'):
                for pre in ([], [0x84], [0x84, 0x11], [0x30]):
                    b = Bench(t, phase=k)
                    b.start(); [b.wbyte(x) for x in pre]
                    for j in range(k): b.bit(v >> 7 - j & 1)
                    if how == 'stop': b.stop()
                    assert b.write(0x84, [0x5A]) == [True] * 2, (v, k, how, pre)
                    assert b.drain(3000) == (pre if pre[:1] == [0x84] else []) + [0x84, 0x5A], (v, k, how, pre)
                    note(b)
print('ok   START and STOP inside an address, write or foreign byte')

n = 0
for t in (FAST, STD):                       # START/STOP inside a read byte, where the target lets SDA go
    for v in (0xFF, 0x55, 0xAA, 0x01):
        for k in range(8):
            if not v >> 7 - k & 1: continue
            for how in ('sr', 'stop'):
                for ph in range(7):
                    b = Bench(t, phase=ph); b.host.send(v, 0x42)
                    b.start(); b.wbyte(0x85)
                    for j in range(k): assert b.bit(1) == v >> 7 - j & 1
                    if how == 'stop': b.stop()
                    assert b.write(0x84, [0x5A]) == [True] * 2, (v, k, how, ph)
                    assert b.drain(3000) == [0x85, 0x84, 0x5A]; assert b.read(1) == [0x42]; n += 1
                    note(b)
print('ok   START and STOP inside a read byte,', n, 'cases')

b = Bench(FAST); b.start(); b.msda = 0; b.mscl = 1; b.run(30); b.msda = 1; b.run(65)
check('START then STOP, no clocks', b.write(0x84, [9]) == [True] * 2 and b.drain() == [0x84, 9])
b = Bench(FAST); b.mscl = 0; [b.bit(x) for x in [1, 0, 0, 0, 0, 1, 0, 0, 1] * 4]; b.stop()
check('clocks with 0x84 on them but no START', b.drain() == [] and b.write(0x84, []) == [True])
b = Bench(FAST); b.host.send(0xAA, 0x33); r = b.read(1, stop=False)
[b.bit(int(x)) for x in '100001000' * 3]; b.stop()
check('after NACK nothing moves until START', r == [0xAA] and b.read(1) == [0x33] and b.drain() == [0x85, 0x85])

b = Bench(FAST, pop=False); d = list(range(40)); o = b.clk
def late():
    if len(b.w) == 60000: b.host.pop = True
    o()
b.clk = late
r = b.write(0x84, d)
check('RX FIFO full: SCL held, nothing lost', all(r) and b.drain(20000) == [0x84] + d, f"longest {max(b.measure()['stretch'])}"); 
for w in (1000, 40000):
    b = Bench(FAST); q = [0x12, 0xFE, 0x80]; o = b.clk; c = [0]
    def late():
        c[0] += 1
        if c[0] % w == 0 and q: b.host.send(q.pop(0))
        o()
    b.clk = late
    check(f'TX FIFO empty, host byte every {w}', b.read(3) == [0x12, 0xFE, 0x80] and b.drain() == [0x85]); m = b.measure(); tot['setup'] += m['setup']
b = Bench(FAST); b.host.send(1, 2, 3); b.read(1); b.run(500)
check('bytes not read stay in the TX FIFO', list(b.chip.engines[0].tx) == [2, 3] and b.read(2) == [2, 3])

rnd = random.Random(1)
for it in range(60):
    base = FAST if it % 2 else STD
    b = Bench({k: v + rnd.randrange(0, 60) * (k not in ('hddat', 'sudat')) for k, v in base.items()}, rnd.randrange(16), phase=rnd.randrange(200))
    exp, held = [], False
    for _ in range(12):
        b.t['hddat'] = rnd.randrange(0, 40)
        st = rnd.random() < .5; kind = rnd.randrange(3); dat = [rnd.randrange(256) for _ in range(rnd.randrange(1, 6))]
        if kind == 0: assert all(b.write(0x84, dat, st)); exp += [0x84] + dat
        elif kind == 1: b.host.send(*dat); assert b.read(len(dat), stop=st) == dat; exp.append(0x85)
        else:
            a = rnd.choice([x for x in range(256) if x >> 1 != 0x42]); assert not any(b.write(a, dat, st))
    if b.mscl == 0: b.stop()
    assert b.drain(12000) == exp; note(b)
print('ok   60 random sessions')

def works(low, high):
    for ph in range(8):
        try:
            T = dict(FAST, low=low, high=high); b = Bench(T, phase=ph); b.host.send(0xA5, 0x0F, 0xFF)
            if b.write(0x84, [0x5A, 0xC3]) != [True] * 3 or b.read(3) != [0xA5, 0x0F, 0xFF] or b.drain() != [0x84, 0x5A, 0xC3, 0x85]: return False
            b.measure()
        except AssertionError: return False
    return True
lo = 65
while works(lo - 1, 30): lo -= 1
hi = 30
while works(65, hi - 1): hi -= 1
print('shortest low (high 30):', lo, ' shortest high (low 65):', hi, 'clocks; other times at the Fast limits')
def sta(k, v):
    for ph in range(12):
        for mode in (0, 1):
            b = Bench(dict(FAST, **{k: v}), phase=ph); b.host.send(0xFF)
            b.start(); b.wbyte(0x85 if mode else 0x84)
            if mode: b.bit(1); b.bit(1)
            if k in ('susto', 'buf'): b.stop()
            try:
                if b.write(0x84, [1]) != [True] * 2: return False
            except AssertionError: return False
    return True
for k in ('hdsta', 'susta', 'susto', 'buf'):
    v = FAST[k]
    while v > 1 and sta(k, v - 1): v -= 1
    print(f'shortest {k} {v} clocks, limit {FAST[k]}')
b = Bench(dict(STD, low=50000, high=50000)); b.host.send(0xA6)
check('500 Hz clock', b.write(0x84, [0x6A]) == [True] * 2 and b.read(1) == [0xA6])
print('target times in clocks of 20 ns:', {k: (min(v), max(v)) for k, v in tot.items() if v})
b = Bench(FAST400)
for t, n in ((FAST, 'FAST'), (FAST400, 'FAST400'), (STD100, 'STD100')):
    b = Bench(t); b.write(0x84, [1, 2]); m = b.measure()
    print(n, 'SCL release after fall, writes', sorted(set(m['added'])))
assert min(tot['hold']) >= 15 and max(tot['valid']) <= 45 and min(tot['setup']) >= 63 and max(tot['stretch_after']) < 65
print('ALL PASS')
