"""programs/ds18b20_check.s in the model, on a wire with a sensor. Written by
Claude, like the program; see docs/ai-use.md.

Three sensors answer here. Sensor of mockingbird/ds18b20.py is strict: it
notes every low that breaks the data sheet, and its four times move over the
data sheet's windows. Plain, in this file, shares no code with it and runs at
one clock for a microsecond, so that the long conversions of the study of
copies fit into a run. And the recording 2xds18b20.sr of the sigrok project,
two sensors that an STM32 read, gives ROM codes and times that nobody here
made.

What no test here can show is that a real sensor has the times of the study,
or that a real wire rises as the one here does. That is for the bench."""
from functools import lru_cache
from itertools import product
from pathlib import Path

import pytest

from bench import Run, hexes, source
from mockingbird import ds18b20 as ds
from mockingbird import onewire as ow
from mockingbird import recording
from mockingbird.onewire import us

NAME = "ds18b20_check"
DQ = 13
RECORDING = Path(__file__).parent / "recordings" / "2xds18b20.sr"
GENUINE = ow.rom_code(0x28, 0x000005_4A3F1B)            # 28-1B-3F-4A-05-00-00, the pattern of family A1
AFTER_CONVERT = 1384                                    # us, from the end of Convert T to the first poll, less byte 12


def go(wire, clocks, **cfg):
    """The program on a wire, for so many clocks -> the Run. The host pops nothing: the 14 bytes fit in the FIFO."""
    run = Run(source(NAME), idle={DQ: 1}, **cfg)
    run.chip.pins.out = 1 << DQ                         # an output left high by the program before
    return run.clock(clocks, device=lambda t, out, oe: {DQ: wire.clock(out >> DQ & 1, oe >> DQ - 8 & 1)})


def strict(convert=us(1700), rom=GENUINE, rise=0, clocks=None, **times):
    """-> (what the host finds in the FIFO, the wire, the sensor, the run)"""
    sensor = ds.Sensor(rom, convert, **times)
    wire = ow.Wire(sensor, rise=rise)
    run = go(wire, clocks or convert + us(8700))
    return list(run.e.rx), wire, sensor, run


