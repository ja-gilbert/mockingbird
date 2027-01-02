#!/usr/bin/env python3
"""Proof that the Python model and the RTL are the same machine, clock by clock.
Written by Claude (docs/ai-use.md). README.md beside this file explains it.

    python verification/model/prove.py                 the whole proof
    python verification/model/prove.py --only clock    one part of it
    python verification/model/prove.py --quick         one argument value in 16 in the part `instructions`

Needs yosys and the Python package z3-solver. Nothing in the repository is
changed. Exit code 0 means that every part is proven.

The claim. Take the chip (src/project.v with four engines) and a
model.Chip(4). If both have the same contents before a rising clock edge, they
have the same contents after it: every register of every engine, the bytes in
all eight FIFOs, the program memories, the config registers, the pin levels
and directions, the input synchronizer, the frame memory with its
pointers, BEGIN, END, ROUTE, its head and its 8,192 bytes, and the line unit
with LINEDIV and LINECFG. This holds for every input level,
every host command and every content with one exception, and one clock of reset
gives both the same content. So from a reset on they do not differ, unless a
host lowers CLKDIV on an engine that runs: that can leave the divider behind
its end, and then the two differ once it has counted to 65,535. The spec
documents this as a limit of the chip, and the model leaves it out.

Four rules say what the model does for one edge of the chip. They are the
rules by which test/test_random.py runs the two side by side:
  1. Chip.clock() makes the step.
  2. A host command whose edge this is (docs/isa-v1.md, "Command") is applied
     after that step: host_prog, host_cfg, push or pop, and for a MEM frame
     Memory.command(). The host calls push only if its frame's status byte
     had TX_FULL = 0, pop only if it had RX_VALID = 1. Memory.command() is
     told for a PUT whether MSTAT in the frame's reply had FULL = 0, and for
     a GET whether it had VALID = 1.
  3. A CTRL write sets RUN and does CLR_OVF at its own edge, unless the engine
     drops a byte at that edge, which keeps RX_OVF. Its CLR comes one edge
     later: that engine sits the step out (RUN = 0 for this one step), and
     then clr() is applied.
  4. An edge with rst_n low gives a new Chip that keeps the program memories
     and the bytes of the frame memory. A PROG command whose edge this is
     still writes its word. A byte that the frame memory was to write at
     this edge, from an RX FIFO (Memory.plan()) or else from a PUT that the
     reply accepted, is still written at the old WP.
Output bit 7 is outside the claim: it is the host port's MISO, which the model
does not have. So is the clock in which the frame memory's macro reads, as long
as the head gets the right byte at the right edge: the model has no macro. A
read that the chip starts and drops at the same edge changes nothing here;
verification/formal states when the macro reads (F4_read).
Two things of model.Line are outside it too. `events` names what the last
edge did, for tests and traces, and the RTL has no such thing. Bit 0 of
`shift` is the oldest of eight received bits; the RTL keeps seven, and the
model never reads that bit again (part `line`: the claim holds for either
value of it). The sender's state is inside the claim, though the RTL keeps it
another way: FIRST and DATA are one state there, and FIRST is the one in
which all eight bits of the byte are still to go.
"""
import argparse
import os
import random
import re
import sys
import tempfile
import time
from itertools import permutations, product
from multiprocessing import Pool
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
ap.add_argument("--only", action="append", help="run this part only (the first word of its line; may be repeated)")
ap.add_argument("--quick", action="store_true", help="one argument value in 16 in the part `instructions`")
ap.add_argument("--jobs", type=int, default=os.cpu_count())
ap.add_argument("--src", default=str(REPO / "src"), help="another folder with the RTL (faults.py uses it)")
ap.add_argument("--model", default=str(REPO), help="another folder that holds mockingbird/ (faults.py uses it)")
ap.add_argument("--stop", action="store_true", help="stop at the first failure, and leave out the part `numbers`, "
                "which looks at neither the model nor the RTL (for faults.py)")
OPT = ap.parse_args(None if __name__ == "__main__" else [])      # gaps.py imports this file
sys.path[:0] = [str(HERE), OPT.model]
import z3  # noqa: E402

import rtl  # noqa: E402
from mockingbird import isa, model  # noqa: E402
from symbolic import W, Bool, Int, bounds, condition, decide, explore, term  # noqa: E402

N, DEPTH, FULL = 4, isa.DEPTH, isa.FIFO_DEPTH
ENGINE = FIFO = CHIP = MACRO = FMACRO = UNIT = None      # the six designs of rtl.build()
TRUE = z3.BoolVal(True)


# ---- between formulas of the RTL and numbers of the model
def num(t):
    """A signal of the RTL as a number for the model."""
    return Int(z3.ZeroExt(W - t.size(), t), 0, (1 << t.size()) - 1)


def flag(t):
    return Bool(t == 1)


def same(value, t):
    """A value of the model equals a signal of the RTL. A value that needs more bits than the signal has is
    not equal to it: all 64 bits are compared."""
    if isinstance(value, bool) or isinstance(value, Bool):
        return (value.c if isinstance(value, Bool) else z3.BoolVal(value)) == (t == 1)
    return term(value) == z3.ZeroExt(W - t.size(), t)


def bits(value, n):
    return z3.Extract(n - 1, 0, term(value))


def fresh(name, width):
    return z3.BitVec(name, width)


class Forbidden:
    """Stands in a field that plays no part in what the code is proven to do. Any use of it is an error."""


def _used(*_):
    raise AssertionError("it uses a field that should play no part")


for _name in ("bool eq ne lt le gt ge hash index int len iter contains getitem setitem getattr setattr call invert neg format "
              "add radd sub rsub mul rmul mod rmod and rand or ror xor rxor lshift rlshift rshift rrshift").split():
    setattr(Forbidden, f"__{_name}__", _used)


def unchanged(obj, before, but=""):
    """obj has no other fields than before, and in each of them the same object, except in those named."""
    now = vars(obj)
    return now.keys() == before.keys() and all(now[k] is v for k, v in before.items() if k not in but.split())


# ---- what stands in for a deque and for the list of program words
class Queue:
    """A deque of bytes with unknown contents: n bytes in a ring of 16 places, the oldest in place `first`. It can
    do what the model asks of a deque, and it writes down what it was asked. A deque has no limit; an append to
    16 bytes is an error here, so the proof also shows that the model never holds a 17th byte."""

    def __init__(self, places, first, n):
        self.places, self.first, self.n, self.asked = list(places), first, n, []

    def copy(self):
        return Queue(self.places, self.first, self.n)

    def at(self, i):
        """The byte in place `first` + i, as a formula. The oldest is at(0)."""
        v, a = self.places[-1], self.first + i
        for k in range(FULL - 1):
            v = z3.If(a == k, self.places[k], v)
        return v

    def __bool__(self):
        return decide(self.n != 0)

    def __getitem__(self, i):
        if i != 0 or decide(self.n == 0):
            raise IndexError(i)
        return num(self.at(0))

    def popleft(self):
        if decide(self.n == 0):
            raise IndexError("popleft from an empty deque")
        head = num(self.at(0))
        self.first, self.n = self.first + 1, self.n - 1
        self.asked.append(("popleft", None))
        return head

    def append(self, value):
        if decide(self.n == FULL):
            raise OverflowError("a 17th byte")
        lo, hi = bounds(value)
        assert 0 <= lo and hi <= 255, "not a byte"
        self.places = put_byte(self, bits(value, 8))
        self.n = self.n + 1
        self.asked.append(("append", bits(value, 8)))

    def clear(self):
        self.n = z3.BitVecVal(0, 5)
        self.asked.append(("clear", None))


def played(q, was):
    """q holds what the calls that it wrote down make of `was`, down to the same formulas: nothing else was done to it."""
    c = was.copy()
    for what, byte in q.asked:
        if what == "append":
            c.places, c.n = put_byte(c, byte), c.n + 1
        elif what == "popleft":
            c.first, c.n = c.first + 1, c.n - 1
        else:
            c.n = z3.BitVecVal(0, 5)
    return all(a.eq(b) for a, b in zip((*c.places, c.first, c.n), (*q.places, q.first, q.n), strict=True))


def length(q):
    return Int(z3.ZeroExt(W - 5, q.n), 0, FULL) if isinstance(q, Queue) else len(q)


model.len = length      # Python wants a plain number from len(): the model's calls of it get this function


def put_byte(q, byte):
    """The places of q with one more byte behind the newest."""
    free = q.first + z3.Extract(3, 0, q.n)
    return [z3.If(free == k, byte, p) for k, p in enumerate(q.places)]


def queue(name):
    return Queue([fresh(f"{name}.{k}", 8) for k in range(FULL)], fresh(f"{name}.first", 4), fresh(f"{name}.n", 5))


def fifo_step(q, push, wdata, pop):
    """What src/fifo8.v does to its bytes at a clock edge without reset or flush (part `fifo`)."""
    puts, takes = z3.And(push == 1, q.n != FULL), z3.And(pop == 1, q.n != 0)
    one, no = z3.BitVecVal(1, 5), z3.BitVecVal(0, 5)
    return Queue([z3.If(puts, new, old) for new, old in zip(put_byte(q, wdata), q.places)],
                 z3.If(takes, q.first + 1, q.first), q.n + z3.If(puts, one, no) - z3.If(takes, one, no))


def same_queue(a, b):
    """The same number of bytes and, unless that is 0, the same ring. So the same bytes in the same order."""
    return z3.And(a.n == b.n, z3.Or(a.n == 0, z3.And([a.first == b.first] + [
        x == y for x, y in zip(a.places, b.places) if not x.eq(y)])))


def read(words, at):
    """The word of a list of formulas at an address that is a formula: the last one for an address behind the list."""
    w = words[-1]
    for k in range(len(words) - 2, -1, -1):
        w = z3.If(at == k, words[k], w)
    return w


class Memory:
    """A list of program words, with unknown words: the 256 of a macro or the 32 of engine 0's flip-flop copy."""

    def __init__(self, words):
        self.words = list(words)

    def inside(self, i):
        """A Python list raises IndexError for an index outside it (the model uses no negative one)."""
        lo, hi = bounds(i)
        if not (0 <= lo and hi < len(self.words)) and decide(z3.Or(term(i) < 0, term(i) >= len(self.words))):
            raise IndexError("outside the list")

    def __getitem__(self, i):
        self.inside(i)
        return num(read(self.words, term(i)))

    def __setitem__(self, i, value):
        self.inside(i)
        self.words = [z3.If(term(i) == k, bits(value, 16), w) for k, w in enumerate(self.words)]


def macro_step(words, dout, pin, after_write):
    """What the memory macro does at a clock edge with the pins `pin` (men, wen, ren, addr, din, bm): it writes one
    word through the mask, or it reads one word, or it does nothing. after_write: its output after a write. Part
    `macro` shows that IHP's model is this, with the output it keeps or writes through; every other part gives an
    unknown word there, as docs/isa-v1.md says ("In the clock after a PROG word instr is undefined").
    -> (the words, the output)"""
    write = z3.simplify(z3.And(pin["men"] == 1, pin["wen"] == 1))
    reads = z3.And(pin["men"] == 1, pin["ren"] == 1)
    old = read(words, pin["addr"])
    new = (old & ~pin["bm"]) | (pin["din"] & pin["bm"])
    if z3.is_false(write):              # the same words, down to the same formulas
        return list(words), z3.If(reads, old, dout)
    return ([z3.If(z3.And(write, pin["addr"] == k), new, w) for k, w in enumerate(words)],
            z3.If(write, after_write, z3.If(reads, old, dout)))


PINS = ("men", "wen", "ren", "addr", "din", "bm")
FWORDS = isa.MEM_BYTES // 2             # the words of the frame memory's macro: two bytes in each


def half(word, odd):
    """The byte of a word of the frame memory: an even address has the low half (docs/isa-v1.md, "Frame memory")."""
    return z3.If(odd == 1, z3.Extract(15, 8, word), z3.Extract(7, 0, word))


class FrameBytes:
    """In place of the list model.Memory.mem: 8,192 bytes with unknown contents, two in each of the 4,096 words of
    the frame memory's macro. The words are one array of the solver, since no formula could name them all."""

    def __init__(self, words):
        self.words = words

    @staticmethod
    def inside(i):
        lo, hi = bounds(i)
        if not (0 <= lo and hi < isa.MEM_BYTES) and decide(z3.Or(term(i) < 0, term(i) >= isa.MEM_BYTES)):
            raise IndexError("outside the list")

    def __getitem__(self, i):
        self.inside(i)
        a = bits(i, 13)
        return num(half(z3.Select(self.words, z3.Extract(12, 1, a)), z3.Extract(0, 0, a)))

    def __setitem__(self, i, value):
        self.inside(i)
        lo, hi = bounds(value)
        assert 0 <= lo and hi <= 255, "not a byte"
        a, byte = bits(i, 13), bits(value, 8)
        at = z3.Extract(12, 1, a)
        old = z3.Select(self.words, at)
        self.words = z3.Store(self.words, at, z3.If(z3.Extract(0, 0, a) == 1, z3.Concat(byte, z3.Extract(7, 0, old)),
                                                    z3.Concat(z3.Extract(15, 8, old), byte)))


def frame_step(words, dout, pin, after_write):
    """macro_step() for the frame memory's macro, whose words are an array of the solver and not a list (part `macro`
    shows that the two say the same of 4,096 words). -> (the words, the output)"""
    write, reads = z3.And(pin["men"] == 1, pin["wen"] == 1), z3.And(pin["men"] == 1, pin["ren"] == 1)
    old = z3.Select(words, pin["addr"])
    return (z3.If(write, z3.Store(words, pin["addr"], (old & ~pin["bm"]) | (pin["din"] & pin["bm"])), words),
            z3.If(write, after_write, z3.If(reads, old, dout)))


MEMREG = dict(mem_wp=13, mem_rp=13, mem_begin=13, mem_end=13, mem_record=3, mem_feed=3, mem_repeat=1, mem_head=8,
              mem_head_valid=1, mem_read_pending=1)                 # the frame memory's registers in project.v
MEMORY = {"engines", "mem", "wp", "rp", "begin", "end", "route", "head", "reading", "_read_now"}    # and model.Memory's


# EN in project.v's registers mem_record and mem_feed is bit 2, as in ROUTE of docs/isa-v1.md ("2 EN, 1:0 SRC", "6 EN,
# 5:4 DST"). Written out here and not taken from isa.py: the jobs go by these, and they have to cover the RTL's cases.
RECORD_ON = FEED_ON = 4


def route_of(reg):
    """ROUTE as the model keeps it: REPEAT in bit 8, FEED in bits 6:4, RECORD in bits 2:0."""
    zero = z3.BitVecVal(0, 1)
    return z3.Concat(reg["mem_repeat"], zero, reg["mem_feed"], zero, reg["mem_record"])


def fill_memory(m, reg, words, fdout, what):
    """Give the frame memory of a model the contents of project.v's registers and of the macro (its words, its
    output). what: "all"; "bytes" for all but the head and the read under way; "route" for ROUTE alone; None for a
    memory of which every use is an error. The head is
    None in the model while it is empty: one path for each. A read that is under way has the byte that the macro
    puts out in this clock, at the half that RP names; it is under way for one clock, and in that clock the model's
    _read_now is set."""
    if set(vars(m)) != MEMORY:
        raise SystemExit(f"model.Memory has other fields than this proof knows: {set(vars(m)) ^ MEMORY}")
    for f in MEMORY - {"engines"}:
        setattr(m, f, Forbidden())
    if what is None:
        return
    m.route = num(route_of(reg))
    if what == "route":
        return
    for f in ("wp", "rp", "begin", "end"):
        setattr(m, f, num(reg["mem_" + f]))
    m.mem = FrameBytes(words)
    if what == "bytes":
        return
    m.head = num(reg["mem_head"]) if decide(reg["mem_head_valid"] == 1) else None
    m._read_now = decide(reg["mem_read_pending"] == 1)
    m.reading = num(half(fdout, z3.Extract(0, 0, reg["mem_rp"]))) if m._read_now else None


def same_memory(m, reg, words, fdout):
    """Claims: the frame memory of a model has the contents of project.v's registers and of the macro. The bytes
    are compared in one word, which can be any of them."""
    k = fresh("any_word", 12)
    c = {f: same(getattr(m, f), reg["mem_" + f]) for f in ("wp", "rp", "begin", "end")}
    c["ROUTE"] = same(m.route, route_of(reg))
    c["head"] = reg["mem_head_valid"] == 0 if m.head is None else z3.And(
        reg["mem_head_valid"] == 1, same(m.head, reg["mem_head"]))
    c["a read under way"] = reg["mem_read_pending"] == 0 if m.reading is None else z3.And(
        reg["mem_read_pending"] == 1, same(m.reading, half(fdout, z3.Extract(0, 0, reg["mem_rp"]))))
    c["_read_now"] = same(m._read_now, reg["mem_read_pending"])
    c["bytes"] = isinstance(m.mem, FrameBytes) and z3.Select(m.mem.words, k) == z3.Select(words, k)
    c["fields of the memory"] = set(vars(m)) == MEMORY
    return {f"frame memory, {n}": v for n, v in c.items()}


