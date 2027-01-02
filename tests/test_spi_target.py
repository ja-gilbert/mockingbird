"""Check for programs/spi_target.s, an SPI target. The brief is
docs/spi-target-brief.md. These tests skip until the program exists.

The program runs in the model on the wires of a simulated controller
(mockingbird/spi.py), which owns CS, SCK and MOSI and never waits. MISO is
recorded as those wires carry it, the level before each clock edge, so the
times measured here are the shortest a controller with its own clock can get.
Bytes the controller must read back exactly are in the TX FIFO before the
engine starts. Anything more goes through a host paced like the real port (one
byte per 196 clocks). No run has a clock budget: it follows the controller's
script, then the bus rests until no byte has moved for longer than the host
and the program can take. The two values in the table below are yours."""
from pathlib import Path

import pytest

from mockingbird import isa, model, spi
from test_probe import load

PROG = Path(__file__).resolve().parents[1] / "programs" / "spi_target.s"

pytestmark = pytest.mark.skipif(not PROG.exists(), reason="programs/spi_target.s is not written yet")

# Jamie: both from the counting table in the brief.
HALF_PERIOD = 7           # the shortest SCK half period your program keeps the MISO timing at, in clocks
FILL = 0x00                  # the byte your program sends when the TX FIFO is empty

MARGIN_NS = 50               # from a change on a data line to its read, or from a read to the change (decisions, 11-25-2026)
MARGIN_CLOCKS = 3            # MARGIN_NS in whole clocks: 2.5 at 50 MHz, 3.0 at 60 MHz
FLOOR = 25                   # clocks: half the period of a 1 MHz SCK at 50 MHz, the slowest claim the brief accepts
LONGEST = 16 * isa.DEPTH     # ticks: every word of a program once, each at full delay
GIVE_UP = 32 * LONGEST       # ticks of idle bus with bytes still moving before a run is called stuck
CTRL = isa.CFG["CTRL"]

SENT = [0xC5, 0x3A, 0x96, 0x0F]      # controller to target; no byte reads the same backwards
BACK = [0x1E, 0xD2, 0x47, 0xA9]      # target to controller
# A burst: as many bytes each way as a FIFO holds. The steps are odd, so no byte comes twice in a list. At 16
# bytes the lists share none with each other or with the other data here, no byte reads the same backwards,
# and none is 0x00 or 0xFF.
BURST_SENT = [(37 * k + 11) & 0xFF for k in range(isa.FIFO_DEPTH)]
BURST_BACK = [(149 * k + 7) & 0xFF for k in range(isa.FIFO_DEPTH)]


def table(name):
    """A value from the table above, or a failure that says what is missing."""
    if globals()[name] is None:
        pytest.fail(f"{name} is not set: fill in the table at the top of tests/{Path(__file__).name}")
    return globals()[name]


class Bench:
    """The program in the model on the wires of a controller with this SCK half
    period, with the paced host. tx is in the TX FIFO before the engine starts.
    run=False leaves the engine stopped. The other arguments go to model.Host."""

    def __init__(self, half, tx=(), run=True, **host):
        self.chip, self.prog = load("spi_target")
        self.e, self.ctl, self.miso = self.chip.engines[0], spi.Controller(half), []
        self.host = model.Host(self.chip, **host)
        self.e.host_cfg(CTRL, 0)                     # load() started it: stop, the bus comes first
        self._drive(0)
        self.chip.clock(4)                           # the idle bus is through the synchronizer
        self.restart(tx, run)

    def _drive(self, t):
        for name, line in (("CS", self.ctl.cs), ("SCK", self.ctl.sck), ("MOSI", self.ctl.mosi)):
            self.chip.set_input(self.prog.pins[name], line[t])

    def restart(self, tx=(), run=True):
        """What the host does to start over: CLR, these bytes into the TX FIFO,
        RUN. The bus then stays idle for every word of the program at full
        delay, so a start is over before the next frame begins."""
        self.e.host_cfg(CTRL, isa.CTRL_CLR)
        for byte in tx:
            assert self.e.push(byte)
        if run:
            self.e.host_cfg(CTRL, isa.CTRL_RUN)
            self.ctl.idle(LONGEST * max(self.e.clkdiv, 1))
        return self

    def frame(self, data, **how):
        """Add a frame to the controller's script."""
        self.ctl.frame(data, **how)
        return self

    def play(self, upto=None):
        """Run the clocks of the controller's script that have not run yet, all
        of them or the ones before clock upto."""
        for t in range(len(self.miso), len(self.ctl.cs) if upto is None else upto):
            self._drive(t)
            self.miso.append((self.chip.pins.out >> self.prog.pins["MISO"]) & 1)   # the wire before this clock edge
            self.host.clock()
            self.chip.clock()
        return self

    def rest(self):
        """Play the rest of the script, then keep the bus idle until nothing more
        can happen: no byte has moved, in a FIFO or at the host, for longer than
        three host frames plus every word of the program at full delay."""
        e, host = self.e, self.host
        self.play()
        ticks = max(e.clkdiv, 1)
        seen, quiet, idle = None, 0, 0
        while quiet <= 3 * host.frame + LONGEST * ticks:
            self.ctl.idle(1)
            self.play()
            now = (len(e.tx), len(e.rx), len(host.tx), len(host.rx))
            quiet = quiet + 1 if now == seen else 0
            seen, idle = now, idle + 1
            assert idle <= GIVE_UP * ticks, (
                f"bytes were still moving after {GIVE_UP} ticks of idle bus: host got {host.rx},"
                f" RX FIFO {list(e.rx)}, TX FIFO {list(e.tx)}")
        return self

    def decoded(self):
        return spi.decode(self.ctl.cs, self.ctl.sck, self.ctl.mosi, self.miso)

    def read(self):
        return self.ctl.read(self.miso)


