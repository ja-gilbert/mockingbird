"""mockingbird/swd.py checked on waveforms built by hand, with no model and no
program: the decoder, the debug port, the wire and the measuring function.
Written by Claude (docs/ai-use.md).

The waveforms are written out in this file from the packet table of
docs/swd-brief.md: who drives SWDIO before which rising edge of SWCLK, and
with what. The decoder reads waveforms that hold both sides, so it is checked
without the debug port. The debug port gets the host's side only, and what it
puts on the wire has to be the table's waveform, clock for clock. Then each
wrong thing the two have to catch: a cycle short, a cycle too many, a host
that drives in the turnaround, a bad request, a first packet that is not
DPIDR, a line reset of 49 cycles, a write with no edge behind it."""
import pytest

from mockingbird import swd
from mockingbird.swd import AP, DP, FAULT, NOBODY, OK, WAIT, Error, Idle, JtagToSwd, LineReset, Packet

ID = 0x4C013477                                  # the DPIDR of the brief's session: an odd number of ones
R_DPIDR, W_ABORT, R_CTRL, W_CTRL, W_SELECT, R_RDBUFF = 0xA5, 0x81, 0x8D, 0xA9, 0xB1, 0xBD    # the brief's requests


def bits(value, n=8):
    return [value >> i & 1 for i in range(n)]


class Wave:
    """Samples per clock, made one SWCLK cycle at a time: SWCLK low for lo
    clocks, then high for hi. The host's level, or None when it does not
    drive, holds for the whole cycle, so it changes when SWCLK falls. The
    target's levels are kept apart as (cycle, level): from just after the
    rising edge of that cycle it drives this level, None for letting go."""

    def __init__(self, lo=6, hi=6):
        self.lo, self.hi = lo, hi
        self.swclk, self.host, self.target, self.n = [0] * 4, [1] * 4, [], 0

    def add(self, host, target=()):
        """These cycles for the host, and a target that starts counting at the first of them."""
        self.target += [(self.n + edge, level) for edge, level in target]
        for level in host:
            self.swclk += [0] * self.lo + [1] * self.hi
            self.host += [level] * (self.lo + self.hi)
        self.n += len(host)
        return self

    def raw(self, *data):
        return self.add([b for byte in data for b in bits(byte)])

    def reset(self, cycles=56, low=8):
        return self.add([1] * cycles + [0] * low)

    def line(self, delay=0):
        """SWDIO with the table's target on it, each of its levels delay clocks after its edge."""
        up, n = swd.rises(self.swclk), len(self.swclk)
        at = [(up[cycle] + delay, level) for cycle, level in self.target] + [(n, None)]
        drive = [None] * n
        for (t, level), (end, _) in zip(at, at[1:]):
            drive[t:end] = [level] * (end - t)
        return [h if h is not None else 1 if d is None else d for h, d in zip(self.host, drive)]

    def through(self, port):
        """The host's side alone, on a wire with this debug port. -> the Wire"""
        wire = swd.Wire(port)
        for clk, level in zip(self.swclk, self.host):
            wire.clock(clk, level or 0, level is not None)
        return wire


# The three packets of the brief's table: the host's cycles, and the target's levels by edge.

def read_ok(req, value, edges=46):
    return bits(req) + [None] * (edges - 8), list(enumerate([1, 0, 0] + bits(value, 32) + [swd.parity(value), None], 8))


def write_ok(req, value, par=None, turn=1):
    par = swd.parity(value) if par is None else par
    return bits(req) + [None] * (4 + turn) + bits(value, 32) + [par], list(enumerate([1, 0, 0, None], 8))


def refused(req, ack, edges=13):
    return bits(req) + [None] * (edges - 8), list(enumerate(bits(ack, 3) + [None], 8)) if ack != NOBODY else []


def session(w=None):
    """A line reset, DPIDR, a write and a read of CTRL/STAT back to back, a WAIT, a FAULT and
    a request nobody answers, two idle cycles. -> (the wave, the answers to script, what is on the wires)"""
    w = (w or Wave()).reset()
    w.add(*read_ok(R_DPIDR, ID)).add(*write_ok(W_CTRL, 0x50000000)).add(*read_ok(R_CTRL, 0xF0000000))
    w.add(*refused(R_CTRL, WAIT)).add(*refused(W_SELECT, FAULT)).add(*refused(R_RDBUFF, NOBODY)).add([0, 0])
    wires = [LineReset(56), Idle(8), Packet(DP, 1, 0x0, OK, ID, True), Packet(DP, 0, 0x4, OK, 0x50000000, True),
             Packet(DP, 1, 0x4, OK, 0xF0000000, True), Packet(DP, 1, 0x4, WAIT), Packet(DP, 0, 0x8, FAULT),
             Packet(DP, 1, 0xC, NOBODY), Idle(2)]
    return w, [None, None, None, WAIT, FAULT, NOBODY], wires


