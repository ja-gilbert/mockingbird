"""Promises of the spec that no test held, in twelve groups with one test each.

On the night of 2026-12-22 a job split docs/isa-v0.md and docs/isa-v1.md into
401 promises and found 24 with no test and 69 that were only compared with
the model. It probed the worst of them with scratch code and the chip was
right every time, so these tests pin behaviour that is right today. The ids
in the docstrings (V0-111 and so on) are the ids of that job's tables,
v0-promises.md and v1-promises.md: after "Holds" the promises a test is
there for, after "Also" others it holds on the way.
Written by Claude; see docs/ai-use.md.

Every test reads pins and host replies only, so the gate-level job runs it
too. The expected values are worked out from the spec text in the comments
beside them: nothing is taken from a run, and the model is not used. A
program shows a register by sending it to pins 8 to 15 with OUT PIN 8, 8,
which costs no host frame, and the pad recorder of test_reach_chip.py gives
the clock of every change. Each timeout is about three times the passing
time, in whole ms.

Run from test/:   make COCOTB_TEST_MODULES=test_promises_chip
"""
import cocotb
from cocotb.triggers import ClockCycles

from test import SCK_HALF, reset     # the host port driver; test.py also puts the repo root on sys.path
from test_reach_chip import RUN_CLR, Pins, fail, show, start, tick_clock
from mockingbird import asm, isa

FRAME = 51 * SCK_HALF       # core clocks SpiHost.xfer takes for one frame
FROZEN = 3000               # core clocks an engine is held with RUN = 0
IDLE = 16                   # clocks watched after the last change a test expects, in which nothing may move
FLAGS = ("RX_VALID", "TX_FULL", "RUNNING", "STALLED", "TX_EMPTY", "RX_FULL", "RX_OVF")      # status bits 0 to 6, docs/isa-v0.md line 161
RX_VALID, TX_FULL, RUNNING, STALLED, TX_EMPTY, RX_FULL, RX_OVF = (getattr(isa, "ST_" + name) for name in FLAGS)


def word(uio=0, uo=0, oe=0):
    """A word of the pad recorder: the directions of pins 8 to 15, their levels, and outputs 6 to 0."""
    return oe << 16 | uio << 8 | uo


def took_hold(at, edge):
    """Recorder clock that first shows what a frame's command did at clock
    edge `edge`, for a frame that returned at recorder clock `at`.

    docs/isa-v1.md lines 137 to 142: a CTRL write sets RUN at edge 3 and does
    CLR at edge 4. After RUN | CLR the first tick ends at edge 4 + CLKDIV,
    after RUN alone on a stopped engine at edge 3 + CLKDIV. So tick k of an
    engine at CLKDIV d shows k * d clocks after took_hold(at, 4) for RUN | CLR
    and after took_hold(at, 3) for RUN alone (d = 1 for CLKDIV 0), and a stop
    holds from took_hold(at, 3). tick_clock() of test_reach_chip.py is the
    RUN | CLR case and gives the arithmetic."""
    return tick_clock(at, 0, 0) + edge - 4


async def ctrl(host, pins, value, eng=0):
    """Write CTRL to one engine. -> the recorder clock the write counts from, see took_hold()."""
    return took_hold(await start(host, pins, eng, value), 4 if value & isa.CTRL_CLR else 3)


def planned(what, got, want):
    """The timetable in a test's comments holds: a frame took hold on the clock the comments count on."""
    if got != want:
        fail(f"the timetable of this test is off: {what} is {got} clocks and the test is written for {want}. "
             f"It counts on SpiHost.xfer of test.py taking {FRAME} clocks a frame")


async def pads(dut, pins, what, z, want, end=None, div=1, lo=None, spec=""):
    """Fail unless the pads changed exactly as `want` lists, from recorder clock
    `lo` (z if not given) up to `end` (IDLE clocks after the last change of
    `want` if not given). `want` is [(tick, word, what makes the change)], with
    tick counted from z in periods of `div` clocks. -> the number of changes."""
    if end is None:
        end = z + want[-1][0] * div + IDLE
    lo = z if lo is None else lo
    if pins.n < end:
        await ClockCycles(dut.clk, end - pins.n)
    got = [(n - z, w) for n, w in pins.changes if lo <= n < end]
    due = [(tick * div, w) for tick, w, _ in want]
    if got != due:
        i = next((i for i, (g, d) in enumerate(zip(got, due)) if g != d), min(len(got), len(due)))
        came = f"clock {got[i][0]}: {show(got[i][1])}" if i < len(got) else "no further change"
        owed = f"clock {due[i][0]}: {show(due[i][1])} [{want[i][2]}]" if i < len(due) else "no further change"
        fail(f"{what}: change {i + 1} of the pads is wrong. Expected {owed}. Got {came}. {len(got)} changes came and {len(due)} "
             f"were expected between clocks {lo - z} and {end - z}, counted from the edge where the CTRL write took hold. {spec}")
    return len(got)


def flags(status):
    return " | ".join(name for i, name in enumerate(FLAGS) if status >> i & 1) or "no bit"


async def reply(host, what, eng, status, head=0, cmd=isa.CMD_STATUS, reg=0, data=0, spec=""):
    """Send one frame and fail unless it returns the id, this status byte and this rx_head."""
    got = await host.xfer(cmd, eng, reg, data)
    if got != (isa.HOST_ID, status, head):
        fail(f"{what}: the frame (command {cmd}, engine {eng}, register {reg}, data {data:#06x}) returned id {got[0]:#04x}, "
             f"status {got[1]:#04x} ({flags(got[1])}), rx_head {got[2]:#04x}. Expected id {isa.HOST_ID:#04x}, "
             f"status {status:#04x} ({flags(status)}), rx_head {head:#04x}. {spec}")


async def boot(dut, src, eng=0, **cfg):
    """Reset, start the pad recorder and load one program. -> (host, pins)"""
    host = await reset(dut)
    pins = Pins(dut)
    await host.load(asm.assemble(src), eng=eng, **cfg)
    return host, pins


# ---- 1. MOV

