"""The frame memory on the chip, through its pins: docs/isa-v1.md, "Frame
memory". Written by Claude; see docs/ai-use.md.

Every test here uses the pins alone, so all of them run on the gate-level
netlist too. The frames are the fastest the port allows, 196 clocks from one
to the next (test_host_timing_chip's host).

What each test leans on that is not the model: bytes are compared with the
lists the test itself sent or with the count a program runs through (255
down to 0, again and again); pointers with what the test wrote; times with
the edges the section names, counted between two pads: a byte pushed by one
engine shows on another engine's pins seven clocks after the pin that marks
the push, which is the section's three edges and the two FIFOs' one each.
One test takes its expected times from the model as well and says so.

What this does not show: the macro itself (IHP's model stands in for it), a
byte that was never written (it is x in simulation, so every byte read here
was written first), and timing in ns.

Run from test/:   make COCOTB_TEST_MODULES=test_frame_memory_chip
"""
import cocotb
from cocotb.triggers import ClockCycles

from test_host_timing_chip import R24, up
from test_promises_chip import IGNORED, boot, ctrl, flags, loop_changes, pads, planned
from test_reach_chip import RUN_CLR, fail
from mockingbird import asm, isa, model

M = isa.MEM
N = isa.MEM_BYTES
SET = isa.MEM_SET
FROM_WP = isa.MEM_FROM_WP
VALID, FULL = isa.MS_VALID, isa.MS_FULL
RUN = isa.CTRL_RUN
RX_VALID, TX_FULL, RUNNING, STALLED, TX_EMPTY, RX_FULL, RX_OVF = (
    isa.ST_RX_VALID, isa.ST_TX_FULL, isa.ST_RUNNING, isa.ST_STALLED, isa.ST_TX_EMPTY, isa.ST_RX_FULL, isa.ST_RX_OVF)
SPEC = 'docs/isa-v1.md, "Frame memory"'
OUT_RIGHT = isa.SHIFT_OUT_RIGHT

# Every byte of the TX FIFO to pins 8 to 15, which the pad recorder shows as bits 15:8 of its word.
SHOW = """
top:  PULL
      OUT  PIN 8, 8
      JMP  top
"""
# 255 down to 0, six times: 1,536 bytes, more than the longest Ethernet frame with its preamble (1,526).
COUNT = """
      SET  Y, 5
round: MOV X, ~NULL
next: MOV  ISR, X
      PUSH
      JMP  X--, next
      JMP  Y--, round
hang: JMP  hang
"""
COUNTED = [255 - k % 256 for k in range(6 * 256)]
# 255 down to 0, for ever: a byte every third clock, and two clocks more where it begins again.
FREE = """
top:  MOV  X, ~NULL
next: MOV  ISR, X
      PUSH
      JMP  X--, next
      JMP  top
"""
# One byte, with a pin that marks the tick before the PUSH.
MARK = """
      MOV  ISR, ~NULL
      SETP PIN 1, 1
      PUSH
hang: JMP  hang
"""
ONCE = """
      PULL
      OUT  PIN 8, 8
hang: JMP  hang
"""


async def mem(host, reg, data=0, eng=0, what=""):
    """One MEM frame -> the 16 bits after the ID byte."""
    ident, hi, lo = await host.xfer(isa.CMD_MEM, eng, M[reg], data)
    if ident != isa.HOST_ID:
        fail(f"{what or reg}: the MEM frame's reply began with {ident:#04x}, not the ID {isa.HOST_ID:#04x}. {SPEC}")
    return hi << 8 | lo


async def expect(host, what, reg, want, data=0, eng=0):
    got = await mem(host, reg, data, eng, what)
    if got != want:
        fail(f"{what}: the MEM frame (reg {M[reg]} {reg}, engine {eng}, data {data:#06x}) returned {got >> 8:#04x} and "
             f"{got & 0xFF:#04x}. Expected {want >> 8:#04x} and {want & 0xFF:#04x}. {SPEC}")


async def pointers(host, what, wp, rp):
    await expect(host, f"{what}: WP", "WP", wp)
    await expect(host, f"{what}: RP", "RP", rp)


async def put(host, data, what="a PUT"):
    """PUT each byte; every one has to be accepted. -> the replies"""
    replies = []
    for k, b in enumerate(data):
        r = await mem(host, "PUT", b)
        if r >> 8 & FULL:
            fail(f"{what}: PUT number {k + 1} of {len(data)} was refused (FULL = 1 in its reply). {SPEC}")
        replies.append(r)
    return replies


async def get(host, n, what="a GET"):
    """n GET frames -> the bytes, each with VALID = 1 in its reply."""
    out = []
    for k in range(n):
        r = await mem(host, "GET")
        if not r >> 8 & VALID or r >> 10:
            fail(f"{what}: GET number {k + 1} of {n} returned MSTAT {r >> 8:#04x}: VALID has to be 1 and bits 7:2 0. Bytes so far: "
                 f"{bytes(out).hex(' ') or 'none'}. {SPEC}")
        out.append(r & 0xFF)
    return out


async def same(what, got, want):
    if list(got) != list(want):
        i = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        fail(f"{what}: {len(got)} bytes came, {len(want)} were expected, and the first difference is at number {i}: "
             f"got {bytes(got[i:i + 8]).hex(' ') or 'nothing'}, expected {bytes(want[i:i + 8]).hex(' ') or 'nothing'}. {SPEC}")


async def status(host, what, eng, want, head=0):
    got = await host.xfer(isa.CMD_STATUS, eng)
    if got != (isa.HOST_ID, want, head):
        fail(f"{what}: engine {eng} returned status {got[1]:#04x} ({flags(got[1])}) and rx_head {got[2]:#04x}. "
             f"Expected {want:#04x} ({flags(want)}) and {head:#04x}. {SPEC}")


def uio(pins, k):
    """(clock, uio_out) of every change of pins 8 to 15 since the recorder had k changes."""
    out, last = [], None
    for n, w in pins.changes[k:]:
        v = w >> 8 & 0xFF
        if v != last:
            out.append((n, v))
            last = v
    return out


# ---- 1. the frames

