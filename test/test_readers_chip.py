"""programs/dmx512_rx.s, pdm_rx.s, hx711.s and microwire.s on the chip.
Written by Claude, like the programs; see docs/ai-use.md. The model tests
are in tests/test_dmx512_rx.py, test_pdm_rx.py, test_hx711.py and
test_microwire.py. play.py runs the programs on the chip and then in the
model from the inputs the chip had, and compares every pad on every clock.

The first test has four engines at once. Engine 0 runs
programs/uart_tx_frames.s and sends a DMX512 frame of a start code and
five slots, each with a count of its own, which leaves a little mark
between them, and then the break of a second frame. sigrok's decoder
needs that mark; the receiver does not, as its model tests show. The
bench stands in for the RS-485 pair: the receiver's pin is the transmitter's line while its
driver-enable pin is high, and high otherwise. Engine 1 reads that pin
with programs/dmx512_rx.s; both run at CLKDIV 4, where a bit is 32 clocks,
to keep the run short. The host's two bytes for the frame are pushed
before the start, so the second is taken at the second break, and the TX
FIFO is then empty: the mark of a whole frame. Engine 2 clocks a PDM
microphone with programs/pdm_rx.s at its own CLKDIV 6, and engine 3 reads
an HX711 with programs/hx711.s at CLKDIV 10, the fastest the HX711 takes;
two gain bytes are pushed before the start, for 26 and for 27 pulses. The
microphone and the HX711 are the ones of the model tests, in
mockingbird/pdm.py and hx711.py.

The second test runs programs/microwire.s at its own CLKDIV 15 with a
93C46 from mockingbird/microwire.py: writing allowed, a write of 0x5A to
address 9, the status twice, the first while the part still writes, and a
read of the address.

Where sigrok-cli is installed, its dmx512 decoder reads the receiver's
pin, and its microwire and 93xx EEPROM decoders the four Microwire lines.

What these tests leave out: a host that pops or pushes while the engines
run, frames longer than the FIFO, the limits of each program and what
goes wrong, which the model tests have; and any real part.

Run from test/:   make COCOTB_TEST_MODULES=test_readers_chip
"""
import subprocess
from pathlib import Path

import cocotb

from play import agree, play
from test_sigrok import OUT, SIGROK
from mockingbird import asm, framed, hx711, isa, microwire as mw, pdm

PROGRAMS = Path(__file__).resolve().parents[1] / "programs"
FRAMES, DMX, PDM, HX, WIRE = (PROGRAMS / f"{name}.s" for name in ("uart_tx_frames", "dmx512_rx", "pdm_rx", "hx711", "microwire"))
TX, DE, CLK, SCK = 0, 1, 5, 6                   # outputs
RX, DAT, DOUT = 1, 2, 3                         # inputs
DMX_DIV, HX_DIV = 4, 10
SLOTS = [0x00, 0x55, 0xAA, 0x01, 0x80, 0xFF]    # the start code and five channels
SOUND = [(37 * k * k + 11 * k) % 7 % 2 for k in range(160)]
WEIGHTS = [0x7FFFFF, -0x800000, 0x123456, -2, 0x0F0F0F]
CS, SK, DI, DO = 2, 3, 4, 0
ADDRESS, VALUE = 9, 0x5A


def stop(message):
    raise AssertionError(message if len(message) <= 700 else message[:697] + "...")


def moved_to(path, **pins):
    """A program with its pins on other pads."""
    text = path.read_text()
    for name, (was, now) in pins.items():
        old = f".pin {name} {was} "
        assert text.count(old) == 1, old
        text = text.replace(old, f".pin {name} {now} ")
    return asm.assemble(text)


