"""Model tests for programs/uart_tx_frames.s as DMX512, as Modbus RTU on
RS-485 and as a LIN master. Written by Claude, like the program; see
docs/ai-use.md.

The line is held to the frame on every clock where the bytes are in the
FIFO before the start, and read back by a UART reader written here
(mockingbird/framed.py) where a paced host pushes them. Where sigrok-cli is
installed, its dmx512, modbus and lin decoders read the three kinds of
frame; modbus and lin check the CRC and the checksum themselves.

What is not here: the checksums are the host's, not the engine's; nothing
receives; and no RS-485 or LIN transceiver, fixture or node has been on the
pins. The chip test is test/test_uart_tx_frames_chip.py.
"""
import random
import shutil
import subprocess

import pytest

from bench import Run, fail, hexes, source
from mockingbird import asm, framed, isa, model

SOURCE = source("uart_tx_frames")
TX, DE = 0, 1
DMX_DIV, BAUD115200_DIV, LIN_DIV = 25, 54, 326
SIGROK = shutil.which("sigrok-cli")


def ran(data, div=DMX_DIV, clocks=None, fill=True, **kw):
    """The program with these FIFO bytes: all in before the start, or
    pushed by a paced host. The run begins at the clock the line first goes
    high: the outputs are 0 after a reset until the program sets them."""
    r = Run(SOURCE, CLKDIV=div, **kw)
    if fill:
        r.fill(*data)
    else:
        r.send(*data)
    r.clock(clocks if clocks is not None else (len(data) * 11 + 400) * 8 * div)
    return r


def line(r, pin=TX):
    out = r.out(pin)
    return out[r.out(TX).index(1):]


def byte_levels(value, tick):
    return [0] * 8 * tick + [level for k in range(8) for level in [(value >> k) & 1] * 8 * tick] + [1] * 16 * tick


def sigrok(tmp_path, levels, *decoders):
    """sigrok-cli on a line, a level per clock of 20 ns -> the lines of the last decoder."""
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 tx tx $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(levels):
        if now != was:
            text += [f"#{t * 20}", f"{now}tx"]
            was = now
    vcd = tmp_path / "line.vcd"
    vcd.write_text("\n".join(text + [f"#{len(levels) * 20}"]) + "\n")
    last = decoders[-1].split(":")[0]
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", ",".join(decoders), "-A", last], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()]


# ---- the helpers, by hand

def test_the_checksums_by_hand():
    """CRC-16/MODBUS has the check value 0x4B37 for the ASCII string
    123456789 in Greg Cook's catalogue, and the request to read two holding
    registers from address 0 of device 1 is 01 03 00 00 00 02 C4 0B. LIN:
    identifier 0x3C stays 0x3C with its parity bits, 0x3D becomes 0x7D and
    0 becomes 0x80; the classic checksum of 4A 55 93 E5 is E6, the example
    of the LIN specification, and the enhanced one adds the protected
    identifier."""
    assert framed.crc16_modbus(b"123456789") == 0x4B37
    assert framed.modbus(1, 3, [0, 0, 0, 2]) == ([8, 1, 3, 0, 0, 0, 2, 0xC4, 0x0B, 0, 0], [1, 3, 0, 0, 0, 2, 0xC4, 0x0B])
    assert [framed.lin_pid(i) for i in (0x3C, 0x3D, 0x00)] == [0x3C, 0x7D, 0x80]
    assert framed.lin_checksum([0x4A, 0x55, 0x93, 0xE5]) == 0xE6
    assert framed.lin_checksum([0x4A, 0x55, 0x93, 0xE5], framed.lin_pid(0x10)) == 0x96
    assert framed.lin(0x10, [1]) == ([0, 12, 4, 0x55, 0x50, 1, 0xAE], [0x55, 0x50, 1, 0xAE])
    assert framed.dmx([7, 8]) == [0, 24, 3, 0, 7, 8] and framed.chunks(range(256))[:2] == [255, 0] and framed.chunks(range(256))[-2:] == [1, 255]


