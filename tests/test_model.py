from pathlib import Path

import pytest

from mockingbird import asm, i2c, isa, model, spi, uart

PROGS = Path(__file__).resolve().parents[1] / "programs"


def chip_with(name, **cfg):
    chip = model.Chip()
    chip.load(asm.assemble((PROGS / f"{name}.s").read_text()), **cfg)
    return chip


def test_uart_tx_bytes_and_bit_timing():
    div = 4
    chip = chip_with("uart_tx", CLKDIV=div)
    e = chip.engines[0]
    chip.start()
    assert e.push(0x55) and e.push(0xA3)
    chip.clock(2 * 10 * 8 * div + 100)
    tx = chip.pin_trace(0)
    assert uart.decode(tx, 8 * div) == [0x55, 0xA3]
    # runs: reset low, idle high, then every run up to the final idle is a
    # whole number of bit times: exact 8-tick bits, exact 8-tick stop bit
    r = model.runs(tx)
    assert all(length % (8 * div) == 0 for _, length in r[2:-1]), r
    assert e.status() & isa.ST_TX_EMPTY and e.status() & isa.ST_STALLED


def test_host_fifo_acceptance():
    e = model.Chip().engines[0]
    n = isa.FIFO_DEPTH                              # one push more than the TX FIFO holds
    assert [e.push(i) for i in range(n + 1)] == [True] * n + [False]
    assert e.status() & isa.ST_TX_FULL
    assert e.pop() is None


def test_clarifications_2026_11_21():
    # PROG is ignored while running; the divider restarts from zero after a stop
    chip = model.Chip()
    e = chip.engines[0]
    chip.load(asm.assemble("SETP PIN 0, 1\ndone: JMP done"), CLKDIV=4)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    e.host_prog(0x1234)
    assert e.mem[0] != 0x1234 and e.ptr == 2
    chip.clock(2)                                   # stopped mid-count
    e.host_cfg(isa.CFG["CTRL"], 0)
    chip.clock(1)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    chip.clock(3)
    assert chip.pins.out == 0                       # first tick is 4 clocks after RUN
    chip.clock(1)
    assert chip.pins.out == 1
    # reserved MOV combinations are NOPs; dst NULL discards
    m = model.Chip().engines[0]
    m.mem[:4] = [isa.encode(isa.SET, 0, 5),                       # X = 5
                 isa.encode(isa.MOV, 0, (0 << 5) | (3 << 3) | 0),  # op 3: NOP
                 isa.encode(isa.MOV, 0, (1 << 5) | (0 << 3) | 5),  # src 5: NOP
                 isa.encode(isa.MOV, 0, (4 << 5) | (1 << 3) | 0)]  # NULL <= ~X
    m.run = True
    for _ in range(4):
        m.clock(0)
    assert (m.x, m.y, m.pc) == (5, 0, 4)


def test_uart_rx_good_and_bad_frames():
    div = 4
    chip = chip_with("uart_rx", CLKDIV=div)
    chip.start()
    wave = (uart.waveform(0x5A, 8 * div, idle_before=20, idle_after=40)
            + uart.waveform(0x0F, 8 * div, idle_after=40, stop=0)
            + uart.waveform(0x81, 8 * div, idle_after=200))
    for s in wave:
        chip.set_input(1, s)
        chip.clock()
    e = chip.engines[0]
    assert [e.pop(), e.pop(), e.pop()] == [0x5A, 0x81, None]


