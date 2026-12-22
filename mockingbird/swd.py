"""Serial Wire Debug pieces for tests of programs/swd.s, working from one
level per clock: the host's bytes as docs/swd-brief.md defines them, a strict
decoder, a debug port that answers on the wire, the wire itself, and a
function that measures the brief's times. Written by Claude; see
docs/ai-use.md. Like i2c.py and mdio.py, nothing here knows about model.py.

A packet, counted in rising edges of SWCLK from its start bit (edge 0):
  request      edges 0 to 7, the host drives: start 1, APnDP, RnW, A2, A3,
               parity, stop 0, park 1
  turnaround   edge 8, nobody drives
  acknowledge  the target drives from just after edge 8, and the host reads
               the three bits before edges 9, 10 and 11
  read, OK     data before edges 12 to 43, parity before 44, the target lets
               go after 44, edge 45 is a turnaround, and the next start bit
               is taken at edge 46
  write, OK    the target lets go after 11, edge 12 is a turnaround, the
               target takes data at edges 13 to 44 and parity at 45, and the
               write takes effect at the next rising edge after that
  refused      WAIT, FAULT or no answer: the target lets go after 11, edge 12
               is a turnaround, the next start bit is taken at edge 13

Clocks. Entry t of a list is the level during clock t. SWCLK rises "at clock
r" when r is the first clock that shows it high. The bit that belongs to that
edge is the level of clock r - 1, whoever drives it: a target takes the
host's bit there, and the host has to have read the target's bit by then.
A target with a delay of d clocks has its new level on the wire from clock
r + d on, so a delay of 0 is the clock that begins with the edge.

Sources: Arm's CMSIS-DAP firmware (SW_DP.c) for the bit order and the edge
counts, pyOCD (swj.py) for the line reset and the JTAG-to-SWD sequence, and
the register rules of Arm's ADIv5 as the brief and docs/ai-use.md give them.
Not here: overrun detection, multi-drop (TARGETSEL), the dormant state."""
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field

OK, WAIT, FAULT, NOBODY = 1, 2, 4, 7             # the three acknowledge bits, the first one in bit 0
ACK_NAME = {OK: "OK", WAIT: "WAIT", FAULT: "FAULT", NOBODY: "no answer"}
ACK_BYTE = {OK: 0x20, WAIT: 0x40, FAULT: 0x80, NOBODY: 0xE0}     # as the program pushes them
EDGES = {True: 46, False: 13}                    # rising edges of a packet: acknowledged with OK, or refused

DP, AP = 0, 1
DPIDR = ABORT = 0x0                              # debug port registers: the address is the same, RnW picks
CTRL_STAT, SELECT, RDBUFF = 0x4, 0x8, 0xC
ORUNDETECT, STICKYORUN, STICKYCMP, STICKYERR, READOK, WDATAERR = 0x01, 0x02, 0x10, 0x20, 0x40, 0x80
STICKY = STICKYORUN | STICKYCMP | STICKYERR | WDATAERR
REQUESTS = 0x54000000                            # CDBGRSTREQ, CDBGPWRUPREQ, CSYSPWRUPREQ: each ACK is the bit above
WRITABLE = REQUESTS | 0x00FFFF0C | ORUNDETECT    # with TRNCNT, MASKLANE and TRNMODE

RESET_CYCLES = 50                                # a line reset: this many cycles high or more, then two low or more
SWITCH = 0xE79E                                  # JTAG to SWD, least significant bit first


# ---- the host's side: bytes for the TX FIFO, as the brief's commands

def parity(value):
    """1 when value has an odd number of ones."""
    return bin(value).count("1") & 1


def request(apndp, rnw, addr):
    """The request byte: 0xA5 reads DPIDR."""
    bits = apndp | rnw << 1 | (addr >> 2 & 3) << 2
    return 0x81 | bits << 1 | parity(bits) << 5


