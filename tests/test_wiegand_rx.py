"""Model tests for programs/wiegand_rx.s, the controller's side of a card
reader's two lines. Written by Claude, like the program; see
docs/ai-use.md.

The sender is a few lines in mockingbird/wiegand.py: a pulse of a given
length on D0 or D1 at the start of every period. The runs are at the
program's own CLKDIV 100, a tick of 2 us, mostly with pulses 200 us apart,
the shortest that readers use, so that a frame is short. One test takes
the lines of programs/wiegand_tx.s instead.

What is not here: a real reader's edges and the noise of a long cable; no
reader has been on the pins. The chip test is test/test_wiegand_dali_chip.py.
"""
from bench import Run, readback, source
from mockingbird import asm, isa, wiegand

SOURCE = source("wiegand_rx")
D0, D1 = 0, 1
US = 50                                     # clocks
CARD = wiegand.frame26(123, 45678)


def received(bits, low=50 * US, period=200 * US, shift=0, pop=True):
    d0, d1 = wiegand.lines(bits, low, period, lead=300 + shift, tail=1500)
    r = Run(SOURCE, pop=pop, idle={D0: 1, D1: 1})
    r.clock(levels={D0: d0, D1: d1})
    return r


def test_the_file():
    prog = asm.assemble(SOURCE)
    assert len(prog.words) == 9
    assert "Written by Claude; see docs/ai-use.md" in SOURCE
    assert prog.cfg == {"SHIFT": 0, "CLKDIV": 100}


def test_a_card():
    """26 pulses of 50 us, 200 us apart: 26 bytes, a 1 for every pulse on
    D0 and a 2 for every pulse on D1. The host's helper makes the bits of
    them and checks the two parity bits."""
    r = received(CARD)
    assert r.rx == [2 if bit == "1" else 1 for bit in CARD]
    assert wiegand.bits(r.rx) == CARD and wiegand.parse26(wiegand.bits(r.rx)) == (123, 45678, True)


def test_the_ends_of_what_readers_send():
    """Pulses of 20 and of 100 us, 200 us and 2 ms apart."""
    assert wiegand.bits(received(CARD, low=20 * US).rx) == CARD
    assert wiegand.bits(received(CARD, low=100 * US).rx) == CARD
    assert wiegand.bits(received("10110010", low=20 * US, period=2000 * US).rx) == "10110010"
    assert wiegand.bits(received("10110010", low=100 * US, period=2000 * US).rx) == "10110010"


def test_the_shortest_pulse_and_the_shortest_gap():
    """Measured, and pinned from both sides. The program looks every 4
    ticks, 400 clocks: a pulse of 400 clocks, 8 us, is seen wherever it
    falls, and one of 399 is missed at some places. Between two pulses
    the lines have to be high for 4 us; with 2 us a pulse is lost."""
    bits = "0110100111"
    shifts = range(0, 400, 7)
    assert all(wiegand.bits(received(bits, low=400, period=4000, shift=shift).rx) == bits for shift in shifts)
    assert not all(wiegand.bits(received(bits, low=399, period=4000, shift=shift).rx) == bits for shift in shifts)
    shifts = range(0, 400, 13)
    assert all(wiegand.bits(received(bits, low=1000, period=1200, shift=shift).rx) == bits for shift in shifts)
    assert not any(wiegand.bits(received(bits, low=1000, period=1100, shift=shift).rx) == bits for shift in shifts)


def test_both_lines_low_at_once_is_a_three():
    """A fault of the wiring: both lines go low in the same clock. The
    host gets one byte, a 3, which the helper shows as a '?'."""
    r = Run(SOURCE, pop=True, idle={D0: 1, D1: 1})
    low = [1] * 500 + [0] * 2500 + [1] * 2000
    r.clock(levels={D0: low, D1: low})
    assert r.rx == [3] and wiegand.bits(r.rx) == "?"


def test_a_line_stuck_low_is_one_byte():
    """D0 held low for 20 ms: one byte, not a stream of them. When the
    line is high again the next pulses are read."""
    r = Run(SOURCE, pop=True, idle={D0: 1, D1: 1})
    r.clock(levels={D0: [1] * 500 + [0] * 1_000_000 + [1] * 1000, D1: [1] * 1_001_500})
    assert r.rx == [1]
    d0, d1 = wiegand.lines("101", 50 * US, 200 * US, tail=1500)
    r.clock(levels={D0: d0, D1: d1})
    assert r.rx == [1, 2, 1, 2]


def test_a_host_that_does_not_pop_gets_sixteen_bytes_and_rx_ovf():
    """26 pulses and a host that does not pop: 16 bytes are in the FIFO,
    the other 10 are dropped and RX_OVF is set. The program has not
    stopped: after the host has popped, a pulse is a byte again."""
    r = received(CARD, pop=False)
    assert r.e.rx_ovf and r.rx == []
    r.host.pop = True
    r.clock(20 * 400, levels={D0: [1], D1: [1]})
    assert wiegand.bits(r.rx) == CARD[:16]
    d0, d1 = wiegand.lines("01", 50 * US, 200 * US, tail=1500)
    r.clock(levels={D0: d0, D1: d1})
    assert wiegand.bits(r.rx) == CARD[:16] + "01"


def test_the_lines_of_the_transmitter():
    """programs/wiegand_tx.s at CLKDIV 250, where its pulse is 15 us and
    a bit 400 us, sends a card; its two pads go to this program's two
    pins, and the card comes out."""
    tx = Run(source("wiegand_tx"), CLKDIV=250)
    tx.send(*wiegand.fifo(CARD)).clock(27 * 80 * 250 + 3000, device=readback([8, 9]))
    d0, d1 = ([level if drives else 1 for level, drives in zip(tx.out(pad), tx.oe(pad))] for pad in (8, 9))
    r = Run(SOURCE, pop=True, idle={D0: 1, D1: 1})
    r.clock(levels={D0: d0, D1: d1})
    assert wiegand.parse26(wiegand.bits(r.rx)) == (123, 45678, True)


def test_a_clr_between_two_pulses():
    r = Run(SOURCE, pop=True, idle={D0: 1, D1: 1})
    d0, d1 = wiegand.lines("11", 50 * US, 200 * US, lead=300, tail=700)
    r.clock(levels={D0: d0, D1: d1})
    r.clr()
    d0, d1 = wiegand.lines("001", 50 * US, 200 * US, lead=300, tail=1500)
    r.clock(levels={D0: d0, D1: d1})
    assert wiegand.bits(r.rx) == "11001"


def test_it_moves_no_pad_and_reads_two_pins():
    r = received(CARD)
    assert r.moved() == ""
    assert r.used() == ["IN", "WAIT"]


def test_after_a_longer_program_it_stays_in_its_own_words():
    """The 64 words hold another program first: it stays in word 0, and
    each of its other 63 words would drive pin 3 high. With RUN = 0 this
    program is loaded over the first 9 words and reads a card: pin 3
    never moves, so no word past the program's last was executed."""
    r = Run("hold:  JMP  hold\n" + "\n".join(["       SETP PIN 3, 1"] * 63), pop=True, idle={D0: 1, D1: 1})
    r.clock(50)
    r.e.host_cfg(isa.CFG["CTRL"], 0)
    r.chip.load(asm.assemble(SOURCE))
    r.chip.start()
    d0, d1 = wiegand.lines(CARD, 50 * US, 200 * US, lead=300, tail=1500)
    r.clock(levels={D0: d0, D1: d1})
    assert wiegand.bits(r.rx) == CARD
    assert not any((out >> 3) & 1 for out, _ in r.chip.trace), "pin 3 went high: a word of the earlier program ran"
