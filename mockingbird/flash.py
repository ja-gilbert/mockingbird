"""A small simulated SPI flash for tests of programs/spi_master.s and of the
board steps in mockingbird/board.py: enough of a 25-series memory to give its
ID and to be read, and a record of every command it was sent. Written by
Claude Code; see docs/ai-use.md. Like mdio.py, nothing here knows about
model.py.

SPI mode 0, most significant bit first: the flash takes MOSI at each rising
edge of SCK while CS is low and changes its output after a falling edge. The
first byte after CS falls is the command:

  0x9F   read ID: the three ID bytes, and the same three again for as long
         as SCK runs
  0x03   read: three address bytes follow, then the memory from that address
         on, wrapping at its end (0xFF where there is no memory)
  other  no answer: the output stays off

The output is off (None) while CS is high and until a command has bytes to
give. Nothing here writes or erases: a command that would is only recorded."""

READ_ID, READ = 0x9F, 0x03


class Flash:
    """ident is the three ID bytes, memory what command 0x03 reads. commands
    lists every command byte the flash was sent, so a test can assert that no
    write or erase was among them.

    delay is the flash's clock to output time in clocks: 0 gives the new bit
    in the step that shows SCK fallen, d gives it d steps later."""

    def __init__(self, ident, memory=b"", delay=0):
        self.ident, self.memory, self.delay = bytes(ident), bytes(memory), delay
        self.commands = []
        self._sck, self._n, self._word, self._cmd, self._addr = 0, 0, 0, None, 0
        self._t, self._late, self._miso = 0, [], None   # _late: (step it is due, level) on their way out

    def _bit(self):
        """The level for the falling edge after _n rising edges, or None."""
        if self._cmd == READ_ID and self._n >= 8:
            i = self._n - 8
            byte = self.ident[i // 8 % len(self.ident)]
        elif self._cmd == READ and self._n >= 32:
            i = self._n - 32
            byte = self.memory[(self._addr + i // 8) % len(self.memory)] if self.memory else 0xFF
        else:
            return None
        return byte >> (7 - i % 8) & 1

    def step(self, cs, sck, mosi):
        """One clock: the levels of CS, SCK and MOSI in -> the level the flash
        drives on MISO, or None while its output is off."""
        rise, fall = sck and not self._sck, self._sck and not sck
        self._sck = sck
        self._t += 1
        if cs:                                  # not selected: the output is off at once
            self._n, self._word, self._cmd, self._late, self._miso = 0, 0, None, [], None
            return None
        if rise:
            self._word = (self._word << 1 | mosi) & 0xFFFFFFFF
            self._n += 1
            if self._n == 8:
                self._cmd = self._word
                self.commands.append(self._cmd)
            elif self._n == 32:
                self._addr = self._word & 0xFFFFFF
        elif fall:
            level = self._bit()
            if level is not None:
                self._late.append((self._t + self.delay, level))
        while self._late and self._late[0][0] <= self._t:
            self._miso = self._late.pop(0)[1]
        return self._miso
