"""Run the tests of test_spec_only_chip.py, test_spec_only_readback.py, test_spec_only_wait.py,
test_spec_only_frame.py and test_spec_only_line.py on the second model (spec_chip.py) in plain Python, without a
simulator.

    python spec_dry_run.py [part of a test's name ...]
"""

import asyncio
import random
import sys
import time

import spec_bench
import spec_chip
import test_spec_only_chip  # noqa: F401  registers the tests
import test_spec_only_readback  # noqa: F401  and those of read-back and the fallback
import test_spec_only_wait  # noqa: F401  and those of the WAIT with a limit
import test_spec_only_frame  # noqa: F401  and those of the frame memory
import test_spec_only_line  # noqa: F401  and those of the line unit


def power_up(seed=1, chip=None):
    """A chip as it comes up: whatever is in its registers and its memory, as far as this model can say it."""
    chip, rng = chip or spec_chip.Chip(), random.Random(seed)
    for e in chip.engines:
        e.mem = [rng.getrandbits(16) for _ in e.mem]
        e.pc, e.x, e.y, e.isr, e.osr, e.delay = (rng.getrandbits(k) for k in (8, 8, 8, 8, 8, 4))
        e.crc, e.clkdiv, e.shift, e.poly, e.start, e.ptr = (rng.getrandbits(k) for k in (32, 4, 2, 32, 8, 8))
        e.last = rng.getrandbits(8)
        e.jmppin, e.link, e.stalled, e.overflow = rng.getrandbits(4), rng.getrandbits(3), True, True
    chip.level, chip.dir = 0xFF7F, 0xFF00
    chip.engines[0].copy = [rng.getrandbits(16) for _ in chip.engines[0].copy]
    chip.engines[0].fallback, chip.readback = bool(rng.getrandbits(1)), rng.getrandbits(16)
    # the line unit, drawn last so that the older draws stay what they were
    chip.linediv, chip.linecfg, line = rng.getrandbits(16), rng.getrandbits(2), chip.line
    line.phase, line.byte, line.hold = (rng.getrandbits(8) for _ in range(3))
    line.waits, line.ended, line.held, line.sending, line.packet = (bool(rng.getrandbits(1)) for _ in range(5))
    before, line.seen, line.dp, line.dm = (rng.getrandbits(1) for _ in range(4))
    line.zeros, line.ones, line.row, line.gone = (rng.randrange(7) for _ in range(4))
    for e in chip.engines:
        e.bit = rng.randrange(8)
    # the receiver that reads both lines: D- at the edge before and the level, drawn last again
    line.before, line.level = (before, rng.getrandbits(1)), rng.getrandbits(1)
    return chip


def run_one(fn, chip=None):
    b = spec_bench.Bench(spec_bench.Model(chip or power_up()))

    async def go():
        if not fn.power_up:
            await b.reset()
        await fn(b)
    asyncio.run(go())
    return b.n


if __name__ == "__main__":
    wanted, total, failed = sys.argv[1:], 0, 0
    for fn in spec_bench.CASES:
        if wanted and not any(w in fn.__name__ for w in wanted):
            continue
        t = time.time()
        try:
            n, verdict = run_one(fn), "ok"
        except Exception as e:  # noqa: BLE001
            import traceback
            n, verdict, failed = 0, f"FAILED {type(e).__name__}: {e}", failed + 1
            tb = traceback.extract_tb(e.__traceback__)
            verdict += "  at " + " < ".join(f"{f.name}:{f.lineno}" for f in reversed(tb) if "spec" in f.filename)
        total += n
        print(f"{fn.__name__:58s} {n:8d} clocks {time.time() - t:6.1f} s  {verdict}")
    print(f"{total} clocks, {failed} failed")
    sys.exit(bool(failed))
