"""Load any program onto the board, send it bytes and show what it gives back.
Written by Claude; see docs/ai-use.md.

    python -m mockingbird.load --port NAME programs/uart_tx.s
    python -m mockingbird.load --port NAME programs/spi_master.s --push "3 0x9F 0 0 0"

It resets the chip, loads the program with its .cfg lines and starts it. With
--push or --text it sends those bytes, in the order given, and ends. Without
them it asks for a line of text again and again and sends the letters of each,
until an empty line. Whatever the program pushes for the host is printed: after
the start, after each line and at the end. The engine runs on when the command
has ended.

What the bytes mean is the program's business: see its header. To try a
program without the board, use mockingbird/run.py.

on_the_board() is the frame of this command and of those in parts.py and
leds.py. This file also works in the checkout that made the bitstream of
December 28 (9d317f2), copied into its mockingbird/ folder: the chip of that
build has 64 words and another ID."""
from pathlib import Path

from . import asm, isa, run
from .host import Host, HostError, SerialLink, open_serial

LISTEN = 0.3        # seconds to go on popping after the last byte went in
PATIENCE = 10.0     # seconds in which the program may take no byte before the command gives up
STEP = 0.005        # seconds between two looks at an engine where nothing moved
FULL = 0.00048      # seconds that popping a full RX FIFO takes at the least: 16 commands of 30 us


def exchange(host, data=b"", eng=0, listen=LISTEN, patience=PATIENCE):
    """Push all of data, popping all the while, then pop for listen seconds more.
    -> (the bytes popped, whether the chip reports that it lost some).

    Host.send() never pops, so a program that pushes a byte for every byte it
    takes would stop at a full RX FIFO. Host.send() also gives up after 200
    refused pushes in a row, and a slow program can take longer over one byte.
    A HostError from here has the bytes popped until then in its popped."""
    got = bytearray()
    try:
        lost = _exchange(host, bytes(data), eng, listen, patience, got)
    except HostError as e:
        e.popped = bytes(got)
        raise
    return bytes(got), lost


def _exchange(host, data, eng, listen, patience, got):
    """Adds what it pops to got -> whether bytes were lost"""
    sent, lost, still = 0, False, 0.0
    while True:
        replies = host._frames([host._word(isa.CMD_POP, eng)] * isa.FIFO_DEPTH)
        new, status = bytes([r[2] for r in replies if r[1] & isa.ST_RX_VALID]), replies[-1][1]
        got += new
        lost = lost or bool(status & isa.ST_RX_OVF)
        if sent < len(data):
            n = 0 if status & isa.ST_TX_FULL else min(max(1, host.room[eng]), len(data) - sent)
            host.send(data[sent:sent + n], eng)
            sent += n
            if n:
                still = 0.0
                continue
            if still >= patience:
                raise HostError("the program took %d of %d bytes and then none for %g s. Does it wait for a pin, or "
                                "is it at its end?" % (sent, len(data), patience), data[:sent])
        elif still >= listen:
            return lost
        if len(new) == isa.FIFO_DEPTH:
            still += FULL           # it was full: look again at once, and still come to an end
            continue
        host.link.wait(STEP)
        still += STEP


def text_bytes(text):
    """'CAT' -> b'CAT'"""
    if not text.isascii():
        raise run.RunError("%r has a letter that is not ASCII, so it is no single byte" % text)
    return text.encode("ascii")


def shown(data):
    """Bytes in hex, and as text where all of them are letters, digits or signs."""
    data = bytes(data)
    plain = data.isascii() and data.decode("ascii").isprintable()
    return " ".join("%02X" % b for b in data) + ('   "%s"' % data.decode("ascii") if plain else "")


def on_the_board(name, work):
    """Open the port, call work(host) and close the port again. work returns the exit code: 0 as expected, 1 not.
    2 is for a port that cannot be opened and a question that nobody can answer. Ctrl-C ends the work, not in error."""
    try:
        port = open_serial(name)
    except ImportError:
        print("pyserial is not installed in this Python: pip install pyserial")
        return 2
    except OSError as e:
        print("cannot open %s: %s" % (name, e))
        return 2
    try:
        return work(Host(SerialLink(port)))
    except HostError as e:
        print("failed: %s" % e)
        return 1
    except EOFError:
        print("\nNo Enter can be read here: say --yes when the switches and wires are set.")
        return 2
    except KeyboardInterrupt:
        print()
        return 0
    finally:
        port.close()


def session(host, prog, title, data=None, eng=0, clkdiv=None, listen=LISTEN):
    """What the command does once the port is open. data None: ask for lines."""
    host.reset()
    host.load(prog, eng, **({} if clkdiv is None else {"CLKDIV": clkdiv}))
    host.start(eng)
    print("%s: %d words are in engine %d, and it runs." % (title, len(prog.words), eng))

    def send(data):
        try:
            got, lost = exchange(host, data, eng, listen, PATIENCE)
        except HostError as e:
            if e.popped:
                print("  back %s" % shown(e.popped))
            raise
        if data:
            print("  sent %s" % shown(data))
        if got:
            print("  back %s" % shown(got))
        if lost:
            print("  The chip lost bytes: the program made them faster than this command took them.")

    if data is not None:
        send(data)
        return 0
    print("Type letters and press Enter to send them. An empty line ends.")
    send(b"")                       # a program may give something before it takes anything
    while True:
        try:
            line = input("> ")
        except EOFError:
            line = ""
        if not line:
            send(b"")
            return 0
        try:
            send(text_bytes(line))
        except run.RunError as e:
            print("  nothing was sent: %s" % e)


def main(argv=None):
    import argparse

    def taking(convert):
        def typed(text):
            try:
                return bytes(convert(text))
            except run.RunError as e:
                raise argparse.ArgumentTypeError(str(e)) from None
        return typed

    ap = argparse.ArgumentParser(prog="python -m mockingbird.load", description="Load a program onto the board, send "
                                 "it bytes and show what it gives back. sw[0] and sw[3] have to be down. Put sw[1] up "
                                 "only for a program that is meant for the board's flash.")
    ap.add_argument("--port", required=True, help="the board's serial port, such as COM5 or /dev/ttyUSB1")
    ap.add_argument("file", help="the program, such as programs/uart_tx.s")
    ap.add_argument("--engine", type=int, choices=range(4), default=0, help="0 to 3, 0 if left out")
    ap.add_argument("--clkdiv", type=int, help="CLKDIV, if not the program's own")
    ap.add_argument("--push", dest="data", action="append", type=taking(run.byte_list), metavar="BYTES",
                    help='numbers to send, such as "3 0x9F 0 0"')
    ap.add_argument("--text", dest="data", action="append", type=taking(text_bytes), help="letters to send")
    ap.add_argument("--listen", type=float, default=LISTEN, metavar="SECONDS",
                    help="how long to wait for bytes from the program after the last one was sent, %g if left out" % LISTEN)
    args = ap.parse_args(argv)
    if args.clkdiv is not None and not 1 <= args.clkdiv <= 0xFFFF:
        ap.error("--clkdiv is 1 to 65535")
    try:
        prog = asm.assemble(Path(args.file).read_text(encoding="utf-8"))
    except OSError as e:
        print("cannot read %s: %s" % (args.file, e.strerror))
        return 2
    except asm.AsmError as e:
        print("%s does not assemble: %s" % (args.file, e))
        return 2
    data = None if args.data is None else b"".join(args.data)
    return on_the_board(args.port, lambda host: session(host, prog, Path(args.file).name, data, args.engine,
                                                        args.clkdiv, args.listen))


if __name__ == "__main__":
    raise SystemExit(main())
