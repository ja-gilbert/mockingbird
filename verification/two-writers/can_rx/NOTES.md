Written by Claude, as the second writer of this program; see ../README.md.
From the next line on the file is as that writer delivered it.

# Notes, CAN listener, second writer

Stopped because the program passes its tests, before the 45 minutes were up.
`second.s` is 31 words, 50 ticks a bit, CLKDIV 1 / 2 / 4 for 1000 / 500 / 250 kbit/s.

## Unclear or silent, and what I chose

- Segments and sample point: "NOT READ" in the definition. From my own knowledge
  of CAN: 10 quanta of 5 ticks, SYNC 1, PROP 1, PHASE1 4, PHASE2 4; sample at 60 %.
- Jump width: programmable by the definition. I took the largest it allows,
  min(4, PHASE1) = 4 quanta = 20 ticks.
- Oscillator tolerance: "NOT READ". No figure to test against; the limits are measured only.
- CRC polynomial: the definition says "stated" without giving it. 0x4599 is in
  isa-v1.md and is what I know. Used in the tests only.
- The eight recessive bits can fill a byte exactly. The sheet says each full byte
  is pushed and also that 0xFF is pushed once. I push one 0xFF, not two.
- Bits of the final run that fill a byte before the eighth recessive bit are
  pushed (first sentence of the sheet), so the last byte can end in ones.
- A dominant bit in the intermission (overload flag, or a sender that starts
  early): the sheet waits for "the next start of frame", so after the end mark any
  dominant bit counts as one. An overload flag reaches the host as a short piece and a mark.
- Error flags are passed on as bits; the sheet says "as they are".
- Dominant edge in idle that is recessive again at the sample: the definition does
  not say. No start of frame, nothing is pushed.
- After start or CLR: 400 ticks (8 bit times) of recessive level needed. A frame that starts
  sooner after CLR is skipped whole. The sheet does not say how to find the idle bus.
- End mark with a full FIFO: dropped like any byte. The sheet makes no exception.

## Measured (try_*.py, on the model)

- Rate error read with runs of five and 8-byte frames, in steps of 0.1 %, going
  out from 0 until the first failure: slowest -4.0 % (fails at -4.1 %), fastest
  +3.5 % (fails at +3.6 %). CLKDIV 2 and 4, steps of 0.5 %: -4.0 % and +3.5 %.
  Frames: 12 with long runs at 8 phases, 48 random at 2 phases.
- Sample point for a nominal sender: tick 30 to 31 of 50, at the pin.
- One edge moved by -19..+30 ticks: the sample point follows within 2 ticks, and stops
  at -17 early and +20 late.
- An edge after a dominant sample does not move the sample point.
- Spikes of 1 to 28 clocks in idle: nothing pushed, next frame whole.
- 400 starts and 60 CLRs in mid frame: nothing of that frame.
- Host without pops: first 16 bytes kept, RX_OVF set.

## Changed on the way

- First version sampled one tick late in seven bits of eight (delay of `pad`); the
  rate test showed it (+1.6 %). Fixed.
- Two of my tests were wrong, not the program: an edge at -20 is at the sample itself, and
  the model's Host gives None when a CLR falls between a POP's latch and its pop.

## What the program does not do

No ACK, no error or overload flags, no unstuffing, no CRC or form check, no
identifier filter, one sample per bit, no treatment of the intermission.

## Opened and run

- Files: TASK.md, definition.md, sheet.md, isa-v0.md, isa-v1.md, mockingbird/asm.py,
  isa.py, model.py. mockingbird/__init__.py only counted with wc and imported.
- Written: second.s, canlib.py (shared by the tests), try_frames.py, try_rate.py,
  try_timing.py, try_broken.py, NOTES.md.
- Commands: cd, ls, cat, wc, sed, grep, tail, echo, time, and /tmp/venv/bin/python on the
  files here. Nothing opened outside this folder, no network, no git.
