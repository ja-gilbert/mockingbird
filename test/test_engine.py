"""Engine unit tests: drive src/engine.v directly with the reference model as
the oracle, comparing pc, stall, pins, FIFO traffic and the CRC register after
every clock.

Run from test/:   make UNIT=engine
"""
import sys
from collections import deque
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mockingbird import asm, isa, model  # noqa: E402


def val(sig):
    v = sig.value
    assert v.is_resolvable, f"{sig._name} is {v} (X/Z)"
    return int(v)


class Harness:
    """Plays the top level around the engine: program memory, FIFOs, divider
    and pin file. Steps a model Engine alongside and compares every clock.
    polys maps a clock to a new value of the poly port from that clock on. The
    CRC register is compared by its name in src/engine.v, crc: it is the one
    register here that a program cannot show on a pin in the same clock."""

    def __init__(self, dut, words, tx=(), rx=(), cfg=None, inputs=None, tick_every=1, polys=None):
        self.dut = dut
        self.mem = (list(words) + [0] * isa.DEPTH)[:isa.DEPTH]
        self.tx, self.rx = deque(tx), deque(rx)
        self.pins = model.Pins()
        self.inputs = inputs or (lambda cycle: 0)
        self.tick_every = tick_every
        self.polys = polys or {}
        self.divcnt = 0
        self.trace = []
        self.drops = 0
        self.cycle = 0
        self.mpins = model.Pins()
        self.m = model.Engine(self.mpins)
        self.m.mem = list(self.mem)
        for name, v in (cfg or {}).items():
            self.m.host_cfg(isa.CFG[name], v)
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
        d.out_right.value = int(self.m.out_right)
        d.in_right.value = int(self.m.in_right)
        d.jmppin.value = self.m.jmppin
        d.poly.value = self.m.poly
        d.instr.value = 0
        d.in_pins.value = 0
        d.tx_empty.value = 1
        d.tx_rdata.value = 0
        d.rx_full.value = 0
        d.rst_n.value = 0
        await RisingEdge(d.clk)
        await RisingEdge(d.clk)
        d.rst_n.value = 1
        await RisingEdge(d.clk)
        if self.m.start:                  # reset leaves pc = 0; clr loads start_pc
            await self.step(clr=True)

    async def step(self, clr=False):
        d, m = self.dut, self.m
        await FallingEdge(d.clk)
        inp = self.inputs(self.cycle)
        if self.cycle in self.polys:
            m.poly = self.polys[self.cycle]
            d.poly.value = m.poly
        tick = self.divcnt == self.tick_every - 1
        d.tick.value = int(tick)
        d.clr.value = int(clr)
        d.instr.value = self.mem[val(d.pc)]
        d.in_pins.value = inp
        d.tx_empty.value = int(not self.tx)
        d.tx_rdata.value = self.tx[0] if self.tx else 0
        d.rx_full.value = int(len(self.rx) >= isa.FIFO_DEPTH)
        await Timer(1, "ns")
        strobes = (val(d.out_we), val(d.oe_we), val(d.tx_pop), val(d.rx_push), val(d.rx_drop))
        if not tick or clr or m.delay:
            assert strobes == (0, 0, 0, 0, 0), \
                f"cycle {self.cycle}: strobes {strobes} while not executing"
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
        await RisingEdge(d.clk)
        await Timer(1, "ns")              # let this edge's register updates land before comparing
        if clr:
            m.clr()
            self.tx.clear()
            self.rx.clear()
        else:
            m.clock(inp)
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
        assert val(d.crc) == m.crc, f"cycle {c}: crc {val(d.crc):#06x} != model {m.crc:#06x}"


async def run(dut, src, cycles, **kw):
    words = asm.assemble(src).words if isinstance(src, str) else src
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
    .word 0xA200        ; opcode 10, delay 2
    .word 0xB080        ; opcodes 11 to 15, with the arguments of CRC ZEROS,
    .word 0xC081        ; CRC ONES, CRC OSR, CRC SHIFT and all ones
    .word 0xD000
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
    assert len(prog.words) == isa.DEPTH == 64 and prog.labels == {"body": 35, "test": 37}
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
    """Bits 6 to 2 of arg with a source and bits 6 to 1 with a load are not
    read: every word here does what its plain form does. OSR and ISR are 0
    after reset, the pin is always the opposite of bit 0 of the register, so
    that PIN never looks like SHIFT, and the register is checked after every
    word against the next value worked out here."""
    poly, plan = 0x8408, []
    for spare in (1, 2, 4, 8, 16, 32, 63):
        plan += [(0x9080, 0), (0x9081 | spare << 1, 0xFFFF)]        # CRC ZEROS, then CRC ONES with spare bits
    for spare in (1, 2, 4, 8, 16, 32, 63):
        plan += [(0x9081, 0xFFFF), (0x9080 | spare << 1, 0)]        # CRC ONES, then CRC ZEROS with spare bits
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
