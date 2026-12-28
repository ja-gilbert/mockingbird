"""The host's side of programs/hd44780.s, and a display for its tests: an
HD44780 on its 4-bit interface that checks the times of its data sheet.
Written by Claude; see docs/ai-use.md."""

CLEAR, HOME = 0x01, 0x02
LONG = 1                                # one long wait is enough for every wait of the data sheet


def write(four, rs=0, waits=0):
    """One write of four bits -> the byte for the program."""
    assert 0 <= four <= 15 and rs in (0, 1) and 0 <= waits <= 7
    return four | rs << 4 | waits << 5


def instruction(code):
    """An instruction byte -> two bytes for the program, with a long wait
    after a clear or a home."""
    slow = LONG if code in (CLEAR, HOME, HOME | 1) else 0
    return [write(code >> 4), write(code & 15, waits=slow)]


def text(chars):
    """Characters, a string or character codes -> bytes for the program."""
    codes = chars.encode("ascii") if isinstance(chars, str) else chars
    return [byte for code in codes for byte in (write(code >> 4, rs=1), write(code & 15, rs=1))]


def start(lines=2):
    """The writes that bring a display into its 4-bit mode from any state,
    the data sheet's "initializing by instruction", then display on,
    cleared, writing to the right: 14 bytes."""
    out = [write(3, waits=LONG), write(3, waits=LONG), write(3), write(2)]
    for code in (0x28 if lines > 1 else 0x20, 0x08, CLEAR, 0x06, 0x0C):
        out += instruction(code)
    return out


def goto(row, column, columns=16):
    """Set the place of the next character: rows 0 to 3."""
    return instruction(0x80 | ((0x40 if row & 1 else 0) + (columns if row & 2 else 0) + column))


def glyph(number, rows):
    """Define character number 0 to 7 from its eight rows of five dots."""
    assert 0 <= number <= 7 and len(rows) == 8
    return instruction(0x40 | number << 3) + text(rows)


