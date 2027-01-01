"""The memory of the board build, before and after the push button that kills
it, from the PC's side: docs/arty-memory-brief.md. Written by Claude; see docs/ai-use.md.

    python -m mockingbird.board_memory --port NAME STEP

runs a step on the board. Each step is a function below that takes a Host
(mockingbird/host.py) and returns (ok, data, verdict), as the steps of
mockingbird/board.py do:

    check   every engine keeps the words it is given
    dead    after the button: no engine keeps the words it is given
    flash   engine 0 reads the flash's ID from its own copy of the program,
            sw[1] up

An engine that runs on a dead memory drives its pins at random. With sw[1] up
those pins are the flash's, and a random pin can send a write or an erase. So
sw[1] and sw[2] are down when the button is pressed, and flash resets the chip,
which stops every engine, before it asks for sw[1].

The bench runs these functions on the simulated board: test/test_arty_memory.py."""
from . import board, isa
from .host import NENGINES, Host, HostError, SerialLink, open_serial

DEAD_BY_CHANCE = 1      # words that may still read back right on a dead memory, for each engine


class FromTheCopy(Host):
    """The chip with engine 0 on its flip-flop copy: start(0) sets FALLBACK
    first. The steps of mockingbird/board.py that use engine 0 alone and a
    program of up to 32 words work on it unchanged."""

    def start(self, eng=0):
        if eng == 0:
            self.xfer(isa.CMD_CFG2, 0, isa.FALLBACK_REG, 1)
        super().start(eng)


def pattern(eng, n):
    """n words for an engine, all different and different from the next engine's."""
    return [(0x9E37 * (256 * eng + i + 1)) & 0xFFFF for i in range(n)]


def read_back(host, n):
    """Reset, write n words to every engine, read them back. -> how many came back right, by engine"""
    host.reset()
    for eng in range(NENGINES):
        host.cfg("PTR", 0, eng)
        host._frames([host._word(isa.CMD_PROG, eng, 0, w) for w in pattern(eng, n)])
    right = []
    for eng in range(NENGINES):
        host.cfg("PTR", 0, eng)
        got = host._frames([host._word(isa.CMD_PEEK, eng)] * (n + 1))[1:]   # each reply is the word before
        right.append(sum(1 for r, w in zip(got, pattern(eng, n)) if r[1] << 8 | r[2] == w))
    return right


def _said(right, n):
    return "of %d words written, engines 0 to 3 gave back %s right" % (n, ", ".join("%d" % r for r in right))


def check(host, n=isa.DEPTH):
    right = read_back(host, n)
    return right == [n] * NENGINES, bytes(min(r, 255) for r in right), _said(right, n)


def dead(host, n=isa.DEPTH):
    right = read_back(host, n)
    return max(right) <= DEAD_BY_CHANCE, bytes(min(r, 255) for r in right), _said(right, n)


def flash(host):
    return board.flash_id(FromTheCopy(host.link))


STEPS = {"check": check, "dead": dead, "flash": flash}
NEEDS = {"check": board.DOWN,
         "dead": board.DOWN,
         "flash": "The chip was reset and no engine runs. " + board.NEEDS["flash"]}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m mockingbird.board_memory",
                                 description="Check the memory of the Arty build, alive or dead: docs/arty-memory-brief.md.")
    ap.add_argument("--port", required=True, help="the board's serial port, such as COM5 or /dev/ttyUSB1")
    ap.add_argument("--yes", action="store_true", help="the switches are set: do not wait for Enter")
    ap.add_argument("step", choices=list(STEPS))
    args = ap.parse_args(argv)
    try:
        port = open_serial(args.port)
    except ImportError:
        print("pyserial is not installed in this Python: pip install pyserial")
        return 2
    except OSError as e:
        print("cannot open %s: %s" % (args.port, e))
        return 2
    try:
        host = Host(SerialLink(port))
        if args.step == "flash":
            host.reset()
        print(NEEDS[args.step])
        if not args.yes:
            input("Then press Enter. ")
        ok, data, verdict = STEPS[args.step](host)
    except HostError as e:
        print("%s: failed" % args.step)
        print("  " + str(e))
        return 1
    except EOFError:
        print("\nNo Enter can be read here: say --yes when the switches are set.")
        return 2
    finally:
        port.close()
    print("%s: %s" % (args.step, "as expected" if ok else "NOT as expected"))
    print("  " + verdict)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
