"""Program memory of 256 words, the far jump JMPF and the last word LAST
(docs/isa-v1.md, "Program memory of 256 words", "Far jump" and "The last
word"), in the model and the assembler. Written by Claude; see
docs/ai-use.md.

What is expected here comes from the text of those sections, written out
word by word: where PC stands after each tick. The RTL is held to the same
by test/test_engine.py and the chip benches."""
import re

import pytest

from mockingbird import asm, isa, model
from test_crc import engine

NOP = isa.encode(isa.MOV, 0, 0x21)
STOP = 0x1F                             # an input index no test raises: JMP PIN is never taken, JMP !PIN always


def jmpf(cond, target, bit8=0):
    return isa.encode_jmpf(isa.COND[cond], target) | bit8 << 8


def at(e, words):
    """Put {address: word} into the memory of e."""
    for a, w in words.items():
        e.mem[a] = w


def pcs(e, n, inp=0):
    """PC after each of n clocks."""
    out = []
    for _ in range(n):
        e.clock(inp)
        out.append(e.pc)
    return out


# ---- the encoding

def test_the_opcode_and_the_fields():
    assert isa.JMPF == 10 and isa.OPNAME[10] == "JMPF" and isa.DEPTH == 256 and isa.PAGE == 32
    assert isa.encode_jmpf(0, 0) == 0xA000
    assert isa.encode_jmpf(isa.COND["X--"], 0xC8) == 0xA4C8      # condition 2 in bits 11:9, target in bits 7:0
    assert isa.encode_jmpf(isa.COND["!PIN"], 0xFF) == 0xAEFF
    assert isa.jmpf_cond(0xAEFF) == 7 and isa.delay_of(0xAEFF) == 0 and isa.delay_of(0x6F21) == 15


@pytest.mark.parametrize("src,word", [
    ("JMPF 0", 0xA000),
    ("JMPF 255", 0xA0FF),
    ("JMPF 0xC8", 0xA0C8),
    ("JMPF !X, 200", 0xA2C8),
    ("JMPF X--, 200", 0xA4C8),
    ("JMPF !Y, 200", 0xA6C8),
    ("JMPF Y--, 200", 0xA8C8),
    ("JMPF X!=Y, 200", 0xAAC8),
    ("JMPF PIN, 200", 0xACC8),
    ("JMPF !PIN, 200", 0xAEC8),
    ("jmpf x--, 7", 0xA407),
])
def test_the_assembler_writes_the_word(src, word):
    assert asm.assemble(src).words == [word]


def test_a_label_in_any_page():
    text = "top: NOP\n" + "NOP\n" * 99 + "JMPF top\nJMPF X--, far\n" + "NOP\n" * 98 + "far: NOP\n.cfg LAST 200"
    p = asm.assemble(text)
    assert p.labels == {"top": 0, "far": 200} and p.words[100] == 0xA000 and p.words[101] == 0xA4C8


@pytest.mark.parametrize("src,message", [
    ("JMPF 256", "line 1: target '256' is not a word of the memory, 0..255"),
    ("NOP\nJMPF 0 [1]", "line 2: JMPF has no delay: its condition is where the delay is"),
    ("JMPF 0 [0]", "line 1: JMPF has no delay: its condition is where the delay is"),
    ("JMPF", "line 1: JMPF takes [cond,] target"),
    ("JMPF X, 3", "line 1: bad condition 'X'"),
    ("JMPF , 3", "line 1: bad condition ''"),
    ("JMP far\n" + "NOP\n" * 31 + "far: NOP", "line 1: target 'far' is outside this 32-word page: JMPF reaches any word"),
])
def test_wrong_forms_are_refused(src, message):
    with pytest.raises(asm.AsmError) as e:
        asm.assemble(src)
    assert str(e.value) == message


# ---- the jump

@pytest.mark.parametrize("target", [0, 1, 31, 32, 63, 64, 100, 128, 224, 254, 255])
@pytest.mark.parametrize("frm", [0, 31, 32, 63, 64, 129, 255])
def test_an_unconditional_far_jump_reaches_every_word_from_every_page(frm, target):
    e = engine([], START=frm)
    at(e, {frm: jmpf("", target)})
    e.clr()
    assert pcs(e, 1) == [target]


