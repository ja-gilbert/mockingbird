"""Model tests for programs/dht22.s, a reader for the AM2302 (DHT22)
humidity and temperature sensor. Written by Claude, like the program; see
docs/ai-use.md.

The sensor is a model written here (mockingbird/dht.py) from Aosong's
data sheet, with every time of the wire a parameter, so that the tests
can go to the ends of the data sheet's ranges and past them. The runs are
at the program's CLKDIV 250, a tick of 5 us. Where sigrok-cli is
installed, its am230x decoder reads the wire of one reading and checks
the checksum itself.

What is not here: the checksum is the host's; the DHT11, which wants a
start of 18 ms; and no sensor has been on the pins. The chip test is
test/test_sensors_chip.py.
"""
import shutil
import subprocess

import pytest

from bench import Run, source
from mockingbird import asm, dht, isa, model

SOURCE = source("dht22")
DATA = 8
US = 50                                     # clocks
SIGROK = shutil.which("sigrok-cli")
EXAMPLE = [0x02, 0x8C, 0x01, 0x5F, 0xEE]    # the data sheet's: 65.2 % and 35.1 degrees
EDGES = [0xFE, 0x01, 0x00, 0x7F, 0xAA]      # a 0 after a 0, a 0 after a 1 and a 1 after a 1 across two bytes


def reading(data, shift=0, clocks=None, **times):
    """One reading from a sensor that sends data -> (the Run, the sensor)."""
    sensor = dht.Sensor(DATA, data, **times)
    r = Run(SOURCE, pop=True, idle={DATA: 1})
    r.clock(shift, device=sensor)
    r.send(*dht.GO).clock(clocks or 400_000, device=sensor)
    return r, sensor


def right(data=EDGES, **times):
    return all(reading(data, shift=shift, **times)[0].rx == data for shift in (0, 133))


# ---- the helper, by hand

def test_the_bytes_by_hand():
    """The data sheet's example: 0000 0010 1000 1100 is 652, 65.2 %; 0000
    0001 0101 1111 is 351, 35.1 degrees; their sum is 1110 1110. Below
    zero the top bit is set: 1000 0000 0110 0101 is -10.1 degrees."""
    assert dht.frame(65.2, 35.1) == EXAMPLE
    assert dht.parse(EXAMPLE) == (65.2, 35.1, True)
    assert dht.frame(40.0, -10.1)[2:4] == [0x80, 0x65]
    assert dht.parse(dht.frame(40.0, -10.1)) == (40.0, -10.1, True)
    assert dht.parse(EXAMPLE[:4] + [0xEF])[2] is False


# ---- the program

def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 19
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 250}


@pytest.mark.parametrize("humidity, temperature", [(65.2, 35.1), (99.9, -40.0), (0.0, 80.0)])
def test_a_reading(humidity, temperature):
    """The host pushes a byte. The pad pulls the wire low for 258 ticks,
    1.29 ms, and lets go; the sensor answers and sends its five bytes; the
    host pops them, and they are the humidity, the temperature and a
    checksum that fits. The pad drives at no other time, and never
    high."""
    data = dht.frame(humidity, temperature)
    r, sensor = reading(data)
    assert r.rx == data and dht.parse(r.rx) == (humidity, temperature, True)
    assert [n for level, n in model.runs(r.oe(DATA)) if level] == [258 * 250]
    assert 1 not in r.out(DATA)
    assert sensor.readings == 1


def test_the_ends_of_the_data_sheets_ranges():
    """The data sheet gives 48 to 55 us for the low before a bit, 22 to 30
    for the high of a 0, 68 to 75 for the high of a 1, 75 to 85 for the
    two parts of the answer, and 20 to 200 us from the host letting go to
    the answer. All shortest and all longest: both are read."""
    assert right(low=48, zero=22, one=68, answer=(75, 75), wait=20)
    assert right(low=55, zero=30, one=75, answer=(85, 85), wait=200)
    assert right(EXAMPLE, low=48, zero=22, one=68, answer=(75, 75), wait=20)


def test_the_ends_of_sigroks_ranges():
    """sigrok's am230x decoder has a table of its own for the sensor's
    times, wider than the data sheet's: 50 to 90 us for the two parts of
    the answer, 45 to 90 for the low before a bit, 20 to 35 for the high
    of a 0 and 65 to 80 for the high of a 1. Both ends are read."""
    assert right(low=45, zero=20, one=65, answer=(50, 50))
    assert right(low=90, zero=35, one=80, answer=(90, 90))


def test_how_far_the_sensors_times_may_go():
    """Measured, with the other times typical, and pinned from both sides.
    The high of a 0 may be 16 to 44 us, where the data sheet has 22 to 30;
    the high of a 1 has to be 50 us or more, where it has 68 to 75; the
    low before a bit has to be 40 us or more, where it has 48 to 55.
    Shorter highs and lows are lost at a byte boundary, where the program
    comes back to the wire 3 ticks later than inside a byte."""
    assert right(zero=16) and not right(zero=14)
    assert right(zero=44) and not right(zero=46)
    assert right(one=50) and not right(one=48)
    assert right(low=40) and not right(low=35)


def test_how_slowly_the_wire_may_rise():
    """The program looks for the sensor's answer from 20 us after it let
    go. A wire that still reads low then is taken for the answer: with 15
    us the reading is right, with 20 it is not."""
    assert right(rise=15)
    assert not right(rise=20)


