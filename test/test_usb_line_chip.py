"""The line unit on the chip, through its pins: docs/isa-v1.md, "Line unit".
Written by Claude; see docs/ai-use.md.

Every test here uses the pins alone, so all of them run on the gate-level
netlist too.

What each test leans on that is not the model: the far end of the cable is
mockingbird/usbline.py, which makes the levels of a packet by the rules of
the standard and reads them back, and does not use the model. The packets
and their CRCs are those of mockingbird/usb.py, which tests/test_usb.py
holds to known packets. What the chip received is compared with the bytes
the test put on the line, what it sent is read off pads 8 and 9 by the
listener, and times are counted in clocks between edges on those pads
against the standard's numbers as tests/test_usb_line.py states them
(the end of a packet 160 to 175 ns at full speed and 1.25 to 1.50 us at
low speed, an answer 2 to 6.5 bit times after the packet before it). The
simulation's clock is 20 ns, so a bit of 4 clocks stands for the chip at
48 MHz and one of 5 clocks for 60 MHz: the unit counts clocks, not ns.
The CRC of the CRCB test is computed here, step by step.

What this does not show: the pads' drivers and a real cable, the pull-up
that tells a host the speed, the bus reset, and anything a host or a hub
does. The three programs are test programs, not device programs.

Run from test/:   make COCOTB_TEST_MODULES=test_usb_line_chip
"""
from collections import deque

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge

from test import reset                              # test.py also puts the repo root on sys.path
from test_reach_chip import RUN_CLR, Pins, fail
from mockingbird import asm, isa, usb, usbline

RUN = isa.CTRL_RUN
SPEC = 'docs/isa-v1.md, "Line unit"'
ON, LOW = isa.LINE_ON, isa.LINE_LOW
# name: INC, MOD, clocks in a bit, low speed, ns a clock of the chip this stands for
SPEEDS = {"full speed, 4 clocks a bit": (1, 4, 4.0, False, 1e3 / 48), "full speed, 5 clocks a bit": (1, 5, 5.0, False, 1e3 / 60),
          "low speed, 33 1/3 clocks a bit": (3, 100, 100 / 3, True, 20.0)}
FULL4, FULL5, LOW33 = SPEEDS
EOP_NS = {False: (160, 175), True: (1250, 1500)}
GET_DESCRIPTOR = usb.data("DATA0", [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x12, 0x00])
PACKETS = [usb.handshake("ACK"), usb.data("DATA1", [0xFF] * 8), usb.data("DATA0", [0x00] * 8), usb.token("OUT", 0x7E, 1),
           usb.token("SETUP", 0, 0), GET_DESCRIPTOR, usb.data("DATA0", [0xCF, 0xF9]), usb.data("DATA1"),
           [0x80, 0x1F, 0xFC]]          # no packet of the standard: a stuffed 0 after the SYNC's 1 and five more, and one after the last bit

RECORD = """
.cfg SHIFT 3
.cfg CLKDIV 1
loop: RECV end          ; a byte: to the host. The end of a packet: a pulse on output 0
      PUSH NOBLOCK
      JMP loop
end:  SETP PIN 0, 1
      SETP PIN 0, 0
      JMP loop
"""
SENDER = """
.cfg SHIFT 3
.cfg CLKDIV 1
loop: PULL              ; the number of bytes of a packet, less one, then the bytes
      MOV X, OSR
next: PULL
      SEND
      JMP X--, next
      JMP loop
"""
ACKER = """
.cfg SHIFT 3
.cfg CLKDIV 1
.cfg POLY 0xA001
idle:  RECV idle        ; the PID of a packet
       MOV Y, ISR
       SET X, 0x3C
       MOV X, ~X        ; 0xC3, DATA0
       JMPF X!=Y, skip
       CRC ONES
body:  RECV check       ; the bytes after it, to the host and through the CRC
       CRCB ISR
       PUSH NOBLOCK
       JMPF body
check: MOV Y, CRCL      ; a right CRC16 leaves 0xB001 in the register
       SET X, 1
       JMPF X!=Y, idle
       MOV Y, CRCH
       SET X, 0x4F
       MOV X, ~X        ; 0xB0
       JMPF X!=Y, idle
       SET X, 1
       MOV OSR, ::X     ; 0x80, the SYNC
{wait}       SEND
       SET X, 0x2D
       MOV OSR, ~X      ; 0xD2, ACK
       SEND
       JMPF idle
skip:  RECV idle        ; another packet: let it pass
       JMPF skip
"""
# The unit sets its flag for the end of a packet in the middle of the first bit that both lines are low. At 33
# clocks a bit the program is through its check long before the host's end is over, so it counts 100 ticks more.
TURN = "       SET Y, 100\nturn:  JMP Y--, turn\n"


class Cable:
    """The two lines, clock for clock, read and driven at the falling edge
    as test.sample() reads. .dp and .dn are the cable: the chip's levels
    while it enables pads 8 and 9, else the far end's, which is idle
    unless play() has queued a packet. The cable goes to uio_in[1:0], so
    the chip hears what it sends itself, as it does on real pads. .oe is
    1 for a clock in which the chip had the pads. The chip has both pads
    or neither."""

    def __init__(self, dut, low=False):
        self.dut, self.low, self.j = dut, low, usbline.j_level(low)
        self.queue, self.far = deque(), self.j
        self.dp, self.dn, self.oe = [], [], []
        dut.uio_in.value = int(dut.uio_in.value) & ~3 | self.j[0] | self.j[1] << 1
        cocotb.start_soon(self._run())

    async def _run(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.clk)
            oe, out = int(dut.uio_oe.value) & 3, int(dut.uio_out.value) & 3
            if oe not in (0, 3):
                fail(f"at clock {len(self.oe)} the directions of pads 9 and 8 are {oe:02b}: the unit has both pads or neither, "
                     f"and no test here sets them by a program. {SPEC}")
            self.oe.append(oe & 1)
            self.dp.append(out & 1 if oe else self.far[0])
            self.dn.append(out >> 1 if oe else self.far[1])
            self.far = self.queue.popleft() if self.queue else self.j
            dp, dn = (self.dp[-1], self.dn[-1]) if oe else self.far
            dut.uio_in.value = int(dut.uio_in.value) & ~3 | dp | dn << 1

    async def play(self, packets, per, tail=8, **kw):
        """The far end sends these packets; returns `tail` bit times after the last."""
        dp, dn = usbline.wave(packets, per, self.low, tail=tail, **kw)
        self.queue.extend(zip(dp, dn))
        await ClockCycles(self.dut.clk, len(dp) + 2)

    def read(self, per, since=0):
        return usbline.read(self.dp[since:], self.dn[since:], per, self.low)


