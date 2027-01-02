"""Texts for the assembler of the page, and what mockingbird/asm.py makes of
each: one JSON list on standard output. Written by Claude; see docs/ai-use.md.

    python playground/test/asm.py SEED COUNT

First every program in programs/, then COUNT texts made from them by one to
three small edits, most of which break something.
"""
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from mockingbird.asm import AsmError, assemble  # noqa: E402

PARTS = re.compile(r"\w+|[^\w\n]")
SPARE = """JMP JMPF WAIT IN OUT PUSH PULL MOV SET SETP CRC NOP NOBLOCK LIMIT PIN DIR X Y ISR OSR NULL PC CRCL CRCH ZEROS ONES
SWAP SHIFT X-- Y-- !X !Y X!=Y !PIN ~ :: , ; : [ ] [0] [15] [16] [ 7 ] [x] .pin .cfg .word .foo LAST START CLKDIV CTRL PTR
LINK POLY POLYH JMPPIN nowhere loop: 0 1 2 7 8 9 15 16 31 32 63 64 127 128 255 256 300 65535 65536 4294967296 0x 0x1F 0XfF 0x10000
-1 1.5 1e3 x jmp Mov pin ' " \\ constructor __proto__ toString""".split() + [
    " ", "  ", "\t", "\r", "\n", "\f", "\x1c", "\x1f", "\x7f", "\x85", "\xa0", "\u2003", "\u2028", "\ufeff", "\u200b", "é", "é:", "ß",
    "ı", "²", "½", "٣", "名:", "😀", "__proto__:", ".pin __proto__ 3", "PIN __proto__", "constructor:", "9007199254740993",
    "0x123456789ABCDEF01"]


def edit(text, dice):
    lines = text.split("\n")
    at = [k for k, line in enumerate(lines) if line.split(";")[0].strip()]
    k = dice.choice(at)
    kind = dice.randrange(8)
    if kind == 0:
        del lines[k]
    elif kind == 1:
        lines.insert(k, lines[dice.choice(at)])
    elif kind == 2:
        lines[k:k] = [lines[j] for j in at] * dice.randrange(1, 9)
    else:
        code, *comment = lines[k].split(";", 1)
        parts = PARTS.findall(code)
        j = dice.randrange(len(parts))
        if kind == 3:
            del parts[j]
        elif kind == 4:
            parts.insert(j, dice.choice(SPARE))
        elif kind == 5:
            parts.append(" " + dice.choice(SPARE))
        else:
            parts[j] = dice.choice(SPARE)
        lines[k] = ";".join(["".join(parts), *comment])
    return "\n".join(lines)


def answer(text):
    try:
        p = assemble(text)
    except AsmError as e:
        return {"error": str(e)}
    return {"words": p.words, "cfg": p.cfg, "cfg2": p.cfg2, "pins": p.pins, "labels": p.labels}


if __name__ == "__main__":
    dice = random.Random(int(sys.argv[1]))
    shipped = [path.read_text() for path in sorted((ROOT / "programs").glob("*.s"))]
    texts = list(shipped)
    for _ in range(int(sys.argv[2])):
        text = dice.choice(shipped)
        for _ in range(dice.choice((1, 1, 2, 3))):
            if text.split(";")[0].strip() or any(line.split(";")[0].strip() for line in text.split("\n")):
                text = edit(text, dice)
        texts.append(text)
    json.dump([[text, answer(text)] for text in texts], sys.stdout)
