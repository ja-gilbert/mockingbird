"""Run one program on the Python model of the chip and show what the pins do.
Written by Claude; see docs/ai-use.md. Needs Python 3.8 or later and nothing
else: no Verilog, no simulator, no package to install.

    python -m mockingbird.run programs/uart_tx.s --push 0x55
    python -m mockingbird.run programs/uart_rx.s --pop --drive 1=1:20us,0:8.64us,1:8.64us,0:8.64us,1
    python -m mockingbird.run --help

The program is assembled, loaded into engine 0 with its .cfg lines, cleared
and started. Time 0 is the clock edge at which the engine starts. The host
pushes the bytes of --push as fast as the chip's host port can take them,
one byte every 196 clocks. The run ends when nothing more can happen, or
after --time.

What it prints: the listing, every pin that moved as a list of levels with
how long each lasted, a chart of the same, what the host popped, and where
the engine stands at the end. --vcd writes a file for GTKWave, Surfer or
PulseView.

How an input gets its level:
  - inputs 0 to 4 (ui_in) read 0 unless --drive or --loop gives them a level;
    5, 6 and 7 are the host port's and stay 0 here;
  - inputs 8 to 15 are the bidirectional pads (uio). A pad that the program
    drives reads its own level. A pad that it does not drive reads what
    --drive or --loop puts on it, or 1 with --pullup, or 0;
  - --loop IN=OUT is a wire to an input. From 0 to 7, OUT is one of the pins
    that the chip always drives. From 8 to 15 it is a pad, and the input reads
    the level on that pad's wire: what the program drives while it drives, and
    otherwise what --drive or the pull-up gives the pad, or nothing.
The chip's synchronizer then adds its two clocks, as docs/isa-v0.md says: a
level that is on the wire before clock edge t is seen by an instruction that
executes at edge t + 2 or later. A time in the output is a clock edge: a level
listed from 100 clocks on is there from edge 100, so before edge 101, and the
first instruction that can see it completes at edge 103.

This file only watches the model in mockingbird/model.py. What the model does
with an instruction is decided there.
"""
import argparse
import re
import shutil
import sys

from . import asm, isa, model

UNITS = {"ns": 1e-9, "us": 1e-6, "ms": 1e-3, "s": 1.0}
LIMIT = "20ms"          # where a run ends that never comes to rest
SETTLE = 4              # clocks before time 0, so that the first levels are through the synchronizer
HOST_PINS = (isa.HOST_CS, isa.HOST_SCK, isa.HOST_MOSI)
# What --cfg takes, each with its highest value: the names and widths of a .cfg line.
CFG_TOP = {"CLKDIV": 0xFFFF, "START": 0xFF, "LAST": 0xFF, "SHIFT": 3, "JMPPIN": 15, "LINK": 7,
           "POLY": 0xFFFF, "POLYH": 0xFFFF}


class RunError(Exception):
    pass


# ---- what the command line says

def clocks(text, hz, clkdiv=1):
    """'100us', '2.5ms', '40ns', '1s' -> clocks at hz, to the nearest one.
    A bare number is clocks, and a number with 't' is ticks of clkdiv clocks."""
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(ns|us|ms|s|t|)", text.strip())
    if not m:
        raise RunError(f"bad time {text!r}: write 250us, 1.5ms, 40ns, 2s, 12t (ticks) or a number of clocks")
    number, unit = m.groups()
    if unit == "":
        if "." in number:
            raise RunError(f"bad time {text!r}: a number of clocks is whole")
        return int(number)
    if unit == "t":
        return round(float(number) * max(clkdiv, 1))
    return round(float(number) * UNITS[unit] * hz)


def number(text):
    text = text.strip()
    if not re.fullmatch(r"[0-9]+|0[xX][0-9a-fA-F]+", text):
        raise RunError(f"bad number {text!r}: decimal digits, or 0x and hex digits")
    return int(text, 16 if text[:2] in ("0x", "0X") else 10)


