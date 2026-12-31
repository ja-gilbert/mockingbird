"""The two Ethernet programs with the frame memory: how long a frame can be
when the bytes wait in the memory, not in the FIFOs. Written by Claude
(docs/ai-use.md), like programs/eth_tx.s and programs/eth_rx.s, which are
used here word for word.

The model only, and the clock the two programs are written for: 60 MHz,
where the chip is signed off at 50 (see their headers). What is held here:

  out   N and N bytes wait in the memory and FEED fills the sending engine's
        TX FIFO. No host frame after the start. 255 bytes, because N is one
        byte; without the memory 108.
  in    RECORD empties the receiving engine's RX FIFO. 1518 bytes, the
        longest frame of the standard, and five of them 9.6 us apart;
        without the memory 150, and the next frame 168 us later at best.

Not covered: the RTL (test/test_frame_memory_chip.py has the memory at the
pins, with other programs), a sender for more than 255 bytes, and all that
the two programs' own tests do not cover either.

Run alone:   python -m pytest tests/test_frame_memory_eth.py -q
"""
import random

import pytest

import test_eth_tx as tx
from bench import fail, source
from mockingbird import asm, ethernet, isa, model

SENDER, RECEIVER = tx.PROG, asm.assemble(source("eth_rx"))
RX_PIN = 1
NS = 1000 / 60                                          # one clock
GAP_NS, GAP = 9600, 576                                 # between two frames at least: ns, and clocks of 60 MHz
LONGEST_OUT, LONGEST = 255, 1518                        # bytes: what N can say, and the standard's longest frame
N = isa.MEM_BYTES


def frame(length, seed=1):
    rng = random.Random(f"frame memory {length} {seed}")
    return ethernet.frame(tx.ALL, tx.ME, 0x0800, rng.randbytes(length - 18))


# ---- out

def sender():
    """Engine 2 sends and engine 3 writes the second halves, as in the header
    of eth_tx.s, but engine 2 has no link: its bytes come from the memory.
    Engines 0 and 1 are not used."""
    chip = model.Chip(4)
    for engine, start, link in ((2, tx.SEND, 0), (3, tx.HALF, 6)):
        chip.load(SENDER, eng=engine, START=start, LINK=link)
        chip.engines[engine].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    chip.clock(20)
    return chip


def put(chip, data):
    for byte in [len(data), *data]:
        assert chip.memory.put(byte), "the memory refused a byte"
        chip.clock(model.Host.FRAME)                    # the host port's pace: nothing leaves the chip meanwhile


def time_of(*frames):
    return sum((8 + len(data)) * 48 + 200 for data in frames)


@pytest.mark.parametrize("length", [64, 109, 200, LONGEST_OUT])
def test_a_frame_goes_out_of_the_memory(length):
    """Both pins on every clock are the line of the definition, and after
    ROUTE the host does nothing at all."""
    chip, data = sender(), frame(length)
    put(chip, data)
    chip.memory.set("ROUTE", isa.route(feed=2))
    chip.clock(time_of(data))
    found = tx.wrong(chip.pin_trace(tx.TD), chip.pin_trace(tx.EN), [data])
    if found:
        fail(f"{length} bytes out of the memory: {found}")
    assert chip.memory.level() == 0 and chip.engines[2].status() & isa.ST_STALLED


