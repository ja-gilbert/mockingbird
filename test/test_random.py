"""Random chip test: random host traffic and random programs on the whole chip,
through the pins of the host port, with the reference model as the oracle on
every clock. The bench is the host: it drives CS, SCK and MOSI one level a
clock, reads MISO, drives the other 13 inputs, and steps a model.Chip beside
the RTL. The model has no host port, so the bench gives it the effect of each
frame on the clock on which the port applies it (the rules are at step()).

Random, from random.Random(seed) and nothing else: the words of all four
programs (some are 16 random bits, the others are built so that programs stay
alive and meet on a few favorite pins), the 13 inputs, and the host's traffic
in rounds: engines stopped, given a few new words and a random subset of the
config registers and started again, PUSH, POP and STATUS to running engines,
CFG and PROG frames to running engines, every CTRL value, POLY and POLYH
(host command 6), LAST, the frame memory (host command 7: bytes put and
taken, pointers read and moved, RECORD, FEED and REPEAT under running engines,
PC frames), the line unit (packets from the far end of the line on pins 8 and
9, a quarter of them faulty, LINEDIV and LINECFG written under them and under
the unit's own sending), links that come and go, frames cut off
early, frames of up to 70 clocks, stretched frames, gaps, and resets at any
moment. Some frames are aimed: the bench reads the model's divider and delay
counter and starts the frame so that its effect lands on the clock of one
instruction. Host timing is legal timing only.

Compared on every clock: uo_out[6:0], uio_out and uio_oe. In every frame: each
bit the host clocks out of MISO (the ID, the status and head byte the model
had at the latch, for a MEM frame what the model's memory had there, zeros
after 24 clocks). At RTL only, the state inside the
design, for each engine on every clock (the table is inside()), and after each
reset that none of it and no register of the host port is X. An X or a Z on
anything read is a failure that names the signal. The look inside is off with
GATES=yes, where the names are a netlist's, and with RANDOM_INSIDE=0.

Counted, from the model's side: the cases in MIN. A case that never comes up
catches nothing, so a count under its minimum fails the test. The default run
is one seed and 5.2 ms, because the gate-level job runs it; the long run
(RANDOM_SEEDS=9,26,36) is for RTL, and its first 260,000 clocks are the default
run. Each has its own minimums, about a fifth of what it reaches, and 0 where
the default run does not get there. One count is 0 in both: a RECV that takes
a packet's end at the edge at which the next end arrives, which
test_usb_line_chip.py aims at.

One engine, picked by the seed, gets all 256 words before it first runs
and after that any START, LAST and far jump. The other three get 64 words,
as before 2026-12-29, and stay in them: START below 64, LAST 0 or 63, far
jumps to words below 64. A word that was never written is x in simulation,
and loading four whole memories takes 205,000 clocks, more than the default
run has.

A byte of the frame memory that was never written is x in simulation too, so
the bench keeps the memory's pointers inside the bytes written since power-up
(mem_safe()): the memory never runs full here and its pointers never wrap.
test_frame_memory_chip.py has both. The memory's own registers are not in the
look inside: the pins and every reply show them.

Not covered: a reading of the spec that the model and the RTL share; host
timing outside the legal limits, and a host that clocks through a reset; a
glitch or metastability on an input (inputs move with the clock; edges that are
seen a clock late are in tests/test_late_edges.py); protocol rules (the programs
are random); CLKDIV written to a running engine (finding 1 at cfg()); a 16-bit
divider count that wraps; gate level beyond the default run.

Run from test/:   make                               (the chip bench, this module last)
alone:            make COCOTB_TEST_MODULES=test_random
long run:         make COCOTB_TEST_MODULES=test_random RANDOM_SEEDS=9,26,36
other seeds:      RANDOM_SEEDS=5,6 (the counts are logged, not checked); RANDOM_CLOCKS=n for another length
pins only:        add RANDOM_INSIDE=0
frames, trace:    add RANDOM_DUMP=/some/file (every frame, the last 300 clocks, the counts)
"""
import math
import os
import random
import sys
from collections import Counter, deque
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mockingbird import isa, model  # noqa: E402

DEFAULT_SEEDS, LONG_SEEDS = (9,), (9, 26, 36)       # seed 9 reaches all but 18 counts in 260,000 clocks
DEFAULT_CLOCKS, LONG_CLOCKS = 260_000, 300_000         # for each seed, after the power-up reset
SEEDS = tuple(int(s) for s in os.environ.get("RANDOM_SEEDS", "").split(",") if s) or DEFAULT_SEEDS
CLOCKS = int(os.environ.get("RANDOM_CLOCKS", 0)) or (LONG_CLOCKS if os.environ.get("RANDOM_SEEDS") else DEFAULT_CLOCKS)
# which minimums count: 0 the default run, 1 the long run, None any other run (counts logged, not checked)
COL = {(DEFAULT_SEEDS, DEFAULT_CLOCKS): 0, (LONG_SEEDS, LONG_CLOCKS): 1}.get((SEEDS, CLOCKS))
INSIDE = os.environ.get("GATES") != "yes" and os.environ.get("RANDOM_INSIDE", "1") != "0"
PERIOD_NS, POWER_UP = 20, 5             # rst_n is low for five clocks before the first compare, as in test.py
TIMEOUT_MS = math.ceil(3 * len(SEEDS) * (POWER_UP + CLOCKS + 1) * PERIOD_NS / 1e6)      # 3 x the passing time
RERUN = "make COCOTB_TEST_MODULES=test_random RANDOM_SEEDS="

N, FULL = 4, isa.FIFO_DEPTH
CS, SCK, MOSI = 1 << isa.HOST_CS, 1 << isa.HOST_SCK, 1 << isa.HOST_MOSI
OTHERS = 0xFFFF & ~(CS | SCK | MOSI)    # the 13 inputs that are not the host's
# The port's two timing numbers, from model.Host: it works on a pin level three edges after the pin has it.
LATCH_D = model.Host.LATCH - (4 + 7 * 8)        # 3: status, head and the accept flags are the state after edge A + 3
APPLY_D = model.Host.APPLY - (4 + 23 * 8)       # 4: a command takes effect at edge B + 4
C_STATUS, C_PROG, C_CFG, C_PUSH, C_POP = isa.CMD_STATUS, isa.CMD_PROG, isa.CMD_CFG, isa.CMD_PUSH, isa.CMD_POP
C_CFG2, POLYH = isa.CMD_CFG2, isa.CFG2["POLYH"]
LDIV, LCFG, LON, LLOW = isa.CFG2["LINEDIV"], isa.CFG2["LINECFG"], isa.LINE_ON, isa.LINE_LOW     # the line unit
DP, DN = 1 << isa.LINE_DP, 1 << isa.LINE_DN
# LINEDIV values and the clocks of a bit they stand for: full speed at 48, 60, 50 and 54 MHz, low speed at 50 MHz
# and at 12, and two that fit nothing
LINES = ((0x0104, 4.0), (0x0105, 5.0), (0x0619, 25 / 6), (0x0209, 4.5), (0x0364, 100 / 3), (0x0108, 8.0),
         (0x0507, 1.4), (0x1043, 67 / 16))
C_PEEK, FBREG = isa.CMD_PEEK, isa.FALLBACK_REG  # read-back, and engine 0's FALLBACK in the second bank
C_MEM, MSET, MBYTES = isa.CMD_MEM, isa.MEM_SET, isa.MEM_BYTES       # the frame memory
M_PUT, M_GET, M_WP, M_RP, M_BEGIN, M_END, M_ROUTE, M_PC = (isa.MEM[n] for n in (
    "PUT", "GET", "WP", "RP", "BEGIN", "END", "ROUTE", "PC"))
REC, FEED, REPEAT = isa.ROUTE_RECORD, isa.ROUTE_FEED, isa.ROUTE_REPEAT
SMALL = 64                              # words of an engine that is not the big one
CLKDIV, CTRL, START, SHIFT, JMPPIN, PTR, LINK, POLY = (isa.CFG[n] for n in (
    "CLKDIV", "CTRL", "START", "SHIFT", "JMPPIN", "PTR", "LINK", "POLY"))
POLYS = (0xA001, 0x8408, 0x4CD1, 0x008C, 0x0048, 0x0014)   # CRC-16, CCITT, CAN, 1-Wire, MMC, USB CRC5
REG = {v: k for k, v in isa.CFG.items()}
CMD = ("STATUS", "PROG", "CFG", "PUSH", "POP", "PEEK", "CFG2", "MEM")
FAV = (1, 9, 12)                        # favorite pins of the generated OUT and SETP, so that engines meet on one
RESET_EVERY = (8_000, 40_000)           # clocks from one reset to the next
OPK, CMDK, CFGK, CTRLK = ([f"{f}.{i}" for i in range(n)] for f, n in (("op", 16), ("cmd", 8), ("cfg", 8), ("ctrl", 8)))
MEMK = [f"mem.{n}" for n in ("put", "get", "wp", "rp", "begin", "end", "route", "pc")]
LOOK = ("pc", "x", "y", "isr", "osr", "crc", "delay", "stalled", "RUN", "CLKDIV", "START", "LAST", "SHIFT",
        "JMPPIN", "LINK", "POLY and POLYH", "PTR", "RX_OVF", "divider", "TX level", "RX level")

# ---- the minimum for every count: (default run, long run), about a fifth of what each reaches
MIN_SHARE = 0.25                        # instructions completed for each attempt, every engine
# MIN-BEGIN
MIN = {
    "aim.clrovf_drop": (1, 1), "aim.pop_drop": (1, 1), "aim.pop_push": (1, 1), "aim.push_pull": (1, 2),
    "aim.stop_exec": (2, 8), "case.clkdiv_hi": (26, 29), "case.host_pin": (599, 5982), "case.mov_rop": (7, 128),
    "case.mov_rsrc": (392, 2070), "cfg.0": (5, 21), "cfg.1": (26, 89), "cfg.2": (6, 20), "cfg.3": (2, 5),
    "cfg.4": (1, 4), "cfg.5": (10, 34), "cfg.6": (2, 11), "cfg.7": (4, 10), "cfg2.keeps_poly": (1, 2),
    "cfg2.line_other": (1, 1), "cfg2.linecfg": (4, 9), "cfg2.linediv": (2, 7), "cfg2.other": (3, 6),
    "cfg2.polyh": (1, 4), "cfg2.wider": (1, 3), "clr.crc": (3, 8), "clr.crcb": (1, 1), "clr.delay": (5, 16),
    "clr.link_in": (1, 2), "clr.link_out": (1, 2), "clr.mem_in": (1, 1), "clr.mem_out": (1, 2),
    "clr.running": (4, 17), "clr.stalled": (2, 7), "cmd.0": (1, 4), "cmd.1": (122, 372), "cmd.2": (58, 197),
    "cmd.3": (10, 30), "cmd.4": (8, 30), "cmd.5": (4, 16), "cmd.6": (11, 27), "cmd.7": (17, 111),
    "crc.host_pin": (3, 3), "crc.no_xor": (432, 1299), "crc.ones": (162, 668), "crc.ones_above": (4, 95),
    "crc.ones_narrow": (71, 223), "crc.ones_wide": (0, 133), "crc.src0": (55, 231), "crc.src1": (77, 580),
    "crc.src2": (352, 768), "crc.src3": (254, 601), "crc.swap": (62, 178), "crc.xor": (306, 882),
    "crc.xor_narrow": (122, 286), "crc.xor_wide": (7, 11), "crc.zeros": (114, 413), "crcb.isr": (285, 855),
    "crcb.osr": (120, 872), "crcb.rev": (401, 1690), "crcb.step": (3955, 32210), "crcb.step_xor": (1314, 4070),
    "ctrl.0": (6, 19), "ctrl.1": (5, 19), "ctrl.2": (1, 2), "ctrl.3": (10, 36), "ctrl.4": (2, 6), "ctrl.5": (1, 1),
    "ctrl.6": (1, 2), "ctrl.7": (1, 1), "fb.exec": (60, 185), "fb.exec_high": (33, 74), "fb.off": (1, 1),
    "fb.on": (1, 1), "fb.other": (0, 1), "fb.running": (1, 2), "frame.cut23": (1, 3), "frame.gap": (12, 40),
    "frame.long56": (1, 6), "frame.short": (5, 16), "frame.slow": (9, 34), "jmpf.bits": (380, 22431),
    "jmpf.far": (1004, 5340), "jmpf.jumped": (2337, 23380), "jmpf.on": (247, 1830), "last.above": (54, 4872),
    "last.jump": (0, 2), "last.then_0": (47, 49), "latch.head_linked": (1, 1), "limit.count": (1843, 2422),
    "limit.fallback": (0, 1), "limit.keeps_x": (1311, 11182), "limit.out": (146, 174),
    "limit.out_at_once": (79, 346), "limit.pin": (27, 105), "limit.pin_first": (116, 498),
    "line.both_high": (884, 1873), "line.both_low": (763, 1675), "line.byte": (46, 195), "line.div_packet": (1, 1),
    "line.div_sending": (1, 1), "line.end": (55, 141), "line.eop": (57, 1289), "line.error": (13, 29),
    "line.fell_dn": (657, 1592), "line.fell_dp": (644, 1579), "line.idle": (57, 1289),
    "line.level_held": (555, 1169), "line.lost": (34, 76), "line.low": (1, 2), "line.low_start": (24, 1179),
    "line.next": (35, 553), "line.off": (1, 1), "line.off_flags": (1, 1), "line.off_packet": (1, 1),
    "line.off_sending": (1, 1), "line.on": (1, 4), "line.start": (57, 1290), "line.stuff": (1, 9),
    "line.stuffed": (11, 50), "line.sync": (79, 189), "line.turned_off": (1, 1), "link.blocked": (1260, 3569),
    "link.kept": (223, 223), "link.kept_full": (221, 221), "link.move": (9, 58), "link.pull": (0, 1),
    "link.push": (0, 1), "link.self": (0, 7), "link.src_hi": (8, 35), "mem.begin": (1, 3), "mem.both": (0, 1),
    "mem.end": (1, 2), "mem.feed": (20, 168), "mem.feed_link": (90, 1170), "mem.feed_on": (1, 3),
    "mem.feed_pull": (1, 1), "mem.feed_wait": (1168, 10387), "mem.get": (1, 10), "mem.get_closed": (0, 1),
    "mem.get_empty": (0, 1), "mem.get_loop": (0, 1), "mem.get_ok": (1, 8), "mem.kept_off": (0, 0),
    "mem.loop": (0, 23), "mem.pc": (1, 2), "mem.put": (8, 58), "mem.put_closed": (0, 1), "mem.put_ok": (8, 57),
    "mem.put_read": (1, 1), "mem.read_ptr": (1, 6), "mem.rec_link": (324, 324), "mem.rec_on": (1, 3),
    "mem.rec_push": (1, 3), "mem.record": (14, 253), "mem.repeat_on": (1, 2), "mem.reply_head": (11, 61),
    "mem.reply_pc": (1, 2), "mem.reply_ptr": (3, 17), "mem.route": (3, 15), "mem.rp": (1, 8), "mem.rp_take": (1, 1),
    "mem.same_engine": (1, 1), "mem.set_head": (2, 10), "mem.set_rp": (1, 6), "mem.set_wp": (1, 6),
    "mem.wp": (2, 10), "mem.wp_write": (1, 3), "mov.crch": (253, 467), "mov.crcl": (88, 334), "op.0": (3396, 13635),
    "op.1": (599, 1866), "op.2": (3154, 14849), "op.3": (2479, 8060), "op.4": (2298, 10762), "op.5": (1004, 8226),
    "op.6": (2884, 15392), "op.7": (2541, 7470), "op.8": (4790, 17842), "op.9": (3879, 14431),
    "op.10": (2584, 25211), "op.11": (63, 262), "op.12": (2498, 12152), "op.13": (564, 4600), "op.14": (376, 2691),
    "op.15": (1377, 3178), "page.0": (19263, 95113), "page.1": (15003, 57467), "page.2": (75, 280),
    "page.3": (40, 296), "page.4": (2, 3612), "page.5": (10, 1046), "page.6": (27, 1736), "page.7": (71, 1080),
    "peek.fallback": (1, 1), "peek.high": (1, 2), "peek.kept_off": (0, 0), "peek.reply": (3, 10),
    "peek.reply_other": (1, 1), "peek.running": (2, 8), "peek.stopped": (2, 8), "peek.then_run": (1, 1),
    "peek.wrap": (0, 1), "pin.dir_conflict": (37, 122), "pin.out_conflict": (47, 150), "poly.clears_polyh": (1, 2),
    "pop.empty": (1, 9), "pop.link": (1, 1), "pop.ok": (6, 19), "prog.after_cmd5": (1, 2),
    "prog.after_ignored": (1, 1), "prog.after_peek": (0, 1), "prog.running": (1, 6), "prog.stopped": (121, 366),
    "push.fed": (1, 1), "push.full": (1, 1), "push.link": (1, 1), "push.ok": (9, 27),
    "rdiff.CLKDIV": (19811, 66598), "rdiff.JMPPIN": (81, 873), "rdiff.LINK": (6, 17), "rdiff.POLY": (2065, 7560),
    "rdiff.PTR": (89, 270), "rdiff.RX_OVF": (104, 310), "rdiff.SHIFT": (4173, 15541), "rdiff.START": (1, 8),
    "recv.byte": (46, 193), "recv.byte_end": (10, 20), "recv.byte_new": (1, 1), "recv.end": (17, 69),
    "recv.end_far": (1, 4), "recv.end_new": (0, 0), "recv.none": (0, 11994), "rst.crc": (1, 3),
    "rst.fallback": (1, 1), "rst.line": (1, 2), "rst.line_sending": (1, 1), "rst.mem": (1, 2),
    "rst.mem_write": (1, 1), "rst.mid_frame": (1, 2), "rst.n": (1, 3), "rst.peeked": (1, 1), "rst.route": (1, 1),
    "rst.run_alone": (1, 6), "ruse.CLKDIV": (23853, 94108), "ruse.JMPPIN": (206, 1234), "ruse.LINK": (7, 23),
    "ruse.POLY": (2615, 9663), "ruse.PTR": (90, 271), "ruse.SHIFT": (4603, 19171), "ruse.START": (2, 11),
    "send.first": (52, 407), "send.late": (0, 214), "send.none": (2405, 10306), "send.off": (1, 1),
    "send.ok": (93, 1844), "start.new_last": (1, 1), "wait.pull": (120, 2033), "wait.push": (2891, 23195),
    "wait.recv": (4991, 36069), "wait.send": (220, 3810), "wait.wait": (9170, 22139), "wrap.255>0": (1, 53),
    "wrap.31>32": (203, 1214), "wrap.63>0": (1192, 5521), "wrap.63>64": (5, 11),
}
# MIN-END


