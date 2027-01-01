"""The chip as docs/isa-v0.md and docs/isa-v1.md describe it, one core clock at a time.

Written by Claude on 2026-12-28 from the two documents alone, before opening src/, mockingbird/model.py, the
existing tests or the proofs. It is a second reading of the specification, not a copy of the project's model:
test_spec_only_chip.py uses it to try the tests out before they meet the RTL, and to compare the RTL with it clock
by clock under random programs. Where a line follows a sentence that can be read in two ways, the comment says
which reading it takes (the numbers are those of promises.md).

Changed by Claude on 2026-12-30 for the chip with its program memory in macros, from docs/isa-v1.md as it stands on
the branch isa/sram (the sections "Program memory of 256 words", "The last word", "Far jump", "CRC of 32 bits" and
"The ID byte", and the sentences changed in place), without opening that branch's src/, mockingbird/ or its other
tests. By then the session had read the RTL of the chip before it (tag chip-v1), so this is no longer the reading of
someone who has seen no RTL of the project at all. The file as it was for chip-v1 is in the history of main.

Read-back (host command 5, PEEK) and engine 0's second copy with FALLBACK came on 2026-12-30, from the sections
"Reading the program memory back" and "Engine 0 without its macro" of docs/isa-v1.md, written when no RTL for
them existed. No chip had run them when this was written; test_spec_only_readback.py is their test.

The WAIT with a limit (bit 6 of a WAIT word) came on 2026-12-30 too, from the section "WAIT with a limit" that
docs/isa-v1.md gets on 2026-12-31, written when no RTL for it existed. No chip had run it when this was written;
test_spec_only_wait.py is its test.
"""

ENGINES, DEPTH, FIFO = 4, 256, 16
CS, SCK, MOSI, MISO = 5, 6, 7, 7
STATUS, PROG, CFG, PUSH, POP = range(5)
CFG2 = 6                                   # the second bank of config registers; command 7 is ignored
PEEK = 5                                   # reads a word of a stopped engine's macro into the read-back register
CLKDIV, CTRL, START, SHIFT, JMPPIN, PTR, LINK, POLY = range(8)
POLYH = 0                                  # register 0 of the second bank
FALLBACK = 7                               # register 7 of engine 0's second bank, bit 0
COPY = 32                                  # engine 0's second copy: "its words 0 to 31, the first page"
LIMIT = 0x40                               # "Bit 6 of a WAIT word is LIMIT."
ID = 0x6D


def reverse(v):
    return int(f"{v:08b}"[::-1], 2)


class Undefined(Exception):
    """The program ran into a word that nobody has written."""


