"""A second opinion on the protocol programs from decoders this project did not
write: the uart, spi, i2c and rgb_led_ws281x decoders of sigrok. The chip runs
a program, the pins of its bus are read once per clock the way sample() in
test.py reads them, the levels go into a small VCD file under test/output/, and
sigrok-cli decodes that file. Everything it prints must be a table below,
annotation for annotation, and its stderr must be empty. The exit code is not looked at: a
wrong channel name gives exit code 0 and a decode all the same, with one line
on stderr.

The tables are what the decoders of libsigrokdecode 0.5.3 print (Ubuntu 24.04
packages it with sigrok-cli 0.7.2) for the bytes each test puts on the bus and
for the contract in the program headers. Nothing here is computed with
mockingbird/uart.py, spi.py or the model. The device at the other end of a bus
is bench code the repo already has: cocotbext-uart, cocotbext-spi, a wire from
MOSI to MISO, and Bus and Target of mockingbird/i2c.py.

The decoders check values and framing only. They see one level per clock,
through write_vcd() below, which is our own code. They check no timing rule:
not the length of a bit, not a 50 ns margin, not when a line may move. One time
is the exception: rgb_led_ws281x prints RESET only after more than 50 us of
low. The spi decoder uses only the edge it samples at, so it cannot tell mode 0
from mode 3 or mode 1 from mode 2: the level SCK idles at is read from the
samples here instead. One gap stays open: a CPHA 0 program holds MOSI over both
edges of SCK, so with MOSI wired to MISO the mode 0 program also passes as mode
1 and the mode 2 program as mode 3. Only a device that answers on MISO in that
mode would tell them apart. The i2c decoder has no warnings at all. Timing
stays with the model.

Without sigrok-cli on the PATH the tests are skipped: the gate-level job
installs test/requirements.txt only.

Run from test/:   make COCOTB_TEST_MODULES=test_sigrok
"""
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotbext.spi import SpiBus, SpiConfig, SpiMaster

from test import reset                              # the host port driver; test.py also puts the repo root on sys.path
from test_spi_cocotbext import HALF_PERIOD, Pin     # the SCK half period spi_target.s claims; one bit of a vector as a signal
from test_uart_cocotbext import RX_ENG, start       # both UART programs as shipped, with cocotbext-uart on the lines
from mockingbird import asm, i2c, isa

SIGROK = shutil.which("sigrok-cli")
PROGS = Path(__file__).resolve().parents[1] / "programs"
OUT = Path(__file__).resolve().parent / "output"    # the test workflow uploads this folder
CLOCK_NS = 20                                       # the bench clock that reset() in test.py starts
HOST_FRAME = 408                                    # clocks in one frame of the host port driver in test.py
I2C_DIV = 2                                         # CLKDIV of the I2C tests in test.py; the programs ship with 50 and 36

# UART at 115200 baud. A frame is a start bit, the bits as they come, least significant first, the byte, a stop bit.
TO_LINE = bytes([0x53, 0xA3, 0x00])                 # host to chip to the TX line
TX_SAYS = ["Start bit", *"11001010", "53", "Stop bit",
           "Start bit", *"11000101", "A3", "Stop bit",
           "Start bit", *"00000000", "00", "Stop bit"]
TO_CHIP = bytes([0x4D, 0x5C, 0xFF])                 # cocotbext-uart's source to the RX line to chip to host
RX_SAYS = ["Start bit", *"10110010", "4D", "Stop bit",
           "Start bit", *"00111010", "5C", "Stop bit",
           "Start bit", *"11111111", "FF", "Stop bit"]

# SPI. For every byte the decoder prints the bits on MISO, the bits on MOSI, the byte on MISO and the byte
# on MOSI, and when CS goes high the whole frame on MISO and on MOSI. It prints the bits of a byte last
# bit first. No byte here reads the same backwards.
SPI_MODES = {0: "spi_master.s", 1: "spi_master_mode1.s", 2: "spi_master_mode2.s", 3: "spi_master_mode3.s"}
LOOPED = bytes([0x8D, 0x72])                        # MOSI is wired to MISO, so both lines carry these
LOOP_SAYS = ["", "",                                # outputs are 0 from reset, so CS is low until the program starts: a frame of no bytes
             *"10110001", *"10110001", "8D", "8D",
             *"01001110", *"01001110", "72", "72", "8D 72", "8D 72"]
