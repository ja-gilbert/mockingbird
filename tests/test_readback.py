"""Read-back of the program memory (host command 5, PEEK) and engine 0's
second copy of words 0 to 31 (FALLBACK), in the model: docs/isa-v1.md,
"Reading the program memory back" and "Engine 0 without its macro". Written
by Claude; see docs/ai-use.md.

What is expected here is written out from the text of those two sections.
One test goes further than the text: every shipped program runs in the
model from the copy and from the macro side by side, on random inputs, and
the pins, FIFOs and status have to agree at every clock. The RTL is held to
the same by test/test_readback_chip.py and test/test_random.py."""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, model

PROGS = sorted((Path(__file__).resolve().parents[1] / "programs").glob("*.s"))
PTR, CTRL = isa.CFG["PTR"], isa.CFG["CTRL"]
RUN, CLR = isa.CTRL_RUN, isa.CTRL_CLR
SET0 = asm.assemble("SETP PIN 0, 1").words[0]       # pin 0 high
SET1 = asm.assemble("SETP PIN 1, 1").words[0]       # pin 1 high


def chip(n=4):
    return model.Chip(nengines=n)


def fill(c, eng, words, at=0):
    e = c.engines[eng]
    e.host_cfg(PTR, at)
    for w in words:
        e.host_prog(w)


# ---- PEEK

def test_the_constants():
    assert isa.CMD_PEEK == 5 and isa.CMD_CFG2 == 6
    assert isa.FALLBACK_REG == 7 and isa.FALLBACK_WORDS == 32
    assert "FALLBACK" not in isa.CFG and "FALLBACK" not in isa.CFG2


def test_the_register_is_0_at_first_and_a_peek_fills_it():
    c = chip()
    assert c.peeked == 0
    fill(c, 2, [0x1234, 0xBEEF])
    c.engines[2].host_cfg(PTR, 1)
    c.peek(2)
    assert c.peeked == 0xBEEF and c.engines[2].ptr == 2


def test_ptr_steps_by_one_and_wraps_at_256():
    c = chip()
    words = [(a * 257 + 5) & 0xFFFF for a in range(256)]
    fill(c, 1, words)
    e = c.engines[1]
    e.host_cfg(PTR, 254)
    seen = []
    for _ in range(4):
        c.peek(1)
        seen.append((c.peeked, e.ptr))
    assert seen == [(words[254], 255), (words[255], 0), (words[0], 1), (words[1], 2)]


def test_n_words_take_n_plus_1_frames_and_the_first_reply_is_the_old_register():
    c = chip()
    words = [0xA000 + a for a in range(256)]
    fill(c, 3, words)
    c.peeked = 0x5A5A                               # what an earlier PEEK left
    assert c.read_back(3, 0, 256) == words
    assert c.engines[3].ptr == 1                    # 257 steps from 0
    assert c.read_back(3, 200, 3) == words[200:203]


def test_a_peek_to_a_running_engine_reads_nothing():
    c = chip()
    fill(c, 0, [0x1111, 0x2222])
    fill(c, 1, [0x3333, 0x4444])
    c.engines[1].host_cfg(PTR, 1)
    c.peek(1)
    e = c.engines[0]
    e.host_cfg(PTR, 1)
    e.host_cfg(CTRL, RUN)
    before = (e.pc, e.ptr, list(e.mem))
    c.peek(0)
    assert c.peeked == 0x4444 and (e.pc, e.ptr, list(e.mem)) == before
    e.host_cfg(CTRL, 0)
    c.peek(0)
    assert c.peeked == 0x2222 and e.ptr == 2


def test_one_register_for_the_chip():
    c = chip()
    for i in range(4):
        fill(c, i, [0x100 * (i + 1)])
        c.engines[i].host_cfg(PTR, 0)
    got = []
    for i in (2, 0, 3, 1):
        got.append(c.peeked)
        c.peek(i)
    assert got == [0, 0x300, 0x100, 0x400] and c.peeked == 0x200


def test_a_peek_changes_no_word_and_nothing_in_the_engine():
    c = chip()
    words = [random.Random(7).getrandbits(16) for _ in range(256)]
    fill(c, 0, words)
    e = c.engines[0]
    e.host_cfg(isa.CFG["START"], 9)
    e.host_cfg(CTRL, CLR)
    state = (e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.delay, e.status())
    c.read_back(0, 0, 256)
    assert e.mem == words and e.ff == words[:32]
    assert (e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.delay, e.status()) == state


# ---- FALLBACK

def test_a_prog_word_below_32_goes_to_both_copies_whatever_fallback_is():
    for fb in (0, 1):
        c = chip()
        e = c.engines[0]
        e.host_cfg2(isa.FALLBACK_REG, fb)
        fill(c, 0, [0x7000 + a for a in range(8)], at=28)       # words 28 to 35
        assert e.mem[28:36] == [0x7000 + a for a in range(8)]
        assert e.ff[28:32] == [0x7000 + a for a in range(4)]
        assert e.ff[:4] == [0, 0, 0, 0]                         # words 32 to 35 did not land on 0 to 3
        fill(c, 0, [0x7100 + a for a in range(4)], at=64)       # nor do words 64 to 67, or 224 to 227
        fill(c, 0, [0x7200 + a for a in range(4)], at=224)
        assert e.ff[:4] == [0, 0, 0, 0] and e.mem[64:68] == [0x7100 + a for a in range(4)]


