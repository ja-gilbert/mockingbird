"""A second opinion on when the four SPI master programs read MISO, from
devices this project did not write. Every other SPI master test wires MOSI
back to MISO, and a wire answers at any time, so those tests cannot tell when
a program reads. Here the chip runs each program as shipped and the other end
of the bus is a device from cocotbext-spi that answers on MISO in its own
mode: it moves MISO on one SCK edge and reads MOSI on the other.

    programs/spi_master.s        mode 0   SpiSlaveLoopback, set to mode 0, 16-bit words
    programs/spi_master_mode1.s  mode 1   DRV8304, a motor driver with 16-bit frames
    programs/spi_master_mode2.s  mode 2   ADS8028, an ADC with 16-bit frames
    programs/spi_master_mode3.s  mode 3   ADXL345, an accelerometer: a command byte, then a data byte

Each test reads a value the device holds and writes one that is then read
through the device model's own accessor, so both directions count. Each test
runs at the CLKDIV the program ships with, 1, and again at CLKDIV 4: a read a
tick too late is still right against some devices at one of the two.

Every expected byte is in the tables below. They come from the source of the
device models in cocotbext-spi 0.6.2: reset values, frame layouts, and MISO
high while a device has nothing to send. Nothing is computed with
mockingbird/spi.py or the model; test.py is imported only for its host port
driver.

What these devices do not check. They answer in zero time, at the SCK edge
itself, and have no rule for a set-up or hold time, for how long SCK stays at
a level or for CS timing beyond a minimum gap between frames. The three device
models refuse a frame whose SCK is at the wrong level when CS moves; the
loopback does not look, so the mode 0 test reads that from the pins itself.
How late a device may answer is pinned in the model, in
tests/test_spi_master_miso.py.

Not covered: the time from reset until a program has run its first two
instructions. All outputs are 0 from reset, so CS reads as selected until
then. Each device is created about 20 clocks after RUN, with CS high and SCK
at its idle level.

CS and SCK go to the devices as test/tb.v's one-bit copies of uo_out[2] and
uo_out[3], because the devices wait for edges on them. MOSI is only read and
MISO only written, so those two go through Pin of test_spi_cocotbext.py.

Run from test/:   make COCOTB_TEST_MODULES=test_spi_master_cocotbext
"""
from pathlib import Path
from types import SimpleNamespace

import cocotb
from cocotb.triggers import ClockCycles
from cocotbext.spi import SpiBus, SpiConfig
from cocotbext.spi.devices.ADI.ADXL345 import ADXL345
from cocotbext.spi.devices.generic import SpiSlaveLoopback
from cocotbext.spi.devices.TI.ADS8028 import ADS8028
from cocotbext.spi.devices.TI.DRV8304 import DRV8304

from test import reset, sample          # the host port driver; test.py also puts the repo root on sys.path
from test_spi_cocotbext import Pin      # one bit of a testbench vector as a signal
from mockingbird import asm, isa

PROGS = Path(__file__).resolve().parents[1] / "programs"
SHIPPED, SLOW = 1, 4                    # CLKDIV: what the four programs ship with, and the second run
TICKS_PER_BIT = 6                       # from the program headers
HOST_FRAME = 408                        # clocks in one frame of the host port driver in test.py

# Every row: CLKDIV, the two bytes the host sends, the two bytes it must pop.

# SpiSlaveLoopback answers each 16-bit frame with the word it received in the frame before, 0 in the
# first, and get_contents() returns the last word received. No byte reads the same backwards.
LOOPBACK = [(SHIPPED, "6a d1", "00 00"), (SHIPPED, "27 8e", "6a d1"),
            (SLOW, "93 5c", "27 8e"), (SLOW, "b1 4e", "93 5c")]
LOOPBACK_HOLDS = 0xB14E

# DRV8304: bit 15 set reads, bits 14..11 are the register, bits 10..0 the content. MISO is high for the
# first five bits and then carries the register as it was before the frame. Register 3 resets to
# 0b011_0111_0111, register 5 to 0b001_0100_0101 and register 2 to 0.
DRV = [(SHIPPED, "98 00", "fb 77", None),               # read register 3
       (SHIPPED, "11 23", "f8 00", (2, 0x123)),         # write 0x123 to register 2: get_register(2) must say so
       (SLOW, "90 00", "f9 23", (2, 0x123)),            # read register 2 back
       (SLOW, "2a c5", "f9 45", (5, 0x2C5))]            # write 0x2C5 to register 5, which held 0x145

