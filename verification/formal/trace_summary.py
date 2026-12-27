#!/usr/bin/env python3
"""Prints what happens in a chip_formal trace (.vcd): each host command,
and the given signals of the wrapper over a range of clocks.  (Written by Claude.)
usage: trace_summary.py trace.vcd [first_clock last_clock sig ...]"""
import sys, re
f = sys.argv[1]
ids, scope, vals, t, rows = {}, [], {}, 0, {}
want_default = ["cmd_valid", "cmd", "eng", "reg_addr", "data", "accept_push", "accept_pop"]
extra = sys.argv[4:]
with open(f) as fh:
    for line in fh:
        line = line.strip()
        if line.startswith("$scope"): scope.append(line.split()[2])
        elif line.startswith("$upscope"): scope.pop()
        elif line.startswith("$var"):
            p = line.split()
            if scope == ["chip_formal"]: ids.setdefault(p[3], []).append(p[4])
        elif line.startswith("#"):
            rows[t] = dict(vals); t = int(line[1:])
        elif line and line[0] in "01xz" and line[1:] in ids:
            for n in ids[line[1:]]: vals[n] = line[0]
        elif line and line[0] == "b":
            v, i = line[1:].split()
            if i in ids:
                for n in ids[i]: vals[n] = v
rows[t] = dict(vals)
times = sorted(rows)[1:][::2]      # two samples per clock in the file
step = times[1] - times[0] if len(times) > 1 else 1
def num(v):
    return int(v, 2) if v and set(v) <= set("01") else v
names = {0: "STATUS", 1: "PROG", 2: "CFG", 3: "PUSH", 4: "POP"}
regs = {0: "CLKDIV", 1: "CTRL", 2: "START", 3: "SHIFT", 4: "JMPPIN", 5: "PTR", 6: "LINK"}
for k, tm in enumerate(times):
    r = rows[tm]
    if r.get("cmd_valid") == "1":
        c, e, g, d = (num(r.get(x)) for x in ("cmd", "eng", "reg_addr", "data"))
        s = f"clock {k:3d}: host {names.get(c, c)} engine {e}"
        if c == 2: s += f" {regs.get(g, g)} = 0x{d:04x}"
        if c == 3: s += f" byte 0x{d & 255:02x} accepted={r.get('accept_push')}"
        if c == 4: s += f" accepted={r.get('accept_pop')}"
        print(s)
if extra:
    a, b = int(sys.argv[2]), int(sys.argv[3])
    print("clock  " + "  ".join(extra))
    for k in range(a, b + 1):
        r = rows[times[k]]
        print(f"{k:5d}  " + "  ".join(str(r.get(x, '?')) for x in extra))
