# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Bench: an I2C controller built from definition.md against second.s. Times in clocks of 20 ns."""
from mockingbird import asm, model
PROG = asm.assemble(open('second.s').read())
FAST = dict(hdsta=30, low=65, high=30, susta=30, sudat=5, hddat=0, susto=30, buf=65)
FAST400 = dict(FAST, low=80, high=45)
STD = dict(hdsta=200, low=235, high=200, susta=235, sudat=13, hddat=0, susto=200, buf=235)
STD100 = dict(STD, low=265, high=235)


class Bench:
    def __init__(s, t, rise=0, pop=True, prog=PROG, phase=0, frame=196, **over):
        s.t = dict(t, **over); s.rise = rise
        s.chip = model.Chip(); s.chip.load(prog)
        s.msda = s.mscl = 1                 # controller: 1 = released
        s.rel = [10**9, 10**9]              # clocks since each wire was released
        s.w = []                            # (sda, scl, tgt sda low, tgt scl low)
        s.host = model.Host(s.chip, pop=pop, frame=frame)
        s.chip.set_input(8, 1); s.chip.set_input(9, 1)
        s.chip.clock(4); s.chip.start()
        s.run(300 + phase)

    def clk(s):
        d = s.chip.pins.driving_low()
        lv = []
        for i, m in enumerate((s.msda, s.mscl)):
            low = not m or d >> i & 1
            s.rel[i] = 0 if low else s.rel[i] + 1
            lv.append(int(not low and s.rel[i] > s.rise))
        s.sda, s.scl = lv
        s.chip.set_input(8, s.sda); s.chip.set_input(9, s.scl)
        s.w.append((s.sda, s.scl, d & 1, d >> 1 & 1))
        s.host.clock(); s.chip.clock()

    def run(s, n):
        for _ in range(n): s.clk()

    def start(s):                           # from idle, or repeated with SCL low
        if not s.mscl:
            s.run(s.t['hddat']); s.msda = 1
            s.run(max(s.t['low'] - s.t['hddat'], 0)); s.rise_scl(); s.run(s.t['susta'])
        s.msda = 0; s.run(s.t['hdsta']); s.mscl = 0

    def rise_scl(s, limit=400000):
        s.mscl = 1; s.clk(); n = 0
        while not s.scl:
            s.clk(); n += 1
            assert n < limit, 'SCL stuck low'

    def bit(s, b):                          # SCL is low (just fell); returns SDA at the end of high
        h = s.t['hddat']
        if h == 'late': h = s.t['low'] - s.t['sudat'] - s.rise
        s.run(h); s.msda = b
        s.run(s.t['low'] - h); s.rise_scl()
        first = s.sda
        s.run(s.t['high'] - 1)
        assert s.sda == first, 'SDA moved while SCL high'
        s.mscl = 0
        return first

    def wbyte(s, v):
        for k in range(7, -1, -1): s.bit(v >> k & 1)
        return s.bit(1) == 0

    def rbyte(s, ack):
        v = 0
        for _ in range(8): v = v << 1 | s.bit(1)
        s.bit(0 if ack else 1)
        return v

    def stop(s):
        s.run(s.t['hddat'] if s.t['hddat'] != 'late' else 0); s.msda = 0
        s.run(s.t['low']); s.rise_scl(); s.run(s.t['susto']); s.msda = 1; s.run(s.t['buf'])

    def write(s, a, data, stop=True):
        s.start(); r = [s.wbyte(a)] + [s.wbyte(d) for d in data]
        if stop: s.stop()
        return r

    def read(s, n, a=0x85, stop=True):
        s.start(); assert s.wbyte(a), 'address NACK'
        r = [s.rbyte(k < n - 1) for k in range(n)]
        if stop: s.stop()
        return r

    def drain(s, n=6000):
        s.run(n); return s.host.rx

    def measure(s):
        """Every SDA/SCL change of the target against the wire SCL. Raises on a
        change with SCL high. -> dict of lists of clocks."""
        m = dict(hold=[], valid=[], stretch_after=[], setup=[], added=[], stretch=[])
        fall = -10**9; chg = None; pull = None; w = s.w; prev_edge = None
        for i in range(1, len(w)):
            if w[i-1][1] and not w[i][1]: fall = i; stretched = False
            if w[i][3] and not w[i-1][3]:
                assert not w[i-1][1], 'SCL pulled while high'
                pull = i; stretched = True; m['stretch_after'].append(i - fall)
            if w[i][2] != w[i-1][2]:
                assert not w[i][1] and not w[i-1][1], 'target moved SDA with SCL high'
                m['hold'].append(i - fall); chg = i
                if not w[i][3]: m['valid'].append(i - fall)
            if w[i-1][3] and not w[i][3]:
                m['stretch'].append(i - pull); m['added'].append(i - fall)
                if chg is not None and chg >= fall: m['setup'].append(i - chg)
        return m
