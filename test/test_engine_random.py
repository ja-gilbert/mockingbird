"""Random engine test: random programs on src/engine.v with the reference model
as the oracle on every clock. The bench plays the program memory, the two
FIFOs, the divider and the pin file, as test_engine.py does, and steps a model
Engine beside the RTL.

Random, from random.Random(seed) and nothing else: the 64 program words (some
are 16 random bits, the others are built so that programs stay alive), the 16
inputs, the clocks that tick, the bytes pushed to TX and popped from RX and
their odds, a queue filled or emptied outright, CLR with a new START, SHIFT,
JMPPIN and a few new words, and SHIFT, JMPPIN and POLY changed without a CLR.
Each program starts from a reset, with a POLY of every width.

Compared after every clock: pc, STALLED, X, Y, ISR, OSR, CRC and the delay
counter (read inside the RTL), the pin levels and directions that the write strobes
give, both queues byte for byte, and rx_drop against the model's RX_OVF. In a
clock that completes no instruction every strobe is zero. An X or a Z on
anything read is a failure that names the signal.

Counted, from the model's side: the cases in MIN, each with a minimum of about
a fifth of what the fixed seeds give. A case that never comes up catches
nothing, so a count under its minimum fails the test.

Not covered: the divider, the FIFOs, the config registers and the pin file are
the bench's, not the RTL's (test_random.py has the whole chip). A write to
output 7 or to a direction below 8 is dropped by the bench's pin file on both
sides, so only its other effects are compared. A reading of the spec that the
model and the RTL share passes.

Run from test/:   make UNIT=engine COCOTB_RESULTS_FILE=results_engine.xml
alone:            make UNIT=engine COCOTB_TEST_MODULES=test_engine_random
other seeds:      add RANDOM_SEEDS=5,6,7 (the counts are logged, not checked)
listing, trace:   add RANDOM_DUMP=/some/file
"""
import math
import os
import random
from collections import Counter, deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

from test_engine import val             # reads a signal, fails on X or Z; test_engine.py also puts the repo root on sys.path
from mockingbird import isa, model

FIXED_SEEDS = (1, 2, 3, 4, 5, 6, 7, 8)
SEEDS = tuple(int(s) for s in os.environ.get("RANDOM_SEEDS", "").split(",") if s) or FIXED_SEEDS
CHECK = not os.environ.get("RANDOM_SEEDS")       # the minimums are for the fixed seeds
PROGRAMS, CLOCKS, RESET = 24, 500, 2    # for each seed: programs, clocks of each, clocks of reset before each
PERIOD_NS = 20
TIMEOUT_MS = math.ceil(3 * len(SEEDS) * PROGRAMS * (CLOCKS + RESET) * PERIOD_NS / 1e6)  # 3 x the passing time
FULL = isa.FIFO_DEPTH
RERUN = "make UNIT=engine COCOTB_TEST_MODULES=test_engine_random RANDOM_SEEDS="
INPUTS = ("rst_n", "tick", "clr", "start_pc", "out_right", "in_right", "jmppin", "poly", "instr", "in_pins",
          "tx_empty", "tx_rdata", "rx_full")
READ = ("pc", "stalled", "x", "y", "isr", "osr", "delay", "crc", "out_we", "out_wdata", "oe_we", "oe_wdata",
        "tx_pop", "rx_push", "rx_wdata", "rx_drop")
POLYS = (0xA001, 0x8408, 0x4CD1, 0x008C, 0x0048, 0x0014)   # CRC-16, CCITT, CAN, 1-Wire, MMC, USB CRC5