@pytest.mark.parametrize("cond,x,y,pin,taken,x_after,y_after", [
    ("", 5, 9, 0, True, 5, 9),
    ("!X", 0, 9, 0, True, 0, 9), ("!X", 1, 9, 0, False, 1, 9),
    ("X--", 5, 9, 0, True, 4, 9), ("X--", 0, 9, 0, False, 0, 9), ("X--", 1, 9, 0, True, 0, 9),
    ("!Y", 5, 0, 0, True, 5, 0), ("!Y", 5, 2, 0, False, 5, 2),
    ("Y--", 5, 9, 0, True, 5, 8), ("Y--", 5, 0, 0, False, 5, 0),
    ("X!=Y", 5, 9, 0, True, 5, 9), ("X!=Y", 7, 7, 0, False, 7, 7),
    ("PIN", 5, 9, 1, True, 5, 9), ("PIN", 5, 9, 0, False, 5, 9),
    ("!PIN", 5, 9, 0, True, 5, 9), ("!PIN", 5, 9, 1, False, 5, 9),
])
def test_the_eight_conditions_are_those_of_jmp(cond, x, y, pin, taken, x_after, y_after):
    """Taken: PC is the target. Not taken: PC + 1. X-- and Y-- count down on
    a far jump too, and only when it is taken."""
    e = engine([], START=40, JMPPIN=11)
    at(e, {40: jmpf(cond, 210)})
    e.clr()
    e.x, e.y = x, y
    e.clock(pin << 11)
    assert (e.pc, e.x, e.y) == (210 if taken else 41, x_after, y_after)
    assert not e.stalled and e.delay == 0


@pytest.mark.parametrize("cond", list(isa.COND))
@pytest.mark.parametrize("bit8", [0, 1])
def test_no_delay_follows_a_far_jump_whatever_its_bits_11_to_8_are(cond, bit8):
    """Bits 11:9 are the condition and bit 8 is ignored: the instruction at
    the target runs at the very next tick, taken or not."""
    e = engine([], START=3, JMPPIN=11)
    at(e, {3: jmpf(cond, 130, bit8), 4: isa.encode(isa.SET, 0, 77), 130: isa.encode(isa.SET, 0, 77)})
    e.clr()
    e.x = e.y = 1
    e.clock(0)
    assert e.delay == 0
    e.clock(0)
    assert e.x == 77, f"JMPF {cond}: the next instruction did not run at the next tick"


def test_jmp_stays_in_each_of_the_eight_pages():
    for page in range(8):
        base = 32 * page
        e = engine([], START=base + 30)
        at(e, {base + 30: isa.encode(isa.JMP, 0, 5)})
        e.clr()
        assert pcs(e, 1) == [base + 5], f"page {page}"


def test_a_loop_across_pages_counts_as_a_loop_in_one_page():
    """JMPF X-- from page 6 back to page 0, five times round."""
    prog = asm.assemble("    SET X, 4\ntop: NOP\n    JMPF far\n" + "NOP\n" * 197 + "far: JMPF X--, top\n    SET Y, 99\n"
                        "end: JMP end\n.cfg LAST 255")
    chip = model.Chip()
    chip.load(prog, CLKDIV=1)
    chip.start()
    e = chip.engines[0]
    seen = pcs(e, 1 + 5 * 3 + 2)
    assert seen == [1] + [2, 200, 1] * 4 + [2, 200, 201] + [202, 202], seen
    assert (e.x, e.y) == (0, 99)


# ---- 256 words

def test_pc_runs_through_all_eight_pages_and_back_to_word_0():
    e = engine([NOP] * 256, START=isa.start_value(0, 255))
    e.clr()
    assert pcs(e, 258) == list(range(1, 256)) + [0, 1, 2]


def test_ptr_is_eight_bits_and_wraps_at_256():
    e = model.Chip().engines[0]
    e.host_cfg(isa.CFG["PTR"], 0x1FE)       # only bits 7:0 are PTR
    assert e.ptr == 254
    for w in (0x1111, 0x2222, 0x3333):
        e.host_prog(w)
    assert (e.mem[254], e.mem[255], e.mem[0], e.ptr) == (0x1111, 0x2222, 0x3333, 1)
    e.host_cfg(isa.CFG["PTR"], 64)
    e.host_prog(0x4444)
    assert (e.mem[64], e.ptr) == (0x4444, 65)


def test_start_is_eight_bits():
    e = engine([], START=200)
    e.clr()
    assert (e.pc, e.start, e.last) == (200, 200, 63)


def test_a_program_of_256_words_assembles_and_one_more_does_not():
    p = asm.assemble("NOP\n" * 256 + ".cfg LAST 255")
    assert len(p.words) == 256 and p.cfg == {"START": 0xFF00}
    with pytest.raises(asm.AsmError, match="program has 257 words, memory holds 256"):
        asm.assemble("NOP\n" * 257 + ".cfg LAST 255")


# ---- the last word

