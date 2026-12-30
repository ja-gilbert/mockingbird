#!/usr/bin/env python3
"""Two programs for one protocol, written apart, run side by side on the model.
Written by Claude; see docs/ai-use.md and the README beside this file.

    python verification/two-writers/compare.py              every case, short form
    python verification/two-writers/compare.py can_rx       one case
    python verification/two-writers/compare.py --full       with the long sweeps

For each case the first program is programs/<name>.s and the second is
<name>/second.s in this folder. Both get the same inputs, clock for clock:
lines built by the decoders in mockingbird/, which the first program's tests
use too, and random ones from a fixed seed, drawn once for the pair. Two programs that were written apart do not agree
clock for clock, so what is compared is what the protocol and the host see:
the bytes the host pops, the order of the levels on every pin, and each time
on a pin against the definition's limit. A line of the report that begins
with DIFF is a place where the two do not do the same.
"""
import argparse
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
from mockingbird import asm, isa, model  # noqa: E402

NS = 20                                 # one core clock at 50 MHz
WRITERS = ("first", "second")


def source(name, writer):
    path = REPO / "programs" / f"{name}.s" if writer == "first" else HERE / name / "second.s"
    return path.read_text()


class Run:
    """One program on one engine with a host paced like the real port."""

    def __init__(self, text, pop=True, idle=None, **cfg):
        self.prog = asm.assemble(text)
        self.chip = model.Chip()
        for pin, level in (idle or {}).items():
            self.chip.set_input(pin, level)
        self.chip.clock(4)              # the idle levels are through the synchronizer before the start
        self.chip.load(self.prog, **cfg)
        self.chip.start()
        self.e, self.host = self.chip.engines[0], model.Host(self.chip, pop=pop)
        self.inputs = []

    def clock(self, n=None, levels=None, device=None):
        """n clocks, or as many as the lists in levels are long. levels: {pin:
        [level per clock]}. device(t, out, oe) -> {pin: level} is called before
        every clock with what the chip drove after the last one."""
        chip, pins = self.chip, self.chip.pins
        n = n if n is not None else max(len(line) for line in levels.values())
        for k in range(n):
            for pin, line in (levels or {}).items():
                if k < len(line):
                    pins.set_input(pin, line[k])
            if device:
                for pin, level in device(len(chip.trace), pins.out, pins.oe).items():
                    pins.set_input(pin, level)
            self.inputs.append(pins.inp)
            self.host.clock()
            chip.clock()
        return self

    @property
    def rx(self):
        return self.host.rx

    @property
    def ovf(self):
        return bool(self.e.status() & isa.ST_RX_OVF)

    def driven(self, but=()):
        """The pads that the program drove or moved at any time, except those in but."""
        out = {pin for pin in range(16) if any((o >> pin) & 1 for o, _ in self.chip.trace)}
        oe = {pin + 8 for pin in range(8) if any((e >> pin) & 1 for _, e in self.chip.trace)}
        return sorted((out | oe) - set(but))


class Report:
    def __init__(self, name):
        self.name, self.lines, self.diffs = name, [], 0

    def same(self, text):
        self.lines.append(f"same  {text}")

    def diff(self, text):
        self.diffs += 1
        self.lines.append(f"DIFF  {text}")

    def note(self, text):
        self.lines.append(f"      {text}")

    def both(self, what, first, second):
        """One line: same when the two values are equal, DIFF with both when not."""
        if first == second:
            self.same(f"{what}: {first}")
        else:
            self.diff(f"{what}: first {first}, second {second}")


def hexes(data, most=12):
    data = list(data)
    return " ".join(f"{b:02x}" for b in data[:most]) + (f" ... ({len(data)} bytes)" if len(data) > most else "") or "nothing"


def window(reads, nominal, low, high, step=1):
    """The run of sender bit lengths around nominal, in clocks, that reads(bit)
    accepts: (shortest, longest). Stops at the first failure each way."""
    assert reads(nominal), "the nominal sender is not read"
    short = long = nominal
    while short - step >= low and reads(short - step):
        short -= step
    while long + step <= high and reads(long + step):
        long += step
    return short, long


def percent(bit, nominal):
    """A sender whose bit is this many clocks, against the nominal: + is fast."""
    return f"{100 * (nominal / bit - 1):+.1f} %"


# ---- UART receiver with a parity check

