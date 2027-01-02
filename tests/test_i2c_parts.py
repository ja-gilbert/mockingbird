"""Five known parts on the I2C controller of programs/i2c_pump.s as it
shipped: an LM75 thermometer, a DS1307 clock, a TCA6408A port expander, an
MLX90614 infrared thermometer on SMBus and the EDID memory of a monitor.
Written by Claude; see docs/ai-use.md. No program is new here; the parts
are simulated in mockingbird/i2cparts.py.

i2c_pump.s takes a START, a STOP or 1 to 8 bits to shift as commands and
pushes the bits it read, so repeated STARTs, reads of any length and NACKs
are the host's to choose. It runs with the CLKDIV of its file, 40. Where
sigrok-cli is installed, its i2c decoder with the decoder of the part on
top names what is on the two lines.

What is not here: none of the parts has been on the pins, and a part that
stretches the clock is tests/test_i2c_read.py's."""
import os
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import i2c, i2cparts

SOURCE = source("i2c_pump")
SDA, SCL = 8, 9
START, STOP = 9, 0
SIGROK = shutil.which("sigrok-cli")


class Bench:
    """The program, a paced host and one part on an open-drain bus."""

    def __init__(self, part):
        self.part, self.bus = part, i2c.Bus(part)
        self.r = Run(SOURCE, pop=True, idle={SDA: 1, SCL: 1})

    def device(self, t, out, oe):
        low = oe & ~(out >> 8)
        sda, scl = self.bus.clock(bool(low & 1), bool(low & 2))
        return {SDA: sda, SCL: scl}

    def go(self, *parts):
        """The host's commands: "S" and "P" for START and STOP, a number
        for a byte written, "ack" and "nack" for a byte read and the
        answer to it. -> (whether each byte written was acknowledged, the
        bytes read)."""
        commands, kinds = [], []
        for part in parts:
            if part in ("S", "P"):
                commands.append(START if part == "S" else STOP)
            else:
                kinds.append(part)
                commands += [8, part, 1, 0x80] if isinstance(part, int) else [8, 0xFF, 1, 0x00 if part == "ack" else 0x80]
        r, before = self.r, len(self.r.rx)
        r.send(*commands)
        while r.host.tx or len(r.rx) < before + 2 * len(kinds) or not r.e.stalled:
            r.clock(500, device=self.device)
            assert len(r.chip.trace) < 3_000_000, "the program does not come to its end"
        r.clock(1000, device=self.device)
        got = r.rx[before:]
        assert len(got) == 2 * len(kinds)
        for kind, byte, ack in zip(kinds, got[::2], got[1::2]):
            assert not isinstance(kind, int) or byte == kind         # a byte written comes back as it was on the bus
        return [not ack for kind, ack in zip(kinds, got[1::2]) if isinstance(kind, int)], [byte for kind, byte in zip(kinds, got[::2]) if not isinstance(kind, int)]

    def write(self, register, *data):
        acks, _ = self.go("S", self.part.address << 1, register, *data, "P")
        return acks

    def read(self, register, n):
        acks, data = self.go("S", self.part.address << 1, register, "S", self.part.address << 1 | 1, *["ack"] * (n - 1), "nack", "P")
        assert acks == [True] * 3
        return data

    def sigrok(self, tmp_path, decoder):
        text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 d sda $end", "$var wire 1 c scl $end", "$upscope $end", "$enddefinitions $end"], None
        for t, now in enumerate(zip(self.bus.sda, self.bus.scl)):
            if now != was:
                text += [f"#{t * 20}", f"{now[0]}d", f"{now[1]}c"]
                was = now
        vcd = tmp_path / "i2c.vcd"
        vcd.write_text("\n".join(text + [f"#{len(self.bus.sda) * 20}"]) + "\n")
        # On a machine where the ds1307 decoder has not run yet, Python compiles it and warns of an escape in its source.
        quiet = {**os.environ, "PYTHONWARNINGS": "ignore::SyntaxWarning"}
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", f"i2c:scl=scl:sda=sda,{decoder}", "-A", decoder], capture_output=True, text=True, timeout=120, env=quiet)
        assert run.stderr == "", run.stderr
        return [line.split(": ", 1)[-1] for line in run.stdout.splitlines()]


