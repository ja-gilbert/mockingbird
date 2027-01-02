"""programs/ds18b20_check.s on the chip: a whole run with the strict sensor of
mockingbird/ds18b20.py, a conversion of more than 256 polls, and a wire with
no sensor or a short. Written by Claude, like the program; see docs/ai-use.md.
The model tests are in tests/test_ds18b20_check.py.

The first run has the times of the data sheet, CLKDIV 50, and a sensor whose
conversion takes 1.7 ms: no real one is that fast, and the simulation of a real
one would take an hour. Where sigrok-cli is installed, its three 1-Wire
decoders read the wire as the chip saw it, each low against a table of their
own, and print the commands and the ROM code. The other runs have CLKDIV 1, a
clock for a microsecond.

In every run the model is given the same levels and has the same outputs and
enables on every clock and the same bytes.

Run from test/:   make COCOTB_TEST_MODULES=test_ds18b20_check_chip
"""
import subprocess
import sys
from pathlib import Path

import cocotb

from play import agree, play                # play.py imports test.py, which puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm
from mockingbird import ds18b20 as ds
from mockingbird import onewire as ow
from mockingbird.onewire import us

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "tests"))
from test_ds18b20_check import plain        # noqa: E402  a sensor at a clock for a microsecond

PROGRAM = ROOT / "programs" / "ds18b20_check.s"
DQ = 13
ROM = [0x28, 0x1B, 0x3F, 0x4A, 0x05, 0x00, 0x00]                # and the CRC, which ow.crc8 works out
DECODERS = ["-P", "onewire_link:owr=owr,onewire_network", "-A", "onewire_link=reset:presence:warnings,onewire_network=text"]


async def on_the_chip(dut, device, clocks, **cfg):
    prog = asm.assemble(PROGRAM.read_text())
    p = await play(dut, [(0, prog, cfg, b"")], clocks, device=device, idle={DQ: 1})
    assert agree(p) == "", agree(p)
    assert all(out == 0 and not oe & ~(1 << DQ - 8) for _, out, oe in p.seen), "another pad moved, or the wire was driven high"
    return p.rx[0]


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=33, timeout_unit="ms")    # three times the passing time, rounded up
async def a_session_with_the_times_of_the_data_sheet(dut):
    """Presence after 30 us for 120 us, zeros of 30 us, a conversion of 1700 us: the fourteen bytes, and no low that the
    sensor has to note."""
    rom = bytes(ROM) + bytes([ow.crc8(ROM)])
    sensor = ds.Sensor(rom, us(1700), presence=(us(30), us(3)), length=(us(120), us(12)), hold=(us(30), us(3)))
    wire = ow.Wire(sensor)
    got = await on_the_chip(dut, lambda t, out, oe: {DQ: wire.clock(out >> DQ & 1, oe >> DQ - 8 & 1)}, us(10_450))
    r = ds.read(got)
    assert sensor.errors == [], sensor.errors[:3]
    assert r.rom == rom and r.crc == 0, f"read {r.rom.hex(' ')} and a remainder of {r.crc}, the sensor has {rom.hex(' ')}"
    assert abs(r.after - 30) <= 1 and abs(r.pulse - 120) <= 1 and abs(r.zero - 30) <= 1, r
    assert 0 <= r.ms * 1000 - 1700 <= 77 and r.polls == 4, r
    if SIGROK:
        vcd = write_vcd("sigrok_ds18b20_check", owr=wire.level)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", *DECODERS], capture_output=True, text=True, timeout=60)
        said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
        want = ["Reset", "Presence: true", "Reset/presence: true", "ROM command: 0x33 'Read ROM'", f"ROM: 0x{rom[::-1].hex()}", "Data: 0x44"]
        assert (said, run.stderr) == (want, ""), f"sigrok's 1-Wire decoders printed {said} and {run.stderr!r}"
    dut._log.info("a whole session with a sensor on the chip: the ROM code and the times are right, as in the model"
                  + (" and as sigrok reads the wire" if SIGROK else "; sigrok-cli is not installed"))


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=4, timeout_unit="ms")    # three times the passing time, rounded up
async def more_than_256_polls(dut):
    """23 ms, the study's family E: 289 polls, so byte 13 has counted one."""
    rom = bytes(ROM) + bytes([ow.crc8(ROM)])
    got = await on_the_chip(dut, plain(rom, 23_000), 33_500, CLKDIV=1)
    assert bytes(got[2:10]) == rom and got[10] == 0 and got[12] == 193
    assert 0 <= ds.read(got).ms * 1000 - 23_000 <= 85 and ds.report(got)[-1].startswith("not genuine: it converts too fast")


@cocotb.test(skip=not PROGRAM.exists(), timeout_time=4, timeout_unit="ms")    # three times the passing time, rounded up
async def no_sensor_and_a_short(dut):
    """The wire high all the time, and low all the time."""
    got = await on_the_chip(dut, lambda t, out, oe: {DQ: int(not oe >> DQ - 8 & 1)}, 9_500, CLKDIV=1)
    assert got == [255, 0, *[255] * 8, got[10], 0, 192, 0] and got[10] != 0, got
    got = await on_the_chip(dut, lambda t, out, oe: {DQ: 0}, 9_500, CLKDIV=1)
    assert got[:12] == [0, 255, *[0] * 9, 255], got