def raw(*data):
    """N, the raw bytes, T = 0."""
    return [len(data) - 1, *data, 0]


def read(req, t_read):
    return [0, req, t_read]


def write(req, value, t_write, par=None):
    """The request, T_WRITE, then d0 d1 d2 d3 p 0. par overrides the parity bit."""
    return [0, req, t_write, *value.to_bytes(4, "little"), parity(value) if par is None else par, 0]


def popped(ack, value=None):
    """What the host pops for one packet: the acknowledge byte, and after OK to a read four data bytes and the parity byte."""
    return [ACK_BYTE[ack]] + ([] if value is None else [*value.to_bytes(4, "little"), parity(value) << 7])


LINE_RESET = raw(*[0xFF] * 7, 0x00)              # 56 cycles high, then 8 idle cycles
JTAG_TO_SWD = raw(*[0xFF] * 7, 0x9E, 0xE7, *[0xFF] * 7, 0x00)


# ---- what is on the wires

@dataclass(frozen=True)
class Packet:
    """clock is the clock of edge 0. It takes no part in a comparison."""
    apndp: int
    rnw: int
    addr: int
    ack: int
    data: int | None = None                      # None: no data phase
    parity_ok: bool | None = None
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        text = f"{'R' if self.rnw else 'W'} {'AP' if self.apndp else 'DP'}{self.addr:X} {ACK_NAME.get(self.ack, self.ack)}"
        if self.data is not None:
            text += f" {self.data:08X}" + ("" if self.parity_ok else " with a wrong parity bit")
        return text


@dataclass(frozen=True)
class LineReset:
    cycles: int                                  # with SWDIO high
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return f"line reset of {self.cycles}"


@dataclass(frozen=True)
class Idle:
    cycles: int                                  # with SWDIO low, outside a packet
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return f"{self.cycles} idle"


@dataclass(frozen=True)
class JtagToSwd:
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return "JTAG to SWD"


@dataclass(frozen=True)
class Error:
    what: str
    clock: int | None = field(default=None, compare=False)

    def __str__(self):
        return f"ERROR at clock {self.clock}: {self.what}"


def show(items):
    return ", ".join(map(str, items)) or "nothing"


def rises(swclk):
    """The clocks at which SWCLK rises."""
    return [t for t in range(1, len(swclk)) if swclk[t] and not swclk[t - 1]]


def falls(swclk):
    return [t for t in range(1, len(swclk)) if swclk[t - 1] and not swclk[t]]


def _fields(byte):
    return byte >> 1 & 1, byte >> 2 & 1, (byte >> 3 & 3) << 2


