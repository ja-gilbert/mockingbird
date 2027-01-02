"""An nRF24L01+ 2.4 GHz radio and an ENC28J60 Ethernet controller on the SPI
controller of programs/spi_master.s as it shipped. Written by Claude; see
docs/ai-use.md. No program is new here; the parts are simulated in
mockingbird/netparts.py.

An instruction of either part is one frame of the program: a count and that
many bytes with CS low around them. Both run at CLKDIV 3, 2.78 MHz. Where
sigrok-cli is installed, its nrf24l01 and enc28j60 decoders name the
instructions on top of its spi decoder.

What is not here: neither part has been on the pins. The radio's CE pin and
the interrupt pins are not on the SPI port: the tests set CE themselves, and
the host asks for the flags. The waits, 1.5 ms after the radio's power up,
10 us of CE for a payload, 1 ms after the controller's reset and 10.24 us for
a PHY register, are the host's to make."""
import random
import zlib

import pytest

from mockingbird import netparts
from test_spi_parts import CS, MISO, MOSI, SCK, SIGROK, Watched, ran, sigrok

DIV = 3
PINS = (CS, SCK, MOSI, MISO)
needs_sigrok = pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")


# ---- the radio

ADDRESS = [0x12, 0x34, 0x56, 0x78, 0x9A]
NOP = [0xFF]


def setup(listen, width, channel=76):
    """Power down, channel, the address for sending and for pipe 0, the
    width of a payload, the old flags and FIFOs cleared, power up."""
    return [[0x20, 0x08], [0x25, channel], [0x30, *ADDRESS], [0x2A, *ADDRESS], [0x31, width], [0x27, 0x70], [0xE1], [0xE2], [0x20, 0x0B if listen else 0x0A]]


def test_the_radio_after_power_up():
    """The first byte that comes back is STATUS, 0x0E, with any
    instruction; registers of one and of five bytes read as the data sheet
    gives them, low byte first."""
    radio = netparts.Radio(*PINS)
    r, back = ran(radio, [NOP, [0x00, 0], [0x05, 0], [0x10] + [0] * 5, [0x17, 0]], DIV)
    assert [answer[0] for answer in back] == [0x0E] * 5
    assert [answer[1:] for answer in back] == [[], [0x08], [0x02], [0xE7] * 5, [0x11]]


@pytest.mark.parametrize("width", [1, 7, 32])
def test_a_payload_from_radio_to_radio(width):
    """One radio is set to listen and one to send, each by its own host.
    The payload goes over, the sender's flag says it was acknowledged, the
    host clears it, and the other host reads the payload and its pipe."""
    payload = [(41 * k + width) & 0xFF for k in range(width)]
    listener = netparts.Radio(*PINS)
    r_listener, back = ran(listener, setup(True, width) + [[0x00, 0], [0x0A] + [0] * 5], DIV)
    assert back[-2][1] == 0x0B and back[-1][1:] == ADDRESS
    listener.ce = 1
    sender = netparts.Radio(*PINS, peer=listener, airtime=20000)
    r, _ = ran(sender, setup(False, width), DIV)
    sender.ce = 1
    r, back = ran(sender, [[0xA0, *payload], NOP], DIV, r=r)
    assert back[1] == [0x0E]                                # still on the air
    r.clock(20000, device=sender)
    r, back = ran(sender, [NOP, [0x27, 0x20], NOP, [0x17, 0]], DIV, r=r)
    assert [answer[0] for answer in back] == [0x2E, 0x2E, 0x0E, 0x0E] and back[3][1] == 0x11
    listener.ce = 0                                         # as the data sheet's example: standby, then the payload
    r_listener, back = ran(listener, [NOP, [0x61] + [0] * width, [0x27, 0x40], NOP], DIV, r=r_listener)
    assert back[0] == [0x40] and back[1][1:] == payload and back[3] == [0x0E]
    assert sender.faults == listener.faults == []


