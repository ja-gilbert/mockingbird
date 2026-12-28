"""The host's side of programs/capture.s, and lines for its tests: a SENT
sensor, a radio control receiver, a square wave. Written by Claude; see
docs/ai-use.md."""

LONG = 255                              # a phase of 255 looks or more


def ticks(count):
    """A popped byte -> the phase's length in ticks, give or take 2; None
    for a phase too long to count."""
    return None if count == LONG else 2 * count + 5


def phases(popped):
    """Popped bytes -> [(low, high)] in ticks, a pair for every period;
    a byte left over is dropped."""
    return [(ticks(low), ticks(high)) for low, high in zip(popped[0::2], popped[1::2])]


def periods(popped):
    """Popped bytes -> the time from fall to fall in ticks, give or take
    2; None where a phase was too long."""
    return [None if LONG in pair else 2 * sum(pair) + 10 for pair in zip(popped[0::2], popped[1::2])]


# ---- SENT, SAE J2716: a nibble is 12 + its value ticks from fall to fall

SYNC, ZERO = 56, 12
CRC = [0, 13, 7, 10, 14, 3, 9, 4, 1, 12, 6, 11, 15, 2, 8, 5]      # x^4 + x^3 + x^2 + 1, a nibble at a time


def sent_crc(nibbles):
    """The checksum nibble over the data nibbles: seed 5, and one round
    more at the end, as the standard recommends since 2010."""
    crc = 5
    for nibble in nibbles:
        crc = CRC[crc] ^ nibble
    return CRC[crc]


def sent_pulses(status, data):
    """One message -> its pulses in ticks: the 56, the status nibble, the
    data nibbles and the checksum."""
    return [SYNC] + [ZERO + nibble for nibble in [status, *data, sent_crc(data)]]


def line(pulses, tick, low=5, lead=400, tail=400):
    """Pulses in ticks of tick clocks, each low for low ticks and then
    high -> levels by clock, high before and after."""
    out = [1] * lead
    for n in pulses:
        out += [0] * round(low * tick) + [1] * (round(n * tick) - round(low * tick))
    return out + [0] * round(low * tick) + [1] * tail


def sent_messages(popped, data=6):
    """Popped bytes -> [(status, [data nibbles], checksum right)]. A
    message is found by its 56: a period after which 2 + data periods
    are each 12 to 27 of its 56ths."""
    times = periods(popped)
    out, k = [], 0
    while k + 2 + data < len(times):
        sync, rest = times[k], times[k + 1:k + 3 + data]
        if sync is None or None in rest:
            k += 1
            continue
        nibbles = [round(SYNC * t / sync) - ZERO for t in rest]
        if all(0 <= nibble <= 15 for nibble in nibbles):
            out.append((nibbles[0], nibbles[1:-1], sent_crc(nibbles[1:-1]) == nibbles[-1]))
            k += 3 + data
        else:
            k += 1
    return out


# ---- pulses of a radio control receiver, a square wave

def rc_line(widths, clock_us=0.02, frame_us=20000, lead=400):
    """Channel pulses, high for each width in us and low for the rest of
    frame_us -> levels by clock. The line is low between the pulses."""
    out = [1] * lead + [0] * round(1000 / clock_us)
    for width in widths:
        high = round(width / clock_us)
        out += [1] * high + [0] * (round(frame_us / clock_us) - high)
    return out


def square(period, high, count, lead=400):
    """count periods of period clocks, high for high of them, starting
    with a fall -> levels by clock."""
    return [1] * lead + ([0] * (period - high) + [1] * high) * count + [0] * 200