def ticks(clocks, first):
    """The count of a WAIT that looks for the first time first ticks after the chip moved the wire, or saw it move,
    when what it waits for is on the wire so many clocks after that. Two clocks are the chip's own two flip-flops."""
    return max(0, -(-(clocks + 2) // 50) - first)


@lru_cache(maxsize=None)
def cornered(which, rise):
    return strict(rise=rise, **ow.corner(which))


CORNERS = [("".join(c), us(3) * (c.count("l") % 2)) for c in product("el", repeat=4)]


@pytest.mark.parametrize("which,rise", CORNERS)
def test_a_sensor_at_every_corner_of_the_data_sheet(which, rise):
    """Its sampling point, the length of its zeros, the start and the length of its presence pulse early and late, on a
    wire that rises at once and in 3 us. It understands a reset pulse, Read ROM and Convert T and nothing else, and has
    no fault to note."""
    got, wire, sensor, run = cornered(which, rise)
    assert sensor.errors == [], sensor.errors[:3]
    assert sensor.log == [("reset", ow.STANDARD), ("rom", 0x33), *(("sent", b) for b in GENUINE), ("taken", 0x44)]
    seen = ow.decode(wire.level)
    assert seen[:11] == [ow.Reset(ow.STANDARD, True), ow.Byte(0x33), *(ow.Byte(b) for b in GENUINE), ow.Byte(0x44)], ow.show(seen)
    assert set(ow.slot_bits(seen[11:])[:-1]) == {0} and ow.slot_bits(seen)[-1] == 1     # zeros, and one 1 is the end
    assert not [s for s in seen if isinstance(s, ow.Error)] and wire.driven_high == [] and run.moved(but=[DQ]) == ""
    t = {name: pair[0] for name, pair in ow.corner(which).items()}
    low = t["hold"] + rise                              # from the falling edge; the sensor lets go at clock hold
    assert abs(got[0] - ticks(t["presence"] + rise, 11)) <= 1 and abs(got[1] + 4 - (t["length"] + rise) / 50) <= 1
    assert got[2:10] == list(GENUINE) and got[10] == 0 and got[11] == ticks(low, 8)
    assert len(got) == 14


def test_bytes_1_2_and_12_follow_the_sensor_microsecond_by_microsecond():
    """Presence after 15 to 60 us for 60 to 240 us, zeros of 15 to 60 us, five places each between the ends. What the header adds to a
    byte makes it the time on the wire, at most 1 us too much and never too little by more than 1."""
    for k in range(1, 6):
        after, length, hold = us(15 + 7.5 * k), us(60 + 30 * k), us(15.3 + 7.5 * k)
        got, *_ = strict(us(1600), presence=(after, 100), length=(length, 400), hold=(hold, 100))
        r = ds.read(got)
        assert 0 <= r.after - after / 50 <= 1.04 and -1 <= r.pulse - length / 50 <= 1 and 0 <= r.zero - hold / 50 <= 1.04, (k, r)


def taken(run):
    """The wire's clock whose level each look at a bit took: two before the clock of the instruction, for the two
    flip-flops, and four more, because the chip ran four clocks before the wire did."""
    done = run.prog.labels["done"]
    return [t - 6 for t, name, arg in run.seen if name == "IN" or name == "JMPF" and arg == done]


def test_the_times_on_the_wire_are_those_of_the_header():
    """Measured by mockingbird/onewire.py, which knows no program. And each inside the data sheet's limits."""
    got, wire, sensor, run = cornered("llee", us(3))
    found = ow.measure(wire.chip, taken(run), ow.STANDARD)
    span = {name: (least / 50, most / 50) for name, ((least, _), (most, _)) in found.items()}
    assert span["reset_low"] == (514, 514) and span["zero_low"] == (68, 68) and span["one_low"] == (5, 6)
    assert span["slot"][0] == 70 and span["recovery"][0] == 8 and span["reset_high"][0] >= 480
    assert span["sample_late"] == (12.96, 12.96) and span["sample_early"] == (7.96, 7.96)
    sheet = dict(reset_low=(480, None), zero_low=(60, 120), one_low=(1, 15), sample_late=(None, 15), slot=(60, None),
                 recovery=(1, None), reset_high=(480, None))
    for name, (least, most) in sheet.items():
        assert (least is None or span[name][0] >= least) and (most is None or span[name][1] <= most), (name, span[name])


def test_the_polls_begin_when_the_header_says():
    """1384 us + byte 12 + 75 n after the chip let go of the wire in the last bit of Convert T, to the clock. Of the falls
    of the chip's own the first is the reset pulse, then come 8, 64 and 8 slots, the slot that times a 0, and the polls."""
    got, wire, *_ = cornered("llee", us(3))
    edges = [t for t in range(1, len(wire.chip)) if wire.chip[t] != wire.chip[t - 1]]
    let_go, falls = edges[2 * 80 + 1], edges[2 * 82::2]
    assert len(falls) == got[13] + 1 >= 5
    assert [(t - let_go) / 50 for t in falls] == [AFTER_CONVERT + got[11] + 75 * n for n in range(len(falls))]


def test_byte_2_has_no_lean():
    """A count of ticks is up to a tick more or less than the time. Ten pulses that begin and end at other places of a
    tick have errors on both sides of 0: every one below 1 us, and 0.3 us at most in the middle."""
    errors = []
    for k in range(10):
        after, length = us(20) + 57 * k, us(70) + 563 * k
        wire = ow.Wire(ds.Sensor(GENUINE, us(1700), presence=(after, 100), length=(length, 400)))
        errors.append(go(wire, us(900)).e.rx[1] + ds.TICKS[1] - length / 50)
    assert max(map(abs, errors)) < 1 and abs(sum(errors)) <= 3, errors


@pytest.mark.parametrize("clkdiv,right", [(46, False), (47, True), (57, True), (58, False)])
def test_the_range_of_clkdiv(clkdiv, right):
    """The header's 47 to 57: below it the reset pulse is shorter than 480 us, above it a bit is read later than 15 us
    after the falling edge."""
    sensor = ds.Sensor(GENUINE, us(1700))
    wire = ow.Wire(sensor, rise=us(1))
    run = go(wire, us(12_000), CLKDIV=clkdiv)
    found = ow.measure(wire.chip, taken(run), ow.STANDARD)
    assert (found["reset_low"][0][0] >= us(480) and found["sample_late"][1][0] <= us(15)) == right
    if right:
        assert list(run.e.rx)[2:11] == [*GENUINE, 0] and sensor.errors == []


def test_the_conversion_is_timed_to_one_poll():
    """A conversion that ends just before the slot of poll n begins, and one that ends just after: n and n + 1. The slot
    of poll n begins 1384 us + byte 12 + 75 n after the sensor has Convert T."""
    for n in (1, 6):
        edge = us(AFTER_CONVERT + 75 * n)
        for late in (-100, 0, 100):
            got, _, sensor, _ = strict(edge + late + us(37.5 - 8), clocks=edge + us(7600))
            z = got[11]
            polls = (got[12] & 63) << 8 | got[13]
            starts = [us(AFTER_CONVERT + z + 75 * k) for k in range(n + 3)]
            want = next(k for k, start in enumerate(starts) if start >= sensor.convert)
            assert polls == want, (n, late, polls, want)
            r = ds.read(got)
            assert 0 <= r.ms * 1000 - sensor.convert / 50 <= 75.1


def test_it_reads_the_wire_and_moves_no_other_pad_and_ends():
    """After byte 14 the wire is let go for good, also when the host comes late. A CLR starts a new run."""
    got, wire, sensor, run = strict(clocks=us(20_000))
    last = max(t for t, pulled in enumerate(wire.chip) if pulled)
    assert last < us(11_000) and len(got) == 14 and wire.chip[-1] is False
    run.clr()
    wire2 = ow.Wire(ds.Sensor(GENUINE, us(1700)))
    run.clock(us(10_500), device=lambda t, out, oe: {DQ: wire2.clock(out >> DQ & 1, oe >> DQ - 8 & 1)})
    assert list(run.e.rx) == got


# ---- a sensor at one clock for a microsecond, for the long times

def plain(rom, convert, instant=0):
    """A device for Run.clock(), with CLKDIV 1: a falling edge of the chip's own begins slot k. Slots 1 to 8 are Read ROM,
    9 to 72 the ROM code, 73 to 80 Convert T, and from there on a 0 until convert clocks are over. It pulls for 30."""
    bits = [byte >> k & 1 for byte in rom for k in range(8)]
    state = dict(was=0, slot=-1, until=0, start=0, end=None)

    def device(t, out, oe):
        pull = oe >> DQ - 8 & 1
        if pull and not state["was"]:
            state["slot"] += 1
            k = state["slot"] - 9
            if 0 <= k < 64 and not bits[k] or k >= 72 and t < state["end"] and t >= state["end"] - convert + instant:
                state["until"] = t + 30
        if state["was"] and not pull:
            if state["slot"] == 0:
                state["start"], state["until"] = t + 30, t + 150
            if state["slot"] == 80:
                state["end"] = t + convert
        state["was"] = pull
        return {DQ: int(not pull and not state["start"] <= t < state["until"])}

    return device


def long(convert, **more):
    run = Run(source(NAME), idle={DQ: 1}, CLKDIV=1)
    run.clock(convert + 12_000, device=plain(more.pop("rom", GENUINE), convert, **more))
    return list(run.e.rx)


CASES = [("D1", 11_000), ("E", 23_000), ("C", 30_000), ("G", 226_000), ("A2", 505_000), ("A1", 580_000), ("A1", 615_000), ("B", 730_000)]


@pytest.mark.parametrize("family,convert", CASES)
def test_the_conversion_times_of_the_study(family, convert):
    """The ends of the study's ranges. The time is right to one poll, 75 us, and a genuine sensor's is not called a
    copy's, nor a copy's that is as slow."""
    got = long(convert)
    r, text = ds.read(got), ds.report(got)[-1]
    assert got[2:10] == list(GENUINE) and got[10] == 0
    assert 0 <= r.ms * 1000 - convert <= 85, r.ms                # 75, and the 2 ticks of the input at one clock a tick
    assert text.startswith("not genuine") == (convert < 550_000), text
    assert "nothing can say that it is genuine" in text or text.startswith("not genuine: it converts too fast")


def test_a_conversion_that_does_not_end():
    """16,384 polls, 1.23 s, and the program gives up: 255 255, and the report says so."""
    got = long(1_400_000)
    assert got[12:] == [255, 255] and ds.read(got).ms > 1229 and "did not end" in " ".join(ds.report(got))


def test_a_sensor_that_sends_ones_at_first():
    """The study's family A3 answers a poll right only after up to 1 ms. The program waits 1.3 ms before its first."""
    got = long(20_000, instant=1000)
    assert 0 <= ds.read(got).ms * 1000 - 20_000 <= 85


# ---- what else can hang on the wire

def test_no_sensor():
    wire = ow.Wire()
    run = go(wire, us(10_000))
    got = list(run.e.rx)
    assert got == [255, 0, *[255] * 8, got[10], 0, 192, 0] and got[10] != 0
    assert ds.report(got) == ["no sensor answers"]


def test_a_wire_that_stays_low():
    wire = ow.Wire()
    wire.stuck = True
    run = go(wire, us(9_000))
    assert list(run.e.rx)[:11] == [0, 255, *[0] * 8, 0] and ds.report([0, 255] + [0] * 12) == ["the wire stays low: a short, or no pull-up"]


def test_two_sensors_at_once_and_a_bit_that_is_wrong():
    """Both answer Read ROM, and the wire carries the AND of the two codes: byte 11 is not 0. Each wrong bit of a code
    shows there as well, and byte 11 is the CRC of the eight bytes as they were read."""
    other = ow.rom_code(0x28, 0x0000_15_99_C0_71)
    wire = ow.Wire(ds.Sensor(GENUINE, us(1700)), ds.Sensor(other, us(1700)))
    got = list(go(wire, us(10_500)).e.rx)
    both = bytes(a & b for a, b in zip(GENUINE, other))
    assert bytes(got[2:10]) == both and got[10] == ow.crc8(both) != 0 and "more than one sensor" in ds.report(got)[0]
    for bit in (0, 21, 63):
        rom = bytearray(GENUINE)
        rom[bit // 8] ^= 1 << bit % 8
        got, *_ = strict(us(1500), rom=bytes(rom))
        assert got[10] == ow.crc8(rom) != 0


# ---- the report

def bytes_of(rom, ms=600, zero=20):
    polls = round((ms * 1000 - AFTER_CONVERT - zero) / 75.0078)
    return [20, 110, *rom, 0, zero, 192 | polls >> 8, polls & 255]


def code(text):
    body = bytes.fromhex(text.replace("-", ""))
    return body + bytes([ow.crc8(body)])


@pytest.mark.parametrize("rom,ms,genuine,words", [
    ("28-13-9B-BB-0B-00-00", 600, None, "nothing here says"),                 # the study's example of family A1
    ("28-13-9B-BB-0B-00-00", 470, False, "too fast"),
    ("28-13-9B-BB-0B-00-00", 300, None, "fewer bits"),                        # 11 bits: half the time
    ("28-13-9B-BB-0B-00-00", 751, False, "750 ms"),
    ("28-3E-43-87-00-00-00", 600, None, "family A3"),                         # the study's example of family A3
    ("28-48-1B-77-91-17-02", 11, False, "ROM code is not"),                   # of family D1
    ("28-0C-80-53-5C-AA-8E", 279, False, "ROM code is not"),                  # of family H
    ("10-13-9B-BB-0B-00-00", 600, None, "not a DS18B20"),
])
def test_what_the_report_says(rom, ms, genuine, words):
    text = ds.report(bytes_of(code(rom), ms))
    assert words in " ".join(text), text
    assert text[-1].startswith("not genuine") == (genuine is False)


def test_a_sensor_without_its_supply_gets_no_verdict():
    """A genuine part whose supply wire is loose, here one that answers 1 to the first poll: n is 0, and the report says to
    look at the supply. With a copy's ROM code it is a copy all the same."""
    got = long(500)
    text = ds.report(got)
    assert got[2:10] == list(GENUINE) and got[12:] == [192, 0]
    assert text[-1].startswith("no verdict") and "supply pin is connected" in text[-2] and "not genuine" not in " ".join(text)
    text = ds.report([*got[:2], *code("28-61-64-11-8D-F1-15"), *got[10:]])
    assert text[-1] == "not genuine: its ROM code is not 28-xx-xx-xx-xx-00-00-xx"


def test_the_limit_and_the_bands_of_the_header():
    """551 ms, and 276 to 323, 138 to 161 and 69 to 81 ms with no verdict, each from both sides."""
    for ms, copy in ((552, False), (550, True), (324, True), (322, False), (277, False), (275, True), (162, True), (160.5, False),
                     (139, False), (137, True), (81, True), (80, False), (69.2, False), (68, True)):
        assert ds.report(bytes_of(GENUINE, ms))[-1].startswith("not genuine: it converts too fast") == copy, ms


def test_a_sensor_that_takes_all_of_the_750_ms():
    """It may be seen at work just before 750 ms and done just after: that is not too slow. Seen at work after 750 ms, it is."""
    allowed = [20, 110, *GENUINE, 0, 17, 192 | 230, 253]
    late = [*allowed[:13], 254]
    assert ds.read(allowed).least < 750 < ds.read(allowed).ms and 750 < ds.read(late).least
    assert "not genuine" not in " ".join(ds.report(allowed))
    assert ds.report(late)[-1] == "not genuine: the data sheet allows 750 ms"


@pytest.mark.parametrize("clkdiv", [47, 57])
def test_the_report_at_another_clkdiv(clkdiv):
    """The times come out right when report() is given the tick: of a strict sensor, and of 600 ms, which ticks of 1 us
    would make 526 ms at CLKDIV 57."""
    tick = clkdiv / 50
    sensor = ds.Sensor(GENUINE, us(1700))
    wire = ow.Wire(sensor)
    r = ds.read(list(go(wire, us(12_000), CLKDIV=clkdiv).e.rx), tick)
    assert 0 <= r.ms * 1000 - 1700 <= 77 * tick + 1
    got = bytes_of(GENUINE, 600 / tick)
    assert abs(ds.read(got, tick).ms - 600) < 0.1 and not ds.report(got, tick)[-1].startswith("not genuine")


def test_the_codes_of_the_study_have_the_crc_of_the_study():
    """Typed from its page, the last byte too, so the CRC here is not checked against itself alone."""
    for text in ("28-13-9B-BB-0B-00-00-1F", "28-3E-43-87-00-00-00-18", "28-48-1B-77-91-17-02-55", "28-0C-80-53-5C-AA-8E-A2"):
        assert ow.crc8(bytes.fromhex(text.replace("-", ""))) == 0, text


# ---- the recording of two real sensors

@lru_cache(maxsize=None)
def recorded():
    """-> (the ROM codes that follow Match ROM, and in us the presence pulses as (after, length) and the zeros that one
    sensor held), from the lengths of the lows at 1 MHz and nothing else."""
    made = recording.read(RECORDING, "0")
    level, changes = made.lines["0"]
    assert made.rate == 1_000_000
    at, runs = 0, []
    for change in [*changes, made.samples]:
        runs.append((level, change - at))
        at, level = change, 1 - level
    resets = [k for k, (high, length) in enumerate(runs) if not high and length >= 480]
    roms, pulses, zeros = [], [], []
    for k, end in zip(resets, resets[1:] + [len(runs)]):
        pulses.append((runs[k + 1][1], runs[k + 2][1]))
        lows = [length for high, length in runs[k + 3:end] if not high]
        data = bytes(sum((low < 15) << b for b, low in enumerate(lows[n:n + 8])) for n in range(0, len(lows) - 7, 8))
        if data[0] == ow.MATCH_ROM:
            roms.append(data[1:9])
            zeros += [low for low in lows[72 + 8:72 + 80] if low >= 15]           # after 0xBE: nine bytes of the scratchpad
    return sorted(set(roms)), pulses, zeros


def test_the_two_recorded_sensors():
    """Their codes as sigrok's decoder prints them, with the right CRC and without the two zeros of a genuine part."""
    roms, pulses, zeros = recorded()
    assert [rom.hex("-") for rom in roms] == ["28-ee-87-54-25-16-02-33", "28-ee-94-f7-27-16-01-8d"]
    assert {ow.crc8(rom) for rom in roms} == {0} and len(pulses) == 10 and len(zeros) > 100
    assert {after for after, _ in pulses} == {27, 28} and {length for _, length in pulses} == {119, 120, 121}
    assert (min(zeros), max(zeros)) == (26, 30)
    for rom in roms:
        assert ds.report(bytes_of(rom))[-1].startswith("not genuine: its ROM code")


def test_sensors_with_the_recorded_codes_and_times():
    """The strict sensor with the two codes and the recorded extremes: read right, and the three times come back."""
    roms, pulses, zeros = recorded()
    for rom, pick in zip(roms, (min, max)):
        after, length, zero = pick(a for a, _ in pulses), pick(n for _, n in pulses), pick(zeros)
        got, _, sensor, _ = strict(us(2500), rom=rom, presence=(us(after), 100), length=(us(length), 400), hold=(us(zero), 100))
        r = ds.read(got)
        assert r.rom == rom and r.crc == 0 and sensor.errors == []
        assert abs(r.after - after) <= 1.04 and abs(r.pulse - length) <= 1 and abs(r.zero - zero) <= 1.04, hexes(got)
