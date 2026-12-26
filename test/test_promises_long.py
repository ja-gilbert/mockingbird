"""Promises of the spec whose tests are too long for the gate-level job: RTL only.

The status latch against an instruction on every clock around it, a reset of
one clock on every clock of a frame, and the two largest CLKDIV values any
test counts with. The ids in the docstrings (V1-090 and so on) are those of
the tables of the night of 2026-12-22, v0-promises.md and v1-promises.md:
after "Holds" the promises a test is there for, after "Also" others it holds
on the way. Written by Claude; see docs/ai-use.md.

The driver, its clock arithmetic and the helpers are those of
test_host_timing_chip.py. Every test reads pins and host replies only, and
the expected values are worked out from the spec text in the comments beside
them: nothing is taken from a run, and the model is not used. This module is
not in the default list: about 10 ms of simulated time would cost the
gate-level job more than twenty minutes. Each timeout is about three times
the passing time, in whole ms.

Run from test/:   make COCOTB_TEST_MODULES=test_promises_long COCOTB_RESULTS_FILE=results_promises_long.xml
"""
import cocotb
from cocotb.triggers import ClockCycles

from test import reset                      # test.py also puts the repo root on sys.path
from test_reach_chip import MARGIN, RUN_CLR, TOGGLE, Pins, check_ticks, start, tick_clock
from test_promises_chip import IDLE, RUNNING, RX_VALID, TX_EMPTY, TX_FULL, reply
from test_host_timing_chip import CS, LEN, R24, SHOWS, moved, prog, rises, setp, up, wave
from mockingbird import asm, isa

# ---- the status latch

OFFSETS = range(-4, 18)         # clocks from the latch to the instruction: 4 before it to 17 after it
R8 = rises(wave(0))[7]          # the entry of a frame that raises SCK for the 8th time


def gap(tick, div, offset):
    """Idle clocks between a CTRL = RUN frame and the next frame, for which
    the engine's instruction of tick `tick` completes `offset` clocks after
    that frame latches its status.

    Count clock edges from edge 0 of the CTRL frame's 24th SCK rise, which
    is the edge after its entry R24 (see test_host_timing_chip.py). RUN is
    set at edge 3 and tick k of a stopped engine started with RUN alone ends
    at edge 3 + k * CLKDIV (docs/isa-v1.md lines 137 to 142, docs/isa-v0.md
    lines 35 to 37). The next frame starts g entries after the LEN of this
    one, raises SCK for the 8th time in its entry R8 and latches at edge 3
    of that rise (docs/isa-v1.md lines 123 to 126): edge
    LEN + g + R8 + 3 - R24 = 71 + g. So g = 3 + k * CLKDIV - 71 - offset."""
    return 3 + tick * div - (LEN + R8 + 3 - R24) - offset


TAKES = """
      PULL              ; tick 1: takes one byte out of the full TX FIFO
hang: JMP  hang
"""
TAKES_DIV = 100         # gap(1, 100, offset) is 32 - offset: 15 to 36 idle clocks
GIVES = """
      SET  X, 0x5A      ; tick 1
      MOV  ISR, X       ; tick 2
      PUSH              ; tick 3: one byte into the empty RX FIFO
hang: JMP  hang
"""
GIVES_DIV = 40          # gap(3, 40, offset) is 52 - offset: 35 to 56 idle clocks
LATCH = ("docs/isa-v1.md lines 123 to 126: status, rx_head and the two accept flags are taken at edge 3 of the 8th bit and show the "
         "chip as it stands after edge 2")


