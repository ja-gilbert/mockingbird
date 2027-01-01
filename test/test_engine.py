"""Engine unit tests: drive src/engine.v directly with the reference model as
the oracle, comparing pc, stall, pins, FIFO traffic and the CRC register after
every clock. The bench plays the program memory as the macro is: it reads at
the engine's fetch address at every clock edge, and the engine gets that word
in the clock after (docs/isa-v1.md, "Program memory of 256 words").

Run from test/:   make UNIT=engine
"""
import sys
from collections import deque
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from cocotb.types import LogicArray

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mockingbird import asm, isa, model, usb, usbline  # noqa: E402


def val(sig):
    v = sig.value
    assert v.is_resolvable, f"{sig._name} is {v} (X/Z)"
    return int(v)


class Harness:
    """Plays the top level around the engine: program memory, FIFOs, divider
    and pin file. Steps a model Engine alongside and compares every clock.
    polys maps a clock to a new value of the poly port from that clock on, and
    lasts does the same for the last port. cfg takes the names of both
    register banks; the second bank is written after the first. The
    CRC register is compared by its name in src/engine.v, crc: it is the one
    register here that a program cannot show on a pin in the same clock.
    The memory: self.word is what it read at the last edge, at the address
    the engine had on fetch then. Before the first edge it is unknown, as
    the macro's output is, and the engine gets sixteen x. After every edge pc
    has to be what fetch was before it. self.fetches lists what fetch was
    in every clock since reset ended, the clock of a clr at START included.
    The line unit (docs/isa-v1.md, "Line unit"): with line=True the bench
    plays it with the model's, on at four clocks a bit, with pins 8 and 9
    of inputs as its line. The engine gets the unit's four flags as they
    stand before the edge, and its three strobes and ln_wdata have to be
    what the model's engine did to the unit at that edge. Without line
    the four inputs are 0, as engines 1 to 3 have them."""

    LN = ("ln_byte", "ln_waits", "ln_ended", "ln_held", "ln_take", "ln_clear", "ln_send", "ln_wdata")

    def __init__(self, dut, words, tx=(), rx=(), cfg=None, inputs=None, tick_every=1, polys=None, lasts=None,
                 line=False):
        self.dut = dut
        self.has_ln = [name for name in self.LN if hasattr(dut, name)]
        assert len(self.has_ln) in (0, len(self.LN)), \
            f"src/engine.v has the ports {self.has_ln} of the line unit and not the others of {self.LN}"
        assert self.has_ln or not line, \
            f"src/engine.v has no ports {', '.join(self.LN)}: docs/isa-v1.md, \"Line unit\", names them"
        self.line = None
        if line:
            self.line = line if isinstance(line, model.Line) else model.Line()
            if not isinstance(line, model.Line):
                self.line.div, self.line.cfg = isa.linediv(1, 4), isa.LINE_ON
        self.sends = []                   # (cycle, byte) of every SEND that completed
        self.wire = []                    # (D+, D-) after every clock: the unit's levels while it sends, else idle
        self.mem = (list(words) + [0] * isa.DEPTH)[:isa.DEPTH]
        self.tx, self.rx = deque(tx), deque(rx)
        self.pins = model.Pins()
        self.inputs = inputs or (lambda cycle: 0)
        self.tick_every = tick_every
        self.polys = polys or {}
        self.lasts = lasts or {}
        self.fetches = []
        self.divcnt = 0
        self.word = None                  # the memory's output: unknown until it has read once
        self.trace = []
        self.drops = 0
        self.cycle = 0
        self.mpins = model.Pins()
        self.m = model.Engine(self.mpins)
        self.m.line = self.line
        self.m.mem = list(self.mem)
        for name, v in (cfg or {}).items():
            if name in isa.CFG:
                self.m.host_cfg(isa.CFG[name], v)
        for name, v in (cfg or {}).items():
            if name not in isa.CFG:
                self.m.host_cfg2(isa.CFG2[name], v)
        self.m.clr()                      # picks up START
        self.m.clkdiv = tick_every
        self.m.run = True
        self.m.tx.extend(tx)
        self.m.rx.extend(rx)

    async def reset(self):
        d = self.dut
        d.tick.value = 0
        d.clr.value = 0
        d.start_pc.value = self.m.start
        d.last.value = self.m.last
        d.out_right.value = int(self.m.out_right)
        d.in_right.value = int(self.m.in_right)
        d.jmppin.value = self.m.jmppin
        d.poly.value = self.m.poly
        d.in_pins.value = 0
        d.tx_empty.value = 1
        d.tx_rdata.value = 0
        d.rx_full.value = 0
        for name in self.has_ln[:4]:
            getattr(d, name).value = 0
        d.rst_n.value = 0
        self.word = None
        for rst_n in (0, 0, 1):           # two clocks of reset, one after it without a tick
            await FallingEdge(d.clk)
            d.rst_n.value = rst_n
            await self.memory_reads("reset")
        self.fetches.clear()
        if self.m.start:                  # reset leaves pc = 0; clr loads start_pc
            await self.step(clr=True)

    async def memory_reads(self, when):
        """The rest of one clock: the engine gets the word the memory read at
        the last edge, the memory reads at fetch at the coming edge, and pc
        after that edge is what fetch was."""
        d = self.dut
        d.instr.value = LogicArray("X" * 16) if self.word is None else self.word
        await Timer(1, "ns")
        fetch = val(d.fetch)
        self.fetches.append(fetch)
        await RisingEdge(d.clk)
        await Timer(1, "ns")              # let this edge's register updates land before comparing
        self.word = self.mem[fetch]
        assert val(d.pc) == fetch, f"{when}: fetch was {fetch} before the clock edge and pc is {val(d.pc)} after it"

    async def step(self, clr=False):
        d, m = self.dut, self.m
        await FallingEdge(d.clk)
        inp = self.inputs(self.cycle)
        if self.cycle in self.polys:
            m.poly = self.polys[self.cycle]
            d.poly.value = m.poly
        if self.cycle in self.lasts:
            m.last = self.lasts[self.cycle]
            d.last.value = m.last
        tick = self.divcnt == self.tick_every - 1
        d.tick.value = int(tick)
        d.clr.value = int(clr)
        d.instr.value = self.word
        d.in_pins.value = inp
        d.tx_empty.value = int(not self.tx)
        d.tx_rdata.value = self.tx[0] if self.tx else 0
        d.rx_full.value = int(len(self.rx) >= isa.FIFO_DEPTH)
        line = self.line
        if line:
            d.ln_byte.value, d.ln_waits.value = line.byte, int(line.waits)
            d.ln_ended.value, d.ln_held.value = int(line.ended), int(line.held)
        await Timer(1, "ns")
        strobes = (val(d.out_we), val(d.oe_we), val(d.tx_pop), val(d.rx_push), val(d.rx_drop))
        ln = (val(d.ln_take), val(d.ln_clear), val(d.ln_send)) if self.has_ln else (0, 0, 0)
        if not tick or clr or m.delay:
            assert strobes == (0, 0, 0, 0, 0), \
                f"cycle {self.cycle}: strobes {strobes} while not executing"
            assert ln == (0, 0, 0), f"cycle {self.cycle}: ln_take, ln_clear, ln_send are {ln} while not executing"
        ln_wdata = val(d.ln_wdata) if ln[2] else None
        out_we, oe_we, tx_pop, rx_push, rx_drop = strobes
        out_wdata, oe_wdata = val(d.out_wdata), val(d.oe_wdata)
        for bit in range(16):
            if (out_we >> bit) & 1:
                self.pins.write(0, bit, (out_wdata >> bit) & 1)
            if (oe_we >> bit) & 1:
                self.pins.write(1, bit, (oe_wdata >> bit) & 1)
        if tx_pop:
            assert self.tx, f"cycle {self.cycle}: tx_pop on an empty FIFO"
            self.tx.popleft()
        if rx_push:
            assert len(self.rx) < isa.FIFO_DEPTH, f"cycle {self.cycle}: rx_push into a full FIFO"
            self.rx.append(val(d.rx_wdata))
        self.drops += rx_drop
        await self.memory_reads(f"cycle {self.cycle}")
        if clr:
            m.clr()
            self.tx.clear()
            self.rx.clear()
        else:
            m.clock(inp)
        if line:
            did = (int(line._take), int(line._clear), int(line._load is not None))
            assert ln == did, f"cycle {self.cycle}: ln_take, ln_clear, ln_send are {ln}, the model's engine did {did}"
            assert ln_wdata == line._load, f"cycle {self.cycle}: ln_wdata is {ln_wdata} with ln_send, the model sent {line._load}"
            if ln[2]:
                self.sends.append((self.cycle, ln_wdata))
            line.clock(inp)
            self.wire.append((line.dp, line.dn) if line.sending() else (1, 0))
        self.divcnt = 0 if (clr or tick) else self.divcnt + 1
        self.cycle += 1
        self.trace.append(self.pins.out)
        self.compare()

    def compare(self):
        d, m, c = self.dut, self.m, self.cycle
        assert val(d.pc) == m.pc, f"cycle {c}: pc {val(d.pc)} != model {m.pc}"
        assert val(d.stalled) == int(m.stalled), \
            f"cycle {c}: stalled {val(d.stalled)} != model {int(m.stalled)}"
        assert (self.pins.out, self.pins.oe) == (self.mpins.out, self.mpins.oe), \
            f"cycle {c}: pins {self.pins.out:#06x}/{self.pins.oe:#04x} != model " \
            f"{self.mpins.out:#06x}/{self.mpins.oe:#04x}"
        assert list(self.tx) == list(m.tx), f"cycle {c}: tx {list(self.tx)} != model {list(m.tx)}"
        assert list(self.rx) == list(m.rx), f"cycle {c}: rx {list(self.rx)} != model {list(m.rx)}"
        assert bool(self.drops) == m.rx_ovf, f"cycle {c}: drops {self.drops}, model ovf {m.rx_ovf}"
        assert val(d.crc) == m.crc, f"cycle {c}: crc {val(d.crc):#010x} != model {m.crc:#010x}"


async def run(dut, src, cycles, **kw):
    """src is a source text or a list of words. A source's own .cfg lines
    count, and a cfg given here wins over them."""
    words = src
    if isinstance(src, str):
        prog = asm.assemble(src)
        words = prog.words
        if prog.cfg or prog.cfg2:
            kw["cfg"] = {**prog.cfg, **prog.cfg2, **kw.get("cfg", {})}
    h = Harness(dut, words, **kw)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for _ in range(cycles):
        await h.step()
    return h


def bit(word, n):
    return (word >> n) & 1


def rising_edges(bits):
    return sum(1 for a, b in zip(bits, bits[1:]) if a == 0 and b == 1)


LOOP = """
    SET X, 3
l:  SETP PIN 0, 1
    SETP PIN 0, 0 [2]
    JMP X--, l
    SETP PIN 1, 1
done: JMP done
"""


