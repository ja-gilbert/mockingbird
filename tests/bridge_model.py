"""The other end of mockingbird.host.SerialLink for tests without a simulator:
a serial port that behaves as docs/arty-brief.md says the bridge does, with
the reference model of the chip behind it. Written by Claude Code; see
docs/ai-use.md.

Time is counted in chip clocks. A byte from the PC takes `byte` clocks on the
line. The third byte of a command starts a frame of `frame` clocks on the host
port as soon as the port is free, and the frame's effect on the chip follows
model.Host: accepted or refused by the FIFO state at the status latch, applied
after the 24th bit. The three reply bytes follow when the frame is over and
the reply before them has left. The model is clocked for all the time that
passes: while read() waits for bytes, in sleep(), and never in write(), which
only puts bytes on the line.

The brief promises 64 commands in a row, whole commands, a reset for a break
of 1 ms or more and a reply from 100 us after it. A driver that asks for more
gets Misuse, which fails its test.

A device is anything callable with the chip: attach(device) has it called
once per clock, before the clock edge, where it can read chip.pins.out and
chip.pins.oe and call chip.set_input().

The board around the chip, as the brief has it. sw holds the four switches,
1 for up. With sw[0] or sw[3] up the bridge is not the chip's host: a break
resets nothing, and a command is Misuse. The pins with a pull-up (jc[0] to
jc[4] on inputs 0 to 4, ja on pads 8 to 15) read 1 on every clock unless a
device says otherwise. The board's parts are the devices at the end of this
file: Wire, Terminal, BoardFlash and BoardPhy, each of which attaches itself
and follows its switch."""
import heapq
from collections import deque

from mockingbird import isa, mdio, model, uart

CLOCK_HZ = 50_000_000
BYTE = 500              # clocks per serial byte at 1,000,000 baud: ten bits of 50 clocks
BREAK = 50_000          # the line low for this long is a break: 1 ms
AFTER_BREAK = 5_000     # a command this long after a break gets its reply: 100 us
WINDOW = 64             # commands in a row
PULLUPS = 0xFF1F        # inputs 0 to 4 and pads 8 to 15: a pin with nothing on it reads 1


class Misuse(Exception):
    """The driver did something the brief does not promise will work."""


