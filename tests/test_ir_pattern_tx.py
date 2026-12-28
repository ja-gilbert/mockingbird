"""programs/ir_pattern_tx.s in the model. Written by Claude; see
docs/ai-use.md. The expected lines are built from the definitions of RC-5,
RC-6 and SIRC in mockingbird/irp.py and from the header's ticks."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, irp, isa, model

SOURCE = source("ir_pattern_tx")
IR = 8
SIGROK = shutil.which("sigrok-cli")


def variant(name):
    """The program for another protocol: CLKDIV and the loop's count."""
    div, loop = irp.VARIANTS[name]
    text = SOURCE
    for old, new in ((".cfg CLKDIV 234", f".cfg CLKDIV {div}"), ("SET  X, 29 ", f"SET  X, {loop} ")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def run(*frames, text=SOURCE, div=2, clocks=None, pop=False, ticks=190):
    """The program with these pushes, at a fast CLKDIV unless told. -> the
    run and what the LED does: the pad's level where it is driven."""
    r = Run(text, pop=pop, CLKDIV=div)
    for frame in frames:
        r.send(*frame)
    units = sum(frame[0] + 1 for frame in frames)
    r.clock(clocks if clocks is not None else (units * (ticks + 1) + 60) * div + 300 * len(frames))
    r.led = [o & e for o, e in zip(r.out(IR), r.oe(IR))]
    return r


def expected(units, div, ticks=190):
    """The LED, a level per clock from the first clock of the first unit:
    in a unit of burst 30 pulses of 2 ticks, 6 ticks apart, from tick 6
    on, and one more at the start of the unit after it; a unit that
    begins a byte, but the first, is 2 ticks longer."""
    out = []
    for k, unit in enumerate(units):
        n = ticks + (2 if k % 8 == 0 and k else 0)
        line = [0] * n
        shift = n - ticks                               # the fetch comes before the unit's bit is out
        if k and units[k - 1]:
            line[0:2] = [1, 1]
        if unit:
            for j in range((ticks - 10) // 6):
                line[shift + 6 + 6 * j:shift + 8 + 6 * j] = [1, 1]
        out += [level for level in line for _ in range(div)]
    if units[-1]:
        pass                                            # the last unit has no pulse after it
    return out


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 20
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 234}
    assert irp.TICKS == {"rc5": 190, "rc6": 94, "sirc": 142}


def test_the_helpers_by_hand():
    assert irp.pattern([1, 0, 1]) == [2, 0b10100000]
    assert irp.pattern([1] * 9) == [8, 0xFF, 0x80]
    # RC-5, address 5, command 53, toggle 0: 1 1 0 00101 110101
    assert irp.rc5_units(5, 53) == [0, 1, 0, 1, 1, 0, 1, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 0, 1]
    assert irp.rc5(5, 53)[:5] == [127, 0b01011010, 0b10011001, 0b01011001, 0b10010000] and len(irp.rc5(5, 53)) == 17
    assert irp.rc5_units(5, 64 + 53)[2:4] == [1, 0]             # the seventh command bit, inverted
    assert irp.rc6_units(0, 0)[:16] == [1, 1, 1, 1, 1, 1, 0, 0, 1, 0, 0, 1, 0, 1, 0, 1] and len(irp.rc6_units(0, 0)) == 52
    assert irp.rc6_units(0, 0, 1)[16:20] == [1, 1, 0, 0]
    assert irp.sirc_units(1, 0) == [1, 1, 1, 1, 0, 1, 1, 0] + [1, 0] * 11
    led = [0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 0, 1, 0, 0]
    assert irp.module(led, 3) == [1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0, 0, 0]
    assert irp.envelope(led, 3) == [(1, 2, 4), (0, 6, 6), (1, 12, 1)]


@pytest.mark.parametrize("n, seed", [(1, 0), (2, 1), (7, 2), (8, 3), (9, 4), (16, 5), (28, 6), (100, 7), (256, 8)])
def test_a_pattern_on_every_clock(n, seed):
    """Patterns of 1 to 256 units from a seed: the LED is the header's
    ticks on every clock, from the first unit to the end of the last, and
    off after it."""
    rng = random.Random(seed)
    units = [rng.randrange(2) for _ in range(n)]
    if not any(units):
        units[0] = 1
    r = run(irp.pattern(units))
    want = expected(units, 2)
    first = units.index(1)
    start = r.led.index(1) - (sum(190 + (2 if k % 8 == 0 and k else 0) for k in range(first)) + 6) * 2
    got = r.led[start:start + len(want)]
    if units[-1]:
        want = want[:len(want)]
    assert got == want
    assert not any(r.led[start + len(want):]) and not r.oe(IR)[-1]


def test_the_carrier_and_the_unit():
    """At CLKDIV 234 a period is 1404 clocks, 35.61 kHz, high for a third;
    a unit is 44460 clocks, 889.2 us; a burst of one unit is 31 pulses."""
    r = run(irp.pattern([1, 0, 1, 1, 0]), div=234)
    runs = model.runs(r.led[r.led.index(1):])
    assert runs[:4] == [(1, 468), (0, 936), (1, 468), (0, 936)]
    first = [n for level, n in runs[:62]]
    assert len(first) == 62 and first[-2:] == [468, 190 * 234 + 4 * 234] and first[-4:-2] == [468, 8 * 234]
    oe = r.oe(IR)
    starts = [t for t in range(1, len(oe)) if oe[t] != oe[t - 1]]
    assert [b - a for a, b in zip(starts, starts[1:])] == [190 * 234, 190 * 234, 2 * 190 * 234]


# ---- the three protocols

def rc5_read(units):
    """Units -> (toggle, address, command) by RC-5's definition, or None."""
    units = [0] + units if units[0] == 1 else units         # the first unit of a frame is a pause
    units = units + [0] * (28 - len(units))
    pairs = [tuple(units[at:at + 2]) for at in range(0, 28, 2)]
    if any(pair not in ((0, 1), (1, 0)) for pair in pairs):
        return None
    bits = [1 if pair == (0, 1) else 0 for pair in pairs]
    value = lambda part: sum(b << (len(part) - 1 - k) for k, b in enumerate(part))
    return bits[2], value(bits[3:8]), value(bits[8:14]) | (0 if bits[1] else 64)


@pytest.mark.parametrize("address, command, toggle", [(0, 0, 0), (31, 63, 1), (5, 53, 0), (20, 12, 1), (1, 127, 0), (16, 64, 1)])
def test_rc5_frames(address, command, toggle):
    """The bursts and pauses of the LED, in whole units, are the frame by
    RC-5's definition; every burst is 4 ticks under its units and every
    pause 4 over, and 2 ticks more where a byte is fetched."""
    r = run(irp.rc5(address, command, toggle, total=40))
    assert rc5_read(irp.units_of(r.led, 24, 380)) == (toggle, address, command)
    for level, _, clocks in irp.envelope(r.led, 24):
        over = clocks - round(clocks / 380) * 380
        assert over in ((-8, -4) if level else (8, 12)), (level, clocks)


def test_rc5_frames_one_after_the_other():
    """Three frames with their pauses pushed at once: from start to start
    128 units, 16 fetches and 3 ticks, 113.98 ms at CLKDIV 234 where a
    remote control has 113.78; the LED is off between them."""
    frames = [irp.rc5(5, 53, k % 2) for k in range(3)]
    r = Run(SOURCE, pop=False, CLKDIV=2)
    for frame in frames[:1]:
        r.send(*frame)
    host = iter(frames[1:])
    led = []
    for _ in range(3 * 130 * 190 * 2 // 1000):
        r.clock(1000)
        if not r.host.tx and len(r.e.tx) < 2:
            r.send(*next(host, []))
    led = [o & e for o, e in zip(r.out(IR), r.oe(IR))]
    bursts = [start for level, start, _ in irp.envelope(led, 24) if level]
    starts = [bursts[0]] + [b for a, b in zip(bursts, bursts[1:]) if b - a > 50 * 380]
    assert len(starts) == 3
    assert [b - a for a, b in zip(starts, starts[1:])] == [(128 * 190 + 16 * 2 + 3) * 2] * 2
    assert round((128 * 190 + 16 * 2 + 3) * 234 * 0.02 / 1000, 2) == 113.98


@pytest.mark.parametrize("address, command, toggle", [(0, 0, 0), (0x04, 0x35, 1), (0xFF, 0xFF, 0), (0x80, 0x01, 1)])
def test_rc6_frames_with_two_numbers_changed(address, command, toggle):
    """CLKDIV 236 and 13 in the loop: a unit is 94 ticks, 443.7 us. The
    LED's bursts and pauses in whole units are the frame of RC-6."""
    r = run(irp.rc6(address, command, toggle), text=variant("rc6"), ticks=94)
    want = irp.rc6_units(address, command, toggle)
    while want[-1] == 0:
        want.pop()
    assert irp.units_of(r.led, 24, 188)[:len(want)] == want
    assert round(94 * 236 * 0.02, 1) == 443.7


@pytest.mark.parametrize("command, address", [(21, 1), (0, 0), (127, 31), (18, 16)])
def test_sirc_frames_with_two_numbers_changed(command, address):
    """CLKDIV 211 and 21 in the loop: a unit is 142 ticks, 599.2 us. The
    LED's bursts and pauses in whole units are the frame of SIRC."""
    r = run(irp.sirc(command, address, total=40), text=variant("sirc"), ticks=142)
    want = irp.sirc_units(command, address)
    while want[-1] == 0:
        want.pop()
    assert irp.units_of(r.led, 24, 284)[:len(want)] == want
    assert round(142 * 211 * 0.02, 1) == 599.2


# ---- what goes wrong

def test_a_byte_that_comes_late():
    """The host pushes the count and one byte and then waits: the program
    stops at its PULL with the LED off, though the pad may still be
    driven, and goes on with the pattern when the byte comes."""
    units = [1, 0, 1, 1, 0, 1, 1, 1, 1, 1, 0, 1]
    push = irp.pattern(units)
    r = Run(SOURCE, pop=False, CLKDIV=2)
    r.send(*push[:2])
    r.clock(8 * 190 * 2 + 3000)
    led = [o & e for o, e in zip(r.out(IR), r.oe(IR))]
    assert r.e.status() & isa.ST_STALLED and r.oe(IR)[-1] == 1 and not any(led[-2000:])
    r.send(push[2])
    r.clock(5 * 190 * 2 + 600)
    led = [o & e for o, e in zip(r.out(IR), r.oe(IR))]
    assert irp.units_of(led, 24, 380)[:8] == units[:8]
    assert irp.units_of(led[8 * 190 * 2 + 3000:], 24, 380)[:4] == [1, 1, 0, 1] and not r.oe(IR)[-1]


def test_a_clr_in_a_burst():
    """CLR while the LED is on: one tick later the pad is not driven. The
    next pattern is whole."""
    r = Run(SOURCE, pop=False, CLKDIV=2)
    r.send(*irp.pattern([1] * 20))
    while not (r.out(IR) and r.out(IR)[-1] and r.oe(IR)[-1]):
        r.clock(1)
    r.clock(2000)
    while not (r.out(IR)[-1] and r.oe(IR)[-1]):
        r.clock(1)
    assert not r.host.tx
    r.clr()
    r.clock(2)
    assert r.oe(IR)[-1] == 0
    at = len(r.out(IR))
    units = [1, 1, 0, 1, 0, 0, 1]
    r.send(*irp.pattern(units))
    r.clock(8 * 190 * 2 + 600)
    led = [o & e for o, e in zip(r.out(IR), r.oe(IR))][at:]
    assert irp.units_of(led, 24, 380) == units


def test_it_moves_one_pad_and_reads_none():
    r = run(irp.rc5(5, 53, total=30))
    assert r.moved(but=[IR]) == ""
    assert r.used() == []


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 20 words and sends two frames: pin 6
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=False)
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=2)
    r.chip.start()
    at = len(r.out(IR))
    r.send(*irp.rc5(5, 53, total=30), *irp.rc5(7, 1, 1, total=30))
    r.clock(62 * 190 * 2 + 2000)
    led = [o & e for o, e in zip(r.out(IR), r.oe(IR))][at:]
    got = irp.units_of(led, 24, 380)
    assert rc5_read(got[:27]) == (0, 5, 53) and len(got) > 50
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

