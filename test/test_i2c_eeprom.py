"""The last outside check: the two I2C programs as shipped, on the RTL, against
a device this project did not write, Microchip's Verilog model of the 24LC256
EEPROM. programs/i2c_master.s writes to it and programs/i2c_pump.s reads it
back. Both programs are on the chip at once, the way a user would have them:
i2c_master.s on engine 0 and i2c_pump.s on engine 1, both on pads 8 (SDA) and
9 (SCL). The EEPROM model sits on the same two nets in test/tb_eeprom.v, with
no code of ours between it and the pads.

The EEPROM model is not in the repository. It is the file 24LC256.v from
Microchip's download for the part: written by Young Engineering, revision 1.0
of 12/04/2006, module M24LC256. Its header says "ALL RIGHTS RESERVED" and that
it is provided "for your convenience and use with Microchip products only".
Nothing in it allows passing it on, and this repository is public. Put the
file at test/vendor/24LC256.v, a folder git ignores. This check was written
against the file with this sha256:

    d403d5325b5625c4de8517881ad0ceff60fd80a42131c894beda871d470ad0a9

Without the file the bench is built without the device and every test here is
skipped. Tests marked as skipped still run when COCOTB_TEST_FILTER selects
them, so a filtered run without the file fails on the missing instance.

Every expected value is in the tables below or follows from the contract:
the two program headers and docs/i2c-read-brief.md for our side, the 24LC256
datasheet (Microchip DS20001203) for the device's. Nothing is computed with
mockingbird/i2c.py or the model; test.py is imported only for its host port
driver. Three things here are our own code: that host port driver, the class
Lines, which counts STARTs and STOPs from the edges of the two nets and fails
a test when a line is X or a pad drives a line high, and the loops that feed
and empty the FIFOs.

What the bench and the tests change or choose:

- The memory array of the EEPROM model starts as X. test/tb_eeprom.v fills it
  with 0xFF, which is what an erased part reads. That is the bench's choice.
- The EEPROM model waits its full 5 ms after every write. Every test but
  busy_device_refuses sets the EEPROM model's tWC to 100,000 ns through the
  simulator when it starts. That changes a number of the EEPROM model, and it
  is done for run time only.
- Between two frames of i2c_master.s a test waits for the end of the write
  cycle by reading the EEPROM model's WriteActive through the simulator.
  Stored cells are read from its MemoryBlock the same way.
- After a write that stored data, the EEPROM model starts another full write
  cycle when a write control byte it acknowledges is followed directly by a
  STOP. As the datasheet reads, a real part would not. So a poll here is
  either refused or goes on to the address bytes with no STOP in between, and
  i2c_master.s never polls.
- address_only_frame_then_current_address_read sets the address with a frame
  that ends in a STOP. The datasheet describes that write being cut short by
  a repeated START. That a STOP in that place starts no write cycle rests on
  the EEPROM model.

All tests of this module share one simulation, and the device keeps its state
from test to test. Each test resets the chip, loads both programs, waits for
at most 5.7 ms until the EEPROM model is out of its write cycle and then
requires both lines to be high. After a failed test the later ones can fail on
that check: a device left in the middle of a byte holds SDA low, and nothing
on the chip's side frees it. Each test has cells of its own, so the tests also
pass alone and in another order.

What this cannot prove. The EEPROM model has nine timing checks in a specify
block, and Icarus Verilog 12.0 runs none of them: with i2c_master.s at CLKDIV
2, where SCL is high for 280 ns against a limit of 600 ns and low for 240 ns
against 1300 ns, it prints nothing, with or without -gspecify. So this check
proves bytes, their order, addressing, and that the programs
get on with a device that answers exactly 900 ns after SCL falls and is deaf
for the whole write cycle. It proves no timing rule. Those stay with
tests/test_probe.py and tests/test_i2c_read.py in the model. The device never
stretches SCL, its edges are ideal, and 900 ns and 5 ms are the datasheet's
maximum values, the only ones it has.

Run from test/:   make UNIT=eeprom COCOTB_RESULTS_FILE=results_eeprom.xml
One test:         make UNIT=eeprom COCOTB_RESULTS_FILE=results_eeprom.xml COCOTB_TEST_FILTER=page_write
                  (one word: a | in the filter breaks cocotb's make recipe)
Without the file: make UNIT=eeprom COCOTB_RESULTS_FILE=results_eeprom.xml EEPROM_MODEL=/nonexistent/24LC256.v
"""
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, ReadOnly
from cocotb.utils import get_sim_time

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from mockingbird import asm, isa

