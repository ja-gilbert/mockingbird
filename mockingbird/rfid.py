"""The 64 bits of an EM4100 RFID tag, for programs/manchester_tx.s as it
shipped. Written by Claude; see docs/ai-use.md."""


def em4100(number):
    """The bits of a tag with this number of 40 bits, first on the air
    first: nine ones, ten rows of four bits, top bit first, each with a bit
    that makes its ones even, four bits that do the same for the columns,
    and a 0."""
    rows = [[(number >> (36 - 4 * k)) >> b & 1 for b in (3, 2, 1, 0)] for k in range(10)]
    columns = [sum(row[k] for row in rows) % 2 for k in range(4)]
    return [1] * 9 + [bit for row in rows for bit in row + [sum(row) % 2]] + columns + [0]


def packed(bits):
    """Bits, eight to a byte, the first in bit 0, as manchester_tx.s sends
    them."""
    assert len(bits) % 8 == 0
    return [sum(bit << k for k, bit in enumerate(bits[at:at + 8])) for at in range(0, len(bits), 8)]


def read_em4100(bits):
    """Bits off the air -> the number, from the first nine ones that a whole
    tag follows, or None."""
    for at in range(len(bits) - 63):
        tag = bits[at:at + 64]
        rows = [tag[9 + 5 * k:14 + 5 * k] for k in range(10)]
        if tag[:9] == [1] * 9 and not tag[63] and not any(sum(row) % 2 for row in rows) and all((sum(row[k] for row in rows) + tag[59 + k]) % 2 == 0 for k in range(4)):
            return int("".join(str(bit) for row in rows for bit in row[:4]), 2)
    return None