def peeked(reg, dout):
    """What the model calls `peeked`: the read-back register, and in the one clock after a PEEK already the output of
    the macro that was read, which the register takes at the next edge. No reply is loaded in that clock (part
    `always`), so a host cannot tell the two apart."""
    return z3.If(reg["peek_pending"] == 1, read(dout, reg["peek_engine"]), reg["readback"])


def last_word(start):
    """LAST of a START register: bits 15:8, where 0 means 63 (docs/isa-v1.md, "The last word")."""
    high = z3.Extract(15, 8, start)
    return z3.If(high == 0, z3.BitVecVal(isa.LAST_DEFAULT, 8), high)


def delay_field(word):
    """The delay an instruction word asks for: bits 11:8, and none for JMPF (docs/isa-v1.md, "Far jump")."""
    return z3.If(z3.Extract(15, 12, word) == isa.JMPF, z3.BitVecVal(0, 4), z3.Extract(11, 8, word))


# ---- the check at the end of every part
def differ(claims, given=TRUE):
    """claims: {name: formula}. -> [] if all of them follow from given, else one line for each that does not."""
    claims = {n: c if z3.is_expr(c) else z3.BoolVal(bool(c)) for n, c in claims.items() if c is not True}
    claims = {n: c for n, c in claims.items() if not z3.is_true(z3.simplify(c))}
    if not claims:
        return []
    s = z3.Solver()
    s.set("timeout", 600_000)
    s.add(given, z3.Or([z3.Not(c) for c in claims.values()]))
    r = s.check()
    if r == z3.unsat:
        return []
    if r == z3.unknown:
        return [f"{', '.join(claims)[:80]}: the solver gave up ({s.reason_unknown()})"]
    m = s.model()
    bad = [n for n, c in claims.items() if z3.is_false(m.eval(c, model_completion=True))]
    shown = sorted((str(d), m[d]) for d in m.decls() if d.arity() == 0)
    return [f"{', '.join(bad)[:120]}: for example " + ", ".join(f"{n}={v}" for n, v in shown)[:400]]


def run_paths(run, given, claims):
    """Every path of run() (it runs the model), and on each the claims that claims(result) gives. Stops at the first path
    on which one of them is wrong. -> (paths, bad)"""
    n, paths = 0, explore(run, given)
    while True:
        try:
            path = next(paths, None)
        except (IndexError, OverflowError, AssertionError, TypeError, AttributeError, KeyError) as ex:
            return n, [f"the model stops with {type(ex).__name__}: {ex}"]
        if path is None:
            return n, []
        n += 1
        if bad := differ(claims(path[1]), z3.And(given, path[0])):
            return n, bad


# ---- the model with unknown contents
CORE = dict(pc=8, x=8, y=8, isr=8, osr=8, crc=32, delay=4, step=3)     # the engine's registers and their widths, by
                                                                    # the model's names: the RTL's crc_bit is `step`
WORK = tuple(r for r in CORE if r != "delay")                       # those that an instruction can change
CONFIG = ("clkdiv", "jmppin", "ptr", "link")                        # those with the same name in model and RTL
KNOWN = set(CORE) | set(CONFIG) | {"start", "last", "poly", "ff", "fallback", "stalled", "cnt", "run", "out_right",
                                   "in_right", "rx_ovf", "mem", "tx", "rx", "pins", "index", "peers", "memory", "line"}
FF = isa.FALLBACK_WORDS


def copy_words(chip):
    """Engine 0's copy of its first 32 words, in flip-flops."""
    return [chip[f"g[0].fallback_mem.ff_mem[{k}]"] for k in range(FF)]


def fill(e, core, chip, i, tx, rx, mem):
    """Give engine e of a model the contents that `core` (the engine's registers), `chip` (the registers of
    project.v, engine i) and `mem` (the words of its macro) have. START holds two fields of the model, and POLYH
    and POLY are one. Only engine 0 has the copy and FALLBACK; the others keep what a new engine has there. A
    field of the model that this proof does not know is an error."""
    if set(vars(e)) != KNOWN:
        raise SystemExit(f"model.Engine has other fields than this proof knows: {set(vars(e)) ^ KNOWN}")
    for r in CORE:
        setattr(e, r, num(core[r]))
    e.stalled = flag(core["stalled"])
    for r in CONFIG:
        setattr(e, r, num(chip[f"{r}[{i}]"]))
    start = chip[f"start[{i}]"]
    e.start, e.last = num(z3.Extract(7, 0, start)), num(last_word(start))
    e.poly = num(z3.Concat(chip[f"polyh[{i}]"], chip[f"poly[{i}]"]))
    e.run, e.rx_ovf = flag(chip[f"run[{i}]"]), flag(chip[f"rx_ovf[{i}]"])
    shift = chip[f"shift[{i}]"]
    e.out_right, e.in_right = flag(z3.Extract(0, 0, shift)), flag(z3.Extract(1, 1, shift))
    e.cnt = num(chip[f"g[{i}].divcnt"])
    e.tx, e.rx, e.mem = tx, rx, mem
    if i == 0:
        e.ff, e.fallback = Memory(copy_words(chip)), flag(chip["fallback"])
    elif e.ff != [0] * FF or e.fallback is not False:
        raise SystemExit("a new model.Engine has something in its copy or has FALLBACK set")


def same_words(name, model_words, words):
    return {f"{name}[{k}]": w.eq(x) or w == x for k, (w, x) in enumerate(zip(model_words, words, strict=True))}


def same_config(e, chip, i, mem):
    """Claims: what project.v keeps for engine i, without the FIFOs, and the words of its macro."""
    shift, start = chip[f"shift[{i}]"], chip[f"start[{i}]"]
    c = {f"{r}[{i}]": same(getattr(e, r), chip[f"{r}[{i}]"]) for r in CONFIG + ("run", "rx_ovf")}
    c[f"start[{i}]"] = same(e.start, z3.Extract(7, 0, start))
    c[f"last[{i}]"] = same(e.last, last_word(start))
    c[f"poly[{i}]"] = same(e.poly, z3.Concat(chip[f"polyh[{i}]"], chip[f"poly[{i}]"]))
    c[f"shift[{i}]"] = z3.And(same(e.out_right, z3.Extract(0, 0, shift)), same(e.in_right, z3.Extract(1, 1, shift)))
    c[f"divcnt[{i}]"] = same(e.cnt, chip[f"g[{i}].divcnt"])
    c |= same_words(f"mem[{i}]", e.mem.words, mem)
    if i == 0:
        c |= same_words("copy", e.ff.words, copy_words(chip)) | {"fallback": same(e.fallback, chip["fallback"])}
    else:
        c[f"no copy and no FALLBACK in engine {i}"] = e.ff == [0] * FF and e.fallback is False
    return c


def same_core(e, core):
    return {r: same(getattr(e, r), core[r]) for r in (*CORE, "stalled")}


def core_vars(i=""):
    """Names for the registers of an engine that is not opened."""
    return {r: fresh(f"core{i}.{r}", w) for r, w in (*CORE.items(), ("stalled", 1))}


def put(terms, values):
    """Formulas of the RTL with some of their inputs or registers replaced: {name: formula} -> the same."""
    pairs = [(a, b) for a, b in values if not a.eq(b)]
    return {n: z3.substitute(t, *pairs) for n, t in terms.items()} if pairs else dict(terms)


def alone():
    """An engine of the model that knows neither its number nor its neighbours nor its pins nor the frame memory
    nor the line unit."""
    e = model.Engine(model.Pins())
    e.index, e.peers, e.pins, e.memory, e.line = Forbidden(), Forbidden(), Forbidden(), Forbidden(), Forbidden()
    return e


# ---- the line unit
LINE = {"div", "cfg", "phase", "dp_was", "dn_was", "level", "seen", "packet", "zeros", "ones", "nbits", "shift", "byte",
        "waits", "ended", "hold", "held", "state", "out", "left", "sent_ones", "dp", "dn", "events", "_take", "_clear",
        "_load"}                                                    # the fields of model.Line
UNITREG = dict(phase=8, dp_prev=1, dm_prev=1, level_prev=1, seen=1, rx_packet=1, rx_zeros=2, rx_ones=3, rx_count=3,
               rx_shift=7, ln_byte=8, ln_waits=1, ln_ended=1, tx_hold=8, tx_shift=8, tx_left=4, tx_ones=3, tx_eop=2,
               ln_held=1, sending=1, dp_out=1, dm_out=1)            # the registers of src/usb_line.v
# model field: the register of usb_line.v that holds the same number
LINE_SAME = dict(phase="phase", dp_was="dp_prev", dn_was="dm_prev", level="level_prev", seen="seen", packet="rx_packet",
                 zeros="rx_zeros", ones="rx_ones", nbits="rx_count", byte="ln_byte", waits="ln_waits", ended="ln_ended",
                 hold="tx_hold", held="ln_held", out="tx_shift", left="tx_left", sent_ones="tx_ones", dp="dp_out",
                 dn="dm_out")
LINE_FLAGS = ("packet", "waits", "ended", "held")                   # those that the model keeps as True or False


def unit_vars(name="unit"):
    """Names for the registers of a line unit that is not opened."""
    return {r: fresh(f"{name}.{r}", w) for r, w in UNITREG.items()}


def sender_state(u):
    """The state of model.Line's sender for the registers of usb_line.v. tx_eop counts the end of a packet: 0 not
    yet, 1 and 2 both lines low, 3 the J after them. FIRST and DATA are both 0 there; FIRST is the one with all eight
    bits of the byte still to go (part `always`: never more than eight)."""
    L, v = model.Line, lambda k: z3.BitVecVal(k, 3)
    return z3.If(u["sending"] == 0, v(L.IDLE), z3.If(u["tx_eop"] == 0, z3.If(u["tx_left"] == 8, v(L.FIRST), v(L.DATA)),
                 z3.If(u["tx_eop"] == 1, v(L.SE0), z3.If(u["tx_eop"] == 2, v(L.SE0B), v(L.LAST)))))


def fill_line(line, u, div, cfg, oldest=None):
    """Give the line unit of a model the contents of the registers of usb_line.v and of LINEDIV and LINECFG. Nothing
    of an instruction is under way: recv() and send() have not been called since the last clock. oldest: bit 0 of
    `shift`, which the RTL does not keep; any bit if none is given."""
    if set(vars(line)) != LINE:
        raise SystemExit(f"model.Line has other fields than this proof knows: {set(vars(line)) ^ LINE}")
    line.div, line.cfg = num(div), num(cfg)
    for f, r in LINE_SAME.items():
        setattr(line, f, flag(u[r]) if f in LINE_FLAGS else num(u[r]))
    line.shift = num(z3.Concat(u["rx_shift"], fresh("oldest_bit", 1) if oldest is None else oldest))
    line.state = num(sender_state(u))
    line.events, line._take, line._clear, line._load = (), False, False, None


def same_line(line, u, div, cfg):
    """Claims: the line unit of a model has the contents of these registers, and no call of recv() or send() is left
    over. `events` is a tuple of names, whatever they are."""
    c = {"LINEDIV": same(line.div, div), "LINECFG": same(line.cfg, cfg)}
    c |= {f"{f} ({r})": same(getattr(line, f), u[r]) for f, r in LINE_SAME.items()}
    c["the bits of a byte (rx_shift)"] = z3.LShR(term(line.shift), 1) == z3.ZeroExt(W - 7, u["rx_shift"])
    c["the sender's state"] = same(line.state, sender_state(u))
    c["nothing of an instruction is left over"] = line._take is False and line._clear is False and line._load is None
    c["events"] = isinstance(line.events, tuple) and all(isinstance(x, str) for x in line.events)
    c["fields of the unit"] = set(vars(line)) == LINE
    return {f"line unit, {n}": v for n, v in c.items()}


def unit_invariant(u):
    """What is true of the unit's counts on every clock after a reset (part `always` proves it): no more than six 1
    bits in a row either way, no more than eight bits of a byte to go, and all eight only before the first bit of a
    packet, when no 1 bit has gone out. The model counts in Python's numbers, which do not wrap, and the last line
    is what lets sender_state() tell FIRST from DATA."""
    return {"at most six 1 bits received in a row": z3.ULE(u["rx_ones"], 6),
            "at most six 1 bits sent in a row": z3.ULE(u["tx_ones"], 6),
            "at most eight bits of a byte to go": z3.ULE(u["tx_left"], 8),
            "eight bits to go only before the first bit of a packet": z3.Implies(
                z3.And(u["sending"] == 1, u["tx_eop"] == 0, u["tx_left"] == 8), u["tx_ones"] == 0)}


def unit_after(u, pins):
    """The registers of usb_line.v after a clock edge, for registers u and the values `pins` of its inputs."""
    values = [(UNIT.inp[k], v if z3.is_expr(v) else z3.BitVecVal(v, UNIT.inp[k].size())) for k, v in pins.items()]
    return put({r: UNIT.nxt[r] for r in UNITREG}, values + [(UNIT.reg[r], u[r]) for r in UNITREG])


UNIT_PINS = ("rst_n", "on", "low_speed", "linediv", "dp", "dm", "ln_take", "ln_clear", "ln_send", "ln_wdata")
UNIT_OUT = ("dp_out", "dm_out", "sending", "ln_byte", "ln_waits", "ln_ended", "ln_held")       # its outputs


# ---- the parts of the proof. Each yields jobs; a job is (function, arguments) and gives (cases, failures).
def numbers(seed):
    """The numbers of symbolic.py against Python's own, on random operations and random values."""
    r, bad, n = random.Random(seed), [], 0
    ops = {"+": lambda a, b: a + b, "-": lambda a, b: a - b, "&": lambda a, b: a & b, "|": lambda a, b: a | b,
           "^": lambda a, b: a ^ b, "<<": lambda a, b: a << b, ">>": lambda a, b: a >> b, "%": lambda a, b: a % b,
           "==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b,
           ">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "~": lambda a, b: ~a, "max": lambda a, b: max(a, b),
           "a flag with |": lambda a, b: (a < b) | 6, "a flag with ==": lambda a, b: (a < b) == (a < 99),
           "a flag with !=": lambda a, b: (a < b) != True, "a flag as a number": lambda a, b: int(a < b) + 2}      # noqa: E712
    for _ in range(1500):
        name, f = r.choice(list(ops.items()))
        lo = 0 if name in ("%",) else r.choice((0, 0, -5000))
        a = r.randrange(lo, r.choice((2, 256, 65536)))
        b = r.randrange(0, 13) if name in ("<<", ">>") else r.randrange(1, 300) if name == "%" else r.randrange(lo, 65536)
        va, vb = fresh("a", W), fresh("b", W)
        sa = Int(va, min(lo, a), max(65535, a))
        sb = Int(vb, 0, 13) if name in ("<<", ">>") else Int(vb, min(lo, b), 65535)
        if name == "%":
            sb = b
        form = r.randrange(3)                       # an Int with an Int, a number, or a number with an Int
        x, y = (a if form == 1 and name != "~" else sa), (b if form == 2 or name == "%" else sb)
        want = f(a, b)
        given = z3.And(va == a, vb == b)
        for cond, got in explore(lambda: f(x, y), given):
            n += 1
            if isinstance(got, (Bool, bool)):
                ok = z3.BoolVal(got) if isinstance(got, bool) else got.c
                ok = ok == z3.BoolVal(want)
            else:
                ok = z3.And(term(got) == want, bounds(got)[0] <= want, want <= bounds(got)[1])
            bad += differ({f"{a} {name} {b}": ok}, z3.And(given, cond))
    return n, bad[:3]