# Between them the three values tell every bit position from every other
# (0x1D, 0x53, 0x27 have bit 0 in 1, 1, 1, bit 1 in 0, 1, 1, bit 2 in 1, 0, 1 and
# so on, eight different columns), and for none of them is the reverse the
# inverse. CLKDIV is 0 after reset, so there is a tick on every clock.
MOVS = """
      SET X, 0x1D        ; tick 1    0001 1101
      MOV OSR, ::X       ; tick 2    reversed: 1011 1000 = 0xB8
      OUT PIN 8, 8       ; tick 3
      MOV OSR, ~X        ; tick 4    inverted: 1110 0010 = 0xE2
      OUT PIN 8, 8       ; tick 5
      SET Y, 0x53        ; tick 6    0101 0011
      MOV OSR, ::Y       ; tick 7    reversed: 1100 1010 = 0xCA
      OUT PIN 8, 8       ; tick 8
      MOV OSR, ~Y        ; tick 9    inverted: 1010 1100 = 0xAC
      OUT PIN 8, 8       ; tick 10
      SET X, 0x27        ; tick 11   0010 0111
      MOV ISR, ::X       ; tick 12   reversed: 1110 0100 = 0xE4
      MOV OSR, ISR       ; tick 13
      OUT PIN 8, 8       ; tick 14
      MOV Y, ~X          ; tick 15   inverted: 1101 1000 = 0xD8
      MOV OSR, Y         ; tick 16
      OUT PIN 8, 8       ; tick 17
hang: JMP hang
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def mov_reverses_and_inverts(dut):
    """MOV with op 2 reverses the bits and with op 1 inverts them, on three
    values whose reverse is not their inverse (docs/isa-v0.md line 85). The
    test in test_engine.py moves 0xCC, where the two are equal. Holds V0-111.
    Also V0-110, and V0-260: the program is assembled from `MOV dst, ::src`
    (docs/isa-v0.md line 209), and a copy or an inverse would show here."""
    host, pins = await boot(dut, MOVS)
    z = await ctrl(host, pins, RUN_CLR)
    want = [(3, word(uio=0xB8), "MOV OSR, ::X with X = 0x1D"), (5, word(uio=0xE2), "MOV OSR, ~X with X = 0x1D"),
            (8, word(uio=0xCA), "MOV OSR, ::Y with Y = 0x53"), (10, word(uio=0xAC), "MOV OSR, ~Y with Y = 0x53"),
            (14, word(uio=0xE4), "MOV ISR, ::X with X = 0x27"), (17, word(uio=0xD8), "MOV Y, ~X with X = 0x27")]
    n = await pads(dut, pins, "MOV on engine 0, each result sent to pins 8 to 15", z, want,
                   spec="docs/isa-v0.md line 85: op 1 inverts, op 2 reverses the bits.")
    dut._log.info(f"V0-111: {n} MOV results, reversed and inverted, on their ticks")


# ---- 2. IN

INS = """
      SET X, 0x25        ; tick 1
      MOV ISR, X         ; tick 2    ISR = 0010 0101
      IN PIN 8, 2        ; tick 3    pins 9, 8 = 0, 1: data 01
      MOV OSR, ISR       ; tick 4
      OUT PIN 8, 8       ; tick 5
      IN PIN 10, 3       ; tick 6    pins 12, 11, 10 = 1, 1, 0: data 110
      MOV OSR, ISR       ; tick 7
      OUT PIN 8, 8       ; tick 8
      IN PIN 1, 4        ; tick 9    inputs 4, 3, 2, 1 = 1, 1, 0, 1: data 1101
      MOV OSR, ISR       ; tick 10
      OUT PIN 8, 8       ; tick 11
      IN NULL, 3         ; tick 12   data 000
      MOV OSR, ISR       ; tick 13
      OUT PIN 8, 8       ; tick 14
      IN PIN 8, 8        ; tick 15   the count field is 0: pins 15 to 8 = 1, 0, 1, 1, 1, 0, 0, 1: data 1011 1001
      MOV OSR, ISR       ; tick 16
      OUT PIN 8, 8       ; tick 17
      IN PIN 14, 4       ; tick 18   pins 15, 14 = 1, 0 and there are no pins 17, 16: data 0010
      MOV OSR, ISR       ; tick 19
      OUT PIN 8, 8       ; tick 20
hang: JMP hang
"""
# docs/isa-v0.md line 111, IN_RIGHT = 0, ISR = (ISR << n) | data:
#   0010 0101 -> 1001 0101 = 0x95 -> 1010 1110 = 0xAE -> 1110 1101 = 0xED -> 0110 1000 = 0x68 -> 1011 1001 = 0xB9 -> 1001 0010 = 0x92
# line 110, IN_RIGHT = 1, ISR = (ISR >> n) | (data << (8 - n)):
#   0010 0101 -> 0100 1001 = 0x49 -> 1100 1001 = 0xC9 -> 1101 1100 = 0xDC -> 0001 1011 = 0x1B -> 1011 1001 = 0xB9 -> 0010 1011 = 0x2B
# line 75: a count field of 0 means 8, so IN PIN 8, 8 shifts the whole of the old ISR out either way and leaves
# the data. An IN that took the 0 for no pins would leave 0x68 or 0x1B, and one that did not shift 0xF9 or 0xBB.
# line 112: bit k of data is pin idx + k, and an index beyond 15 is ignored. Inputs 0 and 1 are
# high, so an IN PIN 14, 4 that wrapped round to them would shift in 1110 and not 0010.
IN_STEPS = ("IN PIN 8, 2 (data 01)", "IN PIN 10, 3 (data 110)", "IN PIN 1, 4 (data 1101)", "IN NULL, 3",
            "IN PIN 8, 8 (data 1011 1001, with a count field of 0)",
            "IN PIN 14, 4 (data 0010: pins 14 and 15, and nothing for 16 and 17)")
ISR_MSB_FIRST = (0x95, 0xAE, 0xED, 0x68, 0xB9, 0x92)
ISR_LSB_FIRST = (0x49, 0xC9, 0xDC, 0x1B, 0xB9, 0x2B)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def in_takes_groups_of_pins_in_both_directions(dut):
    """IN of 2, 3, 4 and 8 pins, IN NULL and an IN of 4 pins from pin 14, with
    IN_RIGHT 0 and then 1: ISR after each one (docs/isa-v0.md line 81 and lines
    110 to 112). The IN of 8 is the count field 0 (line 75) and leaves nothing
    of the old ISR. The pins past 15 read as 0 and are not pins 0 and 1. Holds
    V0-086, V0-087, V0-088, V0-078, V0-089, V0-090, V0-091 and V0-154. Also
    V0-085."""
    host, pins = await boot(dut, INS)
    for idx, level in enumerate((1, 1, 0, 1, 1)):       # inputs 0 to 4
        host.pin(idx, level)
    dut.uio_in.value = 0xB9                             # pins 15 to 8 = 1011 1001, which is not its own mirror image
    n = 0
    for right, isrs in ((0, ISR_MSB_FIRST), (1, ISR_LSB_FIRST)):
        if right:
            await host.cfg("SHIFT", isa.SHIFT_IN_RIGHT)
        z = await ctrl(host, pins, RUN_CLR)
        want = [(5 + 3 * i, word(uio=isr), f"ISR after {step}") for i, (isr, step) in enumerate(zip(isrs, IN_STEPS))]
        n += await pads(dut, pins, f"IN with IN_RIGHT = {right} on engine 0, ISR sent to pins 8 to 15 after each IN", z, want,
                        spec="docs/isa-v0.md lines 110 to 112, and line 75 for a count field of 0, from ISR = 0x25.")
    dut._log.info(f"V0-078, V0-086 to V0-091, V0-154: ISR right after {n} INs of 2, 3, 4 and 8 pins, of NULL and past pin 15, shifting left and right")


# ---- 3. OUT

OUTS = """
      SET X, 0x4C        ; tick 1
      MOV OSR, ~X        ; tick 2    OSR = 1011 0011 = 0xB3
      OUT PIN 1, 3       ; tick 3    three bits to outputs 1, 2, 3
      OUT PIN 8, 8       ; tick 4    what is left in OSR, on pins 8 to 15
      MOV OSR, ~X        ; tick 5    0xB3 again
      OUT PIN 10, 5      ; tick 6    five bits to pins 10 to 14
      OUT PIN 8, 8       ; tick 7    what is left in OSR
