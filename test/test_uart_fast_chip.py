"""programs/uart_tx_fast.s and programs/uart_rx_fast.s on the chip, at 921600
and 460800 baud, with the far end of each line played by code this project did
not write: UartSink and UartSource of cocotbext-uart, and sigrok's uart decoder
on a recording of the pins. The contract is docs/uart-fast-brief.md: 8N1, least
significant bit first, TX on output 0, RX on input 1, a bit of exactly 54
clocks with the CLKDIV of the files and of 108 with twice that, a receiver that
follows a sender up to 3 % off the nominal rate back to back. The CLKDIV comes
from the program files. tests/test_uart_fast.py holds the same programs to the
brief in the model, at every alignment; this module imports its helpers.

Until both programs are written every test here is skipped: a file is missing,
or holds no instruction.

The host. A byte at 921600 baud is 540 clocks, and a frame of the host port
driver in test.py is 408, so a push and a pop for every byte, 816 clocks, cannot
keep up with both lines at once. Every test here runs that same driver at the
port's fastest legal timing, four clocks per SCK half period: a frame is then
204 clocks. fastest_host() sets test.SCK_HALF for the length of one test and
puts it back.

What the outside tools do not see. The library is set to a baud rate, never to
the chip's clocks per bit, and it cuts its bit to whole nanoseconds: 1085 ns at
921600 and 2170 ns at 460800, where the chip's bit is 1080 and 2160. The sink
reads each data bit once, in the middle, and looks at neither the start bit nor
the stop bit, so it would read a transmitter several clocks a bit off as well.
The length of every level on TX is checked by tx_fault() of
tests/test_uart_fast.py on a sample per clock: our own code, not the library.
The source's edges are ideal and each test has them at one alignment against
the chip's ticks; the model tests go through every alignment. Off the rate the
library cannot stand at exactly 3 %: its whole nanoseconds nearest inside the
brief's range are 1054 and 1118, both 2.95 % off, where 3 % is 1053.47 and
1118.63 ns. So nothing here measures how far off a sender may be; window() of
the model tests does. sigrok's decoder also reads once in the middle of a bit
and takes a rate several percent off; it sees one level per clock through
write_vcd() of test_sigrok.py, and is skipped where sigrok-cli is not installed
(the gate-level job). No real UART has been on these lines.

Run from test/:   make COCOTB_TEST_MODULES=test_uart_fast_chip
"""
import sys
from contextlib import contextmanager
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotb.utils import get_sim_time
from cocotbext.uart import UartSink, UartSource

import test as bench                    # the host port driver; test.py also puts the repo root on sys.path
from test import reset, runs_after_idle, sample
from test_sigrok import SIGROK, decode, pins, pops, record, write_vcd
from test_uart_cocotbext import CLOCK_NS, OFF_FAST, OFF_SLOW, RX_ENG, TX_ENG, Line
from mockingbird import isa, model

sys.path.append(str(Path(__file__).resolve().parents[1] / "tests"))
import test_uart_fast as brief          # noqa: E402  the model tests: written(), program(), BIT, LONG, tx_fault(), differ()

SKIP = not brief.written()
if SKIP:
    cocotb.log.info(f"test_uart_fast_chip: every test is skipped. {brief.NOT_WRITTEN}")

FAST, SLOW = 921600, 460800
FASTEST_SCK_HALF = 4                    # core clocks per SCK half period: the port's minimum. A frame is 51 of them.
SETTLE = 192                            # clocks from a program's start to the first push; the model tests want TX high by then
# baud: bytes each way, more than a FIFO holds. Both directions come from LONG of the model tests, 400 random bytes.
SUSTAINED = {FAST: 64, SLOW: 20}
assert min(SUSTAINED.values()) > isa.FIFO_DEPTH, "a sustained stream has to be longer than a FIFO"
# A sender off the nominal rate, 921600 baud, where a bit is 1085.07 ns. baud: the bit in ns the library makes of
# it (it cuts 1e9 / baud to whole ns). The brief's 3 % fast is 1053.47 ns and 3 % slow is 1118.63 ns; these are
# the whole nanoseconds nearest inside that range. 949,248 baud, 3 % fast, would be cut to 1053 ns: outside it.
OFF_RATES = {948_766: 1054, 893_952: 1118}
# sigrok at 921600 baud. A frame is a start bit, the bits as they come, least significant first, the byte, a stop bit.
TO_LINE = bytes([0x53, 0xA3, 0x00])     # host to chip to the TX line
TX_SAYS = ["Start bit", *"11001010", "53", "Stop bit",
           "Start bit", *"11000101", "A3", "Stop bit",
           "Start bit", *"00000000", "00", "Stop bit"]