def byte_list(text):
    """'0x55,3 0xff' -> [0x55, 3, 0xff]"""
    out = [number(part) for part in re.split(r"[,\s]+", text.strip()) if part]
    for b in out:
        if b > 255:
            raise RunError(f"{b} is not a byte")
    return out


def pin_index(text, pins):
    """A pin by its number or by the name a .pin line gave it."""
    text = text.strip()
    if text in pins:
        return pins[text]
    idx = number(text)
    if idx >= isa.NPINS:
        raise RunError(f"pin {idx} does not exist: pins are 0 to {isa.NPINS - 1}")
    return idx


def wave(text, hz, clkdiv):
    """'1:100us,0:50us,1' -> [(clock at which the level begins, level)], level 0, 1 or None for
    'z', a pad that nothing outside drives. The last level stays."""
    if text.startswith("@"):
        with open(text[1:]) as f:
            text = " ".join(line.split("#", 1)[0] for line in f)
    steps, t = [], 0
    for part in [p for p in re.split(r"[,\s]+", text.strip()) if p]:
        level, _, span = part.partition(":")
        if level not in ("0", "1", "z"):
            raise RunError(f"bad level {level!r} in {part!r}: 0, 1 or z, then a colon and how long it lasts")
        steps.append((t, None if level == "z" else int(level)))
        if span:
            n = clocks(span, hz, clkdiv)
            if n < 1:
                raise RunError(f"{part!r} lasts less than one clock")
            t += n
    if not steps:
        raise RunError("an empty waveform")
    return steps


def settings(prog, given):
    """The config registers of a run: the program's .cfg lines, with those of --cfg in
    their place. START and LAST share a register and are two names here, as in an
    assembler file. given: {name: value}. -> what Chip.load takes, {name: value to print}"""
    shown = {**prog.cfg, **prog.cfg2}
    start = shown.get("START", 0)
    if start >> 8:
        shown["START"], shown["LAST"] = start & 0xFF, start >> 8
        if not shown["START"]:
            del shown["START"]
    shown.update(given)
    load = {name: value for name, value in shown.items() if name not in ("START", "LAST")}
    if "START" in shown or "LAST" in shown:
        load["START"] = shown.get("LAST", 0) << 8 | shown.get("START", 0)
    return load, shown


# ---- the run

class Result:
    """What a run showed. changes: [(clock, out, oe, wire)], where wire holds two
    bits for each of the 16 pins: bit i is the level on the wire of pin i as an
    input sees it, and bit 16 + i is set while nothing gives that wire a level."""

    def __init__(self):
        self.changes = []
        self.end = 0
        self.why = ""
        self.pushed = []        # (clock, byte) when the port took it
        self.popped = []        # (clock, byte)
        self.refused = 0
        self.executed = []      # (clock, pc, word) with --trace
        self.notes = []
        self.fights = {}        # pad -> first clock at which it drove 1 against a 0 from outside


