"""programs/cec_tx.s in the model, with a CEC bus and a follower as its
device (mockingbird/cec.py). Written by Claude; see docs/ai-use.md.

But for one test the runs are at CLKDIV 15, where a tick is 15 clocks and a
millisecond 100; every time of the program is the same number of ticks as
at its own CLKDIV 7500."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, cec, isa, model

SOURCE = source("cec_tx")
CEC = 8
DIV, MS = 15, 100
BIT = 16 * DIV
SIGROK = shutil.which("sigrok-cli")


def run(*messages, address=4, pop=True, div=DIV, clocks=None, **bus):
    """The program on a bus whose follower has this address, with a host
    that pushes these messages."""
    r = Run(SOURCE, pop=pop, CLKDIV=div, idle={CEC: 1})
    r.bus = cec.Bus(CEC, address, ms=div * MS // DIV, **bus)
    for message in messages:
        r.send(*message)
    blocks = sum(len(message) // 2 for message in messages)
    r.clock(clocks if clocks is not None else (len(messages) * (140 + 30) + blocks * 162) * div + blocks * 800 + 1000, device=r.bus)
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 31
    assert prog.cfg == {"SHIFT": 0, "JMPPIN": 8, "CLKDIV": 7500}


def test_the_helpers_by_hand():
    assert cec.message(1, 4, 0x36) == [0xFF, 0x14, 0x00, 0x36]
    assert cec.message(4, 0) == [0x00, 0x40]
    assert cec.message(1, 15, 0x82, 0x10) == [0xFE, 0x1F, 0xFE, 0x82, 0x00, 0x10]
    assert cec.sent([0, 0], cec.message(1, 4, 0x36)) and not cec.sent([0, 1], cec.message(1, 4, 0x36))
    assert not cec.sent([1], cec.message(1, 4, 0x36)) and not cec.sent([0], cec.message(1, 4, 0x36))
    assert cec.sent([1, 1, 1], cec.message(1, 15, 0x82, 0x10)) and not cec.sent([1, 0], cec.message(1, 15, 0x82, 0x10))


@pytest.mark.parametrize("data", [[], [0x36], [0x82, 0x10, 0x00], [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80], list(range(240, 255))])
def test_a_message_to_one_follower(data):
    """Messages of 1 to 16 blocks to the follower: it reads the header and
    the bytes with every time inside the bus's limits, and the host pops a
    0 for every block."""
    pushed = cec.message(1, 4, *data)
    r = run(pushed)
    assert r.bus.messages == [[0x14, *data]] and r.bus.faults == [] and r.bus.cuts == []
    assert r.rx == [0] * (len(data) + 1) and cec.sent(r.rx, pushed)


@pytest.mark.parametrize("data", [[0x36], [0x82, 0x10, 0x00], list(range(100, 115))])
def test_a_message_to_all(data):
    """The address 15: nobody holds the line in the acknowledge bit, and
    with 0xFE as the control byte the message goes on. The host pops a 1
    for every block."""
    pushed = cec.message(1, 15, *data)
    r = run(pushed)
    assert r.bus.messages == [[0x1F, *data]] and r.bus.faults == [] and r.bus.cuts == []
    assert r.rx == [1] * (len(data) + 1) and cec.sent(r.rx, pushed)


def test_the_line_in_ticks():
    """Measured at CLKDIV 15: the start bit is low for 24 ticks and lasts
    30, 3.6 ms of 4.5; a 1 is low for 4 ticks of 16, 0.6 ms of 2.4; a 0 is
    low for 10; the follower makes the acknowledge bit a 0, and that bit
    lasts 17 ticks, 2.55 ms."""
    r = run(cec.message(1, 4, 0b10110010))
    runs = model.runs(r.bus.line)
    assert runs[1:3] == [(0, 24 * DIV), (1, 6 * DIV)]
    want = [0, 0, 0, 1, 0, 1, 0, 0, 0, 0] + [1, 0, 1, 1, 0, 0, 1, 0, 1, 0]
    lows = [n for level, n in runs[3:] if not level]
    assert lows == [(4 if bit else 10) * DIV for bit in want]
    assert [a + b for (_, a), (_, b) in zip(runs[3::2], runs[4::2])][:19] == [16 * DIV] * 9 + [17 * DIV] + [16 * DIV] * 9
    assert r.rx == [0, 0] and r.bus.faults == []


def test_nobody_acknowledges():
    """A message of three blocks to an address that no follower has: the
    header's acknowledge bit stays 1, the host pops a 1, and the message
    ends there, 10 bits. The program has stopped: for 60 ms the line stays
    high and the two blocks that were left stay where they are. A clear
    drops them, and the next message is sent whole."""
    pushed = cec.message(1, 9, 0x36, 0x00)
    r = run(pushed, clocks=(124 + 30 + 170) * DIV + 3000 + 60 * MS)
    assert r.rx == [1] and r.bus.messages == [[0x19]] and r.bus.faults == [] and not cec.sent(r.rx, pushed)
    assert all(r.bus.line[-60 * MS:]) and not r.oe(CEC)[-1] and len(r.e.tx) == 4
    r.clr()
    r.send(*cec.message(1, 4, 0x36))
    r.clock((140 + 30 + 340) * DIV + 2000, device=r.bus)
    assert r.bus.messages == [[0x19], [0x14, 0x36]] and r.bus.faults == []
    assert [byte for byte in r.rx if byte is not None][1:] == [0, 0]


def test_a_message_to_all_that_is_refused():
    """A follower holds the line low in the acknowledge bit of the second
    block of a message to all: the host pops 1 and 0, and the message
    ends there until a clear."""
    pushed = cec.message(1, 15, 0x82, 0x10, 0x00)
    r = run(pushed, refuse=1, clocks=(124 + 30 + 340) * DIV + 3000 + 60 * MS)
    assert r.rx == [1, 0] and r.bus.messages == [[0x1F, 0x82]] and r.bus.faults == [] and not cec.sent(r.rx, pushed)
    assert all(r.bus.line[-60 * MS:]) and len(r.bus.starts) == 1


def test_the_last_block_is_not_held_against_its_control_byte():
    """The last block of a message to nobody is not acknowledged either:
    the host pops its 1, and the program takes the next message."""
    r = run(cec.message(1, 9), cec.message(1, 4, 0x36))
    assert r.rx == [1, 0, 0] and r.bus.messages == [[0x19], [0x14, 0x36]] and r.bus.faults == []


@pytest.mark.parametrize("hold, seen", [(1.03, True), (1.02, False)])
def test_where_the_acknowledge_bit_is_read(hold, seen):
    """The line is read at tick 7, 1.05 ms into the bit, and an input is
    seen 2 clocks late: at CLKDIV 15 a follower that holds the line for
    1.03 ms is seen and one that holds it for 1.02 is not. The bus asks a
    follower for 1.3 to 1.7 ms and puts the look at 0.85 to 1.25."""
    r = run(cec.message(1, 4), hold=hold)
    assert r.rx == ([0] if seen else [1])
    assert cec.BIT[0] * MS <= 16 * DIV and 17 * DIV <= cec.BIT[1] * MS and 85 <= 7 * DIV <= 125


def test_message_after_message():
    """Three messages pushed at once. After the last bit of one the
    program lets the line go and looks 62 times before the next start
    bit: the line is high for 128 ticks after an acknowledge bit that a
    follower held, and for 134 after one that nobody held. From the end
    of that bit, 2.4 ms after it began, that is 122 ticks: 18.3 ms, where
    the bus asks 7 bit times, 16.8 ms, of an initiator that sends again."""
    messages = [cec.message(1, 4, 0x36), cec.message(1, 15, 0x82, 0x10, 0x00), cec.message(1, 4)]
    r = run(*messages)
    assert r.bus.messages == [[0x14, 0x36], [0x1F, 0x82, 0x10, 0x00], [0x14]] and r.bus.faults == [] and r.bus.cuts == []
    assert r.rx == [0, 0, 1, 1, 1, 1, 0]
    gaps = [n for level, n in model.runs(r.bus.line)[1:-1] if level and n > 20 * DIV]
    assert gaps == [128 * DIV, 134 * DIV]
    assert (134 - 12) * DIV >= 7 * 2.4 * MS


def other(*parts):
    """Another device's levels: ("high", clocks) and ("low", clocks)."""
    return [1 if kind == "high" else 0 for kind, clocks in parts for _ in range(clocks)]


