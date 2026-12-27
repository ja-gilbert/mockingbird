"""The host's side of programs/i2s_tx.s, and a reader of the three lines.
Written by Claude; see docs/ai-use.md.

I2S in the Philips format: SD and WS are taken on the rising edge of SCK.
WS is low for the left word and high for the right, and it changes one bit
early: the bit taken at the edge where WS is first seen changed is the last
bit of the word before, and the next bit is the first of the new word, its
top bit."""

TICKS = 16          # of the program per bit: SCK low for 8, high for 8


def fifo(pairs):
    """[(left, right), ...] as 16-bit numbers -> the bytes to push."""
    out = []
    for pair in pairs:
        for word in pair:
            assert 0 <= word <= 0xFFFF
            out += [word >> 8, word & 0xFF]
    return out


def read(sck, ws, sd):
    """The three lines, a level per clock -> [(channel, bits, value, clock)],
    one entry for every word that ended: "L" or "R", how many bits it had,
    their value with the first bit on top, and the clock of the rising edge
    that took its last bit. The bits before WS first changes belong to no
    whole word and are counted like one."""
    words, value, bits, was = [], 0, 0, None
    for t in range(1, len(sck)):
        if not (sck[t] and not sck[t - 1]):
            continue
        value, bits = (value << 1) | sd[t], bits + 1
        if was is not None and ws[t] != was:
            words.append(("R" if was else "L", bits, value, t))
            value = bits = 0
        was = ws[t]
    return words


def lines(pairs, tick, sd_before=0):
    """The three lines for these pairs as programs/i2s_tx.s makes them, a
    level per clock, from the falling edge of SCK in the bit that takes WS
    low before the first word to the rising edge in the last bit of the
    last. tick: clocks per tick, the CLKDIV. Every bit is SCK low for 8
    ticks and high for 8. SD changes 1 tick after SCK falls, and 2 ticks
    after it in the last bit of a word, where WS changes 1 tick after it.
    -> (sck, ws, sd)"""
    sck, ws, sd = [], [], []
    stream = [(1, sd_before, True)]                  # (the WS of the word, the bit, the last bit of a word)
    for left, right in pairs:
        for level, word in ((0, left), (1, right)):
            stream += [(level, (word >> k) & 1, k == 0) for k in range(15, -1, -1)]
    now_ws, now_sd = 1, sd_before
    for level, bit, last in stream:
        for k in range(TICKS):
            if last and k == 1:
                now_ws = 1 - level
            if k == (2 if last else 1):
                now_sd = bit
            sck += [int(k >= 8)] * tick
            ws += [now_ws] * tick
            sd += [now_sd] * tick
    cut = len(sck) - 8 * tick + 1
    return sck[:cut], ws[:cut], sd[:cut]


# ---- the receiving side, programs/i2s_rx.s

def samples(popped):
    """What the host popped from programs/i2s_rx.s, three bytes a frame ->
    the samples, numbers in two's complement of 24 bits."""
    assert len(popped) % 3 == 0, len(popped)
    out = []
    for k in range(0, len(popped), 3):
        value = popped[k] << 16 | popped[k + 1] << 8 | popped[k + 2]
        out.append(value - (1 << 24) if value >> 23 else value)
    return out


class Microphone:
    """An I2S microphone for clock() or play(): sck and ws are outputs of
    the chip, sd an input. It sends values, numbers of 24 bits in two's
    complement, one for every frame, in the left word, or in the right
    with right=True: the top bit one period of SCK after WS changed, each
    bit tpd clocks after SCK fell. Outside its 24 bits it lets SD go, and
    a pull-down makes that a 0; other gives the level there in its place,
    as a second microphone would. .frames counts the frames it began,
    .periods lists the periods of SCK in each whole frame, .low and .high
    the clocks of SCK's two halves."""

    def __init__(self, sck, ws, sd, values, right=False, tpd=1, other=0):
        self.sck, self.ws, self.sd, self.values, self.right, self.tpd, self.other = sck, ws, sd, list(values), right, tpd, other
        self.frames, self.periods, self.low, self.high = 0, [], set(), set()
        self.was_sck, self.seen_ws, self.level, self.plan = None, None, other, []
        self.bits, self.begin, self.edge, self.n = [], False, None, 0

    def __call__(self, t, out, oe):
        sck, ws = (out >> self.sck) & 1, (out >> self.ws) & 1
        if self.was_sck is not None and sck != self.was_sck:
            if self.edge is not None:
                (self.low if sck else self.high).add(t - self.edge)
            self.edge = t
            if sck:                                     # SCK rose: WS is taken
                self.n += 1
                if self.seen_ws is not None and ws != self.seen_ws:
                    if not ws:
                        if self.frames:
                            self.periods.append(self.n)
                        self.frames, self.n = self.frames + 1, 0
                    self.begin = bool(ws) == self.right             # this microphone's word comes
                self.seen_ws = ws
            else:                                       # SCK fell: the next bit
                if self.begin:
                    value = self.values.pop(0) if self.values else 0
                    self.bits = [(value >> k) & 1 for k in range(23, -1, -1)] + [None]
                    self.begin = False
                if self.bits:
                    bit = self.bits.pop(0)
                    self.plan.append((t + self.tpd, self.other if bit is None else bit))
        while self.plan and self.plan[0][0] <= t:
            self.level = self.plan.pop(0)[1]
        self.was_sck = sck
        return {self.sd: self.level}