def test_nobody_listens():
    """Another channel: after its tries the radio gives up, and STATUS says
    so. The payload is still there. Clearing the flag is not enough to try
    it again: CE has to go low and high."""
    listener = netparts.Radio(*PINS)
    ran(listener, setup(True, 4, channel=77), DIV)
    listener.ce = 1
    sender = netparts.Radio(*PINS, peer=listener)
    r, _ = ran(sender, setup(False, 4), DIV)
    sender.ce = 1
    r, back = ran(sender, [[0xA0, 1, 2, 3, 4], NOP], DIV, r=r)
    assert back[1] == [0x1E]
    listener.r[0x05] = [76]
    r, back = ran(sender, [[0x27, 0x10], NOP, [0x17, 0]], DIV, r=r)
    assert back[1] == [0x0E] and back[2][1] == 0x01 and listener.rx == []
    sender.ce = 0
    r.clock(500, device=sender)                             # CE is low for 10 us
    sender.ce = 1
    r, back = ran(sender, [NOP, NOP], DIV, r=r)
    assert back[1] == [0x2E] and listener.rx == [(0, [1, 2, 3, 4])]


@needs_sigrok
def test_sigrok_reads_the_radio(tmp_path):
    listener = netparts.Radio(*PINS)
    ran(listener, setup(True, 5), DIV)
    listener.ce = 1
    sender = Watched(netparts.Radio(*PINS, peer=listener))
    sender.part.ce = 1
    r, _ = ran(sender, setup(False, 5) + [[0xA0, *b"hello"], NOP], DIV)
    r.miso = sender.miso
    said = sigrok(tmp_path, r, "nrf24l01")
    for text in ('Cmd W_REGISTER: RF_CH = "4C"', 'Cmd W_REGISTER: TX_ADDR = "9A78563412"', 'Cmd W_REGISTER: CONFIG = "0A"', 'TX payload = "hello"', 'Reg STATUS = "2E"'):
        assert text in said, said
    assert not [text for text in said if text in ("unknown command", "excess byte", "missing data bytes")], said


# ---- the Ethernet controller

ECON1, ECON2, ESTAT, EIR = 0x1F, 0x1E, 0x1D, 0x1C
MAC = bytes([0x02, 0x00, 0x00, 0x12, 0x34, 0x56])
RX_END, TX_AT = 0x0BFF, 0x0C00


def wcr(register, *values):
    """Writes of one register or a low and high pair."""
    return [[0x40 | register + k, value] for k, value in enumerate(values)]


def phy(register, word):
    """A write of a PHY register by way of the MII, and a look at the busy
    bit. Starts and ends in bank 2."""
    return wcr(0x14, register) + wcr(0x16, word & 0xFF, word >> 8) + netparts.bank(3) + [[0x0A, 0, 0]] + netparts.bank(2)


def start():
    """Receive buffer from 0 to 0x0BFF, where the errata want it, and the
    data sheet's steps for half duplex: in the MAC reception, frames padded
    and given a CRC, DEFER, the gaps between frames, the longest frame, the
    address; in the PHY half duplex, and no loop of the part's own frames
    back to it; then reception on."""
    return (netparts.bank(0) + wcr(0x08, 0, 0) + wcr(0x0A, RX_END & 0xFF, RX_END >> 8) + wcr(0x0C, RX_END & 0xFF, RX_END >> 8)
            + netparts.bank(2) + wcr(0x00, 0x01) + wcr(0x02, 0x32, 0x40, 0x12) + wcr(0x06, 0x12, 0x0C) + wcr(0x0A, 0xEE, 0x05) + phy(0x00, 0x0000) + phy(0x10, 0x0100)
            + netparts.bank(3) + [[0x40 | register, MAC[k]] for k, register in enumerate((4, 5, 2, 3, 0, 1))] + [[0x9F, 0x04]])


def send(frame):
    """The frame written behind its control byte, in instructions of up to
    255 bytes of data, and sent, after the reset of the transmit logic that
    the errata want before every frame."""
    data = b"\0" + frame
    end = TX_AT + len(frame)
    return (netparts.bank(0) + wcr(0x02, TX_AT & 0xFF, TX_AT >> 8) + [[0x7A, *data[k:k + 255]] for k in range(0, len(data), 255)]
            + wcr(0x04, TX_AT & 0xFF, TX_AT >> 8) + wcr(0x06, end & 0xFF, end >> 8) + [[0x9F, 0x80], [0xBF, 0x80], [0xBC, 0x0A], [0x9F, 0x08]])


