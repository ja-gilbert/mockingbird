"""ISA v0 encoding tables: the single source of truth for the assembler, the
reference model and the tests. Field layouts are in docs/isa-v0.md, with the
version 1 changes in docs/isa-v1.md."""

WIDTH = 8
DEPTH = 64
FIFO_DEPTH = 16
NPINS = 16

# Opcodes, instr[15:12]. CRC is the version 1 instruction of docs/isa-v1.md,
# "CRC register"; 10 to 15 are reserved.
JMP, WAIT, IN, OUT, PUSH, PULL, MOV, SET, SETP, CRC = range(10)
OPNAME = ["JMP", "WAIT", "IN", "OUT", "PUSH", "PULL", "MOV", "SET", "SETP", "CRC"]

# JMP conditions, arg[7:5]
COND = {"": 0, "!X": 1, "X--": 2, "!Y": 3, "Y--": 4, "X!=Y": 5, "PIN": 6, "!PIN": 7}

# MOV register codes (arg[7:5] dst, arg[2:0] src) and operations (arg[4:3])
# CRCL and CRCH, the two bytes of the CRC register, are sources only.
REG = {"X": 0, "Y": 1, "ISR": 2, "OSR": 3, "NULL": 4, "PC": 5, "CRCL": 6, "CRCH": 7}
MOVOP = {"": 0, "~": 1, "::": 2}

# CRC: arg[7] = 1 loads the register, with zeros or, when arg[0] = 1, with
# ones up to the top bit of POLY; arg[7] = 0 takes in one bit from the source
# in arg[1:0]
CRC_LOAD, CRC_ONES = 0x80, 0x01
CRCSRC = {"OSR": 0, "ISR": 1, "PIN": 2, "SHIFT": 3}
CRC_WIDTH = 16

# Config registers, host CFG command reg field
CFG = {"CLKDIV": 0, "CTRL": 1, "START": 2, "SHIFT": 3, "JMPPIN": 4, "PTR": 5, "LINK": 6, "POLY": 7}
CTRL_RUN = 1
CTRL_CLR = 2
CTRL_CLR_OVF = 4        # clears RX_OVF only: program and FIFOs carry on
LINK_EN = 4             # LINK register: bit 2 enable, bits 1:0 source engine
SHIFT_OUT_RIGHT = 1
SHIFT_IN_RIGHT = 2

# Status byte bits
(ST_RX_VALID, ST_TX_FULL, ST_RUNNING, ST_STALLED,
 ST_TX_EMPTY, ST_RX_FULL, ST_RX_OVF) = [1 << i for i in range(7)]

# Host port
CMD_STATUS, CMD_PROG, CMD_CFG, CMD_PUSH, CMD_POP, CMD_PEEK = range(6)
HOST_ID = 0x4D
HOST_CS, HOST_SCK, HOST_MOSI = 5, 6, 7  # input-space indices
HOST_MISO = 7                           # output-space index


def encode(op, delay, arg):
    assert 0 <= op < 16 and 0 <= delay < 16 and 0 <= arg < 256
    return (op << 12) | (delay << 8) | arg


def decode(word):
    """-> (op, delay, arg)"""
    return word >> 12, (word >> 8) & 0xF, word & 0xFF


def cnt_field(n):
    """Shift count 1..8 -> 3-bit field; 8 encodes as 0."""
    assert 1 <= n <= 8
    return n & 7


def cnt_value(f):
    return 8 if f == 0 else f


def crc_poly(poly, width):
    """The POLY value for a CRC of `width` bits whose polynomial is `poly` as
    it is usually written, top term left out (0x8005 for CRC-16): the same
    bits in reverse order, so that the term below the top one is in bit
    width - 1 and marks the width. 0x8005, 16 -> 0xA001."""
    assert 1 <= width <= CRC_WIDTH and 0 < poly < 1 << width and poly & 1
    return int(f"{poly:0{width}b}"[::-1], 2)


def crc_ones(poly_reg):
    """What CRC ONES loads: a 1 in every bit up to the top set bit of POLY."""
    return (1 << poly_reg.bit_length()) - 1


def crc_step(crc, poly_reg, bit):
    """The CRC register after it took in one bit."""
    return (crc >> 1) ^ (poly_reg if (crc ^ bit) & 1 else 0)


def host_frame(cmd, eng, reg, data):
    """24-bit MOSI word for one host transaction."""
    return (cmd << 21) | (eng << 19) | (reg << 16) | (data & 0xFFFF)


def clkdiv_for(clock_hz, bit_rate, ticks_per_bit):
    """-> (CLKDIV, actual bit rate, error in percent) for the nearest integer
    divider, when a program spends ticks_per_bit engine ticks on each bit."""
    div = max(1, round(clock_hz / (bit_rate * ticks_per_bit)))
    actual = clock_hz / (div * ticks_per_bit)
    return div, actual, 100 * (actual / bit_rate - 1)