def decode(swclk, swdio):
    """-> everything on the wires, in order: LineReset, Idle, JtagToSwd, Packet
    and Error. One bit per rising edge of SWCLK, the level in the clock before
    it, and every edge is accounted for: a read that got OK is 46 edges, a
    write 46 and one more for it to take effect, a refused packet 13. So a
    cycle too many shows as an Idle that should not be there, or as a start
    bit, and a cycle too few moves everything after it by one bit. An Error
    is a request with a wrong parity, stop or park bit, SWDIO low in the
    turnaround before the acknowledge, acknowledge bits that are no answer, 8
    to 49 cycles high, one idle cycle after a line reset, a trace that ends
    inside a packet, or a write with no edge after its parity bit. After an
    Error nothing is decoded until the next line reset. It knows nothing of
    who drives, of timing, or of what the registers mean."""
    edges = rises(swclk)
    bits = [swdio[t - 1] for t in edges]
    out, n, k, lost = [], len(bits), 0, False
    switch = [0] + [SWITCH >> i & 1 for i in range(1, 16)]

    def run(k):
        j = k
        while j < n and bits[j] == bits[k]:
            j += 1
        return j - k

    while k < n:
        length = run(k)
        if not bits[k]:
            fresh = out and isinstance(out[-1], LineReset)
            if fresh and bits[k:k + 16] == switch:
                out.append(JtagToSwd(edges[k]))
                k += 16
                continue
            if not lost:
                out.append(Idle(length, edges[k]))
            k += length
            if fresh and length < 2 and k < n:
                out.append(Error("one idle cycle after a line reset: two or more are needed", edges[k]))
                lost = True
            continue
        if length >= RESET_CYCLES:
            out.append(LineReset(length, edges[k]))
            k, lost = k + length, False
            continue
        if lost:
            k += length
            continue
        if length >= 8:
            out.append(Error(f"{length} cycles with SWDIO high: not a request, and a line reset needs {RESET_CYCLES}", edges[k]))
            k, lost = k + length, True
            continue
        byte = sum(b << i for i, b in enumerate(bits[k:k + 8]))
        apndp, rnw, addr = _fields(byte)
        what = None
        if n - k < 8:
            what = f"the trace ends {n - k} rising edges into a request"
        elif byte >> 5 & 1 != parity(byte >> 1 & 15) or byte >> 6 & 1 or not byte >> 7:
            what = f"request 0x{byte:02X} has a wrong parity, stop or park bit"
        elif n - k < 12:
            what = f"the trace ends {n - k} rising edges into a packet"
        elif not bits[k + 8]:
            what = f"SWDIO is low in the turnaround after request 0x{byte:02X}"
        if what:
            out.append(Error(what, edges[k]))
            lost = True
            k += min(8, n - k)
            continue
        ack = bits[k + 9] | bits[k + 10] << 1 | bits[k + 11] << 2
        total = EDGES[ack == OK]
        if ack not in ACK_NAME:
            what = f"the acknowledge bits after request 0x{byte:02X} are {bits[k + 9]} {bits[k + 10]} {bits[k + 11]}"
        elif n - k < total:
            what = (f"the trace ends {n - k} rising edges into a {'read' if rnw else 'write'} that got"
                    f" {ACK_NAME[ack]}, which has {total}")
        if what:
            out.append(Error(what, edges[k]))
            lost = True
            k += 12
            continue
        if ack != OK:
            out.append(Packet(apndp, rnw, addr, ack, clock=edges[k]))
        else:
            first = k + 12 if rnw else k + 13
            data = sum(b << i for i, b in enumerate(bits[first:first + 32]))
            out.append(Packet(apndp, rnw, addr, ack, data, bits[first + 32] == parity(data), edges[k]))
            if not rnw and k + total == n:
                out.append(Error("no rising edge after the parity bit of this write: it never takes effect", edges[k]))
        k += total
    return out


# ---- the target

