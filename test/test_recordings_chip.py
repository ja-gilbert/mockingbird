"""Recordings of four real devices at the same time, one on each engine of
the chip. Written by Claude, like two of the four programs; see
docs/ai-use.md. tests/test_recorded_devices.py plays 32 recordings at their
full length into the model, compares them with sigrok's decoders and says
what each device is; tests/recordings/README.md says where they come from.
This test shows that the chip hears the same, with its four engines at work
at once. play.py runs the programs on the chip and then in the model, and
compares every pad on every clock.

Engine 0 receives the text of a board's UART at 921600 baud. Engine 1 hears
a USB mouse's report and the PC's acknowledge. Engine 2 is the SPI target of
a Banana Pi that sends 16 bytes at 1 MHz, and engine 3 is a digital
potentiometer from which an I2C controller reads a register at 308 kHz: both
answer on their pins as the recorded device did. Everything runs at the
speed at which it was recorded, 170 us in all.

Left out: a host that pushes and pops while the engines run, and the slower
devices, which would take milliseconds; the model tests have both.

Run from test/:   make COCOTB_TEST_MODULES=test_recordings_chip
"""
from pathlib import Path

import cocotb

from play import agree, play
from mockingbird import asm, usb
from mockingbird.player import line
from mockingbird.recording import read

ROOT = Path(__file__).resolve().parents[1]
PROGRAMS = [ROOT / "programs" / f"{name}.s" for name in ("uart_rx_fast", "usb_rx", "spi_target", "i2c_target")]
FOLDER = ROOT / "tests" / "recordings"
US = 50                                     # clocks
CLOCKS = 170 * US
RX, DP, DM, CS, SCK, MOSI, MISO, SDA, SCL = 1, 8, 9, 2, 3, 4, 5, 10, 11
DEVICE = 0x1A                               # the potentiometer's address


def levels(recording, name, since):
    """A line of a recording from a clock on: its level at each of CLOCKS clocks."""
    out, changes = [], line(recording, name, since)
    for (t, level), (end, _) in zip(changes, changes[1:] + [(CLOCKS, 0)]):
        out += [level] * (min(end, CLOCKS) - t)
    return out


def rises(level):
    return [t for t in range(1, len(level)) if level[t] and not level[t - 1]]


def bytes_of(bits):
    return [int("".join(map(str, bits[k:k + 8])), 2) for k in range(0, len(bits) - 7, 8)]


def i2c_target():
    """programs/i2c_target.s on pads 10 and 11 and at the potentiometer's
    address, with the changes that its header gives for one below 0x40."""
    text = PROGRAMS[3].read_text()
    for old, new in ((".pin SDA 8", ".pin SDA 10"), (".pin SCL 9", ".pin SCL 11"), (".cfg JMPPIN 9", ".cfg JMPPIN 11"),
                     ("MOV  X, ~ISR             ; address", "MOV  X, ISR"),
                     ("SET  Y, 123              ; address, write", f"SET  Y, {DEVICE << 1}"),
                     ("SET  Y, 122              ; address, read", f"SET  Y, {DEVICE << 1 | 1}")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return asm.assemble(text)


@cocotb.test(skip=not (all(p.exists() for p in PROGRAMS) and FOLDER.exists()), timeout_time=5, timeout_unit="ms")      # three times the passing time, rounded up
async def four_recorded_devices_at_once(dut):
    """Each engine reads its device, two of them answer, and every pad is as
    in the model on every clock."""
    uart, mouse = read(FOLDER / "hello_world_8n1_921600.sr", "TX"), read(FOLDER / "logitech_rx250_wiggle.sr", "David Prowse", "Demi Moore")
    spi = read(FOLDER / "ssi32_bananapi_loop_test.sr", "CS#", "CLK", "MOSI", "MISO")
    pot = read(FOLDER / "ad5258_read_32_write_255_read_255.sr", "SDA", "SCL")
    chosen = line(spi, "CS#")[2][0] - 5 * US            # the first fall of CS: the recording begins inside a transfer
    lines = {RX: levels(uart, "TX", 0), DP: levels(mouse, "David Prowse", 1468 * US), DM: levels(mouse, "Demi Moore", 1468 * US),
             CS: levels(spi, "CS#", chosen), SCK: levels(spi, "CLK", chosen), MOSI: levels(spi, "MOSI", chosen),
             SDA: levels(pot, "SDA", 143 * US), SCL: levels(pot, "SCL", 143 * US)}
    lines[RX] = lines[RX][:152 * US] + [1]              # one "Hello World!", up to its last stop bit
    ticks = rises(lines[SCK])[:128]                     # 16 bytes: the FIFOs hold no more
    lines[SCK] = lines[SCK][:ticks[-1] + 10] + [0]
    back = levels(spi, "MISO", chosen)
    sent = bytes_of([back[t] for t in ticks])           # the bytes that came back to the Banana Pi

    programs = [asm.assemble(p.read_text()) for p in PROGRAMS[:3]] + [i2c_target()]
    pushes = [], [], sent, [32]                         # the potentiometer stands at 32
    p = await play(dut, [(k, *each) for k, each in enumerate(zip(programs, ({},) * 4, pushes))], CLOCKS, lines,
                   idle={pin: level[0] for pin, level in lines.items()})
    different = agree(p)
    assert not different, different
    assert bytes(p.rx[0]) == b"Hello World!\r\n", p.rx[0]

    packets = [usb.parse(line) for line in usb.from_fifo(p.rx[1])]
    names = {pid: name for name, pid in usb.PID.items()}
    assert [names[pid & 15] for _, pid, *_ in packets] == ["DATA1", "ACK"], packets
    assert all(usb.check(packet) == "" for packet in packets), packets      # the CRCs of the PC and of the mouse

    seen = p.inp(SCK), p.inp(MOSI), p.out(MISO)
    ticks = rises(seen[0])
    assert p.rx[2] == bytes_of([seen[1][t] for t in ticks]), p.rx[2]
    assert bytes_of([seen[2][t] for t in ticks]) == sent, "MISO"

    assert p.rx[3] == [DEVICE << 1, 0, DEVICE << 1 | 1], p.rx[3]            # write: register 0; then read
    data, ours = p.inp(SDA), p.oe(SDA)
    pulled = [t for t in rises(p.inp(SCL)) if ours[t]]
    assert not any(data[t] for t in pulled) and len(pulled) == 3 + 7, pulled        # where the device pulled: three acknowledges and the 0s of 32
    assert not any(p.oe(SCL)[t] for t in rises(p.inp(SCL)))
