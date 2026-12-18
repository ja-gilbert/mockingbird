"""A second opinion on programs/uart_tx.s and programs/uart_rx.s from code this
project did not write. The chip runs the programs, and the other end of each
line is UartSink or UartSource from cocotbext-uart instead of
mockingbird/uart.py. The contract comes from the two program headers and row 1
of docs/flexibility-probe.md: 8N1, least significant bit first, line idle
high, TX on output 0, RX on input 1, 9600 to 230400 baud, a byte with a bad
stop bit dropped, a byte that finds the RX FIFO full dropped with RX_OVF set.
Every expected byte is in the tables below. Nothing here is computed with
mockingbird/uart.py or the model; test.py is imported only for its host port
driver.

The library is set to the nominal baud rate, never to the chip's own clocks
per bit. At 115200 its bit is 434 clocks, and the chip's bit with the shipped
CLKDIV 54 is 432. Our other UART tests give both ends the same clocks per bit.

The sink reads each data bit once, in the middle, and looks at neither the
start bit nor the stop bit. The source has no parity and no break. So the
library checks bytes, bit order and that the two ends keep step at rates
0.47 % apart, and the idle level of TX is read from the pin. The library
measures neither a bit nor a stop bit.

Two checks were added for the rate. The first TX test also samples the pin
every clock and requires every level to last a whole number of 432-clock
bits: that part is our own code, not the library. And one RX test puts the
source 3 % above and below the chip's own rate on purpose, inside the
tolerance the header of programs/uart_rx.s states.

Run from test/:   make COCOTB_TEST_MODULES=test_uart_cocotbext
"""
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotb.utils import get_sim_time
from cocotbext.uart import UartSink, UartSource

from test import reset, runs_after_idle, sample     # the host port driver; test.py also puts the repo root on sys.path
from test_spi_cocotbext import Pin      # one bit of a testbench vector as a signal
from mockingbird import asm, isa

PROGS = Path(__file__).resolve().parents[1] / "programs"
CLOCK_NS = 20                           # the bench clock that reset() in test.py starts
TX_ENG, RX_ENG = 0, 1                   # uart_tx.s runs on engine 0 and uart_rx.s on engine 1
# baud: (CLKDIV, bytes each way). None is the CLKDIV the programs ship with, 54. The other two rates are
# the ends of the range in row 1 of docs/flexibility-probe.md, with the headers' clock / (8 x baud).
RATES = {115200: (None, 6), 230400: (27, 3), 9600: (651, 1)}
# Six bytes each way at the shipped rate. Only 00 and ff read the same backwards. The first byte of each row
# also goes alone at 9600 baud: its first bit differs from the start bit and its last bit from both its
# neighbours, so a read one bit early or late changes it, and on an inverted line it does not read as itself.
TO_LINE = bytes([0x53, 0xA3, 0x00, 0xFF, 0x55, 0xD1])       # host to chip to sink
TO_CHIP = bytes([0x4D, 0x5C, 0xFF, 0x00, 0xAA, 0x27])       # source to chip to host
ALONE = (bytes([0x4B]), bytes([0x65]))                      # one byte each way after an idle line
NINE = [0x1C3, 0x05A, 0x196]            # nine data bits each. The chip reads eight and takes the ninth for the stop bit,
GOOD = bytes([0xC3, 0x96])              # so the middle frame has a bad stop bit and the other two a long one
SHIPPED_BIT = 432                       # clocks in one bit of uart_tx.s as shipped: CLKDIV 54 x 8 ticks, 115,741 baud at 50 MHz
# A sender off the chip's rate. At CLKDIV 8 the chip's bit is 64 clocks, 1280 ns, 781,250 baud. The header of
# uart_rx.s allows a back-to-back sender 3.90 % fast or 4.00 % slow. baud: the bit in ns the library makes
# of it (it cuts 1e9 / baud to whole ns), 3 % above and 3 % below.
OFF_DIV = 8
OFF_RATES = {804_687: 1242, 757_812: 1319}
# 24 bytes each, all different: bit 7 set and clear, bits 6 and 7 different both ways.
OFF_FAST = bytes([0x00, 0xFF, 0x40, 0x80, 0x55, 0xAA, 0x7F, 0xBF, 0x01, 0xFE, 0x41, 0x82,
                  0x54, 0xAB, 0x7E, 0xBD, 0x13, 0xEC, 0x4B, 0x96, 0x5A, 0xA5, 0x3C, 0xC3])