sigrok = pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")


# ---- any part

def test_a_bus_with_nobody_at_the_address():
    """The address is not acknowledged, the host sees that and stops, and
    the next transfer, to the part that is there, is whole."""
    b = Bench(i2cparts.Lm75(celsius=21.5))
    assert b.go("S", 0x4F << 1, "P") == ([False], [])
    assert b.part.log == [] and i2cparts.Lm75.celsius(*b.read(0, 2)) == 21.5


def test_the_lines_are_whole_transfers():
    """i2c.py's decoder, which knows nothing of the parts, reads the
    transfers off the two lines."""
    b = Bench(i2cparts.Lm75(celsius=25))
    b.read(0, 2)
    assert i2c.decode(b.bus.sda, b.bus.scl) == [[(0x90, True), (0x00, True)], [(0x91, True), (0x19, True), (0x00, False)]]
    assert b.r.moved(but=[SDA, SCL]) == ""


def test_the_clock_is_one_that_all_five_take():
    """The DS1307 and SMBus stop at 100 kHz, and SMBus wants SCL high for 4
    to 50 us and low for less than 25 ms, also while the program waits for
    the host's next command."""
    b = Bench(i2cparts.Mlx90614())
    b.read(0x07, 3)
    scl = b.bus.scl
    edges = [t for t in range(1, len(scl)) if scl[t] != scl[t - 1]]
    rises = [t for t in edges if scl[t]]
    highs = [b - a for a, b in zip(edges, edges[1:]) if scl[a]]
    lows = [b - a for a, b in zip(edges, edges[1:]) if not scl[a]]
    assert min(b - a for a, b in zip(rises, rises[1:])) * 0.02 >= 10
    assert 4 <= min(highs) * 0.02 and max(highs) * 0.02 <= 50 and 4.7 <= min(lows) * 0.02 and max(lows) * 0.02 < 100


# ---- the LM75

@pytest.mark.parametrize("celsius, code", [(125, 0x7D00), (25, 0x1900), (0.5, 0x0080), (0, 0), (-0.5, 0xFF80), (-25, 0xE700), (-55, 0xC900)])
def test_lm75_reads_the_data_sheet_temperatures(celsius, code):
    """The seven codes that the maker's data sheet lists."""
    b = Bench(i2cparts.Lm75(celsius=celsius))
    high, low = b.read(0, 2)
    assert high << 8 | low == code and i2cparts.Lm75.celsius(high, low) == celsius


def test_lm75_limits_and_configuration():
    """The limits after power-up are 80 and 75 degrees. New ones and a
    configuration are written and read back; a write to the temperature
    changes nothing; a read without a pointer goes on with the last."""
    b = Bench(i2cparts.Lm75(celsius=20))
    assert i2cparts.Lm75.celsius(*b.read(3, 2)) == 80 and i2cparts.Lm75.celsius(*b.read(2, 2)) == 75
    assert b.write(3, *i2cparts.Lm75.code(30.5)) == b.write(2, *i2cparts.Lm75.code(-3)) == [True] * 4 and b.write(1, 0x04) == [True] * 3
    assert i2cparts.Lm75.celsius(*b.read(3, 2)) == 30.5 and i2cparts.Lm75.celsius(*b.read(2, 2)) == -3 and b.read(1, 1) == [0x04]
    b.write(1, 0x01, 0x06)
    assert b.read(1, 1) == [0x06]                           # of two configuration bytes the second counts
    b.write(0, 0x55, 0x55)
    assert b.go("S", 0x91, "ack", "nack", "P") == ([True], [20, 0])


@sigrok
def test_sigrok_reads_the_lm75(tmp_path):
    """A read without a pointer: the decoder would take the pointer's byte
    for the first of the temperature."""
    b = Bench(i2cparts.Lm75(celsius=25.5))
    b.go("S", 0x91, "ack", "nack", "P")
    assert "Temperature: 25.5 °C" in b.sigrok(tmp_path, "lm75")


# ---- the DS1307

SET = [0x55, 0x59, 0x23, 0x05, 0x31, 0x12, 0x26]    # Thursday 31 December 2026, 23:59:55, the clock running