HAVE_MODEL = hasattr(cocotb.top, "eeprom")              # test/Makefile builds the device in only when the file is there
PROGS = Path(__file__).resolve().parents[1] / "programs"
MASTER, PUMP = 0, 1                     # engines: i2c_master.s writes, i2c_pump.s reads
SDA_PAD, SCL_PAD = 8, 9                 # where test/tb_eeprom.v has the bus
CLOCK_NS = 20                           # the bench clock that reset() in test.py starts
HOST_FRAME = 408                        # clocks in one frame of the host port driver in test.py
BYTE_TICKS = 160                        # more ticks than either program spends on a byte with its ACK bit
IDLE_TICKS = 16 * isa.DEPTH             # every word of a program at full delay
WAITING = isa.ST_RUNNING | isa.ST_STALLED | isa.ST_TX_EMPTY     # a program in its PULL, with nothing for the host to pop
HALTED = isa.ST_RUNNING                 # i2c_master.s behind a NACK: not waiting, and bytes left in its TX FIFO

WRITE, READ = 0xA0, 0xA1                # control bytes: 1010, A2 A1 A0 all low, R/W
ELSEWHERE = 0xA2                        # the control byte of a device with A0 high: nobody on this bus
START, STOP = 9, 0                      # commands of i2c_pump.s; 1 to 8 shift that many bits
NACKED = 0xFF                           # what i2c_master.s pushes when a byte is not acknowledged
ERASED = 0xFF                           # what test/tb_eeprom.v fills the memory with
PAGE = 64                               # bytes in a page of the 24LC256
TWC_MODEL = 5_000_000                   # ns: the write cycle of the EEPROM model, the datasheet's maximum
TWC_SHORT = 100_000                     # ns: what every test but one sets it to
READY_NS = 5_700_000                    # the longest a test waits for the device at its start
POLL_NS = 7 * HOST_FRAME * CLOCK_NS     # a poll costs the host five pushes and two pops, so it takes longer than this

# CLKDIV of i2c_master.s and of i2c_pump.s. None runs both as shipped, with no override: 50 and 36.
DIVIDERS = {"shipped": None, "at_100kHz": (42, 36), "at_400kHz": (12, 10)}
FAST = DIVIDERS["at_400kHz"]

# Across the tables every address bit and every data bit is 0 in one row and 1 in another, no byte reads
# the same backwards, and the two address bytes of a row differ. The one exception is page_write_rolls_over,
# whose addresses are set by the ends of the memory. No two tests use the same page.

# byte_write_and_random_read: the cell, the byte.
BYTES = {"shipped": (0x2B53, 0x6A), "at_100kHz": (0x54AC, 0x95), "at_400kHz": (0x1D8E, 0xD1)}

# page_write_rolls_over: four bytes at the start of the memory, then eight that begin four cells before
# the end of the last page. The first four land there, the other four at the start of that same page.
AT_ZERO = bytes.fromhex("4e b2 17 c9")
LAST_CELLS, LAST_PAGE = 0x7FFC, 0x7FC0
ACROSS = bytes.fromhex("a3 5c 71 8d 39 c6 1a e5")

# full_page_with_a_pause: one whole page. No byte twice.
PAGE_AT = 0x3640
PAGE_DATA = bytes.fromhex("c0 27 22 a1 d4 2b 56 45 28 6f ca 29 bc f3 4d 90 b7 72 b1 a4 bb a6 55 f8 1a 39 8c 83 ce 5d 60 47"
                          "c2 c1 74 4b f6 65 c8 8f 6a 49 5c 13 1e 6d 30 d7 12 d1 44 46 75 98 1f ba 59 2c a3 6e 7d 67 62 e1")
PAUSE_AFTER, PAUSE_CLOCKS = 30, 25_000          # the host stops for 0.5 ms after this many pushes

# busy_device_refuses: two bytes are stored, and a frame for another cell is refused during their write cycle.
STORED_AT, STORED = 0x0A35, bytes.fromhex("c5 3a")
REFUSED_AT, REFUSED = 0x619C, 0x2E
FIRST_ACK_NS = (5_000_000, 5_300_000)   # from the STOP that starts the write cycle to the pop of the first ACK

