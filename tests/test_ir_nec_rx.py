"""Model tests for programs/ir_nec_rx.s, an infrared remote control
receiver for the NEC protocol behind a receiver module. Written by Claude,
like the program; see docs/ai-use.md.

The line is the output of a receiver module built from the protocol's
times (mockingbird/nec.py): high, and low for as long as a burst lasts.
Most runs are at CLKDIV 8, where a frame is 15,360 clocks; every time of
the program is a number of ticks, so they are the times of CLKDIV 1758
too, 219.75 times as long. One run is at CLKDIV 1758. The transmitter of
programs/ir_nec_tx.s is read too, its bursts turned into a module's
output. Where sigrok-cli is installed, its ir_nec decoder reads the same
line that the program reads.

What is not here: any other infrared protocol; a module's own filter and
gain; and no receiver module has been on the pin. The chip test is
test/test_ir_nec_rx_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, readback, source
from mockingbird import asm, isa, nec

SOURCE = source("ir_nec_rx")
IR = 0
DIV = 8
US = 1758 * 0.02 / DIV              # us of the real line per clock of these runs
SIGROK = shutil.which("sigrok-cli")
KEY = [0x04, 0xFB, 0x08, 0xF7]
FRAMES = [[0x00, 0xFF, 0xFF, 0x00], [0xFF, 0x00, 0x00, 0xFF], [0x55, 0xAA, 0xAA, 0x55], [0xA5, 0x5A, 0x3C, 0xC3], KEY,
          [0x80, 0x7F, 0x01, 0xFE]]


def received(parts, pop=True, after=6000, **kw):
    r = Run(SOURCE, pop=pop, idle={IR: 1}, CLKDIV=DIV)
    r.clock(levels={IR: nec.module(parts, US, **kw) + [1] * after})
    return r


def reads(speed, longer):
    """Six frames with a repeat code among them, at four places of the
    line against the program's tick."""
    parts = [("frame", f, 20000.0) for f in FRAMES[:3]] + [("repeat",)] + [("frame", f, 20000.0) for f in FRAMES[3:]]
    for lead in (2000.0, 2009.0, 2018.0, 2027.0):
        rx = received(parts, speed=speed, longer=longer, lead=lead).rx
        if rx[:12] + rx[16:] != sum(FRAMES, []) or rx[12:15] != [0, 0, 0] or not 0 < rx[15] <= 47:
            return False
    return True


# ---- the helpers, by hand

def test_the_module_and_the_groups_by_hand():
    """One clock is 10 us. A frame of one byte, 0x01: the leader's 900
    clocks low and 450 high, a 1 as 56 low and 169 high, seven 0s as 56
    low and 56 high, and the last burst."""
    line = nec.module([("frame", [0x01], 1000.0)], 10.0, lead=50.0)
    runs, at = [], 0
    while at < len(line):
        end = at
        while end < len(line) and line[end] == line[at]:
            end += 1
        runs.append((line[at], end - at))
        at = end
    assert runs == [(1, 5), (0, 900), (1, 450), (0, 56), (1, 169)] + [(0, 56), (1, 56)] * 7 + [(0, 56), (1, 100)]
    assert sum(not level for level in nec.module([("repeat",)], 10.0)) == 956
    assert sum(not level for level in nec.module([("bits", KEY, 9)], 10.0)) == 900 + 9 * 56
    longer = nec.module([("frame", [0x01], 1000.0)], 10.0, lead=50.0, longer=100.0)
    assert len(longer) == len(line) and sum(not level for level in longer) == sum(not level for level in line) + 10 * 10
    assert nec.groups(KEY + [0, 0, 0, 15] + [0x34, 0x12, 0xA5, 0x5A] + [0x04, 0xFB, 0x08, 0x00] + [0, 0, 0, 0] + [7]) == [
        ("frame", 0x04, 0x08), ("repeat", 15), ("extended", 0x1234, 0xA5), ("broken", [0x04, 0xFB, 0x08, 0x00]), ("broken", [0, 0, 0, 0])]
    assert nec.groups([0, 0, 0, 0x80]) == [("broken", [0, 0, 0, 0x80])] and nec.groups([0, 0, 0, 0xFF]) == [("extended", 0, 0)]


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 32
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 2, "JMPPIN": IR, "CLKDIV": 1758}


