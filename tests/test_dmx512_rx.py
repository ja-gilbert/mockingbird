"""programs/dmx512_rx.s in the model: one DMX512 frame for every two bytes
of the host, from a break to the next; the second byte, taken at that next
break, is the mark of the frame's end.
Written by Claude; see docs/ai-use.md."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, framed, isa

SOURCE = source("dmx512_rx")
RX = 1
DIV = 4                                 # the program's CLKDIV is 25
BIT = 8 * DIV
OVER = isa.ST_TX_EMPTY                  # the host's second byte is taken: the frame is over
SIGROK = shutil.which("sigrok-cli")


def slots(n, seed=0):
    rng = random.Random(seed)
    return [rng.randrange(256) for _ in range(n)]


def run(parts, go=True, pop=True, div=DIV, bit=None):
    r = Run(SOURCE, pop=pop, idle={RX: 1}, CLKDIV=div)
    if go:
        r.send(*framed.GO)
    r.clock(levels={RX: framed.line(parts, bit or 8 * div)})
    return r


def end(bit=BIT):
    """A break after the last frame, and the line high again."""
    return [("low", 22 * bit), ("high", 40 * bit)]


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 15
    assert prog.cfg == {"SHIFT": 2, "JMPPIN": 1, "CLKDIV": 25}


def test_the_line_by_hand():
    """One slot of 0x05 at 4 clocks a bit, two stop bits and 3 clocks of
    mark; and a frame's parts."""
    assert framed.line([("high", 2), ("bytes", [0x05], 3), ("low", 2)], 4) == (
        [1, 1] + [0] * 4 + [1] * 4 + [0] * 4 + [1] * 4 + [0] * 20 + [1] * 8 + [1] * 3 + [0, 0])
    assert framed.dmx_line([7, 8], 4) == [("low", 88), ("high", 8), ("bytes", [0, 7, 8], 0)]


@pytest.mark.parametrize("n", [0, 1, 2, 15, 16, 17, 24, 512])
def test_a_frame(n):
    """The start code and n slots, the break of the next frame, and the
    host popping. What it has popped is the frame, and its TX FIFO is
    empty: the mark that the frame is whole."""
    data = slots(n, n)
    r = run([("high", 300)] + framed.dmx_line(data, BIT) + end())
    assert r.rx == [0, *data]
    assert r.e.status() & OVER and not r.e.rx_ovf


def test_one_frame_at_the_programs_own_rate():
    """CLKDIV 25, 200 clocks a bit, 250 kbaud: a start code of 0x17 and 24
    slots."""
    data = slots(24, 3)
    r = run([("high", 2000)] + framed.dmx_line(data, 200, start_code=0x17) + end(200), div=25)
    assert r.rx == [0x17, *data] and r.e.status() & OVER


def test_without_a_go_nothing_is_read():
    r = run([("high", 300)] + framed.dmx_line(slots(5), BIT) + end(), go=False)
    assert r.rx == [] and not r.e.rx


def test_a_go_in_the_middle_of_a_frame_waits_for_the_next_break():
    """The go comes while a frame of 0x00 and 0x01 slots is on the line,
    whose lows are the longest that slots have: 36 us. None is taken for
    a break; the frame after it is read."""
    first, second = [0x00, 0x01, 0x80, 0x00] * 20, slots(9, 5)
    for late in range(0, 11 * BIT, 7):
        r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
        levels = framed.line([("high", 300)] + framed.dmx_line(first, BIT) + framed.dmx_line(second, BIT) + end(), BIT)
        r.clock(levels={RX: levels[:2000 + late]})
        r.send(*framed.GO)
        r.clock(levels={RX: levels[2000 + late:]})
        assert r.rx == [0, *second], late
        assert r.e.status() & OVER


