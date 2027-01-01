"""Model tests of the line unit and of RECV, SEND and CRCB: docs/isa-v1.md,
"Line unit". Written by Claude; see docs/ai-use.md.

What each part stands on that is not the model. The packets, PIDs and CRCs
are those of mockingbird/usb.py, which tests/test_usb.py holds to known
packets and to the examples of the USB-IF's paper on its CRCs. The line is
made and read by mockingbird/usbline.py, by the rules of the standard and
without model.py, and its first tests here hold it to levels written out by
hand. Where sigrok-cli is installed, its usb_signalling and usb_packet
decoders read a whole SETUP stage, the device's ACK from the unit included,
and compute both CRCs themselves. The timing numbers are those of USB 2.0
itself (April 27, 2000; sections 7.1.4, 7.1.13.2.1, 7.1.15.1 and 7.1.18.1,
tables 7-9 and 7-10): full speed 12 Mbit/s within 0.25 %, a sender's edge
within 3.5 ns, the end of a packet 160 to 175 ns, a receiver that takes
edges 18.5 ns off and an end of 82 ns, both lines low for up to 14 ns at
a crossing; low speed 1.5 Mbit/s within 1.5 %, a device's edge within
95 ns, the end 1.25 to 1.50 us; an answer 2 to 6.5 bit times after the
packet before it. The unit does not do all that a receiver must: the
tests at the end of this file hold what it does.

The three programs here are test programs, not device programs: a recorder,
a sender, and one that checks a data packet's CRC and answers ACK.

What is not here: a real host, hub, cable or transceiver; the bus reset,
suspend and the speed pull-up; anything a host does. The chip tests are in
test/test_usb_line_chip.py.
"""
import random
import shutil
import subprocess

import pytest

from bench import Run, fail, hexes
from mockingbird import asm, isa, model, usb, usbline
from mockingbird.player import Player

DP, DN = isa.LINE_DP, isa.LINE_DN
SIGROK = shutil.which("sigrok-cli")
# name: INC, MOD, clocks in a bit, low speed, the clock's period in ns
SPEEDS = {"full speed at 48 MHz": (1, 4, 4.0, False, 1e3 / 48), "full speed at 60 MHz": (1, 5, 5.0, False, 1e3 / 60),
          "low speed at 50 MHz": (3, 100, 100 / 3, True, 20.0)}
FULL48, FULL60, LOW50 = SPEEDS
EOP_NS = {False: (160, 175), True: (1250, 1500)}        # both lines low at the end of a packet
EDGE_NS = {False: 3.5, True: 95}                        # a sender's edge from its place
RATE = {False: 0.0025, True: 0.015}                     # a sender's bit rate from the nominal one

GET_DESCRIPTOR = usb.data("DATA0", [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x12, 0x00])
# the shortest packet; the one with the most stuffed bits; one that changes the lines in every bit; tokens with a
# stuffed bit; a packet whose last bit is the sixth 1 in a row, so a 0 is stuffed after it; an empty data packet
EDGE = [usb.handshake("ACK"), usb.data("DATA1", [0xFF] * 8), usb.data("DATA0", [0x00] * 8), usb.token("OUT", 0x7E, 1),
        usb.token("SETUP", 0, 0), GET_DESCRIPTOR, usb.data("DATA0", [0xCF, 0xF9]), usb.data("DATA1")]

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


def texts(packets):
    return [hexes(p) if p else "nothing" for p in packets]


def packets_of(seed, n, most=8):
    rng, out = random.Random(seed), []
    for _ in range(n):
        kind = rng.choice("tddh")
        if kind == "t":
            out.append(usb.token(rng.choice(["OUT", "IN", "SETUP"]), rng.randrange(128), rng.randrange(16)))
        elif kind == "d":
            out.append(usb.data(rng.choice(["DATA0", "DATA1"]),
                                [rng.choice([0, 0xFF, rng.randrange(256)]) for _ in range(rng.randrange(most + 1))]))
        else:
            out.append(usb.handshake(rng.choice(["ACK", "NAK", "STALL"])))
    return out


def unit(text, speed, **cfg):
    """A chip with the unit on at that speed, its two inputs idle, and the program on engine 0."""
    inc, mod, _, low, _ = SPEEDS[speed]
    j = usbline.j_level(low)
    return Run(text, idle={DP: j[0], DN: j[1]}, LINEDIV=isa.linediv(inc, mod),
               LINECFG=isa.LINE_ON | (isa.LINE_LOW if low else 0), **cfg)


def listen(speed, dp, dn, text=RECORD):
    """RECORD on a chip that hears these levels -> (the bytes of each packet
    that ended, the bytes after the last end, the clock of each end's
    pulse). The test stands where the host is: it empties the RX FIFO on
    every clock."""
    run = unit(text, speed)
    chip, e, got, now, ends, was = run.chip, run.e, [], [], [], 0
    for t, (a, b) in enumerate(zip(dp, dn)):
        chip.set_input(DP, a)
        chip.set_input(DN, b)
        chip.clock()
        while e.rx:
            now.append(e.rx.popleft())
        up = chip.pins.out & 1
        if up and not was:
            got.append(now)
            ends.append(t)
            now = []
        was = up
    return got, now, ends


def heard(speed, packets, per=None, **kw):
    """'' when RECORD gets every packet from its PID on and one end for each; else what it got."""
    low = SPEEDS[speed][3]
    dp, dn = usbline.wave(packets, SPEEDS[speed][2] if per is None else per, low, **kw)
    got, rest, _ = listen(speed, dp, dn)
    want = [p[1:] for p in packets]
    return "" if got == want and not rest else f"got {texts(got)} and then {hexes(rest)}, sent {texts(want)}"


def lines(run, low):
    """The two lines for every clock of the run: the unit's levels while it
    has the pads, else idle, as the pull-up and the far end leave them. The
    unit has both pads or neither."""
    j = usbline.j_level(low)
    dp, dn = [], []
    for t, (out, oe) in enumerate(run.chip.trace):
        if oe & 3 not in (0, 3):
            fail(f"at clock {t} the enables of pads 8 and 9 are {oe & 3:02b}: the unit has both pads or neither")
        dp.append(out >> DP & 1 if oe & 1 else j[0])
        dn.append(out >> DN & 1 if oe & 1 else j[1])
    return dp, dn


def sent(speed, packets, **cfg):
    """SENDER sends the packets, each from a TX FIFO filled while it is
    stopped -> (run, D+, D-)."""
    _, _, per, low, _ = SPEEDS[speed]
    run = unit(SENDER, speed, **cfg)
    for p in packets:
        run.fill(len(p) - 1, *p)
        run.clock(round((len(p) * 10 + 12) * per) + 20)
    return (run, *lines(run, low))


# ---- the helper, by hand

def test_the_line_of_an_ack_by_hand():
    """ACK is 0x80 0xD2. Bit 0 first, a 0 changes the lines: seven changes
    and one bit without for the SYNC, then 0, 1, 0, 0, 1, 0, 1, 1."""
    j, k, z = (1, 0), (0, 1), (0, 0)
    want = [k, j, k, j, k, j, k, k, j, j, k, j, j, k, k, k, z, z, j]
    assert usbline.bit_levels(usb.handshake("ACK")) == want
    low = [(b, a) if (a, b) != z else z for a, b in want]
    assert usbline.bit_levels(usb.handshake("ACK"), low=True) == low
    dp, dn = usbline.wave([usb.handshake("ACK")], 4, lead=1, gap=0, tail=1)
    assert dp == [s[0] for s in [j] + want + [j] for _ in range(4)]
    assert dn == [s[1] for s in [j] + want + [j] for _ in range(4)]


def test_six_ones_get_a_stuffed_bit_by_hand():
    """0xFF after the SYNC: its last bit and five more are six 1s, then the
    line changes for the stuffed 0, then the last two 1s."""
    j, k = (1, 0), (0, 1)
    got = usbline.bit_levels([0x80, 0xFF])
    assert got == [k, j, k, j, k, j, k, k] + [k] * 5 + [j] + [j] * 3 + [(0, 0), (0, 0), j]
    assert usbline.bit_levels([0x80, 0xFF], stuff=False)[8:16] == [k] * 8


