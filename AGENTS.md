<!-- Written by Claude; see docs/ai-use.md. -->
# For AI reviewers

Mockingbird is a chip with four small engines that run protocol programs.

- **Review only.** Never edit a file, commit, push or open a pull request, and
  do not write the repair. src/, fpga/ and info.yaml are the owner's alone.
- **The assembly in programs/ is this project's own**, not RP2040 PIO or any
  other. Only docs/isa-v1.md and the version it builds on, docs/isa-v0.md,
  define it; v1 wins where they differ. Look up each instruction there.
- **Report only what is wrong**, with no praise, summary, style or wording
  remarks. Each finding names the line, the sentence of the specification it
  breaks, and an input that fails: the host's frames or the levels on the pins
  with their times, what happens, and what should happen. If you cannot give
  such an input, leave the finding out.

## Code Review Rules

A break of one of these rules is P1.

### A program does what its protocol's own specification says

For a change in programs/, first write down from the protocol's published
specification what the pins should do: levels, bit order, edges, time limits.
Then compare the program and its header with that. The specification to name is
the protocol's, or docs/isa-v1.md where an instruction does something else than
the program needs. A program for no published protocol, such as pwm.s, has its
header as the specification.
Not a fault: a limit that the header or docs/flexibility-probe.md states, unless
the pull request adds it for a case that worked before.

### A test catches a wrong program and wrong RTL

For a new or changed file in tests/, test/, mockingbird/, verification/ or
.github/, report a check that is gone, looser or skipped, a new check that a
wrong program or wrong RTL would pass, and an expected value taken from the
program's output where the specification gives another. The failing input here
is the wrong program or RTL that passes.
Not a fault: a change whose reason, on the line "Changes a check:" of its commit
message, holds up, or a test that already said on main that it pins what a
program does today.

### The ISA documents hold, and the RTL does what they say

For a change in docs/isa-v0.md or docs/isa-v1.md, report a promise that got
looser and a sentence that now contradicts another; quoting both is enough. For
a change in src/, compare it with these documents as they are on main and as the
pull request leaves them, and give the case as a list of core clocks.
Not a fault: what follows only when the host breaks a rule of those documents,
what they call undefined, or a new behaviour that docs/decisions.md decides.
