"""Tests of the host driver, mockingbird/host.py, against the fake bridge of
tests/bridge_model.py: the driver's bytes go through a serial port object to
the reference model of the chip, with no simulator. Written by Claude Code;
see docs/ai-use.md."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge_model import BoardFlash, BoardPhy, BridgePort, Misuse, Terminal, Wire
from mockingbird import asm, board, isa, mdio, uart
from mockingbird.flash import Flash
from mockingbird.host import Host, HostError, SerialLink

PROGS = Path(__file__).resolve().parents[1] / "programs"
STATUS = isa.host_frame(isa.CMD_STATUS, 0, 0, 0)
IDLE = (isa.HOST_ID, isa.ST_TX_EMPTY, 0)        # ID 10 00: what an engine answers after a reset
ID = "%02X" % isa.HOST_ID                       # the chip's ID as the driver prints it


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
    port.write(bytes.fromhex("000000"))         # ID 10 00 and ID 00 00 wait at the PC
    port.sleep(0.001)
    host.reset()
    assert port.breaks == 2
    assert [host.status(eng) for eng in range(4)] == [isa.ST_TX_EMPTY] * 4


@pytest.mark.parametrize("reply, said", [
    ("", "answered 0 of 3 bytes"),                              # no bitstream, wrong port, sw[0] up
    (ID + "10", "answered 2 of 3 bytes"),
    ("260800", "answered 26 08 00: the first byte must be the chip's ID, " + ID),
    (ID + "1400", f"engine 0 answered {ID} 14 00 where {ID} 10 00 belongs"),
])
def test_a_link_that_answers_wrong_raises_with_what_to_check(reply, said):
    host = Host(SerialLink(Canned(bytes.fromhex(reply)), sleep=lambda seconds: None))
    with pytest.raises(HostError) as e:
        host.reset()
    assert said in str(e.value) and "sw[0] and sw[3] down" in str(e.value)


@pytest.mark.parametrize("eng", [1, 2, 3])
def test_reset_checks_every_engine_not_only_the_first(eng):
    class OneWrong(Canned):
        """Answers ID 10 00 to every command, except ID 14 00 to one engine's."""

        def write(self, data):
            for i in range(0, len(data), 3):
                self.buf += bytes.fromhex(ID + ("1400" if data[i] >> 3 & 3 == eng else "1000"))

    host = Host(SerialLink(OneWrong(b""), sleep=lambda seconds: None))
    with pytest.raises(HostError, match=f"engine {eng} answered {ID} 14 00 where {ID} 10 00 belongs"):
        host.reset()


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
    with pytest.raises(HostError, match=f"{isa.DEPTH + 1} words"):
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


def test_load_writes_polyh_after_poly_and_the_chip_has_the_models_polynomial():
    """`.cfg POLYH` is register 0 of the second bank, host command 6, and a
    write to POLY clears POLYH (docs/isa-v1.md, "CRC of 32 bits"): a driver
    that sends the first bank alone, or POLYH first, leaves a 16-bit CRC."""
    from mockingbird import model
    port, host = session()
    wide = asm.assemble(".cfg POLY 0x8320\n.cfg POLYH 0xEDB8\nloop:\n    PULL\n    JMP loop\n")
    assert (wide.cfg, wide.cfg2) == ({"POLY": 0x8320}, {"POLYH": 0xEDB8})
    chip = model.Chip(4)
    chip.load(wide, 1)
    host.load(wide, 1)
    e = port.chip.engines[1]
    assert e.poly == chip.engines[1].poly == 0xEDB88320, "the polynomial of Ethernet"
    assert port.written[-1][-3:] == isa.host_frame(isa.CMD_CFG2, 1, isa.CFG2["POLYH"], 0xEDB8).to_bytes(3, "big")
    host.load(wide, 1, POLY=0x8408)             # a keyword of the first bank: POLYH still comes after it
    assert e.poly == 0xEDB88408
    host.load(wide, 1, POLYH=0x04C1)            # a keyword of the second bank
    assert e.poly == 0x04C18320
    host.load(asm.assemble(".cfg POLY 0xA001\nloop:\n    JMP loop\n"), 1)
    assert e.poly == 0xA001, "a program that knows only POLY has a CRC of 16 bits again"