hang: JMP hang
"""
# docs/isa-v0.md line 109, OUT_RIGHT = 0, data = OSR[7:8-n], then OSR <<= n; line 112, bit k of data goes to pin idx + k:
#   OUT PIN 1, 3: data 101, outputs 3, 2, 1 = 1, 0, 1: 0x0A. Left in OSR: 1001 1000 = 0x98.
#   OUT PIN 10, 5: data 10110, pins 14 to 10 = 1, 0, 1, 1, 0, with pins 15, 9, 8 still 1, 0, 0 from 0x98: 1101 1000 = 0xD8.
#   Left in OSR: 0110 0000 = 0x60.
# line 108, OUT_RIGHT = 1, data = OSR[n-1:0], then OSR >>= n:
#   OUT PIN 1, 3: data 011, outputs 3, 2, 1 = 0, 1, 1: 0x06. Left in OSR: 0001 0110 = 0x16.
#   OUT PIN 10, 5: data 10011, pins 14 to 10 = 1, 0, 0, 1, 1, with pins 15, 9, 8 still 0, 1, 0 from 0x16: 0100 1110 = 0x4E.
#   Left in OSR: 0000 0101 = 0x05.
PADS_MSB_FIRST = (0x0A, 0x98, 0xD8, 0x60)
PADS_LSB_FIRST = (0x06, 0x16, 0x4E, 0x05)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def out_gives_groups_of_pins_in_both_directions(dut):
    """OUT of 3 and of 5 bits with OUT_RIGHT 0 and then 1: the pins the bits
    reach, and what is left in OSR afterwards (docs/isa-v0.md line 82 and
    lines 108, 109 and 112). Holds V0-095, V0-096 and V0-146. Also V0-148."""
    host, pins = await boot(dut, OUTS)
    n, uio = 0, 0       # pins 8 to 15 are 0 after reset, and a CLR does not touch pins
    for right, (three, left3, five, left5) in ((0, PADS_MSB_FIRST), (1, PADS_LSB_FIRST)):
        if right:
            await host.cfg("SHIFT", isa.SHIFT_OUT_RIGHT)
        z = await ctrl(host, pins, RUN_CLR)
        want = [(3, word(uio, three), "OUT PIN 1, 3 with OSR = 0xB3"), (4, word(left3, three), "OUT PIN 8, 8: what the OUT of 3 bits left in OSR"),
                (6, word(five, three), "OUT PIN 10, 5 with OSR = 0xB3"), (7, word(left5, three), "OUT PIN 8, 8: what the OUT of 5 bits left in OSR")]
        n += await pads(dut, pins, f"OUT with OUT_RIGHT = {right} on engine 0", z, want, spec="docs/isa-v0.md lines 108, 109 and 112.")
        uio = left5
    dut._log.info(f"V0-095, V0-096, V0-146: OUT of 3 and 5 bits, left and right, with what stays in OSR: {n} pad changes on their ticks")


# ---- 4. Groups that run past pin 15, and directions below pin 8

PAST = """
      MOV OSR, ~NULL     ; tick 1    OSR = 0xFF
      OUT PIN 14, 4      ; tick 2    1, 1 to pins 14, 15; the bits for 16 and 17 go nowhere. OSR is 0xF0
      OUT PIN 0, 2       ; tick 3    1, 1 to outputs 0, 1
      MOV OSR, NULL      ; tick 4    OSR = 0x00
      OUT PIN 14, 4      ; tick 5    0, 0 to pins 14, 15; outputs 0 and 1 stay high
      SET X, 0x4C        ; tick 6
      MOV OSR, ~X        ; tick 7    OSR = 1011 0011: the four bits that go out are 1011
      NOP                ; tick 8    replaced below by OUT DIR 6, 4, which the assembler refuses
hang: JMP hang
"""
OUT_DIR_6_4 = isa.encode(isa.OUT, 0, 0x80 | 6 << 3 | 4)     # docs/isa-v0.md line 82: [7] dir, [6:3] idx, [2:0] cnt


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_group_past_pin_15_drops_its_bits(dut):
    """An OUT of 4 bits from pin 14 writes pins 14 and 15 and drops the other
    two bits: outputs 0 and 1 are neither set by ones nor cleared by zeros
    (docs/isa-v0.md line 112). An OUT DIR of 4 bits from pin 6 sets directions
    8 and 9 only, from bits 2 and 3 of the data, because pins 0 to 7 have no
    direction (line 23). Holds V0-153 and V0-013."""
    host = await reset(dut)
    pins = Pins(dut)
    prog = asm.assemble(PAST)
    prog.words[7] = OUT_DIR_6_4
    await host.load(prog)
    z = await ctrl(host, pins, RUN_CLR)
    want = [(2, word(uio=0xC0), "OUT PIN 14, 4 with OSR = 0xFF: pins 14 and 15 high, outputs 0 and 1 not touched"),
            (3, word(uio=0xC0, uo=0x03), "OUT PIN 0, 2 with OSR = 0xF0"),
            (5, word(uio=0x00, uo=0x03), "OUT PIN 14, 4 with OSR = 0x00: pins 14 and 15 low, outputs 0 and 1 stay high"),
            (8, word(uio=0x00, uo=0x03, oe=0x02), "OUT DIR 6, 4 with data 1011: bit 2 (0) to direction 8, bit 3 (1) to direction 9")]
    n = await pads(dut, pins, "pin groups past pin 15 and below pin 8 on engine 0", z, want,
                   spec="docs/isa-v0.md line 112: indices beyond 15 are ignored; line 23: pins 0 to 7 have no direction.")
    dut._log.info(f"V0-153, V0-013: bits past pin 15 dropped, directions below pin 8 ignored: {n} pad changes on their ticks")


# ---- 5. JMP X--

XDEC = """
      JMP X--, hang      ; tick 1    X is 0 after CLR: no jump, and X stays 0
      MOV OSR, ~X        ; tick 2    0xFF
      OUT PIN 8, 8       ; tick 3
      SET X, 2           ; tick 4