@pytest.mark.parametrize("high, starts", [(1850, True), (1845, False)])
def test_the_line_has_to_be_free(high, starts):
    """Another device holds the line low until clock 3000, lets it go and
    pulls it low once more. The start bit comes if the line was high for
    1850 clocks, 18.5 ms, and not if for 1845; then the count begins
    again after the second low."""
    busy = other(("low", 3000), ("high", high), ("low", 60), ("high", 30))
    r = run(cec.message(1, 9), other=busy, clocks=len(busy) + 20)
    oe = r.oe(CEC)
    mine = [t for t in range(1, len(oe)) if oe[t] and not oe[t - 1]]
    assert mine == ([3000 + 1878] if starts else [])
    r.clock((130 + 30 + 170) * DIV, device=r.bus)
    oe = r.oe(CEC)
    mine = [t for t in range(1, len(oe)) if oe[t] and not oe[t - 1]]
    assert r.rx == [1] and (starts or mine[0] - (3000 + high + 60) in range(122 * DIV, 126 * DIV))


def test_at_its_own_clkdiv():
    """One block at CLKDIV 7500: the start bit is low for 3.6 ms of 4.5
    and a bit lasts 2.4 ms, in clocks of 20 ns."""
    r = run(cec.message(1, 4), div=7500)
    runs = model.runs(r.bus.line)
    assert runs[1:3] == [(0, 180000), (1, 45000)]
    assert [a + b for (_, a), (_, b) in zip(runs[3::2], runs[4::2])][:9] == [120000] * 9
    assert r.bus.messages == [[0x14]] and r.bus.faults == [] and r.rx == [0]


