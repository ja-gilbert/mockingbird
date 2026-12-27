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
chip.pins.oe and call chip.set_input()."""
import heapq

from mockingbird import isa, model

CLOCK_HZ = 50_000_000
BYTE = 500              # clocks per serial byte at 1,000,000 baud: ten bits of 50 clocks
BREAK = 50_000          # the line low for this long is a break: 1 ms
AFTER_BREAK = 5_000     # a command this long after a break gets its reply: 100 us
WINDOW = 64             # commands in a row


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
        self.chip = model.Chip(4)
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

    # ---- the port, as pyserial has it
    def write(self, data):
        data = bytes(data)
        if not data or len(data) % 3:
            raise Misuse(f"a write of {len(data)} bytes: not whole commands of three bytes")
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
        self.breaks += 1
        self.chip = model.Chip(4)       # the model has no reset: a new chip is a chip after reset
        self._events.clear()            # nothing more is sent, and frames on their way are lost
        self._half.clear()              # a half command is forgotten
        self._owed = len(self._rx)
        self.now += clocks              # the chip is held in reset: nothing to clock
        self._line = self._port = self._tx = self.now
        self._quiet = self.now + AFTER_BREAK

    def reset_input_buffer(self):
        self._owed -= len(self._rx)
        self._rx.clear()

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

        def apply():
            e = self.chip.engines[eng]
            if cmd == isa.CMD_PROG:
                e.host_prog(data)
            elif cmd == isa.CMD_CFG:
                e.host_cfg(reg, data)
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
                    for device in self.devices:
                        device(self.chip)
                    self.chip.clock()
            else:
                self.chip.clock(stop - self.now)
            self.now = stop
