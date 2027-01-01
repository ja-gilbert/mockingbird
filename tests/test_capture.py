"""programs/capture.s in the model: the lengths of a line's low and high
phases as bytes, with a SENT sensor, a radio control receiver and a square
wave as its lines (mockingbird/capture.py). Where sigrok-cli is installed,
its pwm decoder measures the same line. Written by Claude; see
docs/ai-use.md."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, capture, isa

SOURCE = source("capture")
SIG = 0
DIV = 19                                # the program's own CLKDIV: a look is 38 clocks
SIGROK = shutil.which("sigrok-cli")


def phases(lengths, lead=300, first=0):
    """Phases of the given lengths in clocks, the first one low, after
    lead clocks of high -> levels by clock; the last level stays."""
    out, level = [1] * lead, first
    for n in lengths:
        out += [level] * n
        level ^= 1
    return out + [level] * 400


def run(levels, div=DIV, pop=True, more=1500):
    r = Run(SOURCE, pop=pop, CLKDIV=div, idle={SIG: 1})
    r.clock(len(levels) + more, levels={SIG: levels})
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 15
    assert prog.cfg == {"JMPPIN": 0, "CLKDIV": 19}


def test_the_helpers_by_hand():
    """A count of n is 2n + 5 ticks, and 255 is no time at all; a period
    is a low and a high. The checksum of the standard's example nibbles
    is built here by long division, bit by bit, and has to agree with the
    table."""
    assert capture.ticks(0) == 5 and capture.ticks(100) == 205 and capture.ticks(255) is None
    assert capture.phases([10, 20, 30, 255, 7]) == [(25, 45), (65, None)]
    assert capture.periods([10, 20, 30, 255, 7]) == [70, None]

    def by_bits(nibbles):
        crc = 5
        for nibble in [*nibbles, 0]:
            for k in (3, 2, 1, 0):
                top = crc >> 3
                crc = ((crc << 1) & 15) | ((nibble >> k) & 1)
                if top:
                    crc ^= 0b1101
        return crc

    rng = random.Random(4)
    for _ in range(200):
        nibbles = [rng.randrange(16) for _ in range(rng.randrange(1, 7))]
        assert capture.sent_crc(nibbles) == by_bits(nibbles), nibbles
    assert capture.sent_pulses(2, [1, 15]) == [56, 14, 13, 27, 12 + capture.sent_crc([1, 15])]
    assert capture.line([20], 10, lead=3, tail=2) == [1] * 3 + [0] * 50 + [1] * 150 + [0] * 50 + [1] * 2
    assert capture.square(10, 4, 2, lead=1) == [1] + ([0] * 6 + [1] * 4) * 2 + [0] * 200


@pytest.mark.parametrize("offset", range(0, 38, 3))
def test_every_length_of_a_phase(offset):
    """High and low phases from 5 to 513 ticks, in steps that are not a
    whole number of looks, with the first edge at 13 places of a look:
    each byte gives its phase to 2 ticks, and a low and a high together
    give the period to 2 ticks."""
    lengths = [300 + offset]
    for clocks in range(96, 9750, 131):
        lengths += [clocks, clocks + 11]
    r = run(phases(lengths))
    assert len(r.rx) == len(lengths) and not r.e.rx_ovf
    for count, clocks in zip(r.rx[1:], lengths[1:]):
        assert abs(capture.ticks(count) * DIV - clocks) < 2 * DIV, (count, clocks)
    for period, a, b in zip(capture.periods(r.rx[1:]), lengths[1::2], lengths[2::2]):
        assert abs(period * DIV - a - b) < 2 * DIV, (period, a, b)


def test_a_phase_too_long_to_count():
    """A phase of up to 513 ticks has a count, wherever its edges fall
    and also as the first after the start. From 515 ticks on the byte is
    255, for a low and for a high phase and however long it lasts, and
    the bytes after it are in step."""
    for ticks, counted in ((513, True), (515, False), (5000, False)):
        for first in (0, 1):
            for offset in range(0, 38, 7):
                r = run(phases([400 + offset] * first + [ticks * DIV, 800, ticks * DIV, 1200, 600]))
                flat = [capture.ticks(count) for count in r.rx]
                assert len(flat) == 5 + first
                for at in (first, first + 2):
                    assert (abs(flat[at] - ticks) <= 2) if counted else (flat[at] is None), (ticks, first, r.rx)
                assert abs(flat[first + 1] * DIV - 800) < 2 * DIV and abs(flat[first + 3] * DIV - 1200) < 2 * DIV


@pytest.mark.parametrize("first", [0, 1])
def test_the_phase_after_one_too_long_to_count(first):
    """After a low and after a high phase of 600 ticks the program has
    waited for the edge and not looked for it. The phase that follows is
    still timed to 2 ticks, for lengths across two looks and wherever its
    edges fall."""
    for clocks in range(700, 780, 9):
        for offset in range(0, 38, 2):
            r = run(phases([300] * first + [600 * DIV + offset, clocks, 500, 500]))
            got = capture.ticks(r.rx[first + 1])
            assert r.rx[first] == 255 and abs(got * DIV - clocks) < 2 * DIV, (clocks, offset, r.rx)


def test_the_shortest_phase():
    """Phases of 86 clocks, 4.5 ticks, one after the other are all seen
    wherever the first edge falls. Of phases of 76 clocks some are
    missed, and then a byte is two phases and the one between."""
    for offset in range(38):
        r = run(phases([300 + offset, 86, 86, 86, 86, 300]))
        assert len(r.rx) == 6, (offset, r.rx)
    missed = [offset for offset in range(38) if len(run(phases([300 + offset, 76, 76, 76, 76, 300])).rx) != 6]
    assert missed, "phases of 4 ticks were all seen: the header says too little"


def test_a_row_of_short_phases():
    """From 5 ticks a phase, a row of any length is counted: 300 phases of
    95 clocks, wherever the first edge falls. A shorter phase sets the
    program back by what it lacks of 5 ticks: six of 86 clocks in a row
    are all seen and three of 76, and of seven and of four some are not.
    A longer phase gives the time back: after four of 86 clocks one of
    7 ticks, twelve times over, and all are seen. What is counted here is
    every PUSH, so the host's pops play no part."""
    def pushes(lengths, offset):
        r = run(phases([300 + offset, *lengths, 300]), pop=False)
        return sum(name == "PUSH" for _, name, _ in r.seen) - 2

    for offset in range(38):
        assert pushes([95] * 300, offset) == 300, offset
    for length, n in ((86, 6), (76, 3)):
        assert all(pushes([length] * n, offset) == n for offset in range(38)), (length, n)
        assert any(pushes([length] * (n + 1), offset) != n + 1 for offset in range(38)), (length, n)
    assert all(pushes(([86] * 4 + [7 * DIV]) * 12, offset) == 60 for offset in range(38))