# another_address_is_not_answered: the same cell and byte, first to ELSEWHERE and then to WRITE.
OTHER_AT, OTHER = 0x4671, 0xB8

# address_only_frame_then_current_address_read: three bytes.
THREE_AT, THREE = 0x13CA, bytes.fromhex("d6 29 74")


class Lines:
    """Our own code: the two nets of the bus, watched from now on. It counts
    STARTs and STOPs, SDA moving while SCL is high before and after, and every
    change of either line. A wake-up reads both lines once the simulator has
    settled that moment, so two lines that move together are one change. A
    line that is X or a pad that drives its line high fails the test."""

    def __init__(self, dut):
        self.dut, self.starts, self.stop_ns, self.edges = dut, 0, [], 0
        self.now = self.read()
        for line in (dut.sda, dut.scl):
            cocotb.start_soon(self._watch(line))

    def read(self):
        """-> (SDA, SCL)"""
        sda, scl = self.dut.sda.value, self.dut.scl.value
        assert sda.is_resolvable and scl.is_resolvable, (
            f"at {get_sim_time('ns'):.0f} ns SDA is {sda} and SCL is {scl}: a line is X")
        high = int(self.dut.uio_oe.value) & int(self.dut.uio_out.value) & 3
        assert not high, f"at {get_sim_time('ns'):.0f} ns the chip drives a line high (uio pads {high:#04b}): the bus is open drain"
        return int(sda), int(scl)

    async def _watch(self, line):
        while True:
            await line.value_change
            await ReadOnly()
            was, self.now = self.now, self.read()
            if self.now == was:                                 # the other line's wake-up took this moment
                continue
            self.edges += 1
            if was[1] and self.now[1]:                          # SDA moved and SCL stayed high
                if self.now[0]:
                    self.stop_ns.append(get_sim_time("ns"))
                else:
                    self.starts += 1

    def seen(self):
        return f"{self.starts} STARTs and {len(self.stop_ns)} STOPs"