@cocotb.test(timeout_time=1, timeout_unit="ms")
async def after_reset_the_memory_is_empty_and_every_reply_says_so(dut):
    """Reset makes WP and RP 0 and empties the head. A GET is refused, the
    pointer frames return 0, the PC frame returns each engine's status and
    a PC of 0, and no pad moves."""
    host, pins = await up(dut)
    await expect(host, "a GET right after reset", "GET", 0)
    await pointers(host, "after reset", 0, 0)
    await expect(host, "a GET after a refused GET", "GET", 0)
    for eng in range(4):
        await expect(host, f"the PC frame of engine {eng} after reset", "PC", TX_EMPTY << 8, data=0xFFFF, eng=eng)
        await status(host, "after the MEM frames", eng, TX_EMPTY)
    if pins.changes:
        fail(f"MEM frames after reset moved a pad at clock {pins.changes[0][0]}. {SPEC}")


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def bytes_come_back_in_order_and_every_reply_is_an_exact_answer(dut):
    """40 bytes by PUT, read back by GET. FULL = 0 in a PUT's reply means the
    byte was written; VALID = 1 in a GET's reply means its head byte is the
    byte taken. The reply of a PUT shows the head too: nothing in the first,
    the first byte from the second on. One GET more is refused and moves
    nothing. PUT takes data[7:0]; eng and data[15:8] are ignored."""
    host, _ = await up(dut)
    data = [(37 * k + 11) & 0xFF for k in range(40)]
    first = await mem(host, "PUT", 0xA500 | data[0], eng=3)
    replies = [first] + await put(host, data[1:])
    if replies[0] != 0 or any(r != (VALID << 8 | data[0]) for r in replies[1:]):
        fail(f"the replies of 40 PUT frames were {[hex(r) for r in replies[:4]]} ...: expected 0 for the first and "
             f"VALID with the first byte, {data[0]:#04x}, for the others. {SPEC}")
    await pointers(host, "after 40 PUT", 40, 0)
    await same("40 bytes read back by GET", await get(host, 40), data)
    await expect(host, "a GET from the empty memory", "GET", 0)
    await pointers(host, "after 40 GET and one that was refused", 40, 40)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def a_pointer_frame_reads_and_with_bit_15_writes(dut):
    """WP and RP are 13 bits. A frame with data[15] = 0 only reads, whatever
    bit 14 says; with 1 it writes data[12:0], and its own reply is still the
    old value. data[13] is ignored, data[14] of a WP frame too, and bits
    15:13 of the reply are 0. (Bit 14 of an RP frame that writes: the tests
    of the RP write that counts from WP, below.)"""
    host, _ = await up(dut)
    await expect(host, "WP read with every bit below 15 set", "WP", 0, data=0x7FFF)
    await expect(host, "RP read with every bit below 15 set", "RP", 0, data=0x7FFF)
    await pointers(host, "after two reads with data 0x7FFF", 0, 0)
    await expect(host, "the reply of the frame that writes WP", "WP", 0, data=0xFFFF)
    await expect(host, "WP after 0xFFFF was written", "WP", 0x1FFF)
    await expect(host, "the reply of the frame that writes RP", "RP", 0, data=SET | 0x2000 | 0x0155, eng=2)
    await expect(host, "RP after 0x8000 + 0x2000 + 0x0155 was written", "RP", 0x0155)
    await expect(host, "the reply of a second write to WP", "WP", 0x1FFF, data=SET | 0x4000 | 0x0AAA)
    await pointers(host, "after all three writes, the last to WP with bit 14 set", 0x0AAA, 0x0155)
    await expect(host, "an RP frame with bit 14 and without bit 15", "RP", 0x0155, data=FROM_WP | 0x0100)
    await expect(host, "a WP frame with bit 14 and without bit 15", "WP", 0x0AAA, data=FROM_WP | 0x0100)
    await pointers(host, "after two reads with bit 14 set", 0x0AAA, 0x0155)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_pointers_wrap_and_the_memory_is_full_one_byte_short(dut):
    """WP + 1 and RP + 1 go from 8191 to 0. The memory is full when WP + 1 =
    RP: a PUT then has FULL = 1 in its reply and writes nothing, and one GET
    makes room for one PUT."""
    host, _ = await up(dut)
    await mem(host, "WP", SET | (N - 3))
    await mem(host, "RP", SET | (N - 3))
    data = [0xC1, 0xC2, 0xC3, 0xD4, 0xD5, 0xD6]
    await put(host, data)
    await pointers(host, "six bytes written from address 8189 on", 3, N - 3)
    await same("six bytes across address 8191", await get(host, 6), data)
    await pointers(host, "and read back", 3, 3)

    await mem(host, "RP", SET | (N - 3))                 # the six bytes are there again
    await mem(host, "WP", SET | (N - 5))                 # and the memory holds 8,190 bytes: room for one
    await expect(host, "a PUT with room for one byte", "PUT", VALID << 8 | 0xC1, data=0x5A)
    await expect(host, "a PUT to a full memory", "PUT", (VALID | FULL) << 8 | 0xC1, data=0x5B)
    await pointers(host, "after a PUT that was refused", N - 4, N - 3)
    await same("one byte out of the full memory", await get(host, 1), [0xC1])
    await expect(host, "a PUT after one GET", "PUT", VALID << 8 | 0xC2, data=0x5C)
    await pointers(host, "full again", N - 3, N - 2)
    await mem(host, "RP", SET | (N - 5))
    await same("the two bytes that were accepted", await get(host, 2), [0x5A, 0x5C])


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def every_address_bit_and_both_halves_of_a_word_hold_their_own_byte(dut):
    """A byte at address 2^k and one at 2^k - 1 for every k, written through
    WP and read through RP in the other order: 26 addresses from 0 to 8191,
    each with its own value."""
    host, _ = await up(dut)
    places = sorted({1 << k for k in range(13)} | {(1 << k) - 1 for k in range(14)})
    value = {a: (a * 37 + (a >> 5) + 0x21) & 0xFF for a in places}
    if len(set(value.values())) < 20:
        fail("the test's own values are not different enough")
    for a in places:
        await mem(host, "RP", SET | a)
        await mem(host, "WP", SET | a)
        await put(host, [value[a]], f"a byte at address {a}")
    for a in reversed(places):
        await mem(host, "RP", SET | a)
        await mem(host, "WP", SET | (a + 1) % N)
        got = await get(host, 1, f"the byte at address {a}")
        if got != [value[a]]:
            fail(f"the byte at address {a} read {got[0]:#04x}, and {value[a]:#04x} was written there. {SPEC}")


# ---- 2. the edges, at the pins

