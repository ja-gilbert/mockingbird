"""ISA v0 encoding tables: the single source of truth for the assembler, the
reference model and the tests. Field layouts are in docs/isa-v0.md, with the
version 1 changes in docs/isa-v1.md."""

WIDTH = 8
DEPTH = 256       # program words per engine: eight pages of PAGE words
PAGE = 32
FIFO_DEPTH = 16
NPINS = 16

# Opcodes, instr[15:12]. CRC and JMPF are the version 1 instructions of
# docs/isa-v1.md, "CRC register" and "Far jump"; RECV, SEND and CRCB are those
# of "Line unit"; 14 and 15 are reserved.
JMP, WAIT, IN, OUT, PUSH, PULL, MOV, SET, SETP, CRC, JMPF, RECV, SEND, CRCB = range(14)
OPNAME = ["JMP", "WAIT", "IN", "OUT", "PUSH", "PULL", "MOV", "SET", "SETP", "CRC", "JMPF", "RECV", "SEND", "CRCB"]

# JMP conditions, arg[7:5]. JMPF has the same eight in instr[11:9], where the
# other instructions have their delay, and its target in all of arg.
COND = {"": 0, "!X": 1, "X--": 2, "!Y": 3, "Y--": 4, "X!=Y": 5, "PIN": 6, "!PIN": 7}

# MOV register codes (arg[7:5] dst, arg[2:0] src) and operations (arg[4:3])
# CRCL and CRCH, the two bytes of the CRC register, are sources only.
REG = {"X": 0, "Y": 1, "ISR": 2, "OSR": 3, "NULL": 4, "PC": 5, "CRCL": 6, "CRCH": 7}
MOVOP = {"": 0, "~": 1, "::": 2}

# CRC: arg[7] = 1 sets the register as a whole: its two halves change places
# when arg[1] = 1, else it is loaded with ones up to the top bit of POLY when
# arg[0] = 1, else with zeros; arg[7] = 0 takes in one bit from the source in
# arg[1:0]
CRC_LOAD, CRC_ONES, CRC_SWAP = 0x80, 0x01, 0x02
# WAIT: arg[6] = 1 gives it a limit. X goes down by one on every tick it
# stalls, and at X = 0 it completes whatever the input shows:
# docs/isa-v1.md, "WAIT with a limit"
WAIT_LIMIT = 0x40
CRCSRC = {"OSR": 0, "ISR": 1, "PIN": 2, "SHIFT": 3}
CRC_WIDTH = 32
# CRCB: arg[0] picks the byte the CRC register takes in, bit by bit over
# eight ticks: 0 OSR, 1 ISR
CRCBSRC = {"OSR": 0, "ISR": 1}

# Config registers, host CFG command reg field
CFG = {"CLKDIV": 0, "CTRL": 1, "START": 2, "SHIFT": 3, "JMPPIN": 4, "PTR": 5, "LINK": 6, "POLY": 7}
# The second bank, host CFG2 command reg field: docs/isa-v1.md, "CRC of 32 bits".
# LINEDIV and LINECFG are engine 0's alone: "Line unit"
CFG2 = {"POLYH": 0, "LINEDIV": 1, "LINECFG": 2}
# Register 7 of the second bank, engine 0 only: bit 0 is FALLBACK. It is the
# host's word about a chip, not a program's, so the assembler has no name for
# it: docs/isa-v1.md, "Engine 0 without its macro"
FALLBACK_REG = 7
FALLBACK_WORDS = 32     # engine 0's second copy of words 0 to 31, in flip-flops
LAST_DEFAULT = 63       # START bits 15:8 are LAST, the last word of the program; 0 there means this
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
CMD_STATUS, CMD_PROG, CMD_CFG, CMD_PUSH, CMD_POP, CMD_PEEK, CMD_CFG2, CMD_MEM = range(8)
HOST_ID = 0x6D
HOST_CS, HOST_SCK, HOST_MOSI = 5, 6, 7  # input-space indices
HOST_MISO = 7                           # output-space index

# The frame memory: docs/isa-v1.md, "Frame memory". Host command 7 is MEM, and
# its reg field says what the frame does.
MEM = {"PUT": 0, "GET": 1, "WP": 2, "RP": 3, "BEGIN": 4, "END": 5, "ROUTE": 6, "PC": 7}
MEM_BYTES = 8192        # addresses 0 to 8191; it is full with 8191 bytes in it
MEM_SET = 0x8000        # data bit 15 of a WP or RP frame: write the pointer. Without it the frame only reads
MS_VALID, MS_FULL = 1, 2            # MSTAT, the first byte of a MEM frame's reply
ROUTE_RECORD = 0x004    # ROUTE bit 2: engine SRC's RX FIFO is emptied into the memory; SRC is bits 1:0
ROUTE_FEED = 0x040      # ROUTE bit 6: engine DST's TX FIFO is fed from the memory; DST is bits 5:4
ROUTE_REPEAT = 0x100    # ROUTE bit 8: the byte at END is followed by the byte at BEGIN
ROUTE_BITS = 0x177      # the seven bits the register has