def packets(items):
    return [i for i in items if isinstance(i, Packet)]


def errors(items):
    return [i for i in items if isinstance(i, Error)]


# ---- the host's bytes

def test_host_bytes_are_the_briefs():
    assert [swd.request(DP, 1, 0x0), swd.request(DP, 0, 0x0), swd.request(DP, 1, 0x4), swd.request(DP, 0, 0x4),
            swd.request(DP, 0, 0x8), swd.request(DP, 1, 0xC)] == [R_DPIDR, W_ABORT, R_CTRL, W_CTRL, W_SELECT, R_RDBUFF]
    assert swd.LINE_RESET == [7, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00, 0]
    assert swd.read(R_DPIDR, 0x11) == [0, 0xA5, 0x11]
    assert swd.write(W_CTRL, 0x50000000, 0x22) == [0, 0xA9, 0x22, 0x00, 0x00, 0x00, 0x50, 0x00, 0]
    assert swd.write(W_CTRL, 0x00000001, 0x22) == [0, 0xA9, 0x22, 0x01, 0x00, 0x00, 0x00, 0x01, 0]
    assert swd.popped(OK, ID) == [0x20, 0x77, 0x34, 0x01, 0x4C, 0x80]
    assert swd.popped(OK, 0xF0000000) == [0x20, 0x00, 0x00, 0x00, 0xF0, 0x00]
    assert [swd.popped(a) for a in (WAIT, FAULT, NOBODY)] == [[0x40], [0x80], [0xE0]]


# ---- the decoder, on waveforms with both sides written out

@pytest.mark.parametrize("delay", [0, 1, 5, 11])
def test_decoder_reads_the_table(delay):
    w, _, wires = session()
    got = swd.decode(w.swclk, w.line(delay))
    assert got == wires, swd.show(got)
    up = swd.rises(w.swclk)
    assert [i.clock for i in got] == [up[n] for n in (0, 56, 64, 110, 156, 202, 215, 228, 241)]    # the first edge of each


def test_decoder_reads_jtag_to_swd():
    w = Wave().raw(*swd.JTAG_TO_SWD[1:-1]).add(*read_ok(R_DPIDR, ID)).add([0])
    assert swd.decode(w.swclk, w.line()) == [LineReset(56), JtagToSwd(), LineReset(56), Idle(8),
                                             Packet(DP, 1, 0x0, OK, ID, True), Idle(1)]


def test_decoder_reports_the_parity_of_the_data():
    w = Wave().reset().add(*read_ok(R_DPIDR, ID)).add(*write_ok(W_CTRL, 0x50000001, par=0)).add([0])
    w.target[35] = (w.target[35][0], 1 - w.target[35][1])                # the read's parity bit, turned over
    assert packets(swd.decode(w.swclk, w.line())) == [Packet(DP, 1, 0x0, OK, ID, False),
                                                      Packet(DP, 0, 0x4, OK, 0x50000001, False)]


def test_decoder_counts_a_read_one_edge_short():
    """45 edges, the slip of the planning session's first program, then the next request at once. The
    decoder takes the next start bit for the turnaround and what follows is no request."""
    w = Wave().reset().add(*read_ok(R_DPIDR, ID, edges=45)).add(*read_ok(R_DPIDR, ID)).add([0])
    got = swd.decode(w.swclk, w.line())
    assert got[:3] == [LineReset(56), Idle(8), Packet(DP, 1, 0x0, OK, ID, True)] and isinstance(got[3], Idle)
    assert len(errors(got)) == 1 and "wrong parity, stop or park" in errors(got)[0].what
    w = Wave().reset().add(*read_ok(R_DPIDR, ID, edges=45))              # and with nothing after it
    assert swd.decode(w.swclk, w.line())[2] == Error("the trace ends 45 rising edges into a read that got OK, which has 46")


