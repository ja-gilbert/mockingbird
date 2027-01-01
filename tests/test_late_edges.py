"""Every program that looks at a pin, with each input edge seen up to one clock
late, at random. Written by Claude; see docs/ai-use.md.

A line from outside moves when it wants. An edge that comes just at a clock of
the chip is caught by this clock or by the next, and nobody can say by which:
the two flip-flops in src/project.v only make sure that every engine sees the
same. So of two lines that move together, one may be seen a clock before the
other. In most of the other tests an input moves right after a clock. In a few
it moves at a place between two clocks that the test chooses: the line of
tests/test_eth_rx.py, the quarter clocks of tests/test_uart_fast.py and
tests/test_usb.py, the host's pins in test/test_host_timing_chip.py. In all of
them the clock that follows an edge catches it. Here a coin decides, for every
edge on every pin, between the next clock and the one after it.

The tests are those of the programs, taken from their own files: the ones that
check what a program reads, or what it does with a device, at the speeds that
its header gives. Not here are those that hold a moment or the last value that
works to the clock. An edge right after a clock is the one that waits longest
to be caught, so their numbers have that wait in them, and the coin would add
the same clock a second time. One more is not here, for another reason:
test_clr_in_the_middle_of_traffic of tests/test_i2c_target_program.py. In
some of its runs the controller sets SDA 40 ns before SCL rises, where the
standard asks for 100, and with the coin the target reads a wrong bit in one
of them. With 100 ns that run passes.

The Ethernet receiver has its line in nanoseconds, at any place between two
clocks, and an edge there is caught by the clock that follows it. So only its
tests with a sender at the chip's own speed are here: all its edges come at
one place, and the worst is at the clock. With a sender that is a little off
the edges come at every place, and the coin would count a clock twice there
too. For that sender its own file moves every edge by 8.2 ns either way.

The RTL needs no run of its own for this. To the chip a late edge is an edge
that came a clock later, and the proof in verification/model covers every
input.

What this does not show. The tests look at what a program reads and sends,
not at the clock at which the chip sees an edge: only the first test below
does that. And some see few late edges, a single one in a case of the NES
pad and in one of the Wiegand sender. The last test asks for no more than one
in each.
"""
import importlib
import random
import re
from pathlib import Path

import pytest

import test_spi_master_miso as miso
from mockingbird import asm, isa, model

TESTS = Path(__file__).resolve().parent
PROGRAMS = sorted((TESTS.parent / "programs").glob("*.s"))
RAN = {}                                # a test that has run here: (the programs it loaded, the edges that came late in it)

# file in tests/: its tests that run here too, without the "test_" in front
HERE = {
    "test_bmc_rx": "power_delivery_packets edges_that_are_moved",
    "test_bmc_tx": "frame_after_frame",
    "test_can": "rx_reads_what_is_on_the_bus rx_every_alignment two_transmitters_contend transmitter_listener_and_node",
    "test_capture": "the_shortest_phase periods_and_duty_cycles_against_sigrok",
    "test_cec_tx": "a_message_to_one_follower a_message_to_all a_message_to_all_that_is_refused nobody_acknowledges",
    "test_centronics": "bytes_reach_the_printer",
    "test_dali": "six_frames_from_a_paced_host",
    "test_dali_query": "every_answer",
    "test_dht22": "a_reading",
    "test_dmx512_rx": "a_frame frame_after_frame",
    "test_ds18b20_check": "sensors_with_the_recorded_codes_and_times",
    "test_eth_port": "a_port_takes_turns two_frames_come_in_without_a_turn a_frame_that_comes_in_during_the_turn",
    "test_eth_rx": "the_longest_frame a_host_that_comes_late one_frame_for_each_byte_from_the_host inside_a_frame bits_left_over",
    "test_gamepad": "an_nes_pad an_snes_pad",
    "test_hx711": "the_conversions the_gain",
    "test_i2c_late_target": "write_program_takes_the_acks_of_a_target_that_answers_at_any_time_before_scl_is_high",
    "test_i2c_line_check": "a_target_that_holds_the_clock the_host_that_comes_late",
    "test_i2c_read": "clock_stretching read_with_a_repeated_start",
    "test_i2c_target_program": "transfers random_traffic clock_pulses_between_a_stop_and_a_start",
    "test_i2s_rx": "random_samples",
    "test_ir_nec": "a_frame_in_ticks",
    "test_ir_nec_rx": "a_frame a_key_held_down",
    "test_jtag": "the_session scans_of_every_length",
    "test_lin_listen": "only_its_identifier responses_of_one_to_eight_data_bytes",
    "test_lin_slave": "responses_of_one_to_eight_data_bytes delimiters_and_spaces_in_the_header",
    "test_manchester": "rx_every_alignment_and_frame_length through_both_programs_on_two_engines",
    "test_mdio_controller": "reads_and_writes every_bit_pattern_survives",
    "test_microwire": "a_read a_write_and_its_status an_erase every_byte_of_a_part",
    "test_onewire": "the_session_of_the_brief commands_of_1_to_8_slots",
    "test_pdm_rx": "the_bits_of_the_microphone",
    "test_ps2": "a_long_pause_between_frames",
    "test_ps2_parity": "a_host_that_is_late many_wrong_frames_then_a_good_one",
    "test_ps2_timeout": "the_corners_of_the_table good_and_wrong_frames_mixed a_host_that_is_late",
    "test_ps2_tx": "both_directions_on_one_pair_of_wires",
    "test_pulse_width": "three_measurements_one_after_the_other",
    "test_quadrature": "at_8_ticks_every_walk_is_followed with_a_host",
    "test_rc5_rx": "every_command_and_address",
    "test_spi_parts": "a_page_is_written_and_read_back",
    "test_spi_target": "bytes_both_ways_in_one_frame bytes_keep_their_order_across_frames long_transfer_at_the_host_port_rate"
                       " mosi_margin_at_the_claimed_speed",
    "test_swd": "the_session_of_the_brief a_long_run_back_to_back a_refused_packet",
    "test_uart_fast": "rx_back_to_back_at_every_quarter_clock",
    "test_uart_rx_parity": "every_alignment_against_the_tick",
    "test_uart_tolerance": "window_at_clkdiv_8",
    "test_usb": "rx_every_alignment rx_the_standards_two_ends a_setup_stage_with_an_answer transmitter_and_listener_on_the_same_pads",
    "test_wiegand_rx": "a_card both_lines_low_at_once_is_a_three",
    "test_wiegand_tx": "a_card other_lengths",
}
for file, names in HERE.items():
    for name in names.split():
        globals()[f"{file}_{name}"] = getattr(importlib.import_module(file), f"test_{name}")


