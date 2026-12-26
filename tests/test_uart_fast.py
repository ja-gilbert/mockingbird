"""programs/uart_tx_fast.s and programs/uart_rx_fast.s against docs/uart-fast-brief.md: UART at 921600 and
460800 baud, 8N1. Everything runs in the model with the host limited to the real port's byte rate
(model.Host). The tests know the brief and UART and nothing of how the programs are built: each runs at the
CLKDIV of its own file for 921600 and at twice that for 460800, and the chip's own bit is 54 and 108 clocks.

The transmitter: every level on TX is a whole number of bits of exactly 54 (108) clocks, frames are 10 bits
apart while a byte is waiting, and a gap is a longer stop bit, never a short one.

The receiver: senders at 100 %, 103 % and 97 % of the nominal rate (requirement 4), back to back. One clock is
20 ns and the nominal bit is 54.25 (108.5) clocks, so the sender's line is built here with a bit that is not a
whole number of clocks: edge k of its stream falls at clock floor(phase + k x bit), in exact fractions, so no
rounding adds up over a stream. Each sender is tried at every quarter-clock phase over one tick, and with 400
bytes at four phases, because a receiver that is late back at its start bit falls behind byte by byte and
loses one only after many. Then its other duties: a bad stop bit, a full RX FIFO, a CLR in the middle of a
frame (the brief does not name that one: the expectation is UART's own). The receiver is started with its
line already high, as on a real wire. Last, both programs on two engines of one chip, TX wired to RX.

"Whole" means every byte arrived, in order, with RX_OVF clear.

While either program is not written yet every test here is skipped. written() decides that, and
test/test_uart_fast_chip.py imports it.

window() is not a test: it measures the receiver's window in whole clocks. WINDOW is what it measured on
2026-12-25 with the receiver as Jamie wrote it, and the one table here whose values come from a run and not
from the brief. test_rx_window_is_the_one_measured holds the receiver to it.

Run alone:   python -m pytest tests/test_uart_fast.py -q
"""
import random
from fractions import Fraction
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, uart

PROGS = Path(__file__).resolve().parents[1] / "programs"
TX, RX = PROGS / "uart_tx_fast.s", PROGS / "uart_rx_fast.s"

NOT_WRITTEN = ("programs/uart_tx_fast.s or programs/uart_rx_fast.s is not written yet: "
               "a file is missing or holds no instruction")


def written():
    """False while either program is missing or holds no instruction: an empty file, or comments, labels
    and directives only. A file that does not assemble counts as written: the tests say why."""
    for path in (TX, RX):
        if not path.exists():
            return False
        try:
            if not asm.assemble(path.read_text()).words:
                return False
        except asm.AsmError:
            pass
    return True


pytestmark = pytest.mark.skipif(not written(), reason=NOT_WRITTEN)

CLOCK_HZ = 50_000_000
BIT = {921600: 54, 460800: 108}                 # the chip's own bit in clocks, requirement 2
SPEEDS = {"nominal": 100, "fast": 103, "slow": 97}      # the sender's rate in percent of nominal, requirement 4
FRAME, APPLY = model.Host.FRAME, model.Host.APPLY

# Bit 7 set and clear, bits 6 and 7 different both ways, every bit next to its opposite: a read that lands on
# a neighbouring bit, or a stop check that lands on bit 7 or on the next start bit, changes or drops a byte.
MIXED = [0x00, 0xFF, 0x40, 0x80, 0x55, 0xAA, 0x7F, 0xBF]
LONG = list(random.Random(921600).randbytes(400))