@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_recorded_byte_is_on_the_other_engines_pins_seven_clocks_later(dut):
    """Engine 0 raises pin 1 and pushes a byte at the next tick; RECORD takes
    it from there. Engine 2 waits in a PULL, fed from the memory, and shows
    the byte on pins 8 to 15. With a tick on every clock: the PUSH completes
    1 edge after the pin, the byte is recorded 1 edge later (edge t of the
    section), read at t + 1, in the head at t + 2, fed at t + 3, pulled 1 edge
    later and shown 1 edge after that: 7 clocks from pad to pad."""
    host, pins = await up(dut)
    await host.load(asm.assemble(ONCE), eng=2, SHIFT=OUT_RIGHT)
    await host.load(asm.assemble(MARK), eng=0)
    await host.cfg("CTRL", RUN_CLR, 2)
    await mem(host, "ROUTE", isa.route(record=0, feed=2))
    k = len(pins.changes)
    await host.cfg("CTRL", RUN_CLR, 0)
    await host.idle(40)
    got = pins.changes[k:]
    if len(got) != 2 or got[0][1] != 0x02 or got[1][1] != 0xFF02 or got[1][0] - got[0][0] != 7:
        fail(f"pin 1 and then pins 8 to 15 were expected to rise 7 clocks apart. The pads changed at "
             f"{[(n - got[0][0], hex(w)) for n, w in got] if got else 'no clock'} (clocks after the first change, word). {SPEC}, "
             '"So a byte needs three edges"')
    await pointers(host, "one byte through the memory", 1, 1)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_memory_gives_a_byte_every_third_clock(dut):
    """70 bytes wait in the memory and FEED fills a stopped engine's TX FIFO.
    Its program takes a byte every second clock (PULL, OUT, and LAST = 1), so
    it empties the FIFO faster than the memory fills it. From then on a byte
    shows every third clock. The times of all 70 are also those of the model
    with the same bytes and the same program."""
    host, pins = await up(dut)
    data = [k + 1 for k in range(70)]
    prog = asm.assemble("PULL\nOUT PIN 8, 8")
    await put(host, data)
    await host.load(prog, eng=3, SHIFT=OUT_RIGHT, START=isa.start_value(0, 1))
    await mem(host, "ROUTE", isa.route(feed=3))
    await status(host, "a stopped engine fed from the memory", 3, TX_FULL)
    k = len(pins.changes)
    await host.cfg("CTRL", RUN, 3)
    await host.idle(260)
    got = uio(pins, k)
    await same("70 bytes fed to an engine that pulls every second clock", [v for _, v in got], data)
    steps = [b[0] - a[0] for a, b in zip(got, got[1:])]
    if set(steps[-8:]) != {3} or min(steps) != 2:
        fail(f"the clocks from one byte to the next were {steps}: expected 2 while the FIFO has bytes and 3 for the last "
             f'eight at least. {SPEC}, "Speed"')
    c = model.Chip(nengines=4)
    for b in data:
        c.memory.put(b)
    c.load(prog, eng=3, SHIFT=OUT_RIGHT, START=isa.start_value(0, 1))
    c.memory.set("ROUTE", isa.route(feed=3))
    c.clock(100)
    c.engines[3].host_cfg(isa.CFG["CTRL"], RUN)
    c.clock(260)
    trace = [out >> 8 for out, _ in c.trace]
    at = [t for t in range(1, len(trace)) if trace[t] != trace[t - 1]]
    want = [b - a for a, b in zip(at, at[1:])]
    if want != steps:
        fail(f"the model's bytes come {want} clocks apart, the chip's {steps}. {SPEC}")


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_memory_takes_a_byte_on_every_clock(dut):
    """An engine that pushes on every clock (64 words of PUSH NOBLOCK) is
    recorded for 300 clocks and more. RX_OVF stays 0, so no byte was dropped:
    a memory that took a byte only every second clock would let the FIFO of
    16 run over within 32 clocks. While it goes on nothing is read, because a
    write goes first: a frame in the middle finds the head empty. WP is then
    the number of pushes, and its low six bits are the engine's PC, which
    stands on the next PUSH. The engine goes on, and a WP write lands on an
    edge at which a byte is written: the write pointer is the host's value
    and counts on from there."""
    host, _ = await up(dut)
    await host.load(asm.assemble("PUSH NOBLOCK\n" * 64), eng=1)
    await mem(host, "ROUTE", isa.route(record=1))
    await host.cfg("CTRL", RUN_CLR, 1)
    await host.idle(300)
    await expect(host, "a frame while a byte is written on every clock: FULL for RECORD, and no byte in the head", "END",
                 FULL << 8)
    await host.cfg("CTRL", 0, 1)
    await status(host, "after 300 clocks and more of a PUSH on every clock, recorded", 1, TX_EMPTY)
    wp = await mem(host, "WP")
    pc = await mem(host, "PC", eng=1) & 0xFF
    if not 300 <= wp <= 300 + 3 * 196 or wp % 64 != pc:
        fail(f"WP is {wp} after an engine pushed on every clock for 300 clocks and two frames more, and its PC is {pc}: "
             f"expected 300 to 888 bytes, and WP's low six bits equal to PC. {SPEC}")
    await host.cfg("CTRL", RUN, 1)
    await host.idle(20)
    await mem(host, "WP", SET | 5000)
    await host.cfg("CTRL", 0, 1)
    wp = await mem(host, "WP")
    if not 5000 < wp <= 5000 + 2 * 196:
        fail(f"WP is {wp} after it was written with 5000 at an edge at which a byte was recorded, and the engine pushed "
             f'for one frame more: expected 5001 to 5392. {SPEC}, "A pointer write wins"')
    await mem(host, "ROUTE", 0)
    await same("the first bytes recorded", await get(host, 3), [0, 0, 0])


# ---- 3. long frames