# ---- the minimum for every count: about a fifth of what FIXED_SEEDS give (for a family, of its rarest member)
MIN = {}
for _fam, _members, _n in (
        ("op", range(16), 16), ("word", range(64), 58), ("delay", range(16), 30),
        ("jmp_taken", range(8), 29), ("jmp_not", range(1, 8), 18),        # condition 0 is always taken
        ("in", [(n, r) for n in range(1, 9) for r in (0, 1)], 34),        # (count, IN_RIGHT)
        ("out", [(n, r) for n in range(1, 9) for r in (0, 1)], 21),       # (count, OUT_RIGHT)
        ("mov_dst", range(8), 26), ("mov_src", range(8), 30), ("mov_op", range(4), 81),
        ("mov_crc", [(s, o) for s in (6, 7) for o in range(3)], 1),       # (CRCL or CRCH, operation)
        ("wait_bit", (4, 5, 6), 263), ("setp_bit", (4, 5), 70),           # an ignored argument bit was set
        ("push_bit", range(7), 4), ("pull_bit", range(7), 14),            # the same, NOBLOCK on a full or empty queue
        ("crc_bit", range(2, 7), 19), ("crc_load_bit", range(1, 7), 5),   # the same, and the CRC register changed
        ("crc_src", [(s, b) for s in range(4) for b in (0, 1)], 11),      # (source, the bit it gave)
        ("crc_load", [(k, w) for k in ("ones", "zeros") for w in ("narrow", "wide")], 1)):
    MIN.update(((_fam, _k), _n) for _k in _members)
MIN.update({
    ("case", "in_null"): 207, ("case", "jmp_page1"): 471, ("case", "jmp_y_not_x"): 114, ("case", "out7"): 150,
    ("case", "release_delay"): 16, ("case", "tick_delay"): 4871,
    ("clr", "crc"): 54, ("clr", "crc_exec"): 6, ("clr", "delay"): 122, ("clr", "isr"): 64, ("clr", "osr"): 92,
    ("clr", "stalled"): 56, ("clr", "strobe"): 18, ("clr", "tick"): 173, ("clr", "x"): 82, ("clr", "y"): 82,
    ("crc", "delay"): 74, ("crc", "new_poly"): 24, ("crc", "no_xor"): 68, ("crc", "ones_above_width"): 3,
    ("crc", "ones_poly_0"): 1, ("crc", "pin_hi"): 18, ("crc", "xor"): 90, ("crc", "xor_narrow"): 29,
    ("crc_end", "isr_left"): 4, ("crc_end", "isr_right"): 7, ("crc_end", "osr_left"): 5, ("crc_end", "osr_right"): 9,
    ("dir_lo", "out"): 66, ("dir_lo", "setp"): 72,
    ("hi_pin", "jmp"): 30, ("hi_pin", "wait"): 338,
    ("mov_nop", "dst_crc"): 31, ("mov_nop", "op"): 14, ("mov_nop", "src"): 4,
    ("past15", "in"): 118, ("past15", "out"): 70, ("past15", "out_wrap"): 12,
    ("pull", "blk_release"): 12, ("pull", "blk_wait"): 499, ("pull", "bytes"): 383, ("pull", "nb_empty"): 137,
    ("pull", "nb_empty_x"): 38,
    ("push", "after_drop"): 3, ("push", "blk_release"): 5, ("push", "blk_wait"): 30, ("push", "drop_isr"): 12,
    ("push", "nb_full"): 61, ("push", "room"): 601,
    ("rst", "crc"): 9, ("rst", "delay"): 13, ("rst", "isr"): 12, ("rst", "osr"): 14, ("rst", "pc"): 35,
    ("rst", "stalled"): 4, ("rst", "x"): 14, ("rst", "y"): 14,
    ("set", "x"): 185, ("set", "y"): 237,
    ("wait_release", "hi"): 29, ("wait_release", "lo"): 18,
    ("wait_stall", "hi"): 685, ("wait_stall", "lo"): 527,
    ("wrap", "31>32"): 79, ("wrap", "63>0"): 72,
})
MIN_SHARE = 0.25                        # instructions completed for each tick


