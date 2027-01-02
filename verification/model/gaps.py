#!/usr/bin/env python3
"""Does prove.py look at every register in every clock? Written by Claude (docs/ai-use.md).

    python verification/model/gaps.py              about half an hour on four cores
    python verification/model/gaps.py run mem      only the signals and fields with one of these names

The parts of prove.py divide the work: one looks at reset, one at CLR, one at
an instruction, and so on. A register that no part compares in one of these
cases would be a hole in the proof, and prove.py would not show it. So this
program goes through both sides, one register at a time.

  The RTL    It takes the formula of each register's next value and of each
             signal between two modules, flips one bit of it in one case, and
             runs parts of the proof on it until one fails.
  The model  After each method that a part runs, it sets one field of the
             engine, of its neighbour, of the pins, of the frame memory or of
             the line unit to 0 or to all ones, and runs that part. All ones and 0, because a part that lets a field
             start with a fixed value cannot see the method set it to that.

Each time a part has to fail, except for the cases listed under HARMLESS and
OWN_WORK with the reason. faults.py asks the same with faults that someone
thought of. This program leaves nobody the choice.

Before the first flip every job that a flip or a spoilt method can be given
runs once with nothing changed, and each has to pass. A job that fails by
itself, such as one called with the wrong arguments, would make every try
that is given it look noticed. `--control` runs these jobs and stops.

A change can also make a job stop with an error instead of a difference. That
counts as noticed only for the errors under GUARDS, which the proof raises on
purpose. Any other error is reported as WRONG: the proof broke, and nobody
knows what it would have noticed.
"""
import argparse
import os
import random
import re
import sys
import tempfile
import time
from collections import deque
from multiprocessing import Pool

import prove            # its options keep their default values
import rtl
import z3

HARMLESS = {            # (design, case): (signals of any engine, why no part has to notice a flip)
    ("engine", "reset"): ("out_we out_wdata oe_we oe_wdata tx_pop rx_push rx_wdata rx_drop ln_take ln_clear ln_send ln_wdata",
                          "the pins, the FIFOs, RX_OVF and the line unit are in reset too; the part `reset` leaves these signals free"),
    ("fifo8", "reset"): (" ".join(f"m{k}" for k in range(16)), "the FIFO is empty: its bytes mean nothing"),
    ("fifo8", "flush"): (" ".join(f"m{k}" for k in range(16)), "the FIFO is empty: its bytes mean nothing"),
    ("project", "clr"): ("core.tick txf.push txf.wdata txf.pop rxf.push rxf.wdata rxf.pop peek_engine sram.A_DIN sram.A_BM"
                         " line_unit.ln_wdata",
                         "CLR goes first in the engine and in the FIFOs: the parts `clear` and `fifo` show it for any such signal."
                         " An engine gives no SEND in the clock of its CLR (part `clear`), without which ln_wdata counts for nothing."
                         " No command comes in the clock of a CLR (part `always`), and only a command sets peek_pending, without"
                         " which peek_engine counts for nothing, or writes a macro, without which its data and mask count for nothing"),
    ("project", "reset"): ("core.tick txf.push txf.wdata txf.pop rxf.push rxf.wdata rxf.pop",
                           "engine and FIFOs are in reset themselves: the parts `reset` and `fifo` show it for any such signal"),
}
HOST = "clk rst_n cs_n sck mosi status rx_head readback mem_status mem_host_head mem_wp mem_rp pc".split()
CORE = ("clk rst_n clr tick start_pc last out_right in_right jmppin poly in_pins instr tx_empty tx_rdata rx_full "
        "ln_byte ln_waits ln_ended ln_held").split()
QUEUE = "clk rst_n flush push wdata pop".split()
SRAM = "A_CLK A_MEN A_WEN A_REN A_ADDR A_DIN A_BM A_DLY A_BIST_EN A_BIST_CLK".split()