def test_uart_rx_overflow_is_flagged_and_stays_in_frame():
    # Bytes back to back with the host not listening: twice what the FIFO holds and
    # four more. The FIFO keeps as many as it holds and the next two are dropped with
    # RX_OVF set. The host then drains in the middle of a frame: that frame and the
    # ones after it must still be received correctly, until the FIFO is full again
    # and the last two are dropped.
    div = 4
    cpb = 8 * div
    n = isa.FIFO_DEPTH
    chip = chip_with("uart_rx", CLKDIV=div)
    chip.start()
    e = chip.engines[0]
    sent = list(range(0x41, 0x41 + 2 * n + 4))      # n kept, 2 dropped, n kept, 2 dropped: all different
    wave = [1] * 40 + [s for b in sent for s in uart.waveform(b, cpb)] + [1] * 400
    drain_at = 40 + (n + 2) * 10 * cpb + 100        # inside the byte after the two dropped ones
    got = []
    for t, level in enumerate(wave):
        if t == drain_at:
            st = e.status()                         # the host can see that it lost bytes, and that the FIFO is full
            assert st & isa.ST_RX_OVF and st & isa.ST_RX_FULL and len(e.rx) == n
            got += [e.pop() for _ in range(n)]
        chip.set_input(1, level)
        chip.clock()
    got += [e.pop() for _ in range(n + 1)]
    assert got == sent[:n] + sent[n + 2:2 * n + 2] + [None], f"the host popped {got}"


def test_spi_loopback_msb_first():
    chip = chip_with("spi_master")
    e = chip.engines[0]
    chip.start()
    for b in (1, 0xC3, 0x3C):
        assert e.push(b)
    for _ in range(400):
        chip.set_input(0, (chip.pins.out >> 4) & 1)   # MISO <- MOSI
        chip.clock()
    assert [e.pop(), e.pop(), e.pop()] == [0xC3, 0x3C, None]
    cs, sck, mosi = (chip.pin_trace(i) for i in (2, 3, 4))
    assert [lvl for lvl, _ in model.runs(cs)] == [1, 0, 1]        # idle, one frame, idle
    assert spi.decode(cs, sck, mosi, mosi) == [([0xC3, 0x3C], [0xC3, 0x3C])]


def i2c_run(chip, bus, clocks, sda=8, scl=9):
    """Clock the model on an open-drain bus: a line is low while its direction
    bit is on and its level bit is 0."""
    for _ in range(clocks):
        low = chip.pins.driving_low()
        s, c = bus.clock((low >> (sda - 8)) & 1, (low >> (scl - 8)) & 1)
        chip.set_input(sda, s)
        chip.set_input(scl, c)
        chip.clock()


def test_i2c_write_gets_nack_on_empty_bus():
    chip = chip_with("i2c_master", CLKDIV=2)
    e = chip.engines[0]
    chip.start()
    assert e.push(0) and e.push(0xA0)                   # one byte: address 0x50 write
    bus = i2c.Bus()
    i2c_run(chip, bus, 2000)
    assert e.pop() == 0xFF                              # NACK marker
    assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, False)]]


def test_i2c_write_acked_with_clock_stretching():
    for stretch in (0, 60):
        chip = chip_with("i2c_master", CLKDIV=2)
        e = chip.engines[0]
        chip.start()
        for b in (1, 0xA0, 0x5C):                       # count - 1, address 0x50 write, data
            assert e.push(b)
        target = i2c.Target(0x50, stretch)
        bus = i2c.Bus(target)
        i2c_run(chip, bus, 3000)
        assert target.data == [0x5C] and e.pop() is None            # no NACK marker
        assert i2c.decode(bus.sda, bus.scl) == [[(0xA0, True), (0x5C, True)]]
        longest_low = max(n for lvl, n in model.runs(bus.scl) if lvl == 0)
        assert (longest_low >= 60) == bool(stretch), longest_low    # the controller waited


# ---- I2C write: what happens after a NACK (the header of programs/i2c_master.s)

def i2c_marks(bus):
    """-> (STARTs, STOPs) on a bus: SDA falling and SDA rising while SCL is high
    and stays high. Counted here, without i2c.decode()."""
    moves = [bus.sda[i] for i in range(1, len(bus.sda))
             if bus.scl[i] and bus.scl[i - 1] and bus.sda[i] != bus.sda[i - 1]]
    return moves.count(0), moves.count(1)