def test_the_gap_between_two_frames_is_one_write_of_wp():
    """Two frames wait in the memory. With both inside WP they follow each
    other 8 clocks apart, which is no gap. So the host keeps the second one
    outside WP until the first is out, and one WP frame lets it go."""
    first, second = frame(LONGEST_OUT, 1), frame(64, 2)
    chip = sender()
    put(chip, first)
    put(chip, second)
    chip.memory.set("ROUTE", isa.route(feed=2))
    chip.clock(time_of(first, second))
    en = chip.pin_trace(tx.EN)
    off = [t for t in range(1, len(en)) if en[t - 1] and not en[t]][0]
    assert en.index(1, off) - off == 8, "two frames inside WP are no longer 8 clocks apart"

    chip = sender()
    put(chip, first)
    put(chip, second)
    chip.memory.set("WP", 1 + len(first))
    chip.memory.set("ROUTE", isa.route(feed=2))
    chip.clock(time_of(first))
    assert chip.memory.level() == 0 and chip.engines[2].status() & isa.ST_STALLED, "the first frame is not out"
    chip.clock(GAP)
    chip.memory.set("WP", 2 + len(first) + len(second))
    chip.clock(time_of(second))
    td, en = chip.pin_trace(tx.TD), chip.pin_trace(tx.EN)
    found = tx.wrong(td, en, [first, second])
    if found:
        fail(f"two frames, the second let go by a write of WP: {found}")
    off = [t for t in range(1, len(en)) if en[t - 1] and not en[t]][0]
    assert en.index(1, off) - off >= GAP


# ---- in

def receive(frames, start=600.0, ppm=0, ahead=0, extra=0):
    """Engine 0 receives these frames, GAP_NS apart, and RECORD puts its bytes
    into the memory. ahead: bytes the host pushes before the first frame, one
    for each frame after the first. -> (the chip, the bytes in the memory)."""
    chip = model.Chip(4)
    chip.load(RECEIVER, eng=0)
    chip.engines[0].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    chip.memory.set("ROUTE", isa.route(record=0))
    for _ in range(ahead):
        assert chip.engines[0].push(0)
    line, at = [], start
    for data in frames:
        line += ethernet.changes(ethernet.line(data, 1), at, half=50 * (1 + ppm / 1e6))
        at = line[-1][0] + GAP_NS
    for level in ethernet.sampled(line, int(line[-1][0] / NS) + 60 + extra, NS):
        chip.set_input(RX_PIN, level)
        chip.clock()
    memory, got = chip.memory, []
    recorded = memory.level()
    memory.set("ROUTE", 0)
    chip.clock(4)
    while memory.mstat() & isa.MS_VALID:
        got.append(memory.get())
        chip.clock(3)
    assert len(got) == recorded
    return chip, bytes(got)


@pytest.mark.parametrize("ppm", [-300, 0, 300])
def test_the_longest_frame_of_the_standard_comes_in(ppm):
    """1518 bytes, at four places between two clocks, with the sender's clock
    as far off as the header of eth_rx.s allows two crystals to be."""
    data = frame(LONGEST)
    for place in range(4):
        chip, got = receive([data], start=600 + place * NS / 4, ppm=ppm)
        if got != data:
            fail(f"a frame of {LONGEST} bytes, place {place} of 4, {ppm} ppm: {len(got)} bytes in the memory, "
                 f"the first wrong one is number {next((k for k, pair in enumerate(zip(got, data)) if pair[0] != pair[1]), min(len(got), len(data)))}")
        assert not chip.engines[0].status() & isa.ST_RX_OVF


def test_five_frames_come_in_with_the_shortest_gap():
    """Five of the longest frames, 9.6 us apart, with four bytes pushed
    before the first: 7,590 bytes in one piece, and WP says how many."""
    frames = [frame(LONGEST, k) for k in range(5)]
    chip, got = receive(frames, ahead=4)
    assert len(got) == 5 * LONGEST and got == b"".join(frames)
    assert not chip.engines[0].status() & isa.ST_RX_OVF


def test_sixteen_short_frames_come_in_with_the_shortest_gap():
    frames = [frame(64, k) for k in range(16)]
    chip, got = receive(frames, ahead=15)
    assert got == b"".join(frames)


def test_what_does_not_fit_is_lost_and_the_engine_says_so():
    """The memory holds 8,191 bytes and the RX FIFO 16 more. A byte after
    those is lost, and RX_OVF of the receiving engine is 1."""
    data = bytes(k * 7 & 0xFF for k in range(N + 40))
    chip, got = receive([data])
    assert got == data[:N - 1]
    engine = chip.engines[0]
    assert engine.status() & isa.ST_RX_OVF
    assert [engine.pop() for _ in range(isa.FIFO_DEPTH)] == list(data[N - 1:N - 1 + isa.FIFO_DEPTH])
