#!/usr/bin/env python3
"""Does prove.py notice a fault? Written by Claude (docs/ai-use.md).

    python verification/model/faults.py                    every fault, about 25 minutes on one core
    python verification/model/faults.py --jobs 4 model     one of the lists: model, engine, project, fifo8
    python verification/model/faults.py m07 p05_link_into_full

Each fault is one wrong edit to a copy of the model or of the RTL. The parts
of prove.py that look at the edited code run on that copy, first with --quick
and then in full, until one of them fails: then the proof as a whole fails
too. A fault whose note says NOT A BREAK changes nothing that the claim is
about, and has to pass. The RTL's faults are those of
verification/formal/mutants_*.py and three more.
"""
import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
import time
from multiprocessing.pool import ThreadPool
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

# The model's faults, under the part of prove.py that looks at them: (file of mockingbird/, text, other text, what is
# wrong). They are named m01, m02 and so on in this order.
MODEL = {
    "instructions": [
        ("model", "nxt = (self.pc & ~31) | target", "nxt = target", "JMP leaves its page"),
        ("model", "take = self.x != 0\n                if take:\n                    self.x -= 1",
         "take = self.x != 0\n                self.x = (self.x - 1) & M8", "X-- counts down from 0"),
        ("model", "6: pin == 1, 7: pin == 0", "6: pin == 0, 7: pin == 1", "JMP PIN and !PIN swapped"),
        ("model", "& 1 != arg >> 7", "& 1 == arg >> 7", "WAIT waits for the other level"),
        ("model", "data = 0 if arg & 0x80 else", "data = 0 if arg & 0x40 else", "IN NULL decoded from the wrong bit"),
        ("model", "((self.isr >> n) | (data << (8 - n))) & M8", "((self.isr >> n) | data) & M8", "IN to the right puts the bits low"),
        ("model", "((self.isr << n) | data) & M8", "((self.isr << 1) | data) & M8", "IN to the left shifts by one"),
        ("model", "data, self.osr = self.osr & mask, self.osr >> n", "data, self.osr = self.osr & mask, self.osr >> 1",
         "OUT to the right shifts by one"),
        ("model", "(self.osr >> (8 - n)) & mask", "self.osr & mask", "OUT to the left sends the low bits"),
        ("model", "data >> k)", "data >> (n - 1 - k))", "OUT lays the bits on the pins the other way round"),
        ("model", "                self.rx_ovf = True\n", "                pass\n", "a dropped byte does not set RX_OVF"),
        ("model", "                self.rx.append(self.isr)\n            self.isr = 0",
         "                self.rx.append(self.isr)\n                self.isr = 0", "a dropped PUSH keeps ISR"),
        ("model", "                self.osr = self.x\n            else:", "                self.osr = 0\n            else:",
         "PULL NOBLOCK on empty loads 0"),
        ("model", "if arg & 0x80:\n                    return False\n                self.osr",
         "if not arg & 0x80:\n                    return False\n                self.osr", "PULL blocks when it should not"),
        ("model", "src != 5 and mop <= 2", "mop <= 2", "MOV from the reserved source writes 0"),
        ("model", "src != 5 and mop <= 2", "src != 5", "MOV with the reserved operation copies"),
        ("model", '[::-1], 2)\n                if dst', ', 2)\n                if dst', "MOV :: does not reverse"),
        ("model", "self.crc & M8, self.crc >> 8)[src]", "self.crc >> 8, self.crc & M8)[src]", "CRCL and CRCH swapped"),
        ("model", "self.y = arg & 0x7F", "self.y = arg & 0x3F", "SET Y loses a bit"),
        ("model", "(arg >> 6) & 1)", "(arg >> 5) & 1)", "SETP takes its value from the wrong bit"),
        ("model", "(self.osr & 1 if self.out_right else self.osr >> 7,", "(self.osr >> 7 if self.out_right else self.osr & 1,",
         "CRC OSR takes the bit OUT sends last"),
        ("model", "self.isr >> 7 if self.in_right else", "self.isr >> 7 if self.out_right else", "CRC ISR follows OUT_RIGHT"),
        ("isa", "CRC_LOAD, CRC_ONES = 0x80, 0x01", "CRC_LOAD, CRC_ONES = 0x80, 0x02", "CRC ONES decoded from the wrong bit"),
        ("isa", "return (1 << poly_reg.bit_length()) - 1", "return 0xFFFF", "CRC ONES sets all 16 bits"),
        ("isa", "return (crc >> 1) ^", "return (crc >> 2) ^", "a CRC step shifts by two"),
        ("isa", "if (crc ^ bit) & 1 else 0", "if crc & 1 else 0", "a CRC step ignores its data bit"),
        ("model", "        # reserved opcodes execute as NOP\n", "        elif op == 12:\n            self.x = 0\n",
         "a reserved opcode clears X"),
        ("model", "b = idx - 8", "b = (idx - 8) ^ 1", "directions land on the neighbour pin"),
        ("model", "elif idx != isa.HOST_MISO:", "else:", "an engine can write output 7"),
        ("model", "if idx >= isa.NPINS:\n            return", "if idx >= isa.NPINS:\n            idx -= 16", "a group past pin 15 wraps to pin 0"),
        ("model", "                self.rx.append(self.isr)\n", "                self.rx.append(self.isr)\n                self.rx_ovf = False\n",
         "a PUSH that fits clears RX_OVF"),
        ("model", "nxt = (self.pc + 1) % isa.DEPTH", "nxt = (self.pc + (1 if self.clkdiv < 1000 else 2)) % isa.DEPTH",
         "a slow engine skips every other word"),
        ("model", "self.x = arg & 0x7F", "self.x = arg & 0x7F if self.index != 2 else 0", "SET X loads 0 in engine 2"),
    ],
    "ticks": [
        ("model", "self.delay -= 1", "self.delay = 0", "a delay takes one tick"),
        ("model", "self.stalled = not done", "self.stalled = self.stalled or not done", "STALLED never clears"),
        ("model", "max(self.clkdiv, 1) - 1", "max(self.clkdiv, 1)", "a tick comes one clock late"),
        ("model", "max(self.clkdiv, 1) - 1", "max(self.clkdiv, 2) - 1", "CLKDIV 0 and 1 run at half speed"),
        ("model", "self.cnt = 0                  # divider held at zero while stopped", "pass", "a stopped divider keeps its count"),
        ("model", "self.delay = (word >> 8) & 0xF", "self.delay = (self.mem[self.pc] >> 8) & 0xF", "the delay comes from the next word"),
        ("model", "(word >> 8) & 0xF", "(word >> 8) & 0x7", "a delay of 8 or more is cut"),
        ("model", "        self.stalled = not done\n", "        self.stalled = not done\n        self.rx_ovf = False\n", "an instruction clears RX_OVF"),
        ("model", "        if self.delay:\n", "        if self.delay and self.index != 3:\n", "engine 3 has no delays"),
        ("model", "        if done:\n", "        if True:\n", "an instruction that stalls starts its delay"),
    ],
    "clear": [
        ("model", "self.pc = self.start", "self.pc = 0", "CLR ignores START"),
        ("model", "self.crc = 0\n", "self.crc = getattr(self, 'crc', 0)\n", "CLR keeps the CRC register"),
        ("model", "        self.rx.clear()\n", "", "CLR keeps the RX FIFO"),
        ("model", "self.rx_ovf = False\n        self.stalled", "self.rx_ovf = getattr(self, 'rx_ovf', False)\n        self.stalled", "CLR keeps RX_OVF"),
        ("model", "self.cnt = 0\n        self.tx.clear()", "self.cnt = getattr(self, 'cnt', 0)\n        self.tx.clear()",
         "CLR does not restart the divider"),
        ("model", "        self.stalled = False\n\n", "        self.stalled = False\n        self.pins.oe = 0\n\n", "CLR lets go of the pins"),
        ("model", "        self.stalled = False\n\n", "        self.stalled = False\n        self.run = False\n\n", "CLR stops the engine"),
    ],
    "commands": [
        ("model", "if self.run:                      # loading needs", "if False:                      # loading needs",
         "PROG writes to a running engine"),
        ("model", "self.ptr = (self.ptr + 1) % isa.DEPTH", "self.ptr = self.ptr + 1", "PTR does not wrap"),
        ("model", "self.run = bool(val & isa.CTRL_RUN)", "self.run = bool(val)", "any bit of CTRL starts the engine"),
        ("isa", "CTRL_CLR_OVF = 4", "CTRL_CLR_OVF = 8", "CLR_OVF decoded from the wrong bit"),
        ("model", "self.start = val & (isa.DEPTH - 1)", "self.start = val & 31", "START cannot reach the second page"),
        ("model", "bool(val & isa.SHIFT_OUT_RIGHT)", "bool(val & isa.SHIFT_IN_RIGHT)", "OUT_RIGHT taken from the wrong bit"),
        ("model", "self.jmppin = val & 15", "self.jmppin = val & 7", "JMPPIN cannot name pins 8 to 15"),
        ("model", "self.link = val & 7", "self.link = val & 3", "a link is never enabled"),
        ("model", "self.poly = val", "self.poly = val & 0x7FFF", "POLY loses its top bit"),
        ("model", "if self.tx_linked() or len(self.tx) >= isa.FIFO_DEPTH:", "if self.tx_linked() or len(self.tx) >= isa.FIFO_DEPTH - 1:",
         "the host cannot push a 16th byte"),
        ("model", "if self.tx_linked() or len(self.tx) >= isa.FIFO_DEPTH:", "if len(self.tx) >= isa.FIFO_DEPTH:",
         "NOT A BREAK: push() accepts a byte for a linked FIFO, and by rule 2 no host calls it there"),
        ("model", "self.run = bool(val & isa.CTRL_RUN)\n", "self.run = bool(val & isa.CTRL_RUN)\n            self.stalled = False\n",
         "a CTRL write clears STALLED"),
        ("model", "self.mem[self.ptr] = word & 0xFFFF\n", "self.mem[self.ptr] = word & 0xFFFF\n        self.x = self.pc = 0\n",
         "PROG clears X and PC"),
        ("model", "        self.tx.append(byte & M8)\n", "        self.tx.append(byte & M8)\n        self.peers[0].osr = 0\n",
         "a PUSH clears OSR of engine 0"),
    ],
    "status": [
        ("model", "((not self.tx) and isa.ST_TX_EMPTY)", "((not self.rx) and isa.ST_TX_EMPTY)", "TX_EMPTY shows the RX FIFO"),
        ("model", "(len(self.tx) >= isa.FIFO_DEPTH or self.tx_linked()) and isa.ST_TX_FULL",
         "(len(self.tx) >= isa.FIFO_DEPTH) and isa.ST_TX_FULL", "status does not refuse the host on a linked TX FIFO"),
        ("model", "(bool(self.rx) and not self.rx_linked() and isa.ST_RX_VALID)", "(bool(self.rx) and isa.ST_RX_VALID)",
         "status does not refuse the host on a linked RX FIFO"),
        ("model", "(self.rx_ovf and isa.ST_RX_OVF))", "(self.rx_ovf and (vars(self).update(rx_ovf=False) or isa.ST_RX_OVF)))",
         "reading the status byte clears RX_OVF"),
    ],
    "links": [
        ("model", "winner[src] = dst", "winner.setdefault(src, dst)", "the lowest engine wins a shared source"),
        ("model", "if self.engines[s].rx and len(dst.tx) < isa.FIFO_DEPTH]", "if self.engines[s].rx]", "a link pushes a full FIFO"),
        ("model", "if self.engines[s].rx and len(dst.tx) < isa.FIFO_DEPTH]", "if len(dst.tx) < isa.FIFO_DEPTH]",
         "a link pops an empty FIFO"),
        ("model", "if dst.link & isa.LINK_EN and src <", "if src <", "a link that is switched off moves bytes"),
        ("model", "winner[src] = dst\n", "winner[src] = dst\n                dst.stalled = False\n", "a link clears STALLED of its engine"),
    ],
    "clock": [
        ("model", "for e in self.engines:      # ascending order", "for e in reversed(self.engines):      # ascending order",
         "the lower engine wins a pin"),
        ("model", """            moves = self._link_moves()  # decided on the FIFO state before this clock
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
""", """            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
            moves = self._link_moves()  # decided on the FIFO state before this clock
""", "links decide after the engines have moved"),
        ("model", "self.s2, self.s1 = self.s1, self.inp", "self.s2, self.s1 = self.inp, self.inp", "one synchronizer stage"),
        ("model", "inp = self.pins.s2", "inp = self.pins.s1", "engines read the first synchronizer stage"),
        ("model", "            self.pins.sync()\n", "            self.pins.sync()\n            self.engines[0].stalled = False\n",
         "engine 0 never shows STALLED"),
        ("model", "            self.pins.sync()\n", "            self.pins.sync()\n            self.engines[3].cnt = 0\n", "the divider of engine 3 never counts"),
    ],
    "reset": [
        ("model", "        self.clkdiv = 0\n", "        self.clkdiv = 2\n", "another CLKDIV after reset"),
    ],
    "host": [
        ("model", "LATCH = 4 + 7 * 8 + 3", "LATCH = 4 + 7 * 8 + 2", "Host reads the status one clock early"),
        ("model", "APPLY = 4 + 23 * 8 + 4", "APPLY = 4 + 23 * 8 + 5", "a command of Host comes one clock late"),
        ("model", "FRAME = 4 + 23 * 8 + 4 + 4", "FRAME = 4 + 23 * 8 + 4 + 3", "Host leaves CS high for 3 clocks only"),
        ("model", "else bool(valid)", "else True", "Host pops an empty FIFO"),
        ("model", "self.e.push(self.tx.popleft())", "self.e.push(self.tx.pop())", "Host sends its newest byte first"),
        ("model", "                self.refused += 1\n", "                self.refused += 1\n                self.tx and self.tx.popleft()\n",
         "Host drops a byte that was refused"),
        ("model", "if self._t == self.APPLY:", "if self._t % 1000 == self.APPLY:", "a slow Host gives its command twice"),
        ("model", 'self._op = "pop" if self._last == "push" else "push"', 'self._op = "push"', "Host never pops while it has bytes to send"),
        ("model", "self.e.push(self.tx.popleft())", "self.e.push(self.tx.popleft() if len(self.tx) < 4 else self.tx.pop())",
         "Host sends its newest byte first while four or more wait"),
        ("model", "self.rx.append(self.e.pop())", "self.rx.insert(0, self.e.pop())", "Host puts a popped byte in front of the others"),
        ("model", "self.tx.extend(data)", "self.tx.extendleft(data)", "send() puts its bytes in front of those that wait"),
    ],
    "chips": [
        ("model", "src = dst.link & 3", "src = dst.link & (len(self.engines) - 1)", "in a smaller Chip a link to a missing engine finds another one"),
        ("model", "src < len(self.engines)", "src <= len(self.engines)", "a link to a missing engine stops a smaller Chip"),
        ("model", "        for _ in range(n):\n            inp = self.pins.s2\n", "        inp = self.pins.s2\n        for _ in range(n):\n",
         "clock(n) samples the inputs once"),
        ("model", "for i, e in enumerate(self.engines):", "for i, e in enumerate(reversed(self.engines)):", "the engines are numbered from the end"),
    ],
}
# The parts that look at each file of the RTL. host_port.v is not in the lists: the proof host.sby of verification/formal
# and its own broken designs are for that file.
RTL = {"engine": ("reset", "clear", "ticks", "instructions"), "fifo8": ("fifo",),
       "project": ("wiring", "reset", "always", "clear", "ticks", "status", "commands", "links", "clock")}


