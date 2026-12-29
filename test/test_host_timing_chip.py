"""The host port's numbers in core clocks, and a reset of one clock, on the chip.

docs/isa-v1.md gives the port's timing in clocks (lines 107 to 142) and says
what one clock of reset does (lines 144 to 168). Until 2026-12-23 no test moved
a host pin anywhere but at the SCK fall, read MISO anywhere but at the next
rise, clocked a frame with CS high or put a reset on the clock of a command.
The ids in the docstrings (V1-085 and so on) are those of the tables of the
night of 2026-12-22, v0-promises.md and v1-promises.md: after "Holds" the
promises a test is there for, after "Also" others it holds on the way.
Written by Claude; see docs/ai-use.md.

The driver here is test.py's SpiHost with one method replaced: a frame is a
list of ui_in values, one for every core clock, put on the pins at the falling
clock edge, half a clock before the edge that samples them (test_random.py
moves the pins there too). SCK is 4 clocks high and 4 low, the least the spec
allows, unless a test says otherwise. Every test reads pins and host replies
only, so the gate-level job runs it too, except the one test that moves the
pins at other moments of the clock. The expected values are worked out from
the spec text in the comments beside them: nothing is taken from a run, and
the model is not used. Each timeout is 1 ms, the smallest whole number: the
tests take 0.05 to 0.15 ms.

Run from test/:   make COCOTB_TEST_MODULES=test_host_timing_chip
"""
import os

import cocotb
from cocotb.triggers import RisingEdge, Timer, ValueChange
from cocotb.utils import get_sim_time

from test import ECHO, SpiHost, reset       # test.py also puts the repo root on sys.path
from test_reach_chip import RUN_CLR, Pins, fail
from test_promises_chip import IDLE, RUNNING, RX_VALID, STALLED, TX_EMPTY, flags, reply
from mockingbird import asm, isa

GATES = os.environ.get("GATES") == "yes"
CS, SCK, MOSI = (1 << getattr(isa, "HOST_" + name) for name in ("CS", "SCK", "MOSI"))
CLOCK = 20          # ns, the core clock that test.reset() starts
AFTER_RESET = 8     # clocks the host keeps CS high and SCK low after rst_n rises, docs/isa-v1.md line 163


def wave(word, high=4, low=4, lead=4, gap=4, valid=None, cs=0):
    """ui_in for every clock of one 24-bit frame. CS falls, `lead` clocks later
    SCK rises for the first time, then it is `high` clocks high and `low` low.
    CS rises 4 clocks after the 24th SCK rise, or with the last SCK fall if
    that is later, and stays high for `gap` clocks (docs/isa-v0.md lines 175
    to 179: 4, 4 and 4 are the least). MOSI changes at the SCK fall, or with
    valid = (b, a) holds its bit only from b clocks before each SCK rise to a
    clocks after it and the opposite level at every other time. cs = CS
    clocks the same frame with CS high."""
    w = []
    for i in range(23, -1, -1):
        bit, n = word >> i & 1, lead if i == 23 else low
        before, after = (n, high) if valid is None else valid
        w += [cs | MOSI * (bit if k >= n - before else 1 - bit) for k in range(n)]
        w += [cs | SCK | MOSI * (bit if k < after else 1 - bit) for k in range(high)]
    return w + [cs] * (4 - high) + [CS] * gap


def rises(w):
    """The entries of a wave that raise SCK."""
    return [i for i in range(1, len(w)) if w[i] & SCK and not w[i - 1] & SCK]


LEN = len(wave(0))              # 196 clocks: 4 + 23 * 8 + 4 with CS low, 4 with CS high
R24 = rises(wave(0))[23]        # 188: the entry that raises SCK for the 24th time
# docs/isa-v1.md lines 110 and 111: edge 0 of an SCK rise is the first rising
# clock edge that samples SCK high. An entry reaches the pins half a clock
# before a rising edge, so the edge after entry R24 is edge 0 of the 24th rise
# and the edge after entry R24 + e is its edge e. The command takes effect at
# edge 3 (line 127): a reset in entry R24 + 3 is a reset on the command's clock.


def miso(dut):
    try:
        return int(dut.uo_out.value) >> isa.HOST_MISO & 1
    except ValueError:
        fail(f"MISO is not 0 or 1: uo_out reads {dut.uo_out.value}")


