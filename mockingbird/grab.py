"""The host's side of naming a line on a board: programs/capture.s on an engine
behind a link, and the pieces that identify.search() asks for. Written by
Claude; see docs/ai-use.md.

    python -m mockingbird.grab PORT [engine] [quiet=0.25]

runs the search on the line at input 0 of the chip behind the serial port of
the Arty wrapper, and prints the answer. On the Arty input 0 is jc[0] while
sw[1] is down (docs/arty-brief.md). The engine is 0 to 3, and 0 if none is
named. The port is opened by mockingbird/host.py. Grab itself needs only a
link, which is what host.py calls one: link.frames(list of 24-bit numbers)
sends the frames back to back and gives (id, status, rx_head) of each, in
order. The bridge of the wrapper takes 64 in a row, a frame in 30 us at
1,000,000 baud, and the replies are read after the last was sent. Nothing is
known of the chip between two calls.

A capture ends when the line has rested for `quiet` seconds, 0.25 if not
said. So a line that sends short messages with longer rests between them
gives one message to a capture, and that may be too little for a name: say
quiet=SECONDS with more than the rest. On a line where nothing moves there is
no answer before four captures of 10 s, counted in frames: 40 s on a link
that never pauses, and over 6 minutes when the PC gets the replies of a call
16 ms late. The command ends with 0 after an answer, also "cannot tell",
with 1 when the link or the chip did not answer as they must, and with 2
when the port could not be opened.

    python -m mockingbird.grab lines SEED EACH known|nothing [pause=LO:HI] [frame=1500] [window=64] [rows.jsonl]

needs no board: the drawn lines of mockingbird/lines.py through Grab on a
link without a chip, with a pause of LO to HI milliseconds between two calls.
It prints the table of "A host for a board" in docs/naming-a-signal.md.

What the host can know. capture.s never waits, so on a fast line the FIFO of
16 fills, a byte is lost, and RX_OVF is in the status of the next frame. The
FIFO was full at the loss. So from the first status with RX_OVF on, the next
15 bytes were pushed before the lost one, or 16 if the frame before had found
the FIFO empty. The host keeps those and starts the program again with CLR:
that is a piece, with nothing lost inside. This holds however long the frames
take and however long the link is silent between two calls. A slow link gets
short pieces of a fast line: the bytes that it popped before it learned of
the loss, and the 15 or 16 after them.

When the FIFO has been empty for 520 ticks and more, the line is in a phase
too long to count. The host adds the 255 that the program would push at the
end of that phase, and ends the capture: that byte is what shows the level
at rest.

OnALine is a link without a chip: capture.s on a line as mockingbird/lines.py
has it, a FIFO of 16, and frames that take as long as it is told. The tests
hold it against the model with the same host on both, and the table of slow
hosts in docs/naming-a-signal.md comes from it.
"""
import json
import random
import sys
import time
from collections import Counter, deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from mockingbird import asm, isa, lines
from mockingbird.capture import LONG

CAPTURE = Path(__file__).resolve().parent.parent / "programs" / "capture.s"
POP = isa.CMD_POP << 21
QUIET = 520                             # ticks without a byte: capture.s is in a phase that it will push as 255
ENGINES = 4


class GrabError(Exception):
    pass


def cfg(eng, name, value):
    return isa.CMD_CFG << 21 | eng << 19 | isa.CFG[name] << 16 | value