MORE = {
    "chip": {
        "p22_push_looks_at_reg": ("project", "cmd == 3'd3 && accept_push", "cmd == 3'd3 && reg_addr == 3'd0 && accept_push",
                                  "PUSH works only with 0 in the bits that name a config register"),
        "p23_prog_looks_at_reg": ("project", "sel && cmd == 3'd1 && !run[e]", "sel && cmd == 3'd1 && reg_addr == 3'd0 && !run[e]",
                                  "PROG works only with 0 in the bits that name a config register"),
    },
    "fifo": {
        "f18_reset_from_17": ("fifo8", "if (!rst_n || flush)", "if ((!rst_n || flush) && (wp - rp) <= 5'd16)",
                              "a reset does nothing when the pointers wake up more than 16 apart"),
    },
}


def rtl_list(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "verification" / "formal" / f"mutants_{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.MUTANTS | MORE.get(name, {})


def lists():
    """{list: {name: (folder, file, text, other text, what is wrong, parts)}}"""
    model = [(part, *m) for part, ms in MODEL.items() for m in ms]
    out = {"model": {f"m{i:02d}": ("mockingbird", f"{f}.py", a, b, note, (part,))
                     for i, (part, f, a, b, note) in enumerate(model, 1)}}
    for name, key in (("engine", "engine"), ("chip", "project"), ("fifo", "fifo8")):
        out[key] = {k: ("src", f"{f}.v", a, b, note, RTL[f]) for k, (f, a, b, note) in rtl_list(name).items() if f in RTL}
    return out


def run(job):
    """-> (name, verdict, the part that fails and where, what is wrong, seconds)"""
    key, (folder, file, old, new, note, parts) = job
    t = time.time()
    with tempfile.TemporaryDirectory(prefix="fault-") as tmp:
        copy = Path(tmp) / folder
        shutil.copytree(REPO / folder, copy, ignore=shutil.ignore_patterns("__pycache__"))
        text = (copy / file).read_text()
        if old not in text:
            return key, "ERROR", f"the text to edit is not in {folder}/{file}", note, 0
        (copy / file).write_text(text.replace(old, new, 1))
        where = ["--src", str(copy)] if folder == "src" else ["--model", tmp]
        for quick in (["--quick"], []) if "instructions" in parts else ([],):
            p = subprocess.run([sys.executable, "-B", str(HERE / "prove.py"), "--stop", "--jobs", "1", *where, *quick,
                                *(a for part in parts for a in ("--only", part))], capture_output=True, text=True)
            if p.returncode:
                break
    failed = re.findall(r"^FAILS +(\w+) .*\n +(.*)", p.stdout, re.M)
    if p.returncode == 1 and failed:
        verdict, said = "noticed", f"{failed[0][0]}: {failed[0][1].split(': for example')[0][:100]}"
    elif p.returncode == 1 and "than this proof knows" in p.stderr:     # a register is gone: prove.py refuses to start
        verdict, said = "noticed", p.stderr.strip()[-100:]
    elif p.returncode == 0:
        verdict, said = "passes", ""
    else:
        verdict, said = "ERROR", (p.stdout + p.stderr).strip()[-200:]
    return key, verdict, said, note, round(time.time() - t)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*", help="faults or lists: model, engine, project, fifo8")
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    groups = lists()
    every = {k: v for g in groups.values() for k, v in g.items()}
    names = [k for n in a.names for k in (groups[n] if n in groups else [n])] or list(every)
    unknown = [n for n in names if n not in every]
    if unknown:
        sys.exit(f"no such fault: {', '.join(unknown)}")
    wrong, count = 0, 0
    with ThreadPool(a.jobs) as pool:
        for key, verdict, where, note, secs in pool.imap_unordered(run, [(n, every[n]) for n in names]):
            ok = verdict == ("passes" if note.startswith("NOT A") or note.endswith("NOT A REAL BREAK") else "noticed")
            wrong, count = wrong + (not ok), count + 1
            print(f"{'' if ok else 'WRONG '}{key:26s} {verdict:8s} {secs:4d} s  {where}  | {note}", flush=True)
    print(f"{count} faults, {f'{wrong} NOT as expected' if wrong else 'all as expected'}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