def fifo(what):
    """Class Queue does to its bytes what a deque does, class Memory does to its words and class FrameBytes to its
    bytes what a list does, and src/fifo8.v does what class Queue does."""
    if what == "bytes":
        i, j, byte = fresh("i", 13), fresh("j", 13), fresh("byte", 8)
        m = FrameBytes(z3.Array("words", z3.BitVecSort(12), z3.BitVecSort(16)))
        old = m[num(j)]
        m[num(i)] = num(byte)
        return 1, differ({"any byte after one is written": same(m[num(j)], z3.If(i == j, byte, bits(old, 8)))})
    if what == "list":
        i, word = fresh("i", 8), fresh("word", 16)
        m = Memory([fresh(f"w{k}", 16) for k in range(DEPTH)])
        old, read = m.words, m[num(i)]
        m[num(i)] = num(word)
        return 1, differ({f"word {k}": z3.And(z3.Implies(i == k, same(read, old[k])), m.words[k] == z3.If(i == k, word, old[k]))
                          for k in range(DEPTH)})
    if what != "fifo8.v":
        q, byte = queue("q"), fresh("byte", 8)
        given = {"append": q.n != FULL, "popleft": q.n != 0}.get(what, TRUE)
        before = [q.at(i) for i in range(FULL)]

        def run():
            c = q.copy()
            return c, {"append": lambda: c.append(num(byte)), "popleft": c.popleft, "clear": c.clear,
                       "[0]": lambda: c[0] if c else None, "len": lambda: length(c)}[what]()

        def claims(result):
            c, got = result
            i_th = [z3.Or(z3.ULE(c.n, i), c.at(i) == b) for i, b in enumerate(before[1:] if what == "popleft" else before)]
            if what == "append":        # behind the others
                i_th = [z3.If(q.n == i, c.at(i) == byte, x) for i, x in enumerate(i_th)]
            size = {"append": q.n + 1, "popleft": q.n - 1, "clear": z3.BitVecVal(0, 5)}.get(what, q.n)
            res = {"popleft": lambda: same(got, before[0]), "len": lambda: term(got) == z3.ZeroExt(W - 5, q.n),
                   "[0]": lambda: q.n == 0 if got is None else z3.And(q.n != 0, same(got, before[0]))}
            return {"bytes": z3.And(i_th), "length": c.n == size, "result": res.get(what, lambda: got is None)()}
        return run_paths(run, z3.And(z3.ULE(q.n, FULL), given), claims)

    def ring(r):
        return Queue([r[f"m{k}"] for k in range(FULL)], z3.Extract(3, 0, r["rp"]), r["wp"] - r["rp"])
    i, o = FIFO.inp, FIFO.out
    now, after = ring(FIFO.reg), ring(FIFO.nxt)
    want = fifo_step(now, i["push"], i["wdata"], i["pop"])
    want.n = z3.If(z3.Or(i["rst_n"] == 0, i["flush"] == 1), z3.BitVecVal(0, 5), want.n)
    bad = differ({"empty after a reset, whatever the pointers held": z3.Implies(i["rst_n"] == 0, after.n == 0)})
    return 2, bad + differ({"empty": (o["empty"] == 1) == (now.n == 0), "full": (o["full"] == 1) == (now.n == FULL),
                            "head": z3.Or(now.n == 0, o["rdata"] == now.at(0)), "never over 16": z3.ULE(after.n, FULL),
                            "bytes after the edge": same_queue(after, want)}, z3.ULE(now.n, FULL))


IHP = "m.i_SRAM_1P_behavioral_bm_bist."     # the registers of IHP's model, as rtl.py reads it


FRAME_JOBS = 4


def macro(which, job=0):
    """IHP's behavioural model of a memory macro, with its self-test pins at 0, does at a clock edge what
    macro_step() says: 256 words of 16 bits, one written through the mask or one read, and an output that keeps the
    word last read. After a write the model's output is the word written if A_REN is high too and unchanged
    otherwise; no other part uses that.
      frame  The same for the macro of 4,096 words, in three steps, because the solver takes too long over a formula
             that chooses one word of 4,096. (1) In what Yosys makes of IHP's model a few formulas stand for the word
             at the address. Job j takes the j-th of them: with each of the 4,096 addresses in place of the pins, it
             is the word of that address, by rewriting alone. (2) Job 0: with any word X in place of these formulas,
             every word after the edge is what macro_step() says with X as the old word, and so is the output, for
             each of the eight levels of A_MEN, A_WEN and A_REN.
             (3) is the job `array`.
      array  frame_step() is that on an array of the solver: the word at the address is old, and any word after the
             edge is the old word through the mask if it is the one addressed in a write, and itself otherwise."""
    if which == "array":
        a, dout, aw, k = z3.Array("words", z3.BitVecSort(12), z3.BitVecSort(16)), fresh("dout", 16), fresh("aw", 16), fresh("k", 12)
        pin = {p: fresh(p, 12 if p == "addr" else 16 if p in ("din", "bm") else 1) for p in PINS}
        write, reads = z3.And(pin["men"] == 1, pin["wen"] == 1), z3.And(pin["men"] == 1, pin["ren"] == 1)
        old = z3.Select(a, pin["addr"])
        got, out = frame_step(a, dout, pin, aw)
        return 1, differ({"any word": z3.Select(got, k) == z3.If(z3.And(write, pin["addr"] == k), (
            old & ~pin["bm"]) | (pin["din"] & pin["bm"]), z3.Select(a, k)), "output": out == z3.If(write, aw, z3.If(reads, old, dout))})
    design, n = (FMACRO, FWORDS) if which == "frame" else (MACRO, DEPTH)
    i, r = design.inp, design.reg
    words, dout, pin = [r[IHP + f"memory[{k}]"] for k in range(n)], r[IHP + "dr_r"], {p: i[p] for p in PINS}
    after = {k: design.nxt[IHP + f"memory[{k}]"] for k in range(n)} | {"dr_r": design.nxt[IHP + "dr_r"]}
    bad, old = [], read(words, i["addr"]) if which != "frame" else fresh("old", 16)
    if which == "frame":
        def at(t, k):
            return z3.simplify(z3.substitute(t, (i["addr"], z3.BitVecVal(k, 12))))

        def inner(t, depth, found):     # the outermost formulas inside t that are word 1 at address 1 and word 2 at address 2
            if depth and not z3.is_const(t) and not any(t.eq(f) for f in found):
                if at(t, 1).eq(words[1]) and at(t, 2).eq(words[2]):
                    found.append(t)
                else:
                    for c in t.children():
                        inner(c, depth - 1, found)
            return found
        chosen = inner(after["dr_r"], 12, inner(after[0], 12, []))
        if not 0 < len(chosen) <= FRAME_JOBS:
            return 0, [f"IHP's model has {len(chosen)} formulas for the word at the address"]
        if job < len(chosen):
            bad += [f"at address {k} formula {job} is not word {k}" for k in range(n) if not at(chosen[job], k).eq(words[k])][:3]
        if job:
            return int(job < len(chosen)), bad
        after = {k: z3.substitute(t, *[(c, old) for c in chosen]) for k, t in after.items()}
    written = (old & ~i["bm"]) | (i["din"] & i["bm"])
    write, reads = z3.And(i["men"] == 1, i["wen"] == 1), z3.And(i["men"] == 1, i["ren"] == 1)
    if which == "frame":            # macro_step() with X as the old word
        want, out = [z3.If(z3.And(write, i["addr"] == k), written, w) for k, w in enumerate(words)], z3.If(
            write, z3.If(i["ren"] == 1, written, dout), z3.If(reads, old, dout))
    else:
        want, out = macro_step(words, dout, pin, z3.If(i["ren"] == 1, written, dout))
    claims = {f"word {k}": after[k] == w for k, w in enumerate(want)}
    claims |= {"output after the edge": after["dr_r"] == out, "output": design.out["dout"] == dout}
    if which == "frame":            # for each level of A_MEN, A_WEN and A_REN: most claims are then true by rewriting alone
        for levels in product((0, 1), repeat=3):
            bad += differ(put(claims, [(i[p], z3.BitVecVal(v, 1)) for p, v in zip(("men", "wen", "ren"), levels)]))
        return 2, bad
    return 1, bad + differ(claims)


def engine_inputs(tx, rx, **fixed):
    """Values for the inputs of src/engine.v that a FIFO gives, and for those named."""
    v = {"tx_empty": z3.If(tx.n == 0, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1)), "tx_rdata": tx.at(0),
         "rx_full": z3.If(rx.n == FULL, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1)), **fixed}
    return [(ENGINE.inp[k], t if z3.is_expr(t) else z3.BitVecVal(t, ENGINE.inp[k].size())) for k, t in v.items()]


STROBES = ("out_we", "oe_we", "tx_pop", "rx_push", "rx_drop", "ln_take", "ln_clear", "ln_send")
DATA = ("out_wdata", "oe_wdata", "rx_wdata", "ln_wdata")        # what goes with a strobe
LN = ("ln_byte", "ln_waits", "ln_ended", "ln_held")             # what an engine reads of the line unit
EIGHT = 0xFF7F      # the pin levels without output 7