class Grab:
    """grab = Grab(link); identify.search(grab). grab(clkdiv) runs capture.s at that CLKDIV and gives the pieces.

    frame: the seconds that the link takes for a frame, and window: the frames it takes in one call. A capture ends
    after `seconds` of frames, `most` bytes or `pieces` pieces, or when bytes have come and then none for `quiet`
    seconds: then the line is at rest, and .rested[clkdiv] is True. lines.grab(), the host of the tests of the tool,
    goes on after a rest; this one gets only the first message of a line that rests for longer between two. Time is
    counted in frames, so a link that is silent between two calls makes a capture longer than this says. eng: 0 to 3,
    GrabError for another, before a frame is sent."""

    def __init__(self, link, eng=0, program=None, window=64, frame=30e-6, hz=50e6, seconds=10.0, quiet=0.25, most=4000,
                 pieces=32):
        if not isinstance(eng, int) or eng not in range(ENGINES):   # 4 would make a PEEK of every POP
            raise GrabError(f"engine {eng!r}: the chip has engines 0 to {ENGINES - 1}")
        self.link, self.eng, self.window, self.frame, self.hz = link, eng, window, frame, hz
        self.seconds, self.quiet, self.most, self.pieces = seconds, quiet, most, pieces
        self.program = program or asm.assemble(CAPTURE.read_text())
        self.loaded = False
        self.cut = {}                       # CLKDIV -> (pieces of its last capture, how many ended at a lost byte)
        self.rested = {}                    # CLKDIV -> did its last capture end because the line was at rest

    def frames(self, words):
        """No more than `window` frames in a call of the link"""
        replies = []
        for at in range(0, len(words), self.window):
            replies += self.link.frames(words[at:at + self.window])
        ours = sum(reply[0] == isa.HOST_ID for reply in replies)
        if not len(words) == len(replies) == ours:
            raise GrabError(f"{len(words)} frames sent, {len(replies)} answered, {ours} of them with the chip's ID")
        return replies

    def load(self):
        """Stops the engine and writes the program and every config register of the first bank: one that the program
        does not set is 0, and the write to POLY clears POLYH, so nothing is left of the program that ran before. The
        other engines are not touched: one that still has a LINK from this engine's RX FIFO takes its bytes, and the
        command line resets the chip first."""
        e, prog = self.eng, self.program
        settings = {**dict.fromkeys(("START", "SHIFT", "JMPPIN", "LINK", "POLY"), 0), **prog.cfg}
        words = [cfg(e, "CTRL", 0), cfg(e, "PTR", 0)] + [isa.CMD_PROG << 21 | e << 19 | word for word in prog.words]
        words += [cfg(e, name, value) for name, value in settings.items() if name != "CLKDIV"]
        if any(status & isa.ST_RUNNING for _, status, _ in self.frames(words)[1:]):
            raise GrabError("the engine did not stop, so the program is not loaded")
        self.loaded = True

    def stop(self):
        self.frames([cfg(self.eng, "CTRL", 0)])

    def __call__(self, clkdiv):
        if not self.loaded:
            self.load()
        e, limit = self.eng, int(self.seconds / self.frame)
        rest = max(int(self.quiet / self.frame), int(QUIET * clkdiv / self.hz / self.frame) + 2)
        out, n, sent, cut, at_rest = [], 0, 0, 0, False
        first = [cfg(e, "CTRL", 0), cfg(e, "CLKDIV", clkdiv)]                       # CLKDIV only while it is stopped
        while n < self.most and len(out) < self.pieces and sent < limit:
            head = first + [cfg(e, "CTRL", isa.CTRL_RUN | isa.CTRL_CLR)]            # a new piece from the next fall on
            piece, before, more, empty, first, at_rest = [], False, None, 0, [], False
            while more != 0 and not at_rest and n + len(piece) < self.most and sent < limit:
                pops = max(0, self.window - len(head))
                replies, head = self.frames(head + [POP | e << 19] * pops)[len(head):], []
                sent += pops
                for _, status, byte in replies:
                    valid = bool(status & isa.ST_RX_VALID)
                    if more is None and status & isa.ST_RX_OVF:
                        more = 15 if before else 16         # the FIFO was full when the byte was lost
                    if valid:
                        piece.append(byte)
                        empty, more = 0, more and more - 1
                    else:
                        empty += 1
                        more = more and 0                   # cannot be: the FIFO was full. The piece ends here
                        at_rest = empty >= rest and bool(piece or out)
                    before = valid
                    if more == 0 or at_rest or n + len(piece) >= self.most:
                        break
            if at_rest and piece and n + len(piece) < self.most:
                piece.append(LONG)
            if piece:
                out.append(piece[:self.most - n])
                n += len(out[-1])
                cut += more == 0
            if at_rest:
                break
        self.cut[clkdiv], self.rested[clkdiv] = (len(out), cut), at_rest
        return out

    def lost(self, clkdiv):
        """Was a byte lost in the last capture at this CLKDIV? Then the link was too slow for the line, and what the
        tool had is pieces that end where a byte was lost. A piece that did not end so is the last of its capture,
        so this is every capture of two pieces and more, and one of a single piece that ended at a loss."""
        return self.cut.get(clkdiv, (0, 0))[1] > 0