SENT = (bytes([0x6A, 0xD1]), bytes([0x27, 0x8E]))   # cocotbext-spi's controller to spi_target.s, two frames
BACK = bytes([0x9C, 0xE3, 0x58, 0xB5])              # waiting in the TX FIFO: spi_target.s to the controller
TARGET_SAYS = [*"00111001", *"01010110", "9C", "6A",
               *"11000111", *"10001011", "E3", "D1", "9C E3", "6A D1",
               *"00011010", *"11100100", "58", "27",
               *"10101101", *"01110001", "B5", "8E", "58 B5", "27 8E"]

# I2C with a target at address 0x50. The decoder prints the bits of a byte last bit first, then the byte.
WRITE = bytes([0xA0, 0x5C])                         # address 0x50 with the write bit, one data byte
WRITE_SAYS = ["Start", *"00000101", "Write", "Address write: 50", "ACK", *"00111010", "Data write: 5C", "ACK", "Stop"]
NACK_SAYS = ["Start", *"00000101", "Write", "Address write: 50", "NACK", "Stop"]    # and nothing after: the data byte is not sent
READ = [9, 8, 0xA0, 1, 0x80, 8, 0x10, 1, 0x80,                          # i2c_pump.s commands: START, address + write, pointer 0x10,
        9, 8, 0xA1, 1, 0x80, 8, 0xFF, 1, 0x00, 8, 0xFF, 1, 0x80, 0]     # START again, address + read, two bytes with ACK and NACK, STOP
READ_FROM = [0xC5, 0x3A]                            # what the target sends
READ_POPS = bytes([0xA0, 0, 0x10, 0, 0xA1, 0, 0xC5, 0, 0x3A, 1])        # what every SHIFT command read on SDA
READ_SAYS = ["Start", *"00000101", "Write", "Address write: 50", "ACK", *"00001000", "Data write: 10", "ACK",
             "Start repeat", *"10000101", "Read", "Address read: 50", "ACK",
             *"10100011", "Data read: C5", "ACK", *"01011100", "Data read: 3A", "NACK", "Stop"]


async def record(dut, n, seen, each=None):
    """ui_in and uo_out on each of the next n clocks, appended to seen. They are
    read at the falling edge as sample() in test.py reads: the outputs of the
    last rising edge have settled, and an input shows what the chip saw at that
    edge. each(uo_out) may then drive a pin for the next clock."""
    for _ in range(n):
        await FallingEdge(dut.clk)
        seen.append((int(dut.ui_in.value), int(dut.uo_out.value)))
        if each:
            each(seen[-1][1])


def pins(seen, vector, **bits):
    """-> {name: levels per clock} for bits of ui_in (vector 0) or uo_out (vector 1) in what record() read."""
    return {name: [(words[vector] >> bit) & 1 for words in seen] for name, bit in bits.items()}


def write_vcd(name, **lines):
    """Levels per clock as test/output/<name>.vcd, every line a one-bit signal
    under its own name: sigrok's VCD reader takes nothing wider. One clock is
    CLOCK_NS steps of 1 ns. -> the file"""
    OUT.mkdir(exist_ok=True)
    text = ["$timescale 1 ns $end", "$scope module pins $end"]
    text += [f"$var wire 1 {line} {line} $end" for line in lines]
    text += ["$upscope $end", "$enddefinitions $end"]
    clocks, was = list(zip(*lines.values())), None
    for t, now in enumerate(clocks):
        if now != was:
            text += [f"#{t * CLOCK_NS}", *(f"{level}{line}" for level, line in zip(now, lines))]
            was = now
    text.append(f"#{len(clocks) * CLOCK_NS}")
    path = OUT / f"{name}.vcd"
    path.write_text("\n".join(text) + "\n")
    return path


def decode(vcd, decoder, says):
    """Run one sigrok decoder on a VCD file. What it prints must be exactly the
    annotations in says, in that order, with nothing on stderr."""
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoder], capture_output=True, text=True, timeout=60)
    said = [text.removeprefix(decoder.split(":")[0] + "-1: ") for text in run.stdout.splitlines()]
    assert (said, run.stderr) == (says, ""), (
        f"sigrok-cli -P {decoder} on {vcd.name} printed [{'|'.join(said)}] and the table says [{'|'.join(says)}];"
        f" its stderr: {run.stderr!r}")