def host(levels, poll, div=25):
    """A host that pops all the time, looks at the status every poll
    clocks and pushes its next two bytes when the TX FIFO is empty -> the
    frames."""
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=div)
    r.send(*framed.GO)
    got, since, armed = [], 0, False
    for k in range(0, len(levels), poll):
        r.clock(levels={RX: levels[k:k + poll]})
        if not armed:
            armed = not r.host.tx       # both bytes are pushed
        elif r.e.status() & OVER:
            got.append(r.rx[since:])
            since, armed = len(r.rx), False
            r.send(*framed.GO)
    assert not r.e.rx_ovf
    return got


@pytest.mark.parametrize("break_bits, every", [(22, True), (20, False)])
def test_frame_after_frame(break_bits, every):
    """The program's own rate, and a host that looks at the status every
    196 clocks, as fast as its port goes, and pushes its next two bytes
    when it sees the TX FIFO empty. With the shortest break, 88 us, it
    gets every frame. With breaks of 80 us, which no transmitter may
    send, its bytes are too late for the 40 us and it gets every other
    frame, whole."""
    frames = [slots(n, n) for n in (5, 30, 1, 12, 7, 3)]
    parts = [("high", 2000)]
    for data in frames:
        parts += framed.dmx_line(data, 200, break_bits=break_bits)
    got = host(framed.line(parts + end(200), 200), 196)
    assert got == [[0, *data] for data in (frames if every else frames[::2])]


@pytest.mark.parametrize("bits, caught", [(2, True), (3, False)])
def test_how_soon_the_bytes_have_to_come_in_the_shortest_break(bits, caught):
    """The shortest break is 88 us, 22 bits. For the program the frame
    before it is over 9.5 bits into it. Bytes that are in the FIFO 2 bits
    later, 8 us, find 40 us of break left and the frame is read; one bit
    more and what is left is too short: the program waits for the next
    break."""
    first, second, third = slots(3, 1), slots(4, 2), slots(5, 3)
    levels = framed.line([("high", 300)] + framed.dmx_line(first, BIT) + framed.dmx_line(second, BIT)
                         + framed.dmx_line(third, BIT) + end(), BIT)
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.e.push(1)
    r.e.push(1)
    t = next(k for k in range(len(levels)) if r.clock(levels={RX: levels[k:k + 1]}).e.status() & OVER and k > 400)
    began = 300 + (22 + 2 + 4 * 11) * BIT
    assert 9.5 * BIT <= t - began <= 9.5 * BIT + 3 * DIV + 4 and r.rx == [0, *first]
    r.clock(levels={RX: levels[t + 1:t + 1 + bits * BIT]})
    r.e.push(1)
    r.e.push(1)
    r.clock(levels={RX: levels[t + 1 + bits * BIT:]})
    assert r.rx[len(first) + 1:] == ([0, *second] if caught else [0, *third])


# ---- the limits, measured and pinned from both sides

WORST = [0x00, 0xFF, 0x00, 0x01, 0x80, 0xFE, 0x7F, 0x55, 0xAA, 0x00, 0xFF, 0xFF, 0x00, 0x00]


def reads(bit, lead, between=0):
    r = run([("high", lead)] + framed.dmx_line(WORST, bit, between=between) + end(bit), div=25, bit=bit)
    return r.rx == [0, *WORST]


@pytest.mark.parametrize("bit, right", [(188, False), (189, True), (196, True), (204, True), (208, True), (209, False)])
def test_how_fast_and_slow_a_transmitter_may_be(bit, right):
    """The program's bit is 200 clocks. A transmitter's may be 189 to 208,
    5.8 % fast to 3.8 % slow, at every place of its edges between the
    program's ticks and with slots back to back or apart; one clock
    outside either end, slots are lost at some place. DMX512 allows a
    transmitter 2 %: 196 to 204."""
    got = [reads(bit, 1000 + a, between) for a in range(0, 50, 3) for between in (0, 7 * bit + 3)]
    assert all(got) if right else not all(got)


def low_is_a_break(clocks, a):
    r = run([("high", 300 + a), ("low", clocks), ("high", 2 * BIT), ("bytes", [0x55, 1, 2, 3]), ("high", 20 * BIT)] + end())
    return r.rx[:4] == [0x55, 1, 2, 3]


