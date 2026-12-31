"""The CRC register at 32 bits: POLYH, CRC SWAP and CRCs wider than 16 bits
(docs/isa-v1.md, "CRC of 32 bits"), in the model, against the published check
values of thirteen standard CRCs of 17 to 32 bits. Written by Claude; see
docs/ai-use.md.

Each row of WIDE is one entry of the CRC catalogue of Greg Cook
(reveng.sourceforge.io/crc-catalogue), as in tests/test_crc.py. The rows
were compared with the tables of the Python package crccheck 1.3.1 on
2026-12-29, and the Ethernet check sequence is also worked out by zlib here.
The programs are those of tests/test_crc.py with a longer tail: the host
pops CRCL and CRCH, the program swaps the halves, and the host pops CRCL and
CRCH again."""
import zlib

import pytest

from mockingbird import asm, isa, model
from test_crc import CLK, DATA, FROM_ISR, FROM_OSR, FROM_PIN, MESSAGE, TX, engine, line_bits, usual_crc, word

# name: (width, polynomial, start, least significant bit first, xor at the end, check value)
WIDE = {
    "CRC-32/ISO-HDLC":    (32, 0x04C11DB7, 0xFFFFFFFF, True,  0xFFFFFFFF, 0xCBF43926),    # Ethernet, zip, PNG
    "CRC-32/JAMCRC":      (32, 0x04C11DB7, 0xFFFFFFFF, True,  0x00000000, 0x340BC6D9),
    "CRC-32/ISCSI":       (32, 0x1EDC6F41, 0xFFFFFFFF, True,  0xFFFFFFFF, 0xE3069283),    # CRC-32C
    "CRC-32/BZIP2":       (32, 0x04C11DB7, 0xFFFFFFFF, False, 0xFFFFFFFF, 0xFC891918),
    "CRC-32/MPEG-2":      (32, 0x04C11DB7, 0xFFFFFFFF, False, 0x00000000, 0x0376E6E7),
    "CRC-32/CKSUM":       (32, 0x04C11DB7, 0x00000000, False, 0xFFFFFFFF, 0x765E7680),
    "CRC-32/XFER":        (32, 0x000000AF, 0x00000000, False, 0x00000000, 0xBD0BE338),
    "CRC-31/PHILIPS":     (31, 0x04C11DB7, 0x7FFFFFFF, False, 0x7FFFFFFF, 0x0CE9E46C),
    "CRC-30/CDMA":        (30, 0x2030B9C7, 0x3FFFFFFF, False, 0x3FFFFFFF, 0x04C34ABF),
    "CRC-24/INTERLAKEN":  (24, 0x328B63,   0xFFFFFF,   False, 0xFFFFFF,   0xB4F3E6),
    "CRC-24/LTE-A":       (24, 0x864CFB,   0x000000,   False, 0x000000,   0xCDE703),
    "CRC-21/CAN-FD":      (21, 0x102899,   0x000000,   False, 0x000000,   0x0ED841),
    "CRC-17/CAN-FD":      (17, 0x1685B,    0x00000,    False, 0x00000,    0x04F03),
}


def halves(poly, width):
    """-> (POLY, POLYH) for a polynomial as it is usually written."""
    reg = isa.crc_poly(poly, width)
    return reg & 0xFFFF, reg >> 16


def head(name):
    width, poly, start, lsb_first, _, _ = WIDE[name]
    assert start in (0, (1 << width) - 1), "the register loads zeros or ones"
    low, high = halves(poly, width)
    return (f".cfg POLY {low:#x}\n.cfg POLYH {high:#x}\n"
            f".cfg SHIFT {isa.SHIFT_OUT_RIGHT if lsb_first else 0}\n"
            f".cfg JMPPIN {DATA}\n"
            f".pin CLK {CLK}\n.pin DATA {DATA}\n.pin TX {TX}\n"
            f"    CRC {'ONES' if start else 'ZEROS'}\n")