def i2c_frame(chip, bus, frame, clocks=3000):
    """Push one write frame, count - 1 and then the bytes, and run the bus. At
    CLKDIV 2 a byte takes 216 clocks, so 3000 leave a three-byte frame more
    than 2000 clocks in which nothing more may happen."""
    for b in (len(frame) - 1, *frame):
        assert chip.engines[0].push(b)
    i2c_run(chip, bus, clocks)


class AddressOnly(i2c.Target):
    """A target that acknowledges its address and no data byte after it."""

    def step(self, sda, scl):
        pull_sda, pull_scl = super().step(sda, scl)
        return pull_sda and self._nbytes == 1, pull_scl


I2C_NACK_WITH_BYTES_LEFT = [
    # target on the bus, frame, what the bus must show, bytes that stay in the TX FIFO
    (None, (0xA0, 0x12), [(0xA0, False)], [0x12]),                      # empty bus, two-byte frame
    (None, (0xA0, 0x12, 0x34), [(0xA0, False)], [0x12, 0x34]),          # empty bus, three-byte frame
    (AddressOnly, (0xA0, 0x12, 0x34), [(0xA0, True), (0x12, False)], [0x34]),   # NACK on the second byte of three
]


@pytest.mark.parametrize("device,frame,seen,left", I2C_NACK_WITH_BYTES_LEFT)
def test_i2c_write_halts_after_a_nack_with_bytes_left(device, frame, seen, left):
    """A NACK before the last byte of a frame: one START, one STOP, the bus free
    at the end, one 0xFF for the host, and the bytes not sent still in the TX
    FIFO, where only a CLR removes them. Nothing of them goes out."""
    chip = chip_with("i2c_master", CLKDIV=2)
    e = chip.engines[0]
    chip.start()
    bus = i2c.Bus(device(0x50) if device else None)
    i2c_frame(chip, bus, frame)
    assert i2c_marks(bus) == (1, 1)
    assert (bus.sda[-1], bus.scl[-1]) == (1, 1)
    assert [e.pop(), e.pop()] == [0xFF, None]
    assert list(e.tx) == left
    assert i2c.decode(bus.sda, bus.scl) == [seen]


def test_i2c_write_after_a_nack_and_clr_reaches_a_target():
    chip = chip_with("i2c_master", CLKDIV=2)
    e = chip.engines[0]
    chip.start()
    bus = i2c.Bus()
    i2c_frame(chip, bus, (0xA0, 0x12, 0x34))            # empty bus: NACK with two bytes left
    chip.start()                                        # the host's CLR, with RUN
    assert not e.tx and e.pop() is None                 # the bytes left over and the marker are gone
    bus.target = target = i2c.Target(0x50)              # now somebody answers
    mark = len(bus.sda)
    i2c_frame(chip, bus, (0xA0, 0x5C))
    assert target.data == [0x5C] and e.pop() is None
    assert i2c.decode(bus.sda[mark:], bus.scl[mark:]) == [[(0xA0, True), (0x5C, True)]]
    assert i2c_marks(bus) == (2, 2) and (bus.sda[-1], bus.scl[-1]) == (1, 1)


def test_i2c_write_three_acked_frames_in_a_row_without_clr():
    chip = chip_with("i2c_master", CLKDIV=2)
    e = chip.engines[0]
    chip.start()
    target = i2c.Target(0x50)
    bus = i2c.Bus(target)
    frames = [(0xA0, 0x5C), (0xA0, 0x12, 0x34), (0xA0,)]    # two bytes, three bytes, the address alone
    for frame in frames:
        i2c_frame(chip, bus, frame)
    assert target.data == [0x5C, 0x12, 0x34] and e.pop() is None
    assert i2c.decode(bus.sda, bus.scl) == [[(b, True) for b in frame] for frame in frames]
    assert i2c_marks(bus) == (3, 3) and (bus.sda[-1], bus.scl[-1]) == (1, 1)