def test_a_word_read_back_is_not_taken_for_a_status_byte():
    """The reply of a PEEK frame is the read-back register, not status and
    rx_head (docs/isa-v1.md, "Reading the program memory back"). The word
    0x1000 has a 1 where a status byte has TX_EMPTY: a driver that reads it
    as status counts 16 free places in a full TX FIFO, sends 16 pushes at
    once when the engine starts, and a refused byte ends up behind a later
    one."""
    port, host = session()
    tx = prog("uart_tx")
    host.load(SimpleNamespace(words=tx.words + [0x1000], cfg=tx.cfg))       # CLKDIV 54: a byte leaves in 4,320 clocks
    data = bytes(range(100, 148))
    host.send(data[:16])                                                    # the engine is stopped: the FIFO is full
    assert host.room[0] == 0 and host.status() == isa.ST_TX_FULL
    host.cfg("PTR", len(tx.words))
    assert host.xfer(isa.CMD_PEEK) == (isa.HOST_ID, 0, 0), "the register as it was before this frame's read"
    assert host.xfer(isa.CMD_PEEK) == (isa.HOST_ID, 0x10, 0x00), "the word, where other frames have TX_EMPTY alone"
    assert host.room[0] == 0 and host.status() == isa.ST_TX_FULL
    host.cfg("CTRL", isa.CTRL_RUN)                                          # RUN without CLR: the 16 bytes stay
    host.send(data[16:])
    host.link.wait(0.002)
    assert port.refused, "the FIFO was never full for a push, so this run did not reach the trap"
    assert uart.decode(port.chip.pin_trace(0), 8 * 54) == list(data)
    host.stop()
    assert host.push(0x55) and host.room[0] == isa.FIFO_DEPTH - 1
    host._frames([host._word(isa.CMD_PEEK, 0), host._word(isa.CMD_CFG, 0, isa.CFG["CTRL"], isa.CTRL_CLR)])
    assert host.room[0] == isa.FIFO_DEPTH, "the replies behind a PEEK in the same batch still count"


def test_cfg_writes_a_register_of_either_bank_by_its_name():
    """POLYH is register 0 of the second bank and goes with host command 6;
    the names of the first bank go with CFG as before."""
    port, host = session()
    e = port.chip.engines[2]
    host.cfg("POLY", 0x8320, 2)
    host.cfg("POLYH", 0xEDB8, 2)
    assert e.poly == 0xEDB88320
    assert port.written[-1] == isa.host_frame(isa.CMD_CFG2, 2, isa.CFG2["POLYH"], 0xEDB8).to_bytes(3, "big")
    host.cfg("CLKDIV", 7, 2)
    assert (e.clkdiv, e.poly) == (7, 0xEDB88320)
    host.cfg("POLY", 0x8408, 2)
    assert e.poly == 0x8408, "the chip's rule: a write to POLY clears POLYH, so POLYH is written after it"


def test_only_the_reply_of_a_peek_is_left_out_of_the_room_count():
    """A PEEK reply says nothing about the FIFO, so the count stays as it
    was: not 16 and not 0. Every other frame returns a status (docs/isa-v1.md,
    "Every frame but a PEEK frame still returns ID, status and rx_head"), and
    a CFG2 frame's counts like any."""
    port, host = session()
    host.load(SimpleNamespace(words=[0x1000], cfg={}))
    assert [host.push(b) for b in (1, 2, 3)] == [True] * 3 and host.room[0] == isa.FIFO_DEPTH - 3
    host.cfg("PTR", 0)
    host.xfer(isa.CMD_PEEK)
    assert host.xfer(isa.CMD_PEEK) == (isa.HOST_ID, 0x10, 0x00)
    assert host.room[0] == isa.FIFO_DEPTH - 3
    host.load(prog("uart_tx"), CLKDIV=4)                # 320 clocks a byte
    host.cfg("CTRL", isa.CTRL_RUN)                      # without CLR: the three bytes leave
    host.send(b"\x04\x05")
    assert host.room[0] < isa.FIFO_DEPTH, "the last reply the driver saw was a push's"
    host.link.wait(0.001)
    assert host.xfer(isa.CMD_CFG2, 0, isa.CFG2["POLYH"], 0)[1] & isa.ST_TX_EMPTY
    assert host.room[0] == isa.FIFO_DEPTH, "the status of a CFG2 frame shows the FIFO empty"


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