def instructions(op, quick):
    """Engine._exec(), for every word with this opcode, against src/engine.v on a tick with no delay left. Unknown: bits
    11:8 of the word (the delay, and for JMPF the condition), all registers, the bit number of a CRCB, RX_OVF, both FIFOs,
    all 16 inputs, SHIFT, JMPPIN, LAST and all 32 bits of the polynomial. The rest of the engine plays no part: neither
    its number nor its CLKDIV, for example. The part `ticks` shows when clock() calls it.
    _exec() gives True for an instruction that completes, False for one that stalls and None for a CRCB that has bits
    left: then the RTL's engine stays at its word with STALLED 0 and the delay counter unchanged, and the bit number
    is one more. After an instruction that completes the RTL's bit number is 0, which in the model is clock()'s doing
    (part `ticks`).
    RECV and SEND, twice. With a line unit, as engine 0 has one: Line.recv() and Line.send() are the model's own, on a
    unit with any BYTE, WAITS, ENDED and HELD, which are the engine's four inputs; what they leave for the unit's
    part of the clock is what the strobes ln_take, ln_clear and ln_send say, and the byte is ln_wdata. Without one, as
    engines 1 to 3: the four inputs are 0, RECV stalls and SEND completes, and no byte is taken and no end. (ln_send
    is 1 there and reaches nothing: part `wiring`.) No other instruction uses the unit or gives it a strobe."""
    count, bad = 0, []
    inp = ENGINE.inp
    tx, rx = queue("tx"), queue("rx")
    out, oe, ovf = fresh("out", 16), fresh("oe", 8), fresh("ovf", 1)
    given = z3.And(z3.ULE(tx.n, FULL), z3.ULE(rx.n, FULL))
    for arg, unit in product(range(256), (True, False) if op in (isa.RECV, isa.SEND) else (None,)):
        if quick and arg % 16 != (arg // 16 * 7 + op) % 16:      # --quick: every high digit once, every low digit once
            continue
        word = z3.Concat(z3.BitVecVal(op, 4), fresh("dly", 4), z3.BitVecVal(arg, 8))
        none = {k: 0 for k in LN} if unit is False else {}
        values = engine_inputs(tx, rx, rst_n=1, clr=0, tick=1, instr=word, **none) + [(ENGINE.reg["delay"], z3.BitVecVal(0, 4))]
        after, o = put(ENGINE.nxt, values), put({n: ENGINE.out[n] for n in (*STROBES, *DATA)}, values)

        def run():
            e, pins = alone(), model.Pins()
            for f in vars(e):
                setattr(e, f, Forbidden())
            pins.out_r, pins.oe_r = num(out), num(oe)
            pins.inp, pins.s1, pins.s2, pins.line = Forbidden(), Forbidden(), Forbidden(), Forbidden()
            for r in WORK:
                setattr(e, r, num(ENGINE.reg[r]))
            e.rx_ovf, e.out_right, e.in_right = flag(ovf), flag(inp["out_right"]), flag(inp["in_right"])
            e.jmppin, e.poly, e.last = num(inp["jmppin"]), num(inp["poly"]), num(inp["last"])
            e.pins, e.tx, e.rx = pins, tx.copy(), rx.copy()
            line = was = None
            if unit:
                line = e.line = model.Line()
                for f in vars(line):
                    setattr(line, f, Forbidden())
                line.byte, line.waits, line.ended, line.held = (num(inp["ln_byte"]), flag(inp["ln_waits"]),
                                                                flag(inp["ln_ended"]), flag(inp["ln_held"]))
                line._take, line._clear, line._load = False, False, None        # as every clock leaves them (part `line`)
                was = dict(vars(line))
            elif unit is False:
                e.line = None
            before, levels = dict(vars(e)), dict(vars(pins))
            done = e._exec(num(word), num(inp["in_pins"]))
            assert done is None or isinstance(done, bool)
            return e, pins, done, unchanged(e, before, " ".join(WORK) + " rx_ovf") and unchanged(
                pins, levels, "out_r oe_r") and played(e.tx, tx) and played(e.rx, rx) and (
                line is None or unchanged(line, was, "_take _clear _load"))

        def claims(result):
            e, pins, done, kept = result
            pop, push = e.tx.asked, e.rx.asked
            we, wd, oe_we, oe_wd = (o[n] for n in ("out_we", "out_wdata", "oe_we", "oe_wdata"))
            c = {r: same(getattr(e, r), after[r]) for r in WORK if r != "step"}
            c["the bit number"] = after["step"] == 0 if done is True else same(e.step, after["step"])
            c["stalled"] = after["stalled"] == (1 if done is False else 0)
            c["delay"] = after["delay"] == (delay_field(word) if done is True else 0)
            c["only a CRCB has bits left"] = done is not None or op == 13       # by the spec's number, not isa.py's
            c["out"] = same(pins.out_r, (out & ~(we & EIGHT)) | (wd & we & EIGHT))
            c["oe"] = same(pins.oe_r, z3.Extract(15, 8, (z3.Concat(oe, z3.BitVecVal(0, 8)) & ~oe_we) | (oe_wd & oe_we)))
            c["pop"] = z3.BoolVal([a for a, _ in pop] == ["popleft"]) == (o["tx_pop"] == 1)
            c["push"] = z3.BoolVal([a for a, _ in push] == ["append"]) == (o["rx_push"] == 1)
            c["one use of a FIFO"] = len(pop) + len(push) <= 1
            c["byte pushed"] = o["rx_wdata"] == push[0][1] if push else TRUE
            c["RX_OVF"] = same(e.rx_ovf, ovf | o["rx_drop"])
            c["nothing else changes"] = kept
            if unit:
                line = e.line
                c["the byte is taken"] = z3.BoolVal(line._take is True) == (o["ln_take"] == 1)
                c["the end is taken"] = z3.BoolVal(line._clear is True) == (o["ln_clear"] == 1)
                c["HOLD is filled"] = o["ln_send"] == 0 if line._load is None else z3.And(
                    o["ln_send"] == 1, same(line._load, o["ln_wdata"]))
                c["taken or not"] = isinstance(line._take, bool) and isinstance(line._clear, bool)
            else:
                quiet = ["ln_take", "ln_clear"] + ["ln_send"] * (unit is None)
                c["no strobe to a unit"] = z3.And([o[n] == 0 for n in quiet])
            return c
        n, b = run_paths(run, given, claims)
        count += n
        bad += [f"word {op:x}.{arg:02x}{'' if unit is None else ', with a unit' if unit else ', without a unit'}: {t}" for t in b]
        if len(bad) > 2:
            break
    return count, bad


def ticks(i):
    """Engine.clock() around the instruction, for engine i of the chip: when it executes, the word at PC, the divider, the
    delay counter and STALLED. _exec() is replaced by one with an unknown outcome. It finds the engine as it was before
    the clock, but for the divider, and after it clock() sets only STALLED, the delay and the bit number of a CRCB, and
    looks at no field. The outcome is one of three: completed, stalled, or a CRCB with bits left, after which clock()
    sets STALLED to 0 and nothing else. After an instruction that completes it sets the bit number to 0.
    The word at PC is the macro's output, which is that word while the engine runs (part `always`), or for engine 0
    with FALLBACK set the word of its copy."""
    tx, rx, core, regs = queue("tx"), queue("rx"), core_vars(), CHIP.reg
    mem = Memory([fresh(f"mem.{k}", 16) for k in range(DEPTH)])
    now = put(CHIP.out, [(CHIP.inp["rst_n"], z3.BitVecVal(1, 1)), (CHIP.inp[f"g[{i}].core.pc"], core["pc"])])
    divcnt = put({"divcnt": CHIP.nxt[f"g[{i}].divcnt"]}, [(CHIP.inp["rst_n"], z3.BitVecVal(1, 1))])["divcnt"]
    tick, run_, cnt = now[f"g[{i}].core.tick"], regs[f"run[{i}]"], regs[f"g[{i}].divcnt"]
    values = engine_inputs(tx, rx, rst_n=1, clr=0, tick=tick, instr=now[f"g[{i}].core.instr"])
    values += [(ENGINE.reg[r], core[r]) for r in core]
    idle, strobes = put(ENGINE.nxt, values), put({n: ENGINE.out[n] for n in STROBES}, values)
    done, more = z3.Bool("done"), z3.Bool("more")
    wraps = z3.And(run_ == 1, cnt == 0xFFFF)     # the longest period ends at count 65534: only a count that ran past
                                                 # its CLKDIV gets here (docs/isa-v1.md, "CLKDIV is written while ...")
    given = z3.And(z3.ULE(tx.n, FULL), z3.ULE(rx.n, FULL), regs[f"clr[{i}]"] == 0, z3.Not(wraps), z3.Implies(
        run_ == 1, CHIP.inp[f"g[{i}].sram.A_DOUT"] == read(mem.words, core["pc"])))

    def run():
        e, calls = alone(), []
        fill(e, core, regs, i, tx.copy(), rx.copy(), Memory(mem.words))

        def execute(word, inp):
            left = {f: Forbidden() for f in KNOWN}
            bits_left = decide(more)
            calls.append((word, inp, e.cnt, unchanged(e, before, "cnt"), left, bits_left))
            vars(e).update(left)
            return None if bits_left else Bool(done)
        e._exec = execute
        before = dict(vars(e))
        e.clock(num(regs["in_s2"]))
        if calls:
            return e, calls, unchanged(e, before | calls[0][-2], "stalled" if calls[0][-1] else "delay stalled step")
        return e, calls, unchanged(e, before, "cnt delay") and not e.tx.asked + e.rx.asked and played(e.tx, tx) and played(e.rx, rx)

    def claims(result):
        e, calls, kept = result
        c = {"the rest is untouched": kept}
        if calls:                                   # an instruction is tried: the part `instructions` takes over
            (word, inp, count, ready, _, bits_left), = calls
            c["executes"] = z3.And(tick == 1, core["delay"] == 0)
            c["finds the engine as it was"] = ready
            c["word"] = same(word, now[f"g[{i}].core.instr"])
            c["inputs"] = same(inp, now[f"g[{i}].core.in_pins"])
            c["divcnt"] = same(count, divcnt)
            if bits_left:                           # a CRCB that has bits left: STALLED 0, and the delay and the number stay
                c["stalled"] = e.stalled is False
            else:
                c["stalled"] = same(e.stalled, z3.If(done, z3.BitVecVal(0, 1), z3.BitVecVal(1, 1)))
                c["delay"] = z3.Not(done) if isinstance(e.delay, Forbidden) else z3.And(
                    done, same(e.delay, delay_field(now[f"g[{i}].core.instr"])))
                c["the bit number"] = z3.Not(done) if isinstance(e.step, Forbidden) else z3.And(
                    done, isinstance(e.step, int) and e.step == 0)
        else:
            c["does not execute"] = z3.Not(z3.And(tick == 1, core["delay"] == 0))
            c |= same_core(e, idle) | {"divcnt": same(e.cnt, divcnt)}
            c["no strobe"] = z3.And([strobes[n] == 0 for n in STROBES])
        return c
    return run_paths(run, given, claims)


def clear(_):
    """Engine.clr() against an engine with clr = 1, and what every later part uses of the engine: of its strobes, and
    that fetch is in every clock the PC it has after the edge (docs/isa-v1.md, "Program memory of 256 words")."""
    tx, rx, core = queue("tx"), queue("rx"), core_vars()
    values = engine_inputs(tx, rx, rst_n=1) + [(ENGINE.reg[r], core[r]) for r in core]
    after, strobes = put(ENGINE.nxt, values), put({n: ENGINE.out[n] for n in STROBES}, values)
    clr = ENGINE.inp["clr"]
    start = ENGINE.inp["start_pc"]

    def run():
        e = alone()
        chip = {f"{r}[0]": fresh(f"cfg.{r}", 16) for r in CONFIG + ("run", "rx_ovf", "shift", "poly", "polyh")}
        chip |= {"start[0]": z3.Concat(fresh("cfg.last", 8), start), "g[0].divcnt": fresh("cnt", 16),
                 "fallback": fresh("cfg.fallback", 1)}
        chip |= {f"g[0].fallback_mem.ff_mem[{k}]": fresh(f"cfg.copy{k}", 16) for k in range(FF)}
        fill(e, core, chip, 0, tx.copy(), rx.copy(), Forbidden())
        e.ff = Forbidden()              # a CLR neither reads nor writes the copy
        before = dict(vars(e))
        e.clr()
        return e, unchanged(e, before, " ".join(CORE) + " stalled cnt rx_ovf")
    n, bad = run_paths(run, clr == 1, lambda r: {
        **same_core(r[0], after), "FIFOs empty": z3.And(r[0].tx.n == 0, r[0].rx.n == 0),
        "divider": same(r[0].cnt, z3.BitVecVal(0, 16)), "RX_OVF": same(r[0].rx_ovf, z3.BitVecVal(0, 1)),
        "nothing else changes": r[1]})
    bad += differ({"no strobe in a CLR": z3.And([strobes[s] == 0 for s in STROBES])}, clr == 1)
    bad += differ(engine_facts(strobes, tx, rx, ENGINE.inp))
    bad += differ({"fetch is the PC after the edge": ENGINE.out["fetch"] == ENGINE.nxt["pc"]})
    s = Chip((CHIP.inp["rst_n"], 1))                    # the divider is in project.v; the part `clock` has the rest
    bad += differ({f"the divider of engine {e} restarts": z3.Implies(s.reg[f"clr[{e}]"] == 1, d == 0)
                   for e in range(N) for d in [s.after()[f"g[{e}].divcnt"]]})
    return n + 4, bad


def engine_facts(strobe, tx, rx, ln):
    """What holds for the strobes of any engine whatever it does. ln: its four inputs from the line unit."""
    return {"pop": z3.Or(strobe["tx_pop"] == 0, tx.n != 0), "push": z3.Or(strobe["rx_push"] == 0, rx.n != FULL),
            "drop": z3.Or(strobe["rx_drop"] == 0, rx.n == FULL),
            "push or drop": z3.Or(strobe["rx_push"] == 0, strobe["rx_drop"] == 0),
            "a byte is taken only while one waits": z3.Or(strobe["ln_take"] == 0, ln["ln_waits"] == 1),
            "an end is taken only with no byte waiting": z3.Or(strobe["ln_clear"] == 0, z3.And(ln["ln_ended"] == 1, ln["ln_waits"] == 0)),
            "HOLD is filled only while it is free": z3.Or(strobe["ln_send"] == 0, ln["ln_held"] == 0)}


# ---- the chip around the engines
class Chip:
    """The chip before a clock edge: its registers, eight queues, the words and the output of its five macros, the
    registers of its line unit, and the strobes and fetch of its four engines, all unknown. now: its signals.
    after(): its registers after the edge. queues(): its FIFOs after the edge. macros(): the words and outputs of its
    four program macros after the edge. frame(): the words and the output of the frame memory's macro after the edge.
    line(): the registers of its line unit after the edge."""

    def __init__(self, *fixed):
        i, bit = CHIP.inp, lambda c: z3.If(c, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1))
        self.reg, self.core = CHIP.reg, [core_vars(e) for e in range(N)]
        self.tx, self.rx = ([queue(f"{k}{e}") for e in range(N)] for k in ("tx", "rx"))
        self.mem = [[fresh(f"mem{e}.{k}", 16) for k in range(DEPTH)] for e in range(N)]
        self.dout = [i[f"g[{e}].sram.A_DOUT"] for e in range(N)]
        self.fwords, self.fdout = z3.Array("fmem", z3.BitVecSort(12), z3.BitVecSort(16)), i["fmem.A_DOUT"]
        self.fetch = [i[f"g[{e}].core.fetch"] for e in range(N)]    # the engine's PC after the edge (part `clear`)
        self.unit = unit_vars()                                     # every output of usb_line.v is one of its registers
        self.pc = [self.core[e]["pc"] for e in range(N)]
        self.fixed = [(a, b if z3.is_expr(b) else z3.BitVecVal(b, a.size())) for a, b in fixed]
        for e in range(N):
            for q, f in ((self.tx[e], f"g[{e}].txf."), (self.rx[e], f"g[{e}].rxf.")):
                self.fixed += [(i[f + "empty"], bit(q.n == 0)), (i[f + "full"], bit(q.n == FULL)),
                               (i[f + "rdata"], z3.If(q.n == 0, i[f + "rdata"], q.at(0)))]
            self.fixed += [(i[f"g[{e}].core.{r}"], self.core[e][r]) for r in ("pc", "stalled")]
        self.fixed += [(i[f"line_unit.{r}"], self.unit[r]) for r in ("dp_out", "dm_out", "sending", *LN)]
        self.now = put(CHIP.out, self.fixed)
        self.strobe = [{s: i[f"g[{e}].core.{s}"] for s in (*STROBES, *DATA)} for e in range(N)]

    def after(self, *more):
        return self.put(CHIP.nxt, *more)

    def put(self, terms, *more):
        return put(put(terms, self.fixed), [(a, b if z3.is_expr(b) else z3.BitVecVal(b, a.size())) for a, b in more])

    def queues(self, *more):
        names = [f"g[{e}].{k}.{s}" for e in range(N) for k in ("txf", "rxf") for s in ("push", "wdata", "pop", "flush")]
        o = self.put({n: CHIP.out[n] for n in names}, *more)
        res = []
        for k, qs in (("txf", self.tx), ("rxf", self.rx)):
            res.append([])
            for e, q in enumerate(qs):
                f = f"g[{e}].{k}."
                q2 = fifo_step(q, o[f + "push"], o[f + "wdata"], o[f + "pop"])
                q2.n = z3.If(o[f + "flush"] == 1, z3.BitVecVal(0, 5), q2.n)
                res[-1].append(q2)
        return res

    def macros(self, *more):
        """-> (the words of each macro after the edge, the output of each). After a write the output is unknown."""
        o = self.put({f"g[{e}].sram.A_{p.upper()}": CHIP.out[f"g[{e}].sram.A_{p.upper()}"] for e in range(N) for p in PINS},
                     *more)
        done = [macro_step(self.mem[e], self.dout[e], {p: o[f"g[{e}].sram.A_{p.upper()}"] for p in PINS},
                           fresh(f"after_write{e}", 16)) for e in range(N)]
        return [m for m, _ in done], [d for _, d in done]

    def frame(self, *more):
        """-> (the words of the frame memory's macro after the edge, its output). After a write the output is unknown."""
        o = self.put({p: CHIP.out[f"fmem.A_{p.upper()}"] for p in PINS}, *more)
        return frame_step(self.fwords, self.fdout, o, fresh("after_write.f", 16))

    def line(self, *more):
        """-> the registers of the line unit after the edge, with the inputs that the chip gives it."""
        return unit_after(self.unit, self.put({k: CHIP.out[f"line_unit.{k}"] for k in UNIT_PINS}, *more))

    @staticmethod
    def waits(r):
        """The reply of a frame is loaded and its command is still to come, or comes at the next edge."""
        return z3.Or(r["cmd_valid"] == 1, z3.And(z3.UGE(r["host.cnt"], 8), z3.ULE(r["host.cnt"], 23), r["host.latch"] == 0))

    def invariant(self, reg=None, tx=None, rx=None, mem=None, dout=None, pc=None, unit=None):
        """What is true of the chip on every clock after a reset (part `always` proves it)."""
        r, tx, rx = reg or self.reg, tx or self.tx, rx or self.rx
        mem, dout, pc = mem or self.mem, dout or self.dout, pc or self.pc
        cnt, eng, latch, cmd, waits = r["host.cnt"], r["host.eng"], r["host.latch"] == 1, r["cmd_valid"] == 1, self.waits(r)
        inv = {"at most 16 bytes": z3.And([z3.ULE(q.n, FULL) for q in tx + rx]),
               "24 bits counted": z3.ULE(cnt, 24), "a command only at bit 24": z3.Implies(cmd, cnt == 24),
               "the reply only at bit 8": z3.Implies(latch, cnt == 8),
               "no command in the clock of a CLR": z3.And([z3.Implies(r[f"clr[{e}]"] == 1, z3.And(
                   z3.Not(cmd), z3.Or(cnt == 24, cnt == 0))) for e in range(N)]),
               "no command and no reply in the clock after a PEEK": z3.Implies(r["peek_pending"] == 1, z3.And(
                   z3.Not(cmd), z3.Not(latch), z3.Or(cnt == 24, cnt == 0)))}
        inv |= unit_invariant(unit or self.unit)
        # ROUTE changes only by a MEM frame, and a frame has its command before the next one has its reply
        inv["an accepted PUT has no RECORD beside it"] = z3.Implies(
            z3.And(waits, r["accept_put"] == 1), z3.Extract(2, 2, r["mem_record"]) == 0)
        inv["an accepted GET still has its byte"] = z3.Implies(
            z3.And(waits, r["accept_get"] == 1), z3.And(r["mem_head_valid"] == 1, z3.Extract(2, 2, r["mem_feed"]) == 0))
        inv["the head is full or a read is under way, never both"] = z3.Or(r["mem_head_valid"] == 0, r["mem_read_pending"] == 0)
        for e in range(N):
            fed, recorded = r["mem_feed"] == FEED_ON | e, r["mem_record"] == RECORD_ON | e
            # docs/isa-v1.md: "in every clock in which an instruction can execute, instr is the word at pc"
            inv[f"the macro of engine {e} puts out the word at PC while it runs"] = z3.Implies(
                r[f"run[{e}]"] == 1, dout[e] == read(mem[e], pc[e]))
            linked = z3.Or([z3.And(z3.Extract(2, 2, r[f"link[{d}]"]) == 1, z3.Extract(1, 0, r[f"link[{d}]"]) == e)
                            for d in range(N)])
            inv[f"an accepted PUSH still fits, engine {e}"] = z3.Implies(
                z3.And(waits, eng == e, r["accept_push"] == 1),
                z3.And(tx[e].n != FULL, z3.Extract(2, 2, r[f"link[{e}]"]) == 0, z3.Not(fed)))
            inv[f"an accepted POP still has its byte, engine {e}"] = z3.Implies(
                z3.And(waits, eng == e, r["accept_pop"] == 1), z3.And(rx[e].n != 0, z3.Not(linked), z3.Not(recorded)))
        return inv

    def given(self):
        """The invariant, and the facts about the strobes that the part `clear` proves. Without the invariant's
        lines on the output of the macros: only the part `ticks` needs one of them, and states it itself."""
        facts = [c for e in range(N) for c in engine_facts(self.strobe[e], self.tx[e], self.rx[e], {
            k: self.now[f"g[{e}].core.{k}"] for k in LN}).values()]
        quiet = [z3.Implies(self.reg[f"clr[{e}]"] == 1, z3.And([self.strobe[e][s] == 0 for s in STROBES])) for e in range(N)]
        return z3.And([c for n, c in self.invariant().items() if not n.startswith("the macro of engine")] + facts + quiet)

    def model(self, reg=None, tx=None, rx=None, mem=None, dout=None, frame=None, memory=None, unit=None):
        """A model.Chip with the same contents. memory: how much of the frame memory it has (fill_memory())."""
        r, mem = reg or self.reg, mem or self.mem
        c = model.Chip(nengines=N)
        if not whole(c):
            raise SystemExit("model.Pins, model.Line or model.Chip has other fields than this proof knows")
        fill_memory(c.memory, r, *(frame or (self.fwords, self.fdout)), memory)
        fill_line(c.line, unit or self.unit, r["linediv"], r["linecfg"])
        for e, eng in enumerate(c.engines):
            t, x = (tx or self.tx)[e], (rx or self.rx)[e]
            fill(eng, self.core[e], r, e, t.copy(), x.copy(), Memory(mem[e]))
        c.peeked = num(peeked(r, dout or self.dout))
        c.pins.out_r, c.pins.oe_r = num(r["out_r"]), num(r["oe_r"])
        c.pins.s1, c.pins.s2 = num(r["in_s1"]), num(r["in_s2"])
        c.pins.inp = num(z3.Concat(CHIP.inp["uio_in"], CHIP.inp["ui_in"]))
        return c


def whole(c):
    """No field more or less, each engine has its number, its neighbours and the pins of its chip, and the one line
    unit is the chip's, the pins' and engine 0's, and no other engine's."""
    return (set(vars(c)) == {"pins", "engines", "trace", "peeked", "memory", "line"}
            and set(vars(c.pins)) == {"out_r", "oe_r", "inp", "s1", "s2", "line"} and c.pins.line is c.line
            and type(c.line) is model.Line and set(vars(c.line)) == LINE
            and set(vars(c.memory)) == MEMORY and c.memory.engines is c.engines and all(
        set(vars(e)) == KNOWN and e.index == i and e.peers is c.engines and e.pins is c.pins and e.memory is c.memory
        and e.line is (c.line if i == 0 else None) for i, e in enumerate(c.engines)))


def picture(c):
    """Every object that the contents of a model are made of, with its fields as they are now."""
    parts = [c, c.pins, c.memory, c.line, *c.engines] + [part for e in c.engines for part in (e.tx, e.rx, e.mem)]
    parts += [c.memory.mem] * isinstance(c.memory.mem, FrameBytes)
    parts += [e.ff for e in c.engines if isinstance(e.ff, Memory)]
    return [(part, {f: [*v] if isinstance(v, list) else [v] for f, v in vars(part).items()}) for part in parts]


def still(before):
    """Nothing has changed since picture(): the same objects, down to every formula."""
    def same_objects(value, was):
        now = value if isinstance(value, list) else [value]
        return len(now) == len(was) and all(a is b for a, b in zip(now, was))
    return all(vars(part).keys() == was.keys() and all(same_objects(v, was[f]) for f, v in vars(part).items())
               for part, was in before)