class Display:
    """An HD44780 module with R/W tied low, as a device for a bench: it
    takes four bits at every fall of E and checks what the data sheet
    asks of the bus at 2.7 V and of the waits. A write that breaks a rule
    is noted in faults and not taken.

    d4, rs, e: output pins; columns, rows: 16 x 2 or 20 x 4; fosc: the
    display's oscillator in Hz, 270 kHz in the data sheet's tables and 190
    to 350 kHz allowed; clock_ns: the bench's clock. quick: a display
    that is this many times as fast in every time it asks for, for tests
    of what is written, which then run the program at a lower CLKDIV.
    A byte whose halves came with different RS is taken with the second
    and counted in mixed."""

    def __init__(self, d4=0, rs=4, e=5, columns=16, rows=2, fosc=270e3, clock_ns=20, quick=1):
        self.d4, self.rs, self.e = d4, rs, e
        self.columns, self.rows = columns, rows
        self.ns = clock_ns * quick
        self.mixed = 0
        self.slow = 270e3 / fosc
        self.eight, self.two_lines = True, False        # as after the power-on reset
        self.on, self.cursor, self.blink = False, False, False
        self.step, self.shift_on_write, self.shifted = 1, False, 0
        self.ddram, self.cgram = [0x20] * 0x68, [0] * 64
        self.address, self.in_cgram = 0, False
        self.high = None                                # the first four bits of a byte
        self.sets = 0                                   # function sets in 8-bit mode
        self.ready = 0                                  # the clock from which the next byte is taken
        self.bytes, self.faults, self.writes = [], [], []
        self._e, self._rose, self._fell = 0, None, None
        self._four, self._rs, self._four_since, self._rs_since = None, None, 0, 0

    # ---- the bus

    def __call__(self, t, out, oe):
        e, four, rs = (out >> self.e) & 1, (out >> self.d4) & 15, (out >> self.rs) & 1
        if four != self._four:
            self._four, self._four_since = four, t
        if rs != self._rs:
            self._rs, self._rs_since = rs, t
        if self._fell is not None and max(self._four_since, self._rs_since) > self._fell:
            if (max(self._four_since, self._rs_since) - self._fell) * self.ns < 20:
                self.faults.append((t, "RS or the data changed within 20 ns of the fall of E"))
            self._fell = None
        if e and not self._e:
            if (t - self._rs_since) * self.ns < 60:
                self.faults.append((t, "RS was there less than 60 ns before E rose"))
            if self._rose is not None and (t - self._rose) * self.ns < 1000:
                self.faults.append((t, "E rose again within 1000 ns"))
            self._rose = t
        if self._e and not e:
            if (t - self._rose) * self.ns < 450:
                self.faults.append((t, "E was high for less than 450 ns"))
            elif (t - self._four_since) * self.ns < 195:
                self.faults.append((t, "the data were there less than 195 ns before E fell"))
            else:
                self._take(t, four, rs)
            self._fell = t
        self._e = e
        return {}

    def _take(self, t, four, rs):
        self.writes.append((t, four, rs))
        if t < self.ready:
            self.faults.append((t, "a write %.0f us before the display was done" % ((self.ready - t) * self.ns / 1000)))
            self.high = None
            return
        if self.eight:
            self._byte(t, four << 4, rs)
        elif self.high is None:
            self.high = (four, rs)
        else:
            first, was = self.high
            self.high = None
            self.mixed += was != rs
            self._byte(t, first << 4 | four, rs)

    # ---- the controller

    def _wrap(self, address):
        if self.in_cgram:
            return address & 63
        if not self.two_lines:
            return address % 0x50
        if 0x28 <= address < 0x40:
            return 0x40 if self.step > 0 else 0x27
        if address >= 0x68:
            return 0x00
        if address < 0:
            return 0x67
        return address

    def _byte(self, t, byte, rs):
        self.bytes.append((rs, byte))
        us = 37
        if rs:
            if self.in_cgram:
                self.cgram[self.address & 63] = byte & 31
            else:
                self.ddram[self.address] = byte
                if self.shift_on_write:
                    self.shifted += self.step
            self.address = self._wrap(self.address + self.step)
        elif byte & 0x80:
            self.in_cgram = False
            self.address = self._wrap(byte & 0x7F)
        elif byte & 0x40:
            self.in_cgram, self.address = True, byte & 0x3F
        elif byte & 0x20:
            was = self.eight
            self.eight = bool(byte & 0x10)
            if not self.eight or not was:
                self.two_lines = bool(byte & 0x08)
            if was and self.eight:
                self.sets += 1
                us = {1: 4100, 2: 100}.get(self.sets, 37)
            else:
                self.sets = 3
        elif byte & 0x10:
            move = 1 if byte & 0x04 else -1
            if byte & 0x08:
                self.shifted -= move
            else:
                self.address = self._wrap(self.address + move)
        elif byte & 0x08:
            self.on, self.cursor, self.blink = bool(byte & 4), bool(byte & 2), bool(byte & 1)
        elif byte & 0x04:
            self.step, self.shift_on_write = (1 if byte & 2 else -1), bool(byte & 1)
        elif byte & 0x02:
            self.address, self.in_cgram, self.shifted, us = 0, False, 0, 1520
        elif byte & 0x01:
            self.ddram = [0x20] * 0x68
            self.address, self.in_cgram, self.shifted, self.step, us = 0, False, 0, 1, 1520
        if us in (37, 1520):
            us *= self.slow
        self.ready = t + round(us * 1000 / self.ns)

    # ---- what a person sees

    def lines(self):
        """The rows of the glass as strings, '' for each while the display
        is off; a code below 8 is shown as its digit in braces."""
        if not self.on:
            return [""] * self.rows
        out = []
        for row in range(self.rows):
            base = (0x40 if row & 1 else 0) + (self.columns if row & 2 else 0)
            width = 40 if self.two_lines else 80
            first = base & 0x40
            codes = [self.ddram[first + (base - first + self.shifted + k) % width] for k in range(self.columns)]
            out.append("".join("{%d}" % code if code < 8 else chr(code) for code in codes))
        return out