def run(prog, push=(), pop=False, time=None, limit=None, drive=None, loop=None, pullup=(),
        cfg=None, trace=0):
    """Run an assembled Program on engine 0 of the model. Times are in clocks.
    drive: {pin: [(clock, level)]}, loop: {input pin: output pin}. -> Result, Engine"""
    drive, loop = dict(drive or {}), dict(loop or {})
    for pin, src in loop.items():
        if pin in HOST_PINS:
            raise RunError(f"--loop {pin}={src}: inputs 5, 6 and 7 are the host port's")
        if pin in drive:
            raise RunError(f"--loop {pin}={src}: --drive gives input {pin} its level already")
        if src == pin and pin >= 8:
            raise RunError(f"--loop {pin}={src}: a pad reads its own level without a wire")
        if src >= 8 and src in loop:
            raise RunError(f"--loop {pin}={src}: pad {src} gets its own level from --loop {src}={loop[src]}; "
                           f"wire input {pin} to that source")
    chip = model.Chip()
    pins, e = chip.pins, chip.engines[0]
    res = Result()
    events = sorted((t, pin, level) for pin, steps in drive.items() for t, level in steps)
    outside = {}                                    # pin -> the level --drive gives it now
    nxt = 0

    def wires():
        """The level on each wire, and which wires have none."""
        out, oe = pins.out, pins.oe
        level = floating = 0
        for pin in range(isa.NPINS):
            given = outside.get(pin)
            if pin >= 8 and (oe >> (pin - 8)) & 1:
                bit = (out >> pin) & 1
                if bit and given == 0 and pin not in res.fights:
                    res.fights[pin] = now[0]
            elif pin in loop:
                src = loop[pin]
                if src < 8 or (oe >> (src - 8)) & 1:
                    bit = (out >> src) & 1            # the chip drives the far end of the wire
                elif outside.get(src) is not None:
                    bit = outside[src]
                elif src in pullup:
                    bit = 1
                else:                                 # a pad that nobody drives, and no pull-up on it
                    bit, floating = 0, floating | 1 << pin
            elif given is not None:
                bit = given
            elif pin in pullup:
                bit = 1
            else:
                bit, floating = 0, floating | 1 << pin
            level |= bit << pin
        return level | floating << 16

    now = [0]                                       # the clock the run has reached
    while nxt < len(events) and events[nxt][0] <= 0:
        outside[events[nxt][1]] = events[nxt][2]
        nxt += 1
    pins.inp = wires() & 0xFFFF
    chip.clock(SETTLE)
    chip.trace.clear()
    chip.load(prog, **(cfg or {}))
    chip.start()
    host = model.Host(chip, pop=pop)
    host.send(*push)

    loaded = len(prog.words)
    past = []
    execute = e._exec

    def watched(word, inp):
        pc = e.pc
        done = execute(word, inp)
        if done:
            if pc >= loaded and not past:
                past.append(pc)
                res.notes.append(f"at clock {now[0] + 1} the engine executed word {pc}, which this program did not "
                                 "load. The model has zeros there, a jump to the start of the page. On the chip the "
                                 "word is whatever was loaded before, or undefined after power-up. After word "
                                 f"{isa.LAST_DEFAULT} comes word 0, or after the word that .cfg LAST names.")
            if len(res.executed) < trace:
                res.executed.append((now[0] + 1, pc, word, e.x, e.y, e.isr, e.osr))
        return done

    e._exec = watched

    def note(t, out, oe, wire):
        """One entry for a clock: an input that changes at the clock at which the chip
        moves a pin replaces the entry that the chip's move made."""
        if res.changes and res.changes[-1][0] == t:
            res.changes.pop()
        res.changes.append((t, out, oe, wire))

    out, oe, wire = pins.out, pins.oe, wires()
    note(0, out, oe, wire)
    left, got = len(host.tx), 0
    quiet = 0
    rest = 2 * max(e.clkdiv, 1) + 8               # clocks an engine has to wait, after the last thing
                                                  # that could wake it, before the run ends
    t = 0
    while True:
        if time is not None and t >= time:
            res.why = "the time given with --time is over"
            break
        if time is None:
            if t >= limit:
                res.why = (f"the program was still at work after {limit} clocks, where a run without --time ends; "
                           "give a longer --time to see more")
                break
            if quiet >= rest and nxt >= len(events) and not host.tx and host._t == 0 and not (pop and e.rx):
                res.why = ("nothing more can happen: the engine waits, the host has nothing left to push "
                           "and no input changes any more")
                break
        if nxt < len(events) and events[nxt][0] <= t:
            while nxt < len(events) and events[nxt][0] <= t:
                outside[events[nxt][1]] = events[nxt][2]
                nxt += 1
            new = wires()
            quiet = 0
            if new != wire:
                wire = new
                note(t, out, oe, wire)
        pins.inp = wire & 0xFFFF
        host.clock()
        chip.clock()
        chip.trace.clear()
        t += 1
        now[0] = t
        if pins.out != out or pins.oe != oe:
            out, oe, wire = pins.out, pins.oe, wires()
            note(t, out, oe, wire)
        quiet = quiet + 1 if (e.stalled and not counting(e)) or not e.run else 0
        if len(host.tx) != left:
            left = len(host.tx)
            res.pushed.append((t, push[len(push) - left - 1]))
            quiet = 0                               # the engine has not seen this byte yet
        if len(host.rx) != got:
            res.popped.append((t, host.rx[-1]))
            got = len(host.rx)
            quiet = 0
    res.end = t
    res.refused = host.refused
    return res, e


