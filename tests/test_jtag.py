"""Checks for programs/jtag.s, the JTAG bit pump. The program, mockingbird/jtag.py
and these tests were written by Claude (docs/ai-use.md).

The program runs in the model with a host paced like the real port and
jtag.Tap on its pins. No run has a clock budget: a run ends when every byte is
pushed, a byte is popped for each and the engine waits for the next one.

Expected values come from IEEE 1149.1 (the state diagram, and what a capture,
a shift and an update do) and from the header of the program. Where a number
is only what the program does, the test says "measured". The standard gives
no times: they belong to each part's data sheet, so no time here is a limit
from a source. Tap, Session and measure() are our own, so the first tests
check them on waveforms written out by hand."""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, jtag, model

SOURCE = (Path(__file__).resolve().parents[1] / "programs" / "jtag.s").read_text()
WAITING = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY
ID = 0xC0DEB1A5                 # the IDCODE the tests give the target
PATTERN = 0b1011001110001011    # 16 bits for BYPASS
DATA, BYPASS = jtag.Tap.DATA, 0x1F


def tap(div=1, width=12, **more):
    """A target with a data register as wide as session() needs, that asks for
    one tick of set-up and hold and two ticks of TCK high and low. That is
    less than the program gives (measured in test_the_claims_of_the_header),
    so an error from it is a change of the program."""
    return jtag.Tap(ID, width, setup=div, hold=div, high=2 * div, low=2 * div, **more)


class Bench:
    """The program in the model, a paced host and a target on its pins. Per
    clock: .tck, .tms, .tdi and .tdo are the levels on the wires, .waits says
    the engine was stalled, and .ins lists the clocks at which an IN executed.
    The clock of an IN is not on the pins: the engine's _exec is wrapped here,
    as tests/test_swd.py does, and model.py stays as it is."""

    def __init__(self, target, frame=model.Host.FRAME, text=SOURCE, **cfg):
        self.prog, self.target = asm.assemble(text), target
        self.chip = model.Chip()
        self.chip.load(self.prog, **cfg)
        self.chip.start()
        self.e, self.host = self.chip.engines[0], model.Host(self.chip, pop=True, frame=frame)
        self.tck, self.tms, self.tdi, self.tdo, self.waits, self.ins, self.fullest = [], [], [], [], [], [], 0
        execute = self.e._exec

        def watched(word, inp):
            if isa.decode(word)[0] == isa.IN:
                self.ins.append(len(self.tck) - 1)
            return execute(word, inp)

        self.e._exec = watched

    def clock(self):
        out, pin = self.chip.pins.out, self.prog.pins
        self.tck.append(out >> pin["TCK"] & 1)
        self.tms.append(out >> pin["TMS"] & 1)
        self.tdi.append(out >> pin["TDI"] & 1)
        self.tdo.append(self.target.step(self.tck[-1], self.tms[-1], self.tdi[-1]))
        self.chip.set_input(pin["TDO"], self.tdo[-1])
        self.waits.append(self.e.stalled)
        self.host.clock()
        self.chip.clock()
        self.fullest = max(self.fullest, len(self.e.rx))

    def go(self, data, pop_from=0):
        """Push these bytes and run until a byte is popped for each and the engine
        has waited for the next one for three frames. The host pops nothing in
        the first pop_from clocks."""
        self.host.send(*data)
        t0, want, quiet = len(self.tck), len(self.host.rx) + len(data), 0
        limit = pop_from + 4 * self.host.frame * (len(data) + 20)
        while quiet < 3 * self.host.frame:
            if len(self.tck) - t0 >= limit:
                raise AssertionError(
                    f"no end after {limit} clocks: the host popped {len(self.host.rx)} of {want} bytes and has"
                    f" {len(self.host.tx)} still to push; the engine is at word {self.e.pc} with status {self.e.status():#04x}")
            self.host.pop = len(self.tck) - t0 >= pop_from
            self.clock()
            done = not self.host.tx and len(self.host.rx) >= want and self.e.status() == WAITING
            quiet = quiet + 1 if done else 0
        return self

    def times(self):
        """{name: (smallest, largest)} from jtag.measure, in clocks."""
        return {name: (lo[0], hi[0]) for name, (lo, hi) in jtag.measure(self.tck, self.tms, self.tdi, self.ins).items()}