def test_ds1307_is_set_and_runs():
    """The clock stands still after power-up. Seven bytes in one write set
    it and start it; it is read back in one transfer, before and after the
    end of the year."""
    b = Bench(i2cparts.Ds1307())
    assert b.read(0, 1) == [0x80]
    b.part.second()
    assert b.read(0, 1) == [0x80]
    assert b.write(0, *SET) == [True] * 9 and b.read(0, 7) == SET
    for _ in range(5):
        b.part.second()
    assert b.read(0, 7) == [0x00, 0x00, 0x00, 0x06, 0x01, 0x01, 0x27]


def test_ds1307_ram_and_the_end_of_its_memory():
    """All 56 bytes of RAM in one write and one read, and a read across
    the end of the memory, which goes on with the seconds."""
    b = Bench(i2cparts.Ds1307())
    data = [(37 * k + 11) & 0xFF for k in range(56)]
    assert b.write(8, *data) == [True] * 58
    assert b.read(8, 56) == data
    assert b.read(0x3E, 4) == data[-2:] + [0x80, 0x00]


def test_ds1307_a_second_that_passes_during_a_read():
    """The part shows the time as it was at the START of the read: a
    second that passes between two bytes does not mix two times."""
    b = Bench(i2cparts.Ds1307())
    b.write(0, 0x59, 0x59, *SET[2:])
    _, first = b.go("S", 0xD0, 0, "S", 0xD1, "ack")
    b.part.second()
    _, rest = b.go(*["ack"] * 5, "nack", "P")
    assert first + rest == [0x59, 0x59] + SET[2:] and b.read(0, 3) == [0, 0, 0]


@sigrok
def test_sigrok_reads_the_ds1307(tmp_path):
    b = Bench(i2cparts.Ds1307())
    b.write(0, *SET)
    b.read(0, 7)
    said = b.sigrok(tmp_path, "ds1307")
    assert [text for text in said if "date/time" in text] == ["Written date/time: Thursday, 31.12.2026 23:59:55", "Read date/time: Thursday, 31.12.2026 23:59:55"], said


# ---- the TCA6408A

def test_tca6408a_outputs_inputs_and_polarity():
    """After power-up all eight pins are inputs. Four become outputs with
    a pattern set before, so that no pin shows another level first; the
    others are read, plain and inverted. The polarity is set for all eight
    and turns over only those that are inputs."""
    b = Bench(i2cparts.Tca6408a(outside=0xA7))
    assert b.read(3, 1) == [0xFF] and b.read(0, 1) == [0xA7]
    assert b.write(1, 0x05) == [True] * 3 and b.part.pins == 0xA7
    b.write(3, 0xF0)
    assert b.part.pins == 0xA5 and b.read(0, 1) == [0xA5] and b.read(1, 1) == [0x05]
    b.write(2, 0xFF)
    assert b.read(0, 1) == [0x55]


@sigrok
def test_sigrok_reads_the_tca6408a(tmp_path):
    b = Bench(i2cparts.Tca6408a(outside=0xA7))
    b.write(1, 0x05)
    b.write(3, 0xF0)
    b.read(0, 1)
    said = b.sigrok(tmp_path, "tca6408a")
    assert [text for text in said if any(c in text for c in ":")] == ["Outputs set: 05", "Configuration: F0", "State of inputs: A5"], said


# ---- the MLX90614

def test_pec_of_the_makers_examples():
    """Melexis' note gives the code of three packets: an erase of EEPROM
    word 0x0E, a write of 0x5A to it and the sleep command, all to the
    address 0 that every part answers."""
    assert [i2cparts.pec(data) for data in ([0, 0x2E, 0, 0], [0, 0x2E, 0x5A, 0], [0, 0xFF])] == [0x6F, 0xE1, 0xF3]