@pytest.mark.parametrize("speed", SPEEDS)
def test_the_listener_reads_the_line_back(speed):
    _, _, per, low, _ = SPEEDS[speed]
    packets = EDGE + packets_of(5, 12)
    dp, dn = usbline.wave(packets, per, low)
    got = usbline.read(dp, dn, per, low)
    assert [g[0] for g in got] == packets, texts(g[0] for g in got)
    assert usbline.read(*usbline.wave([usbline.bit_levels([0x80, 0xFF], low, stuff=False)], per, low), per, low)[0][0] is None


def test_the_crc_a_right_data_packet_leaves():
    for p in [q for q in EDGE + packets_of(9, 30) if q[1] in (usb.pid("DATA0"), usb.pid("DATA1"))]:
        assert usbline.crc16_left(p[2:]) == 0xB001, hexes(p)
        assert usbline.crc16_left(p[2:-1] + [p[-1] ^ 1]) != 0xB001


# ---- receiving

@pytest.mark.parametrize("speed", SPEEDS)
def test_every_kind_of_packet_is_received(speed):
    """The edge cases and 40 random packets, each from its PID on (the unit
    takes the SYNC for itself), with one end for each."""
    assert heard(speed, EDGE) == ""
    assert heard(speed, packets_of(1, 40)) == ""


@pytest.mark.parametrize("speed", SPEEDS)
def test_packets_two_bit_times_apart(speed):
    """The least the standard allows between two packets."""
    assert heard(speed, EDGE, gap=2) == ""


# the bit lengths of a sender, in percent off the nominal one, that the unit reads at any place of the sender's
# bits against the chip's clock; measured, and held from both sides
WINDOW = {FULL48: (-3.5, 7.0), FULL60: (-5.5, 5.5), LOW50: (-6.5, 7.0)}


@pytest.mark.parametrize("speed", SPEEDS)
def test_a_sender_that_is_fast_or_slow(speed):
    """Every bit length inside the window is read, at four places of the
    sender's bits against the clock, and the first step outside each end is
    not. The standard allows a sender 0.25 % at full speed and 1.5 % at low
    speed, and a hub adds to that: both are well inside."""
    per, low = SPEEDS[speed][2], SPEEDS[speed][3]
    lo, hi = WINDOW[speed]
    assert lo < -100 * RATE[low] * 2 and hi > 100 * RATE[low] * 2

    def reads(pct):
        return all(heard(speed, EDGE, per * (1 + pct / 100), shift=s) == "" for s in (0.0, 0.25, 0.5, 0.75))

    bad = [pct / 4 for pct in range(round(lo * 4), round(hi * 4) + 1) if not reads(pct / 4)]
    assert not bad, f"not read with a bit that is {bad} percent off"
    assert not reads(lo - 0.25) and not reads(hi + 0.25), "the window is wider than this test says: measure it again"


# an edge may come this many clocks early or late, each on its own, and the packet is still read: measured
JITTER = {FULL48: 0.44, FULL60: 1.0, LOW50: 5.0}


@pytest.mark.parametrize("speed", SPEEDS)
def test_edges_that_come_early_and_late(speed):
    """Each edge of the line is moved by a random part of a clock before it
    is put on a whole one, and the sender's rate is anywhere the standard
    allows. Two edges that follow each other are then up to twice that
    apart from their places: 18.3 ns at 48 MHz, 33 ns at 60 MHz, 200 ns
    at low speed. These are the largest values this way of placing edges
    passes with, not the unit's limit: the tests at the end of this file
    put the lines in continuous time and measure it, 19 ns at 48 MHz
    where the standard asks a full-speed receiver for 18.5 ns. A bit is
    four clocks there, the unit looks at the third, and an edge that
    comes a whole clock early is one it cannot tell from the bit before."""
    _, _, per, low, ns = SPEEDS[speed]
    amp, rng = JITTER[speed], random.Random(3)
    if speed == FULL48:
        assert 2 * amp * ns > 18.3
    for _ in range(30):
        said = heard(speed, EDGE, per * (1 + rng.uniform(-RATE[low], RATE[low])), shift=rng.random(),
                     jitter=lambda n: rng.uniform(-amp, amp))
        assert said == "", said


def test_at_48_mhz_a_whole_clock_early_is_too_much():
    """The other side of that limit, so that nobody reads more into it: with
    edges up to a clock off each, packets are lost."""
    rng = random.Random(4)
    lost = sum(heard(FULL48, EDGE, shift=rng.random(), jitter=lambda n: rng.uniform(-1, 1)) != "" for _ in range(20))
    assert lost >= 15, lost


@pytest.mark.parametrize("speed", SPEEDS)
def test_a_seventh_one_ends_the_packet_for_the_unit(speed):
    """A packet with 0xFF bytes and no stuffed bits: the unit gives the
    bytes up to the fault and one end, there. The good packet after it is
    received whole."""
    _, _, per, low, _ = SPEEDS[speed]
    broken = usbline.bit_levels([0x80, 0x4B, 0xFF, 0xFF, 0x12], low, stuff=False)
    dp, dn = usbline.wave([broken, GET_DESCRIPTOR], per, low, gap=6)
    got, rest, _ = listen(speed, dp, dn)
    assert got[0] == [0x4B], texts(got)                 # the byte before the 0xFF: the fault is in the first 0xFF
    assert got[-1] == GET_DESCRIPTOR[1:] and not rest, texts(got)


@pytest.mark.parametrize("speed", SPEEDS)
def test_both_lines_low_outside_a_packet_is_no_end(speed):
    """Low speed has such a signal every millisecond, the keep-alive."""
    _, _, per, low, _ = SPEEDS[speed]
    j = usbline.j_level(low)
    dp, dn = usbline.wave([[(0, 0), (0, 0), j], usb.handshake("NAK"), [(0, 0), (0, 0), j]], per, low)
    got, rest, ends = listen(speed, dp, dn)
    assert (got, rest, len(ends)) == ([usb.handshake("NAK")[1:]], [], 1)


@pytest.mark.parametrize("speed", SPEEDS)
def test_how_much_of_a_sync_the_unit_needs(speed):
    """Three 0 bits and the 1 are a SYNC for it, two are not. A hub may
    swallow the first bits of a SYNC, which is why the standard has eight."""
    _, _, per, low, _ = SPEEDS[speed]
    whole = usbline.bit_levels([0x80, 0xA5, 0x3C], low)
    for cut, want in ((4, [[0xA5, 0x3C]]), (5, [])):    # the SYNC's first four or five bit times left idle
        dp, dn = usbline.wave([[usbline.j_level(low)] * cut + whole[cut:]], per, low)
        got, rest, _ = listen(speed, dp, dn)
        assert (got, rest) == (want, []), (cut, texts(got))


def test_a_byte_that_is_not_taken_is_lost_to_the_next():
    """A program that takes a byte only every 49 clocks, where one comes
    every 32: it gets fewer bytes than were sent, the last one among them,
    and no flag says so."""
    slow = RECORD.replace("PUSH NOBLOCK", "PUSH NOBLOCK [15]\n      SET Y, 0 [15]\n      SET Y, 0 [15]")
    packet = usb.data("DATA0", list(range(1, 9)))
    got, rest, _ = listen(FULL48, *usbline.wave([packet], 4.0, tail=60), text=slow)
    assert len(got) == 1 and not rest
    assert len(got[0]) < len(packet) - 1 and got[0][-1] == packet[-1], texts(got)


def test_a_byte_and_an_end_that_both_wait():
    """An ACK goes by while the engine is stopped: its PID waits and so
    does its end. RECV takes the byte first and the end with the next
    RECV."""
    chip, e = engine([isa.encode(isa.RECV, 0, 9), isa.encode(isa.RECV, 0, 9), isa.encode(isa.JMP, 0, 2)]
                     + [0] * 6 + [isa.encode(isa.JMP, 0, 9)])
    e.host_cfg(isa.CFG["CTRL"], 0)
    for a, b in zip(*usbline.wave([usb.handshake("ACK")], 4.0)):
        chip.set_input(DP, a)
        chip.set_input(DN, b)
        chip.clock()
    line = chip.line
    assert (line.waits, line.byte, line.ended) == (True, 0xD2, True)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(1)
    assert (e.isr, e.pc, line.waits, line.ended) == (0xD2, 1, False, True)
    chip.clock(1)
    assert (e.pc, line.ended) == (9, False)
    chip.clock(1)
    assert e.pc == 9 and not e.stalled


# ---- sending

@pytest.mark.parametrize("speed", SPEEDS)
def test_what_is_sent_is_what_a_listener_reads(speed):
    _, _, per, low, _ = SPEEDS[speed]
    packets = EDGE + packets_of(2, 10)
    _, dp, dn = sent(speed, packets)
    got = usbline.read(dp, dn, per, low)
    assert [g[0] for g in got] == packets, texts(g[0] for g in got)