def session():
    """Reset, IDCODE, the data register written twice and read back, and 16
    bits through BYPASS. -> (the Session, what each scan shifts out, what the
    target's Updates take)"""
    s = jtag.Session().reset().idle()
    s.dr(0, 32)                             # IDCODE is the instruction after a reset
    s.ir(DATA).dr(0xA5C, 12).dr(0x3A3, 12)  # Capture-IR gives 00001; the register is 0 at first, then what was written
    s.ir(BYPASS).dr(PATTERN, 17)            # one bit that captures 0: the pattern comes back one cycle late
    return s, [ID, 1, 0, 0xA5C, 1, PATTERN << 1], [("IR", DATA), ("DR", 0xA5C), ("DR", 0x3A3), ("IR", BYPASS)]


def popped(s, shifted):
    """The bytes a host pops for this session: the bits of each scan in their
    cycles and 0 in every other cycle, because Tap drives 0 outside the shift
    states. The lower four bits are 0: the header does not promise that, it
    is what PUSH leaves (measured)."""
    tdo = [0] * len(s.pairs)
    for (_, first, n), value in zip(s.scans, shifted):
        tdo[first:first + n] = [value >> k & 1 for k in range(n)]
    return [sum(bit << (4 + k) for k, bit in enumerate(tdo[n:n + 4])) for n in range(0, len(tdo), 4)]


def problems(b, s, shifted, updates=None, states=True):
    """What a finished run got wrong, in the words of the protocol -> [text]"""
    wrong, rx = [], b.host.rx
    if len(rx) * 4 != len(s.pairs):
        return [f"the host popped {len(rx)} bytes for {len(s.pairs)} cycles, one byte is four cycles"]
    for (kind, first, n), got, want in zip(s.scans, s.read(jtag.unpack(rx)), shifted):
        if got != want:
            wrong.append(f"the {kind} scan of {n} bits from cycle {first} read {got:#x}, not {want:#x}")
    if not wrong and rx != popped(s, shifted):
        k = next(k for k, pair in enumerate(zip(rx, popped(s, shifted))) if pair[0] != pair[1])
        wrong.append(f"popped byte {k} is {rx[k]:#04x}, not {popped(s, shifted)[k]:#04x}: a bit outside the scans")
    if states and b.target.states[-len(s.states):] != s.states:
        seen = b.target.states[-len(s.states):]
        k = next((k for k, pair in enumerate(zip(seen, s.states)) if pair[0] != pair[1]), min(len(seen), len(s.states)))
        wrong.append(f"after cycle {k} the target is in {(seen + ['no state'])[k]}, the host means {s.states[k]}"
                     f" ({len(b.target.states)} rising edges seen)")
    if updates is not None and b.target.updates != updates:
        wrong.append(f"the target's Updates took {b.target.updates}, not {updates}")
    if b.target.errors:
        wrong.append(f"the target saw {len(b.target.errors)} timing errors, the first at {b.target.errors[0]}")
    return wrong


def check(b, s, shifted, updates=None, states=True):
    wrong = "; ".join(problems(b, s, shifted, updates, states))
    if wrong:
        pytest.fail(wrong[:600], pytrace=False)


# ---- our own pieces, on waveforms written out by hand

def bits(text):
    return [int(c) for c in text.replace(" ", "")]


def wave(pairs):
    """One (TDI, TMS) pair per cycle the plain way: the pair for three clocks
    with TCK low, then two clocks with TCK high, and one clock low at the end.
    Cycle i rises at clock 5 i + 3 and falls at clock 5 i + 5. -> (tck, tms, tdi)"""
    tck = bits("00011" * len(pairs) + "0")
    tms = [tms for _, tms in pairs for _ in range(5)] + [pairs[-1][1]]
    tdi = [tdi for tdi, _ in pairs for _ in range(5)] + [pairs[-1][0]]
    return tck, tms, tdi


