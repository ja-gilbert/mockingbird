"""mockingbird/load.py, the command that loads any program onto the board,
against the simulated bridge of tests/bridge_model.py. Written by Claude; see
docs/ai-use.md."""
from collections import deque

import pytest
from bridge_model import BridgePort

from mockingbird import isa, load, uart
from mockingbird.host import Host, HostError, SerialLink

# Gives every byte back with its bits turned over: a program whose RX FIFO fills as fast as its TX FIFO empties.
MIRROR = "loop: PULL\nMOV ISR, ~OSR\nPUSH\nJMP loop\n"
# The high time on output 0 is the byte + 1, in units of 258 ticks: at CLKDIV 200 the byte 15 takes 16 ms.
SLOW = ".pin P 0\nloop: PULL\nMOV X, OSR\nSETP PIN P, 1\none: SET Y, 15\ntwo: JMP Y--, two [15]\nJMP X--, one\nSETP PIN P, 0\nJMP loop\n"
ENDLESS = "loop: MOV ISR, ~NULL\nPUSH\nJMP loop\n"      # FF for ever


BRIEF = 0.005       # seconds to listen: the model takes a second for 0.02 of them


def on(port):
    return Host(SerialLink(port, sleep=port.sleep))


def running(text, **cfg):
    port = BridgePort()
    host = on(port)
    host.reset()
    host.load(load.asm.assemble(text), 0, **cfg)
    host.start(0)
    return port, host


def test_more_bytes_than_both_fifos_hold_go_through_a_program_that_answers_each():
    """Host.send() alone stops here: the RX FIFO fills, the program waits in its PUSH and takes nothing more."""
    data = bytes(range(100))
    _, host = running(MIRROR)
    with pytest.raises(HostError, match="stays full"):
        host.send(data)
    port, host = running(MIRROR)
    assert load.exchange(host, data, listen=BRIEF) == (bytes(255 - b for b in data), False)
    assert port.refused == 0, "every push had a place"


def test_a_slow_program_gets_every_byte_and_one_that_is_stuck_is_reported():
    port, host = running(SLOW, CLKDIV=40)
    data = bytes([3] * 20)
    assert load.exchange(host, data, listen=BRIEF) == (b"", False)
    port.sleep(0.06)                # the last 16 are in the FIFO when the call is over
    line = port.chip.pin_trace(0)
    assert sum(1 for a, b in zip(line, line[1:]) if (a, b) == (0, 1)) == 20 and line[-1] == 0
    port, host = running("loop: WAIT PIN 1, 0\nJMP loop\n")
    with pytest.raises(HostError, match="took 16 of 20 bytes and then none for 0.05 s") as e:
        load.exchange(host, data, patience=0.05)
    assert e.value.moved == data[:16]


def test_patience_is_for_one_byte_and_not_for_all_of_them():
    """A byte takes 16 ms here. Host.send() asks for its place 200 times and gives up before that."""
    data = bytes([15] * 20)
    _, host = running(SLOW, CLKDIV=200)
    with pytest.raises(HostError, match="was refused"):
        host.send(data)
    _, host = running(SLOW, CLKDIV=200)
    assert load.exchange(host, data, listen=BRIEF, patience=0.025) == (b"", False)


def test_a_program_that_only_gives_and_never_takes_is_reported():
    _, host = running(ENDLESS)
    with pytest.raises(HostError, match="took 16 of 20 bytes"):
        load.exchange(host, bytes(20), patience=0.02)


def test_listening_ends_although_the_program_goes_on_for_ever():
    port, host = running(ENDLESS)
    before = port.now
    got, lost = load.exchange(host, listen=0.02)
    assert len(got) > 64 and set(got) == {255} and not lost, "a PUSH waits, so nothing is lost"
    assert 0.02 <= (port.now - before) / 50e6 < 0.06


def test_a_byte_that_comes_late_is_still_heard_within_the_time_and_not_after_it():
    late = "SET X, 15\none: SET Y, 15\ntwo: JMP Y--, two [15]\nJMP X--, one\nMOV ISR, ~NULL\nPUSH\nend: JMP end\n"     # 4,400 ticks
    for listen, want in ((0.02, b"\xFF"), (0.002, b"")):
        _, host = running(late, CLKDIV=100)                                        # 8.8 ms
        assert load.exchange(host, listen=listen)[0] == want


def test_a_lost_byte_is_reported():
    port, host = running(MIRROR)
    port.chip.engines[0].rx_ovf = True
    assert load.exchange(host, b"\x01", listen=BRIEF) == (b"\xFE", True)


def test_what_is_shown():
    assert load.shown(b"CAT") == '43 41 54   "CAT"' and load.shown(b"\x00\xFF") == "00 FF" and load.shown(b"A\n") == "41 0A"


# ---- the command line

@pytest.fixture
def cli(monkeypatch, capsys):
    """cli(port, *args, typed=[...]) -> (exit code, the lines printed). typed: what the person types, then the end of input."""
    def run(port, *args, typed=()):
        todo = deque(typed)

        def enter(prompt=""):
            print(prompt)
            if not todo:
                raise EOFError
            if todo[0] is KeyboardInterrupt:
                raise KeyboardInterrupt
            line = todo.popleft()
            return line() if callable(line) else line
        monkeypatch.setattr("builtins.input", enter)
        monkeypatch.setattr(load, "LISTEN", BRIEF)
        monkeypatch.setattr(load, "open_serial", lambda name: port)
        monkeypatch.setattr(load, "SerialLink", lambda p: SerialLink(p, sleep=p.sleep))
        port.close = lambda: setattr(port, "closed", True)
        code = load.main(["--port", "fake", *args])
        assert port.closed
        return code, capsys.readouterr().out.splitlines()
    return run