@pytest.mark.parametrize("speed", SPEEDS)
def test_every_edge_is_where_the_standard_wants_it(speed):
    """Every edge of a packet against a clock of the nominal bit rate that
    starts at the packet's first edge, and both lines low at the end. At 48
    and 60 MHz every edge is on the clock. At 50 MHz and low speed the bits
    are 34, 33 and 33 clocks, so an edge is up to 13.4 ns off."""
    _, _, per, low, ns = SPEEDS[speed]
    _, dp, dn = sent(speed, EDGE)
    worst = 0.0
    for packet, start, edges, eop in usbline.read(dp, dn, per, low):
        off = [abs((t - start) - round((t - start) / per) * per) * ns for t in edges[:-1]]
        worst = max(worst, *off)
        assert max(off) <= EDGE_NS[low], f"{hexes(packet)}: an edge is {max(off):.1f} ns from its place"
        assert EOP_NS[low][0] <= eop * ns <= EOP_NS[low][1], f"{hexes(packet)}: both lines low for {eop * ns:.0f} ns"
    assert worst < 0.001 if not low else 13.3 < worst < 13.4, worst


@pytest.mark.parametrize("speed", SPEEDS)
def test_the_pads_before_and_after_a_packet(speed):
    """The unit has the pads from one bit before the first edge of the
    SYNC, driving idle, to one bit after both lines went high or low
    again, and not a clock longer. At low speed a bit is 34 or 33 clocks."""
    inc, mod, per, low, _ = SPEEDS[speed]
    run, dp, dn = sent(speed, [usb.handshake("NAK"), usb.data("DATA0", [0xFF, 0xFF])])
    oe = [o & 3 for _, o in run.chip.trace]
    got = usbline.read(dp, dn, per, low)
    assert len(got) == 2
    for packet, start, edges, eop in got:
        first = max(t for t in range(start) if not oe[t - 1] and oe[t])
        last = min(t for t in range(edges[-1], len(oe)) if not oe[t])
        assert start - first in (int(per), int(per) + 1), f"idle is driven for {start - first} clocks before the SYNC"
        assert last - edges[-1] in (int(per), int(per) + 1), f"idle is driven for {last - edges[-1]} clocks after the end"
        assert all(oe[first:last]) and not oe[last]


@pytest.mark.parametrize("wait, want", [(20, [[0x80, 0x80]]), (33, [[0x80, 0x80]]), (34, [[0x80], [0x80]]),
                                        (40, [[0x80], [0x80]]), (80, [[0x80], [0x80]])])
def test_a_byte_that_comes_too_late_is_a_packet_of_its_own(wait, want):
    """SEND, a wait, SEND, at four clocks a bit. The second SEND completes
    wait + 3 clocks after the first, and the first byte's last bit ends 37
    clocks after it. A byte that is held before that edge goes into the
    same packet. One that comes at that edge or later, while the end is on
    the lines or after it, waits for the end and is a packet of its own."""
    text = f".cfg SHIFT 3\n.cfg CLKDIV 1\nSET X, 1\nMOV OSR, ::X\nSEND\nSET Y, {wait}\nw: JMP Y--, w\nSEND\nstop: JMP stop"
    run = unit(text, FULL48)
    run.clock(240)
    got = usbline.read(*lines(run, False), 4.0)
    assert [g[0] for g in got] == want
    assert all(g[3] == 8 for g in got)


def test_setp_under_a_packet_shows_when_the_packet_is_over():
    """The pin registers of pads 8 and 9 are written while the unit has the
    pads, and show at the clock at which it gives them back."""
    text = (".cfg SHIFT 3\n.cfg CLKDIV 1\nSET X, 1\nMOV OSR, ::X\nSEND\nSETP PIN 8, 0\nSETP DIR 8, 1\n"
            "SETP PIN 9, 1\nSETP DIR 9, 1\nstop: JMP stop")
    run = unit(text, FULL48)
    run.clock(120)
    pins, oe = run.chip.pins, [o & 3 for _, o in run.chip.trace]
    assert not run.chip.line.sending() and (pins.out >> 8 & 3, pins.oe & 3) == (0b10, 0b11)
    packet, start, edges, eop = usbline.read(*lines(run, False), 4.0)[0]
    assert packet == [0x80]
    after = edges[-1] + 4                               # the clock after the unit's last one with the pads
    assert all(oe[start - 4:]) and [o >> 8 & 3 for o, _ in run.chip.trace[after - 1:after + 1]] == [0b01, 0b10]


# ---- a SETUP stage, and sigrok

def acker(speed, data=GET_DESCRIPTOR):
    """A host's SETUP token and a data packet on the line and ACKER on the
    chip -> (run, the host's D+ and D-). The unit sets its flag for the end
    of a packet in the middle of the first of the two bits that both lines
    are low, and at four or five clocks a bit the program is not through
    its check before the host's idle bit is over. At 33 clocks a bit it is,
    long before: there it counts 100 ticks more, or its SYNC would begin
    under the host's end."""
    _, _, per, low, _ = SPEEDS[speed]
    wait = "       SET Y, 100\nturn:  JMP Y--, turn\n" if low else ""
    hp, hn = usbline.wave([usb.token("SETUP", 0, 0), data], per, low, tail=40)
    run = unit(ACKER.format(wait=wait), speed)
    run.clock(levels={DP: hp, DN: hn})
    return run, hp, hn


def setup_stage(speed):
    """-> (D+, D- as the cable has them, the clock the host's last packet
    ended, the bytes the engine pushed). The unit has the pads only while
    the host's side is idle."""
    _, _, per, low, _ = SPEEDS[speed]
    run, hp, hn = acker(speed)
    dp, dn = [], []
    for t, (out, oe) in enumerate(run.chip.trace[-len(hp):]):
        if oe & 3 and (hp[t], hn[t]) != usbline.j_level(low):
            fail(f"at clock {t} the unit has the pads and the host is not idle")
        dp.append(out >> DP & 1 if oe & 1 else hp[t])
        dn.append(out >> DN & 1 if oe & 1 else hn[t])
    end = usbline.read(hp, hn, per, low)[1][2][-1]
    return dp, dn, end, list(run.e.rx)


@pytest.mark.parametrize("speed", SPEEDS)
def test_a_data_packet_is_checked_and_acknowledged_in_time(speed):
    """The three packets are on the cable, the ACK from the unit. The
    standard gives a device from 2 to 6.5 bit times between the end of the
    host's packet and the first edge of its own."""
    _, _, per, low, _ = SPEEDS[speed]
    dp, dn, end, pushed = setup_stage(speed)
    got = usbline.read(dp, dn, per, low)
    assert [g[0] for g in got] == usbline.setup_stage(request=GET_DESCRIPTOR[2:-2]), texts(g[0] for g in got)
    assert pushed == GET_DESCRIPTOR[2:]
    gap = (got[2][1] - end) / per
    assert 2 <= gap <= 6.5, f"the ACK begins {gap:.2f} bit times after the host's packet"


def test_a_data_packet_with_a_wrong_crc_gets_no_answer():
    run, _, _ = acker(FULL48, GET_DESCRIPTOR[:-1] + [GET_DESCRIPTOR[-1] ^ 0x10])
    assert not any(oe & 3 for _, oe in run.chip.trace)
    assert list(run.e.rx) == GET_DESCRIPTOR[2:-1] + [GET_DESCRIPTOR[-1] ^ 0x10]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
@pytest.mark.parametrize("speed", [FULL48, LOW50])
def test_a_setup_stage_is_read_by_sigrok(speed, tmp_path):
    """sigrok's usb_signalling and usb_packet decoders read the cable of
    that SETUP stage at the chip's clock as their sample rate: the three
    packets with their fields. usb_packet computes CRC5 and CRC16 itself
    and names a wrong one, and its output here has no such line."""
    _, _, per, low, ns = SPEEDS[speed]
    dp, dn, _, _ = setup_stage(speed)
    raw = tmp_path / "usb.bin"
    raw.write_bytes(bytes(a | b << 1 for a, b in zip(dp, dn)))
    kind = "low-speed" if low else "full-speed"
    run = subprocess.run([SIGROK, "-i", str(raw), "-I", f"binary:numchannels=2:samplerate={round(1e9 / ns)}", "-P",
                          f"usb_signalling:dp=0:dm=1:signalling={kind},usb_packet:signalling={kind}", "-A", "usb_packet"],
                         capture_output=True, text=True, timeout=60)
    got = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    says = ["SYNC: 00000001", "PID: SETUP", "Address: 0", "Endpoint: 0", "CRC5: 0x02", "SETUP ADDR 0 EP 0",
            "SYNC: 00000001", "PID: DATA0", *(f"Databyte: {byte:02X}" for byte in GET_DESCRIPTOR[2:-2]), "CRC16: 0xF4E0",
            "DATA0 [ 80 06 00 01 00 00 12 00 ]", "SYNC: 00000001", "PID: ACK", "ACK"]
    assert (got, run.stderr) == (says, ""), (got, run.stderr)