def counting(e):
    """A stalled engine stands at a WAIT with a limit: X counts down, and it goes on by itself."""
    op, _, arg = isa.decode(e.mem[e.pc])
    return op == isa.WAIT and bool(arg & isa.WAIT_LIMIT)


# ---- what is shown

def signals(res, prog, drive, loop, pullup, only=None):
    """The lines worth showing: [(name, pin, kind)], kind 'out' for a pin the chip alone
    drives, 'pad' for a bidirectional pad, 'in' for an input that was given a level."""
    names = {}
    for name, idx in prog.pins.items():
        names.setdefault(idx, []).append(name)
    moved_out = moved_oe = 0
    first = res.changes[0]
    for _, out, oe, _ in res.changes:
        moved_out |= out ^ first[1] | out
        moved_oe |= oe
    rows = []
    for pin in range(isa.NPINS):
        label = "/".join(names.get(pin, []))
        if pin < 8:
            if (moved_out >> pin) & 1:
                rows.append((f"out {pin} {label}".strip(), pin, "out"))
            if pin in drive or pin in loop:
                rows.append((f"in {pin} {label}".strip(), pin, "in"))
        elif (moved_oe >> (pin - 8)) & 1 or pin in drive or pin in pullup or pin in loop:
            rows.append((f"pad {pin} {label}".strip(), pin, "pad"))
    if only is not None:
        rows = [row for row in rows if row[1] in only]
    return rows


def levels(res, pin, kind):
    """[(clock, level)] for one line, one entry where the level changes: 0, 1 or 'z'."""
    out = []
    for t, o, oe, wire in res.changes:
        if kind == "out":
            level = (o >> pin) & 1
        elif (wire >> (16 + pin)) & 1:
            level = "z"
        else:
            level = (wire >> pin) & 1
        if not out or out[-1][1] != level:
            out.append((t, level))
    return out


def span(n, hz, digits=4):
    """A number of clocks as a time, to four places after the point: at 50 MHz
    that is exact up to a second."""
    s = n / hz
    for unit, size in (("s", 1.0), ("ms", 1e-3), ("us", 1e-6)):
        if s >= size:
            text = f"{s / size:.{digits}f}".rstrip("0").rstrip(".")
            return f"{text} {unit}"
    return f"{s * 1e9:.{digits}f}".rstrip("0").rstrip(".") + " ns"


def runs_text(points, end, hz, clkdiv, most):
    """The levels of a line with how long each lasted."""
    parts = []
    for k, (t, level) in enumerate(points):
        until = points[k + 1][0] if k + 1 < len(points) else end
        n = until - t
        ticks = f" = {n // clkdiv} tick{'s' if n != clkdiv else ''}" if clkdiv > 1 and n % clkdiv == 0 and n else ""
        last = " (to the end)" if k + 1 == len(points) else ""
        parts.append(f"{level} for {span(n, hz)}{ticks}{last}")
    if len(parts) > most:
        cut = len(parts) - most
        parts = parts[:most] + [f"... and {cut} more: --all shows them, --vcd writes them to a file"]
    return parts