def cases(design, e):
    """{name: condition}. Together they are every clock, and no clock is in two of them."""
    i, r = design.inp, design.reg
    on = z3.And
    if design is prove.FIFO:
        conds = [("reset", i["rst_n"] == 0), ("flush", i["flush"] == 1), ("push", i["push"] == 1), ("no push", prove.TRUE)]
    elif design in (prove.MACRO, prove.FMACRO):
        conds = [("off", i["men"] == 0), ("write", i["wen"] == 1), ("read", i["ren"] == 1), ("neither", prove.TRUE)]
    elif design is prove.ENGINE:
        conds = [("reset", i["rst_n"] == 0), ("clr", i["clr"] == 1), ("no tick", i["tick"] == 0), ("delay", r["delay"] != 0),
                 ("instruction", prove.TRUE)]
    elif design is prove.UNIT:
        conds = [("reset", i["rst_n"] == 0), ("off", i["on"] == 0), ("sending", r["sending"] == 1), ("held", r["ln_held"] == 1),
                 ("receiving", prove.TRUE)]
    else:
        conds = [("reset", i["rst_n"] == 0), ("clr", r[f"clr[{e}]"] == 1), ("command", r["cmd_valid"] == 1), ("other", prove.TRUE)]
    done, before = {}, []
    for name, c in conds:
        done[name] = on([c] + [z3.Not(b) for b in before])
        before.append(c)
    return done


def signals():
    """(design, True for a register or False for a signal between modules, name, engine)"""
    out = [("engine", True, n, 0) for n in (*prove.CORE, "stalled")]
    out += [("engine", False, n, 0) for n in (*prove.STROBES, *prove.DATA, "fetch")]
    out += [("unit", True, n, 0) for n in prove.UNITREG]
    out += [("fifo8", True, n, 0) for n in ("wp", "rp", *(f"m{k}" for k in range(16)))]
    out += [("fifo8", False, n, 0) for n in ("rdata", "empty", "full")]
    out += [("macro", True, prove.IHP + n, 0) for n in ("dr_r", *(f"memory[{k}]" for k in (0, 85, 170, 255)))]
    out += [("macro", False, "dout", 0)]
    out += [("frame", True, prove.IHP + n, 0) for n in ("dr_r", "memory[0]", "memory[4095]")] + [("frame", False, "dout", 0)]
    per = [f"{r}[@]" for r in (*prove.CONFIG, "start", "poly", "polyh", "run", "shift", "rx_ovf", "clr")] + ["g[@].divcnt"]
    out += [("project", True, n.replace("@", str(k % 4)), k % 4) for k, n in enumerate(per)]
    out += [("project", True, f"g[0].fallback_mem.ff_mem[{k}]", 0) for k in (0, 10, 21, 31)]       # engine 0's copy
    out += [("project", True, n, k % 4) for k, n in enumerate(
        ("out_r", "oe_r", "in_s1", "in_s2", "readback", "peek_pending", "peek_engine", "fallback", *prove.MEMREG))]
    out += [("project", True, n, 0) for n in ("linediv", "linecfg")]                # engine 0's, as the unit is
    out += [("project", False, f"line_unit.{p}", 0) for p in ("clk", *prove.UNIT_PINS)]
    ports = [f"g[@].core.{p}" for p in CORE] + [f"g[@].{q}.{p}" for q in ("txf", "rxf") for p in QUEUE]
    ports += [f"g[@].sram.{p}" for p in SRAM]
    out += [("project", False, n.replace("@", str(k % 4)), k % 4) for k, n in enumerate(ports)]
    out += [("project", False, f"fmem.{p}", k % 4) for k, p in enumerate(SRAM)]
    return out + [("project", False, n, k % 4) for k, n in enumerate(["uo_out", "uio_out", "uio_oe", *(f"host.{p}" for p in HOST)])]