# ---- the simulated flash of mockingbird/flash.py, by itself
MICRON, SPANSION = b"\x20\xBA\x18", b"\x01\x20\x18"      # the two flashes the brief names


def spi(flash, out):
    """Clock bytes into a Flash in SPI mode 0, one step per half period of SCK.
    -> the level it drove at each rising edge, None where its output was off"""
    assert flash.step(1, 0, 0) is None
    seen = []
    for byte in out:
        for k in range(7, -1, -1):
            flash.step(0, 0, byte >> k & 1)
            seen.append(flash.step(0, 1, byte >> k & 1))
    return seen


def as_bytes(levels):
    return bytes(int("".join(map(str, levels[i:i + 8])), 2) for i in range(0, len(levels), 8))


def test_the_flash_gives_its_id_after_9f_and_again_while_the_clock_runs():
    flash = Flash(SPANSION)
    seen = spi(flash, [0x9F] + [0] * 7)
    assert seen[:8] == [None] * 8, "its output is off while the command goes in"
    assert as_bytes(seen[8:]) == SPANSION + SPANSION + SPANSION[:1]
    assert flash.step(1, 0, 0) is None and flash.commands == [0x9F]


def test_the_flash_reads_its_memory_from_an_address_and_wraps_at_the_end():
    flash = Flash(MICRON, memory=bytes(range(256)))
    assert as_bytes(spi(flash, [0x03, 0x00, 0x00, 0x10] + [0] * 4)[32:]) == bytes([0x10, 0x11, 0x12, 0x13])
    assert as_bytes(spi(flash, [0x03, 0x00, 0x00, 0xFE] + [0] * 4)[32:]) == bytes([0xFE, 0xFF, 0x00, 0x01])
    assert as_bytes(spi(Flash(MICRON), [0x03, 0, 0, 0, 0])[32:]) == b"\xFF", "no memory reads as erased"
    assert flash.commands == [0x03, 0x03]


@pytest.mark.parametrize("command", [0x06, 0x02, 0xD8, 0xC7, 0x05])     # write enable, program, two erases, status
def test_the_flash_answers_no_other_command_and_records_it(command):
    flash = Flash(MICRON, memory=b"\xA5" * 16)
    assert spi(flash, [command, 0, 0, 0, 0x5A, 0x5A]) == [None] * 48
    assert flash.commands == [command] and flash.memory == b"\xA5" * 16


@pytest.mark.parametrize("delay", [0, 1, 3])
def test_the_flash_output_comes_delay_clocks_after_sck_falls(delay):
    flash = Flash(b"\x80\x00\x00", delay=delay)
    spi(flash, [0x9F])
    after = [flash.step(0, 0, 0) for _ in range(5)]     # the first of these shows SCK fallen
    assert after == [None] * delay + [1] * (5 - delay)


# ---- the board steps of mockingbird/board.py, each against its simulated device
DP83848 = {1: 0x7849, 2: 0x2000, 3: 0x5C90}


def arty(*up):
    """-> (the fake port with the switches in `up` up, a Host on it that has not reset yet)"""
    port = BridgePort()
    for k in up:
        port.sw[k] = 1
    return port, Host(SerialLink(port, sleep=port.sleep))


@pytest.fixture
def flash_on():
    """flash_on(port, ...) puts a Flash behind sw[1] of the fake. After the
    test, no flash made here was sent anything but the two read commands."""
    made = []

    def make(port, *args, **kw):
        made.append(Flash(*args, **kw))
        BoardFlash(port, made[-1])
        return made[-1]

    yield make
    for flash in made:
        other = [f"{c:02X}" for c in flash.commands if c not in (0x9F, 0x03)]
        assert not other, f"the flash was sent commands {other}: a board step may send 9F and 03 only"


