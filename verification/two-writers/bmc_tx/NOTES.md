Written by Claude, as the second writer of this program; see ../README.md.
From the next line on the file is as that writer delivered it.

# Notes, second writer, BMC transmitter

Finished because the tests pass (`try_tx.py`), not because time ran out. 24 words.

## Unclear or silent, and what I chose
"Own knowledge" = from what I remember of USB PD chapter 5, not from definition.md.

- First level of a frame: not in the definition. Own knowledge: the transmitter starts by sending a low level. So the first half of the first bit is low, whatever the host pushed.
- The sheet's "inverse of the half before" has no half before the first bit. Taken as idle = high, which gives the same low start.
- tStartDrive -1..1 us: driving starts at the first bit's first instant (0 us).
- End of a frame: rule listed as NOT FOUND. Own knowledge: a trailing edge closes the last bit. If it falls, hold low; if it rises, hold high for 1 bit time, then drive low. Hold low for at least tHoldLowBMC, then release within tEndDriveBMC of the trailing edge.
- tHoldLowBMC: sources differ (1 us min or 1 us max). Took 1 us as the minimum (T1, own knowledge). If it were a maximum, this program would break it.
- T1's 23 us maximum for tHoldLowBMC: met as well.
- When the trailing edge falls, the low is held for the same total time as in the other case. No limit asks for it to be shorter.
- tInterFrameGap: "tInterFrameCap" read as this, measured from the trailing edge to the next frame's first bit. The program enforces the 25 us minimum itself, since the next frame may already be in the FIFO. The 50 us maximum is met only if that frame is waiting.
- Bit rate: 166.67 clocks is not whole. Took 168 (two equal halves, whole ticks); the error is -0.8 %.
- Rise and fall time, 1.05-1.2 V level: outside the program (pad and board).
- Reading pad 8 back: the sheet offers it; not used, so the level on the wire cannot disturb the frame.
- After CLR: the pad is released first, then the gap is waited out, since CLR does not touch pins.

## Measured on the model (20 ns clock)
| Time | Measured | Limit |
|---|---|---|
| Bit time | 3.36 us, every bit | 3.03 to 3.7 us |
| Rate | 297.6 kbit/s | 270 to 330 |
| Mid-bit edge of a 1 | 1.68 us, exactly half | half way |
| Drive start against first bit | 0 us | -1 to 1 us |
| Trailing edge high, held | 3.36 us (1 bit) | 1 bit (own knowledge) |
| Low hold after a rising trailing edge | 2.40 us | min 1 us |
| Low hold after a falling trailing edge | 5.76 us | min 1, max 23 us |
| Trailing edge to release | 5.76 us | max 23 us |
| Trailing edge to next frame, already queued | 30.72 us | min 25, max 50 us |

Tested: lengths 1 to 40, 100, 101, 2041, 2047, 2048; all frames of 1 to 3 bits;
both final levels; junk above bit K; queued frames; CLR in mid-frame; an
incomplete frame header (nothing driven); the host model at full port speed.

## What the program does not do
- It does not check that the line is idle before it sends (nTransitionCount, tTransitionWindow).
- No preamble, symbols, CRC or GoodCRC timing: the host's.
- An empty FIFO in mid-frame is not detected: the current half bit stretches, driven, until a byte comes.
- It reports nothing to the host.
- If the first byte has K = 1, the second must be in the FIFO about 216 clocks after the frame starts. A host pushing one byte per 196 clocks just makes it; one that alternates pushes and pops must push ahead.

## Files opened
TASK.md, definition.md, sheet.md, isa-v0.md, isa-v1.md, mockingbird/isa.py,
mockingbird/asm.py, mockingbird/model.py; my own second.s, try_tx.py, NOTES.md.
Python imported mockingbird/__init__.py (size listed, not read).
Nothing outside this folder was opened. (`ls -la` of this folder showed the
parent's own entry, no names in it.)

## Commands run
ls, cat, wc, cat with a here-document to write files, `/tmp/venv/bin/python`
on try_tx.py (under `time`), and python3 for the assembly check.
