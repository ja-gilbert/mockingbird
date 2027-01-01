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

The frame memory (host command 7, MEM) came on 2026-12-31, from the section "Frame memory" of docs/isa-v1.md,
written when no RTL for it existed and without opening the design note or the pack of that change. No chip had run
it when this was written; test_spec_only_frame.py is its test.

The line unit beside engine 0 and the instructions RECV, SEND and CRCB came on 2026-12-31, from the section "Line
unit" that docs/isa-v1.md gets with the full-speed USB change, written when no RTL for it was in the repository and
without opening the design note, the plan or the pack of that change. No chip had run it when this was written;
test_spec_only_line.py is its test.

The unit's bit clock and receiver were written again on 2027-01-01, for the receiver that reads both lines: a line
that falls sets the phase, and a bit compares the level, which is D+ except while both lines are high. From the
nine passages of the section that changed, again with no RTL of the unit in the repository and no model or test of
this receiver seen but this one.
"""

ENGINES, DEPTH, FIFO = 4, 256, 16
CS, SCK, MOSI, MISO = 5, 6, 7, 7
STATUS, PROG, CFG, PUSH, POP = range(5)
CFG2 = 6                                   # the second bank of config registers
MEM = 7                                    # the frame memory: its reg field says what the frame does
PUT, GET, MEM_WP, MEM_RP, BEGIN, END, ROUTE, MEM_PC = range(8)
BYTES = 8192                               # "8,192 bytes in one macro"
VALID, MEM_FULL = 1, 2                     # MSTAT: "bit 0 VALID, bit 1 FULL, bits 7:2 zero"
# ROUTE: "2:0 RECORD (2 EN, 1:0 SRC), 6:4 FEED (6 EN, 5:4 DST), 8 REPEAT"
RECORD_EN, FEED_EN, REPEAT = 0x004, 0x040, 0x100
PEEK = 5                                   # reads a word of a stopped engine's macro into the read-back register
CLKDIV, CTRL, START, SHIFT, JMPPIN, PTR, LINK, POLY = range(8)
POLYH = 0                                  # register 0 of the second bank
LINEDIV, LINECFG = 1, 2                    # registers 1 and 2 of engine 0's second bank: "15:8 INC, 7:0 MOD"
ON, LOW = 1, 2                             # LINECFG: "0 ON, 1 LOW"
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
        self.bit = 0                       # "The number of the bit to take next is the engine's": CLR and reset, 0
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

    def execute(self, pins, line=None):
        """One execution attempt at a tick with the delay counter at 0. Returns the pin writes: (space, index,
        level). line is the line unit as it stands before this edge, for engine 0 alone: "Engines 1 to 3 have no
        unit. For them WAITS, ENDED and HELD are always 0". What the instruction does to the unit is left in
        self.take, self.end and self.send for the unit's own edge."""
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
        elif op == 11:
            # RECV: "WAITS = 1: ISR <= BYTE, WAITS becomes 0, and PC goes on. Else ENDED = 1: ENDED becomes 0 and
            # PC <= target. Else it stalls." "A byte goes before an end"
            if line is not None and line.waits:
                self.isr, self.take = line.byte, True
            elif line is not None and line.ended:
                self.end, target = True, arg                        # "a jump to any word", first at the last word
            else:
                stall = True
        elif op == 12:
            # SEND: "HELD = 0: HOLD <= OSR and HELD becomes 1. Else it stalls. OSR is not changed." Without a unit
            # "SEND completes and its byte goes nowhere"
            if line is not None and line.held:
                stall = True
            else:
                self.send = True
        elif op == 13:
            # CRCB: "over eight ticks the CRC register takes in the eight bits of OSR (source 0) or ISR (source 1)".
            # "OSR: bit 0 first with OUT_RIGHT = 1, bit 7 first with 0 ... ISR: bit 0 first with IN_RIGHT = 1, bit 7
            # first with 0"; "POLY, POLYH and the two SHIFT bits are read at each of the eight ticks"
            value, right = (self.isr, in_right) if arg & 1 else (self.osr, out_right)
            self.crc_bit(value >> (self.bit if right else 7 - self.bit) & 1)
            if self.bit < 7:
                # "On the first seven the instruction stays where it is: PC and the delay counter do not change,
                # and STALLED is 0."  "A tick of a CRCB that has bits left adds one to it."
                self.bit += 1
                self.stalled = False
                return writes
        self.stalled = stall
        if not stall:
            self.pc, self.delay = target, delay
            self.bit = 0                   # "Every instruction that completes sets it to 0 ... An instruction that
        return writes                      # stalls leaves it."