def uart_rx_parity(report, full):
    from mockingbird import uartx
    name, rx_pin, nominal = "uart_rx_parity", 1, 434        # 115200 baud is 434.03 clocks a bit
    good, parity, stop = {}, dict(parity_ok=False), dict(stop_level=0)

    def line(spec, bit=nominal, gap=0, lead=700, after_stop0=1.0):
        """gap: idle clocks after every frame, or a list with one number for each frame."""
        out = [1] * lead
        for k, (byte, how) in enumerate(spec):
            idle = gap[k] if isinstance(gap, list) else gap
            out += uartx.waveform(byte, bit, "E", **how) + [1] * (idle + (round(after_stop0 * bit) if how is stop else 0))
        return out + [1] * (4 * bit + 800)

    def popped(writer, levels):
        r = Run(source(name, writer), idle={rx_pin: 1}).clock(levels={rx_pin: levels})
        assert not r.driven(), f"{writer} drives a pad"
        return r.rx

    def compare(what, spec, **how):
        levels, want = line(spec, **how), [byte for byte, kind in spec if not kind]
        got = {w: popped(w, levels) for w in WRITERS}
        if got["first"] == got["second"] == want:
            report.same(f"{what}: both pop the {len(want)} good bytes and nothing else")
        else:
            wrong = [w for w in WRITERS if got[w] != want]
            report.diff(f"{what}: {len(want)} good frames sent ({hexes(want)}); " + "; ".join(f"{w} pops {hexes(got[w])}" for w in wrong)
                        + ("" if len(wrong) == 2 else f"; {WRITERS[1 - WRITERS.index(wrong[0])]} is right"))
        return got

    every = [(b, good) for b in range(256)]
    compare("all 256 bytes back to back", every)
    compare("all 256 bytes, each also with a wrong parity bit", [f for b in range(256) for f in ((b, parity), (b, good))])
    compare("all 256 bytes, each also with a stop bit of 0 and one idle bit after it",
            [f for b in range(256) for f in ((b, stop), (b, good))])
    rng = random.Random(1)
    mixed = [(rng.randrange(256), rng.choice((good, good, good, parity, stop))) for _ in range(600 if full else 150)]
    compare("random bytes, good and bad frames mixed, back to back", mixed)
    compare("the same with a random gap of up to two bit times after each frame", mixed, gap=[rng.randrange(1, 900) for _ in mixed])

    # the window of senders, with the frames back to back and at several alignments against the tick
    spec = [(b, good) for b in (0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7F, 0xFE, 0xC3)]
    want = [b for b, _ in spec]
    windows = {}
    for writer in WRITERS if full else ():
        windows[writer] = window(lambda bit: all(popped(writer, line(spec, bit=bit, lead=700 + shift)) == want
                                                 for shift in range(0, 54, 9)), nominal, 380, 500)
        short, long = windows[writer]
        report.note(f"{writer} reads senders whose bit is {short} to {long} clocks: {percent(short, nominal)} to {percent(long, nominal)}")
    for bit in (426, 443):                                  # 2 % fast and 2 % slow
        got = {w: all(popped(w, line(spec, bit=bit, lead=700 + shift)) == want for shift in (0, 20, 40)) for w in WRITERS}
        report.both(f"nine frames back to back from a sender {percent(bit, nominal)} off, at three alignments, all read", got["first"], got["second"])

    # where the sheet is silent: the frame after a stop bit of 0 with no idle bit between
    lost = {}
    for writer in WRITERS:
        lost[writer] = 0
        for b in range(0, 256, 1 if full else 5):
            got = popped(writer, line([(b, stop), (b ^ 0x5A, good), (0x33, good)], after_stop0=0))
            lost[writer] += got != [b ^ 0x5A, 0x33]
    report.both("frames lost or wrong after a stop bit of 0 that the next start bit follows at once (sheet silent), of "
                f"{len(range(0, 256, 1 if full else 5))}", lost["first"], lost["second"])

    # A short low pulse on an idle line, a false start, and then two good frames. The 16550 looks at the line
    # again in the middle of the start bit and drops a start that is high there. How long the line has to be idle
    # after the pulse before a frame is read shows whether a program does the same.
    for idle in (1, 2, 5, 10, 14):
        bad = {w: [0, 0] for w in WRITERS}                  # runs not read as sent; of them, runs with a byte that was never sent
        runs = [(width, b) for width in (40, 100, 160) for b in range(0, 256, 5 if full else 32)]
        for width, b in runs:
            want = [b, b ^ 0x5A]
            levels = [1] * 700 + [0] * width + [1] * (idle * nominal) + line([(b, good), (b ^ 0x5A, good)], lead=0)
            for writer in WRITERS:
                got = popped(writer, levels)
                bad[writer][0] += got != want
                bad[writer][1] += any(byte not in want for byte in got)
        said = {w: "all read" if not bad[w][0] else f"{bad[w][0]} not read as sent, {bad[w][1]} of them with a byte that was never sent" for w in WRITERS}
        report.both(f"a low pulse of 40, 100 or 160 clocks on an idle line, {idle} bit times of idle, then two good frames, {len(runs)} runs",
                    said["first"], said["second"])

    # a line that stays low for longer than a frame (a break), then a good frame after one idle bit
    breaks = {w: popped(w, [1] * 700 + [0] * (30 * nominal) + [1] * nominal + line([(0x42, good)], lead=0)) for w in WRITERS}
    report.both("popped after a break of 30 bit times and a good frame 0x42", hexes(breaks["first"]), hexes(breaks["second"]))


# ---- RC-5 infrared receiver

