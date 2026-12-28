"""programs/centronics.s in the model, with a printer as its device
(mockingbird/centronics.py). Written by Claude; see docs/ai-use.md."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, centronics, isa, model

SOURCE = source("centronics")
STROBE, BUSY, D0 = 0, 0, 8
DIV = 50
SIGROK = shutil.which("sigrok-cli")


def run(data, div=DIV, clocks=None, **printer):
    r = Run(SOURCE, CLKDIV=div)
    r.printer = centronics.Printer(STROBE, BUSY, **printer)
    r.send(*data)
    work = printer.get("work", 0)
    r.clock(clocks if clocks is not None else len(data) * max(12 * div, 200) + (sum(work) if isinstance(work, list) else len(data) * work) + 2000, device=r.printer)
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 9
    assert prog.cfg == {"SHIFT": 3, "JMPPIN": 0, "CLKDIV": 50}


@pytest.mark.parametrize("count, seed", [(1, 0), (2, 1), (16, 2), (40, 3), (300, 4)])
def test_bytes_reach_the_printer(count, seed):
    """Random bytes, more than the FIFO holds: the printer takes each one
    once and in order, with no strobe while it is busy."""
    rng = random.Random(seed)
    data = [rng.randrange(256) for _ in range(count)]
    r = run(data, work=[rng.choice([0, 0, 30, 400, 2500]) for _ in data])
    assert r.printer.bytes == data and r.printer.faults == []
    assert r.e.status() & isa.ST_TX_EMPTY


def test_every_line_by_itself():
    """A 1 walks through the eight lines and then a 0: bit 0 of a byte is
    on D0, pad 8, and bit 7 on D7, pad 15."""
    data = [1 << k for k in range(8)] + [0xFF ^ (1 << k) for k in range(8)]
    r = run(data)
    assert r.printer.bytes == data
    falls = [t for t in range(1, len(r.out(STROBE))) if r.out(STROBE)[t - 1] and not r.out(STROBE)[t]]
    for t, byte in zip(falls, data):
        assert [r.out(D0 + k)[t] for k in range(8)] == [(byte >> k) & 1 for k in range(8)]
    assert all(r.oe(D0 + k)[-1] for k in range(8))


def test_the_times_at_clkdiv_50():
    """In clocks of 20 ns: the lines are still for 2 us before STROBE
    falls, STROBE is low for 2 us, and the lines stay for 5 us after it
    rises; a byte takes 9 us. Centronics printers ask for 0.5 us of each
    and IEEE 1284 for 0.75 us."""
    r = run(list(range(100, 130)))
    p = r.printer
    assert set(p.setup) == {100} and set(p.low) == {100} and set(p.hold) == {250}
    strobe = model.runs(r.out(STROBE))
    assert {a + b for (_, a), (_, b) in zip(strobe[1:-1:2], strobe[2:-1:2])} == {450}
    assert min(100, 100, 250) * 20 >= 750


@pytest.mark.parametrize("delay, held", [(297, True), (298, False)])
def test_how_late_busy_may_rise(delay, held):
    """BUSY is looked at 6 ticks after STROBE fell: a printer that raises
    it 297 clocks after the fall, 5.94 us, holds the next byte back, and
    one that takes 298 gets a strobe while it is busy."""
    r = run([1, 2, 3], delay=delay, work=3000)
    assert r.printer.bytes == [1, 2, 3]
    assert (r.printer.faults == []) == held


def test_a_printer_that_is_busy_for_long():
    """BUSY stays high for 10 ms after the first byte: the second waits
    all that time with its strobe not begun, and then goes."""
    r = run([0x41, 0x42], work=500000, clocks=3000)
    assert r.printer.bytes == [0x41] and r.out(STROBE)[-1] == 1 and r.e.status() & isa.ST_TX_EMPTY
    r.clock(500000, device=r.printer)
    assert r.printer.bytes == [0x41, 0x42] and r.printer.faults == []


@pytest.mark.parametrize("div", [25, 12, 2, 1])
def test_other_clocks(div):
    """At CLKDIV 25 a byte takes 4.5 us and every time is a half of the
    header's. Below CLKDIV 22 the host port, 196 clocks a byte, is the
    limit: the program then waits for each byte with the last one still
    on the lines, and every byte is right down to CLKDIV 1."""
    data = list(range(60))
    r = run(data, div=div)
    p = r.printer
    assert p.bytes == data and p.faults == []
    assert set(p.low) == {2 * div} and min(p.setup) == 2 * div and min(p.hold) >= 5 * div
    strobe = model.runs(r.out(STROBE))
    periods = [a + b for (_, a), (_, b) in zip(strobe[1:-1:2], strobe[2:-1:2])]
    assert min(periods) == 9 * div if div == 25 else min(periods[8:]) >= 9 * div


# ---- what goes wrong

def test_bytes_that_come_late():
    """The host pushes one byte, and the next 2 ms later: STROBE stays
    high and the first byte stays on the lines in between."""
    r = run([0x5A], clocks=100000)
    assert r.printer.bytes == [0x5A] and r.out(STROBE)[-1] == 1
    assert [r.out(D0 + k)[-1] for k in range(8)] == [(0x5A >> k) & 1 for k in range(8)]
    r.send(0xA5)
    r.clock(2000, device=r.printer)
    assert r.printer.bytes == [0x5A, 0xA5] and r.printer.faults == []


@pytest.mark.parametrize("at, low", [(410, 60), (450, 100), (490, 140)])
def test_a_clr_in_a_strobe(at, low):
    """CLR while STROBE is low: one tick later it is high again, so the
    strobe is 1.2 to 2.8 us where it would have been 2, the byte stays on
    the lines, and the pads still drive. The bytes after the clear arrive
    whole."""
    r = Run(SOURCE, CLKDIV=DIV)
    p = centronics.Printer(STROBE, BUSY)
    r.send(0x11)
    r.clock(at, device=p)
    assert r.out(STROBE)[-1] == 0 and p.bytes == [0x11]
    r.clr()
    r.clock(DIV + 4, device=p)
    assert r.out(STROBE)[-1] == 1 and p.low == [low] and p.faults == []
    assert [r.out(D0 + k)[-1] for k in range(8)] == [(0x11 >> k) & 1 for k in range(8)]
    r.send(0x22, 0x33)
    r.clock(2500, device=p)
    assert p.bytes == [0x11, 0x22, 0x33] and p.low[1:] == [100, 100] and all(r.oe(D0 + k)[-1] for k in range(8))


def test_it_moves_its_nine_pins_and_reads_one():
    r = run([0x00, 0xFF, 0x55])
    assert r.moved(but=[STROBE] + list(range(D0, D0 + 8))) == ""
    assert r.used() == ["JMP"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 9 words and sends 20 bytes: pin 6
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63))
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    p = centronics.Printer(STROBE, BUSY, work=40)
    r.send(*range(20))
    r.clock(20 * 600 + 2000, device=p)
    assert p.bytes == list(range(20))
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_bytes(tmp_path):
    """The eight lines and STROBE as a VCD file: sigrok's parallel
    decoder, clocked by STROBE's fall, reads the bytes."""
    data = [0x48, 0x65, 0x6C, 0x6C, 0x6F, 0x0D, 0x0A, 0x00, 0xFF]
    r = run(data + [0x00])              # the decoder writes a byte when it has the next
    names = ["stb"] + [f"d{k}" for k in range(8)]
    waves = [r.out(STROBE)] + [r.out(D0 + k) for k in range(8)]
    text = ["$timescale 20 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in names] + ["$upscope $end", "$enddefinitions $end"]
    was = [None] * 9
    for t in range(len(waves[0])):
        now = [w[t] for w in waves]
        if now != was:
            text.append(f"#{t}")
            text += [f"{v}{n}" for n, v, old in zip(names, now, was) if v != old]
            was = now
    vcd = tmp_path / "port.vcd"
    vcd.write_text("\n".join(text + [f"#{len(waves[0])}"]) + "\n")
    pins = ":".join(["clk=stb"] + [f"d{k}=d{k}" for k in range(8)])
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", f"parallel:{pins}:clock_edge=falling", "-A", "parallel=items"], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    said = [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
    assert said == [f"{byte:02x}" for byte in data], said
