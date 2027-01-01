"""Runs a program in the model with a recording on its pins, at the full
length of the recording. Written by Claude; see docs/ai-use.md.

A recording lasts up to some seconds, and the model takes about a second for
200,000 clocks, 4 ms. But most of the time nothing happens: the lines rest
and the engine counts its divider or a delay, waits for a level, or goes round
a loop that looks at a pin. Player passes over such times in one step and lets
the model execute the clocks in between. The outcome is the one of the model
on every clock; tests/test_player.py compares the two.

The host moves one byte in the time of one frame of the port, 196 clocks: it
pops when there is a byte and pushes when there is none and room."""
from collections import deque

from mockingbird import asm, isa, model
from mockingbird.recording import CLOCK


def clock(recording, sample):
    """The first clock that is not before a sample, as in recording.play()."""
    return -(-sample * CLOCK // recording.rate)


def line(recording, name, since=0):
    """A channel for Player.play(): [(clock, level)], counted from the clock
    since: the level at that clock, then every change after it."""
    level, samples = recording.lines[name]
    out = [(0, level)]
    for sample in samples:
        level ^= 1
        at = clock(recording, sample) - since
        if at <= 0:
            out = [(0, level)]
        else:
            out.append((at, level))
    return out


class Player:
    """program: its text, or what asm.assemble() makes of it. push: the bytes
    for its TX FIFO, up to 16 of them there before the start. cfg: registers
    set after the program's own.

    .rx: [(clock, byte)] of every pop. .pads: [(clock, outputs, enables)] of
    every change. .now: the clocks since the start."""

    def __init__(self, program, push=(), **cfg):
        self.chip = model.Chip()
        self.chip.load(asm.assemble(program) if isinstance(program, str) else program, **cfg)
        self.chip.start()
        self.engine, self.pins = self.chip.engines[0], self.chip.pins
        self.push, self.rx, self.pads = deque(push), [], [(0, 0, 0)]
        self.now = self.free = 0                    # free: the clock from which the port takes a new frame
        while self.push and self.engine.push(self.push[0]):
            self.push.popleft()

    def play(self, lines, clocks, until=None):
        """Runs for so many clocks. lines: {pin: [(clock, level)]}, counted
        from now. until(outputs, enables), called when a pad has changed, ends
        the run by returning True. -> self"""
        engine, pins, end = self.engine, self.pins, self.now + clocks
        coming = deque(sorted((self.now + at, pin, level) for pin, line in lines.items() for at, level in line))
        known, when, looks, enough = None, 0, 0, 1  # for the loops: a state, its clock, instructions since, and how many to wait
        while self.now < end:
            while coming and coming[0][0] <= self.now:
                pins.set_input(*coming.popleft()[1:])
                known = None
            serve = bool(engine.rx) or bool(self.push) and len(engine.tx) < isa.FIFO_DEPTH
            # the inputs rest, at least until. With the line unit on no clock is passed over: its bit clock runs
            if pins.inp == pins.s1 == pins.s2 and not self.chip.line.cfg & isa.LINE_ON:
                rest = min(end, coming[0][0] if coming else end, max(self.free, self.now) if serve else end) - self.now
                idle = self._idle()
                if rest and idle != 0:
                    self._count(rest if idle is None else min(rest, idle))
                    continue
                if rest:                            # the engine executes; has it been in this state, with these inputs?
                    state = self._state()
                    if state == known:              # then it goes round, and whole rounds change nothing
                        self.now += rest // (self.now - when) * (self.now - when)
                        known = None
                        continue
                    if known is None or looks == enough:
                        enough = 1 if known is None else 2 * enough
                        known, when, looks = state, self.now, 0
                    looks += 1
            if serve and self.now >= self.free:
                if engine.rx:
                    self.rx.append((self.now, engine.rx.popleft()))
                else:
                    engine.push(self.push.popleft())
                self.free = self.now + model.Host.FRAME
                known = None
            self.chip.clock()
            self.now += 1
            if (pins.out, pins.oe) != self.pads[-1][1:]:
                self.pads.append((self.now, pins.out, pins.oe))
                if until and until(pins.out, pins.oe):
                    break
        return self

    @property
    def bytes(self):
        """What the host has popped."""
        return [byte for _, byte in self.rx]

    def _idle(self):
        """The clocks until the engine executes something that can change its
        state, if the inputs rest; None: it never does."""
        e = self.engine
        if e.stalled and not e.delay:               # it tries the same instruction again on every tick
            op, _, arg = isa.decode(e.mem[e.pc])
            if (op == isa.WAIT and not arg & isa.WAIT_LIMIT and self.pins.s2 >> (arg & 15) & 1 != arg >> 7 or op == isa.PULL and not e.tx
                    or op == isa.PUSH and len(e.rx) == isa.FIFO_DEPTH):
                return None
        divider = max(e.clkdiv, 1)
        return divider - 1 - e.cnt + e.delay * divider

    def _count(self, clocks):
        """The clocks in which only the divider and the delay count."""
        e = self.engine
        ticks, e.cnt = divmod(e.cnt + clocks, max(e.clkdiv, 1))
        e.delay = max(0, e.delay - ticks)
        self.now += clocks

    def _state(self):
        """Everything that decides what the engine does next, while the
        inputs and the host rest."""
        e = self.engine
        return (e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.step, e.delay, e.cnt, e.stalled, len(e.tx), len(e.rx), e.rx_ovf,
                self.pins.out, self.pins.oe)