async def unit(dut, text, speed, cfg=ON, eng=0, start=True):
    """Reset, the unit set for that speed (a name of SPEEDS or such a row),
    the program loaded on an engine and started. -> (host, pins, cable)"""
    inc, mod, per, low, _ = SPEEDS[speed] if speed in SPEEDS else speed
    host = await reset(dut)
    cable = Cable(dut, low)
    pins = Pins(dut)
    await host.load(asm.assemble(text), eng=eng)
    await host.cfg("LINEDIV", isa.linediv(inc, mod))
    await host.cfg("LINECFG", cfg | (LOW if low else 0))
    if start:
        await host.cfg("CTRL", RUN_CLR, eng=eng)
    return host, pins, cable


async def popped(host, eng=0):
    """Every byte of the RX FIFO. No test here fills it more than once, so a
    fifth FIFO's worth of bytes is an engine that pushes without end."""
    out = []
    while (b := await host.pop(eng)) is not None:
        out.append(b)
        if len(out) > 5 * isa.FIFO_DEPTH:
            fail(f"engine {eng} has given {len(out)} bytes and goes on: it pushes without end. Its program pushes once for each "
                 f"RECV that completes, so RECV completes while no byte waits (on an RTL without the three instructions "
                 f"opcode 11 is a NOP). {SPEC}")
    return out


def pulses(pins, k=0):
    """Rising edges of output 0 since the recorder had k changes."""
    bits = [w & 1 for _, w in pins.changes[k:]]
    return sum(1 for a, b in zip([0] + bits, bits) if b and not a)


def hexes(data):
    return bytes(data).hex(" ") or "nothing"


async def send(host, dut, packet, per):
    """SENDER sends one packet: its bytes go into the TX FIFO while the
    engine is stopped, so that no byte comes late."""
    await host.cfg("CTRL", 0)
    for b in [len(packet) - 1] + packet:
        if not await host.push(b):
            fail("the TX FIFO refused a byte of a test packet")
    await host.cfg("CTRL", RUN)
    await ClockCycles(dut.clk, round((len(packet) * 10 + 14) * per) + 30)


# ---- receiving

async def receives(dut, speed):
    _, _, per, low, _ = SPEEDS[speed]
    host, pins, cable = await unit(dut, RECORD, speed)
    for packet in PACKETS:
        k = len(pins.changes)
        await cable.play([packet], per)
        got, ends = await popped(host), pulses(pins, k)
        if got != packet[1:] or ends != 1:
            fail(f"{speed}: the far end sent {hexes(packet)}. After the SYNC the engine got {hexes(got)} with RECV and "
                 f"{ends} ends of a packet; it is owed {hexes(packet[1:])} and one end. {SPEC}")
    k = len(pins.changes)
    row = [PACKETS[3], PACKETS[0], PACKETS[5]]          # three in a row, two bit times apart: 15 bytes for the FIFO
    await cable.play(row, per, gap=2)
    got, want = await popped(host), [b for p in row for b in p[1:]]
    if got != want or pulses(pins, k) != 3:
        fail(f"{speed}: three packets two bit times apart: got {hexes(got)} and {pulses(pins, k)} ends, owed {hexes(want)} "
             f"and three. {SPEC}")
    if any(cable.oe):
        fail(f"{speed}: the chip enabled pads 8 and 9 while it only received. {SPEC}")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def packets_are_received_at_4_clocks_a_bit(dut):
    await receives(dut, FULL4)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def packets_are_received_at_5_clocks_a_bit(dut):
    await receives(dut, FULL5)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def packets_are_received_at_low_speed(dut):
    await receives(dut, LOW33)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def a_seventh_one_ends_the_packet_and_the_next_is_received(dut):
    """0xFF bytes without stuffed bits: the bytes before the fault and one
    end, then the next packet whole. A sender half a percent fast and one
    half a percent slow, twice what the standard allows a full-speed
    sender, are read too."""
    host, pins, cable = await unit(dut, RECORD, FULL4)
    broken = usbline.bit_levels([0x80, 0x4B, 0xFF, 0xFF, 0x12], stuff=False)
    await cable.play([broken, GET_DESCRIPTOR], 4.0, gap=6)
    got = await popped(host)
    if got != [0x4B] + GET_DESCRIPTOR[1:] or pulses(pins) != 2:
        fail(f"a packet with a seventh 1 in a row and a good one after it: got {hexes(got)} and {pulses(pins)} ends, owed "
             f"{hexes([0x4B] + GET_DESCRIPTOR[1:])} and two ends. {SPEC}")
    for per in (4.0 * 0.995, 4.0 * 1.005):
        await cable.play([GET_DESCRIPTOR], per, shift=0.5)
        got = await popped(host)
        if got != GET_DESCRIPTOR[1:]:
            fail(f"a sender whose bit is {per} clocks: got {hexes(got)}, owed {hexes(GET_DESCRIPTOR[1:])}. {SPEC}")


# just inside what tests/test_usb_line.py measures on the model and holds from both sides: percent of a bit, fast and slow
ENDS = {FULL4: (-3.0, 6.5), FULL5: (-5.0, 5.0), LOW33: (-6.0, 6.5)}


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def a_sender_near_the_ends_of_what_the_unit_reads(dut):
    """A sender whose bit is as short or as long as the unit still reads,
    by the model: twelve to twenty times what the standard allows a
    sender. The packet has six 1s in a row three times over, the longest
    the line goes without an edge. Where in a bit the unit looks decides
    this."""
    packet = usb.data("DATA1", [0xFF] * 3)
    for speed, ends in ENDS.items():
        _, _, per, _, _ = SPEEDS[speed]
        host, pins, cable = await unit(dut, RECORD, speed)
        for pct in ends:
            for shift in (0.0, 0.5):
                await cable.play([packet], per * (1 + pct / 100), shift=shift)
                got = await popped(host)
                if got != packet[1:]:
                    fail(f"{speed}: a sender whose bit is {pct} percent off: got {hexes(got)}, owed "
                         f"{hexes(packet[1:])}. {SPEC}, \"The bit clock\" and \"Receiving\"")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def three_0_bits_and_a_1_are_a_sync_and_two_are_not(dut):
    """The first four bit times of a SYNC left idle, as a hub may do: the
    packet is received. With five left idle there is no packet: no byte
    and no end. Then the 0 bit that the J after an end is for the unit."""
    host, pins, cable = await unit(dut, RECORD, FULL4)
    whole = usbline.bit_levels([0x80, 0xA5, 0x3C], False)
    for cut, want, ends in ((4, [0xA5, 0x3C], 1), (5, [], 0)):
        k = len(pins.changes)
        await cable.play([[usbline.j_level(False)] * cut + whole[cut:]], 4.0)
        got = await popped(host)
        if got != want or pulses(pins, k) != ends:
            fail(f"a packet 80 a5 3c with the first {cut} bit times of its SYNC left idle: got {hexes(got)} and "
                 f"{pulses(pins, k)} ends, owed {hexes(want)} and {ends}. {SPEC}, \"Before a packet\"")
    # After both lines low the level is remembered as low, so the J that ends a packet is a 0 bit for the unit. A packet
    # whose last bit left D+ high, its end, and then K, J, J at once: three 0 bits and a 1, and a packet begins.
    FIRST = 0x0D
    j, first = usbline.j_level(False), usbline.bit_levels([0x80, FIRST], False)
    if first[-4] != j:
        fail("the test's own packet does not end with D+ high")
    rest = whole[5:]
    swapped = [(dn, dp) for dp, dn in rest[:-3]] + rest[-3:]
    k = len(pins.changes)
    await cable.play([first + swapped], 4.0)
    got = await popped(host)
    if got != [FIRST, 0xA5, 0x3C] or pulses(pins, k) != 2:
        fail(f"a packet 80 {FIRST:02x}, and straight after the J of its end the levels K, J, J and the bytes a5 3c: got "
             f"{hexes(got)} and {pulses(pins, k)} ends, owed {hexes([FIRST, 0xA5, 0x3C])} and two: after both lines low "
             f"the level is remembered as low, so that J is the first of three 0 bits. {SPEC}, \"Receiving\"")


