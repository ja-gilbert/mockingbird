# Write one program for this chip from its documents

Mockingbird is my entry in Jane Street's
[protocol emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/):
a small chip whose four engines each run a program of up to 256 instructions.
A program drives and reads pins with timing that is exact to the clock, so a
new protocol is meant to be a new program and not new hardware.

The repository has 62 programs. Every one was written by somebody who knows the
chip: by me, or by Claude, the AI model I work with. Claude also wrote most of
the documents (docs/ai-use.md says who did what). So one thing has never been
tested: whether the documents are enough for somebody who has never seen the
chip. I cannot test that myself.

**The request.** Pick one protocol from a short list, write the program for
it from the documents, run it on the chip's Python model, and tell me where
the documents let you down. Use the tools you normally use, an AI assistant
too if you like, and say which. It should take about an evening. You need git
and Python 3.8 or later, and nothing else: no Verilog, no simulator, no
hardware, no package to install.

**If you have half an hour and not an evening:** do the set-up, start on the
reading list, and tell me the first place where you were lost. That helps
too. I publish it, and count it apart from the programs.

**What happens with the result.** It goes into this repository and into my
competition write-up, whatever it is. A program that works, one that half
works, and "I stopped after an hour because this page made no sense" are all
results, and the last kind helps me most. Your program is published as you
sent it. You are named, by name or handle, or left out: you choose. Until
January 18, 2027, the day I submit, you can take your name off or take the
whole result back; the write-up then says only that one guest withdrew.
[How the result is recorded](record.md) has the details, and what a
withdrawal cannot undo.

## The few rules

1. **Work from the tag `guest-1`.** It is a frozen copy: the chip will change
   after it, this copy will not.
2. **Start with the reading list below, and note what else you open.** You
   may read anything in the repository. If you had to open the Python model,
   the tests or the Verilog to find something out, that is a finding: the
   documents should have said it.
3. **Ask me anything,** where you found this request or in an issue on this
   repository. Others can read a question and its answer there, other guests
   too. If yours shows part of your program, send it by direct message. Every
   question and every answer of mine is written down and published with the
   result, without your name if you do not tell me one. A question is not a
   failure, it is data.
4. **An AI assistant is allowed. Say whether you used one,** for the program
   or to explain a document, and what it did. Both kinds of result are
   published, and they are counted apart, because what a person can do with
   these documents alone and what a person can do with an assistant are two
   questions. If the assistant works in your copy of the repository, give it
   rules 1 and 2 as well, and note what it opened: it may read the model and
   the tests without telling you.
5. **Stop when it stops being fun.** If you are stuck for twenty minutes on
   something a document should have told you, note it, ask, or stop there.
   Half a program with a clear list of what blocked you is a full result.
6. **Send yours before you look at another guest's.** Two people may pick the
   same protocol, and both count. If you say in the thread where you found
   this which one you take, the next person can take another.

## Set-up

```
git clone https://github.com/ja-gilbert/mockingbird
cd mockingbird
git checkout guest-1
python -m mockingbird.run programs/uart_tx.s --push 0x55
```

On some systems the command is `python3` or `py`. The last line assembles
the UART transmitter, runs it on the model with the host pushing the byte
0x55, and prints the listing, the levels of the TX pin with how long each
lasted, and a chart:

```
out 0 TX (what the chip drives), from time 0:
  0 for 1.08 us = 1 tick
  1 for 4.32 us = 4 ticks
  0 for 8.64 us = 8 ticks
  1 for 8.64 us = 8 ticks
  ...
out 0 TX  _/---\________/---------\________/--------\________/--------\____
```

In the chart `_` is low, `-` is high, `/` and `\` are an edge, `|` is more
than one edge in a column, and `.` is a pad that nobody drives. The list of
levels above the chart is the exact one; the chart is for orientation.

If you see that, everything you need works.

## What to read, in this order

About an hour. Paths are from the top of the repository.

1. `docs/info.md`, the section "How it works": one page on what the chip is.
2. `docs/isa-v0.md`, all of it: the instruction set, the pins, the timing
   model and the assembler syntax. You can skim "Host port (fixed SPI
   slave)": the command above plays the host for you. What you need from it
   is that the host pushes bytes into a FIFO for your program to PULL and
   pops the bytes your program PUSHes.
3. `docs/isa-v1.md`: the chip as it is now is version 0 with the changes on
   this page. It is long, and you need only some of its sections:
   - read "Parameters", "Program memory in two pages" (there are eight pages
     now, as it says), "Assembler checks", "The last word" and "Far jump";
   - in "Sentences made exact", read the part "In version 0";
   - "WAIT with a limit" is for a program that waits for an input and wants to
     give up after a time. "CRC register" and "CRC of 32 bits" are one more
     instruction. Read them if you want them.

   The rest is about the host port, links between engines, reset and how the
   memory is built.
4. Four example programs:
   - `programs/uart_tx.s`: sending, eight words.
   - `programs/uart_rx.s`: receiving, with the ticks counted in the comment.
   - `programs/ws2812.s`: a pulse whose length carries the bit.
   - `programs/onewire.s`: one wire in both directions on a bidirectional
     pad.

The other programs are there too. If you copy an idea from one, say which.

## Running your program

Put your program anywhere, for example `my/irda_tx.s`, and run it:

```
python -m mockingbird.run my/irda_tx.s --push 0x55,0x0f
```

`python -m mockingbird.run --help` lists everything. The options you are
most likely to want:

| Option | What it does |
|---|---|
| `--push 0x55,7,0xff` | bytes the host pushes for your program to PULL, as fast as the real host port can: one byte every 196 clocks |
| `--pop` | the host pops what your program PUSHes, and the bytes are printed |
| `--time 3ms` | how long to run. Without it the run ends when nothing more can happen, or after 20 ms |
| `--pullup 8` | a pull-up on a bidirectional pad: while nobody drives it, it reads 1 |
| `--drive 1=1:100us,0:8.68us,1` | levels from outside on an input: 1 for 100 us, 0 for 8.68 us, then 1 |
| `--loop 1=0` | a wire from output 0 to input 1. `--loop 1=8` is a wire from pad 8: input 1 reads the level on that pad's wire |
| `--trace` | every instruction as it executes, with X, Y, ISR and OSR after it |
| `--all` | every level of a pin; without it the list stops after 60 |
| `--window 100us:300us` | the part of the run that the chart shows |
| `--vcd pins.vcd` | a waveform file for GTKWave, Surfer or PulseView |

A pin is its number or the name your `.pin` line gives it. Times in the
output are exact: the model counts clocks of 20 ns, and it is the same model
that the chip's Verilog is tested against on every pin and every clock.

## Pick a protocol

[The list](protocols.md) has five, each with a link to its public definition
and with what "works" means in numbers that you can read off the output. If
you would rather do another one that is simple, publicly defined and not in
`programs/` yet, ask me first.

## What to send back

- your program, the `.s` file, as it is, also if it is not finished;
- every command line you ran it with for the result, and the output of each.
  Protocols 2 and 3 ask for a second run without the pull-up;
- [the form](feedback.md), filled in. It is short.

Send them by direct message where you found this request; a link to a gist or a
paste with the files in it is fine. An issue on this repository works too, but
it is public from the first minute: it shows your GitHub handle, and guests who
are still at work can read it. By sending a program you agree that it is
published here under the repository's license, Apache 2.0. I would like to have
everything by January 10, 2027: the competition closes on January 18.

Thank you. Whatever you find, it goes in.

Jamie

*This page, the list of protocols, the form, the page on recording and
mockingbird/run.py were written by Claude; see docs/ai-use.md. The request is
mine.*
