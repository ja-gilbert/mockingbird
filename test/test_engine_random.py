"""Random engine test: random programs on src/engine.v with the reference model
as the oracle on every clock. The bench plays the program memory, the two
FIFOs, the divider and the pin file, as test_engine.py does, and steps a model
Engine beside the RTL. The memory is played as the macro is: it reads at the
engine's fetch address at every clock edge and the engine gets that word in
the clock after; in the first clock of every reset it gets sixteen x.

Random, from random.Random(seed) and nothing else: the 256 program words
(some are 16 random bits, the others are built so that programs stay alive),
the 16 inputs, the clocks that tick, the bytes pushed to TX and popped from RX
and their odds, a queue filled or emptied outright, CLR with a new START,
LAST, SHIFT, JMPPIN and a few new words, and LAST, SHIFT, JMPPIN and POLY
changed without a CLR. Each program starts from a reset, with a POLY of every
width up to 32. The line unit of docs/isa-v1.md, "Line unit", is played by
the bench as random flags: a byte that waits, a packet that has ended and a
holding byte that is taken come and go by odds that change every hundred
clocks or so, and one program in five has no unit, as engines 1 to 3 have
none. In a clock without a tick the word under a CRCB that is under way is
now and then written anew.

Compared after every clock: pc, STALLED, X, Y, ISR, OSR, CRC and the delay
counter (read inside the RTL), the pin levels and directions that the write strobes
give, both queues byte for byte, rx_drop against the model's RX_OVF, and
the fetch address of the clock against pc after it; ln_take, ln_clear,
ln_send and, with ln_send, ln_wdata against what the model's engine did to
the unit. In a clock that completes no instruction every strobe is zero. An X or a Z on
anything read is a failure that names the signal.

Counted, from the model's side: the cases in MIN, each with a minimum of about
a fifth of what the fixed seeds give. The family "limit" is the WAIT with a
limit of docs/isa-v1.md: a tick on which X counted (count, and borrow when
its low four bits were 0), the limit running out after a stall (out), at
once with X = 0 (out_at_once), at the last word and with a delay; the input
coming at the first look, after a stall, and in the look at X = 0; and X
holding in a WAIT without LIMIT (none_x) and in a PUSH or PULL that stalls
with bit 6 set (other_stall). The families "recv", "send", "crcb" and
"crcb_changed" are the three instructions of the line unit. A case that
never comes up catches nothing, so a count under its minimum fails the test.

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
from cocotb.types import LogicArray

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
INPUTS = ("rst_n", "tick", "clr", "start_pc", "last", "out_right", "in_right", "jmppin", "poly", "instr", "in_pins",
          "tx_empty", "tx_rdata", "rx_full", "ln_byte", "ln_waits", "ln_ended", "ln_held")
READ = ("fetch", "pc", "stalled", "x", "y", "isr", "osr", "delay", "crc", "out_we", "out_wdata", "oe_we", "oe_wdata",
        "tx_pop", "rx_push", "rx_wdata", "rx_drop", "ln_take", "ln_clear", "ln_send", "ln_wdata")
POLYS = (0xA001, 0x8408, 0x4CD1, 0x008C, 0x0048, 0x0014,   # CRC-16, CCITT, CAN, 1-Wire, MMC, USB CRC5
         0xEDB88320, 0x82F63B78, 0x1B42D, 0x132281, 0xDF3261)   # Ethernet, CRC-32C, CAN FD 17 and 21, LTE 24
WIDTHS = ("1-8", "9-16", "17-24", "25-32")


def width_class(poly):
    return WIDTHS[(poly.bit_length() - 1) // 8]

# ---- the minimum for every count: about a fifth of what FIXED_SEEDS give (for a family, of its rarest member)
MIN = {}
for _fam, _members, _n in (
        ("op", range(16), 27), ("word", range(256), 9), ("delay", range(16), 29),
        ("jmp_taken", range(8), 23), ("jmp_not", range(1, 8), 12),        # condition 0 is always taken
        ("jmpf_taken", range(8), 15), ("jmpf_not", range(1, 8), 6),      # the same for the far jump
        ("jmpf_bits", range(1, 8), 30),                                   # bits 11:9, a delay if read as one
        ("jmp_page", range(8), 31), ("jmpf_to_page", range(8), 9),       # a taken JMP in, a taken JMPF into the page
        ("page_end", range(8), 11),                                       # pc + 1 from the last word of the page
        ("in", [(n, r) for n in range(1, 9) for r in (0, 1)], 21),        # (count, IN_RIGHT)
        ("out", [(n, r) for n in range(1, 9) for r in (0, 1)], 17),       # (count, OUT_RIGHT)
        ("mov_dst", range(8), 13), ("mov_src", range(8), 16), ("mov_op", range(4), 49),
        ("mov_crc", [(s, o) for s in (6, 7) for o in range(3)], 1),       # (CRCL or CRCH, operation)
        ("wait_bit", (4, 5), 96), ("setp_bit", (4, 5), 59),              # an ignored argument bit was set
        ("push_bit", range(7), 6), ("pull_bit", range(7), 11),            # the same, NOBLOCK on a full or empty queue
        ("crc_bit", range(2, 7), 14), ("crc_load_bit", range(2, 7), 3),   # the same, and the CRC register changed
        ("crc_xor_width", WIDTHS, 7), ("crc_ones_width", WIDTHS, 5),     # by the width that POLY gives
        ("crc_src", [(s, b) for s in range(4) for b in (0, 1)], 8),       # (source, the bit it gave)
        ("crc_load", [(k, w) for k in ("ones", "zeros") for w in ("narrow", "wide")], 1)):
    MIN.update(((_fam, _k), _n) for _k in _members)
MIN.update({
    ("case", "in_null"): 127, ("case", "jmp_y_not_x"): 75, ("case", "out7"): 92, ("case", "release_delay"): 14,
    ("case", "tick_delay"): 4007,
    ("clr", "crc"): 57, ("clr", "crc_exec"): 8, ("clr", "crcb"): 8, ("clr", "delay"): 101, ("clr", "fetch"): 107,
    ("clr", "isr"): 72, ("clr", "last"): 2, ("clr", "osr"): 75, ("clr", "recv"): 1, ("clr", "send"): 1,
    ("clr", "stalled"): 69, ("clr", "strobe"): 11, ("clr", "tick"): 178, ("clr", "x"): 64, ("clr", "y"): 65,
    ("crc", "crch_under_more"): 8, ("crc", "delay"): 70, ("crc", "new_poly"): 39, ("crc", "no_xor"): 50,
    ("crc", "ones_above_width"): 6, ("crc", "ones_poly_0"): 1, ("crc", "pin_hi"): 21, ("crc", "swap"): 35,
    ("crc", "swap_back"): 16, ("crc", "swap_bit0"): 14, ("crc", "xor"): 65, ("crc", "xor_narrow"): 16,
    ("crc_end", "isr_left"): 3, ("crc_end", "isr_right"): 4, ("crc_end", "osr_left"): 4,
    ("crc_end", "osr_right"): 3,
    ("crcb", "arg"): 63, ("crcb", "delay"): 42, ("crcb", "isr"): 76, ("crcb", "last"): 1, ("crcb", "osr"): 70,
    ("crcb", "tick"): 1133, ("crcb", "tick_last"): 9, ("crcb", "tick_was_stalled"): 12,
    ("crcb_changed", "completes"): 20, ("crcb_changed", "crcb"): 25, ("crcb_changed", "stalls"): 1,
    ("crcb_end", "isr_left"): 5, ("crcb_end", "isr_right"): 5, ("crcb_end", "osr_left"): 5,
    ("crcb_end", "osr_right"): 5,
    ("dir_lo", "out"): 43, ("dir_lo", "setp"): 57,
    ("hi_pin", "jmp"): 26, ("hi_pin", "wait"): 211,
    ("jmpf", "bit8"): 22, ("jmpf", "pin_hi"): 23, ("jmpf", "x_down"): 22, ("jmpf", "y_down"): 112,
    ("last", "255>0"): 11, ("last", "delay"): 3, ("last", "jmp_not"): 1, ("last", "jmp_taken"): 11,
    ("last", "jmpf_not"): 1, ("last", "jmpf_taken"): 1, ("last", "new"): 4, ("last", "pc_above"): 1616,
    ("last", "recv_end"): 1, ("last", "stall"): 22, ("last", "then_0"): 22,
    ("limit", "borrow"): 4, ("limit", "count"): 75, ("limit", "none_x"): 142, ("limit", "other_stall"): 4,
    ("limit", "out"): 1, ("limit", "out_at_once"): 29, ("limit", "out_delay"): 5, ("limit", "out_last"): 1,
    ("limit", "pin"): 4, ("limit", "pin_at_0"): 1, ("limit", "pin_first"): 10,
    ("mov_nop", "dst_crc"): 17, ("mov_nop", "op"): 7, ("mov_nop", "src"): 3,
    ("past15", "in"): 80, ("past15", "out"): 86, ("past15", "out_wrap"): 7,
    ("pull", "blk_release"): 5, ("pull", "blk_wait"): 288, ("pull", "bytes"): 263, ("pull", "nb_empty"): 106,
    ("pull", "nb_empty_x"): 27,
    ("push", "after_drop"): 2, ("push", "blk_release"): 6, ("push", "blk_wait"): 29, ("push", "drop_isr"): 7,
    ("push", "nb_full"): 49, ("push", "room"): 435,
    ("recv", "byte"): 115, ("recv", "byte_before_end"): 71, ("recv", "byte_last"): 1, ("recv", "byte_new"): 115,
    ("recv", "delay"): 34, ("recv", "end"): 34, ("recv", "end_far"): 26, ("recv", "none"): 659,
    ("recv", "release"): 14, ("recv", "wait"): 449,
    ("rst", "crc"): 10, ("rst", "crcb"): 1, ("rst", "delay"): 12, ("rst", "isr"): 13, ("rst", "osr"): 12,
    ("rst", "pc"): 36, ("rst", "stalled"): 5, ("rst", "x"): 12, ("rst", "y"): 13,
    ("send", "arg"): 67, ("send", "delay"): 31, ("send", "none"): 27, ("send", "release"): 9, ("send", "sent"): 112,
    ("send", "wait"): 558,
    ("set", "x"): 157, ("set", "y"): 154,
    ("wait_release", "hi"): 10, ("wait_release", "lo"): 9,
    ("wait_stall", "hi"): 330, ("wait_stall", "lo"): 325,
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
    op = r.choices(range(14), (12, 4, 15, 12, 14, 11, 12, 8, 10, 12, 8, 5, 5, 5))[0]
    lo = pc & 31
    if op == isa.JMPF:                                      # no delay field: its place holds the condition
        cond = r.randrange(8)
        k = r.random()
        if cond in (2, 4):                                  # X--, Y--: a loop a few words back, also over a page's edge
            target = (pc - r.randrange(1, 6)) % isa.DEPTH
        elif k < 0.6:                                       # mostly forward, into this page or the next ones
            target = (pc + r.randrange(1, 80)) % isa.DEPTH
        else:
            target = r.randrange(isa.DEPTH)
        return isa.encode_jmpf(cond, target) | (junk & 1) << 8
    if op == isa.RECV:                                      # the word for the end of a packet: as a far jump's
        target = (pc + r.randrange(1, 80)) % isa.DEPTH if r.random() < 0.7 else r.randrange(isa.DEPTH)
        return isa.encode(op, dly, target)
    if op == isa.SEND:                                      # the whole argument is ignored
        return isa.encode(op, dly, junk | (r.random() < 0.15) << 7)
    if op == isa.CRCB:                                      # bit 0 is the register, the others are ignored
        return isa.encode(op, dly, junk & 0x7E | (r.random() < 0.1) << 7 | r.getrandbits(1))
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
        arg = r.getrandbits(2) << 6 | junk & 0x30 | r.randrange(16)         # the level, and LIMIT for half of them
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
        # ONES six times in ten, ZEROS two, SWAP with either bit 0 two
        arg = (0x80 | junk & 0x7C | r.choices((1, 0, 2, 3), (6, 2, 1, 1))[0] if r.random() < 0.15
               else junk & 0x7C | r.randrange(4))
    else:                                                   # SETP
        arg = (r.random() < 0.25) << 7 | r.getrandbits(1) << 6 | junk & 0x30 | r.randrange(16)
    return isa.encode(op, dly, arg)


def plant(r, mem, last):
    """Aimed words in a new program, which random words seldom give: a jump,
    a RECV or a CRCB at the last word, and two SWAPs in a row, or with one
    word between."""
    if r.random() < 0.5:
        op = r.choice((isa.JMP, isa.JMPF))
        cond = r.randrange(8)
        mem[last] = (isa.encode(op, r.choice((0, 0, 1)), cond << 5 | r.randrange(32)) if op == isa.JMP
                     else isa.encode_jmpf(cond, (last + r.randrange(2, 40)) % isa.DEPTH))
    elif r.random() < 0.5:              # RECV or CRCB at the last word
        mem[last] = r.choice((isa.encode(isa.RECV, r.choice((0, 0, 1)), (last + r.randrange(2, 40)) % isa.DEPTH),
                              isa.encode(isa.CRCB, r.choice((0, 0, 1)), r.getrandbits(1))))
    for _ in range(r.randrange(4)):
        a = r.randrange(isa.DEPTH - 3)
        mem[a] = isa.encode(isa.CRC, 0, 0x82 | r.getrandbits(1))
        mem[a + r.randrange(1, 3)] = isa.encode(isa.CRC, 0, 0x82 | r.getrandbits(1))


class Unit(model.Line):
    """The line unit as the engine sees it, with random flags in place of a
    line: RECV and SEND are the model's, and clock() takes what they did
    and then lets a byte arrive, a packet end and the holding byte go."""

    def clock(self, r, p_byte, p_end, p_free):
        if self._take:
            self.waits = False
        if self._clear:
            self.ended = False
        if self._load is not None:
            self.hold, self.held = self._load, True
        elif self.held and r.random() < p_free:
            self.held = False
        self._take = self._clear = False
        self._load = None
        if r.random() < p_byte:         # also in the clock of a RECV: the flag stays set
            self.byte, self.waits = r.getrandbits(8), True
        if r.random() < p_end:
            self.ended = True


class Bench:
    """One seed: PROGRAMS programs of CLOCKS clocks each on the engine and on
    a model Engine. The bench is the divider, so the model's own divider is
    set before each clock (clkdiv 2, cnt 1 for a tick and 0 for none)."""

    def __init__(self, dut, seed, did, dump):
        self.dut, self.seed, self.did, self.dump = dut, seed, did, dump
        self.r = random.Random(seed)
        missing = [n for n in INPUTS + READ if not hasattr(dut, n)]
        assert not missing, f"src/engine.v has no port {', '.join(missing)}: docs/isa-v1.md, \"Line unit\", names them"
        self.sig = {n: getattr(dut, n) for n in INPUTS + READ}
        self.driven = {}
        self.clock = self.ticks = self.done = 0
        self.last = deque(maxlen=6)     # the last completed instructions, pc:word
        self.new_poly = False           # POLY changed under the running engine and no CRC has used it yet
        self.new_last = False           # the same for LAST and an instruction at the new last word
        self.swapped = None             # the CRC register before a SWAP, while nothing else has changed it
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
                             ("rst", "crc"): old.crc > 0, ("rst", "crcb"): old.step > 0})
        self.pins, self.mpins = model.Pins(), model.Pins()
        self.m = m = model.Engine(self.mpins)
        m.run, m.clkdiv = True, 2
        self.unit = m.line = Unit() if r.random() < 0.8 else None    # none: the four inputs are 0, as on engines 1 to 3
        self.t_ln, self.changed, self.step0, self.ln0 = 0, False, 0, (False, False, False)
        self.raw = r.choice((0.03, 0.08, 0.2))
        m.mem = [gen_word(r, pc, self.raw) for pc in range(isa.DEPTH)]
        m.start, m.jmppin = r.randrange(isa.DEPTH), r.randrange(16)     # START waits for a CLR: pc is 0 after reset
        m.last = self.new_last_value(0)
        plant(r, m.mem, m.last)
        self.new_last, self.swapped = False, None
        m.out_right, m.in_right = bool(r.getrandbits(1)), bool(r.getrandbits(1))
        m.poly = self.new_poly_value()
        self.new_poly = False
        self.tx, self.rx = deque(), deque()
        self.stale = None               # the ISR of an engine that kept it over a dropped PUSH
        self.t_tick = self.t_inp = self.t_q = self.t_room = self.div = self.inp = 0
        if self.dump:
            self.dump.write(f"seed {self.seed} program {p} at clock {self.clock}, raw {self.raw}, START {m.start}, "
                            f"{'a' if self.unit else 'no'} line unit\n"
                            + "".join(f"  {a:3d}: {w:04x}\n" for a, w in enumerate(m.mem)))
        self.drive(rst_n=0, tick=0, clr=0, start_pc=m.start, last=m.last, out_right=int(m.out_right),
                   in_right=int(m.in_right), jmppin=m.jmppin, poly=m.poly, in_pins=0, tx_empty=1, tx_rdata=0,
                   rx_full=0, ln_byte=0, ln_waits=0, ln_ended=0, ln_held=0)
        self.sig["instr"].value = LogicArray("X" * 16)      # the memory's output before it has read
        self.driven.pop("instr", None)
        for _ in range(RESET):          # the memory reads word 0 at every edge of the reset
            await Timer(1, "ns")
            fetch = val(self.sig["fetch"])
            assert fetch == 0, f"fetch is {fetch} while rst_n is low"
            await RisingEdge(self.dut.clk)
            await Timer(1, "ns")
            self.word = m.mem[fetch]
            self.drive(instr=self.word)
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
        if self.t_ln == 0:              # the line unit: how often a byte arrives, a packet ends, the held byte goes
            self.t_ln = r.randrange(50, 200)
            self.p_byte, self.p_end = r.choice((0, 0.02, 0.2, 1)), r.choice((0, 0.01, 0.1))
            self.p_free, self.ln_junk = r.choice((0, 0.05, 0.5, 1)), r.getrandbits(8)
        self.t_tick -= 1
        self.t_inp -= 1
        self.t_q -= 1
        self.t_ln -= 1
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
        if r.random() < 1 / 250:
            m.last, self.new_last = self.new_last_value(m.pc), True
        if r.random() < 1 / 150:
            m.poly, self.new_poly = self.new_poly_value(), True
        crc_now = tick and not m.delay and m.mem[m.pc] >> 12 == isa.CRC     # one executes in this clock
        if crc_now and m.mem[m.pc] & 0x81 == 0x81 and m.crc and r.random() < 0.3:
            # aimed: CRC ONES meets a POLY that is narrower than what the register holds, or 0
            m.poly, self.new_poly = r.getrandbits(r.randrange(m.crc.bit_length())), True
        clr = r.random() < (1 / 20 if crc_now and m.crc else 1 / 40 if m.stalled or m.pc == m.last
                            else 1 / 60 if m.delay else 1 / 150)
        if clr:                         # a renewal: most of the time a new START, often new words
            if r.random() < 0.8:
                m.start = r.randrange(isa.DEPTH)
            if r.random() < 0.5:
                m.last, self.new_last = self.new_last_value(m.start), False
            if r.random() < 0.5:
                m.out_right, m.in_right = bool(r.getrandbits(1)), bool(r.getrandbits(1))
            if r.random() < 0.5:
                m.jmppin = r.randrange(16)
            if r.random() < 0.5:
                for _ in range(r.randrange(1, 9)):
                    a = r.randrange(isa.DEPTH)
                    m.mem[a] = gen_word(r, a, self.raw)
                plant(r, m.mem, m.last)
        if m.step and not tick and not clr and r.random() < 0.1:
            # aimed: the word under a CRCB that is under way is written, in a clock without a tick, so that the
            # memory has read it before the engine looks again. A CRCB of the other register half of the time.
            m.mem[m.pc] = m.mem[m.pc] ^ 1 if r.random() < 0.5 else gen_word(r, m.pc, self.raw)
            self.changed = True
        elif m.stalled and not tick and not clr and r.random() < 0.03:
            # aimed, the same way: a CRCB in place of an instruction that is stalled. Its ticks show no stall.
            m.mem[m.pc] = isa.encode(isa.CRCB, r.choice((0, 0, 2)), r.getrandbits(1))
        pc0, word = m.pc, self.word     # the word the memory read at the last edge; new words are for the next read
        u = self.unit
        self.step0, self.ln0 = m.step, (u.waits, u.ended, u.held) if u else (False, False, False)
        self.drive(rst_n=1, tick=int(tick), clr=int(clr), start_pc=m.start, last=m.last,
                   out_right=int(m.out_right),
                   in_right=int(m.in_right), jmppin=m.jmppin, poly=m.poly, instr=word, in_pins=inp,
                   tx_empty=int(not self.tx), tx_rdata=self.tx[0] if self.tx else self.junk,
                   rx_full=int(len(self.rx) >= FULL),
                   ln_byte=u.byte if u and u.waits else self.ln_junk if u else 0,   # junk while no byte waits
                   ln_waits=int(self.ln0[0]), ln_ended=int(self.ln0[1]), ln_held=int(self.ln0[2]))
        # ---- the strobes of this clock work on the bench's pin file and queues
        await Timer(1, "ns")
        out_we, oe_we = val(s["out_we"]), val(s["oe_we"])
        tx_pop, rx_push, rx_drop = val(s["tx_pop"]), val(s["rx_push"]), val(s["rx_drop"])
        ln = (val(s["ln_take"]), val(s["ln_clear"]), val(s["ln_send"]))
        ln_wdata = val(s["ln_wdata"]) if ln[2] else None
        fetch = val(s["fetch"])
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
        self.word = m.mem[fetch]        # what the memory read at this edge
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
            completed = tick and not before[4] and not m.stalled and not m.step     # a CRCB completes at its eighth tick
        if (m.rx_ovf or (m.stalled and word >> 12 == isa.PUSH)) and not self.t_room and r.random() < 0.5:
            self.t_room = r.randrange(2, 14)                # aimed: room soon after a drop or a wait on a full RX
        assert completed or not (out_we or oe_we or tx_pop or rx_push or rx_drop or any(ln)), \
            (f"strobes in a clock that completes no instruction: out_we {out_we:#x} oe_we {oe_we:#x} "
             f"tx_pop {tx_pop} rx_push {rx_push} rx_drop {rx_drop} ln_take, ln_clear, ln_send {ln}")
        if u:
            did_ln = (int(u._take), int(u._clear), int(u._load is not None))
            assert ln == did_ln, f"ln_take, ln_clear, ln_send rtl {ln} model {did_ln}"
            assert ln_wdata == u._load, f"ln_wdata with ln_send rtl {ln_wdata} model {u._load}"
            u.clock(r, self.p_byte, self.p_end, self.p_free)
        else:                           # without a unit SEND still gives its strobe, to nobody
            assert ln[:2] == (0, 0), f"ln_take, ln_clear {ln[:2]} with ln_waits and ln_ended at 0"
        assert rx_drop == m.rx_ovf, f"rx_drop rtl {rx_drop} model {int(m.rx_ovf)}"
        assert fetch == m.pc, f"fetch was {fetch} before the clock edge and the model's pc after it is {m.pc}"
        if self.dump:
            self.dump.write(f"{self.clock} tick {int(tick)} clr {int(clr)} in {inp:04x} pc {pc0} {word:04x} -> "
                            f"pc {m.pc} x {m.x} y {m.y} isr {m.isr} osr {m.osr} crc {m.crc:08x} poly {m.poly:08x} "
                            f"delay {m.delay} last {m.last} "
                            f"stalled {int(m.stalled)} tx {len(m.tx)} rx {len(m.rx)} out {self.mpins.out:04x} "
                            f"oe {self.mpins.oe:02x} crcb {m.step} unit before (waits, ended, held) "
                            f"{tuple(map(int, self.ln0))} ln {ln}\n")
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
        """A POLY of 32 bits: a standard one, 16 or 32 random bits, a random
        one of a random width, one bit alone, all ones, or 0."""
        r = self.r
        return r.choice((r.choice(POLYS), r.choice(POLYS), r.getrandbits(16), r.getrandbits(32),
                         r.getrandbits(r.randrange(1, 17)), r.getrandbits(r.randrange(1, 33)),
                         r.getrandbits(r.randrange(17, 33)), 1 << r.randrange(32), 0xFFFF, 0xFFFFFFFF, 0))

    def new_last_value(self, near):
        """A last word, as the engine's port carries it, so never 0: a few
        words past `near` half of the time, so that pc comes by; 63 or 255;
        or any word."""
        r = self.r
        k = r.random()
        if k < 0.5:
            return (near + r.randrange(2, 48)) % isa.DEPTH or isa.LAST_DEFAULT
        if k < 0.75:
            return r.choice((isa.LAST_DEFAULT, isa.DEPTH - 1))
        return r.randrange(1, isa.DEPTH)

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
                        ("clr", "crc_exec"): tick and not delay0 and op == isa.CRC and crc0 > 0,
                        ("clr", "fetch"): tick and not delay0 and m.pc not in (pc0, (pc0 + 1) % isa.DEPTH, 0),
                        ("clr", "last"): pc0 == m.last and m.pc != 0, ("clr", "crcb"): self.step0 > 0,
                        ("clr", "recv"): tick and not delay0 and op == isa.RECV and (self.ln0[0] or self.ln0[1]),
                        ("clr", "send"): tick and not delay0 and op == isa.SEND and not self.ln0[2]})
            self.stale = self.swapped = None
            self.changed = False
            return
        if not tick:
            return
        self.ticks += 1
        waits0, ended0, held0 = self.ln0
        changed, self.changed = self.changed and self.step0 > 0, False
        if delay0:
            did["case", "tick_delay"] += 1
            return
        if op == isa.WAIT:              # counted for a WAIT that stalls too
            for b in (4, 5):
                did["wait_bit", b] += arg >> b & 1
            did["hi_pin", "wait"] += pin >= 8 and (inp >> pin ^ inp >> (pin - 8)) & 1
            there = inp >> pin & 1 == arg >> 7
            if arg & isa.WAIT_LIMIT:    # docs/isa-v1.md, "WAIT with a limit": X counts the ticks it stalls
                did.update({("limit", "count"): not completed, ("limit", "borrow"): not completed and x0 & 15 == 0,
                            ("limit", "out"): completed and not there and stalled0,
                            ("limit", "out_at_once"): completed and not there and not stalled0,
                            ("limit", "out_last"): completed and not there and pc0 == m.last,
                            ("limit", "out_delay"): completed and not there and dly > 0,
                            ("limit", "pin"): completed and there and stalled0 and x0 > 0,
                            ("limit", "pin_at_0"): completed and there and stalled0 and x0 == 0,
                            ("limit", "pin_first"): completed and there and not stalled0 and x0 > 0})
            else:                       # without LIMIT, X holds
                did["limit", "none_x"] += not completed and x0 > 0
        if changed:                     # the word under a CRCB was written: what is there now, and what it did
            did["crcb_changed", "crcb" if op == isa.CRCB else "stalls" if m.stalled else "completes"] += 1
        if op == isa.CRCB and not completed:    # one of its first seven ticks: no stall
            did["crcb", "tick"] += 1
            did["crcb", "tick_last"] += pc0 == m.last
            did["crcb", "tick_was_stalled"] += stalled0
            return
        did["last", "stall"] += not completed and pc0 == m.last
        if not completed and op == isa.RECV:
            did["recv", "wait" if self.unit else "none"] += 1
            return
        if not completed and op == isa.SEND:
            did["send", "wait"] += 1
            return
        if not completed:               # PUSH, PULL and WAIT are the other three that stall
            did["limit", "other_stall"] += op != isa.WAIT and bool(arg & isa.WAIT_LIMIT) and x0 > 0  # X holds
            did[("wait_stall", "hi" if pin >= 8 else "lo") if op == isa.WAIT
                else ("push", "blk_wait") if op == isa.PUSH else ("pull", "blk_wait")] += 1
            return
        self.done += 1
        self.last.append(f"{pc0}:{word:04x}")
        before_swap = self.swapped
        if m.crc != crc0:               # for "a second SWAP puts them back"
            self.swapped = crc0 if op == isa.CRC and arg & 0x82 == 0x82 else None
        did["op", op] += 1
        did["word", pc0] += 1
        dly = isa.delay_of(word)        # 0 for a JMPF, whatever its bits 11:8 are
        did["delay", dly] += 1
        did["case", "release_delay"] += stalled0 and dly > 0
        n, idx = isa.cnt_value(arg & 7), arg >> 3 & 15      # IN and OUT
        jump = op in (isa.JMP, isa.JMPF)
        taken = op == isa.RECV and not waits0               # at the end of a packet RECV is a jump
        if jump:
            cond, jpin = arg >> 5 if op == isa.JMP else isa.jmpf_cond(word), inp >> m.jmppin & 1
            taken = (True, x0 == 0, x0 != 0, y0 == 0, y0 != 0, x0 != y0, jpin == 1, jpin == 0)[cond]
        # ---- the last word and pc + 1. A count is made only where another rule would have shown.
        at_last, plus1 = pc0 == m.last, (pc0 + 1) % isa.DEPTH
        if not taken:
            did["page_end", pc0 >> 5] += pc0 & 31 == 31 and m.pc == plus1
            did["last", "then_0"] += at_last and plus1 != 0
            did["last", "255>0"] += pc0 == isa.DEPTH - 1 and not at_last
            did["last", "pc_above"] += pc0 > m.last and plus1 != 0
            did["last", "delay"] += at_last and dly > 0 and plus1 != 0
            did["last", "new"] += at_last and self.new_last and plus1 != 0
            did["last", "jmp_not" if op == isa.JMP else "jmpf_not"] += at_last and jump and plus1 != 0
        else:
            did["last", "jmp_taken" if op == isa.JMP else "jmpf_taken" if op == isa.JMPF else "recv_end"] += \
                at_last and m.pc != 0
        self.new_last = self.new_last and not at_last
        if op == isa.JMP:
            did["jmp_taken" if taken else "jmp_not", cond] += 1
            did["jmp_page", pc0 >> 5] += taken and m.pc != plus1
            did["case", "jmp_y_not_x"] += cond == 4 and (x0 == 0) != (y0 == 0)
            did["hi_pin", "jmp"] += cond >= 6 and m.jmppin >= 8 and jpin != inp >> (m.jmppin - 8) & 1
        elif op == isa.JMPF:
            did["jmpf_taken" if taken else "jmpf_not", cond] += 1
            did["jmpf_bits", word >> 9 & 7] += word >> 9 & 7 > 0
            did["jmpf_to_page", m.pc >> 5] += taken and m.pc >> 5 != pc0 >> 5
            did["jmpf", "bit8"] += word >> 8 & 1 and taken and m.pc != plus1
            did["jmpf", "x_down"] += cond == 2 and taken and x0 != y0
            did["jmpf", "y_down"] += cond == 4 and taken and x0 != y0
            did["jmpf", "pin_hi"] += cond >= 6 and m.jmppin >= 8 and jpin != inp >> (m.jmppin - 8) & 1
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
            regs = (x0, y0, isr0, osr0, 0, None, crc0 & 0xFF, crc0 >> 8 & 0xFF)
            did["mov_nop", "op"] += mop == 3 and dst <= 3 and src != 5 and regs[src] != regs[dst]
            did["mov_nop", "src"] += src == 5 and dst <= 3 and mop <= 2 and regs[dst] != (255 if mop == 1 else 0)
            if src >= 6 and dst <= 3 and mop <= 2:          # a byte of the CRC register that is not the other one
                did["mov_crc", (src, mop)] += crc0 & 0xFF != crc0 >> 8 & 0xFF
                did["crc", "crch_under_more"] += src == 7 and crc0 >> 16 > 0 and regs[dst] != regs[src]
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
            if arg >> 7 and arg & 2:        # SWAP: counted when the halves differ and ONES would not give the same
                differ = m.crc != crc0 and m.crc != isa.crc_ones(m.poly)
                did["crc", "swap"] += differ
                did["crc", "swap_bit0"] += differ and arg & 1
                did["crc", "swap_back"] += differ and before_swap == m.crc
                for b in range(2, 7):
                    did["crc_load_bit", b] += arg >> b & 1 and differ
            elif arg >> 7:
                did["crc_load", ("ones" if arg & 1 else "zeros", "narrow" if top < 16 else "wide")] += m.crc != crc0
                did["crc", "ones_poly_0"] += arg & 1 and top == 0 and crc0 > 0
                did["crc", "ones_above_width"] += arg & 1 and crc0 >> top > 0
                if arg & 1 and top:
                    did["crc_ones_width", width_class(m.poly)] += m.crc != crc0
                for b in range(2, 7):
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
                if xor and top:
                    did["crc_xor_width", width_class(m.poly)] += 1
                for b in range(2, 7):
                    did["crc_bit", b] += arg >> b & 1 and m.crc != crc0
        elif op == isa.RECV:
            did["recv", "byte" if waits0 else "end"] += 1
            did["recv", "release"] += stalled0
            did["recv", "delay"] += dly > 0
            if waits0:
                did["recv", "byte_new"] += m.isr != isr0
                did["recv", "byte_before_end"] += ended0
                did["recv", "byte_last"] += at_last and plus1 != 0
                self.stale = None
            else:
                did["recv", "end_far"] += m.pc >> 5 != pc0 >> 5 and m.pc != plus1
        elif op == isa.SEND:
            did["send", "sent" if self.unit else "none"] += 1
            did["send", "release"] += stalled0
            did["send", "arg"] += arg > 0
            did["send", "delay"] += dly > 0
        elif op == isa.CRCB:
            byte, right = (isr0, m.in_right) if arg & 1 else (osr0, m.out_right)
            did["crcb", "isr" if arg & 1 else "osr"] += 1
            did["crcb", "delay"] += dly > 0
            did["crcb", "arg"] += arg & 0xFE > 0
            did["crcb", "last"] += at_last and plus1 != 0
            # the other end of the register holds another bit, so the other order would show in the last step
            did["crcb_end", ("isr" if arg & 1 else "osr") + ("_right" if right else "_left")] += \
                byte >> 7 != byte & 1 and m.poly > 0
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