def miso_times(sck, miso):
    """-> (setup, high) from per-clock samples. setup is (clocks, edge): the
    MISO change that came closest before a rising SCK edge came that many
    clocks before the edge at that clock. None if MISO never changed before
    one. high lists the clocks at which MISO changed while SCK was high, the
    clock of a rising edge included."""
    setup, high, moved = None, [], None
    for i in range(1, len(sck)):
        if miso[i] != miso[i - 1]:
            moved = i
            if sck[i]:
                high.append(i)
        if sck[i] and not sck[i - 1] and moved is not None:
            setup = min(setup or (i - moved, i), (i - moved, i))
    return setup, high


def setup_time(b, what):
    """The MISO rules on a finished run. It moved only while SCK was low.
    -> (clocks, where): the shortest time a bit was on MISO before the rising
    edge that read it, and which bit that was."""
    setup, high = miso_times(b.ctl.sck, b.miso)
    assert not high, f"{what}: MISO changed while SCK was high, at clock {high[0]}"
    assert setup, f"{what}: MISO never changed before a rising SCK edge"
    clocks, edge = setup
    f, k = next((f, rises.index(edge)) for f, rises in enumerate(b.ctl.rises) if edge in rises)
    return clocks, f"frame {f + 1}, byte {k // 8 + 1}, bit {k % 8 + 1} of 8 ({what})"


def assert_margin(clocks, where, event="MISO changed {} clocks before the rising SCK edge that read it"):
    for clock_hz in (50e6, 60e6):
        ns = clocks * 1e9 / clock_hz
        assert ns >= MARGIN_NS - 1e-6, (
            f"{event.format(clocks)}, {ns:.0f} ns at"
            f" {clock_hz / 1e6:.0f} MHz. The brief asks for {MARGIN_NS} ns. Seen at {where}")


def test_program_header():
    prog = load("spi_target")[1]
    assert [prog.pins.get(name) for name in ("CS", "SCK", "MOSI", "MISO")] == [2, 3, 4, 5]
    assert len(prog.words) <= 32


def test_bytes_both_ways_in_one_frame():
    """A burst of as many bytes each way as a FIFO holds, in one frame, at 1 MHz
    and at the half period from the table. Nobody pushes or pops while it
    runs: the TX FIFO is full when the engine starts, the bytes that come in
    just fit the RX FIFO, which is full at the end, and nothing is dropped.
    Checked at the host side, at the controller and on the wires by the
    decoder."""
    for half in (FLOOR, table("HALF_PERIOD")):
        b = Bench(half, tx=BURST_BACK)
        assert b.e.status() & isa.ST_TX_FULL, f"half period {half}: the TX FIFO is not full at the start"
        b.frame(BURST_SENT).rest()
        st = b.e.status()
        assert list(b.e.rx) == BURST_SENT, f"half period {half}: received {list(b.e.rx)}"
        assert st & isa.ST_RX_FULL and st & isa.ST_TX_EMPTY and not st & isa.ST_RX_OVF, f"half period {half}: status {st:#04x}"
        assert b.read() == [BURST_BACK], f"half period {half}: the controller read {b.read()}"
        assert b.decoded() == [(BURST_SENT, BURST_BACK)]


