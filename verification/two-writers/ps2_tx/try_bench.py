# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Does the bench notice a wrong program? Each change below must be caught."""
from try_common import *
src = open('second.s').read()
def ok(text, **k):
    x = Bench(**k); x.chip = model.Chip(); x.chip.load(asm.assemble(text)); x.host = model.Host(x.chip, pop=True)
    x.chip.set_input(CLK, 1); x.chip.set_input(DAT, 1)
    x.start(); x.run(60); x.host.send(0xA4); return x.run(30000, 1) and x.host.rx == [0] and frame_ok(x, 0xA4)
assert ok(src)
for a, b in (('CRC ZEROS', 'CRC ONES'), ('.cfg SHIFT 1', '.cfg SHIFT 0'), ('MOV OSR, ~OSR', 'MOV OSR, OSR'),
             ('SET X, 7 ', 'SET X, 6 '), ('SET X, 12\nhold', 'SET X, 10\nhold')):
    assert a in src, a
    try: r = ok(src.replace(a, b, 1), low=30, high=30)
    except asm.AsmError as e: r = str(e)
    print(repr(a), '->', repr(b), ':', r)