# ---- the bit clock and the registers

def bit_ends(inc, mod, clocks, cfg=isa.LINE_ON):
    """The clock at which the unit takes the pads for a held byte and the
    clocks at which the byte's bits change the lines, from the unit alone:
    0x00 changes them in every bit."""
    line = model.Line()
    line.div, line.cfg = isa.linediv(inc, mod), cfg
    line.send(0x00)
    out, was = [], None
    for t in range(clocks):
        line.clock(0)
        if line.sending() and (was is None or (line.dp, line.dn) != was):
            out.append(t)
        was = (line.dp, line.dn) if line.sending() else None
    return out


def test_the_bit_clock_by_hand():
    """INC 1, MOD 4: four clocks a bit. INC 1, MOD 5: five. INC 3, MOD 100:
    34, 33, 33. INC 6, MOD 25, full speed at 50 MHz, which the page does
    not claim: 5, 4, 4, 4, 4, 4. The first bit is the idle before the SYNC."""
    def gaps(inc, mod, n):
        ends = bit_ends(inc, mod, 400)
        return [b - a for a, b in zip(ends, ends[1:])][:n]

    assert gaps(1, 4, 6) == [4] * 6 and gaps(1, 5, 6) == [5] * 6
    assert gaps(3, 100, 6) == [34, 33, 33, 34, 33, 33]
    assert gaps(6, 25, 7) == [5, 4, 4, 4, 4, 4, 5]
    assert len(bit_ends(0, 4, 400)) == 1                # INC 0: the bit clock stands, and the idle before the SYNC with it
    assert gaps(1, 0, 4) == [1] * 4 and gaps(9, 4, 4) == [1] * 4


def test_linediv_for():
    assert isa.linediv_for(48_000_000, 12_000_000) == isa.linediv(1, 4) == 0x0104
    assert isa.linediv_for(60_000_000, 12_000_000) == 0x0105
    assert isa.linediv_for(50_000_000, 1_500_000) == isa.linediv(3, 100) == 0x0364
    assert isa.linediv_for(50_000_000, 12_000_000) == isa.linediv(6, 25)
    with pytest.raises(AssertionError):
        isa.linediv_for(50_000_000, 9600)


def test_the_two_registers_are_engine_0s():
    chip = model.Chip(4)
    for i in (1, 2, 3):
        chip.engines[i].host_cfg2(isa.CFG2["LINEDIV"], 0x0104)
        chip.engines[i].host_cfg2(isa.CFG2["LINECFG"], 3)
    assert (chip.line.div, chip.line.cfg) == (0, 0)
    chip.engines[0].host_cfg2(isa.CFG2["LINEDIV"], 0x1234)
    chip.engines[0].host_cfg2(isa.CFG2["LINECFG"], 0xFFFE)     # only bits 0 and 1 are there
    assert (chip.line.div, chip.line.cfg) == (0x1234, 2)
    chip.engines[0].host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)     # CLR changes neither
    chip.engines[0].host_cfg(isa.CFG["POLY"], 0)
    assert (chip.line.div, chip.line.cfg) == (0x1234, 2)
    assert isa.CFG2 == {"POLYH": 0, "LINEDIV": 1, "LINECFG": 2} and (isa.LINE_ON, isa.LINE_LOW) == (1, 2)


def test_on_0_is_the_reset_state_one_clock_after_the_write():
    """The unit holds a byte and an end and is sending when ON is written
    to 0. Until the next edge it is as it was; a RECV at that edge still
    takes the byte; after it the unit is as after a reset."""
    run = unit("SET X, 1\nMOV OSR, ::X\nstop: JMP stop\nRECV 9\ngo: JMP go", FULL48, SHIFT=3, CLKDIV=1)
    run.clock(levels=dict(zip((DP, DN), usbline.wave([usb.handshake("ACK")], 4.0))))
    line, e = run.chip.line, run.e
    line.send(0x80)
    run.clock(6)
    fresh = model.Line()
    assert line.sending() and line.waits and line.ended and run.chip.pins.oe & 3 == 3
    e.host_cfg(isa.CFG["START"], 3)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    e.host_cfg2(isa.CFG2["LINECFG"], 0)
    assert line.sending() and run.chip.pins.oe & 3 == 3     # the clock between the command edge and the next
    run.clock(1)
    assert (e.isr, e.pc) == (0xD2, 4)
    keep = ("phase", "dp_was", "dn_was", "level", "seen", "packet", "zeros", "ones", "nbits", "waits", "ended", "held", "state")
    assert [getattr(line, k) for k in keep] == [getattr(fresh, k) for k in keep]
    assert run.chip.pins.oe & 3 == 0
    run.clock(40)
    assert [getattr(line, k) for k in keep] == [getattr(fresh, k) for k in keep]


# ---- RECV, SEND and CRCB

def engine(words, eng=0, on=True, **cfg):
    """A chip whose engine `eng` runs these words at a tick a clock, the unit on at 4 clocks a bit."""
    chip = model.Chip(4)
    e = chip.engines[eng]
    e.mem[:len(words)] = words
    for name, v in cfg.items():
        e.host_cfg2(isa.CFG2[name], v) if name in isa.CFG2 else e.host_cfg(isa.CFG[name], v)
    chip.engines[0].host_cfg2(isa.CFG2["LINEDIV"], 0x0104)
    chip.engines[0].host_cfg2(isa.CFG2["LINECFG"], isa.LINE_ON if on else 0)
    e.host_cfg(isa.CFG["CLKDIV"], 1)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    chip.set_input(DP, 1)
    return chip, e


def words(text):
    return asm.assemble(text).words


def test_the_three_encodings():
    assert (isa.RECV, isa.SEND, isa.CRCB) == (11, 12, 13) and isa.OPNAME[11:] == ["RECV", "SEND", "CRCB"]
    p = asm.assemble("a: RECV b [3]\nSEND\nSEND [15]\nCRCB OSR\nb: CRCB ISR [1]\nRECV 200\n.cfg LINEDIV 0x0364\n.cfg LINECFG 3")
    assert p.words == [0xB304, 0xC000, 0xCF00, 0xD000, 0xD101, 0xB0C8]
    assert p.cfg2 == {"LINEDIV": 0x0364, "LINECFG": 3} and p.cfg == {}
    for bad in ("RECV", "RECV 256", "RECV a, b", "SEND OSR", "CRCB", "CRCB X", "CRCB PIN", "CRCB OSR, ISR",
                ".cfg LINECFG 4", ".cfg LINEDIV 0x10000"):
        with pytest.raises(asm.AsmError):
            asm.assemble(bad)


def test_recv_stalls_until_something_is_there():
    chip, e = engine(words("RECV 7 [2]\nstop: JMP stop"))
    chip.clock(50)
    assert (e.pc, e.stalled, e.delay) == (0, True, 0)
    chip.line.byte, chip.line.waits = 0x99, True
    chip.clock(1)
    assert (e.pc, e.isr, e.stalled, e.delay, chip.line.waits) == (1, 0x99, False, 2, False)
    chip.clock(2)
    assert e.pc == 1 and e.delay == 0                   # its delay is paid after it
    chip.clock(1)
    assert e.pc == 1 and not e.stalled                  # the JMP


def test_recv_at_the_end_of_a_packet_is_a_jump_to_any_word():
    for target in (0, 5, 31, 32, 200, 255):
        chip, e = engine([isa.encode(isa.SET, 0, 5), isa.encode(isa.RECV, 3, target)])
        chip.clock(1)
        chip.line.ended = True
        chip.clock(1)
        assert (e.pc, e.isr, e.x, e.delay, chip.line.ended) == (target, 0, 5, 3, False)