def test_after_a_reset_word_0_follows_word_63():
    e = engine([NOP] * 256, START=60)
    e.clr()
    assert e.last == 63 and pcs(e, 6) == [61, 62, 63, 0, 1, 2]


@pytest.mark.parametrize("last", [1, 5, 31, 32, 62, 64, 100, 254, 255])
def test_word_0_follows_the_last_word(last):
    e = engine([NOP] * 256, START=isa.start_value(last - 1, last))
    e.clr()
    assert e.last == last and pcs(e, 4) == [last, 0, 1, 2 if last > 1 else 0]


def test_last_0_in_the_register_means_63():
    e = engine([NOP] * 256, START=0x4005)       # LAST 64, START 5
    assert (e.start, e.last) == (5, 64)
    e.host_cfg(isa.CFG["START"], 0x0007)        # what a host of the 64-word chip writes
    assert (e.start, e.last) == (7, 63)
    assert isa.last_of(0x0000) == 63 and isa.last_of(0x3F00) == 63 and isa.last_of(0xFF2A) == 255


def test_a_jump_at_the_last_word_goes_to_its_target_when_taken_and_to_word_0_when_not():
    for word, x, want in ((isa.encode(isa.JMP, 0, 0x40 | 9), 3, 64 + 9),        # JMP X--, taken: stays in page 2
                          (isa.encode(isa.JMP, 0, 0x40 | 9), 0, 0),             # not taken: word 0
                          (jmpf("X--", 222), 3, 222),
                          (jmpf("X--", 222), 0, 0),
                          (jmpf("", 222), 0, 222)):
        e = engine([NOP] * 256, START=isa.start_value(80, 80))
        at(e, {80: word})
        e.clr()
        e.x = x
        assert pcs(e, 1) == [want], f"word {word:#06x} with X = {x}"


def test_a_stall_and_a_delay_at_the_last_word_hold_pc():
    e = engine([NOP] * 256, START=isa.start_value(40, 40))
    at(e, {40: isa.encode(isa.WAIT, 2, 0x80 | 4)})      # WAIT PIN 4, 1 [2]
    e.clr()
    assert pcs(e, 3, inp=0) == [40, 40, 40] and e.stalled
    assert pcs(e, 1, inp=1 << 4) == [0] and e.delay == 2
    assert pcs(e, 3, inp=0) == [0, 0, 1]                # two ticks of delay, then word 0 runs


def test_pc_above_the_last_word_runs_on_to_word_255():
    e = engine([NOP] * 256, START=isa.start_value(253, 100))
    e.clr()
    assert pcs(e, 4) == [254, 255, 0, 1]


def test_last_counts_at_once_and_clr_leaves_it():
    e = engine([NOP] * 256, START=isa.start_value(0, 200))
    e.clr()
    pcs(e, 9)
    e.host_cfg(isa.CFG["START"], isa.start_value(0, 10))    # no CLR: PC stays, the new LAST counts
    assert pcs(e, 3) == [10, 0, 1]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    assert (e.pc, e.last) == (0, 10)


# ---- LAST in the assembler

def test_cfg_last_goes_into_the_upper_byte_of_start():
    assert asm.assemble(".cfg LAST 99\nNOP").cfg == {"START": 99 << 8}
    assert asm.assemble(".cfg START 7\n.cfg LAST 99\nNOP").cfg == {"START": 99 << 8 | 7}
    assert asm.assemble(".cfg LAST 0xC7\n.cfg START 200\nNOP").cfg == {"START": 0xC7C8}
    assert asm.assemble(".cfg START 7\nNOP").cfg == {"START": 7}


@pytest.mark.parametrize("src,message", [
    (".cfg LAST 0", "line 1: LAST 0 is not a last word: in the register 0 stands for 63"),
    (".cfg LAST 256", "line 1: LAST 256 is not in 0..255"),
    ("NOP\n" * 65, "program has 65 words and no .cfg LAST: without it the word after 63 is word 0"),
])
def test_last_wrong_or_missing_is_refused(src, message):
    with pytest.raises(asm.AsmError) as e:
        asm.assemble(src)
    assert str(e.value) == message


def test_the_shipped_programs_need_no_last_line():
    """Every program that was written for 64 words loads as before: none of
    them has more than 64 words, and none sets the upper byte of START."""
    from bench import PROGS
    files = sorted(PROGS.glob("*.s"))
    assert len(files) >= 60
    for f in files:
        p = asm.assemble(f.read_text())
        if re.search(r"^\s*\.cfg\s+LAST\b", f.read_text(), re.M | re.I):
            continue                            # a line of its own, below the header
        assert len(p.words) <= 64 and p.cfg.get("START", 0) < 256, f.name
