"""Four engines blink four LEDs, the program memory dies, and engine 0 goes on
from its own copy: docs/isa-v1.md, "Engine 0 without its macro". Written by
Claude; see docs/ai-use.md.

    python -m mockingbird.leds --port NAME scene

Set-up: an LED from each of jd[0] to jd[3] to ground, which needs no resistor
because that connector has 200 ohm in series. The steps are functions that
take a Host and return (ok, data, verdict), as in mockingbird/board.py:

    blink   programs/pwm.s on every engine, each on its own pin and at its own speed
    rescue  stop all four, set FALLBACK, start engine 0 again. It loads nothing
    scene   blink, then wait for the button btn[0] and Enter, then rescue

Why scene is one command and not two: with the jumper JP2 on the Arty, opening
the serial port can press RESET, which stops the engines and clears their
settings. scene keeps the port open. rescue alone notices such a reset.

A dead memory makes an engine drive its pins at random, all of them, and they
stay as they were when it stops. So sw[1] and sw[2] are down, and nothing that
can be written hangs on JA or JD. LEDs 1 to 3 then stay on or off by chance."""
from pathlib import Path

from . import asm, isa
from .board_memory import DEAD_BY_CHANCE, FromTheCopy
from .host import NENGINES
from .load import on_the_board

DIVIDERS = (30000, 40000, 50000, 65535)     # a period is 267 ticks: 6.2, 4.7, 3.7 and 2.9 blinks a second at 50 MHz
LEVEL = 128                                 # on for half of the period
PIN_LINE = ".pin P 0\n"


def program(pin):
    """programs/pwm.s with its output on this pin."""
    text = (Path(__file__).resolve().parents[1] / "programs" / "pwm.s").read_text(encoding="utf-8")
    assert text.count(PIN_LINE) == 1, "pwm.s has no line %r any more" % PIN_LINE
    return asm.assemble(text.replace(PIN_LINE, ".pin P %d\n" % pin))


def blink(host, dividers=DIVIDERS):
    host.reset()
    for eng in range(NENGINES):
        host.load(program(eng), eng, CLKDIV=dividers[eng])
        host.start(eng)
        host.send([LEVEL], eng)
    data = bytes([host.status(eng) for eng in range(NENGINES)])
    return (all(st & isa.ST_RUNNING for st in data), data,
            "four engines run, one on each LED: jd[0] is the fastest, jd[3] the slowest")


def rescue(host):
    """After blink and the button. data: how many words of engine 0's memory still read back right."""
    if not all([host.status(eng) & isa.ST_RUNNING for eng in range(NENGINES)]):
        return False, b"", ("not all four engines run, so the chip was reset after the LEDs were set up, and engine 0 "
                            "has lost its settings. Take scene, which does it all with the port open")
    for eng in range(NENGINES):
        host.stop(eng)                      # all four: a dead one can write engine 0's pin too
    words = program(0).words
    host.cfg("PTR", 0, 0)
    got = host._frames([host._word(isa.CMD_PEEK, 0)] * (len(words) + 1))[1:]        # each reply is the word before
    right = sum(1 for r, w in zip(got, words) if r[1] << 8 | r[2] == w)
    copy = FromTheCopy(host.link)
    copy.start(0)
    copy.send([LEVEL], 0)
    if not copy.status(0) & isa.ST_RUNNING:
        return False, bytes([right]), "engine 0 does not run after its start"
    said = "engine 0 runs from its own copy, and nothing was loaded. Its memory gave back %d of %d words right" % (right, len(words))
    if right > DEAD_BY_CHANCE:
        return False, bytes([right]), said + ", so it is not dead: was btn[0] pressed?"
    return True, bytes([right]), said


NEEDS = ("Set all four switches down. LEDs from jd[0] to jd[3] to ground, and nothing on JA: dead engines drive every "
         "pin at random.")
KILL = "Now press btn[0] on the Arty: the memory of all four programs dies, and the blinking goes wrong."


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m mockingbird.leds", description="Blink four LEDs from four engines, "
                                 "and bring engine 0 back after the program memory died.")
    ap.add_argument("--port", required=True, help="the board's serial port, such as COM5 or /dev/ttyUSB1")
    ap.add_argument("--yes", action="store_true", help="the switches and LEDs are set: do not wait for the first Enter")
    ap.add_argument("step", choices=["scene", "blink", "rescue"], help="scene is blink, then the button, then rescue")
    args = ap.parse_args(argv)

    def show(result):
        ok, _, verdict = result
        print(("" if ok else "NOT as expected: ") + verdict)
        return ok

    def work(host):
        if args.step == "rescue":
            return 0 if show(rescue(host)) else 1
        print(NEEDS)
        if not args.yes:
            input("Then press Enter. ")
        if not show(blink(host)):
            return 1
        if args.step == "blink":
            return 0
        print(KILL)
        input("Press Enter here to start engine 0 from its own copy. ")
        return 0 if show(rescue(host)) else 1

    return on_the_board(args.port, work)


if __name__ == "__main__":
    raise SystemExit(main())
