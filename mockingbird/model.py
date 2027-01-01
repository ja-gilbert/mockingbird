"""Clock-accurate reference model of the engine(s), the pin registers and the
input synchronizer. One call to Chip.clock() is one core clock edge, so pin
traces compare directly against the RTL. The SPI host port's pins are not
modelled: the host API here is the effect each host command has, and the Host
class adds the port's timing, so a test cannot move bytes faster than the
real port does. Spec: docs/isa-v0.md, with the version 1 changes in
docs/isa-v1.md."""
from collections import deque

from . import isa

M8 = 0xFF


class Pins:
    """Shared output/direction registers and the two-flop input synchronizer."""

    def __init__(self):
        self.out = 0   # 16 bits: 0..7 uo_out, 8..15 uio_out
        self.oe = 0    # 8 bits: uio_oe
        self.inp = 0   # 16 bits, driven by the testbench
        self.s1 = self.s2 = 0

    def set_input(self, idx, val):
        self.inp = (self.inp & ~(1 << idx)) | ((val & 1) << idx)

    def write(self, to_dir, idx, val):
        if idx >= isa.NPINS:
            return
        if to_dir:
            if idx >= 8:
                b = idx - 8
                self.oe = (self.oe & ~(1 << b)) | ((val & 1) << b)
        elif idx != isa.HOST_MISO:
            self.out = (self.out & ~(1 << idx)) | ((val & 1) << idx)

    def driving_low(self):
        """uio pads enabled with level 0, as an 8-bit mask: what an open-drain bus sees."""
        return self.oe & ~(self.out >> 8) & 0xFF

    def sync(self):
        self.s2, self.s1 = self.s1, self.inp