def test_a_pulse_of_two_ticks():
    """A single pulse of 38 clocks, 2 ticks, between two long phases is
    seen wherever it falls, with a count of 0, and so is one between two
    phases of 95 clocks, 5 ticks. Between two phases of 76 clocks, 4
    ticks, it is not: of those seven phases five are counted, at every
    place. A pulse of 37 clocks between long phases is missed at one
    place of a look, and then the three phases are one byte."""
    for offset in range(38):
        r = run(phases([300 + offset, 600, 38, 600, 600]))
        assert len(r.rx) == 5 and r.rx[2] == 0, (offset, r.rx)
        r = run(phases([300 + offset, 600, 95, 38, 95, 600, 600]))
        assert len(r.rx) == 7 and r.rx[3] == 0, (offset, r.rx)
        assert len(run(phases([300 + offset, 600, 76, 38, 76, 600, 600])).rx) == 5, offset
    shorter = [run(phases([300 + offset, 600, 37, 600, 600])).rx for offset in range(38)]
    assert sorted(len(rx) for rx in shorter) == [3] + [5] * 37
    one = next(rx for rx in shorter if len(rx) == 3)
    assert abs(capture.ticks(one[1]) * DIV - 1237) < 2 * DIV, one


def test_a_missed_phase_does_not_swap_low_and_high():
    """Random lines full of phases shorter than 5 ticks, with some that
    are too long to count. Every byte is pushed after a look that found
    the line at the other level, as it was 2 clocks before: high after
    the first byte, low after the second, and so on. So a phase that is
    not seen is part of the phase around it, and the bytes stay low,
    high, low, whatever the line does."""
    rng, n, short, long = random.Random(5), 0, 0, 0
    for k in range(30):
        div = rng.choice([1, 2, 5, 19])
        lengths = []
        while sum(lengths) < 20000 * div:
            ticks = rng.choice([rng.uniform(0.3, 5)] * 12 + [rng.uniform(5, 40)] * 3 + [600])
            lengths.append(max(1, int(ticks * div)))
        levels = phases(lengths, lead=40 * div)
        r = Run(SOURCE, CLKDIV=div, idle={SIG: 1})
        first = len(r.chip.trace)
        r.clock(len(levels), levels={SIG: levels})
        ends = [i for i, (_, name, _) in enumerate(r.seen) if name == "PUSH"]
        for j, i in enumerate(ends):
            look, name, _ = next(seen for seen in reversed(r.seen[:i]) if seen[1] in ("JMP", "WAIT"))   # the last look
            long += name == "WAIT"
            assert levels[look - first - 2] == 1 - j % 2, (k, div, j)
        n, short = n + len(ends), short + sum(length < 5 * div for length in lengths)
    assert n > 5000 and short > 8000 and long > 500, (n, short, long)