def gen_word(r, pc, raw):
    """One program word for address pc. With odds raw it is 16 random bits:
    every opcode, reserved code, ignored bit, count and delay. Otherwise it
    is built: short delays, PUSH and PULL mostly NOBLOCK, and a JMP that is not
    a counted loop goes forward most of the time, so that the program gets
    somewhere."""
    if r.random() < raw:
        return r.getrandbits(16)
    k = r.random()
    dly = 0 if k < 0.85 else r.randrange(1, 4) if k < 0.95 else r.randrange(16)
    junk = r.getrandbits(7) if r.random() < 0.3 else 0      # for the bits the spec calls ignored
    op = r.choices(range(10), (12, 4, 15, 12, 14, 11, 12, 8, 10, 12))[0]
    lo = pc & 31
    if op == isa.JMP:
        cond = r.randrange(8)
        if cond in (2, 4):                                  # X--, Y--: a loop a few words back
            target = max(0, lo - r.randrange(1, 6))
        else:
            target = r.randrange(32)
        if cond not in (2, 4) and lo < 31 and r.random() < 0.7:     # mostly forward, or programs spin in a few words
            target = r.randrange(lo + 1, 32)
        arg = cond << 5 | target
    elif op == isa.WAIT:
        arg = r.getrandbits(1) << 7 | junk & 0x70 | r.randrange(16)
    elif op in (isa.IN, isa.OUT):                           # NULL or DIR one time in four
        arg = (r.random() < 0.25) << 7 | r.getrandbits(7)
    elif op in (isa.PUSH, isa.PULL):
        arg = (r.random() < 0.15) << 7 | junk
    elif op == isa.MOV:
        arg = (r.getrandbits(8) if r.random() < 0.4
               else r.randrange(4) << 5 | r.randrange(3) << 3 | r.choice((0, 1, 2, 3, 4, 6, 7)))
    elif op == isa.SET:
        arg = r.getrandbits(1) << 7 | (r.randrange(128) if r.random() < 0.3 else r.randrange(8))
    elif op == isa.CRC:                                     # a load one time in eight, or the register is mostly 0
        arg = 0x80 | junk & 0x7E | (r.random() < 0.7) if r.random() < 0.125 else junk & 0x7C | r.randrange(4)
    else:                                                   # SETP
        arg = (r.random() < 0.25) << 7 | r.getrandbits(1) << 6 | junk & 0x30 | r.randrange(16)
    return isa.encode(op, dly, arg)


