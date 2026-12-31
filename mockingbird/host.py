"""Host driver for the chip: the software side of the SPI host port, for a PC
and later a microcontroller. Written by Claude Code; see docs/ai-use.md.
Spec: docs/isa-v0.md ("Host port") with the version 1 changes in
docs/isa-v1.md, and docs/arty-brief.md ("The bridge") for the serial link.

Three layers, and only the lowest knows how bytes travel:

  a link      any object with frames(words) -> [(id, status, rx_head), ...],
              one per 24-bit frame and in order, the three bytes the chip
              answered; reset(), which resets the chip and leaves the link
              ready; and wait(seconds), which lets that much time pass.
  SerialLink  the link for the Arty's serial bridge, on a pyserial port.
  Host        the chip as a user sees it: reset, load, start, send, receive.

Host never sleeps and never reads a clock: every wait goes through the link,
so the same code runs on a PC, in a simulator and under MicroPython. For
MicroPython's sake this file imports isa and nothing else at the top, and
keeps to what that interpreter has."""
from . import isa

NENGINES = 4
POLLS = 200     # batches in a row that may move no byte before send or receive gives up

BOARD_CHECKS = ("Check on the board: is the bitstream loaded, are sw[0] and sw[3] down, "
                "and is this the right serial port?")


class HostError(Exception):
    """The link, the chip or the board did not do what the driver needs.
    moved holds the bytes a send or a receive did move before it gave up."""

    def __init__(self, message, moved=b""):
        super().__init__(message)
        self.moved = moved


def _hex(data):
    return " ".join("%02X" % b for b in data) or "nothing"


class SerialLink:
    """The link for the serial bridge of docs/arty-brief.md: a command is the
    three bytes of a frame, most significant first, and the reply is the three
    bytes the chip answered. port is shaped like a pyserial port: write(bytes),
    read(n) returning up to n bytes and fewer on a timeout, send_break(seconds)
    and reset_input_buffer().

    The bridge promises 64 commands in a row and no more, so frames() sends at
    most window commands and reads every reply before it sends more. sleep is
    the function wait() uses; left out, it is time.sleep."""

    def __init__(self, port, window=64, break_seconds=0.02, settle_seconds=0.001, sleep=None):
        self.port = port
        self.window = window
        self.break_seconds = break_seconds
        self.settle_seconds = settle_seconds    # the bridge answers from 100 us after a break
        self._sleep = sleep

    def wait(self, seconds):
        if self._sleep is None:
            import time
            self._sleep = time.sleep
        self._sleep(seconds)

    def reset(self):
        """A break resets the chip and the bridge. What was received until then
        is thrown away, and the first frame after it must be answered."""
        self.port.send_break(self.break_seconds)
        self.wait(self.settle_seconds)
        self.port.reset_input_buffer()
        self.frames([isa.host_frame(isa.CMD_STATUS, 0, 0, 0)])

    def frames(self, words):
        out = []
        for i in range(0, len(words), self.window):
            chunk = words[i:i + self.window]
            self.port.write(b"".join([w.to_bytes(3, "big") for w in chunk]))
            need, got = 3 * len(chunk), b""
            while len(got) < need:
                more = self.port.read(need - len(got))
                if not more:
                    raise HostError("the bridge answered %d of %d bytes (%s) to %d commands, the first %06X. %s"
                                    % (len(got), need, _hex(got[-6:]), len(chunk), chunk[0], BOARD_CHECKS))
                got += more
            for j in range(0, need, 3):
                out.append((got[j], got[j + 1], got[j + 2]))
        return out


def open_serial(name, timeout=0.5):
    """The port of the Arty's USB cable for SerialLink: 1,000,000 baud, 8N1.
    The only place pyserial is needed."""
    import serial
    return serial.Serial(name, baudrate=1000000, bytesize=8, parity="N", stopbits=1, timeout=timeout)