@pytest.mark.parametrize("div", [1, 2, 3, 8])
def test_the_same_at_other_clkdivs(div):
    """The header counts in ticks, and the three tests above run at the
    program's own CLKDIV, 19. At CLKDIV 1, 2, 3 and 8, with the first edge
    at every clock of a look: 300 phases of 5 ticks in a row are all
    counted; three phases of 4 ticks in a row are all seen and of four
    some are not; a pulse of 2 ticks is seen, with a count of 0, between
    long phases and between phases of 5 ticks, and not between phases of
    4 ticks."""
    def line(lengths, offset, pop):
        return run(phases([30 * div + offset, *lengths, 30 * div], lead=40 * div), div=div, pop=pop)

    def pushes(lengths, offset):
        return sum(name == "PUSH" for _, name, _ in line(lengths, offset, False).seen) - 2

    places = range(2 * div)
    assert all(pushes([5 * div] * 300, offset) == 300 for offset in places)
    assert all(pushes([4 * div] * 3, offset) == 3 for offset in places)
    assert any(pushes([4 * div] * 4, offset) != 4 for offset in places)
    for offset in places:
        rx = line([30 * div, 2 * div, 30 * div], offset, True).rx
        assert len(rx) == 5 and rx[2] == 0, (offset, rx)
        rx = line([30 * div, 5 * div, 2 * div, 5 * div, 30 * div], offset, True).rx
        assert len(rx) == 7 and rx[3] == 0, (offset, rx)
        assert len(line([30 * div, 4 * div, 2 * div, 4 * div, 30 * div], offset, True).rx) == 5, offset


# ---- SENT

def messages(n, seed, data=6):
    rng = random.Random(seed)
    return [(rng.randrange(16), [rng.randrange(16) for _ in range(data)]) for _ in range(n)]


@pytest.mark.parametrize("tick", [120, 150, 180])
def test_sent_messages(tick):
    """Six messages of six data nibbles from a sensor whose tick is 3 us
    and 20 % less and more, the standard's allowance, low for 5 ticks in
    each pulse, at 13 places of a look. Among them are the nibbles 0 and
    15 next to each other. Every message is read with its checksum
    right."""
    sent = messages(4, tick) + [(0, [0, 15, 0, 15, 15, 0]), (15, [15] * 6)]
    pulses = [p for status, data in sent for p in capture.sent_pulses(status, data)]
    for offset in range(0, 38, 3):
        r = run(capture.line(pulses, tick, lead=400 + offset))
        assert not r.e.rx_ovf
        assert capture.sent_messages(r.rx) == [(status, data, True) for status, data in sent], offset


def test_sent_with_a_pause_pulse_and_three_data_nibbles():
    """Messages of three data nibbles with a pause pulse of 100 ticks
    after each: the pause is not taken for a message."""
    sent = messages(5, 9, data=3)
    pulses = [p for status, data in sent for p in capture.sent_pulses(status, data) + [100]]
    r = run(capture.line(pulses, 150))
    assert capture.sent_messages(r.rx, data=3) == [(status, data, True) for status, data in sent]