# Measured 2026-12-25 with window() on programs/uart_rx_fast.s, and equal to what the inequalities in its
# header give: back to back 10 b >= 87 CLKDIV and 9 b <= 85 CLKDIV, with an idle bit 9 b >= 77 CLKDIV.
WINDOW = [
    # baud, idle bits between frames, then the sender's bit in clocks:
    #          fast side: first lost, last whole      slow side: last whole, first lost
    (921600, 0, 52, 53, 56, 57),            # 87 x 6 / 10 = 52.2          85 x 6 / 9 = 56.7
    (921600, 1, 51, 52, 56, 57),            # 77 x 6 / 9 = 51.3
    (460800, 0, 104, 105, 113, 114),        # 87 x 12 / 10 = 104.4        85 x 12 / 9 = 113.3
    (460800, 1, 102, 103, 113, 114),        # 77 x 12 / 9 = 102.7
]


def program(path, baud=921600):
    """-> (the program assembled from its file, the CLKDIV it runs at for that rate: the file's own at 921600,
    twice it at 460800)"""
    prog = asm.assemble(path.read_text())
    return prog, prog.cfg["CLKDIV"] * BIT[baud] // BIT[921600]


def sender_bit(baud, percent=100):
    """Clocks per bit of a sender at percent of the nominal rate: 54.25 at 921600, 52.67 at 103 %, 55.93 at 97 %."""
    return Fraction(CLOCK_HZ * 100, baud * percent)


def frames(data, idle=0, stop=1):
    """The bits of 8N1 frames, least significant first, each followed by idle bit times of high line."""
    return [b for byte in data for b in [0, *((byte >> k) & 1 for k in range(8)), stop] + [1] * idle]


def line(bits, bit, phase=0):
    """One sample per clock of a sender whose bit lasts `bit` clocks, a whole number or a Fraction: high for two
    bit times and `phase` clocks, then the bits with edge k at floor(k x bit) from there, then high for long
    enough that the paced host has popped the last byte."""
    edge = [int(2 * bit + phase + k * bit) for k in range(len(bits) + 1)]
    return [1] * edge[0] + [b for k, b in enumerate(bits) for _ in range(edge[k + 1] - edge[k])] \
        + [1] * (2 * int(bit) + 3 * FRAME)


def receive(wave, div, pop_from=0, clr_at=None):
    """The samples of one line into programs/uart_rx_fast.s at CLKDIV div. The paced host pops from clock
    pop_from on, and the host writes CLR at clock clr_at. -> (the bytes popped, RX_OVF at the end)"""
    rx = program(RX)[0]
    chip, pin = model.Chip(), rx.pins["RX"]
    chip.load(rx, CLKDIV=div)
    chip.set_input(pin, 1)
    chip.clock(4)                               # the line is high before the receiver starts
    chip.start()
    host = model.Host(chip)
    for t, level in enumerate(wave):
        if t == pop_from:
            host.pop = True
        if t == clr_at:
            chip.start()
        if not t & 0xFFF:
            chip.trace.clear()
        chip.set_input(pin, level)
        host.clock()
        chip.clock()
    return host.rx, bool(chip.engines[0].status() & isa.ST_RX_OVF)


def transmit(data, div, frame=FRAME, send_at=0):
    """The host hands data to programs/uart_tx_fast.s at CLKDIV div from clock send_at on, one frame of the
    port every `frame` clocks. -> the level of TX after every clock"""
    tx = program(TX)[0]
    chip = model.Chip()
    chip.load(tx, CLKDIV=div)
    chip.start()
    host, bit = model.Host(chip, frame=frame), BIT[921600] * div // tx.cfg["CLKDIV"]
    for t in range(send_at + frame + len(data) * max(frame, 10 * bit) + 4 * bit):
        if t == send_at:
            host.send(*data)
        host.clock()
        chip.clock()
    return chip.pin_trace(tx.pins["TX"])