OFF_SLOW = OFF_FAST[::-1]
# Nobody pops: as many as the RX FIFO holds are kept and two dropped; then two more. Taken from the table above.
FLOOD = OFF_FAST[:isa.FIFO_DEPTH + 4]
assert len(FLOOD) == isa.FIFO_DEPTH + 4, "OFF_FAST has too few bytes for a FIFO of this size"
# From the host to the line, three bytes more than the TX FIFO holds, from the same table. A push takes the host
# 408 clocks and a byte takes the line 4320. So the engine has taken two bytes when the FIFO is first full, and
# the push after that, the third past what the FIFO holds, is refused until the engine takes another.
BURST = OFF_FAST[:isa.FIFO_DEPTH + 3]


class Line(Pin):
    """Pin with setimmediatevalue, which UartSource calls once to put its line high."""

    def setimmediatevalue(self, level):
        self.value = level


async def start(dut, baud, tx=False, rx=False, bits=8, clkdiv=None):
    """Reset the chip, put the library on the lines, load and start the
    programs. The RX line is high from before the load. Both lines then idle
    for two bit times. clkdiv sets the chip's CLKDIV apart from the library's
    baud rate; without it the CLKDIV is the one RATES has for that rate.
    -> (host, sink, source, clocks in one bit at the nominal rate), with None
    for a side that was not asked for."""
    host = await reset(dut)
    clkdiv = clkdiv or RATES[baud][0]
    over = {"CLKDIV": clkdiv} if clkdiv else {}
    sink = source = None
    if tx:
        prog = asm.assemble((PROGS / "uart_tx.s").read_text())
        assert prog.pins["TX"] == 0, "test/tb.v has a one-bit copy of uo_out[0] only"
        sink = UartSink(dut.uo_out0, baud=baud, bits=8, stop_bits=1)
        await host.load(prog, eng=TX_ENG, **over)
    if rx:
        prog = asm.assemble((PROGS / "uart_rx.s").read_text())
        source = UartSource(Line(dut.ui_in, prog.pins["RX"], host), baud=baud, bits=bits, stop_bits=1)
        await host.load(prog, eng=RX_ENG, **over)
    for eng in [TX_ENG] * tx + [RX_ENG] * rx:
        await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng=eng)
    bit = round(1e9 / baud / CLOCK_NS)
    await ClockCycles(dut.clk, 2 * bit)
    return host, sink, source, bit


async def exchange(dut, host, bit, what, sink=None, to_line=b"", source=None, to_chip=b""):
    """The host pushes to_line as fast as the TX FIFO takes it while the source
    sends to_chip, and pops what arrives, so both directions run back to back.
    The sink must read exactly to_line and the host must pop exactly to_chip.
    Nothing more may come in the two bit times after that, and TX must then be
    high: the library cannot report the idle level, so this reads the pin. The
    wait ends two frame times after the last byte was due.
    -> for each push that found the TX FIFO full, how many bytes had gone in before it."""
    left, got, refused = list(to_line), bytearray(), []
    await FallingEdge(dut.clk)                                  # line edges between the chip's clock edges
    if to_chip:
        source.write_nowait(to_chip)
    give_up = get_sim_time("ns") + (max(len(to_line), len(to_chip)) + 2) * 10 * bit * CLOCK_NS
    while get_sim_time("ns") < give_up and (len(got) < len(to_chip) or sink and sink.count() < len(to_line)):
        if left:
            if await host.push(left[0], eng=TX_ENG):            # refused while the TX FIFO is full
                del left[0]
            else:
                refused.append(len(to_line) - len(left))
        if len(got) < len(to_chip):
            if (byte := await host.pop(eng=RX_ENG)) is not None:
                got.append(byte)
        elif not left:
            await ClockCycles(dut.clk, bit)                     # only the sink's last bytes are still to come
    await ClockCycles(dut.clk, 2 * bit)
    read = bytes(sink.read_nowait()) if sink else b""
    more = await host.pop(eng=RX_ENG) if source else None
    assert (read, bytes(got), more) == (to_line, to_chip, None), (
        f"{what}: the sink read {read.hex(' ')} and the host pushed {to_line.hex(' ')}; the host popped"
        f" {got.hex(' ')} and the source sent {to_chip.hex(' ')}; a pop after that gave {more}")
    assert sink is None or sink.idle() and dut.uo_out0.value == 1, (
        f"{what}: TX is not idle and high two bit times after the last byte")
    assert source is None or not await host.status(RX_ENG) & isa.ST_RX_OVF, f"{what}: RX_OVF is set"
    return refused


