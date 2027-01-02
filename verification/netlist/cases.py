#!/usr/bin/env python3
"""Small chips for which the answer of prove.py is known. Written by Claude (docs/ai-use.md).

    python verification/netlist/cases.py          a few seconds; exit code 0 means that every answer was right

faults.py asks whether a wrong netlist of the real chip is noticed. This asks
the other half too: a right netlist has to be proven, also in the cases in
which synthesis keeps a register in another code. Yosys makes the netlists from
the chips below. Most cases came from a review that found right netlists
refused.
"""
import copy
import sys
import tempfile
from pathlib import Path

import prove

CHIP = """module {top} (input clk, rst_n, input [3:0] a, output [5:0] y);
{body}
endmodule
"""
# Two bits that count, as the end of a packet does in src/usb_line.v of the USB line unit
ONE = CHIP.format(top=prove.TOP, body="""  reg [1:0] s; reg q;
  always @(posedge clk) if (!rst_n) begin s <= 0; q <= 0; end else begin
    q <= a[3] ^ q;
    case (s) 0: if (a[0] & q) s <= 1; 1: if (a[1]) s <= 2; 2: if (a[1]) s <= 3; 3: if (a[2]) s <= 0; endcase
  end
  assign y = {q, s == 3 & a[0], s == 2, s == 1 | a[2], s == 0, s == 3 | q};""")
# Two state machines that wait for each other, so that few paths lead to some of the states
TWO = CHIP.format(top=prove.TOP, body="""  reg [1:0] s; reg [2:0] t; reg e;
  always @(posedge clk) if (!rst_n) begin s <= 2; t <= 5; e <= 0; end else begin
    e <= a[3];
    case (s) 0: if (a[0]) s <= 1; 1: s <= a[1] ? 2 : 3; 2: if (t == 3 & e) s <= 0; 3: if (a[2]) s <= 2; endcase
    case (t) 0: t <= 1; 1: if (a[0] & s == 1) t <= 2; 2: t <= a[1] ? 3 : 4; 3: t <= 5; 4: if (e) t <= 6; 5: t <= 7;
             6: if (s == 0) t <= 0; else t <= 5; 7: if (a[2]) t <= 3; else if (a[3]) t <= 0; endcase
  end
  assign y = {3'b0, {3{s == 3 & t == 2}} | {s == 2 & t == 6, s == 1, s == 0 & a[0]}};""")
# The same, and two of its states are bits of a wire w and of the pins y, next to three registers
WIRES = CHIP.format(top=prove.TOP, body="""  reg [1:0] s; reg q, r; reg e; wire [4:0] w = {e, s == 3, q, s == 1, r};
  always @(posedge clk) if (!rst_n) begin s <= 0; q <= 0; r <= 0; e <= 0; end else begin
    q <= a[3] ^ q; r <= q & a[2] | r & a[1]; e <= a[1] ^ r;
    case (s) 0: if (a[0] & q) s <= 1; 1: if (a[1]) s <= 2; 2: if (a[1]) s <= 3; 3: if (a[2]) s <= 0; endcase
  end
  assign y = {q, s == 3, r, s == 1, e, ^(w & {a, a[0]})};""")
# No state machine. The pins y have bits that come from a register through gates, which say no more than the register
PINS = CHIP.format(top=prove.TOP, body="""  reg p, q;
  always @(posedge clk) if (!rst_n) begin p <= 0; q <= 0; end else begin p <= a[0]; q <= p ^ a[1]; end
  assign y = {4'b0, p & (p | a[1]), q};""")
PINS_NETLIST = CHIP.format(top=prove.TOP, body="""  reg p, q;
  always @(posedge clk) p <= a[0] & rst_n;
  always @(posedge clk) q <= (p ^ a[1]) & rst_n;
  assign y = {4'b0, p, q};""")
SYNTHESIS = "read_verilog {}\nsynth -flatten -top {}\nwrite_verilog -noattr {}\n"