# clocks both lines are low at a crossing, and high, and clocks the line that rises comes before its place
APART = {FULL4: (2, 1, 2), FULL5: (2, 1, 3), LOW33: (10, 10, 20)}


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def lines_that_cross_apart_and_an_end_of_three_clocks_are_read(dut):
    """The two things the standard says a receiver must do, with every
    edge on a whole clock. Both lines low where J and K follow each other,
    for two clocks of a bit of four or five and ten of 33, is not an end
    and costs no bit; nor does both lines high, for one clock and for ten.
    A line that rises half a bit before its place leaves both lines high
    at a look: the level stays what it was until the other line falls.
    And both lines low for three clocks (18 at low speed) is the end of
    the packet, also a clock before its place and after a level with D+
    low: a line that falls sets the bit clock. tests/test_usb_line.py has
    the same on the model and the ns behind it."""
    for speed in SPEEDS:
        _, _, per, low, _ = SPEEDS[speed]
        (low_for, high_for, early), end = APART[speed], 18 if low else 3
        host, pins, cable = await unit(dut, RECORD, speed)
        for packet in (PACKETS[0], usb.handshake("NAK"), PACKETS[6], usb.data("DATA1", [0xFF] * 3)):
            dp, dn = usbline.wave([packet], per, low)
            lines = {f"both lines low for {low_for} clocks at every crossing": usbline.apart(dp, dn, low_for=low_for),
                     f"both lines high for {high_for} clocks at every crossing": usbline.apart(dp, dn, high_for=high_for),
                     f"the line that rises {early} clocks early at every crossing": usbline.apart(dp, dn, early=early),
                     f"both lines low for {end} clocks as its end": usbline.short_end(dp, dn, end, 0, low),
                     f"both lines low for {end} clocks as its end, a clock early": usbline.short_end(dp, dn, end, 1, low)}
            for what, (a, b) in lines.items():
                k = len(pins.changes)
                cable.queue.extend(zip(a, b))
                await ClockCycles(dut.clk, len(a) + 2)
                got, ends = await popped(host), pulses(pins, k)
                if got != packet[1:] or ends != 1:
                    fail(f"{speed}: the far end sent {hexes(packet)} with {what}. The engine got {hexes(got)} with RECV "
                         f"and {ends} ends of a packet; it is owed {hexes(packet[1:])} and one end. {SPEC}, "
                         f"\"The bit clock\" and \"Receiving\"")
        if any(cable.oe):
            fail(f"{speed}: the chip enabled pads 8 and 9 while it only received. {SPEC}")


# ---- sending

async def sends(dut, speed):
    _, _, per, low, ns = SPEEDS[speed]
    host, pins, cable = await unit(dut, SENDER, speed, start=False)
    for packet in PACKETS:
        since = len(cable.oe)
        await send(host, dut, packet, per)
        got = cable.read(per, since)
        if [g[0] for g in got] != [packet]:
            fail(f"{speed}: the engine sent {hexes(packet)} with SEND and a listener on pads 8 and 9 read "
                 f"{[hexes(g[0]) if g[0] else 'no whole packet' for g in got]}. {SPEC}")
        _, start, edges, eop = got[0]
        off = max(abs((t - start) - round((t - start) / per) * per) for t in edges[:-1])
        if off > 0.67:
            fail(f"{speed}: an edge of {hexes(packet)} is {off:.2f} clocks from a clock of the nominal bit rate that starts "
                 f"at the packet's first edge; the bit clock leaves two thirds of a clock at most. {SPEC}")
        if not EOP_NS[low][0] <= eop * ns <= EOP_NS[low][1]:
            fail(f"{speed}: both lines are low for {eop} clocks at the end of {hexes(packet)}, {eop * ns:.0f} ns; the "
                 f"standard has {EOP_NS[low][0]} to {EOP_NS[low][1]} ns. {SPEC}")
        bits = len(usbline.bit_levels(packet, low)) - 3     # with the stuffed ones, the one after the last bit too
        if abs((edges[-2] - start) - bits * per) > 1:
            fail(f"{speed}: from the first edge of {hexes(packet)} to its end are {edges[-2] - start} clocks; with its "
                 f"stuffed bits the packet has {bits} bit times, {bits * per:.0f} clocks. {SPEC}")
        oe = cable.oe[since:]
        first, last = oe.index(1), len(oe) - oe[::-1].index(1)
        bit = (int(per),) if per == int(per) else (int(per), int(per) + 1)
        if not all(oe[first:last]) or start - first not in bit or last - edges[-1] not in bit:
            fail(f"{speed}: the chip had pads 8 and 9 from {start - first} clocks before the first edge of {hexes(packet)} to "
                 f"{last - edges[-1]} clocks after its end{'' if all(oe[first:last]) else ', with a gap'}; it is owed one bit "
                 f"of idle before and one after, without a gap. {SPEC}")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def packets_are_sent_at_4_clocks_a_bit(dut):
    await sends(dut, FULL4)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def packets_are_sent_at_5_clocks_a_bit(dut):
    await sends(dut, FULL5)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def packets_are_sent_at_low_speed(dut):
    await sends(dut, LOW33)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def setp_under_a_packet_shows_when_the_packet_is_over(dut):
    """The pin registers of pads 8 and 9 are written while the unit has the
    pads: the packet is as it should be, and the levels and directions
    show from the clock at which the unit gives the pads back."""
    text = (".cfg SHIFT 3\n.cfg CLKDIV 1\nSET X, 1\nMOV OSR, ::X\nSEND\nSETP PIN 8, 0\nSETP DIR 8, 1\n"
            "SETP PIN 9, 1\nSETP DIR 9, 1\nstop: JMP stop")
    host, pins, cable = await unit(dut, text, FULL4)
    await ClockCycles(dut.clk, 120)
    got = cable.read(4.0)
    if [g[0] for g in got[:1]] != [[0x80]]:
        fail(f"one SEND of 0x80 with SETP on pins 8 and 9 after it: the listener read {got[:1]}. {SPEC}")
    after = got[0][2][-1] + 4                           # the first clock after the unit's bit of idle
    if not all(cable.oe[after:]) or (cable.dp[after], cable.dn[after]) != (0, 1) or (cable.dp[after - 1], cable.dn[after - 1]) != (1, 0):
        fail(f"after the packet pads 8 and 9 are owed the pin registers, level 0 and 1, both driven, from clock {after}; "
             f"they show {cable.dp[after]} and {cable.dn[after]}, and {cable.dp[after - 1]} and {cable.dn[after - 1]} the "
             f"clock before. {SPEC}")


