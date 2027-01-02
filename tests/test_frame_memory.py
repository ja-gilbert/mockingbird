"""The frame memory in the model: docs/isa-v1.md, "Frame memory". Written by
Claude; see docs/ai-use.md.

What is expected here is written out from the text of that section: the
pointers, empty and full, the head that is read ahead and the three edges a
byte needs, the MEM frame's eight registers and their replies, RECORD and
FEED beside the links, REPEAT, the PC frame and reset. The last tests run
shipped programs on it: a UART sender is fed 300 bytes with no host frame,
a UART receiver's bytes are recorded, and a pattern plays in a loop. The RTL
is held to the same by test/test_frame_memory_chip.py and test/test_random.py."""
import random
from pathlib import Path

import pytest

from mockingbird import asm, isa, model, uart

PROGS = Path(__file__).resolve().parents[1] / "programs"
M = isa.MEM
N = isa.MEM_BYTES
VALID, FULL = isa.MS_VALID, isa.MS_FULL
CTRL, LINK = isa.CFG["CTRL"], isa.CFG["LINK"]
RUN, CLR = isa.CTRL_RUN, isa.CTRL_CLR
PULL_OUT = "top:\n PULL\n OUT PIN 8, 8\n JMP top"                 # every byte of the TX FIFO to pins 8 to 15
IN_PUSH = "top:\n IN PIN 8, 8\n PUSH NOBLOCK\n JMP top"            # pins 8 to 15 into the RX FIFO, every third tick


def rand_bytes(seed, n):
    r = random.Random(seed)
    return [r.randrange(256) for _ in range(n)]


def chip(n=4):
    return model.Chip(nengines=n)


def settle(c):
    """Long enough for the head to be read, with nothing else going on."""
    c.clock(3)
    return c


def filled(data, c=None):
    c = c or chip()
    for b in data:
        assert c.memory.put(b)
    return settle(c)


def drain(c, most=N):
    out = []
    for _ in range(most):
        b = c.memory.get()
        if b is None:
            break
        out.append(b)
        settle(c)
    return out


def load(c, eng, text, **cfg):
    prog = asm.assemble(text)
    c.load(prog, eng=eng, **cfg)
    c.start(eng)
    return prog


# ---- constants and the state after reset

def test_the_constants():
    assert isa.CMD_MEM == 7 and N == 8192 and isa.MEM_SET == 0x8000
    assert M == {"PUT": 0, "GET": 1, "WP": 2, "RP": 3, "BEGIN": 4, "END": 5, "ROUTE": 6, "PC": 7}
    assert (VALID, FULL) == (1, 2)
    assert (isa.ROUTE_RECORD, isa.ROUTE_FEED, isa.ROUTE_REPEAT, isa.ROUTE_BITS) == (0x004, 0x040, 0x100, 0x177)
    assert isa.route() == 0 and isa.route(record=3) == 0x007 and isa.route(feed=2) == 0x060
    assert isa.route(record=0, feed=0, repeat=True) == 0x144
    assert isa.HOST_ID == 0x6D                          # the ID byte stays


def test_after_reset_it_is_empty_and_every_register_is_0():
    m = chip().memory
    assert (m.wp, m.rp, m.begin, m.end, m.route, m.head, m.reading) == (0, 0, 0, 0, 0, None, None)
    assert m.mstat() == 0 and m.head_byte() == 0 and m.level() == 0 and not m.full()
    assert m.get() is None                              # nothing to take: the GET is refused
    assert (m.wp, m.rp) == (0, 0)


# ---- writing, taking, the pointers

def test_bytes_come_out_in_the_order_they_went_in():
    data = rand_bytes(1, 300)
    c = filled(data)
    assert c.memory.wp == 300 and c.memory.rp == 0 and c.memory.level() == 300
    assert drain(c) == data
    assert c.memory.rp == 300 and c.memory.level() == 0 and c.memory.mstat() == 0


def test_put_takes_the_low_byte_of_data():
    c = chip()
    c.memory.command(M["PUT"], 0xAB5A)
    settle(c)
    assert c.memory.get() == 0x5A


def test_the_pointers_go_from_8191_to_0():
    c = chip()
    m = c.memory
    m.set("WP", N - 2)
    m.set("RP", N - 2)
    for b in (1, 2, 3, 4):
        assert m.put(b)
    assert m.wp == 2
    settle(c)
    assert drain(c) == [1, 2, 3, 4] and m.rp == 2


def test_it_is_full_with_8191_bytes_and_a_put_is_then_refused():
    c = chip()
    m = c.memory
    for k in range(N - 1):
        assert not m.mstat() & FULL
        assert m.put(k & 0xFF)
    assert m.full() and m.mstat() & FULL and m.level() == N - 1 and m.wp == N - 1
    assert not m.put(0x99) and m.wp == N - 1           # refused, and nothing moved
    settle(c)
    assert m.get() == 0                                 # one byte out makes room for one
    assert not m.mstat() & FULL and m.put(0x77) and m.full()


def test_full_is_wp_plus_1_equal_to_rp_wherever_the_pointers_are():
    c = chip()
    m = c.memory
    for rp in (0, 1, 4095, N - 1):
        m.set("RP", rp)
        m.set("WP", (rp - 1) % N)
        assert m.full() and m.mstat() & FULL and m.level() == N - 1 and not m.put(1)
        m.set("WP", (rp - 2) % N)
        assert not m.full() and m.put(1) and m.full()
        m.set("WP", rp)
        assert m.level() == 0 and not m.mstat() & FULL