@cocotb.test(timeout_time=4, timeout_unit="ms")
async def a_frame_of_1536_bytes_comes_in_and_goes_out_with_no_host_frame(dut):
    """Engine 1 pushes 1,536 bytes, 255 down to 0 six times, and RECORD puts
    them into the memory while the host does nothing: the FIFO alone holds
    16. The host reads WP for the length, takes 20 bytes from the start and
    the last 30 by RP. Then FEED gives all of them to engine 2, which shows
    one every six clocks with no host frame, and never has to wait."""
    host, pins = await up(dut)
    await host.load(asm.assemble(COUNT), eng=1)
    await host.load(asm.assemble(SHOW), eng=2, SHIFT=OUT_RIGHT, CLKDIV=2)
    await mem(host, "ROUTE", isa.route(record=1))
    await host.cfg("CTRL", RUN_CLR, 1)
    await host.idle(3 * len(COUNTED) + 600)
    await status(host, "the engine that pushed 1,536 bytes", 1, RUNNING | TX_EMPTY)
    await mem(host, "ROUTE", 0)
    await pointers(host, "1,536 bytes recorded", len(COUNTED), 0)
    await same("the first 20 bytes recorded", await get(host, 20), COUNTED[:20])
    await mem(host, "RP", SET | (len(COUNTED) - 30))
    await same("the last 30 bytes recorded", await get(host, 30), COUNTED[-30:])
    await expect(host, "a GET after the last byte", "GET", 0)

    await mem(host, "RP", SET | 0)
    await host.cfg("CTRL", RUN_CLR, 2)
    await host.idle(20)
    k = len(pins.changes)
    await mem(host, "ROUTE", isa.route(feed=2))
    await host.idle(6 * len(COUNTED) + 200)
    got = uio(pins, k)
    await same("1,536 bytes fed to engine 2", [v for _, v in got], COUNTED)
    steps = {b[0] - a[0] for a, b in zip(got, got[1:])}
    if steps != {6}:
        fail(f"the bytes came {sorted(steps)} clocks apart: with a byte wanted every 6 clocks the engine never has to "
             f"wait for the memory. {SPEC}")
    await pointers(host, "all of it fed", len(COUNTED), len(COUNTED))
    await status(host, "the fed engine at the end, waiting in its PULL", 2, TX_FULL | RUNNING | STALLED | TX_EMPTY)


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def repeat_plays_the_bytes_from_begin_to_end_again_and_again(dut):
    """Six bytes, BEGIN = 1, END = 4, REPEAT and FEED: the engine shows byte
    0 once and then bytes 1 to 4 round and round, with no host frame. RP
    stays inside the loop and WP where it was. With REPEAT off again the
    bytes run on to WP and the memory is empty."""
    host, pins = await up(dut)
    data = [0x10, 0x21, 0x32, 0x43, 0x54, 0x65]
    await put(host, data)
    await mem(host, "BEGIN", 0xE000 | 1)                 # bits 15:13 are ignored
    await mem(host, "END", 4)
    await host.load(asm.assemble(SHOW), eng=3, SHIFT=OUT_RIGHT, CLKDIV=4)
    await host.cfg("CTRL", RUN_CLR, 3)
    k = len(pins.changes)
    await mem(host, "ROUTE", isa.route(feed=3, repeat=True))
    await host.idle(12 * 60)
    seen = [v for _, v in uio(pins, k)]
    want = (data[:1] + data[1:5] * 20)[:len(seen)]
    if len(seen) < 55 or seen != want:
        fail(f"with REPEAT from address 1 to 4 the engine showed {bytes(seen[:14]).hex(' ')} ... ({len(seen)} bytes): "
             f"expected {bytes(want[:14]).hex(' ')} ... {SPEC}")
    rp = await mem(host, "RP")
    await expect(host, "WP while the loop plays", "WP", 6)
    if not 1 <= rp <= 4:
        fail(f"RP is {rp} while the loop from 1 to 4 plays. {SPEC}")
    await mem(host, "ROUTE", isa.route(feed=3))
    await host.idle(12 * 30)
    last = pins.word >> 8 & 0xFF
    if last != data[5]:
        fail(f"with REPEAT off the last byte shown was {last:#04x}, not the byte before WP, {data[5]:#04x}. {SPEC}")
    await pointers(host, "after REPEAT was switched off", 6, 6)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_loop_can_lie_in_the_upper_half_of_the_memory(dut):
    """BEGIN and END have 13 bits like the pointers. Four bytes at 6000 to
    6003 with the loop from 6001 to 6002, read by the host: the first, then
    the two of the loop again and again. The addresses 4096 below hold other
    bytes, so marks of 12 bits would show."""
    host, _ = await up(dut)
    await mem(host, "WP", SET | 1904)
    await put(host, [0xE0, 0xE1, 0xE2, 0xE3])
    await mem(host, "WP", SET | 6000)
    await mem(host, "RP", SET | 6000)
    data = [0xC0, 0xC1, 0xC2, 0xC3]
    await put(host, data)
    await mem(host, "BEGIN", 6001)
    await mem(host, "END", 6002)
    await mem(host, "ROUTE", isa.ROUTE_REPEAT)
    await same("the bytes from 6000 on with the loop from 6001 to 6002", await get(host, 7), [0xC0] + [0xC1, 0xC2] * 3)
    await pointers(host, "inside that loop", 6004, 6001)


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def a_pointer_write_holds_the_stream_back_and_a_pointer_read_does_not(dut):
    """Two bytes and then six that go round with REPEAT; FEED fills an engine
    that pulls faster than the memory gives, so a byte shows every third
    clock: a take at edge T, the read at T + 1, the head full at T + 2, the
    next take at T + 3. A WP or RP frame with bit 15 set empties the head and
    drops the read, and the byte at RP is in the head two edges after the
    command edge c: the next take is at c + 3 whichever of the three edges c
    was, so the stream is 0, 1 or 2 clocks late. From the command edge of one
    such frame to that of a later one the test counts the clocks, and their
    remainder by 3 is the lateness the later one must cause; the frames are
    spaced so that every remainder comes up for WP and for RP. A pointer
    frame with bit 15 clear changes nothing: the stream is never late. An RP
    write to 0 is seen as well: the two bytes before the loop show again."""
    host, pins = await up(dut)
    data = [0xA1, 0xA2, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66]
    await put(host, data)
    await mem(host, "BEGIN", 2)
    await mem(host, "END", 7)
    await host.load(asm.assemble("PULL\nOUT PIN 8, 8"), eng=3, SHIFT=OUT_RIGHT, START=isa.start_value(0, 1))
    await mem(host, "ROUTE", isa.route(feed=3, repeat=True))
    await host.cfg("CTRL", RUN, 3)
    await host.idle(160)                # the 16 bytes that filled the FIFO before RUN are gone by then
    since = None                        # clocks from the command edge of the last pointer write to that of this frame
    for reg, data16, extra in (("WP", SET | 8, 0), ("WP", SET | 8, 0), ("WP", SET | 8, 1), ("WP", SET | 8, 2), ("WP", 8, 0),
                               ("RP", 0, 1), ("RP", SET, 0), ("RP", SET, 1), ("RP", SET, 2), ("WP", 3, 0), ("WP", SET | 8, 0)):
        await host.idle(extra)
        lo = pins.n
        await mem(host, reg, data16)
        await host.idle(15)
        hi = pins.n
        ch = uio(pins, 0)
        before = [n for n, _ in ch if n < lo][-1]
        inside = [(n, v) for n, v in ch if lo <= n < hi]
        late = inside[-1][0] - before - 3 * len(inside)
        steps = [b[0] - a[0] for a, b in zip([(before, 0)] + inside, inside)]
        what = f"a {reg} frame with data {data16:#06x}, {extra} clocks after the one before"
        gap = hi - lo + extra
        if not data16 & SET:
            want = 0
            since = None if since is None else since + gap
        else:
            want = None if since is None else (since + gap) % 3
            since = 0
        if late not in (0, 1, 2) or want is not None and late != want or sorted(set(steps)) not in ([3], [3, 3 + late]):
            fail(f"{what}: the bytes showed {steps} clocks apart, so the stream lost {late} clocks. Expected "
                 f"{'0, 1 or 2' if want is None else want}, in one step, and 3 clocks from byte to byte otherwise. {SPEC}, "
                 '"A write to WP or RP empties the head"')
        seen = [v for _, v in inside]
        if reg == "RP" and data16 & SET and (0xA1 not in seen or seen[seen.index(0xA1):][:3] != [0xA1, 0xA2, 0x11]):
            fail(f"{what}: the bytes that showed were {bytes(seen).hex(' ')}. After an RP write to 0 the bytes at 0, 1 and 2 "
                 f"follow: a1 a2 11. {SPEC}")
        if not (reg == "RP" and data16 & SET) and 0xA1 in seen:
            fail(f"{what}: the bytes that showed were {bytes(seen).hex(' ')}, and a1 is not in the loop. {SPEC}")