def test_decoder_counts_a_read_one_edge_long():
    """47 edges. With the line low in the extra cycle it is an idle cycle that the commands did not
    ask for. With the line let go it is a start bit."""
    host, target = read_ok(R_DPIDR, ID, edges=46)
    w = Wave().reset().add(host + [0], target).add(*read_ok(R_DPIDR, ID)).add([0])
    assert swd.decode(w.swclk, w.line())[2:] == [Packet(DP, 1, 0x0, OK, ID, True), Idle(1),
                                                 Packet(DP, 1, 0x0, OK, ID, True), Idle(1)]
    w = Wave().reset().add(*read_ok(R_DPIDR, ID, edges=47)).add(*read_ok(R_DPIDR, ID)).add([0])
    assert errors(swd.decode(w.swclk, w.line()))


def test_decoder_counts_refused_packets_and_writes():
    for edges in (12, 14):                                               # a refused packet has 13
        w = Wave().reset().add(*refused(R_CTRL, WAIT, edges)).add(*read_ok(R_DPIDR, ID)).add([0])
        assert errors(swd.decode(w.swclk, w.line())), edges
    for turn in (0, 2):                                                  # one turnaround cycle before a write's data
        w = Wave().reset().add(*write_ok(W_CTRL, 0x50000000, turn=turn)).add(*read_ok(R_DPIDR, ID)).add([0])
        got = swd.decode(w.swclk, w.line())
        assert got[2:] != [Packet(DP, 0, 0x4, OK, 0x50000000, True), Packet(DP, 1, 0x0, OK, ID, True), Idle(1)], turn


def test_decoder_wants_an_edge_after_a_write():
    w = Wave().reset().add(*write_ok(W_CTRL, 0x50000000))
    got = swd.decode(w.swclk, w.line())
    assert got[2] == Packet(DP, 0, 0x4, OK, 0x50000000, True) and "never takes effect" in got[3].what
    w.add([0])
    assert swd.decode(w.swclk, w.line())[2:] == [Packet(DP, 0, 0x4, OK, 0x50000000, True), Idle(1)]


@pytest.mark.parametrize("req,what", [(R_DPIDR ^ 0x20, "parity"), (R_DPIDR | 0x40, "stop"), (R_DPIDR & 0x7F, "park")])
def test_decoder_refuses_a_bad_request(req, what):
    """Nothing is decoded after it until the next line reset. That one reads as 58 cycles: the
    read before it, which nobody decodes, ends with a parity bit of 1 and the pull-up."""
    w = Wave().reset().add(bits(req) + [0] * 5).add(*read_ok(R_DPIDR, ID)).reset().add(*read_ok(R_CTRL, 0)).add([0])
    got = swd.decode(w.swclk, w.line())
    assert got == [LineReset(56), Idle(8), Error(f"request 0x{req:02X} has a wrong parity, stop or park bit"),
                   LineReset(58), Idle(8), Packet(DP, 1, 0x4, OK, 0, True), Idle(1)], swd.show(got)


def test_decoder_other_errors():
    w = Wave().reset(cycles=49).add(*read_ok(R_DPIDR, ID))               # a line reset of 49 cycles
    assert swd.decode(w.swclk, w.line())[0] == Error("49 cycles with SWDIO high: not a request, and a line reset needs 50")
    w = Wave().reset(low=1).add(*read_ok(R_DPIDR, ID))                   # one idle cycle after a line reset
    assert "one idle cycle" in swd.decode(w.swclk, w.line())[2].what
    w = Wave().reset().add(bits(R_DPIDR) + [0] + [None] * 4)             # the host drives 0 through the turnaround
    assert "SWDIO is low in the turnaround" in swd.decode(w.swclk, w.line())[2].what
    w = Wave().reset().add(bits(R_DPIDR) + [None] * 5, [(8, 1), (9, 1), (10, 0), (11, None)])
    assert "acknowledge bits after request 0xA5 are 1 1 0" in swd.decode(w.swclk, w.line())[2].what


# ---- the debug port, given the host's side only

