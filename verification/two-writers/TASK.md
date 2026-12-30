Written by Claude; see README.md. From the next line on the file is as the
second writers got it. The one for i2c_target said 60 minutes where this
says 45.

# Your task: write one engine program from the protocol's definition

You are the second writer in a check. Someone else has already written a
program for this protocol. You have not seen it and must not: the point of the
check is that two programs written apart, from the same definition, are
compared afterwards. Whatever you were told elsewhere, these rules come first.

## What is in this folder, and the only things you may read

- `isa-v0.md`, `isa-v1.md`: the chip's instruction set and host port. Version 1
  changes version 0 where they differ (64 words in two pages, FIFO depth, CRC).
- `mockingbird/asm.py`, `isa.py`, `model.py`: the assembler and the
  clock-accurate model of the chip. Read them; run your program on them.
- `definition.md`: what the protocol's own documents say, as far as a reader
  could take it from them, with the sources named. Where it has a gap, use
  what you know of the protocol and say in NOTES.md that you did.
- `sheet.md`: what the program is for the host: the pins, what the host
  pushes and pops, the bit rate. The sheet fixes only that. How the pins
  behave comes from the definition.

Do not open any file outside this folder. Do not use the network, git,
GitHub, a web search, a memory tool or any other agent. Do not look for other
programs for this chip anywhere. Use only Bash, Read, Write and Edit, and only
here. If something you need is missing, write it in NOTES.md and choose.

## What to deliver, in this folder

1. `second.s`: the program. It has to assemble with
   `python3 -c "from mockingbird import asm; asm.assemble(open('second.s').read())"`
   run from this folder. Begin it with a comment header that says what the
   pins do, what the host pushes and pops, and the ticks you chose (CLKDIV and
   ticks per bit). Carry your configuration in `.cfg` lines.
2. Your own tests, in files named `try_*.py`: waves built from the definition,
   run on the model, checked. Test what the definition asks, at the limits it
   gives, and broken input where the definition says what should happen.
3. `NOTES.md`, kept as you go:
   - every place where the definition or the sheet was unclear or silent, and
     the reading you chose, one line each;
   - what you measured (for a receiver: the slowest and fastest sender it
     reads; for a transmitter: each time on the pins against its limit);
   - what the program does not do;
   - a list of every file you opened and every kind of command you ran.

Work to the definition, not to elegance. Fewer words is good but not asked.
Stop when the program passes your tests, or after about 45 minutes of work,
whichever is first, and say in NOTES.md which it was. Your last message: the
word count, the numbers measured, the unclear places, in under 200 words.

## Facts about the tools that save time

- From this folder: `from mockingbird import asm, isa, model`.
  `prog = asm.assemble(text)`; `chip = model.Chip()`; `chip.load(prog)`;
  `chip.start()`; `chip.set_input(pin, level)`; `chip.clock()`;
  `chip.pin_trace(pin)`, `chip.oe_trace(pin)`; `prog.pins["NAME"]`.
  `host = model.Host(chip, pop=True)`; `host.send(b0, b1)`; call
  `host.clock()` before every `chip.clock()`; popped bytes are in `host.rx`.
  The host moves one byte per 196 clocks, and no faster.
- The model does not feed a pad's output back to its input. For an open-drain
  wire on a uio pad, your test computes the wire each clock (low when
  `chip.pins.driving_low()` has the pad's bit or the other side pulls low) and
  puts it on the input with `set_input` before the next clock.
- The core clock is 50 MHz: one clock is 20 ns.