class BridgePort:
    def __init__(self, frame=400, byte=BYTE, timeout=0.001, stray=b""):
        """frame: clocks from one CS falling edge to the next, model.Host.FRAME
        (196) or more. byte: clocks per byte from the PC. timeout: seconds a
        read() waits. stray: bytes of a command an earlier session left half sent."""
        assert frame >= model.Host.FRAME, "the host port cannot run a frame that short"
        self.frame, self.byte, self.timeout = frame, byte, timeout
        self.latch = frame * model.Host.LATCH // model.Host.FRAME
        self.apply = frame * model.Host.APPLY // model.Host.FRAME
        self.sw = [0, 0, 0, 0]      # the four switches, 1 for up
        self.chip = self._chip()
        self.devices = []
        self.now = 0
        self.breaks = 0             # breaks that reset the chip
        self.written = []           # every write(), as bytes
        self.refused = 0            # PUSH frames that found the TX FIFO full
        self.popped = []            # (eng, byte) of every POP frame that took a byte
        self.most_in_flight = 0
        self._half = bytearray(stray)
        self._events, self._seq = [], 0
        self._rx = bytearray()      # reply bytes that have reached the PC
        self._owed = 0              # reply bytes the PC has not taken yet, on their way or in _rx
        self._line = self._port = self._tx = self._quiet = 0    # the clock from which each is free

    def attach(self, device):
        self.devices.append(device)

    def _chip(self):
        chip = model.Chip(4)
        chip.pins.inp = PULLUPS
        return chip

    def _deaf(self):
        return self.sw[0] or self.sw[3]

    # ---- the port, as pyserial has it
    def write(self, data):
        data = bytes(data)
        if not data or len(data) % 3:
            raise Misuse(f"a write of {len(data)} bytes: not whole commands of three bytes")
        if self._deaf():
            raise Misuse(f"a command with sw[{0 if self.sw[0] else 3}] up: the bridge is not the chip's host then")
        flying = -(-self._owed // 3) + len(data) // 3
        if flying > WINDOW:
            raise Misuse(f"{flying} commands on their way: the bridge promises {WINDOW} in a row")
        t = max(self.now, self._line)
        if t < self._quiet:
            raise Misuse(f"a command {t - self._quiet + AFTER_BREAK} clocks after a break: "
                         "the bridge promises a reply from 100 us (5,000 clocks) after it")
        self.written.append(data)
        self.most_in_flight = max(self.most_in_flight, flying)
        for b in data:
            t += self.byte
            self._half.append(b)
            if len(self._half) == 3:
                self._command(t, int.from_bytes(self._half, "big"))
                self._half.clear()
        self._line = t
        return len(data)

    def read(self, n):
        """Up to n reply bytes; fewer when timeout seconds pass first."""
        deadline = self.now + round(self.timeout * CLOCK_HZ)
        self._run(self.now)
        while len(self._rx) < n and self.now < deadline:
            self._run(min(deadline, self._events[0][0]) if self._events else deadline)
        out = bytes(self._rx[:n])
        del self._rx[:n]
        self._owed -= len(out)
        return out

    def send_break(self, seconds):
        clocks = round(seconds * CLOCK_HZ)
        if clocks < BREAK:
            raise Misuse(f"a break of {clocks} clocks: the bridge promises a reset from 1 ms (50,000 clocks)")
        if self._deaf():                # the break resets nothing: time passes
            self._run(self.now + clocks)
            return
        self.breaks += 1
        self.chip = self._chip()        # the model has no reset: a new chip is a chip after reset
        self._events.clear()            # nothing more is sent, and frames on their way are lost
        self._half.clear()              # a half command is forgotten
        self._owed = len(self._rx)
        self.now += clocks              # the chip is held in reset: nothing to clock
        self._line = self._port = self._tx = self.now
        self._quiet = self.now + AFTER_BREAK

    def reset_input_buffer(self):
        self._owed -= len(self._rx)
        self._rx.clear()

    def close(self):
        pass

    def sleep(self, seconds):
        """For SerialLink(port, sleep=port.sleep): let time pass on the chip."""
        self._run(self.now + round(seconds * CLOCK_HZ))

    # ---- the bridge
    def _command(self, t, word):
        """The frame of a command whose last byte ended at clock t, and its reply."""
        cmd, eng, reg, data = word >> 21, (word >> 19) & 3, (word >> 16) & 7, word & 0xFFFF
        start = max(t, self._port)
        self._port = start + self.frame
        send = max(self._port, self._tx)
        self._tx = send + 3 * BYTE
        self._owed += 3
        reply, ok = [isa.HOST_ID, 0, 0], False

        def latch():
            nonlocal ok
            e = self.chip.engines[eng]
            st = reply[1] = e.status()
            reply[2] = e.rx[0] if st & isa.ST_RX_VALID else 0   # the documents give no head for an empty FIFO
            ok = not st & isa.ST_TX_FULL if cmd == isa.CMD_PUSH else bool(st & isa.ST_RX_VALID)
            if cmd == isa.CMD_PEEK:                             # the read-back register in place of both bytes,
                reply[1:] = self.chip.peeked >> 8, self.chip.peeked & 0xFF      # as it is before this frame's read
            if cmd == isa.CMD_MEM:                              # the frame memory's state, a pointer, or status and PC
                memory = self.chip.memory
                word = memory.reply(eng)[reg]
                reply[1:] = word >> 8, word & 0xFF
                ok = (not memory.mstat() & isa.MS_FULL if reg == isa.MEM["PUT"]
                      else bool(memory.mstat() & isa.MS_VALID) if reg == isa.MEM["GET"] else None)

        def apply():
            e = self.chip.engines[eng]
            if cmd == isa.CMD_PROG:
                e.host_prog(data)
            elif cmd == isa.CMD_CFG:
                e.host_cfg(reg, data)
            elif cmd == isa.CMD_CFG2:
                e.host_cfg2(reg, data)
            elif cmd == isa.CMD_PEEK:
                self.chip.peek(eng)
            elif cmd == isa.CMD_MEM:
                self.chip.memory.command(reg, data, ok)
            elif cmd == isa.CMD_PUSH and ok:
                e.push(data)
            elif cmd == isa.CMD_PUSH:
                self.refused += 1
            elif cmd == isa.CMD_POP and ok:
                self.popped.append((eng, e.pop()))

        self._at(start + self.latch, latch)
        self._at(start + self.apply, apply)
        for k in range(3):
            self._at(send + BYTE * (k + 1), lambda k=k: self._rx.append(reply[k]))

    def _at(self, t, action):
        heapq.heappush(self._events, (t, self._seq, action))
        self._seq += 1

    def _run(self, until):
        """Clock the chip up to clock `until`. What is due at clock t happens
        before the chip's clock edge t, as model.Host.clock() comes before
        Chip.clock()."""
        ev = self._events
        while True:
            while ev and ev[0][0] <= self.now:
                heapq.heappop(ev)[2]()
            if self.now >= until:
                return
            stop = min(until, ev[0][0]) if ev else until
            if self.devices:
                for _ in range(stop - self.now):
                    self.chip.pins.inp |= PULLUPS
                    for device in self.devices:
                        device(self.chip)
                    self.chip.clock()
            else:
                self.chip.clock(stop - self.now)
            self.now = stop


# ---- the board's parts, as devices
class Wire:
    """A wire from jd[0] to jc[1]: chip output 0 into chip input 1, which is
    jc[1] only while sw[0] is down."""

    def __init__(self, port):
        self.port = port
        port.attach(self)

    def __call__(self, chip):
        if not self.port.sw[0]:
            chip.set_input(1, chip.pins.out & 1)


class Terminal:
    """A UART peer at 115200 baud on the PC's end of the serial pins, shaped
    like a port for board.uart_echo. While sw[0] is up, what it writes reaches
    chip input 1 and it hears chip output 0. While sw[0] is down the line is
    the bridge's: it hears an idle line, and a write is Misuse."""
    CPB = round(CLOCK_HZ / 115200)      # 434 clocks a bit: the PC's rate, where the chip's own is 432

    def __init__(self, port, timeout=0.01):
        self.port, self.timeout = port, timeout
        self.heard = []                 # the PC's receive line, one level per clock
        self._out, self._taken = deque(), 0
        port.attach(self)

    def __call__(self, chip):
        up = self.port.sw[0]
        if up:
            chip.set_input(1, self._out.popleft() if self._out else 1)
        self.heard.append(chip.pins.out & 1 if up else 1)

    def write(self, data):
        if not self.port.sw[0]:
            raise Misuse("bytes at 115200 baud with sw[0] down: they would reach the bridge")
        self._out.extend(s for b in bytes(data) for s in uart.waveform(b, self.CPB))
        return len(data)

    def read(self, n):
        """Up to n bytes the chip sent; fewer when timeout seconds pass first."""
        end = self.port.now + round(self.timeout * CLOCK_HZ)
        while True:
            got = uart.decode(self.heard, self.CPB)[self._taken:]
            if len(got) >= n or self.port.now >= end:
                break
            self.port.sleep(10 * self.CPB / CLOCK_HZ)
        out = bytes(got[:n])
        self._taken += len(out)
        return out

    def reset_input_buffer(self):
        self._taken = len(uart.decode(self.heard, self.CPB))

    def close(self):
        pass


class BoardFlash:
    """The board's flash, a mockingbird.flash.Flash, behind sw[1]. Up: qspi_cs,
    qspi_sck and qspi_mosi carry outputs 2, 3 and 4 and input 0 gets qspi_miso,
    which reads 1 here while the flash drives nothing. Down: the flash sees
    qspi_cs 1 and qspi_sck and qspi_mosi 0, and input 0 is jc[0]."""

    def __init__(self, port, flash):
        self.port, self.flash = port, flash
        port.attach(self)

    def __call__(self, chip):
        out = chip.pins.out
        if not self.port.sw[1]:
            self.flash.step(1, 0, 0)
            return
        miso = self.flash.step(out >> 2 & 1, out >> 3 & 1, out >> 4 & 1)
        if miso is not None:
            chip.set_input(0, miso)


class BoardPhy:
    """The board's PHY, a mockingbird.mdio.Phy, behind sw[2]. Up: eth_mdc
    carries output 2 and eth_mdio is pad 8, driven while the pad's direction
    bit is set and read by the pad. Down: eth_mdc is 0, eth_mdio is let go,
    and pad 8 is ja[0]. The bus raises when the pad and the PHY both drive."""

    def __init__(self, port, phy):
        self.port, self.bus = port, mdio.Bus(phy)
        port.attach(self)

    def __call__(self, chip):
        pins = chip.pins
        if not self.port.sw[2]:
            self.bus.clock(0, None)
            return
        chip.set_input(8, self.bus.clock(pins.out >> 2 & 1, pins.out >> 8 & 1 if pins.oe & 1 else None))