def test_identify_resets_and_finds_the_chip():
    port, host = arty()
    assert board.identify(host) == (True, bytes(IDLE), f"all four engines answered {ID} 10 00 after a reset")
    assert port.breaks == 1


@pytest.mark.parametrize("reply", ["", "260800"])
def test_identify_says_what_to_check_when_the_board_answers_wrong(reply):
    host = Host(SerialLink(Canned(bytes.fromhex(reply)), sleep=lambda seconds: None))
    ok, data, verdict = board.identify(host)
    assert (ok, data) == (False, b"") and "sw[0] and sw[3] down" in verdict


def test_uart_wire_sends_on_output_0_at_115200_and_reads_the_bytes_on_input_1():
    port, host = arty()
    Wire(port)
    data = bytes(range(0x30, 0x58))             # 40 bytes: more than the two FIFOs hold
    ok, got, verdict = board.uart_wire(host, data)
    assert (ok, got) == (True, data), verdict
    assert uart.decode(port.chip.pin_trace(0), Terminal.CPB) == list(data), "output 0, read at the PC's 115200 baud"
    assert port.refused == 0 and not port.chip.engines[1].status() & isa.ST_RX_OVF


@pytest.mark.parametrize("level", [1, 0])       # jc[1] with its pull-up, and held low
def test_uart_wire_reports_a_missing_wire(level):
    port, host = arty()
    line = Line(1)
    line.play(iter(lambda: level, None))
    port.attach(line)
    ok, got, verdict = board.uart_wire(host)
    assert not ok and got != b"Mockingbird"
    assert level == 0 or (got == b"" and "wire from jd[0] to jc[1]" in verdict)


def test_uart_echo_runs_with_sw0_up_and_no_host():
    port, host = arty()
    term = Terminal(port)
    ok, st, verdict = board.uart_echo_setup(host)
    assert ok and st[0] & st[1] & isa.ST_RUNNING and "sw[0] up" in verdict
    port.sw[0] = 1
    commands, text = len(port.written), b"Hello, Arty\r\n" * 3     # 39 bytes: more than the two FIFOs hold
    assert board.uart_echo(term, text) == (True, text, "39 bytes went to the chip at 115200 baud and came back")
    assert len(port.written) == commands, "the bridge was sent nothing while sw[0] was up"


@pytest.mark.parametrize("reply, said", [("", "no echo: is sw[0] up"), ("78", "the echo was 78 78 78")])
def test_uart_echo_reports_no_echo_and_a_wrong_one(reply, said):
    ok, got, verdict = board.uart_echo(Canned(bytes.fromhex(reply)), b"Mockingbird")    # Canned gives one reply per three bytes
    assert not ok and got == bytes.fromhex(reply) * 3 and said in verdict


@pytest.mark.parametrize("k", [0, 3])
def test_the_fake_is_not_the_chips_host_while_sw0_or_sw3_is_up(k):
    port, host = session()
    host.cfg("CTRL", isa.CTRL_RUN, 2)
    chip, port.sw[k] = port.chip, 1
    port.send_break(0.001)
    assert port.chip is chip and port.breaks == 1 and chip.engines[2].status() & isa.ST_RUNNING, "a break resets nothing"
    with pytest.raises(Misuse, match=rf"sw\[{k}\] up"):
        host.status()
    with pytest.raises(Misuse, match="sw.0. down"):
        Terminal(BridgePort()).write(b"x")
    port.sw[k] = 0
    assert host.status(2) & isa.ST_RUNNING


@pytest.mark.parametrize("ident, name", [(MICRON, "a Micron N25Q128A"), (SPANSION, "a Spansion S25FL128S or S25FL127S")])
def test_flash_id_reads_each_flash_the_board_may_have(flash_on, ident, name):
    port, host = arty(1)
    flash = flash_on(port, ident)
    ok, data, verdict = board.flash_id(host)
    assert (ok, data) == (True, ident) and verdict.endswith(name), verdict
    assert flash.commands == [0x9F] and port.chip.engines[0].clkdiv == prog("spi_master").cfg["CLKDIV"]