def test_the_reader_by_hand():
    """0x55 at 10 clocks a bit, a line that stays low, a line with no stop
    bit."""
    byte = [0] * 10 + [level for b in (1, 0, 1, 0, 1, 0, 1, 0) for level in [b] * 10] + [1] * 10
    assert framed.read([1] * 7 + byte + [1] * 30, 10) == [("byte", 0x55, 7)]
    assert framed.read([1] * 5 + [0] * 130 + [1] * 40 + byte, 10) == [("break", 130, 5), ("byte", 0x55, 175)]
    assert framed.read([1] * 5 + [0] * 100 + [1] * 40, 10)[0][:2] == ("error", "no stop bit")


def test_the_file():
    p = asm.assemble(SOURCE)
    assert len(p.words) == 25 and p.pins == {"TX": TX, "DE": DE} and p.cfg["CLKDIV"] == DMX_DIV
    assert "Written by Claude; see docs/ai-use.md" in SOURCE


# ---- the line, clock by clock

@pytest.mark.parametrize("div", [DMX_DIV, 3, 1])
def test_bytes_on_every_clock(div):
    """A count and its bytes, in the FIFO before the start: the driver-
    enable pin goes high, one bit time later the first start bit follows,
    and every byte is a start bit, eight bits and two stop bits of 8 ticks
    each with nothing between. The pin stays high after the last byte."""
    data = [0x00, 0xFF, 0x55, 0xAA, 0x01, 0x80, 0x7E] + [random.Random(div).randrange(256) for _ in range(8)]
    r = ran(framed.chunks(data), div)
    tx, de = line(r), line(r, DE)
    on = de.index(1)
    want = [1] * (on + 8 * div) + [level for b in data for level in byte_levels(b, div)]
    if tx[:len(want)] != want or 0 in tx[len(want):] or 0 in de[on:]:
        d = next((i for i, pair in enumerate(zip(tx, want)) if pair[0] != pair[1]), len(want))
        fail(f"CLKDIV {div}: the line differs {d - on - 8 * div} clocks after the first start bit, in byte {(d - on - 8 * div) // (88 * div)};"
             f" the driver-enable pin after it went high: {model.runs(de[on:])[:3]}")


@pytest.mark.parametrize("bits", [2, 13, 25, 256])
def test_a_break_on_every_clock(bits):
    """The command 0, L: the driver-enable pin goes high, one bit time
    later the line goes low for L + 1 bit times and one tick, and it is
    high for 28 ticks, 3.5 bit times, before the start bit of the byte
    that follows."""
    div = 4
    r = ran(framed.brk(bits) + [1, 0xA5], div)
    tx, de = line(r), line(r, DE)
    on = de.index(1)
    want = [1] * (on + 8 * div) + [0] * (8 * bits + 1) * div + [1] * 28 * div + byte_levels(0xA5, div)
    assert tx[:len(want)] == want and 0 not in tx[len(want):] and 0 not in de[on:], model.runs(tx)[:6]


def test_the_driver_enable_pin():
    """A frame of three bytes and then the command 0, 0, all in the FIFO:
    the pin is high from one bit time before the first start bit to 22
    ticks after the last stop bits began, 6 ticks after they ended. The
    next frame turns it on again. A count of 0 with the driver off does
    nothing to either pin."""
    div = 4
    r = ran(framed.OFF + [3, 1, 2, 3] + framed.OFF + [1, 9] + framed.OFF, div)
    tx, de = line(r), line(r, DE)
    first = tx.index(0)
    runs = model.runs(de[first - 8 * div:])
    frame = (8 + 3 * 88 - 16 + 22) * div
    assert runs[0] == (1, frame) and runs[2] == (1, (8 + 88 - 16 + 22) * div) and len(runs) == 4, runs
    assert [e[:2] for e in framed.read(tx, 8 * div)] == [("byte", 1), ("byte", 2), ("byte", 3), ("byte", 9)]
    second = first + frame - 8 * div + runs[1][1] + 8 * div
    assert tx[second - 1] == 1 and tx[second] == 0, "the second frame's start bit is one bit time after the pin went high"