def test_bytes_keep_their_order_across_frames():
    """A frame of one byte, a frame of two with a gap between them, a frame of
    one. The program counts bytes, so the four queued bytes go out in order
    whatever the frames are, and the four received ones reach the host."""
    b = Bench(FLOOR, tx=BACK, pop=True).frame(SENT[:1]).frame(SENT[1:3], gap=77).frame(SENT[3:]).rest()
    assert b.host.rx == SENT
    assert not b.e.status() & isa.ST_RX_OVF
    assert b.read() == [BACK[:1], BACK[1:3], BACK[3:]]
    assert b.decoded() == [(SENT[:1], BACK[:1]), (SENT[1:3], BACK[1:3]), (SENT[3:], BACK[3:])]


def test_miso_timing_at_the_claimed_speed():
    """The half period from the table, with no gap between bytes, as one frame of
    four bytes and as two frames of two. Every byte is right both ways, MISO
    moves only while SCK is low, and every bit is on MISO at least 50 ns before
    the rising edge that reads it, at 50 MHz and at 60 MHz. Two of the three
    data sets change MISO on every bit, the first bit of each byte included.
    A tick of several clocks can meet the bus edges in that many ways, and one
    of them can be kinder than the rest. So every case runs once for each,
    with the frames one clock later every time, and the worst time counts."""
    half = table("HALF_PERIOD")
    assert half <= FLOOR, (
        f"a half period of {half} clocks is a {25e3 / half:.0f} kHz SCK at 50 MHz:"
        f" the brief asks for 1 MHz or faster, so {FLOOR} clocks or fewer")
    ticks = max(Bench(half).e.clkdiv, 1)                 # clocks in one tick of the program
    found = []
    for back in ([0xAA] * 4, [0x55] * 4, BACK):
        for size in (4, 2):
            for shift in range(ticks):
                b = Bench(half, tx=back)
                b.ctl.idle(shift)                        # the tick grid is set at the start: the bus moves against it
                for n in range(0, 4, size):
                    b.frame(SENT[n:n + size])
                b.rest()
                what = f"half period {half}, frames of {size}, MISO bytes {bytes(back).hex(' ')}"
                if ticks > 1:
                    what += f", bus shifted by {shift} of the tick's {ticks} clocks"
                got, want = b.read(), [back[n:n + size] for n in range(0, 4, size)]
                assert list(b.e.rx) == SENT, f"{what}: received {list(b.e.rx)}, not {SENT}"
                assert got == want, f"{what}: the controller read {got}, not {want}"
                found.append(setup_time(b, what))        # so this is the timing of a correct transfer
    assert_margin(*min(found))


def test_mosi_margin_at_the_claimed_speed():
    """The margin rule on the input side, at the half period from the table and
    with no gap between bytes. The controller holds each MOSI bit only until
    50 ns before SCK falls and drives the opposite level from there to the
    edge, so a program that reads MOSI inside those 50 ns gets every bit
    wrong. When that happens the frame is tried again with MOSI still for
    longer, to say how late the read is. A tick of several clocks is tried at
    every alignment, as in the MISO test."""
    half = table("HALF_PERIOD")
    ticks = max(Bench(half).e.clkdiv, 1)                 # clocks in one tick of the program

    def received(shift, early):
        b = Bench(half, tx=BACK)
        b.ctl.idle(shift)                                # as in the MISO test: the bus moves against the tick grid
        return list(b.frame(SENT, early=early).rest().e.rx)

    found = []
    for shift in range(ticks):
        where = f"half period {half}"
        if ticks > 1:
            where += f", bus shifted by {shift} of the tick's {ticks} clocks"
        tries = range(min(MARGIN_CLOCKS, half - 1), -1, -1)          # the margin first, then less of it
        kept = next((early for early in tries if received(shift, early) == SENT), None)
        assert kept is not None, (
            f"{where}: received {received(shift, 0)}, not {SENT}, with MOSI still until SCK falls")
        found.append((kept, where))
    assert_margin(*min(found), event="MOSI was read {} clocks before the falling SCK edge that moves it on")


