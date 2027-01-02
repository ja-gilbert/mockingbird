"""Two things that hold for every program in programs/, held on all of them.
Written by Claude; see docs/ai-use.md.

A CLR does not touch the pads, and neither does loading a program
(docs/isa-v0.md, "Pins"), and program memory is never cleared
(docs/isa-v1.md, "Reset"). So a program may not count on what reset leaves:
its first words put its pads right, and it never runs past its own last
word into what an older program left there.

The programs are listed here by name: verification/wrong-programs/run.py
takes the test files that name a program."""
from pathlib import Path

import pytest

from mockingbird import asm, isa, model

PROGS = Path(__file__).resolve().parents[1] / "programs"
PROGRAMS = """bmc_rx bmc_tx can_rx can_tx capture cec_tx centronics dali_query dali_tx dht22 dmx512_rx ds18b20_check
    eth_rx eth_tx gamepad hd44780 hx711 i2c_line_check i2c_master i2c_pump i2c_target i2s_rx i2s_tx ir_nec_rx
    ir_nec_tx ir_pattern_tx jtag lin_listen lin_slave link_pulse manchester_rx manchester_tx mdio_controller microwire
    onewire pdm_rx ps2_rx ps2_rx_parity ps2_rx_timeout ps2_tx pulse_width pwm quadrature rc5_rx servo spi_master
    spi_master_mode1 spi_master_mode2 spi_master_mode3 spi_target stepper swd uart_rx uart_rx_fast uart_rx_parity
    uart_tx uart_tx_fast uart_tx_frames uart_tx_parity usb_rx usb_tx wiegand_rx wiegand_tx ws2812""".split()
# Pins whose level a program leaves alone until it has a bit for them. Most are data lines of a clock or a strobe,
# which say nothing before that comes: MDIO too, which is driven with MDC low before its first bit. IR and USB's pads
# are not driven until the level is set, and usb_rx's never. Nothing is connected to ir_nec_tx's BIT.
DATA = {"centronics": range(8, 16), "hd44780": range(5), "ir_nec_tx": ["BIT"], "ir_pattern_tx": ["IR"], "jtag": ["TDI", "TMS"],
        "mdio_controller": ["MDIO"], "microwire": ["DI"], "spi_master": ["MOSI"], "spi_master_mode1": ["MOSI"],
        "spi_master_mode2": ["MOSI"], "spi_master_mode3": ["MOSI"], "spi_target": ["MISO"], "stepper": ["DIR"],
        "swd": ["SWDIO"], "usb_rx": ["DP", "DM"], "usb_tx": ["DP", "DM"]}


def load(name):
    return asm.assemble((PROGS / f"{name}.s").read_text())


def writes(prog):
    """-> (the pins whose level some word of the program sets, those whose
    direction one sets)"""
    level, direction = set(), set()
    for word in prog.words:
        op, _, arg = isa.decode(word)
        if op == isa.OUT:
            first = arg >> 3 & 15
            (direction if arg & 0x80 else level).update(range(first, min(first + isa.cnt_value(arg & 7), isa.NPINS)))
        elif op == isa.SETP:
            (direction if arg & 0x80 else level).add(arg & 15)
    return level, direction


def started(prog, out, oe, inputs):
    """The pads after 900 ticks with a host that sends nothing, every input
    at this level, and these pads left by the program before."""
    chip = model.Chip()
    for pin in range(isa.NPINS):
        chip.set_input(pin, inputs)
    chip.clock(4)
    chip.pins.out, chip.pins.oe = out, oe
    chip.load(prog, CLKDIV=1)
    chip.start()
    chip.clock(900)
    return chip.pins


def test_the_list_is_whole():
    assert PROGRAMS == sorted(path.stem for path in PROGS.glob("*.s"))


@pytest.mark.parametrize("name", PROGRAMS)
def test_the_pads_do_not_depend_on_the_program_before(name):
    """Started on pads at 1 and driven, at 0 and driven, and at 1 and not
    driven: soon after the start every pad that the program names or sets
    has the direction it has after a reset, and every pad that it sets has
    the level, but for the pins in DATA. An open-drain pad, of which it sets
    only the direction, has to be at 0."""
    prog = load(name)
    level, direction = writes(prog)
    named = {pin: n for n, pin in prog.pins.items()}
    level = (level | direction) - {prog.pins.get(pin, pin) for pin in DATA.get(name, ())}
    direction = {pin for pin in level | direction | set(named) if pin >= 8}
    for inputs in (0, 1):
        reset = started(prog, 0, 0, inputs)
        for out, oe in ((0xFFFF, 0xFF), (0, 0xFF), (0xFFFF, 0)):
            pins = started(prog, out, oe, inputs)
            wrong = [f"{named.get(pin, pin)} is {'driven' if pins.oe >> (pin - 8) & 1 else 'not driven'}"
                     for pin in sorted(direction) if (pins.oe ^ reset.oe) >> (pin - 8) & 1]
            wrong += [f"{named.get(pin, pin)} is at {pins.out >> pin & 1}" for pin in sorted(level) if (pins.out ^ reset.out) >> pin & 1]
            assert not wrong, f"started on levels {out:#06x} and enables {oe:#04x}, inputs at {inputs}: {', '.join(wrong)}"


@pytest.mark.parametrize("name", PROGRAMS)
def test_no_program_runs_past_its_last_word(name):
    """The last word is a jump that is always taken, or the word LAST, which
    word 0 follows (docs/isa-v1.md, "The last word"). And every jump goes to
    a word of the program."""
    prog = load(name)
    words, end = prog.words, len(prog.words) - 1
    op, _, arg = isa.decode(words[end])
    jumps = op == isa.JMP and arg >> 5 == isa.COND[""] or op == isa.JMPF and isa.jmpf_cond(words[end]) == isa.COND[""]
    assert jumps or end == isa.last_of(prog.cfg.get("START", 0)), f"word {end} can go on to the next"
    for n, word in enumerate(words):
        op, _, arg = isa.decode(word)
        target = n - n % isa.PAGE + arg % isa.PAGE if op == isa.JMP else arg if op == isa.JMPF else 0
        assert target <= end, f"word {n} jumps to word {target}, and the last is {end}"