def rc5_rx(report, full):
    from mockingbird import irp
    name, rx_pin, scale = "rc5_rx", 1, 4
    div = {"first": 16 * scale, "second": scale}            # both then have a bit of 1024 clocks, where the real one is 88,900
    half = 128 * scale
    frames = [(5, 53, 0), (0, 0, 1), (31, 63, 1), (20, 100, 0), (1, 1, 0), (21, 42, 1), (10, 85, 0)]

    def burst_longer(levels, longer):
        """Every burst, a time of low, that many clocks longer at its end, or shorter."""
        out = list(levels) + [1] * (abs(longer) + 1)
        for t in [t for t in range(1, len(levels) + 1) if levels[t - 1] == 0 and (t == len(levels) or levels[t] == 1)]:
            for k in range(abs(longer)):
                out[t + k if longer > 0 else t - 1 - k] = 0 if longer > 0 else 1
        return out

    def line(frames, half=half, longer=0, gap=20 * 2 * half, lead=3 * 2 * half):
        out = [1] * lead
        for frame in frames:
            out += burst_longer([level for level in irp.rc5_line(*frame, half=1) for _ in range(half)], longer) + [1] * gap
        return out

    def want(frames):
        """The two bytes of the sheet for each frame."""
        out = []
        for address, command, toggle in frames:
            bits = [1, 0 if command & 64 else 1, toggle] + irp.msb(address, 5) + irp.msb(command & 63, 6)
            inverted = [1 - b for b in bits]
            out += [sum(b << (7 - k) for k, b in enumerate(inverted[:8])), 0xC0 | sum(b << (5 - k) for k, b in enumerate(inverted[8:]))]
        return out

    def popped(writer, levels, clkdiv=None):
        r = Run(source(name, writer), idle={rx_pin: 1}, CLKDIV=clkdiv or div[writer]).clock(levels={rx_pin: levels + [1] * (8 * 2 * half)})
        assert not r.driven(), f"{writer} drives a pad"
        return r.rx

    def reads(writer, frames=frames, **how):
        return all(popped(writer, line(frames, lead=6 * half + shift, **how)) == want(frames) for shift in range(0, 64 * scale, 16 * scale))

    assert want([(5, 53, 0)]) == [0x3A, 0xCA]               # the sheet's example
    rng = random.Random(2)
    more = [(rng.randrange(32), rng.randrange(128), rng.randrange(2)) for _ in range(200 if full else 40)]
    for what, some in (("the seven frames of the first program's tests", frames), (f"{len(more)} random frames, extended commands among them", more)):
        got = {w: popped(w, line(some)) for w in WRITERS}
        if got["first"] == got["second"] == want(some):
            report.same(f"{what}: both pop the sheet's two bytes for every frame")
        else:
            report.diff(f"{what}: " + "; ".join(f"{w} pops {hexes(got[w])}" for w in WRITERS if got[w] != want(some)) + f"; the sheet asks {hexes(want(some))}")

    # at the real rate: three frames with a bit of 88,900 clocks and each program's own CLKDIV
    real = [level for frame in frames[:3 if full else 0] for level in [1] * 300000 + [l for l in irp.rc5_line(*frame, half=1) for _ in range(44450)]]
    got = {w: Run(source(name, w), idle={rx_pin: 1}).clock(levels={rx_pin: real + [1] * 500000}).rx for w in WRITERS}
    if full:
        report.both("three frames at the real rate, 1.778 ms a bit, each program at its own CLKDIV", hexes(got["first"]), hexes(got["second"]))
    for how, text in ((dict(half=half * 9 // 10), "10 % fast"), (dict(half=half * 11 // 10), "10 % slow"),
                      (dict(longer=-half // 5), "with bursts 178 us shorter"), (dict(longer=half // 5), "with bursts 178 us longer")):
        report.both(f"the seven frames from a remote control {text}, at four alignments, all read", reads("first", **how), reads("second", **how))

    for writer in WRITERS if full else ():
        short, long = window(lambda h: reads(writer, half=h), half, half // 2, 2 * half, step=half // 64)
        report.note(f"{writer} reads remote controls whose bit is {100 * short / half:.0f} to {100 * long / half:.0f} % of 1.778 ms")
        less, extra = window(lambda n: reads(writer, longer=n - 10 * half), 10 * half, 9 * half, 11 * half, step=half // 64)
        report.note(f"{writer} reads bursts that a module makes {(10 * half - less) / (2 * half) * 1778:.0f} us shorter to {(extra - 10 * half) / (2 * half) * 1778:.0f} us longer")
        gap = next(g for g in range(half // 2, 12 * half, half // 16) if reads(writer, gap=g))
        report.note(f"{writer} reads a frame that begins {gap / (2 * half):.2f} bit times after the end of the last bit before it")

    # where the sheet is silent: a frame that breaks off, a burst alone, noise
    for bits in (3, 8, 11):
        cut = irp.rc5_line(5, 53, half=1)[:2 * bits - 1]
        while cut[-1] == 1:
            cut.pop()
        levels = [1] * (6 * half) + [level for level in cut for _ in range(half)] + [1] * (30 * half) + line(frames[1:2], lead=0)
        got = {w: popped(w, levels) for w in WRITERS}
        tail = {w: got[w][-2:] == want(frames[1:2]) for w in WRITERS}
        report.both(f"a frame that breaks off after {bits} bits, then a whole frame: bytes popped before the whole frame's two (sheet silent)",
                    hexes(got["first"][:-2]) if tail["first"] else f"frame lost: {hexes(got['first'])}",
                    hexes(got["second"][:-2]) if tail["second"] else f"frame lost: {hexes(got['second'])}")
    noise = {}
    for writer in WRITERS:
        rng, noise[writer] = random.Random(3), 0
        for _ in range(60 if full else 12):
            levels = [1] * (6 * half)
            for k in range(40):                              # bursts and pauses of a quarter to three half bits
                levels += [k % 2] * rng.randrange(half // 4, 3 * half)
            noise[writer] += len(irp.rc5_frames(popped(writer, levels + [1] * (20 * half))))
    report.both("whole frames that the host's reader finds in stretches of random bursts and pauses (sheet silent)", noise["first"], noise["second"])


# ---- biphase mark transmitter

def readback(pins, delay=1):
    """A device for Run.clock(): each of these uio pads reads its own driven
    level, as a pad does; an undriven pad reads 1."""
    was = []

    def device(t, out, oe):
        was.append({pin: (out >> pin) & 1 if (oe >> (pin - 8)) & 1 else 1 for pin in pins})
        return was[-delay] if len(was) >= delay else {}

    return device


def bmc_tx(report, full):
    from mockingbird import bmc
    name, tx, half = "bmc_tx", 8, 84                        # both programs chose 168 clocks a bit, 297.6 kbit/s

    def driven(writer, frames, clocks=None):
        """-> [(first clock, levels)] of every time the pad was driven."""
        r = Run(source(name, writer), pop=False)
        for bits in frames:
            r.host.send(*bmc.push(bits))
        r.clock(clocks or sum(len(f) * 2 * half + 4000 + 200 * len(bmc.push(f)) for f in frames) + 3000, device=readback([tx]))
        assert r.driven(but=[tx]) == [], f"{writer} moves another pad"
        out, was = [], 0
        for t, (level, oe) in enumerate(r.chip.trace):
            drives = oe & 1
            if drives and not was:
                out.append((t, []))
            if drives:
                out[-1][1].append((level >> tx) & 1)
            was = drives
        return out

    def body(bits):
        return [level for h in bmc.halves(bits) for level in [h] * half]

    def us(clocks):
        return f"{clocks * NS / 1000:.2f} us"

    rng = random.Random(4)
    accept = bmc.pd_message(bmc.pd_header(3))
    caps = bmc.pd_message(bmc.pd_header(1, 2, 3), [0x0801912C, 0x0002D12C])
    lengths = list(range(1, 41)) + ([2048] if full else [330])         # the sheet: 1 to 2048 bits
    frames = {"a USB Power Delivery Accept message": accept, "a hard reset": bmc.pd_hard_reset(), "a Source_Capabilities message with two objects": caps,
              **{f"{n} random bits": [rng.randrange(2) for _ in range(n)] for n in lengths}}
    wrong, tails = {w: {} for w in WRITERS}, {w: {} for w in WRITERS}
    for what, bits in frames.items():
        for writer in WRITERS:
            times = driven(writer, [bits])
            levels = times[0][1] if len(times) == 1 else []
            if levels[:len(bits) * 2 * half] != body(bits):
                inside = [level for _, stretch in times for level in stretch][:len(bits) * 2 * half]
                wrong[writer][what] = (len(times), max(n for _, n in model.runs(inside)))
            else:
                tails[writer].setdefault(bmc.halves(bits)[-1], set()).add(tuple(model.runs(levels[len(bits) * 2 * half:])))
    # Two lines, so that each says one thing: the frames whose first byte carries one bit, for which the next byte
    # cannot be in the FIFO in time when the host is at the port's fastest, and all the others.
    one_bit = [what for what, bits in frames.items() if len(bits) % 8 == 1 and len(bits) > 1]
    for group, text in (([what for what in frames if what not in one_bit], "three of them packets of USB Power Delivery"),
                        (one_bit, "whose first byte carries one bit, from a host at the port's fastest (the sheet gives 1 to 2048 bits and names no exception)")):
        sizes = sorted(len(frames[what]) for what in group)
        what = f"{len(group)} frames of {sizes[0]} to {sizes[-1]} bits, {text}"
        bad = {w: [wrong[w][f] for f in group if f in wrong[w]] for w in WRITERS}
        if not any(bad.values()):
            report.same(f"{what}: from the first driven clock to the end of the last bit both lines are, clock for clock, the code of the pushed bits, "
                        "low in the first half bit, 1.68 us a half bit")
        else:
            said = {w: "the code of the pushed bits" if not bad[w] else
                    f"not the code for {len(bad[w])} of them: a level is held for up to {us(max(run for _, run in bad[w]))}, where the code never holds one "
                    f"for more than {us(2 * half)}" + ("" if max(n for n, _ in bad[w]) == 1 else ", and the line is let go inside a frame") for w in WRITERS}
            report.both(what, said["first"], said["second"])
    for last in (1, 0):
        ends = {w: sorted(tails[w][last]) for w in WRITERS}
        assert all(len(e) == 1 for e in ends.values()), ends
        text = {w: ", then ".join(f"{'high' if level else 'low'} for {us(n)}" for level, n in ends[w][0]) + ", then let go" for w in WRITERS}
        report.both(f"after a last half bit that is {'high' if last else 'low'}", text["first"], text["second"])
        for writer in WRITERS:
            runs = ends[writer][0]
            low, total = runs[-1][1], sum(n for _, n in runs)
            ok = runs[-1][0] == 0 and low * NS >= 1000 and total * NS <= 23000
            report.note(f"{writer}: last low {us(low)} (at least 1 us), let go {us(total)} after the last bit (at most 23 us): {'kept' if ok else 'NOT KEPT'}")
    gaps = {}
    for writer in WRITERS:
        (a, levels), (b, _) = driven(writer, [accept, accept])
        gaps[writer] = us(b - (a + len(accept) * 2 * half))
    report.both("from the end of the last bit to the next frame, when that is waiting (25 us or more)", gaps["first"], gaps["second"])


# ---- CAN listener

def can_rx(report, full):
    from mockingbird import can
    name, rx_pin = "can_rx", 1
    own = {"first": 2, "second": 1}                         # each program's CLKDIV for 1 Mbit/s
    edge = [(0x000, []), (0x7FF, [0xFF] * 8), (0x555, [0x00] * 8), (0x2AA, [0x55, 0xAA] * 4), (0x0F0, [0xF0, 0x0F, 0x00, 0xFF, 0x1F]), (0x154, [0x34]), (0x104, [])]
    runs = [(0x555, [0x3C] * 8), (0x2AA, [0x87] * 7), (0x123, [0x1E] * 4)]     # the longest stretches without an edge to dominant

    def frames_of(seed, n):
        rng = random.Random(seed)
        return [(rng.randrange(0x800), [rng.randrange(256) for _ in range(rng.randrange(9))]) for _ in range(n)]

    def line(frames, bit=50, gap=3, lead=1500, ack=True):
        out = [1] * lead
        for ident, data in frames:
            out += [level for b in can.on_bus(ident, data, ack) + [1] * gap for level in [b] * bit]
        return out + [1] * (12 * bit + 400)

    def heard(frames, ack=True):
        return [dict(ident=ident, rtr=0, data=data, crc_ok=True, ack=ack) for ident, data in frames]

    def popped(writer, levels, scale=1):
        r = Run(source(name, writer), idle={rx_pin: 1}, CLKDIV=own[writer] * scale).clock(levels={rx_pin: levels})
        assert not r.driven(), f"{writer} drives a pad"
        return r.rx

    def read(data):
        return [can.parse(bits) for bits in can.from_fifo(data)]

    frames = runs + edge + frames_of(2, 120 if full else 40)
    for ack in (True, False):
        got = {w: popped(w, line(frames, ack=ack)) for w in WRITERS}
        right = {w: read(got[w]) == heard(frames, ack) for w in WRITERS}
        what = f"{len(frames)} frames three bits apart, {'acknowledged' if ack else 'not acknowledged'}"
        if all(right.values()) and got["first"] == got["second"]:
            report.same(f"{what}: both pop the same {len(got['first'])} bytes, and the host reads every frame from them with a right CRC")
        elif all(right.values()):
            k = next(k for k, (a, b) in enumerate(zip(got["first"], got["second"])) if a != b)
            report.diff(f"{what}: the host reads every frame from both, but the bytes differ from byte {k} on: first {hexes(got['first'][k:k + 6])}, second {hexes(got['second'][k:k + 6])}")
        else:
            report.diff(f"{what}: " + "; ".join(f"{w} gives {sum(a == b for a, b in zip(read(got[w]), heard(frames, ack)))} of them as sent" for w in WRITERS))

    some = runs + edge
    for bit, text in ((99, "1 % fast"), (101, "1 % slow")):
        got = {w: all(read(popped(w, line(some, bit, lead=3000 + shift), 2)) == heard(some) for shift in (0, 33, 66)) for w in WRITERS}
        report.both(f"ten frames with the longest runs from a sender {text} at 500 kbit/s, at three alignments, all read", got["first"], got["second"])
    for scale, text in ((1, "1 Mbit/s"), (2, "500 kbit/s"), (4, "250 kbit/s")) if full else ():
        nominal, some = 50 * scale, runs + edge + frames_of(7, 12)
        shown = []
        for writer in WRITERS:
            def reads(bit):
                return all(read(popped(writer, line(some, bit, lead=1500 * scale + shift), scale)) == heard(some)
                           for shift in range(0, nominal, nominal // 10))
            short, long = window(reads, nominal, nominal * 9 // 10, nominal * 11 // 10)
            shown.append(f"{writer} {short} to {long} clocks ({percent(short, nominal)} to {percent(long, nominal)})")
        report.note(f"senders read at {text}, where a bit is {nominal} clocks: {', '.join(shown)}")

    # Started in the middle of a frame: nothing of that frame may reach the host, and the two whole frames after
    # it have to. The program has to find the 11 recessive bits that end a frame at whatever place it begins.
    some = frames_of(5, 3)
    levels = line(some, lead=0)
    assert len(can.on_bus(*some[0])) > 44
    cuts = range(1000, 2000, 7)                             # 20 to 40 bits into the first frame
    said = {}
    for writer in WRITERS:
        got = [read(popped(writer, [1] * 20 + levels[cut:])) for cut in cuts]
        lost, other = sum(g == heard(some[2:]) for g in got), sum(g not in (heard(some[1:]), heard(some[2:])) for g in got)
        said[writer] = "both whole frames after it read in every run" if not lost + other else \
            f"the next whole frame is lost in {lost} runs" + (f", and {other} runs are wrong in another way" if other else "")
    report.both(f"started 20 to 40 bits into a frame, at {len(cuts)} places, with nothing of that frame for the host", said["first"], said["second"])
    free = {}
    for writer in WRITERS:                                  # the bus dominant, then recessive for a time, then a frame
        tail = line([(0x2A5, [0xDE, 0xAD])], lead=0)
        free[writer] = next(idle for idle in range(100, 900, 10) if all(
            read(popped(writer, [1] * 20 + [0] * (200 + shift) + [1] * idle + tail)) == heard([(0x2A5, [0xDE, 0xAD])]) for shift in range(0, 50, 10)))
    report.both("recessive bit times after a start before a frame is taken (sheet silent; a CAN node waits for 11)",
                f"{free['first'] / 50:.1f}", f"{free['second'] / 50:.1f}")

    # where the sheet is silent: a short dominant pulse on an idle bus, then a frame
    spikes = {}
    for writer in WRITERS:
        spikes[writer] = []
        for width in (5, 15, 25, 40):
            data = popped(writer, [1] * 1500 + [0] * width + [1] * 1500 + line(edge[4:5], lead=0))
            before = data[:len(data) - len(popped(writer, line(edge[4:5])))]
            spikes[writer].append(f"{width * NS} ns: {hexes(before)}")
    report.both("popped for a dominant pulse on an idle bus, before the bytes of the frame that follows 30 bit times later (sheet silent)",
                "; ".join(spikes["first"]), "; ".join(spikes["second"]))


# ---- PS/2, host to device

def ps2_tx(report, full):
    from mockingbird import ps2
    name, clk, dat, us = "ps2_tx", 8, 9, ps2.US

    def sent(writer, data, clocks, dev):
        r = Run(source(name, writer), idle={clk: 1, dat: 1})
        r.host.send(*data)
        wires = ps2.on_pads(dev, clk, dat)
        r.clock(clocks, device=wires)
        assert r.driven(but=[clk, dat]) == [], f"{writer} moves another pad"
        assert not [1 for out, oe in r.chip.trace if oe & (out >> 8) & 3], f"{writer} drives a wire high"
        return r, wires.levels

    def outcome(r, dev, data):
        took = [byte for byte, *_ in dev.got]
        bad = [flags for _, *flags in dev.got if flags != [True, True]]
        if took == list(data) and not bad and not dev.errors and r.rx == [0] * len(data):
            return "right"
        return (f"the device took {hexes(took)} for {hexes(data)}, {len(bad)} with a wrong parity or stop bit, saw {len(dev.errors)} faults"
                + (f" (the first: {dev.errors[0][1]})" if dev.errors else "") + f"; the host popped {hexes(r.rx)}")

    six = [0xF4, 0x00, 0xFF, 0x55, 0xAA, 0xED]
    corners = [(high, low, wait) for high in (30, 50) for low in (30, 50) for wait in ((100, 1000, 10000) if full else (100,))]
    got = {w: {} for w in WRITERS}
    for high, low, wait in corners:
        for writer in WRITERS:
            dev = ps2.Device(high=high * us, low=low * us, wait=wait * us)
            r, _ = sent(writer, six, 6 * (400 + wait + 11 * (high + low) + 200) * us, dev)
            got[writer][f"CLK {high}/{low} us, clocking {wait} us after the request"] = outcome(r, dev, six)
    if all(v == "right" for w in WRITERS for v in got[w].values()):
        report.same("six bytes to a device at each corner of the protocol's clock times (30 and 50 us high and low), which begins to clock "
                    + ("100 us, 1 ms or 10 ms" if full else "100 us") + " after the request: the device takes every byte from both with the right parity bit and stop bit and sees no fault, and the host pops 0x00 for each")
    else:
        for what in got["first"]:
            if got["first"][what] != "right" or got["second"][what] != "right":
                report.diff(f"six bytes, {what}: first {got['first'][what]}; second {got['second'][what]}")

    data = random.Random(1).sample(range(256), 256 if full else 12)
    res = {}
    for writer in WRITERS:
        dev = ps2.Device()
        r, _ = sent(writer, data, len(data) * 1300 * us, dev)
        res[writer] = outcome(r, dev, data)
    report.both(f"{len(data)} different bytes one after the other, CLK 30/30 us", res["first"], res["second"])

    res = {}
    for writer in WRITERS:
        dev = ps2.Device(ack=False)
        r, _ = sent(writer, [0xF4, 0x35], 2 * 1500 * us, dev)
        res[writer] = f"the device took {hexes(b for b, *_ in dev.got)}, the host popped {hexes(r.rx)}"
    report.both("two bytes to a device that does not acknowledge", res["first"], res["second"])

    # the times on the wires, over the alignments of the device against the tick
    for writer in WRITERS:
        held, lead, after, before = set(), set(), set(), set()
        for shift in range(0, 50, 5 if full else 25):
            dev = ps2.Device(wait=100 * us + shift)
            r, levels = sent(writer, [0x35, 0xCA], 2 * 1300 * us, dev)
            c, d = zip(*levels)
            falls = [t for t in range(1, len(c)) if c[t - 1] and not c[t]]
            rises = [t for t in range(1, len(c)) if c[t] and not c[t - 1]]
            held.add(rises[0] - falls[0])
            lead.add(rises[0] - next(t for t in range(falls[0], rises[0]) if not d[t]))
            chip = [0 if (oe >> 1) & 1 else 1 for _, oe in r.chip.trace[-len(c):]]      # DAT as the chip alone drives it
            for t in [t for t in range(rises[0] + 1, falls[11]) if chip[t] != chip[t - 1]]:
                after.add(t - max(f for f in falls if f <= t))
                before.add(min(x for x in rises if x > t) - t)
        report.note(f"{writer}: CLK held low for {min(held) / us:.0f} to {max(held) / us:.0f} us (100 or more), DAT low {min(lead) / us:.1f} to {max(lead) / us:.1f} us before CLK is let go, "
                    f"a bit on DAT {min(after) / us:.1f} to {max(after) / us:.1f} us after CLK falls and {min(before) / us:.1f} us or more before it rises")

    # where the sheet is silent: no device
    res = {}
    for writer in WRITERS:
        r = Run(source(name, writer), idle={clk: 1, dat: 1})
        r.host.send(0xF4)
        r.clock(40000 * us, device=lambda t, out, oe: {})    # nothing else on the wires: the inputs stay high
        pulls = [name for k, name in ((0, "CLK"), (1, "DAT")) if (r.chip.trace[-1][1] >> k) & 1]
        res[writer] = f"after 40 ms the host has popped {hexes(r.rx)} and the program holds {' and '.join(pulls) or 'no wire'} low"
    report.both("no device on the wires (sheet silent)", res["first"], res["second"])

    # a device faster than the protocol allows, as the first program's tests use
    res = {}
    for writer in WRITERS:
        dev = ps2.Device(high=10 * us, low=10 * us, wait=20 * us, before=5 * us)
        r, _ = sent(writer, six, 6 * 1000 * us, dev)
        res[writer] = outcome(r, dev, six)
    report.both("six bytes to a device three times as fast as the protocol's fastest, CLK 10/10 us, clocking 20 us after the request", res["first"], res["second"])


# ---- I2C target

def i2c_target(report, full):
    sys.path.insert(0, str(REPO / "tests"))                 # the first program's bench: its controller, its bus and its cases
    import test_i2c_target_program as bench
    name, W, R = "i2c_target", bench.W, bench.R

    def run(writer, ops, tx=(), **how):
        """-> (what happened, in words that can be compared; the bench or None)"""
        try:
            b = bench.Bench(ops, tx, text=source(name, writer), limit=600_000, **how)
        except AssertionError as fault:
            return f"no end: {str(fault).splitlines()[0][:110]}", None    # the first line: pytest adds more
        try:
            bus = "; ".join(" ".join(f"{byte:02x}{'+' if ack else '-'}" for byte, ack in transfer) for transfer in b.decoded())
        except ValueError:                                  # a transfer broken off inside a byte: what the controller saw
            bus = f"ACKs to the bytes written {''.join('+' if ack else '-' for ack in b.ctl.acks)}, read {hexes(b.ctl.read)}"
        return f"bus [{bus}] host popped [{hexes(b.host.rx, 40)}]" + (" RX_OVF" if b.e.rx_ovf else "") + (f", {len(b.e.tx)} byte(s) left in the TX FIFO" if b.e.tx else ""), b

    held = {w: 0 for w in WRITERS}
    count = 0
    for rate in (100_000, 400_000):
        for what, (ops, tx, on_bus, rx) in bench.CASES.items():
            count += 1
            got = {}
            for writer in WRITERS:
                got[writer], b = run(writer, ops, tx, rate=rate)
                right = b and b.decoded() == on_bus and b.host.rx == rx and not b.e.tx and not b.e.rx_ovf
                got[writer] = "right" if right else got[writer]
                held[writer] += b.ctl.waited if b else 0
            if got["first"] != "right" or got["second"] != "right":
                report.diff(f"{what}, {rate // 1000} kHz: first {got['first']}; second {got['second']}")
    if not report.diffs:
        report.same(f"the {count} transfers of the first program's tests (writes, reads, repeated STARTs, other addresses, at 100 and 400 kHz): "
                    "the same bytes and ACKs on the bus from both, and the same bytes for the host")
    report.both("clocks for which the controller found SCL held low in those transfers, with both FIFOs ready", held["first"], held["second"])

    seeds, wrong = range(60 if full else 16), {w: [] for w in WRITERS}
    for seed in seeds:
        rng = random.Random(seed)
        ops, on_bus, rx, tx, theirs = bench.scenario(rng)
        rate, stretch = rng.choice([100_000, 400_000]), rng.choice([0, 7, 90])
        for writer in WRITERS:
            other = bench.i2c.Target(0x50, stretch=stretch, read=list(theirs))
            text, b = run(writer, ops, tx, other=other, rate=rate)
            if not (b and b.decoded() == on_bus and b.host.rx == rx and not b.e.rx_ovf):
                wrong[writer].append(f"seed {seed}: {text}")
    if any(wrong.values()):
        for writer in WRITERS:
            for text in wrong[writer][:3]:
                report.diff(f"random traffic, {writer} is wrong, {text}")
    else:
        report.same(f"{len(seeds)} runs of random traffic to the target, to a second device at 0x50 that stretches the clock, and to nobody: both right in every run")

    # a full RX FIFO, and an empty TX FIFO: nothing lost, nothing invented
    data = [(37 * k + 11) & 0xFF for k in range(40)]
    got = {w: run(w, ["S", W, *data, "P"], pop_from=150_000)[0] for w in WRITERS}
    report.both("forty bytes written while the host pops nothing for 3 ms", "all forty reach the host" if got["first"].count("+") == 41 and "OVF" not in got["first"] else got["first"],
                "all forty reach the host" if got["second"].count("+") == 41 and "OVF" not in got["second"] else got["second"])
    got = {w: run(w, ["S", R, "ack", "ack", "ack", "nack", "P"], [0x80, 0x7F, 0x00, 0xFF], push_from=20_000, frame=4000)[1] for w in WRITERS}
    report.both("a read of four bytes that the host pushes late and slowly: the bytes the controller reads",
                hexes(got["first"].ctl.read) if got["first"] else "no end", hexes(got["second"].ctl.read) if got["second"] else "no end")
    full_fifo = list(range(1, isa.FIFO_DEPTH))
    got = {w: run(w, ["S", W, *full_fifo, "S", R, "ack", "nack", "P"], [0xAA, 0x55], pop_from=60_000) for w in WRITERS}
    report.both("a read that begins while the RX FIFO is full (sheet silent on the address byte)",
                *(f"the controller reads {hexes(b.ctl.read)}, the host pops {len(b.host.rx)} bytes{', RX_OVF set' if b.e.rx_ovf else ''}, SCL held for {b.ctl.waited * NS // 1000} us"
                  if b else text for text, b in (got[w] for w in WRITERS)))

    # the target's own times on SDA, with a controller on its limits
    for rate in (100_000, 400_000):
        lim = bench.LIMITS_NS[rate]
        mixed, tx = ["S", W, 0xA5, 0x00, 0xFF, "S", R, "ack", "ack", "nack", "P", "S", R, "nack", "P"], [0x96, 0x69, 0x7F, 0x80]
        for writer in WRITERS:
            worst, waited, kept = dict(after_fall=10**9, valid=0, su_dat=10**9), 0, True
            for hd_dat in (0, 10):
                text, b = run(writer, mixed, tx, rate=rate, hd_dat=hd_dat)
                try:
                    edges = b.target_edges()
                except (AssertionError, AttributeError) as fault:
                    edges, kept = [], False
                    report.note(f"{writer}, {rate // 1000} kHz: {str(fault)[:120] or text}")
                waited += b.ctl.waited if b else 0
                for t, pulls, after_fall, before_rise, own in edges:
                    worst["after_fall"] = min(worst["after_fall"], after_fall)
                    worst["su_dat"] = min(worst["su_dat"], before_rise)
                    if not own:
                        worst["valid"] = max(worst["valid"], after_fall)
            ns = {k: v * NS for k, v in worst.items()}
            kept = kept and ns["after_fall"] >= lim["fall"] and ns["su_dat"] >= lim["su_dat"] and ns["valid"] <= lim["vd_dat"]
            report.note(f"{writer}, {rate // 1000} kHz: SDA moves {ns['after_fall']} ns or more after SCL falls (fall time {lim['fall']}), is valid within {ns['valid']} ns "
                        f"where the target does not hold SCL ({lim['vd_dat']} at most), and is set {ns['su_dat']} ns or more before SCL rises ({lim['su_dat']} at least): "
                        f"{'kept' if kept else 'NOT KEPT'}; SCL held for {waited * NS / 1000:.1f} us in all")

    # a transfer that is broken off inside a byte, then a whole write
    after = ["S", W, 0x5A, "P"]
    cases = {**{f"a write broken off by a START after {k} bits of a data byte": ["S", W, 0x11, "10110100"[:k], *after] for k in (1, 4, 7)},
             **{f"a write broken off by a STOP after {k} bits of a data byte": ["S", W, 0x11, "10110100"[:k], "P", *after] for k in (1, 4, 7)},
             "a transfer broken off by a START after 4 bits of the address byte": ["S", "1000", *after],
             "a read ended by a STOP after an ACK, with no NACK": ["S", R, "ack", "P", *after],
             "a read ended by a repeated START after an ACK, with no NACK": ["S", R, "ack", *after],
             "a read broken off by a STOP after 3 bits of a byte": ["S", R, "ack", "111", "P", *after]}
    for what, ops in cases.items():
        got = {w: run(w, ops, [0xFF, 0xFF, 0xFF])[0] for w in WRITERS}
        report.both(what + ", then a write of 0x5a", got["first"], got["second"])


CASES = {"uart_rx_parity": uart_rx_parity, "rc5_rx": rc5_rx, "bmc_tx": bmc_tx, "can_rx": can_rx, "ps2_tx": ps2_tx, "i2c_target": i2c_target}


def section(name, full=False):
    """One case's part of the report. -> (the text, the number of DIFF lines)"""
    report = Report(name)
    CASES[name](report, full)
    words = [len(asm.assemble(source(name, w)).words) for w in WRITERS]
    head = f"== {name}: first {words[0]} words, second {words[1]} words, {report.diffs} differences"
    return "\n".join([head] + report.lines) + "\n", report.diffs


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cases", nargs="*", metavar="case", help=f"{', '.join(CASES)}; default: all")
    parser.add_argument("--full", action="store_true", help="the long sweeps too")
    args = parser.parse_args()
    if set(args.cases) - set(CASES):
        parser.error(f"the cases are {', '.join(CASES)}")
    total = 0
    print(f"# Output of verification/two-writers/compare.py{' --full' if args.full else ''}, a script written by Claude; see the README beside it.\n")
    for name in args.cases or CASES:
        text, diffs = section(name, args.full)
        print(text, flush=True)
        total += diffs
    print(f"{total} differences in all")


if __name__ == "__main__":
    main()
