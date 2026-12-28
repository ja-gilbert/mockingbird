"""The bench of play.py against itself. Written by Claude; see docs/ai-use.md.

play() and in_model() line the chip and the model up by one number, LAG: the
model starts an engine that many clocks before play() sees the host's RUN
frame end. This test holds LAG from both sides. Two engines run a small
program that copies an input to an output at two different CLKDIVs while the
input moves at odd times: with LAG the model has the chip's outputs on every
clock and the same bytes pushed, and with one clock more or less it has not.
Every other test that uses play.py rests on this one.

Run from test/:   make COCOTB_TEST_MODULES=test_play_chip
"""
import cocotb

from play import LAG, agree, play
from mockingbird import asm

ECHO = """
.pin MARK 0
.pin COPY 1
.pin FROM 0
.cfg SHIFT 1
.cfg CLKDIV 3
start: SETP PIN MARK, 1
       IN   PIN FROM, 1
       MOV  OSR, ISR
       OUT  PIN COPY, 1
       PUSH NOBLOCK
       SETP PIN MARK, 0
       JMP  start
"""


@cocotb.test(timeout_time=1, timeout_unit="ms")      # three times the passing 0.2 ms, rounded up
async def the_bench_lines_chip_and_model_up(dut):
    prog = asm.assemble(ECHO)
    levels = {0: [(t // 13) % 2 ^ (t // 57) % 2 for t in range(400)]}
    p = await play(dut, [(0, prog, {}, []), (2, prog, {"CLKDIV": 5}, [])], 500, levels=levels)
    assert len(p.rx[0]) == len(p.rx[2]) == 16 and len(set(p.rx[0])) > 1, f"the echo program pushed {p.rx}"
    wrong = agree(p)
    assert not wrong, f"with LAG {LAG} the model should have the chip's pads on every clock: {wrong}"
    for lag in (LAG - 1, LAG + 1):
        assert agree(p, lag), f"with a lag of {lag} the model still agrees with the chip: the comparison is not sharp"
    dut._log.info(f"play.py: chip and model agree on {len(p.seen)} clocks with LAG {LAG}, and with {LAG - 1} or {LAG + 1} they do not")