def test_the_other_engines_have_no_copy_and_no_bit():
    c = chip()
    for i in (1, 2, 3):
        e = c.engines[i]
        e.host_cfg2(isa.FALLBACK_REG, 1)
        fill(c, i, [SET0])
        assert not e.fallback and e.ff == [0] * 32
        assert e.word_at_pc() == SET0


def test_fallback_is_written_only_while_engine_0_is_stopped_and_only_bit_0_counts():
    c = chip()
    e = c.engines[0]
    e.host_cfg2(isa.FALLBACK_REG, 0xFFFE)
    assert not e.fallback
    e.host_cfg2(isa.FALLBACK_REG, 0x8001)
    assert e.fallback
    e.host_cfg(CTRL, RUN)
    e.host_cfg2(isa.FALLBACK_REG, 0)                # running: ignored
    assert e.fallback
    e.host_cfg(CTRL, 0)
    e.host_cfg2(isa.FALLBACK_REG, 0)
    assert not e.fallback
    e.host_cfg(CTRL, RUN)
    e.host_cfg2(isa.FALLBACK_REG, 1)                # running: ignored
    assert not e.fallback


def test_clr_and_the_other_registers_leave_fallback_alone():
    c = chip()
    e = c.engines[0]
    e.host_cfg2(isa.FALLBACK_REG, 1)
    e.host_cfg(CTRL, CLR)
    for reg in range(8):
        if reg != CTRL:
            e.host_cfg(reg, 0xFFFF)
    for reg in range(7):
        e.host_cfg2(reg, 0xFFFF)
    assert e.fallback


def test_in_fallback_engine_0_executes_the_copy_and_peek_still_reads_the_macro():
    c = chip()
    e = c.engines[0]
    fill(c, 0, [SET0])
    e.mem[0] = SET1                                 # a macro that gives back another word than was written
    e.host_cfg2(isa.FALLBACK_REG, 1)
    assert c.read_back(0, 0, 1) == [SET1]
    e.host_cfg(CTRL, RUN | CLR)
    c.clock()
    assert c.pins.out & 3 == 1                      # pin 0, from the copy
    c2 = chip()
    fill(c2, 0, [SET0])
    c2.engines[0].mem[0] = SET1
    c2.engines[0].host_cfg(CTRL, RUN | CLR)
    c2.clock()
    assert c2.pins.out & 3 == 2                     # without FALLBACK: pin 1, from the macro


def test_pc_keeps_8_bits_and_the_copy_shows_eight_times():
    c = chip()
    e = c.engines[0]
    fill(c, 0, [isa.encode(isa.MOV, 0, 0x21)] * 256)     # NOPs everywhere
    fill(c, 0, [SET0], at=5)                             # copy word 5 and macro word 5
    e.host_cfg2(isa.FALLBACK_REG, 1)
    e.host_cfg(isa.CFG["START"], isa.start_value(32 + 5, 255))
    e.host_cfg(CTRL, RUN | CLR)
    assert e.pc == 37 and e.word_at_pc() == SET0         # PC 37 shows copy word 5
    c.clock()
    assert c.pins.out & 1 == 1 and e.pc == 38
    seen = []
    for _ in range(255 - 38 + 1):
        if e.word_at_pc() == SET0:
            seen.append(e.pc)
        c.clock()
    assert seen == [69, 101, 133, 165, 197, 229]         # and six more times on the way up
    assert e.pc == 0                                     # word 0 follows word LAST = 255, as always


@pytest.mark.parametrize("path", PROGS, ids=lambda p: p.stem)
def test_a_shipped_program_runs_from_the_copy_as_from_the_macro(path):
    prog = asm.assemble(path.read_text())
    if len(prog.words) > isa.FALLBACK_WORDS:
        pytest.skip("a program of more than 32 words has no place in the copy")
    r = random.Random(path.stem)
    a, b = chip(1), chip(1)
    b.engines[0].host_cfg2(isa.FALLBACK_REG, 1)
    for c in (a, b):
        c.load(prog)
    b.engines[0].mem[:] = [r.getrandbits(16) for _ in range(256)]   # every word of the macro is wrong
    for c in (a, b):
        c.engines[0].host_cfg(CTRL, RUN | CLR)
    inp = 0
    for t in range(6000):
        if r.random() < 0.05:
            inp = r.getrandbits(16)
        if r.random() < 0.02:
            byte = r.getrandbits(8)
            assert a.engines[0].push(byte) == b.engines[0].push(byte)
        if r.random() < 0.02:
            assert a.engines[0].pop() == b.engines[0].pop()
        for c in (a, b):
            for i in range(16):
                c.set_input(i, inp >> i & 1)
            c.clock()
        ea, eb = a.engines[0], b.engines[0]
        assert a.trace[-1] == b.trace[-1], f"pins differ at clock {t}"
        assert (ea.pc, ea.status(), list(ea.tx), list(ea.rx)) == (eb.pc, eb.status(), list(eb.tx), list(eb.rx)), \
            f"state differs at clock {t}"


# ---- the assembler

def test_the_assembler_has_no_word_for_fallback():
    with pytest.raises(asm.AsmError):
        asm.assemble(".cfg FALLBACK 1\nNOP")