class OnALine:
    """A link with capture.s on a line behind it and no chip: lines.pushes() is the program, the FIFO holds 16, and a
    frame takes the status at its clock LATCH and acts at its clock APPLY, as lines.host() has it. STALLED, which the
    chip shows while the program waits for an edge, is always 0 here. frame: the clocks
    from one frame to the next in a call; gap: the clocks between two calls, a number or a function that gives one.
    The line begins again at the frame that writes CLKDIV, so that every capture gets it from its beginning, as with
    lines.grab(); past clock `end` of it the line stays as it is. .t is the clock of the next frame, and .starts lists
    the first clock of the program after each CTRL with RUN and CLR, counted from the beginning of the line."""

    def __init__(self, line, end, frame=1500, gap=0):
        assert frame >= lines.FRAME
        self.line, self.end, self.frame, self.gap, self.t, self.zero = line, end, frame, gap, 0, 0
        self.clkdiv, self.running, self.fifo, self.ovf = 1, False, deque(), False
        self.pushed, self.k, self.begin, self.upto, self.starts = [], 0, 0, 0, []

    def wait(self, seconds):
        self.t += int(seconds * lines.HZ)

    def until(self, clock):
        """The pushes of the clocks before this one"""
        clock -= self.zero
        if not self.running:
            return
        if clock > self.upto and self.upto < self.end:
            self.upto = min(self.end, max(clock, self.begin + 2 * (self.upto - self.begin)) + 200 * self.clkdiv)
            self.pushed = lines.pushes(self.line, self.clkdiv, self.begin, self.upto) if self.begin < self.end else []
        while self.k < len(self.pushed) and self.pushed[self.k][0] < clock:
            if len(self.fifo) == 16:
                self.ovf = True
            else:
                self.fifo.append(self.pushed[self.k][1])
            self.k += 1

    def frames(self, words):
        out = []
        for word in words:
            cmd, reg, data = word >> 21, word >> 16 & 7, word & 0xFFFF
            self.until(self.t + lines.LATCH)
            valid = bool(self.fifo)
            status = (valid * isa.ST_RX_VALID | self.running * isa.ST_RUNNING | isa.ST_TX_EMPTY
                      | (len(self.fifo) == 16) * isa.ST_RX_FULL | self.ovf * isa.ST_RX_OVF)
            out.append((isa.HOST_ID, status, self.fifo[0] if valid else 0))
            self.until(self.t + lines.APPLY)
            if cmd == isa.CMD_POP and valid:
                self.fifo.popleft()
            elif cmd == isa.CMD_CFG and reg == isa.CFG["CLKDIV"]:
                assert not self.running, "OnALine has no CLKDIV for a running program"
                self.clkdiv, self.zero = data, self.t
            elif cmd == isa.CMD_CFG and reg == isa.CFG["CTRL"]:
                self.until(self.t + lines.START)        # the engine has the write a clock later
                self.running = bool(data & isa.CTRL_RUN)
                if data & isa.CTRL_CLR:
                    self.fifo.clear()
                    self.ovf = False
                    if self.running:
                        self.begin = self.upto = self.t + lines.START - self.zero
                        self.pushed, self.k = [], 0
                        self.starts.append(self.begin)
            self.t += self.frame
        self.t += self.gap() if callable(self.gap) else self.gap
        return out


WARNING = ("Bytes were lost in this capture: the link is too slow for this line. The tool had pieces that end "
           "where a byte was lost, and an answer from such pieces is wrong more often. See \"A host for a board\" in "
           "docs/naming-a-signal.md.")
RESTED = ("The line rested for {quiet:g} s and the capture ended there. If it sends short messages with longer rests "
          "between them, say quiet=SECONDS with more than the rest.")
WAIT = ("Looking at input 0 through engine {eng}. On a line where nothing moves this takes 40 s, and minutes on a link "
        "that pauses between two calls.")


def on_a_board(link, eng=0, **settings):
    """The search on the line at input 0 of the chip behind this link, one of mockingbird/host.py. settings are
    Grab's. -> the lines to print. host.HostError or GrabError when the link or the chip did not answer as they
    must; for an engine that the chip does not have, before anything is sent."""
    from mockingbird import identify
    grab = Grab(link, eng, **settings)
    link.reset()
    answer = identify.search(grab)
    grab.stop()
    return ([answer.text] + [WARNING] * grab.lost(answer.clkdiv)
            + [RESTED.format(quiet=grab.quiet)] * (answer.family is None and any(grab.rested.values()))
            + [f"{answer.bits:.0f} bits of evidence, where a name takes {identify.NEED}; CLKDIV {answer.clkdiv}, tried "
               f"{', '.join(map(str, answer.tried))}"])


