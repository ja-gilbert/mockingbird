"""mockingbird/identify.py, which names an unknown signal from the bytes of
programs/capture.s, and mockingbird/lines.py, which makes the lines that it is
tried on. Written by Claude; see docs/ai-use.md.

The tool is tried on lines without the chip in the loop, so the first tests
are about what stands in for it: lines.pushes() has to give the bytes of
capture.s in the model at the same clocks, and lines.host() has to keep the
bytes that a host can know to be whole, counted here from the status bytes
of the model's host port and nothing else. Then two properties of capture.s
that the tool relies on: a pulse too short to measure never swaps low and
high, and a long row of phases is counted right from 5 ticks each.

The tests of the tool itself are captures made by hand from a protocol's
definition, lines that must be refused, and a table of drawn lines: those of
lines.KNOWN come from the repository's own transmitter programs on the model,
those of lines.NOTHING are noise, wires of buses with a clock and protocols
that the tool does not know. The tool gets the bytes and the CLKDIV, never
the name. The numbers of the table are what the tool does today, wrong
answers included: a change of the tool or of a program shows there.

Recordings of real devices are in tests/test_identify_recordings.py, the RTL
through its host port in test/test_identify_chip.py, and what the tool got
right and wrong on 893 recordings in docs/naming-a-signal.md."""
import random
import subprocess
import sys
from collections import Counter

from bench import PROGS, Run, fail, source
from mockingbird import capture, identify, isa, lines, model

SOURCE = source("capture")
SIG = 0
FRAME = model.Host.FRAME


def drawn(rng, clocks, ticks, clkdiv, long=0):
    """A line of random phases, ticks long on average -> its level in every clock. long: how many of a thousand phases
    are 600 ticks longer, which is too long to count."""
    levels, level = [], rng.randrange(2)
    while len(levels) < clocks:
        levels += [level] * (max(1, round(rng.expovariate(1 / (ticks * clkdiv)))) + 600 * clkdiv * (rng.randrange(1000) < long))
        level ^= 1
    return levels[:clocks]


def pushed(levels, clkdiv):
    """capture.s in the model, with a FIFO that is emptied after every clock -> ([(clock, byte)] of every PUSH, the Run,
    the number that its list of instructions has for the first of these clocks)"""
    r, out = Run(SOURCE, CLKDIV=clkdiv, idle={SIG: levels[0]}), []

    def empty(t, _out, _oe):
        while r.e.rx:
            out.append((t - first - 1, r.e.rx.popleft()))
        return {}

    first = len(r.chip.trace)
    r.clock(len(levels), levels={SIG: levels}, device=empty)
    return out, r, first


def test_the_pushes_are_those_of_the_program():
    """Random lines with phases of 3 to 700 ticks on average, so with pulses
    too short to measure and with phases too long to count: every byte and
    the clock of its PUSH."""
    rng, n = random.Random(1), 0
    for k in range(60):
        clkdiv = rng.choice([1, 1, 2, 3, 4, 7, 19])
        levels = drawn(rng, 20000, rng.choice([3, 8, 20, 60, 200, 700]), clkdiv)
        got, _, _ = pushed(levels, clkdiv)
        want = lines.pushes(lines.Line.of(levels), clkdiv, 0, len(levels))
        if got != want[:len(got)] or len(want) - len(got) > 1:      # a PUSH in the last clock is not seen above
            fail(f"line {k} at CLKDIV {clkdiv}: capture.s pushed {got[:8]}..., {len(got)} bytes; lines.pushes() has "
                 f"{want[:8]}..., {len(want)} bytes")
        n += len(got)
    assert n > 20000, n


def frames_of_the_host(levels, clkdiv):
    """capture.s in the model while the model's host pops as fast as the port allows -> ([(status, the byte it popped or
    None)] of every frame, the clock at which a PUSH first found the FIFO full or None)"""
    r, events, lost = Run(SOURCE, pop=True, CLKDIV=clkdiv, idle={SIG: levels[0]}), [], []
    status, pop = r.e.status, r.e.pop

    def seen():
        events.append(("status", status()))
        return events[-1][1]

    def taken():
        events.append(("pop", pop()))
        return events[-1][1]

    def watch(t, _out, _oe):
        if r.e.rx_ovf and not lost:
            lost.append(t - first - 1)
        return {}

    r.e.status, r.e.pop = seen, taken
    first = len(r.chip.trace)
    r.clock(len(levels), levels={SIG: levels}, device=watch)
    frames = []
    for what, value in events:
        if what == "status":
            frames.append([value, None])
        else:
            frames[-1][1] = value
    return frames, lost[0] if lost else None