class Bench:
    """One seed: PROGRAMS programs of CLOCKS clocks each on the engine and on
    a model Engine. The bench is the divider, so the model's own divider is
    set before each clock (clkdiv 2, cnt 1 for a tick and 0 for none)."""

    def __init__(self, dut, seed, did, dump):
        self.dut, self.seed, self.did, self.dump = dut, seed, did, dump
        self.r = random.Random(seed)
        self.sig = {n: getattr(dut, n) for n in INPUTS + READ}
        self.driven = {}
        self.clock = self.ticks = self.done = 0
        self.last = deque(maxlen=6)     # the last completed instructions, pc:word
        self.new_poly = False           # POLY changed under the running engine and no CRC has used it yet
        self.m = None

    def drive(self, **levels):
        for name, v in levels.items():
            if self.driven.get(name) != v:
                self.driven[name] = v
                self.sig[name].value = v

    async def run(self):
        """-> None, or the one message of the first failure."""
        p = 0
        try:
            for p in range(PROGRAMS):
                await self.reset(p)
                for _ in range(CLOCKS):
                    await self.step()
        except AssertionError as e:
            return (f"seed {self.seed} program {p} clock {self.clock}: {str(e)[:300]}; last instructions "
                    f"(pc:word) {' '.join(self.last)}; rerun: {RERUN}{self.seed}")

    async def reset(self, p):
        """A new program from a reset. The model has no reset: a new Engine is
        one. The bench plays the queues and the pin file, and empties them as
        the chip's reset does. tick and clr are low while rst_n is low, as the
        chip's divider and CTRL register have them: the spec does not say what
        the engine does with a tick during reset."""
        r, old = self.r, self.m
        if old:
            self.did.update({("rst", "x"): old.x > 0, ("rst", "y"): old.y > 0, ("rst", "isr"): old.isr > 0,
                             ("rst", "osr"): old.osr > 0, ("rst", "delay"): old.delay > 0,
                             ("rst", "stalled"): old.stalled, ("rst", "pc"): old.pc > 0,
                             ("rst", "crc"): old.crc > 0})
        self.pins, self.mpins = model.Pins(), model.Pins()
        self.m = m = model.Engine(self.mpins)
        m.run, m.clkdiv = True, 2
        self.raw = r.choice((0.03, 0.08, 0.2))
        m.mem = [gen_word(r, pc, self.raw) for pc in range(isa.DEPTH)]
        m.start, m.jmppin = r.randrange(isa.DEPTH), r.randrange(16)     # START waits for a CLR: pc is 0 after reset
        m.out_right, m.in_right = bool(r.getrandbits(1)), bool(r.getrandbits(1))
        m.poly = self.new_poly_value()
        self.new_poly = False
        self.tx, self.rx = deque(), deque()
        self.stale = None               # the ISR of an engine that kept it over a dropped PUSH
        self.t_tick = self.t_inp = self.t_q = self.t_room = self.div = self.inp = 0
        if self.dump:
            self.dump.write(f"seed {self.seed} program {p} at clock {self.clock}, raw {self.raw}, START {m.start}\n"
                            + "".join(f"  {a:2d}: {w:04x}\n" for a, w in enumerate(m.mem)))
        self.drive(rst_n=0, tick=0, clr=0, start_pc=m.start, out_right=int(m.out_right), in_right=int(m.in_right),
                   jmppin=m.jmppin, poly=m.poly, instr=0, in_pins=0, tx_empty=1, tx_rdata=0, rx_full=0)
        for _ in range(RESET):
            await RisingEdge(self.dut.clk)
        await Timer(1, "ns")
        self.clock += RESET
        self.compare()

    async def step(self):
        r, m, s = self.r, self.m, self.sig
        # ---- the bench's own moves for this clock, in phases of some tens to hundreds of clocks
        if self.t_tick == 0:            # ticks: every clock, every few clocks, irregular
            self.t_tick, self.div = r.randrange(50, 400), 0
            self.every, self.odds = r.choice(((1, 1), (1, 1), (r.randrange(2, 7), 1), (1, r.choice((0.2, 0.5, 0.8)))))
        if self.t_inp == 0:             # inputs: new on every clock, held, one bit now and then
            self.t_inp = r.randrange(20, 300)
            self.inp_mode = r.choice((0, 0, 1, 2, 2))
        if self.t_q == 0:               # queues: new odds, and now and then one filled or emptied outright
            self.t_q = r.randrange(50, 200)
            self.p_push = r.choice((0, 0.02, 0.1, 0.5, 1))
            # RX: odds of a pop, and odds of a pop while it is full. With the second, RX starts full and stays
            # near full: drops, then room again. It seldom fills by itself: the engine pushes too slowly.
            self.p_pop, self.p_room = r.choice(((1, 0), (0.5, 0), (0.1, 0), (0.02, 0), (0, 0), (0, 0.05), (0, 0.2),
                                                (0, 0.5)))
            self.junk = r.getrandbits(8)                    # on tx_rdata while TX is empty: not to be used
            k = r.randrange(8)
            if k == 0:
                while len(self.tx) < FULL:
                    self.tx.append(r.getrandbits(8))
                    m.tx.append(self.tx[-1])
            elif k == 1:
                self.tx.clear()
                m.tx.clear()
            elif k == 2:
                self.rx.clear()
                m.rx.clear()
            if self.p_room or k == 3:
                while len(self.rx) < FULL:
                    self.rx.append(r.getrandbits(8))
                    m.rx.append(self.rx[-1])
        self.t_tick -= 1
        self.t_inp -= 1
        self.t_q -= 1
        if self.every > 1:
            tick = self.div == self.every - 1
            self.div = 0 if tick else self.div + 1
        else:
            tick = self.odds == 1 or r.random() < self.odds
        if self.inp_mode == 0:
            self.inp = r.getrandbits(16)
        elif self.inp_mode == 2 and r.random() < 0.1:
            self.inp ^= 1 << r.randrange(16)
        inp = self.inp
        if r.random() < self.p_push and len(self.tx) < FULL:
            self.tx.append(r.getrandbits(8))
            m.tx.append(self.tx[-1])
        if self.t_room:                 # counts down to 1, the clock of the pop aimed below
            self.t_room -= 1
        if (r.random() < (self.p_room if len(self.rx) >= FULL else self.p_pop) or self.t_room == 1) and self.rx:
            self.rx.popleft()
            m.rx.popleft()
        if r.random() < 1 / 200:        # config changes under a running engine
            m.out_right, m.in_right = bool(r.getrandbits(1)), bool(r.getrandbits(1))
        if r.random() < 1 / 200:
            m.jmppin = r.randrange(16)
        if r.random() < 1 / 400:
            m.start = r.randrange(isa.DEPTH)
        if r.random() < 1 / 150:
            m.poly, self.new_poly = self.new_poly_value(), True
        crc_now = tick and not m.delay and m.mem[m.pc] >> 12 == isa.CRC     # one executes in this clock
        if crc_now and m.mem[m.pc] & 0x81 == 0x81 and m.crc and r.random() < 0.3:
            # aimed: CRC ONES meets a POLY that is narrower than what the register holds, or 0
            m.poly, self.new_poly = r.getrandbits(r.randrange(m.crc.bit_length())), True
        clr = r.random() < (1 / 20 if crc_now and m.crc else 1 / 40 if m.stalled else 1 / 60 if m.delay else 1 / 150)
        if clr:                         # a renewal: most of the time a new START, often new words
            if r.random() < 0.8:
                m.start = r.randrange(isa.DEPTH)
            if r.random() < 0.5:
                m.out_right, m.in_right = bool(r.getrandbits(1)), bool(r.getrandbits(1))
            if r.random() < 0.5:
                m.jmppin = r.randrange(16)
            if r.random() < 0.5:
                for _ in range(r.randrange(1, 9)):
                    a = r.randrange(isa.DEPTH)
                    m.mem[a] = gen_word(r, a, self.raw)
        pc0, word = m.pc, m.mem[self.pc]
        self.drive(rst_n=1, tick=int(tick), clr=int(clr), start_pc=m.start, out_right=int(m.out_right),
                   in_right=int(m.in_right), jmppin=m.jmppin, poly=m.poly, instr=word, in_pins=inp,
                   tx_empty=int(not self.tx), tx_rdata=self.tx[0] if self.tx else self.junk,
                   rx_full=int(len(self.rx) >= FULL))
        # ---- the strobes of this clock work on the bench's pin file and queues
        await Timer(1, "ns")
        out_we, oe_we = val(s["out_we"]), val(s["oe_we"])
        tx_pop, rx_push, rx_drop = val(s["tx_pop"]), val(s["rx_push"]), val(s["rx_drop"])
        for we, to_dir, data in ((out_we, 0, "out_wdata"), (oe_we, 1, "oe_wdata")):
            if we:
                wd = val(s[data])
                for bit in range(16):
                    if we >> bit & 1:
                        self.pins.write(to_dir, bit, wd >> bit & 1)
        if tx_pop:
            assert self.tx, "tx_pop on an empty queue"
            self.tx.popleft()
        if rx_push:
            assert len(self.rx) < FULL, "rx_push into a full queue"
            self.rx.append(val(s["rx_wdata"]))
        await RisingEdge(self.dut.clk)
        await Timer(1, "ns")            # let this edge's register updates land before comparing
        # ---- the model's clock
        before = (m.x, m.y, m.isr, m.osr, m.delay, m.stalled, len(m.tx), len(m.rx), self.mpins.out, m.crc)
        m.rx_ovf = False                # cleared before every clock, so that it shows this clock's drop
        if clr:
            m.clr()
            self.tx.clear()             # CLR empties the FIFOs, and the bench plays them
            self.rx.clear()
            completed = False
        else:
            m.cnt = int(tick)
            m.clock(inp)
            completed = tick and not before[4] and not m.stalled
        if (m.rx_ovf or (m.stalled and word >> 12 == isa.PUSH)) and not self.t_room and r.random() < 0.5:
            self.t_room = r.randrange(2, 14)                # aimed: room soon after a drop or a wait on a full RX
        assert completed or not (out_we or oe_we or tx_pop or rx_push or rx_drop), \
            (f"strobes in a clock that completes no instruction: out_we {out_we:#x} oe_we {oe_we:#x} "
             f"tx_pop {tx_pop} rx_push {rx_push} rx_drop {rx_drop}")
        assert rx_drop == m.rx_ovf, f"rx_drop rtl {rx_drop} model {int(m.rx_ovf)}"
        if self.dump:
            self.dump.write(f"{self.clock} tick {int(tick)} clr {int(clr)} in {inp:04x} pc {pc0} {word:04x} -> "
                            f"pc {m.pc} x {m.x} y {m.y} isr {m.isr} osr {m.osr} crc {m.crc:04x} poly {m.poly:04x} "
                            f"delay {m.delay} "
                            f"stalled {int(m.stalled)} tx {len(m.tx)} rx {len(m.rx)} out {self.mpins.out:04x} "
                            f"oe {self.mpins.oe:02x}\n")
        self.compare()
        self.tally(tick, clr, pc0, word, inp, completed, *before)
        self.clock += 1

    def compare(self):
        m, s = self.m, self.sig
        self.pc = val(s["pc"])
        got = (self.pc, val(s["stalled"]), val(s["x"]), val(s["y"]), val(s["isr"]), val(s["osr"]), val(s["delay"]),
               val(s["crc"]), self.pins.out, self.pins.oe, self.tx, self.rx)
        want = (m.pc, int(m.stalled), m.x, m.y, m.isr, m.osr, m.delay, m.crc, self.mpins.out, self.mpins.oe,
                m.tx, m.rx)
        if got != want:
            names = ("pc", "stalled", "x", "y", "isr", "osr", "delay", "crc", "pin levels", "pin directions",
                     "tx", "rx")
            raise AssertionError(", ".join(f"{n} rtl {list(a) if isinstance(a, deque) else a} model "
                                           f"{list(b) if isinstance(b, deque) else b}"
                                           for n, a, b in zip(names, got, want) if a != b))

    def new_poly_value(self):
        """A POLY: a standard one, 16 random bits, a random one of a random
        width, one bit alone, or 0."""
        r = self.r
        return r.choice((r.choice(POLYS), r.choice(POLYS), r.getrandbits(16), r.getrandbits(16),
                         r.getrandbits(r.randrange(1, 17)), r.getrandbits(r.randrange(1, 17)),
                         r.getrandbits(r.randrange(1, 17)), 1 << r.randrange(16), 0xFFFF, 0))

    def tally(self, tick, clr, pc0, word, inp, completed, x0, y0, isr0, osr0, delay0, stalled0, ntx, nrx, out0,
              crc0):
        """Count what this clock was, from the model's side."""
        did, m = self.did, self.m
        op, dly, arg = isa.decode(word)
        pin = arg & 15
        if clr:
            strobe = tick and not delay0 and (op in (isa.OUT, isa.SETP) or (op == isa.PULL and ntx)
                                              or (op == isa.PUSH and not (arg & 0x80 and nrx >= FULL)))
            did.update({("clr", "stalled"): stalled0, ("clr", "delay"): delay0 > 0, ("clr", "tick"): tick,
                        ("clr", "strobe"): bool(strobe), ("clr", "x"): x0 > 0, ("clr", "y"): y0 > 0,
                        ("clr", "isr"): isr0 > 0, ("clr", "osr"): osr0 > 0, ("clr", "crc"): crc0 > 0,
                        ("clr", "crc_exec"): tick and not delay0 and op == isa.CRC and crc0 > 0})
            self.stale = None
            return
        if not tick:
            return
        self.ticks += 1
        if delay0:
            did["case", "tick_delay"] += 1
            return
        if op == isa.WAIT:              # counted for a WAIT that stalls too
            for b in (4, 5, 6):
                did["wait_bit", b] += arg >> b & 1
            did["hi_pin", "wait"] += pin >= 8 and (inp >> pin ^ inp >> (pin - 8)) & 1
        if not completed:               # only three things stall
            did[("wait_stall", "hi" if pin >= 8 else "lo") if op == isa.WAIT
                else ("push", "blk_wait") if op == isa.PUSH else ("pull", "blk_wait")] += 1
            return
        self.done += 1
        self.last.append(f"{pc0}:{word:04x}")
        did["op", op] += 1
        did["word", pc0] += 1
        did["delay", dly] += 1
        did["case", "release_delay"] += stalled0 and dly > 0
        did["wrap", "31>32"] += (pc0, m.pc) == (31, 32)     # a JMP stays in its page, so this is pc + 1
        did["wrap", "63>0"] += (pc0, m.pc) == (63, 0)
        n, idx = isa.cnt_value(arg & 7), arg >> 3 & 15      # IN and OUT
        if op == isa.JMP:
            cond, jpin = arg >> 5, inp >> m.jmppin & 1
            taken = (True, x0 == 0, x0 != 0, y0 == 0, y0 != 0, x0 != y0, jpin == 1, jpin == 0)[cond]
            did["jmp_taken" if taken else "jmp_not", cond] += 1
            did["case", "jmp_page1"] += taken and pc0 >= 32
            did["case", "jmp_y_not_x"] += cond == 4 and (x0 == 0) != (y0 == 0)
            did["hi_pin", "jmp"] += cond >= 6 and m.jmppin >= 8 and jpin != inp >> (m.jmppin - 8) & 1
        elif op == isa.WAIT:
            did["wait_release", "hi" if pin >= 8 else "lo"] += stalled0
        elif op == isa.IN:
            did["in", (n, int(m.in_right))] += 1
            did["case", "in_null"] += arg >> 7
            did["past15", "in"] += not arg >> 7 and idx + n > 16
            if self.stale is not None:  # the same shift, with the bits the model just took in
                keep = (1 << n) - 1 if not m.in_right else 0xFF & ~(0xFF >> n)
                self.stale = ((self.stale >> n if m.in_right else self.stale << n) & 0xFF & ~keep) | (m.isr & keep)
        elif op == isa.OUT:
            did["out", (n, int(m.out_right))] += 1
            if arg >> 7:
                did["dir_lo", "out"] += idx < 8
            else:
                did["case", "out7"] += idx <= 7 < idx + n
                did["past15", "out"] += idx + n > 16
                did["past15", "out_wrap"] += idx + n > 16 and out0 & ((1 << (idx + n - 16)) - 1) > 0
        elif op == isa.PUSH:
            if nrx >= FULL:             # dropped: a blocking PUSH would have stalled
                did["push", "nb_full"] += 1
                did["push", "drop_isr"] += isr0 > 0
                for b in range(7):
                    did["push_bit", b] += arg >> b & 1
                if self.stale is None and isr0:
                    self.stale = isr0
            else:
                did["push", "room"] += 1
                did["push", "blk_release"] += stalled0
                did["push", "after_drop"] += self.stale is not None and self.stale != isr0
                self.stale = None
        elif op == isa.PULL:
            if ntx:
                did["pull", "bytes"] += 1
                did["pull", "blk_release"] += stalled0
            else:
                did["pull", "nb_empty"] += 1
                did["pull", "nb_empty_x"] += x0 > 0
                for b in range(7):
                    did["pull_bit", b] += arg >> b & 1
        elif op == isa.MOV:
            dst, mop, src = arg >> 5, arg >> 3 & 3, arg & 7
            did["mov_dst", dst] += 1
            did["mov_src", src] += 1
            did["mov_op", mop] += 1
            regs = (x0, y0, isr0, osr0, 0, None, crc0 & 0xFF, crc0 >> 8)
            did["mov_nop", "op"] += mop == 3 and dst <= 3 and src != 5 and regs[src] != regs[dst]
            did["mov_nop", "src"] += src == 5 and dst <= 3 and mop <= 2 and regs[dst] != (255 if mop == 1 else 0)
            if src >= 6 and dst <= 3 and mop <= 2:          # a byte of the CRC register that is not the other one
                did["mov_crc", (src, mop)] += crc0 & 0xFF != crc0 >> 8
            did["mov_nop", "dst_crc"] += dst >= 6 and mop <= 2 and src != 5 and regs[src] != regs[dst]
            if dst == 2 and src != 5 and mop <= 2:
                self.stale = None
        elif op == isa.SET:
            did["set", "y" if arg >> 7 else "x"] += 1
        elif op == isa.CRC:
            top = m.poly.bit_length()                       # the width that POLY gives the register
            did["crc", "delay"] += dly > 0
            did["crc", "new_poly"] += self.new_poly and (m.crc != (crc0 >> 1) or arg >> 7) and m.poly > 0
            self.new_poly = False
            if arg >> 7:
                did["crc_load", ("ones" if arg & 1 else "zeros", "narrow" if top < 16 else "wide")] += m.crc != crc0
                did["crc", "ones_poly_0"] += arg & 1 and top == 0 and crc0 > 0
                did["crc", "ones_above_width"] += arg & 1 and crc0 >> top > 0
                for b in range(1, 7):
                    did["crc_load_bit", b] += arg >> b & 1 and m.crc != crc0
            else:
                src = arg & 3
                ends = ((osr0 & 1, osr0 >> 7), (isr0 >> 7, isr0 & 1))
                taken = (ends[0][not m.out_right], ends[1][not m.in_right], inp >> m.jmppin & 1, crc0 & 1)[src]
                xor = (crc0 ^ taken) & 1
                did["crc_src", (src, taken)] += m.poly > 0 and (xor or crc0 > 1)        # the register moved
                if src < 2:             # the other end of the register holds the other bit, and that would show
                    right = m.out_right if src == 0 else m.in_right
                    did["crc_end", ("osr", "isr")[src] + ("_right" if right else "_left")] += \
                        ends[src][0] != ends[src][1] and m.poly > 0
                did["crc", "pin_hi"] += src == 2 and m.jmppin >= 8 and taken != inp >> (m.jmppin - 8) & 1 and m.poly > 0
                did["crc", "xor"] += xor and m.poly > 0
                did["crc", "no_xor"] += not xor and crc0 > 1
                did["crc", "xor_narrow"] += xor and 0 < top < 16 and crc0 > 0
                for b in range(2, 7):
                    did["crc_bit", b] += arg >> b & 1 and m.crc != crc0
        elif op == isa.SETP:
            did["dir_lo", "setp"] += arg >> 7 and pin < 8
            did["case", "out7"] += not arg >> 7 and pin == 7
            for b in (4, 5):
                did["setp_bit", b] += arg >> b & 1