def test_letters_typed_in_the_terminal_leave_on_the_programs_pin(cli):
    """A program that the command has never heard of is a file; here it is a UART that is in the repository."""
    port = BridgePort()
    rc, out = cli(port, "programs/uart_tx.s", typed=["CAT", "dog!", ""])
    assert rc == 0 and out == ["uart_tx.s: 8 words are in engine 0, and it runs.",
                               "Type letters and press Enter to send them. An empty line ends.",
                               "> ", '  sent 43 41 54   "CAT"', "> ", '  sent 64 6F 67 21   "dog!"', "> "]
    assert bytes(uart.decode(port.chip.pin_trace(0), 8 * 54)) == b"CATdog!"
    assert port.breaks == 1 and port.chip.engines[0].status() & isa.ST_RUNNING, "one reset, and the engine runs on"


def test_a_program_that_only_gives_is_printed_without_a_line_typed(cli, tmp_path):
    """Three bytes at once, and one more on output 0's own time: after the prompt, before the empty line."""
    file = tmp_path / "gives.s"
    file.write_text("SET X, 1\nMOV ISR, X\nPUSH\nPUSH\nSET X, 15\none: SET Y, 15\ntwo: JMP Y--, two [15]\nJMP X--, one\n"
                    "MOV ISR, ~NULL\nPUSH\nend: JMP end\n")
    port = BridgePort()

    def later(prompt=""):
        port.sleep(0.02)
        return ""
    rc, out = cli(port, str(file), "--clkdiv", "100", typed=[later])
    assert rc == 0 and [line for line in out if "back" in line] == ["  back 01 00", "  back FF"]


def test_what_came_back_is_printed_although_the_program_stops_taking(cli, tmp_path, monkeypatch):
    file = tmp_path / "two.s"
    file.write_text("PULL\nMOV ISR, OSR\nPUSH\nend: JMP end\n")
    monkeypatch.setattr(load, "PATIENCE", 0.02)
    rc, out = cli(BridgePort(), str(file), "--text", "x" * 20)
    assert rc == 1 and out[1] == '  back 78   "x"' and out[2].startswith("failed: the program took 17 of 20 bytes")


def test_bytes_and_letters_on_the_command_line_go_out_in_their_order(cli, tmp_path):
    file = tmp_path / "mirror.s"
    file.write_text(MIRROR)
    port = BridgePort()
    rc, out = cli(port, str(file), "--engine", "2", "--push", "3 0x9F", "--text", "Hi", "--push", "0")
    assert (rc, out) == (0, ["mirror.s: 4 words are in engine 2, and it runs.", "  sent 03 9F 48 69 00", "  back FC 60 B7 96 FF"])
    assert [e.status() & isa.ST_RUNNING for e in port.chip.engines] == [0, 0, isa.ST_RUNNING, 0]


def test_clkdiv_and_the_programs_own_settings(cli):
    port = BridgePort()
    assert cli(port, "programs/uart_tx.s", "--clkdiv", "10", "--text", "U")[0] == 0
    assert uart.decode(port.chip.pin_trace(0), 80) == [0x55] and port.chip.engines[0].out_right


def test_a_line_that_cannot_be_sent_is_said_and_the_next_one_goes(cli):
    port = BridgePort()
    rc, out = cli(port, "programs/uart_tx.s", typed=["caf\u00e9", "ok"])            # then the end of input
    assert rc == 0 and out[3].startswith("  nothing was sent: ") and out[5] == '  sent 6F 6B   "ok"'


def test_ctrl_c_ends_and_closes_the_port(cli):
    assert cli(BridgePort(), "programs/uart_tx.s", typed=[KeyboardInterrupt])[0] == 0


def test_what_is_wrong_is_said_before_the_port_is_opened(monkeypatch, capsys, tmp_path):
    def opened(name):
        raise AssertionError("the port was opened")
    monkeypatch.setattr(load, "open_serial", opened)
    bad = tmp_path / "bad.s"
    bad.write_text("PULL\nJUMP loop\n")
    assert load.main(["--port", "fake", str(bad)]) == 2
    assert "bad.s does not assemble: line 2" in capsys.readouterr().out
    assert load.main(["--port", "fake", str(tmp_path / "none.s")]) == 2
    assert "cannot read" in capsys.readouterr().out
    for args in (["--push", "300"], ["--text", "\u00e9"], ["--clkdiv", "0"], ["--engine", "4"]):
        with pytest.raises(SystemExit) as e:
            load.main(["--port", "fake", "programs/uart_tx.s", *args])
        assert e.value.code == 2
    capsys.readouterr()


def test_a_board_that_does_not_answer_and_a_port_that_is_not_there(cli, capsys):
    port = BridgePort()
    port.read = lambda n: b""
    rc, out = cli(port, "programs/uart_tx.s", "--text", "x")
    assert rc == 1 and out[0].startswith("failed: ") and "sw[0] and sw[3] down" in out[0]
    assert load.on_the_board("fake", lambda host: 1 // 1) == 1, "the exit code is the work's own"


def test_no_port(capsys):
    assert load.main(["--port", "/dev/no-such-port", "programs/uart_tx.s"]) == 2
    assert capsys.readouterr().out.startswith(("cannot open /dev/no-such-port", "pyserial is not installed"))