# ---- what goes wrong

@pytest.mark.parametrize("early, late", [([0xFF, 0x14, 0x00], [0x36]), ([0xFF, 0x14], [0x00, 0x36])])
def test_bytes_that_come_late(early, late):
    """The host pushes the header's two bytes, with or without the next
    control byte, and nothing more for 30 ms: the program waits with the
    line let go, and the follower gives the message up after 10 bits.
    Then the rest comes and the block is sent, to nobody; it is the last,
    so the program goes on to the next message."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV, idle={CEC: 1})
    bus = cec.Bus(CEC, 4, ms=MS)
    r.send(*early)
    r.clock((124 + 30 + 170) * DIV + 30 * MS, device=bus)
    assert bus.line[-1] == 1 and not r.oe(CEC)[-1] and r.e.status() & isa.ST_STALLED and r.rx == [0]
    r.send(*late)
    r.clock(180 * DIV + 1000, device=bus)
    assert r.rx == [0, 1] and bus.messages == [[0x14]] and bus.cuts == [10]
    lows = [n for level, n in model.runs(bus.line)[-21:] if not level]
    assert lows == [(4 if bit else 10) * DIV for bit in [0, 0, 1, 1, 0, 1, 1, 0, 1, 1]]
    r.send(*cec.message(1, 4))
    r.clock((140 + 30 + 170) * DIV + 600, device=bus)
    assert r.rx == [0, 1, 0] and bus.messages[-1] == [0x14]


def test_a_host_that_does_not_pop():
    """Two messages of ten blocks and no pop: 16 bytes fill the FIFO and
    the program waits at its PUSH in the acknowledge bit of the 17th
    block, with the line let go; nothing is lost. When the host pops, the
    program sends the next block; the follower had given the message up
    and does not acknowledge, and the program stops there."""
    first, second = list(range(1, 10)), list(range(11, 20))
    r = run(cec.message(1, 4, *first), cec.message(1, 4, *second), pop=False)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf and not r.oe(CEC)[-1]
    assert r.bus.messages == [[0x14, *first], [0x14, *second[:6]]] and r.bus.faults == []
    r.host.pop = True
    r.clock(4 * 170 * DIV + 3000, device=r.bus)
    assert r.rx == [0] * 17 + [1] and r.bus.cuts == [70] and all(r.bus.line[-170 * DIV:])


def test_a_clr_while_the_line_is_held_low():
    """CLR in a start bit: three ticks later the line is high. The next
    message waits for a free line and is whole."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV, idle={CEC: 1})
    bus = cec.Bus(CEC, 4, ms=MS)
    r.send(*cec.message(1, 4, 0x36))
    r.clock((124 + 10) * DIV + 800, device=bus)
    assert r.oe(CEC)[-1] == 1 and bus.line[-1] == 0
    r.clr()
    r.clock(3 * DIV, device=bus)
    assert r.oe(CEC)[-1] == 0 and bus.line[-1] == 1
    r.send(*cec.message(1, 4, 0x04))
    r.clock((140 + 30 + 340) * DIV + 800, device=bus)
    assert bus.messages[-1] == [0x14, 0x04] and [byte for byte in r.rx if byte is not None][-2:] == [0, 0]