class Line:
    """The line unit beside engine 0: "the bit clock, the receiver and the sender of a USB line"."""

    def __init__(self):
        self.reset()

    def reset(self):
        # "the phase is 0, no byte waits, no packet has ended, no byte is held, it does not send, the receiver is
        # before a packet with all its counts at 0, and what it remembers of the line is low: D+ and D- at the edge
        # before, the level and the level at the last look all count as 0"
        self.phase = 0
        self.byte, self.waits, self.ended = 0, False, False
        self.hold, self.held = 0, False
        self.sending = False
        self.before = (0, 0)               # D+ and D- at the edge before
        self.level = self.seen = 0         # the level, and the level at the last look
        self.packet, self.zeros, self.ones, self.got = False, 0, 0, []     # the receiver
        self.dp = self.dm = 0              # the sender: its two levels,
        self.shift, self.gone, self.row = 0, 0, 0   # the byte being sent, how many of its bits are out, 1 bits in a row
        self.ending = 0                    # ends of a bit since both lines went low for the end of a packet, plus 1

    def drive_j(self, low):
        # "With LOW = 0, J is D+ high and D- low. With LOW = 1, J is D+ low and D- high."
        self.dp, self.dm = (0, 1) if low else (1, 0)

    def edge(self, cfg, div, dp, dm, take, end, send, osr):
        """One clock edge. cfg, div: LINECFG and LINEDIV before it. dp, dm: the synchronized inputs 8 and 9 before
        it. take, end, send: what engine 0's instruction of this edge does; osr: its OSR. "every condition is taken
        as it stands before the edge" """
        if not cfg & ON:                   # "ON = 0 holds the unit in its reset state": taken as from the first edge
            self.reset()                   # that has ON = 0 before it
            return
        inc, mod = div >> 8, div & 255
        # "If the unit is not sending and D+ or D- is low where it was high at the edge before, the phase counts
        # from 0 at this edge: the sum is INC." "A line that rises sets nothing."
        falls = self.before[0] and not dp or self.before[1] and not dm
        phase = 0 if not self.sending and falls else self.phase
        # "The level is D+, except at an edge with both lines high: there it is what it was at the edge before."
        level = self.level if dp and dm else dp
        # "the edge at which the phase, before INC is added and after a line that falls has made it 0, is at least
        # MOD / 2 and less than MOD / 2 + INC. MOD / 2 is rounded down."
        middle = mod // 2 <= phase < mod // 2 + inc
        # "If the sum is MOD or more, MOD is taken off and the edge is the end of a bit. The sum has nine bits and
        # the phase keeps the low eight of the result."
        total = phase + inc
        bit_ends = total >= mod
        if bit_ends:
            total -= mod
        arrives = ends = False
        if self.held or self.sending:
            # "at every such edge it is put back to before a packet with its count of 0 bits at 0"
            self.packet, self.zeros = False, 0
        elif middle:
            low = not dp and not dm        # "Both lines low is not a bit"
            one = level == self.seen       # "1 if the level is what it was at the last look, and 0 if it has changed"
            self.seen = level              # "Every look is a last look for the next one, also one that sees both
            #                                lines low, after which the level is remembered as low": it is D+ there
            if not self.packet:
                if low or one:
                    # "A 1 after three or more of them is the last bit of SYNC ... A 1 after fewer, or both lines
                    # low, sets the count back to 0."
                    if not low and self.zeros >= 3:
                        self.packet, self.ones, self.got = True, 1, []
                    self.zeros = 0
                else:
                    self.zeros += 1
            elif low or self.ones == 6 and one:
                # "Both lines low at a look inside a packet"; "If that bit is a 1, the packet has ended for the unit"
                ends, self.packet, self.zeros = True, False, 0
            elif self.ones == 6:           # "the stuffed 0: it is dropped and the count starts again at 0"
                self.ones = 0
            else:
                self.got.append(int(one))  # "the first of a byte its bit 0"
                self.ones = self.ones + 1 if one else 0
                if len(self.got) == 8:
                    arrives, value, self.got = True, sum(b << k for k, b in enumerate(self.got)), []
        # "A flag that is set and taken at one edge stays set."
        if take:
            self.waits = False
        if end:
            self.ended = False
        if arrives:
            self.byte, self.waits = value, True
        if ends:
            self.ended = True
        # "D+ and D- at the edge before are kept up at every edge with ON = 1, also while the unit sends"; the level
        # "is kept up at every edge with ON = 1, like the two lines at the edge before"
        self.before, self.level = (dp, dm), level
        self.phase = total & 255
        if self.held and not self.sending:
            # The start: "it has the pads from this edge on and drives J, the phase becomes 0, also if a line falls
            # there, the byte in HOLD becomes the byte being sent, HELD becomes 0, and the count of 1 bits sent
            # in a row is 0"
            self.sending, self.phase, self.shift, self.held = True, 0, self.hold, False
            self.gone = self.row = self.ending = 0
            self.drive_j(cfg & LOW)        # "LOW is read when J is driven"
        elif self.sending and bit_ends:
            if self.ending == 3:           # "at the next end of a bit the unit stops sending"
                self.sending = False
            elif self.ending == 2:         # "At the second end of a bit after they went low, J is driven"
                self.drive_j(cfg & LOW)
                self.ending = 3
            elif self.ending:              # "Both lines stay low for two bits."
                self.ending = 2
            elif self.row == 6:            # 1. "Six 1 bits have gone out in a row: both lines change"
                self.dp, self.dm, self.row = self.dm, self.dp, 0
            elif self.gone == 8 and not self.held:
                self.dp = self.dm = 0      # 2. "the packet ends. Both lines go low."
                self.ending = 1
            else:                          # 3. "Otherwise the next bit goes out."
                if self.gone == 8:
                    self.shift, self.held, self.gone = self.hold, False, 0
                if self.shift >> self.gone & 1:
                    self.row += 1          # "for a 1 they stay and it goes up"
                else:
                    self.dp, self.dm, self.row = self.dm, self.dp, 0
                self.gone += 1
        if send:                           # "SEND fills HOLD, and HELD is 1 from that edge."
            self.hold, self.held = osr, True