def graph(name, text, folder, synthesis=False):
    """The logic of a chip. synthesis: first make a netlist of it."""
    file = folder / f"{name}.v"
    file.write_text(text)
    if synthesis:
        made, script = folder / f"{name}-netlist.v", folder / f"{name}-synthesis.ys"
        script.write_text(SYNTHESIS.format(file, prove.TOP, made))
        prove.subprocess.run(["yosys", "-q", str(script)], check=True)
        file = made
    return prove.graph(name, prove.RTL, [file], folder)


def flop(net, name):
    return next(k for k, names in enumerate(net.names) if name in names)


def copied(net, name, wrong=False):
    """The netlist with a copy of one flip-flop, which has no name. Every second gate that read the flip-flop reads the
    copy. wrong: the copy takes the value of its neighbour."""
    net, k, new = copy.copy(net), flop(net, name), net.unused
    old, turn = net.regs[k], iter(range(len(net.gates) * 2))
    other = lambda lit: new | lit & 1 if lit & ~1 == old and next(turn) % 2 else lit     # noqa: E731
    net.gates = [(out, other(a), other(b)) for out, a, b in net.gates]
    net.regs, net.names, net.unused = [*net.regs, new], [*net.names, ["a_copy.Q"]], new + 2
    net.next = [*net.next, net.next[k - 1 if wrong else k]]
    return net


def without(net, *names):
    """The netlist with these names of its flip-flops lost."""
    net = copy.copy(net)
    net.names = [[n for n in every if n not in names] or ["lost.Q"] for every in net.names]
    return net


def no_reset(text):
    return text.replace("if (!rst_n) begin s <= 0; q <= 0; end else", "")


def cases(folder):
    """-> (what, src/, netlist, is it right, [the registers in another code])"""
    one, one_net = graph("one", ONE, folder), graph("one-net", ONE, folder, synthesis=True)
    two, two_net = graph("two", TWO, folder), graph("two-net", TWO, folder, synthesis=True)
    pins, pins_net = graph("pins", PINS, folder), graph("pins-net", PINS_NETLIST, folder)
    yield "a state machine", one, one_net, True, ["s"]
    yield "the same with a step of its netlist wrong", one, graph("one-bad", ONE.replace("s <= 3", "s <= 0"), folder, True), False, []
    for i in range(4):
        yield f"a copy of flip-flop {i} of the state machine", one, copied(one_net, f"s[{i}]"), True, ["s"]
        yield f"a copy of flip-flop {i} that takes another value", one, copied(one_net, f"s[{i}]", wrong=True), False, []
    yield "a register that it waits for has no name", one, without(one_net, "q", "y[5]"), True, ["s"]
    yield "two of its states are bits of wires and pins beside registers", graph("wires", WIRES, folder), \
        graph("wires-net", WIRES, folder, True), True, ["s"]
    yield "no reset on either side", graph("free", no_reset(ONE), folder), graph("free-net", no_reset(ONE), folder, True), False, []
    yield "two state machines that wait for each other", two, two_net, True, ["s", "t"]
    yield "the same with a step of the netlist wrong", two, graph("two-bad", TWO.replace("3: t <= 5", "3: t <= 7"), folder, True), False, []
    yield "pins that are a register, by gates in src/", pins, pins_net, True, []
    yield "the same when the register has only the pin's name", pins, without(pins_net, "p"), True, []


def main():
    right = 0
    with tempfile.TemporaryDirectory(prefix="netlist-cases-") as tmp:
        for count, (what, rtl, net, proven, in_code) in enumerate(cases(Path(tmp)), 1):
            try:
                prove.prove(rtl, net, Path(tmp), say=lambda line: None)
                said, found = None, [c.name for c in prove.match(rtl, net)[0]]
            except prove.NotProven as why:
                said, found = " ".join(str(why).split()), []
            ok = (said is None) == proven and found == in_code
            right += ok
            print(f"{'ok   ' if ok else 'WRONG'} {'proven    ' if said is None else 'NOT proven'} {what}"
                  + (f", in another code: {', '.join(found)}" if found else "") + (f"  | {said[:100]}" if said else ""), flush=True)
    print(f"{right} of {count} answers are right")
    return 0 if right == count else 1


if __name__ == "__main__":
    sys.exit(main())
