"""mockingbird/parts.py, a 24LC256 memory and a DS18B20 thermometer on the
board, against the simulated bridge of tests/bridge_model.py. Written by
Claude; see docs/ai-use.md.

The two parts here are written from their data sheets and not from parts.py.
What nobody here wrote: sigrok's decoders read both wires, and the numbers of
the thermometer come from the data sheet's own table and from two real
sensors in a recording of the sigrok project."""
import shutil
import subprocess
from pathlib import Path

import pytest
from bridge_model import BridgePort

from mockingbird import ds18b20, i2c, load, parts
from mockingbird import onewire as ow
from mockingbird.host import Host, HostError, SerialLink

SIGROK = shutil.which("sigrok-cli")
RECORDING = Path(__file__).parent / "recordings" / "2xds18b20.sr"
MS = 50_000                         # clocks


def on(port):
    return Host(SerialLink(port, sleep=port.sleep))


# ---- a 24LC256, from Microchip's data sheet DS20001203

class Eeprom:
    """32,768 cells. It acknowledges its control byte, 1010 A2 A1 A0 R/W, two address bytes and every data byte. A
    STOP after data starts the write, busy clocks long, in which it acknowledges nothing. An address counts up inside
    its page of 64 for a write and through the whole memory for a read. With WP high it acknowledges all the same and
    writes nothing. For i2c.Bus, which calls step() once per clock."""

    def __init__(self, pins=0, busy=5 * MS, wp=0, cells=b""):
        self.control, self.busy, self.wp = 0xA0 | pins << 1, busy, wp
        self.cells = bytearray(cells.ljust(32768, b"\xFF"))
        self.at, self.writes = 0, 0
        self._t = self._until = self._n = self._byte = 0
        self._last, self._pull = (1, 1), False
        self._state, self._taken, self._more = None, [], False     # None: deaf until a START

    def step(self, sda, scl):
        (was, before), self._last, self._t = self._last, (sda, scl), self._t + 1
        if scl and before and sda != was:
            if sda and self._state == "listen" and len(self._taken) > 3 and self._n == 1 and not self.wp:
                for byte in self._taken[3:]:
                    self.cells[self.at] = byte
                    self.at = self.at & ~63 | self.at + 1 & 63
                self.writes, self._until = self.writes + 1, self._t + self.busy
            self._state = None if sda or self._t < self._until else "listen"
            self._taken, self._n, self._byte, self._pull = [], 0, 0, False
        elif scl and not before and self._state:
            self._n += 1
            if self._state == "listen" and self._n <= 8:
                self._byte = self._byte << 1 | sda
            elif self._state == "send" and self._n == 9:
                self._more = not sda
        elif before and not scl and self._state:
            self._fell()
        return self._pull, False

    def _fell(self):
        if self._state == "listen" and self._n == 8:
            self._taken.append(self._byte)
            self._pull = len(self._taken) > 1 or self._byte & 0xFE == self.control
            if not self._pull:
                self._state = None
        elif self._state == "listen" and self._n == 9:
            self._pull, self._n, self._byte = False, 0, 0
            if len(self._taken) == 3:
                self.at = (self._taken[1] << 8 | self._taken[2]) & 0x7FFF
            if self._taken == [self.control | 1]:
                self._state = "send"
                self._next()
        elif self._state == "send" and self._n == 9:
            self._state = "send" if self._more else None
            self._pull = False
            if self._more:
                self._next()
        elif self._state == "send":
            self._pull = self._n < 8 and not self._byte >> 7 - self._n & 1

    def _next(self):
        self._byte, self._n = self.cells[self.at], 0
        self.at = self.at + 1 & 0x7FFF
        self._pull = not self._byte >> 7


class OnTheBus:
    """A part with pull-ups on pads 8 and 9 of the fake board."""

    def __init__(self, port, part=None, stuck_scl=False):
        self.bus, self.stuck, self.high = i2c.Bus(part), stuck_scl, 0
        port.attach(self)

    def __call__(self, chip):
        out, oe = chip.pins.out, chip.pins.oe
        self.high += bool(oe & 3 & out >> 8)                # an I2C pad never drives high
        sda, scl = self.bus.clock(bool(oe & 1), bool(oe & 2))
        chip.set_input(8, sda)
        chip.set_input(9, 0 if self.stuck else scl)