class DebugPort:
    """A debug port on the two wires, strict about every rising edge. step()
    is called once per clock.

    It takes a bit from the host as the level in the clock before SWCLK
    rises, and follows the edge counts at the top of this file. delay is its
    clock-to-output time in clocks: a level it decides on at a rising edge is
    on the wire delay clocks after the clock that first shows SWCLK high, and
    it lets go as late as that too.

    start="swd": it waits for a line reset, 50 or more cycles with SWDIO high
    and then two or more low. start="jtag": before that it needs a line
    reset and the sixteen bits 0xE79E. After a line reset only a read of
    DPIDR is accepted. That, a request with a wrong parity, stop or park bit
    and a start bit one idle cycle after a line reset get no answer, go into
    .errors as (what, clock) and lock the port out until the next line
    reset. A run of ones too short for a line reset is an error too, once,
    when the port is waiting for one. Eight ones where a request should be
    are taken for the start of a line reset, with no error.

    Registers: DPIDR; ABORT, whose bits 1 to 4 clear the sticky flags;
    CTRL/STAT, where each ACK bit follows its request bit, the sticky flags
    read back and READOK is 1 when the answer to the last access port read
    or RDBUFF read was OK, 0 when it was WAIT or FAULT (Arm's rule, and what
    OpenDAP does; no answer at all leaves it); SELECT; RDBUFF; and access
    port registers that are plain storage, one set per value of SELECT, with
    posted reads:
    a read returns the result of the access port read before it, and RDBUFF
    the last one. A write takes effect at the first rising edge after its
    parity bit. With a wrong parity bit it is not performed and sets
    WDATAERR. While a sticky flag is set everything gets FAULT but a read of
    DPIDR, a read of CTRL/STAT and a write of ABORT. Setting ORUNDETECT or
    writing TARGETSEL is an error: neither is supported.

    .script holds answers for the coming requests, first one first: OK, WAIT,
    FAULT, NOBODY (say nothing, and count the packet as refused) or None
    (answer by the rules). A scripted WAIT or FAULT changes no register but
    READOK.
    .packets is the log, one Packet per packet as it ended. .edge is the
    number of the last rising edge inside a packet, None outside one."""

    def __init__(self, dpidr=0x4C013477, delay=0, start="swd"):
        assert start in ("swd", "jtag")
        self.dpidr, self.delay = dpidr, delay
        self.errors, self.packets, self.script = [], [], []
        self.ctrl = self.select = self.rdbuff = 0
        self.ap = {}
        self.drive = None                        # what it drives on SWDIO now: None, 0 or 1
        self._late = []                          # (clock, level) on their way to the wire
        self._t, self._swclk, self._line = -1, 1, 1
        self._state = "jtag" if start == "jtag" else "lost"
        self._ones = self._zeros = self._seen = 0
        self._complain = True                    # a short run of ones is still to be reported
        self._pending = None                     # a write waiting for its edge
        self._e = self._start = 0                # in a packet: the number of the last edge, the clock of edge 0

    @property
    def edge(self):
        return self._e if self._state == "packet" else None

    def loose_end(self):
        """What is unfinished, or None when the port is between packets."""
        if self._pending:
            return "a write has had no rising edge after its parity bit, so it has not taken effect"
        if self._state == "packet":
            return f"the debug port is {self._e + 1} rising edges into a packet"
        return None

    def step(self, swclk, swdio):
        """One clock: SWCLK, and SWDIO as it is without this port (the host's
        level when it drives, 1 from the pull-up when it does not). -> what
        the port drives in this same clock: None, 0 or 1."""
        self._t += 1
        rise, self._swclk = swclk and not self._swclk, swclk
        if rise:
            self._edge(self._line)
        while self._late and self._late[0][0] <= self._t:
            self.drive = self._late.pop(0)[1]
        self._line = swdio if self.drive is None else self.drive
        return self.drive

    def _put(self, level):
        self._late.append((self._t + self.delay, level))

    def _error(self, what):
        self.errors.append((what, self._t))

    def _lock(self, what):
        self._error(what)
        self._state, self._ones, self._complain = "lost", 0, False

    def _edge(self, bit):
        if self._pending:
            self._write(*self._pending)
            self._pending = None
        if self._state == "packet":
            self._e += 1
            if self._e < 8:
                self._bits.append(bit)
                if self._e == 7:
                    self._request()
            else:
                self._phase(bit)
        elif self._state == "jtag":
            self._seen = (self._seen << 1 | bit) & (1 << 66) - 1         # the last 66 bits, the newest in bit 0
            if self._seen == ((1 << RESET_CYCLES) - 1) << 16 | int(f"{SWITCH:016b}"[::-1], 2):
                self._state, self._ones, self._complain = "lost", 0, True
        elif self._state == "lost":
            if bit:
                self._ones += 1
                return
            if self._ones >= RESET_CYCLES:
                self._state, self._zeros = "reset", 1
            elif self._ones and self._complain:
                self._error(f"{self._ones} cycles with SWDIO high and then a low one: a line reset needs {RESET_CYCLES}")
                self._complain = False
            self._ones = 0
        elif bit:
            if self._state == "reset" and self._zeros < 2:
                self._lock("a start bit one idle cycle after a line reset: two or more are needed")
            else:
                self._bits, self._e, self._first, self._state = [1], 0, self._state == "reset", "packet"
                self._start = self._t
        else:
            self._zeros += 1

    def _request(self):
        byte = sum(b << i for i, b in enumerate(self._bits))
        if byte == 0xFF:                         # no request: a line reset has begun
            self._state, self._ones, self._complain = "lost", 8, True
            return
        apndp, rnw, addr = self._req = _fields(byte)
        if byte >> 5 & 1 != parity(byte >> 1 & 15) or byte >> 6 & 1 or not byte >> 7:
            return self._lock(f"request 0x{byte:02X} has a wrong parity, stop or park bit")
        if self._first and self._req != (DP, 1, DPIDR):
            return self._lock(f"request 0x{byte:02X} is the first after a line reset, where only a read of DPIDR is accepted")
        always = not apndp and (addr == DPIDR or (rnw and addr == CTRL_STAT))
        scripted = self.script.pop(0) if self.script else None
        self._ack = scripted or (FAULT if self.ctrl & STICKY and not always else OK)
        if rnw and (apndp or addr == RDBUFF) and self._ack != NOBODY:
            self.ctrl = self.ctrl & ~READOK | (READOK if self._ack == OK else 0)
        self._data = []
        self._out = [] if self._ack == NOBODY else [self._ack >> i & 1 for i in range(3)] + [None]
        if self._ack == OK and rnw:
            value = self._value = self._read(apndp, addr)
            self._out[3:] = [value >> i & 1 for i in range(32)] + [parity(value), None]

    def _phase(self, bit):
        """Edges 8 and on. Its own bits go out one per edge from edge 8, and the release after the last."""
        e, (apndp, rnw, addr) = self._e, self._req
        if self._out:
            self._put(self._out.pop(0))
        if self._ack != OK:
            if e == 12:
                self._end(Packet(apndp, rnw, addr, self._ack, clock=self._start))
        elif rnw:
            if e == 45:
                self._end(Packet(apndp, rnw, addr, OK, self._value, True, self._start))
        elif 13 <= e <= 44:
            self._data.append(bit)
        elif e == 45:
            value = sum(b << i for i, b in enumerate(self._data))
            good = bit == parity(value)
            if good:
                self._pending = (apndp, addr, value)
            else:
                self.ctrl |= WDATAERR
            self._end(Packet(apndp, rnw, addr, OK, value, good, self._start))

    def _end(self, packet):
        self.packets.append(packet)
        self._state = "idle"

    def _read(self, apndp, addr):
        if apndp:
            value, self.rdbuff = self.rdbuff, self.ap.get((self.select, addr), 0)
            return value
        if addr == CTRL_STAT:
            return self.ctrl | (self.ctrl & REQUESTS) << 1
        return {DPIDR: self.dpidr, SELECT: 0, RDBUFF: self.rdbuff}[addr]

    def _write(self, apndp, addr, value):
        if apndp:
            self.ap[self.select, addr] = value
        elif addr == ABORT:
            for bit, flag in ((1, STICKYCMP), (2, STICKYERR), (3, WDATAERR), (4, STICKYORUN)):
                if value >> bit & 1:
                    self.ctrl &= ~flag
        elif addr == CTRL_STAT:
            if value & ORUNDETECT:
                self._error("ORUNDETECT was set: overrun detection is not supported")
            self.ctrl = self.ctrl & (STICKY | READOK) | value & WRITABLE
        elif addr == SELECT:
            self.select = value
        else:
            self._error("a write to TARGETSEL: multi-drop is not supported")


