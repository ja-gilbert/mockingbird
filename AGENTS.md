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
the program needs.
Not a fault: a limit that the program's header states.

### A changed test still catches what it caught

For a change to an existing file in tests/, test/, mockingbird/, verification/
or .github/, report a check that is gone, looser or skipped, and an expected
value taken from the program's output where the specification gives another. The
failing input here is a wrong program or wrong RTL that now passes.
Not a fault: a change whose reason, on the line "Changes a check:" of its commit
message, holds up, or a test that says it pins what a program does today.

### The RTL does what the ISA documents say, clock for clock

For a change in src/, compare it with docs/isa-v1.md and docs/isa-v0.md, and
give the case as a list of core clocks.
Not a fault: what follows only when the host breaks a rule of those documents,
or what they call undefined.
