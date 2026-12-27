"""A serial flash and an AVR in programming mode on the SPI controller of
programs/spi_master.s as it shipped. Written by Claude; see
docs/ai-use.md. No program is new here; the two parts are simulated in
mockingbird/spiparts.py.

spi_master.s takes a count and that many bytes, holds CS low around them
and pushes a byte for every byte sent. A flash instruction is one such
frame. An AVR is programmed with RESET held low, so RESET is the pin that
the program calls CS and a whole session is one frame: 64 instructions of
four bytes at most. The flash runs at CLKDIV 3, 2.78 MHz, the AVR at
CLKDIV 40, 208 kHz: an AVR wants each half of SCK longer than two periods
of its own clock, which is 1 MHz as the part leaves the factory. Where
sigrok-cli is installed, its spiflash and avr_isp decoders name the
instructions on top of its spi decoder.

What is not here: neither part has been on the pins; the flash's busy
time and the 20 ms that an AVR wants after RESET falls are the host's to
wait; a read of the flash is 252 bytes a frame."""
import random
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import model, spiparts

SOURCE = source("spi_master")
MISO, CS, SCK, MOSI = 0, 2, 3, 4
SIGROK = shutil.which("sigrok-cli")


def ran(part, frames, div, clocks=None, r=None):
    """The frames, each a list of bytes, pushed with their counts by a
    paced host that pops what the program received. -> the run and, for
    every frame, the bytes that came back."""
    r = r or Run(SOURCE, pop=True, CLKDIV=div)
    before = len(r.rx)
    for frame in frames:
        r.send(len(frame) - 1, *frame)
    total = sum(len(frame) for frame in frames)
    r.clock(clocks or (total + len(frames)) * max(54 * div + 120, 420) + 2000, device=part)
    back, at = [], before
    for frame in frames:
        back.append(r.rx[at:at + len(frame)])
        at += len(frame)
    assert at == len(r.rx), (at, len(r.rx))
    return r, back


