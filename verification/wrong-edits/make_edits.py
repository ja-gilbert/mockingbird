#!/usr/bin/env python3
"""Writes the list of wrong edits to src/, edits.json.

Written by Claude (docs/ai-use.md). The edits are made by fixed rules, not
picked by hand, so that nobody chooses which faults the tests are asked to
catch. Three sets:

  1. One token changed at a time, at every place in the five files of src/
     where the rule fits (ids E, P, H, F, L and four digits, 4,028 edits):
       REL    == and !=, < and <=, > and >= swapped; a <= compare also made ==
       LOGIC  && and ||, & and | swapped
       ARITH  + and -, << and >> swapped
       NEG    a ! or ~ removed
       TERN   the condition of a ? : negated
       COND   an if condition negated, always true, always false
       DEL    an assignment in an always block deleted
       STUCK  a wire or assign stuck at 0 and at all ones
       EDGE   posedge becomes negedge
       SWAP   a signal name replaced by a similar one (the SWAPS table)
       CONST  a sized constant: lowest bit and highest bit flipped, or plus and minus one
       INT    a plain number plus and minus one
  2. One operand of an && or || dropped, a forgotten guard (ids ET, PT, HT,
     FT, LT, 224 edits; op TERM).
  3. 75 edits aimed at one question each (ids X, op PIN or MEM): can the
     tests tell when one pin's output level, direction or input is dead, how
     many of CLKDIV's 16 bits do they need, and can they tell when one
     address bit of the program memories, one address bit of engine 0's
     fallback copy or one bit of the read-back word is dead?

sram_bb.v gets no edits: it only declares the memory macros, and the tests
leave it out.

An edit that gives the same file text as an earlier one is left out. Each
edit has an id, the file, line and byte offsets, the old and the new text,
and a one-line description.

    python verification/wrong-edits/make_edits.py           # writes edits.json again
    python verification/wrong-edits/make_edits.py --check   # says whether edits.json is what the rules give for src/
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "src"
KEYS = ("id", "file", "line", "op", "desc", "start", "end", "old", "new", "line_old", "line_new")

FILES = [("engine.v", "E"), ("project.v", "P"), ("host_port.v", "H"), ("fifo8.v", "F"), ("usb_line.v", "L")]

TOK = re.compile(r"""
 (?P<ws>\s+)
