"""FIFO unit tests: drive src/fifo8.v directly with a collections.deque as the
oracle, comparing empty, full and the head on every clock. The chip looks at
the flags first, so it never pushes into a full FIFO and never pops an empty
one, and no chip test has it do both in one clock. Those rules are checked here.

Run from test/:   make UNIT=fifo COCOTB_RESULTS_FILE=results_fifo.xml
"""
import random
from collections import Counter, deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

from test_engine import val             # reads a signal, fails on X or Z; test_engine.py also puts the repo root on sys.path
from mockingbird import isa

DEPTH = isa.FIFO_DEPTH
PLACES = 2 * DEPTH                      # values of a pointer: it has one bit more than the storage needs


class Harness:
    """The FIFO and a deque, stepped together. wdata is a new byte on every
    clock, pushed or not, so the bytes in the FIFO are all different and a
    refused byte is not the one at the head."""

    def __init__(self, dut):
        self.dut, self.q = dut, deque()
        self.clock = 0
        self.did = Counter()            # what happened, for the random test

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.clk, 20, "ns").start())
        d.rst_n.value = d.flush.value = d.push.value = d.pop.value = d.wdata.value = 0
        await RisingEdge(d.clk)
        await RisingEdge(d.clk)
        return self

    async def step(self, push=False, pop=False, flush=False, reset=False):
        """One clock with these inputs. The flags as they stand before the edge
        decide what a push and a pop do."""
        d, q = self.dut, self.q
        byte = self.clock & 0xFF
        await FallingEdge(d.clk)
        d.push.value, d.pop.value, d.wdata.value = int(push), int(pop), byte
        d.flush.value, d.rst_n.value = int(flush), int(not reset)
        await Timer(1, "ns")
        self.compare("before")          # the inputs alone move neither a flag nor the head
        await RisingEdge(d.clk)
        await Timer(1, "ns")            # let this edge's register updates land before comparing
        full, empty = len(q) == DEPTH, not q
        if flush or reset:
            q.clear()
            self.did["flushed"] += 1
        else:
            self.did.update(full=full, empty=empty, both=push and pop, refused=push and full, ignored=pop and empty)
            if pop and not empty:
                q.popleft()
            if push and not full:
                q.append(byte)
        self.compare("after")
        self.clock += 1

    def compare(self, when):
        d, q = self.dut, self.q
        what = f"{when} edge {self.clock}, {len(q)} bytes stored"
        got, want = (val(d.empty), val(d.full)), (int(not q), int(len(q) == DEPTH))
        assert got == want, f"{what}: empty and full are {got}, not {want}"
        if q:                           # the storage has no reset: rdata of an empty FIFO means nothing
            assert val(d.rdata) == q[0], f"{what}: rdata is {val(d.rdata):#04x} and the oldest byte is {q[0]:#04x}"

    async def push(self, n):
        for _ in range(n):
            await self.step(push=True)

    async def pop(self, n):
        for _ in range(n):
            await self.step(pop=True)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def fills_to_its_depth_and_keeps_the_order(dut):
    """DEPTH bytes in and DEPTH bytes out, from every value the pointers can
    have: each round begins one place further on, so both wrap many times.
    full comes with the last byte and empty with the last pop, not before."""
    h = await Harness(dut).start()
    for _ in range(PLACES):
        await h.push(DEPTH)
        await h.pop(DEPTH)
        await h.push(1)
        await h.pop(1)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_push_into_a_full_fifo_changes_nothing(dut):
    """Three more bytes are offered to a full FIFO, at every value of the
    pointers. It stays full with the same head, and what comes out then is the
    DEPTH bytes that went in, in order."""
    h = await Harness(dut).start()
    for _ in range(PLACES):
        await h.push(DEPTH + 3)
        await h.pop(DEPTH)
        await h.push(1)
        await h.pop(1)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_pop_from_an_empty_fifo_changes_nothing(dut):
    """Three pops find the FIFO empty, at every value of the pointers. It stays
    empty, and then takes DEPTH bytes and gives them back in order."""
    h = await Harness(dut).start()
    for _ in range(PLACES):
        await h.pop(3)
        await h.push(DEPTH)
        await h.pop(DEPTH)
        await h.push(1)
        await h.pop(1)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def a_push_and_a_pop_in_one_clock_both_happen(dut):
    """One clock with both, at every fill level. In between, the level stays and
    the head moves on by one byte. An empty FIFO ignores the pop and takes the
    push. A full one refuses the push and gives up its head. What is left comes
    out in order, to the last byte."""
    h = await Harness(dut).start()
    for level in range(DEPTH + 1):
        await h.push(level)
        await h.step(push=True, pop=True)
        left = min(max(level, 1), DEPTH - 1)            # only the two ends move, by one byte
        assert len(h.q) == left, f"from level {level} the queue went to {len(h.q)}, not {left}"
        await h.pop(left)


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def flush_and_reset_empty_it_at_every_level(dut):
    """One clock with flush, or with rst_n low, and with a push and a pop as
    well, at every fill level: the FIFO is empty after it. The read pointer has
    moved on before that, so clearing the write pointer alone is not enough.
    The FIFO then takes DEPTH bytes and gives them back in order."""
    h = await Harness(dut).start()
    for how in ("flush", "reset"):
        for level in range(DEPTH + 1):
            await h.push(3)
            await h.pop(3)
            await h.push(level)
            await h.step(push=True, pop=True, **{how: True})
            await h.push(DEPTH)
            await h.pop(DEPTH)


CLOCKS = 4000
LEAST = dict(full=300, empty=300, both=500, refused=200, ignored=200, flushed=15)    # of the CLOCKS, in clocks


@cocotb.test(timeout_time=1, timeout_unit="ms")
async def random_traffic_matches_a_queue(dut):
    """CLOCKS clocks of pushes, pops and now and then a flush, from a fixed
    seed. The odds change every 50 clocks, so the FIFO fills, drains and stays
    in between by turns. Every case has to come up often enough to mean
    something."""
    rng = random.Random(16)
    h = await Harness(dut).start()
    for n in range(CLOCKS):
        if n % 50 == 0:
            push, pop = rng.choice([(0.9, 0.2), (0.2, 0.9), (0.6, 0.6)])
        await h.step(push=rng.random() < push, pop=rng.random() < pop, flush=rng.random() < 0.01)
    dut._log.info(f"{CLOCKS} clocks: {dict(h.did)}")
    assert all(h.did[case] >= least for case, least in LEAST.items()), (
        f"too few of a case to mean anything: {dict(h.did)}, and the least is {LEAST}")