class Memory:
    """The frame memory: "a queue of bytes with a write pointer and a read pointer"."""

    def __init__(self):
        self.bytes = [None] * BYTES        # "the bytes are not reset, and one that was never written is undefined"
        self.reset()

    def reset(self):
        # "Reset makes WP, RP, BEGIN, END and ROUTE 0 and empties the head; a read that is under way is dropped."
        self.wp = self.rp = self.begin = self.end = self.route = 0
        self.holds = False                 # the flag of the head
        self.head = 0                      # its byte, None for one that nobody wrote
        self.reading = False               # "a read is under way": the macro has read `read`, not yet in the head
        self.read = 0

    def full(self):
        return (self.wp + 1) % BYTES == self.rp        # "It is full when WP + 1 = RP"

    def record(self):
        """The engine whose RX FIFO is emptied into the memory, or None."""
        return self.route & 3 if self.route & RECORD_EN else None

    def feed(self):
        """The engine whose TX FIFO is fed, or None."""
        return self.route >> 4 & 3 if self.route & FEED_EN else None

    def mstat(self):
        """MSTAT and the head byte of a reply."""
        # "VALID is 1 when the head holds a byte and FEED is off. FULL is 1 when the memory is full or RECORD is on."
        valid = self.holds and self.feed() is None
        if valid and self.head is None:
            raise Undefined(f"byte {self.rp} of the frame memory was never written")
        # "The head byte of a reply reads 0 whenever VALID is 0"
        return valid | (self.full() or self.record() is not None) << 1, self.head if valid else 0

    def edge(self, written, taken):
        """One clock edge. written: the byte that is written at it, or None. taken: whether the head byte is taken.
        Both were decided on the state before the edge, and so is the reading ahead."""
        # "At a clock edge at which no byte is written, the head is empty, no read is under way and RP is not WP,
        # the macro reads the byte at RP"
        begins = written is None and not self.holds and not self.reading and self.rp != self.wp
        if self.reading:                   # "At the next edge that byte is in the head"
            self.holds, self.head, self.reading = True, self.read, False
        if begins:
            self.reading, self.read = True, self.bytes[self.rp]
        if written is not None:            # "A byte is written at WP, and WP + 1 follows at the same edge."
            self.bytes[self.wp] = written
            self.wp = (self.wp + 1) % BYTES
        if taken:
            # "At that edge the head becomes empty and RP moves on: to RP + 1, or to BEGIN when REPEAT is 1 and RP
            # was equal to END."
            self.holds = False
            self.rp = self.begin if self.route & REPEAT and self.rp == self.end else (self.rp + 1) % BYTES

    def drop(self):
        """"A write to WP or RP empties the head and drops a read that is under way" """
        self.holds = self.reading = False