# The line unit: docs/isa-v1.md, "Line unit". One for the chip, beside engine
# 0, on two pads that are not chosen: D+ is pin 8 (uio[0]), D- pin 9 (uio[1]).
LINE_DP, LINE_DN = 8, 9
LINE_ON = 1             # LINECFG bit 0: the unit works. At 0 it is held in its reset state
LINE_LOW = 2            # LINECFG bit 1: low speed, the idle level is D- high where it is D+ high
LINE_BITS = 3           # the two bits the register has


def encode(op, delay, arg):
    assert 0 <= op < 16 and 0 <= delay < 16 and 0 <= arg < 256
    return (op << 12) | (delay << 8) | arg


def decode(word):
    """-> (op, delay, arg). For JMPF the middle field is not a delay: see jmpf_cond."""
    return word >> 12, (word >> 8) & 0xF, word & 0xFF


def encode_jmpf(cond, target):
    """JMPF: the condition in instr[11:9], instr[8] = 0, the target word in arg."""
    assert 0 <= cond < 8 and 0 <= target < DEPTH
    return (JMPF << 12) | (cond << 9) | target


def jmpf_cond(word):
    return (word >> 9) & 7


def delay_of(word):
    """The delay an instruction asks for. JMPF has none: its field holds the condition."""
    return 0 if word >> 12 == JMPF else (word >> 8) & 0xF


def start_value(start, last=LAST_DEFAULT):
    """The START register for a program that begins at word `start` and whose
    last word is `last`: PC + 1 from there is word 0."""
    assert 0 <= start < DEPTH and 0 < last < DEPTH
    return (last << 8) | start


def last_of(start_reg):
    """LAST as the engine uses it: START bits 15:8, where 0 means 63."""
    return (start_reg >> 8) & 0xFF or LAST_DEFAULT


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
    width - 1 and marks the width. 0x8005, 16 -> 0xA001. The low 16 bits of
    the result go to POLY and the rest to POLYH: 0x04C11DB7, 32 -> 0xEDB88320,
    so POLY 0x8320 and POLYH 0xEDB8."""
    assert 1 <= width <= CRC_WIDTH and 0 < poly < 1 << width and poly & 1
    return int(f"{poly:0{width}b}"[::-1], 2)


def crc_ones(poly_reg):
    """What CRC ONES loads: a 1 in every bit up to the top set bit of POLY."""
    return (1 << poly_reg.bit_length()) - 1


def crc_step(crc, poly_reg, bit):
    """The CRC register after it took in one bit."""
    return (crc >> 1) ^ (poly_reg if (crc ^ bit) & 1 else 0)


def crc_swap(crc):
    """The CRC register after its halves changed places."""
    return ((crc << 16) | (crc >> 16)) & 0xFFFFFFFF


def host_frame(cmd, eng, reg, data):
    """24-bit MOSI word for one host transaction."""
    return (cmd << 21) | (eng << 19) | (reg << 16) | (data & 0xFFFF)


def linediv(inc, mod):
    """The LINEDIV value: a bit of the line lasts mod / inc clocks. INC is
    bits 15:8 and MOD bits 7:0."""
    assert 0 <= inc < 256 and 0 <= mod < 256
    return inc << 8 | mod


def linediv_for(clock_hz, bit_rate):
    """-> the LINEDIV value with the smallest INC whose MOD / INC is the
    number of clocks in a bit: 48 MHz and 12 Mbit/s give INC 1, MOD 4, and
    50 MHz and 1.5 Mbit/s give INC 3, MOD 100."""
    a, b = clock_hz, bit_rate
    while b:
        a, b = b, a % b
    mod, inc = clock_hz // a, bit_rate // a
    assert 0 < inc < 256 and mod < 256, f"{clock_hz} Hz and {bit_rate} bit/s: MOD {mod} and INC {inc} do not fit"
    return linediv(inc, mod)


def route(record=None, feed=None, repeat=False):
    """The ROUTE value: record is the engine whose RX FIFO goes into the frame
    memory, feed the engine whose TX FIFO is fed from it, None for neither."""
    assert record in (None, 0, 1, 2, 3) and feed in (None, 0, 1, 2, 3)
    return ((0 if record is None else ROUTE_RECORD | record)
            | (0 if feed is None else ROUTE_FEED | feed << 4)
            | (ROUTE_REPEAT if repeat else 0))


def clkdiv_for(clock_hz, bit_rate, ticks_per_bit):
    """-> (CLKDIV, actual bit rate, error in percent) for the nearest integer
    divider, when a program spends ticks_per_bit engine ticks on each bit."""
    div = max(1, round(clock_hz / (bit_rate * ticks_per_bit)))
    actual = clock_hz / (div * ticks_per_bit)
    return div, actual, 100 * (actual / bit_rate - 1)
