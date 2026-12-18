"""Links between engines and the RX_OVF clear, in the model."""
from pathlib import Path

from mockingbird import asm, isa, model, uart

PROGS = Path(__file__).resolve().parents[1] / "programs"
ECHO = asm.assemble("loop: PULL\n      MOV ISR, OSR\n      PUSH\n      JMP loop\n")
CHAIN = 4 * isa.FIFO_DEPTH + 2      # bytes in two linked echo engines when everything is full: 4 FIFOs, one byte in each engine


def echo_chip(links, running):
    """Four engines, the first three loaded with an echo program.
    links is {destination: source}."""
    chip = model.Chip(nengines=4)
    for eng in range(3):
        chip.load(ECHO, eng=eng, CLKDIV=1)
    for dst, src in links.items():
        chip.engines[dst].host_cfg(isa.CFG["LINK"], isa.LINK_EN | src)
    for eng in running:
        chip.start(eng)
    return chip


def fill(chip, eng=0):
    """Push 1, 2, 3... until a push is refused. -> the bytes that went in."""
    sent = []
    for b in range(1, CHAIN + 2):       # one push more than the longest chain holds: a refusal ends it before that
        if not chip.engines[eng].push(b):
            break
        sent.append(b)
        chip.clock(20)
    return sent


def drain(chip, eng):
    got = []
    for _ in range(CHAIN + 8):          # more pops than there are bytes: an engine started just now has none at first
        b = chip.engines[eng].pop()
        if b is not None:
            got.append(b)
        chip.clock(20)
    return got


def test_a_link_moves_bytes_and_loses_none_when_everything_backs_up():
    chip = echo_chip({1: 0}, running=(0, 1))
    sent = fill(chip)
    assert len(sent) == CHAIN           # the push after these was refused
    e0, e1 = chip.engines[:2]
    assert [len(f) for f in (e0.tx, e0.rx, e1.tx, e1.rx)] == [isa.FIFO_DEPTH] * 4   # all four FIFOs are full
    assert drain(chip, 1) == sent


def test_the_host_is_refused_on_both_ends_of_a_link():
    chip = echo_chip({1: 0}, running=())
    e0, e1 = chip.engines[:2]
    e0.rx.append(0x33)                  # a byte waiting in the source RX FIFO, engines stopped
    assert e1.status() & isa.ST_TX_FULL and not e1.push(0x11)
    assert not e0.status() & isa.ST_RX_VALID and e0.pop() is None
    e1.host_cfg(isa.CFG["LINK"], 0)     # link off: both FIFOs belong to the host again
    assert not e1.status() & isa.ST_TX_FULL and e1.push(0x11)
    assert e0.status() & isa.ST_RX_VALID and e0.pop() == 0x33


def test_the_higher_engine_wins_a_shared_source_and_nothing_is_split():
    chip = echo_chip({1: 0, 2: 0}, running=(0, 1))      # engine 2 linked but stopped
    sent = fill(chip)
    assert len(sent) == 3 * isa.FIFO_DEPTH + 1      # 3 full FIFOs, and one byte inside engine 0
    assert len(chip.engines[2].tx) == isa.FIFO_DEPTH    # engine 2 got bytes while its own TX FIFO had room, and is full
    assert not chip.engines[1].tx and not chip.engines[1].rx
    chip.engines[2].host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN)
    assert drain(chip, 2) == sent
    assert drain(chip, 1) == []
    chip.engines[2].host_cfg(isa.CFG["LINK"], 0)
    assert chip.engines[0].push(0x71)
    chip.clock(40)
    assert drain(chip, 1) == [0x71] and drain(chip, 2) == []


def test_a_link_moves_one_byte_per_clock_from_the_state_before_the_clock():
    chip = echo_chip({1: 0}, running=())
    e0, e1 = chip.engines[:2]
    e0.rx.extend([1, 2, 3])
    chip.clock()
    assert list(e0.rx) == [2, 3] and list(e1.tx) == [1]
    chip.clock(2)
    assert not e0.rx and list(e1.tx) == [1, 2, 3]


def test_an_engine_may_link_to_itself():
    chip = echo_chip({2: 2}, running=())
    e = chip.engines[2]
    e.rx.append(0x5A)
    chip.clock()
    assert not e.rx and list(e.tx) == [0x5A]
    assert not e.push(1) and e.pop() is None        # both of its FIFOs are closed to the host


def test_ctrl_bit_2_clears_rx_ovf_and_nothing_else():
    div = 4
    cpb = 8 * div
    prog = asm.assemble((PROGS / "uart_rx.s").read_text())
    chip = model.Chip()
    rx = prog.pins["RX"]
    chip.set_input(rx, 1)
    chip.clock(4)
    chip.load(prog, CLKDIV=div)
    chip.start()
    e = chip.engines[0]
    n = isa.FIFO_DEPTH
    sent = list(range(0x41, 0x41 + n + 2))          # two more than the RX FIFO holds
    frames = [s for b in sent for s in uart.waveform(b, cpb)]
    for level in [1] * cpb + frames + [1] * 2 * cpb:
        chip.set_input(rx, level)
        chip.clock()
    assert e.status() & isa.ST_RX_OVF and len(e.rx) == n
    pc = e.pc
    e.host_cfg(isa.CFG["CTRL"], isa.CTRL_RUN | isa.CTRL_CLR_OVF)
    assert not e.status() & isa.ST_RX_OVF and e.status() & isa.ST_RUNNING
    assert list(e.rx) == sent[:n] and e.pc == pc    # the bytes that came first are still there
