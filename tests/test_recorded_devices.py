"""Recordings of real devices into the programs that receive. Written by
Claude, like 13 of the 16 programs; see docs/ai-use.md.

In the tests of a program its lines come from a sender that was written for
this project, often by the hand that wrote the program: a wrong idea of the
protocol could be in both. The lines of this file were made elsewhere, by a
mouse, a GPS receiver, a MacBook's power supply; one of the 35 recordings
that are played here, the LIN frames, comes from a generator and not from a
device. Two more, of a PS/2 keyboard, are in the same folder and have their
tests in tests/test_ps2_inhibit.py. tests/recordings/README.md says what each
recording is, where it comes from and which ones were left out. Each is
played at its full length
into the unchanged program (mockingbird/player.py), and what the host pops is
compared with what sigrok's own decoder reads in the same file. Where the
protocol has a checksum, it has to be right too.

Most programs only listen, and hear the recording as it is. Four talk:
i2c_target.s and spi_target.s are put in the place of the recorded device,
dht22.s and dali_query.s in the place of the recorded controller.

Without sigrok-cli a test checks what it can and is then skipped.
"""
import os
import re
import shutil
import subprocess
from bisect import bisect
from functools import reduce

import pytest

from bench import source
from mockingbird import bmc, can, capture, dali, dht, framed, irp, nec, usb, wiegand
from mockingbird.player import Player, clock, line
from mockingbird.recording import read
from test_i2c_target_program import at_address
from test_recording import FOLDER

SIGROK = shutil.which("sigrok-cli")
US = 50                                     # clocks


def sigrok(name, decoder, shown):
    """What sigrok's decoder says about the file: the texts of these annotations."""
    if SIGROK is None:
        pytest.skip("sigrok-cli is not installed")
    said = subprocess.run([SIGROK, "-i", str(FOLDER / f"{name}.sr"), "-P", decoder, "-A", shown], capture_output=True, text=True,
                          timeout=60, env={**os.environ, "PYTHONWARNINGS": "ignore"})
    assert said.returncode == 0 and not said.stderr, said.stderr
    return [text.split(": ", 1)[1] for text in said.stdout.splitlines()]


def played(name, program, pins, push=(), **cfg):
    """The whole recording into a program, a name or a text. pins: {pin: channel}"""
    r = read(FOLDER / f"{name}.sr", *pins.values())
    p = Player(program if "\n" in program else source(program), push, **cfg)
    p.play({pin: line(r, channel) for pin, channel in pins.items()}, clock(r, r.samples) + 1000 * US)
    assert not p.engine.rx_ovf and not p.engine.rx
    return p


def level_at(changes, t):
    """The level at a clock, from [(clock, level)]."""
    return changes[bisect(changes, (t, 0xFFFF)) - 1][1]


def number(text):
    """The number that a text ends with: 'Reply: 255', 'ID: 0x222'"""
    return int(re.search(r"(0x[0-9A-Fa-f]+|\d+)\)?$", text)[1], 0)


# ---- UART

def hello(p):
    assert bytes(p.bytes) in b"Hello World!\r\n" * 5 and len(p.rx) >= 42


def notes(p):
    """The low C of a keyboard, pressed five times, and between the messages
    the byte with which it says that it is still there."""
    messages = re.fullmatch("(9030..8030..){4}9030..", bytes(byte for byte in p.bytes if byte != 0xFE).hex())
    assert messages, p.bytes


def modbus(p):
    """Questions and answers of a flow meter, 3.5 characters of rest between them."""
    messages, last = [], -10**6
    for t, byte in p.rx:
        if t - last > 2.5 * 10 * 8 * 651:
            messages.append([])
        messages[-1].append(byte)
        last = t
    assert len(messages) == 18 and all(len(m) > 4 and framed.crc16_modbus(m) == 0 for m in messages), messages


