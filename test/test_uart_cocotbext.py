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
0.47 % apart, and the idle level of TX is read from the pin. Nothing here
measures a bit or a stop bit: that stays with the model.

Run from test/:   make COCOTB_TEST_MODULES=test_uart_cocotbext
"""
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotb.utils import get_sim_time
from cocotbext.uart import UartSink, UartSource

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_spi_cocotbext import Pin      # one bit of a testbench vector as a signal
from mockingbird import asm, isa

PROGS = Path(__file__).resolve().parents[1] / "programs"
CLOCK_NS = 20                           # the bench clock that reset() in test.py starts
TX_ENG, RX_ENG = 0, 1                   # uart_tx.s runs on engine 0 and uart_rx.s on engine 1
# baud: (CLKDIV, bytes each way). None is the CLKDIV the programs ship with, 54. The other two rates are
# the ends of the range in row 1 of docs/flexibility-probe.md, with the headers' clock / (8 x baud).
RATES = {115200: (None, 6), 230400: (27, 3), 9600: (651, 1)}
# Six bytes are more than a FIFO holds. Only 00 and ff read the same backwards. The first byte of each row
# also goes alone at 9600 baud: its first bit differs from the start bit and its last bit from both its
# neighbours, so a read one bit early or late changes it, and on an inverted line it does not read as itself.
TO_LINE = bytes([0x53, 0xA3, 0x00, 0xFF, 0x55, 0xD1])       # host to chip to sink
TO_CHIP = bytes([0x4D, 0x5C, 0xFF, 0x00, 0xAA, 0x27])       # source to chip to host
ALONE = (bytes([0x4B]), bytes([0x65]))                      # one byte each way after an idle line
FLOOD = bytes([0x31, 0x62, 0xC4, 0x89, 0x13, 0x26, 0x4C, 0x98])     # nobody pops: four are kept and two dropped; then two more
NINE = [0x1C3, 0x05A, 0x196]            # nine data bits each. The chip reads eight and takes the ninth for the stop bit,
GOOD = bytes([0xC3, 0x96])              # so the middle frame has a bad stop bit and the other two a long one


class Line(Pin):
    """Pin with setimmediatevalue, which UartSource calls once to put its line high."""

    def setimmediatevalue(self, level):
        self.value = level


async def start(dut, baud, tx=False, rx=False, bits=8):
    """Reset the chip, put the library on the lines, load and start the
    programs. The RX line is high from before the load. Both lines then idle
    for two bit times. -> (host, sink, source, clocks in one bit at the nominal
    rate), with None for a side that was not asked for."""
    host = await reset(dut)
    over = {"CLKDIV": RATES[baud][0]} if RATES[baud][0] else {}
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
    wait ends two frame times after the last byte was due."""
    left, got = list(to_line), bytearray()
    await FallingEdge(dut.clk)                                  # line edges between the chip's clock edges
    if to_chip:
        source.write_nowait(to_chip)
    give_up = get_sim_time("ns") + (max(len(to_line), len(to_chip)) + 2) * 10 * bit * CLOCK_NS
    while get_sim_time("ns") < give_up and (len(got) < len(to_chip) or sink and sink.count() < len(to_line)):
        if left and await host.push(left[0], eng=TX_ENG):       # refused while the TX FIFO is full
            del left[0]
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


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def uart_tx_is_read_by_cocotbext_sink(dut):
    """programs/uart_tx.s as shipped, with UartSink at 115200 baud on TX. Six
    bytes go out back to back, two more than the TX FIFO holds, and the sink
    reads them. Then the line idles for a frame time and more, one byte goes
    out alone, and the sink reads that."""
    host, sink, _, bit = await start(dut, 115200, tx=True)
    await exchange(dut, host, bit, "six bytes back to back", sink=sink, to_line=TO_LINE)
    await ClockCycles(dut.clk, 10 * bit)
    await exchange(dut, host, bit, "one byte after an idle line", sink=sink, to_line=ALONE[0])


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def uart_rx_reads_cocotbext_source(dut):
    """programs/uart_rx.s as shipped, with UartSource at 115200 baud on RX. Six
    bytes arrive back to back, two more than the RX FIFO holds, while the host
    pops, and the host gets them. Then the line idles for a frame time and
    more, one byte arrives alone, and the host gets that."""
    host, _, source, bit = await start(dut, 115200, rx=True)
    await exchange(dut, host, bit, "six bytes back to back", source=source, to_chip=TO_CHIP)
    await ClockCycles(dut.clk, 10 * bit)
    await exchange(dut, host, bit, "one byte after an idle line", source=source, to_chip=ALONE[1])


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


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def uart_rx_overflow_keeps_step_with_cocotbext_source(dut):
    """Eight bytes arrive back to back at 115200 baud and the host pops nothing
    until six of them are in. The RX FIFO keeps the first four, the next two
    are dropped and RX_OVF and RX_FULL are set. The host then empties the FIFO
    during the seventh frame, before its stop bit, so the seventh and eighth
    bytes must arrive whole: the receiver is still in step with the line."""
    host, _, source, bit = await start(dut, 115200, rx=True)
    kept, late = FLOOD[:isa.FIFO_DEPTH], FLOOD[isa.FIFO_DEPTH + 2:]
    await FallingEdge(dut.clk)
    source.write_nowait(FLOOD)
    await ClockCycles(dut.clk, (len(FLOOD) - len(late)) * 10 * bit + bit)
    assert source.count() == len(late) - 1, "the source should be one bit into its seventh frame"
    st = await host.status(RX_ENG)
    assert st & isa.ST_RX_OVF and st & isa.ST_RX_FULL, f"status {st:#04x} after six frames with no pop"
    got = await pop_all(host, len(kept))                        # a status frame and five pops take under six bit times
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