class Host:
    """The chip through a link. Method names follow SpiHost in test/test.py
    where the job is the same.

    room[eng] is how many places the driver knows are free in that engine's TX
    FIFO. A PUSH is accepted or refused by the FIFO as it is when its own frame
    runs, and the replies of a batch come back after the whole batch was sent:
    if pushes of bytes 1, 2, 3 travel together and the FIFO is full for 2 and
    has room again for 3, byte 3 is in the FIFO and 2 is not. So send() never
    has more pushes on their way than room[eng], and when it knows of no room
    it sends one push alone. Only the host fills an unlinked TX FIFO, so room
    is 16 after a reset, after CLR and after any reply that shows TX_EMPTY, one
    less for every accepted push, and unknown after a LINK write. The reply of
    a PEEK frame is a word of the program memory and no status (docs/isa-v1.md,
    "Reading the program memory back"), so room is not taken from it."""

    def __init__(self, link):
        self.link = link
        self.room = [0] * NENGINES

    # ---- frames
    def _word(self, cmd, eng, reg=0, data=0):
        if not 0 <= eng < NENGINES:
            raise HostError("engine %r: the chip has engines 0 to %d" % (eng, NENGINES - 1))
        return isa.host_frame(cmd, eng, reg, data)

    def _frames(self, words):
        """Send frames, check every reply's ID byte, keep room up to date."""
        replies = self.link.frames(words)
        if len(replies) != len(words):
            raise HostError("%d frames got %d replies" % (len(words), len(replies)))
        for w, r in zip(words, replies):
            if r[0] != isa.HOST_ID:
                raise HostError("frame %06X was answered %s: the first byte must be the chip's ID, %02X. %s"
                                % (w, _hex(r), isa.HOST_ID, BOARD_CHECKS))
            cmd, eng, reg, st = w >> 21, (w >> 19) & 3, (w >> 16) & 7, r[1]
            if cmd == isa.CMD_PEEK:
                continue                                # the read-back register: these two bytes are no status
            if st & isa.ST_TX_EMPTY and not st & isa.ST_TX_FULL:
                self.room[eng] = isa.FIFO_DEPTH         # empty before this frame's command ran
            if cmd == isa.CMD_PUSH:
                if not st & isa.ST_TX_FULL and self.room[eng]:
                    self.room[eng] -= 1
            elif cmd == isa.CMD_CFG and reg == isa.CFG["CTRL"] and w & isa.CTRL_CLR:
                self.room[eng] = isa.FIFO_DEPTH         # CLR empties the FIFOs
            elif cmd == isa.CMD_CFG and reg == isa.CFG["LINK"]:
                self.room[eng] = 0                      # a link fills this FIFO without the host
        return replies

    def xfer(self, cmd, eng=0, reg=0, data=0):
        """One 24-bit frame -> (id, status, rx_head). A PEEK frame has the
        read-back register in place of the last two: (id, bits 15:8, bits 7:0)."""
        return self._frames([self._word(cmd, eng, reg, data)])[0]

    # ---- the chip
    def reset(self):
        """Reset the chip and check that all four engines answer 6D 10 00."""
        self.link.reset()
        self.room = [isa.FIFO_DEPTH] * NENGINES
        want = (isa.HOST_ID, isa.ST_TX_EMPTY, 0)
        for eng in range(NENGINES):
            r = self.xfer(isa.CMD_STATUS, eng)
            if r != want:
                raise HostError("after a reset engine %d answered %s where %s belongs. %s"
                                % (eng, _hex(r), _hex(want), BOARD_CHECKS))

    def status(self, eng=0):
        return self.xfer(isa.CMD_STATUS, eng)[1]

    def cfg(self, name, v, eng=0):
        """Write one config register by its name: one of the first bank, or
        POLYH of the second. The chip clears POLYH at a write to POLY."""
        if name in isa.CFG2:
            self.xfer(isa.CMD_CFG2, eng, isa.CFG2[name], v)
        else:
            self.xfer(isa.CMD_CFG, eng, isa.CFG[name], v)

    def load(self, prog, eng=0, **over):
        """Load a program and its .cfg values; keywords override them. prog is
        anything with .words and .cfg, such as an asm.Program; its .cfg2, when
        it has one, holds the values of the second bank (POLYH). Those are
        written after all of the first bank, because a write to POLY clears
        POLYH. The engine must be stopped: the chip ignores PROG frames to a
        running one."""
        if len(prog.words) > isa.DEPTH:
            raise HostError("a program of %d words: the memory holds %d" % (len(prog.words), isa.DEPTH))
        words = [self._word(isa.CMD_CFG, eng, isa.CFG["PTR"], 0)]
        words += [self._word(isa.CMD_PROG, eng, 0, w) for w in prog.words]
        for r in self._frames(words):
            if r[1] & isa.ST_RUNNING:
                raise HostError("engine %d is running, so the chip ignored the program and nothing was "
                                "loaded or configured: stop(%d) first, then load" % (eng, eng))
        cfg, cfg2 = dict(prog.cfg), dict(getattr(prog, "cfg2", {}))
        for name in over:
            (cfg2 if name in isa.CFG2 else cfg)[name] = over[name]
        self._frames([self._word(isa.CMD_CFG, eng, isa.CFG[name], cfg[name]) for name in cfg]
                     + [self._word(isa.CMD_CFG2, eng, isa.CFG2[name], cfg2[name]) for name in cfg2])

    def start(self, eng=0):
        """RUN and CLR together: the program starts at START with empty FIFOs."""
        self.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR, eng)

    def stop(self, eng=0):
        self.cfg("CTRL", 0, eng)

    def link_engines(self, dst, src):
        """Feed engine dst's TX FIFO from engine src's RX FIFO, with no host in between."""
        if not 0 <= src < NENGINES:
            raise HostError("engine %r: the chip has engines 0 to %d" % (src, NENGINES - 1))
        self.cfg("LINK", isa.LINK_EN | src, dst)

    def unlink(self, dst):
        self.cfg("LINK", 0, dst)

    # ---- bytes
    def push(self, byte, eng=0):
        """One PUSH frame -> accepted"""
        return not self.xfer(isa.CMD_PUSH, eng, 0, byte)[1] & isa.ST_TX_FULL

    def pop(self, eng=0):
        """One POP frame -> byte, or None when the RX FIFO was empty"""
        _, st, head = self.xfer(isa.CMD_POP, eng)
        return head if st & isa.ST_RX_VALID else None

    def send(self, data, eng=0, polls=POLLS):
        """Push all of data into the engine's TX FIFO, in order. Gives up with
        HostError after polls refused pushes in a row; its moved is what went in."""
        data, sent, idle = bytes(data), 0, 0
        while sent < len(data):
            n = max(1, min(self.room[eng], len(data) - sent))
            replies = self._frames([self._word(isa.CMD_PUSH, eng, 0, b) for b in data[sent:sent + n]])
            ok = [not r[1] & isa.ST_TX_FULL for r in replies]
            took = ok.index(False) if False in ok else n
            if True in ok[took:]:
                raise HostError("engine %d refused byte %d of %d and accepted a later one, so its TX FIFO holds "
                                "bytes out of order. The driver had counted room for both: is something else "
                                "filling this FIFO?" % (eng, sent + took, len(data)), data[:sent + took])
            if took < n:
                self.room[eng] = 0
            sent += took
            idle = 0 if took else idle + 1
            if idle >= polls:
                raise HostError("pushed %d of %d bytes to engine %d, then byte %02X was refused %d times in a "
                                "row (status %02X): the TX FIFO stays full. Is the engine running and pulling, "
                                "and is the FIFO not linked?"
                                % (sent, len(data), eng, data[sent], idle, replies[0][1]), data[:sent])

    def receive(self, n, eng=0, polls=POLLS):
        """Pop n bytes from the engine's RX FIFO -> bytes. Gives up with
        HostError after polls batches in a row that brought nothing, and when
        the chip reports RX_OVF; either way moved holds every byte popped."""
        got, idle = b"", 0
        while len(got) < n:
            replies = self._frames([self._word(isa.CMD_POP, eng)] * (n - len(got)))
            new = bytes([r[2] for r in replies if r[1] & isa.ST_RX_VALID])
            got += new
            if [r for r in replies if r[1] & isa.ST_RX_OVF]:
                raise HostError("engine %d reports RX_OVF: its RX FIFO was full and bytes after the %d in it "
                                "were lost. The %d bytes popped by this call are in moved. CTRL bit CLR_OVF "
                                "clears the flag." % (eng, isa.FIFO_DEPTH, len(got)), got)
            idle = 0 if new else idle + 1
            if idle >= polls:
                raise HostError("received %d of %d bytes from engine %d, then its RX FIFO stayed empty for %d "
                                "polls in a row (status %02X). Is the engine running, and is the FIFO not linked?"
                                % (len(got), n, eng, idle, replies[0][1]), got)
        return got