def same_chip(c, reg, tx, rx, core, mem, dout, unit, clocks=0, frame=None):
    """Claims: model c has the contents of project.v's registers, of the queues, of the macros, of the engines and of
    the line unit's registers `unit`, and has made so many clocks. Not what a method was meant to do, but everything
    it could have done. The two pin registers are compared; what the pads show of them and of the unit is in the part
    `wiring`. frame: the words and the output of the frame memory's macro, and then the frame memory is compared too."""
    claims = {"out": (term(c.pins.out_r) ^ z3.ZeroExt(W - 16, reg["out_r"])) & EIGHT == 0, "peeked": same(c.peeked, peeked(reg, dout)),
              "oe": same(c.pins.oe_r, reg["oe_r"]), "in_s1": same(c.pins.s1, reg["in_s1"]),
              "in_s2": same(c.pins.s2, reg["in_s2"]), "in": same(c.pins.inp, z3.Concat(CHIP.inp["uio_in"], CHIP.inp["ui_in"])),
              "fields, numbers, neighbours": whole(c) and len(c.engines) == N, "trace": len(c.trace) == clocks}
    for e, eng in enumerate(c.engines):
        claims |= same_config(eng, reg, e, mem[e])
        claims |= {f"{r} {e}": t for r, t in same_core(eng, core[e]).items()}
        claims |= {f"TX FIFO {e}": same_queue(eng.tx, tx[e]), f"RX FIFO {e}": same_queue(eng.rx, rx[e])}
    claims |= same_line(c.line, unit, reg["linediv"], reg["linecfg"])
    return claims | (same_memory(c.memory, reg, *frame) if frame else {})


def wiring(i):
    """Each engine and each FIFO is connected to its own registers of project.v, the host port to inputs 5 to 7,
    output 7 and the read-back register. An engine's instr is the output of its macro, and
    for engine 0 with FALLBACK set the word of its copy at PC bits 4:0. Each macro has the chip's clock, its
    self-test pins at 0 and A_DLY at 1, which is how rtl.py reads IHP's model for the part `macro`. It is always
    enabled, and in every clock it writes or it reads, never both. The frame memory's macro (job 4) has the same
    pins so, and in a clock it writes, reads or does neither; the host port gets the memory's two pointers, and
    the signals mem_status, mem_host_head and pc_sel, whose values the part `status` compares.
    The line unit (job 5) has the chip's clock and reset, ON and LOW of LINECFG, LINEDIV, inputs 8 and 9 as the
    engines read them in this clock, and the three strobes and OSR of engine 0 and of no other engine. Engine 0 has
    the unit's BYTE, WAITS, ENDED and HELD at its four inputs, and engines 1 to 3 have 0 there. And the pads: every
    output but 7 and every direction is what Pins.out and Pins.oe of a model with the same contents give, which is
    the pin registers, and on pins 8 and 9 the unit's levels and direction 1 while it sends."""
    s = Chip()
    n, r, f = s.now, s.reg, f"g[{i}]."
    ones = {"clk": CHIP.inp["clk"], "rst_n": CHIP.inp["rst_n"]}
    if i == N + 1:      # the line unit and the pads. Pins 8 and 9 by the spec's numbers, not isa.py's
        claims = {f"line_unit.{a}": n["line_unit." + a] == b for a, b in {
            **ones, "on": z3.Extract(0, 0, r["linecfg"]), "low_speed": z3.Extract(1, 1, r["linecfg"]), "linediv": r["linediv"],
            "dp": z3.Extract(8, 8, r["in_s2"]), "dm": z3.Extract(9, 9, r["in_s2"]),
            **{k: s.strobe[0][k] for k in ("ln_take", "ln_clear", "ln_send", "ln_wdata")}}.items()}

        def pads():
            c = s.model()
            before = picture(c)
            return c.pins.out, c.pins.oe, still(before)
        return run_paths(pads, s.given(), lambda res: claims | {
            "uo_out[6:0]": z3.Extract(6, 0, n["uo_out"]) == bits(res[0], 7), "reading the pads changes nothing": res[2],
            "uio_out": same(res[0] >> 8, n["uio_out"]), "uio_oe": same(res[1], n["uio_oe"])})
    if i == N:          # the frame memory's macro, and what the host port is given of the memory
        claims = {f"fmem.A_{a}": n["fmem.A_" + a] == b for a, b in {
            "CLK": CHIP.inp["clk"], "MEN": 1, "DLY": 1, "BIST_CLK": 0, "BIST_EN": 0, "BIST_MEN": 0, "BIST_WEN": 0,
            "BIST_REN": 0, "BIST_ADDR": 0, "BIST_DIN": 0, "BIST_BM": 0}.items()}
        claims["fmem writes or reads, never both"] = z3.Or(n["fmem.A_WEN"] == 0, n["fmem.A_REN"] == 0)
        claims |= {f"host.{a}": n[f"host.{a}"] == b for a, b in {
            "mem_status": n["mem_status"], "mem_host_head": n["mem_host_head"], "mem_wp": r["mem_wp"],
            "mem_rp": r["mem_rp"], "pc": n["pc_sel"]}.items()}
        return 1, differ(claims, s.given())
    start = r[f"start[{i}]"]
    claims = {f"core.{a}": n[f + "core." + a] == b for a, b in {
        **ones, "clr": r[f"clr[{i}]"], "start_pc": z3.Extract(7, 0, start), "last": last_word(start),
        "jmppin": r[f"jmppin[{i}]"], "poly": z3.Concat(r[f"polyh[{i}]"], r[f"poly[{i}]"]),
        "out_right": z3.Extract(0, 0, r[f"shift[{i}]"]), "in_right": z3.Extract(1, 1, r[f"shift[{i}]"]),
        "in_pins": r["in_s2"]}.items()}
    word = s.dout[i]
    if i == 0:
        word = z3.If(r["fallback"] == 1, read(copy_words(r), z3.Extract(4, 0, s.pc[0])), word)
    claims["core.instr"] = n[f + "core.instr"] == word
    claims |= {f"core.{k}": n[f + "core." + k] == (s.unit[k] if i == 0 else 0) for k in LN}
    claims |= {f"sram.A_{a}": n[f + "sram.A_" + a] == b for a, b in {
        "CLK": CHIP.inp["clk"], "MEN": 1, "REN": ~n[f + "sram.A_WEN"], "DLY": 1, "BIST_CLK": 0, "BIST_EN": 0, "BIST_MEN": 0, "BIST_WEN": 0, "BIST_REN": 0,
        "BIST_ADDR": 0, "BIST_DIN": 0, "BIST_BM": 0}.items()}
    claims["core.tx_empty"] = (n[f + "core.tx_empty"] == 1) == (s.tx[i].n == 0)
    claims["core.rx_full"] = (n[f + "core.rx_full"] == 1) == (s.rx[i].n == FULL)
    claims["core.tx_rdata"] = z3.Or(s.tx[i].n == 0, n[f + "core.tx_rdata"] == s.tx[i].at(0))
    claims |= {f"{q}.{a}": n[f + q + "." + a] == b for q in ("txf", "rxf") for a, b in {
        **ones, "flush": r[f"clr[{i}]"]}.items()}
    claims["MISO"] = z3.Extract(7, 7, n["uo_out"]) == n["host.miso"]
    claims |= {f"host.{a}": n[f"host.{a}"] == b for a, b in {
        **ones, "cs_n": z3.Extract(isa.HOST_CS, isa.HOST_CS, r["in_s2"]), "sck": z3.Extract(isa.HOST_SCK, isa.HOST_SCK, r["in_s2"]),
        "mosi": z3.Extract(isa.HOST_MOSI, isa.HOST_MOSI, r["in_s2"]), "status": n["status_sel"],
        "rx_head": n["rx_head_sel"], "readback": r["readback"]}.items()}
    return 1, differ(claims, s.given())


def move_facts(moves, link, tx, rx, link_move, link_pop):
    """What a list of link moves [(source, destination)] stands for in the RTL. Part `links` proves it for every
    list that the model makes, part `clock` takes it as given."""
    facts = [link_move == sum(1 << d for _, d in moves), link_pop == sum(1 << s for s, _ in moves)]
    return facts + [z3.And(link[d] == isa.LINK_EN | s, rx[s].n != 0, tx[d].n != FULL) for s, d in moves]


def links(l0, l1):
    """Chip._link_moves() against the link routing of project.v, for any links and any FIFO levels."""
    s = Chip()
    link = [s.reg[f"link[{e}]"] for e in range(N)]
    given = z3.And([z3.ULE(q.n, FULL) for q in s.tx + s.rx] + [
        z3.Extract(2, 2, link[k]) == 0 if v is None else link[k] == v for k, v in ((0, l0), (1, l1))])

    def run():
        c = s.model()
        before = picture(c)
        moves = [(c.engines.index(src), c.engines.index(dst)) for src, dst in c._link_moves()]
        return moves, still(before)

    def claims(result):
        moves, kept = result
        twice = len({a for a, _ in moves}) < len(moves) or len({b for _, b in moves}) < len(moves)
        return {"no engine twice": not twice, "deciding changes nothing": kept, f"moves {moves}": z3.And(
            move_facts(moves, link, s.tx, s.rx, s.now["link_move"], s.now["link_pop"]))}
    return run_paths(run, given, claims)


def every_set_of_moves():
    """Every set in which no source and no destination comes twice, by ascending destination: 209."""
    done = [[]]
    for d in range(N):
        done += [m + [(a, d)] for m in done for a in range(N) if a not in [x for x, _ in m]]
    return done


def clock(part):
    """Chip.clock() with four engines and eight FIFOs, without a host command. Three of its calls are replaced by what
    other parts prove about them. Chip._link_moves() gives each possible list in turn, in every order (part `links`).
    Engine.clock() lets the strobes of the RTL's engine act on the pins and on its own two FIFOs (parts `ticks`
    and `instructions`). Memory.plan() and Memory.clock() let the frame memory's signals act on the FIFOs (part
    `frame`, which has the memory's own registers and bytes). Line.clock(), with what engine 0's RECV and SEND left
    for it, makes of the unit what usb_line.v makes of it with the strobes of the RTL's engine 0 (parts `line` and
    `instructions`). Then clr() for the engines with clr = 1 (part `clear`)."""
    count, bad = 0, []
    for moves in every_set_of_moves()[part::32]:
        n, b = one_clock(moves)
        count += n
        bad += b
        if bad:
            break
    return count, bad


def engine_step(c, e, strobe):
    """In place of Engine.clock(): what the strobes of the RTL's engine say it does to the pins and its FIFOs."""
    p, we, oe_we, no = c.pins, strobe["out_we"] & EIGHT, strobe["oe_we"], z3.BitVecVal(0, 1)
    p.out_r = num((bits(p.out_r, 16) & ~we) | (strobe["out_wdata"] & we))
    p.oe_r = num((bits(p.oe_r, 8) & ~z3.Extract(15, 8, oe_we)) | z3.Extract(15, 8, strobe["oe_wdata"] & oe_we))
    e.tx = fifo_step(e.tx, no, strobe["rx_wdata"], strobe["tx_pop"])
    e.rx = fifo_step(e.rx, strobe["rx_push"], strobe["rx_wdata"], no)
    e.rx_ovf = Bool(z3.Or(e.rx_ovf.c, strobe["rx_drop"] == 1))


def line_step(c, s, inp, was, given):
    """In place of Line.clock(), and of what engine 0's RECV and SEND left for it: what usb_line.v does at this edge,
    with the model's own LINEDIV, LINECFG and inputs, and with the strobes of the RTL's engine 0 as the calls of
    recv() and send(). The part `line` shows that Line.clock() does that, for a SEND that comes only while HOLD is
    free; that this is so here is checked on the spot, and so is that nothing has touched the unit in this clock."""
    line, st = c.line, s.strobe[0]
    assert unchanged(line, was), "the unit was changed before its part of the clock"
    assert not differ({"a SEND while a byte is held": z3.Or(st["ln_send"] == 0, s.unit["ln_held"] == 0)}, given)
    cfg, div, pins = bits(line.cfg, 2), bits(line.div, 16), bits(inp, 16)
    fill_line(line, unit_after(s.unit, dict(
        rst_n=1, on=z3.Extract(0, 0, cfg), low_speed=z3.Extract(1, 1, cfg), linediv=div, dp=z3.Extract(8, 8, pins),
        dm=z3.Extract(9, 9, pins), **{k: st[k] for k in ("ln_take", "ln_clear", "ln_send", "ln_wdata")})), div, cfg)


def memory_step(c, s, given, *known):
    """In place of Memory.clock(): what the signals of project.v say the frame memory does to the FIFOs in this clock.
    The part `frame` shows that Memory.plan() and Memory.clock() do that, to any FIFO in which a byte that is recorded
    is still the oldest and a byte that is fed still fits; that this is so here, after the engines and the links,
    is checked on the spot."""
    o = s.put({f"{k}{e}": CHIP.out[f"g[{e}].{k}"] for e in range(N) for k in ("record_pop", "feed_push")}, *known)
    still_there = {}
    for e, eng in enumerate(c.engines):
        still_there[f"RX FIFO {e}"] = z3.Implies(o[f"record_pop{e}"] == 1, z3.And(eng.rx.n != 0, eng.rx.at(0) == s.rx[e].at(0)))
        still_there[f"TX FIFO {e}"] = z3.Implies(o[f"feed_push{e}"] == 1, eng.tx.n != FULL)
    assert not differ(still_there, given), "the memory does not find the byte or the room that it saw before the clock"
    no = z3.BitVecVal(0, 1)
    for e, eng in enumerate(c.engines):
        eng.rx = fifo_step(eng.rx, no, s.reg["mem_head"], o[f"record_pop{e}"])
        eng.tx = fifo_step(eng.tx, o[f"feed_push{e}"], s.reg["mem_head"], no)


def one_clock(moves):
    s = Chip((CHIP.inp["rst_n"], 1), (CHIP.reg["cmd_valid"], 0))
    link = [s.reg[f"link[{e}]"] for e in range(N)]
    facts = move_facts(moves, link, s.tx, s.rx, s.now["link_move"], s.now["link_pop"])
    given = z3.And(s.given(), s.reg["cmd_valid"] == 0, *facts)
    known = [(s.now["link_move"], z3.BitVecVal(sum(1 << d for _, d in moves), N)),
             (s.now["link_pop"], z3.BitVecVal(sum(1 << a for a, _ in moves), N))]
    known += [(link[d], z3.BitVecVal(isa.LINK_EN | a, 3)) for a, d in moves]
    after, (tx, rx), (mem, dout), unit = s.after(*known), s.queues(*known), s.macros(*known), s.line(*known)
    reg = s.reg | {f"link[{d}]": z3.BitVecVal(isa.LINK_EN | a, 3) for a, d in moves}

    def run(moves=moves):
        c = s.model(reg)
        order, plan, m, was = [], object(), c.memory, dict(vars(c.line))

        def unit_clock(inp):
            del c.line.clock
            order.append(("line", inp))
            line_step(c, s, inp, was, given)
        c.line.clock = unit_clock
        c._link_moves = lambda: order.append("moves") or [(c.engines[a], c.engines[d]) for a, d in moves]
        m.plan = lambda: order.append("plan") or plan
        m.clock = lambda p: order.append("memory" if p is plan else "another plan") or memory_step(c, s, given, *known)
        for e in c.engines:
            e.clock = lambda inp, e=e: order.append((e.index, inp)) or engine_step(c, e, s.strobe[e.index])
        c.clock()
        assert [x if isinstance(x, str) else x[0] for x in order] == ["moves", "plan", *range(N), "memory", "line"], \
            "not the moves, the memory's plan, each engine once, then the memory and then the line unit"
        assert not differ({str(e): same(inp, s.reg["in_s2"]) for e, inp in order[2:-2] + order[-1:]}), \
            "an engine or the unit gets other inputs"
        del c._link_moves, m.plan, m.clock
        assert all(isinstance(v, Forbidden) for f, v in vars(m).items() if f != "engines"), "Chip.clock() sets a field of the memory"
        for e in c.engines:
            del e.clock
            gone = s.reg[f"clr[{e.index}]"] == 1
            for q in (e.tx, e.rx):
                q.n = z3.If(gone, z3.BitVecVal(0, 5), q.n)
            e.rx_ovf = Bool(z3.And(z3.Not(gone), e.rx_ovf.c))
        return c, (c.pins.out, c.pins.oe)

    def claims(result):  # what the engines themselves do is in other parts: here their registers and dividers stay as they are
        c, pads = result
        cl = same_chip(c, after | {f"g[{e}].divcnt": s.reg[f"g[{e}].divcnt"] for e in range(N)}, tx, rx, s.core,
                       mem, dout, unit, clocks=1)
        cl["trace of the pins"] = z3.And([term(a) == term(b) for a, b in zip(c.trace[0], pads, strict=True)])
        cl |= {f"clr[{e}]": after[f"clr[{e}]"] == 0 for e in range(N)}
        return cl
    n, bad = run_paths(run, given, claims)
    if bad:
        return n, bad
    # the other orders of the list: the model gets the same contents, down to the same formulas
    first = contents(next(explore(run, given))[1][0])
    for other in list(permutations(moves))[1:]:
        for _, (c, _) in explore(lambda: run(other), given):
            n += 1
            if not all(a.eq(b) for a, b in zip(contents(c), first, strict=True)):
                bad += [f"moves in the order {other} give another result"]
    return n, bad