def budget(nbytes, div):
    """Host frames that outlast nbytes bytes on the bus at this CLKDIV: the bound of every loop below."""
    return nbytes * (1 + BYTE_TICKS * div // HOST_FRAME) + 8


def cell(dut, address):
    """-> a cell of the EEPROM model's memory, read through the simulator"""
    return int(dut.eeprom.MemoryBlock[address].value)


async def ready(dut, what):
    """Wait until the EEPROM model is out of its write cycle, for at most READY_NS."""
    for _ in range(READY_NS // (100 * CLOCK_NS)):
        if not int(dut.eeprom.WriteActive.value):
            return
        await ClockCycles(dut.clk, 100)
    assert False, f"{what}: the EEPROM model is still in a write cycle after {READY_NS / 1e6} ms"


async def start(dut, dividers, twc=TWC_SHORT):
    """Reset the chip, load i2c_master.s on engine 0 and i2c_pump.s on engine 1,
    wait for the device, require a free bus and only then start both programs:
    each begins by letting both lines go, and the pin registers are shared.
    -> (host, the watched lines, CLKDIV of the master, CLKDIV of the pump)"""
    host = await reset(dut)
    divs = []
    for eng, name in ((MASTER, "i2c_master.s"), (PUMP, "i2c_pump.s")):
        prog = asm.assemble((PROGS / name).read_text())
        assert (prog.pins["SDA"], prog.pins["SCL"]) == (SDA_PAD, SCL_PAD), (
            f"{name} has SDA on pin {prog.pins['SDA']} and SCL on pin {prog.pins['SCL']}; test/tb_eeprom.v has the bus"
            f" on pads {SDA_PAD} and {SCL_PAD} only")
        over = {"CLKDIV": dividers[eng]} if dividers else {}
        await host.load(prog, eng, **over)
        divs.append(over.get("CLKDIV", prog.cfg["CLKDIV"]))
    dut.eeprom.tWC.value = twc                                  # holds for write cycles that start from here on
    await ready(dut, "at the start")
    lines = Lines(dut)
    assert lines.now == (1, 1), (f"at the start SDA is {lines.now[0]} and SCL is {lines.now[1]} with the chip reset:"
                                 f" an earlier test left the device in the middle of a byte")
    for eng in (MASTER, PUMP):
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng)
    return host, lines, *divs


async def feed(host, div, data):
    """Push bytes to i2c_master.s. A push that the full TX FIFO refuses is tried
    again. The loop ends early when a refused push comes with a byte waiting
    in the RX FIFO: that is the NACK marker, and the halted program takes no
    more. -> how many bytes went in"""
    sent = 0
    for _ in range(budget(len(data), div)):
        if sent == len(data):
            break
        _, st, _ = await host.xfer(isa.CMD_PUSH, MASTER, 0, data[sent])
        if not st & isa.ST_TX_FULL:
            sent += 1
        elif st & isa.ST_RX_VALID:
            break
    return sent


async def send(host, div, *frames):
    """Frames for i2c_master.s, one straight after the other: for each the byte count minus 1, then the bytes."""
    data = [byte for frame in frames for byte in (len(frame) - 1, *frame)]
    sent = await feed(host, div, data)
    assert sent == len(data), f"the TX FIFO of i2c_master.s took {sent} of {len(data)} bytes"


async def rests(host, lines, eng, div, nbytes):
    """STATUS frames until one shows the program waiting in a PULL on an empty
    TX FIFO, with a bus that did not move during that frame. The status that
    comes back with a PUSH is from before the push, so only these later frames
    may say that the work is done. -> that status"""
    st = None
    for _ in range(budget(nbytes, div)):
        mark = lines.edges
        st = await host.status(eng)
        if st & isa.ST_STALLED and st & isa.ST_TX_EMPTY and lines.edges == mark:
            return st
    assert False, (f"engine {eng} never came back to wait for a byte; its last status is {st:#04x}"
                   f"{', with a byte to pop' if st & isa.ST_RX_VALID else ''}, after {lines.seen()}")


async def markers(host, div, most, pending):
    """-> the first `most` bytes the host can pop from i2c_master.s, given the time
    that `pending` bytes take on the bus. A byte too many shows in the status afterwards."""
    got = bytearray()
    for _ in range(budget(pending, div)):
        if len(got) == most:
            break
        if (byte := await host.pop(MASTER)) is not None:
            got.append(byte)
    return bytes(got)


async def pump(host, div, cmds, most):
    """Command bytes for i2c_pump.s. The host pushes one and pops one in turn,
    two frames a turn, until every command is in and `most` results are out.
    -> what the host popped"""
    left, got = list(cmds), bytearray()
    for _ in range(budget(len(cmds), div)):
        if left and await host.push(left[0], PUMP):
            del left[0]
        if (byte := await host.pop(PUMP)) is not None:
            got.append(byte)
        if not left and len(got) >= most:
            break
    assert not left, (f"i2c_pump.s took {len(cmds) - len(left)} of the {len(cmds)} command bytes {bytes(cmds).hex(' ')};"
                      f" the host popped {got.hex(' ')}")
    return bytes(got)


def writing(*data):
    """-> the commands that write these bytes: for each 8, the byte, and 1, 0x80 for its ACK bit"""
    return [value for byte in data for value in (8, byte, 1, 0x80)]


def reading(n):
    """-> the commands that read n bytes: for each 8, 0xFF, then 1, 0x00 to ACK it or, for the last, 1, 0x80 to NACK it"""
    return [value for k in range(n) for value in (8, 0xFF, 1, 0x00 if k < n - 1 else 0x80)]


def answers(*written, read=b""):
    """-> what the host pops for bytes written through the pump and acknowledged,
    then bytes read: each byte and its ACK bit, 0 for acknowledged, 1 after the last byte read"""
    pops = [value for byte in written for value in (byte, 0)]
    pops += [value for k, byte in enumerate(read) for value in (byte, int(k == len(read) - 1))]
    return bytes(pops)


async def poll(host, div, twc):
    """START and the write control byte through i2c_pump.s, again and again,
    each time as a repeated START and never with a STOP, until the device
    acknowledges. -> how many polls it refused"""
    most = twc // POLL_NS + 1                                   # polls that fit into one write cycle, and one more
    for refused in range(most + 1):
        got = await pump(host, div, [START, *writing(WRITE)], 2)
        assert got in (bytes([WRITE, 0]), bytes([WRITE, 1])), f"poll {refused + 1}: the host popped {got.hex(' ')}"
        if not got[1]:
            return refused
    assert False, f"the device refused {most + 1} polls, more than fit into its write cycle of {twc / 1e6} ms"


async def random_read(host, div, address, n, twc=TWC_SHORT):
    """A random read of n bytes as one transfer: polls until the device answers,
    then the two address bytes, a repeated START, the read control byte, the
    bytes with a NACK on the last, and a STOP. -> (what the host popped after
    the poll, how many polls were refused)"""
    refused = await poll(host, div, twc)
    cmds = [*writing(address >> 8, address & 0xFF), START, *writing(READ), *reading(n), STOP]
    return await pump(host, div, cmds, 6 + 2 * n), refused


def said(got, want):
    return f"the host popped {got.hex(' ')} and the table says {want.hex(' ')}"


async def finish(dut, host, lines, mdiv, pdiv, starts, stops):
    """The end of every test: after as long as every word of either program
    takes at full delay, both programs wait in their PULL with nothing to pop,
    both lines are high and the bus has shown exactly these STARTs and STOPs."""
    await ClockCycles(dut.clk, IDLE_TICKS * max(mdiv, pdiv))
    for eng, name in ((MASTER, "i2c_master.s"), (PUMP, "i2c_pump.s")):
        st = await host.status(eng)
        assert st == WAITING, f"at the end the status of {name} is {st:#04x}, not {WAITING:#04x}"
    assert lines.read() == (1, 1), f"at the end SDA is {lines.now[0]} and SCL is {lines.now[1]}"
    assert (lines.starts, len(lines.stop_ns)) == (starts, stops), (
        f"the bus showed {lines.seen()}; the transfers of this test make {starts} and {stops}")


@cocotb.test(skip=not HAVE_MODEL, timeout_time=9, timeout_unit="ms")
@cocotb.parametrize(bus=list(DIVIDERS))
async def byte_write_and_random_read(dut, bus):
    """i2c_master.s writes one byte with a four-byte frame: nothing is popped,
    and the bus shows exactly one START and one STOP. i2c_pump.s reads it back
    with a random read: after the poll the host pops both address bytes and
    the read control byte, each acknowledged, and the byte with its NACK. The
    cell of the EEPROM model holds the byte and its two neighbours are still
    erased. Three times: both programs as shipped with no CLKDIV override, at
    their 100 kHz dividers and at their 400 kHz dividers."""
    address, byte = BYTES[bus]
    host, lines, mdiv, pdiv = await start(dut, DIVIDERS[bus])
    await send(host, mdiv, [WRITE, address >> 8, address & 0xFF, byte])
    st = await rests(host, lines, MASTER, mdiv, 4)
    assert st == WAITING, f"after the frame the status of i2c_master.s is {st:#04x}: there is something to pop"
    assert (lines.starts, len(lines.stop_ns)) == (1, 1), f"the frame made {lines.seen()}"
    got, refused = await random_read(host, pdiv, address, 1)
    want = answers(address >> 8, address & 0xFF, READ, read=[byte])
    assert got == want, said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)
    cells = [cell(dut, address + k) for k in (-1, 0, 1)]
    assert cells == [ERASED, byte, ERASED], f"cells {address - 1:#06x} to {address + 1:#06x} hold {bytes(cells).hex(' ')}"
    await finish(dut, host, lines, mdiv, pdiv, starts=1 + refused + 2, stops=2)