def nmea(p):
    """The sentences of a GPS receiver; the first one began before the recording."""
    sentences = bytes(p.bytes).split(b"\r\n")[1:-1]
    assert len(sentences) == 21
    for text in sentences:
        body, _, check = text.lstrip(b"$").partition(b"*")
        assert reduce(lambda a, b: a ^ b, body) == int(check, 16), text


@pytest.mark.parametrize("name, channel, baud, program, divider, right, cut", [
    ("hello_world_8n1_9600", "TX", 9600, "uart_rx", 651, hello, 0),
    ("hello_world_8n1_115200", "TX", 115200, "uart_rx", 54, hello, 0),
    ("hello_world_8n1_460800", "TX", 460800, "uart_rx", 14, hello, 0),
    ("hello_world_8n1_460800", "TX", 460800, "uart_rx_fast", 12, hello, 0),
    ("hello_world_8n1_921600", "TX", 921600, "uart_rx", 7, hello, 0),
    ("hello_world_8n1_921600", "TX", 921600, "uart_rx_fast", 6, hello, 0),
    ("midi_key1", "RX", 31250, "uart_rx", 200, notes, 0),
    ("flowmeter_graph_tool", "RXTX", 9600, "uart_rx", 651, modbus, 0),
    ("mtk3339_8n1_9600", "TX", 9600, "uart_rx", 651, nmea, 1),
])
def test_uart(name, channel, baud, program, divider, right, cut):
    """cut: bytes at the front that sigrok reads and the program does not. The
    GPS recording begins inside a byte, whose rest is no start bit to sigrok
    and one to the program."""
    p = played(name, program, {1: channel}, CLKDIV=divider)
    right(p)
    assert p.bytes == [int(x, 16) for x in sigrok(name, f"uart:rx={channel}:baudrate={baud}:format=hex", "uart=rx-data")][cut:]


@pytest.mark.parametrize("name, channel, baud, divider, count", [
    ("hello_world_8e1_115200", "TX", 115200, 54, 56),
    ("sl-814_uart_run", "RX", 9600, 651, 12),
    ("sl-814_uart_run", "TX", 9600, 651, 9),
])
def test_uart_with_parity(name, channel, baud, divider, count):
    """An STM32 board, and the two directions of a sound level meter."""
    p = played(name, "uart_rx_parity", {1: channel}, CLKDIV=divider)
    assert len(p.rx) == count
    assert p.bytes == [int(x, 16) for x in sigrok(name, f"uart:rx={channel}:baudrate={baud}:parity=even:format=hex", "uart=rx-data")]


# ---- card reader, remote controls

def test_a_wiegand_card_reader():
    """The same card twice, 34 bits; the name of the file is the card's number."""
    p = played("wiegand-8a640910", "wiegand_rx", {0: "0", 1: "1"})
    bits = wiegand.bits(p.bytes)
    assert len(bits) == 68 and bits[:34] == bits[34:] and int(bits[2:34], 2) == 0x8A640910
    assert [f"34 bits {bits[:34]}", f"34 bits {bits[34:]}"] == sigrok("wiegand-8a640910", "wiegand:d0=0:d1=1", "wiegand=state")


def test_an_nec_remote_control():
    """The remote of a ceiling light: a 16-bit address, seven keys, and a
    repeat code where a key was held. sigrok's decoder knows only 8-bit
    addresses: it calls the second half an error, but prints it."""
    got = nec.groups(played("unknown_ceiling_light", "ir_nec_rx", {0: "IR"}).bytes)
    assert [frame[:2] if frame[0] == "extended" else frame[0] for frame in got] == [
        "repeat" if kind == "r" else ("extended", 0xEA41) for kind in "frfffrfrffr"], got
    said = sigrok("unknown_ceiling_light", "ir_nec:ir=IR", "ir_nec=warnings:repeat-code")
    assert said == ["Repeat code" if frame[0] == "repeat" else f"Address# error: 0x{frame[1]:04X}" for frame in got]