def tx_fault(samples, bit, data, gaps=False, idle_until=0):
    """What is wrong with a TX line that should carry data as 8N1 frames with bits of exactly `bit` clocks, or
    None. samples is the level of TX at every clock, from before the first start bit to after the last stop
    bit. Every sample of every frame is compared, so each level is a whole number of bits. Without gaps each
    start bit follows the stop bit before it directly. With gaps the line may stay high for any time after a
    whole stop bit. idle_until: the clock at which the first byte was pushed; the line is high by then and
    no start bit comes before it."""
    if 1 not in samples:
        return "TX never went high"
    pos = rise = samples.index(1)               # an output is low from reset until the program sets it
    for i, byte in enumerate(data):
        if 0 not in samples[pos:]:
            return f"frame {i} of {len(data)} never started: TX is high from clock {pos} to the end"
        start = samples.index(0, pos)
        if i == 0 and idle_until and not rise < idle_until <= start:
            return (f"TX is low until clock {rise} and its first start bit is at clock {start}; the first byte was "
                    f"pushed at clock {idle_until}, and an idle line is high")
        if i and not gaps and start != pos:
            return (f"frame {i} starts {start - pos + 10 * bit} clocks after frame {i - 1}: with the next byte "
                    f"waiting a frame is exactly {10 * bit} clocks, 10 bits")
        want = uart.waveform(byte, bit)
        if samples[start:start + 10 * bit] != want:
            seen, ideal = model.runs(samples[start:start + 11 * bit]), model.runs(want)
            k = next((k for k, (a, b) in enumerate(zip(seen, ideal)) if a != b), None)
            if k is None:
                return f"the samples end inside frame {i}"
            (level, n), m = seen[k], ideal[k][1]
            return (f"frame {i}, byte 0x{byte:02x}: TX is {'high' if level else 'low'} for {n} clocks from clock "
                    f"{start + sum(length for _, length in seen[:k])}, where a frame of whole bits of {bit} clocks "
                    f"has {m} clocks ({m // bit} bit{'s' * (m > bit)})")
        pos = start + 10 * bit
    if 0 in samples[pos:]:
        return f"TX goes low again at clock {samples.index(0, pos)}, after the stop bit of the last of {len(data)} bytes"
    return None


def differ(data, got, ovf):
    """Where the bytes popped part from the bytes expected, a few bytes of each."""
    i = next((k for k, (a, b) in enumerate(zip(data, got)) if a != b), min(len(data), len(got)))
    first = max(i - 2, 0)
    return (f"the host popped {len(got)} bytes where {len(data)} were expected, RX_OVF {'set' if ovf else 'clear'}. "
            f"They part at byte {i}: from byte {first} on expected {bytes(data[first:i + 6]).hex(' ') or 'nothing'}, "
            f"popped {bytes(got[first:i + 6]).hex(' ') or 'nothing'}")


def check_whole(baud, speed, data, phases):
    """data back to back from a sender at SPEEDS[speed] percent of baud, once at each phase (clocks, at most
    one tick): every stream is received whole."""
    div, bit = program(RX, baud)[1], sender_bit(baud, SPEEDS[speed])
    lost = {}
    for phase in phases:
        got = receive(line(frames(data), bit, phase), div)
        if got != (data, False):
            lost[phase] = got
    assert not lost, (
        f"a sender at {SPEEDS[speed]} % of {baud} baud (its bit is {float(bit):.2f} clocks, the chip's own {BIT[baud]}), "
        f"{len(data)} bytes back to back: lost or changed at {len(lost)} of {len(phases)} alignments. "
        f"At {float(min(lost))} clocks into a tick {differ(data, *lost[min(lost)])}")


def window(div, idle=0, data=MIXED * 12):
    """Not a test. The receiver's window at CLKDIV div in whole clocks, with `idle` idle bit times between
    the frames: -> (first lost, shortest whole, longest whole, first lost), the sender's bit in clocks, found
    by walking out from the chip's own bit one clock at a time. A bit is whole when 96 bytes arrive whole at
    every whole clock of one tick. None when the chip's own bit is not received whole."""
    own = round(Fraction(BIT[921600] * div, program(RX)[1]))

    def whole(bit):
        return all(receive(line(frames(data, idle), bit, shift), div) == (data, False) for shift in range(div))

    if not whole(own):
        return None
    low = high = own
    while low > own // 2 and whole(low - 1):
        low -= 1
    while high < 2 * own and whole(high + 1):
        high += 1
    return low - 1, low, high, high + 1