class Port:
    """The SPI slave. A rise that edge 0 samples is counted at edge 2; what the count asks for is done at edge 3."""

    def __init__(self):
        self.sck = 0                       # SCK one clock ago, behind the synchronizer
        self.start_of_frame()
        self.accept_push = self.accept_pop = False
        self.accept_put = self.accept_get = False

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
        self.memory = Memory()
        self.line = Line()
        self.reset()

    def reset(self):
        for e in self.engines:
            e.reset()
        self.level = self.dir = 0
        self.first = self.pins = 0         # the two flops of the synchronizer
        self.readback = 0                  # "16 bits, one for the whole chip, 0 after reset"
        self.memory.reset()
        self.linediv = self.linecfg = 0    # "Reset puts the two registers to 0 and the unit into its reset state."
        self.line.reset()
        self.port = Port()

    def outputs(self):
        """uo_out, uio_out, uio_oe"""
        out, oe = self.level >> 8, self.dir >> 8
        if self.line.sending:
            # "While the unit sends it has both pads: uio_oe[0] and uio_oe[1] are 1 and uio_out[0] and uio_out[1]
            # are its levels for D+ and D-. The output and direction registers of pins 8 and 9 are not changed"
            out, oe = out & ~3 | self.line.dp | self.line.dm << 1, oe | 3
        return self.level & 0x7F | self.port.miso << MISO, out, oe

    def linked_from(self, src):
        """The engines whose enabled link names src, lowest first."""
        return [d for d, e in enumerate(self.engines) if e.link >> 2 and e.link & 3 == src]

    def status(self, n):
        e = self.engines[n]
        # "while RECORD names an engine, its RX_VALID reads 0 and rx_head reads 0; while FEED names an engine, its
        # TX_FULL reads 1": names is taken as EN = 1 with SRC or DST that engine
        valid = bool(e.rx) and not self.linked_from(n) and self.memory.record() != n
        full = len(e.tx) == FIFO or bool(e.link >> 2) or self.memory.feed() == n
        s = (valid | full << 1 | e.run << 2 | e.stalled << 3 | (not e.tx) << 4 | (len(e.rx) == FIFO) << 5
             | e.overflow << 6)
        return s, e.rx[0] if valid else 0, not full, valid

    def recorded(self):
        """The engine whose RX FIFO gives the memory a byte at this edge, or None: "if the RX FIFO of engine SRC is
        not empty and the memory is not full"; "While an enabled LINK names the RX FIFO of engine SRC, RECORD moves
        nothing" """
        src = self.memory.record()
        if src is not None and self.engines[src].rx and not self.memory.full() and not self.linked_from(src):
            return src

    def fed(self):
        """The engine whose TX FIFO gets the head byte at this edge, or None: "if the head holds a byte and the TX
        FIFO of engine DST is not full"; "While the LINK of engine DST itself is enabled, FEED moves nothing" """
        dst = self.memory.feed()
        if dst is not None and self.memory.holds and len(self.engines[dst].tx) < FIFO \
                and not self.engines[dst].link >> 2:
            return dst

    def clock(self, rst_n, ui, uio):
        """One rising edge of the core clock, with these levels at the pins before it."""
        port, engines, memory = self.port, self.engines, self.memory
        cmd, n, reg, data = port.fields()
        # a PUT that its latch accepted: "a PUT is carried out only if FULL was 0 in its reply"
        put = port.command and cmd == MEM and reg == PUT and port.accept_put
        if not rst_n:
            if port.command and cmd == PROG and not engines[n].run:
                self.write(engines[n], data)                # "not held back by reset either", "written to both"
            # "A byte that is written at the first edge with rst_n low, by a PUT or from an RX FIFO, is still
            # written at the old WP"
            src = self.recorded()
            if put:
                memory.bytes[memory.wp] = data & 255
            elif src is not None:
                memory.bytes[memory.wp] = engines[src].rx[0]
            self.reset()
            return
        pins = self.pins
        # Everything below decides on the state at the start of the clock.
        moves = []
        for src, e in enumerate(engines):
            served = self.linked_from(src)[-1:]
            if served and e.rx and len(engines[served[0]].tx) < FIFO:
                moves.append((src, served[0]))
        record, feed = self.recorded(), self.fed()
        get = port.command and cmd == MEM and reg == GET and port.accept_get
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
            if port.word >> 5 == MEM:
                # "The reply is taken where every reply is taken, at edge 3 of the 8th bit, and shows the memory as
                # it stands after edge 2."
                what = port.word & 7
                mstat, head = memory.mstat() if what not in (MEM_WP, MEM_RP, MEM_PC) else (0, 0)
                if what == MEM_WP:
                    answer = memory.wp                      # "{3'b000, WP}"
                elif what == MEM_RP:
                    answer = memory.rp
                elif what == MEM_PC:
                    # "the status byte of engine eng, as in every frame, and after it the engine's PC in place of
                    # rx_head"
                    answer = s << 8 | engines[port.word >> 3 & 3].pc
                else:
                    answer = mstat << 8 | head
                port.reply = port.reply & 0x800000 | answer << 7
                port.accept_push = port.accept_pop = False
                # "PUT and GET are accepted or refused at that latch"
                port.accept_put, port.accept_get = not mstat & MEM_FULL, bool(mstat & VALID)
        command, port.command, port.latch = port.command, False, False
        fields = port.fields()

        for e in engines:
            e.dropped = False
            e.take = e.end = e.send = False
            tick, idle = e.tick(), not e.run or e.clearing
            e.count = 0 if tick or idle else (e.count + 1) & 0xFFFF
            if tick and e.delay:
                e.delay -= 1
            elif tick:
                # a higher engine comes later and wins
                for space, idx, v in e.execute(pins, self.line if e is engines[0] else None):
                    if space:
                        self.dir = self.dir & ~(1 << idx) | v << idx
                    else:
                        self.level = self.level & ~(1 << idx) | v << idx
        self.dir &= 0xFF00                                  # no direction for 0..7
        self.level &= ~(1 << MISO)                          # output 7 is masked
        for src, dst in moves:
            engines[dst].tx.append(engines[src].rx.pop(0))
        # The line unit's edge: "D+ is uio[0], pin 8 of the pin space, and D- is uio[1], pin 9 ... the same in[8]
        # and in[9] that a WAIT of that clock reads"; "A stopped engine 0 does not stop the unit"
        first = engines[0]
        self.line.edge(self.linecfg, self.linediv, pins >> 8 & 1, pins >> 9 & 1, first.take, first.end, first.send,
                       first.osr)
        # The memory's edge. "RECORD never writes to a full memory; a PUT can": a PUT was accepted with FULL at 0 in
        # its reply and is written whatever an engine has taken since ("A write while a loop plays").
        written = data & 255 if put else None               # "PUT ignores data[15:8]"
        if record is not None:
            written = engines[record].rx.pop(0)
        if feed is not None:
            if memory.head is None:
                raise Undefined(f"byte {memory.rp} of the frame memory was never written")
            engines[feed].tx.append(memory.head)
        memory.edge(written, get or feed is not None)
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
        elif cmd == MEM:
            m = self.memory
            # "With data[15] = 1": "WP <= data[12:0]"; "A pointer write wins."
            if reg == MEM_WP and data >> 15:
                m.wp = data % BYTES
                m.drop()
            elif reg == MEM_RP and data >> 15:
                m.rp = data % BYTES
                m.drop()
            elif reg == BEGIN:                              # "data[15:13] of BEGIN and END ... are ignored"
                m.begin = data % BYTES
            elif reg == END:
                m.end = data % BYTES
            elif reg == ROUTE:                              # "the seven bits it has"
                m.route = data & (RECORD_EN | 3 | FEED_EN | 0x30 | REPEAT)
        elif cmd == CFG2:
            # "Registers 3 to 6, and registers 1, 2 and 7 of the other engines, are reserved and a write to them is
            # ignored."
            if reg == POLYH:
                e.poly = e.poly & 0xFFFF | data << 16
            elif reg == LINEDIV and n == 0:                         # "written at any time, running or stopped"
                self.linediv = data
            elif reg == LINECFG and n == 0:                         # "its other 14 data bits are ignored"
                self.linecfg = data & (ON | LOW)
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