class Engine:
    def __init__(self):
        self.mem = [None] * DEPTH          # "contents undefined until written": the macro
        self.copy = None                   # engine 0 alone gets one: "Like the macro, the copy has no reset"
        self.reset()

    def reset(self):
        self.clkdiv = self.start = self.shift = self.jmppin = self.ptr = self.link = self.poly = 0
        self.last = 0                      # bits 15:8 of the START register; poly holds POLYH above POLY
        self.fallback = False              # "It is 0 after reset and unchanged by CLR."
        self.run = False
        self.clearing = False              # a CTRL write with CLR does its CLR one clock later
        self.count = 0
        self.dropped = False
        self.clear()
        self.pc = 0                        # "pc after reset is 0, not start_pc"

    def clear(self):
        self.pc = self.start
        self.x = self.y = self.isr = self.osr = self.crc = self.delay = self.count = 0
        self.stalled = self.overflow = False
        self.tx, self.rx = [], []

    def tick(self):
        return self.run and not self.clearing and self.count == max(self.clkdiv, 1) - 1

    def source(self, code):
        return [self.x, self.y, self.isr, self.osr, 0, None, self.crc & 255, self.crc >> 8 & 255][code]

    def last_word(self):
        return self.last or 63             # "0 means 63"

    def crc_bit(self, d):
        mix = (self.crc ^ d) & 1
        self.crc = (self.crc >> 1) ^ (self.poly if mix else 0)   # 32 bits: "a 0 comes in at the top bit, bit 31"

    def execute(self, pins):
        """One execution attempt at a tick with the delay counter at 0. Returns the pin writes: (space, index,
        level)."""
        # "With FALLBACK = 1 the word engine 0 executes at PC is the word of the copy at PC bits 4:0."
        word = self.copy[self.pc % COPY] if self.fallback else self.mem[self.pc]
        if word is None:
            raise Undefined(f"word {self.pc} was never written")
        op, delay, arg = word >> 12, word >> 8 & 15, word & 255
        out_right, in_right = self.shift & 1, self.shift >> 1 & 1
        idx, n = arg >> 3 & 15, arg & 7 or 8
        # "PC + 1 from the last word is word 0 ... At every other word PC + 1 is the next word, and word 0 follows
        # word 255."
        writes, target, stall = [], 0 if self.pc == self.last_word() else (self.pc + 1) % DEPTH, False
        if op in (0, 10):
            far = op == 10                                         # JMPF: [11:9] cond, [8] ignored, [7:0] target
            cond = word >> 9 & 7 if far else arg >> 5
            pin = pins >> self.jmppin & 1
            holds = [True, self.x == 0, self.x != 0, self.y == 0, self.y != 0, self.x != self.y, pin == 1,
                     pin == 0][cond]
            if holds:                                               # "A jump goes first"
                target = arg if far else self.pc & 0xE0 | arg & 31
                if cond == 2:
                    self.x -= 1
                if cond == 4:
                    self.y -= 1
            if far:
                delay = 0                                           # "The delay counter is 0 after it, taken or not"
        elif op == 1:
            stall = pins >> (arg & 15) & 1 != arg >> 7              # "The instruction looks at the input first."
            if stall and arg & LIMIT:
                # "If not, and X is 0, it completes too: the limit has run out. If not, and X is not 0, it stalls
                # and X goes down by one."
                stall = self.x != 0
                if stall:
                    self.x -= 1
        elif op == 2:
            data = 0 if arg & 0x80 else pins >> idx & (1 << n) - 1      # reading 2(a): no pin, a 0 comes in
            self.isr = (self.isr >> n | data << 8 - n) if in_right else (self.isr << n | data) & 255
        elif op == 3:
            if out_right:
                data, self.osr = self.osr & (1 << n) - 1, self.osr >> n
            else:
                data, self.osr = self.osr >> 8 - n, self.osr << n & 255
            writes = [(arg >> 7, idx + k, data >> k & 1) for k in range(n) if idx + k < 16]
        elif op == 4:
            if len(self.rx) < FIFO:
                self.rx.append(self.isr)
                self.isr = 0
            elif arg & 0x80:
                stall = True
            else:
                self.overflow = self.dropped = True
                self.isr = 0
        elif op == 5:
            if self.tx:
                self.osr = self.tx.pop(0)
            elif arg & 0x80:
                stall = True
            else:
                self.osr = self.x
        elif op == 6:
            dst, how, src = arg >> 5, arg >> 3 & 3, arg & 7
            if dst < 4 and how < 3 and src != 5:
                v = self.source(src)
                v = [v, v ^ 255, reverse(v)][how]
                if dst == 0:
                    self.x = v
                elif dst == 1:
                    self.y = v
                elif dst == 2:
                    self.isr = v
                else:
                    self.osr = v
        elif op == 7:
            if arg & 0x80:
                self.y = arg & 127
            else:
                self.x = arg & 127
        elif op == 8:
            writes = [(arg >> 7, arg & 15, arg >> 6 & 1)]
        elif op == 9:
            if arg & 0x82 == 0x82:                                  # SWAP; "Bit 0 is ignored when bit 1 is set"
                self.crc = self.crc >> 16 | (self.crc & 0xFFFF) << 16
            elif arg & 0x80:
                self.crc = (1 << self.poly.bit_length()) - 1 if arg & 1 else 0
            else:
                self.crc_bit([self.osr & 1 if out_right else self.osr >> 7,
                              self.isr >> 7 if in_right else self.isr & 1,
                              pins >> self.jmppin & 1,
                              self.crc & 1][arg & 3])
        self.stalled = stall
        if not stall:
            self.pc, self.delay = target, delay
        return writes


class Port:
    """The SPI slave. A rise that edge 0 samples is counted at edge 2; what the count asks for is done at edge 3."""

    def __init__(self):
        self.sck = 0                       # SCK one clock ago, behind the synchronizer
        self.start_of_frame()
        self.accept_push = self.accept_pop = False

    def start_of_frame(self):
        self.bits = self.word = 0
        self.latch = self.command = False
        self.reply = ID << 16              # MISO is the top bit
        self.miso = 0

    def fields(self):
        w = self.word
        return w >> 21, w >> 19 & 3, w >> 16 & 7, w & 0xFFFF