def test_recv_at_the_last_word():
    """With a byte PC goes to word 0, by the rule of the last word; at the
    end of a packet the jump goes first."""
    for ended, want in ((False, 0), (True, 77)):
        chip, e = engine([0] * 9 + [isa.encode(isa.RECV, 0, 77)], START=isa.start_value(9, 9))
        chip.line.byte, chip.line.waits, chip.line.ended = 0x31, not ended, ended
        chip.clock(1)
        assert e.pc == want


@pytest.mark.parametrize("eng", [1, 2, 3])
def test_an_engine_without_the_unit(eng):
    """RECV stalls for good, whatever the unit holds, and SEND completes
    and sends nothing."""
    chip, e = engine(words("SEND\nSEND\nSEND\nRECV 0\nstop: JMP stop"), eng=eng)
    chip.line.byte, chip.line.waits, chip.line.ended = 0x44, True, True
    chip.clock(300)
    assert (e.pc, e.stalled, e.isr) == (3, True, 0)
    assert (chip.line.waits, chip.line.ended, chip.line.held) == (True, True, False)
    assert not any(oe & 3 for _, oe in chip.trace)


def test_send_and_recv_with_the_unit_off():
    """Engine 0 with ON = 0 is as an engine without the unit."""
    chip, e = engine(words("SET X, 1\nMOV OSR, ::X\nSEND\nSEND\nRECV 0\nstop: JMP stop"), on=False)
    chip.clock(300)
    assert (e.pc, e.stalled) == (4, True) and not chip.line.held
    assert not any(oe & 3 for _, oe in chip.trace)


def test_send_stalls_while_the_byte_before_is_held():
    """Three SENDs in a row at four clocks a bit. The first is taken at the
    next edge, the start, so the second stalls for one tick. The third waits
    until the first byte's eight bits have gone: the edge of the start, one
    bit of idle, eight bits, and the edge at which the engine sees the
    register free are 38 clocks after the first SEND."""
    chip, e = engine(words("SET X, 1\nMOV OSR, ::X\nSEND\nSEND\nSEND\nstop: JMP stop"), SHIFT=3)
    at = {}
    for t in range(80):
        pc = e.pc
        chip.clock(1)
        if e.pc != pc:
            at[pc] = t
    assert at[3] - at[2] == 2 and at[4] - at[2] == 1 + 4 + 32 + 1
    got = usbline.read([o >> DP & 1 if oe & 1 else 1 for o, oe in chip.trace] + [1] * 80,
                       [o >> DN & 1 if oe & 1 else 0 for o, oe in chip.trace] + [0] * 80, 4.0)
    assert not got or got[0][0] is None                 # the packet is not over after 80 clocks
    chip.clock(80)
    got = usbline.read([o >> DP & 1 if oe & 1 else 1 for o, oe in chip.trace],
                       [o >> DN & 1 if oe & 1 else 0 for o, oe in chip.trace], 4.0)
    assert got[0][0] == [0x80] * 3


def crc_of(byte, poly, first_bit_0, crc=None):
    crc = isa.crc_ones(poly) if crc is None else crc
    for k in (range(8) if first_bit_0 else range(7, -1, -1)):
        crc = isa.crc_step(crc, poly, byte >> k & 1)
    return crc


@pytest.mark.parametrize("source", ["OSR", "ISR"])
@pytest.mark.parametrize("shift", [0, 1, 2, 3])
def test_crcb_is_eight_bits_through_the_crc_register(source, shift):
    """Against eight steps of the rule of "CRC register", in the order the
    SHIFT bit of that register gives, for polynomials of 5, 16 and 32 bits.
    OSR and ISR are as they were."""
    rng = random.Random(shift)
    right = bool(shift & (isa.SHIFT_OUT_RIGHT if source == "OSR" else isa.SHIFT_IN_RIGHT))
    for poly in (0x14, 0xA001, 0xEDB88320):
        for _ in range(20):
            byte = rng.randrange(256)
            chip, e = engine(words(f"CRC ONES\nPULL\nMOV ISR, OSR\nCRCB {source}\nstop: JMP stop"),
                             SHIFT=shift, POLY=poly & 0xFFFF, POLYH=poly >> 16)
            e.tx.append(byte)
            chip.clock(20)
            assert e.crc == crc_of(byte, poly, right), f"{byte:#04x} poly {poly:#x}"
            assert (e.osr, e.isr, e.pc) == (byte, byte, 4)


def test_crcb_takes_eight_ticks_and_then_its_delay():
    """Output 0 goes up in the tick before the CRCB and down in the tick
    after it: it is high for 1 + 8 + delay ticks, at any CLKDIV. STALLED is
    0 all the while."""
    for div, delay in ((1, 0), (1, 3), (3, 0), (5, 2)):
        chip, e = engine(words(f"SETP PIN 0, 1\nCRCB OSR [{delay}]\nSETP PIN 0, 0\nstop: JMP stop"))
        e.host_cfg(isa.CFG["CLKDIV"], div)
        e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
        high = 0
        for _ in range(200):
            chip.clock(1)
            high += chip.pins.out & 1
            assert not e.stalled
        assert high == (1 + 8 + delay) * div, (div, delay, high)


def test_crcb_that_is_cut_off():
    """RUN = 0 in the middle: it goes on with the next bit. CLR in the
    middle: the next CRCB begins with the first bit."""
    byte, poly = 0xB7, 0xA001
    for k in range(1, 8):
        chip, e = engine(words("CRC ONES\nPULL\nCRCB OSR\nstop: JMP stop"), SHIFT=3, POLY=poly)
        e.tx.append(byte)
        chip.clock(2 + k)                               # k of the eight bits are in
        e.host_cfg(isa.CFG["CTRL"], 0)
        chip.clock(30)
        assert (e.pc, e.step) == (2, k)
        e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
        chip.clock(12)
        assert (e.pc, e.crc) == (3, crc_of(byte, poly, True))
        chip, e = engine(words("CRC ONES\nPULL\nCRCB OSR\nstop: JMP stop"), SHIFT=3, POLY=poly)
        e.tx.append(byte)
        chip.clock(2 + k)
        e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
        e.tx.append(byte)
        chip.clock(20)
        assert (e.pc, e.crc, e.step) == (3, crc_of(byte, poly, True), 0)


def test_the_word_changed_under_a_crcb():
    """The engine is stopped after three bits and the word at PC is loaded
    again. A CRCB of the other register goes on with bit 3 of that one. Any
    other instruction completes, and the CRCB after it begins with bit 0."""
    poly, osr, isr = 0xA001, 0x5C, 0xE1
    def begun():
        chip, e = engine(words("CRC ONES\nPULL\nPULL\nMOV ISR, OSR\nPULL\nCRCB OSR\nCRCB ISR\nstop: JMP stop"),
                         SHIFT=3, POLY=poly)
        e.tx.extend([0, isr, osr])
        chip.clock(5 + 3)
        e.host_cfg(isa.CFG["CTRL"], 0)
        assert (e.pc, e.step, e.osr, e.isr) == (5, 3, osr, isr)
        return chip, e

    part = isa.crc_ones(poly)
    for k in range(3):
        part = isa.crc_step(part, poly, osr >> k & 1)
    chip, e = begun()
    e.mem[5] = isa.encode(isa.CRCB, 0, 1)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(5)
    want = part
    for k in range(3, 8):
        want = isa.crc_step(want, poly, isr >> k & 1)
    assert (e.pc, e.crc) == (6, want)
    chip, e = begun()
    e.mem[5] = isa.encode(isa.SET, 0, 9)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(9)
    assert (e.pc, e.x, e.crc) == (7, 9, crc_of(isr, poly, True, part))


def test_poly_and_shift_are_read_at_every_tick_of_a_crcb():
    """SHIFT is written after four bits: the other four are taken from the
    other end."""
    byte, poly = 0x1D, 0xA001
    chip, e = engine(words("CRC ONES\nPULL\nCRCB OSR\nstop: JMP stop"), SHIFT=3, POLY=poly)
    e.tx.append(byte)
    chip.clock(2 + 4)
    e.host_cfg(isa.CFG["SHIFT"], 0)
    chip.clock(6)
    want = isa.crc_ones(poly)
    for k in (0, 1, 2, 3, 3, 2, 1, 0):
        want = isa.crc_step(want, poly, byte >> k & 1)
    assert (e.pc, e.crc) == (3, want)