loop: JMP X--, loop      ; ticks 5, 6, 7: jumps with X = 2 and with X = 1, falls through with X = 0
      JMP X--, hang      ; tick 8    X is still 0: no jump
      MOV OSR, X         ; tick 9    0x00
      OUT PIN 8, 8       ; tick 10
hang: JMP hang
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def jmp_x_dec_at_zero_falls_through(dut):
    """JMP X-- with X = 0 does not jump and leaves X at 0, straight after CLR
    and again after a loop has counted X down to 0 (docs/isa-v0.md line 99:
    X <= X - 1 only when the condition holds). An X that went to 0xFF would
    show 0x00 at tick 3 and jump away at tick 8. Holds V0-133."""
    host, pins = await boot(dut, XDEC)
    z = await ctrl(host, pins, RUN_CLR)
    want = [(3, word(uio=0xFF), "~X on pins 8 to 15 after JMP X-- with X = 0"),
            (10, word(uio=0x00), "X on pins 8 to 15 after a loop of three JMP X-- from X = 2 and one more JMP X--")]
    n = await pads(dut, pins, "JMP X-- on engine 0", z, want, spec="docs/isa-v0.md line 99: X-- holds when X != 0 and only then takes 1 off X.")
    dut._log.info(f"V0-133: JMP X-- fell through at X = 0 and left X at 0, {n} pad changes on their ticks")


# ---- 6. RUN = 0

FREEZE = """
      SET X, 0x35            ; tick 1
      SET Y, 0x6B            ; tick 2
      MOV ISR, ~X            ; tick 3    1100 1010 = 0xCA
      PUSH                   ; tick 4    the RX FIFO holds 0xCA, and ISR is 0 again
      MOV ISR, ~Y            ; tick 5    ISR = 1001 0100 = 0x94
      MOV OSR, ::Y           ; tick 6    OSR = 0110 1011 reversed = 1101 0110 = 0xD6
      SETP PIN 0, 1 [15]     ; tick 7    output 0 high, then 15 ticks of delay: ticks 8 to 22
      SETP PIN 1, 1          ; tick 23   output 1 high
      WAIT PIN 0, 1          ; tick 24 on: stalled while input 0 is low
      OUT PIN 8, 8           ; OSR
      MOV OSR, ISR
      OUT PIN 8, 8           ; ISR
      MOV OSR, X
      OUT PIN 8, 8           ; X
      MOV OSR, Y
      OUT PIN 8, 8           ; Y
      PULL
      OUT PIN 8, 8           ; the byte the host put in the TX FIFO before the start
hang: JMP hang
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def run_0_freezes_a_delay_and_a_stall(dut):
    """RUN = 0 for 3,000 clocks inside a delay, and again while the engine is
    stalled in a WAIT whose pin goes high during the stop: the pads do not
    move, STALLED and both FIFOs read the same at both ends, and the engine
    carries on from the same place, with the first tick exactly CLKDIV clocks
    after RUN rises: the 12 ticks of delay that were left, then pc, OSR, ISR,
    X, Y and the TX FIFO as they were (docs/isa-v0.md lines 59 to 61, 38 to 40
    and 162 to 164; docs/isa-v1.md lines 140 to 142). Holds V0-049, V0-050,
    V0-051, V0-052 and V0-055. Also V0-053 and V0-054."""
    div = 40
    stop = "docs/isa-v0.md lines 59 to 61: RUN = 0 freezes pc, delay, X, Y, ISR, OSR, FIFOs, pins and STALLED."
    host, pins = await boot(dut, FREEZE, CLKDIV=div)
    if not await host.push(0xC3):
        fail("engine 0 refused a byte for its TX FIFO, which is empty after reset")
    z = await ctrl(host, pins, isa.CTRL_RUN)        # RUN alone: a CLR would empty the TX FIFO. Tick k shows at z + 40 k

    # Stopped half way between tick 10 (clock 400) and tick 11: ticks 8, 9 and 10 were delay, 12 of the 15 are left.
    await ClockCycles(dut.clk, 12)
    zs = await ctrl(host, pins, 0)
    planned("from the first RUN to the stop inside the delay", zs - z, 420)
    await pads(dut, pins, "engine 0 before its first stop", z, [(7, word(uo=1), "SETP PIN 0, 1")], end=zs, div=div)
    await reply(host, "engine 0 just stopped inside a delay", 0, RX_VALID, 0xCA, spec=stop)
    await ClockCycles(dut.clk, FROZEN - 3 * FRAME)
    await reply(host, "engine 0 at the end of 3,000 clocks stopped inside a delay", 0, RX_VALID, 0xCA, spec=stop)
    zr = await ctrl(host, pins, isa.CTRL_RUN)
    planned("the stop inside the delay", zr - zs, FROZEN)
    await pads(dut, pins, "engine 0 stopped inside a delay", zs, [], end=zr, spec=stop)

    # Running again: 12 ticks of delay, SETP PIN 1, 1 at tick 13 (clock 520), the WAIT stalls from tick 14 (clock 560).
    # Stopped half way between ticks 20 and 21, stalled.
    await reply(host, "engine 0 running again, in the rest of its delay", 0, RX_VALID | RUNNING, 0xCA)
    await ClockCycles(dut.clk, 4)
    zs2 = await ctrl(host, pins, 0)
    planned("from the second RUN to the stop in the WAIT", zs2 - zr, 820)
    await pads(dut, pins, "engine 0 after 3,000 clocks stopped inside a delay", zr,
               [(13, word(uo=3), "SETP PIN 1, 1, once the 12 ticks of delay left at the stop are over")], end=zs2, div=div,
               spec="docs/isa-v0.md lines 38 to 40: the first tick comes exactly CLKDIV clocks after RUN rises. " + stop)
    await reply(host, "engine 0 just stopped while stalled in a WAIT", 0, RX_VALID | STALLED, 0xCA, spec=stop)
    host.pin(0, 1)      # what the WAIT waits for comes true while the engine is stopped
    await ClockCycles(dut.clk, FROZEN - 3 * FRAME)
    await reply(host, "engine 0 at the end of 3,000 clocks stopped in a WAIT, with the WAIT's pin high by now", 0, RX_VALID | STALLED, 0xCA,
                spec="docs/isa-v0.md lines 162 to 164: STALLED holds while RUN = 0.")
    zr2 = await ctrl(host, pins, isa.CTRL_RUN)
    planned("the stop in the WAIT", zr2 - zs2, FROZEN)
    await pads(dut, pins, "engine 0 stopped while stalled in a WAIT", zs2, [], end=zr2, spec=stop)

    # Running again: the WAIT goes through at tick 1, then one register every two ticks.
    byte = await host.pop()
    want = [(2, word(uio=0xD6, uo=3), "OSR, loaded before the stops"), (4, word(uio=0x94, uo=3), "ISR"), (6, word(uio=0x35, uo=3), "X"),
            (8, word(uio=0x6B, uo=3), "Y"), (10, word(uio=0xC3, uo=3), "the byte in the TX FIFO since before the stops")]
    n = await pads(dut, pins, "engine 0 after 3,000 clocks stopped in a WAIT, showing its registers", zr2, want, div=div, spec=stop)
    if byte != 0xCA:
        fail(f"engine 0 pushed 0xCA before two stops of 3,000 clocks and the host popped {'nothing' if byte is None else hex(byte)} afterwards. {stop}")
    dut._log.info(f"V0-049 to V0-055: two stops of {FROZEN} clocks, in a delay and in a WAIT, and {n} registers shown afterwards on their ticks")


# ---- 7. RX_OVF

DROP = """
loop: PUSH NOBLOCK       ; 16 pushes fill the RX FIFO in 31 ticks, and every push after that is dropped
      JMP loop
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def clr_clears_rx_ovf_and_a_stop_does_not(dut):
    """RX_OVF, set by a dropped byte, is still set when the engine is stopped,
    and a CLR clears it with the FIFOs (docs/isa-v0.md lines 69 and 70,
    docs/isa-v1.md lines 100 and 101). Holds V1-068 and V0-068. Also V0-058
    and V1-067."""
    host, _ = await boot(dut, DROP)
    await host.cfg("CTRL", RUN_CLR)
    await host.cfg("CTRL", 0)
    await reply(host, "engine 0 stopped after it dropped bytes", 0, RX_VALID | TX_EMPTY | RX_FULL | RX_OVF,
                spec="docs/isa-v1.md line 100: RX_OVF is sticky; only CLR, chip reset and CLR_OVF clear it, and RUN = 0 is none of them.")
    await host.cfg("CTRL", isa.CTRL_CLR)
    await reply(host, "engine 0 after a CLR", 0, TX_EMPTY, spec="docs/isa-v0.md lines 69 and 70: CLR empties both FIFOs and sets RX_OVF = 0.")
    dut._log.info("V1-068, V0-068: RX_OVF stayed through a stop and went with a CLR")


