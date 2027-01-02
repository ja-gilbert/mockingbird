"""The RTL of src/ as formulas. Written by Claude (docs/ai-use.md).

Yosys reads the Verilog, and for one clock edge writes each output and the
next value of each register as a formula of the inputs and the registers (a
BTOR2 file). load() turns that file into formulas of the solver z3.

Six designs are made: the engine alone, the FIFO alone, the line unit alone,
the two memory macros alone, and the chip with its four engines, eight FIFOs,
five macros and the line unit taken out. In the last one an output of a FIFO,
an engine, a macro or the unit is a free input, and each of their inputs is an
output that prove.py can look at, such as "g[2].core.tick", "g[2].sram.A_ADDR",
"fmem.A_ADDR" or "line_unit.dp".

A macro is IHP's own behavioural model, the files in test/sram_model,
unchanged: the one of 256 words for a program memory, the one of 4096 words
for the frame memory. It is read with the self-test pins at 0 and A_DLY at
1, which is how the chip ties them (prove.py, part `wiring`).

A BTOR2 file does not say which clock edge a register takes. Yosys writes that
into a second file, and build() stops unless every register takes the rising
edge of the input clk.
"""
import re
import subprocess
from pathlib import Path

import z3

TOP = "tt_um_ja_gilbert_mockingbird"
MACRO = "RM_IHPSG13_1P_256x16_c2_bm_bist"
FRAME = "RM_IHPSG13_1P_4096x16_c3_bm_bist"      # the frame memory: 4096 words, two bytes to a word
IHP = Path(__file__).resolve().parents[2] / "test" / "sram_model"
MODULE = """read_verilog {src}/{name}.v
hierarchy -check -top {name}
proc
opt_clean
expose {name}
write_btor -i {work}/{name}.info {work}/{name}.btor
"""
# the macro between plain pins: the self-test off, as the chip has it
MACRO_PINS = """module {name} (input wire clk, men, wen, ren, input wire [{bits}-1:0] addr, input wire [15:0] din, bm,
              output wire [15:0] dout);
    {macro} m (.A_CLK(clk), .A_MEN(men), .A_WEN(wen), .A_REN(ren), .A_ADDR(addr), .A_DIN(din), .A_DLY(1'b1),
        .A_DOUT(dout), .A_BM(bm), .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR({bits}'d0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0));
endmodule
"""
MACRO_ALONE = """read_verilog -DFUNCTIONAL -mem2reg {ihp}/RM_IHPSG13_1P_core_behavioral_bm_bist.v {ihp}/{macro}.v
read_verilog {work}/{name}_pins.v
hierarchy -check -top {name}
proc
flatten
opt_expr
opt_clean
expose {name}
write_btor -i {work}/{name}.info {work}/{name}.btor
"""
CHIP = f"""read_verilog {{src}}/engine.v {{src}}/fifo8.v {{src}}/host_port.v {{src}}/sram_bb.v {{src}}/usb_line.v
read_verilog -mem2reg {{src}}/project.v
hierarchy -check -top {TOP}
proc
setattr -mod -set keep_hierarchy 1 engine fifo8 usb_line {MACRO} {FRAME}
flatten
opt_clean
expose -evert {TOP}
opt_clean
select -module {TOP}
write_btor -i {{work}}/chip.info {{work}}/chip.btor
"""


class Design:
    """inp: the inputs. reg: the registers. out: every named signal as a formula of inputs and registers.
    nxt: for each register, its value after the clock edge, as a formula of the same."""

    def __init__(self):
        self.inp, self.reg, self.out, self.nxt = {}, {}, {}, {}


def build(src, work, frame=True):
    """-> (engine, fifo8, chip, macro, frame macro, line unit). frame=False leaves the frame macro out (None): Yosys
    takes most of a minute over its 4,096 words, and only the part `macro` of prove.py looks at it."""
    src, work = Path(src).resolve(), Path(work).resolve()
    designs = []
    macros = {"macro": dict(macro=MACRO, bits=8), "frame": dict(macro=FRAME, bits=12)}
    for name, how in macros.items():
        (work / f"{name}_pins.v").write_text(MACRO_PINS.format(name=name, **how))
    for name, script in (("engine", MODULE), ("fifo8", MODULE), ("chip", CHIP), ("macro", MACRO_ALONE), ("frame", MACRO_ALONE),
                         ("usb_line", MODULE)):
        if name == "frame" and not frame:
            designs.append(None)
            continue
        ys = work / f"{name}.ys"
        ys.write_text(script.format(src=src, work=work, name=name, ihp=IHP, **macros.get(name, {})))
        p = subprocess.run(["yosys", "-q", str(ys)], capture_output=True, text=True)
        if p.returncode:
            raise SystemExit(f"yosys, {name}: {p.stdout[-1500:]}{p.stderr[-1500:]}")
        clk = re.search(r"^(\d+) input \d+ clk\b", (work / f"{name}.btor").read_text(), re.M)
        edges = re.findall(r"^(?:pos|neg)edge .*|^event .*", (work / f"{name}.info").read_text(), re.M)
        if not clk or edges != [f"posedge {clk[1]}"]:
            raise SystemExit(f"{name}: not every register takes the rising edge of clk: {edges}")
        designs.append(load(work / f"{name}.btor"))
    return designs