def one(job):
    """One drawn line through Grab on OnALine -> a row as lines.one() gives it, with what Grab says of its pieces"""
    from mockingbird import identify
    seed, name, k, frame, window, low, high = job
    line, truth = lines.draw(seed, name, k)
    plain = (str, int, float, type(None))
    row = {"draw": name, "k": k, "truth": {key: x for key, x in truth.items() if isinstance(x, plain)}}
    if len(line.edges) < 3:
        return dict(row, verdict="right", note="nothing moves", text="", warned=False)
    rng = random.Random(f"{seed} {name} {k} gaps")
    link = OnALine(line, line.edges[-1] + 200000, frame, lambda: rng.randint(low, high))
    grab = Grab(link, window=window, frame=frame / lines.HZ)
    answer = identify.search(grab)
    verdict, note = lines.verdict(line, truth, answer)
    return dict(row, verdict=verdict, note=note, family=answer.family, text=answer.text, bits=round(answer.bits, 1),
                clkdiv=answer.clkdiv, cut=grab.cut.get(answer.clkdiv), warned=grab.lost(answer.clkdiv))


def pause(text):
    """'1:3' or '16', in milliseconds -> the least and the most clocks between two calls"""
    low, high = (round(float(x) * lines.HZ / 1000) for x in (text.split(":") * 2)[:2])
    return low, high


def drawn(argv):
    """python -m mockingbird.grab lines ...: the table, a line for each kind, and under how many answers the warning
    of lost bytes stands"""
    named = dict(frame="1500", window="64", pause="0:0")
    named.update(x.split("=", 1) for x in argv if "=" in x)
    argv = [x for x in argv if "=" not in x]
    if len(argv) not in (3, 4) or argv[2] not in ("known", "nothing") or set(named) != {"frame", "window", "pause"}:
        sys.exit(__doc__)
    low, high = pause(named["pause"])
    names = [f.__name__ for f in dict.fromkeys(lines.KNOWN if argv[2] == "known" else lines.NOTHING)]
    jobs = [(argv[0], name, k, int(named["frame"]), int(named["window"]), low, high)
            for name in names for k in range(int(argv[1]))]
    began = time.time()
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(one, jobs, chunksize=4))
    if len(argv) == 4:
        with open(argv[3], "w") as out:
            out.writelines(json.dumps(row) + "\n" for row in rows)
    verdicts = ("right", "not named", "wrong")
    total = Counter()
    for key, counts in sorted(lines.table(rows).items()):
        total += counts
        print(key.ljust(44), *(f"{counts[x]:5}" for x in verdicts))
    print("all".ljust(44), *(f"{total[x]:5}" for x in verdicts), f"  {time.time() - began:.0f} s")
    warned = Counter(row["verdict"] for row in rows if row["warned"])
    print("of them with the warning".ljust(44), *(f"{warned[x]:5}" for x in verdicts))


def main(argv, **settings):
    """settings: Grab's, for a test that cannot wait for 4,000 lengths. -> the exit code: 0 after an answer, 1 when
    the link or the chip did not answer as they must, 2 when the port could not be opened"""
    if len(argv) > 1 and argv[1] == "lines":
        return drawn(argv[2:])
    named = [x.split("=", 1) for x in argv[1:] if "=" in x]
    argv = [x for x in argv if "=" not in x]
    try:
        eng = int(argv[2]) if len(argv) == 3 else 0
        settings = {**settings, **{key: float(value) for key, value in named}}
    except ValueError:
        sys.exit(__doc__)
    if len(argv) not in (2, 3) or eng not in range(ENGINES) or any(key != "quiet" for key, _ in named):
        sys.exit(__doc__)
    if not all(0 < settings[key] < float("inf") for key, _ in named):
        sys.exit(__doc__)
    from mockingbird import host
    try:
        port = host.open_serial(argv[1])
    except ImportError:
        print("pyserial is not installed in this Python: pip install pyserial")
        return 2
    except OSError as error:
        print(f"cannot open {argv[1]}: {error}")
        return 2
    print(WAIT.format(eng=eng), file=sys.stderr)
    try:
        print(*on_a_board(host.SerialLink(port), eng, **settings), sep="\n")
    except (host.HostError, GrabError) as error:
        print(error)
        return 1
    finally:
        port.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