class Host(SpiHost):
    """SpiHost, with a frame played from a wave. `t` holds wave()'s timing for
    the frames that follow, `phase` the ns after a rising clock edge at which
    the pins move, and `rst` the entry of the next frame in which rst_n is low
    for exactly one clock. That frame ends there: by docs/isa-v1.md lines 162
    to 168 it is lost, and what a host gets that keeps clocking is not
    defined, so CS goes high and SCK low on the next clock and stay so for
    AFTER_RESET clocks. cfg, push and the rest of SpiHost go through xfer()."""

    def __init__(self, dut):
        super().__init__(dut)
        self.t, self.phase, self.rst, self.edges = {}, CLOCK // 2, None, []

    async def play(self, w, rst=None):
        """Put a wave on the pins. -> the levels MISO had just before each SCK rise.
        `edges` gets the time in ps of the rising clock edge before each entry."""
        dut, bits, prev, self.edges = self.dut, [], CS, []
        if rst is not None:
            w = w[:rst + 1] + [CS] * AFTER_RESET
        for i, v in enumerate(w):
            await RisingEdge(dut.clk)
            self.edges.append(round(get_sim_time("ps")))
            await Timer(self.phase, "ns")
            if v & SCK and not prev & SCK:
                bits.append(miso(dut))
            dut.ui_in.value = prev = v
            if rst is not None:
                dut.rst_n.value = int(i != rst)
        return bits

    async def xfer(self, cmd, eng=0, reg=0, data=0):
        rst, self.rst = self.rst, None
        resp = 0
        for b in await self.play(wave(isa.host_frame(cmd, eng, reg, data), **self.t), rst):
            resp = resp << 1 | b
        return resp >> 16, resp >> 8 & 0xFF, resp & 0xFF

    async def idle(self, n):
        await self.play([CS] * n)


async def up(dut):
    """Reset. -> (the host, the pad recorder)"""
    await reset(dut)
    return Host(dut), Pins(dut)


async def prog(host, eng, src):
    """PROG frames and nothing else: after a reset PTR is 0 and the engine is stopped."""
    for w in asm.assemble(src).words:
        await host.xfer(isa.CMD_PROG, eng, 0, w)


def setp(pin):
    """The word of SETP PIN pin, 1: run, it raises that pin and bit `pin` of the recorder's word (outputs 0 to 6)."""
    return asm.assemble(f"SETP PIN {pin}, 1").words[0]


def moved(pins, k, want, what, spec):
    """Fail unless the pads changed exactly to the words of `want`, in that order, since the recorder had k changes."""
    got = [w for _, w in pins.changes[k:]]
    if got != want:
        def words(ws):
            return ", ".join(f"{w >> 16:02x}/{w >> 8 & 0xFF:02x}/{w & 0x7F:02x}" for w in ws[:6]) + (" ..." if len(ws) > 6 else "") or "nothing"
        fail(f"{what}: the pads went to {words(got)} ({len(got)} changes; directions/uio/outputs 6..0 in hex). "
             f"Expected {words(want)} ({len(want)} changes). {spec}")


async def at_reset(host, pins, k, what, spec):
    """After a reset: all four engines answer with TX_EMPTY alone and an rx_head of 0, and no pad has moved since snapshot k."""
    for eng in range(4):
        await reply(host, f"{what}: engine {eng} after the reset", eng, TX_EMPTY, spec=spec)
    moved(pins, k, [], what, spec)


# ---- 1. the reply path

RX55 = """
      SET  X, 0x55
      MOV  ISR, X
      PUSH                ; the RX FIFO holds 0x55 from here on
hang: JMP  hang
"""
# A STATUS frame to that engine then returns the ID 0x6D (docs/isa-v1.md, "The
# ID byte"), the status RX_VALID | RUNNING | TX_EMPTY = 0x15 (docs/isa-v0.md line 161: a JMP does
# not stall) and the rx_head 0x55: 0110 1101 0001 0101 0101 0101. 19 of its 23
# bit boundaries are a change of level.
RX55_STATUS = RX_VALID | RUNNING | TX_EMPTY
RX55_REPLY = isa.HOST_ID << 16 | RX55_STATUS << 8 | 0x55
PHASES = (1, 4, 7, 10, 13, 16, 19)      # ns after the rising clock edge at which the host's pins move


