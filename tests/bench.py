"""A bench for the model tests of the programs added from 12-27 on. Written
by Claude; see docs/ai-use.md. Not a test file.

Run puts one program in the model with a host paced like the real port.
clock() runs it and can put levels on the inputs, from lists or from a
device: a function that is given what the chip drives and returns input
levels, which is how an open-drain wire or a pad read back is made. The
engine's _exec is wrapped to list what it executed, as tests/test_ps2.py
does, and model.py stays as it is."""
from pathlib import Path

from mockingbird import asm, isa, model

PROGS = Path(__file__).resolve().parents[1] / "programs"


def source(name):
    return (PROGS / f"{name}.s").read_text()


def fail(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


def hexes(data):
    return bytes(data).hex(" ") or "nothing"


class Run:
    """.seen lists (clock, name, arg) of every instruction executed."""

    def __init__(self, text, pop=False, frame=model.Host.FRAME, idle=None, **cfg):
        self.prog = asm.assemble(text)
        self.chip = model.Chip()
        for pin, level in (idle or {}).items():
            self.chip.set_input(pin, level)
        self.chip.clock(4)                      # the idle levels are through the synchronizer before the start
        self.chip.load(self.prog, **cfg)
        self.chip.start()
        self.e, self.host = self.chip.engines[0], model.Host(self.chip, pop=pop, frame=frame)
        self.seen, self.inputs = [], []
        execute = self.e._exec

        def watched(word, inp):
            done = execute(word, inp)
            if done:
                op, _, arg = isa.decode(word)
                self.seen.append((len(self.chip.trace), isa.OPNAME[op] if op < len(isa.OPNAME) else "NOP", arg))
            return done

        self.e._exec = watched

    def send(self, *data):
        self.host.send(*data)
        return self

    def clock(self, n=None, levels=None, device=None):
        """n clocks, or as many as the lists in levels are long. levels:
        {pin: [level per clock]}. device(t, out, oe) -> {pin: level} is
        called before every clock with what the chip drove after the last."""
        chip, host, pins = self.chip, self.host, self.chip.pins
        n = n if n is not None else max(len(line) for line in levels.values())
        for k in range(n):
            if levels:
                for pin, line in levels.items():
                    if k < len(line):
                        pins.set_input(pin, line[k])
            if device:
                for pin, level in device(len(chip.trace), pins.out, pins.oe).items():
                    pins.set_input(pin, level)
            self.inputs.append(pins.inp)
            host.clock()
            chip.clock()
        return self

    def out(self, pin):
        return self.chip.pin_trace(pin)

    def oe(self, pin):
        return self.chip.oe_trace(pin)

    def wire(self, pin):
        """An open-drain wire on a uio pad, per clock: low while the chip
        pulls it low, else the level the test put on the input."""
        return [0 if (oe >> (pin - 8)) & 1 and not (out >> pin) & 1 else (inp >> pin) & 1
                for (out, oe), inp in zip(self.chip.trace[-len(self.inputs):], self.inputs)]

    @property
    def rx(self):
        return self.host.rx

    def clr(self):
        self.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)

    def fill(self, *data):
        """RUN = 0, these bytes pushed into the TX FIFO, RUN = 1: for a line
        that is faster than the host port."""
        assert len(data) <= isa.FIFO_DEPTH
        self.e.host_cfg(isa.CFG["CTRL"], 0)
        self.send(*data)
        while self.host.tx:
            self.clock(self.host.frame)
        self.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        return self

    def moved(self, but=()):
        """'' when no output or enable moved except those of the pins in
        but; else the first clock at which one did."""
        keep = sum(1 << pin for pin in but)
        for t, (out, oe) in enumerate(self.chip.trace):
            if out & ~keep or oe & ~(keep >> 8):
                return f"at clock {t} the outputs are {out:#06x} and the enables {oe:#04x}: more than pins {sorted(but)} moved"
        return ""

    def used(self):
        """The names of the executed instructions that look at a pin."""
        return sorted({name for _, name, arg in self.seen
                       if name == "WAIT" or (name == "IN" and not arg & 0x80) or (name == "JMP" and arg >> 5 in (6, 7))})


def readback(pins, delay=1):
    """A device for clock(): each of these uio pads reads its own driven
    level, as a pad does: with delay 1 the level it drives after a clock is
    at its input before the next, with 2 a clock later. An undriven pad
    reads 1."""
    assert delay >= 1
    was = []

    def device(t, out, oe):
        was.append({pin: (out >> pin) & 1 if (oe >> (pin - 8)) & 1 else 1 for pin in pins})
        return was[-delay] if len(was) >= delay else {}

    return device