TAIL = """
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


def popped(e):
    """The four bytes the tail pushed, as the 32-bit register."""
    got = [e.pop() for _ in range(4)]
    assert None not in got and e.pop() is None, f"the program pushed {got}"
    return got[0] | got[1] << 8 | got[2] << 16 | got[3] << 24


def catalogue_value(name, register):
    width, _, _, lsb_first, xor_end, _ = WIDE[name]
    if not lsb_first:
        register = int(f"{register:0{width}b}"[::-1], 2)
    return register ^ xor_end


def run(text, bits=(), clocks=5000):
    chip = model.Chip()
    chip.load(asm.assemble(text))
    chip.start()
    e, bits, last = chip.engines[0], list(bits), 0
    for _ in range(clocks):
        chip.clock(1)
        clk = (chip.pins.out >> CLK) & 1
        if clk and not last and bits:
            chip.set_input(DATA, bits.pop(0))
        last = clk
    assert not bits, f"{len(bits)} bits were never asked for"
    return popped(e)


# ---- the catalogue

def test_the_two_halves_of_a_polynomial():
    assert isa.CRC_WIDTH == 32 and isa.CFG2 == {"POLYH": 0} and isa.CMD_CFG2 == 6
    assert isa.crc_poly(0x04C11DB7, 32) == 0xEDB88320 and halves(0x04C11DB7, 32) == (0x8320, 0xEDB8)
    assert halves(0x1685B, 17) == (0xB42D, 0x0001)      # CAN FD's 17 bits: one bit in POLYH
    assert halves(0x8005, 16) == (0xA001, 0)            # 16 bits and less: POLYH stays 0
    assert isa.crc_ones(0xEDB88320) == 0xFFFFFFFF and isa.crc_ones(0x1B42D) == 0x1FFFF


@pytest.mark.parametrize("name", WIDE)
def test_the_table_agrees_with_a_crc_as_the_books_write_it(name):
    width, poly, start, lsb_first, xor_end, check = WIDE[name]
    got = usual_crc(line_bits(MESSAGE, lsb_first), poly, width, start)
    if lsb_first:
        got = int(f"{got:0{width}b}"[::-1], 2)
    assert got ^ xor_end == check


@pytest.mark.parametrize("name", WIDE)
def test_crc_of_bytes_the_host_pushed(name):
    width, _, _, _, _, check = WIDE[name]
    chip = model.Chip()
    chip.load(asm.assemble(head(name) + FROM_OSR + TAIL))
    chip.start()
    e = chip.engines[0]
    for byte in MESSAGE:
        assert e.push(byte)
    chip.clock(1000)
    register = popped(e)
    assert register >> width == 0, f"{register:#010x} has bits above the width {width}"
    assert catalogue_value(name, register) == check, f"{name}: {catalogue_value(name, register):#x}, not {check:#x}"


@pytest.mark.parametrize("source", ["ISR", "PIN"])
@pytest.mark.parametrize("name", WIDE)
def test_crc_of_bits_read_from_a_pin(name, source):
    width, _, _, lsb_first, _, check = WIDE[name]
    text = head(name) + (FROM_ISR if source == "ISR" else FROM_PIN) + TAIL
    if source == "ISR" and lsb_first:
        both = isa.SHIFT_OUT_RIGHT | isa.SHIFT_IN_RIGHT
        text = text.replace(f".cfg SHIFT {isa.SHIFT_OUT_RIGHT}", f".cfg SHIFT {both}")
    register = run(text, line_bits(MESSAGE, lsb_first))
    assert catalogue_value(name, register) == check, f"{name}: {catalogue_value(name, register):#x}, not {check:#x}"


@pytest.mark.parametrize("name", WIDE)
def test_a_message_with_its_crc_leaves_the_fixed_remainder(name):
    width, poly, _, lsb_first, xor_end, check = WIDE[name]
    sent = check if lsb_first else int(f"{check:0{width}b}"[::-1], 2)      # first bit to send in bit 0
    crc_bits = [(sent >> i) & 1 for i in range(width)]
    text = head(name) + FROM_PIN.replace("SET X, 71", f"SET X, {72 + width - 1}") + TAIL
    register = run(text, line_bits(MESSAGE, lsb_first) + crc_bits)
    remainder = 0
    for _ in range(width):
        remainder = isa.crc_step(remainder, isa.crc_poly(poly, width), 1 if xor_end else 0)
    assert register == remainder, f"{name}: {register:#010x}, not {remainder:#010x}"
    if name == "CRC-32/ISO-HDLC":
        assert register == 0xDEBB20E3       # the catalogue's residue 0xC704DD7B with the first bit in bit 0
    if not xor_end:
        assert register == 0


def test_the_ethernet_check_sequence_of_a_frame_behind_its_data():
    """The sender of docs/isa-v1.md at 32 bits: data through CRC OSR and out,
    then the register by MOV, OUT and CRC SHIFT, inverted, four bytes. On the
    pin is the frame with the check sequence zlib gives it, least significant
    bit of every byte first, as IEEE 802.3 sends it."""
    frame = bytes(range(0x10, 0x10 + 14)) + b"mockingbird at 10 megabits, a frame of 60 bytes." [:46]
    assert len(frame) == 60
    text = head("CRC-32/ISO-HDLC") + f"""
    SET Y, {len(frame) - 1}