async def watch(dut, seen):
    """Every change of MISO, as (time in ps, level)."""
    last = miso(dut)
    while True:
        await ValueChange(dut.uo_out)
        if miso(dut) != last:
            last = miso(dut)
            seen.append((round(get_sim_time("ps")), last))


@cocotb.test(timeout_time=1, timeout_unit="ms", skip=GATES)
async def a_reply_bit_follows_the_sck_fall_by_two_to_three_clocks(dut):
    """docs/isa-v1.md lines 119 to 121: MISO changes two clocks after the edge
    that samples SCK low. docs/isa-v0.md lines 132 and 133: MISO changes on
    the SCK falling edge. The host's pins move 1, 4 ... 19 ns after a rising
    clock edge, with SCK 4 clocks high and 4 low. A fall that comes p ns
    after a clock edge is sampled low by the next edge, 20 - p ns later, and
    MISO moves two clocks after that: 60 - p ns after the fall at the pin,
    never before 40 and never after 60. Between the first and the 24th SCK
    rise MISO changes at exactly those moments, once for every fall that
    brings a different bit, and at no other: not after a rise, and not a
    clock early or late. The reply read at the rises is right at every
    phase. Skipped when GATES=yes: the pins move as close as 1 ns to the
    clock edge, where the cell models may flag set-up and hold times.
    Holds V1-085, V0-177."""
    host, _ = await up(dut)
    await prog(host, 0, RX55)
    await host.cfg("CTRL", RUN_CLR)
    seen = []
    cocotb.start_soon(watch(dut, seen))
    want_bits = [RX55_REPLY >> i & 1 for i in range(23, -1, -1)]
    w = wave(isa.host_frame(isa.CMD_STATUS, 0, 0, 0))
    up_at = rises(w)
    down_at = [i + 4 for i in up_at]            # SCK is 4 clocks high
    delays = []
    for phase in PHASES:
        host.phase = phase
        await host.idle(2)                      # the change of phase cuts one clock short: CS stays high for 4 whole ones
        bits = await host.play(w)
        if bits != want_bits:
            fail(f"host pins {phase} ns after the clock edge, SCK 4 clocks high and 4 low: the reply read at the SCK rises is "
                 f"{''.join(map(str, bits))} and {RX55_REPLY:024b} was expected (ID 0x6D, status {flags(RX55_STATUS)}, rx_head 0x55)")

        def pin_time(i):                        # when entry i reached the pins, in ps
            return host.edges[i] + phase * 1000
        falls = [pin_time(i) for i in down_at]
        first, last = pin_time(up_at[0]), pin_time(up_at[23])
        # edge 0 of a fall is the clock edge after it, CLOCK after the edge before it; MISO moves at edge 2
        want = [(host.edges[down_at[k]] + 3 * CLOCK * 1000, want_bits[k + 1]) for k in range(23) if want_bits[k + 1] != want_bits[k]]
        got = [(at, level) for at, level in seen if first <= at <= last]
        if got != want:
            i = next((i for i, (g, d) in enumerate(zip(got, want)) if g != d), min(len(got), len(want)))

            def say(at, level):
                k = max((k for k in range(24) if falls[k] <= at), default=None)
                return f"to {level}, " + ("before the first SCK fall" if k is None else f"{(at - falls[k]) / 1000:g} ns after SCK fall {k + 1}")
            fail(f"host pins {phase} ns after the clock edge: change {i + 1} of MISO between the first and the 24th SCK rise is wrong. "
                 f"Expected {say(*want[i]) if i < len(want) else 'no further change'}. Got {say(*got[i]) if i < len(got) else 'no further change'}. "
                 f"{len(got)} changes came and {len(want)} were expected. docs/isa-v1.md lines 119 to 120: MISO changes two clocks after "
                 f"the edge that samples SCK low, which is {60 - phase} ns after a fall at this phase")
        delays += [at - max(f for f in falls if f <= at) for at, _ in got]
    dut._log.info(f"MISO followed {len(delays)} SCK falls by {min(delays) / 1000:g} to {max(delays) / 1000:g} ns, host pins "
                  f"{', '.join(map(str, PHASES))} ns after the clock edge")


# ---- 2. SCK shorter than the spec allows