def test_pack_and_unpack():
    """The header: first pair in bits 1:0, TDI the lower bit; first TDO sample in bit 4."""
    assert jtag.pack([(1, 0), (0, 1), (1, 1), (0, 0)]) == [0b00_11_10_01]
    assert jtag.pack([(0, 0)] * 3 + [(0, 1)] + [(1, 0)] + [(0, 0)] * 3) == [0x80, 0x01]
    assert jtag.unpack([0b0010_0000, 0b1000_1111]) == [0, 1, 0, 0, 0, 0, 0, 1]
    with pytest.raises(AssertionError):
        jtag.pack([(0, 0)] * 5)


# TMS and the state it leads to, from Test-Logic-Reset, read off the state diagram of IEEE 1149.1 by hand.
# The walk uses each of the 32 arrows at least once.
WALK = [(0, "Run-Test/Idle"), (1, "Select-DR-Scan"), (0, "Capture-DR"), (0, "Shift-DR"), (0, "Shift-DR"),
        (1, "Exit1-DR"), (0, "Pause-DR"), (0, "Pause-DR"), (1, "Exit2-DR"), (0, "Shift-DR"), (1, "Exit1-DR"),
        (1, "Update-DR"), (1, "Select-DR-Scan"), (1, "Select-IR-Scan"), (0, "Capture-IR"), (0, "Shift-IR"),
        (0, "Shift-IR"), (1, "Exit1-IR"), (0, "Pause-IR"), (1, "Exit2-IR"), (0, "Shift-IR"), (1, "Exit1-IR"),
        (1, "Update-IR"), (0, "Run-Test/Idle"), (0, "Run-Test/Idle"), (1, "Select-DR-Scan"), (1, "Select-IR-Scan"),
        (1, "Test-Logic-Reset"), (1, "Test-Logic-Reset"), (0, "Run-Test/Idle"), (1, "Select-DR-Scan"),
        (0, "Capture-DR"), (1, "Exit1-DR"), (0, "Pause-DR"), (1, "Exit2-DR"), (1, "Update-DR"), (0, "Run-Test/Idle"),
        (1, "Select-DR-Scan"), (1, "Select-IR-Scan"), (0, "Capture-IR"), (1, "Exit1-IR"), (0, "Pause-IR"),
        (0, "Pause-IR"), (1, "Exit2-IR"), (1, "Update-IR"), (1, "Select-DR-Scan"), (1, "Select-IR-Scan"),
        (1, "Test-Logic-Reset")]


def test_the_sixteen_states():
    """Session and Tap both follow the walk above, through every arrow of the
    diagram. On the way the Tap shifts three bits of IDCODE out around a
    Pause: the register keeps its place while the TAP waits there."""
    s = jtag.Session()
    for tms, _ in WALK:
        s.step(tms, 1)
    states = [state for _, state in WALK]
    assert s.states == states
    assert len(set(zip(["Test-Logic-Reset"] + states, [tms for tms, _ in WALK]))) == 32 and len(jtag.NEXT) == 16
    target = jtag.Tap(ID)
    tdo = [target.step(*levels) for levels in zip(*wave(s.pairs))]
    assert target.states == states and target.errors == []
    shifting = [k for k in range(1, len(states)) if states[k - 1] == "Shift-DR"][:3]
    assert [tdo[5 * k + 3] for k in shifting] == [ID >> k & 1 for k in range(3)]       # TDO as it is at the rising edge
    assert target.updates == [("IR", 0b11100), ("IR", 0b00001)]    # 00001 captured and three ones shifted in from the top; then none


@pytest.mark.parametrize("delay", [0, 3])
def test_tap_by_hand(delay):
    """IDCODE after a reset, 00001 from Capture-IR, the data register read
    back and BYPASS, on the plain waveform. TDO first moves at the falling
    edge after the TAP enters Shift-DR, delay clocks late, and it is 0 in
    every cycle outside a scan."""
    s = jtag.Session().reset().idle().dr(0, 32).ir(DATA).dr(0b1011, 4).dr(0b0110, 4).ir(BYPASS).dr(0b01101, 5)
    target = jtag.Tap(ID, width=4, delay=delay)
    tdo = [target.step(*levels) for levels in zip(*wave(s.pairs))]
    samples = [tdo[5 * k + 3 + delay] for k in range(len(s.pairs) - 1)] + [0]   # at each rising edge, as late as TDO is
    assert s.read(samples) == [ID, 0b00001, 0, 0b1011, 0b00001, 0b11010]
    assert target.states == s.states and target.errors == []
    assert target.updates == [("IR", DATA), ("DR", 0b1011), ("DR", 0b0110), ("IR", BYPASS)]
    assert s.scans[0] == ("DR", 9, 32)                         # five cycles of reset, one idle, three into Shift-DR
    assert tdo.index(1) == 5 * 8 + 5 + delay                   # cycle 8 enters Shift-DR; bit 0 of the IDCODE is a 1
    scanned = {first + k for _, first, n in s.scans for k in range(n)}
    assert not any(samples[k] for k in range(len(samples)) if k not in scanned)