def test_a_clock_that_pauses():
    """The controller owns the clock. Here it runs at the claimed half period
    but stretches some lows and some highs, by one clock up to 5000 (100 us),
    and leaves a gap before each byte. The bytes and the MISO rules stay the
    same: the program follows the edges, it does not count time."""
    half = table("HALF_PERIOD")
    low, high = [0, 1, 0, 2, 5000, 0, 3, 40], [1, 0, 5000, 0, 7, 2, 0, 90]
    b = Bench(half, tx=BACK).frame(
        SENT, gap=3, extra=lambda k: (low[(k + k // 8) % 8], high[(3 * k + k // 8) % 8])).rest()
    assert list(b.e.rx) == SENT
    assert b.read() == [BACK] and b.decoded() == [(SENT, BACK)]
    assert_margin(*setup_time(b, f"half period {half} with pauses"))


def test_empty_tx_fifo_sends_the_filler():
    """Nothing is queued, so every slot carries the filler byte, and the bytes
    that come in are still received. Three bytes pushed while the bus is idle
    then go out in order in the next frame. The program may already have
    taken the filler for that frame's first slot: a byte pushed into an empty
    FIFO goes out in the next slot or the one after."""
    fill = table("FILL")
    b = Bench(FLOOR, pop=True).frame(SENT[:3]).rest()
    assert b.read() == [[fill] * 3]
    assert b.host.rx == SENT[:3]
    b.host.send(*BACK[:3])
    b.rest()
    assert not b.host.tx                             # the host has pushed all three
    b.frame(SENT).rest()
    assert b.read()[1] in ([fill, *BACK[:3]], [*BACK[:3], fill])
    assert b.host.rx == SENT[:3] + SENT


def test_full_rx_fifo_drops_bytes_and_stays_in_step():
    """Two bytes more than the RX FIFO holds arrive in one frame and nobody
    pops. The first ones are kept until the FIFO is full, the last two are
    dropped with RX_OVF set, and the program does not wait: the transmit side
    keeps going, and when the host has emptied the FIFO the next frame is
    received whole."""
    fill = table("FILL")
    b = Bench(FLOOR, tx=BURST_BACK).frame([*BURST_SENT, 0x77, 0x88]).rest()
    assert list(b.e.rx) == BURST_SENT                # as many as the FIFO holds
    assert b.e.status() & isa.ST_RX_OVF and b.e.status() & isa.ST_RX_FULL
    assert b.read() == [[*BURST_BACK, fill, fill]]
    b.host.pop = True
    b.rest()
    assert b.host.rx == BURST_SENT
    b.frame([0x5A, 0xA3]).rest()
    assert b.host.rx == [*BURST_SENT, 0x5A, 0xA3]
    assert b.read()[1] == [fill, fill]


def test_start_in_the_middle_of_a_frame():
    """The host starts the engine five bits into a three-byte frame. The program
    takes no part in that frame: nothing from it reaches the RX FIFO and none
    of the queued bytes is spent on it. The next frame is right from its first
    bit, both ways."""
    b = Bench(FLOOR, tx=BACK, run=False).frame([0xFF, 0x00, 0xA5]).frame(SENT)
    b.play(b.ctl.rises[0][5])                        # CS low, five bits gone, SCK low
    b.e.host_cfg(CTRL, isa.CTRL_RUN)
    b.rest()
    assert list(b.e.rx) == SENT
    assert b.read()[1] == BACK
    assert b.decoded()[1] == (SENT, BACK)


def test_takes_no_byte_before_cs_falls():
    """The first byte is taken when CS falls and not at the start, so one that
    the host pushes in between still goes out first."""
    b = Bench(FLOOR)
    assert b.e.push(BACK[0])
    b.play()
    assert list(b.e.tx) == BACK[:1]
    b.ctl.idle(200)
    b.frame(SENT[:2]).rest()
    assert b.read()[0] == [BACK[0], FILL]


def test_clr_after_a_frame_cut_off_mid_byte():
    """A frame ends three bits into its second byte. The first byte is received.
    The program is now out of step, which the brief allows, and the way out is
    the host's: CLR and RUN. After that the next frame is right from its first
    bit, both ways."""
    b = Bench(FLOOR, tx=BACK, pop=True).frame(SENT[:2], bits=11).rest()
    assert b.host.rx == SENT[:1]
    b.restart(BACK).frame(SENT).rest()
    assert b.host.rx == SENT[:1] + SENT
    assert b.read()[1] == BACK


def test_long_transfer_at_the_host_port_rate():
    """64 bytes each way in one frame at 1 MHz. A byte takes 400 clocks on the
    bus and the port needs 392 to push one byte and pop one, so the host just
    keeps up: with the TX FIFO full at the start, no filler goes out and no
    byte is dropped."""
    sent = [(37 * k + 11) & 0xFF for k in range(64)]
    back = [(101 * k + 7) & 0xFF for k in range(64)]
    b = Bench(FLOOR, tx=back[:isa.FIFO_DEPTH], pop=True).frame(sent)
    b.host.send(*back[isa.FIFO_DEPTH:])
    b.rest()
    assert b.host.rx == sent
    assert not b.e.status() & isa.ST_RX_OVF
    assert b.read() == [back]
    assert b.decoded() == [(sent, back)]