WAITING = RUNNING | STALLED | TX_EMPTY      # 0x1C: an ECHO engine in its PULL, with nothing to take (docs/isa-v0.md lines 46 to 48)
HOLDING = WAITING | RX_VALID                # 0x1D: the same with the echoed byte in its RX FIFO
SHORT = (
    # SCK high, low, how the reply comes by docs/isa-v1.md lines 115 to 121, the byte sent through the echo
    (1, 4, "status late", 0xA5),    # the 8th fall is counted in the clock that loads the status and loses its shift
    (4, 2, "all late", 0x5A),       # MISO moves 2 clocks after the edge that samples the fall: after the next rise
    (2, 3, "right", 0xC3),
)


def came(host, what, got, true, how):
    """Fail unless a reply came the way `how` says. `true` is (id, status, rx_head) as a frame at 4 and 4 returns it."""
    got, true = (r[0] << 16 | r[1] << 8 | r[2] for r in (got, true))
    if how == "right":
        ok, want = got == true, f"{true:#08x}"
    elif how == "all late":         # each rise reads the bit of the rise before; the first reads the ID's top bit, a 0, twice
        ok, want = got == true >> 1, f"{true >> 1:#08x}, the reply one bit late"
    else:                           # the ID is out before the status is loaded; the 9th bit is whatever MISO held and is left open
        ok = got >> 16 == isa.HOST_ID and got & 0x7FFF == (true & 0xFFFF) >> 1
        want = f"the ID 0x6d, one bit left open, then the 15 bits {(true & 0xFFFF) >> 1:015b}: status and rx_head one bit late"
    if not ok:
        fail(f"SCK {host.t['high']} high and {host.t['low']} low, {what}: the reply is {got:#08x} ({got:024b}). Expected {want}. "
             f"At 4 and 4 this frame returns {true:#08x}. docs/isa-v1.md lines 115 to 117: one bit late when SCK is high for 1 "
             "clock or low for 2, right from 2 high and 3 low")


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def short_sck_delays_the_reply_and_not_the_command(dut):
    """docs/isa-v1.md lines 115 to 121. With SCK high for 1 clock the 16 bits
    after the ID come one bit late: the 8th fall is counted in the clock
    that loads the status and loses its shift. With SCK low for 2 clocks
    every bit comes one bit late: MISO moves two clocks after the edge that
    samples the fall, which is after the next rise. With 2 high and 3 low
    the reply is right. An echo program runs on engine 1; at each timing a
    STATUS, a PUSH and a POP frame reply in that way, and frames at 4 and 4
    in between show that the PUSH put its byte in and the POP took the
    echoed byte out: commands are carried out whatever the reply does.
    Holds V1-080, V1-081, V1-082, V1-083."""
    host, _ = await up(dut)
    await prog(host, 1, ECHO)
    await host.cfg("CTRL", RUN_CLR, 1)
    waiting, spec = (isa.HOST_ID, WAITING, 0), "docs/isa-v1.md lines 115 to 121: the reply is late, the command is not"
    for high, low, how, byte in SHORT:
        short, holding = dict(high=high, low=low), (isa.HOST_ID, HOLDING, byte)
        at = f"SCK {high} high and {low} low"
        host.t = short
        came(host, "STATUS", await host.xfer(isa.CMD_STATUS, 1), waiting, how)
        came(host, f"PUSH {byte:#04x}", await host.xfer(isa.CMD_PUSH, 1, 0, byte), waiting, how)
        host.t = {}
        await reply(host, f"STATUS at 4 and 4 after a PUSH of {byte:#04x} at {at}: the echo has the byte", 1, HOLDING, byte, spec=spec)
        host.t = short
        came(host, "POP", await host.xfer(isa.CMD_POP, 1), holding, how)
        host.t = {}
        await reply(host, f"STATUS at 4 and 4 after a POP at {at}: the byte is gone", 1, WAITING, spec=spec)
    dut._log.info("SCK 1 high: status one bit late; 2 low: reply one bit late; 2 high and 3 low: right; PUSH and POP carried out at all three")


# ---- 3. MOSI