def test_files_meet_the_brief():
    """Requirements 1 and 6: the pins, SHIFT, JMPPIN, the same CLKDIV in both files, 16 words or fewer each."""
    progs = {path.name: asm.assemble(path.read_text()) for path in (TX, RX)}
    asked = (({"TX": 0}, {"SHIFT": 1}), ({"RX": 1}, {"SHIFT": 2, "JMPPIN": 1}))
    wrong = []
    for (name, prog), (pins, cfg) in zip(progs.items(), asked):
        wrong += [f"{name}: .pin {k} is {prog.pins.get(k, 'missing')}, the brief asks for {v}"
                  for k, v in pins.items() if prog.pins.get(k) != v]
        wrong += [f"{name}: .cfg {k} is {prog.cfg.get(k, 'missing')}, the brief asks for {v}"
                  for k, v in cfg.items() if prog.cfg.get(k) != v]
        if len(prog.words) > 16:
            wrong.append(f"{name}: {len(prog.words)} words, the brief allows 16")
    divs = [prog.cfg.get("CLKDIV", "missing") for prog in progs.values()]
    if divs[0] != divs[1] or "missing" in divs:
        wrong.append(f".cfg CLKDIV is {divs[0]} in the transmitter and {divs[1]} in the receiver: "
                     f"the brief asks for the same in both")
    assert not wrong, "; ".join(wrong)


@pytest.mark.parametrize("baud", BIT)
def test_tx_64_bytes_with_the_host_at_its_fastest(baud):
    """Requirements 2 and 3. The host pushes faster than the line sends, so a byte is always waiting: from the
    first start bit to the last stop bit TX is exactly the 64 frames, every bit 54 (108) clocks and every
    frame 10 bits, high before and after. mockingbird.uart.decode reads the same bytes."""
    div, bit, data = program(TX, baud)[1], BIT[baud], [0x55] + LONG[:63]   # 0x55: every bit is a level of its own
    trace = transmit(data, div)
    fault = tx_fault(trace, bit, data, idle_until=APPLY)
    assert not fault, f"{baud} baud, 64 bytes pushed as fast as the port allows: {fault}"
    assert uart.decode(trace, bit) == data


@pytest.mark.parametrize("baud", BIT)
def test_tx_one_byte_after_an_idle_line(baud):
    """Requirement 3: one byte alone, pushed at every clock of one tick after an idle line. The line is high
    until the push, then one frame of ten whole bits, then high again."""
    div, bit = program(TX, baud)[1], BIT[baud]
    for shift in range(div):
        byte, at = MIXED[shift % 8], 4 * bit + shift
        fault = tx_fault(transmit([byte], div, send_at=at), bit, [byte], idle_until=at + APPLY)
        assert not fault, f"{baud} baud, the byte 0x{byte:02x} alone, its PUSH frame begun at clock {at}: {fault}"


@pytest.mark.parametrize("baud", BIT)
def test_tx_host_slower_than_the_line(baud):
    """Requirement 3: with nothing waiting the line stays high, and a stop bit is never short. A host one
    clock a byte slower than the line, so that the next byte arrives a clock later each time around the end
    of the stop bit, and a host at less than half the line's rate."""
    div, bit = program(TX, baud)[1], BIT[baud]
    for frame, count in ((10 * bit + 1, 3 * div), (23 * bit + 5, 6)):
        data = LONG[:count]
        fault = tx_fault(transmit(data, div, frame=frame), bit, data, gaps=True, idle_until=APPLY)
        assert not fault, f"{baud} baud, {count} bytes with one PUSH every {frame} clocks ({10 * bit} is a frame): {fault}"


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("baud", BIT)
def test_rx_back_to_back_at_every_quarter_clock(baud, speed):
    """Requirement 4: 24 bytes back to back from a sender at 100, 103 and 97 % of the nominal rate, once at
    every quarter-clock phase over one tick."""
    check_whole(baud, speed, MIXED * 3, [Fraction(q, 4) for q in range(4 * program(RX, baud)[1])])