# ---- a SETUP stage

async def acknowledges(dut, speed):
    _, _, per, low, _ = SPEEDS[speed]
    host, pins, cable = await unit(dut, ACKER.format(wait=TURN if low else ""), speed)
    since = len(cable.oe)
    await cable.play([usb.token("SETUP", 0, 0), GET_DESCRIPTOR], per, tail=40)
    got = cable.read(per, since)
    want = usbline.setup_stage(request=GET_DESCRIPTOR[2:-2])
    if [g[0] for g in got] != want:
        fail(f"{speed}: a SETUP token and its data packet from the far end. The cable is owed those two and an ACK from "
             f"the chip; a listener read {[hexes(g[0]) if g[0] else 'no whole packet' for g in got]}. {SPEC}")
    gap = (got[2][1] - got[1][2][-1]) / per
    if not 2 <= gap <= 6.5:
        fail(f"{speed}: the ACK begins {gap:.2f} bit times after the end of the data packet; the standard has 2 to 6.5. {SPEC}")
    pushed = await popped(host)
    if pushed != GET_DESCRIPTOR[2:]:
        fail(f"{speed}: the program pushed {hexes(pushed)} of the data packet, owed {hexes(GET_DESCRIPTOR[2:])}. {SPEC}")
    since = len(cable.oe)
    await cable.play([usb.token("SETUP", 0, 0), GET_DESCRIPTOR[:-1] + [GET_DESCRIPTOR[-1] ^ 0x10]], per, tail=40)
    if any(cable.oe[since:]):
        fail(f"{speed}: a data packet with one bit of its CRC wrong got an answer. {SPEC}")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def a_data_packet_is_checked_with_crcb_and_acknowledged_at_4_clocks_a_bit(dut):
    await acknowledges(dut, FULL4)


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def a_data_packet_is_checked_with_crcb_and_acknowledged_at_5_clocks_a_bit(dut):
    await acknowledges(dut, FULL5)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def a_data_packet_is_checked_with_crcb_and_acknowledged_at_low_speed(dut):
    await acknowledges(dut, LOW33)


# ---- the registers, and engines without the unit