@cocotb.test()
async def loop_count_and_delay(dut):
    h = await run(dut, LOOP, 30)
    assert rising_edges([bit(o, 0) for o in h.trace]) == 4        # X = 3 runs 4 times
    assert bit(h.trace[20], 1) == 0 and bit(h.trace[21], 1) == 1  # exact cycle of pin 1


@cocotb.test()
async def sparse_ticks(dut):
    h = await run(dut, LOOP, 90, tick_every=3)
    assert rising_edges([bit(o, 0) for o in h.trace]) == 4
    assert bit(h.trace[64], 1) == 0 and bit(h.trace[65], 1) == 1  # step 21 -> cycle 3*21+2


OUT_BITS = """
    PULL
    SET X, 7
l:  OUT PIN 8, 1
    JMP X--, l
done: JMP done
"""


@cocotb.test()
async def out_lsb_first(dut):
    h = await run(dut, OUT_BITS, 22, tx=[0xA5], cfg={"SHIFT": isa.SHIFT_OUT_RIGHT})
    assert [bit(h.trace[2 + 2 * k], 8) for k in range(8)] == [bit(0xA5, k) for k in range(8)]
    assert not h.tx


@cocotb.test()
async def out_msb_first(dut):
    h = await run(dut, OUT_BITS, 22, tx=[0xA5], cfg={"SHIFT": 0})
    assert [bit(h.trace[2 + 2 * k], 8) for k in range(8)] == [bit(0xA5, 7 - k) for k in range(8)]


IN_BITS = """
    SET X, 7
l:  IN PIN 3, 1
    JMP X--, l
    PUSH
done: JMP done
"""
PATTERN = [1, 0, 1, 1, 0, 0, 1, 0]


