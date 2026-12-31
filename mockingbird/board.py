"""The board steps for the Arty A7 of docs/arty-brief.md, as functions. Each
takes a Host (mockingbird/host.py), does one thing with the chip and with what
the board has on its pins, and returns (ok, data, verdict): whether the board
showed what the brief says it should, the bytes that came back, and one plain
sentence. No function prints. Written by Claude Code; see docs/ai-use.md.

    python -m mockingbird.board --port NAME STEP

runs a step on the real board and prints its result. STEP is identify, wire,
echo, flash or phy; --help has the rest. The command says which switches and
wires the step needs and waits for Enter before it starts.

Every step begins with a reset of the chip, so each stands alone and none
depends on what ran before it. Like host.py, the functions keep to what
MicroPython has: the assembler and the command line are imported only where
they are used."""
from . import isa, mdio
from .host import Host, HostError, SerialLink, open_serial

CLOCK_HZ = 50000000     # the chip's clock on the Arty
BAUD = 115200
UART_TICKS = 8          # engine ticks per bit in uart_tx.s and uart_rx.s
SPI_TICKS = 6           # and in spi_master.s
TX_ENG, RX_ENG = 0, 1   # the UART pair; every other step uses engine 0
WIRE_POLLS = 8          # batches of POPs that may bring nothing before the wire counts as missing
MDIO_FRAME = 0.0001     # seconds, longer than one read: 66 bits of at most 6 ticks of 120 ns

FLASH_IDS = ((b"\x20\xBA\x18", "a Micron N25Q128A"),
             (b"\x01\x20\x18", "a Spansion S25FL128S or S25FL127S"))
PHY_ID = (0x2000, 0x5C90)       # registers 2 and 3 of the TI DP83848J


def _hex(data):
    return " ".join(["%02X" % b for b in data]) or "nothing"


def program(name):
    """programs/<name>.s assembled: something with .words and .cfg for Host.load."""
    from pathlib import Path
    from . import asm
    return asm.assemble((Path(__file__).resolve().parents[1] / "programs" / (name + ".s")).read_text())


def identify(host):
    """Reset the chip. All four engines must answer 6D 10 00."""
    idle = bytes([isa.HOST_ID, isa.ST_TX_EMPTY, 0])
    try:
        host.reset()
    except HostError as e:
        return False, b"", str(e)
    return True, idle, "all four engines answered %s after a reset" % _hex(idle)


# ---- UART: uart_tx.s on engine 0 sends on output 0, uart_rx.s on engine 1 listens on input 1
def _uart_pair(host):
    """Reset, then load both programs for 115200 baud. -> (CLKDIV, seconds per byte, bit rate)"""
    div, rate, _ = isa.clkdiv_for(CLOCK_HZ, BAUD, UART_TICKS)
    host.reset()
    host.load(program("uart_tx"), TX_ENG, CLKDIV=div)
    host.load(program("uart_rx"), RX_ENG, CLKDIV=div)
    return div, 10.0 / rate, rate


def _start_pair(host, byte):
    host.start(TX_ENG)
    host.link.wait(byte)        # the transmitter's line is high before the receiver looks at it
    host.start(RX_ENG)


def uart_wire(host, data=b"Mockingbird"):
    """With a wire from jd[0] to jc[1] and sw[0] down: send data from engine 0
    and read it back through engine 1, a FIFO's worth at a time."""
    data, got = bytes(data), b""
    _, byte, rate = _uart_pair(host)
    _start_pair(host, byte)
    for i in range(0, len(data), isa.FIFO_DEPTH):
        chunk = data[i:i + isa.FIFO_DEPTH]
        host.send(chunk, TX_ENG)
        host.link.wait((len(chunk) + 2) * byte)
        try:
            got += host.receive(len(chunk), RX_ENG, WIRE_POLLS)
        except HostError as e:
            got += e.moved
            break
    if got == data:
        return True, got, "%d bytes left jd[0] and came back on jc[1] at %d baud" % (len(data), round(rate))
    if not got:
        return False, got, "nothing came back on jc[1]: is the wire from jd[0] to jc[1] there, and is sw[0] down?"
    return False, got, "sent %s on jd[0] and got %s back on jc[1]" % (_hex(data), _hex(got))


def uart_echo_setup(host):
    """With sw[0] down: load the UART pair, link the receiver's RX FIFO to the
    transmitter's TX FIFO and start both. With sw[0] up the chip then echoes
    a terminal at 115200 baud with no host in the loop."""
    _, byte, rate = _uart_pair(host)
    host.link_engines(TX_ENG, RX_ENG)
    _start_pair(host, byte)
    st = bytes([host.status(TX_ENG), host.status(RX_ENG)])
    if st[0] & st[1] & isa.ST_RUNNING:
        return True, st, ("engines %d and %d run the echo at %d baud: push sw[0] up and open the port at %d"
                          % (TX_ENG, RX_ENG, round(rate), BAUD))
    return False, st, "engines %d and %d answered status %s after their start: RUNNING is not set" % (TX_ENG, RX_ENG, _hex(st))


def uart_echo(port, data=b"Mockingbird"):
    """The terminal's half of the echo, after uart_echo_setup and with sw[0]
    up. port is the serial port at 115200 baud, not a Host: the bridge is deaf
    now, and the chip sends back what it hears."""
    data, got = bytes(data), b""
    port.reset_input_buffer()
    port.write(data)
    while len(got) < len(data):
        more = port.read(len(data) - len(got))
        if not more:
            break
        got += more
    if got == data:
        return True, got, "%d bytes went to the chip at %d baud and came back" % (len(data), BAUD)
    if not got:
        return False, got, "no echo: is sw[0] up, and did the echo setup run while it was down?"
    return False, got, "sent %s and the echo was %s" % (_hex(data), _hex(got))


