"""What one lost clock edge costs the PS/2 receiver with the parity check,
programs/ps2_rx_parity.s: the numbers of the table in note 9 of
docs/flexibility-probe.md. Written by Claude; see docs/ai-use.md.

    python verification/ps2-lost-edge/lost_edge.py > verification/ps2-lost-edge/results.txt
    python verification/ps2-lost-edge/lost_edge.py --lines 44        short.txt, which tests/test_lost_edge.py holds

The first takes about 7 minutes with CPython and a few seconds with PyPy.

Three versions of the program read the same lines: before.s (the program until
12-28), inhibit-only.s (with the one instruction for the inhibit pulse and no
wait; it was never in programs/) and the program as it is. A line is 30 frames
from a keyboard or a mouse, and one falling edge of CLK is missing in the
fourth, fifth or sixth frame: CLK stays high for that clock. The program runs
in the model's own engine with one tick for each microsecond, so every level
lasts a whole number of ticks and every edge comes at a tick.

The lines are made up here by the rules below. They are not recordings.
- Typed letters: one of the 26 letter keys or the space bar goes down and up,
  three frames: the key, F0, the key. There is 1.5 ms of idle line before the
  first, 1.5 ms before F0 and 1.08 ms before the last, about the pauses of the
  keyboard without a PC in tests/recordings.
- One key held: the same byte again and again, 1.5 ms apart.
- A mouse: packets of three bytes, each byte any of the 256, 60 us between the
  bytes of a packet and 1.5 ms between packets.
Each line has one clock for all its frames, CLK low and high for 30, 40 or 50
us each, and DAT moves in the middle of the high time. The lost edge is each of
the eleven of a frame in turn, by the number of the line. The other choices
come from Python's random.Random with the number of the line as its seed.

With a PC: typed letters as above, 1.5 ms before a key's first frame and
0.58 ms before the other two, and 1 us after CLK rose at the end of every
frame the PC pulls it low, for 505 us and after F0 for 240 us, about as in
tests/recordings/ps2_keyboard_asdfgh.sr. Counted once with the lost edge one
of the ten after the start bit's and once with any of the eleven.

What is counted. Frames lost: from the frame with the lost edge to the last
frame that the program does not push as it was sent. Wrong bytes: what it
pushes in that time. Not back: the last frame of the line is among the lost.
While one key is held every frame is the same byte, so a frame counts as read
when that byte is pushed for it, whichever edges the program took for it.
"""
import argparse
import random
import statistics
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
from mockingbird import asm, isa, model  # noqa: E402

# scan code set 2: q w e r t y u i o p, a s d f g h j k l, z x c v b n m, space
KEYS = [0x15, 0x1D, 0x24, 0x2D, 0x2C, 0x35, 0x3C, 0x43, 0x44, 0x4D, 0x1C, 0x1B, 0x23, 0x2B, 0x34, 0x33, 0x3B, 0x42, 0x4B,
        0x1A, 0x22, 0x21, 0x2A, 0x32, 0x31, 0x3A, 0x29]
FRAMES = 30
VERSIONS = {"until 12-28": HERE / "before.s", "the inhibit alone": HERE / "inhibit-only.s",
            "with the wait": HERE.parent.parent / "programs" / "ps2_rx_parity.s"}


def engine(prog):
    """The model's engine with the program loaded and one tick a clock."""
    e = model.Engine(None)
    for reg, val in prog.cfg.items():
        e.host_cfg(isa.CFG[reg], val)
    for w, word in enumerate(prog.words):
        e.mem[w] = word
    e.clkdiv, e.pc, e.run = 1, e.start, True
    return e


def pushed(prog, runs):
    """runs: [(level of CLK, level of DAT, ticks)] -> the bytes the program pushes"""
    e, out = engine(prog), []
    clk, dat = prog.pins["CLK"], prog.pins["DAT"]
    for c, d, n in runs:
        v = c << clk | d << dat
        for _ in range(n):
            e.clock(v)
            while e.rx:
                out.append(e.rx.popleft())
    return out