# ---- 4. beside the links and the host

@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_host_is_refused_on_both_fifos_and_at_both_ends_of_the_memory(dut):
    """While FEED names an engine its TX_FULL reads 1 and a PUSH is not
    carried out; while RECORD names one its RX_VALID and rx_head read 0 and a
    POP is not carried out. While RECORD is on no PUT is accepted, and while
    FEED is on no GET. The other status bits show the FIFOs as they are, and
    with ROUTE = 0 everything is where it was."""
    host, _ = await up(dut)
    await host.load(asm.assemble("MOV ISR, ~NULL\nIN NULL, 2\nPUSH\nhang: JMP hang"), eng=1)   # one byte, 0xFC
    await host.cfg("CTRL", RUN_CLR, 1)
    await status(host, "engine 1 with one byte pushed", 1, RX_VALID | RUNNING | TX_EMPTY, 0xFC)
    await put(host, [0x77, 0x78, 0x79])
    await mem(host, "WP", SET | 1)
    await mem(host, "RP", SET | 2)                       # full, so no byte can be recorded; the head is the byte at 2
    await mem(host, "ROUTE", isa.route(record=1))
    await status(host, "engine 1 while RECORD names it", 1, RUNNING | TX_EMPTY)
    got = await host.xfer(isa.CMD_POP, 1)
    if got[1] & RX_VALID or got[2]:
        fail(f"a POP from the recorded engine returned status {got[1]:#04x} and rx_head {got[2]:#04x}. {SPEC}")
    await expect(host, "a PUT while RECORD is on", "PUT", (VALID | FULL) << 8 | 0x79, data=0x99)
    await status(host, "an engine that ROUTE does not name", 3, TX_EMPTY)
    await mem(host, "ROUTE", 1)                         # SRC = 1 with EN = 0 names nobody
    await status(host, "engine 1 after RECORD went off: the byte is still there", 1, RX_VALID | RUNNING | TX_EMPTY, 0xFC)
    await pointers(host, "after a PUT that was refused", 1, 2)

    await mem(host, "RP", SET | 0)
    await expect(host, "a BEGIN frame's reply with FEED off", "BEGIN", VALID << 8 | 0x77)
    await host.cfg("LINK", isa.LINK_EN | 2, 2)           # engine 2 linked to itself: FEED cannot move the byte
    await mem(host, "ROUTE", isa.route(feed=2))
    await expect(host, "a GET while FEED is on", "GET", 0)
    await status(host, "engine 2 while FEED names it", 2, TX_FULL | TX_EMPTY)
    got = await host.xfer(isa.CMD_PUSH, 2, 0, 0x12)
    if not got[1] & TX_FULL:
        fail(f"a PUSH to the fed engine returned status {got[1]:#04x}: TX_FULL has to read 1. {SPEC}")
    await mem(host, "ROUTE", 2 << 4)                    # DST = 2 with EN = 0 names nobody
    await host.cfg("LINK", 0, 2)
    await status(host, "engine 2 after FEED went off: nothing was pushed", 2, TX_EMPTY)
    await pointers(host, "after a GET that was refused", 1, 0)
    await same("the byte that stayed in the head", await get(host, 1), [0x77])

    await mem(host, "ROUTE", isa.route(record=3))       # the memory is empty now, and engine 3 has pushed nothing
    await expect(host, "a PUT while RECORD is on and the memory is not full", "PUT", FULL << 8, data=0x55)
    await mem(host, "ROUTE", 0)
    await pointers(host, "after that PUT", 1, 1)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def a_link_goes_first_on_either_fifo(dut):
    """Engine 0 pushes four bytes. Engine 3's LINK names engine 0, and so does
    RECORD: the link has the FIFO, the bytes go to engine 3 and WP stays.
    With the link off the next bytes are recorded. FEED to an engine whose
    own LINK is on moves nothing until that link is off."""
    host, pins = await up(dut)
    four = "SET X, 3\nnext: MOV ISR, X\nPUSH\nJMP X--, next\nhang: JMP hang"      # 3, 2, 1, 0
    await host.load(asm.assemble(four), eng=0)
    await host.load(asm.assemble(SHOW), eng=3, SHIFT=OUT_RIGHT, CLKDIV=5)
    await host.cfg("LINK", isa.LINK_EN | 0, 3)
    await mem(host, "ROUTE", isa.route(record=0))
    await host.cfg("CTRL", RUN_CLR, 0)
    await status(host, "engine 3, linked to the recorded engine", 3, TX_FULL)
    await pointers(host, "while a link names the recorded FIFO", 0, 0)
    await host.cfg("LINK", 0, 3)
    await host.cfg("CTRL", RUN_CLR, 0)                   # four more
    await pointers(host, "with the link off", 4, 0)
    await mem(host, "ROUTE", 0)
    await same("the four bytes recorded", await get(host, 4), [3, 2, 1, 0])
    await host.cfg("CTRL", RUN, 3)                       # no CLR: the four bytes of the link are in its TX FIFO
    await host.idle(80)
    await same("the four bytes that went by the link, as engine 3 shows them", [v for _, v in uio(pins, 0)], [3, 2, 1, 0])

    await mem(host, "RP", SET | 0)
    await host.cfg("LINK", isa.LINK_EN | 1, 2)           # engine 2's TX FIFO belongs to its link
    await mem(host, "ROUTE", isa.route(feed=2))
    await status(host, "engine 2, linked and fed", 2, TX_FULL | TX_EMPTY)
    await pointers(host, "while the fed engine's own LINK is on", 4, 0)
    await host.cfg("LINK", 0, 2)
    await pointers(host, "with that link off", 4, 4)
    await status(host, "engine 2 with four bytes fed", 2, TX_FULL)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_other_commands_and_a_clr_leave_the_memory_alone(dut):
    """Three bytes, BEGIN, END and a ROUTE with no enable bit are written.
    Then every other host command goes to every engine, CLR among them.
    The pointers and the bytes are as before, and REPEAT still turns at END."""
    host, pins = await up(dut)
    data = [0xA1, 0xB2, 0xC3]
    await put(host, data)
    await mem(host, "BEGIN", 1)
    await mem(host, "END", 2)
    await mem(host, "ROUTE", isa.ROUTE_REPEAT | 0x33)    # SRC and DST 3, neither enabled
    for eng in range(4):
        for cmd, reg, word in ((isa.CMD_STATUS, 7, 0xFFFF), (isa.CMD_PROG, 0, 0x6000), (isa.CMD_CFG, 5, 0),
                               (isa.CMD_PEEK, 2, 0xFFFF), (isa.CMD_CFG, 1, isa.CTRL_CLR), (isa.CMD_PUSH, 0, 0x55),
                               (isa.CMD_POP, 3, 0xFFFF), (isa.CMD_CFG2, 0, 0x1234), (isa.CMD_CFG2, 3, 0xFFFF)):
            await host.xfer(cmd, eng, reg, word)             # the PEEK reads the word that the PROG frame wrote
    await pointers(host, "after 36 frames of the other commands", 3, 0)
    await same("the bytes, with the loop from 1 to 2", await get(host, 7), [0xA1, 0xB2, 0xC3, 0xB2, 0xC3, 0xB2, 0xC3])
    if pins.changes:
        fail(f"a pad moved at clock {pins.changes[0][0]}. {SPEC}")


