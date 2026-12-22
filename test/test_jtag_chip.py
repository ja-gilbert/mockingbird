"""programs/jtag.s on the chip. Written by Claude, like the program; see
docs/ai-use.md. The model tests are in tests/test_jtag.py.

jtag.Tap answers on the pads with its TDO one clock late, the latest that
tests/test_jtag.py finds is still read at CLKDIV 1: if the chip took TDO a
clock earlier than the model, IDCODE would come back wrong. The host pushes a
byte and pops a byte in turn through the host port, so TCK rests between
bytes as it does with any real host. The test runs the same session in the
model and compares the length of every level on TCK, TMS and TDI, clock for
clock. Where sigrok-cli is installed, sigrok's jtag decoder reads the wires of
the chip's run; every line it prints is in the table below.

sigrok's decoder takes TDI, TDO and TMS at the rising edge of TCK. It prints
the state the TAP was in between two rising edges, so a line for every cycle
but the last, and the two bit strings of a scan when it reaches Update. It
checks no time and has no warnings. It starts in Run-Test/Idle, not in
Test-Logic-Reset where a TAP is after power-up, so its first two states are
not the target's; from the third cycle of the reset on they are.

Run from test/:   make COCOTB_TEST_MODULES=test_jtag_chip
"""
import subprocess
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge

from test import reset                  # the host port driver; test.py also puts the repo root on sys.path
from test_sigrok import HOST_FRAME, SIGROK, write_vcd
from mockingbird import asm, isa, jtag, model

PROG = Path(__file__).resolve().parents[1] / "programs" / "jtag.s"
ID = 0xC0DEB1A5         # the IDCODE the target has
DELAY = 1               # clocks: the target's TDO reaches the pad 20 to 40 ns after TCK falls
BYPASS, PATTERN = 0x1F, 0xB3
# Five cycles of reset and one idle, IDCODE (the instruction after a reset), an instruction scan and nine
# bits through BYPASS: 68 cycles, 17 bytes. Each scan shifts out: the IDCODE; 00001 from Capture-IR; the
# pattern one cycle late behind the 0 that BYPASS captures.
SHIFTED = [ID, 0b00001, PATTERN << 1]
POPPED = bytes.fromhex("00 00 A0 40 30 60 D0 B0 10 80 10 80 00 00 C0 C0 20")   # those bits in bits 7:4, first cycle in bit 4
SAYS = ["SELECT-DR-SCAN", "SELECT-IR-SCAN", *3 * ["TEST-LOGIC-RESET"], "RUN-TEST/IDLE",
        "SELECT-DR-SCAN", "CAPTURE-DR", *32 * ["SHIFT-DR"], "EXIT1-DR",
        "DR TDI: 00000000000000000000000000000000 (0x0), 32 bits",
        "DR TDO: 11000000110111101011000110100101 (0xc0deb1a5), 32 bits", "UPDATE-DR", "RUN-TEST/IDLE",
        "SELECT-DR-SCAN", "SELECT-IR-SCAN", "CAPTURE-IR", *5 * ["SHIFT-IR"], "EXIT1-IR",
        "IR TDI: 11111 (0x1f), 5 bits", "IR TDO: 00001 (0x1), 5 bits", "UPDATE-IR", "RUN-TEST/IDLE",
        "SELECT-DR-SCAN", "CAPTURE-DR", *9 * ["SHIFT-DR"], "EXIT1-DR",
        "DR TDI: 010110011 (0xb3), 9 bits", "DR TDO: 101100110 (0x166), 9 bits", "UPDATE-DR"]
CLASSES = ("bitstring-tdi:bitstring-tdo:test-logic-reset:run-test/idle:select-dr-scan:capture-dr:shift-dr:exit1-dr:pause-dr"
           ":exit2-dr:update-dr:select-ir-scan:capture-ir:shift-ir:exit1-ir:pause-ir:exit2-ir:update-ir")   # all but the single bits


def session():
    return jtag.Session().reset().idle().dr(0, 32).ir(BYPASS).dr(PATTERN, 9)


def target():
    """One clock of set-up and hold, two of TCK high and low: less than the program gives at CLKDIV 1."""
    return jtag.Tap(ID, delay=DELAY, setup=1, hold=1, high=2, low=2)


def stop(message):
    raise AssertionError(message if len(message) <= 600 else message[:597] + "...")