def test_tap_is_strict():
    """One error for each rule, with its clock, and none on the plain waveform."""
    clean = jtag.Tap(ID, setup=1, hold=1, high=2, low=3)
    for levels in zip(*wave(jtag.Session().reset().idle().dr(0x5, 3).pairs)):
        clean.step(*levels)
    assert clean.errors == []

    def errors(tck, tms, tdi, **limits):
        target = jtag.Tap(ID, **limits)
        for levels in zip(bits(tck), bits(tms), bits(tdi)):
            target.step(*levels)
        return target.errors

    still = "0000000000000"
    assert errors("0001100011000", "0001111111111", still, setup=1) == [
        "clock 3: TMS moved 0 clocks before TCK rose, the set-up time is 1"]
    assert errors("0001100011000", still, "0011111111111", setup=1) == []
    assert errors("0001100011000", still, "0000100000000", hold=2) == [       # it moves at clock 4 and back at clock 5
        "clock 4: TDI moved 1 clocks after TCK rose, the hold time is 2"]
    assert errors("0001000110000", still, still, high=2) == ["clock 4: TCK was high for 1 clocks, the least is 2"]
    assert errors("0001100110000", still, still, low=3) == ["clock 7: TCK was low for 2 clocks, the least is 3"]


def test_measure_by_hand():
    """Two bytes of four cycles, 2 clocks high and 3 low, 8 clocks of rest
    between them. TMS moves at clocks 2, 12 and 26, TDI at 7 and 31, and an IN
    executes one clock after each rising edge."""
    tck = bits("000 11 000 11 000 11 000 11 00000000 11 000 11 000 11 000 11 000")
    tms = bits("00" + "1" * 10 + "0" * 14 + "1" * 22)
    tdi = bits("0" * 7 + "1" * 24 + "0" * 17)
    assert jtag.edges(tck, 1) == [3, 8, 13, 18, 28, 33, 38, 43] and jtag.edges(tck, 0) == [5, 10, 15, 20, 30, 35, 40, 45]
    assert jtag.measure(tck, tms, tdi, ins=[4, 9, 14, 19, 29, 34, 39, 44]) == {
        "high": ((2, 3), (2, 43)), "low": ((3, 5), (3, 40)), "rest": ((8, 20), (8, 20)), "period": ((5, 3), (5, 38)),
        "setup": ((1, 3), (12, 43)), "hold": ((3, 28), (13, 13)),
        "tdo": ((2, 9), (7, 29))}       # the IN at clock 9 takes the level of clock 7, two after the fall at 5


# ---- the program

def test_program_header():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 10 and prog.cfg == {"SHIFT": 3, "CLKDIV": 1}
    assert prog.pins == {"TDO": 0, "TCK": 2, "TDI": 3, "TMS": 4}


def test_the_session():
    s, shifted, updates = session()
    b = Bench(tap()).go(s.bytes())
    assert b.host.rx == popped(s, shifted)
    check(b, s, shifted, updates)
    assert b.target.states == s.states and not b.e.rx_ovf


class Noise:
    """In place of a target: a new random level on TDO every clock."""

    def __init__(self, seed):
        self.rng = random.Random(seed)

    def step(self, tck, tms, tdi):
        return self.rng.getrandbits(1)