# ---- 8. Host command 6 (CFG2) to a register it does not have

IGNORED = """
      SET X, 0x21        ; tick 1
      MOV ISR, X         ; tick 2
      PUSH               ; tick 3    RX FIFO: 0x21
      MOV ISR, ~X        ; tick 4    1101 1110 = 0xDE
      PUSH               ; tick 5    RX FIFO: 0x21, 0xDE
loop: SETP PIN 0, 1      ; ticks 6, 9, 12 ...   word 5
      SETP PIN 0, 0      ; ticks 7, 10, 13 ...
      JMP loop           ; ticks 8, 11, 14 ...
"""
# (command, register, data) for a stopped and for a running engine. Each frame would show if the port took it for
# another command. As PROG (1) it would write its data over the loop, because PTR is set to word 5: the loop would
# run differently after the next start (a PROG to a running engine is ignored anyway, docs/isa-v0.md line 140). As
# CFG (2) register 1 would start, stop or clear the engine, register 0 would change the tick and register 6 would
# link the engine to itself, which makes TX_FULL read 1. Command 6 is CFG2 since the chip has a second bank of
# config registers (docs/isa-v1.md, "CRC of 32 bits"): its register 0 is POLYH, and the frames here go to its
# registers 1, 2 and 6, which are reserved and ignored, and to register 7, which is FALLBACK on engine 0 alone
# and reserved on engine 1. As PUSH (3) it would put a byte in the TX FIFO and
# TX_EMPTY would drop. As POP (4) it would take 0x21 away and rx_head would read 0xDE.
# Command 5 was in this list until it became PEEK (docs/isa-v1.md, "Reading the program memory back"):
# test_readback_chip.py has its tests, also that a PEEK to a running engine changes nothing.
# Command 7 was in it, with two frames in each list, until it became MEM (docs/isa-v1.md, "Frame memory"):
# test_frame_memory_chip.py has its tests, and a_mem_frame_changes_nothing_of_the_engine_it_names there does
# with sixteen MEM frames what this test did with four frames of command 7.
TO_STOPPED = ((6, 7, 1), (6, 2, 7), (6, 1, RUN_CLR), (6, 6, isa.LINK_EN | 1))
TO_RUNNING = ((6, 7, 1), (6, 2, 7), (6, 1, isa.CTRL_CLR), (6, 6, isa.LINK_EN | 1))