TO_CHIP = bytes([0x4D, 0x5C, 0xFF])     # cocotbext-uart's source to the RX line to chip to host
RX_SAYS = ["Start bit", *"10110010", "4D", "Stop bit",
           "Start bit", *"00111010", "5C", "Stop bit",
           "Start bit", *"11111111", "FF", "Stop bit"]
MODEL_BYTES = (0x5A, 0xA3)              # as uart_tx_bytes_match_model in test.py


@contextmanager
def fastest_host():
    """The host port driver of test.py at the port's fastest legal timing, for one test."""
    was, bench.SCK_HALF = bench.SCK_HALF, FASTEST_SCK_HALF
    try:
        yield
    finally:
        bench.SCK_HALF = was


async def start(dut, baud, tx=False, rx=False, lib=None):
    """Reset the chip, put the library on the lines, load the programs with the
    CLKDIV for baud and start them. The library is set to lib, or to baud. The
    RX line is high from before the load. Both lines then idle for SETTLE clocks.
    -> (host, sink, source), with None for a side that was not asked for."""
    host = await reset(dut)
    sink = source = None
    if tx:
        prog, div = brief.program(brief.TX, baud)
        assert prog.pins["TX"] == 0, "test/tb.v has a one-bit copy of uo_out[0] only"
        sink = UartSink(dut.uo_out0, baud=lib or baud, bits=8, stop_bits=1)
        await host.load(prog, eng=TX_ENG, CLKDIV=div)
    if rx:
        prog, div = brief.program(brief.RX, baud)
        source = UartSource(Line(dut.ui_in, prog.pins["RX"], host), baud=lib or baud, bits=8, stop_bits=1)
        await host.load(prog, eng=RX_ENG, CLKDIV=div)
    for eng in [TX_ENG] * tx + [RX_ENG] * rx:
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    await ClockCycles(dut.clk, SETTLE)
    return host, sink, source