class Engine:
    def __init__(self, pins):
        self.pins = pins
        self.mem = [0] * isa.DEPTH
        self.ff = [0] * isa.FALLBACK_WORDS  # engine 0 only: words 0 to 31 a second time, in flip-flops
        self.fallback = False             # engine 0 only: execute from ff, not from mem
        self.clkdiv = 0
        self.run = False
        self.start = 0
        self.out_right = self.in_right = False
        self.jmppin = 0
        self.last = isa.LAST_DEFAULT      # START bits 15:8: PC + 1 from this word is word 0
        self.ptr = 0
        self.poly = 0                     # POLYH and POLY, 32 bits: the CRC polynomial, bit-reversed
        self.link = 0                     # LINK register: bit 2 enable, bits 1:0 source engine
        self.index, self.peers = 0, [self]  # set by Chip: this engine's number, all engines
        self.tx, self.rx = deque(), deque()
        self.clr()

    # ---- host side (effects of host commands)
    def clr(self):
        self.pc = self.start
        self.x = self.y = self.isr = self.osr = 0
        self.crc = 0
        self.delay = 0
        self.cnt = 0
        self.tx.clear()
        self.rx.clear()
        self.rx_ovf = False
        self.stalled = False

    def host_prog(self, word):
        if self.run:                      # loading needs RUN = 0; ignored otherwise
            return
        self.mem[self.ptr] = word & 0xFFFF
        if self.index == 0 and self.ptr < isa.FALLBACK_WORDS:
            self.ff[self.ptr] = word & 0xFFFF     # both copies, whatever FALLBACK is
        self.ptr = (self.ptr + 1) % isa.DEPTH

    def host_peek(self):
        """Host command 5 to this engine. -> the word for the chip's read-back
        register, or None when the engine runs: then nothing is read and PTR stays.
        It is always the memory macro that is read, in fallback too."""
        if self.run:
            return None
        word = self.mem[self.ptr]
        self.ptr = (self.ptr + 1) % isa.DEPTH
        return word

    def host_cfg(self, reg, val):
        val &= 0xFFFF
        if reg == isa.CFG["CLKDIV"]:
            self.clkdiv = val
        elif reg == isa.CFG["CTRL"]:
            self.run = bool(val & isa.CTRL_RUN)
            if val & isa.CTRL_CLR_OVF:
                self.rx_ovf = False
            if val & isa.CTRL_CLR:
                self.clr()
        elif reg == isa.CFG["START"]:
            self.start = val & (isa.DEPTH - 1)
            self.last = isa.last_of(val)
        elif reg == isa.CFG["SHIFT"]:
            self.out_right = bool(val & isa.SHIFT_OUT_RIGHT)
            self.in_right = bool(val & isa.SHIFT_IN_RIGHT)
        elif reg == isa.CFG["JMPPIN"]:
            self.jmppin = val & 15
        elif reg == isa.CFG["PTR"]:
            self.ptr = val & (isa.DEPTH - 1)
        elif reg == isa.CFG["LINK"]:
            self.link = val & 7
        elif reg == isa.CFG["POLY"]:
            self.poly = val               # the low half; the high half is cleared

    def host_cfg2(self, reg, val):
        """Host command 6: the second bank of config registers."""
        if reg == isa.CFG2["POLYH"]:
            self.poly = ((val & 0xFFFF) << 16) | (self.poly & 0xFFFF)
        elif reg == isa.FALLBACK_REG and self.index == 0 and not self.run:
            self.fallback = bool(val & 1) # engine 0, and only while it is stopped

    def tx_linked(self):
        """This engine's TX FIFO is fed by a link, so it is closed to the host."""
        return bool(self.link & isa.LINK_EN)

    def rx_linked(self):
        """Some engine's LINK names this RX FIFO, so it is closed to the host."""
        return any(p.link & isa.LINK_EN and (p.link & 3) == self.index for p in self.peers)

    def push(self, byte):
        """Host PUSH. Returns the acceptance the status byte would have reported."""
        if self.tx_linked() or len(self.tx) >= isa.FIFO_DEPTH:
            return False
        self.tx.append(byte & M8)
        return True

    def pop(self):
        """Host POP. None when RX is empty or linked (the pop is then ignored)."""
        return self.rx.popleft() if self.rx and not self.rx_linked() else None

    def status(self):
        return ((bool(self.rx) and not self.rx_linked() and isa.ST_RX_VALID)
                | ((len(self.tx) >= isa.FIFO_DEPTH or self.tx_linked()) and isa.ST_TX_FULL)
                | (self.run and isa.ST_RUNNING)
                | (self.stalled and isa.ST_STALLED)
                | ((not self.tx) and isa.ST_TX_EMPTY)
                | ((len(self.rx) >= isa.FIFO_DEPTH) and isa.ST_RX_FULL)
                | (self.rx_ovf and isa.ST_RX_OVF))

    # ---- engine side
    def word_at_pc(self):
        """The instruction at PC: from the macro, or in fallback from the
        flip-flop copy, which PC's low six bits address."""
        if self.fallback:
            return self.ff[self.pc % isa.FALLBACK_WORDS]
        return self.mem[self.pc]

    def clock(self, inp):
        """One core clock edge; inp is the synchronized input vector."""
        if not self.run:
            self.cnt = 0                  # divider held at zero while stopped
            return
        tick = self.cnt == max(self.clkdiv, 1) - 1
        self.cnt = 0 if tick else self.cnt + 1
        if not tick:
            return
        if self.delay:
            self.delay -= 1
            return
        word = self.word_at_pc()
        done = self._exec(word, inp)
        self.stalled = not done
        if done:
            self.delay = isa.delay_of(word)

    def _exec(self, word, inp):
        """Apply one instruction. False = stalled, and nothing changed but X in
        a WAIT with LIMIT."""
        op, _, arg = isa.decode(word)
        nxt = 0 if self.pc == self.last else (self.pc + 1) % isa.DEPTH
        if op in (isa.JMP, isa.JMPF):
            if op == isa.JMP:           # stays in its page of 32 words
                cond, target = arg >> 5, (self.pc & ~(isa.PAGE - 1)) | (arg & (isa.PAGE - 1))
            else:                       # any word
                cond, target = isa.jmpf_cond(word), arg
            pin = (inp >> self.jmppin) & 1
            if cond == 2:
                take = self.x != 0
                if take:
                    self.x -= 1
            elif cond == 4:
                take = self.y != 0
                if take:
                    self.y -= 1
            else:
                take = {0: True, 1: self.x == 0, 3: self.y == 0, 5: self.x != self.y,
                        6: pin == 1, 7: pin == 0}[cond]
            if take:
                nxt = target
        elif op == isa.WAIT:
            if (inp >> (arg & 15)) & 1 != arg >> 7:
                if not arg & isa.WAIT_LIMIT:
                    return False
                if self.x:                  # LIMIT: X counts the ticks it stalls,
                    self.x -= 1             # and at 0 the wait is over
                    return False
        elif op == isa.IN:
            n, idx = isa.cnt_value(arg & 7), (arg >> 3) & 15
            data = 0 if arg & 0x80 else (inp >> idx) & ((1 << n) - 1)
            if self.in_right:
                self.isr = ((self.isr >> n) | (data << (8 - n))) & M8
            else:
                self.isr = ((self.isr << n) | data) & M8
        elif op == isa.OUT:
            n, idx, to_dir = isa.cnt_value(arg & 7), (arg >> 3) & 15, arg >> 7
            mask = (1 << n) - 1
            if self.out_right:
                data, self.osr = self.osr & mask, self.osr >> n
            else:
                data, self.osr = (self.osr >> (8 - n)) & mask, (self.osr << n) & M8
            for k in range(n):
                self.pins.write(to_dir, idx + k, data >> k)
        elif op == isa.PUSH:
            if len(self.rx) >= isa.FIFO_DEPTH:
                if arg & 0x80:
                    return False
                self.rx_ovf = True
            else:
                self.rx.append(self.isr)
            self.isr = 0
        elif op == isa.PULL:
            if not self.tx:
                if arg & 0x80:
                    return False
                self.osr = self.x
            else:
                self.osr = self.tx.popleft()
        elif op == isa.MOV:
            dst, mop, src = arg >> 5, (arg >> 3) & 3, arg & 7
            if dst <= 3 and src != 5 and mop <= 2:   # anything else is a NOP
                val = (self.x, self.y, self.isr, self.osr, 0, 0, self.crc & M8, (self.crc >> 8) & M8)[src]
                if mop == 1:
                    val = ~val & M8
                elif mop == 2:
                    val = int(f"{val:08b}"[::-1], 2)
                if dst == 0:
                    self.x = val
                elif dst == 1:
                    self.y = val
                elif dst == 2:
                    self.isr = val
                else:
                    self.osr = val
        elif op == isa.SET:
            if arg & 0x80:
                self.y = arg & 0x7F
            else:
                self.x = arg & 0x7F
        elif op == isa.SETP:
            self.pins.write(arg >> 7, arg & 15, (arg >> 6) & 1)
        elif op == isa.CRC:
            if arg & isa.CRC_LOAD:
                if arg & isa.CRC_SWAP:
                    self.crc = isa.crc_swap(self.crc)
                else:
                    self.crc = isa.crc_ones(self.poly) if arg & isa.CRC_ONES else 0
            else:
                bit = (self.osr & 1 if self.out_right else self.osr >> 7,    # the bit the next OUT of one bit sends
                       self.isr >> 7 if self.in_right else self.isr & 1,     # the bit the last IN of one bit took
                       (inp >> self.jmppin) & 1,
                       self.crc & 1)[arg & 3]                                # itself: a plain shift
                self.crc = isa.crc_step(self.crc, self.poly, bit)
        # reserved opcodes execute as NOP
        self.pc = nxt
        return True