def val(sig):
    """A signal as an integer. An X or a Z is a failure that names the signal."""
    v = sig.value
    if not v.is_resolvable:
        raise AssertionError(f"{sig._path} is {v} (X/Z)")
    return int(v)


def inside(dut):
    """The one table of paths inside the RTL. For each engine the registers in the order of LOOK (the two
    FIFO levels are write pointer less read pointer), POLYH last, and the head of each FIFO. Then the host
    port's registers. start is the START register as the host wrote it, LAST in its bits 15:8."""
    u = dut.user_project
    regs, heads = [], []
    for i in range(N):
        g = u.g[i]
        regs.append([g.core.pc, g.core.x, g.core.y, g.core.isr, g.core.osr, g.core.crc, g.core.delay,
                     g.core.stalled, u.run[i], u.clkdiv[i], u.start[i], u.shift[i], u.jmppin[i], u.link[i],
                     u.poly[i], u.ptr[i], u.rx_ovf[i], g.divcnt, g.txf.wp, g.txf.rp, g.rxf.wp, g.rxf.rp,
                     u.polyh[i]])
        heads.append((g.txf.rdata, g.rxf.rdata))
    port = [getattr(u.host, n) for n in ("sck_d", "sh_in", "sh_out", "cnt", "eng", "latch", "cmd_valid",
                                         "accept_push", "accept_pop")]
    return regs, heads, port


def gen_word(r, pc, top, line=False):
    """One program word for address pc. Eight in a hundred are 16 random bits: every opcode, reserved code,
    ignored bit, count and delay. The others are built: short delays, PUSH and PULL nearly always NOBLOCK, no
    JMP to a lower address, OUT and SETP mostly on the favorite pins, WAIT and IN often on the host's own
    pins, which always move. A host frame takes 196 clocks or more, so a program has to live by itself.
    top: the engine holds words 0 to top - 1, and no far jump goes beyond them. line: the engine has the line
    unit, so RECV is built too; on another engine it would stall for good, and only a random word is one."""
    if r.random() < 0.08:
        w = r.getrandbits(16)
        if w >> 12 == isa.RECV and not line and r.random() < 0.9:
            w ^= 0x7000                 # SEND: an engine without the unit waits in a RECV for good, so one is rare
        if w >> 12 in (isa.JMPF, isa.RECV):
            w = w & ~0xFF | (w & 0xFF) % top
        return w & ~0x80 if w >> 12 in (isa.PUSH, isa.PULL) and r.random() < 0.8 else w
    k = r.random()
    dly = 0 if k < 0.85 else r.randrange(1, 4) if k < 0.95 else r.randrange(16)
    junk = r.getrandbits(7) if r.random() < 0.3 else 0      # for the bits the spec calls ignored
    op = r.choices(range(14), (12, 4, 14, 14, 13, 11, 11, 8, 13, 10, 5, 1 if line else 0, 3, 3))[0]
    lo = pc & 31
    if op == isa.JMP and lo == 31:
        op = isa.SET
    if op == isa.JMPF:                                      # X-- and Y-- on the spot, the others some words on, into
        cond = r.randrange(8)                               # this page or the next two; one in ten to any word
        target = (pc if cond in (2, 4) and r.random() < 0.6 else r.randrange(top) if r.random() < 0.1
                  else (pc + r.randrange(1, 70)) % top)
        return isa.encode_jmpf(cond, target) | (junk & 1) << 8
    if op == isa.RECV:                                      # the label a packet's end leads to: some words on
        return isa.encode(op, dly, (pc + r.randrange(1, 40)) % top)
    if op == isa.SEND:
        return isa.encode(op, dly, junk if r.random() < 0.5 else 0)
    if op == isa.CRCB:
        return isa.encode(op, dly, (junk << 1 & 0xFE if r.random() < 0.5 else 0) | r.getrandbits(1))
    if op == isa.JMP:                                       # forward, or X-- and Y-- on the spot: no built word
        cond = r.randrange(8)                               # goes back, so pc runs on through both pages for good
        arg = cond << 5 | (lo if cond in (2, 4) and r.random() < 0.6 else r.randrange(lo + 1, 32))
    elif op == isa.WAIT:
        arg = r.getrandbits(2) << 6 | junk & 0x30 | (r.choice((5, 6, 6, 7)) if r.random() < 0.5 else r.randrange(16))    # LIMIT for half
    elif op == isa.IN:
        arg = ((r.random() < 0.2) << 7 | (r.randrange(3, 8) if r.random() < 0.4 else r.randrange(16)) << 3
               | r.randrange(8))
    elif op == isa.OUT:
        fav = r.random() < 0.6
        arg = ((r.random() < 0.3) << 7 | (r.choice(FAV) if fav else r.randrange(16)) << 3
               | (r.randrange(1, 4) if fav else r.randrange(8)))
    elif op in (isa.PUSH, isa.PULL):
        arg = (r.random() < 0.005) << 7 | junk             # blocking is rare: the FIFOs are full or empty most of
                                                            # the time, and a host frame is 196 clocks away
    elif op == isa.MOV:
        arg = r.getrandbits(8) if r.random() < 0.4 else (
            r.randrange(4) << 5 | (3 if r.random() < 0.1 else r.randrange(3)) << 3    # operation 3 and source 5 are
            | (5 if r.random() < 0.1 else r.choice((0, 1, 2, 3, 4, 6, 7))))          # reserved: NOPs (e13, e14)
    elif op == isa.SET:
        arg = r.getrandbits(1) << 7 | (r.randrange(128) if r.random() < 0.3 else r.randrange(8))
    elif op == isa.CRC:                                     # a load one time in eight, or the register is mostly 0
        # ONES six times in ten, ZEROS two, SWAP with either bit 0 two
        arg = (0x80 | junk & 0x7C | r.choices((1, 0, 2, 3), (6, 2, 1, 1))[0] if r.random() < 0.15
               else junk & 0x7C | r.randrange(4))
    else:                                                   # SETP
        arg = ((r.random() < 0.3) << 7 | r.getrandbits(1) << 6 | junk & 0x30
               | (r.choice(FAV) if r.random() < 0.6 else r.randrange(16)))
    return isa.encode(op, dly, arg)


def pump_words(kind, a, pin=8):
    """A short loop at address a. "pull": PULL NOBLOCK, the byte to pins 8 to 15, JMP. "push": pins 8 to
    15 into ISR, PUSH NOBLOCK, JMP. Each with a delay of 15: at CLKDIV 13 or more an instruction comes less
    often than a host frame, so a frame can be aimed at it. "wait" is "pull" with a blocking PULL. "blink": one
    pin's level set and cleared, its direction set and cleared, JMP, with no delay."""
    if kind == "blink":
        return (*(isa.encode(isa.SETP, 0, d << 7 | v << 6 | pin) for d in (0, 1) for v in (1, 0)),
                isa.encode(isa.JMP, 0, a & 31))
    body = ((isa.encode(isa.IN, 15, 8 << 3), isa.encode(isa.PUSH, 15, 0)) if kind == "push" else
            (isa.encode(isa.PULL, 15, 0x80 * (kind == "wait")), isa.encode(isa.OUT, 15, 8 << 3)))
    return (*body, isa.encode(isa.JMP, 15, a & 31))