@pytest.mark.parametrize("delay", [0, 1, 5, 11])
def test_port_puts_the_table_on_the_wire(delay):
    """Clock for clock: the line, and the clocks in which the port drives. With a delay of 0 its
    first level is on the wire in the clock that first shows edge 8 high, and it lets go in the
    clock that first shows edge 44 (a read) or 11."""
    w, script, wires = session()
    port = swd.DebugPort(ID, delay)
    port.script = list(script)
    wire = w.through(port)
    assert wire.swdio == w.line(delay)
    up = swd.rises(w.swclk)
    spans = [(up[64 + 8], up[64 + 44]), (up[110 + 8], up[110 + 11]), (up[156 + 8], up[156 + 44]),
             (up[202 + 8], up[202 + 11]), (up[215 + 8], up[215 + 11])]
    assert wire.port == [any(a + delay <= t < b + delay for a, b in spans) for t in range(len(w.swclk))]
    assert port.packets == packets(wires) and port.errors == [] and wire.both == [] and port.loose_end() is None
    assert [p.clock for p in port.packets] == [up[n] for n in (64, 110, 156, 202, 215, 228)]
    assert swd.decode(wire.swclk, wire.swdio) == wires


def test_port_takes_the_level_of_the_clock_before_the_edge():
    """A host with no hold time at all: every level of its side moves in the clock that first shows
    SWCLK high, six clocks earlier than in the other tests. The port still reads the same session,
    and answers at the table's edges: a port that took the level of the edge's own clock would see
    every bit, and answer, one edge early."""
    w, script, wires = session()
    w.host = w.host[w.hi:] + w.host[-1:] * w.hi
    port = swd.DebugPort(ID)
    port.script = list(script)
    wire = w.through(port)
    assert port.packets == packets(wires) and port.errors == [] and wire.both == []
    assert wire.swdio == w.line()


def test_port_needs_jtag_to_swd_when_it_starts_in_jtag():
    alone = Wave().reset().add(*read_ok(R_DPIDR, ID)[:1]).add([0])
    port = swd.DebugPort(ID, start="jtag")
    assert not any(alone.through(port).port) and port.packets == []
    switched = Wave().raw(*swd.JTAG_TO_SWD[1:-1]).add(*read_ok(R_DPIDR, ID)[:1]).add([0])
    port = swd.DebugPort(ID, start="jtag")
    wire = switched.through(port)
    assert port.packets == [Packet(DP, 1, 0x0, OK, ID, True)] and port.errors == []
    assert swd.decode(wire.swclk, wire.swdio)[1] == JtagToSwd()


def answered(wave, port=None):
    """The wave through a port. -> (the port, the wire)"""
    port = port or swd.DebugPort(ID)
    return port, wave.through(port)


def test_port_catches_a_read_one_edge_short():
    """After 45 edges the next request comes one edge early for the port. It gets no answer."""
    w = Wave().reset().add(read_ok(R_DPIDR, ID, edges=45)[0]).add(read_ok(R_DPIDR, ID)[0]).add([0])
    port, _ = answered(w)
    assert len(port.packets) == 1 and len(port.errors) == 1 and "wrong parity, stop or park" in port.errors[0][0]


def test_port_catches_a_read_one_edge_long():
    w = Wave().reset().add(read_ok(R_DPIDR, ID, edges=47)[0]).add(read_ok(R_DPIDR, ID)[0]).add([0])
    port, _ = answered(w)
    assert len(port.packets) == 1 and len(port.errors) == 1


@pytest.mark.parametrize("delay", [0, 3])
def test_wire_catches_a_host_that_drives_in_the_turnaround(delay):
    """The host holds the park bit through the cycle of edge 8, and in a second run comes back
    in the cycle of edge 45 while the port still has its parity bit out."""
    host = read_ok(R_DPIDR, ID)[0]
    held = host[:8] + [1] + host[9:]
    port, wire = answered(Wave().reset().add(held).add([0]), swd.DebugPort(ID, delay))
    up = swd.rises(wire.swclk)
    assert wire.both == list(range(up[64 + 8] + delay, up[64 + 8] + 6))          # to the end of that cycle's high
    w = Wave().reset().add(host).add([0])
    up = swd.rises(w.swclk)
    for t in range(up[64 + 44], up[64 + 45] + 6):
        w.host[t] = 1                                                            # back as edge 44 rises
    port, wire = answered(w, swd.DebugPort(ID, 11))                              # and the port lets go 11 clocks later
    assert wire.both == list(range(up[64 + 44], up[64 + 44] + 11))