def arp():
    """Who has 192.168.1.1? Tell 192.168.1.2."""
    return b"\xff" * 6 + MAC + bytes([8, 6, 0, 1, 8, 0, 6, 4, 0, 1]) + MAC + bytes([192, 168, 1, 2]) + b"\0" * 6 + bytes([192, 168, 1, 1])


def test_the_controller_says_who_it_is():
    """After a reset the clock is ready; the revision is a register of bank
    3; a register of the PHY comes by way of the MII, with the busy bit
    polled. MAC and MII registers come after a dummy byte."""
    part = netparts.Ethernet(*PINS, busy=4000)
    r, back = ran(part, [[0xFF], [ESTAT, 0]] + netparts.bank(3) + [[0x12, 0]] + netparts.bank(2) + wcr(0x14, 0x02) + wcr(0x12, 0x01) + netparts.bank(3) + [[0x0A, 0, 0]], DIV)
    assert back[1][1] & 1 == 1 and back[4][1] == 6 and back[-1][2] == 1
    r.clock(4000, device=part)
    r, back = ran(part, [[0x0A, 0, 0]] + netparts.bank(2) + wcr(0x12, 0x00) + [[0x18, 0, 0], [0x19, 0, 0]], DIV, r=r)
    assert back[0][2] == 0 and back[-2][2] | back[-1][2] << 8 == 0x0083 and part.faults == []


@pytest.mark.parametrize("length", [42, 300, 1514])
def test_a_frame_goes_out(length):
    """An ARP request, padded by the part to 60 bytes, and frames that take
    two and six instructions to write, the last the longest that Ethernet
    has. The CRC is the part's. The host then reads the flag that the
    frame is out and the status that the part writes: the length, and in
    the two bytes after it bit 23, sent, bit 22, a type above 1500, and bit
    25, to all."""
    rng = random.Random(length)
    frame = arp() if length == 42 else arp()[:12] + bytes([0x88, 0xB5]) + bytes(rng.randrange(256) for _ in range(length - 14))
    part = netparts.Ethernet(*PINS)
    status = TX_AT + len(frame) + 1
    r, back = ran(part, start() + send(frame) + [[EIR, 0]] + wcr(0x00, status & 0xFF, status >> 8) + [[0x3A] + [0] * 7], DIV)
    whole = frame.ljust(60, b"\0")
    assert part.sent == [whole + zlib.crc32(whole).to_bytes(4, "little")]
    assert back[-4][1] & 0x0A == 0x08 and back[-1][1] | back[-1][2] << 8 == len(whole) + 4 and back[-1][3:5] == [0xC0, 0x02]
    assert part.faults == [] and part.phy[0x00] == 0 and part.phy[0x10] == 0x0100


def test_after_a_reset_and_who_gets_a_frame():
    """Four register pairs as the data sheet gives them after a reset. Set
    up, the part takes a frame for its address and one for all, and none
    for a neighbour, whose address is another order of the same bytes."""
    part = netparts.Ethernet(*PINS)
    r, back = ran(part, [[0x08, 0], [0x09, 0], [0x0C, 0], [0x0D, 0]] + netparts.bank(1) + [[0x18, 0]] + netparts.bank(2) + [[0x0A, 0, 0], [0x0B, 0, 0]], DIV)
    assert [back[k][-1] for k in (0, 1, 2, 3, 6, 9, 10)] == [0xFA, 0x05, 0xFA, 0x05, 0xA1, 0x00, 0x06]
    assert not part.arrives(arp())                          # reception is not on yet
    ran(part, start(), DIV, r=r)
    assert [part.arrives(to + arp()[6:]) for to in (MAC, b"\xff" * 6, MAC[::-1])] == [True, True, False] and part.faults == []


