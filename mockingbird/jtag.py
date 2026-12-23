"""JTAG (IEEE 1149.1) pieces for tests of programs/jtag.s: the host's side of
the bit pump, a test access port that answers on the pins, and a function
that measures the times on the wires. Written by Claude, like the program;
see docs/ai-use.md. Like mdio.py, nothing here knows about model.py.

The program moves the pins and the host runs the TAP state machine. Each host
byte holds four (TDI, TMS) pairs, the first in bits 1:0 with TDI the lower
bit, and each popped byte holds four TDO samples in bits 7:4, the first in
bit 4. One pair is one TCK cycle, so a session is a whole number of bytes:
Session pads with cycles in Run-Test/Idle, where a cycle changes nothing.

The sixteen states and NEXT are the TAP controller state diagram of IEEE
1149.1. The target shifts and captures at the rising edge of TCK, changes TDO
at the falling edge and updates at the falling edge in an Update state, as
the standard has it. Everything works from one level per core clock."""
from bisect import bisect_right

RESET, IDLE = "Test-Logic-Reset", "Run-Test/Idle"
NEXT = {        # state: (the next state with TMS 0, with TMS 1)
    RESET: (IDLE, RESET), IDLE: (IDLE, "Select-DR-Scan"),
    "Select-DR-Scan": ("Capture-DR", "Select-IR-Scan"), "Capture-DR": ("Shift-DR", "Exit1-DR"),
    "Shift-DR": ("Shift-DR", "Exit1-DR"), "Exit1-DR": ("Pause-DR", "Update-DR"),
    "Pause-DR": ("Pause-DR", "Exit2-DR"), "Exit2-DR": ("Shift-DR", "Update-DR"),
    "Update-DR": (IDLE, "Select-DR-Scan"),
    "Select-IR-Scan": ("Capture-IR", RESET), "Capture-IR": ("Shift-IR", "Exit1-IR"),
    "Shift-IR": ("Shift-IR", "Exit1-IR"), "Exit1-IR": ("Pause-IR", "Update-IR"),
    "Pause-IR": ("Pause-IR", "Exit2-IR"), "Exit2-IR": ("Shift-IR", "Update-IR"),
    "Update-IR": (IDLE, "Select-DR-Scan"),
}
SHIFTS = ("Shift-DR", "Shift-IR")
SYNC = 2        # an IN that executes at clock t takes the level its pin had at clock t - 2 (docs/isa-v0.md, Inputs)


def pack(pairs):
    """(TDI, TMS) pairs, four to a byte -> the bytes the host pushes."""
    assert len(pairs) % 4 == 0, f"{len(pairs)} cycles are not a whole number of bytes: pad in Run-Test/Idle"
    return [sum((tdi | tms << 1) << 2 * k for k, (tdi, tms) in enumerate(pairs[n:n + 4])) for n in range(0, len(pairs), 4)]


def unpack(data):
    """The bytes the host pops -> the TDO samples, one per cycle."""
    return [byte >> (4 + k) & 1 for byte in data for k in range(4)]


class Session:
    """What a host sends, one (TDI, TMS) pair per TCK cycle in .pairs, with the
    state the TAP is in after each cycle in .states. state is where the TAP
    is before the first cycle. A scan starts and ends in Run-Test/Idle, goes
    through no Pause state and is noted in .scans as ("IR" or "DR", the cycle
    of its first bit, its length): the TDO sample of that cycle is bit 0."""

    def __init__(self, state=RESET):
        self.state, self.pairs, self.states, self.scans = state, [], [], []

    def step(self, tms, tdi=0):
        """One cycle with these levels, from any state."""
        self.pairs.append((tdi, tms))
        self.state = NEXT[self.state][tms]
        self.states.append(self.state)
        return self

    def reset(self):
        """Five cycles with TMS high: Test-Logic-Reset from any state."""
        for _ in range(5):
            self.step(1)
        return self

    def idle(self, n=1):
        """n cycles with TMS low, into or in Run-Test/Idle."""
        assert self.state in (RESET, IDLE) or self.state.startswith("Update"), f"TMS low in {self.state} does not idle"
        for _ in range(n):
            self.step(0)
        return self

    def _scan(self, kind, value, n):
        assert self.state == IDLE and n >= 1, f"a scan starts in {IDLE}, not in {self.state}"
        for tms in (1, 1, 0, 0) if kind == "IR" else (1, 0, 0):
            self.step(tms)
        self.scans.append((kind, len(self.pairs), n))
        for k in range(n):
            self.step(int(k == n - 1), value >> k & 1)     # the last bit goes in on the way to Exit1
        return self.step(1).step(0)                        # Update, Run-Test/Idle

    def ir(self, value, n=5):
        """An instruction scan of n bits, least significant first."""
        return self._scan("IR", value, n)

    def dr(self, value, n):
        """A data scan of n bits, least significant first."""
        return self._scan("DR", value, n)

    def pad(self):
        """Cycles with TMS low up to a multiple of four. Only where they change nothing."""
        assert self.state in (RESET, IDLE), f"padding in {self.state} would be taken as part of a scan"
        while len(self.pairs) % 4:
            self.step(0)
        return self

    def bytes(self):
        """The bytes to push, padded."""
        return pack(self.pad().pairs)

    def read(self, tdo):
        """TDO samples (unpack of the popped bytes) -> the value each scan shifted out, in order."""
        return [sum(tdo[first + k] << k for k in range(n)) for _, first, n in self.scans]