def test_opcodes_14_and_15_are_still_nops():
    chip, e = engine([isa.encode(isa.SET, 0, 0x55), isa.encode(isa.CRC, 0, 0x81)]
                     + [isa.encode(op, 0, arg) for op in (14, 15) for arg in (0x00, 0x80, 0x81, 0x03, 0xFF)], POLY=0xA001)
    chip.clock(12)
    assert (e.pc, e.x, e.y, e.isr, e.osr, e.crc, e.stalled) == (12, 0x55, 0, 0, 0, 0xFFFF, False)
    assert chip.pins.out == 0 and chip.pins.oe == 0 and not chip.line.held


# ---- mockingbird/player.py, which passes over the clocks in which nothing can happen

def every_clock(text, clocks, **cfg):
    """The model on every clock, D+ high -> (changes of the pads as Player lists them, the engine)"""
    chip = model.Chip()
    chip.load(asm.assemble(text), **cfg)
    chip.start()
    chip.set_input(DP, 1)
    chip.clock(clocks)
    pads = [(0, 0, 0)]
    for t, now in enumerate(chip.trace):
        if now != pads[-1][1:]:
            pads.append((t + 1, *now))
    return pads, chip.engines[0]


def test_the_player_passes_over_no_clock_of_a_unit_that_is_on():
    """The program sits in a loop while the unit sends its byte: with the
    unit on, the bit clock runs on every clock, and Player's pads are those
    of the model on every clock."""
    text = ".cfg SHIFT 3\n.cfg CLKDIV 1\nSET X, 1\nMOV OSR, ::X\nSEND\nstop: JMP stop"
    cfg = dict(LINEDIV=isa.linediv(1, 4), LINECFG=isa.LINE_ON)
    pads, e = every_clock(text, 200, **cfg)
    p = Player(text, **cfg).play({DP: [(0, 1)]}, 200)
    assert len(pads) > 10 and p.pads == pads and (p.engine.pc, p.engine.osr) == (e.pc, e.osr)


def test_the_player_counts_the_bits_of_a_crcb():
    """A CRCB of a 0 byte into a CRC register of 0 changes nothing but its
    own bit number for eight ticks: Player does not take it for a loop."""
    text = ".cfg CLKDIV 3\nCRCB OSR\nSET X, 5\nstop: JMP stop"
    pads, e = every_clock(text, 100)
    p = Player(text).play({DP: [(0, 1)]}, 100)
    assert (e.pc, e.x) == (2, 5) and (p.engine.pc, p.engine.x, p.engine.step) == (e.pc, e.x, e.step) and p.pads == pads


# ---- lines in continuous time: what the standard allows a line, and what the unit reads of it
#
# USB 2.0: a receiver must read edges up to 18.5 ns out of place between two that follow each other and 9 ns
# between two of the same direction (7.1.15.1, table 7-9; a sender's own limits are 3.5 and 4 ns); both lines may
# be low for up to 14 ns where they cross, 210 ns at low speed, and a receiver must not take that for an end
# (7.1.4); and an end of 82 ns, 670 ns at low speed, must be accepted (7.1.13.2.1, table 7-9 note 13). The unit
# reads D+ alone, once a bit, and does not do all of that. These tests hold what it does from both sides.

CLOCK_NS = {FULL48: 1e3 / 48, FULL60: 1e3 / 60, LOW50: 20.0}
BIT_NS = {FULL48: 1e3 / 12, FULL60: 1e3 / 12, LOW50: 1e3 / 1.5}


def line_ns(packet, speed, rate=0.0, late=lambda n: 0.0, both_low=0.0, end=None, end_at=0.0):
    """One packet as [(ns, D+, D-)], every change of a line. rate: the
    sender's bit against the nominal one. late(n): the ns that the n-th
    crossing of the two lines comes late. both_low: the ns for which both
    lines are low at each crossing, or a function of n that gives them;
    the falling line goes half of it early and the rising one half of it
    late, and with a negative number both lines are high for so long. end:
    both lines low for so many ns in place of the two bits, from end_at ns
    after its place."""
    low = SPEEDS[speed][3]
    bit, j, levels = BIT_NS[speed] * (1 + rate), usbline.j_level(low), usbline.bit_levels(packet, low)
    body, lead = (levels if end is None else levels[:-3]), 4 * BIT_NS[speed]
    was, changes, n = j, [], 0
    for i, now in enumerate(body):
        if now == was:
            continue
        if (0, 0) in (now, was):                        # into the end and out of it: both lines at once
            changes += [(lead + i * bit, w, now[w]) for w in (0, 1) if now[w] != was[w]]
        else:
            gap = both_low(n) if callable(both_low) else both_low
            t, n = lead + i * bit + late(n), n + 1
            changes += [(t + (-gap / 2 if now[w] == 0 else gap / 2), w, now[w]) for w in (0, 1)]
        was = now
    if end is not None:
        t = lead + len(body) * bit + end_at
        changes += [(t, 0, 0), (t, 1, 0), (t + end, 0, j[0]), (t + end, 1, j[1])]
    at, out = list(j), []
    for t, w, v in sorted(changes, key=lambda c: c[0]):
        at[w] = v
        out.append((t, at[0], at[1]))
    return out


def misread(speed, packet, phases=8, **kw):
    """The line of line_ns(), looked at by the chip's clock at `phases`
    places of the clock against the line -> at how many of them RECORD
    does not get exactly this packet and one end, that end within three
    bit times of the edge at which both lines go low."""
    low, clock = SPEEDS[speed][3], CLOCK_NS[speed]
    changes, bad = line_ns(packet, speed, **kw), 0
    both_low = max(t for t, dp, dn in changes if (dp, dn) == (0, 0))     # the end begins
    for k in range(phases):
        dp, dn, i, at, t = [], [], 0, usbline.j_level(low), clock * k / phases
        while t <= changes[-1][0] + 12 * BIT_NS[speed]:
            while i < len(changes) and changes[i][0] <= t:
                at, i = changes[i][1:], i + 1
            dp.append(at[0])
            dn.append(at[1])
            t += clock
        got, rest, ends = listen(speed, dp, dn)
        late = ends and ends[0] * clock > both_low + 3 * BIT_NS[speed]
        bad += got != [packet[1:]] or bool(rest) or bool(late)
    return bad


def in_turn(ns, rng):
    """Crossings early and late in turn: two that follow each other are ns apart from their places."""
    first = rng.choice((-1, 1))
    return lambda n: first * ns / 2 * (1 if n % 2 else -1)


def within(nxt, pair, rng):
    """Crossings anywhere the two limits allow, most of them at an end of what is allowed."""
    e = [0.0, 0.0]

    def late(n):
        while len(e) < n + 3:
            lo, hi = max(e[-1] - nxt, e[-2] - pair, -nxt), min(e[-1] + nxt, e[-2] + pair, nxt)
            e.append(rng.choice((lo, hi, rng.uniform(lo, hi))))
        return e[n + 2]
    return late


def lost(speed, late, both_low, seeds=3, packets=EDGE):
    low = SPEEDS[speed][3]
    return sum(misread(speed, p, late=late(random.Random(s)), both_low=both_low, rate=random.Random(s).choice((-1, 1)) * RATE[low])
               for p in packets for s in range(seeds))


def test_a_sender_within_its_own_limits_is_read_with_the_lines_apart_at_every_crossing():
    """A port with no hub before it: edges within 3.5 ns and 4 ns at full
    speed, and a host's port at low speed within 25 and 14 ns (table 7-10),
    with both lines low for the longest the standard allows at every
    crossing."""
    assert lost(FULL48, lambda rng: within(3.5, 4, rng), 14) == 0
    assert lost(FULL60, lambda rng: within(3.5, 4, rng), 14) == 0
    assert lost(LOW50, lambda rng: within(25, 14, rng), 210, seeds=2) == 0


def one_way(ns, first=0, other=0.0):
    """Both lines low for ns at every second crossing and for `other` at the
    others; a time below 0 is both lines high for that long."""
    return lambda n: ns if n % 2 == first else other


