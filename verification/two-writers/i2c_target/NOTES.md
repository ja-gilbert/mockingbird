Written by Claude, as the second writer of this program; see ../README.md.
From the next line on the file is as that writer delivered it.

# Notes: I2C target, second writer

Stopped because the tests pass (`try_all.py`), inside the 60 minutes.
`second.s` is 64 words: both pages are full. CLKDIV 1 (20 ns a tick).

## Unclear or silent places, and the reading chosen

- "Holds SDA for a little after it sees SCL fall": no number is given. From my
  own knowledge of the protocol (300 ns to bridge the falling edge) I chose at
  least 300 ns.
- tHD;DAT / tVD maxima do not apply when stretching: so ACK and the first bit
  of each read byte are always sent under a stretch.
- Set-up before the release of a stretched SCL: the 1250 ns of a Fast-mode
  device in a Standard-mode system is used at both speeds, since the program
  cannot know the bus speed.
- When SCL is held for a full RX FIFO: the sheet does not say at which clock.
  Chosen: after the 8th bit, before the ACK, so an acknowledged byte is
  always already in the FIFO.
- When a read byte is taken from the TX FIFO: chosen after the ACK of the
  address or of the byte before, never ahead. A byte whose clocks a controller
  breaks off with START or STOP has been taken and is gone.
- STOP or START in the middle of a byte: the unfinished byte is dropped, the
  host gets nothing of it.
- Clocks after a STOP or a NACK with no new START: ignored.
- General call (address 0) and 10-bit addresses: not named, so not acknowledged.
- The host gets no mark for STOP or repeated START: the sheet names none.
- RUN alone after a reset would start at word 0, not START. The program needs
  RUN | CLR.

## Measured on the model (1 clock = 20 ns)

| What | Measured | Limit |
|---|---|---|
| Any SDA change of the target after SCL falls, least | 15 clocks, 300 ns | 0 |
| Read bits 2 to 8 and release for the 9th, SDA valid after SCL falls (tVD;DAT) | 16 to 21 clocks, 320 to 420 ns | 900 ns Fast, 3450 ns Standard |
| SDA change (ACK, first read bit) after SCL falls, SCL stretched | up to 27 clocks, 540 ns, same table maxima | not applied when stretching |
| Target pulls SCL after it falls | 8 to 24 clocks, 160 to 480 ns | before tLOW min, 1300 ns |
| SDA valid before the release of SCL (stretch) | 64 to 69 clocks, 1280 to 1380 ns | 1250 ns |
| Target lets SCL go after its fall, FIFOs ready | 79 to 91 clocks, 1.58 to 1.82 us | none |
| Shortest low, with 0.6 us high | 24 clocks, 480 ns | 1300 ns |
| Shortest high, with 1.3 us low | 3 clocks, 60 ns | 600 ns |
| Shortest tHD;STA / tSU;STA / tSU;STO / tBUF | 15 / 2 / 1 / 13 clocks | 30 / 30 / 30 / 65 |
| Slowest clock tried | 500 Hz | 0 |

The rows on the shortest low and high hold only for a controller that waits
for SCL to rise (stretching). The stretch happens at every ACK and at the
first bit of each read byte, FIFOs ready or not. A 100 kHz controller does not
see it (low 4.7 us). At 400 kHz it can lengthen those lows (1.3 us at the
least) by up to about 0.5 us. In between the target does not touch SCL.
Times are at the pads with ideal edges. In the bench a rise can be late
(0.3 us Fast, 1 us Standard); slow falls and thresholds are not modelled.

## What the program does not do

- START and STOP are not looked for in two places: the ACK clock of a byte it
  receives (it holds SDA low itself, so the wire cannot show one), and a read
  bit that it sends as 0 (same reason). Everywhere else both are seen, also in
  the middle of a byte.
- It cannot work with a controller that ignores clock stretching at 400 kHz.
- No spike filter. SDA seen falling about 2 clocks (40 ns) or more before SCL
  can be taken as a START.
- No time-out: SCL is held as long as a FIFO blocks (no SMBus time-out).
- Reads of a stopped or absent host hang the bus, as the sheet asks.

## Tests

- `try_bus.py`: the bench: controller, open-drain wires, late rises, and a
  check that the target moves SDA, and starts a stretch, only with SCL low.
- `try_all.py`: writes, reads, combined transfers at the limits of both modes;
  all 254 foreign address bytes; START and STOP after every bit of address,
  write, foreign and read bytes; START then STOP; clocks without START; full
  RX and empty TX FIFO; 60 random sessions; the limits in the table.
- `try_broken.py`: seven deliberate errors in the program; the bench caught all.

## Files opened, commands run

Read: TASK.md, definition.md, sheet.md, isa-v0.md, isa-v1.md,
mockingbird/__init__.py, isa.py, model.py, asm.py. Nothing outside this folder
was opened (/tmp/venv/bin/python was run, not looked into).
Commands: ls, cat, cd, time, timeout, rm (`__pycache__`), and that Python on
the assembler and on my tests.
`try_broken.py` makes and removes a folder `broken_tmp` here.