# (reg, data) of eight MEM frames, all sent with eng = 1. Each would show if the port took it for another command
# or let a MEM frame reach the engine it names. PUT as CFG register 0 would change the tick, as PUSH it would put a
# byte in the TX FIFO, and as PROG it would write over the loop, because PTR is at word 5. GET as CFG register 1
# would start, stop or clear the engine, and as POP it would take 0x21 away. ROUTE with this value records engine
# 0, whose RX FIFO is empty; as CFG register 6 it would link engine 1 to engine 0 and TX_FULL would read 1.
def to_engine_1(clear):
    return (("PUT", 0xA5), ("GET", clear), ("WP", 5), ("RP", 5), ("BEGIN", clear), ("END", 7), ("ROUTE", isa.route(record=0)), ("PC", clear))


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_mem_frame_changes_nothing_of_the_engine_it_names(dut):
    """Eight MEM frames with eng = 1, one of each reg, to engine 1 stopped and
    eight to it running: the stopped engine's pads stay still, the running
    engine's output keeps toggling on its ticks, and after the next start the
    program, the tick and both FIFOs are as before. Only the memory took
    them: a byte went in and came out, twice. Until the frame memory command
    7 was reserved, and reserved_host_commands_change_nothing of
    test_promises_chip.py held this with four frames of command 7; its
    program and its helpers are used here."""
    div, eng = 25, 1
    host, pins = await boot(dut, IGNORED, eng=eng, CLKDIV=div)
    await host.cfg("PTR", 5, eng)
    z = await ctrl(host, pins, RUN_CLR, eng)

    await ClockCycles(dut.clk, 5)                        # stopped half way between tick 16 and tick 17
    zs = await ctrl(host, pins, 0, eng)
    planned("from the start to the stop", zs - z, 412)
    for reg, data in to_engine_1(RUN_CLR):
        await mem(host, reg, data, eng, f"a {reg} frame to engine 1, stopped")
    await status(host, "engine 1 after eight MEM frames, stopped", eng, RX_VALID | TX_EMPTY, 0x21)
    z2 = await ctrl(host, pins, RUN_CLR, eng)
    await pads(dut, pins, "engine 1 before the stop", z, loop_changes(6, 16), end=zs, div=div)
    await pads(dut, pins, "engine 1 stopped, during eight MEM frames", zs, [], end=z2, spec=SPEC)

    await mem(host, "ROUTE", 0, eng)
    for reg, data in to_engine_1(isa.CTRL_CLR):
        await mem(host, reg, data, eng, f"a {reg} frame to engine 1, running")
    await status(host, "engine 1 after eight MEM frames, running", eng, RX_VALID | RUNNING | TX_EMPTY, 0x21)
    last = (pins.n - 2 - z2) // div
    n = await pads(dut, pins, "engine 1 started again, during eight MEM frames", z2, loop_changes(6, last),
                   end=z2 + last * div + 1, div=div, spec=SPEC)
    await mem(host, "ROUTE", 0, eng)
    await pointers(host, "after two PUT and two GET frames among the sixteen", 2, 2)
    dut._log.info(f"16 MEM frames to engine 1 changed no status and none of {n} pad changes")


# ---- 5. the program counter

@cocotb.test(timeout_time=2, timeout_unit="ms")
async def the_pc_frame_returns_the_status_and_the_program_counter(dut):
    """PC is the address of the word the engine executes next: its own
    address while an instruction stalls, the next address while a delay
    runs, START after a CLR, any of the 256 words. The first byte is the
    engine's status as in every frame. The frame changes nothing."""
    host, pins = await up(dut)
    await host.load(asm.assemble("NOP\nNOP\nNOP\nWAIT PIN 2, 1\nSETP PIN 0, 1\nhang: JMP hang"), eng=2)
    await host.cfg("CTRL", RUN_CLR, 2)
    await expect(host, "engine 2 stalled in the WAIT at word 3", "PC", (RUNNING | STALLED | TX_EMPTY) << 8 | 3, eng=2)
    await expect(host, "engine 0, never started", "PC", TX_EMPTY << 8, eng=0)
    host.pin(2, 1)
    await expect(host, "engine 2 at its JMP at word 5", "PC", (RUNNING | TX_EMPTY) << 8 | 5, data=0xFFFF, eng=2)

    await host.load(asm.assemble("NOP [15]\nhang: JMP hang"), eng=1, CLKDIV=400)
    await host.cfg("START", isa.start_value(0, 200), 1)
    await host.cfg("CTRL", RUN_CLR, 1)
    await host.idle(450)                                 # the NOP has completed, and its delay runs for 6,000 clocks
    await expect(host, "engine 1 in the delay of the NOP at word 0", "PC", (RUNNING | TX_EMPTY) << 8 | 1, eng=1)
    await host.cfg("CTRL", 0, 1)
    await host.cfg("START", isa.start_value(0xC9, 200), 1)
    await expect(host, "engine 1 stopped, START written but no CLR", "PC", TX_EMPTY << 8 | 1, eng=1)
    await host.cfg("CTRL", isa.CTRL_CLR, 1)
    await expect(host, "engine 1 after a CLR with START = 201", "PC", TX_EMPTY << 8 | 0xC9, eng=1)
    await pointers(host, "after six PC frames", 0, 0)
    if [w for _, w in pins.changes] != [0x01]:
        fail(f"engine 2 was expected to raise output 0 once; the pads went to {[hex(w) for _, w in pins.changes]}. {SPEC}")


# ---- 6. reset