def loop_changes(first, last):
    """The pad changes of IGNORED's loop from tick `first` to tick `last`."""
    return [(k, word(uo=(k % 3 == 0)), "SETP PIN 0, 1 in the loop" if k % 3 == 0 else "SETP PIN 0, 0 in the loop")
            for k in range(first, last + 1) if k % 3 != 2]


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def reserved_host_commands_change_nothing(dut):
    """Four frames with command 6 (CFG2) to its reserved registers 1, 2 and
    6 and to register 7 of engine 1, to a stopped engine and four to a
    running one: each returns the id, the status and rx_head,
    the stopped engine's pads stay still, the running engine's output keeps
    toggling on its ticks, and after the next start the program, the tick
    and both FIFOs are as before (docs/isa-v1.md lines 19 to 21 and "CRC of
    32 bits", docs/isa-v0.md line 145). Holds V1-008, V1-009 and V0-189
    as far as a reserved register goes: no host command is reserved now.
    Until 2026-12-29 this test was host_commands_5_6_7_change_nothing and
    sent command 5 too, which is PEEK now, and until the frame memory it
    sent command 7, which is MEM now."""
    div, eng = 25, 1
    spec = ('docs/isa-v1.md, "CRC of 32 bits": command 6 to a reserved register is ignored; '
            "the frame still returns the id, the status and rx_head (lines 19 to 21).")
    host, pins = await boot(dut, IGNORED, eng=eng, CLKDIV=div)
    await host.cfg("PTR", 5, eng)
    z = await ctrl(host, pins, RUN_CLR, eng)

    # Stopped half way between tick 16 (clock 400, SETP PIN 0, 0) and tick 17.
    await ClockCycles(dut.clk, 5)
    zs = await ctrl(host, pins, 0, eng)
    planned("from the start to the stop", zs - z, 412)
    for cmd, reg, data in TO_STOPPED:
        await reply(host, f"a frame with command {cmd} to engine 1, stopped", eng, RX_VALID | TX_EMPTY, 0x21, cmd, reg, data, spec)
    await reply(host, "engine 1 after four frames with command 6, stopped", eng, RX_VALID | TX_EMPTY, 0x21, spec=spec)
    z2 = await ctrl(host, pins, RUN_CLR, eng)
    await pads(dut, pins, "engine 1 before the stop", z, loop_changes(6, 16), end=zs, div=div)
    await pads(dut, pins, "engine 1 stopped, during four frames with command 6", zs, [], end=z2, spec=spec)

    for cmd, reg, data in TO_RUNNING:
        await reply(host, f"a frame with command {cmd} to engine 1, running", eng, RX_VALID | RUNNING | TX_EMPTY, 0x21, cmd, reg, data, spec)
    await reply(host, "engine 1 after four frames with command 6, running", eng, RX_VALID | RUNNING | TX_EMPTY, 0x21, spec=spec)
    last = (pins.n - 2 - z2) // div
    n = await pads(dut, pins, "engine 1 started again, during four frames with command 6", z2, loop_changes(6, last),
                   end=z2 + last * div + 1, div=div, spec=spec)
    dut._log.info(f"V1-008, V1-009, V0-189: 8 frames with command 6 to reserved registers changed no reply and none of {n} pad changes")


# ---- 9. A link between stopped engines

SOURCE = """
      SET X, 0x11
      MOV ISR, X
      PUSH               ; 0x11
      MOV ISR, ~X        ; 1110 1110
      PUSH               ; 0xEE
hang: JMP hang
"""
SINK = """
loop: PULL               ; ticks 1, 4 and 7: stalled at tick 7, with the TX FIFO empty
      OUT PIN 8, 8       ; ticks 2 and 5
      JMP loop
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_link_moves_bytes_between_stopped_engines(dut):
    """Engine 2 pushes two bytes and is stopped; engine 1 has not run. A link
    from 2 to 1 is then switched on and off again: the bytes are in engine 1's
    TX FIFO, in order, though neither engine had RUN = 1 while the link was on
    (docs/isa-v1.md lines 61 and 62). Holds V1-044."""
    src, dst = 2, 1
    spec = "docs/isa-v1.md lines 61 and 62: RUN plays no part, a link moves bytes whether either engine is running or not."
    host, pins = await boot(dut, SOURCE, eng=src)
    await host.load(asm.assemble(SINK), eng=dst)
    await host.cfg("CTRL", RUN_CLR, src)
    await host.cfg("CTRL", 0, src)
    await host.cfg("LINK", isa.LINK_EN | src, dst)
    await reply(host, "engine 1, stopped, with its link to stopped engine 2 on", dst, TX_FULL,
                spec="TX_FULL reads 1 on a linked engine (docs/isa-v1.md line 84) and TX_EMPTY must be 0 by now. " + spec)
    await host.cfg("LINK", 0, dst)
    await reply(host, "engine 2, stopped, after the link from it was on and off", src, TX_EMPTY, spec="Its two bytes should have left. " + spec)
    await reply(host, "engine 1, stopped, after its link was on and off", dst, 0, spec="Its TX FIFO should hold two bytes. " + spec)
    z = await ctrl(host, pins, isa.CTRL_RUN, dst)       # RUN alone: a CLR would empty the TX FIFO
    want = [(2, word(uio=0x11), "the first byte engine 2 pushed"), (5, word(uio=0xEE), "the second byte engine 2 pushed")]
    n = await pads(dut, pins, "engine 1 sending its TX FIFO to pins 8 to 15, with the link off", z, want, lo=0, spec=spec)
    await reply(host, "engine 1 after its TX FIFO ran empty", dst, RUNNING | STALLED | TX_EMPTY, spec=spec)
    dut._log.info(f"V1-044: {n} bytes crossed a link between two stopped engines")


# ---- 10. STALLED and a delay, the flags of a linked FIFO, config register 7 (POLY)

STALL = """
      SET X, 1               ; tick 1
      MOV OSR, X             ; tick 2    OSR = 0x01
      OUT PIN 1, 2           ; tick 3    SHIFT is 0: the top bits of OSR, 0 and 0, go to outputs 1 and 2. Nothing moves
      JMP PIN, hang          ; tick 4    JMPPIN is 0 and input 0 is low: no jump
      WAIT PIN 0, 1 [15]     ; tick 5 on: stalled while input 0 is low; then 15 ticks of delay
      SETP PIN 3, 1          ; output 3 high
