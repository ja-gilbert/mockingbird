"""Two parts on the breadboard, from the PC's side: a 24LC256 memory on I2C and
a DS18B20 thermometer on 1-Wire. Written by Claude; see docs/ai-use.md.

    python -m mockingbird.parts --port NAME memory --text HELLO
    python -m mockingbird.parts --port NAME thermometer

memory reads what the first cells hold, writes the text there and reads it
back. What was there is lost. thermometer measures again and again until
Ctrl-C, about once a second. All switches are down for both.

    24LC256   SDA on ja[0] and SCL on ja[1], each with 4.7 kohm to 3.3 V. A0,
              A1, A2, WP and VSS to ground, VCC to 3.3 V
    DS18B20   DQ on ja[5] with 4.7 kohm to 3.3 V. VDD to 3.3 V, GND to ground

The chip runs programs/i2c_pump.s or programs/onewire.s as they are, on engine
0. Everything above single bytes is done here, by the data sheets: Microchip
DS20001203 (control byte, page write, acknowledge polling, sequential read)
and the DS18B20's (Convert T, Read Scratchpad, Read Power Supply, the CRC, the
bits that fewer than 12 leave undefined)."""
from . import isa, onewire
from .board import DOWN, program
from .host import HostError
from .load import on_the_board, shown, text_bytes
from .run import RunError

# ---- the 24LC256, with i2c_pump.s
START, STOP = 9, 0                  # its commands; 1 to 8 shift that many bits
CONTROL = 0xA0                      # 1010, then A2 A1 A0 all at ground, then 0 for a write
PAGE = 64                           # bytes that one write may have, from the start of a page
SETTLED = 0.005                     # seconds in which the program plays all that its FIFO can hold, if SCL lets it
WRITE_TRIES = 20                    # looks at a memory that is busy writing, 1 ms apart: the data sheet allows it 5 ms


def _byte_out(byte):
    return [8, byte, 1, 0x80], 2    # eight bits, then SDA let go for the memory's ACK: the echo and that bit come back


def _byte_in(last):
    return [8, 0xFF, 1, 0x80 if last else 0x00], 2      # eight bits let go, then ACK, or NACK after the last


def _play(host, steps):
    """steps: (bytes for the program, how many it gives back). -> all that it gave back, in order."""
    got, out, back = b"", [], 0
    for push, pops in [*steps, (None, 0)]:
        if push is None or len(out) + len(push) > isa.FIFO_DEPTH:
            host.send(out, 0)
            got += host.receive(back, 0)
            out, back = [], 0
        out += push or []
        back += pops
    return got


def _write(host, at, data):
    """-> whether the memory acknowledged every byte"""
    sent = [CONTROL, at >> 8, at & 0xFF, *data]
    got = _play(host, [([START], 0), *[_byte_out(b) for b in sent], ([STOP], 0)])
    return not any(got[1::2])


def _read(host, at, n):
    """-> n bytes, or None when nobody answers, or not before its write is over"""
    steps = [([START], 0), _byte_out(CONTROL), _byte_out(at >> 8), _byte_out(at & 0xFF), ([START], 0), _byte_out(CONTROL | 1),
             *[_byte_in(k == n - 1) for k in range(n)], ([STOP], 0)]
    for _ in range(WRITE_TRIES):
        got = _play(host, steps)
        if not any(got[1:8:2]):     # the ACKs of both control bytes and the address
            return got[8::2]
        host.link.wait(0.001)
    return None


def memory(host, data=b"Mockingbird", at=0):
    """Write data to the 24LC256 from cell at on, which begins a page, and read it back. -> what was read"""
    data = bytes(data)
    if not 1 <= len(data) <= PAGE or at % PAGE:
        raise ValueError("1 to %d bytes from the start of a page" % PAGE)
    host.reset()
    host.load(program("i2c_pump"), 0)
    host.start(0)
    try:
        before = _read(host, at, len(data))
        if before is None:
            return False, b"", ("no memory answers. Is it powered, are A0, A1 and A2 at ground, and SDA on ja[0] and "
                                "SCL on ja[1]? programs/i2c_line_check.s tells more")
        taken = _write(host, at, data)
        after = _read(host, at, len(data)) if taken else None
    except HostError:
        host.link.wait(SETTLED)
        # Stalled with commands left is the wait for SCL. At its PULL the program is stalled too, but has none left.
        if host.status(0) & (isa.ST_STALLED | isa.ST_TX_EMPTY) == isa.ST_STALLED:
            return False, b"", ("SCL stays low, so the program waits for it. Is there a resistor from ja[1] to 3.3 V, "
                                "and is the memory powered?")
        raise
    if after is None:
        return False, b"", "the memory answered a read and then refused the write: is a wire loose?"
    if after != data:
        kept = ", which is what it held before: is WP at ground?" if after == before else ", and held %s before" % shown(before)
        return False, after, "wrote %s and read back %s%s" % (shown(data), shown(after), kept)
    if before == data:
        return True, after, "the memory holds %s. It did before this write too, so take another text to see it change" % shown(after)
    return True, after, "the memory held %s. Written and read back: %s" % (shown(before), shown(after))


# ---- the DS18B20, with onewire.s
CONVERT, SCRATCHPAD, POWER = 0x44, 0xBE, 0xB4
SLOWEST = 1.0                       # seconds: the data sheet allows a conversion 750 ms
POLL = 0.01                         # seconds between two looks at a sensor that is measuring
POWER_UP = 0x0550                   # 85 degrees: what it holds before its first measurement
BAD_IN_A_ROW = 3