@cocotb.test(timeout_time=40, timeout_unit="ms")
async def the_unit_is_off_after_reset_and_its_registers_are_engine_0s(dut):
    """LINECFG is 0 after reset: SEND completes and sends nothing, and RECV
    stalls with packets on the line. LINEDIV and LINECFG written to engines
    1 to 3 change nothing. Written to engine 0, the unit works."""
    host = await reset(dut)
    cable, pins = Cable(dut), Pins(dut)
    await host.load(asm.assemble(".cfg SHIFT 3\n.cfg CLKDIV 1\nSET X, 1\nMOV OSR, ::X\nSEND\nSEND\nSETP PIN 0, 1\n"
                                 "RECV e\nstop: JMP stop\ne: SETP PIN 1, 1\nJMP stop"))
    for eng in (0, 1, 2, 3):
        if eng:
            await host.cfg("LINEDIV", isa.linediv(1, 4), eng=eng)
            await host.cfg("LINECFG", ON, eng=eng)
        await host.cfg("CTRL", RUN_CLR)
        await cable.play([usb.handshake("ACK")], 4.0)
        st = await host.status()
        if any(cable.oe) or pins.word & 3 != 1 or not st & isa.ST_STALLED:
            fail(f"LINECFG of engine 0 is 0{f' and engine {eng} was written LINEDIV and LINECFG' if eng else ''}: two SENDs "
                 f"are owed nothing on pads 8 and 9 and a RECV after them stalls with a packet on the line. Outputs 1 and 0 "
                 f"are {pins.word & 3:02b} (owed 01), status {st:#04x}, the pads were enabled for {sum(cable.oe)} clocks. {SPEC}")
        await host.cfg("CTRL", 0)
    await host.cfg("LINEDIV", isa.linediv(1, 4))
    await host.cfg("LINECFG", ON)
    for eng in (1, 2, 3):               # written to another engine after that, another speed and ON = 0 change nothing
        await host.cfg("LINEDIV", isa.linediv(1, 9), eng=eng)
        await host.cfg("LINECFG", 0, eng=eng)
    since = len(cable.oe)
    await host.cfg("CTRL", RUN_CLR)
    await ClockCycles(dut.clk, 100)
    await cable.play([usb.handshake("ACK")], 4.0)
    got = cable.read(4.0, since)
    if [g[0] for g in got] != [[0x80, 0x80], usb.handshake("ACK")] or pins.word & 3 != 1:
        fail(f"LINEDIV and LINECFG written to engine 0: the two SENDs are owed one packet of two bytes, and the RECV takes "
             f"the far end's PID and goes on to the next word. The cable had {[hexes(g[0]) if g[0] else 'no whole packet' for g in got]}, "
             f"outputs 1 and 0 are {pins.word & 3:02b}. {SPEC}")
    await host.cfg("CTRL", RUN_CLR)                     # the RECV again, after a CLR: it takes the end that waits
    await ClockCycles(dut.clk, 200)
    if pins.word & 3 != 3:
        fail(f"a CLR of engine 0 leaves the unit as it is: the end of a packet that waited is owed to the RECV after "
             f"the CLR, which jumps to the word that raises output 1. Outputs 1 and 0 are {pins.word & 3:02b}. {SPEC}")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def engines_1_to_3_have_no_unit(dut):
    """With the unit on and packets on the line: SEND on another engine
    completes and sends nothing, RECV stalls for good."""
    for eng in (1, 2, 3):
        host, pins, cable = await unit(dut, ".cfg CLKDIV 1\nSEND\nSEND\nSETP PIN 2, 1\nRECV e\ne: SETP PIN 3, 1\nstop: JMP stop",
                                       FULL4, eng=eng)
        await cable.play([GET_DESCRIPTOR, usb.handshake("ACK")], 4.0)
        st = await host.status(eng)
        if any(cable.oe) or pins.word >> 2 & 3 != 1 or not st & isa.ST_STALLED:
            fail(f"engine {eng}: outputs 3 and 2 are {pins.word >> 2 & 3:02b} (owed 01: both SENDs completed, the RECV did not), "
                 f"status {st:#04x} (owed STALLED), pads 8 and 9 were enabled for {sum(cable.oe)} clocks (owed none). {SPEC}")
        await host.load(asm.assemble(RECORD))           # engine 0 beside it has the unit, and had the packets
        await host.cfg("CTRL", RUN_CLR)
        await ClockCycles(dut.clk, 60)
        got = await popped(host)
        if got != [usb.pid("ACK")] or pulses(pins) != 1:
            fail(f"engine 0, started after two packets went by: it is owed the last byte that arrived, the ACK's PID, and "
                 f"one end. It got {hexes(got)} and {pulses(pins)} ends. {SPEC}")


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def on_0_holds_the_unit_in_its_reset_state(dut):
    """ON written to 0 in the middle of a packet the unit sends: the pads
    are free before the frame after it has ended and stay free, and the
    bytes the program still sends are lost. With ON 0 a packet from the far
    end leaves nothing. A byte and an end that waited are gone after ON
    was 0, and with ON 1 again the unit receives and sends."""
    _, _, per, low, _ = SPEEDS[LOW33]
    host, pins, cable = await unit(dut, SENDER, LOW33, start=False)
    await host.cfg("CTRL", 0)
    packet = usb.data("DATA0", list(range(1, 12)))
    for b in [len(packet) - 1] + packet:
        await host.push(b)
    await host.cfg("CTRL", RUN)                         # 14 bytes at 267 clocks or more each
    await ClockCycles(dut.clk, 300)
    if not cable.oe[-1]:
        fail(f"the unit is not sending 300 clocks after the start of a packet of 14 bytes at low speed. {SPEC}")
    await host.cfg("LINECFG", LOW)
    since = len(cable.oe)
    await ClockCycles(dut.clk, 3000)
    st = await host.status()
    if any(cable.oe[since:]) or not st & isa.ST_TX_EMPTY:
        fail(f"ON was written to 0 while the unit sent: pads 8 and 9 are owed free from the end of that frame on, and the "
             f"program's other SENDs complete with nothing sent, so TX is empty. The pads were enabled for "
             f"{sum(cable.oe[since:])} clocks after it and the status is {st:#04x}. {SPEC}")
    # ---- a stopped RECORD: a byte and an end wait in the unit, and ON = 0 takes them
    await host.cfg("CTRL", 0)
    await host.load(asm.assemble(RECORD))
    await host.cfg("LINECFG", ON | LOW)
    await cable.play([usb.handshake("NAK")], per)
    await host.cfg("LINECFG", LOW)
    await cable.play([usb.handshake("STALL")], per)     # with ON 0: leaves nothing
    await host.cfg("LINECFG", ON | LOW)
    k = len(pins.changes)
    await host.cfg("CTRL", RUN_CLR)
    await ClockCycles(dut.clk, 200)
    st, got = await host.status(), await popped(host)
    if got or pulses(pins, k) or not st & isa.ST_STALLED:
        fail(f"a byte and an end waited in the unit, then ON was 0, a packet went by, and ON is 1 again: a RECV is owed "
             f"a stall. The engine got {hexes(got)} and {pulses(pins, k)} ends, status {st:#04x}. {SPEC}")
    await cable.play([GET_DESCRIPTOR], per)
    got = await popped(host)
    if got != GET_DESCRIPTOR[1:] or pulses(pins, k) != 1:
        fail(f"with ON 1 again a packet is owed to the engine whole: got {hexes(got)} and {pulses(pins, k)} ends. {SPEC}")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def on_0_forgets_the_level_and_both_lines_high_keeps_it(dut):
    """With ON = 0 the level counts as 0, whatever the line was, and at an
    edge with both lines high it stays what it was. Here the line idles
    with D+ high, ON goes to 0, both lines go high, and ON comes back under
    that: the unit reads 1 bits while both are high. The J behind them is
    then the first of three 0 bits: J, K, J and a 1 begin a packet. A level
    left high through ON = 0, or one that follows D+ with both lines high,
    reads that J as a 1 and finds no packet."""
    host, pins, cable = await unit(dut, RECORD, FULL4)
    await ClockCycles(dut.clk, 40)                      # idle with ON 1: the level is high
    await host.cfg("LINECFG", 0)
    whole = usbline.bit_levels([0x80, 0xA5, 0x3C], False)
    rest = whole[5:]                                    # J, K, K and the two bytes: with K and J changed over, K, J, J
    swapped = [(dn, dp) for dp, dn in rest[:-3]] + rest[-3:]
    dp, dn = usbline.wave([[usbline.j_level(False)] + swapped], 4.0, False, lead=0)
    both = 3000                                         # clocks both lines are high, the write of ON = 1 among them
    k, at = len(pins.changes), len(cable.oe)
    cable.queue.extend([(1, 1)] * both + list(zip(dp, dn)))
    await host.cfg("LINECFG", ON)
    if len(cable.oe) - at > both - 40:
        fail(f"the test's own timing: the write of ON = 1 took {len(cable.oe) - at} clocks, and both lines are high for {both}")
    await ClockCycles(dut.clk, both + len(dp) + 2)
    got = await popped(host)
    if got != [0xA5, 0x3C] or pulses(pins, k) != 1:
        fail(f"D+ high with ON 1, then ON = 0, both lines high, ON = 1 under that, and then J, K, J, J and the bytes a5 3c: "
             f"got {hexes(got)} and {pulses(pins, k)} ends, owed a5 3c and one. With ON = 0 the level counts as 0, and it "
             f"stays that while both lines are high, so the J is the first of three 0 bits. {SPEC}, \"ON = 0\" and "
             f"\"The level\"")


WIDE = (2, 255, 127.5, False, 20.0)                     # INC, MOD: the phase comes to 254, and 254 + 2 needs a ninth bit


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def the_sum_of_the_phase_and_inc_has_nine_bits(dut):
    """LINEDIV with INC 2 and MOD 255 is a bit of 127 and 128 clocks in
    turn. The phase comes to 254 there, and 254 + 2 is MOD or more only in
    a sum of nine bits. Packets are received and sent at that length."""
    per = WIDE[2]
    host, pins, cable = await unit(dut, RECORD, WIDE)
    for packet in (PACKETS[0], PACKETS[6]):
        k = len(pins.changes)
        await cable.play([packet], per)
        got, ends = await popped(host), pulses(pins, k)
        if got != packet[1:] or ends != 1:
            fail(f"INC 2, MOD 255, a bit of 127.5 clocks: the far end sent {hexes(packet)}. The engine got {hexes(got)} with "
                 f"RECV and {ends} ends of a packet; it is owed {hexes(packet[1:])} and one end. {SPEC}, \"The bit clock\": "
                 f"the sum of the phase and INC has nine bits")
    host, pins, cable = await unit(dut, SENDER, WIDE, start=False)
    for packet in (PACKETS[0], PACKETS[6]):
        since = len(cable.oe)
        await send(host, dut, packet, per)
        got = [g[0] for g in cable.read(per, since)]
        if got != [packet]:
            fail(f"INC 2, MOD 255, a bit of 127.5 clocks: the engine sent {hexes(packet)} with SEND and a listener on pads 8 "
                 f"and 9 read {[hexes(g) if g else 'no whole packet' for g in got]}. {SPEC}, \"The bit clock\": the sum of "
                 f"the phase and INC has nine bits")


