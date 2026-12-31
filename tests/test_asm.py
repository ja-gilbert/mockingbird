from pathlib import Path

import pytest

from mockingbird import asm, isa

PROGS = Path(__file__).resolve().parents[1] / "programs"


@pytest.mark.parametrize("name,length", [
    ("uart_tx", 8), ("uart_rx", 9), ("spi_master", 16), ("i2c_master", 32),
    ("spi_master_mode1", 16), ("spi_master_mode2", 16), ("spi_master_mode3", 16),
    ("jtag", 10), ("ps2_rx", 14),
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
    five bits, and a program of exactly 64 words assembles with no LAST line:
    64 words were the whole memory until 2026-12-29."""
    p = asm.assemble("NOP\n" * 40 + "here: NOP\n" + "NOP\n" * (64 - 42) + "JMP here\n")
    assert len(p.words) == 64 and p.labels == {"here": 40} and p.cfg == {}
    assert p.words[63] == isa.encode(isa.JMP, 0, 40 & 31), f"word 63 is {p.words[63]:#06x}"


@pytest.mark.parametrize("src", [
    "top: NOP\n" + "NOP\n" * 31 + "JMP top",        # at word 32, to a label at word 0
    "JMP far\n" + "NOP\n" * 31 + "far: NOP",        # at word 0, to a label at word 32
    "NOP\n" * 32 + "JMP 5",                         # at word 32: a number is an address too
])
def test_jmp_to_the_other_page_is_refused(src):
    with pytest.raises(asm.AsmError, match="outside this 32-word page"):
        asm.assemble(src)


# ---- one rule for numbers, and what is refused (docs/isa-v1.md, "Assembler
# checks"). A word is `[15:12] op | [11:8] delay | [7:0] arg` (docs/isa-v0.md,
# "Instruction format"), so the words below are op, delay and arg as hex digits.

def refused(src, message):
    """src raises AsmError, and its message starts with message."""
    with pytest.raises(asm.AsmError) as e:
        asm.assemble(src)
    assert str(e.value).startswith(message), str(e.value)


@pytest.mark.parametrize("src,word", [
    # NOP is MOV Y, Y: op 6, arg = dst Y (1) << 5 | copy (0) << 3 | src Y (1) = 0x21
    ("NOP", 0x6021),
    ("NOP [15]", 0x6F21),               # delay 15 is 0xF in [11:8]
    ("NOP [0xF]", 0x6F21),              # the same delay in hex
    ("NOP [ 0x0f ]", 0x6F21),
    ("NOP [015]", 0x6F21),              # leading zeros: still decimal
    # SET: op 7, arg = reg (X 0, Y 1) << 7 | imm
    ("SET X, 8 [0x3]", 0x7308),
    ("SET X, 08", 0x7008),
    ("SET Y, 0X7f", 0x70FF),
    # MOV: op 6, arg = dst << 5 | operation (~ is 1, :: is 2) << 3 | src; X is 0, Y is 1
    ("MOV X, ~Y", 0x6009),
    ("MOV X, ::Y", 0x6011),
    (".word 0x1234", 0x1234),
    (".word 0010", 10),
    # CRC: op 9; arg = 0x80 loads zeros, 0x81 ones; else the source: OSR 0, ISR 1, PIN 2, SHIFT 3
    ("CRC ZEROS", 0x9080),
    ("CRC ONES [3]", 0x9381),
    ("CRC OSR", 0x9000),
    ("crc isr", 0x9001),
    ("CRC PIN [15]", 0x9F02),
    ("CRC SHIFT", 0x9003),
    # the two bytes of the CRC register as MOV sources: CRCL is 6, CRCH is 7
    ("MOV X, CRCL", 0x6006),
    ("MOV Y, ~CRCH", 0x602F),
    ("MOV OSR, ::CRCL", 0x6076),
    ("MOV ISR, CRCH [1]", 0x6147),
    ("MOV NULL, CRCL", 0x6086),
])
def test_right_forms_assemble_to_their_word(src, word):
    words = asm.assemble(src).words
    assert words == [word], f"{src!r} gave {words[0]:#06x}, not {word:#06x}"


# Largest value of each config register: docs/isa-v0.md "Config registers",
# with CTRL, START, PTR, LINK and POLY as docs/isa-v1.md has them.
CFG_MAX = {"CLKDIV": 0xFFFF, "CTRL": 7, "START": 255, "SHIFT": 3, "JMPPIN": 15, "PTR": 255, "LINK": 7,
           "POLY": 0xFFFF}


def test_every_config_register_has_its_largest_value_here():
    assert set(CFG_MAX) == set(isa.CFG)


@pytest.mark.parametrize("reg", CFG_MAX)
def test_cfg_takes_the_largest_value_of_a_register(reg):
    top = CFG_MAX[reg]
    assert asm.assemble(f".cfg {reg} {top}").cfg == {reg: top}
    assert asm.assemble(f".cfg {reg} {top:#x}").cfg == {reg: top}


@pytest.mark.parametrize("reg", CFG_MAX)
def test_cfg_refuses_one_more_than_the_largest_value(reg):
    top = CFG_MAX[reg]
    refused(f"NOP\n.cfg {reg} {top + 1}", f"line 2: {reg} {top + 1} is not in 0..{top}")


def test_pin_takes_any_number_and_two_names_for_one_pin():
    assert asm.assemble(".pin A 0x0f\n.pin B 15\n.pin C 015").pins == {"A": 15, "B": 15, "C": 15}


NOT_A_NUMBER = ": a number is decimal digits, or 0x and hex digits"


@pytest.mark.parametrize("src,message", [
    # NOP takes no operands
    ("NOP anything at all", "line 1: NOP takes no operands"),
    ("NOP\nNOP X, Y [3]", "line 2: NOP takes no operands"),
    # MOV takes at most one of ~ and ::
    ("MOV X, ::~Y", "line 1: a MOV has one operation"),
    ("MOV X, ~::Y", "line 1: a MOV has one operation"),
    # .cfg values fit the register (.cfg START 64 and .cfg LINK 8 are in the test above)
    (".cfg CLKDIV 70000", "line 1: CLKDIV 70000 is not in 0..65535"),
    (".cfg SHIFT 9", "line 1: SHIFT 9 is not in 0..3"),
    (".cfg POLY 0x10000", "line 1: POLY 65536 is not in 0..65535"),
    # CRC takes one operand, a load or a source
    ("CRC", "line 1: CRC takes ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT"),
    ("NOP\nCRC OSR, ISR", "line 2: CRC takes ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT"),
    ("CRC X", "line 1: bad CRC operand 'X': ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT"),
    ("CRC 1", "line 1: bad CRC operand '1': ZEROS|ONES|SWAP|OSR|ISR|PIN|SHIFT"),
    # the CRC register is written by CRC alone
    ("MOV CRCL, X", "line 1: CRCL and CRCH are sources only"),
    ("MOV CRCH, ~CRCL", "line 1: CRCL and CRCH are sources only"),
    # a .pin name is defined once
    (".pin A 3\n.pin A 4", "line 2: A is already pin 3"),
    # a number is decimal digits or 0x and hex digits: operands, .pin, .cfg, .word
    ("SET X, 0b101", "line 1: bad number '0b101'" + NOT_A_NUMBER),
    ("\n\nSET X, 1_0", "line 3: bad number '1_0'" + NOT_A_NUMBER),
    (".pin A 0b1", "line 1: bad number '0b1'" + NOT_A_NUMBER),
    (".pin A zz", "line 1: bad number 'zz'" + NOT_A_NUMBER),
    (".cfg CLKDIV 0o17", "line 1: bad number '0o17'" + NOT_A_NUMBER),
    (".cfg CLKDIV -1", "line 1: bad number '-1'" + NOT_A_NUMBER),
    ("NOP\n.word 1_000", "line 2: bad number '1_000'" + NOT_A_NUMBER),
    # the delay is a number by the same rule, from 0 to 15
    ("NOP [0b11]", "line 1: bad number '0b11'" + NOT_A_NUMBER),
    ("NOP [1_0]", "line 1: bad number '1_0'" + NOT_A_NUMBER),
    ("NOP [x]", "line 1: bad number 'x'" + NOT_A_NUMBER),
    ("NOP []", "line 1: bad number ''" + NOT_A_NUMBER),
    ("SET X, 1 [0b1]", "line 1: bad number '0b1'" + NOT_A_NUMBER),
    ("NOP [0x10]", "line 1: delay 16 is not in 0..15"),
    # brackets hold the delay and nothing else
    ("NOP [3] [4]", "line 1: brackets hold the delay, one number at the end of the line"),
    ("NOP [3", "line 1: brackets hold the delay, one number at the end of the line"),
    ("NOP 3]", "line 1: brackets hold the delay, one number at the end of the line"),
    ("SET X, [1] 2", "line 1: brackets hold the delay, one number at the end of the line"),
])
def test_wrong_forms_are_refused_with_their_line(src, message):
    refused(src, message)


def test_a_label_defined_twice_is_refused_with_its_line():
    """The rule the assembler had before the others; its line number is checked here."""
    refused("l: NOP\nNOP\nl: NOP", "line 3: duplicate label l")


@pytest.mark.parametrize("path", sorted(PROGS.glob("*.s")), ids=lambda p: p.name)
def test_every_file_in_programs_assembles(path):
    """No list to keep up to date: a new program is covered when its file is there."""
    assert asm.assemble(path.read_text()).words