@pytest.mark.parametrize("req", [R_DPIDR ^ 0x20, R_DPIDR | 0x40, R_DPIDR & 0x7F])
def test_port_locks_out_after_a_bad_request(req):
    """Wrong parity, stop or park bit: no answer, and none to the good request after it. A line reset brings it back."""
    w = Wave().reset().add(bits(req) + [None] * 5).add(read_ok(R_DPIDR, ID)[0]).add([0])
    port, wire = answered(w)
    assert port.packets == [] and not any(wire.port) and [what for what, _ in port.errors] == [
        f"request 0x{req:02X} has a wrong parity, stop or park bit"]
    assert port.errors[0][1] == swd.rises(w.swclk)[64 + 7]                       # the clock of the park bit's edge
    port, wire = answered(w.reset().add(read_ok(R_DPIDR, ID)[0]).add([0]), swd.DebugPort(ID))
    assert port.packets == [Packet(DP, 1, 0x0, OK, ID, True)] and len(port.errors) == 1


def test_port_accepts_only_dpidr_after_a_line_reset():
    w = Wave().reset().add(read_ok(R_CTRL, 0)[0]).add(read_ok(R_DPIDR, ID)[0]).add([0])
    port, wire = answered(w)
    assert port.packets == [] and not any(wire.port) and "only a read of DPIDR" in port.errors[0][0]
    w = Wave().reset().add(read_ok(R_DPIDR, ID)[0]).add(read_ok(R_CTRL, 0)[0]).add([0])    # after DPIDR it is fine
    port, _ = answered(w)
    assert port.packets == [Packet(DP, 1, 0x0, OK, ID, True), Packet(DP, 1, 0x4, OK, 0, True)] and port.errors == []


def test_port_wants_a_whole_line_reset():
    for cycles, low, what in ((49, 8, "49 cycles with SWDIO high"), (56, 1, "one idle cycle after a line reset")):
        port, wire = answered(Wave().reset(cycles, low).add(read_ok(R_DPIDR, ID)[0]).add([0]))
        assert port.packets == [] and not any(wire.port) and what in port.errors[0][0], cycles
    port, _ = answered(Wave().reset(50, 2).add(read_ok(R_DPIDR, ID)[0]).add([0]))          # the least that will do
    assert len(port.packets) == 1 and port.errors == []


def test_port_takes_a_line_reset_between_packets_without_an_error():
    w = Wave().reset().add(read_ok(R_DPIDR, ID)[0]).reset().add(read_ok(R_DPIDR, ID)[0]).add([0])
    port, _ = answered(w)
    assert len(port.packets) == 2 and port.errors == []


def test_port_comes_back_from_a_packet_that_was_cut_off():
    """The host stops in the middle of a read, as after a CLR, and sends ones. The port ends its
    packet first, so the line reset has to outlast it: 120 cycles do."""
    cut = read_ok(R_DPIDR, ID)[0][:30]
    port, wire = answered(Wave().reset().add(cut).reset(120).add(read_ok(R_DPIDR, ID)[0]).add([0]))
    assert port.packets[-1] == Packet(DP, 1, 0x0, OK, ID, True) and port.packets[-1].clock == swd.rises(wire.swclk)[64 + 30 + 128]
    assert wire.both and port.errors == []


def test_a_write_takes_effect_at_the_edge_after_its_parity_bit():
    w = Wave().reset().add(read_ok(R_DPIDR, ID)[0]).add(write_ok(W_CTRL, 0x50000000)[0])
    port, _ = answered(w)
    assert port.ctrl == 0 and "no rising edge after its parity bit" in str(port.loose_end())
    port, _ = answered(w.add([0]))
    assert port.ctrl == 0x50000000 and port.loose_end() is None
    port, _ = answered(Wave().reset().add(read_ok(R_DPIDR, ID)[0][:20]))
    assert port.loose_end() == "the debug port is 20 rising edges into a packet" and port.edge == 19


def run(port, *steps):
    """Packets back to back for a port that has had its line reset and DPIDR: ("r", req),
    ("w", req, value), ("w", req, value, parity), or ("x", req) where the host expects to be
    refused and sends 13 edges. -> the new entries of its log"""
    w = Wave() if port.packets else Wave().reset().add(read_ok(R_DPIDR, ID)[0])
    for kind, req, *rest in steps:
        w.add({"r": read_ok, "w": write_ok, "x": refused}[kind](req, *rest or [0])[0])
    before = len(port.packets) + (0 if port.packets else 1)
    w.add([0]).through(port)
    return port.packets[before:]