FAST = (129, 255, 2.0, False, 20.0)                     # INC, MOD: half of MOD and INC are 127 + 129, which needs a ninth bit


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def half_of_mod_and_inc_have_a_sum_of_nine_bits(dut):
    """LINEDIV with INC 129 and MOD 255. The middle of a bit is the edge at
    which the phase is at least 127, half of MOD, and less than 127 + 129.
    That sum is 256 and needs a ninth bit: cut to eight it is 0, and no
    edge is ever the middle of a bit. By the rules a line that falls makes
    the phase 0, the edge after it has 129 and is a middle, and so is
    every second edge from there while lines fall now and then. So a
    sender with a bit of two clocks is read whole."""
    host, pins, cable = await unit(dut, RECORD, FAST)
    for packet in (PACKETS[0], [0x80, 0xA5, 0x3C, 0x00]):
        k = len(pins.changes)
        await cable.play([packet], FAST[2])
        got, ends = await popped(host), pulses(pins, k)
        if got != packet[1:] or ends != 1:
            fail(f"INC 129, MOD 255, and a far end with a bit of two clocks: it sent {hexes(packet)}. The engine got "
                 f"{hexes(got)} with RECV and {ends} ends of a packet; it is owed {hexes(packet[1:])} and one end. {SPEC}, "
                 f"\"The middle of a bit\": half of MOD plus INC is 256 here, a sum of nine bits")


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def on_0_makes_the_phase_0_as_a_reset_does(dut):
    """With ON = 0 the unit is in its reset state, the phase too. What
    shows it: a packet whose SYNC is cut to three 0 bits and a 1 (K, J, K,
    K) is found only if the unit has looked at the idle line once before
    the first K, because the level counts as 0 after ON = 0 and a first
    look at K reads a 1. The first look after ON = 1 comes where the phase
    says, so whether the packet is found depends on how many clocks after
    the write of ON = 1 the line falls, and on nothing else. First a chip
    straight out of reset: the fewest clocks at which the packet is found.
    Then a chip that has been on, with ON written to 0 at each of four
    clocks in a row, so that the phase stood at each of its four values
    when it was stopped: the same number is owed every time."""
    want = [0xFF, 0xFF]                                 # no two 0 bits in a row: nothing in it passes for a SYNC
    whole = usbline.bit_levels([0x80] + want, False)
    dp, dn = usbline.wave([[usbline.j_level(False)] * 4 + whole[4:]], 4.0, False, lead=0)

    async def found(host, pins, cable, s):
        """ON = 1 written with the first K `s` clocks behind the call -> is the packet found?"""
        k = len(pins.changes)
        cable.queue.extend([usbline.j_level(False)] * s + list(zip(dp, dn)))
        await host.cfg("LINECFG", ON)
        await ClockCycles(dut.clk, max(0, s - frame) + len(dp) + 2)
        got, ends = await popped(host), pulses(pins, k)
        if (got, ends) not in ((want, 1), ([], 0)):
            fail(f"ON = 1 and a packet ff ff whose SYNC is cut to three 0 bits and a 1: the engine got {hexes(got)} and "
                 f"{ends} ends. Owed are the two bytes and one end, or nothing. {SPEC}")
        return bool(got)

    async def fresh(s):
        host, pins, cable = await unit(dut, RECORD, FULL4, cfg=0)
        return await found(host, pins, cable, s)

    host, pins, cable = await unit(dut, RECORD, FULL4, cfg=0)
    at = len(cable.oe)
    await host.cfg("LINECFG", 0)
    frame = len(cable.oe) - at                          # the clocks of one frame of the host
    lo, hi = frame - 60, frame + 8
    if await fresh(lo) or not await fresh(hi):
        fail(f"the test's own numbers do not fit: after a reset the packet is owed found with its first K {hi} clocks behind "
             f"the write of ON = 1 and not with {lo}")
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (lo, mid) if await fresh(mid) else (mid, hi)
    first = hi                                          # out of reset: found from this many clocks on
    host, pins, cable = await unit(dut, RECORD, FULL4)
    for s in (first - 2, first - 1, first, first + 1):
        for d in range(4):
            await cable.play([usb.handshake("NAK")], 4.0)       # the line falls: the phase counts from here
            await popped(host)
            await ClockCycles(dut.clk, 40 + d)
            await host.cfg("LINECFG", 0)
            if await found(host, pins, cable, s) != (s >= first):
                fail(f"a chip out of reset finds the packet when its first K comes {first} clocks or more behind the write of "
                     f"ON = 1, and not before. A chip that was on, and got ON = 0 written {40 + d} clocks after a packet, "
                     f"{'did not find' if s >= first else 'found'} it with {s} clocks. With ON = 0 the unit is in its "
                     f"reset state, so the phase is 0 when ON = 1 comes, whatever it was. {SPEC}, \"ON = 0\"")


# ---- CRCB

def crc16_steps(crc, byte, order):
    """The rule of "CRC register" for POLY 0xA001, written out."""
    for k in order:
        bit = byte >> k & 1
        crc = (crc >> 1) ^ (0xA001 if (crc ^ bit) & 1 else 0)
    return crc


