"""programs/gamepad.s, ir_pattern_tx.s, cec_tx.s and centronics.s on the
chip. Written by Claude, like the programs; see docs/ai-use.md. The model
tests are in tests/test_gamepad.py, test_ir_pattern_tx.py, test_cec_tx.py
and test_centronics.py. play.py runs the programs on the chip and then in
the model from the inputs the chip had, and compares every pad on every
clock.

The first test has three engines at once, each at a fast CLKDIV to keep
the run short; every time of a program is the same number of ticks at any
CLKDIV. Engine 0 reads a gamepad with programs/gamepad.s at CLKDIV 4: a
reading of 16 bits, a SNES pad, and one of 8, an NES pad, from the
register of mockingbird/gamepad.py. Engine 1 sends an RC-5 frame with
programs/ir_pattern_tx.s at CLKDIV 2 on pad 8. Engine 2 runs
programs/cec_tx.s at CLKDIV 3 with its pad moved to pad 9, on the bus of
mockingbird/cec.py with a follower at address 4: a message of two blocks
to the follower, then one of three blocks to an address that nobody has,
which ends after its header and leaves the program stopped with the rest
in its FIFO.

The second test runs programs/centronics.s at its own CLKDIV 50 with the
printer of mockingbird/centronics.py, which is busy after some of the
bytes.

Where sigrok-cli is installed, its ir_rc5 decoder reads the infrared
frame behind a receiver module, its cec decoder the bus, and its parallel
decoder the printer port, each with the clock written as the time it
stands for at the program's own CLKDIV.

What these tests leave out: a host that pops or pushes while the engines
run, RC-6 and Sony frames, the limits of each program and what goes
wrong, which the model tests have; and any real part.

Run from test/:   make COCOTB_TEST_MODULES=test_ports_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, cec, centronics, gamepad, irp, isa

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
PAD, IRTX, CECTX, PORT = (PROGRAMS / f"{name}.s" for name in ("gamepad", "ir_pattern_tx", "cec_tx", "centronics"))
DATA, LATCH, CLK = 0, 2, 3                      # the gamepad: an input and two outputs
IR, CEC = 8, 9                                  # bidirectional pads
PAD_DIV, IR_DIV, CEC_DIV = 4, 2, 3
CEC_MS = 20                                     # clocks in a millisecond at CLKDIV 3, where a tick of 150 us is 3 clocks
HELD = [["B", "Start", "R"], ["A", "Left"]]     # on the SNES pad, then on the NES pad
ADDRESS, COMMAND = 5, 53                        # RC-5: video recorder, play
STROBE, BUSY, D0 = 0, 0, 8
TEXT = list(b"Hello, chip\r\n") + [0x00, 0xFF]
WORK = [0, 0, 700, 0, 0, 0, 40, 0, 0, 0, 0, 0, 1300, 0, 0]


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def sigrok(name, decoders, rows, step, unit, **lines):
    """Decoders on these lines, every clock written as step times unit."""
    text, was = [f"$timescale {unit} $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in lines] + ["$upscope $end", "$enddefinitions $end"], None
    clocks = list(zip(*lines.values()))
    for t, now in enumerate(clocks):
        if now != was:
            text += [f"#{t * step}"] + [f"{level}{n}" for level, n in zip(now, lines)]
            was = now
    OUT.mkdir(exist_ok=True)
    vcd = OUT / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{(len(clocks) + 400) * step}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoders, "-A", rows], capture_output=True, text=True, timeout=120)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()], run.stderr


@cocotb.test(skip=not all(path.exists() for path in (PAD, IRTX, CECTX)), timeout_time=2200, timeout_unit="us")     # three times the passing time, rounded up
async def a_gamepad_an_rc5_frame_and_two_cec_messages(dut):
    """Two readings of a pad, an RC-5 frame and two CEC messages, every
    pad as in the model on every clock."""
    pad = gamepad.Pad(LATCH, CLK, DATA, lambda: gamepad.levels(HELD[0], gamepad.SNES) if pad.loads == 1 else gamepad.levels(HELD[1]))
    bus = cec.Bus(CEC, 4, ms=CEC_MS)

    def device(t, out, oe):
        return {**pad(t, out, oe), **bus(t, out, oe)}

    frame = irp.rc5(ADDRESS, COMMAND, 0, total=30)
    text = CECTX.read_text()
    for old, new in ((".pin CEC 8 ", ".pin CEC 9 "), (".cfg JMPPIN 8\n", ".cfg JMPPIN 9\n")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    to_nobody = cec.message(1, 9, 0x44, 0x01)
    loads = [(0, asm.assemble(PAD.read_text()), {"CLKDIV": PAD_DIV}, [15, 7]),
             (2, asm.assemble(text), {"CLKDIV": CEC_DIV}, cec.message(1, 4, 0x36) + to_nobody),
             (1, asm.assemble(IRTX.read_text()), {"CLKDIV": IR_DIV}, frame)]
    p = await play(dut, loads, 30 * 190 * IR_DIV + 200, device=device, idle={DATA: 1, CEC: 1})
    wrong = []

    held = [gamepad.pressed(p.rx[0][:2], gamepad.SNES), gamepad.pressed(p.rx[0][2:])]
    if len(p.rx[0]) != 3 or [sorted(names) for names in held] != [sorted(names) for names in HELD] or pad.loads != 2:
        wrong.append(f"gamepad: the host popped {bytes(p.rx[0]).hex(' ') or 'nothing'}, which is {held}, after {pad.loads} latch pulses; held down were {HELD}")

    led = [o & e for o, e in zip(p.out(IR), p.oe(IR))]
    units = irp.units_of(led, 8 * IR_DIV, 190 * IR_DIV)         # from the first burst to the last
    sent = irp.rc5_units(ADDRESS, COMMAND, 0)
    sent = sent[sent.index(1):len(sent) - sent[::-1].index(1)]
    if units != sent or p.oe(IR)[-1]:
        wrong.append(f"ir_pattern_tx: the LED sent the units {units}; the frame is {sent}, and the pad should be let go after it")
    if not p.status[1] & isa.ST_TX_EMPTY:
        wrong.append(f"ir_pattern_tx: the status is {p.status[1]:#04x}; all of the frame's bytes should be taken")

    if bus.messages != [[0x14, 0x36], [0x19]] or bus.faults or p.rx[2] != [0, 0, 1]:
        wrong.append(f"cec_tx: the follower read {bus.messages} with faults {bus.faults} and the host popped {p.rx[2]}; expected 14 36 acknowledged twice,"
                     f" and 19 with no acknowledge")
    if p.status[2] & isa.ST_TX_EMPTY or len(bus.starts) != 2 or p.oe(CEC)[-1]:
        wrong.append(f"cec_tx: after the message to nobody the status is {p.status[2]:#04x} and there were {len(bus.starts)} start bits; the program should"
                     f" have stopped with the rest of the message in its FIFO and the line let go")
    if any(o & e for o, e in zip(p.out(CEC), p.oe(CEC))):
        wrong.append("cec_tx: the pad was driven high")

    ours = 1 << LATCH | 1 << CLK | 1 << IR
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe & ~(1 << (IR - 8) | 1 << (CEC - 8))), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("gamepad, ir_pattern_tx and cec_tx on the chip: " + "; ".join(wrong))
    dut._log.info(f"gamepad, ir_pattern_tx and cec_tx: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        said, err = sigrok("sigrok_ir_rc5", "ir_rc5:ir=ir:polarity=active-low", "ir_rc5", 234 * 2 // IR_DIV, "10 ns", ir=[1] * 2000 + irp.module(led, 24 * IR_DIV))
        fields = [text for text in said if not text.isdigit()]
        says = ["Startbit1: 1", "Startbit2: 1", "Togglebit: 0", "Address: 5 (Video cassette recorder 1)", "Command: 53 (Play)"]
        if (fields, err) != (says, ""):
            stop(f"sigrok's ir_rc5 decoder printed {fields} and the table says {says}; stderr {err!r}")
        said, err = sigrok("sigrok_cec", "cec:cec=cec", "cec=frames:sections", 5, "10 us", cec=p.wire(CEC))
        says = ["14:36", "HDR: Recording_1, Playback_1 | OPC: STANDBY | R: ACK", "19", "HDR: Recording_1, Recording_3 | OPC: NONE. Aborted cmd | R: NACK"]
        if (said, err) != (says, ""):
            stop(f"sigrok's cec decoder printed {said} and the table says {says}; stderr {err!r}")


@cocotb.test(skip=not PORT.exists(), timeout_time=1000, timeout_unit="us")      # three times the passing time, rounded up
async def fifteen_bytes_to_a_printer(dut):
    """Fifteen bytes to a printer that is busy after three of them, every
    pad as in the model on every clock."""
    printer = centronics.Printer(STROBE, BUSY, delay=20, work=WORK, setup=38, low=38, hold=38)
    p = await play(dut, [(0, asm.assemble(PORT.read_text()), {}, TEXT)], len(TEXT) * 450 + sum(WORK) + 300, device=printer, idle={BUSY: 0})
    wrong = []

    if printer.bytes != TEXT or printer.faults or printer.short():
        wrong.append(f"the printer took {bytes(b or 0 for b in printer.bytes).hex(' ') or 'nothing'} with faults {printer.faults} and short strobes"
                     f" {printer.short()}; the host pushed {bytes(TEXT).hex(' ')}")
    if min(printer.setup) != 100 or set(printer.low) != {100}:      # still for longer where a byte is the same as the one before
        wrong.append(f"the lines were still for {sorted(set(printer.setup))} clocks before STROBE fell and STROBE was low for {sorted(set(printer.low))};"
                     f" 100 at least and 100 were expected")
    if not p.status[0] & isa.ST_TX_EMPTY or p.rx[0]:
        wrong.append(f"the status is {p.status[0]:#04x} and the host popped {p.rx[0]}; every byte should be taken and nothing pushed")
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~(1 << STROBE | 0xFF << D0)), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the program does not name: outputs {p.seen[moved][1]:#06x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("centronics on the chip: " + "; ".join(wrong))
    dut._log.info(f"centronics: chip and model agree on all pads on {len(p.seen)} clocks; {len(printer.bytes)} bytes")

    if SIGROK:
        lines = {"stb": p.out(STROBE), **{f"d{k}": p.out(D0 + k) for k in range(8)}}
        pins = ":".join(["clk=stb"] + [f"d{k}=d{k}" for k in range(8)])
        said, err = sigrok("sigrok_centronics", f"parallel:{pins}:clock_edge=falling", "parallel=items", 20, "1 ns", **lines)
        says = [f"{byte:02x}" for byte in TEXT[:-1]]            # the decoder writes a byte when it has the next
        if (said, err) != (says, ""):
            stop(f"sigrok's parallel decoder printed {said} and the table says {says}; stderr {err!r}")