@cocotb.test(skip=not HAVE_MODEL, timeout_time=9, timeout_unit="ms")
async def page_write_rolls_over(dut):
    """Four bytes go to cell 0. Then eight bytes go to 0x7FFC, four cells
    before the end of the last page: the first four land there and the other
    four at the start of that same page, 0x7FC0, not in cells 0 to 3. A read
    of eight bytes from 0x7FFC runs on from 0x7FFF to cell 0 and returns the
    first four and then the four of cell 0. A read of five bytes from 0x7FC0
    returns the other four and then an erased cell."""
    host, lines, mdiv, pdiv = await start(dut, FAST)
    await send(host, mdiv, [WRITE, 0x00, 0x00, *AT_ZERO])
    assert await rests(host, lines, MASTER, mdiv, 3 + len(AT_ZERO)) == WAITING, "the first frame left something to pop"
    await ready(dut, "after the first frame")                   # i2c_master.s cannot poll: see the docstring
    await send(host, mdiv, [WRITE, LAST_CELLS >> 8, LAST_CELLS & 0xFF, *ACROSS])
    assert await rests(host, lines, MASTER, mdiv, 3 + len(ACROSS)) == WAITING, "the second frame left something to pop"
    assert (lines.starts, len(lines.stop_ns)) == (2, 2), f"the two frames made {lines.seen()}"
    got, first = await random_read(host, pdiv, LAST_CELLS, 8)
    want = answers(LAST_CELLS >> 8, LAST_CELLS & 0xFF, READ, read=ACROSS[:4] + AT_ZERO)
    assert got == want, "eight from 0x7FFC: " + said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)
    got, second = await random_read(host, pdiv, LAST_PAGE, 5)
    want = answers(LAST_PAGE >> 8, LAST_PAGE & 0xFF, READ, read=ACROSS[4:] + bytes([ERASED]))
    assert got == want, "five from 0x7FC0: " + said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)
    cells = [cell(dut, at) for at in (LAST_CELLS - 1, len(AT_ZERO))]
    assert cells == [ERASED, ERASED], f"cells 0x7ffb and 0x0004 hold {bytes(cells).hex(' ')}"
    await finish(dut, host, lines, mdiv, pdiv, starts=2 + first + 2 + second + 2, stops=4)