hang: JMP hang
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def stalled_linked_fifo_flags_and_register_7(dut):
    """STALLED is 1 while a WAIT stalls and 0 in the delay after it went
    through, because the delay follows a completed instruction
    (docs/isa-v0.md lines 162 to 164 and 49 to 50). A write of 0xFFFF and one
    of 0 to config register 7 change nothing else: the program then runs with
    SHIFT, JMPPIN, START, PTR, CLKDIV, CTRL and LINK as they were
    (docs/isa-v1.md line 30). Register 7 was reserved until 2026-12-27 and is
    POLY since; this program has no CRC instruction, so it must run as it did.
    On a linked pair TX_EMPTY and RX_OVF show the real state of the FIFOs
    while TX_FULL reads 1 and RX_VALID reads 0 (docs/isa-v1.md lines 82 to
    88). Holds V0-213, V1-059, V1-061, and V1-019
    with V0-167 as docs/isa-v1.md line 30 now has them: a write to register 7
    reaches POLY and nothing else."""
    div = 40
    reg7 = "docs/isa-v1.md line 30: config register 7 is POLY, which only a CRC instruction reads; a write to it changes nothing else."
    host = await reset(dut)
    pins = Pins(dut)
    dut.uio_in.value = 0x80         # input 15 is high: JMP PIN would jump if JMPPIN became 15
    words = asm.assemble(STALL).words
    await host.cfg("PTR", 0)
    for w in words[:4]:
        await host.xfer(isa.CMD_PROG, 0, 0, w)
    await host.cfg("CLKDIV", div)
    await host.xfer(isa.CMD_CFG, 0, 7, 0xFFFF)
    # The other three words go in after the write, so they land on other words if the write moved PTR.
    # The frame of the last one shows the status after the write.
    for w in words[4:-1]:
        await host.xfer(isa.CMD_PROG, 0, 0, w)
    await reply(host, "the PROG frame after a write of 0xFFFF to config register 7 of engine 0", 0, TX_EMPTY, cmd=isa.CMD_PROG, data=words[-1], spec=reg7)
    z = await ctrl(host, pins, RUN_CLR)             # tick k shows at z + 40 k; the WAIT stalls from tick 5 (clock 200)

    await ClockCycles(dut.clk, 120)                 # the status of the next frame is taken some 270 clocks after z
    stalled = "docs/isa-v0.md lines 162 and 163: STALLED is the outcome of the engine's most recent execution attempt."
    await reply(host, "engine 0 stalled in WAIT PIN 0, 1", 0, RUNNING | STALLED | TX_EMPTY, spec=stalled + " " + reg7)
    await reply(host, "a write of 0 to config register 7 of engine 0, stalled in a WAIT", 0, RUNNING | STALLED | TX_EMPTY, cmd=isa.CMD_CFG, reg=7, spec=reg7)
    await ClockCycles(dut.clk, 15)
    planned("from the start to the rise of input 0", pins.n - z, 970)
    host.pin(0, 1)      # 10 clocks after tick 24 and 30 before tick 25: the WAIT goes through at tick 25, and ticks 26 to 40 are its delay
    await reply(host, "engine 0 in the delay after its WAIT went through", 0, RUNNING | TX_EMPTY,       # status taken near clock 1,100
                spec=stalled + " A delay tick is no attempt (lines 41 and 42), so STALLED stays 0 from the WAIT that went through.")

    src, dst = 3, 2
    linked = "docs/isa-v1.md lines 82 to 88: on a linked FIFO TX_FULL reads 1 and RX_VALID reads 0; TX_EMPTY, RX_FULL and RX_OVF show the real state."
    await host.load(asm.assemble(DROP), eng=src)
    await host.cfg("LINK", isa.LINK_EN | src, dst)
    await reply(host, "engine 2, linked to engine 3, before any byte", dst, TX_FULL | TX_EMPTY, spec=linked)
    await reply(host, "engine 3, stopped, with its empty RX FIFO linked to engine 2", src, TX_EMPTY, spec=linked)
    await host.cfg("CTRL", RUN_CLR, src)            # 16 bytes cross to engine 2, 16 more fill the RX FIFO, the 33rd is dropped at tick 65
    await reply(host, "engine 3 after it pushed more than both FIFOs of the link hold", src, RUNNING | TX_EMPTY | RX_FULL | RX_OVF, spec=linked)
    await reply(host, "engine 2, stopped, with 16 bytes from its link", dst, TX_FULL, spec=linked)

    n = await pads(dut, pins, "engine 0, with two writes to config register 7", z,
                   [(41, word(uo=8), "SETP PIN 3, 1, after the WAIT at tick 25 and its 15 ticks of delay")], div=div, lo=0,
                   spec="docs/isa-v0.md lines 49 and 50: the delay also follows a stall that resolved. " + reg7)
    dut._log.info(f"V0-213, V1-059, V1-061, V1-019, V0-167: STALLED across a WAIT and its delay, the flags of a linked pair, register 7 (POLY) changes nothing else, {n} pad change")


# ---- 11. Reset values