byte: PULL
    SET X, 7
bit: CRC OSR
    OUT PIN TX, 1
    JMP X--, bit
    JMP Y--, byte
    SET Y, 3
crc: MOV OSR, ~CRCL
    SET X, 7
cbit: CRC SHIFT
    OUT PIN TX, 1
    JMP X--, cbit
    JMP Y--, crc
done: JMP done
"""
    chip = model.Chip()
    chip.load(asm.assemble(text))
    chip.start()
    e, seen, todo = chip.engines[0], [], list(frame)
    execute = e._exec

    def watched(w, inp):
        done = execute(w, inp)
        if done and isa.decode(w)[0] == isa.OUT:
            seen.append((chip.pins.out >> TX) & 1)
        return done
    e._exec = watched
    for _ in range(4000):
        if todo and e.push(todo[0]):
            todo.pop(0)
        chip.clock(1)
    want = line_bits(frame + zlib.crc32(frame).to_bytes(4, "little"), True)
    assert len(seen) == len(want) == 8 * 64
    assert seen[:480] == want[:480], "the data bits"
    assert seen[480:] == want[480:], f"the check sequence {seen[480:]}, not {want[480:]}"


# ---- POLYH

def test_polyh_is_0_after_reset_and_a_16_bit_crc_knows_nothing_of_it():
    e = model.Chip().engines[0]
    assert e.poly == 0
    e.host_cfg(isa.CFG["POLY"], 0xA001)
    assert e.poly == 0xA001


def test_a_write_to_poly_clears_polyh_and_a_write_to_polyh_keeps_poly():
    e = model.Chip().engines[0]
    e.host_cfg(isa.CFG["POLY"], 0x8320)
    e.host_cfg2(isa.CFG2["POLYH"], 0xEDB8)
    assert e.poly == 0xEDB88320
    e.host_cfg2(isa.CFG2["POLYH"], 0x0001)
    assert e.poly == 0x00018320
    e.host_cfg(isa.CFG["POLY"], 0xA001)         # a host that knows only POLY gets a CRC of at most 16 bits
    assert e.poly == 0x0000A001


def test_clr_keeps_both_halves():
    e = engine([word("CRC ONES"), word("JMP 1")], POLY=0x8320)
    e.host_cfg2(isa.CFG2["POLYH"], 0xEDB8)
    e.clock(0)
    assert e.crc == 0xFFFFFFFF
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    assert (e.crc, e.poly) == (0, 0xEDB88320)


@pytest.mark.parametrize("reg", range(1, 8))
def test_the_other_registers_of_the_second_bank_are_reserved(reg):
    e = engine([word("CRC ONES")], POLY=0x4CD1, START=9, SHIFT=3, JMPPIN=5, CLKDIV=7, LINK=5)
    before = dict(vars(e), tx=list(e.tx), rx=list(e.rx), mem=list(e.mem))
    e.host_cfg2(reg, 0xFFFF)
    assert dict(vars(e), tx=list(e.tx), rx=list(e.rx), mem=list(e.mem)) == before


@pytest.mark.parametrize("top", range(16, 32))
def test_ones_fills_up_to_the_top_bit_of_the_32_bit_poly(top):
    e = engine([word("CRC ONES")], POLY=0x0001)
    e.host_cfg2(isa.CFG2["POLYH"], 1 << (top - 16))
    e.crc = 0x12345678
    e.clock(0)
    assert e.crc == (1 << (top + 1)) - 1


def test_a_step_at_32_bits_bit_for_bit():
    """The rule of "CRC register" on a register of 32 bits: shift right, a 0
    comes in at bit 31, and POLY is xored on when CRC[0] differs from the bit."""
    e = engine([word("CRC OSR"), word("CRC OSR"), word("CRC SHIFT")], POLY=0x8320, SHIFT=isa.SHIFT_OUT_RIGHT)
    e.host_cfg2(isa.CFG2["POLYH"], 0xEDB8)
    e.crc, e.osr = 0x80000001, 0x00
    e.clock(0)
    assert e.crc == 0x40000000 ^ 0xEDB88320     # bit 0 was 1 and the data bit 0: they differ
    e.crc, e.osr = 0x80000001, 0x01
    e.clock(0)
    assert e.crc == 0x40000000                  # the same: only the shift, and bit 31 went to bit 30
    e.crc = 0xFFFFFFFF
    e.clock(0)
    assert e.crc == 0x7FFFFFFF


# ---- SWAP

def test_swap_changes_the_halves_and_nothing_else():
    assert word("CRC SWAP") == 0x9082 and isa.crc_swap(0x12345678) == 0x56781234
    e = engine([word("CRC SWAP", delay=2), word("CRC SWAP")], POLY=0x8320)
    e.host_cfg2(isa.CFG2["POLYH"], 0xEDB8)
    e.crc, e.x, e.y, e.isr, e.osr = 0x12345678, 1, 2, 3, 4
    e.clock(0)
    assert (e.crc, e.x, e.y, e.isr, e.osr, e.pc, e.delay) == (0x56781234, 1, 2, 3, 4, 1, 2)
    e.clock(0), e.clock(0)                      # the two ticks of delay
    assert e.crc == 0x56781234
    e.clock(0)
    assert e.crc == 0x12345678 and e.poly == 0xEDB88320 and not e.stalled


def test_swap_wins_over_bit_0_and_the_bits_between_are_ignored():
    for spare in range(32):
        for bit0 in (0, 1):
            w = 0x9082 | spare << 2 | bit0
            e = engine([w], POLY=0x0014)
            e.crc = 0xABCD0123
            e.clock(0)
            assert e.crc == 0x0123ABCD, f"word {w:#06x}"


def test_mov_reads_the_low_half_and_a_swap_brings_the_high_half():
    text = "MOV X, CRCL\nMOV Y, CRCH\nCRC SWAP\nMOV ISR, CRCL\nMOV OSR, ~CRCH\nJMP 5"
    e = engine(asm.assemble(text).words)
    e.crc = 0xA1B2C3D4
    for _ in range(5):
        e.clock(0)
    assert (e.x, e.y, e.isr, e.osr) == (0xD4, 0xC3, 0xB2, 0xA1 ^ 0xFF)


# ---- the assembler

def test_cfg_polyh_goes_to_the_second_bank():
    p = asm.assemble(".cfg POLY 0x8320\n.cfg POLYH 0xEDB8\nCRC ONES")
    assert p.cfg == {"POLY": 0x8320} and p.cfg2 == {"POLYH": 0xEDB8}
    assert asm.assemble(".cfg POLY 0xA001\nCRC ONES").cfg2 == {}
    with pytest.raises(asm.AsmError, match="line 1: POLYH 65536 is not in 0..65535"):
        asm.assemble(".cfg POLYH 0x10000")


def test_chip_load_writes_poly_before_polyh():
    chip = model.Chip()
    chip.load(asm.assemble(".cfg POLYH 0xEDB8\n.cfg POLY 0x8320\nCRC ONES"))
    assert chip.engines[0].poly == 0xEDB88320
