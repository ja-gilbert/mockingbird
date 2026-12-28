"""programs/microwire.s in the model, with a 93C46 serial EEPROM as its
device (mockingbird/microwire.py). Written by Claude; see docs/ai-use.md."""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, isa, microwire as mw, model

SOURCE = source("microwire")
DO, CS, SK, DI = 0, 2, 3, 4
DIV = 15                                # the program's own CLKDIV
SIGROK = shutil.which("sigrok-cli")


def part_and_run(fifo, clocks, pop=True, div=DIV, memory=(), **kw):
    """The program with these FIFO bytes and a part -> the run, the part
    and the levels the part put on DO, one a clock."""
    r = Run(SOURCE, pop=pop, CLKDIV=div)
    part = mw.Eeprom(CS, SK, DI, DO, **{"tpd": 5, "busy": 300, **kw})
    for address, value in memory:
        part.memory[address] = value
    do = []

    def device(t, out, oe):
        levels = part(t, out, oe)
        do.append(levels[DO])
        return levels

    r.part, r.do, r.device = part, do, device
    r.send(*fifo)
    r.clock(clocks, device=device)
    return r


def frames(*bits):
    """Clocks for frames of so many bits each, with a host that pushes."""
    return sum(n * 7 * DIV + (n // 8 + 3) * 400 + 20 * DIV for n in bits)


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 18
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 15}


def test_the_helpers_by_hand():
    """READ of address 5 in a part of 128 bytes: 1, 10, 0000101 and eight
    bits for the data: 18 bits. WRITE of 0xA5 to address 3: 1, 01,
    0000011, 10100101. EWEN: 1, 00, 11 and five more. READ of word 5 in a
    part of 64 words of 16 bits: nine bits and sixteen. And what the host
    pops for a read of 0xA7: the line high, the part's 0 with the last
    address bit, the data in the last six bits of the second byte and the
    low two of the third."""
    assert mw.read(5) == [17, 0b11000001, 0b01000000, 0]
    assert mw.write(3, 0xA5) == [17, 0b10100000, 0b11101001, 0b01000000]
    assert mw.ewen() == [9, 0b10011000, 0]
    assert mw.ewds() == [9, 0b10000000, 0]
    assert mw.erase(0x7F) == [9, 0b11111111, 0b11000000]
    assert mw.read(5, address_bits=6, word=16) == [24, 0b11000010, 0b10000000, 0, 0]
    assert mw.read(5, count=3)[0] == 33 and len(mw.read(5, count=3)) == 6
    assert mw.received([0xFF, 0xA9, 0x03], 18) == [1] * 9 + [0] + [1, 0, 1, 0, 0, 1, 1, 1]
    assert mw.data([0xFF, 0xA9, 0x03]) == [0xA7]
    assert mw.data([0xFF, 0xA9, 0xCF, 0x00], 2) == [0xA7, 0x3C]


def test_a_read():
    """One byte, three bytes on from an address, and the last address,
    after which the part goes on at address 0."""
    r = part_and_run(mw.read(5) + mw.read(5, 3) + mw.read(127, 2), frames(18, 34, 26), memory=[(5, 0xA7), (6, 0x3C), (7, 0x01), (0, 0x42)])
    assert r.rx[:3] == [0xFF, 0xA9, 0x03]
    assert mw.data(r.rx[:3]) == [0xA7] and mw.data(r.rx[3:8], 3) == [0xA7, 0x3C, 0x01] and mw.data(r.rx[8:], 2) == [0xFF, 0x42]
    assert r.part.log == [("read", 5), ("read", 5), ("read", 127)]


def test_every_byte_of_a_part():
    """All 128 bytes, 30 to a frame, which is as many as its count of
    bits holds."""
    memory = [(k, (k * 37 + 11) % 256) for k in range(128)]
    fifo, counts = [], [30, 30, 30, 30, 8]
    for k, n in enumerate(counts):
        fifo += mw.read(30 * k, n)
    r = part_and_run(fifo, frames(*[10 + 8 * n for n in counts]), memory=memory)
    got, at = [], 0
    for n in counts:
        size = (10 + 8 * n + 7) // 8
        got += mw.data(r.rx[at:at + size], n)
        at += size
    assert got == [value for _, value in memory] and at == len(r.rx)


def test_a_write_and_its_status():
    """A write before EWEN changes nothing. After EWEN the part writes,
    for 6 ms at most, here 3000 clocks; a frame of one bit of 0 reads 0
    while it does and 1 after, and the byte is there. After EWDS nothing
    is written or erased."""
    r = part_and_run(mw.write(9, 0x5A) + mw.read(9) + mw.ewen() + mw.write(9, 0x5A) + mw.STATUS, frames(18, 18, 10, 18, 1) - 1500, busy=3000)
    assert r.part.log == [("write", 9, 0x5A), ("read", 9), ("ewen",), ("write", 9, 0x5A)]
    assert mw.data(r.rx[3:6]) == [0xFF] and r.rx[-1] == 0
    r.clock(3000, device=r.device)
    r.send(*mw.STATUS, *mw.read(9), *mw.ewds(), *mw.write(9, 0x11), *mw.read(9), *mw.erase(9), *mw.read(9))
    r.clock(frames(1, 18, 10, 18, 18, 10, 18), device=r.device)
    assert r.rx[12] == 1 and mw.data(r.rx[13:16]) == [0x5A]
    assert mw.data(r.rx[21:24]) == [0x5A] and mw.data(r.rx[26:29]) == [0x5A] and len(r.rx) == 29


def test_an_erase():
    r = part_and_run(mw.ewen() + mw.erase(9) + mw.read(9), frames(10, 10, 18), memory=[(9, 0x5A)])
    assert mw.data(r.rx[-3:]) == [0xFF] and r.part.memory[9] == 0xFF


def test_a_part_of_64_words():
    """The 16-bit organisation: six address bits and sixteen of data."""
    r = part_and_run(mw.ewen(6) + mw.write(33, 0xBEEF, 6, 16) + mw.read(33, 1, 6, 16), frames(9, 25, 25), address_bits=6, word=16)
    assert r.part.memory[33] == 0xBEEF and mw.data(r.rx[-4:], 1, 6, 16) == [0xBEEF]


# ---- the times on the pads

def edges(levels):
    return [t for t in range(1, len(levels)) if levels[t] != levels[t - 1]]


def test_the_times_against_the_slowest_part():
    """A read of two bytes and one of one at CLKDIV 15, 300 ns a tick.
    Measured on the pads, with what Microchip's tables for the family ask
    for at 1.8 V, their slowest column, in brackets: SK high 900 ns (450)
    and low 1200 ns (450), 2400 where a byte is pushed and the next
    fetched; DI changes 300 ns before the rising edge of SK (250) and
    stays 1800 ns after it (250); CS is high 1800 ns before the first
    rising edge (250) and low for 1800 ns between two frames (250)."""
    r = part_and_run(mw.read(5, 2) + mw.read(6), frames(26, 18))
    cs, sk, di = r.out(CS), r.out(SK), r.out(DI)
    rises = [t for t in edges(sk) if sk[t]]
    falls = [t for t in edges(sk) if not sk[t]]
    assert len(rises) == 26 + 18
    assert {f - u for u, f in zip(rises, falls)} == {3 * DIV}
    in_frame = [u - f for f, u in zip(falls, rises[1:]) if all(cs[f:u + 1])]
    assert set(in_frame) == {4 * DIV, 8 * DIV} and in_frame.count(8 * DIV) == 3 + 2
    changes = edges(di)
    for u in rises:
        assert min([u - c for c in changes if c <= u], default=DIV) >= DIV
        assert min([c - u for c in changes if c > u], default=6 * DIV) >= 6 * DIV
    up, down = [t for t in edges(cs) if cs[t]], [t for t in edges(cs) if not cs[t]]
    assert len(up) == 2 and min(next(r for r in rises if r > u) - u for u in up) == 6 * DIV     # more where the host is slower
    assert up[1] - down[0] == 6 * DIV                   # more where the host is slower


@pytest.mark.parametrize("div, tpd, right", [(15, 27, True), (15, 28, False), (10, 17, True), (10, 18, False), (5, 7, True), (5, 8, False)])
def test_how_slow_the_part_may_be(div, tpd, right):
    """The part's bit has to be on DO 2 ticks less 3 clocks after SK rose
    on the pad: 540 ns with CLKDIV 15, 340 with 10, 140 with 5. A clock
    later and the data is a bit late."""
    r = part_and_run(mw.read(5, 2), 26 * 7 * div + 3000, div=div, tpd=tpd, memory=[(5, 0xA7), (6, 0x3C)])
    assert (mw.data(r.rx, 2) == [0xA7, 0x3C]) == right


# ---- what goes wrong

def test_a_host_that_does_not_pop():
    """A read of 20 bytes and no pop: the program waits at its PUSH with
    SK low and CS high, which the part does not mind, and goes on when
    the host pops."""
    memory = [(k, 100 + k) for k in range(20)]
    r = part_and_run(mw.read(0, 20), frames(170), pop=False, memory=memory)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and r.out(CS)[-1] == 1 and r.out(SK)[-1] == 0
    r.host.pop = True
    r.clock(frames(170), device=r.device)
    assert mw.data(r.rx, 20) == list(range(100, 120)) and r.out(CS)[-1] == 0


def test_a_clr_in_the_middle_of_a_frame():
    """CLR while a byte goes out: CS falls and SK is low after two ticks,
    and the next frame is whole."""
    r = part_and_run(mw.read(5), 1600, memory=[(5, 0xA7)])
    assert r.out(CS)[-1] == 1 and not r.host.tx
    r.clr()
    r.clock(3 * DIV, device=r.device)
    assert r.out(CS)[-1] == 0 and r.out(SK)[-1] == 0
    r.send(*mw.read(5))
    r.clock(frames(18), device=r.device)
    assert mw.data([byte for byte in r.rx if byte is not None][-3:]) == [0xA7]


def test_a_frame_that_ends_at_a_full_fifo():
    """A read of 15 bytes is 130 bits and 17 bytes to pop. With no pop
    the last of them finds the FIFO full: the program waits there with
    CS high, loses nothing, and ends the frame when the host pops."""
    memory = [(k, 200 + k) for k in range(15)]
    r = part_and_run(mw.read(0, 15), frames(130), pop=False, memory=memory)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and r.out(CS)[-1] == 1 and not r.host.tx
    r.host.pop = True
    r.clock(17 * 400, device=r.device)
    assert mw.data(r.rx, 15) == list(range(200, 215)) and r.out(CS)[-1] == 0 and not r.e.rx_ovf


def test_a_clr_while_sk_is_high():
    """CLR at a clock where SK is high: the pad would stay high and the
    part would miss the rising edge of the next start bit. The program's
    second word puts it low, and the next frame is whole."""
    r = part_and_run(mw.read(5), 1600, memory=[(5, 0xA7)])
    assert not r.host.tx
    while not (r.out(SK)[-1] and r.out(CS)[-1]):
        r.clock(1, device=r.device)
    r.clr()
    r.clock(3 * DIV, device=r.device)
    assert r.out(CS)[-1] == 0 and r.out(SK)[-1] == 0
    r.send(*mw.read(5))
    r.clock(frames(18), device=r.device)
    assert mw.data([byte for byte in r.rx if byte is not None][-3:]) == [0xA7]


def test_it_moves_three_pins_and_reads_one():
    r = part_and_run(mw.read(5) + mw.ewen(), frames(18, 10))
    assert r.moved(but=[CS, SK, DI]) == ""
    assert r.used() == ["IN"]
    assert {(arg >> 3) & 0x0F for _, name, arg in r.seen if name == "IN"} == {DO}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 18 words and reads and writes: pin 6
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=True)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    part = mw.Eeprom(CS, SK, DI, DO, tpd=5, busy=500)
    r.send(*mw.ewen(), *mw.write(3, 0x77), *mw.STATUS, *mw.read(3), *mw.read(3, 2))
    r.clock(frames(10, 18, 1, 18, 26) + 1000, device=part)
    assert mw.data(r.rx[-4:], 2) == [0x77, 0xFF]
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_names_the_instructions(tmp_path):
    """EWEN, a write of 0x5A to address 9, the status and a read of it,
    20 ns a clock. sigrok's microwire decoder finds the start bits and
    the status check, and its 93xx EEPROM decoder on top names the
    instructions, the address and the data that the part sent back."""
    r = part_and_run(mw.ewen() + mw.write(9, 0x5A) + mw.STATUS + mw.read(9), frames(10, 18, 1, 18))
    assert mw.data(r.rx[-3:]) == [0x5A]
    lines = {"cs": r.out(CS)[-len(r.do):], "sk": r.out(SK)[-len(r.do):], "si": r.out(DI)[-len(r.do):], "so": r.do}
    ids = dict(zip(lines, "!#$%"))
    text, was = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {ids[name]} {name} $end" for name in lines] + ["$upscope $end", "$enddefinitions $end"], {}
    for t in range(len(r.do)):
        now = {name: line[t] for name, line in lines.items()}
        if now != was:
            text += [f"#{t * 20}"] + [f"{level}{ids[name]}" for name, level in now.items() if was.get(name) != level]
            was = now
    vcd = tmp_path / "microwire.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.do) * 20}"]) + "\n")

    def said(decoders, rows):
        out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoders, "-A", rows], capture_output=True, text=True, timeout=120)
        assert out.stderr == "", out.stderr
        return [line.split(": ", 1)[1] for line in out.stdout.splitlines()]

    wire = "microwire:cs=cs:sk=sk:si=si:so=so"
    assert said(wire + ",eeprom93xx:addresssize=7:wordsize=8", "eeprom93xx") == [
        "Write enable", "Write word", "Address: 0x0009", "Data: 0x005a", "Read word", "Address: 0x0009", "Data: 0x005a"]
    marks = [text for text in said(wire, "microwire") if not text.startswith(("SI bit", "SO bit"))]
    assert marks == ["Start bit", "Start bit", "Busy", "Start bit"], marks