async def exchange(dut, host, baud, what, sink=None, to_line=b"", source=None, to_chip=b""):
    """The host pushes to_line as fast as the TX FIFO takes it while the source
    sends to_chip, and pops what arrives: a push frame and a pop frame in turn,
    so with a line in each direction both run back to back. The sink must read
    exactly to_line and the host must pop exactly to_chip, with RX_OVF clear
    and nothing more in the two bit times after that. With a sink, TX is read
    every clock from the first push on: it must be high until the first start
    bit, then exactly the frames of to_line with every bit brief.BIT[baud]
    clocks and no gap, since a byte was always waiting, then high. The wait
    ends two frames after the last byte was due from a sender 3 % slow.
    -> (clocks from the first push to the last byte, pushes refused on a full TX FIFO)"""
    bit = brief.BIT[baud]
    left, got, trace, refused = list(to_line), bytearray(), [], 0
    most = (max(len(to_line), len(to_chip)) + 2) * 11 * bit
    watch = cocotb.start_soon(sample(dut, 0, most + 4 * bit, trace)) if sink else None
    await FallingEdge(dut.clk)                                  # line edges between the chip's clock edges
    began = get_sim_time("ns")
    give_up = began + most * CLOCK_NS
    if to_chip:
        source.write_nowait(bytes(to_chip))
    while get_sim_time("ns") < give_up and (len(got) < len(to_chip) or sink and sink.count() < len(to_line)):
        if left:
            if await host.push(left[0], eng=TX_ENG):            # refused while the TX FIFO is full
                del left[0]
            else:
                refused += 1
        if len(got) < len(to_chip):
            if (byte := await host.pop(eng=RX_ENG)) is not None:
                got.append(byte)
        elif not left:
            await ClockCycles(dut.clk, bit)                     # only the sink's last bytes are still to come
    took = int(get_sim_time("ns") - began) // CLOCK_NS
    await ClockCycles(dut.clk, 2 * bit)
    faults = []
    if sink:
        watch.cancel()
        read = bytes(sink.read_nowait())
        if read != bytes(to_line):
            at = next((i for i, (a, b) in enumerate(zip(to_line, read)) if a != b), min(len(to_line), len(read)))
            pushed, came = (bytes(side[at:at + 4]).hex(" ") or "no more" for side in (to_line, read))
            faults.append(f"the library's sink read {len(read)} bytes where the host pushed {len(to_line)};"
                          f" they part at byte {at}: pushed {pushed}, read {came}")
        if fault := brief.tx_fault(trace, bit, to_line, idle_until=1):
            faults.append(fault)
    if source:
        if (more := await host.pop(eng=RX_ENG)) is not None:
            got.append(more)
        ovf = bool(await host.status(RX_ENG) & isa.ST_RX_OVF)
        if bytes(got) != bytes(to_chip) or ovf:
            faults.append(f"the library's source sent {len(to_chip)} bytes and " + brief.differ(to_chip, got, ovf))
    assert not faults, f"{what}: " + "; ".join(faults)
    return took, refused


@cocotb.test(skip=SKIP, timeout_time=3, timeout_unit="ms")
@cocotb.parametrize(baud=list(SUSTAINED))
async def uart_fast_both_ways_at_once_sustained_with_cocotbext(dut, baud):
    """Both programs on two engines, with the library at the nominal baud rate
    on both lines and the host at its fastest: 64 bytes each way at 921600, and
    20 at 460800 with twice the CLKDIV. The bytes of both directions cross at
    the same time and each stream is longer than a FIFO holds. The sink reads
    what the host pushed, the host pops what the source sent, RX_OVF stays
    clear, and TX, read every clock, is exactly the frames back to back with
    every bit 54 (108) clocks: the transmitter never ran dry."""
    count = SUSTAINED[baud]
    with fastest_host():
        host, sink, source = await start(dut, baud, tx=True, rx=True)
        took, refused = await exchange(dut, host, baud, f"{count} bytes each way at {baud} baud, the library at {baud}",
                                       sink=sink, to_line=brief.LONG[:count], source=source, to_chip=brief.LONG[-count:])
    dut._log.info(f"{count} bytes each way at {baud} baud in {took} clocks, {refused} pushes refused on a full TX FIFO")


@cocotb.test(skip=SKIP, timeout_time=2, timeout_unit="ms")
async def uart_rx_fast_follows_cocotbext_source_off_rate(dut):
    """programs/uart_rx_fast.s at 921600 baud with the library's source off the
    nominal rate on purpose: 24 bytes back to back from a sender with a bit of
    1054 ns, 2.95 % fast, and then 24 from a second source on the same line
    with a bit of 1118 ns, 2.95 % slow. Those are the library's whole
    nanoseconds nearest inside the brief's 3 %. The host pops while the bytes
    arrive. Every byte must come out in order, with RX_OVF clear."""
    for lib, ns in OFF_RATES.items():
        assert int(1e9 / lib) == ns, f"the library's bit at {lib} baud is not {ns} ns"
    fast, slow = OFF_RATES

    def what(lib, side):
        return (f"24 bytes back to back at {FAST} baud from a sender with a bit of {OFF_RATES[lib]} ns"
                f" ({OFF_RATES[lib] / CLOCK_NS} clocks, 2.95 % {side})")

    with fastest_host():
        host, _, source = await start(dut, FAST, rx=True, lib=fast)
        await exchange(dut, host, FAST, what(fast, "fast"), source=source, to_chip=OFF_FAST)
        rx = brief.program(brief.RX)[0].pins["RX"]
        source = UartSource(Line(dut.ui_in, rx, host), baud=slow, bits=8, stop_bits=1)     # the first source stays idle
        await ClockCycles(dut.clk, 2 * brief.BIT[FAST])
        await exchange(dut, host, FAST, what(slow, "slow"), source=source, to_chip=OFF_SLOW)


