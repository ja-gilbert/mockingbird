#!/usr/bin/env python3
"""Proof that a wrong edit of src/usb_line.v shows at no port of the line unit. Written by Claude (docs/ai-use.md).

    python verification/wrong-edits/unit_ports.py L0153 L0305        # these edits, under a minute each
    python verification/wrong-edits/unit_ports.py --jobs 4 L0153 ...

For edits of the line unit that no test catches. harmless.py cannot settle
most of them: it wants the two chips to hold the same, register by register,
and these edits leave a register of the unit with another value at a time
when nobody can read it, such as BYTE while no byte waits.

The proof puts two units side by side, src/'s and the edited one, and gives
both the same inputs. Every input is free in every clock: both lines,
LINEDIV, ON, LOW, the three strobes and the byte of a SEND. The first clock
is a reset clock, and before it each unit holds anything, so a register that
the edit no longer resets starts with any value. One thing is given, as in
verification/formal/line.sby: no SEND comes while HELD is 1. To prove, in
every clock after the first:

  - WAITS, ENDED, HELD and "the unit is sending" are the same,
  - BYTE is the same while a byte waits,
  - the levels for D+ and D- are the same while the unit sends.

That is all the chip reads of the unit. The chip's proof shows that the pads
have the unit's levels only while it sends (X3) and that its flags, its byte
and its strobes are engine 0's and no other's (X2); the engine's proof shows
that a RECV takes BYTE only while one waits and that a SEND never comes while
HELD is 1 (E15). So an edit that is "the same at the ports" here changes
nothing that an engine, a pin or the host can see.

ABC's PDR does the proof: it finds by itself what the two units must have in
common, or a run of clocks after which a port differs. Before the edits two
controls run: the unit beside itself has to be the same, and the unit without
the reset of its phase has to show. If either comes out otherwise the tool
stops, since its answers would mean nothing.

What it says of an edit:
  same at the ports   proven, for every clock and every input
  shows at a port     some inputs make a port differ: a host can see it, so a test should
  cannot be built     Yosys refuses the edited file, for one, a register driven from two blocks
  no answer           the solver did not finish in the time given (--limit)

Needs sby, yosys and ABC, as verification/formal does.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

from run_edits import EDITS, REPO

INPUTS = "clk rst_n on low_speed linediv dp dm ln_take ln_clear ln_send ln_wdata".split()
OUTPUTS = {"dp_out": 1, "dm_out": 1, "sending": 1, "ln_byte": 8, "ln_waits": 1, "ln_ended": 1, "ln_held": 1}
CONTROLS = {            # name: (text of src/usb_line.v, what stands in its place, the answer there has to be)
    "the unit beside itself": ("", "", "same at the ports"),
    "the phase not reset": ("phase   <= 8'd0;", ";", "shows at a port"),
}

BOTH = """`default_nettype none
// Two line units on the same inputs: a is src/'s, b the edited one. Written by unit_ports.py.
module both (
    input wire clk, input wire rst_n, input wire on, input wire low_speed, input wire [15:0] linediv,
    input wire dp, input wire dm, input wire ln_take, input wire ln_clear, input wire ln_send, input wire [7:0] ln_wdata
);
{wires}
    usb_line   a ({inputs}, {a});
    usb_line_e b ({inputs}, {b});
    reg f_pv = 1'b0;
    always @(posedge clk) f_pv <= 1'b1;
    always @(*) if (!f_pv) assume (!rst_n);             // the first clock is a reset clock
    always @(*) assume (!(ln_send && a_ln_held));       // engine 0's promise (E15c of engine.sby, X2_send_fits of chip.sby)
    always @(*) if (f_pv) begin
        same_flags:  assert ({{a_ln_waits, a_ln_ended, a_ln_held, a_sending}} == {{b_ln_waits, b_ln_ended, b_ln_held, b_sending}});
        same_byte:   assert (!a_ln_waits || a_ln_byte == b_ln_byte);
        same_levels: assert (!a_sending || {{a_dp_out, a_dm_out}} == {{b_dp_out, b_dm_out}});
    end
endmodule
"""
SBY = """[options]
mode prove
[engines]
abc pdr
[script]
read_verilog usb_line.v
read_verilog usb_line_e.v
read_verilog -formal both.v
prep -flatten -top both
[files]
usb_line.v
usb_line_e.v
both.v
"""


def compare(job):
    """-> (name, what the proof says, a word on why)"""
    name, old, new, limit = job
    src = (REPO / "src" / "usb_line.v").read_text()
    if isinstance(old, tuple):                  # an edit of edits.json: (start, end, text)
        start, end, text = old
        if src[start:end] != text:
            return name, "does not apply", "src/usb_line.v is not the file the edits were made for"
        edited = src[:start] + new + src[end:]
    else:
        if old not in src:
            return name, "does not apply", "the text of this control is not in src/usb_line.v"
        edited = src.replace(old, new, 1) if old else src
    edited, n = re.subn(r"\bmodule\s+usb_line\b", "module usb_line_e", edited)
    if n != 1:
        return name, "does not apply", "no module usb_line in the edited file"
    inputs = ", ".join(f".{p}({p})" for p in INPUTS)
    wires = "\n".join(f"    wire {f'[{w - 1}:0] ' if w > 1 else ''}{x}_{o};" for x in "ab" for o, w in OUTPUTS.items())
    with tempfile.TemporaryDirectory(prefix="unit-ports-") as tmp:
        t = Path(tmp)
        (t / "usb_line.v").write_text(src)
        (t / "usb_line_e.v").write_text(edited)
        (t / "both.v").write_text(BOTH.format(wires=wires, inputs=inputs, a=", ".join(f".{o}(a_{o})" for o in OUTPUTS),
                                              b=", ".join(f".{o}(b_{o})" for o in OUTPUTS)))
        (t / "both.sby").write_text(SBY)
        try:
            p = subprocess.run(["sby", "-f", "both.sby"], cwd=t, capture_output=True, text=True, timeout=limit)
        except subprocess.TimeoutExpired:
            subprocess.run(["pkill", "-f", str(t)])
            return name, "no answer", f"not finished in {limit} s"
        done = re.search(r"DONE \((\w+), rc=\d+\)", p.stdout)
        if done and done.group(1) == "PASS":
            return name, "same at the ports", ""
        if done and done.group(1) == "FAIL":
            return name, "shows at a port", ""
        errors = [line.split("ERROR:", 1)[1].strip() for line in (p.stdout + p.stderr).splitlines() if "ERROR:" in line]
        if errors and "yosys" not in errors[0].lower():
            return name, "cannot be built", errors[0][:120]
        return name, "no answer", (errors[0] if errors else (p.stdout + p.stderr).strip()[-120:])[:120]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="edits of usb_line.v, by their ids in edits.json")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--limit", type=int, default=600, help="seconds for one edit")
    a = ap.parse_args()
    other = [i for i in a.ids if i not in EDITS or EDITS[i]["file"] != "usb_line.v"]
    if other:
        sys.exit(f"not an edit of usb_line.v: {', '.join(other)}")
    with Pool(a.jobs) as pool:
        wrong = 0
        for name, said, why in pool.imap(compare, [(n, old, new, a.limit) for n, (old, new, _) in CONTROLS.items()]):
            ok = said == CONTROLS[name][2]
            wrong += not ok
            print(f"{'WRONG ' if not ok else ''}control: {name}: {said}  {why}", flush=True)
        if wrong:
            print("a control came out wrong: nothing was tried")
            return 2
        count = {}
        jobs = [(i, (EDITS[i]["start"], EDITS[i]["end"], EDITS[i]["old"]), EDITS[i]["new"], a.limit) for i in a.ids]
        for name, said, why in pool.imap(compare, jobs):
            count[said] = count.get(said, 0) + 1
            e = EDITS[name]
            print(f"{name:6s} src/usb_line.v:{e['line']:<4d} {said:18s} {e['desc']}{'  | ' + why if why else ''}", flush=True)
    print(", ".join(f"{n} {said}" for said, n in sorted(count.items())) or "no edit given")
    return 0


if __name__ == "__main__":
    sys.exit(main())