@cocotb.test(timeout_time=6, timeout_unit="ms")
async def a_push_is_taken_exactly_when_its_status_showed_room(dut):
    """docs/isa-v1.md lines 123 to 126 and docs/isa-v0.md lines 150 to 158:
    TX_FULL in a PUSH frame's status and the flag that decides the PUSH are
    taken on the same clock, so the status is an exact acknowledgement. The
    TX FIFO of engine 0 is full with 16 bytes and the engine takes one out
    on a chosen clock, from 4 before the clock of the latch to 17 after it.
    Up to 1 clock before (the PULL completes at edge 2 or earlier) the frame
    reads TX_FULL = 0 and its byte goes in: the FIFO is full again
    afterwards. From the latch clock on (edge 3 or later) it reads
    TX_FULL = 1 and the byte is refused, although a place is free long
    before the 24th clock: the FIFO has room afterwards.
    Holds V1-090, V0-195, V0-198. Also V1-088, V1-089, V1-108."""
    host, _ = await up(dut)
    await prog(host, 0, TAKES)
    for offset in OFFSETS:
        await host.play([CS], rst=0)                    # FIFOs empty, registers 0, PC 0; the program stays
        await host.cfg("CLKDIV", TAKES_DIV)
        for byte in range(16):
            await host.push(byte)
        await host.cfg("CTRL", isa.CTRL_RUN)
        await host.idle(gap(1, TAKES_DIV, offset))
        full = TX_FULL if offset >= 0 else 0
        what = f"a PULL from the full TX FIFO completes {offset:+d} clocks from the status latch of a PUSH frame"
        await reply(host, what, 0, RUNNING | full, cmd=isa.CMD_PUSH, data=0xEE, spec=LATCH)
        await reply(host, f"{what}, which read TX_FULL = {full >> 1}. The STATUS frame after it", 0, RUNNING | TX_FULL ^ full,
                    spec=("The PUSH was refused: 15 bytes are left" if full else "The PUSH was taken: the FIFO is full again") + ". " + LATCH)
    dut._log.info(f"a PULL at {len(OFFSETS)} clocks around the latch of a PUSH frame: TX_FULL and the fate of the byte agree at each")


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def a_pop_takes_a_byte_exactly_when_its_status_showed_one(dut):
    """docs/isa-v1.md lines 123 to 126 and docs/isa-v0.md lines 150 to 158:
    RX_VALID and rx_head in a POP frame's reply and the flag that decides
    the POP are taken on the same clock. The RX FIFO of engine 1 is empty
    and the engine pushes 0x5A on a chosen clock, from 4 before the clock of
    the latch to 17 after it. Up to 1 clock before, the frame reads
    RX_VALID = 1 and 0x5A and takes the byte: the FIFO is empty afterwards.
    From the latch clock on it reads RX_VALID = 0 and an rx_head of 0 and
    takes nothing, although the byte is there long before the 24th clock:
    it is still there afterwards.
    Holds V1-090, V0-195. Also V0-199, V1-088, V1-089, V1-108."""
    host, _ = await up(dut)
    await prog(host, 1, GIVES)
    for offset in OFFSETS:
        await host.play([CS], rst=0)
        await host.cfg("CLKDIV", GIVES_DIV, 1)
        await host.cfg("CTRL", isa.CTRL_RUN, 1)
        await host.idle(gap(3, GIVES_DIV, offset))
        seen, left = ((RX_VALID, 0x5A), (0, 0))[::1 if offset < 0 else -1]
        what = f"a PUSH into the empty RX FIFO completes {offset:+d} clocks from the status latch of a POP frame"
        await reply(host, what, 1, RUNNING | TX_EMPTY | seen[0], seen[1], cmd=isa.CMD_POP, spec=LATCH)
        await reply(host, f"{what}, which read RX_VALID = {seen[0]}. The STATUS frame after it", 1, RUNNING | TX_EMPTY | left[0], left[1],
                    spec=("The POP took the byte it showed" if seen[0] else "The POP was refused: the byte is still there") + ". " + LATCH)
    dut._log.info(f"a PUSH at {len(OFFSETS)} clocks around the latch of a POP frame: RX_VALID, rx_head and the fate of the byte agree at each")


# ---- a reset of one clock on every clock of a frame

def clock_of(c):
    return f"entry {c} of the frame, edge {c - R24:+d} of its 24th SCK rise (the command is at edge +3)"