async def sent(dut, source, bit, frames):
    """Wait until the source has sent its last stop bit, for at most two frames
    of eleven bits longer than these frames take, and then two bit times more."""
    for _ in range((frames + 2) * 11):
        if source.idle():
            break
        await ClockCycles(dut.clk, bit)
    await ClockCycles(dut.clk, 2 * bit)


async def pop_all(host, most):
    """-> what the host can pop, stopping one byte past the most that may be there."""
    got = bytearray()
    while len(got) <= most and (byte := await host.pop(eng=RX_ENG)) is not None:
        got.append(byte)
    return bytes(got)


@cocotb.test(timeout_time=6, timeout_unit="ms")
async def uart_tx_is_read_by_cocotbext_sink(dut):
    """programs/uart_tx.s as shipped, with UartSink at 115200 baud on TX. Three
    bytes more than the TX FIFO holds go out back to back. The host pushes
    faster than the line sends, so the FIFO fills, a push is refused, and the
    host refills the FIFO while the engine sends. The sink reads them all.
    Then the line idles for a frame time and more, one byte goes out alone,
    and the sink reads that.

    The rate, which the library cannot check to better than a few percent: TX
    is also sampled every clock while the burst goes out, and every level
    between the first start bit and the last stop bit must last a whole number
    of 432-clock bits, with at least one of exactly 432."""
    host, sink, _, bit = await start(dut, 115200, tx=True)
    trace = []
    watch = cocotb.start_soon(sample(dut, 0, (len(BURST) + 3) * 10 * bit, trace))     # longer than exchange() waits
    refused = await exchange(dut, host, bit, f"{len(BURST)} bytes back to back", sink=sink, to_line=BURST)
    watch.cancel()
    assert refused, "no push was refused: the TX FIFO was never full while the engine sent"
    assert refused[0] > isa.FIFO_DEPTH, (                       # what the FIFO holds, and what the engine took meanwhile
        f"a push was refused after {refused[0]} bytes: the TX FIFO holds {isa.FIFO_DEPTH}")
    levels = [n for _, n in runs_after_idle(trace, 1)]
    assert levels and all(n % SHIPPED_BIT == 0 for n in levels) and SHIPPED_BIT in levels, (
        f"TX levels lasted {levels} clocks; as shipped a bit is {SHIPPED_BIT} clocks")
    await ClockCycles(dut.clk, 10 * bit)
    await exchange(dut, host, bit, "one byte after an idle line", sink=sink, to_line=ALONE[0])


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def uart_rx_reads_cocotbext_source(dut):
    """programs/uart_rx.s as shipped, with UartSource at 115200 baud on RX. Six
    bytes arrive back to back while the host pops, and the host gets them.
    Then the line idles for a frame time and more, one byte arrives alone, and
    the host gets that."""
    host, _, source, bit = await start(dut, 115200, rx=True)
    await exchange(dut, host, bit, "six bytes back to back", source=source, to_chip=TO_CHIP)
    await ClockCycles(dut.clk, 10 * bit)
    await exchange(dut, host, bit, "one byte after an idle line", source=source, to_chip=ALONE[1])


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def uart_rx_follows_cocotbext_source_3_percent_off_rate(dut):
    """programs/uart_rx.s at CLKDIV 8, where the chip's own rate is 781,250 baud,
    with the library's source set off that rate on purpose: 24 bytes back to
    back at 804,687 baud, 3 % fast, and then 24 from a second source on the
    same line at 757,812 baud, 3 % slow. The host pops while the bytes arrive.
    Every byte must come out in order, with RX_OVF clear. Back to back and
    fast is the case where a receiver that is late back at its start-bit wait
    falls behind byte by byte."""
    for baud, ns in OFF_RATES.items():
        assert int(1e9 / baud) == ns, f"the library's bit at {baud} baud is not {ns} ns"
    fast, slow = OFF_RATES
    host, _, source, bit = await start(dut, fast, rx=True, clkdiv=OFF_DIV)
    await exchange(dut, host, bit, "24 bytes back to back from a sender 3 % fast", source=source, to_chip=OFF_FAST)
    rx = asm.assemble((PROGS / "uart_rx.s").read_text()).pins["RX"]
    source = UartSource(Line(dut.ui_in, rx, host), baud=slow, bits=8, stop_bits=1)     # the first source stays idle
    bit = round(1e9 / slow / CLOCK_NS)
    await ClockCycles(dut.clk, 2 * bit)
    await exchange(dut, host, bit, "24 bytes back to back from a sender 3 % slow", source=source, to_chip=OFF_SLOW)