def kept(frames):
    """What a host can keep, from its frames alone -> (the bytes, the number of the frame in which it writes CTRL or
    None). RX_OVF in a status says that a byte was lost since the status before, with the FIFO full: 16 bytes were in
    it, or 15 and the byte that the frame before was about to pop."""
    out = []
    for f, (status, byte) in enumerate(frames):
        if status & isa.ST_RX_OVF:
            more = 15 if f and frames[f - 1][1] is not None else 16
            return out + [byte for _, byte in frames[f:f + more]], f + more
        if byte is not None:
            out.append(byte)
    return out, None


def test_the_host_keeps_the_bytes_from_before_a_loss():
    """Lines that are faster than the host port. What the host keeps by its
    rule are the first bytes that the program pushed, with none missing:
    all of those before the lost one, or all but the last. lines.host()
    gives the same number, and the same frame for the new start."""
    rng, cases = random.Random(2), Counter()
    for k in range(60):
        clkdiv = rng.choice([1, 1, 2, 3, 4, 7])
        levels = drawn(rng, 14000, rng.choice([3, 8, 20, 30, 45, 60]), clkdiv)
        frames, at = frames_of_the_host(levels, clkdiv)
        all_pushed = lines.pushes(lines.Line.of(levels), clkdiv, 0, len(levels))
        count, again = lines.host(all_pushed, 0)
        got, f = kept(frames)
        if at is None:
            assert again is None and f is None and got == [byte for _, byte in all_pushed][:len(got)], k
            cases["nothing lost"] += 1
            continue
        if f > len(frames):
            cases["the line ended first"] += 1
            continue
        before = sum(1 for t, _ in all_pushed if t < at)            # the bytes pushed before the lost one
        if got != [byte for _, byte in all_pushed[:count]] or again != f * FRAME or count not in (before, before - 1):
            fail(f"line {k} at CLKDIV {clkdiv}: a byte is lost at clock {at}, after {before}; the host keeps {len(got)} and "
                 f"starts again in frame {f}; lines.host() says {count} and clock {again}")
        cases["all" if count == before else "all but one"] += 1
    assert cases["all"] > 20 and cases["all but one"] > 4 and cases["nothing lost"] > 4, cases


def test_a_short_pulse_does_not_swap_low_and_high():
    """Lines full of pulses shorter than the 4.5 ticks that capture.s
    measures. A short pulse can be missed, and then it is part of the phase
    around it, or it gives a count of 0. It cannot make the program take a
    low phase for a high one: every byte is pushed after a look that found
    the line at the other level, high after the first byte, low after the
    second and so on, as it was 2 clocks before that look. Some phases
    here are too long to count, so that both ways out of a loop are taken."""
    rng, n, short, long = random.Random(3), 0, 0, 0
    for k in range(40):
        clkdiv = rng.choice([1, 2, 3, 5, 19])
        levels = drawn(rng, 12000 * clkdiv, rng.choice([1.5, 3, 6]), clkdiv, long=4)
        _, r, first = pushed(levels, clkdiv)
        ends = [i for i, (_, name, arg) in enumerate(r.seen) if name == "PUSH"]
        for j, i in enumerate(ends):
            look, name, _ = r.seen[i - 2]                           # the JMP or the WAIT before MOV ISR, ~X
            assert name in ("JMP", "WAIT"), (k, j, name)
            long += name == "WAIT"
            level = levels[look - first - 2]
            if level != 1 - j % 2:
                fail(f"line {k} at CLKDIV {clkdiv}: byte {j} ends a {'high' if j % 2 else 'low'} phase, but the line was "
                     f"{'high' if level else 'low'} at that look")
        runs = model.runs(levels)
        n, short = n + len(ends), short + sum(1 for _, length in runs if length < 4.5 * clkdiv)
    assert n > 20000 and short > 50000 and long > 100, (n, short, long)


def test_a_long_row_of_short_phases_falls_behind():
    """The header of capture.s asks 4.5 ticks of a phase, and its test has
    four such phases in a row. In a long row the program needs 5 ticks for
    a phase: a shorter one sets it back by the difference, until two edges
    pass between two looks and are missed. 200 phases of 95 clocks at
    CLKDIV 19, 5 ticks, give 200 bytes; 200 of 86 clocks give 154, and 12
    of them give 10. A single pulse of 2 ticks in a long phase is always
    seen, with a count of 0. The tool therefore names nothing from a
    capture whose shortest length is under 6 ticks."""
    def row(length, n, offset=7):
        levels, level = [1] * (100 + offset), 0
        for _ in range(n):
            levels += [level] * length
            level ^= 1
        return levels + [level] * (700 * 19)

    for offset in range(0, 38, 3):
        assert len(pushed(row(95, 200, offset), 19)[0]) == 200, offset
    assert [len(pushed(row(86, n), 19)[0]) for n in (200, 12)] == [154, 10]
    for offset in range(38):
        got = [byte for _, byte in pushed(row(600, 3, offset)[:-700 * 19] + [1] * 38 + [0] * 600, 19)[0]]
        assert len(got) == 4 and got[3] == 0, (offset, got)
    popped = [byte for _, byte in pushed(row(86, 200), 19)[0]]
    a = identify.identify(popped, 19)
    assert a.family is None and "too short for this CLKDIV" in a.text, a.text