@cocotb.test(timeout_time=11, timeout_unit="ms")
async def a_reset_on_every_clock_of_a_prog_frame(dut):
    """docs/isa-v1.md lines 146 to 157 and 162 to 165: a frame in progress
    when rst_n goes low is lost, reset wins over a command at the same edge,
    and the one exception is the PROG word: a PROG frame whose command edge
    is the first edge with rst_n low still writes its word at the old PTR,
    and PTR is then 0. Engine 3 holds a program of four words. For every
    clock of a PROG frame, from the fall of CS to the end of the 4 clocks
    with CS high after it: PTR = 2, the PROG frame with a reset of one clock
    on that clock, a STATUS frame, a second PROG frame with no write to PTR,
    and a run of the program. Word 2 has the frame's word only when the
    reset is on the command's clock or after it; the second word is always
    in word 0, so PTR was 0; word 1 and the halt in word 3 never change;
    the status is TX_EMPTY alone and no pad moves before the run.
    Holds V1-133, V1-136, V1-137. Also V1-134, V1-143."""
    host, pins = await up(dut)
    await prog(host, 3, SHOWS)
    raised = [0, 1, 2]                          # the output that words 0, 1 and 2 raise; SHOWS loads them so
    spec = "docs/isa-v1.md lines 151 to 157: no host command changes a register at the reset edge, but a PROG word is still written at the old PTR"
    for c in range(LEN):
        new2, new0 = (4 if raised[2] == 3 else 3), (6 if raised[0] == 5 else 5)     # never the word that is there already
        k = len(pins.changes)
        await host.cfg("PTR", 2, 3)
        host.rst = c
        await host.xfer(isa.CMD_PROG, 3, 0, setp(new2))
        if c >= R24 + 3:                        # the command's edge, or later: the frame was whole before the reset
            raised[2] = new2
        what = f"reset in {clock_of(c)}, a PROG frame for engine 3 with PTR = 2"
        await reply(host, what, 3, TX_EMPTY, spec=spec)
        moved(pins, k, [], what, spec)
        await host.xfer(isa.CMD_PROG, 3, 0, setp(new0))
        raised[0] = new0
        await host.cfg("CTRL", RUN_CLR, 3)
        await host.idle(IDLE)
        moved(pins, k, [sum(1 << p for p in raised[:n]) for n in (1, 2, 3)],
              f"{what}, then a PROG of SETP PIN {new0}, 1 with no write to PTR and a run: words 0, 1 and 2 raise outputs "
              f"{raised[0]}, {raised[1]} and {raised[2]}", spec)
        await host.play([CS], rst=0)            # stops the engine and clears the pads for the next clock
    dut._log.info(f"a reset on each of {LEN} clocks of a PROG frame: the word is written from the command's clock on, PTR is 0 after each")


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def a_reset_on_every_clock_of_a_ctrl_frame(dut):
    """docs/isa-v1.md lines 137 to 142 and 146 to 152: a CTRL = RUN | CLR
    frame sets RUN at edge 3, does CLR at edge 4 and the engine's first
    tick ends at edge 5 (CLKDIV 0). Engine 3 holds a program that raises
    outputs 0, 1 and 2 on its first three ticks. For every clock of the
    frame, from the fall of CS to the end of the 4 clocks with CS high
    after it, a reset of one clock on that clock: afterwards the engine
    does not run (status TX_EMPTY alone) and every pad is 0. Up to edge 5
    no pad moves at all: a reset at edge 3 or 4 leaves no RUN behind, and
    a reset at edge 5 wins over the first instruction. At edge 6 output 0
    was high for one clock, at edge 7 outputs 0 and 1 rose, and the reset
    clears them. What cannot be seen from outside: a CLR pulse that
    survived the reset, since it would clear what the reset has cleared.
    Holds V1-133, V1-148. Also V1-107, V1-132, V1-143, V1-149."""
    host, pins = await up(dut)
    await prog(host, 3, SHOWS)
    spec = "docs/isa-v1.md lines 137 to 142 and 146 to 152: RUN at edge 3, first tick at edge 5, and reset wins over everything at its edge"
    for c in range(LEN):
        k = len(pins.changes)
        host.rst = c
        await host.cfg("CTRL", RUN_CLR, 3)
        what = f"reset in {clock_of(c)}, a CTRL = RUN | CLR frame for engine 3"
        await reply(host, what, 3, TX_EMPTY, spec=spec)
        ticks = max(0, min(3, c - R24 - 5))     # ticks that ended before the reset edge: at edges 5, 6 ...
        moved(pins, k, [(1 << n) - 1 for n in range(1, ticks + 1)] + [0] * (ticks > 0), what, spec)
    dut._log.info(f"a reset on each of {LEN} clocks of a CTRL = RUN | CLR frame: no RUN is left, every pad is 0")


# ---- CLKDIV

SLOW = (65535, 40000)       # engines 0 and 1


@cocotb.test(timeout_time=9, timeout_unit="ms")
async def clkdiv_40000_and_65535_tick_on_the_exact_clock(dut):
    """docs/isa-v0.md lines 35 to 37: CLKDIV has 16 bits and a tick comes
    when the count reaches CLKDIV - 1. Engine 0 at 65,535 and engine 1 at
    40,000 run the three-word program of test_reach_chip.py, which sets its
    output on the first tick and clears it on the second. Each of the four
    changes is on the clock that the first tick at edge 4 + CLKDIV
    (docs/isa-v1.md line 140) and one tick every CLKDIV clocks give, and on
    no other, up to the second tick of 65,535: the period is exact.
    Holds V0-021. Also V1-106."""
    host = await reset(dut)
    pins = Pins(dut)
    for eng, div in enumerate(SLOW):
        await host.load(asm.assemble(TOGGLE.format(pin=eng)), eng=eng, CLKDIV=div)
    at = [await start(host, pins, eng) for eng in range(2)]
    end = tick_clock(at[0], SLOW[0], 2) + MARGIN
    await ClockCycles(dut.clk, end - pins.n + 1)
    checked = sum(check_ticks(pins, eng, div, at[eng], end) for eng, div in enumerate(SLOW))
    dut._log.info(f"CLKDIV {' and '.join(f'{d:,}' for d in SLOW)}: {checked} output changes, each on its clock")