def contents(c, n=N):
    """The formulas of what a clock can change in a model, for its first n engines."""
    p = c.pins
    return [term(v) for v in (p.out_r, p.oe_r, p.s1, p.s2, p.inp)] + [t for e in c.engines[:n] for t in (
        *e.tx.places, e.tx.first, e.tx.n, *e.rx.places, e.rx.first, e.rx.n, e.rx_ovf.c)]


def frame(rec, feed):
    """Memory.plan() and Memory.clock() against the frame memory of project.v in a clock without a host command:
    its pointers, BEGIN, END, ROUTE, the head and the read under way after the edge, its bytes, and what it does to
    the FIFOs. rec, feed: the engine that RECORD and FEED name, or None while they are off.
    plan() sees the chip as it is before the clock. clock() then finds FIFOs that the engines and the links have
    used: here they are any FIFOs, with any bytes, in which a byte that is recorded is still the oldest and a byte
    that is fed still fits (the part `clock` checks that they are such). To them clock() does nothing but take the
    oldest byte where project.v's record_pop says so, and append the head byte where feed_push says so; the part
    `clock` has what that makes of the FIFOs."""
    i, r = CHIP.inp, CHIP.reg
    s = Chip((i["rst_n"], 1), (r["cmd_valid"], 0))
    after, (words, fdout) = s.after(), s.frame()
    pop, push = ([s.now[f"g[{e}].{k}"] for e in range(N)] for k in ("record_pop", "feed_push"))
    mtx, mrx = ([queue(f"later.{k}{e}") for e in range(N)] for k in ("tx", "rx"))
    given = [s.given(), r["cmd_valid"] == 0] + [z3.ULE(q.n, FULL) for q in mtx + mrx]
    given += [z3.Extract(2, 2, r["mem_record"]) == 0 if rec is None else r["mem_record"] == RECORD_ON | rec,
              z3.Extract(2, 2, r["mem_feed"]) == 0 if feed is None else r["mem_feed"] == FEED_ON | feed]
    for e in range(N):
        given += [z3.Implies(pop[e] == 1, z3.And(mrx[e].n != 0, mrx[e].at(0) == s.rx[e].at(0))),
                  z3.Implies(push[e] == 1, mtx[e].n != FULL)]

    def run():
        c = s.model(memory="all")
        m, before = c.memory, picture(c)
        plan = m.plan()
        kept = still(before) and isinstance(plan, tuple) and all(isinstance(x, (bool, Bool)) for x in plan)
        for e, eng in enumerate(c.engines):
            eng.tx, eng.rx = mtx[e].copy(), mrx[e].copy()
        others = [(x, dict(vars(x))) for x in (c, c.pins, *c.engines)]
        m.clock(plan)
        return c, plan, kept and all(unchanged(x, was) for x, was in others)

    def claims(result):
        c, plan, kept = result
        cl = same_memory(c.memory, after, words, fdout)
        cl["plan"] = z3.And(same(plan[0], s.now["record_move"]), same(plan[1], s.now["feed_move"]))
        cl["nothing else changes"] = kept
        for e, eng in enumerate(c.engines):
            took, gave = eng.rx.asked, eng.tx.asked
            cl[f"RX FIFO {e}"] = z3.BoolVal(took == [("popleft", None)]) == (pop[e] == 1) if len(took) <= 1 else False
            cl[f"TX FIFO {e}"] = push[e] == 0 if not gave else z3.And(push[e] == 1, gave[0][1] == r["mem_head"]) if (
                len(gave) == 1 and gave[0][0] == "append") else False
            cl[f"the FIFOs of engine {e} are used for nothing else"] = played(eng.tx, mtx[e]) and played(eng.rx, mrx[e])
        return cl
    return run_paths(run, z3.And(given), claims)


def commands(eng, cmd, reg):
    """One host command, applied to the chip as the parts `clock` and `frame` leave it: the same as the RTL, which
    does the step and the command at one edge. reg: the config register or the MEM register, or None for a command
    that has no use for these bits. A PROG word is in the macro's list after the edge, and for engine 0 below word 32
    in the copy too. After a PEEK the model's `peeked` is the word that the macro has on its output, on its way to
    the read-back register. A MEM frame is Memory.command() with what the reply's latch said of a PUT or a GET, and
    the byte of a GET is the head byte of before the edge. No other command changes anything of the frame memory,
    and of the memory a PUSH or a POP reads ROUTE alone. LINEDIV and LINECFG are written by CFG2 registers 1 and 2 of
    engine 0 and by nothing else, and the line unit's own registers after the edge are the same with any command as
    with none: "the unit at that command edge still uses the old value" (docs/isa-v1.md, "Line unit")."""
    i, r = CHIP.inp, CHIP.reg
    word = z3.Concat(z3.BitVecVal(cmd, 3), z3.BitVecVal(eng, 2), fresh("reg", 3) if reg is None else z3.BitVecVal(reg, 3),
                     fresh("data", 16))
    s = Chip((i["rst_n"], 1), (r["host.sh_in"], word), (r["host.eng"], eng))
    data = z3.Extract(15, 0, word)
    given = z3.And(s.given(), r["cmd_valid"] == 1, r["host.eng"] == eng, r["host.sh_in"] == word)
    no, yes = (r["cmd_valid"], 0), (r["cmd_valid"], 1)
    middle, (mtx, mrx), (mmem, mdout), mframe, munit = s.after(no), s.queues(no), s.macros(no), s.frame(no), s.line(no)
    after, (tx, rx), (mem, dout), fr, unit = s.after(yes), s.queues(yes), s.macros(yes), s.frame(yes), s.line(yes)
    uses = "all" if cmd == isa.CMD_MEM else "route" if cmd in (isa.CMD_PUSH, isa.CMD_POP) else None
    ctrl = cmd == isa.CMD_CFG and reg == isa.CFG["CTRL"]
    clr = z3.Extract(1, 1, data) if ctrl else z3.BitVecVal(0, 1)
    drop = s.strobe[eng]["rx_drop"]

    def run():
        c = s.model(middle, mtx, mrx, mmem, mdout, mframe, uses, munit)
        e, ok, m = c.engines[eng], True, c.memory
        was = dict(vars(m))
        if cmd == isa.CMD_MEM:                      # rule 2
            others = picture(c)[:2] + picture(c)[3:]
            if reg == 0:                            # PUT and GET by the RTL's numbers, as RECORD_ON above
                said = decide(r["accept_put"] == 1)
                ok = m.command(reg, num(data), said) is said
            elif reg == 1:
                said = decide(r["accept_get"] == 1)
                ok = m.command(reg, num(data), said)
                ok = same(ok, r["mem_head"]) if said and ok is not None else ok is None and not said
            else:
                ok = m.command(reg, num(data)) is None
            return c, z3.And(ok, still([x for x in others if x[0] is not m.mem]))
        if cmd == isa.CMD_PROG:
            e.host_prog(num(data))
        elif cmd == isa.CMD_PEEK:
            c.peek(eng)
        elif cmd == isa.CMD_CFG2:
            e.host_cfg2(reg, num(data))
        elif ctrl:                                  # rule 3
            v = data & ~isa.CTRL_CLR
            e.host_cfg(reg, num(z3.If(drop == 1, v & ~isa.CTRL_CLR_OVF, v)))
        elif cmd == isa.CMD_CFG:
            e.host_cfg(reg, num(data))
        elif cmd == isa.CMD_PUSH and decide(r["accept_push"] == 1):         # rule 2
            ok = e.push(num(data)) is True
        elif cmd == isa.CMD_POP and decide(r["accept_pop"] == 1):
            ok = e.pop()
            ok = ok is not None and same(ok, s.rx[eng].at(0))
        return c, z3.And(ok, unchanged(m, was))

    def claims(result):
        c, ok = result
        cl = same_chip(c, after, tx, rx, s.core, mem, dout, unit, frame=fr if uses == "all" else None)
        cl["the model takes the command"] = ok
        if uses != "all":                           # the frame memory is as without the command
            k = fresh("any_word", 12)
            cl |= {f"{n} stays": after[n] == middle[n] for n in MEMREG}
            cl["the bytes stay"] = z3.And(z3.Select(fr[0], k) == z3.Select(mframe[0], k), fr[1] == mframe[1])
        cl |= {f"clr[{e}]": after[f"clr[{e}]"] == (clr if e == eng else 0) for e in range(N)}
        return cl
    return run_paths(run, given, claims)


HOST_RESET = {"host.sck_d": 0, "host.sh_in": 0, "host.sh_out": isa.HOST_ID << 16, "host.cnt": 0, "host.eng": 0, "host.latch": 0,
              "cmd_valid": 0, "accept_push": 0, "accept_pop": 0, "accept_put": 0, "accept_get": 0}     # the start of a frame


def reset(rec):
    """One clock with rst_n low, whatever the registers held before, for example at power-up: the chip is a new
    Chip(4) with the old program memories and engine 0's old copy, and in them the word of a PROG command whose
    edge this is. The host port is at the start of a frame, the read-back register is 0 and FALLBACK is off. LINEDIV
    and LINECFG are 0 and the line unit is a new Line. No
    register is left out but the bytes in the FIFOs, which are empty. The frame memory is a new one that keeps its
    bytes, and among them is the byte that was due at this edge, at the old WP (rule 4). rec: the engine that RECORD
    named before the edge, or None; the job for None has all the rest. Rule 4 asks Memory.plan() whether a byte
    is recorded. Here the memory has no head, no read under way and no engine to feed: that half of plan() comes
    after the other and plays no part in it, and the part `frame` shows that plan() changes nothing."""
    s = Chip((CHIP.inp["rst_n"], 0))
    after, r, bad = s.after(), s.reg, []
    mem, dout = s.macros()
    core = put(ENGINE.nxt, [(ENGINE.inp["rst_n"], z3.BitVecVal(0, 1))])
    new, old = model.Chip(nengines=N), s.model()
    claims = {"out": same(new.pins.out_r, after["out_r"]), "oe": same(new.pins.oe_r, after["oe_r"]),
              "in_s1": same(new.pins.s1, after["in_s1"]), "in_s2": same(new.pins.s2, after["in_s2"])}
    claims |= same_line(new.line, s.line(), after["linediv"], after["linecfg"]) | {"a whole new chip": whole(new)}
    claims |= {n: after[n] == v for n, v in HOST_RESET.items()}
    claims |= {"peeked": same(new.peeked, peeked(after, dout)), "readback": after["readback"] == 0,
               "no word on its way": z3.And(after["peek_pending"] == 0, after["peek_engine"] == 0)}
    for e, eng in enumerate(new.engines):
        prog = z3.And(r["cmd_valid"] == 1, z3.Extract(23, 21, r["host.sh_in"]) == isa.CMD_PROG, r["host.eng"] == e)

        def run(e=e):
            m = old.engines[e]
            m.mem, m.ptr = Memory(s.mem[e]), num(r[f"ptr[{e}]"])
            if e == 0:
                m.ff = Memory(copy_words(r))
            if decide(prog):
                m.host_prog(num(z3.Extract(15, 0, r["host.sh_in"])))
            return m.mem, m.ff
        bad += run_paths(run, TRUE, lambda res, e=e: same_words(f"mem[{e}]", res[0].words, mem[e]) | (
            same_words("copy", res[1].words, copy_words(after)) if e == 0 else {}))[1]
        eng.mem = Memory(mem[e])
        if e == 0:
            eng.ff = Memory(copy_words(after))
        claims |= same_config(eng, after, e, mem[e])
        claims |= {f"{a} {e}": c for a, c in same_core(eng, core).items()}
        claims[f"clr[{e}]"] = after[f"clr[{e}]"] == 0
        claims[f"FIFOs {e}"] = len(eng.tx) == 0 and len(eng.rx) == 0        # part `fifo`: a reset empties the RTL's
    sh = r["host.sh_in"]
    put_due = z3.And(r["cmd_valid"] == 1, z3.Extract(23, 21, sh) == 7, z3.Extract(18, 16, sh) == 0,
                     r["accept_put"] == 1)           # an accepted PUT, by the RTL's numbers

    def frame_memory():
        m = s.model(memory="bytes").memory
        m._dst = lambda: None
        byte = m._src().rx[0] if m.plan()[0] else num(z3.Extract(7, 0, sh)) if decide(put_due) else None
        if byte is not None:
            m.mem[m.wp] = byte
        c = model.Chip(nengines=N)
        c.memory.mem = m.mem
        return c.memory
    route = z3.Extract(2, 2, r["mem_record"]) == 0 if rec is None else r["mem_record"] == RECORD_ON | rec
    n, b = run_paths(frame_memory, z3.And([route] + [z3.ULE(q.n, FULL) for q in s.tx + s.rx]),
                     lambda m: same_memory(m, after, *s.frame()))
    if rec is not None:                 # the rest does not depend on ROUTE: once
        return n, b
    return N + 1 + n, bad + b + differ(claims)


def always(rst_n):
    """The invariant of class Chip: true after a reset clock, and kept by every clock. Also: from the clock that
    loads a reply to the one of its POP the oldest byte stays, so the byte the host reads is the one that pop()
    gives, and in the same way the head byte of the frame memory stays for its GET. And a divider never passes its end, and so never wraps, unless a host lowers CLKDIV while the engine
    runs. Part of the invariant is that the macro of an engine that runs has the word at PC on its output: an
    engine that runs after the edge was not written and not read back at it, so its macro read at fetch."""
    s = Chip((CHIP.inp["rst_n"], rst_n))
    after, (tx, rx), (mem, dout) = s.after(), s.queues(), s.macros()
    if not rst_n:                                       # part `fifo`: a reset empties a FIFO
        tx, rx = ([Queue(q.places, q.first, z3.BitVecVal(0, 5)) for q in qs] for qs in (tx, rx))
        given = TRUE
    else:
        given = s.given()
    bad = []
    for name, c in s.invariant(after, tx, rx, mem, dout, s.fetch, s.line()).items():      # fetch: the PC after the edge
        bad += differ({name: c}, given)
    r = s.reg
    bad += differ({"the head byte of the frame memory waits for its GET": z3.Implies(
        z3.And(s.waits(after), after["accept_get"] == 1),
        z3.And(r["mem_head_valid"] == 1, after["mem_head"] == r["mem_head"]))}, given)
    for e in range(N):
        bad += differ({f"the oldest byte of engine {e} waits for its POP": z3.Implies(
            z3.And(s.waits(after), after["host.eng"] == e, after["accept_pop"] == 1),
            z3.And(s.rx[e].n != 0, rx[e].at(0) == s.rx[e].at(0)))}, given)
        last = lambda d: z3.If(z3.ULE(d, 1), z3.BitVecVal(0, 16), d - 1)      # noqa: E731
        div, cnt = f"clkdiv[{e}]", f"g[{e}].divcnt"
        lowered = z3.And(r[f"run[{e}]"] == 1, z3.ULT(after[div], r[div]))
        bad += differ({f"the divider of engine {e} stays in its period": z3.ULE(after[cnt], last(after[div]))},
                      z3.And(given, z3.ULE(r[cnt], last(r[div])), z3.Not(lowered)))
    return 1, bad


class Named:
    """In place of the frame memory where Engine.status() asks it whether FEED or RECORD names the engine: two
    unknown flags, and nothing else: it has no other field, and none can be set."""
    __slots__ = ("engine", "fed", "recorded")

    def __init__(self, engine, fed, recorded):
        self.engine, self.fed, self.recorded = engine, fed, recorded

    def feeds(self, engine):
        assert engine is self.engine
        return Bool(self.fed)

    def records(self, engine):
        assert engine is self.engine
        return Bool(self.recorded)