def jobs(design, name, e):
    """Jobs of prove.py that can notice something about this signal, the quick ones first."""
    if design == "fifo8":
        return [("fifo", ("fifo8.v",))]
    if design in ("macro", "frame"):
        return [("macro", ("program",) if design == "macro" else ("frame", 0))]
    if design == "unit":        # the unit alone: ON = 0 first, then one job for each state of the sender, then all of them
        every = [(1, lines, state) for lines in range(16) for state in range(6)]
        return [("reset", (None,)), ("line", (0,))] + [("line", (1, 5 + state, state)) for state in range(6)] + [
            ("always", (0,)), ("always", (1,))] + [("line", a) for a in every]
    if design == "engine":
        return [("reset", (None,)), ("clear", (0,)), ("ticks", (0,))] + [
            ("instructions", (op, True)) for op in (6, 9, 3, 8, 4, 5, 2, 0, 1, 7, 10, 11, 12, 13, 14, 15)]
    commands = [("commands", (e, c, r)) for c, r in ((1, None), *((2, r) for r in range(8)), (3, None), (4, None), (5, None),
                                                     *((6, r) for r in range(8)))]
    mem = [("commands", (e, 7, r)) for r in range(8)]
    if name.startswith("mem_") or name.startswith("fmem.") or name.startswith("host.mem_") or name == "host.pc":    # the frame memory
        return [("wiring", (4,)), ("reset", (None,)), ("frame", (None, None)), ("frame", (e, None)), ("frame", (None, e)),
                ("frame", (e, e ^ 1)), ("always", (0,)), ("always", (1,)), *mem, ("commands", (e, 3, None)), ("status", (e, "memory")),
                ("status", (e, "route")), ("status", (e, "status")), ("reset", (e,)), ("clock", (0,))]
    if name.startswith("line"):         # LINEDIV, LINECFG and what the unit is given
        return [("wiring", (5,)), ("reset", (None,)), ("commands", (0, 6, 1)), ("commands", (0, 6, 2)), ("always", (0,)),
                ("always", (1,)), ("clock", (0,)), ("commands", (0, 2, 0)), ("commands", (0, 1, None)), ("clock", (31,))]
    pads = [("wiring", (5,))] if name in ("uo_out", "uio_out", "uio_oe") else []       # the pads are in the unit's job of `wiring`
    return [*pads, ("wiring", (e,)), ("reset", (None,)), ("clear", (0,)), ("clock", (0,)), ("always", (0,)), ("always", (1,)),
            ("ticks", (e,)), *commands, ("status", (e, "status")), ("links", (4, 5)), ("clock", (31,)), ("frame", (e, e ^ 1)),
            ("status", (e, "memory")), *mem, ("apart", ("peek", e)), ("apart", ("fallback",)), ("apart", ("readback",))]


def guard(terms, name, bit):
    """When a signal carries data for another one, a flip counts only while that one is 1."""
    for data, strobe in (("out_wdata", "out_we"), ("oe_wdata", "oe_we"), ("rx_wdata", "rx_push"), ("f.wdata", "f.push"),
                         ("ln_wdata", "ln_send"),
                         ("sram.A_DIN", "sram.A_WEN"), ("sram.A_BM", "sram.A_WEN"), ("fmem.A_DIN", "fmem.A_WEN"),
                         ("fmem.A_BM", "fmem.A_WEN")):
        if name.endswith(data):
            s = terms[name.replace(data, strobe)]
            return z3.Extract(bit, bit, s) == 1 if s.size() > 1 else s == 1
    if name == "fmem.A_ADDR":           # the frame memory's macro can do neither: then its address counts for nothing
        return z3.Or(terms["fmem.A_WEN"] == 1, terms["fmem.A_REN"] == 1)
    if name == "mem_head":              # the byte of an empty head shows nowhere
        return terms["mem_head_valid"] == 1
    if name == "tx_eop":                # the place in the end of a packet means something only while the unit sends:
        return terms["sending"] == 1    # the idle unit is idle with any, and the start sets it (part `line`)
    return prove.TRUE


GUARDS = (              # errors that prove.py raises on purpose, when a method touches what it has no business with
    "AssertionError: it uses a field that should play no part",                         # prove.Forbidden
    "AssertionError: Chip.clock() sets a field of the memory",
    "AttributeError: 'Named' object has no attribute ",                                 # prove.Named has no field to set
)
STOPS = "the model stops with "                                                         # prove.run_paths(), before an error


def try_jobs(jobs_):
    """Runs them until one fails -> (what it says, True if that is a difference or one of GUARDS, "crash" if it is any
    other error, False if none fails). As prove.job(), which does not tell an error from a difference."""
    for part, args in jobs_:
        try:
            bad = prove.PARTS[part][1](*args)[1]
            error = bad[0].removeprefix(STOPS) if bad and bad[0].startswith(STOPS) else None
        except (Exception, SystemExit) as ex:
            bad = [f"{type(ex).__name__}: {ex}"]
            error = bad[0]
        if bad:
            said = f"{part}{args}: {bad[0].split(': for example')[0][:70]}"
            return said, True if error is None or error.startswith(GUARDS) else "crash"
    return "", False