def test_after_a_program_that_left_the_pad_high():
    """An earlier program drove pad 8 high and stays there. This program,
    loaded over it, lets the pad go first and then sets its level low:
    the line does not move before the start bit, the pad is never high
    and driven after the first two ticks, and the message is whole."""
    r = Run("       SETP PIN 8, 1\n       SETP DIR 8, 1\nhold:  JMP  hold", pop=True, idle={CEC: 1})
    r.clock(50)
    assert r.out(CEC)[-1] == 1 and r.oe(CEC)[-1] == 1
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    start = len(r.out(CEC))
    bus = cec.Bus(CEC, 4, ms=MS)
    r.send(*cec.message(1, 4, 0x36))
    r.clock((140 + 30 + 340) * DIV + 800, device=bus)
    out, oe = r.out(CEC), r.oe(CEC)
    assert not any(out[t] and oe[t] for t in range(start + 2 * DIV, len(out)))
    assert bus.messages == [[0x14, 0x36]] and r.rx == [0, 0] and bus.faults == []


def test_the_other_inputs_do_not_matter():
    """Every other input is high: the popped bytes are still only the
    acknowledge bits."""
    r = Run(SOURCE, pop=True, CLKDIV=DIV, idle={pin: 1 for pin in range(16) if pin not in (5, 6, 7)})
    bus = cec.Bus(CEC, 4, ms=MS)
    r.send(*cec.message(1, 4, 0x36), *cec.message(1, 15, 0x36))
    r.clock((2 * 170 + 4 * 170) * DIV + 2000, device=bus)
    assert r.rx == [0, 0, 1, 1] and bus.messages == [[0x14, 0x36], [0x1F, 0x36]]


def test_it_drives_one_pad_low_and_reads_it():
    r = run(cec.message(1, 4, 0x36))
    assert r.moved(but=[CEC]) == "" and not any(r.out(CEC))
    assert r.used() == ["IN", "JMP"]
    assert {(arg >> 3) & 0x0F for _, name, arg in r.seen if name == "IN"} == {CEC}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 6 high. With RUN = 0 this
    program is loaded over the first 31 words and sends three messages:
    pin 6 never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 6, 1"] * 63), pop=True, idle={CEC: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    bus = cec.Bus(CEC, 4, ms=MS)
    r.send(*cec.message(1, 4, 0x36), *cec.message(1, 15, 0x36), *cec.message(1, 9, 0x01))
    r.clock((3 * 170 + 5 * 170) * DIV + 3000, device=bus)
    assert bus.messages == [[0x14, 0x36], [0x1F, 0x36], [0x19]] and r.rx == [0, 0, 1, 1, 1]
    assert not any((out >> 6) & 1 for out, _ in r.chip.trace), "pin 6 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_messages(tmp_path):
    """Three messages, one acknowledged, one to nobody and one to all, a
    clock written as 10 us. sigrok's cec decoder names the frames."""
    r = run(cec.message(1, 4, 0x36), cec.message(1, 9), cec.message(1, 15, 0x82, 0x10, 0x00))
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 cec cec $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(r.bus.line):
        if now != was:
            text += [f"#{t * 10}", f"{now}cec"]
            was = now
    vcd = tmp_path / "cec.vcd"
    vcd.write_text("\n".join(text + [f"#{len(r.bus.line) * 10}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "cec:cec=cec", "-A", "cec=frames:sections:warnings"], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    said = [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
    assert said == ["14:36", "HDR: Recording_1, Playback_1 | OPC: STANDBY | R: ACK",
                    "19", "HDR: Recording_1, Recording_3 | OPC: PING | R: NACK",
                    "1f:82:10:00", "HDR: Recording_1, Broadcast | OPC: ACTIVE_SOURCE | OPS: 0x10, 0x00 | R: ACK"], said