@cocotb.test(skip=not HAVE_MODEL, timeout_time=22, timeout_unit="ms")
async def full_page_with_a_pause(dut):
    """One frame of 67 bytes fills a page. After 30 pushes the host stops for
    0.5 ms, so i2c_master.s runs out of bytes in the middle of the page and
    waits in its PULL with SCL low. Nothing is popped, the bus shows one START
    and one STOP, one read of 64 bytes returns the page, and the cells on both
    sides of the page are still erased."""
    host, lines, mdiv, pdiv = await start(dut, FAST)
    frame = [WRITE, PAGE_AT >> 8, PAGE_AT & 0xFF, *PAGE_DATA]
    assert len(PAGE_DATA) == PAGE and not PAGE_AT % PAGE
    stream = [len(frame) - 1, *frame]                           # the byte count minus 1, then the bytes
    sent = await feed(host, mdiv, stream[:PAUSE_AFTER])
    await ClockCycles(dut.clk, PAUSE_CLOCKS)
    st = await host.status(MASTER)
    assert (sent, st, lines.now[1], lines.seen()) == (PAUSE_AFTER, WAITING, 0, "1 STARTs and 0 STOPs"), (
        f"in the pause: {sent} of {PAUSE_AFTER} bytes went in, the status is {st:#04x}, SCL is {lines.now[1]}, after {lines.seen()}")
    sent += await feed(host, mdiv, stream[PAUSE_AFTER:])
    assert sent == len(stream), f"the TX FIFO of i2c_master.s took {sent} of {len(stream)} bytes"
    left = isa.FIFO_DEPTH + 1                                   # bytes still to go after the last push: a full TX FIFO, one in the engine
    assert await rests(host, lines, MASTER, mdiv, left) == WAITING, "the frame left something to pop"
    assert (lines.starts, len(lines.stop_ns)) == (1, 1), f"the frame made {lines.seen()}"
    got, refused = await random_read(host, pdiv, PAGE_AT, PAGE)
    want = answers(PAGE_AT >> 8, PAGE_AT & 0xFF, READ, read=PAGE_DATA)
    assert got == want, said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)
    cells = [cell(dut, at) for at in (PAGE_AT - 1, PAGE_AT + PAGE)]
    assert cells == [ERASED, ERASED], f"the cells on both sides of the page hold {bytes(cells).hex(' ')}"
    await finish(dut, host, lines, mdiv, pdiv, starts=1 + refused + 2, stops=2)


