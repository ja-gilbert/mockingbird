"""Two-pass assembler for ISA v0, with the version 1 changes in docs/isa-v1.md.
Syntax: docs/isa-v0.md, "Assembler syntax".

    python -m mockingbird.asm programs/uart_tx.s        # listing
    python -m mockingbird.asm --hex programs/uart_tx.s  # one word per line
"""
import re
import sys
from dataclasses import dataclass, field

from . import isa


class AsmError(Exception):
    pass


@dataclass
class Program:
    words: list
    cfg: dict = field(default_factory=dict)     # register name -> value, from .cfg
    cfg2: dict = field(default_factory=dict)    # the same for the second bank (POLYH, LINEDIV, LINECFG)
    pins: dict = field(default_factory=dict)    # pin name -> index, from .pin
    labels: dict = field(default_factory=dict)
    listing: list = field(default_factory=list)  # (addr, word, source line)


_LABEL = re.compile(r"^(\w+):\s*(.*)$")
_INSTR = re.compile(r"^(\w+)\s*(.*?)\s*(?:\[([^\[\]]*)\])?$")
_NUM = re.compile(r"[0-9]+|0[xX][0-9a-fA-F]+")
# Bits of each config register: docs/isa-v0.md "Config registers", with CTRL,
# START, PTR, LINK and POLY as docs/isa-v1.md widened or added them. LAST is
# no register of its own: it is bits 15:8 of START, and .cfg START gives the
# other eight. POLYH is in the second bank, and so are LINEDIV and LINECFG of
# docs/isa-v1.md, "Line unit", which only engine 0 has.
_CFG_BITS = {"CLKDIV": 16, "CTRL": 3, "START": 8, "SHIFT": 2, "JMPPIN": 4, "PTR": 8, "LINK": 3, "POLY": 16,
             "LAST": 8, "POLYH": 16, "LINEDIV": 16, "LINECFG": 2}


def _num(s):
    """The one rule for every number: decimal digits, or 0x and hex digits."""
    if not _NUM.fullmatch(s):
        raise AsmError(f"bad number {s!r}: a number is decimal digits, or 0x and hex digits")
    return int(s, 16 if s[:2] in ("0x", "0X") else 10)


def _need(ok, msg):
    if not ok:
        raise AsmError(msg)


def assemble(text, depth=isa.DEPTH):
    pins, cfg, cfg2, labels, items, last = {}, {}, {}, {}, [], None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split(";", 1)[0].strip()
        if not line:
            continue
        try:
            m = _LABEL.match(line)
            if m:
                _need(m.group(1) not in labels, f"duplicate label {m.group(1)}")
                labels[m.group(1)] = len(items)
                line = m.group(2).strip()
                if not line:
                    continue
            if line.startswith("."):
                d, *rest = line.split()
                if d == ".pin" and len(rest) == 2:
                    _need(rest[0] not in pins, f"{rest[0]} is already pin {pins.get(rest[0])}")
                    pins[rest[0]] = _num(rest[1])
                elif d == ".cfg" and len(rest) == 2 and rest[0].upper() in _CFG_BITS:
                    reg, value = rest[0].upper(), _num(rest[1])
                    top = (1 << _CFG_BITS[reg]) - 1
                    _need(value <= top, f"{reg} {value} is not in 0..{top}")
                    if reg == "LAST":
                        _need(value > 0, "LAST 0 is not a last word: in the register 0 stands for 63")
                        last = value
                    elif reg in isa.CFG2:
                        cfg2[reg] = value
                    else:
                        cfg[reg] = value
                elif d == ".word" and len(rest) == 1:      # raw word, for testing encodings
                    items.append((lineno, raw.strip(), ".word", [rest[0]], 0))
                else:
                    raise AsmError(f"bad directive {line!r}")
                continue
            m = _INSTR.match(line)
            _need(m is not None, f"cannot parse {line!r}")
            _need("[" not in m.group(2) and "]" not in m.group(2),
                  f"brackets hold the delay, one number at the end of the line like [3], in {line!r}")
            ops = [o.strip() for o in m.group(2).split(",")] if m.group(2) else []
            delay = 0 if m.group(3) is None else _num(m.group(3).strip())
            _need(delay <= 15, f"delay {delay} is not in 0..15")
            items.append((lineno, raw.strip(), m.group(1).upper(), ops, delay))
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}") from None
    _need(len(items) <= depth, f"program has {len(items)} words, memory holds {depth}")
    _need(len(items) <= isa.LAST_DEFAULT + 1 or last is not None,
          f"program has {len(items)} words and no .cfg LAST: without it the word after {isa.LAST_DEFAULT} is word 0")
    if last is not None:
        cfg["START"] = isa.start_value(cfg.get("START", 0), last)

    words, listing = [], []
    for addr, (lineno, src, mnem, ops, delay) in enumerate(items):
        try:
            if mnem == ".word":
                w = _num(ops[0])
                _need(0 <= w < 1 << 16, f"word {w:#x} does not fit 16 bits")
            else:
                op, arg = _encode(mnem, ops, addr, labels, pins)
                if op == isa.JMPF:      # arg is (condition, target) here
                    _need(src.split(";", 1)[0].rstrip()[-1:] != "]", "JMPF has no delay: its condition is where the delay is")
                    w = isa.encode_jmpf(*arg)
                else:
                    w = isa.encode(op, delay, arg)
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}") from None
        words.append(w)
        listing.append((addr, w, src))
    return Program(words, cfg, cfg2, pins, labels, listing)