def status(e, what):
    """Engine.status() against the status byte of project.v, and the reply that the host port loads: status, head
    and the two accept flags of the engine it addresses. In a frame of command 5 (PEEK) the 16 bits of the reply
    are the model's `peeked` instead, whatever the engine.
      status  That, with two flags in place of the frame memory: whether FEED names this engine, and RECORD.
      route   Memory.feeds() and Memory.records() give these flags: EN of the ROUTE field and this engine's number.
      memory  In a frame of command 7 (MEM) the reply is what Memory.reply() gives for the frame's reg, and the
              flags for a PUT and a GET are Memory.mstat()'s, in every frame. Here Engine.status() is the status
              byte of project.v, which the job `status` shows it to be."""
    s = Chip((CHIP.inp["rst_n"], 1), (CHIP.reg["host.eng"], e))
    after, r = s.after(), s.reg
    loads = z3.And(r["host.latch"] == 1, s.now["host.cs_n"] == 0)
    peek = z3.Extract(7, 5, r["host.sh_in"]) == isa.CMD_PEEK        # the frame's first three bits, at its eighth
    memf, mreg = z3.Extract(7, 5, r["host.sh_in"]) == isa.CMD_MEM, z3.Extract(2, 0, r["host.sh_in"])
    reply = z3.Extract(22, 7, after["host.sh_out"])
    given = [r["host.eng"] == e, s.invariant()["no command and no reply in the clock after a PEEK"]]
    given = z3.And(given + [z3.ULE(q.n, FULL) for q in s.tx + s.rx])

    def of_memory():
        c = s.model(memory="all")
        c.engines[e].status = lambda: num(z3.Extract(8 * e + 7, 8 * e, s.now["status"]))
        before = picture(c)
        return c.memory.reply(e), c.memory.mstat(), still(before)
    fed, recorded = r["mem_feed"] == FEED_ON | e, r["mem_record"] == RECORD_ON | e

    def of_route():
        c = s.model(memory="route")
        before = picture(c)
        return c.memory.feeds(c.engines[e]), c.memory.records(c.engines[e]), still(before)
    if what == "route":
        return run_paths(of_route, given, lambda res: {"FEED names it": z3.BoolVal(res[0] is True) == fed, "asking changes nothing": res[2],
                                                       "RECORD names it": z3.BoolVal(res[1] is True) == recorded,
                                                       "yes or no": all(isinstance(x, bool) for x in res[:2])})
    if what == "memory":
        return run_paths(of_memory, given, lambda res: {
            **{f"reply of a MEM frame, reg {k}": z3.Implies(z3.And(loads, memf, mreg == k), same(res[0][k], reply)) for k in range(8)},
            "the MEM replies": sorted(res[0]) == list(range(8)), "reading it changes nothing": res[2],
            "accept_put": z3.Implies(loads, (after["accept_put"] == 1) == z3.BoolVal(not res[1] & isa.MS_FULL)),
            "accept_get": z3.Implies(loads, (after["accept_get"] == 1) == z3.BoolVal(bool(res[1] & isa.MS_VALID)))})

    def run():
        c = s.model()
        c.engines[e].memory = Named(c.engines[e], fed, recorded)
        before = picture(c)
        st = c.engines[e].status()
        return st, still(before), (c.engines[e].rx[0] if st & isa.ST_RX_VALID else 0), c.peeked

    def claims(result):
        st, kept, head, word = result
        return {"reading it changes nothing": kept, "status": same(st, z3.Extract(8 * e + 7, 8 * e, s.now["status"])),
                "status_sel": same(st, s.now["status_sel"]), "rx_head_sel": same(head, s.now["rx_head_sel"]),
                "reply": z3.Implies(z3.And(loads, z3.Not(peek), z3.Not(memf)), reply == z3.Concat(bits(st, 8), bits(head, 8))),
                "reply of a PEEK frame": z3.Implies(z3.And(loads, peek), same(word, reply)),
                "accept_push": z3.Implies(loads, (after["accept_push"] == 1) == z3.BoolVal(not st & isa.ST_TX_FULL)),
                "accept_pop": z3.Implies(loads, (after["accept_pop"] == 1) == z3.BoolVal(bool(st & isa.ST_RX_VALID)))}
    return run_paths(run, given, claims)


def apart(what, e=None):
    """Four statements about the RTL alone, each for every content of the chip and every input in one clock
    (docs/isa-v1.md, "Reading the program memory back" and "Engine 0 without its macro"). Each puts two chips side
    by side that differ in one thing, and compares every register after the edge, every input of every engine,
    FIFO and macro (the frame memory's too) and of the line unit in this clock, and every output pin. No register and no such input is left out: they are
    taken from the list that Yosys gives.
      peek      A PEEK frame to engine e while it runs, against no command at all: nothing differs. So a PEEK never
                changes what a running engine executes: its macro still reads at fetch, nothing is written, PTR and
                the read-back register stay.
      fallback  FALLBACK is set, and the macro of engine 0 puts out one word or another: nothing differs but the
                read-back register after the edge, and that only while peek_pending is set and peek_engine is 0,
                which is the clock after a PEEK of engine 0 (part `commands`). So in fallback nothing of engine 0
                depends on its macro's output.
      readback  The read-back register holds one word or another: nothing differs but the register itself, where it
                is not taken over, and the reply that the host port loads in a frame of command 5.
      reply     The host port's reply register (sh_out) holds one value or another: nothing differs but that
                register after the edge and MISO, output 7, in this clock.
    After `peek` the two chips are the same in every register. After the others they differ at most in the
    read-back register and in the reply register, and `readback` and `reply` say what that can change in the
    next clock: the same two registers and MISO. So the three hold for every later clock too."""
    i, r = CHIP.inp, CHIP.reg
    inside = re.compile(r"g\[\d\]\.(core|txf|rxf|sram)\.|fmem\.|line_unit\.")
    seen = {f"in this clock: {n}": t for n, t in CHIP.out.items() if inside.match(n) or n in ("uo_out", "uio_out", "uio_oe")}
    seen |= {f"after the edge: {n}": t for n, t in CHIP.nxt.items()}
    need = ("core.instr", "core.tick", "core.clr", "core.start_pc", "core.last", "core.in_pins", "txf.push", "txf.wdata",
            "txf.flush", "rxf.pop", "sram.A_ADDR", "sram.A_WEN", "sram.A_REN", "sram.A_MEN", "sram.A_DIN", "sram.A_BM")
    if not all(f"in this clock: g[{k}].{n}" in seen for k in range(N) for n in need) or not all(
            f"in this clock: fmem.A_{n}" in seen for n in ("ADDR", "WEN", "REN", "MEN", "DIN", "BM")) or not all(
            f"in this clock: line_unit.{n}" in seen for n in UNIT_PINS) or not all(
            f"in this clock: g[{k}].core.{n}" in seen for k in range(N) for n in LN):
        raise SystemExit("the list of what to compare is not what this part expects")

    def two(common, one, other):
        """The two chips' signals, and the claim for each that it is the same in both."""
        fix = [(a, b if z3.is_expr(b) else z3.BitVecVal(b, a.size())) for a, b in common]
        a, b = put(seen, fix + [one]), put(seen, fix + [other])
        return a, b, {n: a[n] == b[n] for n in seen}

    def but(claims, *regs):
        """Without the claims for these registers after the edge, under each of their names."""
        return {n: c for n, c in claims.items() if not any(
            n == f"after the edge: {x}" for x in r if any(r[x] is r[g] for g in regs))}

    if what == "peek":
        frame = z3.Concat(z3.BitVecVal(isa.CMD_PEEK, 3), z3.BitVecVal(e, 2), fresh("reg", 3), fresh("data", 16))
        _, _, claims = two([(r["host.sh_in"], frame), (r["host.eng"], e), (r[f"run[{e}]"], 1)],
                           (r["cmd_valid"], z3.BitVecVal(1, 1)), (r["cmd_valid"], z3.BitVecVal(0, 1)))
        return 1, differ(claims)
    if what == "fallback":
        a, b, claims = two([(r["fallback"], 1)], (i["g[0].sram.A_DOUT"], fresh("one_word", 16)),
                           (i["g[0].sram.A_DOUT"], fresh("another_word", 16)))
        taken = z3.And(r["peek_pending"] == 1, r["peek_engine"] == 0)
        word = "after the edge: readback"
        return 1, differ(but(claims, "readback") | {"the read-back register": z3.Or(taken, a[word] == b[word])})
    if what == "reply":
        sh, pins = r["host.sh_out"], "in this clock: uo_out"
        a, b, claims = two([], (sh, fresh("one_reply", sh.size())), (sh, fresh("another_reply", sh.size())))
        claims = {n: c for n, c in but(claims, "host.sh_out").items() if n != pins}
        return 1, differ(claims | {"the output pins but MISO": z3.Extract(6, 0, a[pins]) == z3.Extract(6, 0, b[pins])})
    a, b, claims = two([], (r["readback"], fresh("one_word", 16)), (r["readback"], fresh("another_word", 16)))
    loads = z3.And(r["host.latch"] == 1, CHIP.out["host.cs_n"] == 0, z3.Extract(7, 5, r["host.sh_in"]) == isa.CMD_PEEK)
    word, reply = "after the edge: readback", "after the edge: host.sh_out"
    return 1, differ(but(claims, "readback", "host.sh_out") | {
        "the register is taken over after a PEEK": z3.Or(r["peek_pending"] == 0, a[word] == b[word]),
        "the reply of another frame": z3.Or(loads, a[reply] == b[reply])})


class AtLeast(Forbidden):
    """Every number from `least` up, for the two things that class Host does with one."""

    def __init__(self, least):
        vars(self)["least"] = least

    def __ge__(self, n):
        return True if n <= self.least else _used()

    def __rmod__(self, n):
        return n if 0 <= n < self.least else _used()


class Bytes(Forbidden):
    """In place of the deque Host.tx and of the list Host.rx: bytes in their order, any number of them, of which only the
    oldest is known, or none. It does what Host asks of it and writes that down."""

    def __init__(self, oldest=None):
        vars(self).update(oldest=oldest, asked=[])

    def __bool__(self):
        return _used() if self.asked else self.oldest is not None       # nobody knows whether more are behind the oldest

    def popleft(self):
        self.asked.append("popleft")
        return self.oldest

    def append(self, byte):
        self.asked.append(("append", byte))

    def extend(self, data):
        self.asked.append(("extend", data))


FRAME = 4 + 23 * 8 + 4 + 4      # docs/isa-v0.md, "Timing at the pins": CS low before the first rise, 23 SCK periods, CS low
                                # after the last one, CS high


def frame_on_pins():
    """One such frame on the pins of the RTL, from any contents after 4 clocks of rest: the formulas of the registers that
    it depends on, clock by clock, with everything but CS and SCK unknown. It starts and ends with the port at rest,
    and at rest it stays there, so any number of frames with any idle time between them are like this one.
    -> (the clocks at whose edge a reply is loaded, those at whose edge a command is carried out, what is wrong)"""
    i, r, serial = CHIP.inp, CHIP.reg, iter(range(1 << 20))
    names, lines = ("in_s1", "in_s2", "host.sck_d", "host.cnt", "host.latch", "cmd_valid"), 1 << isa.HOST_CS | 1 << isa.HOST_SCK

    def levels(cs, sck, width):
        return fresh(f"any{next(serial)}", width) & ~lines | cs << isa.HOST_CS | sck << isa.HOST_SCK

    def edge(now, cs, sck):
        at = [(r[n], v) for n, v in now.items()] + [(i["rst_n"], z3.BitVecVal(1, 1)), (i["ui_in"], levels(cs, sck, 8))]
        return {n: z3.simplify(z3.substitute(CHIP.nxt[n], *at)) for n in names}

    def rests(now):
        return all(z3.is_true(z3.simplify(v & lines == 1 << isa.HOST_CS if n[:4] == "in_s" else v == 0)) for n, v in now.items())

    now, bad = {n: r[n] for n in names}, []
    for _ in range(4):
        now = edge(now, 1, 0)
    rest = {n: levels(1, 0, 16) if n[:4] == "in_s" else z3.BitVecVal(0, r[n].size()) for n in names}
    if not (rests(now) and rests(rest) and rests(edge(rest, 1, 0))):
        bad.append("4 clocks with CS high and SCK low do not bring the port to rest, or it does not stay there")
    loads, commands, now = [], [], rest
    for t in range(FRAME):
        loads += [t] * now["host.latch"].as_long()
        commands += [t] * now["cmd_valid"].as_long()
        now = edge(now, int(t >= FRAME - 4), int(4 <= t < FRAME - 4 and (t - 4) % 8 < 4))
    if not rests(now) or len(loads) != 1 or len(commands) != 1:
        bad.append(f"a frame loads a reply at {loads}, gives a command at {commands}, ends at rest: {rests(now)}")
    return loads, commands, bad


def host(what, *how):
    """Class Host of the model against the pins, for frames of any length from the fastest one on, any number of them, and
    any number of bytes that wait for their PUSH. The chip has to load each reply at the edge before which Host calls
    status(), and carry out each command at the edge after which Host calls push() or pop(), and Host may do that only if
    the status byte allows it (rule 2).
      pins    What the RTL does in a frame. And send() puts its bytes behind those that wait.
      frame   What Host does in the clocks 0 to FRAME - 2 of a frame, for any status byte.
      idle    From there to the end of the frame, however long it is, Host only counts."""
    loads, commands, bad = frame_on_pins()
    if what == "pins":
        h, data = model.Host(SimpleNamespace(engines=[Forbidden()])), (object(), object())
        h.tx = Bytes()
        h.send(*data)
        return 1, bad + ["send() does not put its bytes behind the others"] * (h.tx.asked != [("extend", data)]) + [
            f"Host allows a frame of {model.Host.FRAME} clocks"] * (model.Host.FRAME < FRAME)
    if what == "idle":
        t, frame, top = fresh("t", W), fresh("frame", W), 1 << 24

        def idle():
            h = model.Host(SimpleNamespace(engines=[Forbidden()]))
            for f in vars(h):
                setattr(h, f, Forbidden())
            h._t, h.frame = Int(t, FRAME - 1, top - 1), Int(frame, FRAME, top)
            before = dict(vars(h))
            h.clock()
            return h._t, unchanged(h, before, "_t")
        return run_paths(idle, z3.And(FRAME - 1 <= t, t < frame, FRAME <= frame, frame <= top), lambda r: {
            "counts": term(r[0]) == z3.If(t + 1 == frame, z3.BitVecVal(0, W), t + 1), "does nothing else": r[1]})

    pop, waiting, last = how
    st, refused, popped, byte = fresh("status", 8), fresh("refused", W), object(), object()
    op = None if not (pop or waiting) else "push" if waiting and (not pop or last == "pop") else "pop"  # they take turns

    def run():
        calls = []
        engine = SimpleNamespace(status=lambda: calls.append((t, "status")) or num(st),
                                 push=lambda b: calls.append((t, "push", b)), pop=lambda: calls.append((t, "pop")) or popped)
        h = model.Host(SimpleNamespace(engines=[engine]), pop=pop, frame=AtLeast(FRAME))
        h.tx, h.rx, h.refused = Bytes(byte if waiting else None), Bytes(), Int(refused, 0, 1 << 24)
        h._op, h._ok, h._last = Forbidden(), Forbidden(), last          # a frame uses neither _op nor _ok of the one before
        before = dict(vars(h))
        for t in range(FRAME - 1):
            h.clock()
            assert h._t == (t + 1 if op else 0), "Host has lost count"
        return h, calls, unchanged(h, before, "_t _op _ok _last refused")

    def claims(result):
        h, calls, kept = result
        status = [(t, "status") for t in loads if op]
        act = [(t + 1, op, *[byte] * (op == "push")) for t in commands if op]
        ok = st & (isa.ST_TX_FULL if op == "push" else isa.ST_RX_VALID) == (0 if op == "push" else isa.ST_RX_VALID)
        accepted = calls == status + act and bool(op)
        return {"calls": z3.And(accepted, ok) if accepted else z3.And(calls == status, z3.Or(op is None, z3.Not(ok))),
                "an accepted PUSH takes the oldest byte": h.tx.asked == ["popleft"] * (accepted and op == "push"),
                "the byte of a POP goes behind the others": h.rx.asked == [("append", popped)] * (accepted and op == "pop"),
                "refused": term(h.refused) == refused + int(op == "push" and not accepted),
                "turn": h._last == (op or last), "nothing else": kept}
    return run_paths(run, z3.ULT(refused, 1 << 24), claims)