def test_a_sent_message_with_a_wrong_nibble():
    """One data nibble longer by a tick on the line: the message is read
    and its checksum is called wrong; the next is right."""
    sent = messages(2, 3)
    pulses = [p for status, data in sent for p in capture.sent_pulses(status, data)]
    pulses[3] += 1 if pulses[3] < 27 else -1
    r = run(capture.line(pulses, 150))
    (status, data, right), second = capture.sent_messages(r.rx)
    assert status == sent[0][0] and not right
    assert second == (*sent[1], True)


def test_the_slowest_sent_tick():
    """The 56 ticks of the first pulse have to be fewer than 255 looks.
    With a tick of 3.82 us they are, 191 clocks; with 3.84 us the pulse
    reads 255 and no message is found. A slower sensor wants a larger
    CLKDIV: with 38, a tick of 6 us reads as 3 us does with 19."""
    sent = messages(2, 5)
    pulses = [p for status, data in sent for p in capture.sent_pulses(status, data)]
    for offset in range(0, 38, 5):
        assert capture.sent_messages(run(capture.line(pulses, 191, lead=400 + offset)).rx) == [(*m, True) for m in sent]
        assert capture.sent_messages(run(capture.line(pulses, 192, lead=400 + offset)).rx) == []
    r = run(capture.line(pulses, 300), div=38)
    assert capture.sent_messages(r.rx) == [(*m, True) for m in sent]


# ---- other lines

def test_the_pulses_of_a_radio_control_receiver():
    """CLKDIV 200, a look of 8 us. Pulses of 1000 to 2000 us, one every
    4.2 ms: each is read to 8 us, and the low time between them, 2.2 ms
    or more, reads as too long."""
    widths = [1000, 1250, 1500, 1777, 2000, 1001, 1999]
    r = run(capture.rc_line(widths, frame_us=4200), div=200, more=3000)
    assert r.rx[0] in (122, 123) and not r.e.rx_ovf             # the 1 ms of low before the first pulse
    got = r.rx[1:]
    assert len(got) == 2 * len(widths) - 1
    assert all(count == 255 for count in got[1::2])
    for count, width in zip(got[0::2], widths):
        assert abs(capture.ticks(count) * 4 - width) <= 8, (count, width)


def test_a_square_wave():
    """A tachometer line: 40 periods of 2000 clocks, 25 kHz, high for
    700. Every period reads 104 or 106 ticks, 39.5 to 40.3 us, and the
    high time 35 or 37."""
    r = run(capture.square(2000, 700, 40))
    assert len(r.rx) == 80
    assert set(capture.periods(r.rx)[:-1]) <= {104, 106}
    assert {high for _, high in capture.phases(r.rx)[:-1]} <= {35, 37}
    assert abs(sum(capture.periods(r.rx)[:-1]) * DIV - 39 * 2000) < 39 * 2 * DIV


# ---- the host, the start, the pins

def test_it_starts_at_a_falling_edge():
    """A line that is low when the program starts is not timed: the
    first byte is the low phase after the first fall. A line that never
    moves gives no byte."""
    r = Run(SOURCE, pop=True, idle={SIG: 0})
    r.clock(6000, levels={SIG: [0] * 900 + [1] * 500 + [0] * 1000 + [1] * 300 + [0] * 3300})
    assert [abs(capture.ticks(count) * DIV - clocks) < 2 * DIV for count, clocks in zip(r.rx, (1000, 300))] == [True, True], r.rx
    for level in (0, 1):
        r = Run(SOURCE, pop=True, idle={SIG: level})
        r.clock(20000)
        assert r.rx == []


def test_a_host_that_does_not_pop():
    """The FIFO holds 16 bytes. The line goes on and the rest are lost,
    with RX_OVF set; the program is not parked: the times it still
    measures are right once the host pops and there is room again."""
    r = run(capture.square(2000, 700, 30), pop=False)
    assert len(r.e.rx) == 16 and r.e.rx_ovf
    assert r.host.pop is False or r.rx == []
    held = list(r.e.rx)
    assert set(capture.periods(held)) <= {104, 106}
    r.e.rx.clear()
    r.clock(8000, levels={SIG: capture.square(1000, 500, 6, lead=100)})
    after = list(r.e.rx)                # the phase that was on its way, the 100 clocks of high, then the wave
    assert len(after) >= 12
    assert all(abs(capture.ticks(count) * DIV - 500) < 2 * DIV for count in after[2:12]), after