CRCS = """
.cfg SHIFT {shift}
.cfg CLKDIV 1
.cfg POLY 0xA001
      CRC ONES
      SET X, {last}
next: PULL
      MOV ISR, ~OSR
      SETP PIN 0, 1
      CRCB {source}
      SETP PIN 0, 0
      JMP X--, next
      MOV ISR, CRCL
      PUSH
      MOV ISR, CRCH
      PUSH
stop: JMP stop
"""


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def crcb_takes_a_byte_in_eight_ticks_in_the_order_shift_gives(dut):
    """The setup request's eight bytes through CRCB OSR with bit 0 first
    leave the complement of the CRC16 that follows them on a USB line. The
    other three cases, bit 7 first and the ISR, which holds the complement
    of each byte, are counted here by the rule. Output 0 is high for nine
    ticks around each CRCB: its own eight and the tick of the SETP."""
    data = GET_DESCRIPTOR[2:-2]
    for source in ("OSR", "ISR"):
        for right in (1, 0):
            shift = 3 if right else 0
            host = await reset(dut)
            pins = Pins(dut)
            await host.load(asm.assemble(CRCS.format(shift=shift, last=len(data) - 1, source=source)))
            for b in data:
                await host.push(b)
            await host.cfg("CTRL", RUN)                 # without CLR, which would empty the FIFO: PC is 0 after reset
            await ClockCycles(dut.clk, 200)
            got = await popped(host)
            want = 0xFFFF
            for b in data:
                want = crc16_steps(want, b if source == "OSR" else b ^ 0xFF, range(8) if right else range(7, -1, -1))
            if source == "OSR" and right and want ^ 0xFFFF != usb.crc16(data):
                fail(f"this test's own CRC steps give {want ^ 0xFFFF:#06x} for the setup request, not its CRC16")
            if got != [want & 0xFF, want >> 8]:
                fail(f"CRCB {source} with SHIFT {shift} over {hexes(data)}: CRCL and CRCH are {hexes(got)}, owed "
                     f"{want & 0xFF:02x} {want >> 8:02x}. {SPEC}")
            ups = [n for n, w in pins.changes if w & 1]
            downs = [n for n, w in pins.changes if not w & 1 and n > ups[0]]
            high = sorted({d - u for u, d in zip(ups, downs)})
            if high != [9] or len(ups) != len(data):
                fail(f"CRCB {source}: output 0 is high for {high} clocks around the {len(ups)} CRCBs; owed 9 around each of "
                     f"{len(data)}: the SETP's tick and the eight of the CRCB, at a tick a clock. {SPEC}")


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def a_crcb_that_is_stopped_goes_on_and_the_word_under_it_can_change(dut):
    """A tick every 1,000 clocks. Output 0 goes up one tick before the
    CRCB. After three of its ticks the engine is stopped and started
    again: it goes on with the fourth bit. Then the same, and the word
    is written to CRCB ISR while the engine is stopped: the other five
    bits are the ISR's. Then a CLR after three ticks: the CRCB begins
    again with the first bit."""
    osr, isr = 0x5C, 0xE1
    text = (".cfg SHIFT 3\n.cfg CLKDIV 1000\n.cfg POLY 0xA001\nPULL\nMOV ISR, OSR\nPULL\nCRC ONES\nSETP PIN 0, 1\n"
            "CRCB OSR\nSETP PIN 0, 0\nMOV ISR, CRCL\nPUSH\nMOV ISR, CRCH\nPUSH\nstop: JMP stop")
    part = crc16_steps(0xFFFF, osr, range(3))
    cases = (("stopped and started again", None, False, crc16_steps(part, osr, range(3, 8))),
             ("stopped, the word written to CRCB ISR, and started again", isa.encode(isa.CRCB, 0, 1), False,
              crc16_steps(part, isr, range(3, 8))),
             ("cleared", None, True, crc16_steps(0xFFFF, osr, range(8))))
    for what, word, clr, want in cases:
        host = await reset(dut)
        pins = Pins(dut)
        await host.load(asm.assemble(text))
        for b in (isr, osr):
            await host.push(b)
        await host.cfg("CTRL", RUN)                     # without CLR, which would empty the FIFO
        for _ in range(2000):                           # the program sets output 0 at its fifth tick, 5,000 clocks in
            if pins.word & 1:
                break
            await ClockCycles(dut.clk, 10)
        else:
            fail(f"{what}: output 0 did not rise in 20,000 clocks after the start, and the program sets it at its fifth tick")
        up = pins.changes[-1][0]
        await ClockCycles(dut.clk, up + 3100 - pins.n)  # the CRCB's ticks are 1,000, 2,000 and 3,000 clocks after it
        if clr:
            await host.cfg("CTRL", 0)
            await host.cfg("CTRL", isa.CTRL_CLR)        # a CLR empties the FIFOs: the two bytes again, after it
            for b in (isr, osr):
                await host.push(b)
            await host.cfg("CTRL", RUN)
        else:
            await host.cfg("CTRL", 0)
            if word is not None:
                await host.cfg("PTR", 5)
                await host.xfer(isa.CMD_PROG, 0, 0, word)
            await host.cfg("CTRL", RUN)
        await ClockCycles(dut.clk, 20_000 if clr else 12_000)
        got = await popped(host)
        if got != [want & 0xFF, want >> 8]:
            fail(f"a CRCB OSR of {osr:#04x} that was {what} after three ticks: CRCL and CRCH are {hexes(got)}, owed "
                 f"{want & 0xFF:02x} {want >> 8:02x}. {SPEC}")


# ---- a flag that is set and taken at one edge stays set

LATE = """
.cfg SHIFT 3
.cfg CLKDIV 0
      RECV stop             ; the first byte, the clock after it arrives
      PUSH NOBLOCK [15]
      NOP [14]
      SET Y, {k}
wait: JMP Y--, wait
loop: RECV stop             ; from here a RECV every 32 clocks, the time of a byte at 4 clocks a bit
      PUSH NOBLOCK [15]
      JMP loop [14]
stop: JMP stop
"""
TWO_ENDS = """
.cfg SHIFT 3
.cfg CLKDIV 0
      SETP PIN 0, 0
      SETP PIN 1, 0
      RECV stop             ; the byte of the first packet
      PUSH NOBLOCK [15]
      NOP [15]
      SET Y, {k}
wait: JMP Y--, wait
      RECV one              ; the end of the first packet, which has waited since
stop: JMP stop
one:  SETP PIN 1, 1
      RECV two              ; the end of the second packet
      JMP stop
two:  SETP PIN 0, 1
      JMP stop
"""