def test_mlx90614_the_reading_of_its_data_sheet():
    """The data sheet draws one reading of the object's temperature, 0x3AD2
    with the code 0x30, and one write, 0xC807 to word 2 of the EEPROM with
    the code 0x48. The reading comes over the bus, byte for byte."""
    b = Bench(i2cparts.Mlx90614(target=0x3AD2 * 0.02))
    assert b.read(0x07, 3) == [0xD2, 0x3A, 0x30]
    assert i2c.decode(b.bus.sda, b.bus.scl) == [[(0xB4, True), (0x07, True)], [(0xB5, True), (0xD2, True), (0x3A, True), (0x30, False)]]
    assert i2cparts.pec([0xB4, 0x22, 0x07, 0xC8]) == 0x48


def test_mlx90614_two_temperatures_with_their_codes():
    """The host works the code out from the bytes that it sent and got."""
    b = Bench(i2cparts.Mlx90614(ambient=295.15, target=309.75))
    for command, kelvin in ((0x06, 295.15), (0x07, 309.75)):
        low, high, code = b.read(command, 3)
        assert code == i2cparts.pec([0xB4, command, 0xB5, low, high])
        assert (high << 8 | low) * 0.02 == pytest.approx(kelvin, abs=0.011)


def test_mlx90614_a_wrong_bit_is_found():
    """Any one bit of the five bytes or the code turned over is noticed."""
    b = Bench(i2cparts.Mlx90614())
    data = [0xB4, 0x07, 0xB5] + b.read(0x07, 3)
    assert i2cparts.pec(data[:5]) == data[5]
    for at in range(48):
        wrong = list(data)
        wrong[at // 8] ^= 1 << at % 8
        assert i2cparts.pec(wrong[:5]) != wrong[5], at


# ---- EDID

def edid():
    """A monitor "MOK" of 2026 with one mode, 1920 x 1080 at 60 Hz, in
    the layout of VESA's E-EDID standard, release A, version 1.3. That wants
    the preferred mode first and, in any order, a name and the limits of
    the monitor: here 50 to 75 Hz, 30 to 83 kHz and 170 MHz."""
    data = [0x00] + [0xFF] * 6 + [0x00]                                     # the fixed beginning
    maker = [ord(c) - 64 for c in "MOK"]
    word = maker[0] << 10 | maker[1] << 5 | maker[2]
    data += [word >> 8, word & 0xFF, 0x34, 0x12, 1, 0, 0, 0, 10, 2026 - 1990, 1, 3]
    data += [0x80, 52, 29, 120, 0x0A]                                       # digital, 52 x 29 cm, gamma 2.2
    data += [0xEE, 0x91, 0xA3, 0x54, 0x4C, 0x99, 0x26, 0x0F, 0x50, 0x54]    # sRGB
    data += [0, 0, 0] + [1, 1] * 8
    data += [0x02, 0x3A, 0x80, 0x18, 0x71, 0x38, 0x2D, 0x40, 0x58, 0x2C, 0x45, 0x00, 0x09, 0x25, 0x21, 0x00, 0x00, 0x1E]
    data += [0, 0, 0, 0xFC, 0] + list(b"MOCKINGBIRD\n ")
    data += [0, 0, 0, 0xFD, 0, 50, 75, 30, 83, 17, 0, 0x0A] + [0x20] * 6
    data += [0, 0, 0, 0x10, 0] + [0] * 13                                   # not used
    data += [0]
    return data + [-sum(data) & 0xFF]


def test_edid_in_one_read():
    """128 bytes in one transfer; they add up to 0 modulo 256. A write
    changes none of them."""
    data = edid()
    assert len(data) == 128
    b = Bench(i2cparts.Edid(data))
    got = b.read(0, 128)
    assert got == data and sum(got) % 256 == 0 and bytes(got[77:88]) == b"MOCKINGBIRD"
    b.write(8, 0x55)
    assert b.read(0, 128) == data


@sigrok
def test_sigrok_reads_the_edid(tmp_path):
    b = Bench(i2cparts.Edid(edid()))
    b.read(0, 128)
    said = b.sigrok(tmp_path, "edid")
    for text in ("MOK", "MOCKINGBIRD", "Manufactured week 10, 2026", "Pixel clock: 148.50 MHz", "Horizontal active: 1920, blanking: 280", "Vertical active: 1080, blanking: 45", "Maximum vertical rate: 75Hz", "Maximum pixel clock: 170MHz", "Checksum: 145 (OK)"):
        assert text in said, said