def _pin(tok, pins, allow_dir=True):
    """'PIN name' or 'DIR name' -> (is_dir, index)."""
    parts = tok.split()
    _need(len(parts) == 2 and parts[0].upper() in ("PIN", "DIR"),
          f"expected 'PIN name' or 'DIR name', got {tok!r}")
    is_dir = parts[0].upper() == "DIR"
    idx = pins[parts[1]] if parts[1] in pins else _num(parts[1])
    _need(0 <= idx < isa.NPINS, f"pin index {idx} out of range")
    _need(allow_dir or not is_dir, "DIR is not valid here")
    _need(not is_dir or idx >= 8, f"pin {idx} has no direction (only 8..15 do)")
    return is_dir, idx


def _count(s):
    n = _num(s)
    _need(1 <= n <= 8, f"bit count {n} not in 1..8")
    return isa.cnt_field(n)


def _encode(mnem, ops, addr, labels, pins):
    n = len(ops)
    if mnem == "NOP":
        _need(n == 0, "NOP takes no operands")
        mnem, ops, n = "MOV", ["Y", "Y"], 2
    if mnem in ("JMP", "JMPF"):
        _need(n in (1, 2), f"{mnem} takes [cond,] target")
        cond = ops[0].upper().replace(" ", "") if n == 2 else ""
        _need(cond in isa.COND and (n == 1 or cond), f"bad condition {ops[0]!r}")
        tgt = ops[-1]
        target = labels[tgt] if tgt in labels else _num(tgt)
        if mnem == "JMPF":
            _need(target < isa.DEPTH, f"target {tgt!r} is not a word of the memory, 0..{isa.DEPTH - 1}")
            return isa.JMPF, (isa.COND[cond], target)
        _need(target >> 5 == addr >> 5, f"target {tgt!r} is outside this 32-word page: JMPF reaches any word")
        return isa.JMP, (isa.COND[cond] << 5) | (target & 31)
    if mnem == "WAIT":
        _need(n in (2, 3), "WAIT takes PIN name, polarity and, to end it at X = 0, LIMIT")
        _, idx = _pin(ops[0], pins, allow_dir=False)
        pol = _num(ops[1])
        _need(pol in (0, 1), "polarity must be 0 or 1")
        _need(n == 2 or ops[2].upper() == "LIMIT", f"the third word of WAIT is LIMIT, not {ops[-1]!r}")
        return isa.WAIT, (pol << 7) | (isa.WAIT_LIMIT if n == 3 else 0) | idx
    if mnem == "IN":
        _need(n == 2, "IN takes PIN name|NULL, count")
        if ops[0].upper() == "NULL":
            return isa.IN, 0x80 | _count(ops[1])
        _, idx = _pin(ops[0], pins, allow_dir=False)
        return isa.IN, (idx << 3) | _count(ops[1])
    if mnem == "OUT":
        _need(n == 2, "OUT takes PIN|DIR name, count")
        is_dir, idx = _pin(ops[0], pins)
        return isa.OUT, (is_dir << 7) | (idx << 3) | _count(ops[1])
    if mnem in ("PUSH", "PULL"):
        _need(n == 0 or (n == 1 and ops[0].upper() == "NOBLOCK"), f"{mnem} takes nothing or NOBLOCK")
        return (isa.PUSH if mnem == "PUSH" else isa.PULL), (0 if n else 1) << 7
    if mnem == "MOV":
        _need(n == 2, "MOV takes dst, [~|::]src")
        dst, src = ops[0].upper(), ops[1].upper().replace(" ", "")
        mop = next((p for p in ("::", "~") if src.startswith(p)), "")
        src = src[len(mop):]
        _need(not src.startswith(("::", "~")), "a MOV has one operation, ~ or ::, not both")
        _need(dst in isa.REG and src in isa.REG, f"bad MOV register in {ops}")
        _need("PC" not in (dst, src), "MOV PC is reserved")
        _need(dst not in ("CRCL", "CRCH"), "CRCL and CRCH are sources only: the CRC instruction writes the register")
        return isa.MOV, (isa.REG[dst] << 5) | (isa.MOVOP[mop] << 3) | isa.REG[src]
    if mnem == "SET":
        _need(n == 2 and ops[0].upper() in ("X", "Y"), "SET takes X|Y, imm")
        imm = _num(ops[1])
        _need(0 <= imm <= 127, f"immediate {imm} not in 0..127")
        return isa.SET, ((ops[0].upper() == "Y") << 7) | imm
    if mnem == "SETP":
        _need(n == 2, "SETP takes PIN|DIR name, 0|1")
        is_dir, idx = _pin(ops[0], pins)
        v = _num(ops[1])
        _need(v in (0, 1), "value must be 0 or 1")
        return isa.SETP, (is_dir << 7) | (v << 6) | idx
    if mnem == "CRC":
        _need(n == 1, "CRC takes ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT")
        what = ops[0].upper()
        if what in ("ZEROS", "ONES", "SWAP"):
            return isa.CRC, isa.CRC_LOAD | {"ZEROS": 0, "ONES": isa.CRC_ONES, "SWAP": isa.CRC_SWAP}[what]
        _need(what in isa.CRCSRC, f"bad CRC operand {ops[0]!r}: ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT")
        return isa.CRC, isa.CRCSRC[what]
    if mnem == "RECV":
        _need(n == 1, "RECV takes the label it jumps to when a packet has ended")
        target = labels[ops[0]] if ops[0] in labels else _num(ops[0])
        _need(target < isa.DEPTH, f"target {ops[0]!r} is not a word of the memory, 0..{isa.DEPTH - 1}")
        return isa.RECV, target
    if mnem == "SEND":
        _need(n == 0, "SEND takes no operands: it sends OSR")
        return isa.SEND, 0
    if mnem == "CRCB":
        _need(n == 1 and ops[0].upper() in isa.CRCBSRC, "CRCB takes OSR|ISR")
        return isa.CRCB, isa.CRCBSRC[ops[0].upper()]
    raise AsmError(f"unknown mnemonic {mnem}")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    hexonly = "--hex" in argv
    for path in [a for a in argv if not a.startswith("--")]:
        with open(path) as f:
            prog = assemble(f.read())
        for addr, w, src in prog.listing:
            print(f"{w:04x}" if hexonly else f"{addr:2d}: {w:04x}  {src}")
        if not hexonly and prog.cfg:
            print("cfg:", prog.cfg)
        if not hexonly and prog.cfg2:
            print("cfg2:", prog.cfg2)


if __name__ == "__main__":
    main()