class Chip:
    def __init__(self, nengines=1):
        self.pins = Pins()
        self.engines = [Engine(self.pins) for _ in range(nengines)]
        for i, e in enumerate(self.engines):
            e.index, e.peers = i, self.engines
        self.trace = []  # (out, oe) after every clock
        self.peeked = 0  # the read-back register: one for the chip, 0 after reset

    def peek(self, eng=0):
        """Host command 5 (PEEK) at its command edge. The word it reads is in
        .peeked afterwards, which the reply of the next command 5 frame carries."""
        word = self.engines[eng].host_peek()
        if word is not None:
            self.peeked = word

    def read_back(self, eng, addr, n):
        """n words from addr on, as a host reads them: PTR, then n + 1 PEEK
        frames, each reply carrying the word of the frame before it."""
        self.engines[eng].host_cfg(isa.CFG["PTR"], addr)
        got = []
        for _ in range(n + 1):
            got.append(self.peeked)       # the reply is latched before this frame's own read
            self.peek(eng)
        return got[1:]

    def set_input(self, idx, val):
        self.pins.set_input(idx, val)

    def clock(self, n=1):
        for _ in range(n):
            inp = self.pins.s2
            moves = self._link_moves()  # decided on the FIFO state before this clock
            for e in self.engines:      # ascending order: higher engine wins a pin
                e.clock(inp)
            for src, dst in moves:
                dst.tx.append(src.rx.popleft())
            self.pins.sync()
            self.trace.append((self.pins.out, self.pins.oe))

    def _link_moves(self):
        """One byte per clock crosses each link whose source RX FIFO holds a byte
        and whose own TX FIFO has room. When several engines name the same source,
        only the highest-numbered one is served. -> [(source, destination)]"""
        winner = {}
        for dst in self.engines:        # ascending: a higher engine replaces a lower one
            src = dst.link & 3
            if dst.link & isa.LINK_EN and src < len(self.engines):
                winner[src] = dst
        return [(self.engines[s], dst) for s, dst in winner.items()
                if self.engines[s].rx and len(dst.tx) < isa.FIFO_DEPTH]

    def load(self, prog, eng=0, **cfg):
        """Load an assembled Program and its .cfg values; cfg kwargs override."""
        e = self.engines[eng]
        e.host_cfg(isa.CFG["PTR"], 0)
        for w in prog.words:
            e.host_prog(w)
        values = {**prog.cfg, **prog.cfg2, **cfg}
        for name in sorted(values, key=lambda n: n in isa.CFG2):    # the second bank last: a write to POLY clears POLYH
            if name in isa.CFG2:
                e.host_cfg2(isa.CFG2[name], values[name])
            else:
                e.host_cfg(isa.CFG[name], values[name])

    def start(self, eng=0):
        self.engines[eng].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)

    def pin_trace(self, idx):
        """Output level of pin idx after every clock."""
        return [(o >> idx) & 1 for o, _ in self.trace]

    def oe_trace(self, idx):
        return [(oe >> (idx - 8)) & 1 for _, oe in self.trace]