NOBODY = "no sensor answers. Is DQ on ja[5], with a resistor to 3.3 V, and is the sensor powered?"
STUCK = "the wire stays low. Is there a resistor from ja[5] to 3.3 V, and is the sensor the right way round?"


class _Wrong(Exception):
    """A session on the wire that failed, in words."""


def _wire(host, *command):
    """One command of onewire.s -> the byte that comes back"""
    host.send(command, 0)
    return host.receive(1, 0)[0]


def _ask(host, command, n=0):
    """Reset, Skip ROM, a function command. -> the n bytes that the sensor sends then"""
    answer = _wire(host, *onewire.RESET)
    if answer != onewire.PRESENT:
        raise _Wrong(STUCK if answer == onewire.STUCK else NOBODY)
    _wire(host, 8, onewire.SKIP_ROM)
    _wire(host, 8, command)
    return bytes([_wire(host, *onewire.READ) for _ in range(n)])


def _bit(host):
    """One read slot"""
    return _wire(host, 1, 1) >> 7


def celsius(pad):
    """The scratchpad's nine bytes -> degrees. The sensor counts sixteenths; with 9, 10 or 11 bits it leaves the
    lowest three, two or one undefined, and they are 0 here."""
    unused = 3 - (pad[4] >> 5 & 3)
    return (int.from_bytes(pad[:2], "little", signed=True) >> unused << unused) / 16


def start_thermometer(host):
    """Load the program and ask the sensor how it is powered. -> a sentence if it cannot measure, or None"""
    host.reset()
    host.load(program("onewire"), 0)
    host.start(0)
    try:
        _ask(host, POWER)
        if not _bit(host):
            return "the sensor has no supply of its own and would measure wrong: put its VDD on 3.3 V"
    except _Wrong as e:
        return str(e)
    return None


def measure(host):
    """One measurement after start_thermometer(). -> (ok, the scratchpad, a sentence)"""
    try:
        _ask(host, CONVERT)
        waited = 0.0
        while not _bit(host):
            if waited >= SLOWEST:
                return False, b"", "the sensor was still measuring after %g s" % SLOWEST
            host.link.wait(POLL)
            waited += POLL
        pad = _ask(host, SCRATCHPAD, 9)
    except _Wrong as e:
        return False, b"", str(e)
    if onewire.crc8(pad) or not any(pad):
        return False, pad, "the sensor sent %s, and the CRC is wrong: a loose wire, or two sensors on it" % shown(pad)
    if int.from_bytes(pad[:2], "little") == POWER_UP:
        return False, pad, "85 degrees is what the sensor says before it has measured: did it lose its supply?"
    c = celsius(pad)
    return True, pad, "%.1f C   %.1f F" % (c, c * 9 / 5 + 32)


def thermometer(host):
    """Start the sensor and measure once."""
    wrong = start_thermometer(host)
    return (False, b"", wrong) if wrong else measure(host)


# ---- the command line
NEEDS = {"memory": DOWN + " The 24LC256: SDA on ja[0], SCL on ja[1], 4.7 k from each to 3.3 V.",
         "thermometer": DOWN + " The DS18B20: DQ on ja[5], 4.7 k from it to 3.3 V, VDD on 3.3 V."}


def main(argv=None):
    import argparse

    def page(text):
        try:
            data = text_bytes(text)
        except RunError as e:
            raise argparse.ArgumentTypeError(str(e)) from None
        if not 1 <= len(data) <= PAGE:
            raise argparse.ArgumentTypeError("1 to %d letters" % PAGE)
        return data

    def many(text):
        if not text.isdecimal() or not int(text):
            raise argparse.ArgumentTypeError("a number from 1 on")
        return int(text)

    ap = argparse.ArgumentParser(prog="python -m mockingbird.parts", description="Write and read a 24LC256 memory, or "
                                 "read a DS18B20 thermometer, on the Arty.")
    ap.add_argument("--port", required=True, help="the board's serial port, such as COM5 or /dev/ttyUSB1")
    ap.add_argument("--yes", action="store_true", help="the switches and wires are set: do not wait for Enter")
    ap.add_argument("--text", type=page, default=b"Mockingbird", help="memory: what to write, up to %d letters" % PAGE)
    ap.add_argument("--count", type=many, help="thermometer: how many times to measure. Left out: until Ctrl-C")
    ap.add_argument("part", choices=["memory", "thermometer"])
    args = ap.parse_args(argv)

    def work(host):
        print(NEEDS[args.part])
        if not args.yes:
            input("Then press Enter. ")
        if args.part == "memory":
            ok, _, verdict = memory(host, args.text)
            print(("" if ok else "NOT as expected: ") + verdict)
            return 0 if ok else 1
        wrong = start_thermometer(host)
        if wrong:
            print("NOT as expected: " + wrong)
            return 1
        done = bad = 0
        while done != args.count:
            ok, _, verdict = measure(host)
            print(verdict)
            done, bad = done + 1, 0 if ok else bad + 1
            if bad == BAD_IN_A_ROW:
                break
        return 1 if bad else 0

    return on_the_board(args.port, work)


if __name__ == "__main__":
    raise SystemExit(main())