def test_an_rc5_remote_control():
    """A universal remote control that plays a Philips video recorder's, the
    standby key held."""
    name, channel = "vcr_philips_0082_button_standby_hold", "IR Toy IRRX"
    got = irp.rc5_frames(played(name, "rc5_rx", {1: channel}).bytes)
    assert got == [(5, 12, 0)] * 17
    said = sigrok(name, f"ir_rc5:ir={channel}", "ir_rc5=togglebit-0:togglebit-1:address:command")
    assert said == ["Togglebit: 0", "Address: 5 (Video cassette recorder 1)", "Command: 12 (Standby)"] * 17


def test_a_radio_remote_control():
    """The mains switch remote of Maplin, a PT2262 behind a 433 MHz receiver,
    whose pulses programs/capture.s measures: 330 or 970 us high, in a period
    of 1.3 ms. Two of them are a symbol: short short 0, long long 1, short
    long f. Twelve symbols and a pause of 10 ms make a code word. The first
    word of three has lost its first pulse: the program begins with a fall."""
    name = "maplin_l95ar_three_a"
    popped = played(name, "capture", {0: "D0"}, CLKDIV=100).bytes       # a look every 4 us
    words, word = [], ""
    for low, high in zip(popped[0::2], popped[1::2]):
        if low == capture.LONG:
            words, word = [*words, word], ""
        word += "L" if high > 650 // 4 else "S"
    symbols = {"SS": "0", "LL": "1", "SL": "f"}
    got = ["".join(symbols[word[k:k + 2]] for k in range(0, 24, 2)) for word in (words + [word])[1:]]
    assert got == ["0f0f0f0ffff0"] * 2
    said = "".join(x for x in sigrok(name, "rc_encode:data=D0", "rc_encode=bit-0:bit-1:bit-f:bit-sync"))
    assert said == "0f0f0f0ffff0Sync" * 3


# ---- sensors

def test_a_sent_sensor():
    """A motor's position sensor with a tick of 3 us and a pause pulse. sigrok
    has no decoder for SENT; every message has a checksum."""
    name = "SENT2010_03p0us_6dn_pp_nsp_A6"
    messages = capture.sent_messages(played(name, "capture", {0: "0"}).bytes)
    assert messages == [(0, [8, 4, 7, 10, 2, 3], True)] * 4 + [(0, [8, 4, 7, 9, 2, 3], True)] * 7, messages


def readings(name, channel):
    """The answer to every start pulse in a recording, read by programs/dht22.s
    in the place of the recorded controller: the program sends its own start
    pulse, and when it lets the wire go, the recording goes on from where its
    controller let go."""
    r = read(FOLDER / f"{name}.sr", channel)
    wire, out = line(r, channel), []
    for (fall, level), (rise, _) in zip(wire, wire[1:]):
        if level == 0 and rise - fall > 450 * US:
            p, pulls = Player(source("dht22"), push=[0]), []

            def let_go(outputs, enables):
                pulls.append(enables & 1)
                return pulls[-2:] == [1, 0]

            p.play({8: [(0, 1)]}, 5000 * US, until=let_go).play({8: line(r, channel, since=rise)}, 6000 * US)
            out.append(p.bytes)
    return out


@pytest.mark.parametrize("name, channel, count", [("am2302_1mhz", "SDA", 1), ("am2322_1mhz", "SDA", 1), ("am2301_500khz", "SDA", 2)])
def test_humidity_sensors(name, channel, count):
    """AM2302, AM2322 at -7.8 degrees, and AM2301."""
    got = [dht.parse(data) for data in readings(name, channel)]
    assert len(got) == count and all(right for _, _, right in got)
    said = sigrok(name, f"am230x:sda={channel}", "am230x=humidity:temperature:checksum")
    assert said == [text for humidity, temperature, _ in got
                    for text in (f"Humidity: {humidity:.1f} %", f"Temperature: {temperature:.1f} °C", "Checksum: OK")]