def chart(rows, res, hz, start, end, width):
    """One row of characters a line: _ low, - high, . not driven, | more than one edge in the
    column, / and \\ one edge: in the column, or at its left end."""
    width = max(20, width)
    per = max(1, -(-(end - start) // width))
    cols = -(-(end - start) // per)
    lines = []
    label = max([len(name) for name, _, _ in rows] + [4])
    for name, pin, kind in rows:
        points = levels(res, pin, kind)
        row, k = [], 0
        for c in range(cols):
            a, b = start + c * per, min(end, start + (c + 1) * per)
            while k + 1 < len(points) and points[k + 1][0] < a:
                k += 1
            inside = [points[k][1]]                 # the level before this column, then those in it
            j = k + 1
            while j < len(points) and points[j][0] < b:
                inside.append(points[j][1])
                j += 1
            if c == 0 and len(inside) > 1 and points[k + 1][0] == a:
                inside = inside[1:]                 # nothing is before the first column
            if len(inside) == 1:
                row.append({0: "_", 1: "-", "z": "."}[inside[0]])
            elif len(inside) == 2 and "z" in inside:
                row.append({0: "_", 1: "-", "z": "."}[inside[1]])
            elif len(inside) == 2:
                row.append("/" if inside[1] else "\\")
            else:
                row.append("|")
        lines.append(f"{name:<{label}}  {''.join(row)}")
    ruler, marks = [" "] * cols, ""
    step = max(1, cols // 5)
    for c in range(0, cols, step):
        text = "|" + span(start + c * per, hz, digits=2).replace(" ", "")
        if c + len(text) <= cols:
            ruler[c:c + len(text)] = text
    marks = "".join(ruler)
    lines.append(f"{'':<{label}}  {marks}")
    lines.append(f"{'':<{label}}  one column is {per} clock{'s' if per > 1 else ''} = {span(per, hz)}."
                 " _ low, - high, / \\ an edge, | more than one, . not driven")
    return lines


def write_vcd(path, rows, res, hz):
    """A value change dump of the shown lines, in units of one picosecond."""
    step = round(1e12 / hz)
    ids = {pin_kind: chr(33 + k) for k, pin_kind in enumerate((pin, kind) for _, pin, kind in rows)}
    at = {}
    for name, pin, kind in rows:
        for t, level in levels(res, pin, kind):
            at.setdefault(t, []).append(f"{level}{ids[(pin, kind)]}")
    with open(path, "w") as f:
        f.write("$timescale 1ps $end\n$scope module mockingbird $end\n")
        for name, pin, kind in rows:
            f.write(f"$var wire 1 {ids[(pin, kind)]} {re.sub(r'[^A-Za-z0-9_]+', '_', name)} $end\n")
        f.write("$upscope $end\n$enddefinitions $end\n")
        for t in sorted(at):
            f.write(f"#{t * step}\n" + "\n".join(at[t]) + "\n")
        f.write(f"#{res.end * step}\n")


def source(prog, pc):
    """The line of a word, with a label that stands on a line of its own before it."""
    for addr, _, src in prog.listing:
        if addr == pc:
            own = [name for name, at in prog.labels.items() if at == pc and not src.startswith(name + ":")]
            return " ".join([f"{name}:" for name in own] + [src])
    return None


def where(e, prog):
    """Where the engine stands, in words."""
    line = source(prog, e.pc) or "a word this program did not load"
    op = isa.decode(e.mem[e.pc])[0]
    if not e.run:
        state = "stopped"
    elif e.stalled:
        why = {isa.WAIT: "its pin does not have the level it waits for"
                         + (f", and its limit is {e.x} more ticks" if counting(e) else ""),
               isa.PULL: "the TX FIFO is empty: it waits for a byte from the host",
               isa.PUSH: "the RX FIFO is full: it waits for the host to pop (--pop)"}.get(op, "")
        state = f"waiting ({why})"
    else:
        state = "running"
    return (f"engine: {state} at word {e.pc}: {line}\n"
            f"        X = {e.x}, Y = {e.y}, ISR = {e.isr:#04x}, OSR = {e.osr:#04x}, "
            f"TX FIFO holds {len(e.tx)}, RX FIFO holds {len(e.rx)}"
            + (", RX_OVF is set: a byte was dropped because the RX FIFO was full" if e.rx_ovf else ""))


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="python -m mockingbird.run",
        description="Run one program on the Python model of the chip and show what the pins do.",
        epilog="A time is a number with ns, us, ms or s, a number with t for ticks (CLKDIV clocks), or a bare "
               "number of clocks. A pin is its number, 0 to 15, or the name a .pin line of the program gives it. "
               "The comment at the top of mockingbird/run.py says how inputs get their levels.")
    ap.add_argument("program", help="the assembler file, such as programs/uart_tx.s")
    ap.add_argument("--push", default="", metavar="BYTES",
                    help="bytes the host pushes for the program to PULL, such as 0x55,0x0f,7")
    ap.add_argument("--pop", action="store_true", help="the host pops what the program PUSHes, and it is printed")
    ap.add_argument("--time", metavar="TIME", help="how long to run; without it the run ends when nothing more "
                                                   f"can happen, or after {LIMIT}")
    ap.add_argument("--drive", action="append", default=[], metavar="PIN=WAVE",
                    help="levels for an input from outside: LEVEL:TIME,LEVEL:TIME,...,LEVEL such as "
                         "1=1:100us,0:8.68us,1. The last level stays. On a pad, z means that nothing outside "
                         "drives it. PIN=@FILE reads the list from a file, where # starts a comment")
    ap.add_argument("--loop", action="append", default=[], metavar="IN=OUT",
                    help="wire an output pin to an input pin, such as 1=0: input 1 reads what output 0 drives. "
                         "With a pad as OUT, 8 to 15, the input reads the level on that pad's wire")
    ap.add_argument("--pullup", default="", metavar="PINS",
                    help="pads with a pull-up, such as 8,9: a pad that nobody drives reads 1")
    ap.add_argument("--cfg", action="append", default=[], metavar="NAME=VALUE",
                    help="a config register in place of the program's .cfg line, such as CLKDIV=27")
    ap.add_argument("--hz", type=float, default=50e6, help="the chip's clock in Hz, 50000000 unless given")
    ap.add_argument("--show", metavar="PINS", help="show only these pins")
    ap.add_argument("--window", metavar="FROM:TO", help="the part of the run that the chart shows, as two times")
    ap.add_argument("--width", type=int, help="columns of the chart; the width of the terminal unless given")
    ap.add_argument("--all", action="store_true", help="list every level of a line, however many there are")
    ap.add_argument("--trace", type=int, nargs="?", const=200, default=0, metavar="N",
                    help="list the first N instructions executed (200 if N is left out) with the registers after each")
    ap.add_argument("--vcd", metavar="FILE", help="write the shown lines to a VCD file")
    args = ap.parse_args(argv)

    try:
        with open(args.program) as f:
            prog = asm.assemble(f.read())
        cfg = {}
        for item in args.cfg:
            name, _, value = item.partition("=")
            name, top = name.upper(), CFG_TOP.get(name.upper())
            if top is None:
                raise RunError(f"--cfg {item}: the registers are CLKDIV, START, LAST, SHIFT, JMPPIN, LINK, POLY and POLYH")
            cfg[name] = number(value)
            low = 1 if name == "LAST" else 0
            if not low <= cfg[name] <= top:
                raise RunError(f"--cfg {item}: {name} is {low} to {top}")
        cfg, shown = settings(prog, cfg)
        clkdiv = max(shown.get("CLKDIV", 0), 1)
        hz = args.hz
        drive, loop = {}, {}
        for item in args.drive:
            pin, _, text = item.partition("=")
            idx = pin_index(pin, prog.pins)
            if idx in HOST_PINS:
                raise RunError(f"--drive {item}: inputs 5, 6 and 7 are the host port's")
            drive[idx] = wave(text, hz, clkdiv)
        for item in args.loop:
            inp, _, out = item.partition("=")
            loop[pin_index(inp, prog.pins)] = pin_index(out, prog.pins)
        pullup = {pin_index(p, prog.pins) for p in re.split(r"[,\s]+", args.pullup) if p}
        for pin in pullup:
            if pin < 8:
                raise RunError(f"--pullup {pin}: only the pads, 8 to 15, can be left undriven; give an input a level with --drive")
        only = None if args.show is None else {pin_index(p, prog.pins) for p in re.split(r"[,\s]+", args.show) if p}
        time = None if args.time is None else clocks(args.time, hz, clkdiv)
        res, e = run(prog, push=byte_list(args.push), pop=args.pop, time=time, limit=clocks(LIMIT, hz),
                     drive=drive, loop=loop, pullup=pullup, cfg=cfg, trace=args.trace)
    except (asm.AsmError, RunError, OSError) as err:
        sys.exit(f"{args.program}: {err}")

    out = []
    out.append(f"{args.program}: {len(prog.words)} of {isa.DEPTH} words")
    for addr, word, _ in prog.listing:
        out.append(f"  {addr:2d}: {word:04x}  {source(prog, addr)}")
    out.append("config: " + (", ".join(f"{k} = {v}" for k, v in shown.items()) or "nothing set")
               + f". A tick is {clkdiv} clock{'s' if clkdiv > 1 else ''} = {span(clkdiv, hz)} at {hz / 1e6:g} MHz.")
    out.append("")
    if res.executed:
        out.append("executed (the time is the clock edge that completes the instruction; the registers are as it leaves them):")
        for t, pc, word, x, y, isr, osr in res.executed:
            src = source(prog, pc) or f"{word:#06x}, not loaded"
            out.append(f"  {span(t, hz):>12}  {pc:2d}: {src:<40.40} X={x:<3} Y={y:<3} ISR={isr:#04x} OSR={osr:#04x}")
        out.append("")
    for t, b in res.pushed:
        out.append(f"host: the port took {b:#04x} at {span(t, hz)}")
    if res.refused:
        out.append(f"host: {res.refused} push frame{'s' if res.refused > 1 else ''} found the TX FIFO full and had to be sent again")
    if args.pop:
        out.append("host: popped " + (", ".join(f"{b:#04x} at {span(t, hz)}" for t, b in res.popped) or "nothing"))
    rows = signals(res, prog, drive, loop, pullup, only)
    out.append(f"ran for {res.end} clocks = {span(res.end, hz)}: {res.why}")
    out.append("")
    if not rows:
        out.append("No pin moved and no input was driven.")
    for name, pin, kind in rows:
        what = {"out": "what the chip drives", "in": "the level given to this input",
                "pad": "the level on the wire; z: nobody drives it, and it reads 0"}[kind]
        if kind == "in" and loop.get(pin, 0) >= 8:
            what = f"the level on the wire of pad {loop[pin]}; z: nobody drives it, and the input reads 0"
        out.append(f"{name} ({what}), from time 0:")
        parts = runs_text(levels(res, pin, kind), res.end, hz, clkdiv, 10 ** 9 if args.all else 60)
        out.extend("  " + p for p in parts)
    if rows:
        start, end = 0, res.end
        if args.window:
            a, _, b = args.window.partition(":")
            try:
                start, end = clocks(a, hz, clkdiv), min(res.end, clocks(b, hz, clkdiv))
            except RunError as err:
                sys.exit(f"--window: {err}")
            if not start < end:
                sys.exit("--window: the first time has to be before the second, and inside the run")
        width = (args.width or shutil.get_terminal_size((100, 24)).columns) - max(len(r[0]) for r in rows) - 3
        out.append("")
        out.extend(chart(rows, res, hz, start, end, width))
    out.append("")
    out.append(where(e, prog))
    for pin, t in sorted(res.fights.items()):
        out.append(f"note: at {span(t, hz)} pad {pin} drove 1 while --drive put a 0 on it. On a board that is a "
                   "short circuit; here the chip's level is shown.")
    for note in res.notes:
        out.append("note: " + note)
    if args.vcd:
        if rows:
            write_vcd(args.vcd, rows, res, hz)
            out.append(f"wrote {args.vcd}")
        else:
            out.append(f"did not write {args.vcd}: there is no line to put in it")
    print("\n".join(out))
    return res


if __name__ == "__main__":
    main()