def test_flash_id_runs_the_spi_clock_slower_when_asked(flash_on):
    port, host = arty(1)
    flash_on(port, SPANSION, delay=5)           # 100 to 120 ns: too slow for CLKDIV 1 by the program's header
    assert board.flash_id(host, clkdiv=3)[:2] == (True, SPANSION)
    assert port.chip.engines[0].clkdiv == 3


def test_flash_id_reports_a_flash_behind_sw1_down_a_dead_line_and_an_unknown_id(flash_on):
    port, host = arty()
    flash = flash_on(port, MICRON)
    ok, data, verdict = board.flash_id(host)
    assert (ok, data) == (False, b"\xFF\xFF\xFF") and "stayed high. Is sw[1] up?" in verdict
    assert flash.commands == [], "with sw[1] down the flash sees qspi_cs high"

    port, host = arty(1)
    line = Line(0)
    line.play(iter(lambda: 0, None))
    port.attach(line)
    ok, data, verdict = board.flash_id(host)
    assert (ok, data) == (False, b"\x00\x00\x00") and "stayed low" in verdict

    port, host = arty(1)
    flash_on(port, b"\xEF\x40\x18")
    ok, data, verdict = board.flash_id(host)
    assert (ok, data) == (False, b"\xEF\x40\x18") and "gave EF 40 18 at CLKDIV 1" in verdict


def test_the_spi_master_reads_the_flash_memory_with_command_03(flash_on):
    port, host = arty(1)
    flash = flash_on(port, MICRON, memory=bytes(range(256)))
    host.reset()
    host.load(prog("spi_master"))
    host.start()
    host.send([7, 0x03, 0x00, 0x00, 0x10, 0, 0, 0, 0])
    assert host.receive(8)[4:] == bytes([0x10, 0x11, 0x12, 0x13]) and flash.commands == [0x03]


def test_phy_id_reads_registers_2_and_3_of_the_phy_at_address_1():
    port, host = arty(2)
    phy = mdio.Phy(1, DP83848)
    BoardPhy(port, phy)
    assert board.phy_id(host) == (True, bytes.fromhex("20005C90"), "the PHY at address 1 answered 2000 5C90: the DP83848J")
    assert phy.reads == [2, 3] and phy.writes == []
    assert board.phy_read(host, (1, 3, 2)) == [0x7849, 0x5C90, 0x2000] and phy.writes == []


def test_phy_id_and_phy_read_ask_the_address_they_are_given():
    port, host = arty(2)
    BoardPhy(port, mdio.Phy(5, DP83848))
    ok, data, verdict = board.phy_id(host, addr=5)
    assert (ok, data) == (True, bytes.fromhex("20005C90")) and "address 5" in verdict, verdict
    assert board.phy_read(host, (1,), addr=5) == [0x7849] and board.phy_read(host, (1,)) == [0xFFFF]


@pytest.mark.parametrize("up, addr, regs, data, said", [
    ((), 1, DP83848, "FFFFFFFF", "no PHY answered at address 1: MDIO stayed high. Is sw[2] up?"),
    ((2,), 2, DP83848, "FFFFFFFF", "no PHY answered at address 1"),
    ((2,), 1, {2: 0x0022, 3: 0x1560}, "00221560", "read 0022 1560 where 2000 5C90 belong"),
])
def test_phy_id_reports_no_phy_and_another_phy(up, addr, regs, data, said):
    port, host = arty(*up)
    phy = mdio.Phy(addr, regs)
    bus = BoardPhy(port, phy).bus
    ok, got, verdict = board.phy_id(host)
    assert (ok, got) == (False, bytes.fromhex(data)) and said in verdict
    if not up:
        assert phy.reads == [] and not any(bus.mdc) and all(bus.mdio), "with sw[2] down eth_mdc is 0 and eth_mdio is let go"


# ---- the command line of mockingbird/board.py
class Closable(Canned):
    def close(self):
        self.closed = True


