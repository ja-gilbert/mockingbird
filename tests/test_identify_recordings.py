"""mockingbird/identify.py on the recordings of real devices in
tests/recordings: lines that nobody on this project made. Written by Claude;
see docs/ai-use.md.

Every line of the 32 files that moves is run through capture.s and its host
as mockingbird/lines.py has them, at the CLKDIVs that the search asks for,
and the tool gets the bytes and nothing else. The table below says what
each line is, from the file's folder in sigrok-dumps and its README
(tests/recordings/README.md lists the folders), and what the tool says of
it today. Right is the family with its rate to 2 % and, for a UART, the
format; "cannot tell" for a wire that is no protocol on its own; a clock
with the right rate for a clock wire. Not named is "cannot tell" for a line
that the tool should know, or "a clock" for one that does nothing but
repeat. Nothing here is named wrongly; docs/naming-a-signal.md has the 893
recordings on which some were.

None of these files is new to the tool. It was written with the folders of
17 of them open, and the other 15 were among the recordings of the run
after which it was repaired. So this file shows that the tool still does
what it did; what it did on recordings when it first saw them is on that
page."""
import re
import zipfile
from collections import Counter
from pathlib import Path

import pytest

from mockingbird import identify, lines, recording

RECORDINGS = Path(__file__).resolve().parent / "recordings"
CLOCK = 50_000_000
NOTHING, A_CLOCK = dict(family=None), dict(family="clock")
NO_PAUSE = ", or inverted: no pause shows the level at rest"


def uart(rate, form):
    return dict(family="UART", rate=rate, format=form)


# (file, channel): what the line is, what the tool says of it, and "not named" where that is not the line's name
LINES = {
    ("hello_world_8n1_9600", "TX"): (uart(9600, "8N1"), "UART 9600 baud, 8N1" + NO_PAUSE),
    ("hello_world_8n1_115200", "TX"): (uart(115200, "8N1"), "UART 115200 baud, 8N1" + NO_PAUSE),
    ("hello_world_8n1_460800", "TX"): (uart(460800, "8N1"), "UART 460800 baud, 8N1" + NO_PAUSE),
    ("hello_world_8n1_921600", "TX"): (uart(921600, "8N1"), "UART 921600 baud, 8N1" + NO_PAUSE),
    ("hello_world_8e1_115200", "TX"): (uart(115200, "8E1"), "UART 115200 baud, 8E1"),
    ("sl-814_uart_run", "RX"): (uart(9600, "8E1"), "UART 9600 baud, 8E1"),
    ("sl-814_uart_run", "TX"): (uart(9600, "8E1"), "UART 9600 baud, 8E1"),
    ("midi_key1", "RX"): (uart(31250, "8N1"), "UART 31250 baud, 8N1, the rate of MIDI"),
    ("mtk3339_8n1_9600", "TX"): (uart(9600, "8N1"), "UART 9600 baud, 8N1"),
    ("flowmeter_graph_tool", "RXTX"): (uart(9600, None),                                                # its folder gives no format
                                       "UART 9600 baud, 8N2, or 8N1 with a pause after every byte, Modbus RTU"),
    ("stress", "LIN-Bus"): (uart(19200, "8N1"), "UART 19200 baud, 8N with one or more stop bits, LIN"),
    ("1mhz_all_85", "DMX"): (uart(250000, "8N2"), "cannot tell", "not named"),                          # ten slots, all 0x55
    ("1mhz_all_85", "DMX Inverse"): (uart(250000, "8N2"), "cannot tell", "not named"),
    # every slot is 0: the line only repeats
    ("regia_0", "DMX+"): (uart(250000, "8N2"), "clock 22.73 kHz, high for 19 % of the time", "not named"),
    ("regia_0", "DMX-"): (uart(250000, "8N2"), "clock 22.73 kHz, high for 81 % of the time", "not named"),
    ("mcp2515dm-bm-125kbits_bus_load_25percent", "CAN_RX"): (dict(family="CAN", rate=125000), "CAN 125 kbit/s"),
    ("logitech_rx250_wiggle", "David Prowse"): (dict(family="USB low speed", rate=1.5e6), "USB low speed 1.5 Mbit/s, D+"),
    ("logitech_rx250_wiggle", "Demi Moore"): (dict(family="USB low speed", rate=1.5e6), "USB low speed 1.5 Mbit/s, D-"),
    ("apple_power_brick", "CC1"): (dict(family="USB PD", rate=300000), "USB PD USB Power Delivery, 297.2 kbit/s"),
    ("unknown_ceiling_light", "IR"): (dict(family="NEC"), "NEC infrared remote control"),
    ("vcr_philips_0082_button_standby_hold", "IR Toy IRDETECT"): (dict(family="RC-5"),
                                                                  "RC-5 infrared remote control, with its carrier of 36.5 kHz"),
    ("vcr_philips_0082_button_standby_hold", "IR Toy IRRX"): (dict(family="RC-5"), "RC-5 infrared remote control"),
    ("SENT2010_03p0us_6dn_pp_nsp_A6", "0"): (dict(family="SENT"), "cannot tell; the nearest is SENT", "not named"),
    ("am2302_1mhz", "SDA"): (dict(family="DHT"), "DHT humidity sensor, DHT22 (AM2302) by its values"),
    ("am2322_1mhz", "SDA"): (dict(family="DHT"), "DHT humidity sensor, DHT22 (AM2302) by its values"),
    ("am2301_500khz", "SDA"): (dict(family="DHT"), "DHT humidity sensor, DHT22 (AM2302) by its values"),
    ("dht11_100khz", "SDA"): (dict(family="DHT"), "DHT humidity sensor, DHT11 by its values"),
    ("rako_rsrdali_query_ballast", "D0"): (dict(family="DALI", rate=1200), "DALI 1.223 kbit/s"),
    # a radio remote's PT2262 and the two wires of Wiegand: the tool does not know them
    ("maplin_l95ar_three_a", "D0"): (NOTHING, "cannot tell"),
    ("wiegand-8a640910", "0"): (NOTHING, "cannot tell"),
    ("wiegand-8a640910", "1"): (NOTHING, "cannot tell"),
    # SPI: a clock wire is a clock, the others are nothing on their own
    ("max7219_4x_cascaded_chips", "CLK"): (A_CLOCK, "clock 90.21 kHz, high for 31 % of the time, in bursts of 8"),
    ("max7219_4x_cascaded_chips", "MOSI"): (NOTHING, "cannot tell"),
    ("max7219_4x_cascaded_chips", "CS#"): (NOTHING, "cannot tell"),
    ("ssi32_bananapi_loop_test", "CLK"): (A_CLOCK, "PWM 1 MHz, high for 38 to 58 % of the time"),      # 5 samples a period in the recording
    ("ssi32_bananapi_loop_test", "MOSI"): (NOTHING, "cannot tell"),
    ("ssi32_bananapi_loop_test", "MISO"): (NOTHING, "cannot tell"),
    ("ssi32_bananapi_loop_test", "CS#"): (NOTHING, "cannot tell"),
    ("ssi32_bananapi_loop_test", "FC#"): (NOTHING, "cannot tell"),
    # I2C: the controller stretches and pauses the clock, and only one of the five is steady enough for a name
    ("24aa025uid_seqrndread17_pagewrite17_seqrndread17", "SCL"): (A_CLOCK, "clock 399.7 kHz, high for 50 % of the time"),
    ("24aa025uid_seqrndread17_pagewrite17_seqrndread17", "SDA"): (NOTHING, "cannot tell"),
    ("ad5258_read_32_write_255_read_255", "SCL"): (A_CLOCK, "cannot tell", "not named"),
    ("ad5258_read_32_write_255_read_255", "SDA"): (NOTHING, "cannot tell"),
    ("ds3231_ex1", "SCL"): (A_CLOCK, "cannot tell", "not named"),
    ("ds3231_ex1", "SDA"): (NOTHING, "cannot tell"),
    ("pca9571_sequence", "SCL"): (A_CLOCK, "cannot tell", "not named"),
    ("pca9571_sequence", "SDA"): (NOTHING, "cannot tell"),
    ("samsung_syncmaster203b", "scl"): (A_CLOCK, "cannot tell", "not named"),
    ("samsung_syncmaster203b", "sda"): (NOTHING, "cannot tell"),
}