# ---- the tool on captures made by hand

def looks(edges, clkdiv):
    """The bytes for a line that falls at edges[0], rises at edges[1] and so on, in clocks, by the header of capture.s
    and not by lines.py: 5 ticks after the program has found an edge it looks for the next one, and then every 2 ticks;
    the byte is the number of looks that found the line where it was. No phase here is too long to count."""
    out, found = [], edges[0]
    for edge in edges[1:]:
        n = max(0, -(-(edge - found - 5 * clkdiv) // (2 * clkdiv)))
        assert n < capture.LONG, n
        out.append(n)
        found += (2 * n + 5) * clkdiv
    return out


def uart_edges(data, bit, pause=0):
    """8N1 frames of bit clocks a bit with pause bits between them, the line high before and after"""
    edges, t, was = [], 0, 1
    for byte in data:
        for level in [0, *[byte >> k & 1 for k in range(8)], 1] + [1] * pause:
            if level != was:
                edges.append(t)
            was, t = level, t + bit
    return edges


def nec_edges(address, command, unit=28125):
    """A frame of the NEC code as a receiver module gives it, low while the remote sends: 9 ms, 4.5 ms of pause, then 32
    bits, each 562.5 us low and 562.5 or 1687.5 us high, the low byte first, and a last pulse"""
    data = [address & 255, address >> 8, command, command ^ 255]
    lengths = [16, 8] + [x for byte in data for k in range(8) for x in (1, 3 if byte >> k & 1 else 1)] + [1]
    edges, t = [], 0
    for n in lengths:
        edges.append(t)
        t += n * unit
    return edges + [t]


def test_a_uart_by_hand():
    """Three times "Hello World!" at 115200 baud, 434 clocks a bit, seen
    with CLKDIV 16: the name, the rate and the format, with more than the
    10 bits of evidence that a name takes. The frames follow each other
    without a pause and the top bit of a letter is 0, so the line can be
    read upside down as well, with the stop bit as the start bit: the
    answer says so until the host adds the byte for the line at rest after
    the last frame. With pauses between the frames nothing says how many
    stop bits there are."""
    popped = looks(uart_edges(b"Hello World!\r\n" * 3, 434), 16)
    a = identify.identify(popped, 16)
    assert a.family == "UART" and a.bits >= identify.NEED, (a.text, a.bits)
    assert a.text == "UART 115200 baud, 8N1, or inverted: no pause shows the level at rest", a.text
    a = identify.identify(popped + [capture.LONG], 16)
    assert (a.family, a.text) == ("UART", "UART 115200 baud, 8N1") and a.bits >= identify.NEED, (a.text, a.bits)
    assert abs(a.reading.rate / 115200 - 1) < 0.01
    assert bytes(a.reading.data[:14]) == b"Hello World!\r\n", a.reading.data
    a = identify.identify(looks(uart_edges(b"Hello World!\r\n" * 3, 5208, pause=3), 200), 200)
    assert a.text == "UART 9600 baud, 8N with one or more stop bits", a.text


def test_a_remote_control_by_hand():
    """A frame of the NEC code, address 0xFF00 and command 0x45, seen with
    CLKDIV 1400, where its 562.5 us are 20 ticks."""
    a = identify.identify(looks(nec_edges(0xFF00, 0x45), 1400), 1400)
    assert (a.family, a.text) == ("NEC", "NEC infrared remote control") and a.bits >= identify.NEED, (a.text, a.bits)


def test_too_little_is_not_named():
    """No bytes, a few bytes, phases that are all too long to count, one
    UART byte, and four that are the same: the tool says that it cannot
    tell, and why where it knows."""
    assert identify.identify([], 16).text == "cannot tell: 0 lengths are too few"
    assert identify.identify([20, 30, 20], 16).text == "cannot tell: 3 lengths are too few"
    a = identify.identify([capture.LONG] * 20, 16)
    assert a.family is None and "too long to count at this CLKDIV" in a.text, a.text
    assert a.clkdivs == [1024], a.clkdivs                           # and it names a CLKDIV that would show more
    for data in (b"U", b"UUUU", b"A"):
        a = identify.identify(looks(uart_edges(data, 434), 16), 16)
        assert a.family is None and a.text.startswith("cannot tell"), (data, a.text)


def test_random_lengths_are_not_named():
    """Bytes drawn evenly, and bytes of two sizes in a random order as a
    code of pulses and pauses would give them: 300 captures, none named."""
    rng = random.Random(5)
    for k in range(300):
        if k % 2:
            popped = [rng.randrange(3, 250) for _ in range(rng.randrange(8, 600))]
        else:
            short, long = rng.randrange(5, 60), rng.randrange(70, 250)
            popped = [rng.choice([short, long]) + rng.randrange(2) for _ in range(rng.randrange(8, 600))]
        a = identify.identify(popped, rng.choice([1, 16, 200, 1400]))
        assert a.family is None, (k, a.text, popped[:20])


def test_the_command_line(tmp_path):
    """python -m mockingbird.identify CLKDIV file, with the bytes in hex, and
    after them the byte for the line at rest."""
    file = tmp_path / "capture.txt"
    popped = looks(uart_edges(b"Hello World!\r\n" * 3, 434), 16) + [capture.LONG]
    file.write_text(bytes(popped).hex(" ") + "   # one piece\n")
    run = subprocess.run([sys.executable, "-m", "mockingbird.identify", "16", str(file)], capture_output=True, text=True,
                         cwd=PROGS.parent, timeout=60)
    assert run.returncode == 0 and run.stdout.splitlines()[0] == "UART 115200 baud, 8N1", run.stdout + run.stderr
    assert "bits of evidence" in run.stdout.splitlines()[1], run.stdout


# ---- the tool on drawn lines

EACH_KNOWN, EACH_NOTHING = 8, 30
KNOWN = {"1-Wire": [8, 0, 0], "CAN": [8, 0, 0], "CEC": [8, 0, 0], "DALI": [8, 0, 0], "DHT": [8, 0, 0], "Manchester": [7, 1, 0],
         "NEC": [8, 0, 0], "PS/2 data": [0, 4, 0], "PWM": [8, 0, 0], "Qi": [6, 0, 0], "RC-5": [2, 0, 0], "RC-6": [2, 0, 0],
         "SENT": [8, 0, 0], "SIRC": [4, 0, 0], "UART": [22, 2, 0], "USB PD": [2, 0, 0], "USB low speed": [8, 0, 0],
         "WS2812": [8, 0, 0], "clock": [12, 0, 0], "servo": [8, 0, 0]}
NOTHING = {"bus_line, clock": [4, 4, 0], "bus_line, to refuse": [22, 0, 0], "noise, to refuse": [30, 0, 0],
           "other_codes, to refuse": [30, 0, 0], "pulse_code, to refuse": [30, 0, 0], "random_bits, to refuse": [30, 0, 0]}


def table(functions, each):
    """Lines drawn with the seed "table" through search() -> ({what they were: [right, not named, wrong]}, the wrong ones)"""
    rows = [lines.one(("table", f.__name__, k)) for f in dict.fromkeys(functions) for k in range(each)]
    counts = {}
    for row in rows:
        what = row["truth"]["family"] or "to refuse"
        key = what if functions is lines.KNOWN else f"{row['draw']}, {what}"
        counts.setdefault(key, [0, 0, 0])[("right", "not named", "wrong").index(row["verdict"])] += 1
    return dict(sorted(counts.items())), [(row["draw"], row["k"], row["text"], row["note"]) for row in rows if row["verdict"] == "wrong"]


def test_the_table_of_lines_from_the_programs():
    """Eight lines from each of the 19 kinds of lines.KNOWN: UARTs of many
    rates and formats, remote controls, Manchester, DALI, CEC, CAN, USB,
    Qi and USB PD, WS2812, DHT, servo, PWM, 1-Wire, SENT, PS/2, and UARTs
    drawn by hand in formats that no program sends. Right is the family,
    the printed rate to 2 %, and for a UART that the line's format is
    among those in the answer. None is wrong here; the data line of PS/2
    is not named in any of its four, one Manchester line is not, and two
    of the eight hand-drawn UARTs are not."""
    counts, wrong = table(lines.KNOWN, EACH_KNOWN)
    assert not wrong, wrong
    assert counts == KNOWN, counts


def test_the_table_of_lines_to_refuse():
    """Thirty lines from each of the five kinds of lines.NOTHING. Right
    is "cannot tell", or a clock with its rate where the wire does nothing
    but repeat: of the eight clock wires of buses, four are named so."""
    counts, wrong = table(lines.NOTHING, EACH_NOTHING)
    assert not wrong, wrong
    assert counts == NOTHING, counts