@cocotb.test(timeout_time=2, timeout_unit="ms")
async def reset_clears_the_registers_and_keeps_the_bytes(dut):
    """Bytes, both pointers, BEGIN, END and ROUTE are written; rst_n is low
    for one clock in the middle of a frame. Afterwards WP and RP are 0 and
    the head is empty; with WP put back the bytes are still there; REPEAT is
    off; and with REPEAT set again the loop is the one byte at address 0, so
    BEGIN and END are 0."""
    host, _ = await up(dut)
    data = [0x31, 0x41, 0x59, 0x26]
    await put(host, data)
    await mem(host, "BEGIN", 1)
    await mem(host, "END", 2)
    await mem(host, "ROUTE", isa.ROUTE_REPEAT)
    await same("before the reset: one byte, then the loop from 1 to 2", await get(host, 4), [0x31, 0x41, 0x59, 0x41])
    host.rst = 90
    await host.xfer(isa.CMD_STATUS)
    await expect(host, "a GET after the reset", "GET", 0)
    await pointers(host, "after the reset", 0, 0)
    await mem(host, "WP", SET | 4)
    await same("the bytes after the reset, REPEAT off", await get(host, 4), data)
    await expect(host, "a GET after the fourth byte", "GET", 0)
    await mem(host, "RP", SET | 0)
    await mem(host, "ROUTE", isa.ROUTE_REPEAT)
    await same("with REPEAT set again and BEGIN and END as reset left them", await get(host, 4), [0x31] * 4)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def a_put_on_the_reset_clock_is_written_at_the_old_wp(dut):
    """The bytes are not reset, and a PUT whose command edge is the first
    edge with rst_n low still writes its byte at the old WP, as a PROG word
    is written; WP is then 0 like every register. Address 600 holds 0x44; a
    PUT of 0x99 with WP = 600 has a reset of one clock on its command's
    clock; afterwards the byte at 600 is 0x99."""
    host, _ = await up(dut)
    await mem(host, "WP", SET | 600)
    await put(host, [0x44])
    await mem(host, "WP", SET | 600)
    await mem(host, "RP", SET | 600)
    host.rst = R24 + 3
    await host.xfer(isa.CMD_MEM, 0, M["PUT"], 0x99)
    await pointers(host, "after a reset on the command clock of a PUT", 0, 0)
    await mem(host, "RP", SET | 600)
    await mem(host, "WP", SET | 601)
    got = await get(host, 1, "the byte at address 600")
    if got != [0x99]:
        fail(f"the byte at address 600 is {got[0]:#04x} after a PUT of 0x99 with a reset on its command clock: "
             f'expected 0x99. {SPEC}, "Reset"')


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def a_reset_at_each_edge_of_a_byte_on_its_way_to_the_head(dut):
    """A PUT into an empty memory writes its byte at the command edge t; the
    macro reads it at t + 1 and it is in the head at t + 2. rst_n is low for
    one clock at t, at t + 1, at t + 2 and at t + 3 in turn. Each time the
    head is empty afterwards and both pointers are 0: a read that was under
    way is dropped, not finished after the reset. And each time the byte is
    in the memory, the first time because a byte that is due at the first
    edge of a reset is still written."""
    host, _ = await up(dut)
    for k in range(4):
        a, byte = 700 + k, 0x50 + k
        what = f"a reset {k} clocks after the command edge of a PUT"
        await mem(host, "WP", SET | a)
        await mem(host, "RP", SET | a)
        host.rst = R24 + 3 + k
        await host.xfer(isa.CMD_MEM, 0, M["PUT"], byte)
        await expect(host, f"{what}: the first frame afterwards, a GET", "GET", 0)
        await pointers(host, what, 0, 0)
        await mem(host, "RP", SET | a)
        await mem(host, "WP", SET | a + 1)
        got = await get(host, 1, f"{what}: the byte at address {a}")
        if got != [byte]:
            fail(f"{what}: the byte at address {a} is {got[0]:#04x}, not the {byte:#04x} of the PUT. {SPEC}, \"Reset\"")


# ---- the RP write that counts from WP, and a loop right behind WP

def stream(a, b):
    """Bytes number a to b - 1 of what FREE pushes."""
    return [255 - k % 256 for k in range(a, b)]


async def recorded(host, start):
    """Stops engine 1 and RECORD -> (WP, the bytes recorded since WP was start)."""
    await host.cfg("CTRL", 0, 1)
    await host.idle(8)
    await mem(host, "ROUTE", 0)
    wp = await mem(host, "WP")
    return wp, (wp - start) % N


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def an_rp_write_that_counts_from_wp_gives_the_last_bytes_of_a_partly_filled_memory(dut):
    """RP <= WP + data[12:0] with bits 15 and 14: the number 8192 - 7 leaves
    the 7 bytes before WP, and 0 leaves the memory empty. With bit 14 clear
    the frame writes data[12:0] as before, bit 13 ignored."""
    host, _ = await up(dut)
    await host.load(asm.assemble(FREE), eng=1)
    await mem(host, "ROUTE", isa.route(record=1))
    await host.cfg("CTRL", RUN_CLR, 1)
    await host.idle(600)
    wp, count = await recorded(host, 0)
    if not 150 < count < 700:
        fail(f"{count} bytes were recorded in about 800 clocks: expected one every third clock. {SPEC}")
    await expect(host, "the reply of the RP write that counts from WP", "RP", 0, data=SET | FROM_WP | (N - 7))
    await pointers(host, "after RP <= WP + 8192 - 7", wp, wp - 7)
    await same("the 7 bytes before WP", await get(host, 7), stream(count - 7, count))
    await expect(host, "a GET after the last byte", "GET", 0)
    await mem(host, "RP", SET | FROM_WP | 0x2000 | (N - 3))       # bit 13 is ignored here as well
    await pointers(host, "after RP <= WP + 8192 - 3 with bit 13 set", wp, wp - 3)
    await host.idle(4)                                           # a byte is in the head
    await mem(host, "RP", SET | FROM_WP | 0)
    await pointers(host, "after RP <= WP + 0", wp, wp)
    await expect(host, "a GET from the memory that the number 0 emptied", "GET", 0)
    await mem(host, "WP", SET | wp - 10)                         # so that the byte at WP + 1 is one that was written
    await mem(host, "RP", SET | FROM_WP | 1)
    await pointers(host, "after RP <= WP + 1", wp - 10, wp - 9)
    r = await mem(host, "PUT", 0xEE)
    if not r >> 8 & FULL:
        fail(f"a PUT after RP <= WP + 1 was accepted (reply {r:#06x}): the number 1 leaves the memory full. {SPEC}")
    await mem(host, "RP", SET | 0x2000 | 5)
    await pointers(host, "after an RP write of 5 with bit 14 clear and bit 13 set", wp - 10, 5)
    await same("bytes 5 to 8", await get(host, 4), stream(5, 9))