def test_registers():
    port = swd.DebugPort(ID)
    got = run(port, ("w", W_CTRL, 0x50000000), ("r", R_CTRL), ("w", W_SELECT, 0x000000F0), ("r", 0x8D))
    assert [p.data for p in got] == [0x50000000, 0xF0000000, 0x000000F0, 0xF0000000] and port.select == 0xF0
    ap = [swd.request(AP, rnw, addr) for rnw in (0, 1) for addr in (0x0, 0x4, 0xC)]
    got = run(port, ("w", ap[0], 0x11111111), ("w", ap[1], 0x22222222), ("w", ap[2], 0x80000001),
              ("r", ap[3]), ("r", ap[4]), ("r", ap[5]), ("r", R_RDBUFF), ("r", R_RDBUFF))
    assert [p.data for p in got[3:]] == [0, 0x11111111, 0x22222222, 0x80000001, 0x80000001]       # posted: one behind
    got = run(port, ("w", W_SELECT, 0), ("r", ap[3]), ("r", R_RDBUFF))                             # another SELECT, other registers
    assert got[2].data == 0 and port.errors == []


def test_a_write_with_a_wrong_parity_bit():
    """Not performed, WDATAERR set, FAULT to everything but DPIDR, CTRL/STAT and ABORT, until ABORT clears it."""
    port = swd.DebugPort(ID)
    w_ap, r_ap = swd.request(AP, 0, 0x4), swd.request(AP, 1, 0x4)
    got = run(port, ("w", w_ap, 0x12345678), ("w", w_ap, 0xFFFFFFFF, 1), ("x", r_ap), ("x", W_SELECT), ("x", R_RDBUFF),
              ("r", R_DPIDR), ("r", R_CTRL), ("w", W_ABORT, 0x08), ("r", R_CTRL), ("r", r_ap), ("r", R_RDBUFF))
    assert [p.ack for p in got] == [OK, OK, FAULT, FAULT, FAULT, OK, OK, OK, OK, OK, OK]
    assert got[1] == Packet(AP, 0, 0x4, OK, 0xFFFFFFFF, False)
    assert [p.data for p in got[5:]] == [ID, 0x80, 0x08, 0, 0, 0x12345678] and port.select == 0 and port.errors == []


def test_readok_is_the_answer_to_the_last_access_port_or_rdbuff_read():
    """CTRL/STAT bit 6, Arm's rule for a serial-wire debug port: 1 when the answer to the last access
    port read or RDBUFF read was OK, 0 when it was not. Writes, other reads and a request nobody
    answers leave it as it is."""
    port = swd.DebugPort(ID)
    w_ap, r_ap = swd.request(AP, 0, 0x4), swd.request(AP, 1, 0x4)

    def ctrl(*steps, script=()):
        port.script = list(script)
        return run(port, *steps, ("r", R_CTRL))[-1].data
    assert ctrl() == 0 and ctrl(("w", w_ap, 5), ("r", R_DPIDR)) == 0
    assert ctrl(("r", r_ap)) == 0x40
    assert ctrl(("w", W_CTRL, 0x50000000), ("r", R_DPIDR), ("w", w_ap, 1)) == 0xF0000040
    assert ctrl(("x", W_SELECT), ("x", r_ap), script=[WAIT, NOBODY]) == 0xF0000040
    assert ctrl(("x", r_ap), script=[WAIT]) == 0xF0000000
    assert ctrl(("r", R_RDBUFF)) == 0xF0000040
    assert ctrl(("x", R_RDBUFF), script=[FAULT]) == 0xF0000000 and port.errors == []


def test_readok_goes_when_a_sticky_flag_refuses_the_read():
    port = swd.DebugPort(ID)
    w_ap, r_ap = swd.request(AP, 0, 0x4), swd.request(AP, 1, 0x4)
    got = run(port, ("r", r_ap), ("r", R_CTRL), ("w", w_ap, 0xFFFFFFFF, 1), ("r", R_CTRL), ("x", r_ap), ("r", R_CTRL),
              ("w", W_ABORT, 0x08), ("r", R_CTRL), ("r", R_RDBUFF), ("r", R_CTRL))
    assert [p.data for p in got if p.addr == 0x4 and not p.apndp] == [0x40, 0xC0, 0x80, 0x00, 0x40] and port.errors == []