def sigrok(name, decoders, rows, ns, **lines):
    """Decoders on these lines, every clock written as ns nanoseconds."""
    text, was = ["$timescale 1 ns $end", "$scope module pins $end"] + [f"$var wire 1 {n} {n} $end" for n in lines] + ["$upscope $end", "$enddefinitions $end"], None
    clocks = list(zip(*lines.values()))
    for t, now in enumerate(clocks):
        if now != was:
            text += [f"#{round(t * ns)}"] + [f"{level}{n}" for level, n in zip(now, lines)]
            was = now
    OUT.mkdir(exist_ok=True)
    vcd = OUT / f"{name}.vcd"
    vcd.write_text("\n".join(text + [f"#{round((len(clocks) + 400) * ns)}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", decoders, "-A", rows], capture_output=True, text=True, timeout=60)
    return [text.split(": ", 1)[1] for text in run.stdout.splitlines()], run.stderr


@cocotb.test(skip=not all(path.exists() for path in (FRAMES, DMX, PDM, HX)), timeout_time=2300, timeout_unit="us")     # three times the passing time, rounded up
async def a_dmx512_frame_from_engine_to_engine_a_microphone_and_an_hx711(dut):
    """The transmitter's frame into the receiver, 15 bytes of a PDM
    microphone and four conversions of an HX711, every pad as in the
    model on every clock."""
    mic = pdm.Microphone(CLK, DAT, SOUND)
    cell = hx711.Converter(SCK, DOUT, WEIGHTS, period=300, t2=5)

    def device(t, out, oe):
        return {RX: (out >> TX) & 1 if (out >> DE) & 1 else 1, **mic(t, out, oe), **cell(t, out, oe)}

    data = framed.brk(25) + [x for b in SLOTS for x in (1, b)] + framed.brk(25)
    assert len(data) == 16
    loads = [(1, asm.assemble(DMX.read_text()), {"CLKDIV": DMX_DIV}, framed.GO),
             (2, moved_to(PDM, CLK=(0, CLK), DAT=(1, DAT)), {}, []),
             (3, moved_to(HX, SCK=(0, SCK), DOUT=(1, DOUT)), {"CLKDIV": HX_DIV}, [hx711.GAIN["B", 32], hx711.GAIN["A", 64]]),
             (0, asm.assemble(FRAMES.read_text()), {"CLKDIV": DMX_DIV}, data)]
    p = await play(dut, loads, 5200, device=device, idle={RX: 1, DAT: 0, DOUT: 1})
    wrong = []

    if p.rx[1] != SLOTS:
        wrong.append(f"dmx512_rx: the host popped {bytes(p.rx[1]).hex(' ') or 'nothing'}; the frame was {bytes(SLOTS).hex(' ')}")
    if not p.status[1] & isa.ST_TX_EMPTY or p.status[1] & isa.ST_RX_OVF:
        wrong.append(f"dmx512_rx: the status after the second break is {p.status[1]:#04x}; both of the host's bytes should be taken and nothing lost")

    heard = pdm.bits(p.rx[2])
    if len(p.rx[2]) != 15 or heard != SOUND[:len(heard)] or p.status[2] & isa.ST_RX_OVF:
        wrong.append(f"pdm_rx: the host popped {len(p.rx[2])} bytes, {heard}, status {p.status[2]:#04x}; the microphone sent {SOUND[:len(heard)]}")
    high = {n for level, n in framed_runs(p.out(CLK)) if level}
    if high != {24}:
        wrong.append(f"pdm_rx: the clock is high for {sorted(high)} clocks at a time, and 24 was expected")

    weighed = hx711.values(p.rx[3])
    if weighed != WEIGHTS[:4]:
        wrong.append(f"hx711: the host popped {bytes(p.rx[3]).hex(' ') or 'nothing'}, which is {weighed}; the conversions were {WEIGHTS}")
    if cell.reads[:3] != [26, 27, 27] or cell.faults or cell.high != {HX_DIV}:
        wrong.append(f"hx711: the reads had {cell.reads} pulses, 26 and then 27 were asked for; SCK was high for {sorted(cell.high)} clocks; faults {cell.faults}")

    ours = 1 << TX | 1 << DE | 1 << CLK | 1 << SCK
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the programs do not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if p.rx[0]:
        wrong.append(f"the transmitter pushes nothing, and the host popped {p.rx[0]}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("dmx512_rx, pdm_rx and hx711 on the chip: " + "; ".join(wrong))
    dut._log.info(f"uart_tx_frames into dmx512_rx, pdm_rx and hx711: chip and model agree on all pads on {len(p.seen)} clocks; "
                  f"{len(p.rx[2])} bytes of the microphone, {len(weighed)} conversions")

    if SIGROK:
        rx = p.inp(RX)                              # from 40 us before the break: the decoder takes 88 us of either level for one
        said, err = sigrok("sigrok_dmx512_rx", "dmx512:dmx=rx", "dmx512", 4000 / (8 * DMX_DIV), rx=rx[rx.index(0) - 80 * DMX_DIV:])
        said = [text for text in said if text not in ("0", "1", "Start bit", "Stop bit", "Interframe")]
        says = ["Break", "MAB", "Start code", "0 / 0x0"] + [text for k, b in enumerate(SLOTS[1:]) for text in (f"Channel {k + 1}", f"{b} / {hex(b)}")]
        if (said[:len(says)], err) != (says, ""):
            stop(f"sigrok's dmx512 decoder printed {said} and the table says {says} first; stderr {err!r}")


def framed_runs(levels):
    """[(level, clocks)] of a line, without its first and last run."""
    runs, n = [], 0
    for k, level in enumerate(levels):
        n += 1
        if k + 1 == len(levels) or levels[k + 1] != level:
            runs.append((level, n))
            n = 0
    return runs[1:-1]


@cocotb.test(skip=not WIRE.exists(), timeout_time=1100, timeout_unit="us")       # three times the passing time, rounded up
async def a_write_and_a_read_of_a_93c46(dut):
    """Writing allowed, a write, the status twice and a read, every pad
    as in the model on every clock."""
    part = mw.Eeprom(CS, SK, DI, DO, tpd=5, busy=315)
    data = mw.ewen() + mw.write(ADDRESS, VALUE) + mw.STATUS + mw.STATUS + mw.read(ADDRESS)
    assert len(data) == 15
    p = await play(dut, [(0, asm.assemble(WIRE.read_text()), {}, data)], 6600, device=part, idle={DO: 1})
    wrong = []

    told = [("ewen",), ("write", ADDRESS, VALUE), ("read", ADDRESS)]
    if part.log != told or part.memory[ADDRESS] != VALUE or sum(value != 0xFF for value in part.memory) != 1:
        wrong.append(f"the part was told {part.log} and holds {part.memory[ADDRESS]:#04x} at address {ADDRESS}; expected {told} and {VALUE:#04x}")
    if len(p.rx[0]) != 10 or p.rx[0][5:7] != [0, 1] or mw.data(p.rx[0][7:]) != [VALUE]:
        wrong.append(f"the host popped {bytes(p.rx[0]).hex(' ') or 'nothing'}; expected ten bytes, the sixth 0 for a part that writes, the seventh 1"
                     f" for one that is done, and the last three a read of {VALUE:#04x}")
    ours = 1 << CS | 1 << SK | 1 << DI
    moved = next((t for t, (_, out, oe) in enumerate(p.seen) if out & ~ours or oe), None)
    if moved is not None:
        wrong.append(f"at clock {moved} a pad moved that the program does not name: outputs {p.seen[moved][1]:#06x}, enables {p.seen[moved][2]:#04x}")
    if agree(p):
        wrong.append(f"chip and model: {agree(p)}")
    if wrong:
        stop("microwire on the chip: " + "; ".join(wrong))
    dut._log.info(f"microwire: chip and model agree on all pads on {len(p.seen)} clocks")

    if SIGROK:
        lines = {"cs": p.out(CS), "sk": p.out(SK), "si": p.out(DI), "so": p.inp(DO)}
        wire = "microwire:cs=cs:sk=sk:si=si:so=so"
        said, err = sigrok("sigrok_microwire", wire + ",eeprom93xx:addresssize=7:wordsize=8", "eeprom93xx", 20, **lines)
        says = ["Write enable", "Write word", f"Address: 0x{ADDRESS:04x}", f"Data: 0x{VALUE:04x}", "Read word", f"Address: 0x{ADDRESS:04x}", f"Data: 0x{VALUE:04x}"]
        if (said, err) != (says, ""):
            stop(f"sigrok's 93xx EEPROM decoder printed {said} and the table says {says}; stderr {err!r}")
        said, err = sigrok("sigrok_microwire", wire, "microwire", 20, **lines)
        marks = [text for text in said if not text.startswith(("SI bit", "SO bit"))]
        says = ["Start bit", "Start bit", "Busy", "Ready", "Start bit"]      # the status twice: the part writes, then it is done
        if (marks, err) != (says, ""):
            stop(f"sigrok's microwire decoder marked {marks} and the table says {says}; stderr {err!r}")