class LatePins(model.Pins):
    """The inputs of the chip, with a coin for every edge that the first
    flip-flop meets: caught by this clock, or by the next one and no later."""
    coin, held, late = None, 0, 0

    def sync(self):
        moved = self.inp ^ self.s1
        self.held = moved & ~self.held & self.coin.getrandbits(isa.NPINS) if moved else 0
        self.s2, self.s1 = self.s1, self.inp ^ self.held
        if self.held:
            LatePins.late += bin(self.held).count("1")


@pytest.fixture(autouse=True)
def late(monkeypatch, request):
    """The coin for every test of this file. Afterwards RAN has what the test
    loaded into the chip and how many edges came late in it."""
    loaded, load = [], model.Chip.load
    monkeypatch.setattr(LatePins, "coin", random.Random(1))
    monkeypatch.setattr(LatePins, "late", 0)
    monkeypatch.setattr(model, "Pins", LatePins)
    monkeypatch.setattr(model.Chip, "load", lambda chip, prog, *more, **cfg: (loaded.append(tuple(prog.words)), load(chip, prog, *more, **cfg))[1])
    yield
    RAN[request.node.name] = (loaded, LatePins.late)


def test_an_edge_is_seen_at_once_or_a_clock_later():
    """Two lines that move together, 400 times, at least three clocks apart:
    each edge is there after two clocks, as always, or after three. Both
    happen, on each line without regard to the other, and nothing else."""
    pins, rng, seen, level = model.Pins(), random.Random(7), [], 0
    for _ in range(400):
        level ^= 1
        pins.set_input(3, level)
        pins.set_input(12, level)
        after = {}
        for clock in range(1, 4 + rng.randrange(3)):
            pins.sync()
            for pin in (3, 12):
                if pins.s2 >> pin & 1 == level:
                    after.setdefault(pin, clock)
        assert pins.s2 == (level << 3 | level << 12)
        seen.append((after[3], after[12]))
    assert set(seen) == {(2, 2), (2, 3), (3, 2), (3, 3)} and all(seen.count(both) > 60 for both in set(seen))


@pytest.mark.parametrize("mode,div", miso.CASES)
def test_an_spi_device_that_answers_one_clock_inside_the_limit(mode, div):
    """The four SPI controllers with every bit on MISO one clock before the
    last at which it is still read right, so that a late edge comes just in
    time."""
    got, _, _, _ = miso.transfer(mode, div, miso.LIMIT[mode][div] - 1)
    assert got == miso.ANSWER


def test_no_program_is_named_here():
    """verification/wrong-programs takes a file in tests/ that has a program's
    name as a word for a test of that program, and would run this whole file
    for every wrong version of it."""
    text = Path(__file__).read_text()
    assert not [path.stem for path in PROGRAMS if re.search(rf"\b{path.stem}\b", text)]


def test_every_program_that_looks_at_a_pin_is_here():
    """WAIT, IN PIN, JMP PIN and CRC PIN look at a pin. Each program that has
    one was loaded, as it is in programs/, by a test above in which an edge
    came late, and no test above went without a late edge. For a new program
    add a line to the table. This is the last test, and it needs the others:
    run the whole file."""
    tests = [name for name, test in globals().items() if name.startswith("test_") and test is not test_every_program_that_looks_at_a_pin_is_here]
    assert not [name for name in tests if not any(case.split("[")[0] == name for case in RAN)], "run the whole file"
    assert not [case for case, (loaded, late) in RAN.items() if not late and "no_program_is_named" not in case]
    seen = {words for loaded, late in RAN.values() if late for words in loaded}
    looks = [path for path in PROGRAMS if re.search(r"^[^;\n]*\b(WAIT|IN|JMP|CRC)\b[^;\n]*\bPIN\b", path.read_text(), re.M)]
    assert not [path.stem for path in looks if tuple(asm.assemble(path.read_text()).words) not in seen]