def line_wave(r, data, per, low=False, fault=None):
    """A packet on the line as its far end sends it: (D+, D-) for each clock. Idle, the eight bits of SYNC,
    the bytes with bit 0 first and a 0 stuffed after six 1s (the last bit of SYNC is the first of them), both
    lines low for two bit times and idle again. per is the clocks of a bit, off by up to 2 % here, and now and
    then an edge comes a clock early or late. In three packets of ten the two lines cross apart at most of
    the crossings: for a clock or more, up to half a bit, both are low (the one that rises waits) or both
    are high (the one that falls waits). fault: "stuff" leaves the stuffed bits out, "cut" lets the
    packet stop in a byte with the lines idle, "short" makes the end one bit time long, "sync" sends three
    bits of SYNC, "end" is two bit times of both lines low and no packet."""
    j = (0, 1) if low else (1, 0)
    k = (j[1], j[0])
    per *= r.uniform(0.98, 1.02)
    jitter = r.random() < 0.3
    apart = r.random() < 0.3
    bits, ones = [0] * (2 if fault == "sync" else 7) + [1], 1
    for byte in data:
        for n in range(8):
            b = byte >> n & 1
            bits.append(b)
            ones = ones + 1 if b else 0
            if ones == 6 and fault != "stuff":
                bits.append(0)
                ones = 0
    if fault == "cut":
        bits = bits[:r.randrange(9, max(10, len(bits)))]
    levels = [j] * r.randrange(2, 9)
    if fault != "end":
        for b in bits:
            levels.append(levels[-1] if b else (k if levels[-1] == j else j))
    if fault != "cut":
        levels += [(0, 0)] * (1 if fault == "short" else 2)
    levels += [j] * r.randrange(1, 5)
    wave, t = [], 0.0
    for lv in levels:
        t += per
        n = round(t) - len(wave) + (r.choice((-1, 1)) if jitter and r.random() < 0.2 else 0)
        wave += [lv] * max(1, n)
    if apart:
        for c in [c for c in range(1, len(wave)) if wave[c] != wave[c - 1] and (0, 0) not in (wave[c], wave[c - 1])]:
            if r.random() < 0.7:
                both, now = r.choice(((0, 0), (1, 1))), wave[c]
                for i in range(c, min(len(wave), c + r.randrange(1, max(2, int(per // 2) + 1)))):
                    if wave[i] != now:
                        break
                    wave[i] = both
    return wave


def frame(cmd, eng, reg=0, data=0, pre=0, fast=False):
    """One host frame for the traffic: pre idle clocks first. fast: 24 clocks at the fastest legal timing.
    Otherwise next_frame() may cut it off, lengthen it or stretch it."""
    return cmd, eng, reg, data & 0xFFFF, pre, fast


class Bench:
    """One seed: a power-up reset, then CLOCKS clocks of traffic on the chip and on a model.Chip."""

    def __init__(self, dut, seed, did, dump):
        self.dut, self.seed, self.did, self.dump = dut, seed, did, dump
        self.r = random.Random(seed)
        self.big = self.r.randrange(N)  # the engine with all 256 words
        self.top = [isa.DEPTH if i == self.big else SMALL for i in range(N)]
        self.fall = FallingEdge(dut.clk)
        self.s_uo, self.s_uio, self.s_oe = dut.uo_out, dut.uio_out, dut.uio_oe
        if INSIDE:
            self.regs, self.heads, self.port = inside(dut)
        self.c = self.frames = 0
        self.ticks, self.waits, self.done, self.runs = [0] * N, [0] * N, [0] * N, [0] * N
        self.recent = deque(maxlen=4)   # the last host frames, for a failure message
        self.tail = deque(maxlen=300)   # the last clocks, for RANDOM_DUMP
        self.chip = model.Chip(nengines=N)
        self.loaded, self.rst_at, self.renewed = False, -1, [0] * N
        self.traps = [set() for _ in range(N)]      # the JMP of each loop that pump() left in a memory
        self.known = [bytearray(isa.DEPTH) for _ in range(N)]   # the words written since power-up: a PEEK of another is X
        self.peek_eng = self.after_peek = -1        # the engine whose word the read-back register holds; of the last frame
        self.turn = self.lturn = self.mturn = self.aturn = self.uturn = 0   # chat, link, memory and line rounds take turns through their variants
        self.lq, self.lidle = deque(), None     # the line's far end: the levels of pins 8 and 9 for the next clocks, and its idle level in a line round
        self.lpre = (False, False, False)       # the unit's three flags before this clock's edge
        self.high = 0                   # the frame memory's bytes below this address were written since power-up
        self.mplan = (False, False)     # what the memory records and feeds at the edge of this clock
        self.host, self.uo, self.other, self.t_inp = CS, 0, 0, 0
        self.d_ui = self.d_uio = self.d_rst = None
        self.wlog = []                  # the pin writes of one clock: ((to direction, pin), value)

    async def run(self):
        """-> None, or the one message of the first failure."""
        try:
            self.reset(POWER_UP, power_up=True)
            for _ in range(POWER_UP + CLOCKS):
                await self.step()
        except AssertionError as ex:
            return (f"seed {self.seed} clock {self.c}: {str(ex)[:330]}; last frames (clock, command, engine, "
                    f"register, data, SCK clocks) {' | '.join(self.recent)}; rerun: {RERUN}{self.seed}")

    # ---- one clock
    async def step(self):
        """Clock c: the bench puts levels on the pins, rising edge c + 1 takes them, and at the falling edge
        after it the outputs are read and the model has made the same step. When things happen (the first two
        numbers are model.Host's, the rest is src/project.v read against the spec, each listed in the report
        of stage 2 as a rule the spec does not state):
        - A frame's 8th SCK rise in clock A: status, head and the accept flags are the state after edge A + 3.
        - Its 24th rise in clock B: the command takes effect at edge B + 4. At that edge the engine still
          executes under the old RUN and registers, a PUSH lands behind a PULL of the same edge, and a POP
          comes too late for a PUSH NOBLOCK that finds the FIFO full.
        - CTRL: RUN and CLR_OVF at edge B + 4 (a drop at that edge keeps RX_OVF: isa-v1), CLR at edge B + 5.
        - rst_n low in clock c: everything but the program memory is in its reset state after edge c + 1."""
        c, r = self.c, self.r
        if c == self.rst_at:
            self.reset(r.randrange(1, 5))
        rst = self.rst_left > 0
        # ---- the host's three pins
        if self.wi == len(self.wave):
            self.next_frame()
        host = self.wave[self.wi]
        self.wi += 1
        if host & SCK and not self.host & SCK:
            self.miso()
        self.host = host
        if c == self.latch_at:
            self.latch()
        # ---- the other 13 inputs: new on every clock for a while, then held, then one bit now and then
        if self.t_inp == 0:
            self.t_inp, self.inp_mode = r.randrange(20, 300), r.choice((0, 0, 1, 2, 2))
        self.t_inp -= 1
        if self.inp_mode == 0:
            self.other = r.getrandbits(16) & OTHERS
        elif self.inp_mode == 2 and r.random() < 0.1:
            self.other ^= 1 << r.choice((0, 1, 2, 3, 4, 8, 9, 10, 11, 12, 13, 14, 15))
        e0, ln = self.chip.engines[0], self.chip.line
        if (not self.lq and not rst and ln.cfg & LON and e0.run and e0.stalled and e0.word_at_pc() >> 12 == isa.RECV
                and r.random() < 0.25):
            self.talk()                 # engine 0 listens: the far end of the line has something to say
        inp = self.other | host
        if self.lq or self.lidle:       # the far end of the line has pins 8 and 9: a packet, or idle
            dp, dn = self.lq.popleft() if self.lq else self.lidle
            inp = inp & ~(DP | DN) | dp * DP | dn * DN
        ui, uio = inp & 0xFF, inp >> 8
        if ui != self.d_ui:
            self.d_ui = self.dut.ui_in.value = ui
        if uio != self.d_uio:
            self.d_uio = self.dut.uio_in.value = uio
        if self.d_rst != (not rst):
            self.d_rst = not rst
            self.dut.rst_n.value = int(not rst)
        await self.fall
        self.uo, uio_out, oe = val(self.s_uo), val(self.s_uio), val(self.s_oe)
        # ---- the model's clock
        if rst:
            self.rst_left -= 1
        else:
            self.clock_model(inp)
        pins = self.chip.pins
        if self.dump:
            ln = self.chip.line
            self.tail.append(f"{c} in {inp:04x} rst_n {int(not rst)} out {pins.out:04x} oe {pins.oe:02x} | line cfg {ln.cfg} "
                             f"div {ln.div:04x} ph {ln.phase} st {ln.state} pkt {int(ln.packet)} w {int(ln.waits)} "
                             f"e {int(ln.ended)} h {int(ln.held)} {' '.join(ln.events)}" + "".join(
                f" | pc {e.pc} x {e.x} y {e.y} isr {e.isr} osr {e.osr} crc {e.crc:08x} dly {e.delay} st {int(e.stalled)} "
                f"run {int(e.run)} div {e.cnt} step {e.step} tx {len(e.tx)} rx {len(e.rx)}" for e in self.chip.engines))
        if self.quiet:                  # power-up: in a gate-level simulation the first edges come out of X
            self.quiet -= 1
        else:
            got, want = (self.uo & 0x7F, uio_out, oe), (pins.out & 0x7F, pins.out >> 8, pins.oe)
            if got != want:             # output 7 is MISO, and the model never sets it
                raise AssertionError(", ".join(f"{n} rtl {a:#04x} model {b:#04x}" for n, a, b in zip(
                    ("uo_out[6:0]", "uio_out", "uio_oe"), got, want) if a != b))
            if INSIDE:
                self.look(rst)
        if not c & 4095:
            self.chip.trace.clear()     # the model keeps one entry a clock
        self.c = c + 1

    def clock_model(self, inp):
        c, chip, did = self.c, self.chip, self.did
        engs, pins = chip.engines, chip.pins
        pins.inp = inp                  # all 16 levels: engines read the host's pins too
        ce = None
        if c == self.clr_at:            # the clock of a CLR: the engine does not execute. model.Engine does all
            ce = engs[self.clr_eng]     # of CTRL at once, so the bench holds it for this clock and clears it after.
            run, ce.run = ce.run, False
            did["clr.stalled"] += ce.stalled
            did["clr.delay"] += ce.delay > 0
            did["clr.crc"] += ce.crc > 0
            did["clr.crcb"] += ce.step > 0
        att = []                        # the engines that try an instruction at this edge, as they stood before it
        for e in engs:
            if e.run:
                self.runs[e.index] += 1
            if e.run and e.cnt == (e.clkdiv or 1) - 1:
                self.ticks[e.index] += 1
                if not e.delay:
                    att.append((e, e.pc, e.word_at_pc(), len(e.tx), len(e.rx), e.crc, e.x, e.stalled))
        moves = self.link_tally() if self.links else ()
        mem = chip.memory
        if mem.route & (REC | FEED):    # what the memory does at this edge, from the state before it
            self.mplan = rec, feed = mem.plan()
            src, dst = mem._src(), mem._dst()
            did["mem.record"] += rec
            did["mem.feed"] += feed
            did["mem.both"] += rec and feed
            did["mem.loop"] += feed and bool(mem.route & REPEAT) and mem.rp == mem.end
            did["mem.rec_link"] += src is not None and bool(src.rx) and src.rx_linked()
            did["mem.feed_link"] += dst is not None and mem.head is not None and dst.tx_linked()
            did["mem.feed_wait"] += dst is not None and mem.head is not None and len(dst.tx) >= FULL
            for e, _, word, ntx, nrx, *_ in att:
                did["mem.feed_pull"] += feed and e is dst and word >> 12 == isa.PULL and ntx > 0
                did["mem.rec_push"] += rec and e is src and word >> 12 == isa.PUSH and nrx < FULL
        else:
            self.mplan = (False, False)
        s2, ln = pins.s2, chip.line
        self.lpre = (ln.waits, ln.ended, ln.held)
        was = (ln.dp_was, ln.dn_was, ln.level, ln.packet and not ln.sending())
        self.wlog.clear()
        chip.clock()
        for ev in ln.events:            # what the unit did at this edge, by the model's names
            did["line." + ev] += 1
            did["line.low_start"] += ev == "start" and bool(ln.cfg & LLOW)
        if was[3] and ln.packet:        # the two lines apart inside a packet that goes on, as the unit saw them
            dp, dn = ln.dp_was, ln.dn_was
            did["line.fell_dp"] += was[0] and not dp and not (was[1] and not dn)       # one line fell and the other
            did["line.fell_dn"] += was[1] and not dn and not (was[0] and not dp)       # did not at this edge
            did["line.both_low"] += not dp and not dn                                   # and it was no look
            did["line.both_high"] += dp and dn
            did["line.level_held"] += dp and dn and not ln.level                        # D+ is high and the level is not
        for a in att:
            self.tally(s2, *a)
        for s, d in moves:              # a link and an engine on one FIFO in one clock
            for e, _, word, ntx, nrx, *_ in att:
                if not e.stalled:
                    did["link.pull"] += e is d and word >> 12 == isa.PULL and ntx > 0
                    did["link.push"] += e is s and word >> 12 == isa.PUSH and nrx < FULL
        if len(self.wlog) > 1:          # two engines, one pin, different values: the higher engine wins
            seen = {}
            for k, v in self.wlog:
                if seen.setdefault(k, v) != v:
                    seen[k] = v
                    did["pin.dir_conflict" if k[0] else "pin.out_conflict"] += 1
        if c == self.apply_at:
            self.apply(att)
        if ce:                          # a byte a link moved into the cleared TX FIFO at this edge is lost with
            for s, d in moves:          # the rest, a byte it took out of the cleared RX FIFO still arrives
                did["clr.link_in"] += d is ce
                did["clr.link_out"] += s is ce
            did["clr.mem_in"] += self.mplan[1] and mem._dst() is ce    # the same for a byte the memory fed
            did["clr.mem_out"] += self.mplan[0] and mem._src() is ce   # or recorded at this edge
            ce.clr()
            ce.run = run

    def link_tally(self):
        """Count what the links do in this clock, from the FIFOs as they stand before it. -> the model's moves"""
        did, engs = self.did, self.chip.engines
        moves = self.chip._link_moves()
        moved, busy = {d.index for _, d in moves}, {s.index for s, _ in moves}
        for d in engs:
            s = engs[d.link & 3]
            if d.link & isa.LINK_EN and s.rx:
                if d.index in moved:
                    did["link.move"] += 1
                    did["link.self"] += s is d
                    did["link.src_hi"] += s.index >= 2
                elif len(d.tx) < FULL:  # room, and no byte: a higher engine has the source
                    did["link.kept"] += 1
                    did["link.kept_full"] += s.index not in busy     # ...also while its own TX FIFO is full
                else:
                    did["link.blocked"] += s.index not in busy
        return moves

    def tally(self, s2, e, pc0, word, ntx, nrx, crc0, x0, stalled0):
        """Count one execution attempt, from the model's side. s2 is the input vector the engine saw, and crc0,
        x0 and stalled0 are the CRC register, X and STALLED before it."""
        i, did = e.index, self.did
        op, arg = word >> 12, word & 0xFF
        limit = op == isa.WAIT and bool(arg & isa.WAIT_LIMIT)       # docs/isa-v1.md, "WAIT with a limit"
        if limit:
            did["limit.fallback"] += e.fallback
        if op == isa.CRCB and e.step:   # one of the seven ticks on which a CRCB takes in a bit and stays
            did["crcb.step"] += 1
            did["crcb.step_xor"] += e.crc != crc0 >> 1
            return
        if e.stalled:                   # five things stall
            self.waits[i] += 1
            did["wait." + {isa.WAIT: "wait", isa.PULL: "pull", isa.PUSH: "push", isa.RECV: "recv", isa.SEND: "send"}[op]] += 1
            did["recv.none"] += op == isa.RECV and i > 0            # an engine with no unit: for good
            did["limit.count"] += limit                             # a tick on which X counted
            did["limit.keeps_x"] += op == isa.WAIT and not limit and x0 > 0     # and without LIMIT X holds
            return
        if limit:                       # how it ended: the limit after a stall or at once with X = 0, or the input
            there = s2 >> (arg & 15) & 1 == arg >> 7
            did["limit.pin" if there and stalled0 else "limit.pin_first" if there else "limit.out" if stalled0 else "limit.out_at_once"] += 1
        self.done[i] += 1
        did[OPK[op]] += 1
        if op == isa.RECV:              # the line unit's three instructions: docs/isa-v1.md, "Line unit"
            ev = self.chip.line.events
            if self.lpre[0]:            # a byte waited
                did["recv.byte"] += 1
                did["recv.byte_new"] += "byte" in ev                # and the next one came at this very edge
                did["recv.byte_end"] += self.lpre[1]                # with a packet's end waiting behind it
            else:
                did["recv.end"] += 1
                did["recv.end_new"] += "end" in ev or "error" in ev
                did["recv.end_far"] += e.pc >> 5 != pc0 >> 5
        elif op == isa.SEND:
            ln = self.chip.line
            did["send.none" if i else "send.ok" if ln.cfg & LON else "send.off"] += 1
            did["send.late"] += i == 0 and "eop" in ln.events       # the packet ended at the edge of the SEND
            did["send.first"] += i == 0 and bool(ln.cfg & LON) and not ln.sending()
        elif op == isa.CRCB:
            did["crcb.isr" if arg & 1 else "crcb.osr"] += e.poly > 0
            did["crcb.rev"] += e.poly > 0 and not (e.in_right if arg & 1 else e.out_right)
            self.use(i, "POLY")
        if e.fallback:                  # engine 0 on its flip-flop copy
            did["fb.exec"] += 1
            did["fb.exec_high"] += pc0 >= isa.FALLBACK_WORDS      # the copy as it shows again above word 31
        did["case.clkdiv_hi"] += e.clkdiv > 255  # stage 3: p44, a CLKDIV write that keeps 8 bits, passed without it
        if op == isa.MOV and arg >> 5 <= 3 and arg >> 3 & 3 <= 2 and arg & 7 == 5:     # the reserved source: a NOP (e14),
            did["case.mov_rsrc"] += (e.x, e.y, e.isr, e.osr)[arg >> 5] != 0    # seen where the register is not 0
        if op == isa.MOV and arg >> 5 <= 3 and arg >> 3 & 3 == 3 and arg & 7 != 5:     # the reserved operation (e13):
            reg = (e.x, e.y, e.isr, e.osr, 0, None, e.crc & 0xFF, e.crc >> 8 & 0xFF)   # a NOP, seen where a copy would
            did["case.mov_rop"] += reg[arg >> 5] != reg[arg & 7]               # change the register
        if op == isa.MOV and arg >> 5 <= 3 and arg >> 3 & 3 <= 2 and arg & 7 >= 6:     # a byte of the CRC register that
            did["mov.crcl" if arg & 7 == 6 else "mov.crch"] += e.crc & 0xFF != e.crc >> 8 & 0xFF   # is not the other one
        if op == isa.CRC:
            self.use(i, "POLY")
            top = e.poly.bit_length()   # the width that POLY gives the register
            if arg >> 7 and arg & 2:    # SWAP, seen where the halves differ and ONES would give another value
                did["crc.swap"] += e.crc != crc0 and e.crc != isa.crc_ones(e.poly)
            elif arg >> 7:
                did["crc.ones" if arg & 1 else "crc.zeros"] += e.crc != crc0
                did["crc.ones_narrow"] += arg & 1 and 0 < top < 16 and e.crc != crc0
                did["crc.ones_wide"] += arg & 1 and top > 16 and e.crc != crc0
                did["crc.ones_above"] += arg & 1 and crc0 >> top > 0
            elif e.poly:
                xor = e.crc != crc0 >> 1
                did[f"crc.src{arg & 3}"] += xor or crc0 > 1     # the register moved
                did["crc.xor"] += xor
                did["crc.xor_narrow"] += xor and top < 16
                did["crc.xor_wide"] += xor and top > 16
                did["crc.no_xor"] += not xor and crc0 > 1
                did["crc.host_pin"] += arg & 3 == 2 and 5 <= e.jmppin <= 7 and xor != crc0 & 1
        did[f"page.{pc0 >> 5}"] += 1
        # ---- pc + 1, the last word and the far jump. e.last is the value this instruction had: a START write of
        #      this edge comes after it (apply()).
        plus1 = (pc0 + 1) % isa.DEPTH
        moved = e.pc != (0 if pc0 == e.last else plus1)     # a jump that went somewhere else
        if op == isa.JMPF:
            did["jmpf.jumped" if moved else "jmpf.on"] += 1
            did["jmpf.far"] += moved and e.pc >> 5 != pc0 >> 5
            did["jmpf.bits"] += word >> 8 & 15 > 0 and e.delay == 0    # no delay, whatever bits 11:8 are
        if pc0 == 31:
            did["wrap.31>32"] += e.pc == 32
        elif pc0 == 63:
            did["wrap.63>0"] += e.pc == 0 and e.last == 63
            did["wrap.63>64"] += e.pc == 64                 # LAST is not 63: the big engine
        elif pc0 == isa.DEPTH - 1:
            did["wrap.255>0"] += e.pc == 0 and e.last != pc0
        if pc0 == e.last and e.last not in (63, isa.DEPTH - 1):
            did["last.then_0"] += e.pc == 0 and not moved
            did["last.jump"] += moved
        did["last.above"] += pc0 > e.last and e.pc == plus1 != 0
        pin_jmp = op == isa.JMP and arg >= 0xC0
        if pin_jmp:                     # an instruction that reads a 1 on input 5, 6 or 7
            did["case.host_pin"] += 5 <= e.jmppin <= 7 and s2 >> e.jmppin & 1
        elif op == isa.WAIT:
            did["case.host_pin"] += 5 <= arg & 15 <= 7 and arg >> 7
        elif op == isa.IN and not arg & 0x80:
            did["case.host_pin"] += (s2 & 0xE0) >> (arg >> 3 & 15) & ((1 << isa.cnt_value(arg & 7)) - 1) > 0
        if self.fresh[i]:               # a register used at its reset value
            self.use(i, "CLKDIV")
            if op in (isa.IN, isa.OUT):
                self.use(i, "SHIFT")
            elif pin_jmp:
                self.use(i, "JMPPIN")

    def use(self, i, reg):
        """Engine i uses a register. Counted while it is unwritten since the last reset (ruse), and again when
        its value before that reset was another, or the reset was the power-up (rdiff)."""
        if reg in self.fresh[i]:
            self.did["ruse." + reg] += 1
            self.did["rdiff." + reg] += reg in self.diff[i]

    def look(self, after_reset):
        """The state inside the RTL against the model, for each engine. After a reset also: no register of
        the host port is X."""
        for i, e in enumerate(self.chip.engines):
            hs = self.regs[i]
            try:
                g = [int(h.value) for h in hs]
            except ValueError:          # an X or a Z: val names the signal
                for h in hs:
                    val(h)
                raise
            got = (*g[:10], g[10] & 0xFF, isa.last_of(g[10]), *g[11:14], g[14] | g[22] << 16, *g[15:18],
                   g[18] - g[19] & 31, g[20] - g[21] & 31)
            want = (e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.delay, e.stalled, e.run, e.clkdiv, e.start, e.last,
                    e.out_right | e.in_right << 1, e.jmppin, e.link, e.poly, e.ptr, e.rx_ovf, e.cnt, len(e.tx),
                    len(e.rx))
            if got != want:
                raise AssertionError(f"inside engine {i}: " + ", ".join(
                    f"{n} rtl {a} model {int(b)}" for n, a, b in zip(LOOK, got, want) if a != b))
            for name, h, q in zip(("TX", "RX"), self.heads[i], (e.tx, e.rx)):
                if q and val(h) != q[0]:
                    raise AssertionError(f"inside engine {i}: {name} head rtl {val(h)} model {q[0]}")
        if after_reset:
            for h in self.port:
                val(h)

    # ---- reset
    def reset(self, low, power_up=False):
        """rst_n low for `low` clocks from this one. The model has no reset: a new Chip is one. It keeps the
        program words: the RTL's memory has no reset, and the bench relies on a written word surviving one
        (the spec says only that memory is undefined until written). While rst_n is low and for 8 clocks after,
        the host holds CS high and SCK low and drops the frame it was in: the spec says nothing about a host
        that clocks through a reset. One frame is not lost whole: the RTL's memory write has no reset either,
        so a PROG whose effect is due at this edge still writes its word (PTR is reset with the rest)."""
        did, old = self.did, self.chip
        if not power_up and self.c == self.apply_at and self.frame[0] == C_PROG:
            e = old.engines[self.frame[1]]
            if not e.run:
                self.known[e.index][e.ptr] = 1
            e.host_prog(self.frame[3])
        if not power_up:                # the frame memory's macro has no reset either: a byte that is due at this
            m = old.memory              # edge, from an RX FIFO or from a PUT, is still written at the old WP
            byte = (m._src().rx[0] if m.plan()[0] else self.frame[3] & 0xFF if self.c == self.apply_at
                    and self.frame[0] == C_MEM and self.frame[2] == M_PUT and self.acc_put else None)
            if byte is not None:
                did["rst.mem_write"] += 1
                m.mem[m.wp] = byte
                self.high += m.wp == self.high
            did["rst.mem"] += m.wp != m.rp
            did["rst.route"] += m.route > 0
        if not power_up:
            did["rst.fallback"] += old.engines[0].fallback
            did["rst.peeked"] += old.peeked > 0
            did["rst.line"] += bool(old.line.cfg & LON)
            did["rst.line_sending"] += old.line.sending()
        self.lq.clear()                 # the far end falls silent, and a line round ends
        self.lidle = None
        if not power_up:
            did["rst.n"] += 1
            did["rst.mid_frame"] += not self.host & CS
            self.rst_at = self.c + self.r.randrange(*RESET_EVERY)       # the next one
        self.rst_left, self.quiet = low, POWER_UP - 1 if power_up else 0
        self.wave, self.wi, self.frame, self.gen = [CS] * (low + 8), 0, None, None
        self.latch_at = self.apply_at = self.clr_at = -1
        self.chip = chip = model.Chip(nengines=N)
        # for each engine: the registers unwritten since this reset, and those that held another value before it
        self.fresh, self.diff = [], []
        for new, e in zip(chip.engines, old.engines):
            new.mem, new.ff = e.mem, e.ff       # neither the macro nor engine 0's flip-flop copy has a reset
            was = {"CLKDIV": e.clkdiv, "START": e.start, "SHIFT": e.out_right or e.in_right, "JMPPIN": e.jmppin,
                   "PTR": e.ptr, "LINK": e.link & isa.LINK_EN, "POLY": e.poly, "RX_OVF": e.rx_ovf}
            did["rst.crc"] += e.crc > 0 and not power_up
            self.fresh.append(set(was) - {"RX_OVF"})
            self.diff.append({k for k, v in was.items() if v or power_up})
        self.links, self.touched, self.ign = False, [False] * N, [0] * N
        self.peek_eng = self.after_peek = -1
        mem, self.mplan = chip.memory, (False, False)
        mem.mem = old.memory.mem        # the bytes stay
        put = mem._write

        def note(byte):                 # every byte the model writes: the bytes below self.high are known
            self.high += mem.wp == self.high
            put(byte)
        mem._write = note
        write, log = chip.pins.write, self.wlog

        def spy(to_dir, idx, v):        # the model's pin writes, noted for the conflict counts
            if idx < 16 and (idx >= 8 if to_dir else idx != isa.HOST_MISO):
                log.append(((to_dir, idx), v & 1))
            write(to_dir, idx, v)
        chip.pins.write = spy

    # ---- the host port's side of a frame
    def next_frame(self):
        """The next frame of the traffic as one level of CS, SCK and MOSI for each clock. Legal timing: mode 0,
        CS low at least 4 clocks before the first SCK rise, SCK high and low at least 4 clocks each, CS low at
        least 4 after the last rise and high at least 4 between frames, MOSI changed with the SCK fall."""
        r, c = self.r, self.c
        if self.gen is None:
            self.gen = self.traffic()
        spec = next(self.gen)
        self.wi, self.frame = 0, None
        if spec[0] == "idle":
            self.wave = [CS] * max(1, spec[1])
            return
        cmd, eng, reg, data, pre, fast = spec
        if cmd == C_PEEK:               # a word never written reads back X in simulation: such a PEEK is not sent.
            e = self.chip.engines[eng]  # Only the host changes RUN and PTR, so the model of this moment decides.
            if not e.run and not self.known[eng][e.ptr]:
                cmd, reg = C_MEM, M_PC  # a PC frame goes in its place, which changes nothing
                self.did["peek.kept_off"] += 1
        if cmd == C_MEM:
            data = self.mem_safe(reg, data)
        n, slow = 24, False
        if not fast:
            k = r.random()
            # a cut frame stops half the time on a boundary: before or after the latch, one rise before the
            # command (stage 3: h05, a frame cut after its 23rd rise that still ran, passed a uniform cut)
            n = ((r.randrange(24) if r.random() < 0.5 else r.choice((7, 8, 23))) if k < 0.06
                 else r.randrange(25, 71) if k < 0.12 else 24)
            slow = r.random() < 0.15

        def t():                        # one of the frame's times: 4 clocks, or more in a stretched frame
            return 4 + (r.randrange(1, 12) if slow and r.random() < 0.3 else 0)
        word = isa.host_frame(cmd, eng, reg, data)
        bits = [word >> (23 - k) & 1 if k < 24 else r.getrandbits(1) for k in range(n)]
        mosi = MOSI if n and bits[0] else 0
        w, rises = [CS] * pre + [mosi] * t(), []
        for k in range(n):
            rises.append(len(w))
            w += [SCK | mosi] * t()
            if k + 1 < n:
                mosi = MOSI if bits[k + 1] else 0
                w += [mosi] * t()
        if slow and n and r.random() < 0.5:
            w += [mosi] * r.randrange(1, 6)                 # the last SCK fall before CS rises: optional
        gap = 4 if fast or r.random() < 0.8 else r.randrange(4, 300)
        w += [CS] * gap
        self.wave, self.frame, self.nrise, self.reply = w, (cmd, eng, reg, data), 0, 0
        self.latch_at = c + rises[7] + LATCH_D if n >= 8 else -1
        self.apply_at = c + rises[23] + APPLY_D - 1 if n >= 24 else -1     # the pass that computes edge B + 4
        self.frames += 1
        did = self.did
        did["frame.short"] += n < 24
        did["frame.cut23"] += n == 23
        did["frame.long56"] += n >= 56
        did["frame.slow"] += slow
        did["frame.gap"] += gap > 40
        text = f"{c + pre} {CMD[cmd]} e{eng} r{reg} {data:04x} n{n}"
        self.recent.append(text)
        if self.dump:
            self.dump.write(f"frame {text}{' fast' if fast else ' slow' if slow else ''}\n")

    def miso(self):
        """SCK rises in this clock: the host reads MISO as it stood before."""
        k = self.nrise
        self.nrise += 1
        got = self.uo >> 7
        want = isa.HOST_ID >> (7 - k) & 1 if k < 8 else self.reply >> (23 - k) & 1 if k < 24 else 0
        if got != want:
            raise AssertionError(f"MISO at SCK rise {k + 1} of the frame: rtl {got} model {want} (the model's "
                                 f"status {self.reply >> 8:#04x} and head {self.reply & 255:#04x} at the latch)")

    def latch(self):
        """Three edges after the 8th SCK rise: the reply and the accept flags, from the model as it stands."""
        i = self.frame[1]
        e = self.chip.engines[i]
        st = e.status()
        self.reply = st << 8 | (e.rx[0] if st & isa.ST_RX_VALID else 0)
        if self.frame[0] == C_PEEK:     # a PEEK frame returns the read-back register, whatever engine it names
            self.reply = self.chip.peeked
            self.did["peek.reply"] += self.reply > 0
            self.did["peek.reply_other"] += self.reply > 0 and self.peek_eng != i
        if self.frame[0] == C_MEM:      # a MEM frame returns the memory's state, a pointer, or status and PC
            m = self.chip.memory
            self.reply = m.reply(i)[self.frame[2]]
            ms = m.mstat()
            self.acc_put, self.acc_get = not ms & isa.MS_FULL, bool(ms & isa.MS_VALID)
            self.did["mem.reply_head"] += self.frame[2] not in (M_WP, M_RP, M_PC) and self.reply & 0xFF > 0
            self.did["mem.reply_pc"] += self.frame[2] == M_PC and e.run and e.pc > 0
            self.did["mem.reply_ptr"] += self.frame[2] in (M_WP, M_RP) and self.reply > 0
        self.acc_push, self.acc_pop = not st & isa.ST_TX_FULL, bool(st & isa.ST_RX_VALID)
        self.push_link, self.pop_link = e.tx_linked() and len(e.tx) < FULL, e.rx_linked() and bool(e.rx)
        self.push_fed = e.tx_fed() and not e.tx_linked() and len(e.tx) < FULL      # refused by the memory alone
        self.did["latch.head_linked"] += self.pop_link and e.rx[0] > 0
        self.did["rdiff.RX_OVF"] += "RX_OVF" in self.diff[i] and not e.rx_ovf

    def apply(self, att):
        """The frame's command, right after the model's clock for edge B + 4."""
        cmd, i, reg, data = self.frame
        did, e = self.did, self.chip.engines[i]
        did[CMDK[cmd]] += 1
        a = next((a for a in att if a[0] is e and not e.stalled), None)    # what this engine completed at this edge
        op = a[2] >> 12 if a else -1
        if cmd == C_PROG:
            if e.run:
                did["prog.running"] += 1
                self.ign[i] |= 1
            else:
                did["prog.stopped"] += 1
                did["prog.after_ignored"] += self.ign[i] & 1    # a load with no PTR write since an ignored PROG
                did["prog.after_cmd5"] += self.ign[i] >> 1 & 1  # ...since a PEEK that the running engine ignored
                did["prog.after_peek"] += self.ign[i] >> 2      # ...since a PEEK that stepped PTR
                self.use(i, "PTR")
                self.known[i][e.ptr] = 1
            e.host_prog(data)
        elif cmd == C_PUSH:
            if self.acc_push:
                did["push.ok"] += 1
                did["aim.push_pull"] += op == isa.PULL and a[3] > 0
                self.use(i, "LINK")
                assert e.push(data), "bench: the model refused a PUSH that the latch accepted"
            elif self.push_fed:
                did["push.fed"] += 1
            else:
                did["push.link" if self.push_link else "push.full"] += self.push_link or not e.tx_linked()
        elif cmd == C_POP:
            if self.acc_pop:
                did["pop.ok"] += 1
                if op == isa.PUSH:
                    did["aim.pop_drop" if a[4] >= FULL else "aim.pop_push"] += 1
                assert e.pop() is not None, "bench: the model refused a POP that the latch accepted"
            else:
                did["pop.link" if self.pop_link else "pop.empty"] += self.pop_link or not e.rx_linked()
        elif cmd == C_CFG:
            did[CFGK[reg]] += 1
            if reg == CTRL:             # the bench places the three parts of CTRL itself
                v = data & 7
                did[CTRLK[v]] += 1
                did["rst.run_alone"] += v == 1 and not self.touched[i]
                did["aim.stop_exec"] += e.run and not v & 1 and a is not None
                did["peek.then_run"] += self.after_peek == i and not e.run and v & 1
                drop = op == isa.PUSH and a[4] >= FULL
                if v & isa.CTRL_CLR:
                    did["clr.running"] += e.run
                    self.use(i, "START")
                    self.clr_at, self.clr_eng = self.c + 1, i
                e.run = bool(v & isa.CTRL_RUN)
                if v & isa.CTRL_CLR_OVF:
                    did["aim.clrovf_drop"] += drop
                    if not drop:        # isa-v1: a drop in the clock of the clear is never lost
                        e.rx_ovf = False
                if v & (isa.CTRL_CLR | isa.CTRL_CLR_OVF):
                    self.diff[i].discard("RX_OVF")
            else:                       # POLY is register 7: no number is left that the model ignores
                did["poly.clears_polyh"] += reg == POLY and e.poly >> 16 > 0
                did["start.new_last"] += reg == START and isa.last_of(data) != e.last and e.run
                e.host_cfg(reg, data)
                self.fresh[i].discard(REG.get(reg))
                self.diff[i].discard(REG.get(reg))
                if reg == LINK:
                    self.links = any(x.link & isa.LINK_EN for x in self.chip.engines)
                elif reg == PTR:
                    self.ign[i] = 0
            self.touched[i] = True
        elif cmd == C_CFG2:             # the second bank: register 0 is POLYH, registers 1 and 2 of engine 0 are
            ln = self.chip.line         # LINEDIV and LINECFG, register 7 of engine 0 is FALLBACK, a write to the
            if reg in (LDIV, LCFG) and i == 0:                              # others is ignored
                did["cfg2.linediv" if reg == LDIV else "cfg2.linecfg"] += 1
                if reg == LCFG:
                    on = bool(data & LON)
                    did["line.on"] += on and not ln.cfg & LON
                    did["line.turned_off"] += not on and bool(ln.cfg & LON)
                    did["line.off_sending"] += not on and ln.sending()
                    did["line.off_packet"] += not on and ln.packet
                    did["line.off_flags"] += not on and (ln.waits or ln.ended)
                    did["line.low"] += on and bool(data & LLOW)
                else:
                    did["line.div_sending"] += ln.sending() and data != ln.div
                    did["line.div_packet"] += ln.packet and data != ln.div
            elif reg in (LDIV, LCFG):
                did["cfg2.line_other"] += 1                                 # the other engines have no unit
            else:
                did["cfg2.polyh" if reg == POLYH else "cfg2.other"] += 1
            if reg == FBREG and i == 0:
                did["fb.running"] += e.run
                did["fb.on"] += not e.run and data & 1 and not e.fallback
                did["fb.off"] += not e.run and not data & 1 and e.fallback
            elif reg == FBREG:
                did["fb.other"] += data & 1
            did["cfg2.wider"] += reg == POLYH and data > 0 and e.poly >> 16 == 0
            did["cfg2.keeps_poly"] += reg == POLYH and e.poly & 0xFFFF > 0 and data != e.poly >> 16
            e.host_cfg2(reg, data)
            if reg == POLYH:
                self.fresh[i].discard("POLY")
                self.diff[i].discard("POLY")
            self.touched[i] = True
        elif cmd == C_PEEK:             # read-back: a stopped engine's macro is read at PTR, and PTR steps
            if e.run:
                did["peek.running"] += 1
                self.ign[i] |= 2
            else:
                did["peek.stopped"] += 1
                did["peek.wrap"] += e.ptr == isa.DEPTH - 1
                did["peek.high"] += e.ptr >= SMALL
                did["peek.fallback"] += e.fallback
                self.use(i, "PTR")
                self.ign[i] |= 4
                self.chip.peek(i)
                self.peek_eng = i
        elif cmd == C_MEM:              # the frame memory: the model's memory takes the frame's effect here
            m = self.chip.memory
            rec, feed = self.mplan      # what the memory did at this very edge
            did[MEMK[reg]] += 1
            if reg == M_PUT:
                did["mem.put_ok" if self.acc_put else "mem.put_closed"] += 1
                did["mem.put_read"] += self.acc_put and m._read_now     # the read of this edge gives way
            elif reg == M_GET:
                did["mem.get_ok" if self.acc_get else "mem.get_closed" if m.route & FEED else "mem.get_empty"] += 1
                did["mem.get_loop"] += self.acc_get and bool(m.route & REPEAT) and m.rp == m.end
            elif reg in (M_WP, M_RP):
                if data & MSET:
                    did["mem.set_wp" if reg == M_WP else "mem.set_rp"] += 1
                    did["mem.set_head"] += m.head is not None or m.reading is not None
                    did["mem.wp_write"] += reg == M_WP and rec      # a pointer write wins: the byte went to the old WP
                    did["mem.rp_take"] += reg == M_RP and feed      # and the byte was taken
                else:
                    did["mem.read_ptr"] += 1
            elif reg == M_ROUTE:
                new = data & isa.ROUTE_BITS
                did["mem.rec_on"] += bool(new & REC) and not m.route & REC
                did["mem.feed_on"] += bool(new & FEED) and not m.route & FEED
                did["mem.repeat_on"] += bool(new & REPEAT) and not m.route & REPEAT
                did["mem.same_engine"] += new & (REC | FEED) == REC | FEED and new & 3 == new >> 4 & 3
            m.command(reg, data, self.acc_put if reg == M_PUT else self.acc_get if reg == M_GET else None)
        self.after_peek = i if cmd == C_PEEK and not e.run else -1

    def mem_safe(self, reg, data):
        """The data of a MEM frame, changed where the frame would let the memory read a byte that was never
        written, which is x in simulation. The bytes below self.high are written. The rule kept: RP <= WP <=
        high, and BEGIN <= WP while REPEAT is 1, so the byte at RP, read ahead whenever RP is not WP, is a
        written one. Only the host lowers a pointer and its frames come one after the other, so the model of
        this moment decides; an engine in between only moves RP towards WP, or WP up over bytes it writes.
        With RECORD and FEED both on, both pointers run on while the frame is sent, so a WP write could land
        behind RP: it is sent as a read."""
        m, r = self.chip.memory, self.r
        if self.high >= MBYTES or m.wp < m.rp:              # every byte is written, or WP came round: no rule left
            return data
        v, was = data & (MBYTES - 1), data
        if reg == M_WP and data & MSET and m.route & REC and m.route & FEED:
            data &= ~MSET               # both move until the command edge, WP ahead and RP behind it: only read
        elif reg == M_WP and data & MSET:
            low = max(m.rp, m.begin if m.route & REPEAT else 0)
            if not (m.wp <= v <= self.high or (low <= v < m.wp and not m.route & FEED)):
                v = r.randrange(m.wp, self.high + 1) if m.route & FEED or r.random() < 0.5 else r.randrange(low, m.wp + 1)
        elif reg == M_RP and data & MSET:
            if v > m.wp:
                v = r.randrange(m.wp + 1)
        elif reg == M_BEGIN:
            if v > m.wp and (m.route & REPEAT or r.random() < 0.7):
                v = r.randrange(m.wp + 1)
        elif reg == M_ROUTE:
            if data & REPEAT and m.begin > m.wp:
                data &= ~REPEAT
            v = data & (MBYTES - 1)
        data = data & ~(MBYTES - 1) | v
        self.did["mem.kept_off"] += data != was
        return data

    # ---- the traffic: a generator of frames. It reads the model before every frame, so a frame that was
    #      cut off, or lost in a reset, changes what comes next and breaks nothing.
    def traffic(self):
        r = self.r
        if not self.loaded:
            yield from self.load()
        else:                           # after a reset: an engine or two start with RUN alone, on reset values
            alone = r.randrange(1, 3)
            for n, i in enumerate(r.sample(range(N), N)):
                yield from self.first_start(i, n < alone)
        while True:                     # every kind of round, in a new order each time
            deck = [self.renew] * 4 + [self.chat] * 2 + [self.link_round, self.aim_tx, self.aim_rx, self.aim_link,
                                                         self.aim_pins] + [self.peek_round, self.fb_round] * 2 + [self.mem_round] * 4 + [self.aim_mem] * 2 + [self.line_round] * 2
            r.shuffle(deck)
            for a_round in deck:
                yield from a_round()
            if self.rst_at < 0:         # the first reset comes after the first whole deck: a reset ends a round
                self.rst_at = self.c + r.randrange(500, 6000)

    def junk(self, v):
        """A CTRL value with random bits above its three."""
        return self.r.getrandbits(13) << 3 | v

    def cfg(self, i, reg, data, fast=False):
        """A CFG frame, or for CLKDIV to a running engine none. With CLKDIV 300, the divider at 199 and CLKDIV 50
        written, the RTL's 16-bit count runs on to 65,535 and ticks again 65,387 clocks later. The model's count
        has no width and never ticks again. The spec says only that CFG writes take effect immediately."""
        if reg == CLKDIV and self.chip.engines[i].run:
            return      # FINDING 1 of stage 2, kept out: CLKDIV lowered under a running divider (RTL and model differ)
        yield frame(C_CFG, i, reg, data, fast=fast)

    def start_data(self, i, a=None):
        """16 bits for START of engine i: the start word a, or any, and LAST above it. The big engine: LAST
        0, 63 or 255, some words past the start, or any word. The others: a start below SMALL, and LAST 0 or
        63, which are the same last word."""
        r = self.r
        if i != self.big:
            return r.choice((0, 63)) << 8 | (r.randrange(SMALL) if a is None else a)
        e = self.chip.engines[i]
        a = r.randrange(isa.DEPTH) if a is None else a
        near = e.pc if e.run else a     # a running engine comes by a last word that is a little ahead of it
        k = r.random()
        return (r.choice((0, 63, 255, 255)) if k < 0.35 else (near + r.randrange(3, 60)) % isa.DEPTH if k < 0.8
                else r.randrange(isa.DEPTH)) << 8 | a

    def polyh_data(self):
        """16 bits for POLYH: random ones of every width, one bit, Ethernet's and CRC-32C's, CAN FD's, or 0."""
        r = self.r
        v = r.getrandbits(16)
        return r.choice((v, v >> r.randrange(16), v >> r.randrange(16), 1 << r.randrange(16), 0xEDB8, 0x82F6, 1,
                         0x13, 0xFFFF, 0))

    def cfg_data(self, reg, i):
        """16 random bits for a config register of engine i. CLKDIV mostly 0 to 7, so that engines meet on a
        clock."""
        r = self.r
        v = r.getrandbits(16)
        if reg == START:
            return self.start_data(i)
        if reg == CLKDIV:
            k = r.random()
            return r.randrange(2) if k < 0.6 else r.randrange(2, 8) if k < 0.85 else r.randrange(8, 40) if k < 0.92 \
                else r.randrange(40, 3000) if r.random() < 0.3 else r.randrange(256, 700)    # above 255 (stage 3: p44)
        if reg == LINK and r.random() < 0.75:               # with a link on every engine nothing reaches the host
            v &= ~isa.LINK_EN
        if reg == JMPPIN and r.random() < 0.3:
            v = v & ~15 | r.choice((5, 6, 7))
        if reg == POLY:                 # a standard one, 16 random bits, a random width, one bit alone, ones or 0
            v = r.choice((r.choice(POLYS), r.choice(POLYS), v, v, v >> r.randrange(16), v >> r.randrange(16),
                          1 << r.randrange(16), 0xFFFF, 0))
        return v

    def load(self):
        """After power-up: every word an engine can reach before it first runs (an unwritten word is X in
        simulation), at the fastest timing: all 256 of the big engine, where PTR comes round to its reset
        value again, and the first SMALL of the others. An engine that is loaded starts, and gets a frame now
        and then while the others load."""
        r, engs = self.r, self.chip.engines
        for n, i in enumerate(r.sample(range(N), N)):
            for a in range(self.top[i]):
                w = gen_word(r, a, self.top[i], i == 0)
                if a % 8 == 3:          # SEND, CRCB and both reserved opcodes, 14 and 15, are in every program,
                    op = (11 + (a // 8) % 5) if i == 0 else 12 + (a // 8 + i) % 4   # and RECV in engine 0's
                    w = isa.encode(op, r.randrange(3), r.getrandbits(8) % self.top[i] if op == isa.RECV else r.getrandbits(8))
                elif a % 16 == 6:       # and so are CRC ONES, a CRC source and a MOV from each byte of the register
                    k, mov = (a // 16 + i) % 4, r.randrange(4) << 5 | r.randrange(3) << 3
                    w = isa.encode(*((isa.CRC, 0, 0x81 | r.getrandbits(5) << 2), (isa.MOV, 0, mov | 6),
                                     (isa.CRC, 0, r.getrandbits(5) << 2 | r.randrange(4)), (isa.MOV, 0, mov | 7))[k])
                elif a == 41:           # and one CRC ZEROS
                    w = isa.encode(isa.CRC, 0, 0x80 | r.getrandbits(5) << 2)
                elif a % 64 == 57:      # and a CRC SWAP, with either bit 0
                    w = isa.encode(isa.CRC, 0, 0x82 | r.getrandbits(5) << 2 | r.getrandbits(1))
                elif a % 64 == 29:      # and a far jump some words on, into the next page
                    w = isa.encode_jmpf(r.choice((0, 0, 1, 3, 5, 6, 7)), (a + r.randrange(4, 40)) % self.top[i])
                elif a % 16 == 13:      # and a MOV from the reserved source, 5
                    w = isa.encode(isa.MOV, 0, r.randrange(4) << 5 | r.randrange(3) << 3 | 5)
                yield frame(C_PROG, i, r.randrange(8), w, fast=True)
                if a % 8 == 7 and any(e.run for e in engs):
                    yield self.care()
            yield from self.first_start(i, n == 0)
        self.loaded = True

    def first_start(self, i, alone):
        """The first start of engine i after a reset. alone: with RUN alone and nothing written before it, so
        that every register and the engine's state are relied on as the reset left them."""
        r = self.r
        if not alone:
            for reg in r.sample((CLKDIV, START, SHIFT, JMPPIN, POLY), r.randrange(0, 3)):
                yield from self.cfg(i, reg, self.cfg_data(reg, i), fast=True)
        if i == 0 and not alone and r.random() < 0.8:       # the line unit on, at one of its speeds: with it off
            yield frame(C_CFG2, 0, LDIV, r.choice(LINES)[0], fast=True)     # every RECV of engine 0 waits for good
            yield frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | r.choice((1, 1, 3)), fast=True)
        yield frame(C_CFG, i, CTRL, self.junk(1 if alone else r.choice((1, 3))), fast=True)

    def care(self, skip=(), fast=False):
        """One frame for an engine that is stopped or waits: a start, a byte for a blocking PULL, a POP for a
        blocking PUSH, now and then a CLR for a WAIT. With none of these, a PUSH or a POP to any engine."""
        r, engs = self.r, self.chip.engines
        for e in r.sample(engs, N):
            if e.index not in skip and not e.run and self.loaded and r.random() < 0.5:
                return frame(C_CFG, e.index, CTRL, self.junk(r.choice((1, 3))), fast=fast)
            if e.index not in skip and e.run and e.stalled:
                op = e.word_at_pc() >> 12
                if op == isa.PULL and not e.tx_linked() and not e.tx_fed():
                    return frame(C_PUSH, e.index, r.randrange(8), r.getrandbits(16), fast=fast)
                if op == isa.PUSH and not e.rx_linked() and not e.rx_recorded():
                    return frame(C_POP, e.index, r.randrange(8), r.getrandbits(16), fast=fast)
                if op == isa.RECV and e.index == 0 and r.random() < 0.8:
                    return self.line_care(fast)
                if op in (isa.WAIT, isa.RECV, isa.SEND) and r.random() < 0.3:
                    return frame(C_CFG, e.index, CTRL, self.junk(3), fast=fast)
        i = r.choice([j for j in range(N) if j not in skip])
        return frame(r.choice((C_PUSH, C_POP)), i, r.randrange(8), r.getrandbits(16), fast=fast)

    def talk(self, most=9):
        """The far end of the line sends a packet of up to most - 1 bytes at the unit's speed: a bit lasts
        MOD / INC clocks. One in ten stops in the middle."""
        r, ln = self.r, self.chip.line
        inc, mod = ln.div >> 8, ln.div & 0xFF
        per = max(2.0, mod / inc) if inc else 4.0
        data = [r.choice((0xFF, 0xFF, 0x7F, 0xFE, 0, r.getrandbits(8))) if r.random() < 0.3 else r.getrandbits(8)
                for _ in range(r.randrange(0, 3 if per > 8 else most))]
        self.lq.extend(line_wave(r, data, per, bool(ln.cfg & LLOW), "cut" if r.random() < 0.1 else None))

    def line_care(self, fast=False):
        """Engine 0 waits in a RECV: the unit is given a speed it can work at, or switched on, or the far end
        of the line sends a packet, and a POP makes room for what the engine may push."""
        r, ln = self.r, self.chip.line
        if ln.div not in [div for div, _ in LINES]:
            return frame(C_CFG2, 0, LDIV, r.choice(LINES)[0], fast=fast)
        if not ln.cfg & LON:
            return frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | r.choice((1, 1, 3)), fast=fast)
        if not self.lq:
            self.talk()
        return frame(C_POP, 0, r.randrange(8), r.getrandbits(16), fast=fast)

    def renew(self, i=None, clkdiv=False):
        """Stop an engine (one that is stopped or waits first, then the one renewed longest ago), change a few
        words with or without a PTR write, write a random subset of the config registers, start it again. A
        blocking PUSH or PULL that it waits on is one of the words: the host cannot feed it for long."""
        r, engs = self.r, self.chip.engines
        if i is None:
            i = min(range(N), key=lambda j: (engs[j].run and not engs[j].stalled, self.renewed[j]))
        e, self.renewed[i] = engs[i], self.c
        yield frame(C_CFG, i, CTRL, self.junk(r.choice((0, 0, 2, 4, 6))))
        top = self.top[i]
        for a in sorted(self.traps[i]):
            w = gen_word(r, a, top, i == 0)
            yield frame(C_CFG, i, PTR, r.getrandbits(8) << 8 | a)
            yield frame(C_PROG, i, r.randrange(8), w)
            if e.mem[a] == w:           # else the frame was cut off, or the engine runs: next time
                self.traps[i].discard(a)
        if e.stalled and (e.word_at_pc() >> 12 in (isa.PUSH, isa.PULL) or e.word_at_pc() >> 12 == isa.RECV
                          and (i or r.random() < 0.5)):     # a RECV with no unit behind it waits for good
            yield frame(C_CFG, i, PTR, r.getrandbits(8) << 8 | e.pc)
            yield frame(C_PROG, i, r.randrange(8), gen_word(r, e.pc, top, i == 0))
        if r.random() < 0.6:
            yield frame(C_CFG, i, PTR, r.getrandbits(16))
        for _ in range(r.randrange(0, 6)):
            yield frame(C_PROG, i, r.randrange(8), gen_word(r, e.ptr, top, i == 0))
        if i and r.random() < 0.15:     # aimed: a RECV on an engine that has no unit. The next renew() takes it out
            yield frame(C_PROG, i, r.randrange(8), isa.encode(isa.RECV, r.randrange(3), r.randrange(top)))
        for reg in r.sample((CLKDIV, START, SHIFT, JMPPIN, LINK, POLY, POLY, None), r.randrange(0, 4)) + [CLKDIV] * clkdiv:
            if reg is None:             # POLYH, in the second bank; after a POLY write it makes the CRC wide
                yield frame(C_CFG2, i, POLYH, self.polyh_data())
            else:
                yield from self.cfg(i, reg, self.cfg_data(reg, i))
        if i == self.big and r.random() < 0.85 and e.last not in (63, isa.DEPTH - 1):
            a = e.last                  # aimed: a jump at the last word, which goes first when it is taken
            cond, to = r.randrange(8), (a + r.randrange(2, 40)) % isa.DEPTH
            yield frame(C_CFG, i, PTR, r.getrandbits(8) << 8 | a)
            yield frame(C_PROG, i, r.randrange(8), isa.encode_jmpf(cond, to) if r.random() < 0.5
                        else isa.encode(isa.JMP, 0, cond << 5 | r.randrange(32)))
        if r.random() < 0.95:
            yield frame(C_CFG, i, CTRL, self.junk(r.choice((1, 3, 3, 3, 5, 7))))

    def chat(self):
        """Frames to engines as they run: PUSH, POP, STATUS, CFG, every CTRL value, PROG, POLY under a
        running CRC, PEEK, which a running engine ignores, and MEM frames with any reg and data (mem_safe())."""
        r = self.r
        self.turn += 1
        yield frame(5 + self.turn % 3, r.randrange(N), r.randrange(8), r.getrandbits(16))
        if r.random() < 0.7:            # LAST under the running big engine, and a START for its next CLR
            yield frame(C_CFG, self.big, START, self.start_data(self.big))
        i = r.randrange(N)
        yield frame(C_CFG, i, POLY, self.cfg_data(POLY, i))
        if r.random() < 0.6:            # the upper half after the lower one, or a write that the bank ignores
            yield frame(C_CFG2, i, POLYH if r.random() < 0.8 else r.randrange(1, 8), self.polyh_data())
        for _ in range(r.randrange(4, 11)):
            k, i = r.random(), r.randrange(N)
            if k < 0.35:
                yield self.care()
            elif k < 0.55:
                yield frame(r.choice((C_PUSH, C_POP)), i, r.randrange(8), r.getrandbits(16))
            elif k < 0.62:
                yield frame(C_STATUS, i, r.randrange(8), r.getrandbits(16))
            elif k < 0.72:
                reg = r.choice((CLKDIV, START, SHIFT, JMPPIN, PTR, LINK, POLY))
                yield from self.cfg(i, reg, self.cfg_data(reg, i))
            elif k < 0.82:
                yield frame(C_CFG, i, CTRL, self.junk(r.choice((0, 1, 1, 2, 3, 3, 4, 5, 5, 6, 7, 7))))
            elif k < 0.93:
                yield frame(r.choice((5, 6, 7)), i, r.randrange(8), r.getrandbits(16))
            elif k < 0.97:
                yield frame(C_CFG, i, POLY, self.cfg_data(POLY, i))
            else:
                yield frame(C_CFG2, i, POLYH, self.polyh_data())
        if r.random() < 0.3:            # the line unit switched on or off under whatever engine 0 runs, at any speed
            yield frame(C_CFG2, 0, LDIV, r.choice(LINES)[0] if r.random() < 0.7 else r.getrandbits(16))
            yield frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | r.choice((0, 1, 1, 3)))
        yield from self.ptr_trick(r.randrange(N), self.turn % 2)

    def ptr_trick(self, i, cmd5):
        """A frame that must not write a word and moves PTR only if it is a PEEK to a stopped engine (a PROG
        or a PEEK to a running engine does neither), then a load that leaves PTR as it is, and a start at the
        word just loaded: a word in the wrong place is then the first one executed."""
        r, e = self.r, self.chip.engines[i]
        if r.random() < 0.6:
            yield frame(C_CFG, i, PTR, r.getrandbits(8) << 8 | e.start)
        yield frame(C_PROG if e.run and not cmd5 else C_PEEK, i, r.randrange(8), gen_word(r, e.ptr, self.top[i], i == 0))
        yield frame(C_CFG, i, CTRL, self.junk(r.choice((0, 4))))
        yield frame(C_PROG, i, r.randrange(8), gen_word(r, e.ptr, self.top[i], i == 0))
        a = (e.ptr - 1) % isa.DEPTH
        if r.random() < 0.5 and a < self.top[i]:            # not into words that were never written
            yield frame(C_CFG, i, START, self.start_data(i, a))
        yield frame(C_CFG, i, CTRL, self.junk(3))

    def peek_round(self):
        """A read-back as a host makes it: an engine stopped, PTR set, some PEEK frames with any reg and data
        field, now and then one to another engine, which shares the register. miso() holds every reply to the
        model. Then a PROG at the PTR the PEEKs left, or the engine started by the very next frame."""
        r = self.r
        i = self.big if r.random() < 0.5 else r.randrange(N)
        e, top = self.chip.engines[i], self.top[i]
        if e.run and r.random() < 0.85:
            yield frame(C_CFG, i, CTRL, self.junk(r.choice((0, 0, 4))))
        n = r.randrange(1, 10)
        a = r.randrange(top - n)                # only words that were written
        if top == isa.DEPTH and r.random() < 0.6:
            a = isa.DEPTH - r.randrange(1, n + 1)       # the big engine: across word 255
        yield frame(C_CFG, i, PTR, r.getrandbits(8) << 8 | a)
        for _ in range(n + 1):
            yield frame(C_PEEK, i if r.random() < 0.8 else r.randrange(N), r.randrange(8), r.getrandbits(16),
                        fast=r.random() < 0.5)
        if not e.run and r.random() < 0.4:
            yield frame(C_PROG, i, r.randrange(8), gen_word(r, e.ptr, top, i == 0))
            yield frame(C_PEEK, i, r.randrange(8), r.getrandbits(16))
        yield frame(C_CFG, i, CTRL, self.junk(r.choice((1, 1, 3))))

    def mem_round(self):
        """The frame memory, four ways in turn. 0: the host alone puts bytes, reads and moves the pointers and
        takes bytes. 1: RECORD from an engine, with frames the memory then refuses (a POP there, a PUT) and
        pointer frames that can land on a recorded byte. 2: bytes put, then FEED to an engine, mostly round a
        loop of REPEAT, with a PUSH there and a GET, both refused, and RP frames that can land on a fed byte.
        3: RECORD from one engine and FEED to another or the same. PC frames in all four. Most rounds end with
        ROUTE written to 0, the others leave it for the rounds that follow."""
        r, m, engs = self.r, self.chip.memory, self.chip.engines
        kind = self.mturn % 4
        self.mturn += 1

        def mem(reg, data=None, eng=None, fast=None):
            return frame(C_MEM, r.randrange(N) if eng is None else eng, reg, r.getrandbits(16) if data is None else data,
                         fast=r.random() < 0.6 if fast is None else fast)

        def route(value):               # the bits that ROUTE does not have are random
            return mem(M_ROUTE, r.getrandbits(16) & ~isa.ROUTE_BITS | value)

        def ptr(reg, least=0):          # a pointer written inside the bytes the memory holds, or anywhere: mem_safe()
            return mem(reg, MSET | r.getrandbits(2) << 13 | (r.randrange(least, m.wp + 1) if r.random() < 0.7 and least <= m.wp
                                                             else r.getrandbits(13)))

        def busy(want_rx):              # an engine that runs, with bytes in the FIFO asked for if there is one
            pick = [e.index for e in engs if e.run and (e.rx if want_rx else len(e.tx) < FULL)]
            return r.choice(pick or [e.index for e in engs if e.run] or range(N))

        def loop(near=False):           # BEGIN and END a few bytes apart, inside the bytes the memory holds
            a = m.rp if near else r.randrange(m.rp, max(m.rp, m.wp - 1) + 1)
            yield mem(M_BEGIN, r.getrandbits(3) << 13 | a, fast=True)
            yield mem(M_END, r.getrandbits(3) << 13 | min(a + r.randrange(0, 3 if near else 6), max(m.wp - 1, 0)), fast=True)

        if kind == 0:
            again = r.random() < 0.5
            yield route(REPEAT if again else 0)
            for _ in range(r.randrange(3, 14)):
                yield mem(M_PUT)
            yield mem(r.choice((M_WP, M_RP)), r.getrandbits(15))
            if again or r.random() < 0.3:
                yield from loop(near=again)
            for _ in range(r.randrange(3, 10)):
                k = r.random()
                yield (mem(M_GET) if k < 0.5 else ptr(M_RP) if k < 0.65 else ptr(M_WP, m.rp) if k < 0.8
                       else mem(r.choice((M_WP, M_RP)), r.getrandbits(15)) if k < 0.9 else mem(M_PC, eng=busy(False)))
        elif kind == 1:
            i = busy(True)
            yield route(REC | i)
            for _ in range(r.randrange(4, 12)):
                k = r.random()
                yield (frame(C_POP, i, r.randrange(8), r.getrandbits(16)) if k < 0.2 else mem(M_PUT) if k < 0.3
                       else ptr(M_WP, m.rp) if k < 0.5 else mem(M_WP, r.getrandbits(15)) if k < 0.6
                       else frame(C_STATUS, i, r.randrange(8), r.getrandbits(16)) if k < 0.7
                       else mem(M_PC, eng=i) if k < 0.8 else self.care())
        elif kind == 2:
            i = busy(False)
            for _ in range(r.randrange(4, 20)):
                yield mem(M_PUT, fast=True)
            if r.random() < 0.7:
                yield from loop()
            yield route(FEED | i << 4 | (REPEAT if r.random() < 0.7 else 0))
            for _ in range(r.randrange(4, 12)):
                k = r.random()
                yield (frame(C_PUSH, i, r.randrange(8), r.getrandbits(16)) if k < 0.15 else mem(M_GET) if k < 0.25
                       else ptr(M_RP) if k < 0.4 else mem(M_RP, r.getrandbits(15)) if k < 0.5 else mem(M_PUT) if k < 0.65
                       else frame(C_STATUS, i, r.randrange(8), r.getrandbits(16)) if k < 0.72
                       else mem(M_PC, eng=i) if k < 0.8 else self.care())
        else:
            a = busy(True)
            b = a if r.random() < 0.25 else busy(False)
            if r.random() < 0.4:
                yield from loop()
            yield route(REC | a | FEED | b << 4 | (REPEAT if r.random() < 0.4 else 0))
            d = None
            if r.random() < 0.4:        # a link goes first: on the recorded RX FIFO, or on the fed TX FIFO
                d, s = (r.choice([j for j in range(N) if j != b]), a) if r.random() < 0.5 else (b, r.randrange(N))
                yield frame(C_CFG, d, LINK, r.getrandbits(13) << 3 | isa.LINK_EN | s)
            for _ in range(r.randrange(5, 14)):
                k = r.random()
                yield (ptr(M_RP) if k < 0.12 else ptr(M_WP, m.rp) if k < 0.24 else mem(r.randrange(8)) if k < 0.4
                       else frame(r.choice((C_PUSH, C_POP, C_STATUS)), r.choice((a, b)), r.randrange(8), r.getrandbits(16))
                       if k < 0.6 else mem(M_PC, eng=r.choice((a, b))) if k < 0.7 else self.care())
        if kind == 3 and d is not None and r.random() < 0.85:
            yield frame(C_CFG, d, LINK, r.getrandbits(13) << 3 | r.randrange(4))
        if r.random() < 0.85:
            yield route(0)
            for _ in range(r.randrange(0, 4)):
                yield mem(M_GET, fast=True)

    def aim_mem(self):
        """Frames that land on the clock at which the memory records or feeds a byte. Recording: the byte
        goes into the memory one clock after the engine's PUSH, so a WP write is aimed one clock after the
        PUSH (the byte goes to the old WP), and a CTRL write with CLR, which works a clock late, at the PUSH
        itself (the byte is still recorded). Now and then a reset is put near that clock. Feeding: the memory
        keeps the engine's TX FIFO full, so it feeds one clock after a PULL: an RP write is aimed there (the
        byte is taken), a CLR at the PULL (the byte is lost with the FIFO), and a PUT one clock later still, at
        the clock of the read that follows (the write goes first)."""
        r, i, m = self.r, self.r.randrange(N), self.chip.memory
        feed = self.aturn % 2
        self.aturn += 1
        yield from self.unlink(i)       # a link goes first, and then the memory moves nothing
        if feed:
            yield frame(C_MEM, r.randrange(N), M_ROUTE, 0, fast=True)
            for _ in range(FULL + 6):
                yield frame(C_MEM, r.randrange(N), M_PUT, r.getrandbits(8), fast=True)
        yield from self.pump(i, ("push", r.choice(("pull", "wait")))[feed], r.randrange(13, 18))
        yield frame(C_MEM, r.randrange(N), M_ROUTE, FEED | i << 4 if feed else REC | i, fast=True)
        for k in range(r.randrange(4, 8)):
            pre = yield from self.on_exec(i, isa.PULL if feed else isa.PUSH, (i,))
            if pre is None:
                break
            if k == 1 or r.random() < 0.2:
                yield frame(C_CFG, i, CTRL, self.junk(3), pre=pre, fast=True)
            elif feed and (k == 2 or r.random() < 0.3):     # a PUT at the clock of the read that follows the fed byte
                yield frame(C_MEM, r.randrange(N), M_PUT, r.getrandbits(16), pre=pre + 2, fast=True)
            elif feed:                  # back over bytes that were fed before, so that the memory does not run empty
                yield frame(C_MEM, r.randrange(N), M_RP, MSET | r.randrange(m.rp + 1), pre=pre + 1, fast=True)
            else:
                yield frame(C_MEM, r.randrange(N), M_WP, MSET | r.randrange(m.rp, self.high + 1), pre=pre + 1, fast=True)
                if r.random() < 0.5 and self.rst_at > self.c + 1500:
                    again = yield from self.on_exec(i, isa.PUSH, (i,))
                    if again is not None:   # a reset at the clock of the next recorded byte, or one beside it
                        self.rst_at = self.c + again + model.Host.APPLY + (0 if r.random() < 0.7 else r.choice((-1, 1)))
                        yield "idle", again + model.Host.APPLY + 4
        yield frame(C_MEM, r.randrange(N), M_ROUTE, 0, fast=True)
        yield from self.renew(i, clkdiv=True)

    def fb_round(self):
        """Engine 0 on its flip-flop copy: stopped, FALLBACK set, a START anywhere in the 256 words with any
        LAST (PC bits 4:0 address the copy, so it shows eight times), started, a FALLBACK write that a running
        engine ignores, bytes both ways. Then back: stopped, a START and a PC inside the words that were
        written, and only then FALLBACK cleared, each step read off the model before the next, because any
        frame can be cut off and a macro word that was never written is X in simulation."""
        r, e, top = self.r, self.chip.engines[0], self.top[0]
        for _ in range(3):
            if e.run:
                yield frame(C_CFG, 0, CTRL, self.junk(r.choice((0, 4))))
        if e.run:
            return
        yield frame(C_CFG2, 0, FBREG, r.getrandbits(15) << 1 | 1)
        if e.fallback and r.random() < 0.6:     # a read-back in fallback still reads the macro
            yield frame(C_CFG, 0, PTR, r.getrandbits(8) << 8 | r.randrange(top - 3))
            for _ in range(r.randrange(2, 4)):
                yield frame(C_PEEK, 0, r.randrange(8), r.getrandbits(16), fast=True)
        if e.fallback and r.random() < 0.8:
            yield frame(C_CFG, 0, START, r.getrandbits(16))
        yield frame(C_CFG, 0, CTRL, self.junk(r.choice((1, 3, 3))))
        if e.fallback and r.random() < 0.4 and self.rst_at > self.c + 1500:
            self.rst_at = self.c + r.randrange(300, 1500)       # a reset finds the chip in fallback
        for _ in range(r.randrange(3, 10)):
            k = r.random()
            if k < 0.3 and e.run:               # ignored: the engine runs
                yield frame(C_CFG2, 0, FBREG, r.getrandbits(16))
            elif k < 0.4:                       # ignored: register 7 of another engine
                yield frame(C_CFG2, r.randrange(1, N), FBREG, r.getrandbits(16))
            elif k < 0.55:
                yield frame(r.choice((C_PUSH, C_POP, C_STATUS)), 0, r.randrange(8), r.getrandbits(16))
            elif k < 0.6 and e.run and e.fallback:
                yield frame(C_CFG, 0, CTRL, self.junk(3))       # a CLR: PC to START, wherever that is
            else:
                yield self.care()
        while e.fallback:
            safe = top == isa.DEPTH or (e.start < top and e.last == isa.LAST_DEFAULT)
            if e.run:
                yield frame(C_CFG, 0, CTRL, self.junk(r.choice((0, 4))))
            elif not safe:
                yield frame(C_CFG, 0, START, self.start_data(0))
            elif e.pc >= top:
                yield frame(C_CFG, 0, CTRL, self.junk(2))       # CLR alone: PC to START
            else:
                yield frame(C_CFG2, 0, FBREG, r.getrandbits(15) << 1)
        yield frame(C_CFG, 0, CTRL, self.junk(r.choice((1, 3))))

    def line_round(self):
        """Engine 0 and the line unit, with the bench as the far end of the line on pins 8 and 9. Engine 0
        gets a loop of 13 words: RECV, CRCB ISR, PUSH and back, and from the label of the RECV three bytes
        sent, two from the TX FIFO and one of the CRC, and back. Some of its words are random ones. LINEDIV
        takes its settings in turn, every third round is low speed. Then packets of 0 to 12 bytes come in, a
        quarter of them faulty (line_wave()), with host frames between and during them: bytes for the engine
        to send, POPs, LINEDIV and LINECFG written under a packet, the engine cleared. Most rounds end with
        the unit left on under whatever comes next, the others switch it off."""
        r, e, ln, top = self.r, self.chip.engines[0], self.chip.line, self.top[0]
        self.uturn += 1
        div, per = LINES[self.uturn % len(LINES)] if r.random() < 0.9 else r.choice(LINES)
        low = self.uturn % 3 == 0
        slow = per > 8                  # a bit of 33 clocks: fewer and shorter packets
        a = r.randrange(top // 32) * 32 + r.randrange(18)
        back = isa.encode_jmpf(0, a)
        words = [isa.encode(isa.RECV, 0, a + 5), isa.encode(isa.CRCB, 0, 1), isa.encode(isa.PUSH, 0, 0), back,
                 gen_word(r, a + 4, top, True), isa.encode(isa.PULL, 0, 0), isa.encode(isa.SEND, 0, 0),
                 isa.encode(isa.CRCB, 0, 0), isa.encode(isa.PULL, 0, 0), isa.encode(isa.SEND, 0, 0),
                 isa.encode(isa.MOV, 0, 3 << 5 | r.choice((6, 7))), isa.encode(isa.SEND, 0, 0), back]
        for k in r.sample((1, 2, 5, 7, 8, 10), r.randrange(0, 3)):
            words[k] = gen_word(r, a + k, top, True)
        self.traps[0].update((a + 3, a + 12))               # renew() takes the two jumps back out again
        yield frame(C_CFG, 0, CTRL, self.junk(r.choice((0, 4))), fast=True)
        yield frame(C_CFG, 0, PTR, a, fast=True)
        for w in words:
            yield frame(C_PROG, 0, 0, w, fast=True)
        yield frame(C_CFG, 0, START, self.start_data(0, a), fast=True)
        # a tick a clock or so, where the engine waits most of a byte's time, or a few ticks a byte, where it loses bytes
        yield from self.cfg(0, CLKDIV, r.choice((16, 32, 64, 64) if slow else (0, 1, 2, 3, 4, 8, 8, 16)), fast=True)
        yield frame(C_CFG, 0, SHIFT, r.getrandbits(14) << 2 | r.choice((3, 3, 0, 1, 2)), fast=True)
        yield frame(C_CFG, 0, POLY, r.choice(POLYS), fast=True)
        yield frame(C_CFG2, 0, LDIV, div, fast=True)
        yield frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | LON | (LLOW if low else 0), fast=True)
        self.lidle = (0, 1) if low else (1, 0)
        yield frame(C_CFG, 0, CTRL, self.junk(3), fast=True)
        for _ in range(r.randrange(2, 4) if slow else r.randrange(4, 8)):
            if self.lidle is None:      # a reset ended the round
                return
            if not self.lq:
                fault = r.choice(("stuff", "cut", "short", "sync", "end")) if r.random() < 0.25 else None
                data = [r.choice((0xFF, 0xFF, 0x7F, 0xFE, 0, r.getrandbits(8))) if r.random() < 0.5 else r.getrandbits(8)
                        for _ in range(r.randrange(0, 4 if slow else 13))]
                self.lq.extend(line_wave(r, data, per, low, fault))
            k = r.random()
            if 0.44 <= k < 0.66 and r.random() < 0.6:
                # aimed: the frame ends some 50 clocks after the packet does, when the engine has begun its
                # answer and the unit sends. Without the wait it ends under the packet, if that is a long one
                while len(self.lq) > 150 and self.lidle is not None:
                    yield "idle", 4
            if 0.78 <= k < 0.84:        # aimed: the reset below comes while the unit sends
                for _ in range(120):
                    if ln.sending() or self.lidle is None:
                        break
                    yield "idle", 4
            if self.lidle is None:
                return
            if k < 0.26:
                yield frame(C_PUSH, 0, r.randrange(8), r.choice((0xFF, 0xFF, 0x80, r.getrandbits(8))), fast=r.random() < 0.7)
            elif k < 0.44:
                yield frame(C_POP, 0, r.randrange(8), r.getrandbits(16), fast=r.random() < 0.7)
            elif k < 0.56:              # the unit's registers under a packet
                yield frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | r.choice((0, 0, 1, 2, 3)), fast=True)
                yield frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | LON | (LLOW if low else 0), fast=True)
            elif k < 0.66:
                yield frame(C_CFG2, 0, LDIV, r.choice(LINES)[0] if r.random() < 0.6 else r.getrandbits(16), fast=True)
                yield frame(C_CFG2, 0, LDIV, div, fast=True)
            elif k < 0.7:
                yield frame(C_CFG, 0, CTRL, self.junk(r.choice((3, 3, 0, 1, 2, 5))))
                yield frame(C_CFG, 0, CTRL, self.junk(1), fast=True)
            elif k < 0.76:              # the same registers of an engine that has no unit: ignored
                yield frame(C_CFG2, r.randrange(1, N), r.choice((LDIV, LCFG)), r.getrandbits(16))
            elif k < 0.78 and self.rst_at > self.c + 1500 and self.lq:
                self.rst_at = self.c + r.randrange(200, 200 + len(self.lq))     # a reset inside a packet
                yield self.care()
            elif k < 0.84 and self.rst_at > self.c + 1500:
                self.rst_at = self.c + r.randrange(2, 60)                       # and one while the unit sends
                yield self.care()
            else:
                yield self.care() if r.random() < 0.5 else ("idle", r.randrange(20, 200))
        if self.lq:
            yield "idle", len(self.lq)
        self.lidle = None
        if r.random() < 0.3:
            yield frame(C_CFG2, 0, LCFG, r.getrandbits(14) << 2 | r.choice((0, 2)))

    def link_round(self):
        """Links come, bytes move, links go: two engines on one source, a chain, an engine on itself, a ring.
        A TX FIFO that a link left full then gets a PUSH from the host."""
        r, engs = self.r, self.chip.engines
        a, b, c, e = r.sample(range(N), 4)
        plan = ([(b, a), (c, a), (e, e)], [(b, a), (c, b), (e, e)], [(b, a), (c, b), (a, c)], [(b, a)])[self.lturn % 4]
        self.lturn += 1
        for d, s in plan:               # (destination, source)
            yield frame(C_CFG, d, LINK, r.getrandbits(13) << 3 | isa.LINK_EN | s)
        for _ in range(r.randrange(4, 12)):
            yield self.care() if r.random() < 0.5 else frame(r.choice((C_PUSH, C_POP, C_STATUS)), r.randrange(N),
                                                             r.randrange(8), r.getrandbits(16))
        for d, s in plan:
            if r.random() < 0.85:
                full = len(engs[d].tx) >= FULL
                if full and engs[s].rx:                     # the link is backed up: a POP is refused by the link
                    yield frame(C_POP, s, r.randrange(8), r.getrandbits(16))
                if full:                                    # stopped, so that the FIFO is still full without its link
                    yield frame(C_CFG, d, CTRL, self.junk(0))
                yield frame(C_CFG, d, LINK, r.getrandbits(13) << 3 | r.randrange(4))
                if full:
                    yield frame(C_PUSH, d, r.randrange(8), r.getrandbits(16))
                    yield frame(C_CFG, d, CTRL, self.junk(1))

    # ---- aimed frames
    def until(self, e):
        """Clocks from this one to the edge at which engine e next tries an instruction, from the model's
        divider and delay counter. Holds as long as no frame stops or clears the engine before."""
        d = max(e.clkdiv, 1)
        return d - e.cnt + e.delay * d

    def on_exec(self, i, op, skip):
        """Wait until engine i stands in the delay before an instruction `op` with a whole frame's time to go:
        idle, or a frame for another engine when there is time for one. -> the idle clocks before a frame at
        the fastest timing whose effect lands on that instruction's edge, or None if it does not come."""
        e = self.chip.engines[i]
        for _ in range(40):
            if not e.run:
                break
            n = self.until(e)
            if n >= model.Host.APPLY + model.Host.FRAME + 4:
                yield self.care(skip, fast=True)
            elif e.word_at_pc() >> 12 == op and n >= model.Host.APPLY:
                return n - model.Host.APPLY     # CS falls in clock c: the effect is at edge c + APPLY
            else:
                yield "idle", n
        return None

    def unlink(self, only=None):
        """Every link off, or with only: the link of that engine and the links that take from it."""
        for e in self.chip.engines:
            if e.link & isa.LINK_EN and only in (None, e.index, e.link & 3):
                yield frame(C_CFG, e.index, LINK, 0, fast=True)

    def pump(self, i, kind, div, pin=8, go=True):
        """Stop engine i, load a loop (pump_words) at a random address, START there, CLKDIV div, and with go
        start it from a CLR. Every frame whole and at the fastest timing. -> the address"""
        r = self.r
        a = r.randrange(self.top[i] // 32) * 32 + r.randrange(27)       # LAST becomes 63: no loop holds word 63
        self.traps[i].add(a + len(pump_words(kind, a)) - 1)     # renew() takes the loop's JMP out again
        yield frame(C_CFG, i, CTRL, 0, fast=True)
        yield frame(C_CFG, i, PTR, a, fast=True)
        for w in pump_words(kind, a, pin):
            yield frame(C_PROG, i, 0, w, fast=True)
        yield frame(C_CFG, i, START, a, fast=True)
        yield from self.cfg(i, CLKDIV, div, fast=True)
        if go:
            yield frame(C_CFG, i, CTRL, 3, fast=True)
        return a

    def aim_tx(self):
        """PUSH frames that land on the clock of a PULL from a FIFO that is not empty."""
        r, i = self.r, self.r.randrange(N)
        yield from self.unlink()
        yield from self.pump(i, r.choice(("pull", "wait")), r.randrange(13, 18))    # "wait": stalled until a byte
        for _ in range(3):
            yield frame(C_PUSH, i, 0, r.getrandbits(8), fast=True)
        for _ in range(r.randrange(2, 5)):
            pre = yield from self.on_exec(i, isa.PULL, (i,))
            if pre is None:
                return
            yield frame(C_PUSH, i, 0, r.getrandbits(8), pre=pre, fast=True)
        yield from self.renew(i, clkdiv=True)

    def aim_rx(self):
        """POP frames that land on the clock of a PUSH, into a FIFO with room and into a full one, and a CTRL
        write with CLR_OVF that lands on the clock of a drop."""
        r, i = self.r, self.r.randrange(N)
        e = self.chip.engines[i]
        yield from self.unlink()
        a = yield from self.pump(i, "push", 1)              # fast at first: the RX FIFO is full after 800 clocks
        for _ in range(5):
            yield self.care((i,), fast=True)
        yield frame(C_CFG, i, CTRL, 0, fast=True)           # stopped with no CLR: the FIFO keeps its bytes
        yield from self.cfg(i, CLKDIV, r.randrange(13, 18), fast=True)
        yield frame(C_CFG, i, CTRL, 1, fast=True)
        for k in range(r.randrange(3, 7)):                  # first CLR_OVF on a drop, POP on a drop, POP on a PUSH
            pre = yield from self.on_exec(i, isa.PUSH, (i,))
            if pre is None:
                return
            full = len(e.rx) >= FULL
            if full and (k == 0 or k > 2 and r.random() < 0.5):
                yield frame(C_CFG, i, CTRL, self.junk(5), pre=pre, fast=True)
                yield frame(C_STATUS, i, fast=True)         # RX_OVF has to read 1
            elif not full and k > 2 and r.random() < 0.3:
                yield "idle", self.until(e)                 # let this PUSH fill the FIFO again
            else:
                yield frame(C_POP, i, pre=pre, fast=True)
        if len(e.rx) >= FULL:           # the pump's PUSH made blocking: it waits on the full FIFO until a POP
            yield frame(C_CFG, i, CTRL, 0, fast=True)
            yield frame(C_CFG, i, PTR, a + 1, fast=True)
            yield frame(C_PROG, i, 0, isa.encode(isa.PUSH, 15, 0x80), fast=True)
            yield frame(C_CFG, i, CTRL, 1, fast=True)
            yield "idle", 2 * model.Host.FRAME
            yield frame(C_POP, i, fast=True)
        yield from self.renew(i, clkdiv=True)

    def aim_link(self):
        """A CLR that works in the clock in which a link moves a byte into the cleared engine's TX FIFO, or
        out of its RX FIFO. The byte crosses one clock after the source's PUSH, and a CLR works one clock
        after its CTRL write, so the write is aimed at the PUSH."""
        r = self.r
        s, d = r.sample(range(N), 2)
        yield from self.unlink()
        yield from self.pump(s, "push", r.randrange(13, 18))
        yield frame(C_CFG, d, LINK, r.getrandbits(13) << 3 | isa.LINK_EN | s, fast=True)
        for k in range(r.randrange(2, 5)):                  # the first two: one for the source, one for the destination
            pre = yield from self.on_exec(s, isa.PUSH, (s, d))
            if pre is None:
                return
            yield frame(C_CFG, (s, d)[k] if k < 2 else r.choice((s, d)), CTRL, self.junk(3), pre=pre, fast=True)
        yield frame(C_CFG, d, LINK, 0, fast=True)
        yield from self.renew(s, clkdiv=True)

    def aim_pins(self):
        """Two engines that write different values to one output and to one direction bit in one clock. Both
        run the "blink" loop on one pin, an instruction a clock, and the second is started so that it runs one
        word behind the first: a CLR works at edge c + APPLY + 1 for a frame that starts in clock c, and the
        first instruction runs one clock after it."""
        r = self.r
        i, j = r.sample(range(N), 2)
        pin, e = r.randrange(8, 16), self.chip.engines[i]
        a = yield from self.pump(i, "blink", r.randrange(2), pin)
        yield from self.pump(j, "blink", r.randrange(2), pin, go=False)
        # engine i executes word e.pc at edge c + 1, and has to be at a + 1 at edge c + pre + APPLY + 2
        if e.run and a <= e.pc < a + 5 and not e.delay:
            yield frame(C_CFG, j, CTRL, 3, pre=(a + 1 - e.pc - model.Host.APPLY - 1) % 5, fast=True)
            for _ in range(r.randrange(1, 4)):
                yield self.care((i, j), fast=True)
        yield from self.renew(i, clkdiv=True)
        yield from self.renew(j, clkdiv=True)


@cocotb.test(timeout_time=TIMEOUT_MS, timeout_unit="ms")
async def random_traffic(dut):
    """Random host traffic and random programs for each seed, compared with the model on every clock. In the
    default run and in the long run every count has to reach its minimum."""
    cocotb.start_soon(Clock(dut.clk, PERIOD_NS, "ns").start())
    dut.ena.value = 1
    await FallingEdge(dut.clk)
    did = Counter()
    path = os.environ.get("RANDOM_DUMP")
    dump = open(path, "w") if path else None
    frames, ticks, waits, done, fail = 0, [0] * N, [0] * N, [0] * N, None
    for seed in SEEDS:
        b = Bench(dut, seed, did, dump)
        fail = await b.run()
        frames += b.frames
        for i in range(N):
            ticks[i], waits[i], done[i] = ticks[i] + b.ticks[i], waits[i] + b.waits[i], done[i] + b.done[i]
        if dump:
            dump.write(f"seed {seed}: the last {len(b.tail)} clocks\n" + "\n".join(b.tail) + "\n" + "".join(
                f"seed {seed} engine {i}: running {b.runs[i]} clocks, {b.ticks[i]} ticks, {b.waits[i]} waits, "
                f"{b.done[i]} instructions\n" for i in range(N)))
        if fail:
            break
    share = [done[i] / max(1, done[i] + waits[i]) for i in range(N)]
    if dump:
        dump.write("".join(f"count {k} {n}\n" for k, n in sorted(did.items()))
                   + "".join(f"count share.{i} {s:.3f}\n" for i, s in enumerate(share)))
        dump.close()
    if fail:
        raise AssertionError(fail)      # raised, not asserted: cocotb rewrites an assert and logs its message again
    low = [] if COL is None else [f"{k}: {did[k]} < {m[COL]}" for k, m in MIN.items() if did[k] < m[COL]]
    low += [f"engine {i} completes {s:.2f} of its attempts < {MIN_SHARE}" for i, s in enumerate(share) if s < MIN_SHARE]
    low += [f"{k}: no minimum" for k in sorted(set(did) - set(MIN))]
    summary = (f"random chip test: seeds {','.join(map(str, SEEDS))}, {CLOCKS} clocks each, {frames} host frames, "
               f"{did['rst.n']} resets, {sum(done)} instructions, completed for each attempt "
               f"{' '.join(f'{s:.2f}' for s in share)} and for each tick {sum(done) / max(1, sum(ticks)):.2f}, "
               f"look inside {'on' if INSIDE else 'off'}, {len(low)} of {len(MIN) + N} counts under their minimum")
    if COL is None:                     # other seeds or another length: the counts are logged, not checked
        dut._log.info(summary + " (not checked). Counts: " + " ".join(f"{k}={n}" for k, n in sorted(did.items())))
    elif low:
        raise AssertionError(f"{summary}: {'; '.join(low[:8])}"[:600])
    else:
        dut._log.info(summary)