@cocotb.test(timeout_time=6, timeout_unit="ms")
@cocotb.parametrize(baud=list(RATES))
async def uart_both_ways_at_once_with_cocotbext(dut, baud):
    """Both programs at once on two engines, with the library at the nominal
    baud rate on both lines: at 115200 as shipped, and at the two ends of the
    range the probe claims, 230400 and 9600, with the CLKDIV for that rate
    and fewer bytes. The bytes of both directions cross at the same time."""
    count = RATES[baud][1]
    host, sink, source, bit = await start(dut, baud, tx=True, rx=True)
    await exchange(dut, host, bit, f"{count} bytes each way at {baud} baud",
                   sink=sink, to_line=TO_LINE[:count], source=source, to_chip=TO_CHIP[:count])


@cocotb.test(timeout_time=6, timeout_unit="ms")
async def uart_rx_overflow_keeps_step_with_cocotbext_source(dut):
    """Four bytes more than the RX FIFO holds arrive back to back at 115200 baud
    and the host pops nothing until all but two of them are in. The RX FIFO
    keeps the first ones until it is full, the next two are dropped and RX_OVF
    and RX_FULL are set. The host starts to pop one bit into the frame after
    those, and its first pop is done before that frame's stop bit. So the last
    two bytes find room and must arrive whole: the receiver is still in step
    with the line. Emptying the FIFO takes the host longer than a frame, so the
    first of the two is in before the host gets to the end."""
    host, _, source, bit = await start(dut, 115200, rx=True)
    kept, late = FLOOD[:isa.FIFO_DEPTH], FLOOD[isa.FIFO_DEPTH + 2:]
    await FallingEdge(dut.clk)
    source.write_nowait(FLOOD)
    await ClockCycles(dut.clk, (len(FLOOD) - len(late)) * 10 * bit + bit)
    assert source.count() == len(late) - 1, "the source should be one bit into the frame after the dropped ones"
    st = await host.status(RX_ENG)
    assert st & isa.ST_RX_OVF and st & isa.ST_RX_FULL, f"status {st:#04x} after {len(FLOOD) - len(late)} frames with no pop"
    # A host frame is 408 clocks and a bit 434: the status frame and the first pop take under two bit times.
    got = await pop_all(host, len(kept) + len(late))            # the FIFO's bytes, and what came in meanwhile
    await sent(dut, source, bit, len(late))
    got += await pop_all(host, len(late))
    assert got == kept + late, (f"the host popped {got.hex(' ')}; {kept.hex(' ')} came before the FIFO was full"
                                f" and {late.hex(' ')} after the host had emptied it")


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def uart_rx_drops_a_bad_stop_bit_from_cocotbext_source(dut):
    """The library cannot send a bad stop bit as such. Set to nine data bits it
    sends one more bit where the chip, which reads eight, expects the stop bit.
    Three frames at 115200 baud: ninth bit 1, 0 and 1. The host must get the
    first and third bytes and not the second, with RX_OVF clear."""
    host, _, source, bit = await start(dut, 115200, rx=True, bits=9)
    await FallingEdge(dut.clk)
    source.write_nowait(NINE)
    await sent(dut, source, bit, len(NINE))
    got = await pop_all(host, len(NINE))
    assert got == GOOD, f"the host popped {got.hex(' ')}; of {[hex(w) for w in NINE]} only {GOOD.hex(' ')} had a stop bit"
    assert not await host.status(RX_ENG) & isa.ST_RX_OVF, "RX_OVF is set"
