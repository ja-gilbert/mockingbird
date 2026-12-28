"""programs/dht22.s and programs/pulse_width.s on the chip. Written by
Claude, like the programs; see docs/ai-use.md. The model tests are in
tests/test_dht22.py and tests/test_pulse_width.py. play.py runs the
programs on the chip and then in the model, and compares every pad on
every clock.

One test, two engines. Engine 0 reads a simulated AM2302 on pad 8 and
engine 1 measures three pulses from a simulated ultrasonic ranger on pin
1. Both run with short ticks so that the test stays cheap at gate level:
the reader at CLKDIV 10 where the program has 250, with a sensor whose
times are all 25 times shorter, and the meter at CLKDIV 2 where it has 50.
The sensors are the models of mockingbird/dht.py and mockingbird/pulse.py.

Where sigrok-cli is installed, its am230x decoder reads the wire of pad 8
from a file in which every clock is written 25 times as long as it was.

What this test leaves out: the programs' own CLKDIV, the ends of the
sensor's ranges and a host that pops late, which the model tests have;
and any sensor on the pins.

Run from test/:   make COCOTB_TEST_MODULES=test_sensors_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, dht, model, pulse

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
DHT, WIDTH = PROGRAMS / "dht22.s", PROGRAMS / "pulse_width.s"
DATA, TRIG, ECHO = 8, 0, 1
DHT_DIV, WIDTH_DIV = 10, 2
SCALE = 250 // DHT_DIV
READING = dht.frame(65.2, 35.1)             # 02 8c 01 5f ee, the data sheet's example
WIDTHS = [100, 1000, 2000]                  # ticks; the second and third take more than 256 looks


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def sigrok(name, wire):
    """am230x on the wire, every clock written as SCALE times 20 ns."""
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 sda sda $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(wire):
        if now != was:
            text += [f"#{t * 20 * SCALE}", f"{now}sda"]
            was = now
    OUT.mkdir(exist_ok=True)
    vcd = OUT / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{len(wire) * 20 * SCALE}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "am230x:sda=sda"], capture_output=True, text=True, timeout=60)
    said = [text.split(": ", 1)[1] for text in run.stdout.splitlines()]
    return [text for text in said if not text.startswith(("Bit", "Byte"))], run.stderr


@cocotb.test(skip=not (DHT.exists() and WIDTH.exists()), timeout_time=2, timeout_unit="ms")      # three times the passing time, rounded up
async def a_reading_and_three_pulses_on_two_engines(dut):
    """Five bytes from the sensor and three counts from the meter, every
    pad as in the model on every clock."""
    sensor = dht.Sensor(DATA, READING, us=50 // SCALE)
    ranger = pulse.Ranger(TRIG, ECHO, WIDTHS, us=WIDTH_DIV)

    def device(t, out, oe):
        return {**sensor(t, out, oe), **ranger(t, out, oe)}

    loads = [(0, asm.assemble(DHT.read_text()), {"CLKDIV": DHT_DIV}, dht.GO),
             (1, asm.assemble(WIDTH.read_text()), {"CLKDIV": WIDTH_DIV}, pulse.GO * len(WIDTHS))]
    p = await play(dut, loads, 12000, device=device, idle={DATA: 1, ECHO: 0})
    wrong = []

    if p.rx[0] != READING or sensor.readings != 1:
        wrong.append(f"dht22: the sensor sent {bytes(READING).hex(' ')} in {sensor.readings} readings and the host popped {bytes(p.rx[0]).hex(' ') or 'nothing'}")
    pulls = [n for level, n in model.runs(p.oe(DATA)) if level]
    if pulls != [258 * DHT_DIV]:
        wrong.append(f"dht22: pad 8 drove for {pulls} clocks; expected once, for {258 * DHT_DIV}")
    if any(drives and level for drives, level in zip(p.oe(DATA), p.out(DATA))):
        wrong.append("dht22: pad 8 drove high")

    echo = p.inp(ECHO)
    sent = [n for level, n in model.runs(echo) if level]
    got = [pulse.ticks(pulse.looks(p.rx[1][k:k + 2])) for k in range(0, len(p.rx[1]) - 1, 2)]
    if sent != [width * WIDTH_DIV for width in WIDTHS]:
        wrong.append(f"pulse_width: the ranger's pulses were {sent} clocks long; the test wants {WIDTHS} ticks")
    elif len(p.rx[1]) != 2 * len(WIDTHS) or not all(-1 <= a - b <= 2 for a, b in zip(got, WIDTHS)):
        wrong.append(f"pulse_width: the pulses were {WIDTHS} ticks long and the host popped {bytes(p.rx[1]).hex(' ') or 'nothing'}, which is {got} ticks")
    triggers = [n for level, n in model.runs(p.out(TRIG)) if level]
    if triggers != [16 * WIDTH_DIV] * len(WIDTHS):
        wrong.append(f"pulse_width: the trigger pin was high for {triggers} clocks; expected {len(WIDTHS)} times {16 * WIDTH_DIV}")

    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~(1 << TRIG | 1 << DATA) or oe & ~(1 << (DATA - 8))), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("the sensors on the chip: " + "; ".join(wrong))
    dut._log.info(f"dht22 and pulse_width: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        said, err = sigrok("sigrok_dht22", p.wire(DATA)[p.starts[0]:])
        says = ["Start", "Response", "Humidity: 65.2 %", "Temperature: 35.1 °C", "Checksum: OK", "End"]
        if (said, err) != (says, ""):
            stop(f"sigrok's am230x decoder printed {said} and the table says {says}; stderr {err!r}")