async def pops(host, most, eng=0):
    """-> what the host can pop from one engine, stopping one byte past the most that may be there."""
    got = bytearray()
    while len(got) <= most and (byte := await host.pop(eng)) is not None:
        got.append(byte)
    return bytes(got)


@cocotb.test(skip=SIGROK is None, timeout_time=2, timeout_unit="ms")
async def uart_lines_are_decoded_by_sigrok(dut):
    """programs/uart_tx.s and uart_rx.s as shipped, on two engines. The host
    pushes three bytes while cocotbext-uart's source sends three others at
    115200 baud. sigrok's uart decoder at 115200 baud must read the pushed
    bytes on TX and the sent bytes on the line into RX, each between a start
    bit and a stop bit and with no frame error, and the host must pop the
    bytes the decoder read on that line."""
    host, _, source, bit = await start(dut, 115200, tx=True, rx=True)
    tx, rx = (asm.assemble((PROGS / f"uart_{way}.s").read_text()).pins[way.upper()] for way in ("tx", "rx"))
    seen = []
    recording = cocotb.start_soon(record(dut, (10 * len(TO_LINE) + 6) * bit, seen))    # the frames and six bit times
    await FallingEdge(dut.clk)                                  # line edges between the chip's clock edges
    source.write_nowait(TO_CHIP)
    for byte in TO_LINE:
        assert await host.push(byte)
    await recording
    got = await pops(host, len(TO_CHIP), RX_ENG)
    vcd = write_vcd("sigrok_uart", **pins(seen, 1, tx=tx), **pins(seen, 0, rx=rx))
    decode(vcd, "uart:rx=tx:baudrate=115200", TX_SAYS)
    decode(vcd, "uart:rx=rx:baudrate=115200", RX_SAYS)
    assert got == TO_CHIP, f"the host popped {got.hex(' ')} and the source sent {TO_CHIP.hex(' ')}"


@cocotb.test(skip=SIGROK is None, timeout_time=1, timeout_unit="ms")
@cocotb.parametrize(mode=list(SPI_MODES))
async def spi_master_is_decoded_by_sigrok(dut, mode):
    """The SPI master program of each mode as shipped, with MOSI wired to MISO.
    sigrok's spi decoder, set to that mode, must read the two pushed bytes on
    both lines as one frame, and the host must pop them. SCK must be at the
    level of that mode's CPOL on the clock before CS goes low and on the clock
    CS goes high again: the decoder does not look at that."""
    cpol, cpha = mode >> 1, mode & 1
    host = await reset(dut)
    prog = asm.assemble((PROGS / SPI_MODES[mode]).read_text())
    pin = prog.pins
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for byte in (len(LOOPED) - 1, *LOOPED):                     # count - 1, then the bytes
        assert await host.push(byte)
    seen = []
    recording = cocotb.start_soon(record(                       # 800 clocks as in test.py; the frame that sets RUN takes 408
        dut, 800, seen, lambda out: host.pin(pin["MISO"], (out >> pin["MOSI"]) & 1)))
    await host.cfg("CTRL", isa.CTRL_RUN)
    await recording
    got = await pops(host, len(LOOPED))
    lines = {**pins(seen, 1, cs=pin["CS"], sck=pin["SCK"], mosi=pin["MOSI"]), **pins(seen, 0, miso=pin["MISO"])}
    vcd = write_vcd(f"sigrok_spi_mode{mode}", **lines)
    decode(vcd, f"spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol={cpol}:cpha={cpha}", LOOP_SAYS)
    assert got == LOOPED, f"the host popped {got.hex(' ')} and pushed {LOOPED.hex(' ')}"
    cs, sck = lines["cs"], lines["sck"]
    low = cs.index(0, cs.index(1))                              # CS is low from reset, goes high at the start, low for the frame
    assert (sck[low - 1], sck[cs.index(1, low)]) == (cpol, cpol), f"SCK does not idle at {cpol} around the frame"