@pytest.mark.parametrize("frame", FRAMES)
def test_a_frame(frame):
    """Four bytes, the low bit of each first, and nothing else."""
    assert received([("frame", frame)]).rx == frame


def test_a_key_held_down():
    """A frame and three repeat codes, 108 ms from one to the next: the
    frame's four bytes, and for each repeat code 0, 0, 0 and what was left
    of the count of 47: the pause of 2.25 ms is 64 ticks, 32 looks."""
    r = received([("frame", KEY, 40500.0), ("repeat",), ("repeat",), ("repeat",)])
    assert r.rx == KEY + [0, 0, 0, 16] * 3
    assert nec.groups(r.rx) == [("frame", 0x04, 0x08)] + [("repeat", 16)] * 3


def test_a_16_bit_address():
    r = received([("frame", [0x34, 0x12, 0xA5, 0x5A])])
    assert nec.groups(r.rx) == [("extended", 0x1234, 0xA5)]


def test_what_the_transmitter_sends():
    """programs/ir_nec_tx.s at CLKDIV 4 sends a frame and a repeat code.
    A receiver module makes its output low from the first carrier cycle
    of a burst to the end of the last; with every tick 8.03 times as long
    here as there, this program runs at CLKDIV 32. The transmitter's
    pause in a repeat code is 2.24 ms from the end of its last carrier
    cycle, a look shorter than the 2.25 ms of the other tests."""
    tx = Run(source("ir_nec_tx"), CLKDIV=4)
    tx.send(*nec.frame(0x04, 0x08)).clock(64000, device=readback([8], 2))
    tx.send(*nec.repeat()).clock(16000, device=readback([8], 2))
    line = [1] * len(tx.out(0))
    for start, _, end in nec.bursts(tx.out(0), nec.CYCLE * 4):
        line[start:end] = [0] * (end - start)
    r = Run(SOURCE, pop=True, idle={IR: 1}, CLKDIV=32)
    r.clock(levels={IR: line + [1] * 3000})
    assert nec.groups(r.rx) == [("frame", 0x04, 0x08), ("repeat", 15)]


def test_one_frame_at_the_programs_own_rate():
    """CLKDIV 1758, 3.6 million clocks: every clock is 20 ns."""
    r = Run(SOURCE, pop=True, idle={IR: 1})
    r.clock(levels={IR: nec.module([("frame", KEY, 2000.0)], 0.02)})
    assert r.rx == KEY


# ---- how far off a remote control and a module may be

@pytest.mark.parametrize("speed", [0.85, 0.9, 1.0, 1.1, 1.15])
@pytest.mark.parametrize("longer", [-100.0, 0.0, 160.0])
def test_remote_controls_15_percent_fast_and_slow(speed, longer):
    """Every time of the remote control 15 % shorter to 15 % longer, with
    a module that makes every burst 100 us shorter, leaves it as it is, or
    makes it 160 us longer: six frames and a repeat code are read, at
    four places of the line against the program's tick. The one corner
    that is not: 15 % fast with bursts 100 us shorter."""
    assert reads(speed, longer) == ((speed, longer) != (0.85, -100.0))


@pytest.mark.parametrize("speed, longer, right", [(0.83, 0.0, False), (0.84, 0.0, True), (1.19, 0.0, True), (1.20, 0.0, False),
                                                  (1.0, -260.0, False), (1.0, -240.0, True), (1.0, 340.0, True), (1.0, 360.0, False)])
def test_the_limits(speed, longer, right):
    """With a module that leaves the bursts as they are, remote controls
    from 16 % fast to 19 % slow are read, and one 17 % fast or 20 % slow
    is not. At the protocol's own speed a module may cut 240 us off every
    burst or add 340 us; with 260 or 360 us the frames are not read."""
    assert reads(speed, longer) == right


def with_leader(us, lead):
    """KEY's frame with a leader of so many us -> is it read."""
    rest = [nec.PAUSE]
    for byte in KEY:
        for n in range(8):
            rest += [nec.MARK, (nec.ONE if byte >> n & 1 else nec.ZERO) - nec.MARK]
    return received([("raw", [us] + rest + [nec.MARK, 40000.0])], lead=lead).rx == KEY