async def from_wp_while_recording(dut, off, back=24):
    """One run: RECORD writes a byte every third clock from address 8136 on,
    and off clocks into it an RP frame asks for the last `back` bytes.
    -> the bytes from RP to WP when RECORD is stopped, and the number of
    bytes that lay below WP at the frame's command edge, which RP tells:
    RECORD does not move it."""
    host, _ = await up(dut)
    await host.load(asm.assemble(FREE), eng=1)
    start = N - 56
    await mem(host, "WP", SET | start)
    await mem(host, "RP", SET | start)
    await mem(host, "ROUTE", isa.route(record=1))
    await host.cfg("CTRL", RUN_CLR, 1)
    await host.idle(off)
    await mem(host, "RP", SET | FROM_WP | (N - back))
    wp, count = await recorded(host, start)
    rp = await mem(host, "RP")
    held = (wp - rp) % N
    if not rp > wp or not back <= held <= back + 160:
        fail(f"offset {off}: WP is {wp} and RP {rp} after {count} recorded bytes, so {held} bytes lie from RP to WP: "
             f"expected RP below address 0, and the {back} of the frame plus what was recorded after it. {SPEC}")
    await same(f"offset {off}: the bytes from RP to WP, across address 8191", await get(host, held),
               stream(count - held, count))
    await expect(host, f"offset {off}: a GET after the last byte", "GET", 0)
    return held, (rp + back - start) % N


@cocotb.test(timeout_time=12, timeout_unit="ms")
async def an_rp_write_that_counts_from_wp_while_record_writes_and_across_address_0(dut):
    """The frame comes while RECORD writes a byte every third clock, at six
    offsets, so its command edge is an edge with a written byte, the edge
    before one and the edge after one, twice each. WP has gone round
    address 0 and RP lands below it. Each time the bytes from RP to WP are
    the last ones recorded, with none missing and none too many. And RP
    follows WP: a frame that comes three clocks later finds one byte more
    below WP and leaves RP one address higher, which a chip that takes the
    number as an address does not do. Which of two neighbouring edges the
    written byte belongs to is not decided here: the chip proof
    (F11_rp_from_wp), the random chip test and the tests from the spec
    alone hold that."""
    seen, below = [], []
    for off in range(6):
        held, n = await from_wp_while_recording(dut, off)
        seen.append(held)
        below.append(n)
    dut._log.info(f"by offset: bytes from RP to WP at the end {seen}, bytes below WP at the command edge {below}")
    if below[3:] != [n + 1 for n in below[:3]] or not below[0] <= below[1] <= below[2] <= below[0] + 1:
        fail(f"the bytes below WP at the command edge, as RP tells them, are {below} for the six offsets: expected one "
             f"more for every three clocks, since RECORD writes a byte every third clock. {SPEC}")


@cocotb.test(timeout_time=6, timeout_unit="ms")
async def a_loop_right_behind_wp_refuses_every_write_and_plays_on(dut):
    """While REPEAT is 1 and BEGIN is WP + 1: FULL reads 1, no PUT is
    accepted at any phase of the loop, RECORD moves no byte, and the loop
    goes on with the right bytes. When BEGIN moves away, writing goes on."""
    host, pins = await up(dut)
    data = [0x10 + 0x11 * k for k in range(12)]
    await put(host, data)
    await mem(host, "BEGIN", 3)
    await mem(host, "END", 9)
    await mem(host, "WP", SET | 2)                       # WP + 1 is BEGIN
    await mem(host, "RP", SET | 3)
    r = await mem(host, "PUT", 0xEE)                     # REPEAT is still 0, and RP = WP + 1: full as always
    if not r >> 8 & FULL:
        fail(f"a PUT with WP + 1 = RP was accepted: reply {r:#06x}. {SPEC}")
    await mem(host, "RP", SET | 6)
    await host.load(asm.assemble(SHOW), eng=2, SHIFT=OUT_RIGHT, CLKDIV=5)
    await host.load(asm.assemble(FREE), eng=1)
    await host.cfg("CTRL", RUN_CLR, 2)
    k = len(pins.changes)
    await mem(host, "ROUTE", isa.route(feed=2, repeat=True))
    for n in range(40):                                  # PUTs at many phases of the loop
        r = await mem(host, "PUT", 0xEE)
        if not r >> 8 & FULL:
            fail(f"PUT number {n + 1} with a loop right behind WP was accepted: reply {r:#06x}. {SPEC}, "
                 f"\"A loop right behind WP\"")
        await host.idle(n % 7)
    await expect(host, "WP after 40 refused PUTs", "WP", 2)
    await mem(host, "ROUTE", isa.route(record=1, feed=2, repeat=True))
    await host.cfg("CTRL", RUN_CLR, 1)                   # engine 1 pushes, and RECORD has nowhere to write
    await host.idle(400)
    await expect(host, "WP while RECORD is on with a loop right behind WP", "WP", 2)
    seen = [v for _, v in uio(pins, k)]
    want = (data[6:10] + data[3:10] * 400)[:len(seen)]
    if len(seen) < 300 or seen != want:
        bad = next((i for i, (a, b) in enumerate(zip(seen, want)) if a != b), len(seen))
        fail(f"the loop from 3 to 9 showed {len(seen)} bytes and differs at number {bad}: "
             f"{bytes(seen[bad:bad + 10]).hex(' ')}, expected {bytes(want[bad:bad + 10]).hex(' ')}. {SPEC}")
    await mem(host, "BEGIN", 4)                          # the loop moves off by one: room for one byte
    await host.idle(60)
    wp = await mem(host, "WP")
    if wp != 3:
        fail(f"WP is {wp} after BEGIN went from 3 to 4 with RECORD on: expected 3, one byte written and then "
             f"the loop is right behind WP again. {SPEC}")
    await mem(host, "ROUTE", isa.route(feed=2, repeat=True))
    await mem(host, "BEGIN", 6)
    r = await mem(host, "PUT", 0x77)
    if r >> 8 & FULL:
        fail(f"a PUT with BEGIN at WP + 3 was refused: reply {r:#06x}. {SPEC}")
    await expect(host, "WP after that PUT", "WP", 4)
    await mem(host, "BEGIN", 5)
    await mem(host, "ROUTE", isa.route(feed=2))          # REPEAT off with BEGIN at WP + 1: nothing is refused
    r = await mem(host, "PUT", 0x78)
    if r >> 8 & FULL:
        fail(f"a PUT with BEGIN at WP + 1 and REPEAT 0 was refused: reply {r:#06x}. {SPEC}")
    await expect(host, "WP after the PUT with REPEAT 0", "WP", 5)