def test_every_pair_of_pointers_is_a_state_and_the_bytes_between_are_what_it_holds():
    c = chip()
    m = c.memory
    for a in range(N):
        m.mem[a] = (a * 7 + a // 256) & 0xFF
    m.set("RP", 8000)
    m.set("WP", 300)                                    # 492 bytes: 8000 to 8191, then 0 to 299
    settle(c)
    assert m.level() == 492
    want = [m.mem[a % N] for a in range(8000, N + 300)]
    assert drain(c) == want and m.rp == 300


# ---- the head and the three edges

def test_a_byte_written_to_an_empty_memory_can_be_taken_three_edges_later():
    c = chip()
    m = c.memory
    c.clock()                                           # edge t: the PUT is the command of this edge
    assert m.put(0x42)
    assert m.head is None and not m.mstat() & VALID
    c.clock()                                           # t + 1: the macro reads at RP
    assert m.head is None and m.reading == 0x42
    c.clock()                                           # t + 2: the byte is in the head
    assert m.head == 0x42 and m.mstat() & VALID and m.head_byte() == 0x42 and m.rp == 0
    assert m.get() == 0x42 and m.rp == 1                # t + 3: taken


def test_after_a_take_the_next_byte_needs_three_edges_again():
    c = filled([1, 2, 3])
    m = c.memory
    c.clock()
    assert m.get() == 1                                 # taken at edge t
    for edge in (1, 2):
        assert m.head is None and m.get() is None, f"a byte was there {edge} edges after a take"
        c.clock()
    assert m.head == 2                                  # in the head after t + 2, so a take at t + 3 finds it


def test_a_write_goes_first_and_the_read_waits_one_edge_for_each():
    for writes in (1, 2, 5):
        c = filled([10, 20])
        m = c.memory
        c.clock()
        assert m.get() == 10                            # edge t
        edges = 0
        for _ in range(writes):                         # a byte is written at each of the edges t + 1 ...
            c.clock()
            edges += 1
            assert m.put(0xEE)
            assert m.reading is None and m.head is None, "a read began at an edge at which a byte was written"
        while m.head is None:
            c.clock()
            edges += 1
        assert edges == writes + 2 and m.head == 20, f"{writes} writes: the head was back after {edges} edges"


def test_the_head_stays_until_it_is_taken_and_rp_is_its_address():
    c = filled([7, 8])
    m = c.memory
    c.clock(50)
    assert m.head == 7 and m.rp == 0 and m.reply()[M["RP"]] == 0
    m.put(9)                                            # writing does not disturb it
    c.clock(5)
    assert m.head == 7 and m.rp == 0 and m.wp == 3


def test_nothing_is_read_from_an_empty_memory():
    c = chip()
    m = c.memory
    m.mem[0] = 0x66
    c.clock(10)
    assert m.head is None and m.reading is None and m.mstat() == 0 and m.head_byte() == 0


def test_the_memory_gives_a_byte_every_third_clock_and_takes_one_every_clock():
    c = chip()
    m = c.memory
    load(c, 0, IN_PUSH.replace("PUSH NOBLOCK", "PUSH"), CLKDIV=1)      # not used: engine 1 is the writer
    c.engines[0].host_cfg(CTRL, 0)
    e = c.engines[1]
    for k in range(isa.FIFO_DEPTH):                     # 16 bytes wait in an RX FIFO
        e.rx.append(k)
    m.set("ROUTE", isa.route(record=1))
    c.clock(isa.FIFO_DEPTH)
    assert not e.rx and m.wp == isa.FIFO_DEPTH, "RECORD did not take a byte at every clock"
    m.set("ROUTE", isa.route(feed=2))
    took = []
    for t in range(60):
        before = len(c.engines[2].tx)
        c.clock()
        if len(c.engines[2].tx) > before:
            took.append(t)
    assert len(took) == isa.FIFO_DEPTH
    assert {b - a for a, b in zip(took, took[1:])} == {3}, f"FEED moved bytes at clocks {took}"


# ---- the MEM frame: the pointer registers

def test_a_pointer_frame_without_bit_15_only_reads():
    c = filled([1, 2, 3])
    m = c.memory
    m.command(M["WP"], 0x7FFF)
    m.command(M["RP"], 0x1234)
    assert (m.wp, m.rp, m.head) == (3, 0, 1)
    assert m.reply()[M["WP"]] == 3 and m.reply()[M["RP"]] == 0


def test_a_pointer_write_takes_13_bits_and_ignores_bit_13_and_in_a_wp_frame_bit_14():
    c = chip()
    m = c.memory
    m.command(M["WP"], 0xFFFF)
    assert m.wp == 0x1FFF and m.reply()[M["WP"]] == 0x1FFF
    m.command(M["WP"], 0x8000 | 0x4000 | 0x0456)        # bit 14 of a WP frame says nothing
    assert m.wp == 0x0456
    m.command(M["RP"], 0x8000 | 0x2000 | 0x0123)
    assert m.rp == 0x0123 and m.reply()[M["RP"]] == 0x0123
    for data in (0x4000 | 0x0777, 0x6000 | 0x0777, 0x7FFF):     # bit 14 without bit 15: the frame only reads
        m.command(M["RP"], data)
        assert (m.wp, m.rp) == (0x0456, 0x0123)


# ---- the RP write that counts from WP

def test_an_rp_write_with_bit_14_counts_from_wp_in_13_bits():
    for wp in (0, 1, 6, 100, N - 2, N - 1):             # also where the sum goes round address 0, both ways
        for number in (0, 1, 2, 9, N - 7, N - 1):
            c = chip()
            m = c.memory
            m.set("WP", wp)
            m.set("RP", 50)
            m.command(M["RP"], isa.MEM_SET | isa.MEM_FROM_WP | number)
            assert m.rp == (wp + number) % N and m.wp == wp, (wp, number)
            assert m.level() == (N - number) % N
            assert m.reply()[M["RP"]] == (wp + number) % N


def test_the_numbers_0_1_and_8192_less_n_give_empty_full_and_the_last_n_bytes():
    data = rand_bytes(7, 40)
    c = filled(data)
    m = c.memory
    m.set_rp_from_wp(N - 7)
    assert m.level() == 7 and drain(settle(c)) == data[-7:]
    m.set_rp_from_wp(1)
    assert m.full() and m.mstat() & FULL and not m.put(9) and m.level() == N - 1
    m.set_rp_from_wp(0)
    assert m.rp == m.wp and m.level() == 0 and m.get() is None
    settle(c)
    assert not m.mstat() & (VALID | FULL)


def test_bit_13_of_an_rp_write_that_counts_from_wp_is_ignored():
    c = filled([1, 2, 3])
    m = c.memory
    m.command(M["RP"], isa.MEM_SET | isa.MEM_FROM_WP | 0x2000 | (N - 2))
    assert m.rp == 1 and drain(settle(c)) == [2, 3]


def test_an_rp_write_that_counts_from_wp_empties_the_head_like_every_rp_write():
    c = filled([5, 6, 7, 8])
    m = c.memory
    assert m.head == 5
    c.clock()
    m.set_rp_from_wp(N - 1)                             # the command edge: the byte before WP
    assert m.head is None and m.reading is None and not m.mstat() & VALID
    c.clock()
    assert m.head is None
    c.clock()                                           # two edges after the command edge
    assert m.head == 8


def test_an_rp_write_that_counts_from_wp_sees_the_byte_recorded_at_its_edge():
    """The host cannot know whether RECORD writes a byte at the command edge
    of its frame. Counted from WP, the number gives the same room either
    way; a value of its own is one off when a byte is written."""
    for recorded in (False, True):
        for number in (1, 2, N - 3, 0):
            c = filled(rand_bytes(3, 20))
            m = c.memory
            e = c.engines[1]
            m.set("ROUTE", isa.route(record=1))
            if recorded:
                e.rx.append(0x5A)
            c.clock()                                   # the command edge; RECORD writes at it or not
            assert m.wp == 20 + recorded
            m.set_rp_from_wp(number)
            assert m.rp == (m.wp + number) % N, (recorded, number)
            assert m.level() == (N - number) % N and m.full() == (number == 1)
    c = filled(rand_bytes(3, 20))                       # beside it, the write with a value of its own: WP + 1 as the
    m = c.memory                                        # host read it, and a byte recorded at the command edge
    c.engines[1].rx.append(0x5A)
    m.set("ROUTE", isa.route(record=1))
    c.clock()
    m.set("RP", 21)
    assert m.wp == m.rp == 21 and m.level() == 0        # empty where the host meant full ("WP does not run into RP")


def test_a_byte_fed_at_the_edge_of_an_rp_write_that_counts_from_wp_is_taken():
    data = rand_bytes(4, 30)
    c = filled(data)
    m = c.memory
    m.set("ROUTE", isa.route(feed=2))
    assert m.head == data[0]
    c.clock()                                           # the head byte goes to the TX FIFO at this edge
    m.set_rp_from_wp(N - 4)
    assert list(c.engines[2].tx) == data[:1] and m.rp == 26 and m.head is None
    m.set("ROUTE", 0)
    assert drain(settle(c)) == data[-4:]


# ---- a loop right behind WP

def behind(wp=10, rp=15, begin=11, end=20):
    """A loop from begin to end with its own bytes in it; WP and RP where the test wants them."""
    c = chip()
    m = c.memory
    for a in range(N):
        m.mem[a] = a & 0xFF
    m.set("BEGIN", begin)
    m.set("END", end)
    m.set("WP", wp)
    m.set("RP", rp)
    return c, m


def test_a_loop_right_behind_wp_reads_full_and_refuses_a_put_wherever_rp_is():
    for rp in (11, 15, 20, 21, 4000, 9):                # in the loop, past it, far off, and before WP
        c, m = behind(rp=rp)
        assert not m.mstat() & FULL or m.full()         # without REPEAT the rule says nothing
        m.set("ROUTE", isa.ROUTE_REPEAT)
        assert m.mstat() & FULL and not m.put(0xEE), rp
        assert (m.wp, m.mem[10]) == (10, 10)
    c, m = behind()
    assert m.put(0xEE) and m.wp == 11                   # REPEAT is 0: written
    c, m = behind(begin=12)
    m.set("ROUTE", isa.ROUTE_REPEAT)
    assert not m.mstat() & FULL and m.put(0xEE)         # BEGIN is WP + 2: written,
    assert m.wp == 11 and m.mstat() & FULL and not m.put(0xEF)      # and with that the loop is right behind WP
    c, m = behind(begin=10)
    m.set("ROUTE", isa.ROUTE_REPEAT)
    assert not m.mstat() & FULL and m.put(0xEE)         # BEGIN is WP itself: written


def test_a_loop_right_behind_wp_goes_round_address_8191():
    c, m = behind(wp=N - 1, rp=5, begin=0, end=9)
    m.set("ROUTE", isa.ROUTE_REPEAT)
    assert m.mstat() & FULL and not m.put(1) and m.wp == N - 1
    m.set("BEGIN", 1)
    assert not m.mstat() & FULL and m.put(1) and m.wp == 0
    assert m.mstat() & FULL and not m.put(2)            # WP is 0 and BEGIN is 1


def test_record_waits_while_a_loop_is_right_behind_wp_and_the_loop_plays_on():
    c, m = behind()
    e = c.engines[3]
    e.rx.extend([0xA1, 0xA2, 0xA3])
    m.set("ROUTE", isa.route(record=3, repeat=True))
    got = []
    for _ in range(40):                                 # the host takes what the loop gives
        settle(c)
        assert m.wp == 10 and list(e.rx) == [0xA1, 0xA2, 0xA3] and m.rp != m.wp
        m.set("ROUTE", isa.ROUTE_REPEAT)                # RECORD off for the GET only: FULL stays, by the loop
        assert m.mstat() & FULL
        got.append(m.get())
        m.set("ROUTE", isa.route(record=3, repeat=True))
    want = list(range(15, 21)) + list(range(11, 21)) * 4
    assert got == want[:40]
    m.set("BEGIN", 13)                                  # the loop moves off: two bytes have room before it
    c.clock(6)
    assert m.wp == 12 and list(e.rx) == [0xA3] and m.mem[10:12] == [0xA1, 0xA2]
    assert m.loop_behind_wp()


def test_the_loop_rule_uses_repeat_begin_and_wp_as_they_stand_before_the_edge():
    c, m = behind()
    e = c.engines[0]
    e.rx.extend([0xB1, 0xB2])
    m.set("ROUTE", isa.route(record=0))                 # REPEAT still 0
    c.clock()                                           # one byte is recorded: WP is 11
    m.set("ROUTE", isa.route(record=0, repeat=True))    # at this command edge the loop 11 to 20 is at WP itself
    assert m.wp == 11 and not m.loop_behind_wp()
    c.clock()
    assert m.wp == 12 and not e.rx                      # so the second byte is recorded as well
    c, m = behind()
    e = c.engines[0]
    e.rx.extend([0xB1, 0xB2])
    m.set("ROUTE", isa.route(record=0, repeat=True))
    c.clock(5)
    assert m.wp == 10 and len(e.rx) == 2
    c.clock()                                           # the command edge of a BEGIN write: decided on the old BEGIN
    m.set("BEGIN", 12)
    assert m.wp == 10
    c.clock()
    assert m.wp == 11 and list(e.rx) == [0xB2]
    c.clock(5)
    assert m.wp == 11                                   # and now BEGIN is WP + 1 again


def test_nothing_is_written_to_a_full_memory_and_wp_does_not_run_into_rp():
    """Random traffic with a loop near WP, FEED, RECORD and PUTs whose
    latch lies 16 edges before their command edge, as on the port. No
    pointer is written after the start, so after every edge with a written
    byte the memory was not full before it and WP is not RP after it."""
    written = latched_full = 0
    for seed in range(40):
        r = random.Random(seed)
        c, m = behind(wp=r.randrange(N), rp=0, begin=0, end=0)
        m.set("RP", (m.wp + r.randrange(1, 40)) % N)
        src, dst = c.engines[0], c.engines[1]
        load(c, 1, PULL_OUT, CLKDIV=r.randrange(1, 6), SHIFT=isa.SHIFT_OUT_RIGHT)
        pending = None                                  # (edges left, what the latch said)
        for _ in range(3000):
            k = r.random()
            if pending is not None:                     # the port carries one frame at a time
                pass
            elif k < 0.02:
                m.set("BEGIN", (m.wp + r.randrange(1, 4)) % N)
            elif k < 0.04:
                m.set("END", (m.begin + r.randrange(0, 5)) % N)
            elif k < 0.06:
                m.set("ROUTE", isa.route(record=r.choice((None, 0)), feed=r.choice((None, 1, 1)),
                                         repeat=r.random() < 0.8))
            elif k < 0.16:
                pending = [16, not m.mstat() & FULL]
            if r.random() < 0.3 and len(src.rx) < isa.FIFO_DEPTH:
                src.rx.append(r.randrange(256))
            was_full, wp = m.full(), m.wp
            c.clock()
            if pending is not None:
                pending[0] -= 1
                if pending[0] == 0:
                    m.command(M["PUT"], r.randrange(256), accepted=pending[1])
                    latched_full += not pending[1]
                    pending = None
            if m.wp != wp:
                written += 1
                assert not was_full and m.wp != m.rp, seed
    assert written > 2000 and latched_full > 500




def test_a_write_to_either_pointer_empties_the_head_and_it_is_read_afresh():
    for name in ("WP", "RP"):
        c = filled([5, 6, 7, 8])
        m = c.memory
        assert m.head == 5
        c.clock()
        m.set(name, 4 if name == "WP" else 2)           # the command edge; WP gets the value it has
        assert m.head is None and m.reading is None and not m.mstat() & VALID
        c.clock()
        assert m.head is None
        c.clock()                                       # two edges after the command edge
        assert m.head == (5 if name == "WP" else 7), name


def test_a_pointer_write_drops_a_read_that_is_under_way():
    c = chip()
    m = c.memory
    for b in (1, 2, 3):
        m.put(b)
    c.clock()                                           # the read of address 0 begins
    assert m.reading == 1
    m.set("RP", 2)
    assert m.reading is None
    c.clock(2)
    assert m.head == 3 and m.rp == 2


def test_wp_set_back_to_rp_makes_it_empty_and_the_old_head_is_gone():
    c = filled([0x11, 0x22])
    m = c.memory
    m.set("WP", 0)
    c.clock(5)
    assert m.level() == 0 and m.head is None and m.get() is None
    assert m.put(0x33)                                  # written at address 0, over the old byte
    settle(c)
    assert m.get() == 0x33


def test_the_host_sends_a_stored_frame_again_by_writing_rp():
    data = list(range(40, 90))
    c = filled(data)
    assert drain(c) == data
    c.memory.set("RP", 0)
    settle(c)
    assert drain(c) == data
    c.memory.set("RP", 25)
    settle(c)
    assert drain(c) == data[25:]


def test_a_pointer_write_wins_over_the_plus_1_of_the_same_edge():
    c = chip()
    m = c.memory
    e = c.engines[0]
    e.rx.append(0xA1)
    m.set("WP", 100)
    m.set("RP", 100)
    m.set("ROUTE", isa.route(record=0))
    c.clock()                                           # the byte is recorded at this edge, at address 100 ...
    m.set("WP", 500)                                    # ... which is the command edge of a WP write
    assert m.wp == 500 and m.mem[100] == 0xA1 and not e.rx
    # the same for RP: a byte is fed at the command edge of an RP write
    c = filled([1, 2, 3, 4])
    m = c.memory
    m.set("ROUTE", isa.route(feed=1))
    c.clock()
    assert list(c.engines[1].tx) == [1]
    m.set("RP", 3)
    assert m.rp == 3 and list(c.engines[1].tx) == [1]
    c.clock(3)
    assert list(c.engines[1].tx) == [1, 4]


# ---- the MEM frame: replies

def test_the_reply_of_every_register():
    c = filled([0xC3, 0x3C])
    m = c.memory
    e = c.engines[2]
    e.pc, e.rx_ovf = 0x9A, True
    r = m.reply(2)
    for reg in (M["PUT"], M["GET"], M["BEGIN"], M["END"], M["ROUTE"]):
        assert r[reg] == VALID << 8 | 0xC3, f"reg {reg}"
    assert r[M["WP"]] == 2 and r[M["RP"]] == 0
    assert r[M["PC"]] == e.status() << 8 | 0x9A and e.status() & isa.ST_RX_OVF
    m.set("WP", 0x1ABC)
    m.set("RP", 0x0DEF)
    assert m.reply()[M["WP"]] == 0x1ABC and m.reply()[M["RP"]] == 0x0DEF    # bits 15:13 are 0


def test_the_head_byte_of_a_reply_is_0_whenever_valid_is_0():
    c = filled([0xFF])
    m = c.memory
    assert m.reply()[M["GET"]] == VALID << 8 | 0xFF
    m.set("ROUTE", isa.route(feed=3))                   # FEED on: closed to the host
    c.engines[3].host_cfg(LINK, isa.LINK_EN | 3)        # and the link keeps the byte in the head
    c.clock(5)
    assert m.head == 0xFF and m.reply()[M["GET"]] == 0
    assert m.get() is None and m.head == 0xFF


def test_put_and_get_go_by_the_latch_not_by_the_state_at_the_command_edge():
    c = filled([1])
    m = c.memory
    assert m.command(M["GET"], accepted=False) is None and m.rp == 0     # VALID was 0 at the latch
    assert m.command(M["GET"], accepted=True) == 1
    assert m.command(M["PUT"], 0x55, accepted=False) is False and m.wp == 1
    assert m.command(M["PUT"], 0x55, accepted=True) is True and m.wp == 2


def test_begin_end_and_route_keep_only_their_bits_and_pc_changes_nothing():
    c = filled([1, 2])
    m = c.memory
    m.command(M["BEGIN"], 0xFFFF)
    m.command(M["END"], 0xE005)
    m.command(M["ROUTE"], 0xFFFF)
    assert (m.begin, m.end, m.route) == (0x1FFF, 0x0005, 0x177)
    m.command(M["ROUTE"], 0xFE88)
    assert m.route == 0
    before = (m.wp, m.rp, m.begin, m.end, m.route, m.head, list(m.mem[:4]))
    m.command(M["PC"], 0xFFFF)
    assert before == (m.wp, m.rp, m.begin, m.end, m.route, m.head, list(m.mem[:4]))


def test_the_other_host_commands_do_not_touch_the_memory():
    c = filled([9, 8, 7])
    m = c.memory
    before = (m.wp, m.rp, m.begin, m.end, m.route, m.head, list(m.mem[:8]))
    for e in c.engines:
        for reg in range(8):
            e.host_cfg(reg, 0xFFFF if reg != CTRL else CLR)
            e.host_cfg2(reg, 0xFFFF)
        e.host_cfg(CTRL, 0)
        e.host_prog(0x1234)
        e.push(1)
        e.pop()
        c.peek(e.index)
    for e in c.engines:
        e.host_cfg(LINK, 0)
        e.clr()
    c.clock(4)
    assert before == (m.wp, m.rp, m.begin, m.end, m.route, m.head, list(m.mem[:8]))


# ---- RECORD and FEED

def test_record_moves_a_byte_at_every_clock_until_the_fifo_is_empty():
    c = chip()
    m = c.memory
    e = c.engines[2]
    e.rx.extend([3, 1, 4, 1, 5])
    m.set("ROUTE", isa.route(record=2))
    for k in range(5):
        c.clock()
        assert m.wp == k + 1 and len(e.rx) == 4 - k
    c.clock(3)
    assert m.mem[:5] == [3, 1, 4, 1, 5] and m.wp == 5


def test_a_byte_pushed_at_one_edge_is_recorded_at_the_next():
    c = chip()
    m = c.memory
    load(c, 0, "MOV ISR, ~NULL\nPUSH\nhalt:\n JMP halt", CLKDIV=1)
    m.set("ROUTE", isa.route(record=0))
    e = c.engines[0]
    while not e.rx:
        c.clock()                                       # the PUSH completes at this edge
    assert m.wp == 0
    c.clock()
    assert m.wp == 1 and not e.rx and m.mem[0] == 0xFF


def test_record_stops_at_a_full_memory_and_the_bytes_stay_in_the_fifo():
    c = chip()
    m = c.memory
    m.set("RP", 10)
    m.set("WP", 7)                                      # room for two
    e = c.engines[1]
    e.rx.extend([1, 2, 3, 4])
    m.set("ROUTE", isa.route(record=1))
    c.clock(10)
    assert m.wp == 9 and m.full() and list(e.rx) == [3, 4]
    assert e.status() & isa.ST_RX_VALID == 0            # still closed to the host


def test_feed_fills_the_tx_fifo_and_goes_on_as_the_engine_pulls():
    data = rand_bytes(2, 100)
    c = filled(data)
    m = c.memory
    m.set("ROUTE", isa.route(feed=1))
    c.clock(3 * isa.FIFO_DEPTH + 3)
    e = c.engines[1]
    assert list(e.tx) == data[:isa.FIFO_DEPTH] and m.head == data[isa.FIFO_DEPTH]   # the 17th waits in the head
    c.clock(20)
    assert len(e.tx) == isa.FIFO_DEPTH and m.rp == isa.FIFO_DEPTH
    load(c, 1, PULL_OUT, CLKDIV=40, SHIFT=isa.SHIFT_OUT_RIGHT)
    seen, pc = [], 0                                    # the CLR of the start emptied the FIFO: 16 bytes went with it
    for _ in range(40 * 3 * 90):
        c.clock()
        if e.pc == 2 and pc == 1:                       # the OUT has just completed
            seen.append(c.pins.out >> 8)
        pc = e.pc
    assert seen == data[isa.FIFO_DEPTH:], "the bytes after the CLR did not come out in order"
    assert m.level() == 0 and m.rp == 100


def test_a_byte_fed_at_one_edge_can_be_pulled_at_the_next():
    c = filled([0x5A])
    m = c.memory
    load(c, 3, "PULL\nOUT PIN 8, 8\nhalt:\n JMP halt", CLKDIV=1, SHIFT=isa.SHIFT_OUT_RIGHT)
    c.clock(5)
    e = c.engines[3]
    assert e.stalled and e.pc == 0
    m.set("ROUTE", isa.route(feed=3))
    c.clock()                                           # fed at this edge
    assert list(e.tx) == [0x5A] and e.pc == 0
    c.clock()                                           # pulled at the next
    assert e.pc == 1 and e.osr == 0x5A and not e.tx


def test_the_host_is_refused_on_the_two_fifos_and_at_the_memorys_two_ends():
    c = filled([1, 2])
    m = c.memory
    src, dst, other = c.engines[1], c.engines[2], c.engines[3]
    src.rx.append(0x77)
    m.set("ROUTE", isa.route(record=1, feed=2) & ~isa.ROUTE_RECORD)     # FEED alone, SRC bits set but not enabled
    assert src.status() & isa.ST_RX_VALID and src.pop() == 0x77
    src.rx.append(0x78)
    m.set("ROUTE", isa.route(record=1, feed=2))
    c.clock(40)
    assert src.status() & isa.ST_RX_VALID == 0 and src.pop() is None
    assert dst.status() & isa.ST_TX_FULL and not dst.push(5)
    assert dst.status() & isa.ST_TX_EMPTY == 0 and len(dst.tx) == 3      # the real state shows in the other bits
    assert other.status() == isa.ST_TX_EMPTY and other.push(5)
    assert m.mstat() == FULL and not m.put(9) and m.get() is None        # both ends closed
    m.set("ROUTE", 0)
    c.clock(3)
    assert m.mstat() == 0 and m.put(9)


def test_a_link_goes_first_on_the_rx_fifo_and_on_the_tx_fifo():
    c = filled([0x10, 0x20])
    m = c.memory
    a, b = c.engines[0], c.engines[1]
    a.rx.extend([1, 2, 3])
    b.host_cfg(LINK, isa.LINK_EN | 0)                   # engine 1's TX FIFO is fed from engine 0's RX FIFO
    m.set("ROUTE", isa.route(record=0, feed=1))
    wp = m.wp
    c.clock(10)
    assert list(b.tx) == [1, 2, 3] and m.wp == wp, "RECORD took bytes that a link names, or FEED fed a linked FIFO"
    assert m.head == 0x10 and m.rp == 0
    assert a.status() & isa.ST_RX_VALID == 0 and b.status() & isa.ST_TX_FULL
    b.host_cfg(LINK, 0)                                 # the link goes: now the memory has both FIFOs
    a.rx.extend([4, 5])
    c.clock(20)
    assert list(b.tx) == [1, 2, 3, 0x10, 0x20, 4, 5] and m.mem[wp:wp + 2] == [4, 5]


def test_record_and_feed_on_one_engine_is_a_delay_line():
    c = chip()
    m = c.memory
    e = c.engines[0]
    e.rx.extend(range(10))
    m.set("ROUTE", isa.route(record=0, feed=0))
    c.clock(60)
    assert list(e.tx) == list(range(10)) and not e.rx and m.level() == 0


def test_run_plays_no_part_and_clr_changes_nothing_in_the_memory():
    c = filled([1, 2, 3])
    m = c.memory
    e = c.engines[0]
    m.set("ROUTE", isa.route(record=0, feed=0, repeat=True))
    m.set("BEGIN", 1)
    m.set("END", 2)
    assert not e.run
    c.clock(12)
    assert len(e.tx) == 4 and list(e.tx)[:4] == [1, 2, 3, 2]
    before = (m.wp, m.rp, m.begin, m.end, m.route)
    e.host_cfg(CTRL, CLR)
    assert before == (m.wp, m.rp, m.begin, m.end, m.route) and not e.tx


# ---- REPEAT

def test_with_repeat_the_byte_at_end_is_followed_by_the_byte_at_begin():
    data = list(range(100, 110))
    c = filled(data)
    m = c.memory
    m.set("BEGIN", 2)
    m.set("END", 5)
    m.set("ROUTE", isa.ROUTE_REPEAT)
    got = drain(c, 14)
    assert got == data[:6] + [102, 103, 104, 105] * 2
    assert m.rp == 2 and m.wp == 10


def test_without_repeat_begin_and_end_do_nothing():
    data = list(range(10))
    c = filled(data)
    c.memory.set("BEGIN", 2)
    c.memory.set("END", 5)
    assert drain(c) == data


def test_a_loop_of_one_byte_and_a_loop_that_goes_through_address_8191():
    c = filled([0xAA, 0xBB])
    m = c.memory
    m.set("ROUTE", isa.ROUTE_REPEAT)
    assert drain(c, 5) == [0xAA] * 5 and m.rp == 0      # BEGIN = END = 0
    for a, v in ((N - 2, 1), (N - 1, 2), (0, 3), (1, 4)):
        m.mem[a] = v
    m.set("BEGIN", N - 2)
    m.set("END", 1)
    m.set("RP", N - 2)
    m.set("WP", 100)
    settle(c)
    assert drain(c, 9) == [1, 2, 3, 4, 1, 2, 3, 4, 1]


def test_rp_equal_to_wp_is_empty_also_with_repeat():
    c = filled([1, 2, 3])
    m = c.memory
    m.set("BEGIN", 0)
    m.set("END", 3)                                     # the byte at END is never reached: WP is 3
    m.set("ROUTE", isa.ROUTE_REPEAT)
    assert drain(c, 10) == [1, 2, 3] and m.rp == 3 and m.get() is None


def test_an_rp_outside_the_loop_runs_on_until_it_comes_to_end():
    c = filled(list(range(20)))
    m = c.memory
    m.set("BEGIN", 3)
    m.set("END", 4)
    m.set("RP", 10)
    m.set("ROUTE", isa.ROUTE_REPEAT)
    settle(c)
    assert drain(c, 12) == list(range(10, 20))          # past END already: on to WP, where it is empty


def test_end_takes_effect_for_the_byte_that_is_in_the_head():
    c = filled([1, 2, 3, 4])
    m = c.memory
    assert m.head == 1
    m.set("ROUTE", isa.ROUTE_REPEAT)
    m.set("END", 0)                                     # written while the byte at 0 waits in the head
    m.set("BEGIN", 2)
    assert drain(c, 4) == [1, 3, 4]                     # after the byte at END comes BEGIN; the loop is 2..0 the long way


# ---- the PC frame

def test_pc_is_the_word_executed_next():
    c = chip()
    m = c.memory
    prog = load(c, 1, "SET X, 3 [5]\nWAIT PIN 2, 1\nSET Y, 1\nJMP 1", CLKDIV=2)
    assert prog.words
    e = c.engines[1]
    pc = lambda: m.reply(1)[M["PC"]] & 0xFF                             # noqa: E731
    assert pc() == 0
    c.clock(2)                                          # SET completes; its delay of 5 ticks runs
    assert pc() == 1 and e.delay == 5
    c.clock(2 * 5)
    assert pc() == 1 and e.delay == 0                   # still the WAIT: it has not executed
    c.clock(2 * 3)
    assert pc() == 1 and e.stalled                      # it stalls: PC is its own address
    assert m.reply(1)[M["PC"]] >> 8 == e.status() and e.status() & isa.ST_STALLED
    c.set_input(2, 1)
    c.clock(2 + 2)
    assert pc() == 2
    assert m.reply(0)[M["PC"]] == isa.ST_TX_EMPTY << 8  # another engine: its own status and PC


def test_pc_after_clr_is_start_and_after_the_last_word_0():
    c = chip()
    m = c.memory
    load(c, 2, "NOP\n" * 40, CLKDIV=1)
    e = c.engines[2]
    e.host_cfg(isa.CFG["START"], isa.start_value(7, 9))
    e.host_cfg(CTRL, RUN | CLR)
    assert m.reply(2)[M["PC"]] & 0xFF == 7
    c.clock(2)
    assert m.reply(2)[M["PC"]] & 0xFF == 9
    c.clock()
    assert m.reply(2)[M["PC"]] & 0xFF == 0


# ---- reset

def test_reset_clears_everything_but_the_bytes():
    c = filled([1, 2, 3])
    m = c.memory
    m.set("BEGIN", 5)
    m.set("END", 6)
    m.set("ROUTE", 0x177)
    m.reset()
    assert (m.wp, m.rp, m.begin, m.end, m.route, m.head, m.reading) == (0, 0, 0, 0, 0, None, None)
    assert m.mem[:3] == [1, 2, 3]
    m.set("WP", 3)
    settle(c)
    assert drain(c) == [1, 2, 3]


# ---- random, against a plain queue

@pytest.mark.parametrize("seed", range(6))
def test_random_puts_gets_and_pointer_moves_against_a_list(seed):
    r = random.Random(seed)
    c = chip()
    m = c.memory
    ring = [0] * N
    wp = rp = 0
    for step in range(4000):
        k = r.random()
        if k < 0.45:
            b = r.randrange(256)
            ok = (wp + 1) % N != rp
            assert m.put(b) == ok
            if ok:
                ring[wp], wp = b, (wp + 1) % N
        elif k < 0.85:
            c.clock(r.choice((0, 1, 2, 3, 3, 3)))
            got = m.get()
            if got is not None:
                assert rp != wp and got == ring[rp], f"step {step}: took {got}, the byte at {rp} is {ring[rp]}"
                rp = (rp + 1) % N
            if m.head is None and m.reading is None and rp != wp:
                c.clock()
        elif k < 0.93:
            rp = r.choice((wp, r.randrange(N), (wp - r.randrange(1, 30)) % N))
            m.set("RP", rp)
        else:
            wp = r.choice((rp, r.randrange(N), (rp + r.randrange(1, 30)) % N, (rp - 1) % N))
            m.set("WP", wp)
        assert (m.wp, m.rp) == (wp, rp)
        c.clock(r.choice((0, 0, 1, 4)))
        if m.head is not None:
            assert m.head == ring[rp] and rp != wp


# ---- programs on it

def test_a_uart_sender_is_fed_300_bytes_with_no_host_frame():
    data = rand_bytes(3, 300)
    c = filled(data)
    prog = asm.assemble((PROGS / "uart_tx.s").read_text())
    c.load(prog, eng=1, CLKDIV=2)
    c.start(1)
    c.memory.set("ROUTE", isa.route(feed=1))
    bit = 8 * 2                                         # uart_tx.s spends eight ticks on a bit
    tx = prog.pins["TX"]
    c.clock(bit * 10 * 303)
    assert uart.decode(c.pin_trace(tx), bit) == data
    assert c.memory.level() == 0 and c.engines[1].status() & isa.ST_TX_EMPTY


def test_a_uart_receivers_bytes_are_recorded_and_the_host_reads_them_later():
    data = rand_bytes(4, 200)
    c = chip()
    prog = asm.assemble((PROGS / "uart_rx.s").read_text())
    c.load(prog, eng=3, CLKDIV=8)
    rx = prog.pins["RX"]
    c.set_input(rx, 1)
    c.clock(4)
    c.start(3)
    c.memory.set("ROUTE", isa.route(record=3))
    bit = 8 * 8                                         # uart_rx.s spends eight ticks on a bit
    for byte in data:
        for level in uart.waveform(byte, bit):
            c.set_input(rx, level)
            c.clock()
    c.clock(bit * 2)
    m = c.memory
    assert m.reply()[M["WP"]] == 200, "the write pointer is the count of bytes that came"
    c.memory.set("ROUTE", 0)
    settle(c)
    assert drain(c) == data and not c.engines[3].rx_ovf


def test_a_pattern_plays_in_a_loop_with_no_host():
    pattern = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80]
    c = filled(pattern)
    m = c.memory
    m.set("BEGIN", 0)
    m.set("END", len(pattern) - 1)
    m.set("ROUTE", isa.route(feed=0, repeat=True))
    load(c, 0, PULL_OUT, CLKDIV=10, SHIFT=isa.SHIFT_OUT_RIGHT)
    e, seen, pc = c.engines[0], [], 0
    for _ in range(10 * 3 * 50):
        c.clock()
        if e.pc == 2 and pc == 1:                       # the OUT has just completed
            seen.append(c.pins.out >> 8)
        pc = e.pc
    assert len(seen) >= 45 and seen == (pattern * 7)[:len(seen)]
    assert m.wp == len(pattern) and m.rp < len(pattern)