def channels(path):
    """The names of a recording's channels"""
    with zipfile.ZipFile(path) as file:
        return [name.strip() for name in re.findall(r"^probe\d+=(.*)$", file.read("metadata").decode(), re.M)]


def line_of(file, channel):
    """A channel at the clock of the chip -> (Line, the clock at which the recording ends)"""
    rec = recording.read(RECORDINGS / f"{file}.sr", channel)
    level, changes = rec.lines[channel]
    return lines.Line(level, [-(-sample * CLOCK // rec.rate) for sample in changes]), rec.samples * CLOCK // rec.rate


def judged(file, channel):
    """-> (the tool's answer, right, not named or wrong)"""
    truth = dict(LINES[file, channel][0])
    line, end = line_of(file, channel)
    if truth["family"] == "clock":              # its rate: the middle one of the recording's own periods
        rises = line.edges[line.first::2]
        periods = sorted(b - a for a, b in zip(rises, rises[1:]))
        truth["rate"] = CLOCK / periods[len(periods) // 2]
    a = identify.search(lines.grab(line, end))
    return a, lines.verdict(line, truth, a)[0]


def test_the_table_has_every_line_that_moves():
    """49 channels of the 32 files change three times or more, and each
    is in the table; the other 69 are wires with nothing on them. The 32
    are the files that tests/recordings had on 12-28. One that is added
    later is not looked at here until it is put into the table."""
    files = sorted({file for file, _ in LINES})
    assert len(files) == 32 and all((RECORDINGS / f"{file}.sr").exists() for file in files)
    still = 0
    for file in files:
        for channel in channels(RECORDINGS / f"{file}.sr"):
            moves = len(line_of(file, channel)[0].edges) >= 3
            assert moves == ((file, channel) in LINES), (file, channel)
            still += not moves
    assert (len(LINES), still) == (49, 69)


@pytest.mark.parametrize("file, channel", LINES, ids=[f"{file[:24]} {channel}" for file, channel in LINES])
def test_a_line(file, channel):
    _, says, *rest = LINES[file, channel]
    a, verdict = judged(file, channel)
    assert a.text == says or says.startswith("cannot tell") and a.text.startswith(says), a.text
    assert verdict == (rest[0] if rest else "right"), (verdict, a.text)


def test_the_count():
    """40 right, 9 not named, none wrong. Of the 28 lines with a protocol
    that the tool knows, 23 get its name; of the 7 clock wires, 3 are
    called a clock; the 14 that are nothing on their own are refused."""
    counts = Counter()
    for (file, channel), (truth, *_) in LINES.items():
        counts[{None: "nothing", "clock": "a clock"}.get(truth["family"], "a protocol"), judged(file, channel)[1]] += 1
    assert counts == {("a protocol", "right"): 23, ("a protocol", "not named"): 5, ("a clock", "right"): 3, ("a clock", "not named"): 4,
                      ("nothing", "right"): 14}, counts
