Written by Claude, as the second writer of this program; see ../README.md.
From the next line on the file is as that writer delivered it.

# NOTES: UART receiver with parity, second program

Finished because the tests pass, inside the 45 minutes. 21 words.

## Unclear or silent, and what I chose
- Centre of the start bit: U3 says 7 1/2 of 16 clocks, U4 says 8. Mine is 6 to 7 ticks of 14 after the edge plus the synchronizer, 6.9 to 8 of 16.
- Clock: 16 per bit is not required by the sheet; 14 ticks x CLKDIV 31 = 434 clocks (115207 baud, +0.006 %).
- Low start pulses between 0.43 and 0.5 bit: accepted or not depending on the divider phase.
- Framing error and break pull apart ("resynchronize" against "wait for marking"). A frame with all samples 0 (data, parity, stop) is a break: wait for high in two samples, then a start edge. Any other stop bit of 0 is taken as the next start bit.
- "Two RCLK samples" of marking: two samples one tick (1.14 RCLK) apart.
- "samples this start bit twice": first sample is the stop sample, second is 10 ticks (0.71 bit) later; if high by then, it was no start. The definition gives no distance. 8 ticks was tried first; 10 lets a sender up to 1.0 % slow recover after a stop bit of 0 and one high bit.
- Break: the 16550 loads one zero character with a flag. The sheet says stop 0 pushes nothing, so no byte.
- Errors with a flag against dropped: the sheet wins, dropped, host not told.
- Wrong parity with a good stop bit: dropped, next start edge looked for at once.
- Line low when the engine starts: silent; it waits for a high line first.
- Bytes that a full FIFO refuses: PUSH NOBLOCK, as the sheet says.
- Own knowledge used: the usual cause of the resynchronise rule (next start bit arriving early).

## Measured on the model (try_rx.py, try_after_bad.py)
- Back-to-back frames, 60 per run, 11 byte patterns, 5 phases, steps of 0.1 % in bit time:
  slowest sender 452.26 clocks per bit, 110557 baud (-4.03 %); fastest 417.10 clocks, 119875 baud (+4.06 %).
  The scan starts at 2.0 % and goes outward to the first failure; nominal speed is tested separately.
- Low pulse: always refused up to 0.432 bit, always accepted from 0.500 bit.
- Stop bit of 0, one high bit, next frame: read for bit times -4.0 % to +1.0 % (steps of 0.5 %).
- Short stop bit (next start edge early): the early frame is read for stop bits of 0.25 bit and longer.
- Stop bit of 0 with the next frame directly after it (no high bit): see the last line of try_after_bad.py's output:
  stop 0 and the next frame with no high bit: 208 cases, next frame not read 4, wrong byte pushed 2; the frame after 12 high bits always read
- Breaks of 11 to 100 bits: no byte, the next frame is read after 1 high bit.

## What it does not do
- No error report of any kind, no break report, no 7-bit, odd or stick parity, no second stop bit check.
- One sample per bit, no majority vote.
- After a stop bit of 0 it may lose the next frame, or push a wrong byte that happens to pass parity.
- Tested on the model only, with clean edges.

## Files opened, commands run
- Opened: TASK.md, definition.md, sheet.md, isa-v0.md, isa-v1.md, mockingbird/isa.py, asm.py, model.py; my own second.s, try_rx.py, try_after_bad.py, NOTES.md. __init__.py was only counted with wc and imported. Nothing outside the folder.
- Commands: rm (one temporary file of mine), cd, ls, cat, wc, sed, tail, time, wait, the allowed Python on my files, and system python3 once for the assembler check.