def test_a_dht11():
    """The older sensor of the family, in programs/dht22.s as it is: it sends
    whole percent and degrees, in the first byte of each pair."""
    got = readings("dht11_100khz", "SDA")
    assert len(got) == 3 and all(sum(data[:4]) & 255 == data[4] for data in got)
    said = sigrok("dht11_100khz", "am230x:sda=SDA:device=dht11", "am230x=humidity:temperature")
    assert said == [text for data in got for text in (f"Humidity: {data[0]}.{data[1]} %", f"Temperature: {data[2]}.{data[3]} °C")]


# ---- buses

def can_frame(bits):
    """The bits of a frame from the bus -> (identifier, data, CRC right, ack).
    mockingbird/can.py knows the standard frame, this one the extended too."""
    plain, run = [], 0
    for k, bit in enumerate(bits):
        if run == 5:                        # a stuff bit
            assert bit != bits[k - 1]
            run = 1
            continue
        run = run + 1 if k and bit == bits[k - 1] else 1
        plain.append(bit)
        extended = len(plain) > 13 and plain[13]
        head = 39 if extended else 19       # the start bit, the identifier and the control bits
        if len(plain) >= head:
            size = head + 8 * min(8, int("".join(map(str, plain[head - 4:head])), 2))
            if len(plain) == size + 15 and run < 5:
                break
    ident = plain[1:12] + (plain[14:32] if extended else [])
    value = lambda some: int("".join(map(str, some)), 2)
    return value(ident), [value(plain[at:at + 8]) for at in range(head, size, 8)], can.crc15(plain[:size]) == plain[size:], bits[k + 1:k + 3] == [1, 0]


def test_a_can_bus():
    """Traffic of Microchip's demo board at 125 kbit/s: nine standard frames
    and five extended ones, each with a right CRC and an acknowledge."""
    name = "mcp2515dm-bm-125kbits_bus_load_25percent"
    got = [can_frame(bits) for bits in can.from_fifo(played(name, "can_rx", {1: "CAN_RX"}, CLKDIV=16).bytes)]
    assert len(got) == 14 and sum(ident > 0x7FF for ident, *_ in got) == 5
    assert all(right and ack for _, _, right, ack in got), got
    said, theirs = sigrok(name, "can:can_rx=CAN_RX:nominal_bitrate=125000", "can=id:full-id:data"), []
    for text in said:
        if text.startswith("Identifier"):
            theirs.append([number(text), []])
        elif text.startswith("Full"):
            theirs[-1][0] = number(text)
        else:
            theirs[-1][1].append(number(text))
    assert [[ident, data] for ident, data, _, _ in got] == theirs


def test_a_usb_mouse():
    """A mouse that is moved, low speed: the PC asks, the mouse answers with a
    report of five bytes, the PC acknowledges."""
    name, pins = "logitech_rx250_wiggle", {8: "David Prowse", 9: "Demi Moore"}      # what the recording calls D+ and D-
    got = [usb.parse(levels) for levels in usb.from_fifo(played(name, "usb_rx", pins).bytes)]
    assert len(got) == 33 and all(usb.check(packet) == "" for packet in got)
    ours, names = [], {pid: name for name, pid in usb.PID.items()}
    for _, pid, *rest in got:
        text = names[pid & 15]
        if text == "IN":
            text += f" ADDR {rest[0] & 127} EP {rest[0] >> 7 | (rest[1] & 7) << 1}"
        elif rest:
            text += " [ " + "".join(f"{byte:02X} " for byte in rest[:-2]) + "]"
        ours.append(text)
    assert ours == sigrok(name, "usb_signalling:dp=David Prowse:dm=Demi Moore:signalling=low-speed,usb_packet:signalling=low-speed",
                          "usb_packet=packet-in:packet-out:packet-setup:packet-data0:packet-data1:packet-ack:packet-nak:packet-stall")