@pytest.mark.parametrize("speed", SPEEDS)
@pytest.mark.parametrize("baud", BIT)
def test_rx_400_bytes_back_to_back(baud, speed):
    """Requirement 4, "a stream of any length": 400 bytes back to back at four phases spread over a tick. A
    receiver that is back at its start bit a little late each time loses its first byte only after many."""
    check_whole(baud, speed, LONG, [Fraction(k * (program(RX, baud)[1] + 1), 4) for k in range(4)])


@pytest.mark.parametrize("baud", BIT)
def test_rx_bad_stop_bit_drops_the_byte_and_the_next_frame_arrives(baud):
    """Requirement 5. A frame whose stop bit is low, with the line low for four more bit times: the byte is
    dropped and the low line is not taken for a start bit. A frame whose stop bit is low and then two idle
    bits: dropped, and the frames after it arrive."""
    div, bit = program(RX, baud)[1], sender_bit(baud)
    bits = (frames([0x53]) + frames([0x55], stop=0) + [0] * 4 + [1] * 12
            + frames([0xA6]) + frames([0x0F], stop=0) + [1] * 2 + frames([0xC1, 0x3E]))
    want = [0x53, 0xA6, 0xC1, 0x3E]
    for shift in range(div):
        got, ovf = receive(line(bits, bit, shift), div)
        assert (got, ovf) == (want, False), (
            f"{baud} baud, nominal sender, alignment {shift} clocks. Sent 53, then 55 with a low stop bit and the line "
            f"low for 4 more bits, a6 after 12 idle bits, 0f with a low stop bit, c1 and 3e after 2 idle bits: "
            f"{differ(want, got, ovf)}")


@pytest.mark.parametrize("baud", BIT)
def test_rx_full_fifo_drops_with_rx_ovf_and_never_waits_for_the_host(baud):
    """Requirement 5. 32 bytes back to back while the host pops nothing until the middle of frame 20: the
    first 16 fill the RX FIFO, frames 16 to 19 are dropped with RX_OVF set, and frames 20 to 31 arrive whole,
    which they only do if the receiver kept its place in the stream."""
    div, bit, depth = program(RX, baud)[1], sender_bit(baud), isa.FIFO_DEPTH
    data = LONG[:depth + 16]
    want = data[:depth] + data[depth + 4:]
    for shift in range(div):
        room = int((2 + 10 * (depth + 4) + 4) * bit) + shift        # four bits into frame 20: the first POP lands
        got, ovf = receive(line(frames(data), bit, shift), div, pop_from=room - APPLY)
        assert (got, ovf) == (want, True), (
            f"{baud} baud, nominal sender, alignment {shift} clocks, {len(data)} bytes back to back and the first POP "
            f"at clock {room}, in frame {depth + 4}. Expected bytes 0 to {depth - 1}, then {depth + 4} to "
            f"{len(data) - 1}, with RX_OVF set: {differ(want, got, ovf)}")


