"""The Arty A7 wrapper, fpga/arty_top.v, with the real chip inside it, on the
simulated board of test/tb_arty.v. Written by Claude Code (docs/ai-use.md);
the wrapper is Jamie's, from docs/arty-brief.md. Every test names the
requirement of the brief that it checks, by its number in "Requirements".

The PC is the host driver of mockingbird/host.py, unchanged: it runs as plain
blocking code in a thread (cocotb.task.bridge), on a port object shaped like
a pyserial port whose write, read and send_break reach the wrapper's serial
pins (cocotb.task.resume). The link turns the driver's waits into simulated
time. Most tests reset with the RESET button, which costs 64 clocks, where
the PC's break costs a millisecond and more.

Expected values come from the brief, from docs/isa-v0.md and docs/isa-v1.md,
and from the reference model: tests/bridge_model.py puts the same commands
to the model's chip. The chip's own ports are read under tb_arty.dut.chip.

While fpga/arty_top.v is missing or holds no module, test/Makefile builds
the bench without the wrapper and every test here is skipped. Tests marked
as skipped still run when COCOTB_TEST_FILTER selects them: then each fails
with one line that says the wrapper is not written.

The tests are in the order to build in. COCOTB_TEST_FILTER=g1_ picks a group.
  g1  the clock, the reset after configuration, the button
  g2  the bridge: the ID, every kind of frame, when a reply starts, its bits
  g3  the host port: one frame a command, and the eight rules of its table
  g4  64 commands in a row, and a PC whose clock is not exact
  g5  the break: what is none, and what one does
  g6  the pins: outputs on jd, pads on ja, inputs from ja and jc, host_miso
  g7  the four switches: all 16 positions, the echo, the flash, the PHY, a host on Pmod JB
  g8  one session as a user runs it: a break, the ID, uart_tx to jd[0], a wire to jc[1]

The eight rules are judged in every test of this file. From group 6 on every
pin is judged too, against its place in the brief for the position of its
switch: a wrapper that is at groups 1 to 5 need not have its pins yet (class
Watch). The message of a test that fails is what went wrong first, not what
came of it.

Run from test/:   make UNIT=arty
"""
import functools
import os
import random
import sys
from pathlib import Path
from typing import NoReturn

import cocotb
from cocotb.clock import Clock
from cocotb.task import bridge, resume
from cocotb.triggers import Event, FallingEdge, First, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from bridge_model import BridgePort  # noqa: E402
from mockingbird import asm, board, isa, mdio, uart  # noqa: E402
from mockingbird.flash import READ_ID, Flash  # noqa: E402
from mockingbird.host import Host, HostError, SerialLink  # noqa: E402

HAVE = hasattr(cocotb.top, "dut")       # test/Makefile builds the wrapper in only when it is written
ABSENT = "fpga/arty_top.v is not written yet (missing, or it holds no module): nothing to test"
if not HAVE:
    cocotb.log.info("test_arty: %s, so every test here is skipped", ABSENT)

PROGS = ROOT / "programs"
BOARD_PS = 10_000           # one period of CLK100MHZ
CHIP_NS = 20                # one chip clock, the brief's unit for every time
CHIP_PS = CHIP_NS * 1000
BIT_CLOCKS = 50             # one serial bit at 1,000,000 baud
RESET_CLOCKS = 64           # rst_n is low at least this long after every cause
QUIET_CLOCKS = 8            # after rst_n rises: CS high, SCK low (the host port's eighth rule)
# The brief gives no upper limit for a reset. The bench waits this long for rst_n to rise and then fails: 5,000
# clocks after a break the bridge must answer again, so no reset of a wrapper that meets the brief is longer.
RESET_MAX = 5000
LOW_WITHIN = 8              # clocks from a button press to rst_n low: two flip-flops, and room (the bench's choice)
SWITCH_WITHIN = 64          # clocks a wrapper may take to follow a switch that moved (the bench's choice too)
LATE = 2                    # clocks a pin of CARRIED may come after the chip's output or pad (and this one)
REPLY_WITHIN = 1000         # clocks from the end of a command's last stop bit to the start of its reply
BREAK_CLOCKS = 50_000       # the line low this long is a break, and
NO_BREAK_CLOCKS = 500       # this long it is none
LONG_BREAK_S = 0.00105      # a break for every wrapper: 5 % longer than the 1 ms that has to be enough
AFTER_BREAK = 5000          # clocks from the end of a break to a command that must get its reply
BREAK_S = 0.002             # the driver's break in this bench
SETTLE_S = 0.00012          # and its wait afterwards: the bridge answers from 100 us after a break
# cocotb's clock in C: the bench runs twice as fast as with its Python clock (ARTY_CLOCK_IMPL=py), which cocotb
# takes by itself unless COCOTB_TRUST_INERTIAL_WRITES is set. Both give the same results on Icarus 12.
CLOCK_IMPL = os.environ.get("ARTY_CLOCK_IMPL", "gpi")
RECOVER_MS = 2              # added to every timeout: the break that a test starts with after one that failed
STATUS0, STATUS1 = (isa.host_frame(isa.CMD_STATUS, eng, 0, 0) for eng in (0, 1))
IDLE = (isa.HOST_ID, isa.ST_TX_EMPTY, 0)        # what an engine answers after a reset: ID 10 00

# The board at rest: every input that a test drives, and the bench's own drivers off. A test that failed may have left
# any of them elsewhere, so each test starts with them.
REST = {"ck_rst": 1, "sw": 0, "uart_txd_in": 1, "ja_en": 0, "jc_en": 0, "host_cs_n_en": 0, "host_rst_n_en": 0,
        "host_mosi": 0, "host_sck": 0, "qspi_miso": 1, "eth_mdio_en": 0}

# Where the brief has every pin of the board and every input of the chip: its two pin tables and its four switches. A
# row is a pin and what it shows, and where a switch decides also that switch and what the pin shows while it is up.
# "0" and "1" are levels that stay, None is the bridge's side, which other checks judge. The rows of STRAIGHT are judged
# as they stand: the brief says "always" of jd and host_miso, "the same signal" of eth_rstn, and that the chip's inputs
# are "wired straight to the pins". Of the pins of CARRIED it says only that they carry an output or a pad, so those may
# come LATE clocks after it. A level that stays never moves.
STRAIGHT = [
    *(("jd[%d]" % i, "chip output %d" % i) for i in range(7)),
    ("host_miso", "chip output 7"),
    ("chip input 0", "jc[0]", "sw[1]", "qspi_miso"),
    ("chip input 1", "jc[1]", "sw[0]", "uart_txd_in"),
    *(("chip input %d" % i, "jc[%d]" % i) for i in (2, 3, 4)),
    ("chip input 5", None, "sw[3]", "host_cs_n"),
    ("chip input 6", None, "sw[3]", "host_sck"),
    ("chip input 7", None, "sw[3]", "host_mosi"),
    ("what pad 8 reads", "ja[0]", "sw[2]", "eth_mdio"),
    *(("what pad %d reads" % (8 + i), "ja[%d]" % i) for i in range(1, 8)),
    ("qspi_wp_n", "1"),
    ("qspi_hold_n", "1"),
    ("eth_rstn", "rst_n"),
]
CARRIED = [
    ("uart_rxd_out", None, "sw[0]", "chip output 0"),
    ("qspi_cs", "1", "sw[1]", "chip output 2"),
    ("qspi_sck", "0", "sw[1]", "chip output 3"),
    ("qspi_mosi", "0", "sw[1]", "chip output 4"),
    ("eth_mdc", "0", "sw[2]", "chip output 2"),
    ("eth_mdio", "let go", "sw[2]", "pad 8"),
    ("ja[0]", "pad 8", "sw[2]", "let go"),
    *(("ja[%d]" % i, "pad %d" % (8 + i)) for i in range(1, 8)),
]
# The pins that the board can drive as well: the bit that switches the bench's own driver on, and that driver's level.
SHARED = {"eth_mdio": ("eth_mdio_en", "eth_mdio_drv"),
          **{"ja[%d]" % i: ("ja_en[%d]" % i, "ja_drv[%d]" % i) for i in range(8)}}
ROWS = [((*row, None, None)[:4], late) for rows, late in ((STRAIGHT, 0), (CARRIED, LATE)) for row in rows]

STATE = {"dirty": False}    # a test that sent commands did not reach its end: the next one resets with a break
POWER = {}                  # the first clocks after configuration, recorded once


def now():
    """Simulated time in ps."""
    return round(get_sim_time("ps"))


def lv(handle, i=None):
    """The level of a net as '0', '1', 'x' or 'z', read as text: int() of a value that is x or z raises.
    i picks bit i of a vector."""
    s = str(handle.value).lower()
    return s if i is None else s[-1 - i]


def hx(data):
    return " ".join("%02X" % v for v in data) or "nothing"


def word_hex(word):
    return hx(word.to_bytes(3, "big"))


def bits_hex(bits):
    """Bits as text, first bit first, as hex bytes. A byte with an x or a z in it stays as it is."""
    return " ".join("%02X" % int(b, 2) if set(b) <= {"0", "1"} else b
                    for b in (bits[i:i + 8] for i in range(0, len(bits), 8))) or "nothing"


def says(req, text):
    """One message, at most about 600 characters, that names the requirement."""
    return ("requirement%s %s of docs/arty-brief.md: %s" % ("s" if " and " in str(req) else "", req, text))[:600]


def fail(req, text) -> NoReturn:
    raise AssertionError(says(req, text))


