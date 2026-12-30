Written by Claude, as the second writer of this program; see ../README.md.
From the next line on the file is as that writer delivered it.

# Notes, second RC-5 receiver

31 words. Stopped because the program passes its tests, before the 45 minutes.

## Unclear or silent places, and the reading chosen
- Which half has the burst: no primary source. Taken from S1's "low to high is 1", read as the carrier envelope, and from my own knowledge of RC-5: 1 = space then burst, so RX is high then low.
- P1's "1.5 bits" of start part: the first half of S1 is silence and cannot be seen; the first falling edge is the middle of S1.
- Bit time: 1.778 ms (P1, S1). The "3.28 x TOSC" is ignored as an OCR loss.
- Second start bit 0 (extended RC-5; definition: not found): accepted, given like any other bit.
- Tolerances: none in the definition, so sampled at 0.75 T, for equal room for longer and shorter bursts.
- Idle before a frame: not stated; 2 T of high is asked, more than any high run inside a frame. The 50 T between repeats is far more.
- Broken-off frame: no byte at all. Given up when no middle edge comes within 1 T after the sample.
- Last bit: counted only when its middle edge has been seen.
- Spike at rest: ignored if RX is high again after 0.19 T.
- Noise: whatever has 14 good-looking bits is given to the host as a frame.
- Only one place free in the RX FIFO: byte 1 goes in, byte 2 is dropped with RX_OVF. The host has to CLR to be back in step.
- Carrier, duty factor, debounce: not visible at RX, not used.

## Measured on the model (steps of 0.01 T, 12 frames per step, one frame at a time)
Sweeps ran with CLKDIV 8 and time scaled by 8/347; one step inside the speed limits, and burst changes of +-0.22 T, were repeated at CLKDIV 347 with two frames each and passed.
- Bit time read, exact bursts: 0.78 T to 1.46 T = 1387 to 2596 us. That is a remote 28 % fast to 32 % slow (in bit rate).
- Burst end moved (start fixed), bit time 1.00 T: -0.22 to +0.23 T = -391 to +409 us.
- Same, bit time 0.90 T: -213 to +249 us. Bit time 1.10 T: -320 to +320 us.
- Gap needed between the end of one frame's last bit and the start of the next frame: 1.05 T after a last bit 0, 1.50 T after a last bit 1.
- Also passed: the sheet's example, all addresses and commands (scaled), repeats every 64 T, FIFO overflow, frames cut after 1 to 13 bits, a 20 T burst, start in the middle of a frame, spikes of 0.02 to 0.18 T.

## What the program does not do
- It does not reject other protocols: each of 20 random NEC frames gave one false RC-5 frame; 100 stretches of random noise of 20 T gave 71 false frames in all. The RC-5 frame 5 T later was read every time. (A check for silence after bit 14 could be added; it is not there.)
- It does not check the carrier, S2, or whether a repeat has the same toggle bit, and does not tell the host of a frame it gave up.

## Files opened and commands run
- Opened: TASK.md, definition.md, sheet.md, isa-v0.md, isa-v1.md, mockingbird/asm.py, isa.py, model.py. Written: second.s, try_lib.py, try_frames.py, try_limits.py, try_broken.py, NOTES.md. `mockingbird/__init__.py` was run by import, not read.
- Commands: cd, ls, wc, cat, for, time, timeout, grep (on test output), and /tmp/venv/bin/python on the tests and the assembler. Nothing outside the folder was opened, apart from running that interpreter.