@pytest.mark.parametrize("name, channel, frames, size, lit", [
    ("1mhz_all_85", "DMX", 1, 282, {1, 2, 101, 102, 201, 202}),
    ("regia_0", "DMX+", 30, 257, set()),
])
def test_dmx512_senders(name, channel, frames, size, lit):
    """A USB interface with lamps at the channels in lit, of whose second
    frame the recording has 282 slots, and thirty frames of a lighting console
    that is all dark. sigrok's dmx512 decoder wants the line the other way
    round; its UART decoder reads it, and the break as one more byte, a 0."""
    got = played(name, "dmx512_rx", {1: channel}, push=[0, 0] * frames).bytes
    assert len(got) == frames * size and {k % size for k, level in enumerate(got) if level} == lit
    said = " ".join(sigrok(name, f"uart:rx={channel}:baudrate=250000:stop_bits=2:format=hex", "uart=rx-data:rx-break"))
    theirs = [part.split() for part in said.split("Break condition")][1:]
    assert got == [int(byte, 16) for k, part in enumerate(theirs) for byte in (part[:-1] if k < frames - 1 else part)]


def test_a_lin_bus():
    """Frames of one to eight bytes and a checksum at a changing load, made
    by a generator and not by a device, and eight headers that nobody
    answers. The host asks for the 58 frames that have an answer, and gets
    each byte of them."""
    said, frames = sigrok("stress", "uart:rx=LIN-Bus:baudrate=19200,lin", "lin=data"), []
    for text in said:
        if text.startswith("ID"):
            frames.append([framed.lin_pid(int(re.match(r"ID: (\w+) ", text)[1], 16)), []])
        elif text.startswith(("Data", "Checksum")):
            frames[-1][1].append(number(text))
    assert len(frames) == 66
    frames = [(pid, data) for pid, data in frames if data]
    assert len(frames) == 58 and all(framed.lin_checksum(data, pid) == check for pid, (*data, check) in frames)
    p = played("stress", "lin_listen", {1: "LIN-Bus"}, push=[byte for pid, data in frames for byte in (pid, len(data) - 1)])
    assert p.bytes == [byte for _, data in frames for byte in data]


def test_a_dali_controller():
    """Nine questions to a ballast and its answers. The program is put in the
    place of the recorded controller: it sends the question, and from its
    start on the bus is the one of the recording, with the recorded question,
    which the program reads back, and the ballast's answer. The two questions
    have the same edges, at most 0.1 ms apart."""
    name = "rako_rsrdali_query_ballast"
    r = read(FOLDER / f"{name}.sr", "D0")
    wire = line(r, "D0")
    starts = [t for (before, _), (t, level) in zip(wire, wire[1:]) if level == 0 and t - before > 3000 * US]
    # two bytes of the question, and the answer, once in hex and once in decimal
    said = [int(text.split()[-1], 16) for text in sigrok(name, "dali:dali=D0", "dali=raw:reply") if not text.startswith("Startbit")]
    assert len(starts) == 18 and len(said) == 36
    for start, *question, answer in zip(starts[::2], said[::4], said[1::4], said[2::4]):
        p, tx = Player(source("dali_query"), push=question), []

        def begins(outputs, enables):
            tx.append(outputs & 1)
            return tx[-2:] == [1, 0]

        p.play({1: [(0, 1)]}, 20_000 * US, until=begins)
        begin = p.now
        p.play({1: line(r, "D0", since=start)}, 40_000 * US)
        assert dali.answers(p.bytes) == [answer]
        ours = [t - begin for t, _, _ in p.pads if t >= begin]
        theirs = [t - start for t, _ in wire if start <= t < start + 14_500 * US]
        assert len(ours) == len(theirs) and max(abs(a - b) for a, b in zip(ours, theirs)) < 100 * US     # of 417 us, half a bit


