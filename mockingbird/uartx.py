"""UART frames beyond 8N1, from a waveform with one level per clock: a parity
bit, two stop bits, a break. Written by Claude (docs/ai-use.md), beside
uart.py, which stays the 8N1 decoder of the first programs. Like uart.py it
knows nothing of model.py, so the model and the RTL are checked against the
protocol and not only against each other.

parity is None, "E" (the data bits and the parity bit hold an even number of
ones) or "O" (an odd number)."""
from dataclasses import dataclass


def parity_bit(byte, parity):
    """The parity bit a sender puts after this byte."""
    ones = bin(byte).count("1") % 2
    return {"E": ones, "O": 1 - ones}[parity]


def bits(byte, parity=None, stop=1, parity_ok=True, stop_level=1):
    """The levels of one frame, a bit each: start, eight data bits LSB first,
    the parity bit if any, the stop bits. parity_ok False and stop_level 0
    make a frame that a receiver has to refuse."""
    out = [0] + [byte >> k & 1 for k in range(8)]
    if parity:
        out.append(parity_bit(byte, parity) ^ (not parity_ok))
    return out + [stop_level] * stop


def waveform(byte, clocks_per_bit, parity=None, stop=1, **wrong):
    """One frame, one level per clock."""
    return [level for bit in bits(byte, parity, stop, **wrong) for level in [bit] * clocks_per_bit]


@dataclass
class Frame:
    clock: int              # of the falling edge of the start bit
    byte: int
    parity_ok: bool         # True when the frame has no parity bit
    stop_ok: bool           # every stop bit was high in its middle


def decode(samples, clocks_per_bit, parity=None, stop=1):
    """-> the frames on the line, each bit read in its middle. A line that is
    low at the start is skipped up to its first high level."""
    out, n, nbits = [], len(samples), 9 + bool(parity) + stop
    i = samples.index(1) + 1 if 1 in samples else n
    while True:
        while i < n and not (samples[i - 1] and not samples[i]):
            i += 1
        mid = i + clocks_per_bit // 2
        if mid + (nbits - 1) * clocks_per_bit >= n:
            return out
        read = [samples[mid + k * clocks_per_bit] for k in range(nbits)]
        byte = sum(bit << k for k, bit in enumerate(read[1:9]))
        out.append(Frame(i, byte, not parity or read[9] == parity_bit(byte, parity), all(read[nbits - stop:])))
        i = mid + (nbits - 1) * clocks_per_bit
        while i < n and not samples[i]:     # a stop bit that is low: wait for the line to go high
            i += 1
        i += 1


def fault(samples, clocks_per_bit, data, parity=None, stop=1, gaps=False, start=0):
    """What is wrong with a line that should carry these bytes as frames of
    whole bits of exactly clocks_per_bit clocks, or None. Every sample of every
    frame is compared. Without gaps each start bit follows the last stop bit
    of the frame before it directly; with gaps the line may stay high for any
    time between two frames. start: the first sample to look at; the line is
    high there or low since reset."""
    if 1 not in samples[start:]:
        return "the line never went high"
    pos, nbits = samples.index(1, start), 9 + bool(parity) + stop
    for i, byte in enumerate(data):
        if 0 not in samples[pos:]:
            return f"frame {i} of {len(data)} never started: the line is high from clock {pos} to the end"
        begin = samples.index(0, pos)
        if i and not gaps and begin != pos:
            return (f"frame {i} starts {begin - pos + nbits * clocks_per_bit} clocks after frame {i - 1}: with the next"
                    f" byte waiting a frame is exactly {nbits * clocks_per_bit} clocks, {nbits} bits")
        want = waveform(byte, clocks_per_bit, parity, stop)
        seen = samples[begin:begin + len(want)]
        if seen != want:
            if len(seen) < len(want):
                return f"the samples end inside frame {i}"
            at = next(k for k, pair in enumerate(zip(seen, want)) if pair[0] != pair[1])
            names = ["the start bit"] + [f"data bit {k}" for k in range(8)] + ["the parity bit"] * bool(parity) + ["the stop bit"] * stop
            return (f"frame {i}, byte 0x{byte:02x}: the line is {'high' if seen[at] else 'low'} at clock {begin + at},"
                    f" {at % clocks_per_bit} clocks into {names[at // clocks_per_bit]}, which is"
                    f" {'high' if want[at] else 'low'} for all of its {clocks_per_bit} clocks")
        pos = begin + len(want)
    if 0 in samples[pos:]:
        return f"the line goes low again at clock {samples.index(0, pos)}, after the last of {len(data)} frames"
    return None