def flip(a):
    """-> (design, signal, case, what happened, noticed or not or "crash", seconds)"""
    kind, is_reg, name, e, case = a
    t, design = time.time(), {"engine": prove.ENGINE, "fifo8": prove.FIFO, "project": prove.CHIP, "macro": prove.MACRO,
                              "frame": prove.FMACRO, "unit": prove.UNIT}[kind]
    terms = design.nxt if is_reg else design.out
    old, width = terms[name], terms[name].size()
    low = 8 if re.match(r"oe_w", name) else 0           # pins 0 to 7 have no direction
    miso = 7 if name in ("out_we", "out_wdata", "out_r") else None      # output 7 is MISO, outside the claim
    bit = random.Random(f"{name} {case}").choice([b for b in range(low, width) if b != miso])
    when = z3.And(cases(design, e)[case], guard(terms, name, bit))
    s = z3.Solver()
    s.add(when)
    if s.check() == z3.unsat:
        return kind, name, case, "", None, 0
    new = z3.If(when, old ^ z3.BitVecVal(1 << bit, width), old)
    same = [n for n in terms if terms[n] is old]        # a register can have several names
    for n in same if is_reg else [name]:
        terms[n] = new
    said, hit = try_jobs(jobs(kind, name, e))
    for n in same if is_reg else [name]:
        terms[n] = old
    return kind, name, case, f"bit {bit}  {said}", hit, time.time() - t


# ---- the model
METHODS = {             # (class, method): the jobs of prove.py that run it
    ("Engine", "_exec"): [("instructions", (op, True)) for op in (4, 1, 9, 11, 12, 13)],    # PUSH, WAIT, CRC, RECV, SEND, CRCB
    ("Engine", "clock"): [("ticks", (1,))],
    ("Engine", "clr"): [("clear", (0,))],
    ("Engine", "host_prog"): [("commands", (1, 1, None))],
    ("Engine", "host_cfg"): [("commands", (1, 2, r)) for r in range(8)],                # one of them, drawn at random
    ("Engine", "host_cfg2"): [("commands", (1, 6, r)) for r in range(8)],               # the same
    ("Engine", "host_peek"): [("commands", (1, 5, None))],
    ("Engine", "push"): [("commands", (1, 3, None))],
    ("Engine", "pop"): [("commands", (1, 4, None))],
    ("Engine", "status"): [("status", (1, "status"))],
    ("Chip", "_link_moves"): [("links", (4, 5))],
    ("Chip", "clock"): [("clock", (0,))],
    ("Memory", "plan"): [("frame", (2, 1))],
    ("Memory", "clock"): [("frame", (2, None)), ("frame", (None, 2)), ("frame", (2, 2))],
    ("Memory", "command"): [("commands", (1, 7, r)) for r in range(8)],                 # one of them, drawn at random
    ("Memory", "reply"): [("status", (2, "memory"))],
    ("Memory", "mstat"): [("status", (2, "memory"))],
    ("Memory", "feeds"): [("status", (2, "route"))],
    ("Memory", "records"): [("status", (2, "route"))],
    ("Line", "clock"): [("line", (0,))] + [("line", (1, 5 + state, state)) for state in range(6)],
    ("Line", "recv"): [("instructions", (11, True))],
    ("Line", "send"): [("instructions", (12, True))],
}
# the line unit's fields and the largest value of each; div and cfg are LINEDIV and LINECFG
LINE = {"div": 0xFFFF, "cfg": 3, "phase": 0xFF, "dp_was": 1, "dn_was": 1, "level": 1, "seen": 1, "packet": 1, "zeros": 3, "ones": 6,
        "nbits": 7, "shift": 0xFF, "byte": 0xFF, "waits": 1, "ended": 1, "hold": 0xFF, "held": 1, "state": 5, "out": 0xFF, "left": 8,
        "sent_ones": 6, "dp": 1, "dn": 1, "_take": 1, "_clear": 1, "_load": 0xFF}
LINE_FLAGS = ("packet", "waits", "ended", "held", "_take", "_clear")
MEMORY = {"wp": 0x1FFF, "rp": 0x1FFF, "begin": 0x1FFF, "end": 0x1FFF, "route": 0x177, "head": 0xFF, "reading": 0xFF, "_read_now": 1}
OWN_WORK = {("Engine.clr", f, 0) for f in (                     # CLR sets these to 0 itself, and an empty FIFO has no bytes
    "x", "y", "isr", "osr", "crc", "delay", "step", "cnt", "stalled", "rx_ovf", "tx", "rx")} | {("Engine.clr", f, 1) for f in ("tx", "rx")}