def test_an_spi_controller():
    """A microcontroller that writes to four display drivers in a row."""
    name = "max7219_4x_cascaded_chips"
    got = played(name, "spi_target", {2: "CS#", 3: "CLK", 4: "MOSI"}).bytes
    assert len(got) == 152 and got == [int(x, 16) for x in sigrok(name, "spi:cs=CS#:clk=CLK:mosi=MOSI", "spi=mosi-data")]


def test_an_spi_controller_at_1_mhz():
    """A Banana Pi whose MOSI is wired to its MISO. The program is put in the
    place of that wire: the host gives it the bytes that came back, and its
    MISO has the recorded level at every rise of SCK. The recording begins
    inside a transfer, whose 64 bytes a target that waits for CS to fall does
    not take."""
    name, spi = "ssi32_bananapi_loop_test", "spi:cs=CS#:clk=CLK:mosi=MOSI:miso=MISO"
    back = [int(x, 16) for x in sigrok(name, spi, "spi=miso-data")][64:]
    p = played(name, "spi_target", {2: "CS#", 3: "CLK", 4: "MOSI"}, push=back)
    assert len(p.rx) == 452 and p.bytes == [int(x, 16) for x in sigrok(name, spi, "spi=mosi-data")][64:]
    r = read(FOLDER / f"{name}.sr", "CLK", "CS#", "MISO")
    begin, ours, theirs = line(r, "CS#")[2][0], [(t, out >> 5 & 1) for t, out, _ in p.pads], line(r, "MISO")
    rises = [t for t, level in line(r, "CLK") if level and t > begin]
    assert len(rises) == 8 * 452 and all(level_at(ours, t) == level_at(theirs, t) for t in rises)


@pytest.mark.parametrize("name, sda, scl, address", [
    ("ad5258_read_32_write_255_read_255", "SDA", "SCL", 0x1A),                      # a digital potentiometer
    ("24aa025uid_seqrndread17_pagewrite17_seqrndread17", "SDA", "SCL", 0x50),       # an EEPROM
    ("pca9571_sequence", "SDA", "SCL", 0x25),                                       # a port expander
    ("ds3231_ex1", "SDA", "SCL", 0x68),                                             # a clock
    ("samsung_syncmaster203b", "sda", "scl", 0x50),                                 # a monitor, asked who it is
    ("ad5258_read_once_bug_stop", "SDA", "SCL", 0x1A),                              # SCL pulses once after a STOP
])
def test_an_i2c_controller(name, sda, scl, address):
    """programs/i2c_target.s in the place of the recorded device: at its
    address, with the bytes that it sent. The host gets what the controller
    wrote. At every rise of SCL the program holds SDA low if the device did,
    and never SCL, so the controller would not have had to wait."""
    said = sigrok(name, f"i2c:scl={scl}:sda={sda}", "i2c=address-read:address-write:data-read:data-write:ack:nack")
    wrote, reads, mine, lows = [], [], False, 0
    for text, after in zip(said, said[1:] + [""]):
        if text.startswith("Address"):
            mine = int(text.split()[-1], 16) == address
            wrote += [address << 1 | ("read" in text)] * mine
            lows += mine
        elif text.startswith("Data") and mine:
            byte = int(text.split()[-1], 16)
            (reads if "read" in text else wrote).append(byte)
            lows += 8 - bin(byte).count("1") if "read" in text else 1
    p = played(name, at_address(source("i2c_target"), address), {8: sda, 9: scl}, push=reads)
    assert p.bytes == wrote and not p.engine.tx
    r = read(FOLDER / f"{name}.sr", sda, scl)
    data, ours, pulled = line(r, sda), [(t, oe) for t, _, oe in p.pads], 0
    for rise in (t for t, level in line(r, scl)[1:] if level):
        enables = level_at(ours, rise)
        assert not enables & 2 and not (enables & 1 and level_at(data, rise)), f"clock {rise}: enables {enables:#x}"
        pulled += enables & 1
    assert pulled == lows


