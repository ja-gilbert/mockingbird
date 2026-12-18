# Mockingbird ISA v1 (changes from v0, in progress)

Version 1 is version 0 (docs/isa-v0.md, frozen 2026-11-20) with the changes
on this page. Anything not mentioned here is as in version 0. Written by
Claude from the decisions of 2026-11-29, 2026-11-30 and 2026-12-10 in
docs/decisions.md; see docs/ai-use.md. This page grows into the full
version 1 spec later.

## Parameters

| Name | v1 value | Notes |
|---|---|---|
| NENGINES | 4 | the most the host frame's 2-bit `eng` field can address |
| DEPTH | 64 | program words per engine, in two pages of 32 words; 32 in v0 |
| FIFO_DEPTH | 16 | bytes in each TX and each RX FIFO; 4 in v0 |

The instruction set and the host frame format are unchanged.

## Config registers

| reg | Name | Bits | Meaning |
|---|---|---|---|
| 1 | CTRL | 0 RUN, 1 CLR, 2 CLR_OVF | CLR is a self-clearing pulse; CLR_OVF clears RX_OVF only, see below |
| 2 | START | 5:0 | PC loaded by CLR; bits 4:0 in v0 |
| 5 | PTR | 5:0 | program load pointer, auto-increments on PROG; bits 4:0 in v0 |
| 6 | LINK | 2 EN, 1:0 SRC | while EN = 1, this engine's TX FIFO is fed from engine SRC's RX FIFO |
| 7 | reserved | | ignored |

LINK resets to 0 like every config register. It can be written at any time,
running or stopped. Engine CLR does not change it; only chip reset or a new
write does.

## Links between engines

LINK is written to the destination engine. An enabled link carries bytes
from the source engine's RX FIFO to the destination engine's TX FIFO with no
host frame in between.

- **Moving bytes.** On every core clock, for each enabled link: if the
  source RX FIFO is not empty and the destination TX FIFO is not full, one
  byte moves from the head of the source RX FIFO into the destination TX
  FIFO. The decision uses the FIFO flags as they stand at the start of the
  clock, like every other FIFO user, so a byte the source engine pushes at
  one clock edge crosses at the next. RUN plays no part: a link moves bytes
  whether either engine is running or not.
- **Shared source.** If more than one enabled link names the same source,
  only the highest-numbered destination engine is served, the same way the
  higher-numbered engine wins a pin. This holds even while that engine's TX
  FIFO is full: the lower engines get nothing until the higher link is
  switched off. A byte is never copied to two engines.
- **Self link.** SRC may be the engine's own number. Its TX FIFO is then fed
  from its own RX FIFO, and both of its FIFOs are closed to the host. There
  is no special case.
- **CLR.** Engine CLR empties that engine's FIFOs and wins over a link in
  the same clock: a byte that crosses a link in the clock of the
  destination's CLR is discarded with the rest of that TX FIFO.
- **Frames.** A link carries bytes only. Frame boundaries are the programs'
  job, with a count byte or command bytes.

## Host port and status byte on a linked FIFO

The host is refused on a linked FIFO, and the refusal is done in the status
byte:

| Engine | Status bit | Reads |
|---|---|---|
| its LINK has EN = 1 | 1 TX_FULL | 1 |
| its RX FIFO is named by any enabled LINK | 0 RX_VALID | 0, and rx_head reads 0 |

TX_EMPTY, RX_FULL and RX_OVF keep showing the real FIFO state, so the host
can still see a link back up or overflow.

The port latches `accept_push = !TX_FULL` and `accept_pop = RX_VALID` after
the 8th rising edge, as in version 0, so a PUSH to a linked TX FIFO and a
POP from a linked RX FIFO are never executed. LINK changes only through a
CFG frame, so it cannot change between the latch and the command of one
frame. The version 0 guarantee therefore holds in this form: only the host
fills an unlinked TX FIFO and only the host empties an unlinked RX FIFO, so
the latched status is still an exact acknowledgement.

## RX_OVF clear

Status bit 6, RX_OVF, is sticky. It is cleared by CLR, by chip reset, and by
a CTRL write with bit 2 (CLR_OVF) set. CLR_OVF clears that engine's RX_OVF
flag and nothing else: the program, the registers and both FIFOs carry on.
RUN is still taken from bit 0 of the same write, so the host writes
RUN | CLR_OVF to keep an engine running. If the engine drops a byte in the
same clock as the clear, the flag stays set: a drop is never lost.

## Program memory in two pages

PC is 6 bits and program memory is 64 x 16 bits per engine: two pages of 32
words, words 0 to 31 and words 32 to 63.

- **PC + 1.** Runs through both pages: from word 31 on to word 32, and from
  word 63 back to word 0.
- **JMP.** A taken JMP stays in its page, `PC <= {PC[5], target}`. This is
  version 0's rule, `{PC[msb:5], target}`, which had no effect with one page
  and has one now. The assembler refuses a target in the other page.
- **Longer programs.** A program longer than 32 words therefore gets from
  the first page to the second only by running on past word 31, and back
  only by running on past word 63.
- **START.** Can point into either page, so one engine can hold two
  programs, and the host picks one with START and CLR.
- **PTR + 1.** Runs through both pages in the same way and wraps at 64.
- **MOV PC.** Stays reserved: there is no far jump.
