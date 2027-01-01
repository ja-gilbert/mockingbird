"""The CRC instruction and the POLY register (docs/isa-v1.md, "CRC register")
in the model, against the published check values of twelve standard CRCs.
Written by Claude; see docs/ai-use.md.

Each row of CATALOGUE is one entry of the CRC catalogue of Greg Cook
(reveng.sourceforge.io/crc-catalogue): width, polynomial, start value,
whether a byte goes least significant bit first, the value xored on at the
end, and the CRC of the nine characters "123456789". A program takes those
72 bits through the CRC register by each of its three sources and pushes
CRCL and CRCH; what the host pops must be the catalogue's value."""
import pytest

from mockingbird import asm, isa, model

MESSAGE = b"123456789"

# name: (width, polynomial, start, least significant bit first, xor at the end, check value)
CATALOGUE = {
    "CRC-16/ARC":         (16, 0x8005, 0x0000, True,  0x0000, 0xBB3D),
    "CRC-16/MODBUS":      (16, 0x8005, 0xFFFF, True,  0x0000, 0x4B37),
    "CRC-16/USB":         (16, 0x8005, 0xFFFF, True,  0xFFFF, 0xB4C8),
    "CRC-16/XMODEM":      (16, 0x1021, 0x0000, False, 0x0000, 0x31C3),
    "CRC-16/IBM-3740":    (16, 0x1021, 0xFFFF, False, 0x0000, 0x29B1),
    "CRC-16/KERMIT":      (16, 0x1021, 0x0000, True,  0x0000, 0x2189),
    "CRC-16/IBM-SDLC":    (16, 0x1021, 0xFFFF, True,  0xFFFF, 0x906E),
    "CRC-15/CAN":         (15, 0x4599, 0x0000, False, 0x0000, 0x059E),
    "CRC-8/MAXIM-DOW":    (8,  0x31,   0x00,   True,  0x00,   0xA1),
    "CRC-8/SMBUS":        (8,  0x07,   0x00,   False, 0x00,   0xF4),
    "CRC-7/MMC":          (7,  0x09,   0x00,   False, 0x00,   0x75),
    "CRC-5/USB":          (5,  0x05,   0x1F,   True,  0x1F,   0x19),
}

CLK, TX, DATA = 8, 9, 0   # the program's clock and data outputs and its data input


def line_bits(data, lsb_first):
    """The bits of data in the order they are on the line."""
    order = range(8) if lsb_first else range(7, -1, -1)
    return [(byte >> i) & 1 for byte in data for i in order]


def catalogue_value(name, register):
    """What the catalogue calls the CRC, from the register after the last
    bit. The register holds the CRC with the first bit to send in bit 0; the
    catalogue writes a CRC that goes most significant bit first the other way
    round."""
    width, _, _, lsb_first, xor_end, _ = CATALOGUE[name]
    if not lsb_first:
        register = int(f"{register:0{width}b}"[::-1], 2)
    return register ^ xor_end


def head(name):
    width, poly, start, lsb_first, _, _ = CATALOGUE[name]
    assert start in (0, (1 << width) - 1), "the register loads zeros or ones"
    return (f".cfg POLY {isa.crc_poly(poly, width):#x}\n"
            f".cfg SHIFT {isa.SHIFT_OUT_RIGHT if lsb_first else 0}\n"
            f".cfg JMPPIN {DATA}\n"
            f".pin CLK {CLK}\n.pin DATA {DATA}\n.pin TX {TX}\n"
            f"    CRC {'ONES' if start else 'ZEROS'}\n")


TAIL = """
    MOV ISR, CRCL
    PUSH
    MOV ISR, CRCH
    PUSH
done: JMP done
"""

# The host pushes the nine bytes; every bit goes through the register just
# before OUT sends it.
FROM_OSR = """
    SET Y, 8
byte: PULL
    SET X, 7
bit: CRC OSR
    OUT PIN TX, 1
    JMP X--, bit
    JMP Y--, byte
"""