class Tap:
    """A test access port, stepped once per clock with the levels of TCK, TMS
    and TDI. step() returns the level of TDO. The instruction register has 5
    bits and captures 00001. Instruction 0x01, and the one after a reset, is
    IDCODE: 32 bits, bit 0 a 1. Instruction 0x02 is a data register of width
    bits that captures what the last Update-DR gave it. Every other
    instruction is BYPASS: one bit that captures 0.

    TDO is decided at the falling edge of TCK and reaches the wire delay
    clocks later: with delay 0, in the clock that shows TCK low. Outside the
    two shift states it is 0.

    It is strict. setup and hold are the clocks TMS and TDI must be still
    before and after a rising edge of TCK, high and low the shortest TCK
    levels it accepts. What breaks one goes into .errors with its clock.
    .states has the state after each rising edge, .updates what each Update
    took: ("IR", instruction) or ("DR", value) for the data register."""

    IDCODE, DATA, IR_BITS = 0x01, 0x02, 5

    def __init__(self, idcode=0x1234ABCD, width=8, delay=0, setup=0, hold=0, high=0, low=0):
        assert idcode & 1 and idcode < 1 << 32, "bit 0 of an IDCODE is 1"
        self.idcode, self.width, self.delay = idcode, width, delay
        self.setup, self.hold, self.high, self.low = setup, hold, high, low
        self.state, self.ir, self.data = RESET, self.IDCODE, 0
        self.states, self.updates, self.errors = [], [], []
        self.tdo = 0
        self._sr, self._n, self._late, self._t = 0, 1, [], 0
        self._was = self._rose = self._fell = None
        self._moved = {}                                    # the clock TMS or TDI last changed

    def step(self, tck, tms, tdi):
        t, was = self._t, self._was
        self._t, self._was = t + 1, (tck, tms, tdi)
        if was is not None:
            for name, before, now in (("TMS", was[1], tms), ("TDI", was[2], tdi)):
                if before != now:
                    self._moved[name] = t
                    if self._rose is not None and 0 < t - self._rose < self.hold:
                        self.errors.append(f"clock {t}: {name} moved {t - self._rose} clocks after TCK rose, the hold time is {self.hold}")
            if tck and not was[0]:
                self._rise(t, tms, tdi)
            elif was[0] and not tck:
                self._fall(t)
        while self._late and self._late[0][0] <= 0:
            self.tdo = self._late.pop(0)[1]
        for item in self._late:
            item[0] -= 1
        return self.tdo

    def _rise(self, t, tms, tdi):
        if self._fell is not None and t - self._fell < self.low:
            self.errors.append(f"clock {t}: TCK was low for {t - self._fell} clocks, the least is {self.low}")
        for name, moved in self._moved.items():
            if t - moved < self.setup:
                self.errors.append(f"clock {t}: {name} moved {t - moved} clocks before TCK rose, the set-up time is {self.setup}")
        self._rose = t
        if self.state == "Capture-IR":
            self._sr, self._n = 0b00001, self.IR_BITS
        elif self.state == "Capture-DR":
            self._sr, self._n = {self.IDCODE: (self.idcode, 32), self.DATA: (self.data, self.width)}.get(self.ir, (0, 1))
        elif self.state in SHIFTS:
            self._sr = self._sr >> 1 | tdi << (self._n - 1)
        self.state = NEXT[self.state][tms]
        self.states.append(self.state)
        if self.state == RESET:
            self.ir = self.IDCODE

    def _fall(self, t):
        if self._rose is not None and t - self._rose < self.high:
            self.errors.append(f"clock {t}: TCK was high for {t - self._rose} clocks, the least is {self.high}")
        self._fell = t
        if self.state == "Update-IR":
            self.ir = self._sr
            self.updates.append(("IR", self.ir))
        elif self.state == "Update-DR" and self.ir == self.DATA:
            self.data = self._sr
            self.updates.append(("DR", self.data))
        self._late.append([self.delay, self._sr & 1 if self.state in SHIFTS else 0])


def edges(levels, to):
    """The clocks at which a line first shows the level to."""
    return [t for t in range(1, len(levels)) if levels[t] == to and levels[t - 1] != to]


def measure(tck, tms, tdi, ins=()):
    """Times on the wires in clocks, from one level per clock and the clocks at
    which the engine's INs executed -> {name: ((smallest, its clock), (largest,
    its clock))}. Rising edges are counted in fours from the first, as the
    program makes them: "high", "low" and "period" are inside a byte, "rest"
    is the low time between two bytes. "setup" is from the last move of TMS or
    TDI to a rising edge and "hold" from the edge to the next move. "tdo" is
    from a falling edge to the level an IN takes, which is the level of SYNC
    clocks before the IN: a target whose TDO comes later than the smallest
    "tdo" is not read."""
    rises, falls = edges(tck, 1), edges(tck, 0)
    moves = sorted(t for line in (tms, tdi) for t in range(1, len(line)) if line[t] != line[t - 1])
    seen = {}

    def note(name, value, t):
        lo, hi = seen.get(name, ((value, t), (value, t)))
        seen[name] = (min(lo, (value, t)), max(hi, (value, t)))

    for k, r in enumerate(rises):
        f, m = bisect_right(falls, r), bisect_right(moves, r)
        if f < len(falls):
            note("high", falls[f] - r, r)
            if k + 1 < len(rises):
                note("rest" if k % 4 == 3 else "low", rises[k + 1] - falls[f], falls[f])
        if k + 1 < len(rises) and k % 4 != 3:
            note("period", rises[k + 1] - r, r)
        if m:
            note("setup", r - moves[m - 1], r)
        if m < len(moves):
            note("hold", moves[m] - r, r)
    for t in ins:
        f = bisect_right(falls, t - SYNC)
        if f:
            note("tdo", t - SYNC - falls[f - 1], t)
    return seen
