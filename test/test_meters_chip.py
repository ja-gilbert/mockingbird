"""programs/i2s_rx.s, capture.s and hd44780.s on the chip. Written by
Claude, like the programs; see docs/ai-use.md. The model tests are in
tests/test_i2s_rx.py, test_capture.py and test_hd44780.py. play.py runs
the programs on the chip and then in the model from the inputs the chip
had, and compares every pad on every clock.

Each program runs at a fast CLKDIV to keep the run short; every time of
a program is the same number of ticks at any CLKDIV. In the first test
engine 0 reads the microphone of mockingbird/i2s.py with
programs/i2s_rx.s at CLKDIV 2, the fastest clock the host port follows:
nobody pops here, so it reads five samples and stops its clock with the
FIFO full. Engine 1 runs programs/capture.s at CLKDIV 4 with its input
moved to input 1, on the line of a SENT sensor whose tick is 32 clocks,
as 3.04 us are at the program's own CLKDIV: one message of three data
nibbles.

The second test runs programs/hd44780.s at CLKDIV 2 with the display of
mockingbird/lcd.py made 60 times as fast in every time it asks for: the
first write of a start with its long wait, the other three, two
instructions and two characters.

Where sigrok-cli is installed, its i2s decoder names the five words.

What these tests leave out: a host that pops while the engines run, the
right word of an I2S frame, phases too long to count, the display's
clear and home, the limits of each program and what goes wrong, which
the model tests have; the SPI flash and the AVR of tests/test_spi_parts.py,
which run on a program the chip tests already cover; and any real part.

Run from test/:   make COCOTB_TEST_MODULES=test_meters_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, capture, i2s, isa, lcd

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
MIC, TIMER, LCD = (PROGRAMS / f"{name}.s" for name in ("i2s_rx", "capture", "hd44780"))
SCK, WS, SD = 0, 1, 0                           # I2S: two outputs and an input
SIG = 1                                         # the sensor's line, an input
MIC_DIV, TIMER_DIV, LCD_DIV = 2, 4, 2
SAMPLES = [0x7FFFFF, -0x800000, 0x123456, -2, 1, 0x00BEEF, 77]
STATUS, NIBBLES, TICK = 5, [0, 15, 9], 32       # the SENT message, and the sensor's tick in clocks
D4, RS, E = 0, 4, 5
QUICK = 60
WRITES = [lcd.write(3, waits=1), lcd.write(3), lcd.write(3), lcd.write(2)] + lcd.instruction(0x28) + lcd.instruction(0x0C) + lcd.text("Hi")


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


@cocotb.test(skip=not all(path.exists() for path in (MIC, TIMER)), timeout_time=1600, timeout_unit="us")    # three times the passing time, rounded up
async def five_samples_of_a_microphone_and_a_sent_message(dut):
    """Five samples of 24 bits and the nine pulses of a SENT message,
    every pad as in the model on every clock."""
    mic = i2s.Microphone(SCK, WS, SD, SAMPLES)
    text = TIMER.read_text()
    for old, new in ((".pin SIG 0 ", ".pin SIG 1 "), (".cfg JMPPIN 0\n", ".cfg JMPPIN 1\n")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    line = capture.line(capture.sent_pulses(STATUS, NIBBLES), TICK)
    loads = [(1, asm.assemble(text), {"CLKDIV": TIMER_DIV}, []),
             (0, asm.assemble(MIC.read_text()), {"CLKDIV": MIC_DIV}, [])]
    p = await play(dut, loads, 7000, levels={SIG: line}, device=mic, idle={SIG: 1, SD: 0})
    wrong = []

    got = i2s.samples(p.rx[0][:15])
    if len(p.rx[0]) != 16 or got != SAMPLES[:5]:
        wrong.append(f"i2s_rx: the host popped {bytes(p.rx[0]).hex(' ') or 'nothing'}, the samples {got}; the microphone sent {SAMPLES[:5]}")
    if not all(p.out(SCK)[-600:]) or p.status[0] & isa.ST_RX_OVF:
        wrong.append(f"i2s_rx: with its FIFO full the program should hold SCK high and lose nothing; the status is {p.status[0]:#04x}")

    found = capture.sent_messages(p.rx[1], data=len(NIBBLES))
    if found != [(STATUS, NIBBLES, True)] or p.status[1] & isa.ST_RX_OVF:
        wrong.append(f"capture: the host popped {p.rx[1]}, which is {found}; the sensor sent status {STATUS}, data {NIBBLES} and a right checksum;"
                     f" the status is {p.status[1]:#04x}")

    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~(1 << SCK | 1 << WS) or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("i2s_rx and capture on the chip: " + "; ".join(wrong))
    dut._log.info(f"i2s_rx and capture: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        names = ("sck", "ws", "sd")
        text, was = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in names] + ["$upscope $end", "$enddefinitions $end"], None
        for t, now in enumerate(zip(p.out(SCK), p.out(WS), p.inp(SD))):
            if now != was:
                text += [f"#{t * 20}"] + [f"{level}{n}" for level, n in zip(now, names)]
                was = now
        OUT.mkdir(exist_ok=True)
        vcd = OUT / "sigrok_i2s_rx.vcd"
        vcd.write_text("\n".join(text + [f"#{len(p.seen) * 20}"]) + "\n")
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "i2s:sck=sck:ws=ws:sd=sd"], capture_output=True, text=True, timeout=120)
        left = [text.split(": ", 1)[1] for text in run.stdout.splitlines() if "Left" in text]
        says = [f"Left channel: {(value & 0xFFFFFF) << 8:08x}" for value in SAMPLES[:5]]
        if (left[:5], run.stderr) != (says, ""):
            stop(f"sigrok's i2s decoder printed {left} and the table says {says}; stderr {run.stderr!r}")


@cocotb.test(skip=not LCD.exists(), timeout_time=1000, timeout_unit="us")       # three times the passing time, rounded up
async def a_start_and_two_characters_on_a_display(dut):
    """Twelve writes to a character display, every pad as in the model
    on every clock."""
    display = lcd.Display(D4, RS, E, quick=QUICK)
    clocks = sum(57 + (byte >> 5) * 4098 for byte in WRITES) * LCD_DIV + 300
    p = await play(dut, [(0, asm.assemble(LCD.read_text()), {"CLKDIV": LCD_DIV}, WRITES)], clocks, device=display)
    wrong = []

    if display.lines() != ["Hi" + " " * 14, " " * 16] or display.faults or display.mixed or len(display.writes) != len(WRITES):
        wrong.append(f"the display shows {display.lines()} after {len(display.writes)} writes with faults {display.faults[:3]}; 'Hi' on its first row"
                     f" after {len(WRITES)} writes was expected")
    if not p.status[0] & isa.ST_TX_EMPTY or p.rx[0] or p.out(E)[-1]:
        wrong.append(f"the status is {p.status[0]:#04x} and the host popped {p.rx[0]}; every byte should be taken, nothing pushed and E left low")
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~0x3F or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the program does not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("hd44780 on the chip: " + "; ".join(wrong))
    dut._log.info(f"hd44780: chip and model agree on all pads on {len(p.seen)} clocks; the display shows {display.lines()[0].strip()!r}")