ZEROS = """
      SET X, 0x35        ; tick 1    0011 0101. START is 0: the first tick runs this word
      MOV OSR, X         ; tick 2
      OUT PIN 1, 3       ; tick 3    OUT_RIGHT is 0: the top three bits, 001, so output 1 high and 2, 3 low. OSR is 1010 1000
      OUT PIN 8, 8       ; tick 4    0xA8 on pins 8 to 15
      IN PIN 8, 3        ; tick 5    IN_RIGHT is 0: ISR = 0000 0011 from pins 10, 9, 8 = 0, 1, 1
      JMP PIN, show      ; tick 6    JMPPIN is 0: jumps when input 0 is high
      IN PIN 8, 3        ; tick 7, only when input 0 is low: ISR = 0001 1011
show: MOV OSR, ISR       ; tick 7, or tick 8
      OUT PIN 8, 8       ; tick 8: 0x03, or tick 9: 0x1B
hang: JMP hang
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def after_reset_shift_jmppin_start_and_ptr_act_as_zero(dut):
    """SHIFT, JMPPIN, START and PTR are written with 3, 9, 5 and 1, the chip is
    reset, and nothing writes them again: PROG frames fill the memory from
    word 0, the program starts at word 0, OUT and IN shift left, and JMP PIN
    reads input 0 (docs/isa-v0.md line 128 and lines 122 to 125,
    docs/isa-v1.md line 149). Run A has inputs 0, 8, 9 and CS high and the
    rest low, run B has inputs 0, 10, SCK and MOSI low and the rest high, so
    a JMP PIN that jumps in A and not in B reads input 0. Holds V1-123,
    V1-124 and V1-126, which the version 0 page has as V0-170, V0-171 and
    V0-172. Also V1-122, for START."""
    div = 25
    spec = "docs/isa-v0.md line 128: all config registers reset to 0."
    host = await reset(dut)
    await host.cfg("PTR", 0)
    await host.xfer(isa.CMD_PROG, 0, 0, asm.assemble("hang: JMP hang").words[0])    # word 0 hangs, and PTR is 1 now
    await host.cfg("START", 5)
    await host.cfg("SHIFT", isa.SHIFT_OUT_RIGHT | isa.SHIFT_IN_RIGHT)
    await host.cfg("JMPPIN", 9)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    pins = Pins(dut)
    for w in asm.assemble(ZEROS).words:             # no PTR write: if PTR were still 1, word 0 would still hang
        await host.xfer(isa.CMD_PROG, 0, 0, w)
    await host.cfg("CLKDIV", div)                   # the first tick comes after the frame is over, with the host pins at rest

    host.pin(0, 1)
    dut.uio_in.value = 0x03
    z = await ctrl(host, pins, RUN_CLR)
    host.pin(isa.HOST_MOSI, 0)
    want = [(3, word(uo=2), "OUT PIN 1, 3 with OSR = 0x35 and OUT_RIGHT = 0"), (4, word(uio=0xA8, uo=2), "OUT PIN 8, 8: what was left in OSR"),
            (8, word(uio=0x03, uo=2), "ISR after one IN PIN 8, 3 with IN_RIGHT = 0: JMP PIN jumped over the second, input 0 being high")]
    n = await pads(dut, pins, "engine 0 after a reset, input 0 high", z, want, div=div, spec=spec)

    for idx in range(5):
        host.pin(idx, int(idx > 0))
    dut.uio_in.value = 0xFB
    z = await ctrl(host, pins, RUN_CLR)
    host.pin(isa.HOST_MOSI, 0)
    want = [(4, word(uio=0xA8, uo=2), "OUT PIN 8, 8: what was left in OSR"),
            (9, word(uio=0x1B, uo=2), "ISR after two IN PIN 8, 3 with IN_RIGHT = 0: JMP PIN did not jump, input 0 being low")]
    n += await pads(dut, pins, "engine 0 after a reset, input 0 low and inputs 1 to 4, 8, 9 and 11 to 15 high", z, want, div=div, spec=spec)
    dut._log.info(f"V1-123, V1-124, V1-126, V0-170 to V0-172: after a reset SHIFT, JMPPIN, START and PTR acted as 0, {n} pad changes on their ticks")


# ---- 12. CLKDIV

TOGGLE = """
loop: SETP PIN 0, 1      ; ticks 1, 4, 7 ...
      SETP PIN 0, 0      ; ticks 2, 5, 8 ...
      JMP loop           ; ticks 3, 6, 9 ...
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def clkdiv_changes_by_the_safe_recipes(dut):
    """Three changes of CLKDIV, every tick on its clock (docs/isa-v1.md lines
    32 to 44). Raised from 60 to 200 on a running engine, 47 clocks into a
    period: that period ends at 200. Lowered to 23 between RUN = 0 and
    RUN = 1: the first tick is 23 clocks after RUN rises and the program
    carries on where it was. Lowered to 7 on the running engine with the
    count past 7, then CLR: ticks every 7 clocks from the CLR, from word 0.
    What the engine does between that write and the CLR is the documented
    limit and is not looked at. Holds V1-021, V1-022 and V1-028. Also
    V1-027, and V1-026 with V0-026: the CLR finds the count past 7 and puts
    it back to zero."""
    spec = "docs/isa-v1.md lines 32 to 44."
    hi, lo = word(uo=1), word(uo=0)
    host, pins = await boot(dut, TOGGLE, CLKDIV=60)
    z = await ctrl(host, pins, RUN_CLR)             # ticks 1 to 6 at clocks 60 to 360
    await host.cfg("CLKDIV", 200)                   # holds from clock 407, with the count at 47: tick 7 at 360 + 200, tick 8 at 760
    await ClockCycles(dut.clk, 45)
    zs = await ctrl(host, pins, 0)                  # half way between tick 8 and tick 9: the JMP is next
    planned("from the start to the stop", zs - z, 860)
    want = [(60, hi, "tick 1 at CLKDIV 60"), (120, lo, "tick 2 at CLKDIV 60"), (240, hi, "tick 4 at CLKDIV 60"), (300, lo, "tick 5 at CLKDIV 60"),
            (560, hi, "tick 7, 200 clocks after tick 6: CLKDIV went from 60 to 200 with the count at 47, so the running period ends at 200"),
            (760, lo, "tick 8, 200 clocks after tick 7")]
    n = await pads(dut, pins, "engine 0, CLKDIV raised from 60 to 200 while it runs", z, want, end=zs, spec=spec)

    await host.cfg("CLKDIV", 23)
    zr = await ctrl(host, pins, isa.CTRL_RUN)       # tick j shows at zr + 23 j: the JMP, then SETP PIN 0, 1 at tick 2
    await pads(dut, pins, "engine 0 stopped, CLKDIV lowered from 200 to 23", zs, [], end=zr, spec=spec)
    await host.cfg("CLKDIV", 7)                     # holds 408 clocks after zr: 17 clocks after tick 17 (clock 391), the count past 7
    zw = took_hold(pins.n, 3)
    planned("from RUN = 1 to the write of CLKDIV = 7", zw - zr, 408)
    want = [(j, hi if j % 3 == 2 else lo, f"tick {j} after RUN = 1 at CLKDIV 23: the JMP was next at the stop, so SETP PIN 0, 1 is tick 2")
            for j in range(1, 18) if j % 3 != 1]
    n += await pads(dut, pins, "engine 0 after RUN = 0, CLKDIV = 23, RUN = 1", zr, want, end=zw, div=23,
                    spec="The count was at 100 of 200 at the stop, and RUN = 0 put it back to zero. " + spec)

    zc = await ctrl(host, pins, RUN_CLR)            # tick k shows at zc + 7 k, from word 0
    level = next((w for at, w in reversed(pins.changes) if at < zc), lo)
    want = []
    for k in range(1, 13):        # tick 12 is a JMP, and tick 13 would move the output again
        new = (level, hi, lo)[k % 3]
        if new != level:
            want.append((k, new, f"tick {k} after CLR at CLKDIV 7, with the program back at word 0"))
            level = new
    n += await pads(dut, pins, "engine 0 after CLKDIV = 7 and then RUN | CLR", zc, want, end=zc + 12 * 7 + 1, div=7,
                    spec="The count was past 7 at the write, and CLR put it back to zero. " + spec)
    dut._log.info(f"V1-021, V1-022, V1-028: CLKDIV raised on the run, lowered between RUN = 0 and RUN = 1, lowered before a CLR: {n} pad changes on their clocks")