@pytest.mark.parametrize("div", [1, 2, 4, 8])
def test_an_in_takes_the_level_of_two_clocks_before(div):
    """Where an IN looks, which measure() builds on: with noise on TDO every
    sample the host pops is the level the wire had two clocks before its IN
    executed, and no other offset fits 124 random levels."""
    s = session()[0]
    b = Bench(Noise(div), CLKDIV=div).go(s.bytes())
    assert len(b.ins) == len(s.pairs) and jtag.SYNC == 2
    assert jtag.unpack(b.host.rx) == [b.tdo[t - 2] for t in b.ins]
    assert all(jtag.unpack(b.host.rx) != [b.tdo[t - k] for t in b.ins] for k in (0, 1, 3, 4))


@pytest.mark.parametrize("div", [1, 2, 4])
def test_the_claims_of_the_header(div):
    """Five ticks to a TCK cycle; TDI and TMS move only while TCK is low; TCK
    rests low while the engine waits; the first pair of a byte is in bits 1:0
    with TDI the lower bit; a byte comes back for every byte."""
    s, shifted, updates = session()
    b = Bench(tap(div), CLKDIV=div).go(s.bytes())
    check(b, s, shifted, updates)
    rises, t = jtag.edges(b.tck, 1), b.times()
    assert len(rises) == len(s.pairs) == 4 * len(b.host.rx)
    assert [(b.tdi[r], b.tms[r]) for r in rises] == s.pairs, "the pairs at the rising edges are not the pairs sent, in order"
    assert t["period"] == (5 * div, 5 * div), f"a TCK cycle inside a byte is {t['period']} clocks, five ticks are {5 * div}"
    moves = [k for line in (b.tms, b.tdi) for k in range(1, len(line)) if line[k] != line[k - 1]]
    assert moves and all(b.tck[k - 1] == 0 == b.tck[k] for k in moves), "TMS or TDI moved in a clock with TCK high or at an edge"
    assert any(b.waits) and not any(b.tck[k] for k in range(len(b.tck)) if b.waits[k]), "TCK is high while the engine is stalled"
    # Measured, not claimed by the header: where the five ticks go.
    assert (t["high"], t["low"]) == ((2 * div, 2 * div), (3 * div, 3 * div))
    assert t["setup"][0] == div and t["hold"][0] == 4 * div
    # And how close two bytes can follow each other: with sixteen bytes already waiting TCK is low for seven
    # ticks between them (JMP, PUSH, JMP, PULL, SET, OUT and the SETP that raises it), four cycles in 24 ticks.
    fast = Bench(tap(div), CLKDIV=div)
    for byte in s.bytes()[:isa.FIFO_DEPTH]:
        assert fast.e.push(byte)
    for _ in range(2 * 24 * div * isa.FIFO_DEPTH):             # twice the 24 ticks a byte that these take
        fast.clock()
    assert fast.e.status() & isa.ST_TX_EMPTY and fast.e.stalled, "sixteen waiting bytes are not done after 768 ticks"
    assert fast.times()["rest"] == (7 * div, 7 * div) and len(jtag.edges(fast.tck, 1)) == 4 * isa.FIFO_DEPTH
    assert fast.times()["period"] == (5 * div, 5 * div) and fast.target.errors == []


LATEST = {1: 1, 2: 5, 4: 13, 8: 29}         # CLKDIV: the largest delay of TDO in clocks that is still read (measured)