@cocotb.test(timeout_time=TIMEOUT_MS, timeout_unit="ms")
async def random_programs(dut):
    """PROGRAMS random programs for each seed, compared with the model on
    every clock. With the fixed seeds every count has to reach its minimum."""
    cocotb.start_soon(Clock(dut.clk, PERIOD_NS, "ns").start())
    did = Counter()
    path = os.environ.get("RANDOM_DUMP")
    dump = open(path, "w") if path else None
    clocks = ticks = done = 0
    fail = None
    for seed in SEEDS:
        b = Bench(dut, seed, did, dump)
        fail = await b.run()
        clocks, ticks, done = clocks + b.clock, ticks + b.ticks, done + b.done
        if fail:
            break
    if dump:
        dump.close()
    if fail:
        raise AssertionError(fail)      # raised, not asserted: the message is logged once
    share = done / ticks
    low = [f"{k[0]} {k[1]}: {did[k]} < {n}" for k, n in MIN.items() if did[k] < n]
    if share < MIN_SHARE:
        low.append(f"instructions for each tick: {share:.2f} < {MIN_SHARE}")
    summary = (f"random engine test: seeds {','.join(map(str, SEEDS))}, {len(SEEDS) * PROGRAMS} programs, "
               f"{clocks} clocks, {ticks} ticks, {done} instructions ({share:.2f} for each tick), "
               f"{len(low)} of {len(MIN) + 1} counts under their minimum")
    if CHECK:
        if low:
            raise AssertionError(f"{summary}: {'; '.join(low[:8])}"[:600])
        dut._log.info(summary)
    else:                               # other seeds: the counts are logged, not checked
        fams = {}
        for (fam, k), n in sorted(did.items(), key=str):
            fams.setdefault(fam, []).append(f"{k}={n}")
        dut._log.info(summary + " (not checked). Counts: " + "; ".join(f"{f} {' '.join(v)}" for f, v in fams.items()))