|(?P<lc>//[^\n]*)
|(?P<bc>/\*.*?\*/)
|(?P<dir>`\w+[^\n]*)
|(?P<num>\d+'[bdhBDH][0-9a-fA-F_xzXZ]+|\d+)
|(?P<id>[A-Za-z_]\w*)
|(?P<op><<|>>|<=|>=|==|!=|&&|\|\||\+:|-:|[-+*/%&|^~!<>=?:;,.(){}\[\]@\#])
""", re.X | re.S)

KEYWORDS = set("""module endmodule input output inout wire reg integer genvar generate endgenerate
always assign begin end if else case endcase default for posedge negedge localparam parameter""".split())

# identifier swaps tried at every use, one occurrence at a time (a -> b)
SWAPS = {
    "engine.v": [("x", "y"), ("y", "x"), ("isr", "osr"), ("osr", "isr"), ("x", "isr"), ("y", "osr"),
                 ("out_right", "in_right"), ("in_right", "out_right"), ("pidx", "gidx"), ("gidx", "pidx"),
                 ("jmppin", "pidx"), ("pidx", "jmppin"), ("tx_empty", "rx_full"), ("rx_full", "tx_empty"),
                 ("omask", "odata"), ("idata", "omask"), ("pin_we", "pin_wd"), ("pin_wd", "pin_we"),
                 ("msrc", "mrev"), ("mval", "msrc"), ("tick", "exec"), ("exec", "tick"), ("fire", "exec"),
                 ("stall", "stalled"), ("dly", "delay"), ("pc", "pc_next"), ("start_pc", "pc"),
                 ("isr_in", "osr_out"), ("osr_out", "osr_in"), ("osr_in", "isr_in"), ("tx_rdata", "isr"),
                 ("target", "imm"), ("blk", "tx_empty"), ("dir", "sval"), ("sval", "dir"),
                 ("in_sh", "in_pins"), ("taken", "jpin"),
                 ("crc", "poly"), ("poly", "crc"), ("crc_next", "crc_step"), ("crc_step", "crc_next"),
                 ("mask1", "mask2"), ("mask2", "mask1"), ("mask2", "mask4"), ("mask4", "mask2"),
                 ("mask4", "mask8"), ("mask8", "mask4"), ("mask8", "mask16"), ("mask16", "mask8"),
                 ("JMP", "JMPF"), ("JMPF", "JMP"), ("pc_next", "pc"), ("last", "start_pc"), ("start_pc", "last"),
                 ("target", "arg"),
                 # the line unit's instructions and CRCB (2027-01-01)
                 ("ln_waits", "ln_ended"), ("ln_ended", "ln_waits"), ("ln_take", "ln_clear"), ("ln_clear", "ln_take"),
                 ("ln_held", "ln_waits"), ("ln_send", "ln_take"), ("ln_byte", "tx_rdata"), ("RECV", "SEND"),
                 ("SEND", "RECV"), ("CRCB", "RECV"), ("crcb_right", "out_right"), ("crcb_data", "crc_data"),
                 ("crcb_idx", "crc_bit"), ("crc_bit", "crcb_idx"), ("crcb_more", "stall")],
    "project.v": [("in_s1", "in_s2"), ("in_s2", "in_s1"), ("ui_in", "uio_in"), ("uio_in", "ui_in"),
                  ("tx_empty", "rx_empty"), ("rx_empty", "tx_empty"), ("tx_full", "rx_full"),
                  ("rx_full", "tx_full"), ("tx_pop", "rx_push"), ("rx_push", "tx_pop"),
                  ("tx_rdata", "rx_rdata"), ("rx_rdata", "tx_rdata"), ("rx_wdata", "rx_rdata"),
                  ("rx_drop", "rx_push"), ("link_move", "link_pop"), ("link_pop", "link_move"),
                  ("rx_linked", "link_pop"), ("out_we", "oe_we"), ("oe_we", "out_we"),
                  ("out_wdata", "oe_wdata"), ("oe_wdata", "out_wdata"), ("out_r", "oe_r"),
                  ("accept_push", "accept_pop"), ("accept_pop", "accept_push"), ("eidx", "i"),
                  ("d", "link_src"), ("link_src", "e"), ("status_sel", "rx_head_sel"),
                  ("rx_head_sel", "status_sel"), ("cmd", "reg_addr"), ("reg_addr", "cmd"),
                  ("start", "ptr"), ("ptr", "start"), ("shift", "link"), ("jmppin", "start"),
                  ("run", "clr"), ("clr", "run"), ("rx_ovf", "run"), ("k", "b"), ("divcnt", "last"),
                  ("clkdiv", "divcnt"), ("miso", "cmd_valid"), ("sel", "cmd_valid"),
                  ("host_eng_ok", "cmd_valid"), ("stalled", "tick"), ("tick", "run"),
                  ("poly", "clkdiv"), ("clkdiv", "poly"), ("poly", "polyh"), ("polyh", "poly"),
                  ("load", "peek"), ("peek", "load"), ("load", "sel"), ("sram_addr", "fetch_addr"),
                  ("peek_engine", "eidx"), ("eidx", "peek_engine"), ("peek_pending", "cmd_valid"),
                  ("sram_dout", "instr"), ("readback", "data"), ("fallback", "peek_pending"),
                  ("program_last", "last"), ("last", "program_last"),
                  # the line unit (2027-01-01)
                  ("linediv", "linecfg"), ("linecfg", "linediv"), ("usb_dp", "usb_dm"), ("usb_dm", "usb_dp"),
                  ("usb_sending", "ln_held"), ("ln_waits", "ln_ended"), ("ln_ended", "ln_waits"),
                  ("ln_take", "ln_clear"), ("ln_clear", "ln_take"), ("ln_send", "ln_take"), ("ln_held", "ln_waits")],
    "host_port.v": [("rise", "fall"), ("fall", "rise"), ("sck", "sck_d"), ("sck_d", "sck"),
                    ("status", "rx_head"), ("rx_head", "status"), ("sh_in", "sh_out"), ("sh_out", "sh_in"),
                    ("mosi", "sck"), ("cs_n", "sck"), ("latch", "cmd_valid"), ("cmd_valid", "latch"),
                    ("accept_push", "accept_pop"), ("accept_pop", "accept_push"),
                    ("readback", "data"), ("data", "readback")],
    "fifo8.v": [("wp", "rp"), ("rp", "wp"), ("push", "pop"), ("pop", "push"), ("full", "empty"),
                ("empty", "full"), ("flush", "push"), ("wdata", "rdata")]
    + [(f"m{i}", f"m{(i + 1) % 16}") for i in range(16)],
    "usb_line.v": [("dp", "dm"), ("dm", "dp"), ("dp_out", "dm_out"), ("dm_out", "dp_out"), ("dp_prev", "dm_prev"),
                   ("dm_prev", "dp_prev"), ("dp", "dp_prev"), ("dm", "dm_prev"), ("level", "level_prev"),
                   ("level_prev", "level"), ("level", "seen"), ("seen", "level"), ("seen", "level_prev"),
                   ("ln_waits", "ln_ended"), ("ln_ended", "ln_waits"), ("ln_take", "ln_clear"),
                   ("ln_clear", "ln_take"), ("ln_send", "ln_take"), ("ln_held", "sending"), ("sending", "ln_held"),
                   ("inc", "modulus"), ("modulus", "inc"), ("phase", "phase_base"), ("phase_base", "phase"),
                   ("phase_base", "phase_sum"), ("phase_sum", "phase_base"), ("bit_end", "bit_mid"),
                   ("bit_mid", "bit_end"), ("half_mod", "mid_limit"), ("mid_limit", "half_mod"),
                   ("half_mod", "modulus"), ("tx_start", "bit_end"), ("fell", "bit_end"), ("rx_sample", "bit_mid"),
                   ("rx_bit", "se0"), ("se0", "rx_bit"), ("rx_bit", "tx_bit"), ("tx_bit", "rx_bit"),
                   ("rx_zeros", "rx_ones"), ("rx_ones", "rx_zeros"), ("rx_ones", "tx_ones"), ("tx_ones", "rx_ones"),
                   ("rx_count", "rx_ones"), ("rx_count", "tx_left"), ("tx_left", "rx_count"),
                   ("rx_shift", "tx_shift"), ("tx_shift", "rx_shift"), ("tx_hold", "tx_shift"),
                   ("tx_shift", "tx_hold"), ("ln_wdata", "tx_hold"), ("ln_byte", "rx_shift"),
                   ("TX_DATA", "TX_SE0_A"), ("TX_SE0_A", "TX_SE0_B"), ("TX_SE0_B", "TX_J"), ("TX_J", "TX_DATA"),
                   ("TX_SE0_B", "TX_SE0_A"), ("j_dp", "j_dm"), ("j_dm", "j_dp"), ("low_speed", "on")],
}


def tokenize(text):
    toks, pos = [], 0
    while pos < len(text):
        m = TOK.match(text, pos)
        if not m:
            raise SystemExit(f"cannot tokenize at {pos}: {text[pos:pos+30]!r}")
        kind = m.lastgroup
        if kind not in ("ws", "lc", "bc", "dir"):
            toks.append((kind, m.group(), m.start(), m.end()))
        pos = m.end()
    return toks


def gen(fname, text):
    """Set 1: every one-token edit the rules of the docstring allow in this file."""
    toks = tokenize(text)
    n = len(toks)
    muts = []

    def add(op, s, e, new, desc):
        muts.append(dict(file=fname, op=op, start=s, end=e, old=text[s:e], new=new, desc=desc))

    # line start offsets, for skipping the _unused lines and declarations
    def line_of(off):
        return text.count("\n", 0, off) + 1

    def line_text(off):
        a = text.rfind("\n", 0, off) + 1
        b = text.find("\n", off)
        return text[a:b if b >= 0 else len(text)]

    pd = 0          # paren depth
    pdepths = []
    for k, v, s, e in toks:
        if v == "(":
            pd += 1
        pdepths.append(pd)
        if v == ")":
            pd -= 1

    def match_fwd(i):  # index of the ) matching ( at i
        d = 0
        for j in range(i, n):
            if toks[j][1] == "(":
                d += 1
            elif toks[j][1] == ")":
                d -= 1
                if d == 0:
                    return j
        raise ValueError

    def match_back(i, open_, close):  # index of the opener matching the closer at i
        d = 0
        for j in range(i, -1, -1):
            if toks[j][1] == close:
                d += 1
            elif toks[j][1] == open_:
                d -= 1
                if d == 0:
                    return j
        raise ValueError

    def primary_start(i):
        """index of the first token of the primary that ends at token i (id, id[..][..], (..))"""
        j = i
        if toks[j][1] == ")":
            return match_back(j, "(", ")")
        while toks[j][1] == "]":
            j = match_back(j, "[", "]") - 1
        return j if toks[j][0] == "id" else None

    def is_binary(i):
        if i == 0:
            return False
        pk, pv = toks[i - 1][0], toks[i - 1][1]
        return pk in ("id", "num") or pv in (")", "]", "}")

    for i, (k, v, s, e) in enumerate(toks):
        lt = line_text(s)
        if "_unused" in lt:
            continue
        depth = pdepths[i]
        prev = toks[i - 1][1] if i else ""
        nxt = toks[i + 1][1] if i + 1 < n else ""

        if k == "op":
            # ---- relational
            if v == "==":
                add("REL", s, e, "!=", "== becomes !=")
            elif v == "!=":
                add("REL", s, e, "==", "!= becomes ==")
            elif v == "<=" and depth > 0:
                add("REL", s, e, "<", "<= (compare) becomes <")
                add("REL", s, e, "==", "<= (compare) becomes ==")
            elif v == "<":
                add("REL", s, e, "<=", "< becomes <=")
            elif v == ">=":
                add("REL", s, e, ">", ">= becomes >")
            elif v == ">":
                add("REL", s, e, ">=", "> becomes >=")
            # ---- logical and bitwise
            elif v == "&&":
                add("LOGIC", s, e, "||", "&& becomes ||")
            elif v == "||":
                add("LOGIC", s, e, "&&", "|| becomes &&")
            elif v == "&" and is_binary(i):
                add("LOGIC", s, e, "|", "& becomes |")
            elif v == "|" and is_binary(i):
                add("LOGIC", s, e, "&", "| becomes &")
            # ---- arithmetic and shifts
            elif v == "+" and is_binary(i):
                add("ARITH", s, e, "-", "+ becomes -")
            elif v == "-" and is_binary(i):
                add("ARITH", s, e, "+", "- becomes +")
            elif v == "<<":
                add("ARITH", s, e, ">>", "<< becomes >>")
            elif v == ">>":
                add("ARITH", s, e, "<<", ">> becomes <<")
            # ---- negation removed
            elif v == "!" and not is_binary(i):
                add("NEG", s, e, "", "! removed")
            elif v == "~" and not is_binary(i):
                add("NEG", s, e, "", "~ removed")
            # ---- ternary: condition negated
            elif v == "?":
                ps = primary_start(i - 1)
                if ps is not None:
                    inner = [t[1] for t in toks[ps:i]]
                    rels = sum(1 for t in inner if t in ("==", "!=", "<=", "<", ">", ">="))
                    logs = sum(1 for t in inner if t in ("&&", "||"))
                    if not (toks[ps][1] == "(" and rels == 1 and logs == 0):
                        a, b = toks[ps][2], toks[i - 1][3]
                        add("TERN", a, b, "!(" + text[a:b] + ")", "ternary condition negated (arms swapped)")
            # ---- procedural assignment deleted, continuous assignment stuck
            elif (v == "<=" and depth == 0) or (v == "=" and depth == 0):
                ls = primary_start(i - 1)
                if ls is not None:
                    before = toks[ls - 1][1] if ls else ""
                    # end of statement
                    j = i
                    while toks[j][1] != ";":
                        j += 1
                    semi = toks[j]
                    lhs = text[toks[ls][2]:toks[i - 1][3]]
                    if before == "assign" or (v == "=" and before in ("wire", "]") and
                                               re.match(r"\s*wire\b", lt)):
                        rs, re_ = toks[i + 1][2], toks[j - 1][3]
                        add("STUCK", rs, re_, "0", f"{lhs} stuck at 0")
                        add("STUCK", rs, re_, "~0", f"{lhs} stuck at all ones")
                    elif before in (")", "begin", "else", ";", ":", "end") and v in ("<=", "="):
                        add("DEL", toks[ls][2], semi[3], ";", f"assignment to {lhs} deleted")
        elif k == "id":
            if v == "if" and nxt == "(":
                j = match_fwd(i + 1)
                a, b = toks[i + 1][3], toks[j][2]
                cond = text[a:b]
                add("COND", a, b, "!(" + cond + ")", "if condition negated")
                add("COND", a, b, "1'b1", "if condition always true")
                add("COND", a, b, "1'b0", "if condition always false")
            elif v == "posedge":
                add("EDGE", s, e, "negedge", "posedge becomes negedge")
            elif v not in KEYWORDS and prev != ".":
                for a, b in SWAPS.get(fname, []):
                    if v == a:
                        add("SWAP", s, e, b, f"{a} replaced by {b}")
        elif k == "num":
            m = re.fullmatch(r"(\d+)'([bdhBDH])([0-9a-fA-F_]+)", v)
            if m:
                w, base, digs = int(m.group(1)), m.group(2).lower(), m.group(3)
                val = int(digs.replace("_", ""), {"b": 2, "d": 10, "h": 16}[base])
                cands = []
                if w == 1:
                    cands = [1 - val]
                elif base == "d":
                    cands = [val + 1, val - 1]
                else:
                    cands = [val ^ 1, val ^ (1 << (w - 1))]
                for c in cands:
                    if 0 <= c < (1 << w):
                        new = f"{w}'{base}" + {"b": format(c, "b"), "d": str(c), "h": format(c, "X")}[base]
                        add("CONST", s, e, new, f"constant {v} becomes {new}")
            else:
                val = int(v)
                for c in (val + 1, val - 1):
                    if c >= 0:
                        add("INT", s, e, str(c), f"number {v} becomes {c}")
    return muts


def apply(text, m):
    return text[:m["start"]] + m["new"] + text[m["end"]:]


def finish(m, text, ident):
    """Adds the id, the line number and the line before and after the edit."""
    new = apply(text, m)
    a = text.rfind("\n", 0, m["start"]) + 1
    a2 = new.rfind("\n", 0, m["start"]) + 1
    m["id"] = ident
    m["line"] = text.count("\n", 0, m["start"]) + 1
    m["line_old"] = text[a:text.find("\n", m["start"])].strip()
    # the edit may span lines (a deleted statement): the first line after it is shown
    m["line_new"] = new[a2:new.find("\n", m["start"] + len(m["new"]))].strip()
    return {k: m[k] for k in KEYS}


STOP = {"&&", "||", "?", ":", ",", ";", "=", "<="}


def gen_terms(fname, text):
    """Set 2: each operand of an && or || replaced by the value that makes it vanish."""
    toks = tokenize(text)
    n = len(toks)
    out = []
    for i, (k, v, s, e) in enumerate(toks):
        if v not in ("&&", "||"):
            continue
        a = text.rfind("\n", 0, s) + 1
        if "_unused" in text[a:text.find("\n", s)]:
            continue
        neutral = "1'b1" if v == "&&" else "1'b0"
        d, j = 0, i - 1             # left operand: back to a stop token or an unmatched opener
        while j >= 0:
            t = toks[j][1]
            if t in (")", "]", "}"):
                d += 1
            elif t in ("(", "[", "{"):
                if d == 0:
                    break
                d -= 1
            elif d == 0 and t in STOP:
                break
            j -= 1
        ls, le = toks[j + 1][2], toks[i - 1][3]
        d, j = 0, i + 1             # right operand: forward the same way
        while j < n:
            t = toks[j][1]
            if t in ("(", "[", "{"):
                d += 1
            elif t in (")", "]", "}"):
                if d == 0:
                    break
                d -= 1
            elif d == 0 and t in STOP:
                break
            j += 1
        rs, re_ = toks[i + 1][2], toks[j - 1][3]
        for x, y in ((ls, le), (rs, re_)):
            old = text[x:y]
            out.append(dict(file=fname, op="TERM", start=x, end=y, old=old, new=neutral,
                            desc=f"operand of {v} dropped: {' '.join(old.split())[:50]} becomes {neutral}"))
    return out


def gen_aimed(text):
    """Set 3, all in project.v: one pin dead at a time, CLKDIV cut down bit by bit, one bit of the memory's way dead."""
    def one(ident, old, new, desc, op="PIN"):
        assert text.count(old) == 1, old
        s = text.index(old)
        return finish(dict(file="project.v", op=op, start=s, end=s + len(old), old=old, new=new, desc=desc),
                      text, ident)

    out = []
    for b in [p for p in range(16) if p != 7]:      # output 7 is MISO, not an engine pin
        out.append(one(f"XO{b:02d}", "if (out_we[16*k + b])", f"if (out_we[16*k + b] && b != {b})",
                       f"output level of pin {b} can never be written"))
    for b in range(8, 16):
        out.append(one(f"XE{b:02d}", "if (oe_we[16*k + b])", f"if (oe_we[16*k + b] && b != {b})",
                       f"direction of pin {b} can never be written"))
    for b in [0, 1, 2, 3, 4, 8, 9, 10, 11, 12, 13, 14, 15, 5, 6, 7]:
        host = " (a host port pin)" if b in (5, 6, 7) else ""
        out.append(one(f"XI{b:02d}", ".in_pins(in_s2),", f".in_pins(in_s2 & ~(16'd1 << {b})),",
                       f"the engines read input {b}{host} as 0"))
    decl = "reg [15:0] clkdiv [0:NENGINES-1];"
    assert text.count(decl) == 1
    s = text.index(decl) + len("reg [")
    for bits in range(14, 7, -1):
        out.append(finish(dict(file="project.v", op="PIN", start=s, end=s + 2, old="15", new=str(bits - 1),
                               desc=f"CLKDIV keeps {bits} bits"), text, f"XD{bits - 1:02d}"))
    for b in range(8):
        out.append(one(f"XA{b:02d}", ".A_ADDR(sram_addr),", f".A_ADDR(sram_addr & ~(8'd1 << {b})),",
                       f"address bit {b} of the program memories is always 0", "MEM"))
    for b in range(5):
        out.append(one(f"XF{b:02d}", "ff_mem[pc[4:0]]", f"ff_mem[pc[4:0] & ~(5'd1 << {b})]",
                       f"the fallback copy is read with address bit {b} always 0", "MEM"))
    for b in range(16):
        out.append(one(f"XR{b:02d}", ".readback(readback)", f".readback(readback & ~(16'd1 << {b}))",
                       f"bit {b} of the read-back word is always 0", "MEM"))
    return out


def all_edits():
    first, second = [], []
    for fname, pre in FILES:
        text = (SRC / fname).read_text()
        muts = gen(fname, text)
        muts.sort(key=lambda m: (m["start"], m["end"], m["op"], m["new"]))
        seen = {text}
        k = 0
        for m in muts:
            new = apply(text, m)
            if new in seen:
                continue
            seen.add(new)
            k += 1
            first.append(finish(m, text, f"{pre}{k:04d}"))
        k = 0
        for m in sorted(gen_terms(fname, text), key=lambda m: (m["start"], m["end"])):
            new = apply(text, m)
            if new in seen:
                continue
            seen.add(new)
            k += 1
            second.append(finish(m, text, f"{pre}T{k:02d}"))
    return first + second + gen_aimed((SRC / "project.v").read_text())


def main():
    edits = all_edits()
    path = HERE / "edits.json"
    if "--check" in sys.argv:
        same = json.loads(path.read_text()) == edits
        print(f"{len(edits)} edits; edits.json is {'the same' if same else 'NOT the same'} as the rules give for src/")
        sys.exit(0 if same else 1)
    path.write_text("[\n" + ",\n".join(json.dumps(e) for e in edits) + "\n]\n")
    print(len(edits), "edits written to", path)


if __name__ == "__main__":
    main()