I2C_NACK_ON_THE_LAST_BYTE = [
    # target on the bus, frame, what the bus must show
    (i2c.Target, (0xA2,), [(0xA2, False)]),                             # nobody at address 0x51: the only byte
    (AddressOnly, (0xA0, 0x12), [(0xA0, True), (0x12, False)]),         # the second byte of two
]


@pytest.mark.parametrize("device,frame,seen", I2C_NACK_ON_THE_LAST_BYTE)
def test_i2c_write_nack_on_the_last_byte_needs_no_clr(device, frame, seen):
    """A NACK on the last byte of a frame leaves nothing in the TX FIFO, so the
    program reports 0xFF, sends the STOP and takes the next frame with no CLR."""
    chip = chip_with("i2c_master", CLKDIV=2)
    e = chip.engines[0]
    chip.start()
    bus = i2c.Bus(device(0x50))
    i2c_frame(chip, bus, frame)
    assert [e.pop(), e.pop()] == [0xFF, None] and not e.tx
    bus.target = target = i2c.Target(0x50)              # a target that takes data, for the next frame
    i2c_frame(chip, bus, (0xA0, 0x5C))
    assert target.data == [0x5C] and e.pop() is None
    assert i2c.decode(bus.sda, bus.scl) == [seen, [(0xA0, True), (0x5C, True)]]
    assert i2c_marks(bus) == (2, 2) and (bus.sda[-1], bus.scl[-1]) == (1, 1)


# ---- two pages of program memory (docs/isa-v1.md)

TWO_PAGES = (                           # the listing of test/test_engine.py: tests/ does not import from test/
    "      SETP PIN 0, 1\n"             # word 0, and again after word 63
    + "      NOP\n" * 30                # words 1 to 30
    + "      SETP PIN 1, 1\n"           # word 31, the last of page 0
    + "      SETP PIN 2, 1\n"           # word 32, the first of page 1
    + "      SET  X, 3\n"               # word 33
    + "      JMP  test\n"               # word 34
    + "body: SETP PIN 3, 1\n"           # word 35
    + "      SETP PIN 3, 0\n"           # word 36
    + "test: JMP  X--, body\n"          # word 37: taken three times
    + "      SETP PIN 0, 0\n"           # word 38
    + "      NOP\n" * 24                # words 39 to 62
    + "      SETP PIN 4, 1\n"           # word 63, the last of page 1
)


def test_pc_and_ptr_run_through_two_pages():
    """The 64-word listing in the model alone, one word per clock. A load from
    PTR 0 fills both pages and leaves PTR at 64, the next of 256 words. LAST
    is 63 after a reset, so word 0 follows word 63. Clock 0 is the first
    after the start, at which word 0 raises pin 0. Word w runs at clock w up to
    the JMP at word 34, the loop in page 1 takes clocks 35 to 44 through three
    taken JMPs, and from word 38 on word w runs at clock w + 7: pc + 1 goes
    from word 31 on to word 32 and from word 63 back to word 0. A CLR with
    START in page 1 starts there."""
    prog = asm.assemble(TWO_PAGES)
    assert len(prog.words) == 64 and prog.labels == {"body": 35, "test": 37}
    chip = model.Chip()
    e = chip.engines[0]
    chip.load(prog, CLKDIV=1)
    assert e.mem[:64] == prog.words, f"memory after the load: {[f'{w:04x}' for w in e.mem[:64]]}"
    assert e.ptr == 64 and e.last == 63
    chip.start()
    chip.clock(72)                                      # clocks 0 to 71: every word, then word 0 again
    got = {}
    for pin in range(5):                                # the outputs are 0 before clock 0
        t = chip.pin_trace(pin)
        got[pin] = [c for c in range(72) if t[c] and not (c and t[c - 1])]
    assert got == {0: [0, 71], 1: [31], 2: [32], 3: [36, 39, 42], 4: [70]}, f"pins rose at clocks {got}"
    e.host_cfg(isa.CFG["START"], 35)                    # body, in page 1; word 3 of page 0 is a NOP
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    assert e.pc == 35
