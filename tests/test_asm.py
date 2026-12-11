from pathlib import Path

import pytest

from mockingbird import asm, isa

PROGS = Path(__file__).resolve().parents[1] / "programs"


@pytest.mark.parametrize("name,length", [
    ("uart_tx", 8), ("uart_rx", 9), ("spi_master", 16), ("i2c_master", 32),
    ("spi_master_mode1", 16), ("spi_master_mode2", 16), ("spi_master_mode3", 16),
    ("jtag", 10), ("ps2_rx", 13),
])
def test_programs_assemble(name, length):
    prog = asm.assemble((PROGS / f"{name}.s").read_text())
    assert len(prog.words) == length
    assert all(0 <= w < 1 << 16 for w in prog.words)


def test_encodings():
    p = asm.assemble(
        ".pin TX 3\n"
        "l: SETP PIN TX, 1 [6]\n"
        "   JMP X--, l\n"
        "   OUT DIR 9, 1\n"
        "   MOV OSR, ~OSR\n"
        "   PULL NOBLOCK\n"
        "   IN NULL, 8\n"
        "   WAIT PIN 9, 1\n"
        "   SET Y, 0x7f\n"
        "   NOP [15]\n"
        "   JMP X!=Y, l\n"
        "   JMP !PIN, 0\n"
    )
    assert p.words == [
        isa.encode(isa.SETP, 6, (1 << 6) | 3),
        isa.encode(isa.JMP, 0, (isa.COND["X--"] << 5) | 0),
        isa.encode(isa.OUT, 0, (1 << 7) | (9 << 3) | 1),
        isa.encode(isa.MOV, 0, (3 << 5) | (1 << 3) | 3),
        isa.encode(isa.PULL, 0, 0),
        isa.encode(isa.IN, 0, 0x80),
        isa.encode(isa.WAIT, 0, (1 << 7) | 9),
        isa.encode(isa.SET, 0, (1 << 7) | 0x7F),
        isa.encode(isa.MOV, 15, (1 << 5) | 1),
        isa.encode(isa.JMP, 0, (isa.COND["X!=Y"] << 5) | 0),
        isa.encode(isa.JMP, 0, (isa.COND["!PIN"] << 5) | 0),
    ]
    assert p.pins == {"TX": 3}


@pytest.mark.parametrize("src", [
    "JMP nowhere", "SET X, 200", "SETP DIR 3, 1", "FOO", "SETP PIN 1, 1 [16]",
    "MOV PC, X", "IN PIN 1, 9", "WAIT DIR 9, 1", "PUSH X", ".cfg BOGUS 1",
    "l: NOP\nl: NOP", "\n".join(["NOP"] * (isa.DEPTH + 1)),
])
def test_errors(src):
    with pytest.raises(asm.AsmError):
        asm.assemble(src)


# ---- two pages of 32 words (docs/isa-v1.md): a JMP stays in its page

def test_jmp_in_the_second_page_and_a_full_memory():
    """A JMP in the second page to a label in that page holds the label's low
    five bits, and a program of exactly isa.DEPTH words assembles."""
    p = asm.assemble("NOP\n" * 40 + "here: NOP\n" + "NOP\n" * (isa.DEPTH - 42) + "JMP here\n")
    assert len(p.words) == isa.DEPTH == 64 and p.labels == {"here": 40}
    assert p.words[63] == isa.encode(isa.JMP, 0, 40 & 31), f"word 63 is {p.words[63]:#06x}"


@pytest.mark.parametrize("src", [
    "top: NOP\n" + "NOP\n" * 31 + "JMP top",        # at word 32, to a label at word 0
    "JMP far\n" + "NOP\n" * 31 + "far: NOP",        # at word 0, to a label at word 32
    "NOP\n" * 32 + "JMP 5",                         # at word 32: a number is an address too
])
def test_jmp_to_the_other_page_is_refused(src):
    with pytest.raises(asm.AsmError, match="outside this 32-word page"):
        asm.assemble(src)