async def again(host, dut, text):
    """Engine 0 stopped, loaded with this program and started from its first word."""
    await host.cfg("CTRL", 0)
    await host.load(asm.assemble(text))
    await host.cfg("CTRL", RUN_CLR)
    await ClockCycles(dut.clk, 8)


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def a_byte_taken_at_the_edge_at_which_the_next_arrives_leaves_that_one_waiting(dut):
    """A program takes the first byte of a packet when it comes and the
    second one later and later, a clock more with each run, and every byte
    after that 32 clocks after the one before, which is the time of a
    byte. While the second RECV comes before the third byte, every byte
    is taken. From the run in which it comes after it, the second byte is
    lost to the third, as the section says, and every byte from the third
    on is taken. The last run of the first kind is the one whose RECVs
    take a byte at the very edge at which the next one arrives: a unit
    that lets the taking win loses the byte after the one taken, and that
    is neither of the two lists."""
    data = [0x11, 0x22, 0x33, 0x44, 0x55, 0x66]
    host, pins, cable = await unit(dut, LATE.format(k=0), FULL4, start=False)
    kinds = []
    for k in range(26, 32):
        await again(host, dut, LATE.format(k=k))
        await cable.play([[0x80] + data], 4.0)
        got = await popped(host)
        if got not in (data, data[:1] + data[2:]):
            fail(f"the far end sent {hexes(data)}; a program that takes the first byte, the next one {35 + k} clocks later "
                 f"and one every 32 clocks from there got {hexes(got)}. It is owed all six, or all but the second if that "
                 f"was lost to the third before the RECV came: a byte taken at the edge at which the next one arrives "
                 f"leaves that one waiting. {SPEC}, \"A flag that is set and taken at one edge stays set\"")
        kinds.append(len(got))
    if kinds != sorted(kinds, reverse=True) or kinds[0] != 6 or kinds[-1] != 5:
        fail(f"with the second RECV a clock later in each of six runs the engine got {kinds} bytes: owed are six in the "
             f"first runs and five from one run on, so that one run has its RECVs at the edges at which bytes arrive. {SPEC}")


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def an_end_taken_at_the_edge_at_which_the_next_arrives_leaves_that_one_waiting(dut):
    """Two packets: one byte, and then a SYNC with nothing after it. The
    program takes the byte, waits, takes the end of the first packet with
    a RECV, raises output 1, and waits for the end of the second with one
    more RECV, after which it raises output 0. The first run waits a short
    time: its second RECV stalls, so output 0 rises two clocks after the
    edge at which the second end arrived. The other runs put the first
    RECV, which output 1 shows a clock later, from two clocks before
    that edge to two after it. Up to and at that edge the second end
    is still owed to the second RECV. After it, the one flag stood for
    both ends, and output 0 stays low."""
    packets = [[0x80, 0x5A], [0x80]]

    async def run(k):
        await again(host, dut, TWO_ENDS.format(k=k))
        at = pins.n
        await cable.play(packets, 4.0, gap=2, tail=30)
        got = await popped(host)
        if got != [0x5A]:
            fail(f"a packet of one byte 0x5a and one of a SYNC alone: the engine got {hexes(got)}. {SPEC}")
        rise = {}
        for n, w in pins.changes:
            for pin in (0, 1):
                if n >= at and w >> pin & 1 and pin not in rise:
                    rise[pin] = n - at
        return rise.get(1), rise.get(0)

    host, pins, cable = await unit(dut, TWO_ENDS.format(k=0), FULL4, start=False)
    first, second = await run(0)
    if first is None or second is None or second < first + 3:
        fail(f"a RECV took the end of the first packet (output 1 rose at clock {first} of the run) and one after it the end "
             f"of the second (output 0 rose at {second}): owed are both, the second later. {SPEC}")
    arrived = second - 2                # the edge at which the second end arrived: the RECV after it, then SETP
    k0 = arrived - (first - 1)          # this many clocks more put the first RECV on that edge
    if not 2 <= k0 <= 29:
        fail(f"the test's own numbers do not fit: the first RECV would need {k0} clocks more")
    seen = []
    for k in range(k0 - 2, k0 + 3):
        one, two = await run(k)
        if one != first + k:
            fail(f"with {k} clocks more the RECV that takes the first end showed at clock {one} of the run, owed {first + k}")
        recv = one - 1
        if (two is not None) != (recv <= arrived):
            fail(f"the end of the second packet arrived at the edge of clock {arrived} of the run, and the RECV that took "
                 f"the end of the first was at the edge of clock {recv}. The RECV after it "
                 f"{'found' if two is not None else 'did not find'} an end, and is owed "
                 f"{'one: an end that arrives at the edge at which the one before is taken, or later, still waits' if recv <= arrived else 'none: both ends were one flag by then'}. "
                 f"{SPEC}, \"A flag that is set and taken at one edge stays set\"")
        seen.append(recv - arrived)
    if 0 not in seen:
        fail(f"no run had the RECV at the edge of the second end: {seen}")


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def an_end_taken_at_the_edge_at_which_a_seventh_one_sets_the_next_leaves_that_one_waiting(dut):
    """The test above, with the second end set the other way: the second
    packet is a SYNC and 1 bits with no stuffed bit, so that its seventh
    1 sets ENDED, not both lines low. The flag is the same one, and a RECV
    that takes the end of the first packet at that very edge leaves the
    second end waiting for the RECV after it."""
    packets = [[0x80, 0x5A], usbline.bit_levels([0x80, 0xFF], stuff=False)]
    later = TWO_ENDS.replace("      NOP [15]\n", "      NOP [15]\n      NOP [15]\n")       # this end comes 20 clocks later
    if later == TWO_ENDS:
        fail("the test's own program is not the one it was written for")

    async def run(k):
        await again(host, dut, later.format(k=k))
        at = pins.n
        await cable.play(packets, 4.0, gap=2, tail=30)
        got = await popped(host)
        if got != [0x5A]:
            fail(f"a packet of one byte 0x5a and a SYNC with eight 1 bits and no stuffed bit: the engine got {hexes(got)}, "
                 f"owed 5a alone. {SPEC}")
        rise = {}
        for n, w in pins.changes:
            for pin in (0, 1):
                if n >= at and w >> pin & 1 and pin not in rise:
                    rise[pin] = n - at
        return rise.get(1), rise.get(0)

    host, pins, cable = await unit(dut, later.format(k=0), FULL4, start=False)
    first, second = await run(0)
    if first is None or second is None or second < first + 3:
        fail(f"a RECV took the end of the first packet (output 1 rose at clock {first} of the run) and one after it the end "
             f"that a seventh 1 set (output 0 rose at {second}): owed are both, the second later. {SPEC}")
    arrived = second - 2                # the edge at which the seventh 1 set the end: the RECV after it, then SETP
    k0 = arrived - (first - 1)          # this many clocks more put the first RECV on that edge
    if not 2 <= k0 <= 29:
        fail(f"the test's own numbers do not fit: the first RECV would need {k0} clocks more")
    seen = []
    for k in range(k0 - 2, k0 + 3):
        one, two = await run(k)
        if one != first + k:
            fail(f"with {k} clocks more the RECV that takes the first end showed at clock {one} of the run, owed {first + k}")
        recv = one - 1
        if (two is not None) != (recv <= arrived):
            fail(f"a seventh 1 set the end of the second packet at the edge of clock {arrived} of the run, and the RECV that "
                 f"took the end of the first was at the edge of clock {recv}. The RECV after it "
                 f"{'found' if two is not None else 'did not find'} an end, and is owed "
                 f"{'one: an end that is set at the edge at which the one before is taken, or later, still waits' if recv <= arrived else 'none: both ends were one flag by then'}. "
                 f"{SPEC}, \"A flag that is set and taken at one edge stays set\"")
        seen.append(recv - arrived)
    if 0 not in seen:
        fail(f"no run had the RECV at the edge of the second end: {seen}")