class Wire:
    """SWDIO with its pull-up, between the chip's pad and a debug port (or
    nobody). clock() once per core clock with SWCLK and the pad's level and
    direction -> the level on the line, which is what the pad reads. One
    entry per clock goes to .swclk, .swdio, .chip (the pad drives) and .port
    (the port drives). .both lists the clocks in which both drove; the line
    then shows the pad's level."""

    def __init__(self, port=None):
        self.device = port
        self.swclk, self.swdio, self.chip, self.port, self.both = [], [], [], [], []

    def clock(self, swclk, level, drives):
        swclk, level, drives = int(bool(swclk)), int(bool(level)), bool(drives)
        theirs = self.device.step(swclk, level if drives else 1) if self.device else None
        if drives and theirs is not None:
            self.both.append(len(self.swclk))
        line = level if drives else 1 if theirs is None else theirs
        self.swclk.append(swclk)
        self.swdio.append(line)
        self.chip.append(drives)
        self.port.append(theirs is not None)
        return line


# ---- the times of the brief

def measure(swclk, swdio, chip, sent, taken):
    """The brief's times, in clocks, from one run.

    swclk, swdio and chip are a Wire's lists. sent and taken say what the
    engine did, one list of clocks per byte: for sent, the first clock in
    which the pad showed each bit the program put out; for taken, the clock
    whose level each IN took. The bit's own edge is the first rising edge of
    SWCLK at or after a sent bit's clock, and the first one after a taken
    bit's clock.

    -> {name: (clocks, the clock where it was found)}, the smallest found:
      high, low       SWCLK between two edges
      setup, hold     at the own edge of each bit sent: the clocks before it,
                      and from it on, in which the line did not move and the
                      chip neither began nor stopped driving
      release         the chip stops driving, to the rising edge before the
                      next bit taken (edge 8). Negative: it still drove
                      after that edge
      regain          the own edge of the last bit taken (edge 11 or 44), to
                      the chip driving again. Negative: before that edge
      sample_after    the rising edge before a bit taken, to the moment it is
                      taken: the end of the clock in taken
      sample_before   that moment, to the bit's own edge
    and the largest found:
      period_sent, period_read   between the own edges of two bits of one byte
    A name is missing when the run has nothing to measure it on."""
    up, n = rises(swclk), len(swclk)
    found = {}

    def note(name, clocks, at, keep=min):
        if name not in found or keep(clocks, found[name][0]) != found[name][0]:
            found[name] = (clocks, at)

    edges = sorted([(t, 1) for t in up] + [(t, 0) for t in falls(swclk)])
    for (a, level), (b, _) in zip(edges, edges[1:]):
        note("high" if level else "low", b - a, a)

    moves = [t for t in range(1, n) if swdio[t] != swdio[t - 1] or chip[t] != chip[t - 1]]
    for byte in sent:
        own = [up[i] for i in (bisect_left(up, t) for t in byte) if i < len(up)]
        for r in own:
            i = bisect_left(moves, r)
            if i:
                note("setup", r - moves[i - 1], r)
            if i < len(moves):
                note("hold", moves[i] - r, r)
        for a, b in zip(own, own[1:]):
            note("period_sent", b - a, a, max)

    samples = sorted(t for byte in taken for t in byte)
    for byte in taken:
        own = []
        for t in byte:
            i = bisect_right(up, t)
            if i:
                note("sample_after", t + 1 - up[i - 1], t)
            if i < len(up):
                note("sample_before", up[i] - (t + 1), t)
                own.append(up[i])
        for a, b in zip(own, own[1:]):
            note("period_read", b - a, a, max)

    for t in range(1, n):
        if chip[t - 1] and not chip[t]:          # let go: the next bit taken is the first acknowledge bit
            i = bisect_left(samples, t)
            j = bisect_right(up, samples[i]) if i < len(samples) else 0
            if j:
                note("release", up[j - 1] - t, t)
        elif chip[t] and not chip[t - 1]:        # drives again: the last bit taken was the target's last
            i = bisect_left(samples, t)
            if i:
                j = bisect_right(up, samples[i - 1])
                note("regain", t - (up[j] if j < len(up) else n), t)
    return found