class Chip:
    def __init__(self):
        self.engines = [Engine() for _ in range(ENGINES)]
        self.engines[0].copy = [None] * COPY
        self.reset()

    def reset(self):
        for e in self.engines:
            e.reset()
        self.level = self.dir = 0
        self.first = self.pins = 0         # the two flops of the synchronizer
        self.readback = 0                  # "16 bits, one for the whole chip, 0 after reset"
        self.port = Port()

    def outputs(self):
        """uo_out, uio_out, uio_oe"""
        return self.level & 0x7F | self.port.miso << MISO, self.level >> 8, self.dir >> 8

    def linked_from(self, src):
        """The engines whose enabled link names src, lowest first."""
        return [d for d, e in enumerate(self.engines) if e.link >> 2 and e.link & 3 == src]

    def status(self, n):
        e = self.engines[n]
        valid = bool(e.rx) and not self.linked_from(n)
        full = len(e.tx) == FIFO or bool(e.link >> 2)
        s = (valid | full << 1 | e.run << 2 | e.stalled << 3 | (not e.tx) << 4 | (len(e.rx) == FIFO) << 5
             | e.overflow << 6)
        return s, e.rx[0] if valid else 0, not full, valid

    def clock(self, rst_n, ui, uio):
        """One rising edge of the core clock, with these levels at the pins before it."""
        port, engines = self.port, self.engines
        if not rst_n:
            cmd, n, _, data = port.fields()
            if port.command and cmd == PROG and not engines[n].run:
                self.write(engines[n], data)                # "not held back by reset either", "written to both"
            self.reset()
            return
        pins = self.pins
        # Everything below decides on the state at the start of the clock.
        moves = []
        for src, e in enumerate(engines):
            served = self.linked_from(src)[-1:]
            if served and e.rx and len(engines[served[0]].tx) < FIFO:
                moves.append((src, served[0]))
        loading = port.latch
        if loading:
            s, head, port.accept_push, port.accept_pop = self.status(port.word >> 3 & 3)
            port.reply = port.reply & 0x800000 | s << 15 | head << 7
            if port.word >> 5 == PEEK:
                # "carries the read-back register in place of status and rx_head ... as it stands at the clock in
                # which other frames take the status"; "every frame with command 5, whichever engine it names"
                if self.readback is None:
                    raise Undefined("a PEEK frame replies with a word that nobody has written")
                port.reply = port.reply & 0x800000 | self.readback << 7
                port.accept_push = port.accept_pop = False  # "the push and pop flags of its latch are not used"
        command, port.command, port.latch = port.command, False, False
        fields = port.fields()

        for e in engines:
            e.dropped = False
            tick, idle = e.tick(), not e.run or e.clearing
            e.count = 0 if tick or idle else (e.count + 1) & 0xFFFF
            if tick and e.delay:
                e.delay -= 1
            elif tick:
                for space, idx, v in e.execute(pins):       # a higher engine comes later and wins
                    if space:
                        self.dir = self.dir & ~(1 << idx) | v << idx
                    else:
                        self.level = self.level & ~(1 << idx) | v << idx
        self.dir &= 0xFF00                                  # no direction for 0..7
        self.level &= ~(1 << MISO)                          # output 7 is masked
        for src, dst in moves:
            engines[dst].tx.append(engines[src].rx.pop(0))
        for e in engines:
            if e.clearing:
                e.clear()
                e.clearing = False
        if command:
            self.do(*fields)
        self.host_pins(pins >> CS & 1, pins >> SCK & 1, pins >> MOSI & 1, loading)
        self.pins, self.first = self.first, ui | uio << 8

    def write(self, e, data):
        """A PROG word: "with PTR below 32 is written to the macro and to the flip-flop copy, whatever FALLBACK is"."""
        e.mem[e.ptr] = data
        if e.copy is not None and e.ptr < COPY:
            e.copy[e.ptr] = data

    def do(self, cmd, n, reg, data):
        e, port = self.engines[n], self.port
        if cmd == PROG and not e.run:
            self.write(e, data)
            e.ptr = (e.ptr + 1) % DEPTH
        elif cmd == PEEK and not e.run:                     # "A PEEK to a running engine reads nothing"
            # The word is in the register "no later than four clocks after the command edge"; no frame can look
            # sooner, so here it is there at once. "PEEK reads the macro, whatever FALLBACK is."
            self.readback = e.mem[e.ptr]
            e.ptr = (e.ptr + 1) % DEPTH
        elif cmd == PUSH and port.accept_push:
            e.tx.append(data & 255)
        elif cmd == POP and port.accept_pop:
            e.rx.pop(0)
        elif cmd == CFG2:
            if reg == POLYH:                                        # 1 to 6, and 7 of engines 1 to 3: "ignored"
                e.poly = e.poly & 0xFFFF | data << 16
            elif reg == FALLBACK and n == 0 and not e.run:          # "a write to a running engine 0 is ignored"
                e.fallback = bool(data & 1)                         # "Bits 15:1 are ignored."
        elif cmd == CFG and reg == CTRL:
            e.run, e.clearing = bool(data & 1), bool(data & 2)
            if data & 4 and not e.dropped:
                e.overflow = False
        elif cmd == CFG and reg == START:
            e.start, e.last = data & 255, data >> 8
        elif cmd == CFG:                                    # reading 9(a): bits without a name are ignored
            name, mask = {CLKDIV: ("clkdiv", 0xFFFF), SHIFT: ("shift", 3), JMPPIN: ("jmppin", 15),
                          PTR: ("ptr", 255), LINK: ("link", 7), POLY: ("poly", 0xFFFF)}[reg]
            setattr(e, name, data & mask)                   # "A write to POLY clears POLYH"

    def host_pins(self, cs, sck, mosi, loading):
        port = self.port
        rise, fall, port.sck = sck and not port.sck, port.sck and not sck, sck
        if cs:
            port.start_of_frame()
        elif rise and port.bits < 24:
            port.bits += 1
            port.word = (port.word << 1 | mosi) & 0xFFFFFF
            port.latch, port.command = port.bits == 8, port.bits == 24
        # "a falling edge counted in that same clock loses its shift"
        elif fall and not loading:
            port.reply = port.reply << 1 & 0xFFFFFF
            port.miso = port.reply >> 23
        elif fall:                         # in the clock of the load: "the 9th bit reads 0", and the rest comes late
            port.reply &= 0x7FFFFF
            port.miso = 0
