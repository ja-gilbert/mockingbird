"""Tests of the host driver, mockingbird/host.py, against the fake bridge of
tests/bridge_model.py: the driver's bytes go through a serial port object to
the reference model of the chip, with no simulator. Written by Claude Code;
see docs/ai-use.md."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge_model import BridgePort, Misuse
from mockingbird import asm, isa, uart
from mockingbird.host import Host, HostError, SerialLink

PROGS = Path(__file__).resolve().parents[1] / "programs"
STATUS = isa.host_frame(isa.CMD_STATUS, 0, 0, 0)
IDLE = (isa.HOST_ID, isa.ST_TX_EMPTY, 0)        # 4D 10 00: what an engine answers after a reset


def prog(name):
    return asm.assemble((PROGS / f"{name}.s").read_text())


def session(**kw):
    """-> (the fake port, a Host on it after its reset)"""
    port = BridgePort(**kw)
    host = Host(SerialLink(port, sleep=port.sleep))
    host.reset()
    return port, host


class Line:
    """A device for BridgePort.attach: a line that idles high into one chip
    input and plays the samples given to play(), one per clock."""

    def __init__(self, pin):
        self.pin, self.samples = pin, iter(())

    def play(self, samples):
        self.samples = iter(samples)

    def __call__(self, chip):
        chip.set_input(self.pin, next(self.samples, 1))


class Canned:
    """A port that answers every command with the same bytes."""

    def __init__(self, reply):
        self.reply, self.buf = reply, b""

    def write(self, data):
        self.buf += self.reply * (len(data) // 3)

    def read(self, n):
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send_break(self, seconds):
        pass

    def reset_input_buffer(self):
        self.buf = b""


# ---- reset, identify, and links that answer wrong

def test_reset_sends_one_break_and_finds_four_idle_engines():
    port, host = session()
    assert port.breaks == 1
    assert [host.xfer(isa.CMD_STATUS, eng) for eng in range(4)] == [IDLE] * 4
    with pytest.raises(HostError, match="engines 0 to 3"):
        host.status(4)


def test_the_bytes_on_the_line_are_the_briefs_examples():
    port, host = session()
    assert host.xfer(isa.CMD_STATUS) == IDLE and port.written[-1] == bytes.fromhex("000000")
    host.cfg("PTR", 0)
    assert port.written[-1] == bytes.fromhex("450000")
    assert host.push(0x55) and port.written[-1] == bytes.fromhex("600055")
    assert host.status() == 0, "TX FIFO holds the byte, engine stopped"


def test_reset_recovers_from_a_half_command_stale_replies_and_a_running_engine():
    port = BridgePort(stray=b"\x60")            # an earlier session died after one byte of a PUSH
    host = Host(SerialLink(port, sleep=port.sleep))
    host.reset()
    assert port.breaks == 1 and host.status() == isa.ST_TX_EMPTY
    host.start(1)
    port.write(bytes.fromhex("600001"))         # two commands whose replies nobody reads:
    port.write(bytes.fromhex("000000"))         # 4D 10 00 and 4D 00 00 wait at the PC
    port.sleep(0.001)
    host.reset()
    assert port.breaks == 2
    assert [host.status(eng) for eng in range(4)] == [isa.ST_TX_EMPTY] * 4


@pytest.mark.parametrize("reply, said", [
    ("", "answered 0 of 3 bytes"),                              # no bitstream, wrong port, sw[0] up
    ("4D10", "answered 2 of 3 bytes"),
    ("260800", "answered 26 08 00: the first byte must be the chip's ID, 4D"),
    ("4D1400", "engine 0 answered 4D 14 00 where 4D 10 00 belongs"),
])
def test_a_link_that_answers_wrong_raises_with_what_to_check(reply, said):
    host = Host(SerialLink(Canned(bytes.fromhex(reply)), sleep=lambda seconds: None))
    with pytest.raises(HostError) as e:
        host.reset()
    assert said in str(e.value) and "sw[0] and sw[3] down" in str(e.value)


def test_the_fake_refuses_what_the_brief_does_not_promise():
    port = BridgePort()
    with pytest.raises(Misuse, match="whole commands"):
        port.write(bytes(2))
    with pytest.raises(Misuse, match="65 commands"):
        port.write(bytes(3 * 65))
    port.write(bytes(3 * 64))
    with pytest.raises(Misuse, match="65 commands"):
        port.write(bytes(3))                    # the 64 are still on their way
    with pytest.raises(Misuse, match="1 ms"):
        port.send_break(0.0005)
    port.send_break(0.001)
    with pytest.raises(Misuse, match="100 us"):
        port.write(bytes(3))


def test_a_long_batch_is_cut_into_windows_of_64():
    port, host = session()
    before = len(port.written)
    assert host.link.frames([STATUS] * 150) == [IDLE] * 150
    assert [len(w) // 3 for w in port.written[before:]] == [64, 64, 22]
    assert port.most_in_flight == 64


# ---- programs

def test_load_and_run_uart_tx_bytes_decode_from_the_pin():
    port, host = session()
    tx = prog("uart_tx")
    host.load(tx, 2, CLKDIV=4)                  # 32 clocks a bit: the engine empties the FIFO faster than pushes come
    e = port.chip.engines[2]
    assert e.mem[:len(tx.words)] == tx.words and (e.clkdiv, e.out_right) == (4, True)
    host.start(2)
    before, data = len(port.written), bytes(range(0x30, 0x58))
    host.send(data, 2)
    host.link.wait(0.0001)
    assert uart.decode(port.chip.pin_trace(0), 32) == list(data)
    assert port.refused == 0
    assert max(len(w) for w in port.written[before:]) == 3 * isa.FIFO_DEPTH, "an empty FIFO takes 16 pushes in one go"


def test_load_takes_a_plain_object_and_a_full_memory():
    port, host = session()
    words = [0x7000 | i for i in range(isa.DEPTH)]
    host.load(SimpleNamespace(words=words, cfg={"START": 5}), 3)
    e = port.chip.engines[3]
    assert e.mem == words and e.start == 5
    with pytest.raises(HostError, match="65 words"):
        host.load(SimpleNamespace(words=words + [0], cfg={}), 3)


def test_load_refuses_a_running_engine_and_changes_nothing():
    port, host = session()
    host.load(prog("uart_tx"))
    host.start()
    e = port.chip.engines[0]
    before = list(e.mem), e.clkdiv, e.jmppin
    with pytest.raises(HostError, match="engine 0 is running"):
        host.load(prog("uart_rx"), CLKDIV=7)
    assert (list(e.mem), e.clkdiv, e.jmppin) == before and e.run
    host.stop()
    rx = prog("uart_rx")
    host.load(rx, CLKDIV=7)
    assert e.mem[:len(rx.words)] == rx.words and (e.clkdiv, e.jmppin) == (7, 1)


def test_start_is_run_and_clr_together_and_stop_clears_run():
    port, host = session()
    assert host.push(0xAA, 3) and not host.status(3) & isa.ST_TX_EMPTY
    host.start(3)                               # an empty memory: the engine jumps to 0 for ever
    assert host.status(3) == isa.ST_RUNNING | isa.ST_TX_EMPTY
    host.stop(3)
    assert host.status(3) == isa.ST_TX_EMPTY


def test_link_engines_and_unlink_write_the_link_register():
    port, host = session()
    host.link_engines(2, 1)
    assert port.chip.engines[2].link == isa.LINK_EN | 1
    assert host.status(2) & isa.ST_TX_FULL, "a linked TX FIFO is closed to the host"
    with pytest.raises(HostError, match="pushed 0 of 2 bytes to engine 2"):
        host.send(b"\x01\x02", 2, polls=2)
    host.unlink(2)
    assert port.chip.engines[2].link == 0
    host.send(b"\x01\x02", 2)
    assert list(port.chip.engines[2].tx) == [1, 2]


# ---- bytes to the chip

def test_push_and_pop_are_one_frame_each():
    port, host = session()
    assert [host.push(i, 2) for i in range(17)] == [True] * 16 + [False]
    assert list(port.chip.engines[2].tx) == list(range(16))
    assert host.pop(2) is None


@pytest.mark.parametrize("frame", [196, 400, 1000])
def test_100_bytes_through_a_fifo_that_fills_arrive_once_and_in_order(frame):
    """The push trap. At 115200 baud a byte leaves in 4,320 clocks and a push
    arrives in 1,500, so the 16-byte FIFO fills and pushes are refused. A
    refused push with a later one behind it in the same batch would put the
    later byte first."""
    port, host = session(frame=frame)
    data = bytes(range(100, 200))
    host.load(prog("uart_tx"))                  # CLKDIV 54
    host.start()
    host.send(data)
    host.link.wait(0.002)                       # the bytes still in the chip: 18 at most, 1.6 ms
    assert port.refused, "the FIFO never filled, so this run did not reach the trap"
    assert uart.decode(port.chip.pin_trace(0), 8 * 54) == list(data)


def test_send_gives_up_on_a_fifo_that_stays_full_and_says_what_moved():
    port, host = session()
    data = bytes(range(20))
    with pytest.raises(HostError, match="pushed 16 of 20 bytes to engine 1, then byte 10 was refused 3 times") as e:
        host.send(data, 1, polls=3)             # a stopped engine pulls nothing
    assert e.value.moved == data[:16] and list(port.chip.engines[1].tx) == list(data[:16])


# ---- bytes from the chip

def uart_rx_session():
    """uart_rx on engine 1 at 64 clocks a bit, with a line on input 1."""
    port, host = session()
    line = Line(1)
    port.attach(line)
    host.load(prog("uart_rx"), 1, CLKDIV=8)
    host.start(1)
    return port, host, line


def test_receive_pops_bytes_in_order_past_refused_pops():
    port, host, line = uart_rx_session()
    data = bytes([0x31, 0x00, 0xFF, 0xA5, 0x5A])
    # nothing for 20,000 clocks, then a byte every 3,640: slower than the pops, so many find the FIFO empty
    line.play([1] * 20_000 + [s for b in data for s in uart.waveform(b, 64, idle_after=3_000)])
    assert host.receive(4, 1) == data[:4]
    host.link.wait(0.0001)
    assert host.pop(1) == data[4] and host.pop(1) is None
    assert [b for _, b in port.popped] == list(data) and not host.status(1) & isa.ST_RX_OVF


def test_receive_reports_an_overflow_and_loses_no_byte_it_claimed():
    port, host, line = uart_rx_session()
    stream = bytes(range(1, 81))
    line.play([s for b in stream for s in uart.waveform(b, 64)])    # a byte every 640 clocks, a pop every 1,500
    claimed = b""
    with pytest.raises(HostError, match="engine 1 reports RX_OVF") as e:
        while True:
            claimed += host.receive(8, 1)
    claimed += e.value.moved
    assert port.chip.engines[1].rx_ovf and len(claimed) < len(stream), "the chip did lose bytes"
    assert list(claimed) == [b for _, b in port.popped], "every byte the chip gave up, once"
    assert claimed[:16] == stream[:16] and sorted(set(claimed)) == list(claimed), "in order, whole up to the loss"


def test_receive_gives_up_on_a_fifo_that_stays_empty():
    port, host = session()
    with pytest.raises(HostError, match="received 0 of 3 bytes from engine 2") as e:
        host.receive(3, 2, polls=3)
    assert e.value.moved == b""