@cocotb.test(timeout_time=1, timeout_unit="ms")
async def mosi_counts_at_edge_0_of_the_sck_rise_and_nowhere_else(dut):
    """docs/isa-v0.md lines 179 to 181: MOSI stable from 1 clock before to 1
    clock after each SCK rising edge is enough. docs/isa-v1.md line 122: the
    MOSI level that counts is the one sampled at edge 0. First every frame
    holds its bit on MOSI only from 1 clock before each SCK rise to 1 clock
    after it, and the opposite level at every other time. Then every frame
    holds it only in the one clock whose edge is edge 0, which a port that
    took MOSI one clock earlier or later would read wrong in every bit. Both
    ways an echo program is loaded and started and returns two bytes, on
    engine 2 and then on engine 1.
    Holds V0-232, V1-087."""
    host, _ = await up(dut)
    for eng, valid, what, spec in (
            (2, (1, 1), "MOSI right only from 1 clock before each SCK rise to 1 clock after", "docs/isa-v0.md lines 179 to 181: that is enough"),
            (1, (0, 1), "MOSI right only in the clock that ends at edge 0 of each SCK rise", "docs/isa-v1.md line 122: the level sampled at edge 0 counts")):
        host.t = dict(valid=valid)
        await prog(host, eng, ECHO)
        await host.cfg("CTRL", RUN_CLR, eng)
        for byte in (0xA5, 0x5A):
            await reply(host, f"{what}: PUSH {byte:#04x} to the echo on engine {eng}", eng, WAITING, cmd=isa.CMD_PUSH, data=byte, spec=spec)
            await reply(host, f"{what}: POP of the echoed {byte:#04x} on engine {eng}", eng, HOLDING, byte, cmd=isa.CMD_POP, spec=spec)
        await reply(host, f"{what}: STATUS after the last POP on engine {eng}", eng, WAITING, spec=spec)


# ---- 4. CS high

@cocotb.test(timeout_time=1, timeout_unit="ms")
async def frames_clocked_with_cs_high_change_nothing(dut):
    """docs/isa-v0.md line 132: CS is active low, so SCK and MOSI may belong
    to another device on the bus while CS is high. Six whole frames are
    clocked with CS high: a POP and a stop for engine 0, which runs and
    holds a byte in its RX FIFO; a PUSH for engine 1; a PROG word, START = 1
    and RUN for engine 2. Afterwards engine 0 still runs and still has its
    byte, engine 1's TX FIFO is still empty, and two PROG frames and a start
    for engine 2 run exactly the two words they wrote, from word 0: the
    word and the registers sent with CS high are not there. No pad moves
    while CS is high.
    Holds V0-175."""
    host, pins = await up(dut)
    await prog(host, 0, RX55)
    await host.cfg("CTRL", RUN_CLR)
    spec = "docs/isa-v0.md line 132: CS is active low, a frame clocked while CS is high is not for this chip"
    await reply(host, "before the frames with CS high", 0, RX55_STATUS, 0x55, spec=spec)
    k = len(pins.changes)
    host.t = dict(cs=CS)
    await host.xfer(isa.CMD_POP, 0)
    await host.cfg("CTRL", 0, 0)
    await host.xfer(isa.CMD_PUSH, 1, 0, 0xEE)
    await host.xfer(isa.CMD_PROG, 2, 0, setp(3))
    await host.cfg("START", 1, 2)
    await host.cfg("CTRL", isa.CTRL_RUN, 2)
    host.t = {}
    moved(pins, k, [], "six frames clocked with CS high, the last a RUN for engine 2", spec)
    await reply(host, "engine 0 after a POP and a stop clocked with CS high", 0, RX55_STATUS, 0x55, spec=spec)
    await reply(host, "engine 1 after a PUSH clocked with CS high", 1, TX_EMPTY, spec=spec)
    await reply(host, "engine 2 after a PROG, START = 1 and RUN clocked with CS high", 2, TX_EMPTY, spec=spec)
    await host.xfer(isa.CMD_PROG, 2, 0, setp(0))                           # word 0, if PTR is still 0
    await host.xfer(isa.CMD_PROG, 2, 0, asm.assemble("hang: JMP hang").words[0])   # word 1
    await host.cfg("CTRL", RUN_CLR, 2)                                      # from word 0, if START is still 0
    await host.idle(IDLE)
    moved(pins, k, [1 << 0], "engine 2 run after a PROG (SETP PIN 3, 1) and START = 1 clocked with CS high, then two real PROG frames "
          "(SETP PIN 0, 1 and a halt)", spec)


# ---- 5. a reset of one clock