@cocotb.test(skip=SIGROK is None, timeout_time=1, timeout_unit="ms")
async def spi_target_is_decoded_by_sigrok(dut):
    """programs/spi_target.s as shipped with cocotbext-spi's controller on its
    pins: mode 0, CS active low, the SCK half period of 7 clocks its header
    claims. Four bytes wait in the TX FIFO and two frames of two bytes come in.
    sigrok's spi decoder must read the controller's bytes on MOSI and the
    queued bytes on MISO, frame by frame, and the host must pop the bytes the
    decoder read on MOSI. The bus is idle before the first frame and after the
    last for as long as every word of the program takes at full delay."""
    host = await reset(dut)
    prog = asm.assemble((PROGS / "spi_target.s").read_text())
    pin = prog.pins
    idle = 16 * isa.DEPTH * max(prog.cfg.get("CLKDIV", 1), 1)
    period_ns = 2 * HALF_PERIOD * CLOCK_NS
    wires = SimpleNamespace(cs=Pin(dut.ui_in, pin["CS"], host), sclk=Pin(dut.ui_in, pin["SCK"], host),
                            mosi=Pin(dut.ui_in, pin["MOSI"], host), miso=Pin(dut.uo_out, pin["MISO"]))
    master = SpiMaster(SpiBus.from_entity(wires, cs_name="cs"), SpiConfig(      # CS idles high from here on
        word_width=8, sclk_freq=1e9 / period_ns, cpol=False, cpha=False, msb_first=True,
        cs_active_low=True, frame_spacing_ns=period_ns))
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    for byte in BACK:
        assert await host.push(byte)
    await host.cfg("CTRL", isa.CTRL_RUN)
    seen = []
    recording = cocotb.start_soon(record(dut, 8 * idle, seen))  # ends below, after about 3 * idle
    await ClockCycles(dut.clk, idle)
    await FallingEdge(dut.clk)                                  # bus edges between the chip's clock edges
    for frame in SENT:                                          # write() returns after the CS high time
        await master.write(list(frame), burst=True)
    await ClockCycles(dut.clk, idle)
    recording.cancel()
    sent = b"".join(SENT)
    got = await pops(host, len(sent))
    vcd = write_vcd("sigrok_spi_target", **pins(seen, 0, cs=pin["CS"], sck=pin["SCK"], mosi=pin["MOSI"]),
                    **pins(seen, 1, miso=pin["MISO"]))
    decode(vcd, "spi:clk=sck:mosi=mosi:miso=miso:cs=cs", TARGET_SAYS)
    assert got == sent, f"the host popped {got.hex(' ')} and the controller sent {sent.hex(' ')}"


async def i2c_chip(dut, name):
    """Reset, pull both lines up and load an I2C program with CLKDIV I2C_DIV.
    -> (host, uio bit of SDA, uio bit of SCL)"""
    host = await reset(dut)
    prog = asm.assemble((PROGS / name).read_text())
    sda, scl = prog.pins["SDA"] - 8, prog.pins["SCL"] - 8
    dut.uio_in.value = (1 << sda) | (1 << scl)                  # pull-ups: the bus idles high
    await host.load(prog, CLKDIV=I2C_DIV)
    return host, sda, scl


async def open_drain(dut, sda, scl, bus, n):
    """The bus on the chip's pads for n clocks, as in test.py: a line is low
    while the chip enables that pad with level 0, or while the target pulls it."""
    for _ in range(n):
        await FallingEdge(dut.clk)
        low = int(dut.uio_oe.value) & ~int(dut.uio_out.value)
        s, c = bus.clock((low >> sda) & 1, (low >> scl) & 1)
        dut.uio_in.value = (s << sda) | (c << scl)


@cocotb.test(skip=SIGROK is None, timeout_time=2, timeout_unit="ms")
async def i2c_writes_are_decoded_by_sigrok(dut):
    """programs/i2c_master.s, two writes. The first goes to a target that
    acknowledges and then holds SCL low for 60 clocks: sigrok's i2c decoder
    must read a START, the address with the write bit, the data byte, both
    acknowledged, and a STOP; the target must have the data byte and the host
    pops nothing. The second is the same two bytes on an empty bus: the
    decoder must read a START, the address with a NACK and a STOP and nothing
    after that, because the program halts with the data byte unsent, and the
    host pops the 0xFF marker once."""
    host, sda, scl = await i2c_chip(dut, "i2c_master.s")
    target = i2c.Target(WRITE[0] >> 1, stretch=60)
    for name, frame, device, says, marker in (("write", WRITE, target, WRITE_SAYS, b""),
                                              ("nack", WRITE, None, NACK_SAYS, b"\xff")):
        await host.cfg("CTRL", isa.CTRL_CLR)
        for byte in (len(frame) - 1, *frame):                   # count - 1, then the bytes
            assert await host.push(byte)
        bus = i2c.Bus(device)
        running = cocotb.start_soon(open_drain(dut, sda, scl, bus, 2000))   # test.py gives these frames 4000 and 2400 clocks
        await host.cfg("CTRL", isa.CTRL_RUN)
        await running
        got = await pops(host, 1)
        decode(write_vcd(f"sigrok_i2c_{name}", sda=bus.sda, scl=bus.scl), "i2c:scl=scl:sda=sda", says)
        assert got == marker, f"{name}: the host popped {got.hex(' ')}, not {marker.hex(' ')}"
    assert bytes(target.data) == WRITE[1:], f"the target got {target.data}"