def test_a_wrong_checksum_is_the_hosts_to_see():
    data = EXAMPLE[:4] + [0x11]
    r, _ = reading(data)
    assert r.rx == data and dht.parse(r.rx)[2] is False


def test_two_readings():
    """A second byte pushed 10 ms after the first: a second reading, five
    more bytes. The two seconds the sensor wants between readings are the
    host's."""
    sensor = dht.Sensor(DATA, EXAMPLE)
    r = Run(SOURCE, pop=True, idle={DATA: 1})
    r.send(*dht.GO).clock(500_000, device=sensor)
    sensor.data = EDGES
    r.send(*dht.GO).clock(400_000, device=sensor)
    assert r.rx == EXAMPLE + EDGES and sensor.readings == 2


def test_a_host_that_does_not_pop_gets_sixteen_bytes_and_rx_ovf():
    """Three readings fill 15 of the FIFO's 16 bytes and the first byte
    of a fourth fills it. Its other four bytes are dropped and RX_OVF is
    set: the program does not wait for the host in the middle of the
    sensor's bits, so it is back at its PULL and takes a fifth reading.
    The host pops 16 bytes, all right; it sees RX_OVF and clears."""
    sensor = dht.Sensor(DATA, EXAMPLE)
    r = Run(SOURCE, pop=False, idle={DATA: 1})
    for k in range(5):
        assert r.e.rx_ovf == (k == 4)
        r.send(*dht.GO).clock(400_000, device=sensor)
    assert sensor.readings == 5 and r.e.rx_ovf
    r.host.pop = True
    r.clock(30 * 400, device=sensor)
    assert r.rx == (EXAMPLE * 4)[:16], r.rx
    r.clr()
    r.send(*dht.GO).clock(400_000, device=sensor)
    assert r.rx[16:] == EXAMPLE


def test_no_sensor_parks_the_program_until_a_clr():
    """WAIT has no time limit. With nothing but the pull-up on the wire
    the program makes its start and then stays at the first WAIT; it
    takes no further byte. After a CLR a reading is right."""
    r = Run(SOURCE, pop=True, idle={DATA: 1})
    r.send(*dht.GO * 2).clock(200_000)
    assert r.rx == [] and len([s for s in r.seen if s[1] == "PULL"]) == 1 and r.seen[-1][1] == "SETP"
    r.clr()
    sensor = dht.Sensor(DATA, EXAMPLE)
    r.send(*dht.GO).clock(400_000, device=sensor)
    assert r.rx == EXAMPLE


def test_a_clr_inside_the_start_and_a_pad_left_driving_high():
    """A CLR while the pad pulls the wire low: a tick later the pad has
    let go. And an earlier program that left the pad driving high: this
    program lets go in its first tick and sets the pad's level to 0 in
    its second, so the pad never drives high from then on."""
    r = Run(SOURCE, pop=True, idle={DATA: 1})
    r.send(*dht.GO).clock(20_000)
    assert r.oe(DATA)[-1] == 1
    at = len(r.oe(DATA))
    r.clr()
    r.clock(2000)
    assert 1 not in r.oe(DATA)[at + 252:]
    r = Run("       SETP PIN 8, 1\n       SETP DIR 8, 1\nhold:  JMP  hold\n", CLKDIV=250)
    r.clock(2000)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE))
    at = len(r.chip.trace)
    r.chip.start()
    sensor = dht.Sensor(DATA, EXAMPLE)
    r.host.pop = True
    r.send(*dht.GO).clock(400_000, device=sensor)
    oe, out = r.oe(DATA)[at:], r.out(DATA)[at:]
    assert oe.index(0) <= 252 and out.index(0) <= 502
    assert not any(a and b for a, b in zip(oe[oe.index(0):], out[oe.index(0):])), "the pad drove high"
    assert r.rx == EXAMPLE


def test_it_moves_one_pad_and_reads_it():
    r, _ = reading(EXAMPLE)
    assert r.moved(but=[DATA]) == ""
    assert r.used() == ["IN", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 19 words and takes a reading: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={DATA: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE))
    r.chip.start()
    sensor = dht.Sensor(DATA, EXAMPLE)
    r.send(*dht.GO).clock(400_000, device=sensor)
    assert r.rx == EXAMPLE
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"


# ---- sigrok

@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_the_wire_is_read_by_sigrok(tmp_path):
    """sigrok's am230x decoder on the wire of one reading: it accepts the
    start that the program makes and the sensor's answer, reads 65.2 % and
    35.1 degrees, and says that the checksum is right. It works that out
    itself."""
    r, sensor = reading(EXAMPLE)
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 sda sda $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(sensor.wire):
        if now != was:
            text += [f"#{t * 20}", f"{now}sda"]
            was = now
    vcd = tmp_path / "wire.vcd"
    vcd.write_text("\n".join(text + [f"#{len(sensor.wire) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "am230x:sda=sda"], capture_output=True, text=True, timeout=120)
    assert run.stderr == "", run.stderr
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    kept = [text for text in said if not text.startswith(("Bit", "Byte"))]
    assert kept == ["Start", "Response", "Humidity: 65.2 %", "Temperature: 35.1 °C", "Checksum: OK", "End"], kept