def test_usb_power_delivery():
    """A MacBook of 2015 and its power supply negotiate: 61 packets on the CC
    wire, each with a right CRC-32. After the last bit of a packet the line
    has one more edge, or two, and the program gives the host a byte or two
    more for them, so the host finds the packets by what is in them."""
    name = "apple_power_brick"
    got, frame = [], []
    for byte in played(name, "bmc_rx", {1: "CC1"}).bytes:
        frame.append(byte)
        assert len(frame) < 100, f"no packet in a hundred bytes after packet {len(got)}"     # the longest of them is 42
        if byte and (packet := bmc.pd_read(bmc.pop(frame))) is not None:
            got.append(packet)
            frame = []
    said, theirs = sigrok(name, "usb_power_delivery:cc1=CC1", "usb_power_delivery=header:data"), []
    for text in said:
        if text.startswith("H:"):
            theirs.append((int(text[2:], 16), []))
        else:
            theirs[-1][1].append(int(text[3:], 16))
    assert len(got) == 61 and got == theirs


def qi_says(header, m):
    """A packet in the words of sigrok's decoder."""
    if header == 0x71:
        return f"Identification: Version = {m[0] >> 4}.{m[0] & 15}, Manufacturer = {bytes(m[1:3]).hex()}, Device = {bytes(m[3:]).hex()}"
    if header == 0x51:
        return (f"Configuration: Power Class = {m[0] >> 7}, Maximum Power = {m[0] & 63}, Prop = {m[2] >> 7},Count = {m[2] & 7},"
                f" Window Size = {m[3] >> 3}, Window Offset = {m[3] & 7}")
    name = {1: "Signal Strength", 3: "Control Error", 4: "Received Power"}[header]
    return f"{name}: {m[0] - 256 if header == 3 and m[0] > 127 else m[0]}"


@pytest.mark.parametrize("div", [1620, 1650, 1680])
@pytest.mark.parametrize("name, count", [("gpmq8005a-nexus5", 24), ("noname-samsung5", 18)])
def test_a_qi_power_receiver(name, count, div):
    """What a phone on a charging pad tells the pad: who it is, and then how
    much more power it wants or less. Read with the header's CLKDIV for Qi,
    1650, and with the ends of the range around it. The line is not quiet
    between the packets, so the host tries after every byte whether a packet
    ends in it."""
    got, last = [], []
    for byte in played(name, "bmc_rx", {1: "0"}, CLKDIV=div).bytes:
        last = [*last, byte][-30:]                          # the longest packet is 16
        if byte and (packet := bmc.qi_read(bmc.pop(last))):
            got.append(qi_says(*packet))
            last = []
    said = sigrok(name, "qi:qi=0", "qi=packets")
    assert len(got) == count and [line for text in got for line in (text, "Checksum OK")] == said


@pytest.mark.parametrize("name, count, whole, short", [("gpmq8005a-nexus5", 24, (1490, 1500), (1460, 1690)),
                                                       ("noname-samsung5", 18, (1700, 1730), (1500, 1600))])
def test_which_qi_receiver_needs_which_clkdiv(name, count, whole, short):
    """The header of the program says which of the two sets which end of
    1620 to 1680. The Nexus 5 has the second edge of a 1 up to 304 us after
    the first and is read whole from 1490 on, also with 1500, which the
    header had until 12-28, but no longer with 1690. The other receiver's
    comes up to 348 us after, and it needs 1620: with 1500 and 1600 packets
    are lost, and it is still read whole with 1730."""
    def packets(div):
        got, last = 0, []
        for byte in played(name, "bmc_rx", {1: "0"}, CLKDIV=div).bytes:
            last = [*last, byte][-30:]
            if byte and bmc.qi_read(bmc.pop(last)):
                got, last = got + 1, []
        return got
    assert [packets(div) for div in whole] == [count, count] and all(packets(div) < count for div in short)