def test_script_and_unsupported_things():
    port = swd.DebugPort(ID)
    run(port)
    port.script = [WAIT, None, FAULT, NOBODY]
    got = run(port, ("x", W_CTRL), ("w", W_CTRL, 0x10000000), ("x", R_CTRL), ("x", R_CTRL), ("r", R_CTRL))
    assert [p.ack for p in got] == [WAIT, OK, FAULT, NOBODY, OK] and got[4].data == 0x30000000 and port.errors == []
    run(port, ("w", W_CTRL, 0x50000001))
    assert [what for what, _ in port.errors] == ["ORUNDETECT was set: overrun detection is not supported"]
    run(port, ("w", swd.request(DP, 0, 0xC), 0))
    assert port.errors[1][0] == "a write to TARGETSEL: multi-drop is not supported"


# ---- the measuring function

def measured_read(release=7, regain=25, look=4, delay=3):
    """One read of DPIDR with SWCLK low for 20 clocks and high for 10, then two idle cycles. The
    host lets go release clocks before edge 8, drives again regain clocks after edge 44, and takes
    each of the target's 36 bits in the clock that ends look - 1 clocks before the bit's own edge.
    -> swclk, swdio, chip, sent, taken, the rising edges"""
    w = Wave(20, 10).add(*read_ok(R_DPIDR, ID)).add([0, 0])
    up = swd.rises(w.swclk)
    for t in range(up[7] + 10, up[8] - release):
        w.host[t] = 1                                                    # still the park bit
    for t in range(up[8] - release, up[7] + 10):
        w.host[t] = None                                                 # or gone while SWCLK is still high
    for t in range(up[44] + regain, up[45] + 10):
        w.host[t] = 1                                                    # back, with the level it had
    sent = [[up[n] - 20 for n in range(8)], [up[n] - 20 for n in (46, 47)]]      # each bit is on the pad as SWCLK falls
    look = [up[n] - look for n in range(9, 45)]
    taken = [look[:3], *(look[3 + k:11 + k] for k in range(0, 32, 8)), look[35:]]
    return w.swclk, w.line(delay), [h is not None for h in w.host], sent, taken, up


def test_measure_finds_the_times_and_where():
    swclk, swdio, chip, sent, taken, up = measured_read()
    got = swd.measure(swclk, swdio, chip, sent, taken)
    assert {name: clocks for name, (clocks, _) in got.items()} == dict(
        high=10, low=20, setup=20, hold=10, release=7, regain=25, sample_after=27, sample_before=3,
        period_sent=30, period_read=30)
    assert got["release"][1] == up[8] - 7 and got["regain"][1] == up[44] + 25
    assert got["setup"][1] == up[1] and got["hold"][1] == up[0]         # bit 0 moves to bit 1 as SWCLK falls
    assert got["sample_after"][1] == up[9] - 4 == got["sample_before"][1]


def test_measure_follows_each_time():
    def one(name, **how):
        return swd.measure(*measured_read(**how)[:5])[name][0]
    assert [one("release", release=k) for k in (3, 1, 0)] == [3, 1, 0]
    assert one("release", release=-2) == -2                              # still driving two clocks after edge 8
    assert [one("regain", regain=k) for k in (23, 10, 0, -3)] == [23, 10, 0, -3]
    assert [one("sample_before", look=k) for k in (3, 2, 1)] == [2, 1, 0]
    assert [one("sample_after", look=k) for k in (3, 2, 1)] == [28, 29, 30]
    assert one("sample_after", look=0) == 1                              # taken in the clock of its own edge: after it
    assert [one("hold", release=k) for k in (28, 30)] == [2, 0]          # letting go two clocks after edge 7 rises, and as it rises


def test_measure_periods_are_inside_a_byte():
    """SWCLK stays high for 100 clocks more after one edge. Between edge 20 and 21, two bits of
    the second data byte, that is a period. Between edge 19 and 20, two bytes, it is a wait."""
    swclk, swdio, chip, sent, taken, up = measured_read()

    def stretched(at):
        longer = [levels[:at] + [levels[at]] * 100 + levels[at:] for levels in (swclk, swdio, chip)]
        later = [[[t + 100 if t >= at else t for t in byte] for byte in group] for group in (sent, taken)]
        return swd.measure(*longer, *later)

    assert stretched(up[20])["period_read"] == (130, up[20]) and stretched(up[20])["period_sent"][0] == 30
    assert stretched(up[19])["period_read"][0] == 30
    assert stretched(up[3])["period_sent"] == (130, up[3])