DROP = """
loop: PUSH NOBLOCK      ; instruction 0, 2, 4 ...: sixteen fill the RX FIFO, every later one is dropped and sets RX_OVF
      JMP  loop         ; instruction 1, 3, 5 ...
"""
RAISE = """
      SETP PIN 9, 1     ; the first tick after RUN would leave pin 9 high
hang: JMP  hang
"""
POPS = """
      OUT  PIN 8, 8     ; tick 1 of a run from word 0: shows OSR on pins 8 to 15. OSR is 0 after a reset: no pad moves
      NOP               ; tick 2
      NOP               ; tick 3
      PULL              ; tick 4: takes the byte that waits in the TX FIFO, or waits for one
hang: JMP  hang
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_reset_of_one_clock_wins_over_a_command_and_an_instruction(dut):
    """docs/isa-v1.md lines 146 to 152: one clock edge with rst_n low puts
    everything but program memory into its reset state, and reset wins over
    everything else at that edge: no instruction completes and no host
    command changes a register. Three resets of exactly one clock, each in a
    CTRL = RUN frame. CLKDIV is 0, so a running engine completes an
    instruction on every clock.
    1. On the command's clock (edge 3), for engine 1, while engine 0 is at a
       PUSH NOBLOCK into its full RX FIFO, which would be dropped and set
       RX_OVF. RUN is not set and RX_OVF is 0.
    2. On the clock after (edge 4), which is the first tick of engine 1
       (line 142): a SETP that would leave pin 9 high. The pin stays low
       and RUN is 0 again.
    3. Four clocks after the command's clock (edge 7), which is the fourth
       tick of engine 2: a PULL with a byte waiting. Started again, the
       engine shows an OSR of 0, runs from word 0 and waits in that PULL:
       the byte is gone and was not taken.
    After each reset all four engines answer with TX_EMPTY alone and no pad
    has moved.
    Holds V1-133, V1-151, V1-149, V1-132. Also V1-111, V1-134."""
    host, pins = await up(dut)
    await prog(host, 0, DROP)
    await prog(host, 1, RAISE)
    await prog(host, 2, POPS)
    k = len(pins.changes)
    spec = "docs/isa-v1.md lines 146 to 152: reset wins over everything else at that edge"

    # 1. Engine 0 completes instruction n at edge 5 + n of its RUN | CLR frame (lines 140 and 141, CLKDIV 0). The next
    # frame follows at once, so its edge 3 is edge LEN + 3 of that one: instruction LEN - 2 = 194, an even one and so a
    # PUSH NOBLOCK, and far past the sixteen that fill the FIFO (instructions 0 to 30).
    n = LEN + 3 - 5
    if n % 2 or n < 32:
        fail(f"the timetable of this test is off: the reset would meet instruction {n} of engine 0, and it is written for an even one from 32 on")
    await host.cfg("CTRL", RUN_CLR, 0)
    host.rst = R24 + 3
    await host.cfg("CTRL", isa.CTRL_RUN, 1)
    await at_reset(host, pins, k, "reset on the command clock of CTRL = RUN for engine 1, with engine 0 at a PUSH NOBLOCK into a full RX FIFO", spec)

    # 2. After RUN alone the first tick ends at edge 3 + CLKDIV, which is edge 4 for CLKDIV 0 (line 142).
    host.rst = R24 + 4
    await host.cfg("CTRL", isa.CTRL_RUN, 1)
    await at_reset(host, pins, k, "reset on the clock after the command clock of CTRL = RUN for engine 1, its first tick: SETP PIN 9, 1", spec)

    # 3. Ticks 1 to 4 of engine 2 end at edges 4 to 7.
    await reply(host, "PUSH 0xb4 to engine 2, stopped", 2, TX_EMPTY, cmd=isa.CMD_PUSH, data=0xB4, spec=spec)
    host.rst = R24 + 7
    await host.cfg("CTRL", isa.CTRL_RUN, 2)
    what = "reset 4 clocks after the command clock of CTRL = RUN for engine 2, its fourth tick: a PULL with 0xb4 waiting"
    await at_reset(host, pins, k, what, spec)
    await host.cfg("CTRL", isa.CTRL_RUN, 2)
    await reply(host, f"{what}. Engine 2 started again with RUN alone", 2, WAITING,
                spec="It runs from word 0 with an empty TX FIFO and waits in its PULL (docs/isa-v1.md lines 147 to 150 and 158 to 160)")
    moved(pins, k, [], f"{what}. Engine 2 started again: its first word shows OSR on pins 8 to 15", "OSR is 0 after a reset (docs/isa-v1.md line 148)")


SHOWS = """
      SETP PIN 0, 1     ; word 0
      SETP PIN 1, 1     ; word 1
      SETP PIN 2, 1     ; word 2
