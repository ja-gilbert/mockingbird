"""programs/ps2_rx.s on the chip. Written by Claude, like the program; see
docs/ai-use.md. The model tests are in tests/test_ps2.py.

A device from mockingbird/ps2.py drives CLK and DAT on the pads: four frames
with 50 us of idle line before each, the least the protocol allows. The host
pops the bytes through the host port after the last one. The same levels in
the model give the same bytes. A receiver has no pin of its own to compare
with the model clock for clock: the program drives no pad, and the test
checks on every clock that uo_out, but for the host port's MISO, and uio_oe
stay 0.

Where sigrok-cli is installed, sigrok's ps2 decoder reads the recorded wires.
With PS/2 the chip only listens, so sigrok reads the test's device and not the
chip. What the check is worth: a decoder from outside the project finds the
same byte and the same parity on the wires that the chip then pops. For the
second frame it prints "Parity error" and the chip pushes the byte all the
same, which is the shortfall that row 9 of docs/flexibility-probe.md names.

sigrok's ps2 decoder in libsigrokdecode 0.5.3 has a fault of its own
(decoders/ps2/pd.py, handle_bits): it prints a frame only at the falling edge
after the frame's stop bit, and it takes that edge away from the next frame.
A file with one frame and nothing after it prints nothing, and in a file with
several frames every frame after the first is read one bit out of step. So
each frame goes to sigrok in a file of its own, cut from the recorded wires to
end a microsecond after the first falling edge of the frame that follows. No
edge is added that was not on the wires, and the last frame of the run cannot
be decoded. It prints "Stop bit" whatever the level of the stop bit, and it
checks no time.

Run from test/:   make COCOTB_TEST_MODULES=test_ps2_chip
"""
import subprocess
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import SIGROK, write_vcd
from mockingbird import asm, isa, model, ps2

PROG = Path(__file__).resolve().parents[1] / "programs" / "ps2_rx.s"
US = ps2.US
# The byte, the device's times in us (CLK high, CLK low, DAT ahead of the falling edge) and whether the parity bit
# is right. 30 and 30 is the fastest clock of the protocol and 50 and 50 the slowest; 5 us ahead is the latest DAT
# may move, and 25 us ahead with 30 us high is the earliest: 5 us after CLK rises.
FRAMES = [(0x1C, 30, 30, 5, True),
          (0xE0, 30, 30, 25, False),
          (0x5A, 50, 50, 25, True),
          (0xF0, 30, 30, 15, True)]     # the last: the chip reads it, sigrok cannot
BYTES = [byte for byte, *_ in FRAMES]
QUIET = ~(1 << isa.HOST_MISO) & 0xFF    # uo_out without the host port's own output


def says(byte, parity_ok):
    """What sigrok prints for one frame: the start bit, the byte, the parity and the stop bit."""
    return ["Start bit", f"Data: {byte:02x}", "Parity OK" if parity_ok else "Parity error", "Stop bit"]


def stop(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


@cocotb.test(skip=not PROG.exists(), timeout_time=10, timeout_unit="ms")    # three times the passing 3.33 ms, rounded up
async def ps2_frames_are_read(dut):
    """Four frames from a device: two at 16.7 kHz, one of them with the wrong
    parity bit, one at 10 kHz and one more at 16.7 kHz. The host pops the four
    bytes, nothing overflowed, the chip drove no pad, the model reads the same
    bytes from the same levels, and sigrok reads the first three frames."""
    host = await reset(dut)
    prog = asm.assemble(PROG.read_text())
    pin = prog.pins
    host.pin(pin["CLK"], 1)                                   # an idle line: both high
    host.pin(pin["DAT"], 1)
    await host.load(prog)
    clk, dat = ps2.wave(*(ps2.frame(byte, high * US, low * US, before * US, ps2.TABLE["idle"][0] * US, parity_ok=ok)
                          for byte, high, low, before, ok in FRAMES), tail=10)
    driven = []

    async def pads():
        t = 0
        while True:
            await FallingEdge(dut.clk)
            now = (int(dut.uo_out.value) & QUIET, int(dut.uio_oe.value))
            if now != (0, 0) and not driven:
                driven.append(f"clock {t} after the start: uo_out & {QUIET:#04x} is {now[0]:#04x} and uio_oe {now[1]:#04x}")
            t += 1

    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    watching = cocotb.start_soon(pads())
    for c, d in zip(clk, dat):
        await FallingEdge(dut.clk)
        host.pin(pin["CLK"], c)
        host.pin(pin["DAT"], d)
    got = [await host.pop() for _ in BYTES]
    more, status = await host.pop(), await host.status()
    watching.cancel()

    chip = model.Chip()                                       # the same levels in the model
    chip.load(prog)
    chip.start()
    for c, d in zip(clk, dat):
        chip.set_input(pin["CLK"], c)
        chip.set_input(pin["DAT"], d)
        chip.clock()
    in_model = list(chip.engines[0].rx)

    wrong = []
    if got != BYTES:
        wrong.append(f"the host popped {' '.join('none' if b is None else f'{b:02x}' for b in got)} for the frames"
                     f" {bytes(BYTES).hex(' ')}")
    if in_model != BYTES:
        wrong.append(f"the model read {bytes(in_model).hex(' ')} from the same levels")
    if more is not None or status & isa.ST_RX_OVF:
        wrong.append(f"after the four bytes the host popped {more} and the status is {status:#04x}: one more byte or RX_OVF")
    if driven or set(chip.trace) != {(0, 0)}:
        wrong.append(f"a receiver drives no pad; on the chip: {(driven + ['nothing driven'])[0]}; in the model:"
                     f" {sorted(set(chip.trace))} are the (outputs, enables) seen")
    frames = ps2.decode(clk, dat)                             # our own decoder on the same wires
    read = [(f.byte, f.parity_ok, f.stop_ok) for f in frames]
    errors = [f"clock {clock}: {text}" for f in frames for clock, text in f.errors]
    if read != [(byte, ok, True) for byte, *_, ok in FRAMES] or errors:
        wrong.append(f"the test's own device is not what it should be: decode() reads (byte, parity right, stop right)"
                     f" {read} with {len(errors)} times outside the table, the first {(errors + ['none'])[0]}")
    if wrong:
        stop("PS/2 on the chip: " + "; ".join(wrong))

    if SIGROK:
        for k, (byte, *_, ok) in enumerate(FRAMES[:-1]):
            first, last = frames[k].clock - 40 * US, frames[k + 1].clock + US      # from inside the idle line before the frame
            vcd = write_vcd(f"sigrok_ps2_{k}", clk=clk[first:last], data=dat[first:last])
            run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "ps2:clk=clk:data=data",
                                  "-A", "ps2=start-bit:stop-bit:parity-ok:parity-err:word"], capture_output=True, text=True, timeout=60)
            said = [line.removeprefix("ps2-1: ") for line in run.stdout.splitlines()]
            if (said, run.stderr) != (says(byte, ok), ""):
                stop(f"sigrok's ps2 decoder on frame {k}, the byte {byte:02x} with a {'right' if ok else 'wrong'} parity bit:"
                     f" it printed {said} and the table says {says(byte, ok)}; its stderr: {run.stderr!r}")
    dut._log.info(f"PS/2 on the chip: {bytes(got).hex(' ')} popped as in the model, no pad driven"
                  + (", three frames read by sigrok, one with a parity error" if SIGROK else ", sigrok-cli is not installed"))
