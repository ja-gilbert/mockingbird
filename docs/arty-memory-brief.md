# Brief: the memory of the board build

Written by Claude; see docs/ai-use.md. Jamie writes the memory and what it
needs in the wrapper. Claude wrote this page, the bench and the PC's side.

## Goal

The chip keeps its programs in memory macros of the ASIC process
(docs/isa-v1.md, "Program memory of 256 words"). An FPGA has no such macro, so
a build of today's `src/` has empty boxes where its memory should be. One new
file in `fpga/` stands in for the macros, and nothing in `src/` changes. It
also gets a way to fail on purpose: press a button on the Arty, and the memory
forgets everything, as it might on the real chip. Engine 0 can still run then,
from the second copy of its program in flip-flops ("Engine 0 without its
macro"). It does not change over by itself: until the PC stops it, sets
FALLBACK and starts it again, it runs on the dead memory like the others.

The name of the file is yours; this page calls it the memory file.

## What the chip connects

- **Names.** The chip asks for a module with the macro's own name and ports.
  `src/sram_bb.v` has both, as an empty declaration. Yours has the same name,
  the same ports, and the contents. Today that is one module, the 256 words
  of an engine, used four times. With the frame memory it is two: the second
  has 4,096 words, and `src/sram_bb.v` of that branch declares it.
- **What the chip does with the ports.** One clock, one port. In a clock the
  chip writes (`A_WEN`) or reads (`A_REN`), never both. `A_MEN` and `A_DLY`
  are always 1, and the `A_BIST` pins are always 0.
- **A read** puts the word on `A_DOUT` after the clock edge, where the chip
  looks at it in the next clock. In a clock after no read the chip does not
  look.
- **`A_BM`** is a mask for writing: bit i of the word is written only where
  bit i of the mask is 1. For the engines it is all ones. The frame memory
  writes one byte at a time with it, the lower or the upper half.
- **No reset.** The macro has none, and the chip counts on no first value.

## Requirements

1. In every clock in which the chip looks, each engine's memory gives the
   word that was last written at that address. The reference is IHP's own
   model of the macro, which the bench runs beside yours on the same pins.
2. The push button `btn[0]`, pressed while all four engines run, makes the
   memories of all four dead. It is pressed for 200 clocks or more, and they
   are dead 1,000 clocks after it is let go. Nothing else kills them: not
   `btn[1]` to `btn[3]`, not RESET, not a break, not a frame of the PC. One
   exception is allowed: if the news travels as the frame `C6 DE AD` ("How the
   news gets to the memory", the third way), the same frame from the PC kills
   too. The bench never sends that one.
3. A dead memory gives noise: a new word in every clock, each of its bits 1
   about half of the time, no word of it read from what was loaded, and a
   level on every bit from the first clock. It stays dead when the button is
   let go or pressed again, through RESET, through a break, and through
   anything that is written to it, until the FPGA is configured again.
4. Once the chip has the frame memory: its block gives the bytes that were
   last written, each half of a word by itself. Whether the button kills it
   too is yours to choose. The bench does not look.
5. With FALLBACK = 1 engine 0 still runs from its copy beside four dead
   memories. This follows from the RTL when 1 to 3 hold.

## The button

`arty_top` gets one more port, `input wire [3:0] btn`. In Digilent's pin file
for the board `btn[0]` is pin D9, `btn[1]` C9, `btn[2]` B9 and `btn[3]` B8,
all LVCMOS33. A button reads 1 while it is pressed. It can change at any
moment of your clock, like RESET and the switches. It also bounces: the
contact opens and closes for some milliseconds. Ask yourself whether that
matters to something that can only happen once.

## How the news gets to the memory

The button is a pin of `arty_top`. The memory sits inside the chip, and `src/`
may not change. That is the real question of this file. Three ways:

- **A hierarchical name, upwards.** The memory file reads a register of
  `arty_top` by its name.
- **A hierarchical name, downwards.** `arty_top` reaches into each of the
  four memories by its full path.
- **The macro's own pins.** The wrapper answers the button with one host
  frame of its own, and the memory knows it by what stands on `A_DIN`. Look
  up in `src/project.v` and `src/host_port.v` what `A_DIN` carries while any
  frame comes in, and for how long it stands still within a frame and after
  it. The frame for this is `C6 DE AD`: CFG2, engine 0, register 6, which the
  chip ignores, and no program holds the word `DEAD`. The bench is made for
  it: its frames are near misses of this one and must not kill. It presses
  the button only while the PC is silent, so a press in the middle of a
  command of the PC is yours to think through.

The first two are far shorter. AMD's synthesis guide (UG901, "Verilog
Constructs") lists hierarchical names as supported, but people on the web
report that Vivado refused theirs, one of them only the kind that points
upwards. Nobody has tried it on this project, and Icarus takes both, so the
bench cannot tell you. Give Vivado a trial of ten lines before you build on
one.

## On the board

- **`src/sram_bb.v` stays out of the build,** or is read with `SIM` defined.
  It declares an empty module of the same name as yours. `fpga/build.tcl`
  reads every file of `src/`, and reads only `arty_top.v` of `fpga/`.
- **What to expect.** An engine's memory is 4,096 bits and the frame memory
  65,536. Memory with a clocked read fits the FPGA's block RAM. The
  utilization report says what Vivado made of it. If thousands of flip-flops
  appear instead, the read or the mask is written in a form it does not know.
- **Keep `sw[1]` and `sw[2]` down while engines run on a dead memory.** They
  drive their pins at random, millions of times a second. With `sw[1]` up
  those pins are the board's flash, and by chance they will send it a write
  or an erase. It may hold the FPGA's configuration. The same goes for
  anything wired to JA or JD that can be written.
- **Engine 0 needs three things to go on:** it is stopped, FALLBACK is set (the
  chip ignores that while engine 0 runs, and a reset clears it), and it is
  started again. Engines 1 to 3 have to be stopped too, because on dead memory
  they also write engine 0's pins. The step `flash` below does all of it: a
  reset stops all four and leaves the memory dead, then it loads the program,
  sets FALLBACK and starts engine 0.

The steps, from the root of the repository:

```
python -m mockingbird.board_memory --port NAME check
python -m mockingbird.board_memory --port NAME dead
python -m mockingbird.board_memory --port NAME flash
```

`check` writes all 1,024 words and reads them back. Then press `btn[0]`, with
`sw[1]` and `sw[2]` down. `dead` writes and reads back again and expects
nothing to be right. `flash` resets the chip, asks for `sw[1]`, and has engine
0 read the flash's ID with the program in its copy.

## Check your work

From `test/`:

```
make UNIT=artymem COCOTB_TEST_FILTER=m1_
make UNIT=artymem
make UNIT=arty
```

The first is requirement 1, before there is a kill. The second is everything
on this page. The third is the wrapper's own bench, which uses your memory
file as soon as it exists. Until then all three run on IHP's model, and the
tests of the kill are skipped. A test that fails names the requirement, the
block, the address and both words.

## A question to start from

Draw four clocks: a write, a read of the same address, a read of another, and
the chip looking at each. On which edge does each thing happen? Which of your
registers holds the word in between, and what would the chip see if there
were one register more, or one fewer?