def frame(byte, half, idle, skip=None):
    """idle ticks of both lines high, then eleven clocks. DAT changes in the middle of the high time. skip: the
    number of the falling edge that is lost, from 0; CLK stays high for that clock."""
    level = [0] + [byte >> k & 1 for k in range(8)] + [1 - bin(byte).count("1") % 2, 1]
    runs, last = [(1, 1, idle)], 1
    for k, bit in enumerate(level):
        runs += [(1, last, half // 2), (1, bit, half - half // 2), (0 if k != skip else 1, bit, half)]
        last = bit
    return runs + [(1, 1, half // 2)]


def drawn(kind, seed):
    """-> (the bytes of the line, the low and the high time of its clock, the number of the frame that loses an edge)"""
    rng, data = random.Random(seed), []
    while len(data) < FRAMES:
        if kind == "typed letters":
            key = rng.choice(KEYS)
            data += [key, 0xF0, key]
        elif kind == "one key held":
            data += [KEYS[seed % len(KEYS)]]
        else:
            data += [rng.randrange(256) for _ in range(3)]
    return data, rng.choice((30, 40, 50)), 3 + rng.randrange(3)


def cost(prog, kind, seed):
    """A host that only listens -> (frames lost, wrong bytes pushed, whether the last frame is among the lost)"""
    data, half, hurt = drawn(kind, seed)
    runs = []
    for n, byte in enumerate(data):
        if kind == "one key held" or n % 3 == 0:
            idle = 1500
        elif kind == "typed letters":
            idle = 1080 if n % 3 == 2 else 1500
        else:
            idle = 60
        runs += frame(byte, half, idle, seed % 11 if n == hurt else None)
    got = pushed(prog, runs + [(1, 1, 3000)])
    assert got[:hurt] == data[:hurt], "the frames before the lost edge have to be read"
    got, after, right = got[hurt:], data[hurt:], 0
    while right < min(len(got), len(after)) and got[-1 - right] == after[-1 - right]:
        right += 1
    return len(after) - right, len(got) - right, right == 0


def with_pc(prog, seed, every_edge):
    """A PC that holds CLK low after every frame -> what became of the frame that lost an edge"""
    data, half, hurt = drawn("typed letters", seed)
    edge = seed % 11 if every_edge else 1 + seed % 10
    runs = []
    for n, byte in enumerate(data):
        whole = frame(byte, half, 1500 if n % 3 == 0 else 580, edge if n == hurt else None)
        runs += whole[:-1] + [(1, 1, 1), (0, 1, 240 if byte == 0xF0 else 505)]
    got = pushed(prog, runs + [(1, 1, 3000)])
    if got[:hurt] != data[:hurt]:
        return "nothing right from the first pulse on"
    rest = got[hurt:]
    if rest == data[hurt + 1:]:
        return "dropped"
    if rest == data[hurt:]:
        return "right"
    if len(rest) == len(data) - hurt and rest[1:] == data[hurt + 1:]:
        return "a wrong byte"
    return "more than that frame wrong"


def report(lines):
    progs = {name: asm.assemble(path.read_text()) for name, path in VERSIONS.items()}
    out = [f"One lost clock edge in each of {lines} lines of {FRAMES} frames, a host that only listens"]
    for kind in ("typed letters", "one key held", "a mouse"):
        for name, prog in progs.items():
            r = [cost(prog, kind, seed) for seed in range(lines)]
            lost, wrong = [a for a, _, _ in r], [b for _, b, _ in r]
            out.append(f"{kind:14} {name:18} frames lost: mean {statistics.mean(lost):5.1f}, median {statistics.median(lost):4}, most {max(lost):2};"
                       f" wrong bytes: mean {statistics.mean(wrong):4.1f}, most {max(wrong):2}, at least one in {sum(w > 0 for w in wrong) * 100 / lines:3.0f} %"
                       f" of the lines; not back at the end of the line in {sum(c for *_, c in r) * 100 / lines:3.0f} %")
    for every_edge in (False, True):
        out.append(f"With a PC that holds CLK low after every byte, typed letters, {lines} lines, the lost edge "
                   + ("any of the eleven" if every_edge else "not the start bit's") + ": what becomes of that frame")
        for name, prog in progs.items():
            c = Counter(with_pc(prog, seed, every_edge) for seed in range(lines))
            out.append(f"{name:18} " + ", ".join(f"{what} {c[what] * 100 / lines:3.0f} %" for what in
                                                ("dropped", "right", "a wrong byte", "more than that frame wrong", "nothing right from the first pulse on")))
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--lines", type=int, default=1100)
    print(report(parser.parse_args().lines), end="")