# ADS8028: bit 15 set writes the control register, and bit 13 - n of it selects channel n. A result is
# the channel number in bits 15..12 above a 12-bit value. After a write the device sends 0 in the next
# frame and the result in the one after. The test sets the two values. Channels 1 and 2 only: the model
# sends bit 14 of every result as 0.
ADC_VALUES = {1: 0xABC, 2: 0x5D3}
ADC = [(SHIPPED, "90 00", "00 00", 0x1000),             # select channel 1: get_control_register() must say so
       (SHIPPED, "00 00", "00 00", 0x1000),
       (SHIPPED, "00 00", "1a bc", 0x1000),             # channel 1
       (SLOW, "88 00", "00 00", 0x0800),                # select channel 2
       (SLOW, "00 00", "00 00", 0x0800),
       (SLOW, "00 00", "25 d3", 0x0800)]                # channel 2

# ADXL345: bit 7 of the command byte set reads, bits 5..0 are the register. MISO is high during the
# command byte and then carries the register as it was before the frame. Register 0 is the device ID,
# 0b1110_0101; registers 0x1E and 0x2D reset to 0.
ADXL = [(SHIPPED, "80 00", "ff e5", None),              # read the device ID
        (SHIPPED, "1e 5a", "ff 00", (0x1E, 0x5A)),      # write 0x5A to register 0x1E: get_register(0x1E) must say so
        (SLOW, "9e 00", "ff 5a", (0x1E, 0x5A)),         # read register 0x1E back
        (SLOW, "2d 08", "ff 00", (0x2D, 0x08))]         # write 0x08 to register 0x2D


async def start(dut, name):
    """Reset the chip, load one SPI master program as shipped and start it, then
    wait 20 clocks: CS is high and SCK idle. -> (host, the bus for a device)"""
    host = await reset(dut)
    prog = asm.assemble((PROGS / name).read_text())
    pin = prog.pins
    assert (pin["CS"], pin["SCK"]) == (2, 3), "test/tb.v has one-bit copies of uo_out[2] and uo_out[3] only"
    assert prog.cfg["CLKDIV"] == SHIPPED
    await host.load(prog)
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    await ClockCycles(dut.clk, 20)
    wires = SimpleNamespace(cs=dut.uo_out2, sclk=dut.uo_out3,
                            mosi=Pin(dut.uo_out, pin["MOSI"]), miso=Pin(dut.ui_in, pin["MISO"], host))
    return host, SpiBus.from_entity(wires, cs_name="cs")


