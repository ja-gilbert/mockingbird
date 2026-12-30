# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""A PS/2 device and the two open-drain wires, from definition.md. Times in us."""
from mockingbird import asm, model
CLK, DAT = 8, 9
US = 50
PROG = asm.assemble(open('second.s').read())
assert len(PROG.words) == 64

class Bench:
    """low/high: device clock phases. answer: request-to-send to the first fall.
    ack: pull Data low for pulse 11. stop_after: falls made before it goes dead.
    rise: how long a wire takes to be read high after everybody let go.
    ack_lead: Data low this long before fall 11 (negative: after it).
    ack_hold: Data let go this long after the 11th rise (negative: before it)."""
    def __init__(s, low=40, high=40, answer=200, ack=True, stop_after=99, rise=0,
                 ack_lead=15, ack_hold=5, present=True, hold_dat=0):
        s.__dict__.update({k: v for k, v in locals().items() if k != 's'})
        s.chip = model.Chip(); s.chip.load(PROG); s.host = model.Host(s.chip, pop=True)
        s.t = 0; s.dclk = s.ddat = 0; s.up = [10**9, 10**9]
        s.ev = []                   # (time, 'c'/'d'/'C'/'D', level): wires, and host's own pulls
        s.wire = [1, 1]; s.pull = [0, 0]; s.sched = []; s.frames = []; s.bits = None
        s.clow = None; s.rts = 0; s.busy = False; s.unstable = 0; s.pushes = []
        s.chip.set_input(CLK, 1); s.chip.set_input(DAT, 1)
        s.n = 0
    def start(s): s.chip.start()
    def at(s, us, f): s.sched.append((s.t + round(us * US), f)); s.sched.sort(key=lambda e: e[0])
    def setc(s, v): s.dclk = v
    def setd(s, v): s.ddat = v
    def step(s):
        s.host.clock(); s.chip.clock(); s.chip.trace.clear(); s.t += 1
        while s.sched and s.sched[0][0] <= s.t: s.sched.pop(0)[1]()
        p, out = s.chip.pins.oe & 3, s.chip.pins.out >> 8 & 3
        assert not p & out, 'a wire driven high'
        for i, d in ((0, s.dclk), (1, s.ddat)):
            h = p >> i & 1
            if h != s.pull[i]: s.pull[i] = h; s.ev.append((s.t / US, 'CD'[i], 1 - h))
            if h or d: s.up[i] = 0
            else: s.up[i] += 1
            w = int(s.up[i] > s.rise * US)
            if w != s.wire[i]:
                s.wire[i] = w; s.chip.set_input(8 + i, w)
                s.ev.append((s.t / US, 'cd'[i], w)); s.device(i, w)
        k = len(s.chip.engines[0].rx) + len(s.host.rx)
        if k != s.n:
            if k > s.n: s.pushes.append(s.t / US)
            s.n = k
    def device(s, i, w):
        if i == 0 and not s.dclk:   # clock moved by the host
            if not w:
                s.clow = s.t
                if s.busy and s.pull[0]: s.sched = []; s.busy = False; s.ddat = 0; s.frames.append('abort')
            elif s.clow is not None and s.pull[1] and s.t - s.clow >= 100 * US and s.present and not s.busy:
                s.busy = True; s.bits = []; s.falls = 0; s.at(s.answer, s.fall)
        if i == 1 and s.busy and s.wire[0] and not s.ddat and s.falls: s.unstable += (s.falls < 11 and s.bits is not None and not s.acking)
    acking = False
    def fall(s):
        s.falls += 1; s.dclk = 1
        s.at(s.low, s.ris)
        if s.falls == 11 and s.ack and s.ack_lead < 0: s.at(-s.ack_lead, lambda: s.setd(1))
    def ris(s):
        s.dclk = 0
        if s.falls == 11:
            def end(): s.acking = False; s.busy = False; s.frames.append(tuple(s.bits))
            if s.ack:
                s.at(s.ack_hold, lambda: s.setd(0))
            s.at(max(s.ack_hold, 0) + .1, end); return
        if s.falls >= s.stop_after:
            s.at(1e9, s.fall); return   # goes dead with the clock let go
        s.at(s.high, s.fall)
        s.at(s.high / 2, lambda: s.bits.append(s.wire[1]))
        if s.falls == 10 and s.ack:
            s.acking = True
            if s.ack_lead >= 0: s.at(max(s.high - s.ack_lead, s.high / 2 + .1), lambda: s.setd(1))
    def run(s, us, until=None):
        end = s.t + round(us * US)
        while s.t < end:
            s.step()
            if until is not None and len(s.host.rx) >= until:
                while s.busy and s.falls == 11: s.step()    # the result comes during pulse 11
                return True
        return until is None
def expect(b):
    d = [b >> i & 1 for i in range(8)]
    return tuple(d + [1 ^ sum(d) & 1, 1])
def frame_ok(s, b):
    return s.frames and s.frames[-1] == expect(b) and not s.unstable