def chips(n, *how):
    """A Chip with n engines, and most Python tests use one or two, against a Chip with four of which the others were never
    started: the same clock, and the same status byte and POP for the host. Engine.clock() plays no part here: it looks at
    neither the number of an engine nor its neighbours (`ticks`, `instructions`). And clock(3) is three clocks.
    The frame memory's part of a clock, Memory.plan() and Memory.clock(), is left out of these clocks and has the jobs
    `memory`: the same in both chips, to the memory and to the FIFOs, unless FEED names an engine that the smaller chip
    does not have. (The chip with four fills that engine's TX FIFO; the smaller chip feeds nothing. RECORD from such an
    engine is the same in both: it never has a byte.) A MEM frame's reply is the same too, and whether FEED or RECORD
    names an engine that both have (jobs `MEM frame`); Memory.command() does not look at the engines at all.
    The line unit's part of a clock is left out of these clocks too: a Line holds no engine and no chip (whole()
    checks its fields, and the part `line` runs it with nothing else), so it cannot tell the two chips apart. Both
    have one, with the same contents, at engine 0."""
    s = Chip()
    own = ("index", "peers", "pins", "memory", "line")
    fields = MEMORY - {"engines"}

    def two(memory=None):
        big, small, new = s.model(memory=memory), model.Chip(n), model.Chip(N)
        assert whole(small) and all(
            vars(a)[f] == vars(b)[f] for a, b in zip(small.engines, new.engines) for f in KNOWN - set(own)), "a new Chip differs"
        assert all(vars(small.memory)[f] == vars(new.memory)[f] for f in fields), "the memory of a new Chip differs"
        vars(small.pins).update({f: v for f, v in vars(big.pins).items() if f != "line"})
        vars(small.line).update(vars(big.line))
        small.peeked = big.peeked
        vars(small.memory).update({f: vars(big.memory)[f] for f in fields})
        if memory == "all":
            small.memory.mem = FrameBytes(big.memory.mem.words)
        for a, b in zip(small.engines, big.engines):
            vars(a).update({f: v for f, v in vars(b).items() if f not in own} | {
                "tx": b.tx.copy(), "rx": b.rx.copy(), "mem": Memory(b.mem.words),
                "ff": Memory(b.ff.words) if isinstance(b.ff, Memory) else list(b.ff)})
        for a, b in zip(new.engines[n:], big.engines[n:]):
            vars(b).update({f: v for f, v in vars(a).items() if f not in own})
        return small, big

    def clocks(c, times=1):     # each engine that may run does something: to the pins, to its FIFOs, to RX_OVF
        order, m = [], c.memory
        m.plan, m.clock, c.line.clock = (lambda: None), (lambda plan: None), (lambda inp: None)
        for e in c.engines[:n]:
            e.clock = lambda inp, e=e: order.append((e.index, term(inp).sexpr())) or engine_step(c, e, s.strobe[e.index])
        c.clock(times)
        for e in c.engines[:n]:
            del e.clock
        del m.plan, m.clock, c.line.clock
        return order

    def alike(a, b):            # two fields of the model: both None, or the same number
        return (a is None) == (b is None) and (a is None or term(a) == term(b))

    if how[0] == "MEM frame":       # the two flags, and the reply for an engine with any status byte
        st = fresh("status", 8)

        def run():
            done = []
            for c in two("all"):
                e, m = c.engines[how[1]], c.memory
                e.status = lambda: num(st)
                done.append((m.feeds(e), m.records(e), m.reply(how[1])))
            return done

        def claims(result):
            (fed, recorded, reply), (fed2, recorded2, reply2) = result
            return {"FEED names it": fed is fed2, "RECORD names it": recorded is recorded2, "yes or no": isinstance(fed, bool) and isinstance(recorded, bool),
                    "replies": reply.keys() == reply2.keys() and z3.And([term(v) == term(reply2[k]) for k, v in reply.items()])}
        return run_paths(run, TRUE, claims)

    if how[0] == "memory":
        def run():
            small, big = two("all")
            plans = [tuple(bool(x) for x in c.memory.plan()) for c in (small, big)]
            for c, plan in zip((small, big), plans):
                c.memory.clock(plan)
            return small, big, plans[0] == plans[1]

        def claims(result):
            small, big, plans = result
            new, k, a, b = model.Chip(N).engines, fresh("any_word", 12), small.memory, big.memory
            c = {f"formula {j}": x == y for j, (x, y) in enumerate(zip(contents(small, n), contents(big, n), strict=True))}
            c |= {f"memory, {f}": alike(vars(a)[f], vars(b)[f]) for f in fields - {"mem"}}
            c["bytes"] = z3.Select(a.mem.words, k) == z3.Select(b.mem.words, k)
            c["the others stay as new"] = all(vars(x)[f] == vars(y)[f] for x, y in zip(new[n:], big.engines[n:]) for f in KNOWN - {*own})
            return c | {"whole": whole(small) and whole(big), "plan": plans}
        feed = s.reg["mem_feed"]
        return run_paths(run, z3.And([z3.ULE(q.n, FULL) for q in s.tx + s.rx] + [
            z3.Or(z3.Extract(2, 2, feed) == 0, z3.ULT(z3.Extract(1, 0, feed), n))]), claims)

    if how[0] == "clock":
        def run():
            small, big = two()
            return small, big, clocks(small) == clocks(big)

        def claims(result):
            small, big, order = result
            new = model.Chip(N).engines
            c = {f"formula {k}": a == b for k, (a, b) in enumerate(zip(contents(small, n), contents(big, n), strict=True))}
            c |= {f"{f} {e}": getattr(a, f) is getattr(b, f) for e, (a, b) in enumerate(zip(small.engines, big.engines))
                  for f in KNOWN - {*own, "tx", "rx", "rx_ovf", "mem", "ff"}}
            c["programs"] = all(a is b for x, y in zip(small.engines, big.engines) for a, b in zip(
                x.mem.words + getattr(x.ff, "words", x.ff), y.mem.words + getattr(y.ff, "words", y.ff), strict=True))
            c["peeked"] = small.peeked is big.peeked
            c["memory"] = all(vars(small.memory)[f] is vars(big.memory)[f] for f in fields)
            c["line unit"] = all(vars(small.line)[f] is vars(big.line)[f] for f in LINE)
            c["the others stay as new"] = all(
                vars(a)[f] == vars(b)[f] for a, b in zip(new[n:], big.engines[n:]) for f in KNOWN - {*own})
            return c | {"whole": whole(small) and whole(big), "order": order, "trace": len(small.trace) == len(big.trace) == 1}
        given = z3.And([z3.ULE(q.n, FULL) for q in s.tx + s.rx] + [
            z3.Extract(2, 2, s.reg["link[0]"]) == 0 if how[1] is None else s.reg["link[0]"] == how[1]])
        return run_paths(run, given, claims)

    if how[0] == "host":
        fed, recorded = z3.Bool("fed"), z3.Bool("recorded")

        def run():      # with two flags in place of the frame memory, as in the part `status`
            done = []
            for c in two():
                e = c.engines[how[1]]
                e.memory = Named(e, fed, recorded)
                done.append((e.status(), e.pop(), e.rx))
            return done

        def claims(result):
            (st, byte, rx), (st2, byte2, rx2) = result
            return {"status": term(st) == term(st2), "RX FIFO after the POP": same_queue(rx, rx2),
                    "POP": byte is byte2 if byte is None or byte2 is None else term(byte) == term(byte2)}
        return run_paths(run, z3.And([z3.ULE(q.n, FULL) for q in s.tx + s.rx]), claims)

    def run():                  # clock(3) and three clocks; n is 4
        done = []
        for calls in ((3,), (1, 1, 1), (2, 1), (1, 0, 2)):
            c, moves = s.model(), iter(range(1, N))
            c._link_moves = lambda: [(c.engines[next(moves)], c.engines[0])]
            order = [clocks(c, k) for k in calls]
            done.append(([x for o in order for x in o], [t.sexpr() for t in contents(c)], len(c.trace)))
        return done
    return run_paths(run, z3.And([q.n == 4 for q in s.tx + s.rx]),
                     lambda done: {"clock(3)": all(d == done[0] for d in done) and done[0][2] == 3})


def line(on, lines=None, state=None):
    """Line.clock() against src/usb_line.v: one clock edge of the unit alone, without reset. Unknown: every register
    of the unit, LINEDIV, LOW, the 16 inputs, and whether a RECV took the byte or the end at this edge or a SEND
    filled HOLD, and with which byte. Two things are given. The counts are within their ends (`always`). And a SEND
    fills HOLD only while HELD is 0: Line.send() and the engine both see to that (`instructions`, `clear`), and for
    a SEND with HELD = 1 the model and the RTL would differ.
      on = 0  ON is 0: the unit is a new one but for LINEDIV and LINECFG, whatever it was.
      on = 1  one job for each level of D+ and D- at this edge and at the one before (lines, four bits) and each
              state of the sender; together they are every case. Bit 0 of `shift`, which the RTL does not keep, is
              any bit. After the edge nothing of the RECV or SEND is left over."""
    u, L = unit_vars(), model.Line
    div, low, inp, oldest = fresh("linediv", 16), fresh("low", 1), fresh("in_s2", 16), fresh("oldest_bit", 1)
    take, clear, send, wdata = fresh("ln_take", 1), fresh("ln_clear", 1), fresh("ln_send", 1), fresh("ln_wdata", 8)
    bit = lambda k: z3.BitVecVal(lines >> k & 1, 1)                                 # noqa: E731
    given = []
    if on:
        inp = z3.Concat(z3.Extract(15, 10, inp), bit(1), bit(0), z3.Extract(7, 0, inp))     # pin 9 is D-, pin 8 is D+
        u |= {"dp_prev": bit(2), "dm_prev": bit(3), "sending": z3.BitVecVal(int(state != L.IDLE), 1)}
        if state != L.IDLE:
            u["tx_eop"] = z3.BitVecVal({L.FIRST: 0, L.DATA: 0, L.SE0: 1, L.SE0B: 2, L.LAST: 3}[state], 2)
        if state == L.FIRST:
            u["tx_left"] = z3.BitVecVal(8, 4)
        elif state == L.DATA:
            given.append(u["tx_left"] != 8)
    given += [*unit_invariant(u).values(), z3.Or(send == 0, u["ln_held"] == 0)]
    cfg = z3.Concat(low, z3.BitVecVal(on, 1))
    after = unit_after(u, dict(rst_n=1, on=on, low_speed=low, linediv=div, dp=z3.Extract(8, 8, inp), dm=z3.Extract(9, 9, inp),
                               ln_take=take, ln_clear=clear, ln_send=send, ln_wdata=wdata))

    def run():
        unit = L()
        fill_line(unit, u, div, cfg, oldest)
        unit._take, unit._clear = decide(take == 1), decide(clear == 1)     # what recv() and send() leave
        unit._load = num(wdata) if decide(send == 1) else None
        unit.clock(num(inp))
        return unit
    return run_paths(run, z3.And(given), lambda unit: same_line(unit, after, div, cfg))


SIDES = (None, 0, 1, 2, 3)               # the engine that RECORD or FEED names, or None while it is off
LINKS = (None, 4, 5, 6, 7)              # the LINK of an engine: off (whatever source it names), or from engine 0 to 3
CMDS = [(c, r) for c in (isa.CMD_CFG, isa.CMD_CFG2, isa.CMD_MEM) for r in range(8)] + [
    (c, None) for c in range(8) if c not in (isa.CMD_CFG, isa.CMD_CFG2, isa.CMD_MEM)]
PARTS = {       # name: (what it shows, function, the arguments of its jobs)
    "numbers": ("symbolic.py calculates as Python does (a test, not a proof)", numbers, [(s,) for s in range(4)]),
    "fifo": ("fifo8.v is a deque of 16 bytes", fifo,
             [(w,) for w in ("append", "popleft", "clear", "[0]", "len", "list", "bytes", "fifo8.v")]),
    "macro": ("IHP's models of the two memory macros are lists of 256 and of 4,096 words with one port", macro,
              [("program",), ("array",)] + [("frame", j) for j in range(FRAME_JOBS)]),
    "wiring": ("project.v connects engines, FIFOs, macros, host port, line unit and pins as it should", wiring,
               [(e,) for e in range(N + 2)]),
    "reset": ("one reset clock gives a new model.Chip, whatever was there", reset, [(a,) for a in SIDES]),
    "always": ("what the other parts take for granted is always true", always, [(0,), (1,)]),
    "clear": ("CLR leaves the same engine", clear, [(0,)]),
    "ticks": ("an engine executes on the same clocks", ticks, [(e,) for e in range(N)]),
    "instructions": ("every instruction word does the same", instructions,
                     [(op, OPT.quick) for op in (6, 9, 3, 2, 0, 1, 4, 5, 7, 8, 10, 11, 12, 13, 14, 15)]),
    "line": ("the line unit does the same at every clock edge", line,
             [(0,)] + [(1, lines, state) for lines in range(16) for state in range(6)]),
    "commands": ("every host command does the same", commands, [(e, c, r) for e in range(N) for c, r in CMDS]),
    "links": ("the links choose the same bytes to move", links, [(a, b) for a in LINKS for b in LINKS]),
    "clock": ("one clock of the whole chip: pins, FIFOs, links and the line unit", clock, [(k,) for k in range(32)]),
    "frame": ("the frame memory records, feeds and reads ahead the same", frame, [(a, b) for a in SIDES for b in SIDES]),
    "status": ("the status byte and the reply are the model's", status, [(e, w) for e in range(N) for w in ("status", "route", "memory")]),
    "apart": ("a PEEK to a running engine changes nothing; in fallback engine 0's macro reaches only the read-back",
              apart, [("peek", e) for e in range(N)] + [("fallback",), ("readback",), ("reply",)]),
    "host": ("class Host calls them at the clocks at which the host port does", host, [("pins",), ("idle",)] + [
        ("frame", p, w, last) for p in (False, True) for w in (False, True) for last in ("push", "pop")]),
    "chips": ("a Chip with fewer engines is one whose others never start; clock(n) is n clocks", chips, [(4, "times")] + [
        (n, "clock", link) for n in (3, 2, 1) for link in LINKS] + [(n, "host", e) for n in (1, 2, 3) for e in range(n)] + [
        (n, "memory") for n in (1, 2, 3)] + [(n, "MEM frame", e) for n in (1, 2, 3) for e in range(n)]),
}


def job(a):
    part, args = a
    try:
        return (part, args, *PARTS[part][1](*args))
    except (Exception, SystemExit) as ex:       # any other error is a part that is not proven, with its reason
        return part, args, 0, [f"{type(ex).__name__}: {ex}"]


def every_register():
    """A register of the RTL that this proof does not know is an error, not something to pass over in silence."""
    per = [f"{r}[{e}]" for r in (*CONFIG, "start", "poly", "polyh", "run", "clr", "shift", "rx_ovf") for e in range(N)]
    per += [f"g[{e}].divcnt" for e in range(N)] + [f"g[0].fallback_mem.ff_mem[{k}]" for k in range(FF)]
    per += ["readback", "peek_pending", "peek_engine", "fallback", "linediv", "linecfg", *MEMREG]
    for design, name, known in ((ENGINE, "src/engine.v", {*CORE, "stalled"}),
                                (FIFO, "src/fifo8.v", {*(f"m{k}" for k in range(FULL)), "wp", "rp"}),
                                (UNIT, "src/usb_line.v", set(UNITREG)),
                                (CHIP, "src/project.v", {*per, *HOST_RESET, "out_r", "oe_r", "in_s1", "in_s2"}),
                                (MACRO, "IHP's model of the macro", {*(IHP + f"memory[{k}]" for k in range(DEPTH)),
                                                                     IHP + "dr_r"}),
                                (FMACRO, "IHP's model of the frame memory's macro",
                                 {*(IHP + f"memory[{k}]" for k in range(FWORDS)), IHP + "dr_r"})):
        if design is None:              # not built: the part `macro` does not run
            continue
        kinds = {t.sexpr() for t in design.reg.values()}
        missing = [n for n in known if n not in design.reg] or kinds - {design.reg[n].sexpr() for n in known}
        if missing:
            raise SystemExit(f"{name}: registers other than this proof knows: {', '.join(sorted(missing))}")
    # class Chip reads the unit's seven outputs as its registers of the same names: they have to be those
    wires = [k for k in UNIT_OUT if not z3.eq(UNIT.out[k], UNIT.reg[k])]
    if wires:
        raise SystemExit(f"src/usb_line.v: an output that is not the register this proof takes it for: {', '.join(wires)}")


def build(work, frame=True):
    """The six designs of rtl.py. The bit number of a CRCB is crc_bit in the RTL and `step` in the model: it gets
    both names here, so that every register of the engine can be named as the model names it."""
    global ENGINE, FIFO, CHIP, MACRO, FMACRO, UNIT
    ENGINE, FIFO, CHIP, MACRO, FMACRO, UNIT = rtl.build(OPT.src, work, frame=frame)
    ENGINE.reg["step"], ENGINE.nxt["step"] = ENGINE.reg["crc_bit"], ENGINE.nxt["crc_bit"]


def main():
    unknown = set(OPT.only or ()) - set(PARTS)
    if unknown:
        sys.exit(f"no such part: {', '.join(sorted(unknown))}. Parts: {', '.join(PARTS)}")
    parts = [p for p in PARTS if (not OPT.only or p in OPT.only) and not (OPT.stop and p == "numbers")]
    with tempfile.TemporaryDirectory(prefix="model-proof-") as work:
        build(work, frame="macro" in parts)
    every_register()
    t0, failed = time.time(), []
    with Pool(OPT.jobs) as pool:        # the workers are copies of this process and have the three designs
        for p in parts:
            t, cases, bad = time.time(), 0, []
            for _, args, n, b in pool.imap_unordered(job, [(p, a) for a in PARTS[p][2]]):
                cases += n
                bad += [f"{p}{args}: {x}" for x in b]
                if bad and OPT.stop:
                    break
            print(f"{'FAILS' if bad else 'tested' if p == 'numbers' else 'proven':7s} {p:13s} {PARTS[p][0]}  ({cases} cases, "
                  f"{time.time() - t:.0f} s)", flush=True)
            for b in bad[:3]:
                print("        " + b, flush=True)
            if bad:
                failed.append(p)
                if OPT.stop:
                    break
    full = len(parts) == len(PARTS) and not OPT.quick
    said = "model.py and src/ are the same machine" if full else "no failure in the parts that ran"
    print(f"{'FAILED: ' + ', '.join(failed) if failed else said}  ({time.time() - t0:.0f} s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