class Port:
    """The PC's serial port on the wrapper's pins, shaped like a pyserial port. write, read, send_break and
    sleep are called from the driver's thread and run in the simulation; send, recv and brk are the same for a
    test that drives the line itself. bit_ns is the PC's bit time, 1000 when its clock is exact."""

    def __init__(self, bench, bit_ns=1000, timeout_clocks=5000):
        self.bench, self.tb = bench, bench.tb
        self.bit_ps = bit_ns * 1000
        self.timeout_ns = timeout_clocks * CHIP_NS  # how long a read waits for one more byte
        self.rx = []            # bytes received and not read yet
        self.heard = []         # every byte received in this test: (ps at which its start bit began, byte)
        self.edges = []         # every change of uart_rxd_out: (ps, level)
        self.sent = []          # every send: (ps at its start, ps at the end of its last stop bit, bytes)
        self.faults = []        # bytes with no stop bit, or with a bit that was neither 0 nor 1
        self.news = Event()

    async def listen(self):
        """Receives for the whole test: a byte is taken in the middle of its bits, as a PC's port takes it."""
        rxd = self.tb.uart_rxd_out
        while True:
            await FallingEdge(rxd)
            t0, byte, odd, bit = now(), 0, "", self.bit_ps
            await Timer(bit * 3 // 2, "ps")
            for i in range(8):
                level = lv(rxd)
                odd = odd or ("" if level in "01" else "bit %d was %s" % (i, level))
                byte |= (level == "1") << i
                await Timer(bit, "ps")
            if lv(rxd) != "1":
                odd = odd or "its stop bit was %s" % lv(rxd)
            if odd:
                self.faults.append("the byte on uart_rxd_out that started at %d ns reads %02X and %s"
                                   % (t0 // 1000, byte, odd))
            self.heard.append((t0, byte))
            self.rx.append(byte)
            self.news.set()

    async def watch(self):
        rxd = self.tb.uart_rxd_out
        while True:
            await rxd.value_change
            self.edges.append((now(), lv(rxd)))

    async def send(self, data):
        txd, t0 = self.tb.uart_txd_in, now()
        for byte in data:
            for level in (0, *[(byte >> i) & 1 for i in range(8)], 1):
                txd.value = level
                await Timer(self.bit_ps, "ps")
        self.sent.append((t0, now(), bytes(data)))

    async def recv(self, n):
        """Up to n bytes: fewer when no further byte came for the port's timeout."""
        while len(self.rx) < n:
            have = len(self.rx)
            self.news.clear()
            await First(self.news.wait(), Timer(self.timeout_ns, "ns"))
            if len(self.rx) == have:
                break
        out, self.rx[:n] = bytes(self.rx[:n]), []
        return out

    async def brk(self, seconds):
        self.tb.uart_txd_in.value = 0
        await Timer(round(seconds * 1e9), "ns")
        self.tb.uart_txd_in.value = 1

    @resume
    async def write(self, data):
        await self.send(data)

    @resume
    async def read(self, n):
        return await self.recv(n)

    @resume
    async def send_break(self, seconds):
        await self.brk(seconds)

    @resume
    async def sleep(self, seconds):
        await Timer(round(seconds * 1e9), "ns")

    @resume
    async def press(self):
        await self.bench.button()

    def reset_input_buffer(self):
        self.rx.clear()


class ButtonLink(SerialLink):
    """The driver's serial link with one change for the bench: reset() presses the RESET button where the PC
    would send a break. What was received until then is thrown away, and the first frame must be answered."""

    def reset(self):
        self.port.press()
        self.port.reset_input_buffer()
        self.frames([STATUS0])


class PmodHost:
    """A host on Pmod JB, as a microcontroller there would be one, in the shape of a link for the driver: frames, reset
    and wait. It drives host_cs_n, host_sck and host_mosi itself, with the timing of SpiHost in test/test.py: 8 clocks
    for each half of SCK, and host_miso taken in the moment in which it raises SCK. Its reset is host_rst_n."""

    HALF_NS = 8 * CHIP_NS

    def __init__(self, bench):
        self.bench, self.tb = bench, bench.tb
        self.words = []                 # every command since its last reset
        self.tb.host_cs_n_drv.value, self.tb.host_cs_n_en.value = 1, 1
        self.tb.host_rst_n_drv.value = 0        # it pulls the line low, or lets go of it

    async def frame(self, word):
        tb, got = self.tb, 0
        self.words.append(word)
        tb.host_cs_n_drv.value = 0
        await Timer(self.HALF_NS, "ns")
        for i in range(23, -1, -1):
            tb.host_mosi.value = word >> i & 1
            await Timer(self.HALF_NS, "ns")
            got = got << 1 | (lv(tb.host_miso) == "1")
            tb.host_sck.value = 1
            await Timer(self.HALF_NS, "ns")
            tb.host_sck.value = 0
        await Timer(self.HALF_NS, "ns")
        tb.host_cs_n_drv.value = 1
        await Timer(self.HALF_NS, "ns")
        return tuple(got.to_bytes(3, "big"))

    @resume
    async def frames(self, words):
        await self.bench.off_edge()
        return [await self.frame(w) for w in words]

    @resume
    async def reset(self):
        pull = self.tb.host_rst_n_en
        await self.bench.reset_by(lambda: pull.set(1), lambda: pull.set(0), 4 * CHIP_NS,
                                  "host_rst_n low for 4 clocks, with sw[3] up,")
        self.words.clear()

    @resume
    async def wait(self, seconds):
        await Timer(round(seconds * 1e9), "ns")


RULES = ("CS is low for 4 clocks or more before the first rising edge of SCK",
         "SCK is high for 4 clocks or more",
         "SCK is low for 4 clocks or more",
         "a frame has exactly 24 rising edges of SCK",
         "CS is low for 4 clocks or more after the 24th rising edge of SCK",
         "CS is high for 4 clocks or more between two frames",
         "MOSI is steady from 1 clock before to 1 clock after a rising edge of SCK",
         "while CS is high, and for 8 clocks after rst_n rises, SCK is low and CS is high")


class Watch:
    """What the bench watches in every test, from its first clock to its last.

    The host port: the chip's inputs 5, 6 and 7 (CS, SCK, MOSI) and rst_n, as the chip takes them at every rising
    edge of its clock, against the eight rules of the brief's table (requirement 5). The watch wakes when a level
    changes and counts the clocks in between, so it misses none: a time is the number of clocks from the first that
    takes one level to the first that takes the next. It judges from the first reset of a test on, and drops a frame
    that a reset cuts, as the chip does.

    The pins, from group 6 on: every row of STRAIGHT and CARRIED, at every change of any level in them (requirements 9,
    10 and 11). A pin that shows something else for longer than its row allows is broken. For SWITCH_WITHIN clocks after
    a test begins or a switch moves none is judged. A pin that two sides drive against each other shows x, and one that
    nobody drives shows its pull-up: a wrapper that drives a pin it should let go is seen as soon as the bench drives
    that pin too."""

    def __init__(self, tb, chip, pins):
        self.tb, self.chip, self.judges_pins = tb, chip, pins
        self.t0 = None              # ps of one rising edge of the chip's clock
        self.next = None            # (clock, levels, output 7, ps): what the chip takes at that clock, unless it
        self.last = None            # changes once more before; and the levels it took before that
        self.broken = {}            # a rule: (ps, message) of its first violation; "pin": (ps since when, requirement,
                                    # message) of the first pin that was wrong for too long
        self.at = {}                # the level of every pin and port of the rows, by the name it has there
        self.wrong = {}             # pin: (ps since when it is wrong, clocks it may be, what it must show, its switch)
        self.moved = now()          # ps of the last move of a switch, or of the start of the test
        self.frames = []            # (MOSI, output 7) at the 24 rising edges, for each whole frame since the last
        self.before = []            # reset; and the frames before that reset
        self.falls = []             # ps of every time rst_n went low
        self.armed = False          # this test has seen a reset
        self.up = None              # the first clock that took rst_n high after it
        self.cs_up = None           # the first clock that took CS high after the last frame
        self.frame = None           # the frame that runs
        self.count = 0              # frames begun since the reset

    def start(self):
        chip, tb = self.chip, self.tb
        for sig in (chip.rst_n, chip.ui_in):
            cocotb.start_soon(self.follow(sig, self.look))
        cocotb.start_soon(self.find_clock())
        if not self.judges_pins:
            return
        pins = [((name,), getattr(tb, name)) for name in (
            "uart_txd_in", "uart_rxd_out", "host_cs_n", "host_sck", "host_mosi", "host_miso", "qspi_cs", "qspi_sck",
            "qspi_mosi", "qspi_miso", "qspi_wp_n", "qspi_hold_n", "eth_mdc", "eth_mdio", "eth_mdio_en", "eth_mdio_drv",
            "eth_rstn")]
        pins.append((("rst_n",), chip.rst_n))
        pins += [([name % (first + i) for i in range(len(sig))], sig) for name, first, sig in (
            ("sw[%d]", 0, tb.sw), ("jd[%d]", 0, tb.jd), ("jc[%d]", 0, tb.jc), ("ja[%d]", 0, tb.ja),
            ("ja_en[%d]", 0, tb.ja_en), ("ja_drv[%d]", 0, tb.ja_drv), ("chip output %d", 0, chip.uo_out),
            ("chip input %d", 0, chip.ui_in), ("what pad %d reads", 8, chip.uio_in),
            ("pad %d's direction", 8, chip.uio_oe), ("pad %d's level", 8, chip.uio_out))]
        for names, sig in pins:                 # all of them, before the first change is judged
            self.at.update(zip(names, reversed(lv(sig))))
        for names, sig in pins:
            cocotb.start_soon(self.follow(sig, functools.partial(self.see, names, sig)))

    async def find_clock(self):
        await RisingEdge(self.chip.clk)
        self.t0 = now()

    async def follow(self, sig, look):
        while True:
            await ReadOnly()        # every change of this moment is done
            look()
            await sig.value_change

    def see(self, names, sig):
        """These pins may have changed: judges what was wrong until now, then looks for what is wrong from now on."""
        t, at = now(), self.at
        self.judge(t)
        at.update(zip(names, reversed(lv(sig))))
        if names[0] == "sw[0]":
            self.moved = t
        was, self.wrong = self.wrong, {}
        for (pin, down, switch, up), late in ROWS:
            shows = up if switch and at[switch] == "1" else down
            if self.want(pin, shows) not in (None, at[pin]):
                self.wrong[pin] = (was[pin][0] if pin in was else t, 0 if shows in ("0", "1") else late, shows, switch)

    def judge(self, t):
        """Nothing has changed since the last look, until now: a pin that was wrong then was wrong all that time."""
        for pin, (since, late, shows, switch) in self.wrong.items():
            due = max(since + late * CHIP_PS, self.moved + SWITCH_WITHIN * CHIP_PS)
            if t > due and "pin" not in self.broken:
                self.broken["pin"] = (since, *self.tell(due, pin, shows, switch))

    def want(self, pin, shows):
        """The level that this pin must have now, None for the bridge's."""
        at = self.at
        if pin not in SHARED:
            return shows if shows in (None, "0", "1") else at[shows]
        en, drv = SHARED[pin]
        drivers = {at[drv]} if at[en] == "1" else set()
        if shows != "let go" and at[shows + "'s direction"] != "0":
            drivers.add(at[shows + "'s level"])
        return "x" if len(drivers) > 1 else drivers.pop() if drivers else "1"

    def tell(self, t, pin, shows, switch):
        """The requirement and the message for a pin that shows something else."""
        at, more = self.at, ""
        if pin in SHARED:
            en, drv = SHARED[pin]
            pad = "pad 8" if shows == "let go" else shows
            more = " (%s has direction %s and level %s, the board drives %s; x: two drivers against each other)" % (
                pad, at[pad + "'s direction"], at[pad + "'s level"],
                "the pin " + at[drv] if at[en] == "1" else "nothing, so the pull-up counts")
        elif "chip input" in pin or "reads" in pin:
            more = " (the chip's inputs are wired straight to the pins)"
        req = (11 if shows in ("0", "1", "rst_n") or (pin, shows) == ("eth_mdio", "let go") else
               "9 and 10" if pin in SHARED or "reads" in pin else 9)
        return req, "%s is %s%s. At %d ns, with sw[3:0] at %s, it was %s and should have been %s%s." % (
            pin, shows, " while %s is %s" % (switch, "up" if at[switch] == "1" else "down") if switch else ", always",
            t // 1000, lv(self.tb.sw), at[pin], self.want(pin, shows), more)

    def look(self):
        t, ui = now(), lv(self.chip.ui_in)
        levels = (lv(self.chip.rst_n), ui[-1 - isa.HOST_CS], ui[-1 - isa.HOST_SCK], ui[-1 - isa.HOST_MOSI])
        k = 0 if self.t0 is None else (t - self.t0) // CHIP_PS + 1
        if self.next and k > self.next[0]:
            self.step(*self.next)
        self.next = (k, levels, lv(self.chip.uo_out, isa.HOST_MISO), t)

    def no(self, rule, t, measured):
        self.broken.setdefault(rule, (t, "%s. %s, at %d ns." % (RULES[rule - 1], measured, t // 1000)))

    def step(self, k, levels, miso, t):
        """From clock k on the chip takes these levels; they came at t."""
        rst, cs, sck, mosi = levels
        rst0, cs0, sck0, mosi0 = self.last or levels
        self.last = levels
        if rst != "1":
            if rst0 == "1":
                self.before, self.frames = self.frames, []
                self.falls.append(t)
            self.armed, self.up, self.cs_up, self.frame, self.count = True, None, None, None, 0
            return
        if not self.armed:
            return
        if self.up is None:
            self.up, cs0, sck0 = k, "1", "0"
        if (cs, sck) != ("1", "0") and (k - self.up < QUIET_CLOCKS or cs != "0" or sck not in "01"):
            self.no(8, t, "CS was %s and SCK %s, %d clocks after rst_n rose" % (cs, sck, k - self.up))
        if cs == "0" and cs0 != "0":
            self.count += 1
            if self.cs_up is not None and k - self.cs_up < 4:
                self.no(6, t, "Between frames %d and %d it was high for %d clocks"
                        % (self.count - 1, self.count, k - self.cs_up))
            self.frame = {"mosi": "", "miso": "", "sck": k, "rise": k}
        f = self.frame
        if f is None:
            return
        n = len(f["mosi"])                                      # rising edges so far
        if cs != "0":
            if n < 24:
                self.no(4, t, "Frame %d after the reset had %d when CS went high" % (self.count, n))
            elif n == 24 and k - f["rise"] < 4:
                self.no(5, t, "In frame %d after the reset it was low for %d clocks" % (self.count, k - f["rise"]))
            self.cs_up, self.frame = k, None
        elif sck != sck0 and sck == "1":
            low = k - f["sck"]                                  # clocks since SCK fell, or since CS fell
            if low < 4 and n == 0:
                self.no(1, t, "In frame %d after the reset it was low for %d clocks" % (self.count, low))
            elif low < 4:
                self.no(3, t, "In frame %d after the reset it was low for %d clocks before rising edge %d"
                        % (self.count, low, n + 1))
            if n == 24:
                self.no(4, t, "Frame %d after the reset had one more, %d clocks after the 24th"
                        % (self.count, k - f["rise"]))
            if mosi != mosi0 or mosi not in "01":
                self.no(7, t, "In frame %d after the reset it %s in the clock of rising edge %d"
                        % (self.count, "went from %s to %s" % (mosi0, mosi) if mosi in "01" else "was " + mosi, n + 1))
            f.update(mosi=f["mosi"] + mosi, miso=f["miso"] + miso, sck=k, rise=k)
            if n == 23:
                self.frames.append((f["mosi"], f["miso"]))
        elif sck != sck0:
            if k - f["sck"] < 4:
                self.no(2, t, "In frame %d after the reset it was high for %d clocks after rising edge %d"
                        % (self.count, k - f["sck"], n))
            f["sck"] = k

    def verdict(self):
        """The message of what went wrong first so far, None when nothing did. A pin comes before the rule that it broke
        in the same moment."""
        self.look()
        self.judge(now())
        if not self.broken:
            return None
        first = min(self.broken, key=lambda what: (self.broken[what][0], what != "pin"))
        if first == "pin":
            return says(*self.broken["pin"][1:])
        also = ", ".join("%d" % r for r in sorted(self.broken.keys() - {first, "pin"}))
        return says("5 (host port rule %d)" % first,
                    self.broken[first][1] + (" Broken in this test too: rule %s." % also if also else ""))

    def frame_text(self, i):
        """What went over the chip's host port as frame i since the last reset, 0 the first."""
        if i >= len(self.frames):
            return "The chip's host port saw %d whole frames." % len(self.frames)
        return ("On the chip's host port frame %d was %s, and output 7 answered %s."
                % (i + 1, bits_hex(self.frames[i][0]), bits_hex(self.frames[i][1])))


class Bench:
    """One test's view of the board: tb is tb_arty, chip the chip inside the wrapper, pc the PC's port, link
    the driver's link with the PC's break and button the same link with the RESET button for its reset."""

    def __init__(self, tb, name):
        self.tb, self.chip, self.name = tb, tb.dut.chip, name
        self.watch = Watch(tb, tb.dut.chip, pins=name >= "g6")
        self.pc = Port(self)
        self.link = SerialLink(self.pc, break_seconds=BREAK_S, settle_seconds=SETTLE_S, sleep=self.pc.sleep)
        self.button_link = ButtonLink(self.pc, break_seconds=BREAK_S, settle_seconds=SETTLE_S, sleep=self.pc.sleep)
        self.driven = {}        # what put() wrote last
        self.began = now()
        self.clean = False      # this test sent commands: the bridge is in step again only at its end

    async def clock(self):
        """CLK100MHZ, rising at 5 ns and every 10 ns from there. A test starts the clock again where the test
        before it stopped, so it first finishes the period that was cut."""
        self.watch.start()
        sig, phase = self.tb.CLK100MHZ, now() % BOARD_PS
        half = BOARD_PS // 2
        if phase >= half:
            sig.value = 1
            await Timer(BOARD_PS - phase, "ps")
            phase = 0
        sig.value = 0
        await Timer(half - phase, "ps")
        Clock(sig, BOARD_PS, "ps", impl=CLOCK_IMPL).start()

    async def start(self, reset=True):
        """The clock, the PC's receiver, and a reset: by the button, or by a break when the test before this
        one left the bridge with part of a command."""
        for name, level in REST.items():
            getattr(self.tb, name).value = level
        await self.clock()
        cocotb.start_soon(self.pc.listen())
        cocotb.start_soon(self.pc.watch())
        if not reset:
            return
        dirty, STATE["dirty"], self.clean = STATE["dirty"], True, True
        if dirty:
            # The test before this one may have stopped while rst_n was low. Let that reset end first: its end would
            # be taken for the end of this one, and the wrapper blamed for it.
            high = 0
            for _ in range(RESET_MAX):
                high = high + 1 if lv(self.chip.rst_n) == "1" else 0
                if high > LOW_WITHIN:
                    break
                await First(FallingEdge(self.chip.clk), Timer(4 * CHIP_NS, "ns"))
            txd = self.tb.uart_txd_in
            await self.reset_by(lambda: txd.set(0), lambda: txd.set(1), 1_200_000, "a break of 1.2 ms on uart_txd_in "
                                "(the test before this one failed, so the bench resets with a break)",
                                req=8, low_within=BREAK_CLOCKS + LOW_WITHIN)
            await Timer(AFTER_BREAK * CHIP_NS, "ns")
            for seen in (self.pc.rx, self.pc.heard, self.pc.edges, self.pc.faults):
                seen.clear()            # what came before the break belongs to the test that failed
        else:
            await self.button()
        if lv(self.tb.uart_rxd_out) != "1":
            fail(4, "nothing is sent that is not a reply, so uart_rxd_out is 1 after a reset. It is %s."
                 % lv(self.tb.uart_rxd_out))

    async def button(self, clocks=4):
        rst = self.tb.ck_rst
        await self.reset_by(lambda: rst.set(0), lambda: rst.set(1), clocks * CHIP_NS,
                            "the RESET button (ck_rst low for %d clocks, sw[3:0] at %s)" % (clocks, lv(self.tb.sw)))

    async def reset_by(self, press, release, hold_ns, what, req=3, low_within=LOW_WITHIN):
        """Holds one cause of reset for hold_ns, from 3 ns after a clock edge because it comes from outside, and
        looks at the chip's rst_n and host pins after every rising edge of the chip's clock: rst_n low within
        low_within clocks, low until 64 clocks or more after the cause is gone, high by itself within RESET_MAX
        clocks, and then 8 clocks with rst_n high, CS high and SCK low."""
        clk, chip = self.chip.clk, self.chip
        await First(RisingEdge(clk), Timer(4 * CHIP_NS, "ns"))
        if lv(clk) != "1":
            fail(2, "the chip's clock rises on every second rising edge of CLK100MHZ. It did not rise in 4 clocks "
                 "and reads %s, so nothing else can be tested." % lv(clk))
        await Timer(3, "ns")
        press()
        released = []

        async def hold():
            await Timer(hold_ns, "ns")
            release()
            released.append(now())

        cocotb.start_soon(hold())
        seen, tail = [], 0      # (ps, rst_n, CS, SCK) after each rising edge; samples since rst_n rose
        while tail <= QUIET_CLOCKS and len(seen) < hold_ns // CHIP_NS + RESET_MAX + 2 * QUIET_CLOCKS:
            await First(FallingEdge(clk), Timer(4 * CHIP_NS, "ns"))
            seen.append((now(), lv(chip.rst_n), lv(chip.ui_in, isa.HOST_CS), lv(chip.ui_in, isa.HOST_SCK)))
            if released and seen[-1][1] != "0" and any(s[1] == "0" for s in seen):
                tail += 1
        self.check_reset(seen, released[0] if released else None, what, req, low_within)

    def check_reset(self, seen, t_release, what, req, low_within):
        levels = "".join(s[1] for s in seen)
        low = levels.find("0")
        if low < 0:
            fail(req, "rst_n is low while a cause of reset holds. With %s it stayed %s for %d clocks."
                 % (what, levels[:1], len(seen)))
        if low + 1 > low_within:
            fail(req, "rst_n must be low within %d clocks of %s. It went low after %d clocks."
                 % (low_within, what, low + 1))
        up = next((i for i in range(low, len(seen)) if seen[i][1] != "0"), None)
        if up is None:
            fail(req, "rst_n rises by itself when the cause is gone. After %s it was still low %d clocks later "
                 "(the bench waits %d: a command must be answered 5,000 clocks after a break)."
                 % (what, len(seen) - low, RESET_MAX))
        if seen[up][1] != "1":
            fail(req, "rst_n after %s went from 0 to %s." % (what, seen[up][1]))
        # The chip sees a sample at the rising edge half a clock (10 ns) after it.
        after = sum(1 for s in seen[low:up] if t_release is not None and s[0] + 10_000 > t_release)
        if t_release is None or seen[up][0] <= t_release:
            fail(req, "rst_n is low while the cause holds and at least %d clocks longer. With %s it rose after %d "
                 "clocks, while the cause still held." % (RESET_CLOCKS, what, up - low))
        if after < RESET_CLOCKS:
            fail(req, "rst_n is low while the cause holds and at least %d clocks longer. After %s ended it was "
                 "low for %d clocks." % (RESET_CLOCKS, what, after))
        quiet = seen[up:up + QUIET_CLOCKS + 1]
        wrong = next((i for i, s in enumerate(quiet) if s[1:] != ("1", "1", "0")), None)
        if wrong is not None or len(quiet) <= QUIET_CLOCKS:
            s = quiet[wrong] if wrong is not None else ("", "-", "-", "-")
            fail("5 (host port rule 8)", "for %d clocks after rst_n rises it stays 1, CS (chip input 5) is 1 and SCK "
                 "(input 6) is 0. After %s, %d clocks after rst_n rose: rst_n %s, CS %s, SCK %s."
                 % (QUIET_CLOCKS, what, 0 if wrong is None else wrong, s[1], s[2], s[3]))

    async def run(self, fn, *args, req=4):
        """Runs blocking driver code in its thread. The driver's own error fails the test with its message."""
        try:
            return await bridge(fn)(*args)
        except HostError as e:
            fail(req, "the host driver gave up: %s" % str(e).split(" Check on the board")[0])

    async def frames(self, words, req=4):
        """Commands through the driver's link, 64 at a time: one (id, status, rx_head) for each."""
        return await self.run(self.link.frames, list(words), req=req)

    async def play(self, text):
        """Loads a program into engine 0 and sends the command that starts it. The reply to that command comes while
        the program runs already: the test reads it at its end, with played()."""
        words = loading(asm.assemble(text))
        await self.replies(words, 4, "the %d commands that load a program" % len(words))
        await self.pc.send(RUN0.to_bytes(3, "big"))

    async def played(self):
        got = await self.pc.recv(3)
        if tuple(got) != IDLE:
            fail(4, "sent %s (CFG CTRL = RUN | CLR, engine 0) after a program was loaded. The chip answers %s, and the "
                 "PC received %s. %s" % (word_hex(RUN0), hx(IDLE), hx(got),
                                         self.watch.frame_text(len(self.watch.frames) - 1)))

    async def until(self, cond, clocks):
        """Whether cond() came true within that many clocks. It is asked once a clock."""
        for _ in range(clocks):
            if cond():
                return True
            await Timer(CHIP_NS, "ns")
        return cond()

    async def off_edge(self):
        """Waits until 3 ns after a rising edge of the chip's clock: what comes from outside comes at no edge."""
        await Timer((self.watch.t0 + 3000 - now()) % CHIP_PS or CHIP_PS, "ps")

    async def switch(self, *up):
        """Puts these switches up and the others down. The pins have been at rest before it for as long as the wrapper
        may take to follow, as they would at a desk."""
        await Timer(SWITCH_WITHIN * CHIP_NS, "ns")
        await self.off_edge()
        self.tb.sw.value = sum(1 << i for i in up)
        await Timer(SWITCH_WITHIN * CHIP_NS, "ns")

    def pins(self, *names):
        """The levels of these pins for a simulated device, 1 or 0, by their names in Watch."""
        return [int(self.watch.at[name] == "1") for name in names]

    def put(self, **levels):
        """What a simulated device drives, by the names of tb_arty.v: only a level that changes is written."""
        for name, level in levels.items():
            if self.driven.get(name) != level:
                self.driven[name] = level
                getattr(self.tb, name).value = level

    async def each_clock(self, step):
        """Calls step() in the middle of every chip clock: a simulated device on the pins, or a recorder."""
        while True:
            await FallingEdge(self.chip.clk)
            step()

    async def board_step(self, step, *args, req, where):
        """Runs a step of mockingbird/board.py and gives the bytes it brought back. When the board did not show what the
        brief says, the message is its verdict, after where: what the simulated board has on its pins."""
        ok, data, verdict = await self.run(step, *args, req=req)
        if not ok:
            fail(req, "%s. The board step %s says: %s." % (where, step.__name__, verdict.rstrip(".?")))
        return data

    async def in_step(self):
        """After a low line that may have counted as a byte or two, bytes of 00 until a reply comes put the PC and the
        bridge back in step. With what may be left over they make a STATUS or a reserved command: no change."""
        pc = self.pc
        keep, pc.timeout_ns = pc.timeout_ns, (REPLY_WITHIN + 600) * CHIP_NS
        for _ in range(3):
            await pc.send(b"\0")
            if await pc.recv(3):
                break
        pc.timeout_ns = keep

    async def replies(self, words, req, what):
        """Sends commands, the first ones since a reset, with no gap between any two bytes. Each gets the reply that
        the model gives, and nothing in them resets the chip."""
        since, want = now(), model_answers(tuple(words))
        await self.pc.send(b"".join(w.to_bytes(3, "big") for w in words))
        got = await self.pc.recv(3 * len(words))
        self.no_reset(since, "%s (a byte holds the line low for 450 clocks at most)" % what)
        for i, word in enumerate(words):
            if got[3 * i:3 * i + 3] != bytes(want[i]):
                fail(req, "%s get %d right replies in order. %d of %d bytes came back. The first wrong reply is number "
                     "%d, to %s: the model's chip answers %s, and the PC received %s. %s"
                     % (what, len(words), len(got), 3 * len(words), i + 1, word_hex(word), hx(want[i]),
                        hx(got[3 * i:3 * i + 3]), self.watch.frame_text(i)))

    def cause(self, req, text) -> NoReturn:
        """Fails with what the test knows to be the cause: the rules that broke after it are not the message."""
        self.watch.broken, self.watch.armed = {}, False
        fail(req, text)

    def no_reset(self, since, what, req=8, why="the line low for %d clocks or fewer is no break and resets nothing"
                 % NO_BREAK_CLOCKS):
        """rst_n has not gone low since that time."""
        self.watch.look()
        fell = next((t for t in self.watch.falls if t >= since), None)
        if fell is not None:
            self.cause(req, "%s. During %s rst_n went low, %d clocks after the start and at %d ns."
                       % (why, what, (fell - since) // CHIP_PS, fell // 1000))

    def no_frame(self, before, req, why):
        """No frame has begun on the chip's host port since Watch had counted that many."""
        begun = self.watch.count - before
        if begun:
            self.cause(req, "%s, and the chip's host port saw %d frames begin. %s"
                       % (why, begun, self.watch.frame_text(before)))

    def carried(self, words, req=4, why="every command goes to the chip as one frame of its 24 bits, the first bit "
                "first, and no other frame does"):
        """These commands, and nothing else, went to the chip since its last reset, each as one frame."""
        want, got = [word_hex(w) for w in words], [bits_hex(mosi) for mosi, _ in self.watch.frames]
        if got != want:
            i = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
            fail(req, "%s. The host sent %d commands and the chip's host port saw %d whole frames. The first that "
                 "differs is number %d: the command was %s, the frame %s."
                 % (why, len(want), len(got), i + 1, (want + ["none"])[i], (got + ["none"])[i]))

    async def finish(self):
        bad = self.watch.verdict()
        if bad:
            raise AssertionError(bad)
        if self.pc.faults:
            fail(4, "the reply is byte for byte what the chip sent, 8N1 with bits of 50 clocks: %s (%d such bytes)."
                 % (self.pc.faults[0], len(self.pc.faults)))
        if self.pc.rx:
            fail(4, "nothing is ever sent that is not a reply. The test read every reply it had asked for, and "
                 "%d more bytes came: %s." % (len(self.pc.rx), hx(self.pc.rx[:16])))
        if self.clean:
            STATE["dirty"] = False
        # End inside a high phase of CLK100MHZ (7.5 ns into its period), not on one of its edges: the next test
        # takes the clock over from there, and a write at the very start of a test can land 1 ps late.
        await Timer((BOARD_PS * 3 // 4 - now()) % BOARD_PS or BOARD_PS, "ps")
        cocotb.log.info("%s: %d bytes from the PC, %d bytes back, %.3f ms simulated", self.name,
                        sum(len(s[2]) for s in self.pc.sent), len(self.pc.heard), (now() - self.began) / 1e9)


def arty(ms):
    """A test of this file: skipped while the wrapper is not written, a Bench as its argument, the bench's own
    checks at its end, and a timeout of ms, about three times the simulated time of a passing run, plus
    RECOVER_MS. When the test fails and Watch has seen something broken, the first of it is the message."""
    def deco(fn):
        @functools.wraps(fn)
        async def run(tb):
            if not HAVE:
                raise AssertionError(ABSENT)
            b = Bench(tb, fn.__name__)
            try:
                await fn(b)
                await b.finish()
            except AssertionError:
                bad = b.watch.verdict()
                if bad:
                    raise AssertionError(bad) from None
                raise
        return cocotb.test(skip=not HAVE, timeout_time=ms + RECOVER_MS, timeout_unit="ms")(run)
    return deco


# ---- group 1: the clock and the reset

async def power_up(b):
    """The first clocks after configuration, recorded once for the tests that judge them: the levels before the
    first rising edge of CLK100MHZ (at 1 ns: at time 0 itself a net can still read z) and after every rising
    edge, until rst_n has been high for 10 chip clocks."""
    if POWER:
        return POWER
    if now() != 0:
        raise AssertionError("this test looks at the first clocks after configuration, so it has to be the first "
                             "to run: pick it with its whole group, COCOTB_TEST_FILTER=g1_")
    tb, chip = b.tb, b.chip
    rows, high = [], 0

    def sample():
        rows.append((lv(chip.clk), lv(chip.rst_n), lv(chip.ui_in, isa.HOST_CS), lv(chip.ui_in, isa.HOST_SCK),
                     lv(tb.eth_rstn), lv(tb.eth_ref_clk), lv(tb.uart_rxd_out)))

    await Timer(1, "ns")
    sample()
    await b.clock()
    while high < 20 and len(rows) < 2 * (RESET_MAX + 100):
        await FallingEdge(tb.CLK100MHZ)
        sample()
        high = high + 1 if rows[-1][1] == "1" else 0
    for i, name in enumerate(("clk", "rst_n", "cs", "sck", "eth_rstn", "eth_ref_clk", "rxd")):
        POWER[name] = "".join(r[i] for r in rows)
    # rising edges of the chip's clock, as indices of rising edges of CLK100MHZ (index 0 is time 0)
    POWER["edges"] = [k for k in range(1, len(rows)) if POWER["clk"][k - 1:k + 1] == "01"]
    return POWER


@arty(1)
async def g1_the_chip_clock_rises_on_every_second_edge_of_clk100mhz_from_the_start(b):
    clk = (await power_up(b))["clk"]
    wrong = next((k for k in range(1, len(clk)) if clk[k] not in "01" or clk[k] == clk[k - 1]), None)
    if clk[0] not in "01" or wrong is not None:
        fail(2, "the chip's clock rises on every second rising edge of CLK100MHZ, from the start. Its level "
             "before the first and after rising edges 1 to 15 of CLK100MHZ: %s. First wrong after edge %s (x: a "
             "register that nothing ever gave a value)." % (" ".join(clk[:16]), 0 if wrong is None else wrong))


@arty(1)
async def g1_rst_n_is_low_for_64_clocks_after_configuration_and_rises_by_itself(b):
    p = await power_up(b)
    clk, rst, edges = p["clk"], p["rst_n"], p["edges"]
    if rst[0] != "0":
        fail(3, "rst_n is low from the moment the FPGA is configured. Before the first rising edge of CLK100MHZ "
             "it is %s." % rst[0])
    low = sum(1 for k in edges if rst[k - 1] == "0")        # the chip sees at edge k what was there before it
    if "1" not in rst:
        fail(3, "rst_n goes high by itself after configuration. It was %s for %d clocks, and the bench waits "
             "%d." % (rst[-1], low, RESET_MAX))
    up = rst.index("1")
    if set(rst[:up]) != {"0"} or set(rst[up:]) != {"1"}:
        fail(3, "rst_n is low after configuration, rises once and stays high. Its levels around the rise, one "
             "per rising edge of CLK100MHZ: %s." % " ".join(rst[max(0, up - 4):up + 12]))
    if low < RESET_CLOCKS:
        fail(3, "rst_n is low for at least %d clocks after configuration. The chip saw it low at %d rising edges "
             "of its clock." % (RESET_CLOCKS, low))
    if clk[up - 1:up + 1] != "01":
        fail(3, "rst_n changes only at a rising edge of the chip's clock. It rose at rising edge %d of "
             "CLK100MHZ, where the chip's clock went from %s to %s." % (up, clk[up - 1], clk[up]))


@arty(1)
async def g1_the_host_pins_are_quiet_for_8_clocks_after_rst_n_rises(b):
    p = await power_up(b)
    up = p["rst_n"].find("1")
    if up < 0:
        fail(3, "rst_n goes high by itself after configuration. It did not within %d clocks." % RESET_MAX)
    span = slice(up, up + 2 * QUIET_CLOCKS + 1)             # two samples a chip clock
    cs, sck = p["cs"][span], p["sck"][span]
    if set(cs) != {"1"} or set(sck) != {"0"} or set(p["rst_n"][span]) != {"1"}:
        fail("5 (host port rule 8)", "for 8 clocks after rst_n rises it stays 1, CS (chip input 5) is 1 and SCK "
             "(input 6) is 0. After configuration, one level per rising edge of CLK100MHZ from the rise on: "
             "rst_n %s, CS %s, SCK %s." % (p["rst_n"][span], cs, sck))
    if set(p["rxd"]) != {"1"}:
        fail(4, "nothing is ever sent that is not a reply. After configuration uart_rxd_out read %s before the "
             "first rising edge of CLK100MHZ and was not 1 after edge %d."
             % (p["rxd"][0], next(k for k, v in enumerate(p["rxd"]) if v != "1")))


@arty(1)
async def g1_eth_rstn_follows_rst_n_and_eth_ref_clk_has_a_40_ns_period(b):
    p = await power_up(b)
    rst, eth, ref, edges = p["rst_n"], p["eth_rstn"], p["eth_ref_clk"], set(p["edges"])
    differ = next((k for k in range(len(rst)) if rst[k] != eth[k]), None)
    if differ is not None:
        fail(11, "eth_rstn is the same signal as rst_n. %s rst_n was %s and eth_rstn was %s."
             % ("Before the first rising edge of CLK100MHZ" if differ == 0 else
                "After rising edge %d of CLK100MHZ" % differ, rst[differ], eth[differ]))
    wrong = next((k for k in range(1, len(ref)) if ref[k] not in "01" or (ref[k] != ref[k - 1]) != (k in edges)),
                 None)
    if ref[0] not in "01" or wrong is not None:
        rises = [k for k in range(1, len(ref)) if ref[k - 1:k + 1] == "01"]
        periods = sorted({10 * (k2 - k1) for k1, k2 in zip(rises, rises[1:])})
        fail(11, "eth_ref_clk is 25 MHz: it toggles on every rising edge of the chip's clock, from the start and "
             "during a reset too, so its period is 40 ns. Its level before the first and after rising edges 1 to 15 of "
             "CLK100MHZ: %s. Periods measured, in ns: %s." % (" ".join(ref[:16]), periods or "none"))


@arty(1)
async def g1_the_button_pressed_for_4_clocks_resets_for_64_clocks_more(b):
    await b.start(reset=False)
    await b.button(4)


@arty(1)
async def g1_the_button_held_for_300_clocks_resets_until_64_clocks_after_it(b):
    await b.start(reset=False)
    await b.button(300)


# ---- group 2: the bridge

@arty(2)
async def g2_the_id_comes_back_through_the_bridge(b):
    await b.start()
    got = await b.frames([STATUS0])
    if got != [IDLE]:
        fail(4, "sent 00 00 00 (STATUS, engine 0) after a reset. The chip answers %s, and the PC received "
             "%s. %s" % (hx(IDLE), hx(got[0]), b.watch.frame_text(0)))
    await b.run(Host(b.button_link).reset)      # the driver's own start: all four engines answer ID 10 00


def every_kind():
    """One frame of every kind, as (word, what it is). The replies depend on the engine, on the command and on
    the data of the frames before, and on no timing: the one program that does anything by itself has filled its
    RX FIFO a few dozen clocks after its start and changes nothing from then on, and a command is 1,500 clocks."""
    out = []

    def add(what, cmd, eng, reg=0, data=0):
        out.append((isa.host_frame(cmd, eng, reg, data), "%s, engine %d" % (what, eng)))

    def status():
        for eng in range(4):
            add("STATUS", isa.CMD_STATUS, eng)

    status()
    # What the chip with memory macros leaves reserved: register 5 of the second bank, which command 6 writes.
    # Command 5 reads the memory back (isa.CMD_PEEK): it comes further down, where words are loaded. Command 7
    # with register 5 was reserved too, until the frame memory: it is a MEM frame now, which writes END and
    # returns the memory's state, 00 00 while the memory is empty (docs/isa-v1.md, "Frame memory").
    for cmd, eng in ((7, 1), (6, 1), (7, 2), (7, 3), (6, 3), (7, 0)):
        add("MEM END" if cmd == isa.CMD_MEM else "reserved: command 6, register 5", cmd, eng, 5, 0xA55A)
    add("PUSH", isa.CMD_PUSH, 0, 0, 0xA5)
    for byte in (0x3C, 0xC3):
        add("PUSH", isa.CMD_PUSH, 2, 0, byte)
    for i in range(isa.FIFO_DEPTH + 1):                     # the last one finds the FIFO full
        add("PUSH", isa.CMD_PUSH, 1, 0, 0x80 + i)
    status()
    for eng in range(4):
        add("POP", isa.CMD_POP, eng)
    values = {"CLKDIV": 3, "CTRL": isa.CTRL_CLR, "START": 1, "SHIFT": 3, "JMPPIN": 2, "PTR": 5,
              "LINK": isa.LINK_EN | 0, "POLY": 0x1021}
    for name, reg in isa.CFG.items():                       # every register, on an engine that does not run
        add("CFG %s = 0x%X" % (name, values[name]), isa.CMD_CFG, 2, reg, values[name])
    add("STATUS", isa.CMD_STATUS, 2)
    add("CFG LINK = 0", isa.CMD_CFG, 2, isa.CFG["LINK"], 0)
    add("STATUS", isa.CMD_STATUS, 2)
    prog = asm.assemble((PROGS / "uart_tx.s").read_text())  # a program that waits for a byte, loaded as the
    add("CFG PTR = 0", isa.CMD_CFG, 3, isa.CFG["PTR"], 0)   # driver loads it
    for w in prog.words:
        add("PROG 0x%04X" % w, isa.CMD_PROG, 3, 0, w)
    for name, v in prog.cfg.items():
        add("CFG %s = %d" % (name, v), isa.CMD_CFG, 3, isa.CFG[name], v)
    add("CFG CTRL = RUN | CLR", isa.CMD_CFG, 3, isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    add("STATUS", isa.CMD_STATUS, 3)
    add("PROG to a running engine", isa.CMD_PROG, 3, 0, 0xFFFF)
    add("STATUS", isa.CMD_STATUS, 3)
    add("PEEK to a running engine", isa.CMD_PEEK, 3)        # reads nothing: the reply is the register, still 0
    add("CFG CTRL = 0", isa.CMD_CFG, 3, isa.CFG["CTRL"], 0)
    add("STATUS", isa.CMD_STATUS, 3)
    # The memory read back through the bridge: each PEEK's reply is the word the PEEK before it read, in the
    # place of the status and the head. The last one reads one word more, which is loaded too.
    assert len(prog.words) >= 4, "test_arty's own list: the read-back below wants four loaded words"
    add("CFG PTR = 0", isa.CMD_CFG, 3, isa.CFG["PTR"], 0)
    for i in range(4):
        add("PEEK that reads word %d" % i, isa.CMD_PEEK, 3, 5, 0xA55A)
    add("STATUS", isa.CMD_STATUS, 3)
    add("CFG CTRL = CLR", isa.CMD_CFG, 3, isa.CFG["CTRL"], isa.CTRL_CLR)
    add("CFG CTRL = CLR", isa.CMD_CFG, 1, isa.CFG["CTRL"], isa.CTRL_CLR)
    status()
    # A program that pushes without waiting, with a tick every clock: its RX FIFO is full and RX_OVF is set long
    # before the next command. These are the only replies of the file with RX_FULL or RX_OVF in them: with the
    # FIFO full while it runs, and after a POP on the stopped engine with RX_OVF alone.
    over = asm.assemble("loop:  PUSH NOBLOCK\n       JMP  loop\n")
    add("CFG CLKDIV = 0", isa.CMD_CFG, 0, isa.CFG["CLKDIV"], 0)
    add("CFG PTR = 0", isa.CMD_CFG, 0, isa.CFG["PTR"], 0)
    for w in over.words:
        add("PROG 0x%04X" % w, isa.CMD_PROG, 0, 0, w)
    add("CFG CTRL = RUN | CLR", isa.CMD_CFG, 0, isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    add("STATUS", isa.CMD_STATUS, 0)
    add("CFG CTRL = 0", isa.CMD_CFG, 0, isa.CFG["CTRL"], 0)
    add("POP", isa.CMD_POP, 0)
    add("STATUS", isa.CMD_STATUS, 0)
    add("CFG CTRL = CLR", isa.CMD_CFG, 0, isa.CFG["CTRL"], isa.CTRL_CLR)
    add("STATUS", isa.CMD_STATUS, 0)
    return out


@functools.cache
def model_answers(words):
    """What the reference model's chip answers to the same commands (a tuple), through the simulated bridge of the
    driver's own tests (tests/bridge_model.py), after a break."""
    port = BridgePort()
    link = SerialLink(port, sleep=port.sleep)
    link.reset()
    return link.frames(list(words))


@arty(8)
async def g2_one_frame_of_every_kind_gets_the_reply_the_model_gives(b):
    await b.start()
    kinds = every_kind()
    words = [w for w, _ in kinds]
    want = model_answers(tuple(words))
    ones = zeros = 0
    for word, (_, status, _) in zip(words, want):           # the list's own check: status bit 7 is always 0
        if word >> 21 != isa.CMD_PEEK:                      # (a PEEK's reply has a memory word in that place)
            ones, zeros = ones | status, zeros | ~status
    assert ones & zeros & 0x7F == 0x7F, ("test_arty's own list of frames, not the wrapper: a status bit is never 1 "
                                         "or never 0 in the model's replies (ever 1: 0x%02X)" % ones)
    got = await b.frames(words)
    for i, (word, what) in enumerate(kinds):
        if got[i] != want[i]:
            fail(4, "a command gets its reply, byte for byte what the chip sent. Command %d of %d, sent %s (%s): "
                 "the model's chip answers %s, and the PC received %s. The command before it: %s. %s"
                 % (i + 1, len(kinds), word_hex(word), what, hx(want[i]), hx(got[i]),
                    "none" if i == 0 else "%s (%s)" % (word_hex(words[i - 1]), kinds[i - 1][1]),
                    b.watch.frame_text(i)))


@arty(1)
async def g2_a_reply_starts_within_1000_clocks_of_its_command(b):
    await b.start()
    pc = b.pc
    for word, what, want in ((STATUS0, "STATUS, engine 0", IDLE),
                             (isa.host_frame(isa.CMD_PUSH, 0, 0, 0x55), "PUSH 0x55, engine 0", IDLE),
                             (isa.host_frame(isa.CMD_CFG, 0, isa.CFG["PTR"], 0), "CFG PTR = 0, engine 0",
                              (isa.HOST_ID, 0, 0)),
                             (isa.host_frame(isa.CMD_POP, 3, 0, 0), "POP, engine 3", IDLE)):
        await pc.send(word.to_bytes(3, "big"))
        end, first = pc.sent[-1][1], len(pc.heard)
        got = await pc.recv(3)
        clocks = None if len(pc.heard) == first else (pc.heard[first][0] - end) / (CHIP_NS * 1000)
        if clocks is None or clocks > REPLY_WITHIN:
            fail(4, "a reply starts within %d clocks of the end of its command's last stop bit, when no earlier "
                 "reply is going out. Sent %s (%s) alone: %s."
                 % (REPLY_WITHIN, word_hex(word), what, "no reply came in %d clocks" % (pc.timeout_ns // CHIP_NS)
                    if clocks is None else "the reply started %d clocks after it" % clocks))
        if tuple(got) != want:
            fail(4, "sent %s (%s) alone. The chip answers %s, and the PC received %s. %s"
                 % (word_hex(word), what, hx(want), hx(got), b.watch.frame_text(len(pc.sent) - 1)))


@arty(1)
async def g2_reply_bits_are_50_clocks_long(b):
    await b.start()
    pc, bit = b.pc, BIT_CLOCKS * CHIP_NS * 1000
    words = [STATUS0, isa.host_frame(isa.CMD_PUSH, 0, 0, 0x55), STATUS0]
    want = [IDLE, IDLE, (isa.HOST_ID, 0, 0)]
    got = await b.frames(words)
    if got != want:
        fail(4, "sent %s in a row. The chip answers %s, and the PC received %s."
             % (", ".join(word_hex(w) for w in words), ", ".join(hx(r) for r in want), ", ".join(hx(r) for r in got)))
    for n, (t0, byte) in enumerate(pc.heard):
        inside = [t - t0 for t, _ in pc.edges if t0 <= t < t0 + 10 * bit]
        off = next((t for t in inside if t % bit), None)
        if off is not None:
            fail(4, "reply bits are 50 clocks long. In reply byte %d (%02X) the line changed %.1f clocks after its "
                 "start bit began: every change is a whole number of bits from there. All its changes, in "
                 "clocks: %s." % (n + 1, byte, off / (CHIP_NS * 1000),
                                  " ".join("%g" % (t / (CHIP_NS * 1000)) for t in inside)))
        if n + 1 < len(pc.heard) and pc.heard[n + 1][0] - t0 < 10 * bit:
            fail(4, "reply bits are 50 clocks long, the stop bit too. Reply byte %d (%02X) started %g clocks after "
                 "byte %d: a byte takes 500." % (n + 2, pc.heard[n + 1][1],
                                                 (pc.heard[n + 1][0] - t0) / (CHIP_NS * 1000), n + 1))


@arty(1)
async def g2_nothing_is_sent_that_is_not_a_reply(b):
    await b.start()
    pc, wait = b.pc, 3000 * CHIP_NS

    def quiet(when):
        if pc.edges or pc.rx:
            fail(4, "nothing is ever sent that is not a reply. %s, uart_rxd_out changed %d times in 3,000 clocks "
                 "and the PC received %s." % (when, len(pc.edges), hx(pc.rx)))

    await Timer(wait, "ns")
    quiet("After a reset, with nothing sent")
    await pc.send(b"\x00\x00")
    await Timer(wait, "ns")
    quiet("After two bytes of a command, 00 00")
    await pc.send(b"\x00")
    got = await pc.recv(3)
    if tuple(got) != IDLE:
        fail(4, "a command is three bytes, however long the PC waits between them. Sent 00 00, 3,000 clocks "
             "later 00: the chip answers %s, and the PC received %s." % (hx(IDLE), hx(got)))
    pc.edges.clear()
    await Timer(wait, "ns")
    quiet("After the reply to one command")


# ---- group 3: the host port. Watch judges its eight rules in every test; here the frames have bits that alternate,
#      so that MOSI changes between any two of them, alone and in a row.

@arty(1)
async def g3_every_command_is_one_frame_and_the_eight_rules_hold(b):
    await b.start()
    alone, row = [0xAAAAAA], [0x155555, 0xFFFFFF, 0x000000, 0xE00001, 0x1FFFFE]     # STATUS, a PEEK, and two MEM
    await b.frames(alone, req=5)                                                    # frames: a PC frame and a PUT
    b.carried(alone)
    await b.frames(row, req=5)
    b.carried(alone + row)


# ---- group 4: commands in a row, and the PC's clock

def loading(prog):
    """The commands that load a program into engine 0, as the driver sends them."""
    return ([isa.host_frame(isa.CMD_CFG, 0, isa.CFG["PTR"], 0)]
            + [isa.host_frame(isa.CMD_PROG, 0, 0, w) for w in prog.words]
            + [isa.host_frame(isa.CMD_CFG, 0, isa.CFG[name], v) for name, v in prog.cfg.items()])


RUN0 = isa.host_frame(isa.CMD_CFG, 0, isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)


def session_of_64():
    """64 commands that are a session of their own: load a program that sends every byte back, start it, and then
    PUSH and POP in turn. No two bytes pushed are the same and each comes back in the replies, so a command or a
    reply that is lost, doubled or out of place changes every reply after it."""
    words = loading(asm.assemble("again:\n PULL\n MOV ISR, OSR\n PUSH\n JMP again\n")) + [RUN0]
    pushes = (isa.host_frame(isa.CMD_PUSH, 0, 0, (0x1D + 0x53 * i) & 0xFF) for i in range(64))
    words.append(next(pushes))
    while len(words) < 64:
        words += [next(pushes), isa.host_frame(isa.CMD_POP, 0, 0, 0)]
    return words[:64]


async def in_a_row(b, bit_ns):
    """64 commands with no gap between any two bytes, from a PC whose bits are bit_ns long, against the model."""
    b.pc.bit_ps = bit_ns * 1000
    await b.start()
    words = session_of_64()
    await b.replies(words, 6, "64 commands back to back, with bits of %d ns," % bit_ns)
    b.carried(words, req=6)


@arty(6)
async def g4_64_commands_in_a_row_from_a_pc_with_an_exact_clock(b):
    await in_a_row(b, 1000)


@arty(6)
async def g4_64_commands_in_a_row_from_a_pc_half_a_percent_fast(b):
    await in_a_row(b, 995)


@arty(6)
async def g4_64_commands_in_a_row_from_a_pc_half_a_percent_slow(b):
    await in_a_row(b, 1005)


async def one_command(b, bit_ns):
    """One command from a PC whose bits are bit_ns long. The first and the last two data bits of its bytes differ, so
    a bit that is taken from its neighbour shows in the frame."""
    b.pc.bit_ps = bit_ns * 1000
    await b.start()
    word = isa.host_frame(isa.CMD_CFG, 0, isa.CFG["PTR"], 0x55AA)       # 45 55 AA
    await b.pc.send(word.to_bytes(3, "big"))
    got = await b.pc.recv(3)
    if tuple(got) != IDLE:
        fail(7, "one command from a PC whose bits are %d ns long, in place of 1000, gets its reply. Sent %s after a "
             "reset: the chip answers %s, and the PC received %s. %s"
             % (bit_ns, word_hex(word), hx(IDLE), hx(got), b.watch.frame_text(0)))
    b.carried([word], req=7)


@arty(1)
async def g4_one_command_from_a_pc_2_percent_fast(b):
    await one_command(b, 980)


@arty(1)
async def g4_one_command_from_a_pc_2_percent_slow(b):
    await one_command(b, 1020)


# ---- group 5: the break

def waiting():
    """The commands that start a program which waits for a byte that never comes: RUNNING, bit 2 of the status byte,
    is set from there on (ID 1C 00) until something resets the chip (ID 10 00)."""
    return loading(asm.assemble("PULL\n")) + [RUN0]


@arty(2)
async def g5_bytes_of_zero_back_to_back_reset_nothing(b):
    await b.start()
    words = waiting() + [STATUS0] * 12
    await b.replies(words, 8, "%d commands, the last 12 of them 00 00 00," % len(words))


@arty(1)
async def g5_the_line_low_for_500_clocks_resets_nothing(b):
    await b.start()
    pc, words = b.pc, waiting()
    await b.replies(words, 4, "the %d commands that start a program" % len(words))
    pc.edges.clear()
    await b.off_edge()
    since, b.tb.uart_txd_in.value = now(), 0
    await Timer(NO_BREAK_CLOCKS * CHIP_NS, "ns")
    b.tb.uart_txd_in.value = 1
    await Timer(1000 * CHIP_NS, "ns")
    b.no_reset(since, "%d clocks with uart_txd_in low" % NO_BREAK_CLOCKS)
    if pc.edges:
        fail(4, "nothing is ever sent that is not a reply. After uart_txd_in was low for %d clocks uart_rxd_out "
             "changed %d times, and the PC received %s." % (NO_BREAK_CLOCKS, len(pc.edges), hx(pc.rx)))
    await b.in_step()
    got, want = await b.frames([STATUS0], req=8), model_answers(tuple(words + [STATUS0]))[-1]
    if got[0] != want:
        fail(8, "the line low for %d clocks or fewer resets nothing. A program ran in engine 0 before it, and a STATUS "
             "after it should show %s. The PC received %s." % (NO_BREAK_CLOCKS, hx(want), hx(got[0])))


@arty(5)
async def g5_a_break_resets_the_chip_sends_nothing_and_forgets_half_a_command(b):
    """One break of 1.1 ms shows all of it. That 1 ms is enough shows in the time rst_n takes to go low."""
    await b.start()
    pc, txd, words, high = b.pc, b.tb.uart_txd_in, waiting() + [STATUS0], []
    await b.replies(words, 4, "the %d commands that start a program" % len(words))      # the last one shows RUNNING
    half, word = b"\x60\x00", 0x075AC3     # two bytes of a PUSH; a STATUS that has something in the bits it ignores
    await pc.send(half)
    pc.edges.clear()

    def release():
        txd.value = 1
        high.append(now())

    await b.reset_by(lambda: txd.set(0), release, 1_100_000, "a break of 1.1 ms (uart_txd_in low for 55,000 clocks)",
                     req=8, low_within=BREAK_CLOCKS + LOW_WITHIN)
    await Timer(max(1, high[0] + AFTER_BREAK * CHIP_PS - now()), "ps")
    late = b.watch.before[len(words):]
    if pc.edges or late:
        fail(8, "a break sends nothing, and a command that was half received is forgotten. The PC sent %s, held the "
             "line low for 1.1 ms and sent nothing more. The chip's host port saw %s after the %s, and the PC received "
             "%s (uart_rxd_out changed %d times)." % (hx(half), "the frame " + bits_hex(late[0][0]) if late else
                                                      "no frame", hx(half), hx(pc.rx), len(pc.edges)))
    await pc.send(word.to_bytes(3, "big"))
    got = await pc.recv(3)
    if tuple(got) != IDLE:
        fail(8, "%d clocks after a break a command gets its reply, from a chip that was reset. Sent %s (STATUS, engine "
             "0) at that time: the chip answers %s, and the PC received %s. %s"
             % (AFTER_BREAK, word_hex(word), hx(IDLE), hx(got), b.watch.frame_text(0)))
    b.carried([word], req=8, why="a break makes the bridge forget half a command (%s here), so the next command goes "
              "to the chip as it was sent" % hx(half))


# ---- group 6: the pins, with every switch down. A program walks a 1 through the outputs or the pads; the test follows
#      the chip's own ports (chip.uo_out, chip.uio_out, chip.uio_oe) and says what the board's pins must show.

WALK_OUTPUTS = """
.cfg CLKDIV 8
.pin FIRST 0
    SET X, 1
    MOV ISR, X
next:
    MOV OSR, ISR
    OUT PIN FIRST, 8 [15]       ; one output is 1, the others are 0
    OUT PIN FIRST, 8 [15]       ; the OSR is empty now: all are 0
    IN NULL, 1                  ; the 1 moves on by one
    JMP next
"""

WALK_PADS = """
.cfg CLKDIV 8
.pin FIRST 8
    SET X, 1
    MOV ISR, X
next:
    MOV OSR, ISR
    OUT PIN FIRST, 8
    MOV OSR, ISR
    OUT DIR FIRST, 8 [15]       ; one pad is driven, high
    OUT PIN FIRST, 8 [15]       ; low
    OUT DIR FIRST, 8 [15]       ; let go
    IN NULL, 1
    JMP next
"""


@arty(2)
async def g6_every_output_shows_on_its_jd_pin_and_on_no_other(b):
    await b.start()
    await b.play(WALK_OUTPUTS)
    want, seen = [format(v, "07b") for i in range(7) for v in (1 << i, 0)], []
    while len(seen) < len(want):
        stop = Timer(2000 * CHIP_NS, "ns")
        if await First(b.tb.jd.value_change, stop) is stop:
            break
        await ReadOnly()
        seen.append(lv(b.tb.jd))
    if seen != want:
        n = next((n for n, (s, w) in enumerate(zip(seen, want)) if s != w), len(seen))
        fail(9, "jd[6:0] are the chip's outputs 6 to 0. A program sets and clears outputs 0 to 6 one at a time, so jd "
             "takes %d levels, one after the other. Level %d should be %s and was %s, with %s before it."
             % (len(want), n + 1, want[n], (seen + ["none (no change in 2,000 clocks)"])[n],
                seen[n - 1] if n else "0000000"))
    await b.played()


@arty(2)
async def g6_every_pad_is_driven_high_and_low_on_its_ja_pin_and_let_go(b):
    await b.start()
    tb, chip = b.tb, b.chip
    await b.play(WALK_PADS)

    async def ja(on, level):
        """The ja pins and what the chip reads there, 4 clocks after the test switched its own drivers: on says which
        pads the test drives, level how."""
        tb.ja_en.value, tb.ja_drv.value = on, level
        await Timer(4 * CHIP_NS, "ns")
        return lv(tb.ja), lv(chip.uio_in)

    async def chip_has(oe, out, what):
        want = format(oe, "08b"), format(out, "08b")
        if not await b.until(lambda: (lv(chip.uio_oe), lv(chip.uio_out)) == want, 2000):
            fail(4, "a program was loaded through the bridge that should have %s by now: chip.uio_oe %s and "
                 "chip.uio_out %s. They are %s and %s." % ((what,) + want + (lv(chip.uio_oe), lv(chip.uio_out))))

    for i in range(8):
        one, others = 1 << i, 0xFF ^ (1 << i)
        pin = "pad %d is ja[%d]" % (8 + i, i)
        for name, out, level in (("high", one, 0x00), ("low", 0, others)):
            await chip_has(one, out, "driven pad %d %s" % (8 + i, name))
            want = (format(out | level, "08b"),) * 2            # the test drives every other pad the other way
            got = await ja(others, level)
            if got != want:
                fail("9 and 10", "%s. The chip drives it %s and no other pad, and the board drives the other seven "
                     "ja pins to %d. ja[7:0] should be %s and is %s (x: two drivers), and the chip's uio_in should be "
                     "the same and is %s." % (pin, name, level != 0, want[0], got[0], got[1]))
            if name == "high" and (await ja(one, 0))[0][-1 - i] != "x":
                fail(10, "%s. The chip drives it high, and the wrapper drives the pin with uio_out while uio_oe is 1. "
                     "The bench pulled the pin low against it for a moment and it went to %s: nothing drives it "
                     "high but the pull-up." % (pin, lv(tb.ja, i)))
            tb.ja_en.value = 0
        await chip_has(0, 0, "let pad %d go" % (8 + i))
        for on, level, says_who in ((0xFF, 0x00, "the board drives all of ja to 0"),
                                    (0xFF, 0xFF, "the board drives all of ja to 1"),
                                    (0x00, 0x00, "nothing drives ja, so its pull-ups show")):
            want = (format(level if on else 0xFF, "08b"),) * 2
            got = await ja(on, level)
            if got != want:
                fail(10, "a pad that is let go is not driven by the wrapper. The chip let pad %d (ja[%d]) go, and %s: "
                     "ja[7:0] should be %s and is %s (x: two drivers), and the chip's uio_in should be the same and is "
                     "%s." % (8 + i, i, says_who, want[0], got[0], got[1]))
    await b.played()


@arty(1)
async def g6_every_level_on_ja_and_jc_reaches_its_chip_input_and_no_other(b):
    await b.start()
    tb, chip = b.tb, b.chip
    pins = ["ja[%d]" % i for i in range(8)] + ["jc[%d]" % i for i in range(5)]
    await b.off_edge()
    for rest in (0, 1):
        for i, pin in enumerate(pins):
            word = (0x1FFF if rest else 0) ^ (1 << i)
            tb.ja_en.value, tb.ja_drv.value = 0xFF, word & 0xFF
            tb.jc_en.value, tb.jc_drv.value = 0x1F, word >> 8
            await Timer(4 * CHIP_NS, "ns")
            got = lv(chip.ui_in)[-5:] + lv(chip.uio_in)
            if got != format(word, "013b"):
                fail("9 and 10", "jc[4:0] are the chip's inputs 4 to 0 and ja[7:0] its pads 15 to 8. With %s at %d and "
                     "every other pin of ja and jc at %d, ui_in[4:0] should be %s and is %s, and uio_in[7:0] should "
                     "be %s and is %s." % (pin, 1 - rest, rest, format(word >> 8, "05b"), got[:5],
                                           format(word & 0xFF, "08b"), got[5:]))
    tb.ja_en.value, tb.jc_en.value = 0, 0
    await Timer(4 * CHIP_NS, "ns")
    if lv(chip.ui_in)[-5:] + lv(chip.uio_in) != "1" * 13:
        fail("9 and 10", "with nothing on ja and jc their pull-ups show, and the chip reads 1 everywhere. ui_in[4:0] "
             "is %s and uio_in[7:0] is %s." % (lv(chip.ui_in)[-5:], lv(chip.uio_in)))


@arty(1)
async def g6_host_miso_is_output_7_always(b):
    """Watch compares the two at every change of either. A reply makes output 7 change."""
    await b.start()
    await b.replies([STATUS0], 4, "one command")


# ---- group 7: the four switches. Watch judges in every test where the brief has each pin, for the position its switch
#      is in. These tests move the switches and make something happen on the pins, with the steps that will run on the
#      desk (mockingbird/board.py) and the simulated flash and PHY those were tested with. Where a switch chooses
#      between a part of the board and a Pmod, a second device sits on the Pmod and answers something else: what comes
#      back says which of the two the chip talked to.

WALK_ALL = """
.pin OUTPUTS 0
.pin PADS 8
again:
    SET X, 1
    MOV ISR, X
    SET X, 7
next:
    MOV OSR, ISR
    OUT PIN OUTPUTS, 8          ; one output is 1, the others are 0
    MOV OSR, ISR
    OUT DIR PADS, 8 [7]         ; one pad is driven, low
    MOV OSR, ISR
    OUT PIN PADS, 8 [7]         ; high
    OUT DIR PADS, 8             ; the OSR is empty now: let go
    OUT PIN PADS, 8
    IN NULL, 1                  ; the 1 moves on by one
    JMP X--, next
    JMP again
"""


async def forget_the_line(b):
    """While sw[0] was up uart_rxd_out showed whatever the chip put on output 0. Once the bridge has the line again and
    a byte that had begun is over, what the PC took for bytes is thrown away."""
    await Timer(600 * CHIP_NS, "ns")
    for seen in (b.pc.rx, b.pc.heard, b.pc.edges, b.pc.faults):
        seen.clear()


@arty(3)
async def g7_every_pin_is_where_the_brief_has_it_in_all_16_positions_of_the_switches(b):
    """A program walks a 1 through the outputs and the pads, and every 12 clocks the board puts new random levels on
    every input that may move. Watch judges each pin (requirements 9, 10 and 11)."""
    await b.start()
    tb, rng, ref = b.tb, random.Random(16), []
    await b.play(WALK_ALL)
    await b.played()
    frames, since = b.watch.count, now()
    cocotb.start_soon(b.each_clock(lambda: ref.append(lv(tb.eth_ref_clk))))
    tb.host_cs_n_en.value, tb.host_rst_n_drv.value = 1, 0
    for position in range(16):
        up = [i for i in range(4) if position >> i & 1]
        await b.switch(*up)
        for _ in range(40):
            tb.jc_en.value, tb.jc_drv.value = 0x1F, rng.getrandbits(5)
            tb.ja_en.value, tb.ja_drv.value = rng.getrandbits(8), rng.getrandbits(8)
            tb.eth_mdio_en.value, tb.eth_mdio_drv.value = rng.getrandbits(1), rng.getrandbits(1)
            tb.qspi_miso.value, tb.host_mosi.value = rng.getrandbits(1), rng.getrandbits(1)
            if 0 in up:                     # the bridge hears nothing of it
                tb.uart_txd_in.value = rng.getrandbits(1)
            if 3 not in up:                 # nobody listens to Pmod JB
                tb.host_cs_n_drv.value, tb.host_sck.value = rng.getrandbits(1), rng.getrandbits(1)
                tb.host_rst_n_en.value = rng.getrandbits(1)
            await Timer(12 * CHIP_NS, "ns")
        tb.uart_txd_in.value, tb.host_rst_n_en.value, tb.host_cs_n_drv.value, tb.host_sck.value = 1, 0, 1, 0
    await b.switch()
    await forget_the_line(b)
    b.no_reset(since, "16 positions of the switches with random levels on the inputs of the board", 12,
               "while sw[0] is up the bridge hears an idle line, and while sw[3] is down host_rst_n is ignored")
    b.no_frame(frames, 12, "while sw[0] is up the bridge hears an idle line, and while sw[3] is down the pins of Pmod "
               "JB do nothing. The PC sent no command")
    still = next((i for i, two in enumerate(zip(ref, ref[1:])) if set(two) != {"0", "1"}), None)
    if still is not None:
        fail(11, "eth_ref_clk toggles on every rising edge of the chip's clock and does not depend on the switches. "
             "With the switches moving through all positions its levels around clock %d were %s, one per clock."
             % (still, " ".join(ref[max(0, still - 6):still + 8])))


@arty(1)
async def g7_the_button_resets_with_each_switch_up_and_with_all_four(b):
    await b.start()
    for up in (0,), (1,), (2,), (3,), (0, 1, 2, 3):
        await b.switch(*up)
        await b.button()
    await b.switch()
    await forget_the_line(b)


TERMINAL = b"\x55\x0F\xA3"     # what the terminal sends: to a bridge that listened these would be bytes and commands


@arty(10)
async def g7_sw0_up_a_terminal_gets_its_bytes_back_and_the_bridge_hears_nothing(b):
    """The step echo: uart_rx.s and uart_tx.s linked, no host in the loop. The break comes before the echo, so the
    echo shows as well that the chip still runs."""
    await b.start()
    pc, up = b.pc, "while sw[0] is up the bridge hears an idle line"
    await b.board_step(board.uart_echo_setup, Host(b.button_link), req=4, where="All switches are down")
    await b.switch(0)
    frames, since, at_1_mbaud = b.watch.count, now(), pc.bit_ps
    await pc.brk(LONG_BREAK_S)
    b.no_reset(since, "a break of 1.05 ms", 12, up + ", so a break resets nothing")
    pc.bit_ps = round(1e12 / board.BAUD)
    pc.timeout_ns = 30 * pc.bit_ps // 1000
    await Timer(pc.bit_ps, "ps")
    await b.board_step(board.uart_echo, pc, TERMINAL, req="9 and 12",
                       where="sw[0] is up, the UART programs run, and a terminal at 115200 baud is on the serial line")
    pc.bit_ps = at_1_mbaud
    b.no_reset(since, "three bytes at 115200 baud", 12, up)
    b.no_frame(frames, 12, "%s. A PC sent a break and then %s at 115200 baud, no command" % (up, hx(TERMINAL)))
    await b.switch()
    got = await b.frames([STATUS0, STATUS1], req=12)
    if not all(st & isa.ST_RUNNING for _, st, _ in got):
        fail(12, "%s, so afterwards it is still in step and the chip still runs. With sw[0] down again the PC asked "
             "engines 0 and 1 for their status, and both should show RUNNING, bit 2 of the second byte. It received "
             "%s." % (up, " and ".join(hx(r) for r in got)))


@arty(6)
async def g7_sw1_up_the_flash_gives_its_id_and_down_it_is_not_selected(b):
    await b.start()
    host = Host(b.button_link)
    pmod, onboard = (Flash(ident) for ident, _ in board.FLASH_IDS)      # 20 BA 18 on Pmods JD and JC, 01 20 18

    def clock():
        b.put(qspi_miso=onboard.step(*b.pins("qspi_cs", "qspi_sck", "qspi_mosi")) or 0)
        level = pmod.step(*b.pins("jd[2]", "jd[3]", "jd[4]"))
        b.put(jc_en=int(level is not None), jc_drv=level or 0)

    def once_more():                        # spi_master.s still runs: the same bytes, with no reset and no load
        host.send([3, READ_ID, 0, 0, 0], 0)
        return host.receive(4, 0)[1:]

    cocotb.start_soon(b.each_clock(clock))
    said = "The board's flash answers %s, a second flash on jd[4:2] and jc[0] answers %s" % (
        hx(onboard.ident), hx(pmod.ident))
    await b.switch(1)
    got = await b.board_step(board.flash_id, host, req=9, where="sw[1] is up. " + said)
    if got != onboard.ident:
        fail(9, "with sw[1] up the board's flash is on the SPI master's pins. %s, and the ID read was %s."
             % (said, hx(got)))
    await b.switch()
    got = await b.run(once_more, req=9)
    if got != pmod.ident:
        fail(9, "with sw[1] down the SPI master's pins are jd[4:2] and jc[0] alone. %s, and the ID read was %s."
             % (said, hx(got)))
    if onboard.commands != [READ_ID] or pmod.commands != [READ_ID] * 2:
        fail("9 and 11", "command 9F went out once with sw[1] up and once with it down. The board's flash should have "
             "seen the first, the flash on the Pmods both, and nothing else came to either. They saw %s and %s."
             % (hx(onboard.commands), hx(pmod.commands)))


@arty(9)
async def g7_sw2_up_the_phy_gives_its_id_and_down_its_pins_are_parked(b):
    """The data line that is not in use is pulled low by the bench all the time: a wrapper that drives it shows."""
    await b.start()
    host = Host(b.button_link)
    late = 10                               # clocks: a PHY's MDIO comes 200 ns after MDC rises, as in test_mdio_chip.py
    onboard = mdio.Phy(1, dict(zip((2, 3), board.PHY_ID)), late)
    pmod = mdio.Phy(1, {2: 0xA55A}, late)

    def clock():
        onboard.step(*b.pins("eth_mdc", "eth_mdio"))
        pmod.step(*b.pins("jd[2]", "ja[0]"))
        eth, ja = (onboard.drive, 0) if b.pins("sw[2]") == [1] else (0, pmod.drive)
        b.put(eth_mdio_en=int(eth is not None), eth_mdio_drv=eth or 0, ja_en=int(ja is not None), ja_drv=ja or 0)

    def once_more():                        # mdio_controller.s still runs: one read, with no reset and no load
        host.send(mdio.read_frame(1, 2), 0)
        host.link.wait(board.MDIO_FRAME)
        return host.receive(2, 0)

    cocotb.start_soon(b.each_clock(clock))
    await b.switch(2)
    await b.board_step(board.phy_id, host, req="9 and 10", where="sw[2] is up, the board's PHY at address 1 answers "
                       "2000 5C90, and ja[0] is pulled low")
    await b.switch()
    got = await b.run(once_more, req="9 and 10")
    if got != b"\xA5\x5A":
        fail("9 and 10", "with sw[2] down the MDIO program's pins are jd[2] and ja[0] alone. A PHY there answers A5 5A "
             "in register 2, eth_mdio is pulled low, and the value read was %s." % hx(got))


HELLO = b"Hello"


async def hello(b, host, req, where):
    """uart_tx.s on engine 0, with 32 clocks a bit: the bytes of HELLO on jd[0], read by mockingbird/uart.py. Gives the
    status byte of engine 0 afterwards."""
    def session():
        host.load(board.program("uart_tx"), 0, CLKDIV=4)
        host.start(0)
        host.send(HELLO, 0)
        host.link.wait((len(HELLO) + 1) * 320 * CHIP_NS * 1e-9)
        return host.status(0)

    line = []
    recorder = cocotb.start_soon(b.each_clock(lambda: line.extend(b.pins("jd[0]"))))
    status = await b.run(session, req=req)
    recorder.cancel()
    try:
        got = bytes(uart.decode(line, 32))
    except ValueError as e:
        fail(req, "%s sent %s with uart_tx.s at 32 clocks a bit, and jd[0] did not carry them: %s." % (where, HELLO, e))
    if got != HELLO:
        fail(req, "%s sent %s with uart_tx.s at 32 clocks a bit, and jd[0] carried %s." % (where, HELLO, got))
    return status


@arty(5)
async def g7_sw3_up_the_host_is_on_pmod_jb_and_the_serial_line_changes_nothing(b):
    await b.start()
    tb, pc, jb = b.tb, b.pc, PmodHost(b)
    host, up = Host(jb), "while sw[3] is up the host is on Pmod JB, and "
    since = now()
    tb.host_rst_n_en.value = 1
    await jb.frame(RUN0)
    tb.host_rst_n_en.value = 0
    b.no_reset(since, "408 clocks with host_rst_n low", 3, "while sw[3] is down host_rst_n is ignored")
    b.no_frame(0, 9, "while sw[3] is down nothing on Pmod JB reaches the chip. A host there sent a command, the PC "
               "sent none")

    await b.switch(3)
    await b.run(host.reset, req="3 and 9")              # host_rst_n, and all four engines answer ID 10 00
    since = now()
    line_low = cocotb.start_soon(pc.brk(LONG_BREAK_S))
    try:
        await hello(b, host, "9 and 12", "With sw[3] up and the serial line held low, a host on Pmod JB")
        await line_low
    finally:                                            # a reset comes before what it did to the session
        b.no_reset(since, "a break of 1.05 ms", 12, up + "a break on the serial line resets nothing")
    await Timer(AFTER_BREAK * CHIP_NS, "ns")            # sooner a bridge need not hear it, wherever its frames go
    stop = isa.host_frame(isa.CMD_CFG, 0, isa.CFG["CTRL"], 0)
    await pc.send(stop.to_bytes(3, "big"))
    await Timer(3000 * CHIP_NS, "ns")                   # the brief does not say what the bridge answers now
    status = await b.run(host.status, 0, req=12)
    b.carried(jb.words, req=12, why=up + "the bridge's frames go nowhere")
    if not status & isa.ST_RUNNING:
        fail(12, "%sthe bridge's frames go nowhere. The PC sent %s, which stops engine 0, and the status that the host "
             "on JB read afterwards is %02X, without RUNNING." % (up, word_hex(stop), status))
    await b.run(host.reset, req="3 and 9")              # and engine 0 does not run any more

    await b.switch()
    pc.rx.clear()
    await b.in_step()
    got = await b.frames([STATUS0], req=9)
    if got != [IDLE]:
        fail(9, "with sw[3] down again the bridge is the host. Sent 00 00 00 (STATUS, engine 0): the chip answers "
             "%s, and the PC received %s." % (hx(IDLE), hx(got[0])))


# ---- group 8: one session as a user will run it

@arty(16)
async def g8_a_whole_session_break_identify_uart_tx_and_a_wire(b):
    """The driver's own reset is the break. The wire step resets with the button, to save a second break."""
    await b.start()
    tb, host = b.tb, Host(b.link)
    await b.board_step(board.identify, host, req="4 and 8", where="The PC sent a break of 2 ms")
    await hello(b, host, "4 and 9", "The PC")

    async def wire():                                   # from jd[0] to jc[1]
        tb.jc_en.value = 1 << 1
        while True:
            tb.jc_drv.value = int(lv(tb.jd, 0) == "1") << 1
            await tb.jd.value_change

    cocotb.start_soon(wire())
    await b.board_step(board.uart_wire, Host(b.button_link), b"OK", req=9,
                       where="All switches are down, and a wire goes from jd[0] to jc[1]")
