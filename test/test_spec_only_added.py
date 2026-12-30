"""Two chip tests added to those of test_spec_only_chip.py after its writer had read the RTL.

Written by Claude on 2026-12-29. The 81 tests of test_spec_only_chip.py were frozen before their writer opened the
RTL. Two sentences of "Sentences made exact" at the end of docs/isa-v1.md say what the chip does where version 0 and
the page had left it open, and those two had no test: what MISO shows on clocks beyond 24, and the 9th bit of a reply
when SCK is high for one clock. The sentences were written with the RTL open, and so were these tests: they hold the
chip to its documents, but they are not part of the reading by someone who had not seen it. They use the frozen
bench, spec_bench.py, and change nothing in it.

Changed on 2026-12-30 with that bench for the chip with its program memory in macros: the ID byte in the two expected
replies is 0x6D.
"""

from spec_bench import *  # noqa: F403  the instructions, the frame driver and the names of the document


async def long_frame(b, value, clocks):
    """A frame of more than 24 clocks at the document's limits, with MOSI high on the clocks beyond 24. Returns the
    bits the host read, and the edge after which it read the 25th."""
    bits, mark = [], None
    b.pin(CS, 0)
    for i in range(clocks):
        b.pin(MOSI, value >> 23 - i & 1 if i < 24 else 1)
        await b.clock(4)
        if i == 24:
            mark = b.n
        bits.append(b.trace[b.n][0] >> MISO & 1)
        b.pin(SCK, 1)
        await b.clock(4)
        if i < clocks - 1:
            b.pin(SCK, 0)
    b.pin(CS, 1)
    b.pin(SCK, 0)
    await b.clock(4)
    return bits, mark


@promise("C18", "C9")
async def test_miso_is_0_on_clocks_beyond_24(b):
    """isa-v1, Sentences made exact: "They change nothing, and MISO is 0 on them." The RX FIFO's head is 0xFF, so the
    24th bit of the reply is a 1 and MOSI is 1 on the clocks behind it: a port that went on with either would show
    it."""
    await b.run(0, halted([SET(X, 0), MOV(ISR, X, INVERT), PUSH()]))
    await b.clock(8)
    right = [int(c) for c in f"{0x6D15FF:024b}"]
    for clocks in (25, 26, 31, 32, 33, 48):
        bits, mark = await long_frame(b, STATUS << 21, clocks)
        expect(bits[:24], right, f"the reply of a frame of {clocks} clocks")
        expect(bits[24:], [0] * (clocks - 24), f"MISO as the host reads it on clocks 25 to {clocks}")
        expect({b.trace[e][0] >> MISO & 1 for e in range(mark, b.n + 1)}, {0},
               f"MISO in every clock from the 25th bit to the end of a frame of {clocks} clocks")
    expect(await b.pop_all(0), [0xFF], "the RX FIFO after the long frames")


@promise("M2")
async def test_the_9th_bit_when_sck_is_high_for_one_clock(b):
    """isa-v1, Sentences made exact: "With SCK high for 1 clock the ID is right, the 9th bit reads 0, and status and
    rx_head come one bit late." The frozen test holds the ID and the late bits and leaves the 9th out. Outside the
    host's limits, so this is the document's description of RTL simulation, not a promise to a host. The second model
    of spec_chip.py had a 1 there as it was frozen; it follows the sentence since 2026-12-30."""
    await b.run(0, halted([SET(X, 0), MOV(ISR, X, INVERT), PUSH()]))
    await b.clock(8)
    right = [int(c) for c in f"{0x6D15FF:024b}"]
    for low in (3, 4, 5, 9):
        r = await b.send(STATUS, 0, high=1, low=low, check=False)
        expect(r.bits, [*right[:8], 0, *right[8:23]], f"the reply with SCK 1 high and {low} low")