# What recv() and send() leave for the unit's part of the clock is gone after it, and a command leaves none: these
# methods end with it as the job began. And recv() leaves nothing of a SEND, send() nothing of a RECV.
OWN_WORK |= {(m, f, 0) for m in ("Line.clock", "Chip.clock", "Engine.host_cfg", "Engine.host_cfg2") for f in ("_take", "_clear", "_load")}
OWN_WORK |= {("Line.recv", "_load", 0), ("Line.send", "_take", 0), ("Line.send", "_clear", 0)}
BITS = {**prove.CORE, "cnt": 16, "clkdiv": 16, "start": 8, "last": 8, "jmppin": 4, "ptr": 8, "poly": 32, "link": 3, "index": 2}
FLAGS = ("stalled", "run", "out_right", "in_right", "rx_ovf", "fallback")


def spoils():
    """[(class, method, whose, field, value)]. tx, rx, mem and ff: 0 empties the FIFO or clears a word, 1 changes a byte."""
    own = [("own", f, v) for f, w in BITS.items() for v in (0, (1 << w) - 1)] + [("own", f, v) for f in FLAGS for v in (0, 1)]
    own += [("own", f, v) for f in ("tx", "rx") for v in (0, 1)]
    own += [("own", "mem", 0), ("own", "ff", 0), ("own", "peers", 0), ("own", "pins", 0)]
    pins = [("pins", f, v) for f in ("out", "oe", "inp", "s1", "s2") for v in (0, 0xFF00 if f != "oe" else 0xFF)]
    out = [(*m, *x) for m in METHODS if m[0] not in ("Memory", "Line") for x in own + pins]    # a Line has no engine
    memory = [("memory", f, v) for f, ones in MEMORY.items() for v in (0, ones)] + [("memory", "mem", 0)]
    out += [(*m, *x) for m in METHODS if m[0] == "Memory" or m[0] != "Line" and m[1] in ("clock", "push", "pop", "status")
            for x in memory]
    out += [(*m, *x) for m in METHODS if m[0] == "Memory" for x in (
        ("own", "tx", 0), ("own", "tx", 1), ("own", "rx", 0), ("own", "rx", 1), ("own", "x", 0), ("own", "run", 1), ("pins", "out", 0))]
    host = [m for m in METHODS if m[1] in ("host_prog", "host_cfg", "host_cfg2", "host_peek", "push", "pop")]
    out += [(*host[k % len(host)], "neighbour", f, 3 if f == "index" else 0)            # the neighbour is engine 0
            for k, f in enumerate([*BITS, *FLAGS, "tx", "rx", "mem", "ff"])]
    # the line unit: after its own methods, after an instruction, a clock of the chip and a command to engine 0
    line = [("line", f, v) for f, ones in LINE.items() for v in (0, ones)]
    out += [(*m, *x) for m in (("Line", "clock"), ("Line", "recv"), ("Line", "send"), ("Chip", "clock"), ("Engine", "host_cfg2"),
                               ("Engine", "host_cfg")) for x in line]
    out += [("Engine", "_exec", *x) for x in line]
    return out + [("Chip", "clock", "chip", "trace", 0), ("Chip", "clock", "chip", "peeked", 0), ("Chip", "clock", "chip", "peeked", 0xFFFF)]


def set_field(e, field, value):
    if field in ("tx", "rx"):
        q = getattr(e, field)
        if value:
            q.places = [p ^ 1 for p in q.places]
        else:
            q.clear()
    elif field in ("mem", "ff"):
        getattr(e, field)[5] = 0
    else:
        other = {"peers": [], "pins": prove.model.Pins()}
        flag = prove.Bool(z3.BoolVal(bool(value))) if isinstance(getattr(e, field), prove.Bool) else bool(value)
        setattr(e, field, flag if field in FLAGS else other.get(field, value))


def zero(a):
    """Only engine 0 has the copy, FALLBACK and the unit."""
    return a[2] == "own" and a[3] in ("ff", "fallback") or a[2] == "line"


def spoil_jobs(a):
    """The jobs of prove.py that run for this spoilt method, in their order."""
    cls, method, whose = a[:3]
    jobs_ = METHODS[cls, method]
    if zero(a):
        jobs_ = [(part, (0, *args[1:]) if part in ("commands", "status") else args) for part, args in jobs_]
    if whose == "line" and method == "_exec":
        jobs_ = jobs_[3:5]                      # RECV and SEND: no other instruction has a unit in its job
    return [random.Random(str(a)).choice(jobs_)] if method in ("host_cfg", "host_cfg2", "command") else jobs_