@pytest.mark.parametrize("div", [1, 2, 4, 8])
def test_how_late_tdo_may_come(div):
    """Measured, not required by any source. TDO that reaches the wire up to
    4 CLKDIV - 3 clocks after the clock that shows TCK low is read right. One
    clock later the second, third and fourth cycle of every byte read the
    level of the cycle before; the first is still right, because TCK has
    rested since. The IN runs one tick after the rising edge and takes the
    level of two clocks before, so on the pins TDO has to be there less than
    4 CLKDIV - 2 clocks after TCK falls: 40 ns at CLKDIV 1, 120 at 2, 280 at
    4, 600 at 8."""
    s, shifted, updates = session()
    assert LATEST[div] == 4 * div - 3
    b = Bench(tap(div, delay=LATEST[div]), CLKDIV=div).go(s.bytes())
    check(b, s, shifted, updates)
    assert b.times()["tdo"][0] == LATEST[div]
    late = Bench(tap(div, delay=LATEST[div] + 1), CLKDIV=div).go(s.bytes())
    right, got = jtag.unpack(popped(s, shifted)), jtag.unpack(late.host.rx)
    one_late = [right[k] if k % 4 == 0 else right[k - 1] for k in range(len(right))]
    assert got == one_late and got != right, (
        f"TDO {LATEST[div] + 1} clocks late at CLKDIV {div}: {sum(a != b for a, b in zip(got, one_late))} of {len(got)} samples"
        f" are not the level of the cycle before; {sum(a != b for a, b in zip(got, right))} differ from a run that is read right")
    assert late.target.updates == updates and late.target.errors == []      # the target itself got everything


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 6, 7, 8, 9, 41])
@pytest.mark.parametrize("lead", [0, 1, 2, 3])
def test_scans_of_every_length(n, lead):
    """A data register of n bits written twice and read back, with 0 to 3 more
    idle cycles in front: a scan starts and ends at every place in a byte and
    the padding has every length."""
    mask = (1 << n) - 1
    first = (0x15A5C3E96F1 | 1 << (n - 1)) & mask          # both end bits set
    s = jtag.Session().reset().idle(1 + lead).ir(DATA).dr(first, n).dr(~first & mask, n)
    b = Bench(tap(width=n)).go(s.bytes())
    check(b, s, [1, 0, first], [("IR", DATA), ("DR", first), ("DR", ~first & mask)])
    assert len(s.pairs) % 4 == 0 and s.states[-1] == "Run-Test/Idle"


@pytest.mark.parametrize("frame", [1000, 3001])
def test_a_host_that_is_late_with_every_byte(frame):
    """The engine waits for every byte, in the middle of scans too. No TCK
    cycle is lost or added, nothing moves while TCK is high and the session is right."""
    s, shifted, updates = session()
    b = Bench(tap(), frame=frame).go(s.bytes())
    check(b, s, shifted, updates)
    assert len(jtag.edges(b.tck, 1)) == len(s.pairs) and b.times()["rest"][0] > frame
    moves = [k for line in (b.tms, b.tdi) for k in range(1, len(line)) if line[k] != line[k - 1]]
    assert all(b.tck[k - 1] == 0 == b.tck[k] for k in moves)


def test_a_host_that_pops_nothing_until_the_rx_fifo_is_full():
    """31 bytes while the host only pushes: the engine stops at its PUSH with
    16 bytes waiting and TCK low, in the middle of a scan. Once the host pops,
    it goes on: no cycle lost or added, no overflow, the session right."""
    s, shifted, updates = session()
    assert len(s.bytes()) > isa.FIFO_DEPTH
    b = Bench(tap()).go(s.bytes(), pop_from=40 * model.Host.FRAME)
    check(b, s, shifted, updates)
    assert b.fullest == isa.FIFO_DEPTH and not b.e.rx_ovf
    assert len(jtag.edges(b.tck, 1)) == len(s.pairs)
    assert max(n for level, n in model.runs(b.waits) if level) > 20 * model.Host.FRAME   # the long wait at the PUSH
    assert not any(b.tck[k] for k in range(len(b.tck)) if b.waits[k])