@cocotb.test(skip=SKIP, timeout_time=1, timeout_unit="ms")
async def uart_tx_fast_bytes_match_model(dut):
    """programs/uart_tx_fast.s with the CLKDIV of its file: two bytes pushed
    before the start leave TX with the bit timing of the reference model,
    level for level in clocks from the first start bit on, and the frames
    are the two bytes with every bit 54 clocks."""
    prog, div = brief.program(brief.TX)
    tx, bit = prog.pins["TX"], brief.BIT[FAST]
    n = len(MODEL_BYTES) * 10 * bit + 1200
    trace = []
    with fastest_host():
        host = await reset(dut)
        await host.load(prog, CLKDIV=div)
        await host.cfg("CTRL", isa.CTRL_CLR)
        for b in MODEL_BYTES:
            assert await host.push(b), f"the push of {b:#04x} was refused with the TX FIFO empty"
        sampler = cocotb.start_soon(sample(dut, tx, n, trace))
        await host.cfg("CTRL", isa.CTRL_RUN)
        await sampler
        status = await host.status()
    chip = model.Chip()
    chip.load(prog, CLKDIV=div)
    e = chip.engines[0]
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_CLR)
    for b in MODEL_BYTES:
        e.push(b)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(n)
    rtl, ref = ([clocks for _, clocks in runs_after_idle(levels, 1)] for levels in (trace, chip.pin_trace(tx)))
    assert rtl == ref, (f"the chip and the model differ on TX. From the first start bit the levels last {rtl} clocks"
                        f" on the chip and {ref} in the model")
    fault = brief.tx_fault(trace, bit, MODEL_BYTES)             # after the model: a difference from it is the RTL's
    assert fault is None, f"two bytes pushed before the start, at {FAST} baud: {fault}"
    assert status & isa.ST_TX_EMPTY, f"status {status:#04x} after both bytes: the TX FIFO is not empty"


@cocotb.test(skip=SKIP or SIGROK is None, timeout_time=1, timeout_unit="ms")
async def uart_fast_lines_are_decoded_by_sigrok(dut):
    """Both programs on two engines at 921600 baud. The host pushes three bytes
    while cocotbext-uart's source sends three others. sigrok's uart decoder at
    921600 baud must read the pushed bytes on TX and the sent bytes on the line
    into RX, each between a start bit and a stop bit and with no frame error,
    and the host must pop the bytes the decoder read on that line."""
    bit = brief.BIT[FAST]
    tx, rx = brief.program(brief.TX)[0].pins["TX"], brief.program(brief.RX)[0].pins["RX"]
    seen = []
    with fastest_host():
        host, _, source = await start(dut, FAST, tx=True, rx=True)
        recording = cocotb.start_soon(record(dut, (10 * len(TO_LINE) + 16) * bit, seen))   # the frames and 16 bit times
        await FallingEdge(dut.clk)                              # line edges between the chip's clock edges
        source.write_nowait(TO_CHIP)
        for byte in TO_LINE:
            assert await host.push(byte), f"the push of {byte:#04x} was refused with three bytes or fewer in the TX FIFO"
        await recording
        got = await pops(host, len(TO_CHIP), RX_ENG)
    vcd = write_vcd("sigrok_uart_fast", **pins(seen, 1, tx=tx), **pins(seen, 0, rx=rx))
    decode(vcd, f"uart:rx=tx:baudrate={FAST}", TX_SAYS)
    decode(vcd, f"uart:rx=rx:baudrate={FAST}", RX_SAYS)
    assert got == TO_CHIP, f"the host popped {got.hex(' ')} and the source sent {TO_CHIP.hex(' ')}"
