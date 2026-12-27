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