def test_a_late_host_leaves_a_gap_and_nothing_else():
    """The program blocks for every byte with the line high and the driver
    on. A host that pushes one byte every 3000 clocks at CLKDIV 4, where a
    byte takes 352: every byte is whole, with the line high between them."""
    data = [0x12, 0x34, 0x56, 0x78]
    r = Run(SOURCE, CLKDIV=4, frame=3000)
    r.send(*framed.chunks(data)).clock(20000)
    tx, de = line(r), line(r, DE)
    got = framed.read(tx, 32)
    assert [e[:2] for e in got] == [("byte", b) for b in data] and 0 not in de[de.index(1):], got
    assert all(b[2] - a[2] == 3000 for a, b in zip(got, got[1:])), [e[2] for e in got]


@pytest.mark.parametrize("div, steps", [(3, {264, 297}), (2, {196, 392})])
def test_the_host_port_keeps_ahead_from_clkdiv_3(div, steps):
    """A paced host pushing 300 bytes while the engine runs. At CLKDIV 3 a
    byte is 264 clocks on the line and the port pushes one in 196: every
    start bit follows the one before by 264 clocks, and by 11 ticks more
    where a new count is taken. At CLKDIV 2 a byte is 176 clocks: the bytes
    are still right, and the line waits for the port, 196 clocks from
    start bit to start bit and 392 where a count is taken."""
    data = [random.Random(7).randrange(256) for _ in range(300)]
    r = ran(framed.chunks(data), div, clocks=300 * 280 + 4000, fill=False)
    got = framed.read(line(r), 8 * div)
    assert [e[:2] for e in got] == [("byte", b) for b in data], got[:3]
    assert {b[2] - a[2] for a, b in zip(got[20:], got[21:])} == steps


def test_a_clr_inside_a_frame():
    """A CLR while a byte is going out: two ticks later the line is high
    and the driver-enable pin low, and the next frame is whole."""
    div = 4
    r = Run(SOURCE, CLKDIV=div)
    r.fill(3, 0x00, 0x00, 0x00).clock(60 * div)
    assert r.out(TX)[-1] == 0 and r.out(DE)[-1] == 1
    r.clr()
    r.clock(3 * div)
    assert (r.out(TX)[-1], r.out(DE)[-1]) == (1, 0)
    at = len(r.out(TX))
    r.send(2, 0xC3, 0x3C).clock(400 * div)
    assert [e[:2] for e in framed.read(r.out(TX)[at:], 8 * div)] == [("byte", 0xC3), ("byte", 0x3C)]


def test_it_reads_no_pin_and_moves_no_other():
    idle = {pin: 1 for pin in range(16) if pin not in (5, 6, 7)}
    a, b = ran(framed.dmx([1, 2, 3]), 4, idle=idle), ran(framed.dmx([1, 2, 3]), 4)
    assert a.out(TX) == b.out(TX) and a.out(DE) == b.out(DE) and not a.used() and not a.moved(but=[TX, DE])


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 2 high. With RUN = 0 this
    program is loaded over the first 25 words and then runs two frames
    with a break and the driver off: pin 2 never moves, so no word past
    the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 2, 1"] * 63))
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=4)
    r.chip.start()
    data = framed.dmx([1, 2]) + framed.OFF + framed.lin(5, [7])[0] + framed.OFF
    r.send(*data).clock(6000)
    tx = r.out(TX)
    assert [e[:2] for e in framed.read(tx[tx.index(1):], 32)] == [("break", 804), ("byte", 0), ("byte", 1), ("byte", 2), ("break", 420),
                                                                  ("byte", 0x55), ("byte", framed.lin_pid(5)), ("byte", 7), ("byte", framed.lin_checksum([7], framed.lin_pid(5)))]
    assert not any((out >> 2) & 1 for out, _ in r.chip.trace), "pin 2 went high: a word of the earlier program ran"