@cocotb.test(skip=not PROG.exists(), timeout_time=2, timeout_unit="ms")     # three times the passing 0.40 ms, rounded up
async def jtag_session_matches_model(dut):
    """A reset, IDCODE, an instruction scan and BYPASS. The bytes come back as
    the protocol has them, the target followed every state and saw no timing
    error, TCK, TMS and TDI keep the model's timing clock for clock, and
    sigrok reads the same states and the same three scans."""
    host = await reset(dut)
    prog = asm.assemble(PROG.read_text())
    pin, s = prog.pins, session()
    data = s.bytes()
    await host.load(prog)
    tap, lines = target(), dict(tck=[], tms=[], tdi=[], tdo=[])

    async def wires():
        while True:
            await FallingEdge(dut.clk)
            out = int(dut.uo_out.value)
            for name in ("tck", "tms", "tdi"):
                lines[name].append(out >> pin[name.upper()] & 1)
            lines["tdo"].append(tap.step(lines["tck"][-1], lines["tms"][-1], lines["tdi"][-1]))
            host.pin(pin["TDO"], lines["tdo"][-1])

    watching = cocotb.start_soon(wires())
    await host.cfg("CTRL", isa.CTRL_RUN | isa.CTRL_CLR)
    got = []
    for k, byte in enumerate(data):                           # two host frames a byte
        if not await host.push(byte):
            stop(f"the host port refused byte {k} of {len(data)}: the TX FIFO is full, the engine does not take bytes")
        got.append(await host.pop())
    more, status = await host.pop(), await host.status()
    watching.cancel()

    chip = model.Chip()                                       # the same in the model, with the model's own host
    chip.load(prog)
    chip.start()
    m, ref, ours = model.Host(chip, pop=True, frame=HOST_FRAME), target(), dict(tck=[], tms=[], tdi=[])
    m.send(*data)
    for _ in range((2 * len(data) + 2) * HOST_FRAME):
        for name in ours:
            ours[name].append(chip.pins.out >> pin[name.upper()] & 1)
        chip.set_input(pin["TDO"], ref.step(ours["tck"][-1], ours["tms"][-1], ours["tdi"][-1]))
        m.clock()
        chip.clock()

    wrong = []
    if None in got or bytes(got) != POPPED:
        k = next(k for k, pair in enumerate(zip(got, POPPED)) if pair[0] != pair[1])
        scans = s.read(jtag.unpack([b or 0 for b in got]))
        wrong.append(f"popped byte {k} is {got[k] if got[k] is None else hex(got[k])}, not {POPPED[k]:#04x}; the scans read"
                     f" {[hex(v) for v in scans]}, not {[hex(v) for v in SHIFTED]} (IDCODE, Capture-IR, BYPASS)")
    if m.rx != list(POPPED):
        wrong.append(f"the model popped {bytes(m.rx).hex(' ')}")
    if more is not None or status & isa.ST_RX_OVF:
        wrong.append(f"after the last byte the host popped {more} and the status is {status:#04x}")
    if tap.states != s.states:
        k = next((k for k, pair in enumerate(zip(tap.states, s.states)) if pair[0] != pair[1]), len(tap.states))
        wrong.append(f"the target saw {len(tap.states)} rising edges for {len(s.states)} cycles and differs from cycle {k}")
    if tap.errors:
        wrong.append(f"the target saw {len(tap.errors)} timing errors, the first at {tap.errors[0]}")
    on_chip = model.runs(list(zip(lines["tck"], lines["tms"], lines["tdi"])))[1:-1]
    in_model = model.runs(list(zip(ours["tck"], ours["tms"], ours["tdi"])))[1:-1]
    if on_chip != in_model:
        k = next((k for k, pair in enumerate(zip(on_chip, in_model)) if pair[0] != pair[1]), min(len(on_chip), len(in_model)))
        clock = sum(n for _, n in model.runs(list(zip(lines["tck"], lines["tms"], lines["tdi"])))[:k + 1])
        wrong.append(f"(TCK, TMS, TDI) differ from the model at level {k} of {len(in_model)}, clock {clock} of the chip's run:"
                     f" (levels, clocks) is {(on_chip + [None])[k]} on the chip and {(in_model + [None])[k]} in the model")
    if wrong:
        stop("JTAG on the chip: " + "; ".join(wrong))

    if SIGROK:
        vcd = write_vcd("sigrok_jtag", **lines)
        run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms",
                              "-A", "jtag=" + CLASSES], capture_output=True, text=True, timeout=60)
        said = [line.removeprefix("jtag-1: ") for line in run.stdout.splitlines()]
        if (said, run.stderr) != (SAYS, ""):
            k = next((k for k, pair in enumerate(zip(said, SAYS)) if pair[0] != pair[1]), min(len(said), len(SAYS)))
            stop(f"sigrok's jtag decoder printed {len(said)} lines and the table has {len(SAYS)}; line {k} is"
                 f" {(said + ['nothing'])[k]!r} and the table says {(SAYS + ['nothing'])[k]!r}; its stderr: {run.stderr!r}")
        states = [line for line in SAYS if ":" not in line]     # the table against the session: the state after each cycle
        if states[2:] != [state.upper() for state in s.states[2:-1]]:
            stop("the states in the table are not the states of the session from its third cycle on")
    dut._log.info(f"JTAG on the chip: {len(got)} bytes, {len(tap.states)} TCK cycles as in the model"
                  + (", the states and three scans read by sigrok" if SIGROK else ", sigrok-cli is not installed"))