@pytest.mark.parametrize("div", [1, 2])
def test_a_clr_in_the_middle_of_a_byte(div):
    """A CLR at every clock of one TCK cycle, in the middle of a data scan.
    TCK is low within one tick and stays low, TMS and TDI stay as they are,
    and after five cycles with TMS high the same target answers a new session
    with IDCODE as the instruction again. The data register is another
    matter, by the state diagram and not by the program: from Shift-DR the
    five cycles go through Exit1-DR and Update-DR, so a register cut there
    has taken one more shift (0x96 becomes 0x4B), and from Capture-DR it keeps
    its value. Both happen here. The TCK pulse that the CLR cuts can be shorter than
    two ticks (3 clocks at CLKDIV 2 in the model), so the target here sets no
    least time for TCK, and it is in some other state than the host thinks
    until the fifth cycle of the reset."""
    before = jtag.Session().reset().idle().ir(DATA).dr(0x96, 8)
    cut = jtag.Session(jtag.IDLE).step(1).step(0).step(0).step(0, 1)    # into Shift-DR and one bit: a byte
    after = jtag.Session(jtag.RESET).reset().idle().dr(0, 32).ir(DATA).dr(0x0F, 8)
    cut_in = set()
    for at in range(5 * div):
        b = Bench(jtag.Tap(ID, 8, setup=div, hold=div), CLKDIV=div).go(before.bytes())
        b.host.send(*jtag.pack(cut.pairs))
        t0 = len(b.tck)
        while len(jtag.edges(b.tck[t0 - 1:], 1)) < 2:           # to the second rising edge of the byte
            assert len(b.tck) - t0 < 4 * b.host.frame, f"CLKDIV {div}: the byte to cut does not reach its second rising edge"
            b.clock()
        for _ in range(at):
            b.clock()
        clr = len(b.tck)
        b.e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
        levels = (b.tms[-1], b.tdi[-1])
        for _ in range(3 * b.host.frame):
            b.clock()
        where = f"CLR before clock {clr}, {at} clocks after a rising edge, CLKDIV {div}"
        assert 1 not in b.tck[clr + div:], f"{where}: TCK is high at clock {clr + div + b.tck[clr + div:].index(1)}"
        assert set(zip(b.tms[clr:], b.tdi[clr:])) == {levels}, f"{where}: TMS or TDI moved"
        assert b.e.status() == WAITING and b.host.rx == popped(before, [1, 0]), where
        del b.host.rx[:]
        cut_in.add(b.target.state)
        kept = {"Capture-DR": 0x96, "Shift-DR": 0x96 >> 1}.get(b.target.state)
        b.go(after.bytes())
        wrong = "; ".join(problems(b, after, [ID, 1, kept], states=False))
        assert not wrong, f"{where}: {wrong}"[:600]
        assert b.target.states[4 - len(after.states):] == after.states[4:], f"{where}: the target did not follow from the fifth cycle"
        assert b.target.updates[-3:] == [("DR", kept), ("IR", DATA), ("DR", 0x0F)], where
    assert cut_in == {"Capture-DR", "Shift-DR"}


def moved(text, **pins):
    """The source with these pins at other places."""
    for name, (old, new) in pins.items():
        assert text.count(f".pin {name} {old}") == 1
        text = text.replace(f".pin {name} {old}", f".pin {name} {new}")
    return text


def test_two_pumps_at_once():
    """Two engines of one chip with the program on different pins, each to its
    own target, with different sessions at the same time."""
    texts = [SOURCE, moved(SOURCE, TDO=(0, 1), TCK=(2, 0), TDI=(3, 5), TMS=(4, 6))]
    one, shifted_one, updates_one = session()
    two = jtag.Session().reset().idle().ir(BYPASS).dr(0x2D, 9).ir(DATA).dr(0x7E, 8).dr(0, 8).ir(jtag.Tap.IDCODE).dr(0, 32)
    sessions = [(one, shifted_one, updates_one),
                (two, [1, 0x2D << 1, 1, 0, 0x7E, 1, 0x0F00F00F], [("IR", BYPASS), ("IR", DATA), ("DR", 0x7E), ("DR", 0), ("IR", 1)])]
    chip, progs = model.Chip(2), [asm.assemble(t) for t in texts]
    targets, hosts = [tap(), jtag.Tap(0x0F00F00F, setup=1, hold=1, high=2, low=2)], []
    for eng, prog in enumerate(progs):
        chip.load(prog, eng)
        chip.start(eng)
        hosts.append(model.Host(chip, eng, pop=True))
        hosts[eng].send(*sessions[eng][0].bytes())
    for _ in range(2 * model.Host.FRAME * (max(len(s.bytes()) for s, _, _ in sessions) + 4)):
        for eng, prog in enumerate(progs):
            out, pin = chip.pins.out, prog.pins
            chip.set_input(pin["TDO"], targets[eng].step(out >> pin["TCK"] & 1, out >> pin["TMS"] & 1, out >> pin["TDI"] & 1))
            hosts[eng].clock()
        chip.clock()
    for eng, (s, shifted, updates) in enumerate(sessions):
        assert hosts[eng].rx == popped(s, shifted), f"engine {eng}: the host popped {bytes(hosts[eng].rx).hex(' ')}"[:600]
        assert (targets[eng].states, targets[eng].updates, targets[eng].errors) == (s.states, updates, []), f"engine {eng}"