def test_the_worst_edges_with_both_lines_low_at_every_crossing_are_read():
    """The first "must" of the standard (7.1.4, table 7-9): edges 18.5 ns
    out of place between two, 9 ns between two of a direction, and both
    lines low for 14 ns where they cross, which is not an end. A line that
    falls sets the bit clock, and it falls at the same place of every
    crossing, so the time both are low costs nothing."""
    for speed in (FULL48, FULL60):
        assert lost(speed, lambda rng: in_turn(18.5, rng), 14) == 0
        assert lost(speed, lambda rng: within(18.5, 9, rng), 14) == 0
    assert lost(FULL48, lambda rng: in_turn(19.0, rng), 0) == 0
    assert lost(FULL48, lambda rng: in_turn(19.0, rng), 14) == 0
    assert lost(FULL48, lambda rng: in_turn(19.0, rng), 30) == 0         # more than twice what is allowed
    assert lost(FULL48, lambda rng: in_turn(19.0, rng), -14) == 0        # both lines high in place of low
    assert lost(FULL48, lambda rng: in_turn(20.9, rng), 0) > 0           # a clock of jitter is the end of it
    assert lost(FULL60, lambda rng: in_turn(30.0, rng), 14) == 0


def test_crossings_that_differ_one_way_and_the_other_are_not_read_in_full():
    """What stays open: the two kinds of crossing, J to K and K to J,
    differ. The line that falls is then early at every second crossing by
    half the difference, with both low counted above 0 and both high below
    0, on top of the edges. Both low for 14 ns one way only, or both high
    for 14 ns one way only: 12 ns of edges are read at 48 MHz, not the
    standard's 18.5; at 60 MHz 24. Both low for 14 ns one way and both
    high for 14 ns the other, one line 14 ns late in both directions: 5 ns
    at 48 MHz and 17.5 at 60 MHz. A sender within its own limits is read
    in each of them."""
    for first in (0, 1):
        for ns, other in ((14, 0), (-14, 0), (7, -7)):
            assert lost(FULL48, lambda rng: in_turn(12.0, rng), one_way(ns, first, other)) == 0
            assert lost(FULL48, lambda rng: within(3.5, 4, rng), one_way(ns, first, other)) == 0    # a sender's own limits
            assert lost(FULL60, lambda rng: in_turn(24.0, rng), one_way(ns, first, other)) == 0
        assert lost(FULL48, lambda rng: in_turn(15.0, rng), one_way(7, first)) == 0
        assert lost(FULL60, lambda rng: in_turn(18.5, rng), one_way(14, first)) == 0
        assert lost(FULL60, lambda rng: within(18.5, 9, rng), one_way(14, first)) == 0
        assert lost(FULL48, lambda rng: in_turn(5.0, rng), one_way(14, first, -14)) == 0
        assert lost(FULL48, lambda rng: within(3.5, 4, rng), one_way(14, first, -14)) == 0
        assert lost(FULL60, lambda rng: in_turn(17.5, rng), one_way(14, first, -14)) == 0
        assert lost(FULL60, lambda rng: within(3.5, 4, rng), one_way(14, first, -14)) == 0
    both = lambda speed, late, ns, other: sum(lost(speed, late, one_way(ns, first, other)) for first in (0, 1))
    assert both(FULL48, lambda rng: in_turn(18.5, rng), 14, 0) > 0       # allowed, and not read
    assert both(FULL48, lambda rng: in_turn(18.5, rng), -14, 0) > 0
    assert both(FULL48, lambda rng: in_turn(7.0, rng), 14, -14) > 0
    assert both(FULL60, lambda rng: in_turn(18.5, rng), 14, -14) > 0


def test_what_a_low_speed_receiver_must_read_is_read():
    """A device's receiver must read edges 75 ns out of place between two
    and 45 ns between two of a direction, a host's 152 and 200 ns; both
    lines may be low for 210 ns at a crossing (table 7-10, 7.1.4)."""
    assert lost(LOW50, lambda rng: within(75, 45, rng), 210, seeds=2) == 0
    assert lost(LOW50, lambda rng: within(152, 200, rng), 210, seeds=2) == 0
    assert lost(LOW50, lambda rng: in_turn(152, rng), 210, seeds=2) == 0
    assert lost(LOW50, lambda rng: in_turn(230, rng), 210, seeds=2) == 0
    assert lost(LOW50, lambda rng: in_turn(75, rng), 0, seeds=2) == 0
    for first in (0, 1):                                                 # and at every second crossing only
        assert lost(LOW50, lambda rng: in_turn(75, rng), one_way(210, first), seeds=2) == 0
        assert lost(LOW50, lambda rng: in_turn(125, rng), one_way(210, first), seeds=2) == 0
        assert lost(LOW50, lambda rng: within(25, 14, rng), one_way(210, first), seeds=2) == 0
        assert lost(LOW50, lambda rng: in_turn(25, rng), one_way(210, first, -210), seeds=2) == 0    # low one way, high the other
        assert lost(LOW50, lambda rng: within(25, 14, rng), one_way(210, first, -210), seeds=2) == 0
    assert sum(lost(LOW50, lambda rng: in_turn(152, rng), one_way(210, first), seeds=2) for first in (0, 1)) > 0  # allowed, and not read
    assert sum(lost(LOW50, lambda rng: in_turn(75, rng), one_way(210, first, -210), seeds=2) for first in (0, 1)) > 0


def ends_missed(speed, width, packets, step, phases=16):
    missed, at = 0, -2.0
    while at <= 2 * BIT_NS[speed] - width + 5.0:
        missed += sum(misread(speed, p, phases, end=width, end_at=at) for p in packets)
        at += step
    return missed


def test_how_short_an_end_may_be():
    """The second "must" of the standard (table 7-9, note 13): a receiver
    must accept both lines low for 82 ns as the end of a packet, 670 ns at
    low speed. Where the lines go low one of them falls and sets the bit
    clock, whatever the level before was, so the look comes half a bit
    into the end: at most three clocks at 48 and 60 MHz, 18 at low speed.
    Every end that long is taken, wherever it falls against the clock."""
    d_low, d_high = [usb.handshake("ACK"), usb.handshake("NAK")], [usb.data("DATA0", [1, 2]), usb.data("DATA0", [0xCF, 0xF9])]
    for p in d_low:
        assert usbline.bit_levels(p)[-4] == (0, 1)
    for p in d_high:
        assert usbline.bit_levels(p)[-4] == (1, 0)
    for speed, least in ((FULL48, 63), (FULL60, 51)):
        assert ends_missed(speed, 82, d_low + d_high, 1.0) == 0
        assert ends_missed(speed, least, d_low + d_high, 1.0) == 0
        assert ends_missed(speed, least - 14, d_low + d_high, 1.0) > 0   # shorter than three clocks: missed in some places
    low = [usb.data("DATA0", [1, 2]), usb.handshake("ACK")]
    assert {usbline.bit_levels(p, True)[-4][0] for p in low} == {0, 1}   # one ends with D+ low, one with D+ high
    assert ends_missed(LOW50, 670, low, 10.0) == 0
    assert ends_missed(LOW50, 365, low, 10.0) == 0
    assert ends_missed(LOW50, 330, low, 10.0) > 0


# clocks both lines are low at a crossing, and high, and clocks the line that rises comes before its place
APART = {FULL48: (2, 1, 2), FULL60: (2, 1, 3), LOW50: (10, 10, 20)}


@pytest.mark.parametrize("speed", SPEEDS)
def test_lines_that_cross_apart_on_whole_clocks(speed):
    """The same two things with every edge on a whole clock, as the chip
    tests at the pins can put them: both lines low for two clocks or high
    for one at every crossing of a full-speed packet, ten clocks at low
    speed, a line that rises up to half a bit before its place, so that
    both lines are high at a look and the level has to stay, and an end
    of three clocks (18 at low speed) that begins a clock before its
    place. Both lines high for two clocks of four behind a crossing is not
    read: the line that falls is then half a bit late, and the look at
    the last bit meets the end of the packet."""
    _, _, per, low, _ = SPEEDS[speed]
    (low_for, high_for, early), end = APART[speed], 18 if low else 3
    for packet in (usb.handshake("ACK"), usb.handshake("NAK"), usb.data("DATA0", [1, 2]), usb.data("DATA1", [0xFF] * 3)):
        for shift in (0.0, 0.5):
            dp, dn = usbline.wave([packet], per, low, shift=shift)
            lines = {"as they are": (dp, dn)}
            for k in range(1, low_for + 1):
                lines[f"both low for {k} clocks at every crossing"] = usbline.apart(dp, dn, low_for=k)
            for k in range(1, high_for + 1):
                lines[f"both high for {k} clocks at every crossing"] = usbline.apart(dp, dn, high_for=k)
            for k in range(1, early + 1):
                lines[f"the line that rises {k} clocks early at every crossing"] = usbline.apart(dp, dn, early=k)
            for early in (0, 1):
                lines[f"an end of {end} clocks, {early} clocks early"] = usbline.short_end(dp, dn, end, early, low)
            for what, (a, b) in lines.items():
                got, rest, ends = listen(speed, a, b)
                assert (got, rest, len(ends)) == ([packet[1:]], [], 1), f"{speed}, {hexes(packet)}, {what}"
    if speed == FULL48:
        a, b = usbline.apart(*usbline.wave([usb.handshake("ACK")], per, low), high_for=2)
        assert listen(speed, a, b)[0] != [usb.handshake("ACK")[1:]]