def test_two_frames_come_in():
    """The count of waiting packets, the six bytes in front of each frame,
    the frame, and the buffer given back up to the byte before the next
    frame, an odd number as the errata want; then the second, found by the
    pointer in front of the first."""
    part = netparts.Ethernet(*PINS)
    r, _ = ran(part, start(), DIV)
    frames = [MAC + arp()[6:], MAC + b"\x02\x00\x00\x00\x00\x01\x88\xb5" + bytes(range(77))]
    assert all(part.arrives(frame) for frame in frames)
    at, got = 0, []
    for left in (2, 1):
        r, back = ran(part, netparts.bank(1) + [[0x19, 0]] + netparts.bank(0) + wcr(0x00, at & 0xFF, at >> 8) + [[0x3A] + [0] * 6], DIV, r=r)
        assert back[2][1] == left
        head = back[-1][1:]
        after, count = head[0] | head[1] << 8, head[2] | head[3] << 8
        assert head[4:] == [0xC0, 0]                        # received well, a type above 1500, for this part alone
        given = after - 1 if after else RX_END
        r, back = ran(part, [[0x3A] + [0] * count] + wcr(0x0C, given & 0xFF, given >> 8) + [[0x9E, 0x40]], DIV, r=r)
        data = bytes(back[0][1:])
        assert zlib.crc32(data[:-4]) == int.from_bytes(data[-4:], "little")
        got.append(data[:-4])
        at = after
    assert got == [frame.ljust(60, b"\0") for frame in frames]
    r, back = ran(part, netparts.bank(1) + [[0x19, 0]], DIV, r=r)
    assert back[-1][1] == 0 and part.faults == []


@needs_sigrok
def test_sigrok_reads_the_controller(tmp_path):
    """The decoder follows the bank and warns when a register is read with
    the wrong number of bytes, or one that does not exist."""
    part = Watched(netparts.Ethernet(*PINS))
    r, _ = ran(part, [[0xFF]] + netparts.bank(3) + [[0x12, 0], [0x0A, 0, 0]] + start() + send(arp()), DIV)
    r.miso = part.miso
    said = sigrok(tmp_path, r, "enc28j60")
    for text in ("System Reset Command", "Reg EREVID", "Data 0x06", "Reg MISTAT", "Dummy Byte", "Reg MACON3", "Reg MAADR1", "Reg ETXNDL", "Write Buffer Memory: Length 43", "Data 0b00001000"):
        assert text in said, said
    assert not [text for text in said if text.startswith("Warning")], said


# ---- both

def test_the_simulated_parts_refuse_what_the_data_sheets_forbid():
    """A bit instruction on a register of the MAC, the receive buffer given
    back up to an even address, and a radio's channel changed while it
    listens, and a PHY register chosen before the last one is written: without this the empty lists of faults above would say
    nothing."""
    part = netparts.Ethernet(*PINS)
    ran(part, netparts.bank(2) + [[0x80, 0x01]], DIV)
    assert len(part.faults) == 1
    ran(part, netparts.bank(0) + wcr(0x0C, 0x50, 0x00), DIV)
    assert len(part.faults) == 2
    part = netparts.Ethernet(*PINS, busy=100000)
    ran(part, netparts.bank(2) + phy(0x00, 0) + wcr(0x14, 0x10), DIV)
    assert len(part.faults) == 1
    listener = netparts.Radio(*PINS)
    r, _ = ran(listener, setup(True, 4), DIV)
    listener.ce = 1
    ran(listener, [[0x25, 3]], DIV, r=r)
    assert len(listener.faults) == 1


def test_cs_is_high_long_enough():
    """The radio wants CS high for 50 ns between two instructions."""
    r, _ = ran(netparts.Radio(*PINS), [NOP] * 3, DIV)
    cs = r.out(CS)
    edges = [t for t in range(1, len(cs)) if cs[t] != cs[t - 1]]
    highs = [b - a for a, b in zip(edges, edges[1:]) if cs[a] == 1]
    assert len(highs) >= 2 and min(highs) * 20 >= 50, highs


def test_cs_stays_low_long_enough_after_the_last_clock():
    """The controller wants CS low for 210 ns after the last edge of SCK
    when the register is one of the MAC or the MII, 10 ns at the others. CLKDIV 3 gives 240 ns
    and CLKDIV 2 only 160: this, and not the 20 MHz that the part takes, is
    the limit."""
    held = {}
    for div in (2, 3):
        r, _ = ran(netparts.Ethernet(*PINS), netparts.bank(2) + wcr(0x00, 0x01), div)
        cs, sck = r.out(CS), r.out(SCK)
        rises = [t for t in range(1, len(cs)) if cs[t] and not cs[t - 1]][-3:]
        held[div] = {(t - max(k for k in range(1, t) if sck[k] != sck[k - 1])) * 20 for t in rises}
    assert held == {2: {160}, 3: {240}}