def test_start_sets_the_line_high_and_then_the_driver_off():
    """An earlier program left the driver-enable pin high and the line
    low; a CLR does not touch pins. This program sets the line high in its
    first tick and the driver off in its second, so a transceiver never
    sends a low line that nobody asked for after the first tick."""
    r = Run("       SETP PIN 1, 1\nhold:  JMP  hold\n")
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE), CLKDIV=4)
    at = len(r.chip.trace)
    r.chip.start()
    r.clock(100)
    tx, de = r.out(TX)[at:], r.out(DE)[at:]
    assert (tx.index(1), de.index(0)) == (3, 7), (tx.index(1), de.index(0))
    assert 0 not in tx[3:] and 1 not in de[7:]


def test_between_two_frames_the_driver_is_off_for_eight_ticks():
    """With the next frame's bytes already in the FIFO, the command that
    turns the driver off leaves it off for 8 ticks: the two PULLs and the
    jumps of the next count. A bus that wants a longer silence gets it
    from the host, which pushes the next frame later."""
    div = 4
    data = framed.dmx([1, 2]) + framed.OFF + framed.lin(5, [7])[0] + framed.OFF
    r = Run(SOURCE, CLKDIV=div)
    r.send(*data).clock(6000)
    de = model.runs(r.out(DE))
    assert [n for level, n in de[1:4]] == [2028, 8 * div, 1996], de


# ---- DMX512

def test_dmx512_a_whole_universe():
    """A start code and 512 slots from a seed, pushed by a paced host at
    CLKDIV 25, 250 kbaud. The timing is that of ANSI E1.11 for a
    transmitter: a break of 92 us or more (here 100.5), a mark after it of
    12 us or more (here 14), slots of 44 us. Measured: every slot follows
    the one before by 2200 clocks, but for the two where a new count is
    taken, which come 11 ticks, 5.5 us, later."""
    slots = [random.Random(512).randrange(256) for _ in range(512)]
    r = ran(framed.dmx(slots), DMX_DIV, clocks=514 * 2200 + 12000, fill=False)
    got = framed.read(line(r), 200)
    assert got[0][:2] == ("break", 5025) and [e[:2] for e in got[1:]] == [("byte", b) for b in [0] + slots], got[:3]
    assert got[1][2] - (got[0][2] + got[0][1]) == 700
    steps = [b[2] - a[2] for a, b in zip(got[1:], got[2:])]
    assert set(steps) == {2200, 2475} and steps.count(2475) == 2, sorted(set(steps))


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_dmx512_is_read_by_sigrok(tmp_path):
    """sigrok's dmx512 decoder reads a frame of 24 slots: break, mark after
    break, start code and the channels, and marks nothing as invalid. The
    host pushes each slot with a count of its own here, which puts 11 ticks
    more of mark between two slots, as DMX512 allows. With exactly two
    stop bits that decoder takes its last sample of a slot on the edge of
    the next start bit and loses its place; the test above reads such a
    frame."""
    slots = [random.Random(24).randrange(256) for _ in range(24)]
    r = ran(framed.brk(25) + [x for b in [0] + slots for x in (1, b)], DMX_DIV, clocks=26 * 2500 + 9000, fill=False)
    said = [text for text in sigrok(tmp_path, line(r), "dmx512:dmx=tx") if text not in ("0", "1", "Start bit", "Stop bit")]
    want = ["Break", "MAB", "Start code", "0 / 0x0"] + [text for k, b in enumerate(slots) for text in ("Interframe", f"Channel {k + 1}", f"{b} / {hex(b)}")]
    assert said == want, said[:12]


# ---- Modbus RTU on RS-485