def sigrok(tmp_path, r, decoder, name="spi"):
    names = ("cs", "sck", "mosi", "miso")
    lines = (r.out(CS), r.out(SCK), r.out(MOSI), r.miso)
    text = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in names] + ["$upscope $end", "$enddefinitions $end"]
    was = None
    for t, now in enumerate(zip(*lines)):
        if now != was:
            text += [f"#{t * 20}"] + [f"{level}{n}" for level, n in zip(now, names)]
            was = now
    vcd = tmp_path / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{len(lines[0]) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", f"spi:clk=sck:mosi=mosi:miso=miso:cs=cs,{decoder}", "-A", decoder.split(":")[0]],
                         capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    return [line.split(": ", 1)[-1] for line in run.stdout.splitlines()]


class Watched:
    """A part, with the level of MISO kept for every clock."""

    def __init__(self, part):
        self.part, self.miso = part, []

    def __call__(self, t, out, oe):
        levels = self.part(t, out, oe)
        self.miso.append(levels[MISO])
        return levels


# ---- the flash

FLASH_DIV = 3
ADDRESS = 0x012340


def flash(**kw):
    return spiparts.Flash(CS, SCK, MOSI, MISO, **kw)


def addr(address):
    return list(address.to_bytes(3, "big"))


def test_the_flash_says_who_it_is():
    """Instruction 0x9F and three bytes more: the maker's code and the two
    of the part come back in the second to fourth bytes."""
    part = flash()
    r, back = ran(part, [[0x9F, 0, 0, 0]], FLASH_DIV)
    assert back[0][1:] == [0xEF, 0x40, 0x14] and part.log == [(0x9F,)] and part.faults == []


def test_a_page_is_written_and_read_back():
    """Write enable, a page program of 32 bytes, the status until the
    part is done, and a read. Each is a frame; the part is busy for 2 ms
    after the program, and the host asks for the status in between."""
    rng = random.Random(7)
    data = [rng.randrange(256) for _ in range(32)]
    part = flash(busy=100000)
    r, back = ran(part, [[0x06], [0x02] + addr(ADDRESS) + data, [0x05, 0]], FLASH_DIV)
    assert back[2][1] & 1 == 1 and part.memory[ADDRESS:ADDRESS + 32] == bytes(data)
    r.clock(100000, device=part)
    r, back = ran(part, [[0x05, 0], [0x03] + addr(ADDRESS) + [0] * 32], FLASH_DIV, r=r)
    assert back[0][1] == 0 and back[1][4:] == data
    assert part.log == [(0x06,), (0x02, ADDRESS), (0x05,), (0x05,), (0x03, ADDRESS)] and part.faults == []


def test_a_program_without_write_enable_does_nothing():
    part = flash()
    r, back = ran(part, [[0x02] + addr(ADDRESS) + [0x00] * 4, [0x03] + addr(ADDRESS) + [0] * 4], FLASH_DIV)
    assert back[1][4:] == [0xFF] * 4 and len(part.faults) == 1


def test_programming_only_clears_bits_and_an_erase_sets_them():
    """0xF0 and then 0x3C at the same address read 0x30; after a sector
    erase the sector reads 0xFF and the next one is as it was."""
    part = flash()
    other = ADDRESS + 0x1000
    frames = [[0x06], [0x02] + addr(ADDRESS) + [0xF0], [0x06], [0x02] + addr(ADDRESS) + [0x3C], [0x06], [0x02] + addr(other) + [0x55],
              [0x03] + addr(ADDRESS) + [0], [0x06], [0x20] + addr(ADDRESS), [0x03] + addr(ADDRESS) + [0], [0x03] + addr(other) + [0]]
    r, back = ran(part, frames, FLASH_DIV)
    assert [back[6][4], back[9][4], back[10][4]] == [0x30, 0xFF, 0x55] and part.faults == []


def test_the_longest_read_in_a_frame():
    """A frame is 256 bytes at most: an instruction, three of address and
    252 of data."""
    rng = random.Random(3)
    part = flash()
    part.memory[0x7FF00:0x80000] = bytes(rng.randrange(256) for _ in range(256))
    r, back = ran(part, [[0x03] + addr(0x7FF00) + [0] * 252], FLASH_DIV)
    assert back[0][4:] == list(part.memory[0x7FF00:0x7FF00 + 252])


@pytest.mark.parametrize("div, tpd, right", [(1, 2, True), (1, 3, False), (3, 12, True), (3, 13, False)])
def test_how_late_the_flash_may_answer(div, tpd, right):
    """The part's bit may come 40 ns after SCK fell at CLKDIV 1 and 240
    ns at CLKDIV 3, and not a clock later: the header of spi_master.s
    gives 60 and 260 ns less the delay of the pads. Serial flash parts
    take under 10 ns."""
    part = flash(tpd=tpd)
    r, back = ran(part, [[0x9F, 0, 0, 0]], div)
    assert (back[0][1:] == [0xEF, 0x40, 0x14]) == right


# ---- the AVR

AVR_DIV = 40


def avr(**kw):
    return spiparts.Avr(CS, SCK, MOSI, MISO, **kw)


def test_the_avr_says_who_it_is():
    """Programming enable and the three signature bytes in one frame, with
    RESET low all through it: the third byte of the first instruction
    comes back as 0x53, and the signature is that of an ATmega168."""
    part = avr()
    frame = spiparts.avr_enable() + spiparts.avr_signature()
    r, back = ran(part, [frame], AVR_DIV)
    assert back[0][2] == 0x53 and spiparts.replies(back[0])[1:] == [0x1E, 0x94, 0x06] and part.faults == []
    cs = r.out(CS)
    falls = [t for t in range(1, len(cs)) if cs[t - 1] and not cs[t]]
    rises = [t for t in range(1, len(cs)) if cs[t] and not cs[t - 1]]
    assert len(falls) == 1 and len(rises) == 2 and rises[1] > falls[0]          # high at the start, low once, high after


def test_a_page_of_the_avr_is_written_and_read_back():
    """Chip erase in one frame; then, RESET having been high in between,
    programming enable again, 16 words loaded, the page written and the
    words read back, 53 instructions in one frame. The 4.5 ms that the
    part writes pass between the frames here; the read comes in a third
    frame."""
    rng = random.Random(11)
    words = [rng.randrange(65536) for _ in range(16)]
    part = avr(busy=225000)
    r, back = ran(part, [spiparts.avr_enable() + [0xAC, 0x80, 0x00, 0x00]], AVR_DIV)
    r.clock(225000, device=part)
    r, back = ran(part, [spiparts.avr_enable() + spiparts.avr_load(0x0140, words)], AVR_DIV, r=r)
    r.clock(225000, device=part)
    frame = spiparts.avr_enable() + spiparts.avr_read(0x0140, 16)
    assert len(frame) == 132
    r, back = ran(part, [frame], AVR_DIV, r=r)
    got = spiparts.replies(back[0])[1:]
    assert [low | high << 8 for low, high in zip(got[0::2], got[1::2])] == words and part.faults == []
    assert part.flash[2 * 0x0140:2 * 0x0150] == bytes(x for w in words for x in (w & 0xFF, w >> 8))


def test_an_instruction_without_programming_enable():
    """RESET goes high between frames, which ends programming mode: a
    frame that does not begin with programming enable reads nothing."""
    part = avr()
    r, back = ran(part, [spiparts.avr_enable(), spiparts.avr_signature()], AVR_DIV)
    assert spiparts.replies(back[1]) != [0x1E, 0x94, 0x06] and len(part.faults) == 3


def test_the_host_makes_the_wait_after_reset():
    """An AVR wants 20 ms between RESET low and the first instruction. The
    program takes CS low when it has the count and then waits for the
    first byte, so the host pushes the count, waits, and pushes the
    rest."""
    part = avr()
    r = Run(SOURCE, pop=True, CLKDIV=AVR_DIV)
    frame = spiparts.avr_enable() + spiparts.avr_signature()
    r.send(len(frame) - 1)
    r.clock(1000000, device=part)
    cs, sck = r.out(CS), r.out(SCK)
    fell = next(t for t in range(1, len(cs)) if cs[t - 1] and not cs[t])
    assert fell < 600 and not any(sck) and cs[-1] == 0
    r.send(*frame)
    r.clock(len(frame) * (54 * AVR_DIV + 120) + 2000, device=part)
    first = r.out(SCK).index(1)
    assert first - fell >= 1000000 and spiparts.replies(r.rx)[1:] == [0x1E, 0x94, 0x06]


def test_the_clock_is_slow_enough_for_an_avr_at_1_mhz():
    """Each half of SCK has to be longer than two periods of the part's
    clock, 2 us at 1 MHz: 100 clocks here. At CLKDIV 40 the halves are
    120 clocks, and at CLKDIV 33 they would be 99."""
    r, _ = ran(avr(), [spiparts.avr_enable() + spiparts.avr_signature()], AVR_DIV)
    sck = r.out(SCK)
    first, last = sck.index(1), len(sck) - sck[::-1].index(1)
    halves = {n for _, n in model.runs(sck[first:last])}
    assert halves == {120} or min(halves) == 120, halves
    assert 3 * 33 < 100 < 3 * 34


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_names_the_flash_instructions(tmp_path):
    """Identification, a page program, the status, a read and a sector
    erase. sigrok's spiflash decoder names each with its address and
    data, and warns of nothing. Its table knows the W25Q80DV by another
    of its codes, so it calls the device unknown."""
    part = Watched(flash())
    sector = ADDRESS & ~0xFFF
    frames = [[0x9F, 0, 0, 0], [0x06], [0x02] + addr(ADDRESS) + [0xDE, 0xAD, 0xBE, 0xEF], [0x05, 0], [0x03] + addr(ADDRESS) + [0] * 4, [0x06], [0x20] + addr(sector)]
    r, back = ran(part, frames, FLASH_DIV)
    r.miso = part.miso
    said = sigrok(tmp_path, r, "spiflash:chip=winbond_w25q80dv")
    picked = [text for text in said if text.startswith(("Command:", "Manufacturer", "Memory type", "Device ID", "Page program (", "Read data (", "Erase sector", "Warning"))]
    assert picked == ["Command: Read identification (RDID)", "Manufacturer ID: 0xef", "Memory type: 0x40", "Device ID: 0x14",
                      "Command: Write enable (WREN)", "Command: Page program (PP)", "Page program (addr 0x012340, 4 bytes): de ad be ef",
                      "Command: Read status register (RDSR)", "Command: Read status register (RDSR)",
                      "Command: Read data (READ)", "Read data (addr 0x012340, 4 bytes): de ad be ef",
                      "Command: Write enable (WREN)", "Command: Sector erase (SE)", "Erase sector 73728 (0x012000)"], picked


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_names_the_avr_instructions(tmp_path):
    """Programming enable, the signature, the low fuse byte and a chip
    erase in one frame: sigrok's avr_isp decoder names them and the
    part."""
    part = Watched(avr())
    frame = spiparts.avr_enable() + spiparts.avr_signature() + [0x50, 0x00, 0x00, 0x00] + [0xAC, 0x80, 0x00, 0x00]
    r, back = ran(part, [frame], AVR_DIV)
    r.miso = part.miso
    said = sigrok(tmp_path, r, "avr_isp")
    assert said == ["Programming enable", "Vendor code: 0x1e (Atmel)", "Part family / memory size: 0x94", "Part number: 0x06",
                    "Device: Atmel ATmega168", "Read fuse bits: 0x62", "Chip erase"], said