@pytest.fixture
def cli(monkeypatch, capsys):
    """cli(port, *args) runs the board command on a fake port. -> (exit code, the lines it printed)"""
    def run(port, *args):
        monkeypatch.setattr(board, "open_serial", lambda name: port)
        monkeypatch.setattr(board, "SerialLink", lambda p: SerialLink(p, sleep=getattr(p, "sleep", lambda seconds: None)))
        return board.main(["--port", "fake", *args]), capsys.readouterr().out.splitlines()
    return run


def test_the_command_fails_cleanly_on_a_port_that_is_not_there(capsys):
    assert board.main(["--port", "/dev/no-such-port", "identify"]) == 2
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith(("cannot open /dev/no-such-port", "pyserial is not installed"))


def test_the_command_prints_a_step_in_four_plain_lines(cli, flash_on):
    port, _ = arty(1)
    flash_on(port, MICRON)
    assert cli(port, "--yes", "flash") == (0, ["Push sw[1] up and leave the other three down.", "flash: as expected",
                                             "  bytes: 20 BA 18", "  the flash answered 20 BA 18: a Micron N25Q128A"])
    assert cli(port, "--yes", "--clkdiv", "4", "flash")[0] == 0 and port.chip.engines[0].clkdiv == 4
    rc, out = cli(port, "--yes", "phy")
    assert rc == 1 and out[1] == "phy: NOT as expected" and out[2] == "  bytes: FF FF FF FF"


def test_the_command_reports_a_board_that_does_not_answer_and_closes_the_port(cli):
    port = Closable(b"")
    rc, out = cli(port, "--yes", "wire")
    assert rc == 1 and out[1] == "wire: failed" and "sw[0] and sw[3] down" in out[2] and port.closed
    rc, out = cli(port, "--yes", "identify")
    assert rc == 1 and out[1] == "identify: NOT as expected" and "sw[0] and sw[3] down" in out[3]


def test_the_command_waits_for_enter_and_says_so_where_it_cannot(cli, monkeypatch):
    port, _ = arty()
    Wire(port)
    asked = []
    monkeypatch.setattr("builtins.input", lambda prompt="": asked.append(prompt) or "")
    rc, out = cli(port, "wire")
    assert rc == 0 and asked == ["Then press Enter. "] and out[0] == "Set all four switches down. Put a wire from jd[0] to jc[1]."

    def no_terminal(prompt=""):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_terminal)
    breaks, commands = port.breaks, len(port.written)
    rc, out = cli(port, "identify")
    assert rc == 2 and "--yes" in out[-1] and (port.breaks, len(port.written)) == (breaks, commands), "nothing was sent"
    rc, out = cli(port, "--yes", "echo")
    assert rc == 2 and "echo-setup" in out[0] and "echo-check" in out[0]


def test_the_echo_step_sets_up_asks_for_sw0_and_reads_the_echo_at_115200(cli, monkeypatch):
    port, _ = arty()
    term = Terminal(port)

    class Cable:
        """The PC's one serial port: the bridge while sw[0] is down, the terminal while it is up."""
        baudrate, sleep, send_break, close = 1000000, port.sleep, port.send_break, port.close

        def __getattr__(self, name):
            assert name in ("write", "read", "reset_input_buffer"), name
            assert self.baudrate == (115200 if port.sw[0] else 1000000), f"{name} at {self.baudrate} baud with sw[0] {port.sw[0]}"
            return getattr(term if port.sw[0] else port, name)

    asked = []

    def enter(prompt=""):
        asked.append(prompt)
        port.sw[0] = len(asked) - 1         # the second Enter comes after sw[0] went up
        return ""
    monkeypatch.setattr("builtins.input", enter)
    rc, out = cli(Cable(), "echo")
    assert rc == 0 and len(asked) == 2, out
    assert out[0] == "Set all four switches down." and out[1] == "echo-setup: as expected"
    assert out[4].startswith("Push sw[0] up") and out[5] == "echo-check: as expected"
    assert out[6] == "  bytes: 4D 6F 63 6B 69 6E 67 62 69 72 64" and out[-1] == "Put sw[0] back down."