# A clocked line, as an SPI device answers: the program raises CLK, the
# device puts the next bit on DATA, and the program reads it three ticks
# later, through IN and the ISR or straight from the pin.
FROM_ISR = """
    SET X, 71
bit: SETP PIN CLK, 1 [3]
    IN PIN DATA, 1
    CRC ISR
    SETP PIN CLK, 0
    JMP X--, bit
"""
FROM_PIN = FROM_ISR.replace("    IN PIN DATA, 1\n    CRC ISR\n", "    CRC PIN\n")


def run(text, bits=(), clocks=4000):
    """The two bytes the program pushed, as one number. bits are given one at
    a time at each rising edge of CLK."""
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
    low, high = e.pop(), e.pop()
    assert low is not None and high is not None and e.pop() is None
    return high << 8 | low


@pytest.mark.parametrize("name", CATALOGUE)
def test_crc_of_bytes_the_host_pushed(name):
    width, _, _, lsb_first, _, check = CATALOGUE[name]
    chip = model.Chip()
    chip.load(asm.assemble(head(name) + FROM_OSR + TAIL))
    chip.start()
    e = chip.engines[0]
    for byte in MESSAGE:
        assert e.push(byte)
    chip.clock(1000)
    register = e.pop() | e.pop() << 8
    assert register >> width == 0, f"{register:#06x} has bits above the width {width}"
    assert catalogue_value(name, register) == check, f"{name}: {catalogue_value(name, register):#x}, not {check:#x}"


@pytest.mark.parametrize("source", ["ISR", "PIN"])
@pytest.mark.parametrize("name", CATALOGUE)
def test_crc_of_bits_read_from_a_pin(name, source):
    width, _, _, lsb_first, _, check = CATALOGUE[name]
    text = head(name) + (FROM_ISR if source == "ISR" else FROM_PIN) + TAIL
    if source == "ISR" and lsb_first:
        # IN_RIGHT = 1: the bit comes in at ISR[7], and that is the one CRC ISR takes
        both = isa.SHIFT_OUT_RIGHT | isa.SHIFT_IN_RIGHT
        text = text.replace(f".cfg SHIFT {isa.SHIFT_OUT_RIGHT}", f".cfg SHIFT {both}")
    register = run(text, line_bits(MESSAGE, lsb_first))
    assert catalogue_value(name, register) == check, f"{name}: {catalogue_value(name, register):#x}, not {check:#x}"


@pytest.mark.parametrize("name", CATALOGUE)
def test_a_message_with_its_crc_leaves_the_fixed_remainder(name):
    """The receiver's check: after the message and the CRC as the sender
    sends it, the register holds a value that depends only on the kind of
    CRC, 0 when the CRC goes out as it is."""
    width, poly, _, lsb_first, xor_end, check = CATALOGUE[name]
    sent = check if lsb_first else int(f"{check:0{width}b}"[::-1], 2)      # first bit to send in bit 0
    crc_bits = [(sent >> i) & 1 for i in range(width)]
    count = 72 + width
    text = head(name) + FROM_PIN.replace("SET X, 71", f"SET X, {count - 1}") + TAIL
    register = run(text, line_bits(MESSAGE, lsb_first) + crc_bits)
    remainder = 0                               # all the CRC's bits inverted move a register of 0 to this
    for _ in range(width):
        remainder = isa.crc_step(remainder, isa.crc_poly(poly, width), 1 if xor_end else 0)
    assert register == remainder, f"{name}: {register:#06x}, not {remainder:#06x}"
    if name == "CRC-16/USB":
        assert register == 0xB001
    if name == "CRC-5/USB":
        assert register == 0x06
    if not xor_end:
        assert register == 0


