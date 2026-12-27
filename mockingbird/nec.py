"""The host's side of programs/ir_nec_tx.s and programs/ir_nec_rx.s, a
reader of the transmitter's LED pin, and a receiver module for the
receiver. Written by Claude; see docs/ai-use.md.

The NEC infrared protocol, as its many descriptions give it: a carrier of
38 kHz; a leader burst of 9 ms and a pause of 4.5 ms; 32 bits, the low bit
of each byte first, each a burst of 562.5 us and a pause, 1.125 ms from
burst to burst for a 0 and 2.25 ms for a 1; a last burst. The bytes are an
address, its inverse, a command and its inverse; the extended form uses
the first two for a 16-bit address. A repeat code is the leader burst, a
pause of 2.25 ms and one burst."""

CYCLE = 6           # ticks of the program per carrier cycle
FRAME_PAUSE, REPEAT_PAUSE = 127, 63
LEADER, PAUSE, REPEAT, MARK, ZERO, ONE = 9000.0, 4500.0, 2250.0, 562.5, 1125.0, 2250.0     # us


def frame(address, command):
    """-> the bytes to push for a frame with an 8-bit address."""
    assert 0 <= address <= 0xFF and 0 <= command <= 0xFF
    return [FRAME_PAUSE, 32, address, address ^ 0xFF, command, command ^ 0xFF]


def extended(address, command):
    """-> the bytes to push for a frame with a 16-bit address."""
    assert 0 <= address <= 0xFFFF and 0 <= command <= 0xFF
    return [FRAME_PAUSE, 32, address & 0xFF, address >> 8, command, command ^ 0xFF]


def repeat():
    return [REPEAT_PAUSE, 0]


def bursts(levels, cycle):
    """The LED pin, a level per clock -> [(start, cycles, end)] of every
    burst: the clock of its first rising edge, how many times the LED went
    on, and the clock at which it last went off. Two rising edges belong to
    one burst when they are less than four cycles apart, about what a
    receiver module needs to see a burst end; cycle is in clocks."""
    out, start, count, last, off = [], None, 0, None, None
    for t in range(1, len(levels)):
        if levels[t] and not levels[t - 1]:
            if start is not None and t - last >= 4 * cycle:
                out.append((start, count, off))
                start = None
            if start is None:
                start, count = t, 0
            count, last = count + 1, t
        elif levels[t - 1] and not levels[t]:
            off = t
    if start is not None:
        out.append((start, count, off))
    return out


def read(levels, cycle, clock_us=0.02, tolerance=0.1):
    """The LED pin -> what a receiver makes of it: ("frame", [bytes], clock)
    for a leader with 32 bits or another number of whole bytes and a last
    burst, ("repeat", clock) for a repeat code, ("error", what, clock) for
    anything else. Every time has to be within the tolerance of the
    protocol's, measured as a receiver module shows it: from the start of
    one burst to the start of the next, and the length of a burst."""
    def near(clocks, us):
        return abs(clocks * clock_us - us) <= tolerance * us

    found, k, marks = [], 0, bursts(levels, cycle)
    while k < len(marks):
        start, count, end = marks[k]
        if not near(end - start, LEADER) or k + 1 == len(marks):
            found.append(("error", f"a burst of {count} cycles where a leader should be", start))
            k += 1
            continue
        after = marks[k + 1][0] - start
        if near(after, LEADER + REPEAT):
            ok = near(marks[k + 1][2] - marks[k + 1][0], MARK)
            found.append(("repeat", start) if ok else ("error", "a repeat code with a wrong burst", start))
            k += 2
            continue
        if not near(after, LEADER + PAUSE):
            found.append(("error", f"{after * clock_us:.0f} us from the leader to the next burst", start))
            k += 1
            continue
        bits, k = [], k + 1
        while k + 1 < len(marks) and near(marks[k][2] - marks[k][0], MARK):
            step = marks[k + 1][0] - marks[k][0]
            if near(step, ZERO):
                bits.append(0)
            elif near(step, ONE):
                bits.append(1)
            else:
                break
            k += 1
        last_ok = k < len(marks) and near(marks[k][2] - marks[k][0], MARK)
        k += 1
        if not last_ok or not bits or len(bits) % 8:
            found.append(("error", f"{len(bits)} bits after a leader", start))
        else:
            found.append(("frame", [sum(bit << n for n, bit in enumerate(bits[at:at + 8])) for at in range(0, len(bits), 8)], start))
    return found


# ---- the receiving side: programs/ir_nec_rx.s

def module(parts, clock_us, speed=1.0, longer=0.0, lead=2000.0):
    """The output of a receiver module, a level per clock: high, and low
    for as long as a burst lasts. parts: ("frame", [bytes]) or ("frame",
    [bytes], us of pause after it), ("repeat",), ("bits", [bytes], n) for
    a frame that breaks off after n bits with no last burst, ("raw", [us
    of burst, us of pause, ...]). speed makes every time that much longer;
    longer is how many us a module makes every burst longer, taken from
    the pause after it, as real ones do by up to 160 us either way."""
    out = [1] * round(lead / clock_us)

    def burst(us):
        out.extend([0] * round((us * speed + longer) / clock_us))

    def pause(us):
        out.extend([1] * round((us * speed - longer) / clock_us))

    for part in parts:
        if part[0] == "frame":
            burst(LEADER), pause(PAUSE)
            for byte in part[1]:
                for n in range(8):
                    burst(MARK), pause((ONE if byte >> n & 1 else ZERO) - MARK)
            burst(MARK), pause(part[2] if len(part) > 2 else 40000.0)
        elif part[0] == "bits":
            burst(LEADER), pause(PAUSE)
            for n in range(part[2]):
                burst(MARK), pause((ONE if part[1][n // 8] >> n % 8 & 1 else ZERO) - MARK)
            pause(40000.0)
        elif part[0] == "repeat":
            burst(LEADER), pause(REPEAT), burst(MARK), pause(96000.0)
        else:
            for k, us in enumerate(part[1]):
                (pause if k % 2 else burst)(us)
    return out


def groups(popped):
    """The bytes popped from programs/ir_nec_rx.s, four at a time ->
    ("frame", address, command) with an 8-bit address, ("extended",
    address, command) with 16 bits, ("repeat", n) with the byte that is
    left of the program's count, ("broken", [four bytes]). Bytes that do
    not fill a group of four are left out."""
    found = []
    for at in range(0, len(popped) - 3, 4):
        a, b, c, d = popped[at:at + 4]
        if (a, b, c) == (0, 0, 0) and 0 < d <= 47:
            found.append(("repeat", d))
        elif c ^ d != 0xFF:
            found.append(("broken", [a, b, c, d]))
        elif a ^ b == 0xFF:
            found.append(("frame", a, c))
        else:
            found.append(("extended", a | b << 8, c))
    return found
