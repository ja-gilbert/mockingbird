"""The simulated SPI controller, and the MISO timing helper used on
programs/spi_target.s, both checked on hand-built waveforms. No model and no
program is involved, so these run whether or not the program exists."""
from itertools import groupby

import pytest

from mockingbird import spi
from test_spi_target import miso_times

DATA = [0xC5, 0x3A, 0x96]


def runs(levels):
    return [(level, len(list(group))) for level, group in groupby(levels)]


def bits(data):
    return [(byte >> (7 - k)) & 1 for byte in data for k in range(8)]


def test_one_frame_clock_by_clock():
    """Half period 3, one byte 0xA5 = 1010 0101. Idle 6. CS falls with the first
    bit 6 clocks before the first rising edge. Every bit after it has 3 clocks
    of SCK low and 3 of SCK high. CS rises 3 clocks after the last falling edge
    and the controller idles for 6 more."""
    c = spi.Controller(3).frame([0xA5])
    assert runs(c.cs) == [(1, 6), (0, 6 + 3 + 7 * 6 + 3), (1, 6)]
    assert runs(c.sck) == [(0, 12)] + [(1, 3), (0, 3)] * 7 + [(1, 3), (0, 9)]
    assert runs(c.mosi) == [(0, 6), (1, 9), (0, 6), (1, 6), (0, 12), (1, 6), (0, 6), (1, 9), (0, 6)]
    assert c.rises == [[12 + 6 * k for k in range(8)]]
    assert spi.decode(c.cs, c.sck, c.mosi, c.mosi) == [([0xA5], [0xA5])]


def test_mosi_is_still_around_every_rising_edge():
    c = spi.Controller(5).frame(DATA).frame(DATA[:1])
    assert [len(rises) for rises in c.rises] == [24, 8]
    for rises in c.rises:
        for r in rises:
            assert len(set(c.mosi[r - 5:r + 5])) == 1, r     # from the falling edge before to the one after


def test_gaps_and_pauses_stretch_the_clock_and_nothing_else():
    plain = spi.Controller(4).frame(DATA)
    slow = spi.Controller(4).frame(DATA, gap=7, extra=lambda k: (k % 3, k % 2))
    for c in (plain, slow):
        assert spi.decode(c.cs, c.sck, c.mosi, c.mosi) == [(DATA, DATA)]
    lows = [n for level, n in runs(slow.sck) if level == 0]
    highs = [n for level, n in runs(slow.sck) if level == 1]
    assert lows[1:-1] == [4 + k % 3 + (7 if k % 8 == 0 else 0) for k in range(1, 24)]
    assert highs == [4 + k % 2 for k in range(24)]
    assert (lows[0], lows[-1]) == (8 + 8, 4 + 8)             # idle and CS set-up; CS hold and idle


def test_early_takes_mosi_away_before_the_falling_edge():
    """Half period 5, early 2. MOSI holds each bit from the falling edge before
    its rising edge until 3 clocks after it, then carries the opposite level
    for the 2 clocks up to the next falling edge. CS, SCK and what a decoder
    reads at the rising edges are the same as without it."""
    plain, c = spi.Controller(5).frame(DATA), spi.Controller(5).frame(DATA, early=2)
    assert (c.cs, c.sck, c.rises) == (plain.cs, plain.sck, plain.rises)
    assert spi.decode(c.cs, c.sck, c.mosi, c.mosi) == [(DATA, DATA)]
    for r, bit in zip(c.rises[0], bits(DATA)):
        assert c.mosi[r - 5:r + 5] == [bit] * 8 + [bit ^ 1] * 2, r
    with pytest.raises(AssertionError, match="at least one clock"):
        spi.Controller(5).frame(DATA, early=5)               # nothing left at the rising edge


def test_read_takes_miso_from_before_the_rising_edge():
    """Two MISO traces for the same bytes. In the first each bit is on the line
    from the rising edge before its own, so it is there in time. In the second
    each bit arrives on the clock of its own rising edge: the decoder, which
    samples at the edge, still reads the bytes, and the controller does not."""
    c = spi.Controller(4).frame([0, 0]).frame([0])
    want = [[0xC5, 0x3A], [0x96]]
    edges = [r for rises in c.rises for r in rises]
    early, late = [0] * len(c.cs), [0] * len(c.cs)
    for bit, start, edge, stop in zip(bits(want[0] + want[1]), [0] + edges, edges, edges[1:] + [len(c.cs)]):
        early[start:edge] = [bit] * (edge - start)
        late[edge:stop] = [bit] * (stop - edge)
    assert c.read(early) == want
    assert [miso for _, miso in spi.decode(c.cs, c.sck, c.mosi, late)] == want
    assert c.read(late) != want


def test_a_frame_cut_off_in_the_middle_of_a_byte():
    c = spi.Controller(4).frame(DATA[:2], bits=11)
    assert len(c.rises[0]) == 11
    assert c.read(c.mosi) == [DATA[:1]]                      # MOSI read as if it were MISO: one whole byte
    with pytest.raises(ValueError, match="11 bits"):
        spi.decode(c.cs, c.sck, c.mosi, c.mosi)


# Clocks from an SCK falling edge to the target's MISO change in the hand-built
# trace: inside a byte, before the first bit of a later byte, and from CS
# falling to the first bit of a frame. All different, so none is mistaken for another.
BIT, BYTE, FIRST, HALF = 2, 4, 5, 7


def target_trace(c, data):
    """MISO from a made-up target that sends these bytes, through all the frames
    of a controller that does not pause."""
    miso, stream = [0] * len(c.cs), iter(bits(data))
    for rises in c.rises:
        for k, r in enumerate(rises):
            move = r - 2 * c.half + FIRST if k == 0 else r - c.half + (BIT if k % 8 else BYTE)
            miso[move:] = [next(stream)] * (len(miso) - move)
    return miso


def test_miso_times_on_a_known_waveform():
    """Alternating bits, so MISO changes before every rising edge. The shortest
    set-up time is at the first bit of the second byte, the slowest change that
    has only half a period to make."""
    c = spi.Controller(HALF).frame([0xAA, 0xAA]).frame([0xAA])
    miso = target_trace(c, [0xAA] * 3)
    assert c.read(miso) == [[0xAA, 0xAA], [0xAA]]
    assert miso_times(c.sck, miso) == ((HALF - BYTE, c.rises[0][8]), [])
    one = spi.Controller(HALF).frame([0xAA])                 # no byte boundary: an ordinary bit is the worst
    assert miso_times(one.sck, target_trace(one, [0xAA])) == ((HALF - BIT, one.rises[0][1]), [])


def test_miso_times_reports_changes_while_sck_is_high():
    c = spi.Controller(HALF).frame([0xAA])
    miso = target_trace(c, [0xAA])
    r = c.rises[0][3]
    assert miso[r] == 0 and not c.sck[r - 1]
    miso[r + 2:r + 4] = [1, 1]                               # a glitch in the high time of the fourth bit
    assert miso_times(c.sck, miso)[1] == [r + 2, r + 4]
    late = target_trace(c, [0xAA])
    late[r - HALF + BIT:r] = [1] * (HALF - BIT)              # the fourth bit only arrives on the clock of its edge
    assert miso_times(c.sck, late) == ((0, r), [r])
    assert miso_times(c.sck, [0] * len(c.sck)) == (None, [])  # a line that never moves has no set-up time