@pytest.mark.parametrize("name", ["CRC-16/XMODEM", "CRC-16/USB", "CRC-15/CAN", "CRC-5/USB"])
def test_sending_the_crc_after_the_data(name):
    """The sender of docs/isa-v1.md: every data bit goes through CRC OSR and
    out on a pin, then the register itself is sent by MOV, OUT and CRC SHIFT,
    inverted where the catalogue says so. What is on the pin is the message
    with the catalogue's CRC behind it."""
    width, poly, _, lsb_first, xor_end, check = CATALOGUE[name]
    inv, rev = "~" if xor_end else "", "" if lsb_first else "::"
    assert not (inv and rev), "one MOV has one operation: such a CRC goes through X first"
    text = head(name) + f"""
    SET Y, 8
byte: PULL
    SET X, 7
bit: CRC OSR
    OUT PIN TX, 1
    JMP X--, bit
    JMP Y--, byte
    SET Y, {(width - 1) // 8}
crc: MOV OSR, {inv}{rev}CRCL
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
    e = chip.engines[0]
    for byte in MESSAGE:
        assert e.push(byte)
    seen = []
    execute = e._exec

    def watched(word, inp):
        done = execute(word, inp)
        if done and isa.decode(word)[0] == isa.OUT:
            seen.append((chip.pins.out >> TX) & 1)
        return done
    e._exec = watched
    chip.clock(1500)
    sent = check if lsb_first else int(f"{check:0{width}b}"[::-1], 2)
    want = line_bits(MESSAGE, lsb_first) + [(sent >> i) & 1 for i in range(width)]
    assert seen[:72] == want[:72], "the data bits"
    assert seen[72:72 + width] == want[72:], f"{name}: the CRC bits {seen[72:72 + width]}, not {want[72:]}"


# ---- the instruction word by word, on one engine of the model

def engine(words, **cfg):
    """An engine with words in its memory, started; cfg names config registers."""
    e = model.Chip().engines[0]
    e.mem[:len(words)] = words
    for reg, val in cfg.items():
        e.host_cfg(isa.CFG[reg], val)
    e.run = True
    return e


def word(src, delay=0):
    return asm.assemble(src).words[0] | delay << 8


def usual_crc(bits, poly, width, start):
    """A CRC as the books write it: a register that shifts left, the
    polynomial with its top term left out, one bit at a time."""
    reg, top = start, 1 << (width - 1)
    for bit in bits:
        reg = ((reg << 1) ^ (poly if bool(reg & top) != bool(bit) else 0)) & ((1 << width) - 1)
    return reg


def test_the_register_is_the_usual_crc_with_its_bits_in_reverse_order():
    """Random polynomials of every width, random bits and both loads, against
    usual_crc: nothing here uses isa.crc_step, which the model is made of."""
    import random
    rng = random.Random(20261227)
    for case in range(400):
        width = 1 + case % 16
        poly = rng.getrandbits(width) | 1
        ones = rng.random() < 0.5
        bits = [rng.getrandbits(1) for _ in range(rng.randrange(1, 40))]
        e = engine([word("CRC ONES" if ones else "CRC ZEROS")] + [word("CRC PIN")] * len(bits),
                   POLY=isa.crc_poly(poly, width))
        e.clock(0)
        for bit in bits:
            e.clock(bit << e.jmppin)
        want = usual_crc(bits, poly, width, (1 << width) - 1 if ones else 0)
        assert e.crc == int(f"{want:0{width}b}"[::-1], 2), (width, hex(poly), ones, bits)


@pytest.mark.parametrize("shift,osr,isr,pin,source,taken", [
    # OSR: the bit the next OUT of one bit sends, OSR[0] with OUT_RIGHT and OSR[7] without
    (isa.SHIFT_OUT_RIGHT, 0x01, 0x00, 0, "OSR", 1), (isa.SHIFT_OUT_RIGHT, 0xFE, 0xFF, 1, "OSR", 0),
    (0, 0x80, 0x00, 0, "OSR", 1), (0, 0x7F, 0xFF, 1, "OSR", 0),
    # ISR: the bit the last IN of one bit put there, ISR[7] with IN_RIGHT and ISR[0] without
    (isa.SHIFT_IN_RIGHT, 0x00, 0x80, 0, "ISR", 1), (isa.SHIFT_IN_RIGHT, 0xFF, 0x7F, 1, "ISR", 0),
    (0, 0x00, 0x01, 0, "ISR", 1), (0, 0xFF, 0xFE, 1, "ISR", 0),
    # OUT_RIGHT does not move the ISR's bit, IN_RIGHT does not move the OSR's
    (isa.SHIFT_IN_RIGHT, 0x80, 0x00, 0, "OSR", 1), (isa.SHIFT_OUT_RIGHT, 0x00, 0x01, 0, "ISR", 1),
    # PIN: the input JMPPIN names, whatever the registers hold
    (0, 0x00, 0x00, 1, "PIN", 1), (3, 0xFF, 0xFF, 0, "PIN", 0),
])
def test_each_source_takes_the_bit_the_spec_names(shift, osr, isr, pin, source, taken):
    e = engine([word(f"CRC {source}")], POLY=0xA001, SHIFT=shift, JMPPIN=5)
    e.osr, e.isr = osr, isr
    e.clock(pin << 5 | (0 if pin else 0xFFDF))      # every other input is the opposite of the pin
    assert e.crc == (0xA001 if taken else 0), f"{e.crc:#06x}"
    assert (e.osr, e.isr, e.x, e.y, e.pc) == (osr, isr, 0, 0, 1), "CRC changes the CRC register and PC only"


def test_shift_moves_the_register_one_place_and_nothing_else():
    e = engine([word("CRC SHIFT")] * 17, POLY=0xFFFF)
    e.crc = 0xB5C3
    for i in range(1, 18):
        e.clock(0xFFFF)
        assert e.crc == 0xB5C3 >> i


def test_ones_stops_at_the_top_bit_of_poly():
    for top in range(16):
        for poly in (1 << top, (1 << top) | 1, (2 << top) - 1):
            e = engine([word("CRC ONES"), word("CRC ZEROS"), word("CRC ONES")], POLY=poly)
            e.crc = 0x5A5A
            e.clock(0)
            assert e.crc == (2 << top) - 1, f"POLY {poly:#06x}: {e.crc:#06x}"
            e.clock(0)
            assert e.crc == 0
    e = engine([word("CRC ONES")])                  # POLY is 0 after reset: no width, no ones
    e.crc = 0x5A5A
    e.clock(0)
    assert e.crc == 0 and e.poly == 0


def test_the_bits_of_arg_the_spec_does_not_name_are_ignored():
    for spare in range(1, 32):
        for src in range(4):
            a, b = engine([0x9000 | src], POLY=0x8408), engine([0x9000 | spare << 2 | src], POLY=0x8408)
            a.crc = b.crc = 0x1235
            a.osr = b.osr = 0x80
            a.clock(0), b.clock(0)
            assert a.crc == b.crc, f"word {0x9000 | spare << 2 | src:#06x}"
    for spare in range(32):                         # bit 1 of a load is SWAP since 2026-12-29: tests/test_crc32.py
        for ones in (0, 1):
            e = engine([0x9080 | spare << 2 | ones], POLY=0x0014)
            e.crc = 0xFFFF
            e.clock(0)
            assert e.crc == (0x1F if ones else 0), f"word {0x9080 | spare << 2 | ones:#06x}"


def test_mov_reads_the_two_bytes():
    e = engine([word("MOV X, CRCL"), word("MOV Y, CRCH"), word("MOV ISR, ~CRCL"), word("MOV OSR, ::CRCH"),
                word("MOV NULL, CRCL"), isa.encode(isa.MOV, 0, 0 << 5 | 5), isa.encode(isa.MOV, 0, 0 << 5 | 3 << 3 | 6),
                isa.encode(isa.MOV, 0, 6 << 5 | 0), isa.encode(isa.MOV, 0, 7 << 5 | 1 << 3 | 0)])
    e.crc = 0x12C5
    for _ in range(4):
        e.clock(0)
    assert (e.x, e.y, e.isr, e.osr) == (0xC5, 0x12, 0x3A, 0x48)
    # NULL discards; source 5, operation 3 and destinations 6 and 7 are NOPs
    for _ in range(5):
        e.clock(0)
    assert (e.x, e.y, e.isr, e.osr, e.crc, e.pc) == (0xC5, 0x12, 0x3A, 0x48, 0x12C5, 9)


def test_opcodes_14_and_15_are_still_nops():
    """11 to 15 since 2026-12-29: opcode 10 is JMPF, tests/test_far_jump.py.
    14 and 15 since 2026-12-31: 11 to 13 are RECV, SEND and CRCB,
    tests/test_usb_line.py."""
    words = [isa.encode(op, 0, arg) for op in range(14, 16) for arg in (0x00, 0x80, 0x81, 0x03, 0xFF)]
    e = engine(words, POLY=0xA001)
    e.crc, e.x, e.y, e.isr, e.osr = 0x1234, 1, 2, 3, 4
    for _ in words:
        e.clock(0xFFFF)
    assert (e.crc, e.x, e.y, e.isr, e.osr, e.pc, e.stalled) == (0x1234, 1, 2, 3, 4, len(words), False)


def test_clr_and_reset_clear_the_register_and_clr_keeps_poly():
    e = model.Chip().engines[0]
    assert (e.crc, e.poly) == (0, 0)
    e = engine([word("CRC ONES"), word("JMP 1")], POLY=0x4CD1)
    e.clock(0)
    assert e.crc == 0x7FFF
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR)
    assert (e.crc, e.poly) == (0, 0x4CD1)
    e.clock(0)
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR_OVF)
    assert e.crc == 0x7FFF, "CLR_OVF is not CLR"
    e.host_cfg(isa.CFG["CTRL"], 0)
    assert e.crc == 0x7FFF, "a stop keeps the register"


def test_poly_is_each_engine_s_own_and_a_write_counts_from_the_next_crc():
    chip = model.Chip(4)
    for i, e in enumerate(chip.engines):
        e.mem[:3] = [word("CRC ONES"), word("CRC PIN"), word("CRC PIN")]
        e.host_cfg(isa.CFG["POLY"], (0x0014, 0x4CD1, 0xA001, 0x008C)[i])
        e.run = True
    chip.clock(1)
    assert [e.crc for e in chip.engines] == [0x001F, 0x7FFF, 0xFFFF, 0x00FF]
    chip.clock(1)                                   # the pin is 0 and bit 0 is 1: shift and xor
    assert [e.crc for e in chip.engines] == [0x000F ^ 0x0014, 0x3FFF ^ 0x4CD1, 0x7FFF ^ 0xA001, 0x007F ^ 0x008C]
    chip.engines[2].host_cfg(isa.CFG["POLY"], 0x8408)
    before = [e.crc for e in chip.engines]
    chip.clock(1)
    for i, e in enumerate(chip.engines):
        poly = (0x0014, 0x4CD1, 0x8408, 0x008C)[i]
        assert e.crc == (before[i] >> 1) ^ (poly if before[i] & 1 else 0), f"engine {i}"


def test_crc_runs_once_on_its_tick_and_never_stalls():
    """One CRC instruction with a delay of 2 and a divider of 3 changes the
    register in one clock out of nine; an engine stalled in PULL, or stopped,
    leaves it alone."""
    e = engine([word("CRC ONES"), word("CRC SHIFT", delay=2), word("JMP 1")], POLY=0xA001, CLKDIV=3)
    changes, last = [], e.crc
    for clock in range(60):
        e.clock(0)
        assert not e.stalled
        if e.crc != last:
            changes.append(clock)
            last = e.crc
    assert changes == [2, 5, 17, 29, 41, 53], changes    # ONES, then SHIFT every 4 ticks of 3 clocks
    e = engine([word("CRC ONES"), word("PULL"), word("CRC SHIFT")], POLY=0xA001)
    for _ in range(20):
        e.clock(0)
    assert (e.crc, e.pc, e.stalled) == (0xFFFF, 1, True)
    e.push(0)
    e.clock(0), e.clock(0)
    assert (e.crc, e.pc) == (0x7FFF, 3)
    e.run = False
    e.mem[3] = word("CRC SHIFT")
    e.clock(0)
    assert e.crc == 0x7FFF