def test_apart_and_short_end_make_the_lines_they_say():
    j, k = (1, 0), (0, 1)
    dp, dn = zip(*[j] * 4 + [k] * 4 + [j] * 4 + [(0, 0)] * 8 + [j] * 4)
    low = list(zip(*usbline.apart(dp, dn, low_for=2)))
    assert low[4:8] == [(0, 0), (0, 0), k, k] and low[8:12] == [(0, 0), (0, 0), j, j] and low[12:] == list(zip(dp, dn))[12:]
    high = list(zip(*usbline.apart(dp, dn, high_for=1)))
    assert high[4:8] == [(1, 1), k, k, k] and high[8:12] == [(1, 1), j, j, j] and high[12:] == list(zip(dp, dn))[12:]
    soon = list(zip(*usbline.apart(dp, dn, early=2)))
    assert soon[:2] == [j, j] and soon[2:8] == [(1, 1), (1, 1), k, k, (1, 1), (1, 1)] and soon[8:] == list(zip(dp, dn))[8:]
    short = list(zip(*usbline.short_end(dp, dn, 3, early=1)))
    assert short[:11] == list(zip(dp, dn))[:11] and short[11:14] == [(0, 0)] * 3 and short[14:] == [j] * 10


@pytest.mark.parametrize("speed", SPEEDS)
def test_one_more_bit_time_before_the_end(speed):
    """A hub may stretch the last bit by a bit time before the end (USB
    2.0, 7.1.9). The unit shifts one bit more into a byte it never
    finishes, or counts a seventh 1: the packet and its one end are the
    same."""
    _, _, per, low, _ = SPEEDS[speed]
    for p in EDGE:
        levels = usbline.bit_levels(p, low)
        dp, dn = usbline.wave([levels[:-3] + [levels[-4]] + levels[-3:]], per, low)
        got, rest, _ = listen(speed, dp, dn)
        assert (got, rest) == ([p[1:]], []), (hexes(p), texts(got))


def test_the_rest_of_a_broken_packet_can_pass_for_a_packet():
    """After a seventh 1 the unit looks for a SYNC at once. Three 0 bits
    and a 1 in what is left of the same packet are one: the program gets
    an end, then bytes that no packet began with, then another end. The
    second half of the PID, the length and the CRC are its to check."""
    broken = usbline.bit_levels([0x80, 0x4B, 0xFF, 0x08, 0x69, 0x00, 0x10], False, stuff=False)
    got, rest, _ = listen(FULL48, *usbline.wave([broken], 4.0, tail=20))
    assert got[0] == [0x4B] and len(got) == 2 and got[1] and not rest, texts(got)


def send_after(d):
    """A program whose SEND comes d ticks after the RECV that took the end of a packet, a tick at every clock."""
    wait = "NOP [15]\n" * ((d - 1) // 16) + (f"NOP [{(d - 1) % 16 - 1}]\n" if (d - 1) % 16 else "")
    return f".cfg SHIFT 3\n.cfg CLKDIV 1\nSET X, 1\nMOV OSR, ::X\na: RECV e\nJMP a\ne: {wait}SEND\nstop: JMP stop"


def first_edge(run, n, low):
    """-> the clock at which the unit takes the pads, and the one of the first edge of its SYNC, in the last n clocks."""
    trace = run.chip.trace[-n:]
    taken = next(t for t, (_, oe) in enumerate(trace) if oe & 3 == 3)
    return taken, next(t for t in range(taken, len(trace)) if trace[t][0] >> DP & 1 != usbline.j_level(low)[0])


def answer(speed, d):
    """The host's lines change at the chip's clock -> the bit times from
    the edge at which the host's end leaves both lines low to the first
    edge of the answer's SYNC, and to the clock at which the unit takes
    the pads. This is the least: a change of the host's that comes later
    between two clocks is read at the same one."""
    _, _, per, low, _ = SPEEDS[speed]
    run = unit(send_after(d), speed)
    dp, dn = usbline.wave([usb.handshake("ACK")], per, low, tail=300)
    run.clock(levels={DP: dp, DN: dn})
    end = usbline.read(dp, dn, per, low)[0][2][-1]
    taken, first = first_edge(run, len(dp), low)
    return (first - end) / per, (taken - end) / per


def answers(speed, d, ends, phases=5):
    """The host's lines in continuous time, its end as long as each of
    `ends` in ns, looked at by the chip's clock at `phases` places -> the
    least and the most bit times from the edge at which the host's end
    leaves both lines low to the first edge of the answer's SYNC."""
    low, clock, out = SPEEDS[speed][3], CLOCK_NS[speed], []
    for packet in (usb.handshake("ACK"), usb.data("DATA0", [0xCF, 0xF9])):     # D+ low and D+ high before the end
        for end in ends:
            changes = line_ns(packet, speed, end=end)
            for k in range(phases):
                dp, dn, i, at, t = [], [], 0, usbline.j_level(low), clock * k / phases
                while t <= changes[-1][0] + (d + 80) * clock + 12 * BIT_NS[speed]:
                    while i < len(changes) and changes[i][0] <= t:
                        at, i = changes[i][1:], i + 1
                    dp.append(at[0])
                    dn.append(at[1])
                    t += clock
                run = unit(send_after(d), speed)
                run.clock(levels={DP: dp, DN: dn})
                out.append((clock * k / phases + first_edge(run, len(dp), low)[1] * clock - changes[-1][0]) / BIT_NS[speed])
    return min(out), max(out)


def test_when_an_answer_is_on_the_line():
    """The standard: a device answers 2 to 6.5 bit times after the end of
    the host's packet (USB 2.0, 7.1.18.1). The unit keeps no such time. A
    SEND right after the RECV has the pads before the host's end is over,
    and the first edge of its SYNC comes 0.75 bit times after it at 48
    MHz, or up to a clock later. The section gives the ticks a program
    has to count."""
    assert answer(FULL48, 1) == (0.75, -0.25)
    assert [answer(FULL48, d)[0] for d in (5, 6, 24, 25)] == [1.75, 2.0, 6.5, 6.75]
    assert [round(answer(FULL60, d)[0], 2) for d in (1, 8, 9, 31, 32)] == [0.4, 1.8, 2.0, 6.4, 6.6]
    low = [answer(LOW50, d)[0] for d in (1, 78, 79, 228, 229)]
    assert low[0] < 0 and low[1] < 2.0 <= low[2] and low[3] <= 6.5 < low[4], low
    for speed, d in ((FULL48, 6), (FULL60, 9), (LOW50, 79)):
        assert 0.95 < answer(speed, d)[1] < 1.05        # the pads are taken a bit time after the host's end
    assert abs(answer(LOW50, 100)[0] - (100 / 33.3 - 0.36)) < 0.02


def test_the_ticks_that_keep_an_answer_in_time():
    """The host's edge falls anywhere between two clocks, and its end is
    160 to 175 ns long, 1.25 to 1.50 us at low speed (USB 2.0, table 7-9
    and 7-10). The look that sets ENDED is counted from the start of that
    end, so a longer end has the answer earlier after it. These are the
    counts the section gives, and the first ones outside them."""
    full, slow = (160.0, 175.0), (1250.0, 1500.0)
    least, most = answers(FULL48, 6, (1e3 / 6,), 10)
    assert abs(least - 2.0) < 1e-6 and 2.2 < most < 2.25 + 1e-6         # an end of two bit times: 0.5 + d / 4, and a clock
    for speed, ends, ok, out in ((FULL48, full, (7, 22), (6, 23)), (FULL60, full, (10, 30), (9, 31)), (LOW50, slow, (88, 222), (86, 224))):
        for d in ok:
            least, most = answers(speed, d, ends)
            assert 2.0 <= least and most <= 6.5, (speed, d, least, most)
        assert answers(speed, out[0], ends)[0] < 2.0 and answers(speed, out[1], ends)[1] > 6.5, (speed, out)