# ---- the flash, with spi_master.s
def flash_id(host, clkdiv=None):
    """With sw[1] up: command 9F to the board's flash, read only. -> the three
    ID bytes. clkdiv slows the SPI clock down (50 MHz / 6 / clkdiv); left out,
    it is the program's own."""
    prog = program("spi_master")
    div = prog.cfg.get("CLKDIV", 1) if clkdiv is None else clkdiv
    host.reset()
    host.load(prog, 0, CLKDIV=div)
    host.start(0)
    host.send([3, 0x9F, 0, 0, 0], 0)                    # byte count - 1, the command, three bytes to clock the ID out
    host.link.wait(4 * 8 * SPI_TICKS * div / CLOCK_HZ)
    ident = host.receive(4, 0)[1:]                      # the first byte came in while the command went out
    for known, name in FLASH_IDS:
        if ident == known:
            return True, ident, "the flash answered %s: %s" % (_hex(ident), name)
    if ident in (b"\xFF\xFF\xFF", b"\x00\x00\x00"):
        return False, ident, ("no flash answered: its data line stayed %s. Is sw[1] up? Then doubt the flash "
                              "clock's pin, L16" % ("high" if ident[0] else "low"))
    return False, ident, ("the flash's data line gave %s at CLKDIV %d, and the brief knows %s and %s: try a larger CLKDIV"
                          % (_hex(ident), div, _hex(FLASH_IDS[0][0]), _hex(FLASH_IDS[1][0])))


# ---- the PHY, with mdio_controller.s
def phy_read(host, regs, addr=1):
    """With sw[2] up: read PHY registers over MDIO. -> their 16-bit values, in order."""
    host.reset()
    host.load(program("mdio_controller"), 0)
    host.start(0)
    values = []
    for reg in regs:
        host.send(mdio.read_frame(addr, reg), 0)
        host.link.wait(MDIO_FRAME)
        hi, lo = host.receive(2, 0)
        values.append(hi << 8 | lo)
    return values


def phy_id(host, addr=1):
    """With sw[2] up: the PHY's identifier, registers 2 and 3. -> their four bytes."""
    values = tuple(phy_read(host, (2, 3), addr))
    data, said = bytes([values[0] >> 8, values[0] & 255, values[1] >> 8, values[1] & 255]), "%04X %04X" % values
    if values == PHY_ID:
        return True, data, "the PHY at address %d answered %s: the DP83848J" % (addr, said)
    if values == (0xFFFF, 0xFFFF):
        return False, data, "no PHY answered at address %d: MDIO stayed high. Is sw[2] up?" % addr
    return False, data, "registers 2 and 3 at address %d read %s where %04X %04X belong" % ((addr, said) + PHY_ID)


# ---- the command line
DOWN = "Set all four switches down."
NEEDS = {"identify": DOWN,
         "wire": DOWN + " Put a wire from jd[0] to jc[1].",
         "echo-setup": DOWN,
         "echo-check": "Push sw[0] up: the serial port then belongs to the chip.",
         "flash": "Push sw[1] up and leave the other three down.",
         "phy": "Push sw[2] up and leave the other three down."}


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python -m mockingbird.board",
                                 description="Run one board step of docs/arty-brief.md on the Arty and print what came back.")
    ap.add_argument("--port", required=True, help="the board's serial port, such as COM5 on Windows or /dev/ttyUSB1 on Linux")
    ap.add_argument("--clkdiv", type=int, help="flash: CLKDIV for the SPI master (left out: the program's own)")
    ap.add_argument("--yes", action="store_true", help="the switches and wires are set: do not wait for Enter")
    ap.add_argument("step", choices=["identify", "wire", "echo", "echo-setup", "echo-check", "flash", "phy"],
                    help="echo is echo-setup, then sw[0] up, then echo-check")
    args = ap.parse_args(argv)
    if args.step == "echo" and args.yes:
        print("echo waits for sw[0] in the middle. Without Enter, run echo-setup, move the switch, then run echo-check.")
        return 2
    try:
        port = open_serial(args.port)
    except ImportError:
        print("pyserial is not installed in this Python: pip install pyserial")
        return 2
    except OSError as e:
        print("cannot open %s: %s" % (args.port, e))
        return 2
    host = Host(SerialLink(port))

    def echo_check():
        port.baudrate = BAUD
        return uart_echo(port)

    run = {"identify": lambda: identify(host), "wire": lambda: uart_wire(host),
           "echo-setup": lambda: uart_echo_setup(host), "echo-check": echo_check,
           "flash": lambda: flash_id(host, args.clkdiv), "phy": lambda: phy_id(host)}
    part = args.step
    try:
        for part in (("echo-setup", "echo-check") if args.step == "echo" else (args.step,)):
            print(NEEDS[part])
            if not args.yes:
                input("Then press Enter. ")
            ok, data, verdict = run[part]()
            print("%s: %s" % (part, "as expected" if ok else "NOT as expected"))
            print("  bytes: " + _hex(data))
            print("  " + verdict)
            if part == "echo-check":
                print("Put sw[0] back down.")
            if not ok:
                return 1
    except HostError as e:
        print("%s: failed" % part)
        print("  " + str(e))
        return 1
    except EOFError:
        print("\nNo Enter can be read here: say --yes when the switches and wires are set.")
        return 2
    finally:
        port.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