def memory_on(part=None, **kw):
    port = BridgePort()
    return on(port), OnTheBus(port, part, **kw)


def test_a_word_is_written_and_read_back():
    part = Eeprom()
    host, wires = memory_on(part)
    ok, data, verdict = parts.memory(host, b"HELLO")
    assert (ok, data) == (True, b"HELLO"), verdict
    assert verdict == 'the memory held FF FF FF FF FF. Written and read back: 48 45 4C 4C 4F   "HELLO"'
    assert part.cells[:6] == b"HELLO\xFF" and part.writes == 1 and wires.high == 0
    frames = i2c.decode(wires.bus.sda, wires.bus.scl)
    assert frames[:3] == [[(0xA0, True), (0, True), (0, True)], [(0xA1, True)] + [(0xFF, True)] * 4 + [(0xFF, False)],
                          [(0xA0, True), (0, True), (0, True)] + [(b, True) for b in b"HELLO"]]
    refused = [f for f in frames if not f[0][1]]
    assert refused and frames[-1] == [(0xA1, True)] + [(b, True) for b in b"HELL"] + [(0x4F, False)], "it asked while the memory wrote"


def test_a_whole_page_and_a_page_further_up():
    part, page = Eeprom(busy=MS // 10), bytes(range(0x20, 0x60))
    host, _ = memory_on(part)
    ok, data, _ = parts.memory(host, page, at=0x1240)
    assert (ok, data) == (True, page) and part.cells[0x1240:0x1280] == page and part.cells.count(0xFF) == 32768 - 64
    for data, at in ((b"", 0), (bytes(65), 0), (b"x", 1)):
        with pytest.raises(ValueError, match="1 to 64 bytes"):
            parts.memory(host, data, at)


def test_a_text_that_was_there_already_is_said():
    host, _ = memory_on(Eeprom(busy=MS // 10, cells=b"HELLO"))
    ok, _, verdict = parts.memory(host, b"HELLO")
    assert ok and "did before this write too" in verdict


def test_a_memory_that_is_write_protected_is_not_taken_for_written():
    part = Eeprom(wp=1, cells=b"older")
    host, _ = memory_on(part)
    ok, data, verdict = parts.memory(host, b"HELLO")
    assert (ok, data) == (False, b"older") and "is WP at ground?" in verdict and part.cells[:5] == b"older"


@pytest.mark.parametrize("part", [None, Eeprom(pins=1)])
def test_no_memory_or_one_at_another_address(part):
    host, _ = memory_on(part)
    ok, data, verdict = parts.memory(host, b"HELLO")
    assert (ok, data) == (False, b"") and verdict.startswith("no memory answers")


def test_a_memory_that_never_ends_its_write():
    host, _ = memory_on(Eeprom(busy=10 ** 9))
    ok, data, verdict = parts.memory(host, b"HELLO")
    assert (ok, data) == (False, b"") and "refused the write" in verdict


def test_a_memory_that_refuses_one_byte_in_the_middle():
    class Refuses(Eeprom):
        def _fell(self):
            super()._fell()
            if len(self._taken) == 6:           # its control byte, the address, two bytes, and then this one
                self._state, self._pull = None, False
    part = Refuses()
    host, _ = memory_on(part)
    ok, data, verdict = parts.memory(host, b"HELLO")
    assert (ok, data) == (False, b"") and "refused the write" in verdict and part.writes == 0


def test_a_clock_line_that_stays_low():
    host, _ = memory_on(stuck_scl=True)
    ok, _, verdict = parts.memory(host)
    assert not ok and verdict.startswith("SCL stays low")


def test_a_board_that_stops_answering_is_not_taken_for_a_wire():
    port = BridgePort()
    OnTheBus(port, Eeprom())
    host, read = on(port), port.read
    port.read = lambda n: read(n) if len(port.written) < 20 else b""
    with pytest.raises(HostError, match="the bridge answered"):
        parts.memory(host)


@pytest.mark.parametrize("spoil", [lambda reply: b"\x00" + reply[1:], lambda reply: reply[:-1]], ids=["a wrong ID", "a byte short"])
@pytest.mark.parametrize("after", [10, 13, 16, 19, 22])
def test_one_reply_that_goes_wrong_is_not_taken_for_a_wire(spoil, after):
    """The bus is right and the program waits for its next command, which makes the chip report STALLED as well."""
    port = BridgePort()
    OnTheBus(port, Eeprom(busy=MS // 10))
    host, read, spoilt = on(port), port.read, []

    def once(n):
        reply = read(n)
        if spoilt or len(port.written) < after:
            return reply
        spoilt.append(reply)
        return spoil(reply)
    port.read = once
    with pytest.raises(HostError):
        parts.memory(host, b"HELLO")
    assert spoilt


# ---- a DS18B20, from its data sheet

ROM = ow.rom_code(0x28, 0x054A3F1B)
POWER_UP = bytes.fromhex("50 05 4B 46 7F FF 0C 10 1C")


def pad(raw, config=0x7F):
    body = raw.to_bytes(2, "little") + bytes([0x4B, 0x46, config, 0xFF, 0x0C, 0x10])
    return body + bytes([ow.crc8(body)])


class Thermometer(ds18b20.Sensor):
    """Knows Skip ROM, Convert T, Read Scratchpad and Read Power Supply. pads are its scratchpads, one for each
    conversion that has ended; before the first it holds the power-up value. A conversion goes on through a reset."""

    def __init__(self, *pads, convert=MS, supplied=True, **more):
        super().__init__(ROM, convert, **more)
        self.pads, self.pad, self.due, self.supplied = list(pads), POWER_UP, None, supplied

    def _session(self):
        command = yield from self._byte("rom")
        if command != ow.SKIP_ROM:
            return self._error(f"unknown ROM command 0x{command:02X}")
        command = yield from self._byte("taken")
        if command == 0x44:
            self.began, self.due = self._t, self._t + self.convert
            while True:
                yield 1                             # Sensor makes it a 0 until the conversion is over
        if command == 0xB4:
            while True:
                yield int(self.supplied)
        if command != 0xBE:
            return self._error(f"unknown function command 0x{command:02X}")
        if self.due is not None and self._t >= self.due:
            self.pad, self.due = self.pads.pop(0), None
        for byte in self.pad:
            yield from self._byte("sent", byte)
        while True:
            yield 1


class OnTheWire:
    def __init__(self, port, *sensors, rise=100):
        self.wire = ow.Wire(*sensors, rise=rise)
        port.attach(self)

    def __call__(self, chip):
        chip.set_input(13, self.wire.clock(chip.pins.out >> 13 & 1, chip.pins.oe >> 5 & 1))


def sensor_on(*sensors, **kw):
    port = BridgePort()
    return on(port), OnTheWire(port, *sensors, **kw)


def test_one_measurement():
    sensor = Thermometer(pad(0x0191))
    host, wires = sensor_on(sensor)
    assert parts.thermometer(host) == (True, pad(0x0191), "25.1 C   77.1 F")
    assert sensor.errors == [] and wires.wire.driven_high == []
    told = [b for what, b in sensor.log if what in ("rom", "taken")]
    assert told == [0xCC, 0xB4, 0xCC, 0x44, 0xCC, 0xBE]
    assert not [x for x in ow.decode(wires.wire.level) if isinstance(x, ow.Error)]


def test_the_data_sheets_table_of_temperatures():
    """Table 1 of the data sheet, and for fewer bits the undefined ones set."""
    table = {0x07D0: 125, 0x0191: 25.0625, 0x00A2: 10.125, 0x0008: 0.5, 0x0000: 0, 0xFFF8: -0.5, 0xFF5E: -10.125,
             0xFE6F: -25.0625, 0xFC90: -55}
    assert {raw: parts.celsius(pad(raw)) for raw in table} == table
    assert [parts.celsius(pad(0x0197, config)) for config in (0x1F, 0x3F, 0x5F, 0x7F)] == [25.0, 25.25, 25.375, 25.4375]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_two_real_sensors():
    """What sigrok's decoder reads off the recording: each sensor's nine bytes, as the command takes them."""
    said = subprocess.run([SIGROK, "-i", str(RECORDING), "-P", "onewire_link:owr=0,onewire_network,ds28ea00", "-A", "ds28ea00"],
                          capture_output=True, text=True, timeout=60).stdout.split("'Read scratchpad'")
    pads = {bytes(int(line.split("0x")[1], 16) for line in part.splitlines() if "Scratchpad data" in line)[:9] for part in said[1:]}
    assert {(parts.celsius(p), ow.crc8(p)) for p in pads} == {(24.125, 0), (24.0625, 0)}
    hosts = [sensor_on(Thermometer(p))[0] for p in sorted(pads)]
    assert [parts.thermometer(host)[2] for host in hosts] == ["24.1 C   75.3 F", "24.1 C   75.4 F"]


def test_a_sensor_that_takes_the_750_ms_is_waited_for(monkeypatch):
    """In 30 ms here, for the model's sake: the command looks again and again, and reads the new number, not the old."""
    host, wires = sensor_on(Thermometer(pad(0x0191), convert=30 * MS))
    assert parts.thermometer(host)[0]
    monkeypatch.setattr(parts, "SLOWEST", 0.02)
    host, _ = sensor_on(Thermometer(pad(0x0191), convert=500 * MS))
    before = host.link.port.now
    assert parts.thermometer(host) == (False, b"", "the sensor was still measuring after 0.02 s")
    assert (host.link.port.now - before) / MS < 60, "the resets and commands take the rest"
    monkeypatch.undo()
    assert parts.SLOWEST > 0.75


@pytest.mark.parametrize("sensors, wire, said", [
    ((), {}, "no sensor answers"),
    ((Thermometer(supplied=False),), {}, "no supply of its own"),
    ((Thermometer(pad(0x0191)[:8] + b"\x00"),), {}, "the CRC is wrong"),
    ((Thermometer(bytes(9)),), {}, "the CRC is wrong"),
    ((Thermometer(b"\xFF" * 9),), {}, "the CRC is wrong"),
    ((Thermometer(POWER_UP),), {}, "85 degrees is what the sensor says before it has measured"),
])
def test_what_can_be_wrong_with_a_sensor(sensors, wire, said):
    host, _ = sensor_on(*sensors, **wire)
    ok, _, verdict = parts.thermometer(host)
    assert not ok and said in verdict


def test_a_wire_that_stays_low():
    host, wires = sensor_on()
    wires.wire.stuck = True
    ok, _, verdict = parts.thermometer(host)
    assert not ok and verdict.startswith("the wire stays low")


# ---- sigrok reads both wires

def sigrok(tmp_path, lines, *args):
    """lines: {name: a level per clock} -> what sigrok prints for them"""
    names = dict(zip("ab", lines))
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", *[f"$var wire 1 {c} {name} $end" for c, name in names.items()],
                 "$upscope $end", "$enddefinitions $end"], {}
    for t, now in enumerate(zip(*lines.values())):
        new = [f"{level}{c}" for c, level in zip(names, now) if was.get(c) != level]
        if new:
            text += [f"#{20 * t}", *new]
            was = dict(zip(names, now))
    vcd = tmp_path / "wires.vcd"
    vcd.write_text("\n".join([*text, f"#{20 * len(next(iter(lines.values())))}"]) + "\n")
    out = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", *args], capture_output=True, text=True, timeout=120)
    return [line.split(": ", 1)[1] for line in out.stdout.splitlines()]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_writing_and_the_reading_of_the_memory(tmp_path):
    """Its decoder for a 256 kbit memory with pages of 64 bytes."""
    host, wires = memory_on(Eeprom(busy=MS // 10))
    assert parts.memory(host, b"HELLO")[0]
    said = sigrok(tmp_path, {"scl": wires.bus.scl, "sda": wires.bus.sda}, "-P",
                  "i2c:scl=scl:sda=sda,eeprom24xx:chip=onsemi_cat24c256", "-A",
                  "eeprom24xx=warnings:page-write:seq-random-read:random-read:byte-write")
    assert said == ["Sequential random read (addr=0000, 5 bytes): FF FF FF FF FF", "Page write (addr=0000, 5 bytes): 48 45 4C 4C 4F",
                    "Sequential random read (addr=0000, 5 bytes): 48 45 4C 4C 4F"]


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_sigrok_reads_the_session_with_the_thermometer(tmp_path):
    host, wires = sensor_on(Thermometer(pad(0x0191), convert=100))
    assert parts.thermometer(host)[0]
    said = sigrok(tmp_path, {"owr": wires.wire.level}, "-P", "onewire_link:owr=owr,onewire_network", "-A", "onewire_network")
    begin = ["Reset/presence: true", "ROM command: 0xcc 'Skip ROM'"]
    assert said == [*begin, "Data: 0xb4", *begin, "Data: 0x44", *begin, "Data: 0xbe", *[f"Data: 0x{b:02x}" for b in pad(0x0191)]]


# ---- the command line

@pytest.fixture
def cli(monkeypatch, capsys):
    def run(port, *args):
        monkeypatch.setattr(load, "open_serial", lambda name: port)
        monkeypatch.setattr(load, "SerialLink", lambda p: SerialLink(p, sleep=p.sleep))
        return parts.main(["--port", "fake", *args]), capsys.readouterr().out.splitlines()
    return run


def test_the_command_writes_a_word(cli, monkeypatch):
    port, part = BridgePort(), Eeprom(busy=MS // 10)
    OnTheBus(port, part)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    rc, out = cli(port, "memory", "--text", "HELLO")
    assert rc == 0 and part.cells[:5] == b"HELLO" and out[0] == parts.NEEDS["memory"] and '"HELLO"' in out[1]
    rc, out = cli(BridgePort(), "--yes", "memory")
    assert rc == 1 and out[1].startswith("NOT as expected: no memory answers")


def test_the_command_measures_again_and_again_and_survives_a_bad_reading(cli):
    """Two fingers on the sensor: the number climbs. In the middle a contact is loose for one reading."""
    port = BridgePort()
    OnTheWire(port, Thermometer(pad(0x0170), b"\x01" * 9, pad(0x0180), pad(0x0190)))
    rc, out = cli(port, "--yes", "--count", "4", "thermometer")
    assert rc == 0 and [line.split("   ")[0] for line in out[1::2]] == ["23.0 C", "24.0 C"] and "the CRC is wrong" in out[2]
    assert out[4].startswith("25.0 C") and len(out) == 5
    port = BridgePort()
    OnTheWire(port, Thermometer(pad(0x0170), *[b"\x01" * 9] * 3))
    rc, out = cli(port, "--yes", "thermometer")
    assert rc == 1 and len(out) == 5, "three bad ones in a row end it"
    assert cli(BridgePort(), "--yes", "thermometer")[0] == 1


def test_ctrl_c_is_how_the_measuring_ends(cli, monkeypatch):
    monkeypatch.setattr(parts, "start_thermometer", lambda host: None)
    monkeypatch.setattr(parts, "measure", lambda host: (_ for _ in ()).throw(KeyboardInterrupt))
    assert cli(BridgePort(), "--yes", "thermometer")[0] == 0


@pytest.mark.parametrize("args", [["--text", ""], ["--text", "x" * 65], ["--text", "\u00e9"], ["--count", "0"], ["--count", "-1"]])
def test_what_the_command_line_refuses(args, capsys):
    with pytest.raises(SystemExit) as e:
        parts.main(["--port", "fake", "memory", *args])
    assert e.value.code == 2