@cocotb.test(skip=not HAVE_MODEL, timeout_time=20, timeout_unit="ms")
async def busy_device_refuses(dut):
    """The one test with the EEPROM model's own write cycle of 5 ms. A frame
    writes two bytes. A four-byte frame for another cell follows it straight
    away and is refused: the host pops 0xFF once, the bus shows one more START
    and one more STOP and is free, and i2c_master.s sits in its halt with the
    three unsent bytes still in its TX FIFO. After CLR and RUN, two frames of
    the control byte alone are refused as well: each pops 0xFF, and neither
    needs a CLR. Then i2c_pump.s polls, and the host pops the first ACK
    between 5.0 and 5.3 ms after the STOP that started the write cycle. The
    lower bound shows that the 5 ms were really in force. The same transfer
    goes on to read the two bytes. The cell of the refused frame is still
    erased."""
    host, lines, mdiv, pdiv = await start(dut, FAST, twc=TWC_MODEL)
    await send(host, mdiv, [WRITE, STORED_AT >> 8, STORED_AT & 0xFF, *STORED],
               [WRITE, REFUSED_AT >> 8, REFUSED_AT & 0xFF, REFUSED])
    got = await markers(host, mdiv, 1, len(STORED) + 3 + 4)
    assert got == bytes([NACKED]), f"after the refused frame the host popped {got.hex(' ')}, not ff"
    await ClockCycles(dut.clk, IDLE_TICKS * mdiv)               # the STOP behind the NACK, and anything that should not follow
    st, more = await host.status(MASTER), await host.pop(MASTER)
    assert (st, more, lines.read(), lines.seen()) == (HALTED, None, (1, 1), "2 STARTs and 2 STOPs"), (
        f"after the refused frame the status of i2c_master.s is {st:#04x}, a second pop gave {more}, SDA and SCL are"
        f" {lines.now} and the bus showed {lines.seen()}; it should be {HALTED:#04x}, None, (1, 1), 2 STARTs and 2 STOPs")
    spare = isa.FIFO_DEPTH - 3                                  # what a TX FIFO with three bytes in it still takes
    room = [await host.push(0, MASTER) for _ in range(spare + 1)]
    assert room == [True] * spare + [False], (
        f"the TX FIFO of the halted program does not hold exactly the three bytes that were not sent: pushes went {room}")

    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, MASTER)
    await send(host, mdiv, [WRITE], [WRITE])
    got = await markers(host, mdiv, 2, 2)
    assert got == bytes([NACKED, NACKED]), f"after two refused frames of one byte the host popped {got.hex(' ')}, not ff ff"
    st = await rests(host, lines, MASTER, mdiv, 2)
    assert st == WAITING, f"after two refused frames of one byte the status of i2c_master.s is {st:#04x}, not {WAITING:#04x}"
    assert (lines.read(), lines.seen()) == ((1, 1), "4 STARTs and 4 STOPs"), (
        f"after two more frames SDA and SCL are {lines.now} and the bus showed {lines.seen()}")
    spent = get_sim_time("ns") - lines.stop_ns[0]
    assert spent < TWC_MODEL // 2, (f"the refused frames ended {spent / 1e6:.3f} ms into the write cycle: too close to its end,"
                                    f" where the EEPROM model would acknowledge one and start a second cycle")

    refused = await poll(host, pdiv, TWC_MODEL)
    took = get_sim_time("ns") - lines.stop_ns[0]
    assert FIRST_ACK_NS[0] <= took <= FIRST_ACK_NS[1], (
        f"the first ACK came {took / 1e6:.3f} ms after the STOP that started the write cycle, after {refused} refused polls")
    dut._log.info(f"first ACK {took / 1e6:.3f} ms after the STOP, after {refused} refused polls")
    cmds = [*writing(STORED_AT >> 8, STORED_AT & 0xFF), START, *writing(READ), *reading(len(STORED)), STOP]
    got = await pump(host, pdiv, cmds, 6 + 2 * len(STORED))
    want = answers(STORED_AT >> 8, STORED_AT & 0xFF, READ, read=STORED)
    assert got == want, said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)
    assert cell(dut, REFUSED_AT) == ERASED, f"the cell of the refused frame holds {cell(dut, REFUSED_AT):#04x}"
    await finish(dut, host, lines, mdiv, pdiv, starts=4 + refused + 2, stops=5)