@pytest.mark.parametrize("baud", BIT)
def test_rx_clr_in_the_middle_of_a_frame_and_a_clean_start_after(baud):
    """Not in the brief; UART's own. The host writes CLR at twenty places in a frame. A receiver that starts
    inside a frame may take a data bit for a start bit, so the cut frame may leave one byte. After 12 idle
    bits it is in step: the four frames that follow arrive whole and nothing else does."""
    div, bit = program(RX, baud)[1], sender_bit(baud)
    before, after = [0x53, 0xA6], [0x55, 0x00, 0xFF, 0x80]
    gap = 4 * FRAME // BIT[baud] + 1            # idle bits in which the host pops both bytes before the CLR
    wave = line(frames(before) + [1] * gap + frames([0x35]) + [1] * 12 + frames(after), bit)
    cut = int((2 + 20 + gap) * bit)             # the start bit of the frame that is cut
    for at in range(cut + 1, cut + 10 * BIT[baud], BIT[baud] // 2 + 1):
        got, ovf = receive(wave, div, clr_at=at)
        assert not ovf and got[:2] == before and got[2:][-4:] == after and len(got) <= 7, (
            f"{baud} baud, nominal sender: 53 a6, idle, CLR at clock {at}, {at - cut} clocks into the frame of 0x35, "
            f"12 idle bits, then 55 00 ff 80. Expected 53 a6, at most one byte from the cut frame, then 55 00 ff 80; "
            f"popped {bytes(got).hex(' ') or 'nothing'}, RX_OVF {'set' if ovf else 'clear'}")


@pytest.mark.parametrize("baud", BIT)
def test_both_programs_on_one_chip_tx_wired_to_rx(baud):
    """The transmitter on engine 0 and the receiver on engine 1, TX wired to RX here, with one host port
    between them: a PUSH frame and a POP frame take turns. The receiver is started a host frame after the
    transmitter, when TX must be high, at every clock of one tick. 32 bytes arrive whole, and TX is exactly
    the 32 frames: the transmitter never ran dry."""
    (tx, tx_div), (rx, rx_div), bit, data = program(TX, baud), program(RX, baud), BIT[baud], LONG[:32]
    for shift in range(rx_div):
        chip = model.Chip(2)
        chip.load(tx, 0, CLKDIV=tx_div)
        chip.load(rx, 1, CLKDIV=rx_div)
        chip.start(0)
        push, pop = model.Host(chip, 0, frame=2 * FRAME), model.Host(chip, 1, pop=True, frame=2 * FRAME)
        push.send(*data)
        begin = FRAME + shift                   # the receiver starts, and the first PUSH frame with it
        for t in range(begin + len(data) * 10 * bit + 6 * FRAME):
            chip.set_input(rx.pins["RX"], chip.pins.out >> tx.pins["TX"] & 1)
            if t == begin:
                assert chip.pins.out >> tx.pins["TX"] & 1, f"{baud} baud: TX is still low {begin} clocks after its start"
                chip.start(1)
            if t >= begin:
                push.clock()
            if t >= begin + FRAME:
                pop.clock()
            chip.clock()
        what = f"{baud} baud, receiver started {begin} clocks after the transmitter, 32 bytes"
        fault = tx_fault(chip.pin_trace(tx.pins["TX"]), bit, data, idle_until=begin + APPLY)
        assert not fault, f"{what}: {fault}"
        got, ovf = pop.rx, bool(chip.engines[1].status() & isa.ST_RX_OVF)
        assert (got, ovf) == (data, False), f"{what}: TX carried them right, but {differ(data, got, ovf)}"


@pytest.mark.parametrize("baud,idle,edges", [(baud, idle, tuple(edges)) for baud, idle, *edges in WINDOW])
def test_rx_window_is_the_one_measured(baud, idle, edges):
    """The receiver's window in whole clocks is the row of WINDOW: no narrower, and no wider either, because a
    window that moved means the ticks in the header of programs/uart_rx_fast.s are no longer the program's."""
    got = window(program(RX, baud)[1], idle)
    assert got == edges, (
        f"the receiver's window at {baud} baud with {idle} idle bits between the frames, as the sender's bit in "
        f"clocks (first lost, shortest whole, longest whole, first lost): WINDOW of 2026-12-25 says {edges}, "
        f"window() now measures {got} (None: the chip's own bit of {BIT[baud]} clocks is not received whole). "
        f"If programs/uart_rx_fast.s was changed on purpose, count its ticks again and change its header and "
        f"WINDOW together")