def test_how_long_a_break_is():
    """A low of 40.5 us is a break wherever it begins; one of 40 us never
    is. The longest low in a slot is 36 us, 36.7 from a transmitter that
    is 2 % slow."""
    assert all(low_is_a_break(324, a) for a in range(2 * DIV))
    assert not any(low_is_a_break(320, a) for a in range(2 * DIV))
    assert not any(low_is_a_break(9 * BIT * 102 // 100 + 1, a) for a in range(2 * DIV))


def test_the_mark_after_the_break():
    """A mark of one tick, 0.5 us, is enough; a receiver has to take 4 us.
    And one of a second, here 2000 bits."""
    data = [9, 8, 7]
    for mark in (DIV, 2 * BIT, 2000 * BIT):
        for a in range(2 * DIV):
            r = run([("high", 300 + a), ("low", 22 * BIT), ("high", mark), ("bytes", [0, *data]), ("high", 5 * BIT)] + end())
            assert r.rx == [0, *data], (mark, a)


def test_slots_far_apart():
    """Up to a second of mark may lie between two slots; here 300 bits."""
    data = slots(6, 9)
    r = run([("high", 300)] + framed.dmx_line(data, BIT, between=300 * BIT) + end())
    assert r.rx == [0, *data]


# ---- what goes wrong

def test_a_slot_without_its_stop_bit_ends_the_frame():
    """The third slot's stop bits are low for a bit time, a fault on the
    line. For the program that is the end of the frame: the host gets the
    two slots before it, and the rest of that frame is passed over,
    because no low in it lasts 40 us."""
    data, more = [0x11, 0x22, 0x33, 0x44, 0x55], slots(4, 4)
    levels = framed.line([("high", 300)] + framed.dmx_line(data, BIT), BIT)
    at = 300 + (22 + 2 + 2 * 11 + 9) * BIT          # the first stop bit of the third slot, the 0x22
    levels[at:at + BIT] = [0] * BIT
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.send(*framed.GO)
    r.clock(levels={RX: levels + [1] * 400})
    assert r.rx == [0, 0x11] and r.e.status() & OVER
    r.send(*framed.GO)
    r.clock(levels={RX: framed.line(framed.dmx_line(more, BIT) + end(), BIT)})
    assert r.rx == [0, 0x11, 0, *more]


def test_the_second_byte_may_come_late():
    """The host pushes one byte only. The frame is read, and at its end
    the program waits for the second byte while the next frame goes by.
    When the byte comes it is the mark and no more: nothing is read until
    two more are pushed."""
    first, second, third = slots(4, 1), slots(5, 2), slots(6, 3)
    one = framed.line([("high", 300)] + framed.dmx_line(first, BIT) + framed.dmx_line(second, BIT), BIT)
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.e.push(1)
    r.clock(levels={RX: one[:-20 * BIT]})
    assert r.rx == [0, *first] and r.e.status() & OVER, "the TX FIFO is empty, and that says nothing yet"
    r.e.push(1)
    r.clock(levels={RX: one[-20 * BIT:] + framed.line(framed.dmx_line(third, BIT) + end(), BIT)})
    assert r.rx == [0, *first] and r.e.status() & OVER
    r.send(*framed.GO)
    r.clock(levels={RX: framed.line([("high", 900)] + framed.dmx_line(second, BIT) + end(), BIT)})
    assert r.rx == [0, *first, 0, *second]


def test_a_host_that_does_not_pop():
    """20 slots and no pop: the first 16 bytes are in the FIFO, the rest
    are dropped with RX_OVF set, and the frame's end is still marked. The
    next frame is read from its start."""
    data, more = slots(20, 7), slots(3, 8)
    r = run([("high", 300)] + framed.dmx_line(data, BIT) + end(), pop=False)
    assert list(r.e.rx) == [0, *data][:16] and r.e.rx_ovf and r.e.status() & OVER
    r.host.pop = True
    r.send(*framed.GO)
    r.clock(levels={RX: framed.line([("high", 3000)] + framed.dmx_line(more, BIT) + end(), BIT)})
    assert r.rx == [0, *data][:16] + [0, *more]


def test_a_clr_in_the_middle_of_a_frame():
    """CLR in the eighth slot: the bits of that slot are gone, and a byte
    that the host had not popped yet. The program is at its start, waits
    for two bytes, and reads the next frame from its break."""
    data, more = slots(12, 1), slots(5, 2)
    levels = framed.line([("high", 300)] + framed.dmx_line(data, BIT) + framed.dmx_line(more, BIT) + end(), BIT)
    cut = 300 + (22 + 2 + 7 * 11 + 5) * BIT
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=DIV)
    r.send(*framed.GO)
    r.clock(levels={RX: levels[:cut]})
    before = list(r.rx)
    assert before in ([0, *data[:5]], [0, *data[:6]])
    r.clr()
    r.e.push(1)
    r.e.push(1)
    r.clock(levels={RX: levels[cut:]})
    assert [byte for byte in r.rx if byte is not None] == before + [0, *more]       # None: a pop that found the FIFO cleared


def test_it_moves_no_pin_and_reads_one():
    r = run([("high", 300)] + framed.dmx_line(slots(5), BIT) + end())
    assert r.moved() == ""
    assert r.used() == ["IN", "JMP", "WAIT"]
    assert {arg & 0x0F for _, name, arg in r.seen if name == "WAIT"} == {RX}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 15 words and reads two frames: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={RX: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    r.e.push(1)
    r.e.push(1)
    a, b = slots(4, 1), slots(6, 2)
    r.clock(levels={RX: framed.line([("high", 300)] + framed.dmx_line(a, BIT) + [("low", 22 * BIT), ("high", 900)], BIT)})
    r.e.push(1)
    r.e.push(1)
    r.clock(levels={RX: framed.line(framed.dmx_line(b, BIT) + end(), BIT)})
    assert r.rx == [0, *a, 0, *b]
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- the transmitter of row 21, and sigrok

def test_what_the_transmitter_sends():
    """programs/uart_tx_frames.s sends a frame of 30 slots and the break
    of a second, both at CLKDIV 25, and its pad is this program's line."""
    data = slots(30, 30)
    t = Run(source("uart_tx_frames"), CLKDIV=25)
    t.send(*framed.dmx(data), *framed.brk(25))
    t.clock((33 * 11 + 120) * 200)
    sent = t.out(0)
    sent = [1] * 500 + sent[sent.index(1):]
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=25)
    r.send(*framed.GO)
    r.clock(levels={RX: sent})
    assert r.rx == [0, *data] and r.e.status() & OVER


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_same_line(tmp_path):
    """A frame of 12 slots with a bit time of mark between them, 20 ns a
    clock. sigrok's dmx512 decoder names the break, the mark after it,
    the start code and the twelve channels; the program reads the same
    line."""
    data = slots(12, 12)
    levels = framed.line([("high", 2000)] + framed.dmx_line(data, 200, break_bits=25, mark_bits=3, between=200) + end(200), 200)
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 rx rx $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(levels):
        if now != was:
            text += [f"#{t * 20}", f"{now}rx"]
            was = now
    vcd = tmp_path / "line.vcd"
    vcd.write_text("\n".join(text + [f"#{len(levels) * 20}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "dmx512:dmx=rx", "-A", "dmx512"], capture_output=True, text=True, timeout=120)
    assert out.stderr == "", out.stderr
    said = [line.split(": ", 1)[1] for line in out.stdout.splitlines()]
    said = [text for text in said if text not in ("0", "1", "Start bit", "Stop bit", "Interframe")]
    want = ["Break", "MAB", "Start code", "0 / 0x0"] + [text for k, b in enumerate(data) for text in (f"Channel {k + 1}", f"{b} / {hex(b)}")]
    assert said[:len(want)] == want, said[:12]
    r = Run(SOURCE, pop=True, idle={RX: 1}, CLKDIV=25)
    r.send(*framed.GO)
    r.clock(levels={RX: levels})
    assert r.rx == [0, *data]