def pattern_inputs(cycle):               # IN executes at cycles 1, 3, ..., 15
    return PATTERN[min(max((cycle - 1) // 2, 0), 7)] << 3


@cocotb.test()
async def in_lsb_first(dut):
    h = await run(dut, IN_BITS, 22, inputs=pattern_inputs, cfg={"SHIFT": isa.SHIFT_IN_RIGHT})
    assert list(h.rx) == [sum(b << k for k, b in enumerate(PATTERN))]


@cocotb.test()
async def in_msb_first(dut):
    h = await run(dut, IN_BITS, 22, inputs=pattern_inputs, cfg={"SHIFT": 0})
    assert list(h.rx) == [sum(b << (7 - k) for k, b in enumerate(PATTERN))]


@cocotb.test()
async def wait_stalls_then_delays(dut):
    src = "WAIT PIN 4, 1 [3]\nSETP PIN 0, 1\ndone: JMP done"
    h = await run(dut, src, 20, inputs=lambda c: (1 << 4) if c >= 10 else 0)
    assert bit(h.trace[13], 0) == 0 and bit(h.trace[14], 0) == 1  # seen at 10, +3 delay, SETP at 14


@cocotb.test()
async def pull_blocking_stalls(dut):
    h = await run(dut, "PULL\nSETP PIN 0, 1\ndone: JMP done", 10)
    assert val(dut.stalled) == 1 and val(dut.pc) == 0 and h.pins.out == 0


@cocotb.test()
async def pull_noblock_takes_x(dut):
    h = await run(dut, "SET X, 90\nPULL NOBLOCK\nOUT PIN 8, 8\ndone: JMP done", 8)
    assert h.pins.out >> 8 == 90


@cocotb.test()
async def push_drop_then_block(dut):
    src = """
    SET X, 1
    MOV ISR, X
    PUSH NOBLOCK
    SETP PIN 0, 1
    PUSH
    SETP PIN 1, 1
done: JMP done
"""
    full = list(range(1, isa.FIFO_DEPTH + 1))     # the RX FIFO is full from the start
    h = await run(dut, src, 12, rx=full)
    assert h.drops == 1 and h.pins.out == 1 and val(dut.stalled) == 1
    h.rx.popleft()                        # host pops one byte on both sides
    h.m.rx.popleft()
    for _ in range(4):
        await h.step()
    assert list(h.rx) == full[1:] + [0] and h.pins.out == 3     # dropped push still cleared ISR


@cocotb.test()
async def mov_ops(dut):
    src = """
    SET X, 0x33
    MOV Y, ~X
    MOV OSR, ::Y
    OUT PIN 8, 8
    MOV ISR, X
    PUSH
    MOV X, NULL
    MOV ISR, ~NULL
    PUSH
done: JMP done
"""
    h = await run(dut, src, 14)
    assert h.pins.out >> 8 == 0x33 and list(h.rx) == [0x33, 0xFF]


@cocotb.test()
async def jump_conditions(dut):
    src = """
    SET X, 2
    SET Y, 2
    JMP X!=Y, a
    SETP PIN 0, 1
a:  JMP !X, b
    SETP PIN 1, 1
b:  SET X, 0
    JMP !X, c
    SETP PIN 2, 1
c:  JMP !PIN, d
    SETP PIN 3, 1
d:  JMP PIN, e
    SETP PIN 4, 1
e:  SET Y, 2
f:  SETP PIN 6, 1
    SETP PIN 6, 0
    JMP Y--, f
    JMP !Y, g
    SETP PIN 5, 1
g:  JMP g
"""
    h = await run(dut, src, 40, inputs=lambda c: 1 << 4, cfg={"JMPPIN": 4})
    assert h.pins.out == 0b0000_1011, f"{h.pins.out:#06x}"
    assert rising_edges([bit(o, 6) for o in h.trace]) == 3


@cocotb.test()
async def setp_and_out_direction(dut):
    src = """
    SETP DIR 9, 1
    SETP DIR 9, 0 [1]
    SETP DIR 15, 1
    SET X, 3
    MOV OSR, X
    OUT DIR 8, 2
done: JMP done
"""
    # LSB first, so OUT sends OSR[1:0] = 0b11 to directions 8 and 9
    h = await run(dut, src, 12, cfg={"SHIFT": isa.SHIFT_OUT_RIGHT})
    assert h.pins.oe == 0b1000_0011 and h.pins.out == 0


@cocotb.test()
async def clr_restarts_at_start_pc(dut):
    h = Harness(dut, asm.assemble(LOOP).words)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for _ in range(7):
        await h.step()
    dut.start_pc.value = 4
    h.m.start = 4
    await h.step(clr=True)
    assert val(dut.pc) == 4
    await h.step()                        # SETP PIN 1 runs right after the restart
    assert bit(h.pins.out, 1) == 1


@cocotb.test()
async def reserved_encodings_are_nops(dut):
    src = """
    CRC ONES            ; a reserved word that moved the CRC register would show
    SET X, 0x55
    .word 0xE200        ; opcode 14, delay 2. Opcodes 11 to 13 are RECV, SEND and CRCB since 2026-12-31
    .word 0xE080        ; opcodes 14 and 15, with the arguments of CRC ZEROS,
    .word 0xF081        ; CRC ONES, CRC OSR, CRC SHIFT and all ones
    .word 0xF000
    .word 0xE003
    .word 0xF0FF
    .word 0x61A0        ; MOV PC, X: reserved destination, delay 1
    .word 0x6018        ; MOV op 3: reserved operation
    .word 0x6005        ; MOV X, PC: reserved source
    .word 0x60C0        ; MOV with destination 6, source X
    .word 0x60E8        ; MOV with destination 7, source ~X
    SETP PIN 0, 1
    MOV ISR, X
    PUSH
    MOV ISR, CRCL
    PUSH
    MOV ISR, CRCH
    PUSH
done: JMP done
"""
    h = await run(dut, src, 26, cfg={"POLY": 0xA001})
    assert bit(h.trace[15], 0) == 0 and bit(h.trace[16], 0) == 1
    assert list(h.rx) == [0x55, 0xFF, 0xFF]


TWO_PAGES = (
    "      SETP PIN 0, 1\n"             # word 0, and again after word 63
    + "      NOP\n" * 30                # words 1 to 30
    + "      SETP PIN 1, 1\n"           # word 31, the last of page 0
    + "      SETP PIN 2, 1\n"           # word 32, the first of page 1
    + "      SET  X, 3\n"               # word 33
    + "      JMP  test\n"               # word 34
    + "body: SETP PIN 3, 1\n"           # word 35
    + "      SETP PIN 3, 0\n"           # word 36
    + "test: JMP  X--, body\n"          # word 37: taken three times
    + "      SETP PIN 0, 0\n"           # word 38
    + "      NOP\n" * 24                # words 39 to 62
    + "      SETP PIN 4, 1\n"           # word 63, the last of page 1
)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def pc_runs_through_two_pages(dut):
    """A 64-word program at one word per clock. pc + 1 goes from word 31
    on to word 32 and from word 63 back to word 0. A loop in page 1 runs three
    times, each time through a taken JMP whose label is in page 1. A clr with
    START in page 1 starts there. The harness compares pc with the model on
    every clock. The clocks at which pins rise are counted from the listing:
    word w runs at clock w up to the JMP at word 34, the loop takes clocks 35
    to 44, and from word 38 on word w runs at clock w + 7."""
    prog = asm.assemble(TWO_PAGES)
    assert len(prog.words) == 64 and prog.labels == {"body": 35, "test": 37}        # LAST is 63 after reset
    h = await run(dut, prog.words, 72)                # clocks 0 to 71: every word, then word 0 again

    def rises(pin):                                   # the outputs are 0 before clock 0
        return [c for c, o in enumerate(h.trace) if bit(o, pin) and not (c and bit(h.trace[c - 1], pin))]

    got = {pin: rises(pin) for pin in range(5)}
    assert got == {0: [0, 71], 1: [31], 2: [32], 3: [36, 39, 42], 4: [70]}, f"pins rose at clocks {got}"
    dut.start_pc.value = 35                           # body, in page 1; word 3 of page 0 is a NOP
    h.m.start = 35
    await h.step(clr=True)                            # clock 72
    assert val(dut.pc) == 35
    await h.step()                                    # clock 73: word 35 raises pin 3
    assert rises(3) == [36, 39, 42, 73], f"pin 3 rose at clocks {rises(3)}"



# ---- the CRC instruction (docs/isa-v1.md, "CRC register"). The harness
# compares the register with the model after every clock; each test also
# checks what the program pushed against a published value or one worked out
# by hand here.

MESSAGE = b"123456789"      # the CRC catalogue's test message


def rev(value, width):
    return int(f"{value:0{width}b}"[::-1], 2)


def line_bits(data, lsb_first):
    order = range(8) if lsb_first else range(7, -1, -1)
    return [(byte >> i) & 1 for byte in data for i in order]


PUSH_CRC = """
    MOV ISR, CRCL
    PUSH
    MOV ISR, CRCH
    PUSH
done: JMP done
"""

CRC_OF_BYTES = """
    CRC {load}
    SET Y, 8
byte: PULL
    SET X, 7
bit: CRC OSR
    OUT PIN 8, 1
    JMP X--, bit
    JMP Y--, byte
""" + PUSH_CRC


@cocotb.test()
async def crc_osr_lsb_first(dut):
    """CRC-16/ARC of "123456789" is 0xBB3D: polynomial 0x8005, start 0, least
    significant bit first, so OUT_RIGHT = 1 and CRC OSR takes OSR[0]."""
    h = await run(dut, CRC_OF_BYTES.format(load="ZEROS"), 260, tx=MESSAGE,
                  cfg={"POLY": 0xA001, "SHIFT": isa.SHIFT_OUT_RIGHT})
    assert list(h.rx) == [0x3D, 0xBB], [hex(b) for b in h.rx]


@cocotb.test()
async def crc_osr_msb_first(dut):
    """CRC-16/IBM-3740 of "123456789" is 0x29B1: polynomial 0x1021, start
    0xFFFF, most significant bit first, so OUT_RIGHT = 0 and CRC OSR takes
    OSR[7]. The register holds the value with its bits in reverse order."""
    h = await run(dut, CRC_OF_BYTES.format(load="ONES"), 260, tx=MESSAGE,
                  cfg={"POLY": rev(0x1021, 16), "SHIFT": 0})
    assert list(h.rx) == [rev(0x29B1, 16) & 0xFF, rev(0x29B1, 16) >> 8], [hex(b) for b in h.rx]


CRC_OF_PIN_BITS = """
    CRC {load}
    SET X, {last}
bit: {take}
    JMP X--, bit
""" + PUSH_CRC


def bits_on_pin(bits, first, period, pin, idle=0):
    """inputs for the harness: bits[i] on pin from clock first + i * period on
    for period clocks, every other input the opposite level."""
    def inputs(cycle):
        i = (cycle - first) // period
        level = bits[i] if cycle >= first and i < len(bits) else idle
        return (1 << pin) if level else 0xFFFF ^ (1 << pin)
    return inputs


@cocotb.test()
async def crc_isr_in_right(dut):
    """A low-speed USB data packet's check: the bytes least significant bit
    first, then CRC-16/USB (0xB4C8 for this message) as it is sent, leave
    0xB001 in the register. IN_RIGHT = 1: the bit is in ISR[7]."""
    bits = line_bits(MESSAGE, True) + [(0xB4C8 >> i) & 1 for i in range(16)]
    src = CRC_OF_PIN_BITS.format(load="ONES", last=len(bits) - 1, take="IN PIN 3, 1\n    CRC ISR")
    h = await run(dut, src, 280, cfg={"POLY": 0xA001, "SHIFT": isa.SHIFT_IN_RIGHT},
                  inputs=bits_on_pin(bits, 2, 3, 3))
    assert list(h.rx) == [0x01, 0xB0], [hex(b) for b in h.rx]


@cocotb.test()
async def crc_isr_in_left(dut):
    """CRC-15/CAN of "123456789" is 0x059E: polynomial 0x4599, start 0, most
    significant bit first. IN_RIGHT = 0: the bit is in ISR[0]. OUT_RIGHT = 1
    must not move it."""
    bits = line_bits(MESSAGE, False)
    src = CRC_OF_PIN_BITS.format(load="ZEROS", last=len(bits) - 1, take="IN PIN 3, 1\n    CRC ISR")
    h = await run(dut, src, 230, cfg={"POLY": 0x4CD1, "SHIFT": isa.SHIFT_OUT_RIGHT},
                  inputs=bits_on_pin(bits, 2, 3, 3))
    assert list(h.rx) == [rev(0x059E, 15) & 0xFF, rev(0x059E, 15) >> 8], [hex(b) for b in h.rx]


@cocotb.test()
async def crc_pin_takes_the_jmppin_input(dut):
    """The same CAN CRC straight from the input JMPPIN names, here input 11,
    with every other input at the opposite level and both registers idle."""
    bits = line_bits(MESSAGE, False)
    src = CRC_OF_PIN_BITS.format(load="ZEROS", last=len(bits) - 1, take="CRC PIN")
    h = await run(dut, src, 160, cfg={"POLY": 0x4CD1, "JMPPIN": 11}, inputs=bits_on_pin(bits, 2, 2, 11))
    assert list(h.rx) == [rev(0x059E, 15) & 0xFF, rev(0x059E, 15) >> 8], [hex(b) for b in h.rx]


@cocotb.test()
async def crc_ones_width_shift_and_mov_sources(dut):
    """ONES stops at the top bit of POLY: 5 ones for USB's 0x14, 15 for CAN's
    0x4CD1, 16 for 0xA001, none for 0. poly changes between the loads, as a
    host's write would change it. SHIFT moves the register one place with no
    xor, and MOV reads either byte plain, inverted and reversed."""
    src = """
    CRC ONES
    MOV ISR, CRCL
    PUSH                ; 0x1F
    MOV ISR, CRCH
    PUSH                ; 0x00
    CRC ONES            ; clock 5: poly is 0x4CD1 from clock 5 on
    CRC SHIFT           ; 0x7FFF -> 0x3FFF, although bit 0 was 1
    MOV ISR, CRCL
    PUSH                ; 0xFF
    MOV ISR, CRCH
    PUSH                ; 0x3F
    MOV ISR, ~CRCH
    PUSH                ; 0xC0
    MOV ISR, ::CRCH
    PUSH                ; 0xFC
    CRC ONES            ; clock 15: poly is 0xA001 from clock 15 on
    MOV X, CRCH
    MOV ISR, X
    PUSH                ; 0xFF
    CRC ZEROS
    MOV ISR, ~CRCL
    PUSH                ; 0xFF: the register is 0
    CRC ONES            ; 0xFFFF again
    CRC ONES            ; clock 23: poly is 0 from clock 23 on. No width, no ones
    MOV ISR, CRCL
    PUSH                ; 0x00
    MOV ISR, CRCH
    PUSH                ; 0x00
done: JMP done
"""
    h = await run(dut, src, 30, cfg={"POLY": 0x0014}, polys={5: 0x4CD1, 15: 0xA001, 23: 0})
    assert list(h.rx) == [0x1F, 0x00, 0xFF, 0x3F, 0xC0, 0xFC, 0xFF, 0xFF, 0x00, 0x00], [hex(b) for b in h.rx]


@cocotb.test()
async def crc_ignores_the_spare_bits_of_arg(dut):
    """Bits 6 to 2 of arg are not read, with a source and with a load (bit 1
    of a load is SWAP since 2026-12-29): every word here does what its plain
    form does. OSR and ISR are 0
    after reset, the pin is always the opposite of bit 0 of the register, so
    that PIN never looks like SHIFT, and the register is checked after every
    word against the next value worked out here."""
    poly, plan = 0x8408, []
    for spare in (1, 2, 4, 8, 16, 31):
        plan += [(0x9080, 0), (0x9081 | spare << 2, 0xFFFF)]        # CRC ZEROS, then CRC ONES with spare bits
    for spare in (1, 2, 4, 8, 16, 31):
        plan += [(0x9081, 0xFFFF), (0x9080 | spare << 2, 0)]        # CRC ONES, then CRC ZEROS with spare bits
    plan += [(0x9081, 0xFFFF)]
    crc, pins = 0xFFFF, [0] * len(plan)
    for spare in (1, 2, 4, 8, 16, 31):
        for source in range(4):                                     # OSR, ISR, PIN, SHIFT
            f = (crc & 1, crc & 1, 1, 0)[source]
            pins.append((crc & 1 ^ 1) << 6)
            crc = (crc >> 1) ^ (poly if f else 0)
            plan.append((0x9000 | spare << 2 | source, crc))
    assert len(plan) <= isa.DEPTH and len({c for _, c in plan}) > 20
    h = Harness(dut, [w for w, _ in plan], cfg={"POLY": poly, "JMPPIN": 6}, inputs=lambda cycle: pins[cycle])
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for w, want in plan:
        await h.step()
        assert val(dut.crc) == want, f"after word {w:#06x}: crc {val(dut.crc):#06x}, not {want:#06x}"


@cocotb.test()
async def crc_keeps_still_in_a_delay_a_stall_and_between_ticks(dut):
    """One tick in three clocks, a delay on the CRC instruction and one on
    the PULL before it, a PULL that stalls on an empty FIFO and a WAIT that
    stalls on a pin: the register changes only in the clock a CRC instruction
    executes. The clocks are worked out by hand below, and the harness holds
    the engine to the model at every clock."""
    src = """
    CRC ONES
loop: PULL [1]
    CRC OSR [2]
    WAIT PIN 3, 1
    CRC PIN [1]
    JMP loop
"""
    h = Harness(dut, asm.assemble(src).words, tx=[0x01, 0x00, 0x01], tick_every=3,
                cfg={"POLY": 0xA001, "SHIFT": isa.SHIFT_OUT_RIGHT, "JMPPIN": 3},
                inputs=lambda cycle: 0x0008 if 60 <= cycle < 90 or cycle >= 130 else 0)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    changes, last = [], 0
    for _ in range(200):
        await h.step()
        if h.m.crc != last:
            changes.append(h.cycle - 1)
            last = h.m.crc
    # ticks are at clocks 2, 5, 8, ...: ONES at 2, PULL at 5 and one tick of delay, CRC OSR at 11 and two ticks
    # of delay, WAIT stalls from 20 until the pin rises at 60 and passes at 62, CRC PIN at 65 and one tick of
    # delay, JMP at 71, PULL at 74, CRC OSR at 80, WAIT passes at 89, CRC PIN at 92, JMP at 98, PULL at 101,
    # CRC OSR at 107, WAIT stalls from 116 and passes at 131, CRC PIN at 134, JMP at 140, PULL stalls from 143 on
    assert changes == [2, 11, 65, 80, 92, 107, 134], changes
    assert h.m.stalled and h.m.pc == 1 and not h.tx


@cocotb.test()
async def clr_clears_crc_also_in_the_clock_of_a_crc_instruction(dut):
    src = """
    CRC ONES
l:  CRC SHIFT
    JMP l
"""
    h = Harness(dut, asm.assemble(src).words, cfg={"POLY": 0xA001})
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for _ in range(4):
        await h.step()
    assert val(dut.crc) == 0x3FFF
    await h.step(clr=True)                # in the clock CRC SHIFT would have executed
    assert val(dut.crc) == 0 and val(dut.pc) == 0
    await h.step()
    assert val(dut.crc) == 0xFFFF         # ONES again: poly is the port's, clr did not touch it
    await h.step(clr=True)                # in the clock CRC ONES... the next word, CRC SHIFT
    await h.step(clr=True)                # and a second clr in a row
    assert val(dut.crc) == 0


# ---- 256 words, the last word, the far jump and the fetch address
# (docs/isa-v1.md, the sections of 2026-12-29). The harness holds pc to the
# model and to the fetch address at every clock; each test also checks pins
# or addresses at clocks counted by hand from its listing.

NOP = asm.assemble("NOP").words[0]


def nops(n):
    return "\n".join(["    NOP"] * n) + "\n"


def memory(parts):
    """256 words, NOP except where parts puts a source: {address: source}.
    Each source is assembled on its own, so a JMP label in it is right only
    when the source starts a page; JMPF takes numbers here."""
    mem = [NOP] * isa.DEPTH
    for addr, src in parts.items():
        words = asm.assemble(src).words
        assert all(w == NOP for w in mem[addr:addr + len(words)]), f"parts overlap at word {addr}"
        mem[addr:addr + len(words)] = words
    return mem


def mark(n):
    """Output n for a mark, but not output 7: that one is the host's MISO
    and no program can write it."""
    return n if n < 7 else 8


def rises(h, pin):
    """The clocks at which an output rose; the outputs are 0 before clock 0."""
    return [c for c, o in enumerate(h.trace) if bit(o, pin) and not (c and bit(h.trace[c - 1], pin))]


@cocotb.test()
async def far_jump_reaches_every_page(dut):
    """Word 0 jumps to page 1, and so on through the eight pages and back to
    word 5. One word a clock: the pin of page k rises at clock 2k - 1 and
    pin 0, back in page 0, at clock 15."""
    targets = {1: 40, 2: 70, 3: 126, 4: 128, 5: 190, 6: 200, 7: 254}
    parts = {0: f"JMPF {targets[1]}", 5: "SETP PIN 0, 1\nJMPF 6"}
    for page, addr in targets.items():
        assert addr // isa.PAGE == page
        parts[addr] = f"SETP PIN {mark(page)}, 1\nJMPF {targets.get(page + 1, 5)}"
    h = await run(dut, memory(parts), 20)
    got = {page: rises(h, mark(page)) for page in range(8)}
    assert got == {0: [15], **{k: [2 * k - 1] for k in range(1, 8)}}, f"pins rose at clocks {got}"
    assert val(dut.pc) == 6


FAR_CONDITIONS = """
    .cfg LAST 255
    SET X, 2
    SET Y, 2
    JMPF X!=Y, bad      ; equal: not taken
    JMPF !X, bad        ; X = 2: not taken
    JMPF !Y, bad        ; Y = 2: not taken
    SETP PIN 0, 1
    JMPF a              ; always
    SETP PIN 15, 1
""" + nops(40) + """
a:  SET X, 0
    JMPF !X, b          ; taken
    SETP PIN 15, 1
bad: SETP PIN 15, 1
""" + nops(40) + """
b:  JMPF X--, bad       ; X = 0: not taken, and X stays 0
    JMPF !X, c          ; so this one is taken
    SETP PIN 15, 1
""" + nops(40) + """
c:  JMPF !PIN, d        ; taken with the input low
    SETP PIN 3, 1
d:  JMPF PIN, e         ; taken with the input high
    SETP PIN 4, 1
    JMPF e
""" + nops(40) + """
e:  SET Y, 2
f:  SETP PIN 6, 1
    SETP PIN 6, 0
    JMPF Y--, f         ; taken twice, Y = 2, 1; not taken at 0
    JMPF !Y, g          ; taken
    SETP PIN 15, 1
""" + nops(40) + """
g:  SET X, 1
    JMPF X!=Y, h        ; 1 and 0: taken
    SETP PIN 15, 1
h:  SETP PIN 1, 1
i:  JMPF i
"""


async def far_conditions(dut, level, want):
    prog = asm.assemble(FAR_CONDITIONS)
    pages = {prog.labels[name] // isa.PAGE for name in "abcefghi"}
    assert len(prog.words) > 220 and len(pages) >= 5, "the labels are to lie in five pages or more"
    h = await run(dut, FAR_CONDITIONS, 60, inputs=lambda c: level << 4, cfg={"JMPPIN": 4})
    assert val(dut.pc) == prog.labels["i"], f"pc {val(dut.pc)}: the program did not come to its end"
    assert h.pins.out == want, f"{h.pins.out:#06x}"
    assert len(rises(h, 6)) == 3, f"pin 6 rose at clocks {rises(h, 6)}"


@cocotb.test()
async def far_jump_conditions_with_the_pin_high(dut):
    """Each of the eight conditions, taken or not as the comments in the
    listing say, with every target in another page. Pin 15 is set by every
    word that must be jumped over. With the input high !PIN falls through
    and sets pin 3, and PIN is taken."""
    await far_conditions(dut, 1, 0b0000_1011)


@cocotb.test()
async def far_jump_conditions_with_the_pin_low(dut):
    """The same with the input low: !PIN is taken, PIN falls through and
    sets pin 4."""
    await far_conditions(dut, 0, 0b0001_0011)


FAR_NO_DELAY = """
    SETP PIN 0, 1
    JMPF !PIN, t        ; taken: bits 11:9 are 7
t:  SETP PIN 1, 1
    JMPF X!=Y, u        ; not taken: bits 11:9 are 5
    SETP PIN 2, 1
    JMPF Y--, u         ; not taken, Y = 0: bits 11:9 are 4
    SETP PIN 3, 1
u:  JMP u
"""


async def far_no_delay(dut, tick_every, bit8):
    words = [w | (bit8 << 8 if w >> 12 == isa.JMPF else 0) for w in asm.assemble(FAR_NO_DELAY).words]
    assert sum(1 for w in words if w >> 12 == isa.JMPF and (w >> 8) & 15 >= 8) == 3
    h = await run(dut, words, 8 * tick_every, tick_every=tick_every)
    got = [rises(h, pin) for pin in range(4)]
    want = [[(n + 1) * tick_every - 1] for n in (0, 2, 4, 6)]
    assert got == want, f"pins rose at clocks {got}, not {want}: a JMPF has no delay"


@cocotb.test()
async def far_jump_has_no_delay(dut):
    """Bits 11:9 of a JMPF are its condition. Read as a delay they would be 8
    to 15 ticks in this listing; the word after each JMPF executes at the
    very next tick, taken or not."""
    await far_no_delay(dut, 1, 0)


@cocotb.test()
async def far_jump_has_no_delay_at_a_slow_tick(dut):
    """The same with one tick in three clocks."""
    await far_no_delay(dut, 3, 0)


@cocotb.test()
async def far_jump_ignores_bit_8(dut):
    """Bit 8 of a JMPF is not read: with it set in every JMPF the pins rise
    at the same clocks."""
    await far_no_delay(dut, 1, 1)


@cocotb.test()
async def far_jump_counts_x_down_only_when_taken(dut):
    """A loop closed by JMPF X-- from page 2 back to page 0 runs X + 1 times,
    and X is 0, not 255, after the jump that was not taken."""
    parts = {0: "SET X, 3\nSETP PIN 0, 1\nSETP PIN 0, 0\nJMPF 80",
             80: "JMPF X--, 1\nJMPF !X, 200",
             82: "SETP PIN 15, 1",
             200: "SETP PIN 1, 1\nJMPF 201"}
    h = await run(dut, memory(parts), 30)
    assert len(rises(h, 0)) == 4 and h.pins.out == 0b10, f"pin 0 rose at {rises(h, 0)}, outputs {h.pins.out:#06x}"


@cocotb.test()
async def jmp_stays_in_its_page_in_all_eight(dut):
    """The same JMP word, target 2, at word 4 of every page goes to word 2
    of its own page. The mark of page p rises at clock 2 + 3p."""
    jmp2 = isa.encode(isa.JMP, 0, 2)
    parts = {0: "JMPF 4"}
    for page in range(8):
        base = page * isa.PAGE
        nxt = f"JMPF {base + isa.PAGE + 4}" if page < 7 else f"JMPF {base + 3}"
        parts[base + 2] = f"SETP PIN {mark(page)}, 1\n{nxt}\n.word {jmp2}"
    mem = memory({a: s for a, s in parts.items() if a})
    mem[0] = asm.assemble(parts[0]).words[0]
    h = await run(dut, mem, 26)
    got = [rises(h, mark(page)) for page in range(8)]
    assert got == [[2 + 3 * p] for p in range(8)], f"pins rose at clocks {got}"


@cocotb.test()
async def pc_runs_through_all_256_words(dut):
    """LAST = 255 and one word a clock: word w executes at clock w, word 0
    follows word 255. Marks at both ends of several pages."""
    marks = {0: 0, 63: 1, 64: 2, 127: 3, 128: 4, 191: 5, 192: 6, 255: 7}
    mem = [NOP] * isa.DEPTH
    for addr, pin in marks.items():
        mem[addr] = asm.assemble(f"SETP PIN {mark(pin)}, 1").words[0]
    mem[1] = asm.assemble("SETP PIN 0, 0").words[0]
    h = await run(dut, mem, 258, cfg={"START": isa.start_value(0, 255)})
    got = {pin: rises(h, mark(pin)) for pin in range(8)}
    assert got == {0: [0, 256], **{pin: [addr] for addr, pin in marks.items() if pin}}, f"pins rose at {got}"
    assert h.fetches[:258] == [(c + 1) % 256 for c in range(258)]


LAST_LOOP = """
    SETP PIN 0, 1
    SETP PIN 0, 0
    NOP
    NOP
    SETP PIN 1, 1
    SETP PIN 1, 0
    NOP
    SETP PIN 15, 1       ; word 7: after the last word, never executed
"""


@cocotb.test()
async def word_0_follows_the_last_word(dut):
    """LAST = 6: the seven words run round and round, and word 7 behind
    them never executes. Pin 0 rises every seven clocks."""
    h = await run(dut, LAST_LOOP, 30, cfg={"START": isa.start_value(0, 6)})
    assert rises(h, 0) == [0, 7, 14, 21, 28] and rises(h, 1) == [4, 11, 18, 25], (rises(h, 0), rises(h, 1))
    assert not bit(h.pins.out, 15)
    assert h.fetches[:8] == [1, 2, 3, 4, 5, 6, 0, 1]


@cocotb.test()
async def last_is_read_in_the_clock_of_the_instruction(dut):
    """The last port changes while the program runs, as a host's write to
    START changes it. From clock 9 on it is 4, and the instruction at word 4
    that executes in clock 11 is followed by word 0. From clock 13 on it is
    1 while pc is 1: word 0 follows in that same clock."""
    h = await run(dut, LAST_LOOP, 16, cfg={"START": isa.start_value(0, 6)}, lasts={9: 4, 13: 1})
    #        clock  0  1  2  3  4  5  6  7  8  9 10 11 12 13 14 15
    #        word   0  1  2  3  4  5  6  0  1  2  3  4  0  1  0  1
    assert h.fetches == [1, 2, 3, 4, 5, 6, 0, 1, 2, 3, 4, 0, 1, 0, 1, 0], h.fetches
    assert not bit(h.pins.out, 15)


@cocotb.test()
async def a_taken_jump_at_the_last_word_goes_to_its_target(dut):
    """LAST = 4, and word 4 is JMP X--, 2 with X = 2: twice to word 2, then,
    not taken, on to word 0 and not to word 5. Then the same with a JMPF at
    the last word whose target is in page 3."""
    src = """
    SET X, 2
    SETP PIN 0, 1
    SETP PIN 0, 0
    NOP
    JMP X--, 2
    SETP PIN 15, 1
"""
    h = await run(dut, src, 12, cfg={"START": isa.start_value(0, 4)})
    #  clock 0 1 2 3 4 5 6 7 8 9 10 11
    #  word  0 1 2 3 4 2 3 4 2 3  4  0
    assert h.fetches == [1, 2, 3, 4, 2, 3, 4, 2, 3, 4, 0, 1], h.fetches
    assert not bit(h.pins.out, 15)


@cocotb.test()
async def a_taken_far_jump_at_the_last_word_goes_to_its_target(dut):
    mem = memory({0: "SET X, 1\nNOP\nJMPF X--, 100\nSETP PIN 15, 1", 100: "SETP PIN 1, 1\nJMPF 1"})
    h = await run(dut, mem, 9, cfg={"START": isa.start_value(0, 2)})
    #  clock 0 1 2   3   4 5 6 7 8
    #  word  0 1 2 100 101 1 2 0 1
    assert h.fetches == [1, 2, 100, 101, 1, 2, 0, 1, 2], h.fetches
    assert h.pins.out == 0b10


@cocotb.test()
async def pc_above_the_last_word_runs_on_to_word_255(dut):
    """LAST = 5 and START = 250: PC above LAST is no error. Words 250 to 255,
    then word 0, and from there the six words 0 to 5 round and round."""
    mem = [NOP] * isa.DEPTH
    mem[5] = asm.assemble("SETP PIN 0, 1").words[0]
    mem[0] = asm.assemble("SETP PIN 0, 0").words[0]
    mem[6] = mem[249] = asm.assemble("SETP PIN 15, 1").words[0]
    h = await run(dut, mem, 20, cfg={"START": isa.start_value(250, 5)})
    assert h.fetches[0] == 250, "the clr clock fetches START"
    assert h.fetches[1:] == [251, 252, 253, 254, 255, 0, 1, 2, 3, 4, 5, 0, 1, 2, 3, 4, 5, 0, 1, 2], h.fetches
    assert not bit(h.pins.out, 15)


@cocotb.test()
async def the_last_word_with_a_delay_and_a_stall(dut):
    """LAST = 2. Word 2 is a PULL with a delay of 2 ticks: it stalls on the
    empty FIFO and the fetch address stays at 2; it completes in the clock
    after the byte is there, the address goes to 0 in that clock, and word 0
    executes when the delay is over."""
    src = """
    SETP PIN 0, 1
    SETP PIN 0, 0
    PULL [2]
    SETP PIN 15, 1
"""
    h = Harness(dut, asm.assemble(src).words, cfg={"START": isa.start_value(0, 2)})
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for _ in range(6):                    # clocks 0 to 5: words 0, 1, then PULL stalls from clock 2 on
        await h.step()
    assert h.fetches == [1, 2, 2, 2, 2, 2] and val(dut.stalled) == 1, h.fetches
    h.tx.append(0x5A)
    h.m.tx.append(0x5A)
    for _ in range(5):                    # clock 6: PULL completes. 7, 8: its delay. 9: word 0. 10: word 1
        await h.step()
    assert h.fetches[6:] == [0, 0, 0, 1, 2], h.fetches
    assert rises(h, 0) == [0, 9] and not bit(h.pins.out, 15)


FETCH_PROGRAM = """
    SETP PIN 0, 1 [2]
    WAIT PIN 3, 1
    SET X, 1
l:  JMP X--, l [1]
    PULL
    JMPF 40
"""


@cocotb.test()
async def fetch_is_where_pc_will_be(dut):
    """One tick in two clocks; the fetch address of every clock, counted by
    hand. It moves in the clock an instruction completes, to the next word or
    to the target of a taken jump, and stays through a delay, a stall and
    the clocks between ticks."""
    mem = memory({0: FETCH_PROGRAM, 40: "SETP PIN 1, 1\nJMPF 41"})
    h = Harness(dut, mem, tick_every=2, inputs=lambda cycle: 0x0008 if cycle >= 12 else 0)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for _ in range(26):
        await h.step()
    h.tx.append(1)
    h.m.tx.append(1)
    for _ in range(8):
        await h.step()
    want = [
        0, 1,       # clock 1, the first tick: SETP completes, pc will be 1
        1, 1, 1, 1,                 # ticks at 3 and 5 are its delay
        1, 1, 1, 1, 1, 1,           # WAIT stalls at ticks 7, 9, 11: the input is low
        1, 2,       # 13: the input is high since clock 12, WAIT completes
        2, 3,       # 15: SET
        3, 3,       # 17: JMP X-- taken, to word 3 itself
        3, 3,       # 19: its delay
        3, 4,       # 21: JMP X-- not taken, X is 0
        4, 4,       # 23: its delay
        4, 4,       # 25: PULL stalls on the empty FIFO
        4, 5,       # 27: the byte is there, PULL completes
        5, 40,      # 29: JMPF taken
        40, 41,     # 31: SETP
        41, 41,     # 33: JMPF to itself
    ]
    assert h.fetches == want, f"fetch by clock: {h.fetches}"


@cocotb.test()
async def a_clr_fetches_start_whatever_the_instruction_does(dut):
    """clr in the clock a taken far jump would have executed, in the clock a
    stalled PULL waits, and in a clock between ticks: the fetch address is
    start_pc each time, pc follows, and no strobe is given (the harness)."""
    mem = memory({0: "JMPF 50", 50: "JMPF 90", 90: "PULL\nJMPF 90", 200: "SETP PIN 2, 1\nJMPF 90"})
    h = Harness(dut, mem, tick_every=2)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for _ in range(3):                    # ticks at clocks 1, 3: JMPF at word 0 has executed, pc is 50
        await h.step()
    assert h.fetches == [0, 50, 50]
    dut.start_pc.value = 200
    h.m.start = 200
    await h.step(clr=True)                # clock 3, a tick: the JMPF at word 50 would execute
    assert h.fetches[-1] == 200 and val(dut.pc) == 200
    for _ in range(4):                    # the divider starts again: ticks at clocks 5 and 7
        await h.step()
    assert h.fetches[-4:] == [200, 201, 201, 90] and h.pins.out == 0b100, h.fetches
    for _ in range(4):
        await h.step()
    assert val(dut.stalled) == 1 and val(dut.pc) == 90
    dut.start_pc.value = 0
    h.m.start = 0
    await h.step(clr=True)                # while the PULL is stalled
    assert h.fetches[-1] == 0 and val(dut.pc) == 0 and val(dut.stalled) == 0
    await h.step()                        # the clock after a clr has no tick
    await h.step(clr=True)                # and a clr in a clock with a tick again
    await h.step(clr=True)
    assert h.fetches[-3:] == [0, 0, 0]
    for _ in range(2):
        await h.step()
    assert val(dut.pc) == 50


@cocotb.test()
async def nothing_is_unknown_while_the_engine_is_stopped_on_an_unknown_word(dut):
    """Reset with unknown memory: the macro has no reset and its output is
    x until a written word has been read. With sixteen x on instr, in reset
    and after it, with no tick: fetch, pc, stalled and every strobe are
    known, fetch is 0 in reset even with clr and tick high, start_pc in a
    clr clock and pc in every other clock. Then the word arrives, the
    engine gets its first tick, and executes it."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    unknown = LogicArray("X" * 16)
    for name, v in (("tick", 1), ("clr", 1), ("start_pc", 77), ("last", 63), ("out_right", 0), ("in_right", 0),
                    ("jmppin", 0), ("poly", 0), ("in_pins", 0), ("tx_empty", 1), ("tx_rdata", 0), ("rx_full", 0),
                    ("rst_n", 0)):
        getattr(dut, name).value = v
    dut.instr.value = unknown

    async def clock(what, fetch):
        await FallingEdge(dut.clk)
        await Timer(1, "ns")
        assert val(dut.fetch) == fetch, f"{what}: fetch {val(dut.fetch)}, not {fetch}"
        strobes = [val(getattr(dut, s)) for s in ("out_we", "oe_we", "tx_pop", "rx_push", "rx_drop")]
        assert not any(strobes), f"{what}: strobes {strobes}"
        await RisingEdge(dut.clk)
        await Timer(1, "ns")
        assert val(dut.pc) == fetch and val(dut.stalled) == 0 and val(dut.crc) == 0, what

    for _ in range(3):
        await clock("in reset, clr and tick high", 0)
    await FallingEdge(dut.clk)
    dut.tick.value = 0
    dut.clr.value = 0
    await clock("in reset", 0)
    dut.rst_n.value = 1
    for _ in range(3):
        await clock("stopped after reset", 0)
    dut.clr.value = 1
    await clock("clr while stopped", 77)
    dut.clr.value = 0
    for _ in range(3):
        await clock("stopped after clr", 77)
    dut.instr.value = asm.assemble("SETP PIN 5, 1").words[0]      # the memory has read word 77
    await FallingEdge(dut.clk)
    dut.tick.value = 1
    await Timer(1, "ns")
    assert val(dut.fetch) == 78 and val(dut.out_we) == 1 << 5 and val(dut.out_wdata) & (1 << 5)
    await RisingEdge(dut.clk)
    await Timer(1, "ns")
    assert val(dut.pc) == 78
    dut.tick.value = 0


# ---- CRC of 32 bits (docs/isa-v1.md, "CRC of 32 bits"). The published
# values are the "check" entries of the CRC catalogue (reveng) for the
# message "123456789"; zlib works the Ethernet one out again.

import zlib  # noqa: E402

PUSH_CRC32 = """
    MOV ISR, CRCL
    PUSH
    MOV ISR, CRCH
    PUSH
    CRC SWAP
    MOV ISR, CRCL
    PUSH
    MOV ISR, CRCH
    PUSH
done: JMP done
"""

CRC32_OF_BYTES = CRC_OF_BYTES.replace(PUSH_CRC, PUSH_CRC32)


def pushed(h):
    return int.from_bytes(bytes(h.rx), "little")


def halves(poly):
    return {"POLY": poly & 0xFFFF, "POLYH": poly >> 16}


@cocotb.test()
async def crc32_lsb_first_is_ethernets(dut):
    """CRC-32/ISO-HDLC, the one of Ethernet and zlib: polynomial 0x04C11DB7,
    start all ones, least significant bit first, result inverted. Its check
    value is 0xCBF43926, so the register holds the inverse, 0x340BC6D9. The
    four bytes come out through CRCL, CRCH, CRC SWAP, CRCL, CRCH."""
    assert zlib.crc32(MESSAGE) == 0xCBF43926 and isa.crc_poly(0x04C11DB7, 32) == 0xEDB88320
    h = await run(dut, CRC32_OF_BYTES.format(load="ONES"), 270, tx=MESSAGE,
                  cfg={**halves(0xEDB88320), "SHIFT": isa.SHIFT_OUT_RIGHT})
    assert pushed(h) == 0xCBF43926 ^ 0xFFFFFFFF, f"{pushed(h):#010x}"


@cocotb.test()
async def crc32_msb_first(dut):
    """CRC-32/MPEG-2: the same polynomial, start all ones, most significant
    bit first, nothing inverted: 0x0376E6E7. The register holds it with its
    32 bits in reverse order."""
    h = await run(dut, CRC32_OF_BYTES.format(load="ONES"), 270, tx=MESSAGE,
                  cfg={**halves(0xEDB88320), "SHIFT": 0})
    assert pushed(h) == rev(0x0376E6E7, 32), f"{pushed(h):#010x}"


@cocotb.test()
async def crc32c_lsb_first(dut):
    """CRC-32/ISCSI (Castagnoli): polynomial 0x1EDC6F41, start all ones,
    least significant bit first, result inverted: 0xE3069283."""
    poly = isa.crc_poly(0x1EDC6F41, 32)
    assert poly == 0x82F63B78
    h = await run(dut, CRC32_OF_BYTES.format(load="ONES"), 270, tx=MESSAGE,
                  cfg={**halves(poly), "SHIFT": isa.SHIFT_OUT_RIGHT})
    assert pushed(h) == 0xE3069283 ^ 0xFFFFFFFF, f"{pushed(h):#010x}"


async def crc_can_fd(dut, width, poly, check):
    h = await run(dut, CRC32_OF_BYTES.format(load="ZEROS"), 270, tx=MESSAGE,
                  cfg={**halves(isa.crc_poly(poly, width)), "SHIFT": 0})
    assert pushed(h) == rev(check, width), f"{pushed(h):#010x}, not {rev(check, width):#010x}"


@cocotb.test()
async def crc17_of_can_fd(dut):
    """CRC-17/CAN-FD: polynomial 0x1685B, start 0, most significant bit
    first: 0x04F03. The first width that needs POLYH."""
    await crc_can_fd(dut, 17, 0x1685B, 0x04F03)


@cocotb.test()
async def crc21_of_can_fd(dut):
    """CRC-21/CAN-FD: polynomial 0x102899, start 0, most significant bit
    first: 0x0ED841."""
    await crc_can_fd(dut, 21, 0x102899, 0x0ED841)


@cocotb.test()
async def crc24_of_lte(dut):
    """CRC-24/LTE-A: polynomial 0x864CFB, start 0, most significant bit
    first: 0xCDE703."""
    await crc_can_fd(dut, 24, 0x864CFB, 0xCDE703)


@cocotb.test()
async def crc32_check_of_a_received_frame(dut):
    """The receiver's side of Ethernet's check: the message and after it the
    four bytes of its check sequence, least significant byte first, all
    through the register, leave 0xDEBB20E3 whatever the message was."""
    fcs = zlib.crc32(MESSAGE).to_bytes(4, "little")
    src = CRC32_OF_BYTES.format(load="ONES").replace("SET Y, 8", "SET Y, 12")
    h = await run(dut, src, 380, tx=MESSAGE + fcs, cfg={**halves(0xEDB88320), "SHIFT": isa.SHIFT_OUT_RIGHT})
    assert pushed(h) == 0xDEBB20E3, f"{pushed(h):#010x}"


@cocotb.test()
async def crc_ones_fills_the_width_up_to_32(dut):
    """ONES stops at the top bit of the 32-bit polynomial: 17, 21, 24, 31
    and 32 ones, 16 when only the lower half is set, none for 0. poly
    changes between the loads, as a host's writes would change it. The
    register is read by its name after every load."""
    polys = [1 << 16, 1 << 20 | 0x8000, 1 << 23 | 1, 1 << 30, 1 << 31, 0xFFFFFFFF, 0x8000, 0x00010000, 0]
    words = asm.assemble("CRC ONES\nCRC ZEROS\n" * len(polys)).words
    h = Harness(dut, words, cfg=halves(polys[0]), polys={2 * k: p for k, p in enumerate(polys) if k})
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for p in polys:
        await h.step()
        want = (1 << p.bit_length()) - 1
        assert val(dut.crc) == want, f"ONES with poly {p:#010x}: crc {val(dut.crc):#010x}, not {want:#010x}"
        await h.step()
        assert val(dut.crc) == 0


@cocotb.test()
async def crc_swap_changes_the_halves(dut):
    """A step, so that the halves differ, then SWAP: the halves change
    places and nothing else, a second SWAP puts them back, and bit 0 and the
    spare bits 6 to 2 of the word are not read when bit 1 is set. A step
    after a SWAP works on the swapped register. Each value is worked out
    here, not by the model."""
    poly = 0xEDB88320
    plan, crc = [(0x9081, 0xFFFFFFFF)], 0xFFFFFFFF          # CRC ONES
    for word in (0x9003, 0x9003, 0x9003, 0x9082, 0x9082, 0x9083, 0x9003, 0x9086, 0x90FE, 0x90FF, 0x9003, 0x9082):
        if word & 0x80:
            crc = (crc >> 16) | (crc & 0xFFFF) << 16
        else:                                               # CRC SHIFT: one place, a 0 into bit 31, no xor
            crc >>= 1
        plan.append((word, crc))
    assert len({c for _, c in plan}) >= 8
    h = Harness(dut, [w for w, _ in plan], cfg=halves(poly))
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    for w, want in plan:
        await h.step()
        assert val(dut.crc) == want, f"after word {w:#06x}: crc {val(dut.crc):#010x}, not {want:#010x}"


@cocotb.test()
async def crc_step_of_32_bits_by_hand(dut):
    """Six steps on the 32-bit register with the bit from the pin, each
    value worked out here: one place to the right, a 0 into bit 31, and the
    polynomial xored in when the bit out of bit 0 differs from the pin."""
    poly, crc, levels, want = 0xEDB88320, 0xFFFFFFFF, [0, 1, 1, 0, 1, 0], []
    for level in levels:
        f = (crc ^ level) & 1
        crc = (crc >> 1) ^ (poly if f else 0)
        want.append(crc)
    assert want[0] == 0x7FFFFFFF ^ poly and len(set(want)) == 6
    h = Harness(dut, asm.assemble("CRC ONES\n" + "CRC PIN\n" * 6).words, cfg={**halves(poly), "JMPPIN": 9},
                inputs=lambda cycle: levels[cycle - 1] << 9 if 1 <= cycle <= 6 else 0)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    await h.step()
    for k, value in enumerate(want):
        await h.step()
        assert val(dut.crc) == value, f"step {k}: crc {val(dut.crc):#010x}, not {value:#010x}"


@cocotb.test()
async def clr_and_reset_clear_all_32_bits_of_the_crc(dut):
    """ONES with Ethernet's polynomial sets all 32 bits. A clr clears every
    one of them, also in the clock of a CRC instruction, and so does a
    reset. The register is read by its name."""
    h = Harness(dut, asm.assemble("CRC ONES\nl: CRC SHIFT\nJMP l").words, cfg=halves(0xEDB88320))
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    await h.step()
    assert val(dut.crc) == 0xFFFFFFFF, f"crc {val(dut.crc):#010x} after ONES"
    await h.step(clr=True)                # in the clock CRC SHIFT would have executed
    assert val(dut.crc) == 0, f"crc {val(dut.crc):#010x} after a clr: all 32 bits are cleared"
    await h.step()
    assert val(dut.crc) == 0xFFFFFFFF
    await h.reset()
    assert val(dut.crc) == 0, f"crc {val(dut.crc):#010x} after a reset: all 32 bits are cleared"


# ---- WAIT with a limit: docs/isa-v1.md, "WAIT with a limit". What is expected is counted here from that text.

LIMITED = """
    {load}
    NOP                     ; the WAIT under test goes here
    SETP PIN 0, 1
    MOV ISR, X
    PUSH
done: JMP done
"""


async def limited(dut, n, t, pol=1, delay=0, tick_every=1, idx=4, junk=0, others=0, between=False):
    """LIMITED once from a reset: X = n, then a WAIT with LIMIT for input idx
    at level pol, with this delay and junk in bits 5:4. The input is there
    from look t of the WAIT on (the first look is 0), or never (None).
    `others` is what the other fifteen inputs show. With `between`, the input
    is there in every clock without a tick, where nothing looks. Checked in
    every clock: X, pc and stalled; at the end the clock in which pin 0 rose
    and the byte pushed, which is X after the wait."""
    stalls = n if t is None else min(n, t)
    words = asm.assemble(LIMITED.format(load="MOV X, ~NULL" if n == 255 else f"SET X, {n}")).words
    words[1] = isa.encode(isa.WAIT, delay, pol << 7 | isa.WAIT_LIMIT | junk << 4 | idx)

    def inputs(cycle):
        there = t is not None and cycle // tick_every >= 1 + t      # tick 0 loads X, the looks are ticks 1, 2, ...
        if between and cycle % tick_every != tick_every - 1:
            there = True
        return others & ~(1 << idx) | (pol if there else 1 - pol) << idx

    case = f"X = {n}, the input at look {t}, level {pol}, input {idx}, delay {delay}, a tick every {tick_every} clocks"
    h = Harness(dut, words, inputs=inputs, tick_every=tick_every)
    await h.reset()
    for cycle in range((6 + stalls + delay) * tick_every):
        await h.step()
        ticks = (cycle + 1) // tick_every                           # the ticks so far
        want = (0, 0, 0) if ticks == 0 else (n - min(stalls, ticks - 1), 1 if ticks <= 1 + stalls else 2, int(2 <= ticks <= 1 + stalls))
        if ticks <= 2 + stalls + delay:                             # up to the SETP: after it pc and X go on
            got = (val(dut.x), val(dut.pc), val(dut.stalled))
            assert got == want, f"{case}: after clock {cycle} X, pc, stalled are {got}, not {want}"
    setp = (2 + stalls + delay) * tick_every + tick_every - 1
    assert rises(h, 0) == [setp], f"{case}: pin 0 rose in clocks {rises(h, 0)}, not in {setp}"
    assert list(h.rx) == [n - stalls], f"{case}: X after the wait was {list(h.rx)}, not {n - stalls}"
    return h


@cocotb.test()
async def wait_limit_every_arrival(dut):
    """X from 0 to 5, both levels, the input there at every look up to two
    past the limit, and never: it stalls min(X, look) ticks, X is that much
    less afterwards, and with X = 0 it never stalls."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for pol in (0, 1):
        for n in (0, 1, 2, 5):
            for t in [*range(n + 3), None]:
                await limited(dut, n, t, pol)


@cocotb.test()
async def wait_limit_of_255(dut):
    """The longest limit: 255 ticks stalled, and the input one look before
    the end, at the last look and one after it."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for t in (None, 3, 254, 255, 256):
        await limited(dut, 255, t)


@cocotb.test()
async def wait_limit_counts_ticks_not_clocks(dut):
    """A tick every 3 and every 7 clocks. X holds between ticks, and an input
    that is there only between ticks ends nothing."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for tick_every in (3, 7):
        for t in (None, 2):
            await limited(dut, 4, t, tick_every=tick_every)
        await limited(dut, 4, None, tick_every=tick_every, between=True)
        await limited(dut, 4, 3, pol=0, tick_every=tick_every, between=True)


@cocotb.test()
async def wait_limit_pays_its_delay_whichever_way_it_ends(dut):
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for delay in (1, 5, 15):
        for t in (None, 0, 1, 3):
            await limited(dut, 3, t, delay=delay)
    await limited(dut, 3, None, delay=4, tick_every=2)
    await limited(dut, 0, None, delay=4)


@cocotb.test()
async def wait_limit_on_every_input(dut):
    """Each of the 16 inputs, both levels, while the other fifteen show the
    level waited for."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for idx in range(16):
        for pol in (0, 1):
            for t in (None, 1):
                await limited(dut, 3, t, pol=pol, idx=idx, others=0xFFFF if pol else 0)


@cocotb.test()
async def wait_limit_ignores_bits_5_and_4(dut):
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for junk in (1, 2, 3):
        for t in (None, 1):
            await limited(dut, 3, t, junk=junk)


@cocotb.test()
async def wait_without_limit_never_counts(dut):
    """Bit 6 = 0, with and without bits 5:4: it stalls for as long as the
    input is not there, X = 9 all the while and afterwards."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for junk in range(4):
        words = asm.assemble(LIMITED.format(load="SET X, 9")).words
        words[1] = isa.encode(isa.WAIT, 0, 0x80 | junk << 4 | 4)
        h = Harness(dut, words, inputs=lambda cycle: (cycle >= 300) << 4)
        await h.reset()
        for cycle in range(305):
            await h.step()
            if 1 <= cycle < 300:
                assert (val(dut.x), val(dut.pc), val(dut.stalled)) == (9, 1, 1), f"bits 5:4 = {junk}, clock {cycle}"
        assert rises(h, 0) == [301] and list(h.rx) == [9], f"bits 5:4 = {junk}: {rises(h, 0)}, {list(h.rx)}"


@cocotb.test()
async def wait_limit_changes_nothing_but_x(dut):
    """Y, ISR, OSR and the CRC register are loaded, then a WAIT with LIMIT
    runs out after 6 ticks. Afterwards each of them is pushed. No strobe in
    the ticks it stalls: the harness holds the pins and both queues to the
    model in every clock."""
    src = """
    PULL                    ; OSR = 0xA5
    SET Y, 55
    CRC ONES                ; the register: 0xFFFF with this POLY
    IN PIN 8, 8             ; ISR = 0x3C
    SET X, 6
    WAIT PIN 4, 1, LIMIT
    PUSH                    ; ISR
    MOV ISR, Y
    PUSH
    MOV ISR, OSR
    PUSH
    MOV ISR, CRCL
    PUSH
    MOV ISR, X
    PUSH
done: JMP done
"""
    h = await run(dut, src, 26, tx=[0xA5], cfg={"POLY": 0x8408}, inputs=lambda cycle: 0x3C << 8)
    assert list(h.rx) == [0x3C, 55, 0xA5, 0xFF, 0], [hex(b) for b in h.rx]
    assert val(dut.crc) == 0xFFFF


@cocotb.test()
async def wait_limit_at_the_last_word(dut):
    """LAST = 1 and word 1 is the WAIT. While it stalls the fetch address
    stays at 1. In the clock it completes, by the input or by the limit, the
    address is 0, and word 0 executes next."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for comes in (False, True):
        src = "SET X, 3\nWAIT PIN 4, 1, LIMIT\nSETP PIN 15, 1"
        h = Harness(dut, asm.assemble(src).words, cfg={"START": isa.start_value(0, 1)},
                    inputs=lambda cycle: (comes and cycle == 3) << 4)
        await h.reset()
        for _ in range(8):
            await h.step()
        stalls = 2 if comes else 3              # the SET at clock 0, the looks from clock 1 on
        assert h.fetches[:3 + stalls] == [1] * (1 + stalls) + [0, 1], f"the input {'comes' if comes else 'never comes'}: {h.fetches}"
        assert not bit(h.pins.out, 15)


@cocotb.test()
async def wait_limit_and_clr(dut):
    """A clr while it stalls, and a clr in the very clock the limit runs out:
    X is 0 afterwards and pc is at START. With X = 0 the WAIT at START then
    completes at once."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    words = asm.assemble("JMP 9\n" + "NOP\n" * 8 + "SET X, 5\nJMP 2").words        # word 2 is the WAIT, START = 2
    words[2] = isa.encode(isa.WAIT, 0, 0x80 | isa.WAIT_LIMIT | 4)
    words[3:8] = asm.assemble("MOV ISR, X\nPUSH\nSETP PIN 0, 1").words + [words[0]] * 2
    for at in (3, 5, 6):                        # SET at clock 1, the looks from clock 3 on, the limit runs out in clock 8
        h = Harness(dut, words, cfg={"START": 0})
        await h.reset()
        for cycle in range(2 + at):
            await h.step()
        assert (val(dut.pc), val(dut.x)) == (2, 6 - at), (at, val(dut.pc), val(dut.x))
        h.m.start = 2
        dut.start_pc.value = 2
        await h.step(clr=True)
        assert (val(dut.pc), val(dut.x), val(dut.stalled)) == (2, 0, 0), f"clr at clock {2 + at}"
        for _ in range(4):
            await h.step()
        assert list(h.rx) == [0] and rises(h, 0) == [2 + at + 4], (at, list(h.rx), rises(h, 0))


@cocotb.test()
async def wait_limit_does_not_count_in_a_delay(dut):
    """SET X, 6 [4]: in the four ticks of that delay the WAIT has not begun
    and X stays 6. Then it counts."""
    words = asm.assemble("SET X, 6 [4]\nWAIT PIN 4, 1, LIMIT\nSETP PIN 0, 1\ndone: JMP done").words
    h = Harness(dut, words)
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    await h.reset()
    seen = []
    for _ in range(14):
        await h.step()
        seen.append(val(dut.x))
    assert seen == [6] * 5 + [5, 4, 3, 2, 1, 0, 0, 0, 0], seen
    assert rises(h, 0) == [12]


@cocotb.test()
async def push_and_pull_that_stall_with_bit_6_set_do_not_count(dut):
    """Bits 6:0 of PUSH and PULL are ignored. A blocking PULL on an empty
    queue and a blocking PUSH on a full one stall with bit 6 set, and X is
    33 all the while and afterwards."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for op, tx, rx in ((isa.PULL, [], []), (isa.PUSH, [1], list(range(isa.FIFO_DEPTH)))):
        words = asm.assemble("SET X, 33\nNOP\nMOV ISR, X\nPUSH NOBLOCK\nSETP PIN 0, 1\ndone: JMP done").words
        words[1] = isa.encode(op, 0, 0x80 | isa.WAIT_LIMIT | 9)
        h = Harness(dut, words, tx=tx, rx=rx)
        await h.reset()
        for cycle in range(40):
            await h.step()
            assert (val(dut.x), val(dut.pc), val(dut.stalled)) == (33, 1, int(cycle >= 1)), f"op {op}, clock {cycle}"
        if op == isa.PULL:
            h.tx.append(7)
            h.m.tx.append(7)
        else:
            h.rx.clear()
            h.m.rx.clear()
        for _ in range(5):
            await h.step()
        assert val(dut.x) == 33 and rises(h, 0) == [43], f"op {op}: X {val(dut.x)}, pin 0 rose at {rises(h, 0)}"
        assert h.rx[-1] == 33


# ---- RECV, SEND and CRCB: docs/isa-v1.md, "Line unit". The bench plays the unit with the model's (Harness, line=True),
# and what is expected of the engine is counted here from that text. Written by Claude; see docs/ai-use.md.

SETUP_DATA = usb.data("DATA0", [0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x12, 0x00])
LINE_RECORD = """
.cfg SHIFT 3
loop: RECV end
      PUSH NOBLOCK
      JMP loop
end:  SETP PIN 0, 1
      SETP PIN 0, 0
      JMP loop
"""


def line_inputs(packets, per=4.0):
    """inputs for a Harness: these packets on pins 8 and 9, idle after them."""
    dp, dn = usbline.wave(packets, per)
    return lambda cycle: (dp[cycle] << 8 | dn[cycle] << 9) if cycle < len(dp) else 1 << 8


async def lined(dut, words, **kw):
    """A Harness with the unit, after its reset. The test has started the clock."""
    h = Harness(dut, asm.assemble(words).words if isinstance(words, str) else words, line=True, **kw)
    await h.reset()
    return h


async def steps(h, n):
    for _ in range(n):
        await h.step()


def crc_bits(crc, poly, byte, order):
    for k in order:
        crc = isa.crc_step(crc, poly, byte >> k & 1)
    return crc


@cocotb.test()
async def recv_gives_the_bytes_of_a_packet_and_jumps_at_its_end(dut):
    """A data packet and an ACK on the line: every byte from the PID on is
    pushed, and each end is one pulse on pin 0."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    packets = [SETUP_DATA, usb.handshake("ACK")]
    for tick_every in (1, 2):
        h = await lined(dut, LINE_RECORD, inputs=line_inputs(packets), tick_every=tick_every,
                        cfg={"SHIFT": 3})
        await steps(h, 560)
        assert list(h.rx) == SETUP_DATA[1:] + usb.handshake("ACK")[1:], bytes(h.rx).hex(" ")
        assert rising_edges([bit(o, 0) for o in h.trace]) == 2
        assert not h.line.waits and not h.line.ended


@cocotb.test()
async def recv_stalls_until_a_byte_or_an_end(dut):
    """Nothing waits: STALLED, PC holds, also over many ticks. Then a byte:
    ISR, PC + 1, and the delay of the word after that."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for tick_every in (1, 3):
        h = await lined(dut, "RECV 9 [2]\nPUSH\nSETP PIN 0, 1\nstop: JMP stop", tick_every=tick_every)
        await steps(h, 40)
        assert (val(dut.pc), val(dut.stalled)) == (0, 1)
        h.line.byte, h.line.waits = 0x99, True
        await steps(h, tick_every)
        assert (val(dut.pc), val(dut.stalled), h.line.waits) == (1, 0, False)
        await steps(h, 2 * tick_every)
        assert val(dut.pc) == 1 and not h.rx, "the PUSH came before RECV's delay of two ticks was over"
        await steps(h, 2 * tick_every)
        assert list(h.rx) == [0x99] and bit(h.pins.out, 0) == 1


@cocotb.test()
async def recv_at_the_end_of_a_packet_is_a_jump_to_any_word(dut):
    """The 8-bit target, not a page's five bits. ISR and X are as they were,
    and the delay is paid after the jump."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for target in (0, 5, 31, 32, 200, 255):
        words = [isa.encode(isa.SET, 0, 5), isa.encode(isa.RECV, 3, target)] + [isa.encode(isa.SET, 0, 0x80 | 9)] * 254
        h = await lined(dut, words, cfg={"START": isa.start_value(0, 255)})
        h.line.ended = True
        await steps(h, 2)
        assert (val(dut.pc), h.line.ended, h.m.x, h.m.isr) == (target, False, 5, 0), f"target {target}: pc {val(dut.pc)}"
        await steps(h, 3)
        assert val(dut.pc) == target, f"target {target}: the word there executed inside RECV's delay"
        await steps(h, 1)
        assert val(dut.pc) == (target + 1) % 256


@cocotb.test()
async def recv_at_the_last_word(dut):
    """With a byte PC goes to word 0, by the rule of the last word. At the
    end of a packet the jump goes first."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for ended, want in ((False, 0), (True, 77)):
        words = [isa.encode(isa.SET, 0, 1)] * 9 + [isa.encode(isa.RECV, 0, 77)]
        h = await lined(dut, words, cfg={"START": isa.start_value(9, 9)})
        h.line.byte, h.line.waits, h.line.ended = 0x31, not ended, ended
        await steps(h, 1)
        assert val(dut.pc) == want, f"pc {val(dut.pc)} after a RECV at the last word with {'an end' if ended else 'a byte'}"


@cocotb.test()
async def recv_takes_the_byte_before_the_end(dut):
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    h = await lined(dut, "RECV e\nPUSH\nRECV e\nSETP PIN 1, 1\ne: SETP PIN 0, 1\nstop: JMP stop")
    h.line.byte, h.line.waits, h.line.ended = 0xD2, True, True
    await steps(h, 1)
    assert (h.line.waits, h.line.ended) == (False, True)
    await steps(h, 4)
    assert list(h.rx) == [0xD2] and h.pins.out == 1 and not h.line.ended


@cocotb.test()
async def recv_and_send_without_the_unit(dut):
    """The four inputs at 0, as engines 1 to 3 have them: SEND completes at
    once, three in a row in three ticks, and RECV stalls for good."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    h = Harness(dut, asm.assemble("PULL\nSEND\nSEND [1]\nSEND\nSETP PIN 0, 1\nRECV 0\nSETP PIN 1, 1").words, tx=[0x5A])
    await h.reset()
    await steps(h, 60)
    assert (val(dut.pc), val(dut.stalled), h.pins.out) == (5, 1, 1)
    assert bit(h.trace[4], 0) == 0 and bit(h.trace[5], 0) == 1


@cocotb.test()
async def send_gives_osr_to_the_unit_and_stalls_while_a_byte_is_held(dut):
    """Three bytes at four clocks a bit. The first SEND is at cycle 1 and the
    unit takes its byte at the next edge, so the second, at cycle 3, does not
    stall. The third waits for the first byte's eight bits: the unit starts
    at cycle 2, idles for one bit and sends eight, 36 clocks, and the engine
    sees the register free in the cycle after. OSR is as it was, the
    argument is ignored, and the line carries the three bytes as one packet."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    words = asm.assemble("PULL\nSEND\nPULL\nSEND\nPULL\nSEND\nMOV ISR, OSR\nPUSH\nstop: JMP stop").words
    words[3] |= 0xFF
    h = await lined(dut, words, tx=[0x80, 0xC3, 0x55], cfg={"SHIFT": 3})
    await steps(h, 160)
    assert h.sends == [(1, 0x80), (3, 0xC3), (2 + 36 + 1, 0x55)], h.sends
    assert list(h.rx) == [0x55]
    got = usbline.read([w[0] for w in h.wire], [w[1] for w in h.wire], 4.0)
    assert [g[0] for g in got] == [[0x80, 0xC3, 0x55]], got


@cocotb.test()
async def a_clr_in_the_clock_of_a_recv_or_a_send_leaves_the_unit_alone(dut):
    """The three strobes are 0 in a clock with clr, as in a clock without a
    tick or inside a delay (the bench checks that in every clock). The unit
    keeps what it has."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    h = await lined(dut, "RECV 0\nstop: JMP stop")
    h.line.byte, h.line.waits, h.line.ended = 0x11, True, True
    await h.step(clr=True)
    assert (h.line.waits, h.line.ended, val(dut.pc)) == (True, True, 0)
    await steps(h, 1)
    assert (h.line.waits, h.line.ended, val(dut.pc)) == (False, True, 1)
    h = await lined(dut, "PULL\nSEND\nstop: JMP stop", tx=[0x77], tick_every=2)
    await steps(h, 3)
    await h.step(clr=True)                # the tick of the SEND
    await steps(h, 1)
    assert not h.sends and not h.line.held and not h.line.sending()


@cocotb.test()
async def crcb_is_eight_steps_of_the_crc_in_the_order_shift_gives(dut):
    """Against eight steps of the rule of "CRC register" for CRCs of 5, 16
    and 32 bits: bit 0 first when the SHIFT bit of that register is 1, else
    bit 7. Bit 0 of the argument picks the register, the other bits are
    ignored, and OSR and ISR are as they were."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for source, flag in (("OSR", isa.SHIFT_OUT_RIGHT), ("ISR", isa.SHIFT_IN_RIGHT)):
        for shift in range(4):
            order = range(8) if shift & flag else range(7, -1, -1)
            for n, poly in enumerate((0x14, 0xA001, 0xEDB88320)):
                for byte, junk in ((0x01, 0), (0x80, 0xFE), (0xB7, 0x54), (0x5C + n, 0x02)):
                    words = asm.assemble(f"CRC ONES\nPULL\nMOV ISR, ~OSR\nCRCB {source}\nMOV X, ISR\nstop: JMP stop").words
                    words[3] |= junk
                    h = await lined(dut, words, tx=[byte if source == "OSR" else byte ^ 0xFF], cfg={"SHIFT": shift, **halves(poly)})
                    await steps(h, 13)
                    want = crc_bits(isa.crc_ones(poly), poly, byte, order)
                    assert val(dut.crc) == want, \
                        f"CRCB {source} of {byte:#04x}, SHIFT {shift}, poly {poly:#x}: crc {val(dut.crc):#x}, by the rule {want:#x}"
                    assert (h.m.osr, h.m.x) == ((byte, byte ^ 0xFF) if source == "OSR" else (byte ^ 0xFF, byte))


@cocotb.test()
async def crcb_takes_eight_ticks_then_its_delay_and_never_stalls(dut):
    """Pin 0 goes up in the tick before the CRCB and down in the tick after
    it: high for 1 + 8 + delay ticks at any divider. STALLED is 0 in every
    clock, and PC holds for the eight ticks."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for tick_every, delay in ((1, 0), (1, 3), (3, 0), (4, 15)):
        h = await lined(dut, f"SETP PIN 0, 1\nCRCB OSR [{delay}]\nSETP PIN 0, 0\nstop: JMP stop", tick_every=tick_every)
        high = 0
        for _ in range(40 * tick_every):
            await h.step()
            high += bit(h.pins.out, 0)
            assert val(dut.stalled) == 0
        assert high == (1 + 8 + delay) * tick_every, f"divider {tick_every}, delay {delay}: pin 0 was high for {high} clocks"


@cocotb.test()
async def crcb_after_a_clr_begins_with_the_first_bit(dut):
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    poly, byte = 0xA001, 0xB7
    for k in range(1, 8):
        h = await lined(dut, "CRC ONES\nPULL\nCRCB OSR\nstop: JMP stop", tx=[byte], cfg={"SHIFT": 3, "POLY": poly})
        await steps(h, 2 + k)             # k of the eight bits are in
        await h.step(clr=True)
        assert val(dut.crc) == 0
        h.tx.append(byte)
        h.m.tx.append(byte)
        await steps(h, 12)
        assert (val(dut.pc), val(dut.crc)) == (3, crc_bits(0xFFFF, poly, byte, range(8))), f"clr after {k} bits"


@cocotb.test()
async def a_crcb_at_the_first_word_after_a_clr_takes_eight_ticks_again(dut):
    """CLR sets the bit number to 0 by itself: the program begins with a
    CRCB, so no other instruction completes between the CLR and the CRCB
    after it. CRC and OSR are both 0 after a CLR, so the register shows
    nothing: the tick at which the CRCB completes is what tells."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    for k in range(1, 8):
        h = await lined(dut, "CRCB OSR\nstop: JMP stop", cfg={"SHIFT": 3, "POLY": 0xA001})
        await steps(h, k)                 # k of the eight bits are in
        assert val(dut.pc) == 0
        await h.step(clr=True)
        await steps(h, 7)
        assert val(dut.pc) == 0, f"clr after {k} bits: the CRCB after it completed before its eighth tick"
        await h.step()
        assert val(dut.pc) == 1, f"clr after {k} bits: the CRCB after it did not complete at its eighth tick"


@cocotb.test()
async def the_word_changed_under_a_crcb(dut):
    """A tick every fourth clock, and the word at PC is written between two
    ticks, after three bits of OSR. A CRCB of the other register goes on
    with bit 3 of that one. A PULL that stalls leaves the count, and the
    CRCB put back goes on with bit 3. Any instruction that completes ends
    it: the CRCB after it begins with bit 0."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    poly, osr, isr = 0xA001, 0x5C, 0xE1
    part = crc_bits(0xFFFF, poly, osr, range(3))

    async def begun():
        h = await lined(dut, "CRC ONES\nPULL\nPULL\nMOV ISR, OSR\nPULL\nCRCB OSR\nCRCB ISR\nstop: JMP stop",
                        tx=[0, isr, osr], cfg={"SHIFT": 3, "POLY": poly}, tick_every=4)
        await steps(h, 4 * (5 + 3))
        assert (val(dut.pc), val(dut.crc)) == (5, part)
        return h

    def put(h, word):
        h.mem[5] = h.m.mem[5] = word

    h = await begun()
    put(h, isa.encode(isa.CRCB, 0, 1))
    await steps(h, 4 * 5)
    assert (val(dut.pc), val(dut.crc)) == (6, crc_bits(part, poly, isr, range(3, 8)))
    h = await begun()
    put(h, asm.assemble("PULL").words[0])  # it blocks, and the FIFO is empty
    await steps(h, 4 * 6)
    assert (val(dut.pc), val(dut.stalled), val(dut.crc)) == (5, 1, part)
    put(h, isa.encode(isa.CRCB, 0, 0))
    await steps(h, 4 * 5)
    assert (val(dut.pc), val(dut.crc)) == (6, crc_bits(part, poly, osr, range(3, 8)))
    h = await begun()
    put(h, isa.encode(isa.SET, 0, 9))
    await steps(h, 4 * 9)
    assert (val(dut.pc), h.m.x, val(dut.crc)) == (7, 9, crc_bits(part, poly, isr, range(8)))


@cocotb.test()
async def crcb_reads_poly_and_shift_at_every_tick(dut):
    """SHIFT is written after four bits: the other four come from the other
    end. POLY is written after four bits: the other four use the new one."""
    cocotb.start_soon(Clock(dut.clk, 20, "ns").start())
    byte, poly, other = 0x1D, 0xA001, 0x8408
    h = await lined(dut, "CRC ONES\nPULL\nCRCB OSR\nstop: JMP stop", tx=[byte], cfg={"SHIFT": 3, "POLY": poly})
    await steps(h, 2 + 4)
    dut.out_right.value = 0
    h.m.out_right = False
    await steps(h, 5)
    assert val(dut.crc) == crc_bits(crc_bits(0xFFFF, poly, byte, range(4)), poly, byte, (3, 2, 1, 0))
    h = await lined(dut, "CRC ONES\nPULL\nCRCB OSR\nstop: JMP stop", tx=[byte], cfg={"SHIFT": 3, "POLY": poly},
                    polys={6: other})
    await steps(h, 2 + 4 + 5)
    assert val(dut.crc) == crc_bits(crc_bits(0xFFFF, poly, byte, range(4)), other, byte, range(4, 8))