def decode(tmp_path, name, decoder, line, us):
    """One decoder on the module's output, every clock written as so many
    us: with 1 ns to a step sigrok takes minutes for a tenth of a second."""
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 ir ir $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{round(t * us)}", f"{now}ir"]
            was = now
    vcd = tmp_path / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{round(len(line) * us)}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder, "-A", decoder.split(":")[0]], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    return [line.split(": ", 1)[1] for line in out.stdout.splitlines()]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_rc5(tmp_path):
    """Two frames behind a receiver module that needs four periods to see
    a burst's end, written with CLKDIV 234's 4.68 us a tick. sigrok's
    ir_rc5 decoder names the toggle bit, the address and the command."""
    r = run(irp.rc5(5, 53, 0, total=60), irp.rc5(20, 12, 1, total=60))
    said = decode(tmp_path, "rc5", "ir_rc5:ir=ir:polarity=active-low", [1] * 2000 + irp.module(r.led, 48), 234 * 0.02 / 2)
    fields = [text for text in said if not text.isdigit()]
    assert fields == ["Startbit1: 1", "Startbit2: 1", "Togglebit: 0", "Address: 5 (Video cassette recorder 1)", "Command: 53 (Play)",
                      "Startbit1: 1", "Startbit2: 1", "Togglebit: 1", "Address: 20 (Compact disc player)", "Command: 12 (Standby)"], fields


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_rc6(tmp_path):
    """The same for RC-6 with CLKDIV 236 and 13 in the loop."""
    r = run(irp.rc6(0x04, 0x35, 1, free=40), irp.rc6(0x80, 0x01, 0, free=40), text=variant("rc6"), ticks=94)
    said = decode(tmp_path, "rc6", "ir_rc6:ir=ir:polarity=active-low", [1] * 2000 + irp.module(r.led, 48), 236 * 0.02 / 2)
    fields = [text for text in said if not text.isdigit()]
    assert fields == ["Synchronisation", "Startbit", "Field: 0", "Toggle: 1", "Address: 04", "Data: 35",
                      "Synchronisation", "Startbit", "Field: 0", "Toggle: 0", "Address: 80", "Data: 01"], fields