def spoil(a):
    """-> as flip()"""
    cls, method, whose, field, value = a
    t, owner = time.time(), getattr(prove.model, cls)
    real = getattr(owner, method)

    def spoiled(self, *args):
        out = real(self, *args)
        if whose == "line":
            unit = self if cls == "Line" else self.line
            if isinstance(unit, prove.model.Line):      # an engine that has the unit, in a job that gives it one
                flag = prove.Bool(z3.BoolVal(bool(value))) if isinstance(getattr(unit, field), prove.Bool) else bool(value)
                setattr(unit, field, flag if field in LINE_FLAGS else None if (field, value) == ("_load", 0) else value)
            return out
        e = self.engines[0 if zero(a) else 2] if cls in ("Chip", "Memory") else self
        if not isinstance(e.tx, deque):         # a plain one: this engine is being made, not proven
            if whose == "memory":
                m = self if cls == "Memory" else e.memory
                if field == "mem":
                    m.mem[5] = 0
                else:
                    setattr(m, field, bool(value) if field == "_read_now" else value)
            elif whose == "chip" and field == "trace":
                self.trace[:] = [(0, 0)] * len(self.trace)
            elif whose == "chip":
                setattr(self, field, value)
            elif whose == "pins":
                setattr(e.pins, field, value)
            else:
                set_field(e.peers[0] if whose == "neighbour" else e, field, value)
        return out
    setattr(owner, method, spoiled)
    try:
        said, hit = try_jobs(spoil_jobs(a))
    finally:
        setattr(owner, method, real)
    return "model", f"{cls}.{method} {field}", f"{whose} = {value}", said, hit, time.time() - t


def look(a):
    return (spoil if a[0] in ("Engine", "Chip", "Memory", "Line") else flip)(a)


def asked(a):
    """Every job that look(a) can give to prove.py."""
    return spoil_jobs(a) if a[0] in ("Engine", "Chip", "Memory", "Line") else jobs(a[0], a[2], a[3])


def unspoiled(todo, pool):
    """Each of these jobs with nothing changed -> (how many, those that fail by themselves and what they say)"""
    control = sorted({j for x in todo for j in asked(x)}, key=repr)
    return len(control), sorted(f"{part}{args}: {bad[0][:150]}" for part, args, _, bad in pool.imap_unordered(prove.job, control) if bad)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("words", nargs="*", help="only signals with one of these words in their name")
    ap.add_argument("--jobs", type=int, default=os.cpu_count())
    ap.add_argument("--control", action="store_true", help="only run the jobs with nothing changed")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="model-gaps-") as work:
        prove.build(work)
    prove.every_register()
    designs = {"engine": prove.ENGINE, "fifo8": prove.FIFO, "project": prove.CHIP, "macro": prove.MACRO, "frame": prove.FMACRO,
               "unit": prove.UNIT}
    todo = [(k, r, n, e, c) for k, r, n, e in signals() if not a.words or any(w in n for w in a.words)
            for c in cases(designs[k], e)]
    todo += [x for x in spoils() if not a.words or any(w in x[1:4] or w == x[3] for w in a.words)]
    noticed = harmless = wrong = 0
    with Pool(a.jobs) as pool:
        t = time.time()
        n, broken = unspoiled(todo, pool)
        for b in broken:
            print(f"FAILS BY ITSELF  {b}", flush=True)
        if broken:
            print(f"{len(broken)} of {n} jobs fail with nothing changed: what they would notice means nothing, so nothing was tried")
            return 2
        print(f"{n} jobs pass with nothing changed  ({time.time() - t:.0f} s)", flush=True)
        if a.control:
            return 0
        for kind, name, case, said, hit, secs in pool.imap_unordered(look, todo):
            if hit is None:                             # the case never comes, such as data without its strobe
                continue
            listed = re.sub(r"^g\[\d\]\.", "", name) in HARMLESS.get((kind, case), ("",))[0].split() or (
                (*name.split(), int(case.split()[-1])) in OWN_WORK if kind == "model" and case.startswith(("own", "line")) else False)
            bad = hit == "crash" or hit == listed
            noticed, harmless, wrong = noticed + (hit is True and not listed), harmless + (listed and not hit), wrong + bad
            verdict = "CRASHED" if hit == "crash" else "noticed" if hit else "harmless" if listed else "NOT NOTICED"
            print(f"{'WRONG ' if bad else ''}{kind:8s}{name:28s}{case:18s}{verdict}  {secs:4.0f} s  {said}", flush=True)
    print(f"{noticed} noticed, {harmless} harmless as listed, {f'{wrong} NOT as expected' if wrong else 'all as expected'}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