@cocotb.test(skip=not HAVE_MODEL, timeout_time=8, timeout_unit="ms")
async def another_address_is_not_answered(dut):
    """A four-byte frame whose control byte is 0xA2, a device with A0 high.
    Nobody acknowledges: the host pops 0xFF, the bus shows one START and one
    STOP and is free, i2c_master.s is in its halt and the cell is still
    erased. After CLR and RUN the same frame with 0xA0 is stored."""
    host, lines, mdiv, pdiv = await start(dut, FAST)
    await send(host, mdiv, [ELSEWHERE, OTHER_AT >> 8, OTHER_AT & 0xFF, OTHER])
    got = await markers(host, mdiv, 1, 4)
    assert got == bytes([NACKED]), f"after the frame to {ELSEWHERE:#04x} the host popped {got.hex(' ')}, not ff"
    await ClockCycles(dut.clk, IDLE_TICKS * mdiv)               # the STOP behind the NACK, and anything that should not follow
    st, more = await host.status(MASTER), await host.pop(MASTER)
    assert (st, more, lines.read(), lines.seen()) == (HALTED, None, (1, 1), "1 STARTs and 1 STOPs"), (
        f"after the frame to {ELSEWHERE:#04x} the status of i2c_master.s is {st:#04x}, a second pop gave {more}, SDA and SCL"
        f" are {lines.now} and the bus showed {lines.seen()}; it should be {HALTED:#04x}, None, (1, 1), 1 STARTs and 1 STOPs")
    await ready(dut, f"after the frame to {ELSEWHERE:#04x}")    # a write cycle would change the cell only at its end
    assert cell(dut, OTHER_AT) == ERASED, f"the frame to {ELSEWHERE:#04x} changed cell {OTHER_AT:#06x} to {cell(dut, OTHER_AT):#04x}"

    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, MASTER)
    await send(host, mdiv, [WRITE, OTHER_AT >> 8, OTHER_AT & 0xFF, OTHER])
    assert await rests(host, lines, MASTER, mdiv, 4) == WAITING, "the frame to 0xa0 left something to pop"
    await ready(dut, "after the frame to 0xa0")
    assert cell(dut, OTHER_AT) == OTHER, f"cell {OTHER_AT:#06x} holds {cell(dut, OTHER_AT):#04x}, not {OTHER:#04x}"
    await finish(dut, host, lines, mdiv, pdiv, starts=2, stops=2)


@cocotb.test(skip=not HAVE_MODEL, timeout_time=8, timeout_unit="ms")
async def address_only_frame_then_current_address_read(dut):
    """A frame writes three bytes, and a random read of the first leaves the
    device's address counter on the second. A current address read, START and
    the read control byte, returns the second. Its START command is given
    twice: the second finds SCL and SDA low, and the device follows only when
    the pump lets SDA go first. Then i2c_master.s sends a frame of the control
    byte and the two address bytes alone. The EEPROM model starts no write
    cycle for it: the next START with the read control byte is acknowledged at
    the first try and returns the three bytes from that address. That a frame
    ending in a STOP sets the address rests on the EEPROM model: see the
    docstring of this module."""
    host, lines, mdiv, pdiv = await start(dut, FAST)
    hi, lo = THREE_AT >> 8, THREE_AT & 0xFF
    await send(host, mdiv, [WRITE, hi, lo, *THREE])
    assert await rests(host, lines, MASTER, mdiv, 3 + len(THREE)) == WAITING, "the frame left something to pop"
    got, refused = await random_read(host, pdiv, THREE_AT, 1)
    want = answers(hi, lo, READ, read=THREE[:1])
    assert got == want, "random read: " + said(got, want)
    got = await pump(host, pdiv, [START, START, *writing(READ), *reading(1), STOP], 4)
    want = answers(READ, read=THREE[1:2])
    assert got == want, "current address read: " + said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)

    await send(host, mdiv, [WRITE, hi, lo])
    assert await rests(host, lines, MASTER, mdiv, 3) == WAITING, "the address-only frame left something to pop"
    assert not int(dut.eeprom.WriteActive.value), "the EEPROM model started a write cycle for a frame with no data"
    got = await pump(host, pdiv, [START, *writing(READ), *reading(len(THREE)), STOP], 2 + 2 * len(THREE))
    want = answers(READ, read=THREE)
    assert got == want, "read after the address-only frame: " + said(got, want)
    await rests(host, lines, PUMP, pdiv, 1)
    await finish(dut, host, lines, mdiv, pdiv, starts=1 + refused + 2 + 2 + 1 + 1, stops=5)