class Host:
    """The SPI host port as the FIFOs experience it, without its pins. One 24-bit
    frame moves one byte in one direction, and frames follow each other no faster
    than the pin timing in docs/isa-v0.md allows: 4 clocks of CS setup, 23 SCK
    periods of 8 clocks, 4 clocks of CS hold, 4 clocks of CS high. A PUSH or POP
    is accepted or refused from the FIFO state at the status latch after bit 8
    and takes effect after bit 24, as in src/host_port.v.

    Call clock() once per Chip.clock(), before it. Bytes given to send() are
    pushed in order, each retried until accepted. With pop=True the frames not
    needed for a push pop the RX FIFO into .rx; when both are wanted the frames
    alternate, which is what full-duplex traffic costs on the real port.

    frame is the number of clocks from the start of one frame to the start of
    the next. The default is the fastest the port allows. A larger value is a
    slower host: the same frame, followed by idle time."""

    FRAME = 4 + 23 * 8 + 4 + 4      # 196 clocks from one CS falling edge to the next
    LATCH = 4 + 7 * 8 + 3           # 63: 8th SCK rise, then synchronizer and edge detect
    APPLY = 4 + 23 * 8 + 4          # 192: 24th SCK rise, the same delay, then the FIFO edge

    def __init__(self, chip, eng=0, pop=False, frame=FRAME):
        assert frame >= self.FRAME, "the port cannot run frames closer together than FRAME"
        self.frame = frame
        self.e = chip.engines[eng]
        self.tx = deque()           # bytes still to push
        self.pop = pop
        self.rx = []                # bytes popped so far
        self.refused = 0            # PUSH frames that found the TX FIFO full
        self._t, self._op, self._ok, self._last = 0, None, False, "pop"

    def send(self, *data):
        self.tx.extend(data)

    def clock(self):
        if self._t == 0:            # CS falls: choose this frame's command
            if self.tx and self.pop:
                self._op = "pop" if self._last == "push" else "push"
            else:
                self._op = "push" if self.tx else "pop" if self.pop else None
            if self._op is None:
                return              # nothing to do: the next frame can start at any clock
        if self._t == self.LATCH:
            st = self.e.status()        # as the port does: a linked FIFO refuses the host
            full, valid = st & isa.ST_TX_FULL, st & isa.ST_RX_VALID
            self._ok = not full if self._op == "push" else bool(valid)
        if self._t == self.APPLY:
            if self._op == "pop":
                if self._ok:
                    self.rx.append(self.e.pop())
            elif self._ok:
                self.e.push(self.tx.popleft())
            else:
                self.refused += 1
            self._last = self._op
        self._t = (self._t + 1) % self.frame


def runs(bits):
    """Run-length encode: [(level, length), ...]."""
    out = []
    for b in bits:
        if out and out[-1][0] == b:
            out[-1][1] += 1
        else:
            out.append([b, 1])
    return [tuple(r) for r in out]
