"""MIDI on the UART programs as they shipped. Written by Claude; see
docs/ai-use.md. No program is new here: MIDI is 8N1 at 31250 baud, and
programs/uart_tx.s and programs/uart_rx.s count 8 ticks a bit, so CLKDIV
200 gives that rate exactly, where the usual 115200 baud is 0.47 % off.

The transmitter's line is read by the reader of mockingbird/framed.py and,
where sigrok-cli is installed, by sigrok's uart and midi decoders, which
name the messages. The receiver takes a stream of messages with status
bytes left out and real-time bytes between data bytes, as MIDI allows, from
senders 1 % slow and fast, the tolerance of the MIDI specification.

What is not here: MIDI's current loop, the opto-isolator a MIDI input
needs, or any instrument on the pins.
"""
import shutil
import subprocess

import pytest

from bench import Run, hexes, source
from mockingbird import framed, isa

MIDI_DIV = 200                          # 50 MHz / (8 ticks * 31250 baud)
BIT = 8 * MIDI_DIV                      # 1600 clocks, 32 us
TX, RX = 0, 1
SIGROK = shutil.which("sigrok-cli")
# note on, note off, a control change, a program change, a pitch bend, and a system exclusive message
SONG = [0x90, 0x3C, 0x64, 0x80, 0x3C, 0x40, 0xB0, 0x07, 0x7F, 0xC1, 0x05, 0xE0, 0x00, 0x40, 0xF0, 0x7E, 0x7F, 0x09, 0x01, 0xF7]


def test_the_rate_is_exact():
    assert isa.clkdiv_for(50_000_000, 31250, 8) == (MIDI_DIV, 31250.0, 0.0)


def test_messages_out_of_the_transmitter():
    """Twenty bytes pushed by a paced host: each is a start bit, eight bits
    and a stop bit of 1600 clocks, back to back."""
    r = Run(source("uart_tx"), CLKDIV=MIDI_DIV)
    r.send(*SONG).clock(21 * 10 * BIT)
    tx = r.out(TX)
    got = framed.read(tx[tx.index(1):], BIT)
    assert [e[:2] for e in got] == [("byte", b) for b in SONG], got[:3]
    assert {b[2] - a[2] for a, b in zip(got, got[1:])} == {10 * BIT}


@pytest.mark.skipif(SIGROK is None, reason="sigrok-cli is not installed")
def test_the_messages_are_named_by_sigrok(tmp_path):
    """sigrok's uart decoder at 31250 baud and its midi decoder on top."""
    r = Run(source("uart_tx"), CLKDIV=MIDI_DIV)
    r.send(*SONG).clock(21 * 10 * BIT)
    tx = r.out(TX)
    tx = tx[tx.index(1):]
    text, was = ["$timescale 1 ns $end", "$scope module pins $end", "$var wire 1 tx tx $end", "$upscope $end", "$enddefinitions $end"], None
    for t, now in enumerate(tx):
        if now != was:
            text += [f"#{t * 20}", f"{now}tx"]
            was = now
    vcd = tmp_path / "midi.vcd"
    vcd.write_text("\n".join(text + [f"#{len(tx) * 20}"]) + "\n")
    run = subprocess.run([SIGROK, "-i", str(vcd), "-I", "vcd", "-P", "uart:tx=tx:baudrate=31250,midi", "-A", "midi"],
                         capture_output=True, text=True, timeout=60)
    said = [line.split(": ", 1)[1] for line in run.stdout.splitlines()]
    assert run.stderr == "" and said[:4] == [
        "Channel 1: note on (note = 60 'C4', velocity = 100)",
        "Channel 1: note off (note = 60 'C4', velocity = 64)",
        "Channel 1: control change 'channel volume MSB (formerly main volume)' (param = 0x7f)",
        "Channel 2: program change to instrument 6 (assuming Electric Piano 2)"], said
    assert said[4:] == ["Channel 1: pitch bend change 0x00 0x40 (8192)",
                        "system exclusive: for 'Universal Non-Realtime' with payload 0x7f 0x09 0x01 "], said[4:]


@pytest.mark.parametrize("percent", [-1.0, 0.0, 1.0])
def test_a_stream_into_the_receiver(percent):
    """A keyboard's stream: note on with running status (the status byte
    left out of the second and third note), a timing clock byte 0xF8 in
    the middle of a message, and an idle line between some bytes. The
    sender is 1 % slow, exact, or 1 % fast, which is what MIDI allows."""
    stream = [0x90, 0x3C, 0x64, 0x3E, 0x64, 0xF8, 0x40, 0x64, 0x80, 0x3C, 0xF8, 0x00, 0xFE] * 4
    bit, levels, t = BIT * (1 - percent / 100), [1] * 3000, 3000.0
    for k, byte in enumerate(stream):
        for b in [0] + [(byte >> i) & 1 for i in range(8)] + [1] + [1] * (5 * (k % 3 == 2)):
            n = round(t + bit) - round(t)
            t += bit
            levels += [b] * n
    r = Run(source("uart_rx"), pop=True, CLKDIV=MIDI_DIV, idle={RX: 1})
    r.clock(levels={RX: levels + [1] * 4000})
    assert r.rx == stream and not r.e.status() & isa.ST_RX_OVF, hexes(r.rx)