@cocotb.test(skip=SIGROK is None, timeout_time=2, timeout_unit="ms")
async def i2c_read_with_repeated_start_is_decoded_by_sigrok(dut):
    """programs/i2c_pump.s with the commands of the read in test.py: a pointer
    write, a repeated START and two bytes read from a target, ACK then NACK.
    The engine runs all the time and the host pushes a command and pops a
    result in turn. sigrok's i2c decoder must read the whole transaction off
    the bus, the host must pop what every SHIFT read, and the target must have
    the pointer byte. The bus then idles for as long as every word of the
    program takes at full delay."""
    host, sda, scl = await i2c_chip(dut, "i2c_pump.s")
    target = i2c.Target(READ[2] >> 1, read=READ_FROM)
    bus = i2c.Bus(target)
    running = cocotb.start_soon(open_drain(dut, sda, scl, bus, (4 * len(READ) + 8) * HOST_FRAME))   # ends below
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    left, got = list(READ), bytearray()
    for _ in range(2 * len(READ)):                              # two host frames a turn
        if left and await host.push(left[0]):
            del left[0]
        if (byte := await host.pop()) is not None:
            got.append(byte)
        if not left and len(got) >= len(READ_POPS):
            break
    await ClockCycles(dut.clk, 16 * isa.DEPTH * I2C_DIV)
    running.cancel()
    more = await host.pop()
    decode(write_vcd("sigrok_i2c_read", sda=bus.sda, scl=bus.scl), "i2c:scl=scl:sda=sda", READ_SAYS)
    assert (bytes(got), more, target.data) == (READ_POPS, None, READ[6:7]), (
        f"the host popped {got.hex(' ')} and then {more}, not {READ_POPS.hex(' ')}; the target got {target.data}")


@cocotb.test(skip=SIGROK is None, timeout_time=2, timeout_unit="ms")
async def ws2812_line_is_decoded_by_sigrok(dut):
    """programs/ws2812.s as shipped. The host pushes two LEDs, leaves the line
    low for more than 50 us and pushes a third. sigrok's rgb_led_ws281x decoder
    must read the three colors off DIN, every bit of them and a RESET after
    each of the two frames. A WS2812B takes green, red, blue, high bit first;
    the decoder writes a color with red first. It prints the color of an LED
    after its 24th bit, but at the end of a frame before that bit. It is no
    check of the pulse widths: ws2812_frames_match_model in test.py is."""
    frames = [[0x60, 0xFF, 0x00, 0x90, 0x1E, 0xFF], [0x2B, 0x8A, 0xE2]]     # orange, blue; violet
    says = [*"01100000", *"11111111", *"00000000", "#ff6000",
            *"10010000", *"00011110", *"1111111", "#1e90ff", "1", "RESET",
            *"00101011", *"10001010", *"1110001", "#8a2be2", "0", "RESET"]
    host = await reset(dut)
    prog = asm.assemble((PROGS / "ws2812.s").read_text())
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_CLR)
    seen = []
    recording = cocotb.start_soon(record(dut, 13000, seen))                 # the time ws2812_frames_match_model gives them
    await host.cfg("CTRL", isa.CTRL_RUN)
    for data in frames:
        for byte in data:
            assert await host.push(byte)
        await ClockCycles(dut.clk, 4000)                                    # the rest of the frame, then a low above 50 us
    await recording
    decode(write_vcd("sigrok_ws2812", **pins(seen, 1, din=prog.pins["DIN"])), "rgb_led_ws281x:din=din", says)