def test_modbus_a_request_and_the_driver():
    """The request to read two holding registers, at CLKDIV 54 (115200
    baud) and 651 (9600 baud): the eight bytes with the CRC, back to back,
    and the driver on from one bit time before the frame to 6 ticks after
    it, so that the device's answer finds the bus free."""
    fifo, frame = framed.modbus(1, 3, [0, 0, 0, 2])
    for div in (BAUD115200_DIV, 651):
        r = ran(fifo, div, clocks=120 * 8 * div)
        tx, de = line(r), line(r, DE)
        got = framed.read(tx, 8 * div)
        assert [e[:2] for e in got] == [("byte", b) for b in frame] and all(b[2] - a[2] == 88 * div for a, b in zip(got, got[1:]))
        on = de.index(1)
        assert model.runs(de[on:]) == [(1, (8 + 8 * 88 - 16 + 22) * div), (0, len(de) - on - (8 + 8 * 88 - 16 + 22) * div)]
        assert got[0][2] == on + 8 * div


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_modbus_is_read_by_sigrok(tmp_path):
    """sigrok's uart decoder at 115200 baud and its modbus decoder on top:
    the request's fields, and the CRC, which that decoder computes itself."""
    r = ran(framed.modbus(1, 3, [0, 0, 0, 2])[0], BAUD115200_DIV, clocks=120 * 8 * BAUD115200_DIV)
    said = sigrok(tmp_path, line(r), "uart:tx=tx:baudrate=115200", "modbus")
    assert said == ["Slave ID: 1", "Function 3: Read Holding Registers", "Start at address 0x0 / 30001", "Read 2 units of data", "CRC correct"], said
    bad = framed.modbus(1, 3, [0, 0, 0, 2])[0]
    bad[8] ^= 0x10
    r = ran(bad, BAUD115200_DIV, clocks=120 * 8 * BAUD115200_DIV)
    assert "CRC correct" not in sigrok(tmp_path, line(r), "uart:tx=tx:baudrate=115200", "modbus"), "a wrong CRC has to read as wrong"


# ---- LIN

def test_lin_a_frame_from_the_master():
    """Identifier 0x10 with four data bytes at CLKDIV 326, 19172 baud where
    LIN's fastest rate is 19200: a break of 13 bit times and a tick, the
    delimiter of 3.5, the sync byte 0x55, the protected identifier, the
    data and the checksum. The header, from the break to the end of the
    identifier, is 38.6 bit times, where LIN allows 47.6."""
    fifo, frame = framed.lin(0x10, [0x4A, 0x55, 0x93, 0xE5])
    r = ran(fifo, LIN_DIV, clocks=140 * 8 * LIN_DIV)
    got = framed.read(line(r), 8 * LIN_DIV)
    assert got[0][:2] == ("break", (8 * 13 + 1) * LIN_DIV) and [e[:2] for e in got[1:]] == [("byte", b) for b in frame], got
    header = got[3][2] - got[0][2] - 8 * LIN_DIV            # to the end of the identifier's first stop bit
    assert header == (8 * 13 + 1 + 28 + 2 * 88 - 8) * LIN_DIV and header / (8 * LIN_DIV) < 47.6


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_lin_is_read_by_sigrok(tmp_path):
    """sigrok's uart decoder at 19200 baud and its lin decoder on top: the
    break, the sync byte, the identifier with right parity bits, the data
    and the checksum. That decoder computes the checksum itself and says
    so when it is wrong: the same frame with one checksum bit turned over
    gets its 'Checksum invalid'."""
    fifo, frame = framed.lin(0x10, [0x4A, 0x55, 0x93, 0xE5])
    want = ["Break condition", "Sync", "ID: 10 Parity: 1 (ok)", "Data: 0x4A", "Data: 0x55", "Data: 0x93", "Data: 0xE5", "Checksum: 0x96"]
    said = sigrok(tmp_path, line(ran(fifo, LIN_DIV, clocks=140 * 8 * LIN_DIV)), "uart:tx=tx:baudrate=19200", "lin")
    assert said == want, said
    said = sigrok(tmp_path, line(ran(fifo[:-1] + [fifo[-1] ^ 1], LIN_DIV, clocks=140 * 8 * LIN_DIV)), "uart:tx=tx:baudrate=19200", "lin")
    assert said == want[:-1] + ["Checksum: 0x97", "Checksum invalid"], said
