"""The steps and the command line of mockingbird/board_memory.py against the
simulated bridge of tests/bridge_model.py, with a memory that works and one
that the push button kills. Written by Claude; see docs/ai-use.md. The same
steps run on the RTL in test/test_arty_memory.py."""
import random

import pytest
from bridge_model import BoardFlash, BridgePort

from mockingbird import board, board_memory, isa
from mockingbird.flash import READ_ID, Flash
from mockingbird.host import Host, SerialLink

ID = bytes.fromhex("20BA18")


class Noise(list):
    """A dead memory: whatever is written, every read is a random word."""
    def __init__(self):
        super().__init__([0] * isa.DEPTH)
        self.rng = random.Random(3)

    def __getitem__(self, at):
        return self.rng.getrandbits(16)


class Mortal(BridgePort):
    """The board with a memory that dies at the push button and stays dead through a break."""
    def __init__(self, lives_on=None):
        self.killed, self.lives_on = False, lives_on
        super().__init__()

    def press(self):
        self.kill(self.chip)

    def _chip(self):
        chip = super()._chip()
        if self.killed:
            self.kill(chip)
        return chip

    def kill(self, chip):
        self.killed = True
        for eng, e in enumerate(chip.engines):
            if eng != self.lives_on:
                e.mem = Noise()


def on(port):
    return Host(SerialLink(port, sleep=port.sleep))


def test_the_patterns_of_the_engines_share_no_word():
    words = [w for eng in range(4) for w in board_memory.pattern(eng, isa.DEPTH)]
    assert len(set(words)) == 1024


def test_check_passes_on_a_memory_that_works_and_dead_does_not():
    host = on(Mortal())
    assert board_memory.check(host) == (True, b"\xFF" * 4, "of 256 words written, engines 0 to 3 gave back 256, 256, 256, 256 right")
    assert not board_memory.dead(host, 8)[0]


def test_check_finds_one_wrong_word_in_one_engine():
    class Stuck(list):
        def __getitem__(self, at):
            return super().__getitem__(at) ^ (at == 200)

    class Faulty(BridgePort):
        def _chip(self):
            chip = super()._chip()
            chip.engines[3].mem = Stuck(chip.engines[3].mem)
            return chip

    ok, _, verdict = board_memory.check(on(Faulty()))
    assert not ok and verdict.endswith("256, 256, 256, 255 right")


def test_dead_passes_after_the_button_and_check_does_not():
    port = Mortal()
    host = on(port)
    assert board_memory.check(host, 8)[0]
    port.press()
    assert board_memory.dead(host)[0] and not board_memory.check(host, 8)[0]


def test_dead_finds_one_engine_that_lives_on():
    port = Mortal(lives_on=2)
    port.press()
    ok, _, verdict = board_memory.dead(on(port), 16)
    assert not ok and ", 16, " in verdict


def test_engine_0_reads_the_flash_from_its_copy_when_the_memory_is_dead():
    port = Mortal()
    host, flash = on(port), Flash(ID)
    port.press()
    host.reset()
    port.sw[1] = 1
    BoardFlash(port, flash)
    assert board_memory.flash(host)[:2] == (True, ID)
    assert port.chip.engines[0].fallback and flash.commands == [READ_ID]


# ---- the command line

@pytest.fixture
def cli(monkeypatch, capsys):
    def run(port, *args):
        monkeypatch.setattr(board_memory, "open_serial", lambda name: port)
        monkeypatch.setattr(board_memory, "SerialLink", lambda p: SerialLink(p, sleep=p.sleep))
        return board_memory.main(["--port", "fake", *args]), capsys.readouterr().out.splitlines()
    return run


def test_the_command_line_runs_each_step(cli):
    port = Mortal()
    assert cli(port, "--yes", "check")[0] == 0
    assert cli(port, "--yes", "dead")[0] == 1
    port.press()
    rc, out = cli(port, "--yes", "dead")
    assert rc == 0 and out[1] == "dead: as expected"
    rc, out = cli(port, "--yes", "check")
    assert rc == 1 and out[1] == "check: NOT as expected"


def test_no_engine_runs_when_the_command_line_asks_for_the_flashs_switch(cli, monkeypatch):
    """With sw[1] up, an engine that runs on a dead memory could send the flash a write."""
    port = Mortal()
    host = on(port)
    host.reset()
    for eng in range(4):
        host.start(eng)
    port.press()
    asked = []

    def enter(prompt):
        asked.append([e.status() & isa.ST_RUNNING for e in port.chip.engines])
        port.sw[1] = 1
        BoardFlash(port, Flash(ID))
        return ""
    monkeypatch.setattr("builtins.input", enter)
    rc, out = cli(port, "flash")
    assert rc == 0 and asked == [[0, 0, 0, 0]] and out[0].endswith(board.NEEDS["flash"])


def test_the_command_line_says_what_is_missing(cli, monkeypatch, capsys):
    def no_terminal(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_terminal)
    port = Mortal()
    rc, out = cli(port, "check")
    assert rc == 2 and "--yes" in out[-1]
    port.sw[1:] = [0, 0, 0]
    port.read = lambda n: b""
    rc, out = cli(port, "--yes", "check")
    assert rc == 1 and out[1] == "check: failed" and "sw[0] and sw[3] down" in out[2]
    monkeypatch.undo()
    assert board_memory.main(["--port", "/dev/no-such-port", "check"]) == 2
    assert len(capsys.readouterr().out.splitlines()) == 1