def test_how_long_a_leader_is():
    """A first burst of 2015 us is a leader wherever it lies against the
    program's tick, eight places 4.4 us apart, and the frame is read. One
    of 1945 us never is, and nothing is pushed."""
    assert all(with_leader(2015.0, 2000.0 + 4.4 * k) for k in range(8))
    assert not any(with_leader(1945.0, 2000.0 + 4.4 * k) for k in range(8))
    assert received([("raw", [1945.0, nec.PAUSE, nec.MARK, 40000.0])]).rx == []


# ---- what is not a frame

def test_bursts_that_are_no_leader_are_passed_over():
    """Six bursts of 560 us and a burst of 1.8 ms: no byte, before a
    frame, after it and after a repeat code. The frames around them are
    read."""
    noise = ("raw", [560.0, 560.0] * 6 + [1800.0, 5000.0])
    r = received([noise, ("frame", KEY), noise, ("repeat",), noise, ("frame", [0xA5, 0x5A, 0x3C, 0xC3])])
    assert r.rx == KEY + [0, 0, 0, 16] + [0xA5, 0x5A, 0x3C, 0xC3]


@pytest.mark.parametrize("us", [1500.0, 2500.0, 2900.0])
def test_a_long_burst_inside_a_frame(us):
    """The tenth burst of a frame lasts 1.5, 2.5 or 2.9 ms: too long for
    a bit's and too short for a leader's, which is told 0.9 ms into the
    burst and has to last 2 ms more. The frame is broken off there and
    its group filled. The bursts of its other bits are no leaders and are
    passed over, and the next frame is read."""
    spoilt = [nec.LEADER, nec.PAUSE]
    for n in range(32):
        spoilt += [us if n == 9 else nec.MARK, (nec.ONE if KEY[n // 8] >> n % 8 & 1 else nec.ZERO) - nec.MARK]
    r = received([("raw", spoilt + [nec.MARK, 40000.0]), ("frame", [0xA5, 0x5A, 0x3C, 0xC3])])
    assert nec.groups(r.rx) == [("broken", [0x04, 0x80, 0, 0]), ("frame", 0xA5, 0x3C)]


def test_a_leader_with_nothing_after_it():
    """A burst of 9 ms and then nothing is a frame that broke off before
    its first bit: when the next leader comes, four bytes of 0. The frame
    of that leader is read."""
    r = received([("raw", [9000.0, 30000.0])], after=0)
    assert r.rx == []
    r.clock(levels={IR: nec.module([("frame", KEY)], US) + [1] * 6000})
    assert nec.groups(r.rx) == [("broken", [0, 0, 0, 0]), ("frame", 0x04, 0x08)]


def broken(frame, bursts):
    """What the program makes of a frame's leader and its first so many
    bursts, from the definition. A bit is told by when the next burst
    comes, so the last burst's bit is read as a 1, the long pause. Whole
    bytes; the bits of the byte it broke off in, which are in the top of
    the byte; 0 for the rest."""
    bits = [frame[n // 8] >> n % 8 & 1 for n in range(bursts - 1)] + [1]
    group = []
    for at in range(0, len(bits), 8):
        part = bits[at:at + 8]
        group.append(sum(bit << (8 - len(part) + n) for n, bit in enumerate(part)))
    return group + [0] * (4 - len(group))


def test_the_broken_frame_by_hand():
    assert broken(KEY, 1) == [0x80, 0, 0, 0] and broken(KEY, 3) == [0x80, 0, 0, 0] and broken(KEY, 4) == [0xC0, 0, 0, 0]
    assert broken(KEY, 8) == [0x84, 0, 0, 0] and broken(KEY, 9) == [0x04, 0x80, 0, 0] and broken(KEY, 32) == KEY
    assert broken([0xFF, 0x00, 0x80, 0x7F], 32) == [0xFF, 0x00, 0x80, 0xFF]


@pytest.mark.parametrize("bursts", [1, 3, 8, 9, 12, 16, 17, 20, 24, 25, 31])
def test_a_frame_that_breaks_off(bursts):
    """The remote control is covered after so many bursts. The whole
    bytes have been pushed; the rest waits until the next burst comes,
    the leader of the next frame. Then the group of four is filled: the
    bits of the byte it broke off in, and 0 for the rest. The next frame
    is read, and the host takes no broken group for a frame or a repeat
    code."""
    group = broken(KEY, bursts)
    r = received([("bits", KEY, bursts)], after=0)
    assert r.rx == group[:(bursts - 1) // 8]
    r.clock(levels={IR: nec.module([("frame", [0xA5, 0x5A, 0x3C, 0xC3])], US) + [1] * 6000})
    assert r.rx == group + [0xA5, 0x5A, 0x3C, 0xC3]
    assert nec.groups(r.rx) == [("broken", group), ("frame", 0xA5, 0x3C)]


def test_a_frame_without_its_last_burst():
    """All 32 bursts of the bits and no last burst: the last bit is read
    as a 1, and the fourth byte is pushed when the next leader comes. A
    frame whose last bit is a 1 is whole, as it was sent; one whose last
    bit is a 0 fails the host's check."""
    r = received([("bits", KEY, 32), ("frame", [0xFF, 0x00, 0x80, 0x7F], 20000.0), ("bits", [0xFF, 0x00, 0x80, 0x7F], 32), ("frame", KEY)])
    assert nec.groups(r.rx) == [("frame", 0x04, 0x08), ("frame", 0xFF, 0x80), ("broken", [0xFF, 0x00, 0x80, 0xFF]), ("frame", 0x04, 0x08)]


def test_a_host_that_does_not_pop_keeps_the_count_of_four():
    """Four frames, two repeat codes and two more frames, and a host that
    does not pop. The four frames fill the FIFO; the program waits at a
    PUSH of the first repeat code and RX_OVF stays clear. When the host
    pops, what follows the sixteen bytes is still in groups of four, and
    none is a frame that was not sent."""
    parts = [("frame", f, 20000.0) for f in FRAMES[:4]] + [("repeat",), ("repeat",)] + [("frame", f, 20000.0) for f in FRAMES[4:]]
    r = received(parts, pop=False)
    assert r.rx == [] and not r.e.rx_ovf
    r.host.pop = True
    r.clock(levels={IR: nec.module([("frame", KEY), ("frame", KEY)], US) + [1] * 6000})
    assert r.rx[:16] == sum(FRAMES[:4], [])
    assert len(r.rx) % 4 == 0 and not r.e.rx_ovf
    found = nec.groups(r.rx[16:])
    assert found[0][0] == "repeat" and found[-1] == ("frame", 0x04, 0x08)
    assert all(group[0] in ("broken", "repeat") or group == ("frame", 0x04, 0x08) for group in found)


def test_a_full_fifo_and_a_frame():
    """Five frames and a host that does not pop: the program waits at the
    PUSH of the fifth frame's first byte, and RX_OVF stays clear. The
    rest of that frame goes by. When the host pops, the byte comes as a
    group of its own, filled when the next leader comes, and the frame
    behind that leader is read."""
    r = received([("frame", f, 20000.0) for f in FRAMES[:5]], pop=False)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf
    r.host.pop = True
    r.clock(levels={IR: nec.module([("frame", KEY)], US) + [1] * 6000})
    assert not r.e.rx_ovf and r.rx[:16] == sum(FRAMES[:4], [])
    assert nec.groups(r.rx[16:]) == [("broken", [FRAMES[4][0], 0x80, 0, 0]), ("frame", 0x04, 0x08)]


def test_a_full_fifo_and_a_frame_that_breaks_off():
    """Three frames and a repeat code fill the FIFO. Then a frame breaks
    off after five bursts, and at the next leader the program waits at
    the PUSH that fills its group: RX_OVF stays clear. That leader's
    frame goes by. When the host pops, the group is whole, and the next
    frame is read."""
    parts = [("frame", f, 20000.0) for f in FRAMES[:3]] + [("repeat",), ("bits", KEY, 5), ("frame", KEY)]
    r = received(parts, pop=False)
    assert len(r.e.rx) == 16 and not r.e.rx_ovf
    r.host.pop = True
    r.clock(levels={IR: nec.module([("frame", [0xA5, 0x5A, 0x3C, 0xC3])], US) + [1] * 6000})
    assert not r.e.rx_ovf and r.rx[:16] == sum(FRAMES[:3], []) + [0, 0, 0, 16]
    found = nec.groups(r.rx[16:])
    assert found[0] == ("broken", broken(KEY, 5)) and found[-1] == ("frame", 0xA5, 0x3C)
    assert len(r.rx) % 4 == 0 and all(group[0] == "broken" for group in found[1:-1])
    print(found)


def test_a_late_host_gets_no_repeat_code_that_nobody_sent():
    """The FIFO has room for three bytes of a frame, so the program waits
    with the fourth. The host pops at some place of a later frame, inside a
    burst or not: the rest of that frame is not taken for a repeat code."""
    for wait in range(0, 6000, 291):
        r = received([("frame", f, 20000.0) for f in FRAMES[:4]], pop=False, after=100)
        for _ in range(3):
            r.e.pop()
        r.clock(levels={IR: nec.module([("frame", KEY, 20000.0)], US) + [1] * 500})
        assert len(r.e.rx) == isa.FIFO_DEPTH
        late = nec.module([("frame", KEY, 40000.0)], US) + [1] * 6000
        cut = len(late) // 8 + wait
        r.clock(levels={IR: late[:cut]})
        r.host.pop = True
        r.clock(levels={IR: late[cut:]})
        assert ("repeat",) not in [group[:1] for group in nec.groups(r.rx[13:])], f"popped after {cut} clocks: {r.rx[13:]}"


def test_a_clr_in_the_middle_of_a_frame():
    """CLR after 20 bursts of a frame, two of its bytes pushed: the bits
    of the third are gone, and the next frame is read from its leader."""
    r = received([("bits", KEY, 20)], after=0)
    assert r.rx == KEY[:2]
    r.clr()
    r.clock(levels={IR: nec.module([("frame", [0xA5, 0x5A, 0x3C, 0xC3])], US) + [1] * 6000})
    assert r.rx == KEY[:2] + [0xA5, 0x5A, 0x3C, 0xC3]


def test_it_moves_no_pin_and_reads_one():
    r = received([("frame", KEY), ("repeat",)])
    assert r.moved() == ""
    assert r.used() == ["IN", "JMP", "WAIT"]
    assert {arg & 0x0F for _, name, arg in r.seen if name == "WAIT"} == {IR}


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 32 words and reads a frame, a repeat
    code and a broken frame: pin 3 never moves, so no word past the
    program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={IR: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    r.clock(levels={IR: nec.module([("frame", KEY), ("repeat",), ("bits", KEY, 12), ("frame", KEY)], US) + [1] * 6000})
    assert [found[0] for found in nec.groups(r.rx)] == ["frame", "repeat", "broken", "frame"]
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok, on the line the program reads

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_same_line(tmp_path):
    """The module's output for a frame and a repeat code, a clock 20 us
    in the file. sigrok's ir_nec decoder names the leader, the four bytes
    and the repeat code; the program reads the same line."""
    parts = [("frame", KEY, 40500.0), ("repeat",)]
    line = nec.module(parts, 20.0)
    text, was = ["$timescale 1 us $end", "$scope module pins $end", "$var wire 1 ir ir $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(line):
        if now != was:
            text += [f"#{t * 20}", f"{now}ir"]
            was = now
    vcd = tmp_path / "ir.vcd"
    vcd.write_text("\n".join(text + [f"#{len(line) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ir_nec:ir=ir"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert [text for text in said if text not in ("0", "1")] == [
        "AGC pulse", "Long pause", "Leader code", "Address: 0x04", "Address#: 0xFB", "Command: 0x08", "Command#: 0xF7", "Stop bit",
        "Unknown device: Unknown", "AGC pulse", "Short pause", "Stop bit", "Repeat code"], said
    assert nec.groups(received(parts).rx) == [("frame", 0x04, 0x08), ("repeat", 16)]