def _bit(c):
    return z3.If(c, z3.BitVecVal(1, 1), z3.BitVecVal(0, 1))


def _parity(x):
    v = z3.Extract(0, 0, x)
    for k in range(1, x.size()):
        v = v ^ z3.Extract(k, k, x)
    return v


ONE = {"not": lambda x: ~x, "neg": lambda x: -x, "redor": lambda x: _bit(x != 0), "redand": lambda x: _bit(x == -1),
       "redxor": _parity}
TWO = {"and": lambda x, y: x & y, "or": lambda x, y: x | y, "xor": lambda x, y: x ^ y,
       "nand": lambda x, y: ~(x & y), "nor": lambda x, y: ~(x | y), "xnor": lambda x, y: ~(x ^ y),
       "add": lambda x, y: x + y, "sub": lambda x, y: x - y, "mul": lambda x, y: x * y,
       "sll": lambda x, y: x << y, "srl": z3.LShR, "sra": lambda x, y: x >> y, "concat": z3.Concat,
       "eq": lambda x, y: _bit(x == y), "neq": lambda x, y: _bit(x != y),
       "ult": lambda x, y: _bit(z3.ULT(x, y)), "ulte": lambda x, y: _bit(z3.ULE(x, y)),
       "ugt": lambda x, y: _bit(z3.UGT(x, y)), "ugte": lambda x, y: _bit(z3.UGE(x, y)),
       "slt": lambda x, y: _bit(x < y), "slte": lambda x, y: _bit(x <= y),
       "sgt": lambda x, y: _bit(x > y), "sgte": lambda x, y: _bit(x >= y)}


def load(path):
    """One line of a BTOR2 file is `number operation sort arguments`; a minus in front of a number inverts it.
    An operation this function does not know is an error."""
    lines = [line.split(";")[0].split() for line in Path(path).read_text().splitlines()]
    lines = [t for t in lines if t and t[0].isdigit()]
    state = {int(t[0]) for t in lines if t[1] == "state"}
    # a register is called what the Verilog calls the signal that is directly its output
    name = {}
    for t in lines:
        if t[1] == "output" and t[2].isdigit() and int(t[2]) in state and "$" not in t[3]:
            name.setdefault(int(t[2]), []).append(t[3])
    d, node, sort = Design(), {}, {}

    def arg(token):
        i = int(token)
        return node[i] if i > 0 else ~node[-i]

    for t in lines:
        i, op, a = int(t[0]), t[1], t[2:]
        if op == "sort":
            if a[0] != "bitvec":
                raise ValueError(f"{path}: {' '.join(t)}")
            sort[i] = int(a[1])
        elif op == "input":
            n = a[1] if len(a) > 1 else f"input{i}"
            node[i] = d.inp[n] = z3.BitVec(n, sort[int(a[0])])
        elif op == "state":
            names = name.get(i, [f"state{i}"])
            node[i] = z3.BitVec(names[0], sort[int(a[0])])
            for n in names:
                d.reg[n] = node[i]
        elif op == "output":
            if "$" not in a[1]:
                d.out[a[1]] = arg(a[0])
        elif op == "next":
            for n in name.get(int(a[1]), [f"state{a[1]}"]):
                d.nxt[n] = arg(a[2])
        else:
            w, a = sort[int(a[0])], a[1:]
            if op in ("const", "constd"):
                v = z3.BitVecVal(int(a[0], 2 if op == "const" else 10), w)
            elif op in ("zero", "one", "ones"):
                v = z3.BitVecVal({"zero": 0, "one": 1, "ones": -1}[op], w)
            elif op == "slice":
                v = z3.Extract(int(a[1]), int(a[2]), arg(a[0]))
            elif op in ("uext", "sext"):
                v = (z3.ZeroExt if op == "uext" else z3.SignExt)(int(a[1]), arg(a[0])) if int(a[1]) else arg(a[0])
            elif op == "ite":
                v = z3.If(arg(a[0]) == 1, arg(a[1]), arg(a[2]))
            elif op in ONE:
                v = ONE[op](arg(a[0]))
            elif op in TWO:
                v = TWO[op](arg(a[0]), arg(a[1]))
            else:
                raise ValueError(f"{path}: {' '.join(t)}")
            if v.size() != w:
                raise ValueError(f"{path}: {' '.join(t)}: {v.size()} bits")
            node[i] = v
    unnamed = [n for n in d.reg if re.fullmatch(r"state\d+", n)]
    if unnamed or set(d.reg) != set(d.nxt):
        raise ValueError(f"{path}: a register without a name or without a next value: {unnamed}")
    return d