def test_the_fastest_line_that_the_host_port_follows():
    """The host port takes a byte in 196 clocks. A square wave with a
    phase every 200 clocks, 125 kHz, for 300 periods: a host that pops as
    fast as the port goes gets every byte. With a phase every 180 clocks
    bytes are lost."""
    wave = capture.square(400, 200, 300)
    r = run(wave, more=4000)
    assert len(r.rx) == 600 and not r.e.rx_ovf
    assert all(abs(capture.ticks(count) * DIV - 200) < 2 * DIV for count in r.rx[:-1])
    r = run(capture.square(360, 180, 300), more=4000)
    assert r.e.rx_ovf and len(r.rx) < 600


def test_a_clr_in_the_middle_of_a_phase():
    """A CLR while the line is low: the FIFO is empty, and the program
    waits for the line to rise and fall again before the next byte, so
    the first byte after a clear is always a low phase."""
    r = Run(SOURCE, pop=True, idle={SIG: 1})
    r.clock(2000, levels={SIG: [1] * 300 + [0] * 500 + [1] * 400 + [0] * 800})
    assert len(r.rx) == 2
    r.clr()
    at = len(r.rx)
    r.clock(6000, levels={SIG: [0] * 700 + [1] * 600 + [0] * 1000 + [1] * 450 + [0] * 3250})
    got = [count for count in r.rx[at:] if count is not None]
    assert [abs(capture.ticks(count) * DIV - clocks) < 2 * DIV for count, clocks in zip(got, (1000, 450))] == [True, True], got


def test_it_moves_no_pin():
    r = run(capture.square(2000, 700, 10))
    assert r.moved() == ""
    assert r.used() == ["JMP", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 15 words and times a line with
    short, long and too long phases: pin 3 never moves, so no word past
    the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={SIG: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=DIV)
    r.chip.start()
    levels = phases([400, 90, 90, 5000, 12000, 300, 11000, 200])
    r.clock(len(levels) + 1000, levels={SIG: levels})
    assert len([count for count in r.rx if count is not None]) == 8
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


def test_the_numbers_of_the_header():
    """A look is 0.76 us at CLKDIV 19 and 8 us at CLKDIV 200; the SENT
    periods of 12, 27 and 56 ticks of 3 us are 42, 102 and 216 looks
    over their two phases; 1 and 2 ms are 122 and 248 looks."""
    assert 2 * DIV / 50 == 0.76 and 2 * 200 / 50 == 8
    for sensor, looks in ((12, 42), (27, 102), (56, 216)):
        assert round((sensor * 150 / DIV - 10) / 2) == looks
    assert [round((us * 50 / 200 - 5) / 2) for us in (1000, 2000)] == [122, 248]


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_periods_and_duty_cycles_against_sigrok(tmp_path):
    """sigrok's pwm decoder on the line the program timed: 20 periods of
    random lengths. Each period it prints agrees with the program's
    bytes to 2 ticks, and each duty cycle with high over period to
    within the 2 ticks either may be off."""
    rng = random.Random(8)
    lengths = [300]
    for _ in range(20):
        lengths += [rng.randrange(400, 4000), rng.randrange(400, 4000)]
    levels = phases(lengths[:-1] + [lengths[-1], 500])
    r = run(levels)
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 p p $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(levels):
        if now != was:
            text += [f"#{t * 20}", f"{now}p"]
            was = now
    vcd = tmp_path / "line.vcd"
    vcd.write_text("\n".join(text + [f"#{len(levels) * 20}"]) + "\n")
    done = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "pwm:data=p:polarity=active-low", "-A", "pwm=period:duty-cycle"],
                          capture_output=True, text=True, timeout=120)
    assert done.stderr == "", done.stderr
    said = [line.split(": ", 1)[1] for line in done.stdout.splitlines()]
    duty = [float(text[:-1]) for text in said if text.endswith("%")]
    period = [float(text.split()[0]) for text in said if text.endswith("μs")]
    mine = capture.phases(r.rx)
    assert len(duty) >= 19 and len(period) >= 19
    for (low, high), us, percent in zip(mine, period, duty):
        assert abs((low + high) * DIV / 50 - us) <= 2 * DIV / 50 + 0.05, (low, high, us)
        assert abs(100 * low / (low + high) - percent) <= 100 * 4 / (low + high) + 0.01, (low, high, percent)