hang: JMP  hang         ; word 3
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_prog_word_on_the_reset_clock_is_written_at_the_old_ptr(dut):
    """docs/isa-v1.md lines 153 to 157: program memory is not reset, and a
    PROG frame whose command edge is the first edge with rst_n low still
    writes its word at the old PTR; PTR is then 0 like every register. Four
    words are loaded, PTR is set to 2 and a PROG frame with SETP PIN 4, 1
    has a reset of one clock on its command's clock. All four engines are
    in their reset state. A PROG frame with SETP PIN 5, 1 follows with no
    write to PTR, and the program is run: output 5 rises first (word 0, so
    PTR was 0), then output 1 (word 1, as loaded), then output 4 (word 2,
    the word of the reset clock), and then nothing (word 3, as loaded).
    Holds V1-136, V1-137. Also V1-134."""
    host, pins = await up(dut)
    await prog(host, 3, SHOWS)
    await host.cfg("PTR", 2, 3)
    k = len(pins.changes)
    host.rst = R24 + 3
    await host.xfer(isa.CMD_PROG, 3, 0, setp(4))
    spec = "docs/isa-v1.md lines 153 to 157: the word is still written at the old PTR, and PTR is then 0"
    await at_reset(host, pins, k, "reset on the command clock of a PROG frame for engine 3", spec)
    await host.xfer(isa.CMD_PROG, 3, 0, setp(5))
    await host.cfg("CTRL", RUN_CLR, 3)
    await host.idle(IDLE)
    moved(pins, k, [0x20, 0x22, 0x32], "engine 3 run after PTR = 2, a PROG of SETP PIN 4, 1 with a reset on its command clock, and a PROG of "
          "SETP PIN 5, 1: outputs 5, 1 and 4 rise in that order (words 0, 1 and 2)", spec)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def an_sck_fall_before_cs_falls_is_no_part_of_the_frame(dut):
    """docs/isa-v1.md, "Rules for the host's pins": SCK is low for at least 2
    clocks before CS falls. When that fall comes too close to a clock edge the
    first synchronizer stage may take it one clock late, and the port sees it
    only 1 clock before CS. A simulator takes no edge late, so the pins give
    that case themselves: SCK falls 3, 2 and 1 clocks before CS. The frame
    that follows returns the ID 0x6D and a stopped, empty engine. If the port
    counted the fall as one of the frame's, the ID would read 0xDA."""
    host, _ = await up(dut)
    for early in (3, 2, 1):
        await host.play([CS | SCK] * 4 + [CS] * early)
        await reply(host, f"SCK fell {early} clocks before CS", 0, TX_EMPTY,
                    spec='docs/isa-v1.md, "Rules for the host\'s pins"')


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def miso_reads_0_from_the_reset_of_a_frame_on(dut):
    """docs/isa-v1.md lines 155 and 156: MISO reads 0 while CS is high. Lines
    189 to 195: a frame in progress when rst_n goes low is lost, and the host
    holds CS high and SCK low from there. The reset comes in the second SCK
    pulse of a frame, 3 clocks after SCK rose: MISO shows bit 6 of the ID
    then, a 1. MISO is read in every clock from the first one with rst_n low
    to the last one before the next frame may start."""
    host, _ = await up(dut)
    w = wave(isa.host_frame(isa.CMD_STATUS, 0, 0, 0))
    await host.play(w[:rises(w)[1] + 4])
    if not miso(dut):
        fail("MISO is 0 in the second bit of a frame, where the ID 0x6D has a 1: this test would show nothing")
    for clock in range(2 + AFTER_RESET):
        dut.ui_in.value, dut.rst_n.value = CS, int(clock >= 2)
        await RisingEdge(dut.clk)
        await Timer(CLOCK // 2, "ns")
        if miso(dut):
            fail(f"MISO is 1 with CS high in clock {clock} from the reset on: docs/isa-v1.md lines 155 and 156")