async def frame(dut, host, device, clkdiv, now, sends, pops):
    """One frame at this CLKDIV: the host pushes the byte count and the bytes,
    waits for the last byte to go out and pops. The bytes popped must be the
    table's, and the device must then be between frames. -> the CLKDIV in use"""
    if clkdiv != now:
        await host.cfg("CLKDIV", clkdiv)                        # the engine is waiting for a byte count
    data, want = bytes.fromhex(sends), bytes.fromhex(pops)
    for byte in (len(data) - 1, *data):                         # count - 1, then the bytes
        assert await host.push(byte)
    await ClockCycles(dut.clk, (8 * TICKS_PER_BIT + 16) * clkdiv)   # the last byte's eight bits, then CS high
    got = bytearray()
    while len(got) <= len(want) and (byte := await host.pop()) is not None:    # one byte too many ends it
        got.append(byte)
    assert bytes(got) == want, (f"CLKDIV {clkdiv}: the host sent {data.hex(' ')} and popped {got.hex(' ')};"
                                f" the device's answer is {want.hex(' ')}")
    assert device.idle.is_set(), f"CLKDIV {clkdiv}: the device is still inside a frame after {data.hex(' ')}"
    return clkdiv


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def spi_master_mode0_reads_cocotbext_loopback(dut):
    """programs/spi_master.s with SpiSlaveLoopback set to mode 0, MSB first,
    16-bit words. The device answers each frame with the word of the frame
    before, moving MISO at the falling SCK edge, so the host must pop its own
    last frame and the device must hold the last word sent.

    cocotbext-spi has no device model for mode 0, and the loopback does not
    look at the level SCK idles at. So this test also reads CS and SCK from
    the pins every clock and requires SCK to be low on the clock before each
    CS edge and on the clock of the edge. That one check is our own code."""
    host, bus = await start(dut, "spi_master.s")
    device = SpiSlaveLoopback(bus, SpiConfig(word_width=16, cpol=False, cpha=False, msb_first=True, cs_active_low=True))
    cs, sck = [], []
    most = len(LOOPBACK) * (6 * HOST_FRAME + (8 * TICKS_PER_BIT + 16) * SLOW) + 2 * HOST_FRAME     # more than the frames take
    watching = [cocotb.start_soon(sample(dut, 2, most, cs)), cocotb.start_soon(sample(dut, 3, most, sck))]
    now = SHIPPED
    for clkdiv, sends, pops in LOOPBACK:
        now = await frame(dut, host, device, clkdiv, now, sends, pops)
    holds = await device.get_contents()
    assert holds == LOOPBACK_HOLDS, f"the loopback holds {holds:#06x}, and the last frame sent {LOOPBACK_HOLDS:#06x}"
    for task in watching:
        task.cancel()
    edges = [i for i in range(1, min(len(cs), len(sck))) if cs[i] != cs[i - 1]]
    assert len(edges) == 2 * len(LOOPBACK), f"CS moved {len(edges)} times in {len(LOOPBACK)} frames"
    high = [i for i in edges if sck[i - 1] or sck[i]]
    assert not high, f"SCK is high around the CS edges at clocks {high} of the recording; mode 0 idles low"


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def spi_master_mode1_talks_to_cocotbext_drv8304(dut):
    """programs/spi_master_mode1.s with the DRV8304 model, which moves MISO at
    the rising SCK edge, reads MOSI at the falling edge and refuses a frame
    with SCK high at a CS edge. The host reads a register's reset value,
    writes another register, and at CLKDIV 4 reads that one back and writes a
    third. After each write the model's get_register() must return the value."""
    host, bus = await start(dut, "spi_master_mode1.s")
    device = DRV8304(bus)
    now = SHIPPED
    for clkdiv, sends, pops, wrote in DRV:
        now = await frame(dut, host, device, clkdiv, now, sends, pops)
        if wrote:
            holds = await device.get_register(wrote[0])
            assert holds == wrote[1], f"CLKDIV {clkdiv}: register {wrote[0]} of the DRV8304 holds {holds:#x}, not {wrote[1]:#x}"


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def spi_master_mode2_talks_to_cocotbext_ads8028(dut):
    """programs/spi_master_mode2.s with the ADS8028 model, which puts its first
    bit on MISO when CS falls, moves MISO at the rising SCK edge, reads MOSI
    at the falling edge and refuses a frame with SCK low at a CS edge. The
    host selects a channel through the control register and reads its value
    two frames later, at CLKDIV 1 and with another channel at CLKDIV 4. After
    every frame the model's get_control_register() must return the selection."""
    host, bus = await start(dut, "spi_master_mode2.s")
    device = ADS8028(bus)
    device.adc_values.update(ADC_VALUES)
    now = SHIPPED
    for clkdiv, sends, pops, control in ADC:
        now = await frame(dut, host, device, clkdiv, now, sends, pops)
        holds = await device.get_control_register()
        assert holds == control, f"CLKDIV {clkdiv}: the control register of the ADS8028 holds {holds:#06x}, not {control:#06x}"


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def spi_master_mode3_talks_to_cocotbext_adxl345(dut):
    """programs/spi_master_mode3.s with the ADXL345 model, which moves MISO at
    the falling SCK edge, reads MOSI at the rising edge and refuses a frame
    with SCK low at a CS edge. The host reads the device ID, writes a
    register, and at CLKDIV 4 reads that one back and writes another. After
    each write the model's get_register() must return the value."""
    host, bus = await start(dut, "spi_master_mode3.s")
    device = ADXL345(bus)
    now = SHIPPED
    for clkdiv, sends, pops, wrote in ADXL:
        now = await frame(dut, host, device, clkdiv, now, sends, pops)
        if wrote:
            holds = await device.get_register(wrote[0])
            assert holds == wrote[1], f"CLKDIV {clkdiv}: register {wrote[0]:#04x} of the ADXL345 holds {holds:#04x}, not {wrote[1]:#04x}"
